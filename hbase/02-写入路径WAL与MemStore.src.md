# HBase 源码深挖 ②/8 · 一次写入的源码路径：WAL、MemStore 与 flush

**客户端的一次 Put 返回 processed=true 时，数据还没有写进 HFile。** HBase 2.6.7 的 Region 写入主干在 HRegion.doMiniBatchMutate：先拿行锁，把改动组装成 WALEdit，调用 doWALAppend 执行 wal.appendData 并按 Durability 做 sync，再写入 MemStore，最后 mvcc.completeAndWait 让写可见。flush 是另一条异步链路：Region 的 MemStore 超过 hbase.hregion.memstore.flush.size（默认 128MB）、RegionServer 全局 MemStore 超过堆的 40%、或者周期性检查命中，才由 MemStoreFlusher 排队，把 MemStore 快照写成 HFile。另一个常被说错的点：HBase 默认 hbase.wal.hsync=false，表/请求的 USE_DEFAULT 会变成 SYNC_WAL，走的是 HDFS pipeline 的 hflush，不是本地磁盘的 fsync。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 2 篇（核心篇）。H1 建立了 Region / RegionServer / Master / ZK 的三层骨架；本篇从 RPC 入口一直走到 HFile flush，把"一次写"拆成 WAL、MemStore、MVCC、flush 四段。H3 讲读取路径与 BlockCache，H4 讲 Compaction 与 Split，H5 讲 SCP 与 WAL 恢复，H6 深入 MVCC 并发细节。
>
> **源码版本**：Apache HBase **2.6.7**（tag rel/2.6.7，commit a1fad67ad9df4e81335b0524efbc7743fd6be811）。涉及 regionserver/HRegion.java、regionserver/HStore.java、regionserver/RSRpcServices.java、regionserver/MemStoreFlusher.java、regionserver/DefaultStoreFlusher.java、regionserver/DefaultMemStore.java、regionserver/AbstractMemStore.java、wal/WAL.java、wal/WALFactory.java、wal/WALEdit.java、wal/WALKeyImpl.java、regionserver/wal/AbstractFSWAL.java、regionserver/wal/FSHLog.java、regionserver/wal/FSWALEntry.java、client/Durability.java 等。
>
> **注意（与常见旧资料不同）**：① 2.6.7 的批处理方法名是 doMiniBatchMutate（老文章常写 1.x 的 doMiniBatchMutation）；② hbase.wal.provider 默认值是 default，对应 AsyncFSWALProvider，在 Hadoop 不支持 AsyncFSWAL 时回退 FSHLogProvider；③ 默认 hbase.wal.hsync=false，因此默认表/USE_DEFAULT 是 SYNC_WAL（hflush），不是 FSYNC_WAL（hsync）；④ SKIP_WAL 会绕过 WAL 但仍会写 MemStore，ASYNC_WAL 不等待 WAL sync；⑤ hbase.hregion.memstore.block.multiplier=4 是更新阻塞线，和 128MB 的 flush 请求线不是一回事。

---

## 一、先说人话：一次 Put 返回前发生了什么

把一个 Put 从客户端到 HBase 服务端的路径压缩成 7 步：

| 步骤 | 发生什么 | 关键源码 |
|---|---|---|
| 1 | RPC 到 RegionServer，定位 Region | `RSRpcServices.mutate` / put |
| 2 | Region 取行锁并凑 mini-batch | HRegion.doMiniBatchMutate STEP 1 |
| 3 | 校验并准备时间戳/增量/CP hook | prepareMiniBatchOperations |
| 4 | 把改动拼成 WALEdit，append 到 WAL 并 sync | buildWALEdits、doWALAppend |
| 5 | 写 MemStore（每个列族一个 HStore） | writeMiniBatchOperationsToMemStore |
| 6 | MVCC complete，让写对读可见 | completeMiniBatchOperations |
| 7 | 返回客户端；MemStore 超阈值时异步请求 flush | requestFlushIfNeeded |

这里有三个"反直觉"：

- **WAL 先于 MemStore**：doMiniBatchMutate 的 STEP 4 是 doWALAppend，STEP 5 才是写 MemStore。若没有 WAL，writeMiniBatchOperationsToMemStore 才自行 mvcc.begin() 并给 Cell 打 sequenceId；有 WAL 时 sequenceId 在 wal.appendData 内部的 stampSequenceIdAndPublishToRingBuffer 里产生。
- **返回成功不等于落成 HFile**：数据在 MemStore 里（WAL 已按 durability 做同步）。HFile 是 flush 的产物，flush 失败要靠 WAL 恢复；RegionServer 崩溃后内存丢失，也是重放 WAL 找回已同步的编辑。
- **flush 不是每条写的同步收尾**：flush 是按 Region/全局阈值触发的后台工作；flush 只保证把"某个 snapshot id 的 MemStore 快照"写成 HFile，并用 WAL 的 START/COMMIT/ABORT 标记协调，不阻塞正常写入（snapshot 期间只短暂拿 updates 写锁）。

---

## 二、背景：为什么先 WAL、后 MemStore、flush 异步

HBase 是 LSM-Tree 系存储：写入先进入内存 MemStore，攒够后顺序写出不可变的 HFile；读取则要同时看 MemStore 和多个 HFile（H3 展开）。如果每次写都直接改 HFile，随机写会被放大成大量小文件；如果把写只留在内存，进程挂掉就丢数据。于是有 WAL + MemStore + 异步 flush 的组合：

- **WAL 负责"已确认的写可恢复"**：编辑按顺序追加到 HDFS 上的 WAL；appendData 返回前给编辑分配 sequenceId 并挂到 MVCC，随后 `HRegion.sync(txid, durability)` 按 durability 决定是否等待 WAL sync。
- **MemStore 负责"把随机写变成顺序读源"**：写进 MutableSegment，读时在 MemStore + HFile 上归并；MemStore 满后切出不可变快照，新写继续进入新的 active segment。
- **flush 负责"把内存数据变成 HFile"**：后台 MemStoreFlusher 把 snapshot 写成 HFile（先写临时文件再 commit），完成后清空 snapshot，并告诉 WAL 可以回收已 flush 的日志；失败时 RegionServer 会 abort，让 WAL 重放兜底。
- **全局控制面负责"别把 RegionServer 写爆"**：Region 级有 128MB 的 flush 请求线和 4 倍的阻塞线；RegionServer 级有 40% 堆的全局 MemStore 上限和 95% 低水位；还有周期性 flush 防止 WAL 被老数据长期占用。

因此"写性能"不只是 WAL 磁盘快不快：行锁竞争、mini-batch 大小、WAL sync 批处理、MemStore 大小、flush/compaction 队列和 HDFS pipeline 延迟都会反映在写入延迟上。

---

## 三、核心数据结构与源码

![HBase 写入路径：WAL、MemStore 与 flush](02-写入路径WAL与MemStore-figs/fig1-write-path.png)

### 3.1 WAL：append 与 sync 是两件事

WAL 接口把"追加"和"同步"拆成两个动作。appendData 的 Javadoc 写明：**返回时不会做 flush/sync，但必须给 edit/key 分配 region sequence id，否则 MVCC 和 sequenceId 的统一会乱**：

```java
  /**
   * Append a set of data edits to the WAL. 'Data' here means that the content in the edits will
   * also have transitioned through the memstore.
   * <p/>
   * The WAL is not flushed/sync'd after this transaction completes BUT on return this edit must
   * have its region edit/sequence id assigned else it messes up our unification of mvcc and
   * sequenceid. On return <code>key</code> will have the region edit/sequence id filled in.
   * @param info  the regioninfo associated with append
   * @param key   Modified by this call; we add to it this edits region edit/sequence id.
   * @param edits Edits to append. MAY CONTAIN NO EDITS for case where we want to get an edit
   *              sequence id that is after all currently appended edits.
   * @return Returns a 'transaction id' and <code>key</code> will have the region edit/sequence id
   *         in it.
   * @see #appendMarker(RegionInfo, WALKeyImpl, WALEdit)
   */
  long appendData(RegionInfo info, WALKeyImpl key, WALEdit edits) throws IOException;
```

appendMarker 则写 flush/compaction/region open-close 等系统标记，不经过 MemStore；sync(txid) / sync(txid, forceSync) 才负责等待持久化；startCacheFlush、completeCacheFlush、abortCacheFlush 用于 flush 期间 WAL 清理的记账。实现上，HBase 2.6.7 的默认 provider 是 AsyncFSWALProvider，它把追加和 sync 放进异步 payload 队列；FSHLogProvider 是传统 ring buffer 实现（FSWALEntry + SyncFuture）。WAL 默认是 RegionServer 级共享多个 Region，hbase:meta 还有独立的 meta WAL provider。

WALFactory 把 provider 名称映射到实现类：default 指向 AsyncFSWALProvider，filesystem 指向 FSHLogProvider，multiwal 指向 RegionGroupingProvider，asyncfs 也是 AsyncFSWALProvider。hbase.wal.provider 默认是 default，hbase.wal.meta_provider 单独控制 hbase:meta 的 WAL；当运行环境不支持 AsyncFSWAL 时，default 的解析会回退到 FSHLogProvider。multiwal 则按 Region 分组出多个 WAL，用更多 WAL 文件换取并行 sync 与隔离度。无论哪种 provider，上层使用的都是同一套 WAL 契约：appendData/appendMarker、sync、startCacheFlush/completeCacheFlush/abortCacheFlush。

WALKeyImpl 携带编码后的 Region 名、表名、sequenceId、写入时间、clusterId、nonce、MVCC 引用和本次写入的 WriteEntry。setWriteEntry(WriteEntry) 在赋值时把 sequenceId 设为 writeEntry.getWriteNumber()，并断言原 writeEntry 为空，防止同一笔写被重复挂接；getWriteEntry() 供后续 MVCC complete 与 WAL 回收使用。也就是说，WAL key 上的 sequenceId 不是调用方传进来的，而是 WAL 在分配 MVCC 写编号后回填的。

WALEdit 是一次事务的一组 Cell，同时维护涉及的 family 集合；flush/compaction 等 marker 也编码成特殊的 WALEdit。写入 WAL 时包成 FSWALEntry，它负责把 MVCC 写编号**回填到 Cell 的 sequenceId**，并把 WriteEntry 挂回 WALKeyImpl：

```java
  long stampRegionSequenceId(MultiVersionConcurrencyControl.WriteEntry we) throws IOException {
    long regionSequenceId = we.getWriteNumber();
    if (!this.getEdit().isReplay() && inMemstore) {
      for (Cell c : getEdit().getCells()) {
        PrivateCellUtil.setSequenceId(c, regionSequenceId);
      }
    }

    getKey().setWriteEntry(we);
    return regionSequenceId;
  }
```

### 3.2 MVCC 与 sequenceId：写入可见性的时间线

stampSequenceIdAndPublishToRingBuffer 是 WAL append 的核心：先 key.getMvcc().begin(...) 拿到写编号（同时作为 ring buffer/队列 sequence），再构造 FSWALEntry、调用 stampRegionSequenceId，最后把 entry 放进队列并 publish：

```java
  protected final long stampSequenceIdAndPublishToRingBuffer(RegionInfo hri, WALKeyImpl key,
    WALEdit edits, boolean inMemstore, RingBuffer<RingBufferTruck> ringBuffer) throws IOException {
    if (this.closed) {
      throw new IOException(
        "Cannot append; log is closed, regionName = " + hri.getRegionNameAsString());
    }
    MutableLong txidHolder = new MutableLong();
    MultiVersionConcurrencyControl.WriteEntry we = key.getMvcc().begin(() -> {
      txidHolder.setValue(ringBuffer.next());
    });
    long txid = txidHolder.longValue();
    ServerCall<?> rpcCall = RpcServer.getCurrentCall().filter(c -> c instanceof ServerCall)
      .filter(c -> c.getCellScanner() != null).map(c -> (ServerCall) c).orElse(null);
    try {
      FSWALEntry entry = new FSWALEntry(txid, key, edits, hri, inMemstore, rpcCall);
      entry.stampRegionSequenceId(we);
      ringBuffer.get(txid).load(entry);
    } finally {
      ringBuffer.publish(txid);
    }
    return txid;
  }
```

这里的关键是：**sequenceId 不是简单的时间戳，而是 MVCC 的写编号**。MVCC.begin() 分配写编号，appendData 返回 txid；只有在 STEP 6 completeMiniBatchOperations 调用 mvcc.completeAndWait(writeEntry) 后，这次写才推进读点、对后续读可见（H6 会详细拆 MVCC 的 active/readPoint 与 flush 的配合）。doWALAppend 是 STEP 4 的入口，它把“校验、构造 key、append、sync、失败处理”串起来：

1. **前置校验**：WALEdit 不能为空；replay 场景必须带 origLogSeqNum，否则直接抛错。
2. **构造 WALKeyImpl**：非 replay 时带编码 Region 名、表名、SequenceId.NO_SEQUENCE_ID、当前时间戳、clusterIds、nonceGroup/nonce、当前 mvcc 和 replication scope；replay 时也构造 key，并额外设置 origLogSeqNum。
3. **coprocessor 钩子**：若不是 meta edit 且存在 coprocessor，先调 preWALAppend(walKey, walEdit)；flush/compaction 这类系统生命周期 marker 不走该钩子。
4. **append 再 sync**：调用 wal.appendData(regionInfo, walKey, walEdit) 拿到 txid；只有 txid != 0 才调用 sync(txid, durability)；最后从 walKey 取回 WriteEntry 返回给 STEP 5/6。
5. **失败路径**：若 append 或 sync 抛 IOException，且 walKey 已经持有 WriteEntry，先调用 mvcc.complete(writeEntry) 把这个写编号完成掉；若异常是 WALSyncTimeoutIOException，则调用 rsServices.abort(...) 强制 RegionServer 退出。源码注释写明 WAL sync 的设计是“succeed or die”：sync 超时不能当作普通可重试错误继续服务，因为此刻无法确定这次写是否已经在 WAL 队列里，继续服务会让 MVCC、MemStore 与 WAL 的序号分叉。默认 sync 超时是 5 分钟（AbstractFSWAL.WAL_SYNC_TIMEOUT_MS，配置键 hbase.regionserver.wal.sync.timeout）。

正常返回的 WriteEntry 会交给 STEP 5 写 MemStore 和 STEP 6 的 mvcc.completeAndWait；这也是“Put 返回成功时数据在哪”的准确答案：WAL 已按 durability 同步、MemStore 已写入、MVCC 已提交。

WAL 的 sync 由 HRegion.sync 按 durability 分流：meta Region 总是 wal.sync(txid)；普通 Region 的 USE_DEFAULT 看表/Region 的 regionDurability，SKIP_WAL/ASYNC_WAL 不做 sync，SYNC_WAL 调 wal.sync(txid, false)，FSYNC_WAL 调 wal.sync(txid, true)：

```java
  private void sync(long txid, Durability durability) throws IOException {
    if (this.getRegionInfo().isMetaRegion()) {
      this.wal.sync(txid);
    } else {
      switch (durability) {
        case USE_DEFAULT:
          // do what table defaults to
          if (shouldSyncWAL()) {
            this.wal.sync(txid);
          }
          break;
        case SKIP_WAL:
          // nothing do to
          break;
        case ASYNC_WAL:
          // nothing do to
          break;
        case SYNC_WAL:
          this.wal.sync(txid, false);
          break;
        case FSYNC_WAL:
          this.wal.sync(txid, true);
          break;
        default:
          throw new RuntimeException("Unknown durability " + durability);
      }
    }
  }
```

Durability 的五种取值决定了客户端返回前的持久化强度：

| Durability | 含义 | HBase 2.6.7 的落点 |
|---|---|---|
| USE_DEFAULT | 用表的 durability；表也用默认时用 HBase 全局默认 | 表默认 USE_DEFAULT；Region 计算 regionDurability |
| SKIP_WAL | 不写 WAL | 只写 MemStore，recordMutationWithoutWal 记账 |
| ASYNC_WAL | 写 WAL 但不同步 | HRegion.sync 直接跳过；进程崩溃可能丢未 sync 的写 |
| SYNC_WAL | 同步写 WAL，flush 到文件系统实现（HDFS pipeline 的 hflush） | wal.sync(txid, false) |
| FSYNC_WAL | 同步写 WAL 并强制落盘（HDFS hsync） | wal.sync(txid, true) |

regionDurability 在 HRegion 构造时由 hbase.wal.hsync（默认 false）决定：false → SYNC_WAL，true → FSYNC_WAL；显式建表/请求的 durability 优先级更高。**默认语义是 hflush 到 HDFS pipeline，不是每个 Put 都 hsync 到 DataNode 磁盘**；要更强持久性需设置 `hbase.wal.hsync=true` 或请求 FSYNC_WAL，代价是同步延迟。

hbase.regionserver.wal.sync.timeout 默认 5 分钟（AbstractFSWAL.DEFAULT_WAL_SYNC_TIMEOUT_MS=300000）。doWALAppend 的注释写明 WAL sync 的设计是"succeed or die"：遇到 WALSyncTimeoutIOException 时 RegionServer 会 abort，不能把 sync 失败当作可重试的普通错误继续服务。FSHLog 的 SyncRunner 会把等待中的多个 SyncFuture 合并成一次 writer.sync(sf.isForceSync())，这也是高并发下"一次 Put 的 sync 可能搭上其他 Put 的 sync"的原因：

```java
  @Override
  protected void doSync(boolean forceSync) throws IOException {
    publishSyncThenBlockOnCompletion(forceSync);
  }

  @Override
  protected void doSync(long txid, boolean forceSync) throws IOException {
    if (this.highestSyncedTxid.get() >= txid) {
      // Already sync'd.
      return;
    }
    publishSyncThenBlockOnCompletion(forceSync);
  }
```

### 3.3 MemStore：active 与 snapshot 的双缓冲

DefaultMemStore 的类注释说明了核心模型：写入先进入 active MutableSegment；flush 时把当前 active 移入 snapshot（ImmutableSegment）并重建新的 active；在 flusher 报告成功前，读要同时看新 active 和旧 snapshot；flush 完成后才清掉 snapshot：

```java
  @Override
  public MemStoreSnapshot snapshot() {
    // If snapshot currently has entries, then flusher failed or didn't call
    // cleanup. Log a warning.
    if (!this.snapshot.isEmpty()) {
      LOG.warn("Snapshot called again without clearing previous. "
        + "Doing nothing. Another ongoing flush or did we fail last attempt?");
    } else {
      this.snapshotId = EnvironmentEdgeManager.currentTime();
      if (!getActive().isEmpty()) {
        // Record the ImmutableSegment' heap overhead when initialing
        MemStoreSizing memstoreAccounting = new NonThreadSafeMemStoreSizing();
        ImmutableSegment immutableSegment =
          SegmentFactory.instance().createImmutableSegment(getActive(), memstoreAccounting);
        // regionServices can be null when testing
        if (regionServices != null) {
          regionServices.addMemStoreSize(memstoreAccounting.getDataSize(),
            memstoreAccounting.getHeapSize(), memstoreAccounting.getOffHeapSize(),
            memstoreAccounting.getCellsCount());
        }
        this.snapshot = immutableSegment;
        resetActive();
        resetTimeOfOldestEdit();
      }
    }
    return new MemStoreSnapshot(this.snapshotId, this.snapshot);
  }
```

AbstractMemStore 的 doAddOrUpsert 是一个“无锁重试循环”：每轮先取当前 active segment，调用 preUpdate(currentActive, cell, ...) 检查容量/时间等条件；返回 true 就按普通写走 doAdd(currentActive, cell, ...)、按 delta 写走 doUpsert(currentActive, cell, readpoint, ...)，最后 postUpdate 做收尾；返回 false（例如需要先切换 active segment）则回到循环开头重新取 active 再试，直到成功。外层 HStore 已经持有 storeEngine.readLock()，所以 MemStore.add 自己不需要再加锁；真正需要互斥的切换动作由 preUpdate 内部处理。

HRegion.applyToMemStore 的关键判断是 delta &amp;&amp; store.getColumnFamilyDescriptor().getMaxVersions() == 1：只有“增量写（Increment/Append 等 delta）且该列族只保留一个版本”时才走 store.upsert，其余普通 Put/Delete 或保留多版本的列族都走 store.add。HStore 再调用 memstore.add/upsert，并把 storeEngine.readLock() 包在操作外层，保证与 compaction 替换 StoreFile 的写锁互斥。多版本列族不能走 upsert，是因为 upsert 会把同 key 的旧值就地改写，而多版本链必须保留旧 Cell 与各自时间戳，让读路径按版本过滤；这一点在 H6 的 MVCC/版本链里还会展开。

MemStore 的容量计量不是只有 Cell 原始字节，还包括堆内存/off-heap 开销（MemStoreSize 的 data/heap/offHeap 三项），所以后面 isFlushSize 比较的是 heap + offHeap，而不是简单的 dataSize。

![MemStore 的 active/snapshot 双缓冲与三层 flush 阈值](02-写入路径WAL与MemStore-figs/fig2-memstore-flush.png)

图 2 把 flush 期间的内存形态和三个阈值放在一起：active 继续接写、snapshot 留给 flush；Region 级 128MB 是请求线，4× 是阻塞线，全局 40% 堆是 RegionServer 级上限。读路径在 snapshot 清除前必须同时扫描两份数据。

### 3.4 写入批次：WALEdit 按 nonce 分组

BatchOperation.buildWALEdits 遍历一个 mini-batch，规则可以拆成四步：

1. 对每个 mutation，若 region.getEffectiveDurability(m.getDurability()) == SKIP_WAL，就不进 WAL，只调用 region.recordMutationWithoutWal(familyCellMap) 记录“这笔写绕过了 WAL”的统计，供排障与审计使用。
2. 读取该 mutation 的 nonceGroup/nonce；如果当前还没有 WALEdit，或 nonce 与当前组不同，就新建一个 WALEdit 放进结果列表。
3. 把 coprocessor 为该 mutation 额外生成的 WALEdit（walEditsFromCoprocessors&#91;index&#93;）里的 Cell 并入当前 WALEdit，再把本次 mutation 的 familyCellMap 加进去。
4. 遍历结束后返回 List&lt;Pair&lt;NonceKey, WALEdit&gt;&gt;，STEP 4 再逐组 append 和 sync。

正常情况下一个 batch 只有一个 nonce，所以多个 Put 会共享一个 WALEdit、只做一次 WAL append；MutationBatchOperation 发现 walEdits.size() &gt; 1 会抛 IOException，说明多 nonce 只应出现在 replay 等特殊路径。原子性边界也要说清：普通 multi-put 的多个行按行锁、逐行进 WALEdit，不是跨行 ACID；需要跨行原子语义时得用 RowMutations/checkAndMutate 等显式操作。

---

## 四、关键流程走读

![一次 Put 的端到端写路径：WAL、MemStore 与异步 flush](02-写入路径WAL与MemStore-figs/fig3-put-path.png)

图 3 把同步写段和异步 flush 段分开：客户端返回前只走“行锁 → WAL append/sync → MemStore → MVCC complete”，flush 由阈值触发，走“snapshot → 临时 HFile → commit → WAL 回收”。两段共用同一份 WAL 记账，但慢路径不在 Put 的调用栈里。

### 4.1 RPC → Region：从 put 到 mini-batch

RSRpcServices.put 先把 protobuf MutationProto 转成客户端 Put（ProtobufUtil.toPut），随后依次做三项检查：checkCellSizeLimit(region, put) 校验单 cell 大小；spaceQuota.getPolicyEnforcement(region).check(put) 校验空间配额；quota.addMutation(put) 把本次写计入 RPC 配额。全部通过后才调用 region.put(put)；方法前后分别取时间，用 metricsRegionServer.updatePut 上报“服务端处理一次 Put 的耗时”，所以这个指标包含 protobuf 转换、配额检查与 Region 写入，而不只是 WAL 或 MemStore。

HRegion.put 的顺序是：checkReadOnly() 检查 Region/表是否只读 → checkResources() 做资源粗检查（Region 自身 MemStore 是否超过阻塞线，见第三章的 4×flush size）→ startRegionOperation(Operation.PUT) 获取 Region 级操作计数/读锁，阻止 close/split 与本次写并发 → 进入 mutate(put) → finally 中 closeRegionOperation。checkResources 放在拿锁前是刻意的快速失败：它只是粗判，真正的一致性由后面的行锁、updatesLock 和 WAL 保证；但尽早拒绝能避免把已经超限的 Region 继续排入写入。外层 TraceUtil.trace 只在开启 trace 时产生 Region.put span，正常路径几乎没有额外开销。

batchMutate 先调用 batchOp.startRegionOperation()，然后在 while (!batchOp.isDone()) 中循环处理：非 replay 时每轮检查只读，随后 checkResources()；第一次进入时执行 batchOp.checkAndPrepare()（校验、准备时间戳/增量、执行 prePut/preDelete/preIncrement/preAppend 等 coprocessor hook，并置 initialized=true）；随后 doMiniBatchMutate(batchOp) 处理一个 mini-batch，末尾调用 requestFlushIfNeeded()；循环直到整个 batch 的所有 mutation 都处理完。finally 中上报写请求指标并 closeRegionOperation。所以一次 RPC 的 batch 可能被行锁可用量拆成多个 mini-batch，每个 mini-batch 各自走 WAL → MemStore → MVCC；batch 本身并不把所有 mutation 绑成一个原子事务。

doMiniBatchMutate 是整条链路的核心 6 步：STEP 1 锁行并构建 mini-batch；STEP 2 在拿到行锁后写时间戳/准备 delta 和 coprocessor 钩子；STEP 3 构建 WALEdit；STEP 4 append + sync；STEP 5 写 MemStore；STEP 6 完成 MVCC。先看 STEP 1–2，再看 STEP 3–6 的源码锚点：

1. **锁行、凑 mini-batch**：lockRowsAndBuildMiniBatch(acquiredRowLocks) 尝试拿行锁，能拿到多少就组成一个 mini-batch；一个都拿不到、或 readyToWriteCount &lt;= 0，直接返回。行锁保证同一行的并发写互斥，不同行可以并行。
2. **拿 updatesLock 读锁、关中断、准备**：lock(updatesLock.readLock(), ...) 阻止 flush 正在做 snapshot 时被写插入；接着 disableInterrupts()，因为从此刻到 WAL append 完成前如果被中断，WAL/MVCC 的状态可能不一致。然后 prepareMiniBatchOperations(...) 写入时间戳、准备增量与 coprocessor 的 pre 钩子。源码注释特别强调：时间戳必须在拿到行锁之后取，否则晚到的写可能拿到更旧的 timestamp。
3. 之后的 STEP 3 到 STEP 6 由下方的源码锚点串起来：构建 WALEdit → append+sync → 写 MemStore → complete MVCC。

STEP 4–6 在锁内完成 WAL append+sync、写 MemStore 和 MVCC complete：

```java
      // STEP 3. Build WAL edit

      List<Pair<NonceKey, WALEdit>> walEdits = batchOp.buildWALEdits(miniBatchOp);

      // STEP 4. Append the WALEdits to WAL and sync.

      for (Iterator<Pair<NonceKey, WALEdit>> it = walEdits.iterator(); it.hasNext();) {
        Pair<NonceKey, WALEdit> nonceKeyWALEditPair = it.next();
        walEdit = nonceKeyWALEditPair.getSecond();
        NonceKey nonceKey = nonceKeyWALEditPair.getFirst();

        if (walEdit != null && !walEdit.isEmpty()) {
          writeEntry = doWALAppend(walEdit, batchOp.durability, batchOp.getClusterIds(), now,
            nonceKey.getNonceGroup(), nonceKey.getNonce(), batchOp.getOrigLogSeqNum());
        }

        // Complete mvcc for all but last writeEntry (for replay case)
        if (it.hasNext() && writeEntry != null) {
          mvcc.complete(writeEntry);
          writeEntry = null;
        }
      }

      // STEP 5. Write back to memStore
      // NOTE: writeEntry can be null here
      writeEntry = batchOp.writeMiniBatchOperationsToMemStore(miniBatchOp, writeEntry);

      // STEP 6. Complete MiniBatchOperations: If required calls postBatchMutate() CP hook and
      // complete mvcc for last writeEntry
      batchOp.completeMiniBatchOperations(miniBatchOp, writeEntry);
      writeEntry = null;
      success = true;
```

前 3 步的锁层级是：acquiredRowLocks 行级锁（保证同一行并发写的原子性）+ updatesLock.readLock() Region 级更新锁（保护 flush 在 updatesLock.writeLock() 下做 snapshot 时不会漏写/重写）；WAL append 期间 disableInterrupts()，避免在 WAL 关键区被中断造成不一致。接着 STEP 4–6 完成 WAL append+sync、写 MemStore 和 MVCC complete，异常路径在 finally 中 mvcc.complete(writeEntry)、释放行锁与 updates 锁。

### 4.2 WAL append 与 sync：顺序、txid 与 group commit

doWALAppend 创建 WALKeyImpl（带编码 Region 名、表名、timestamp、clusterIds、nonce、mvcc），调用 wal.appendData 得到 txid；若 txid 非 0，再按 durability 调 sync(txid, durability)；最后从 WALKey 取回 WriteEntry：

- wal.appendData 内部实际执行 stampSequenceIdAndPublishToRingBuffer：mvcc.begin 分配写编号 → FSWALEntry → stampRegionSequenceId 把写编号写入每个 Cell 的 sequenceId 和 WALKeyImpl.writeEntry → 放入异步 WAL 队列/ring buffer。
- sync 在 FSHLog 中发布 SyncFuture 并阻塞等待 SyncRunner 调用 writer.sync(forceSync)；AsyncFSWAL 则在 waitingConsumePayloads 队列里放入 future，由消费线程完成 writer.sync/flush。多个线程可以合并成一次底层 sync（group commit）。
- 如果 txid == 0，sync 被跳过（HRegion.sync 中只有 txid != 0 才调用）；这与 SKIP_WAL/无 WAL 时的路径一致。

### 4.3 写入 MemStore 与 MVCC complete

STEP 5 的 writeMiniBatchOperationsToMemStore 会遍历 mini-batch：对于 replay 或 SKIP_WAL 的 mutation，因为 WAL 路径没有替它们 stamp sequenceId，需要由 region.updateSequenceId 补写；然后 applyFamilyMapToMemStore 逐个列族写入 MemStore。MutationBatchOperation 重写了两个钩子：如果 STEP 4 没有产生 writeEntry（例如整批 SKIP_WAL），它就在写 MemStore 前调用 region.mvcc.begin() 自己创建一个写编号再继续；completeMiniBatchOperations 先执行 postBatchMutate coprocessor hook，再调用父类完成 MVCC，并把 nonce 与本次 writeNumber 记入 NonceManager 的 operation context，供重试/去重判断使用。

applyFamilyMapToMemStore 的底层循环最终调用 region.applyToMemStore(store, cells, false, accounting)；普通 Put 走 store.add，delta 走 upsert。AbstractMemStore 的 active segment 切换在 preUpdate 中完成；MemStoreSizing 会把本次写入的 data/heap/offHeap 计数返回给 Region 的 memStoreSizing，供 isFlushSize 和全局 MemStore 统计使用。

STEP 6 的 completeMiniBatchOperations（在 MutationBatchOperation 中先跑 postBatchMutate CP hook，再调父类）最终 region.mvcc.completeAndWait(writeEntry)：**写编号提交，读点推进，其他读线程能看到这次写**。因此一次 Put 的可见性边界是"WAL sync 完成（按 durability）+ MemStore 写入完成 + MVCC complete"，而不是 HFile 落盘。

### 4.4 flush：从 requestFlush 到 HFile commit

**触发 1：单 Region 超过 flush size。** batchMutate 每个 mini-batch 末尾调用 requestFlushIfNeeded，isFlushSize 比较 heap + offHeap &gt; getMemStoreFlushSize()；默认表 memstoreFlushSize 是 128MB（`hbase.hregion.memstore.flush.size=134217728`，表描述符可覆盖）。满足后 requestFlush0 只在 writestate.flushRequested=false 时向 FlushRequester 提交一次请求，避免每个写线程重复排队：

```java
  private void requestFlushIfNeeded() throws RegionTooBusyException {
    if (isFlushSize(this.memStoreSizing.getMemStoreSize())) {
      requestFlush();
    }
  }

  private void requestFlush() {
    if (this.rsServices == null) {
      return;
    }
    requestFlush0(FlushLifeCycleTracker.DUMMY);
  }

  private void requestFlush0(FlushLifeCycleTracker tracker) {
    boolean shouldFlush = false;
    synchronized (writestate) {
      if (!this.writestate.isFlushRequested()) {
        shouldFlush = true;
        writestate.flushRequested = true;
      }
    }
    if (shouldFlush) {
      // Make request outside of synchronize block; HBASE-818.
      this.rsServices.getFlushRequester().requestFlush(this, tracker);
      if (LOG.isDebugEnabled()) {
        LOG.debug("Flush requested on " + this.getRegionInfo().getEncodedName());
      }
    } else {
      tracker.notExecuted("Flush already requested on " + this);
    }
  }
```

MemStoreFlusher 的队列是 DelayQueue，请求先经过 regionsInQueue 去重。flushRegion 的主要动作是：从队列中取出该 Region 的 FlushRegionEntry（emergencyFlush 时还要把它从 DelayQueue 移除）；在 flush 读锁下调用 region.flushcache(families, false, tracker)；拿到 FlushResult 后，如果 isCompactionNeeded() 就向 CompactSplit 请求 system compaction，如果 region.checkSplit().isPresent() 就请求 split。StoreFile 太多时（默认 hbase.hstore.blockingStoreFiles=16），flush 会先延迟（最长 hbase.hstore.blockingWaitTime=90000ms）并请求 compaction/split，避免继续生成新 HFile 让文件数膨胀。这也是 H2 与 H4 的接口：flush 不只是写文件，还会把“需要合并/分裂”的信号交给后台。

**触发 2：全局 MemStore 压力。** hbase.regionserver.global.memstore.size 实际默认 40% 堆（hbase-default.xml 描述，MemorySizeUtil 计算），低水位默认是其 95%（旧配置 hbase.regionserver.global.memstore.lowerLimit 兼容）；RegionServerAccounting 超过高水位时 MemStoreFlusher 会选取 MemStore 最大的可 flush Region（优先不阻塞、StoreFile 不过多的），持续 flush 直到低于低水位；HRegion.checkResources 在 Region 自身 MemStore 超过 blockingMemStoreSize = memstoreFlushSize &#42; block.multiplier（默认 4×128MB=512MB）时会抛 RegionTooBusyException 并触发 flush。

**触发 3：周期性 flush。** HRegionServer 的 PeriodicMemStoreFlusher 按 hbase.regionserver.flush.check.period 检查各 Region 的 shouldFlush：未 flush 的编辑数超过 hbase.regionserver.flush.per.changes（默认 30,000,000）或最早的编辑已超过 hbase.regionserver.optionalcacheflushinterval（默认 3600000ms=1h；系统表 300000ms=5min）。命中后不会立刻排队，而是加 0 到 300 秒的随机延迟再 requestDelayedFlush，避免一批 Region 同时 flush 冲垮 HDFS。

HRegion.flushcache 先 startRegionOperation(Operation.FLUSH) 拿 Region 操作锁，然后在 synchronized(writestate) 中做门禁：只有 !writestate.flushing &amp;&amp; writestate.writesEnabled 才把 flushing=true；否则直接返回 CANNOT_FLUSH，并把原因写进 status（同一 Region 不允许并发 flush，写被禁用时也不能 flush）。门禁通过后，如果调用方传了 families，就只取这些列族对应的 Store；否则调用 flushPolicy.selectStoresToFlush() 选择要 flush 的 Store（默认策略在多列族场景下按阈值挑选）。接着执行 internalFlushcache(...)，成功后跑 postFlush coprocessor hook；finally 中把 flushing=false、flushRequested=false 并通知等待线程。这里拿的是 Region 操作锁，flush 期间读写仍可继续；后面真正切快照时才短暂拿 updatesLock.writeLock()。

internalPrepareFlushCache 是 flush 的“准备快照”阶段，顺序是：

1. 拿 updatesLock.writeLock() 短暂挡住新写；对每个要 flush 的 Store 调用 preFlushSeqIDEstimation()，估计该列族最老的未 flush sequenceId。
2. 若 WAL 非空，调用 wal.startCacheFlush(encodedName, flushedFamilyNamesToSeq) 把这批 flush 覆盖的最早写编号登记到 WAL；返回 null 说明 WAL 正在关闭、本次 flush 不能继续，直接返回 CANNOT_FLUSH。
3. 取一个 flushOpSeqId 作为本次 flush 操作编号，并据此算出 flushedSeqId（最早未 flush 的 sequenceId 减 1；若为 NO_SEQNUM 则用 flushOpSeqId）。
4. 为每个 Store 创建 StoreFlushContext（createFlushContext(flushOpSeqId, tracker)），随后写一条 FlushDescriptor(START_FLUSH) 的 WAL marker；这里不立即 sync。
5. 对每个 StoreFlushContext 调 prepare()，内部就是 memstore.snapshot()：把当前 active 切成不可变 snapshot、重建新的 active，并把 snapshot 的 MemStoreSize 累加到 totalFlushableStores。
6. finally 释放 updatesLock 写锁；随后 doSyncOfUnflushedWALChanges 同步 WAL，确保 START_FLUSH marker 与此前的写都已持久。

异常时写 ABORT_FLUSH marker 再抛出；成功后返回 PrepareFlushResult，里面带着各 Store 的 flush context、已提交文件映射、大小、flushOpSeqId 与 flushedSeqId。

这组动作完成后，内存里同时存在两份数据：旧的 snapshot（本次要写 HFile 的不可变快照）和新的 active（继续承接新写）。storeFlushableSize 与 totalFlushableStores 记录的是 snapshot 的 MemStoreSize，后续在 commit 时按同样大小扣减 Region 的 MemStore 统计。START_FLUSH marker 先于 HFile 数据写入落 WAL，并由 doSyncOfUnflushedWALChanges 同步，这样即使 RegionServer 随后崩溃，恢复端也能从 WAL 看到“这次 flush 已经开始”，从而正确重放或完成对应的 flush，而不是把 snapshot 里的写当成未 flush 数据重复处理。

快照切出后，新写继续进入新的 active segment，但读仍需看到快照；HStore 把快照放进 snapshot 字段，直到 commit 成功才用 clearSnapshot 清除。接下来 internalFlushCacheAndCommit 对每个 Store 调 flushCache，把 snapshot 交给 StoreFlusher 写为临时 HFile：DefaultStoreFlusher.flushSnapshot 先 createScanner(snapshot.getScanners(), ...) 建扫描器（多个 segment 的 snapshot 可能对应多个 scanner），在 flushLock 下 createWriter(snapshot, ...) 建临时文件，然后 performFlush 把 Cell 逐个写出去；正常结束时 finalizeWriter 写 HFile trailer、完成文件落盘与指标，异常时 writer.close() 并让异常向上抛。写完后返回的是临时文件路径列表，还没有挂到 Store 的 HFile 列表里。

写完临时 HFile 后进入 commit：对每个 Store 调 StoreFlushContext.commit(status)——内部 StoreEngine.commitStoreFiles 把临时文件 rename 并挂进 Store 的 HFile 列表，completeFlush 把本次 snapshot 从 MemStore 清掉，返回是否需要 compaction；随后累加 flushedOutputFileSize、用本次 flush 的 MemStoreSize 扣减 Region 的 MemStore 统计、向 quota manager 记录 Region 大小增长；若 WAL 非空，再写一条 FlushDescriptor(COMMIT_FLUSH) marker，这次 writeFlushMarker 的 sync 参数为 true，确保“commit 已发生”持久；最后调用 wal.completeCacheFlush(encodedName, flushedSeqId) 允许 WAL 释放已被本次 flush 覆盖的日志，并更新 maxFlushedSeqId/lastFlushOpSeqId。源码里的顺序体现了一条不变量：**先让新 HFile 可见、再清 snapshot、再写 COMMIT marker、最后才允许 WAL 回收**；任何一步失败都不能让 WAL 误以为数据已经安全落盘。

如果临时 HFile 写入或 HFile commit 失败，internalFlushCacheAndCommit 会写 WAL ABORT_FLUSH、wal.abortCacheFlush，并抛 DroppedSnapshotException；MemStoreFlusher.flushRegion 捕获后直接 server.abort("Replay of WAL required...")。这是保护逻辑：snapshot 还在内存中但 WAL 已被标记为不需要时，不能继续带着不完整状态服务；abort 后 RegionServer 重启，由 WAL 重放恢复。

---

## 五、设计取舍

- **WAL 先于 MemStore，且 append 与 sync 分离**：append 只负责分配 sequenceId 和排队，sync 才等 HDFS 持久化；这让多个并发写可以共享一次 sync（group commit），但也意味着"append 返回"不等于"可恢复"，必须看 durability 和 sync 结果。WAL.sync 失败/超时的设计是 abort 而不是继续重试，因为 MVCC 与 WAL 的序号一旦分叉就无法安全继续。
- **MemStore 的 active/snapshot 双缓冲**：snapshot 期间新写继续进入新 active，不必停写等 HFile；代价是读要合并多个 segment、内存峰值同时包含 active 与 flush 中 snapshot，且 flush 与 compaction 可能互相拖慢（StoreFile 过多时 flush 会被延迟）。updatesLock 写锁只用于"切快照"这一小段，flush I/O 在锁外做，这是写延迟可控的关键。
- **128MB / 4×128MB / 40% heap 三层阈值**：128MB 是"想 flush"的软线，4×128MB 是"Region 太忙就拒绝"的硬线，40% heap 是"整个 RS 该挑最大 Region 刷"的全局线。阈值太低会 flush 频繁、小 HFile 多、compaction 压力大；太高则内存峰值大、full GC/长时间 flush 风险高。requestFlushIfNeeded 在每个 mini-batch 后检查，但没有把 flush 做成同步步骤；这是在延迟与稳定性之间折中。
- **周期性 flush 的随机延迟**：PeriodicMemStoreFlusher 发现很多 Region 同时老化时，给每个 Region 0–300 秒随机延迟，牺牲一点 WAL 回收速度，换取 HDFS 写入平滑；否则集中 flush 会造成磁盘 I/O 尖峰。
- **flush 失败直接 abort RegionServer**：单 Region 继续服务会让"已 flush 但未 commit"的 HFile、MemStore snapshot 和 WAL 状态不一致；abort + WAL replay 虽然恢复慢，但保证一致性。HBase 把 flush 视为"必须成功或换一个干净的进程重来"的操作，这也是 DroppedSnapshotException 名字的由来。
- **WAL 共享 vs 隔离**：默认一个 RegionServer 的多个 Region 共享 WAL provider 的 WAL，写入吞吐更高、sync future 可合并；hbase:meta 单独用 meta provider，避免用户 Region 的 WAL 压力拖累 meta。`hbase.wal.provider=multiwal` 可按 Region 分组，代价是更多 WAL 文件与 sync 并行度；默认的 AsyncFSWAL 与 FSHLog 在 pipeline 实现上不同（H5 恢复时同一套 WAL 内容/Marker 仍可重放）。

---

## 六、生产视角

### 6.1 默认值与配置速查（HBase 2.6.7）

2.6.7 里最影响写路径的默认值可以归成三组：内存/flush 阈值（flush size 128MB、block multiplier 4、全局 40%/低水位 95%、周期 1h/3000 万编辑）、WAL（provider default、hsync false、sync timeout 5 分钟、logroll 1 小时），以及多列族 flush 策略（默认 FlushAllLargeStoresPolicy）与 StoreFile 阻塞线（16 个/等待 90 秒）。下面逐条说明它们的作用和容易误解的点。

| 配置/常量 | 默认值 | 作用/注意 |
|---|---|---|
| hbase.hregion.memstore.flush.size | 128MB（134217728） | Region 级 flush 请求线；表描述符 MEMSTORE_FLUSHSIZE 可覆盖；多 CF 时 FlushAllLargeStoresPolicy 按 Store 选择 |
| hbase.hregion.memstore.block.multiplier | 4 | Region 自身 MemStore 超过 4×flush size（默认 512MB）时 checkResources 抛 RegionTooBusyException 并触发 flush |
| hbase.regionserver.global.memstore.size / .lower.limit | 0.4 / 0.95 | RS 全局 MemStore 上限（堆的 40%）；超过高水位刷最大 Region，直到低于低水位（0.95×上限） |
| hbase.regionserver.optionalcacheflushinterval | 3600000ms（1h；系统表 300000ms） | 周期性 flush 的最老编辑时间阈值；配合 PeriodicMemStoreFlusher 随机延迟最多 300s |
| hbase.regionserver.flush.per.changes | 30000000 | 未 flush 的编辑数量阈值；超过也触发周期性检查 |
| hbase.wal.provider | default | 默认 AsyncFSWALProvider；filesystem→FSHLogProvider；multiwal→RegionGroupingProvider；asyncfs 不支持时 default 会回退 FSHLog |
| hbase.wal.hsync | false | false 时表/USE_DEFAULT 的 Region durability 是 SYNC_WAL（hflush）；true→FSYNC_WAL（hsync） |
| hbase.regionserver.wal.sync.timeout | 300000ms（5 分钟） | 旧键 hbase.regionserver.hlog.sync.timeout 仍兼容；超时 WALSyncTimeoutIOException → abort RS |
| hbase.regionserver.logroll.period | 3600000ms | WAL 滚动周期；另有慢 sync/低副本等触发原因，旧 WAL 要等所有 Region flush 覆盖后才能清理 |
| hbase.hstore.blockingStoreFiles / blockingWaitTime | 16 / 90000ms | StoreFile 太多时 flush 先延迟并请求 compaction/split，最长等 90s 再强制 flush |
| hbase.regionserver.flush.policy | FlushAllLargeStoresPolicy | 多 CF 时只 flush 超过下界的 Store（下界默认 flushSize/family数，最低 16MB），否则全刷 |
| hbase.regionserver.memstore.class | 默认 DefaultMemStore | CompactingMemStore 属可选内存压缩策略；2.6.7 默认 MemoryCompactionPolicy.NONE |

### 6.2 常用检查

- hbase shell：status 'detailed' 看 Region/RegionServer 负载；list_regions '表名' 看 Region 分布；describe '表名' 看 MEMSTORE_FLUSHSIZE 等表级覆盖。
- HDFS：hdfs dfs -ls /hbase/WAL 看 WAL 文件；hdfs dfs -ls -R /hbase/data 看 HFile/区域目录（路径以 hbase.rootdir 为准）。
- 日志关键词：Flush requested on、Flushing ... column families、Flush status journal、WAL sync timeout、RegionTooBusyException、DroppedSnapshotException、too many store files、Slow sync cost、slow sync。
- 指标观察：RegionServer 的 flush 队列长度、WAL sync 延迟、MemStore 大小（heap/offHeap）、StoreFile 数、blocked updates；这些比单看 CPU 更能解释写延迟。

### 6.3 常见问题与处理

| 现象 | 常见原因 | 处理思路 |
|---|---|---|
| Put 延迟尖刺、日志出现 slow sync | WAL sync 被 HDFS pipeline 拖慢（DataNode 慢/副本重建/网络）；单次 sync 合并了很多写；HBase hsync 开启但磁盘慢 | 查 HDFS DataNode/网络与慢节点；看 Slow sync cost 与 postSync 指标；评估 hbase.wal.hsync 与 WAL 目录/磁盘；不要盲目调小 sync 超时 |
| 报 RegionTooBusyException: Over memstore limit=... | Region MemStore 超过 4×flush size（默认 512MB）；flush 队列积压或 StoreFile 太多导致 flush 被延迟 | 查 Region 写热点、flush 队列、compaction/StoreFile 数；确认 hbase.hregion.memstore.flush.size 与 block.multiplier；先解热点（H7）再调参数 |
| 写请求被 block / 全局内存告警 | RS 全局 MemStore 超 40% 堆（低水位 0.95×上限 38% 堆）；Region 太多或大 Region 集中写入 | 查 globalMemStoreLimit/globalMemStoreLimitLowMark、最大 Region；调 hbase.regionserver.global.memstore.size 时同步评估 BlockCache；排查写倾斜/GC；不要只加堆不调 flush |
| 报 DroppedSnapshotException 并触发 RegionServer abort | HDFS 写入/rename/flush 失败，或 flush/commit 标记写 WAL 失败；RegionServer 正在下线 | 查 HDFS 健康、DataNode 磁盘/权限、RegionServer 日志前后文；这是主动保护，重启后靠 WAL 重放恢复；排查根因前不要反复重启 |
| StoreFile 数持续增长、flush 被延迟 | compaction 跟不上（写多/小 flush 多/Region 太大）；StoreFile 超过 16 个后 flushRegion 会延迟 | 查 Compaction 队列/吞吐与 HFile 大小；必要时调大 flush size/减少 Region 写并发（H4/H8）；不要单看 blockingStoreFiles 调大掩盖问题 |
| 写吞吐突然下降或 WAL 文件很多 | 热点 Region、WAL 频繁 roll、flush 周期太密、所有 Region 同时周期性 flush | 检查 RowKey 分布（H7）、PeriodicMemStoreFlusher 日志、WAL rollWriter 原因；评估增加 Region、预分区、写批处理/异步客户端；检查 logroll.period 与 Region flush 进度 |
| 重启/宕机后疑似丢写 | 使用了 SKIP_WAL 或 ASYNC_WAL；`hbase.wal.hsync=false` 时依赖 HDFS 本身持久性；HDFS 异常 | 核对表/请求 durability；对不可重建数据慎用 SKIP/ASYNC；明确 hflush 与 hsync 的语义差异；用故障演练验证恢复（H5） |

**调优顺序建议**：先确认没有写热点、Region 不过大、StoreFile 不堆积；再看 WAL sync 延迟和 flush 队列；最后才调 flush.size/global.memstore.size/hsync。不要用 SKIP_WAL 换吞吐，除非数据可丢或可重建；也不要把 flush.size 调得很小来"求稳"，否则会制造大量小 HFile 和 compaction 压力。

---

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| Put 返回成功时数据在哪？ | 在 WAL（按 durability 同步）+ MemStore；HFile 是异步 flush 之后才有的 | doMiniBatchMutate、doWALAppend、internalFlushCacheAndCommit |
| 为什么先写 WAL 再写 MemStore？ | 进程崩溃时内存会丢，WAL 能重放已确认的写；WAL 还负责分配 sequenceId 和 MVCC 写编号 | stampSequenceIdAndPublishToRingBuffer、FSWALEntry.stampRegionSequenceId |
| SYNC_WAL 与 FSYNC_WAL 差在哪？ | SYNC_WAL 是 hflush（到 HDFS pipeline），FSYNC_WAL 是 hsync（落盘）；默认表/USE_DEFAULT 在 `hbase.wal.hsync=false` 时是 SYNC_WAL | Durability、HRegion.sync、regionDurability |
| 为什么默认一次 Put 不一定"很慢"？ | WAL append 与 sync 分离，FSHLog/AsyncFSWAL 可合并多个 sync future（group commit）；MemStore 写内存，flush 异步 | FSHLog SyncRunner、AsyncFSWAL.sync、DefaultMemStore |
| MemStore 什么时候 flush？ | 单 Region 超 128MB、RS 全局超 40% 堆、周期性（默认 1h 或 3000 万编辑）；以及 Region 超 4×flush 阻塞线触发 | isFlushSize、MemStoreFlusher、PeriodicMemStoreFlusher |
| flush 期间写入会停吗？ | 只在切 snapshot 时短暂拿 updatesLock.writeLock()；之后写入新 active segment，读合并 active + snapshot | internalPrepareFlushCache、DefaultMemStore.snapshot |
| flush 失败为什么 abort 而不是重试？ | HFile 临时文件/snapshot/WAL 标记可能处于半完成状态；abort 后靠 WAL 重放恢复一致状态 | internalFlushCacheAndCommit、MemStoreFlusher.flushRegion |
| doMiniBatchMutate 的锁有哪些？ | 行锁（按 row）+ updatesLock 读锁（多个写可并行）+ WAL 关键区 disableInterrupts；flush 用 updates 写锁切快照 | doMiniBatchMutate、internalPrepareFlushCache |

---

## 八、写在最后

把 HBase 的写路径压缩成一句话：**行锁下把改动拼成 WALEdit，WAL 先 append 分配 MVCC 写编号并按 durability sync，再写 MemStore，最后 complete MVCC 让写可见；flush 是后台用 active/snapshot 双缓冲把 MemStore 变成 HFile，并用 WAL START/COMMIT/ABORT 标记保证"不完整不切换"。** 默认的 128MB/4 倍/40% 三层阈值和 hflush 语义，是理解写延迟、RegionTooBusy、flush/compaction 互相影响的钥匙。

下一篇 **H3 · 一次读取的源码路径：RowKey 到 HFile 与 BlockCache**，从 Get/Scan 的 Region 读锁开始，看 MemStore 与多个 HFile 如何归并、Bloom/Index 如何跳过文件、L1/L2 BlockCache 如何缓存数据块，以及为什么读放大常出现在 compaction 之前。

> **本文校验**：HBase 2.6.7（rel/2.6.7，commit a1fad67ad9df4e81335b0524efbc7743fd6be811）；代码片段均来自对应源码文件（节选），默认值来自 `hbase-default.xml`、HConstants、HRegion、HStore、MemStoreFlusher、AbstractFSWAL、WALFactory 等；文中的 SyncFuture/group commit 细节按 FSHLog 与 AsyncFSWAL 两条默认实现路径注明。
