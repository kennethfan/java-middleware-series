# HBase 源码深挖 ②/8 · 一次写入的源码路径：WAL、MemStore 与 flush

**客户端的一次 `Put` 返回 `processed=true` 时，数据还没有写进 HFile。** HBase 2.6.7 的 Region 写入主干在 `HRegion.doMiniBatchMutate`：先拿行锁，把改动组装成 `WALEdit`，调用 `doWALAppend` 执行 `wal.appendData` 并按 `Durability` 做 `sync`，再写入 MemStore，最后 `mvcc.completeAndWait` 让写可见。flush 是另一条异步链路：Region 的 MemStore 超过 `hbase.hregion.memstore.flush.size`（默认 128MB）、RegionServer 全局 MemStore 超过堆的 40%、或者周期性检查命中，才由 `MemStoreFlusher` 排队，把 MemStore 快照写成 HFile。另一个常被说错的点：HBase 默认 `hbase.wal.hsync=false`，表/请求的 `USE_DEFAULT` 会变成 `SYNC_WAL`，走的是 HDFS pipeline 的 hflush，不是本地磁盘的 fsync。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 2 篇（核心篇）。H1 建立了 Region / RegionServer / Master / ZK 的三层骨架；本篇从 RPC 入口一直走到 HFile flush，把"一次写"拆成 WAL、MemStore、MVCC、flush 四段。H3 讲读取路径与 BlockCache，H4 讲 Compaction 与 Split，H5 讲 SCP 与 WAL 恢复，H6 深入 MVCC 并发细节。
>
> **源码版本**：Apache HBase **2.6.7**（tag `rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）。涉及 `regionserver/HRegion.java`、`regionserver/HStore.java`、`regionserver/RSRpcServices.java`、`regionserver/MemStoreFlusher.java`、`regionserver/DefaultStoreFlusher.java`、`regionserver/DefaultMemStore.java`、`regionserver/AbstractMemStore.java`、`wal/WAL.java`、`wal/WALFactory.java`、`wal/WALEdit.java`、`wal/WALKeyImpl.java`、`regionserver/wal/AbstractFSWAL.java`、`regionserver/wal/FSHLog.java`、`regionserver/wal/FSWALEntry.java`、`client/Durability.java` 等。
>
> **注意（与常见旧资料不同）**：① 2.6.7 的批处理方法名是 `doMiniBatchMutate`（老文章常写 1.x 的 `doMiniBatchMutation`）；② `hbase.wal.provider` 默认值是 `default`，对应 `AsyncFSWALProvider`，在 Hadoop 不支持 AsyncFSWAL 时回退 `FSHLogProvider`；③ 默认 `hbase.wal.hsync=false`，因此默认表/USE_DEFAULT 是 `SYNC_WAL`（hflush），不是 `FSYNC_WAL`（hsync）；④ `SKIP_WAL` 会绕过 WAL 但仍会写 MemStore，`ASYNC_WAL` 不等待 WAL sync；⑤ `hbase.hregion.memstore.block.multiplier=4` 是更新阻塞线，和 128MB 的 flush 请求线不是一回事。

---

## 一、先说人话：一次 Put 返回前发生了什么

把一个 Put 从客户端到 HBase 服务端的路径压缩成 7 步：

| 步骤 | 发生什么 | 关键源码 |
|---|---|---|
| 1 | RPC 到 RegionServer，定位 Region | `RSRpcServices.mutate` / `put` |
| 2 | Region 取行锁并凑 mini-batch | `HRegion.doMiniBatchMutate` STEP 1 |
| 3 | 校验并准备时间戳/增量/CP hook | `prepareMiniBatchOperations` |
| 4 | 把改动拼成 WALEdit，append 到 WAL 并 sync | `buildWALEdits`、`doWALAppend` |
| 5 | 写 MemStore（每个列族一个 HStore） | `writeMiniBatchOperationsToMemStore` |
| 6 | MVCC complete，让写对读可见 | `completeMiniBatchOperations` |
| 7 | 返回客户端；MemStore 超阈值时异步请求 flush | `requestFlushIfNeeded` |

这里有三个"反直觉"：

- **WAL 先于 MemStore**：`doMiniBatchMutate` 的 STEP 4 是 `doWALAppend`，STEP 5 才是写 MemStore。若没有 WAL，`writeMiniBatchOperationsToMemStore` 才自行 `mvcc.begin()` 并给 Cell 打 sequenceId；有 WAL 时 sequenceId 在 `wal.appendData` 内部的 `stampSequenceIdAndPublishToRingBuffer` 里产生。
- **返回成功不等于落成 HFile**：数据在 MemStore 里（WAL 已按 durability 做同步）。HFile 是 flush 的产物，flush 失败要靠 WAL 恢复；RegionServer 崩溃后内存丢失，也是重放 WAL 找回已同步的编辑。
- **flush 不是每条写的同步收尾**：flush 是按 Region/全局阈值触发的后台工作；`flush` 只保证把"某个 snapshot id 的 MemStore 快照"写成 HFile，并用 WAL 的 START/COMMIT/ABORT 标记协调，不阻塞正常写入（snapshot 期间只短暂拿 updates 写锁）。

---

## 二、背景：为什么先 WAL、后 MemStore、flush 异步

HBase 是 LSM-Tree 系存储：写入先进入内存 MemStore，攒够后顺序写出不可变的 HFile；读取则要同时看 MemStore 和多个 HFile（H3 展开）。如果每次写都直接改 HFile，随机写会被放大成大量小文件；如果把写只留在内存，进程挂掉就丢数据。于是有 WAL + MemStore + 异步 flush 的组合：

- **WAL 负责"已确认的写可恢复"**：编辑按顺序追加到 HDFS 上的 WAL；`appendData` 返回前给编辑分配 sequenceId 并挂到 MVCC，随后 `HRegion.sync(txid, durability)` 按 durability 决定是否等待 WAL sync。
- **MemStore 负责"把随机写变成顺序读源"**：写进 `MutableSegment`，读时在 MemStore + HFile 上归并；MemStore 满后切出不可变快照，新写继续进入新的 active segment。
- **flush 负责"把内存数据变成 HFile"**：后台 `MemStoreFlusher` 把 snapshot 写成 HFile（先写临时文件再 commit），完成后清空 snapshot，并告诉 WAL 可以回收已 flush 的日志；失败时 RegionServer 会 abort，让 WAL 重放兜底。
- **全局控制面负责"别把 RegionServer 写爆"**：Region 级有 128MB 的 flush 请求线和 4 倍的阻塞线；RegionServer 级有 40% 堆的全局 MemStore 上限和 95% 低水位；还有周期性 flush 防止 WAL 被老数据长期占用。

因此"写性能"不只是 WAL 磁盘快不快：行锁竞争、mini-batch 大小、WAL sync 批处理、MemStore 大小、flush/compaction 队列和 HDFS pipeline 延迟都会反映在写入延迟上。

---

## 三、核心数据结构与源码

![HBase 写入路径：WAL、MemStore 与 flush](02-写入路径WAL与MemStore-figs/fig1-write-path.png)

### 3.1 WAL：append 与 sync 是两件事

`WAL` 接口把"追加"和"同步"拆成两个动作。`appendData` 的 Javadoc 写明：**返回时不会做 flush/sync，但必须给 edit/key 分配 region sequence id，否则 MVCC 和 sequenceId 的统一会乱**：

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

`appendMarker` 则写 flush/compaction/region open-close 等系统标记，不经过 MemStore；`sync(txid)` / `sync(txid, forceSync)` 才负责等待持久化；`startCacheFlush`、`completeCacheFlush`、`abortCacheFlush` 用于 flush 期间 WAL 清理的记账。实现上，HBase 2.6.7 的默认 provider 是 `AsyncFSWALProvider`，它把追加和 sync 放进异步 payload 队列；`FSHLogProvider` 是传统 ring buffer 实现（`FSWALEntry` + `SyncFuture`）。WAL 默认是 RegionServer 级共享多个 Region，`hbase:meta` 还有独立的 meta WAL provider：

```java
  /**
   * Maps between configuration names for providers and implementation classes.
   */
  enum Providers {
    defaultProvider(AsyncFSWALProvider.class),
    filesystem(FSHLogProvider.class),
    multiwal(RegionGroupingProvider.class),
    asyncfs(AsyncFSWALProvider.class);

    final Class<? extends WALProvider> clazz;

    Providers(Class<? extends WALProvider> clazz) {
      this.clazz = clazz;
    }
  }

  public static final String WAL_PROVIDER = "hbase.wal.provider";
  static final String DEFAULT_WAL_PROVIDER = Providers.defaultProvider.name();

  public static final String META_WAL_PROVIDER = "hbase.wal.meta_provider";
```

`WALKeyImpl` 携带编码后的 Region 名、表名、sequenceId、写入时间、clusterId、nonce、MVCC 引用和写 entry：

```java
  /**
   * Use it to complete mvcc transaction. This WALKeyImpl was part of (the transaction is started
   * when you call append; see the comment on FSHLog#append). To complete call
   * {@link MultiVersionConcurrencyControl#complete(MultiVersionConcurrencyControl.WriteEntry)} or
   * {@link MultiVersionConcurrencyControl#complete(MultiVersionConcurrencyControl.WriteEntry)}
   * @return A WriteEntry gotten from local WAL subsystem.
   * @see #setWriteEntry(MultiVersionConcurrencyControl.WriteEntry)
   */
  public MultiVersionConcurrencyControl.WriteEntry getWriteEntry() {
    return this.writeEntry;
  }

  public void setWriteEntry(MultiVersionConcurrencyControl.WriteEntry writeEntry) {
    assert this.writeEntry == null;
    this.writeEntry = writeEntry;
    // Set our sequenceid now using WriteEntry.
    this.sequenceId = writeEntry.getWriteNumber();
  }
```

`WALEdit` 是一次事务的一组 Cell，同时维护涉及的 family 集合；flush/compaction 等 marker 也编码成特殊的 WALEdit。写入 WAL 时包成 `FSWALEntry`，它负责把 MVCC 写编号**回填到 Cell 的 sequenceId**，并把 `WriteEntry` 挂回 `WALKeyImpl`：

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

`stampSequenceIdAndPublishToRingBuffer` 是 WAL append 的核心：先 `key.getMvcc().begin(...)` 拿到写编号（同时作为 ring buffer/队列 sequence），再构造 `FSWALEntry`、调用 `stampRegionSequenceId`，最后把 entry 放进队列并 publish：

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

这里的关键是：**sequenceId 不是简单的时间戳，而是 MVCC 的写编号**。`MVCC.begin()` 分配写编号，`appendData` 返回 txid；只有在 STEP 6 `completeMiniBatchOperations` 调用 `mvcc.completeAndWait(writeEntry)` 后，这次写才推进读点、对后续读可见（H6 会详细拆 MVCC 的 active/readPoint 与 flush 的配合）。`doWALAppend` 把 append 和 sync 串起来：

```java
  private WriteEntry doWALAppend(WALEdit walEdit, Durability durability, List<UUID> clusterIds,
    long now, long nonceGroup, long nonce, long origLogSeqNum) throws IOException {
    Preconditions.checkArgument(walEdit != null && !walEdit.isEmpty(), "WALEdit is null or empty!");
    Preconditions.checkArgument(!walEdit.isReplay() || origLogSeqNum != SequenceId.NO_SEQUENCE_ID,
      "Invalid replay sequence Id for replay WALEdit!");
    // Using default cluster id, as this can only happen in the originating cluster.
    // A slave cluster receives the final value (not the delta) as a Put. We use HLogKey
    // here instead of WALKeyImpl directly to support legacy coprocessors.
    WALKeyImpl walKey = walEdit.isReplay()
      ? new WALKeyImpl(this.getRegionInfo().getEncodedNameAsBytes(),
        this.htableDescriptor.getTableName(), SequenceId.NO_SEQUENCE_ID, now, clusterIds,
        nonceGroup, nonce, mvcc)
      : new WALKeyImpl(this.getRegionInfo().getEncodedNameAsBytes(),
        this.htableDescriptor.getTableName(), SequenceId.NO_SEQUENCE_ID, now, clusterIds,
        nonceGroup, nonce, mvcc, this.getReplicationScope());
    if (walEdit.isReplay()) {
      walKey.setOrigLogSeqNum(origLogSeqNum);
    }
    // don't call the coproc hook for writes to the WAL caused by
    // system lifecycle events like flushes or compactions
    if (this.coprocessorHost != null && !walEdit.isMetaEdit()) {
      this.coprocessorHost.preWALAppend(walKey, walEdit);
    }
    WriteEntry writeEntry = null;
    try {
      long txid = this.wal.appendData(this.getRegionInfo(), walKey, walEdit);
      // Call sync on our edit.
      if (txid != 0) {
        sync(txid, durability);
      }
      writeEntry = walKey.getWriteEntry();
    } catch (IOException ioe) {
      if (walKey != null && walKey.getWriteEntry() != null) {
        mvcc.complete(walKey.getWriteEntry());
      }

      /**
       * If {@link WAL#sync} get a timeout exception, the only correct way is to abort the region
       * server, as the design of {@link WAL#sync}, is to succeed or die, there is no 'failure'. It
       * is usually not a big deal is because we set a very large default value(5 minutes) for
       * {@link AbstractFSWAL#WAL_SYNC_TIMEOUT_MS}, usually the WAL system will abort the region
       * server if it can not finish the sync within 5 minutes.
       */
      if (ioe instanceof WALSyncTimeoutIOException) {
        if (rsServices != null) {
          rsServices.abort("WAL sync timeout,forcing server shutdown", ioe);
        }
      }
      throw ioe;
    }
    return writeEntry;
  }
```

`WAL` 的 sync 由 `HRegion.sync` 按 durability 分流：meta Region 总是 `wal.sync(txid)`；普通 Region 的 `USE_DEFAULT` 看表/Region 的 `regionDurability`，`SKIP_WAL`/`ASYNC_WAL` 不做 sync，`SYNC_WAL` 调 `wal.sync(txid, false)`，`FSYNC_WAL` 调 `wal.sync(txid, true)`：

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

`Durability` 的五种取值决定了客户端返回前的持久化强度：

| Durability | 含义 | HBase 2.6.7 的落点 |
|---|---|---|
| `USE_DEFAULT` | 用表的 durability；表也用默认时用 HBase 全局默认 | 表默认 `USE_DEFAULT`；Region 计算 `regionDurability` |
| `SKIP_WAL` | 不写 WAL | 只写 MemStore，`recordMutationWithoutWal` 记账 |
| `ASYNC_WAL` | 写 WAL 但不同步 | `HRegion.sync` 直接跳过；进程崩溃可能丢未 sync 的写 |
| `SYNC_WAL` | 同步写 WAL，flush 到文件系统实现（HDFS pipeline 的 hflush） | `wal.sync(txid, false)` |
| `FSYNC_WAL` | 同步写 WAL 并强制落盘（HDFS hsync） | `wal.sync(txid, true)` |

`regionDurability` 在 HRegion 构造时由 `hbase.wal.hsync`（默认 false）决定：false → `SYNC_WAL`，true → `FSYNC_WAL`；显式建表/请求的 durability 优先级更高。**默认语义是 hflush 到 HDFS pipeline，不是每个 Put 都 hsync 到 DataNode 磁盘**；要更强持久性需设置 `hbase.wal.hsync=true` 或请求 `FSYNC_WAL`，代价是同步延迟。

`hbase.regionserver.wal.sync.timeout` 默认 5 分钟（`AbstractFSWAL.DEFAULT_WAL_SYNC_TIMEOUT_MS=300000`）。`doWALAppend` 的注释写明 WAL sync 的设计是"succeed or die"：遇到 `WALSyncTimeoutIOException` 时 RegionServer 会 `abort`，不能把 sync 失败当作可重试的普通错误继续服务。`FSHLog` 的 SyncRunner 会把等待中的多个 `SyncFuture` 合并成一次 `writer.sync(sf.isForceSync())`，这也是高并发下"一次 Put 的 sync 可能搭上其他 Put 的 sync"的原因：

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

`DefaultMemStore` 的类注释说明了核心模型：写入先进入 `active` MutableSegment；flush 时把当前 active 移入 `snapshot`（ImmutableSegment）并重建新的 active；在 flusher 报告成功前，读要同时看新 active 和旧 snapshot；flush 完成后才清掉 snapshot：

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

`AbstractMemStore` 的 `doAddOrUpsert` 在每次写入时先 `preUpdate` 检查当前 active 是否需要切换，再执行 `doAdd`（普通 Put/Delete）或 `doUpsert`（Increment/Append 等 delta），最后 `postUpdate`。HStore 会在外层持 `storeEngine.readLock()`，所以 `MemStore.add` 本身不需要再加锁：

```java
  private void doAddOrUpsert(Cell cell, long readpoint, MemStoreSizing memstoreSizing,
    boolean doAdd) {
    MutableSegment currentActive;
    boolean succ = false;
    while (!succ) {
      currentActive = getActive();
      succ = preUpdate(currentActive, cell, memstoreSizing);
      if (succ) {
        if (doAdd) {
          doAdd(currentActive, cell, memstoreSizing);
        } else {
          doUpsert(currentActive, cell, readpoint, memstoreSizing);
        }
        postUpdate(currentActive);
      }
    }
  }
```

`HRegion.applyToMemStore` 负责分发到具体 HStore：普通写走 `store.add(cells, memstoreSizing)`；delta 且列族 `maxVersions=1` 时走 `store.upsert`。`HStore` 再调用 `memstore.add`，并把 `storeEngine` 的读锁包在外面：

```java
  private void applyToMemStore(HStore store, List<Cell> cells, boolean delta,
    MemStoreSizing memstoreAccounting) {
    // Any change in how we update Store/MemStore needs to also be done in other applyToMemStore!!!!
    boolean upsert = delta && store.getColumnFamilyDescriptor().getMaxVersions() == 1;
    if (upsert) {
      store.upsert(cells, getSmallestReadPoint(), memstoreAccounting);
    } else {
      store.add(cells, memstoreAccounting);
    }
  }
```

MemStore 的容量计量不是只有 Cell 原始字节，还包括堆内存/off-heap 开销（`MemStoreSize` 的 data/heap/offHeap 三项），所以后面 `isFlushSize` 比较的是 heap + offHeap，而不是简单的 dataSize。

### 3.4 写入批次：WALEdit 按 nonce 分组

`BatchOperation.buildWALEdits` 遍历一个 mini-batch，`SKIP_WAL` 的 mutation 直接跳过并记录 `recordMutationWithoutWal`；同一 nonce 的多个改动共用一个 `WALEdit`，coprocessor 产生的额外 WALEdit 也合并进去：

```java
    /**
     * Builds separate WALEdit per nonce by applying input mutations. If WALEdits from CP are
     * present, they are merged to result WALEdit.
     */
    public List<Pair<NonceKey, WALEdit>>
      buildWALEdits(final MiniBatchOperationInProgress<Mutation> miniBatchOp) throws IOException {
      List<Pair<NonceKey, WALEdit>> walEdits = new ArrayList<>();

      visitBatchOperations(true, nextIndexToProcess + miniBatchOp.size(), new Visitor() {
        private Pair<NonceKey, WALEdit> curWALEditForNonce;

        @Override
        public boolean visit(int index) throws IOException {
          Mutation m = getMutation(index);
          // we use durability of the original mutation for the mutation passed by CP.
          if (region.getEffectiveDurability(m.getDurability()) == Durability.SKIP_WAL) {
            region.recordMutationWithoutWal(m.getFamilyCellMap());
            return true;
          }

          // the batch may contain multiple nonce keys (replay case). If so, write WALEdit for each.
          // Given how nonce keys are originally written, these should be contiguous.
          // They don't have to be, it will still work, just write more WALEdits than needed.
          long nonceGroup = getNonceGroup(index);
          long nonce = getNonce(index);
          if (
            curWALEditForNonce == null
              || curWALEditForNonce.getFirst().getNonceGroup() != nonceGroup
              || curWALEditForNonce.getFirst().getNonce() != nonce
          ) {
            curWALEditForNonce = new Pair<>(new NonceKey(nonceGroup, nonce),
              new WALEdit(miniBatchOp.getCellCount(), isInReplay()));
            walEdits.add(curWALEditForNonce);
          }
          WALEdit walEdit = curWALEditForNonce.getSecond();

          // Add WAL edits from CPs.
          WALEdit fromCP = walEditsFromCoprocessors[index];
          if (fromCP != null) {
            for (Cell cell : fromCP.getCells()) {
              walEdit.add(cell);
            }
          }
          walEdit.add(familyCellMaps[index]);

          return true;
        }
      });
      return walEdits;
    }
```

`MutationBatchOperation` 还规定一个 batch 只能有一个 nonce（`walEdits.size() > 1` 会抛 `IOException`）。这也解释了为什么 RPC 批处理里多个 Put 可以共享一次 WAL append：它们在同一 mini-batch 里被组装进一个 WALEdit，但行锁仍是按 row 获取的；原子性由行锁 + WALEdit + MVCC 的边界共同决定，跨行操作（如 `RowMutations`、`checkAndMutate`）才需要显式 atomic 语义，普通 multi-put 不是跨行 ACID。

---

## 四、关键流程走读

### 4.1 RPC → Region：从 `put` 到 mini-batch

`RSRpcServices.put` 把 protobuf `MutationProto` 转成 `Put`，做 cell size/quota 检查后调用 `region.put(put)`：

```java
  private void put(HRegion region, OperationQuota quota, MutationProto mutation,
    CellScanner cellScanner, ActivePolicyEnforcement spaceQuota) throws IOException {
    long before = EnvironmentEdgeManager.currentTime();
    Put put = ProtobufUtil.toPut(mutation, cellScanner);
    checkCellSizeLimit(region, put);
    spaceQuota.getPolicyEnforcement(region).check(put);
    quota.addMutation(put);
    region.put(put);

    MetricsRegionServer metricsRegionServer = regionServer.getMetrics();
    if (metricsRegionServer != null) {
      long after = EnvironmentEdgeManager.currentTime();
      metricsRegionServer.updatePut(region, after - before);
    }
```

`HRegion.put` 做只读检查、资源检查和 Region 读锁，然后进入 `mutate → batchMutate`：

```java
  public void put(Put put) throws IOException {
    TraceUtil.trace(() -> {
      checkReadOnly();

      // Do a rough check that we have resources to accept a write. The check is
      // 'rough' in that between the resource check and the call to obtain a
      // read lock, resources may run out. For now, the thought is that this
      // will be extremely rare; we'll deal with it when it happens.
      checkResources();
      startRegionOperation(Operation.PUT);
      try {
        // All edits for the given row (across all column families) must happen atomically.
        return mutate(put);
      } finally {
        closeRegionOperation(Operation.PUT);
      }
    }, () -> createRegionSpan("Region.put"));
  }
```

`batchMutate` 以 `while (!batchOp.isDone())` 循环处理多个 mini-batch；每个 mini-batch 完成后都会 `requestFlushIfNeeded()`，这就是"写请求路径自己触发 flush 检查"的位置：

```java
  private OperationStatus[] batchMutate(BatchOperation<?> batchOp) throws IOException {
    boolean initialized = false;
    batchOp.startRegionOperation();
    try {
      while (!batchOp.isDone()) {
        if (!batchOp.isInReplay()) {
          checkReadOnly();
        }
        checkResources();

        if (!initialized) {
          this.writeRequestsCount.add(batchOp.size());
          // validate and prepare batch for write, for MutationBatchOperation it also calls CP
          // prePut()/preDelete()/preIncrement()/preAppend() hooks
          batchOp.checkAndPrepare();
          initialized = true;
        }
        doMiniBatchMutate(batchOp);
        requestFlushIfNeeded();
      }
    } finally {
      if (rsServices != null && rsServices.getMetrics() != null) {
        rsServices.getMetrics().updateWriteQueryMeter(this, batchOp.size());
      }
      batchOp.closeRegionOperation();
    }
    return batchOp.retCodeDetails;
  }
```

`doMiniBatchMutate` 是整条链路的核心 6 步。STEP 1 先锁住能拿到的行并构建 mini-batch；STEP 2 在拿到行锁后写时间戳/准备 delta 和 CP hook；STEP 3 构建 WALEdit；STEP 4 append + sync；STEP 5 写 MemStore；STEP 6 完成 MVCC：

```java
  private void doMiniBatchMutate(BatchOperation<?> batchOp) throws IOException {
    boolean success = false;
    WALEdit walEdit = null;
    WriteEntry writeEntry = null;
    boolean locked = false;
    // We try to set up a batch in the range [batchOp.nextIndexToProcess,lastIndexExclusive)
    MiniBatchOperationInProgress<Mutation> miniBatchOp = null;
    /** Keep track of the locks we hold so we can release them in finally clause */
    List<RowLock> acquiredRowLocks = Lists.newArrayListWithCapacity(batchOp.size());

    // Check for thread interrupt status in case we have been signaled from
    // #interruptRegionOperation.
    checkInterrupt();

    try {
      // STEP 1. Try to acquire as many locks as we can and build mini-batch of operations with
      // locked rows
      miniBatchOp = batchOp.lockRowsAndBuildMiniBatch(acquiredRowLocks);

      // We've now grabbed as many mutations off the list as we can
      // Ensure we acquire at least one.
      if (miniBatchOp.getReadyToWriteCount() <= 0) {
        // Nothing to put/delete/increment/append -- an exception in the above such as
        // NoSuchColumnFamily?
        return;
      }

      // Check for thread interrupt status in case we have been signaled from
      // #interruptRegionOperation. Do it before we take the lock and disable interrupts for
      // the WAL append.
      checkInterrupt();

      lock(this.updatesLock.readLock(), miniBatchOp.getReadyToWriteCount());
      locked = true;

      // From this point until memstore update this operation should not be interrupted.
      disableInterrupts();

      // STEP 2. Update mini batch of all operations in progress with LATEST_TIMESTAMP timestamp
      // We should record the timestamp only after we have acquired the rowLock,
      // otherwise, newer puts/deletes/increment/append are not guaranteed to have a newer
      // timestamp

      long now = EnvironmentEdgeManager.currentTime();
      batchOp.prepareMiniBatchOperations(miniBatchOp, now, acquiredRowLocks);

```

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

前 3 步的锁层级是：`acquiredRowLocks` 行级锁（保证同一行并发写的原子性）+ `updatesLock.readLock()` Region 级更新锁（保护 flush 在 `updatesLock.writeLock()` 下做 snapshot 时不会漏写/重写）；WAL append 期间 `disableInterrupts()`，避免在 WAL 关键区被中断造成不一致。接着 STEP 4–6 完成 WAL append+sync、写 MemStore 和 MVCC complete，异常路径在 `finally` 中 `mvcc.complete(writeEntry)`、释放行锁与 updates 锁。

### 4.2 WAL append 与 sync：顺序、txid 与 group commit

`doWALAppend` 创建 `WALKeyImpl`（带编码 Region 名、表名、timestamp、clusterIds、nonce、mvcc），调用 `wal.appendData` 得到 txid；若 txid 非 0，再按 durability 调 `sync(txid, durability)`；最后从 WALKey 取回 `WriteEntry`：

- `wal.appendData` 内部实际执行 `stampSequenceIdAndPublishToRingBuffer`：`mvcc.begin` 分配写编号 → `FSWALEntry` → `stampRegionSequenceId` 把写编号写入每个 Cell 的 sequenceId 和 `WALKeyImpl.writeEntry` → 放入异步 WAL 队列/ring buffer。
- `sync` 在 FSHLog 中发布 `SyncFuture` 并阻塞等待 SyncRunner 调用 `writer.sync(forceSync)`；AsyncFSWAL 则在 `waitingConsumePayloads` 队列里放入 future，由消费线程完成 `writer.sync`/`flush`。多个线程可以合并成一次底层 sync（group commit）。
- 如果 `txid == 0`，sync 被跳过（`HRegion.sync` 中只有 `txid != 0` 才调用）；这与 `SKIP_WAL`/无 WAL 时的路径一致。

### 4.3 写入 MemStore 与 MVCC complete

STEP 5 的 `writeMiniBatchOperationsToMemStore` 会遍历 mini-batch：对 replay 或 `SKIP_WAL` 的 mutation，因为 WAL 路径没有替它们 stamp sequenceId，要由 `region.updateSequenceId` 补写；然后 `applyFamilyMapToMemStore` 逐个列族写入。若前面没有产生 `writeEntry`（例如 `SKIP_WAL`），`MutationBatchOperation` 会在此处 `mvcc.begin()` 自己创建一个：

```java
    @Override
    public WriteEntry writeMiniBatchOperationsToMemStore(
      final MiniBatchOperationInProgress<Mutation> miniBatchOp, @Nullable WriteEntry writeEntry)
      throws IOException {
      if (writeEntry == null) {
        writeEntry = region.mvcc.begin();
      }
      super.writeMiniBatchOperationsToMemStore(miniBatchOp, writeEntry.getWriteNumber());
      return writeEntry;
    }

    @Override
    public void completeMiniBatchOperations(
      final MiniBatchOperationInProgress<Mutation> miniBatchOp, final WriteEntry writeEntry)
      throws IOException {
      // TODO: can it be done after completing mvcc?
      // calling the post CP hook for batch mutation
      if (region.coprocessorHost != null) {
        region.coprocessorHost.postBatchMutate(miniBatchOp);
      }
      super.completeMiniBatchOperations(miniBatchOp, writeEntry);

      if (nonce != HConstants.NO_NONCE) {
        if (region.rsServices != null && region.rsServices.getNonceManager() != null) {
          region.rsServices.getNonceManager().addMvccToOperationContext(nonceGroup, nonce,
            writeEntry.getWriteNumber());
        }
      }
    }
```

`applyFamilyMapToMemStore` 的底层循环最终调用 `region.applyToMemStore(store, cells, false, accounting)`；普通 Put 走 `store.add`，delta 走 `upsert`。`AbstractMemStore` 的 active segment 切换在 `preUpdate` 中完成；`MemStoreSizing` 会把本次写入的 data/heap/offHeap 计数返回给 Region 的 `memStoreSizing`，供 `isFlushSize` 和全局 MemStore 统计使用。

STEP 6 的 `completeMiniBatchOperations`（在 `MutationBatchOperation` 中先跑 `postBatchMutate` CP hook，再调父类）最终 `region.mvcc.completeAndWait(writeEntry)`：**写编号提交，读点推进，其他读线程能看到这次写**。因此一次 Put 的可见性边界是"WAL sync 完成（按 durability）+ MemStore 写入完成 + MVCC complete"，而不是 HFile 落盘。

### 4.4 flush：从 requestFlush 到 HFile commit

**触发 1：单 Region 超过 flush size。** `batchMutate` 每个 mini-batch 末尾调用 `requestFlushIfNeeded`，`isFlushSize` 比较 `heap + offHeap > getMemStoreFlushSize()`；默认表 `memstoreFlushSize` 是 128MB（`hbase.hregion.memstore.flush.size=134217728`，表描述符可覆盖）。满足后 `requestFlush0` 只在 `writestate.flushRequested=false` 时向 `FlushRequester` 提交一次请求，避免每个写线程重复排队：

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

`MemStoreFlusher` 的队列是 `DelayQueue`，请求会先经过 `regionsInQueue` 去重；在 `flushRegion` 中若 `store` 文件太多（默认 `hbase.hstore.blockingStoreFiles=16`），会先把 flush 延迟（最长 `hbase.hstore.blockingWaitTime=90000ms`），同时请求 compaction/split 清理文件，避免 flush 和 compaction 互相打架：

```java
  private boolean flushRegion(HRegion region, boolean emergencyFlush, List<byte[]> families,
    FlushLifeCycleTracker tracker) {
    synchronized (this.regionsInQueue) {
      FlushRegionEntry fqe = this.regionsInQueue.remove(region);
      // Use the start time of the FlushRegionEntry if available
      if (fqe != null && emergencyFlush) {
        // Need to remove from region from delay queue. When NOT an
        // emergencyFlush, then item was removed via a flushQueue.poll.
        flushQueue.remove(fqe);
      }
    }

    tracker.beforeExecution();
    lock.readLock().lock();
    final CompactSplit compactSplitThread = server.getCompactSplitThread();
    try {
      notifyFlushRequest(region, emergencyFlush);
      FlushResult flushResult = region.flushcache(families, false, tracker);
      boolean shouldCompact = flushResult.isCompactionNeeded();
      // We just want to check the size
      boolean shouldSplit = region.checkSplit().isPresent();
      if (shouldSplit) {
        compactSplitThread.requestSplit(region);
      } else if (shouldCompact) {
        compactSplitThread.requestSystemCompaction(region, Thread.currentThread().getName());
      }
```

**触发 2：全局 MemStore 压力。** `hbase.regionserver.global.memstore.size` 实际默认 40% 堆（`hbase-default.xml` 描述，`MemorySizeUtil` 计算），低水位默认是其 95%（旧配置 `hbase.regionserver.global.memstore.lowerLimit` 兼容）；`RegionServerAccounting` 超过高水位时 `MemStoreFlusher` 会选取 MemStore 最大的可 flush Region（优先不阻塞、StoreFile 不过多的），持续 flush 直到低于低水位；`HRegion.checkResources` 在 Region 自身 MemStore 超过 `blockingMemStoreSize = memstoreFlushSize * block.multiplier`（默认 4×128MB=512MB）时会抛 `RegionTooBusyException` 并触发 flush。

**触发 3：周期性 flush。** `HRegionServer` 的 `PeriodicMemStoreFlusher` 按 `hbase.regionserver.flush.check.period` 检查各 Region 的 `shouldFlush`：未 flush 的编辑数超过 `hbase.regionserver.flush.per.changes`（默认 30,000,000）或最早的编辑已超过 `hbase.regionserver.optionalcacheflushinterval`（默认 3600000ms=1h；系统表 300000ms=5min）。命中后不会立刻排队，而是加 0 到 300 秒的随机延迟再 `requestDelayedFlush`，避免一批 Region 同时 flush 冲垮 HDFS。

真正执行 flush 时，`HRegion.flushcache` 先拿区域读锁，检查 `writestate.flushing` 防并发，按 `families` 或 `FlushPolicy` 选择要 flush 的 Store，再进入 `internalFlushcache`：

```java
      synchronized (writestate) {
        if (!writestate.flushing && writestate.writesEnabled) {
          this.writestate.flushing = true;
        } else {
          String msg = "NOT flushing " + this + " as "
            + (writestate.flushing ? "already flushing" : "writes are not enabled");
          LOG.debug(msg);
          status.abort(msg);
          flushed = false;
          return new FlushResultImpl(FlushResult.Result.CANNOT_FLUSH, msg, false);
        }
      }

      try {
        // The reason that we do not always use flushPolicy is, when the flush is
        // caused by logRoller, we should select stores which must be flushed
        // rather than could be flushed.
        Collection<HStore> specificStoresToFlush = null;
        if (families != null) {
          specificStoresToFlush = getSpecificStores(families);
        } else {
          specificStoresToFlush = flushPolicy.selectStoresToFlush();
        }
        FlushResultImpl fs =
          internalFlushcache(specificStoresToFlush, status, writeFlushRequestWalMarker, tracker);

        if (coprocessorHost != null) {
          status.setStatus("Running post-flush coprocessor hooks");
          coprocessorHost.postFlush(tracker);
        }

        if (fs.isFlushSucceeded()) {
          flushesQueued.reset();
        }

        status.markComplete("Flush successful " + fs.toString());
        return fs;
      } finally {
        synchronized (writestate) {
          writestate.flushing = false;
          this.writestate.flushRequested = false;
          writestate.notifyAll();
        }
      }
```

`internalPrepareFlushCache` 是"准备快照"阶段：拿 `updatesLock.writeLock()` 暂时挡住新写；调用 `wal.startCacheFlush(encodedName, family→seq)` 取得每个列族最早未 flush 的 sequenceId，计算本次 flush 的 `flushedSeqId`；写 WAL `START_FLUSH` 标记（不立即 sync）；然后对每个 Store 调 `StoreFlushContext.prepare()` → `memstore.snapshot()` 切出不可变快照并重置 active；释放 updates 写锁后执行 `wal.sync()` 确保 START_FLUSH 及之前的编辑都持久：

```java
    status.setStatus("Obtaining lock to block concurrent updates");
    // block waiting for the lock for internal flush
    this.updatesLock.writeLock().lock();
    status.setStatus("Preparing flush snapshotting stores in " + getRegionInfo().getEncodedName());
    MemStoreSizing totalSizeOfFlushableStores = new NonThreadSafeMemStoreSizing();

    Map<byte[], Long> flushedFamilyNamesToSeq = new HashMap<>();
    for (HStore store : storesToFlush) {
      flushedFamilyNamesToSeq.put(store.getColumnFamilyDescriptor().getName(),
        store.preFlushSeqIDEstimation());
    }

    TreeMap<byte[], StoreFlushContext> storeFlushCtxs = new TreeMap<>(Bytes.BYTES_COMPARATOR);
    TreeMap<byte[], List<Path>> committedFiles = new TreeMap<>(Bytes.BYTES_COMPARATOR);
    TreeMap<byte[], MemStoreSize> storeFlushableSize = new TreeMap<>(Bytes.BYTES_COMPARATOR);
    // The sequence id of this flush operation which is used to log FlushMarker and pass to
    // createFlushContext to use as the store file's sequence id. It can be in advance of edits
    // still in the memstore, edits that are in other column families yet to be flushed.
    long flushOpSeqId = HConstants.NO_SEQNUM;
    // The max flushed sequence id after this flush operation completes. All edits in memstore
    // will be in advance of this sequence id.
    long flushedSeqId = HConstants.NO_SEQNUM;
    byte[] encodedRegionName = getRegionInfo().getEncodedNameAsBytes();
    try {
      if (wal != null) {
        Long earliestUnflushedSequenceIdForTheRegion =
          wal.startCacheFlush(encodedRegionName, flushedFamilyNamesToSeq);
        if (earliestUnflushedSequenceIdForTheRegion == null) {
          // This should never happen. This is how startCacheFlush signals flush cannot proceed.
          String msg = this.getRegionInfo().getEncodedName() + " flush aborted; WAL closing.";
          status.setStatus(msg);
          return new PrepareFlushResult(
            new FlushResultImpl(FlushResult.Result.CANNOT_FLUSH, msg, false), myseqid);
        }
        flushOpSeqId = getNextSequenceId(wal);
        // Back up 1, minus 1 from oldest sequence id in memstore to get last 'flushed' edit
        flushedSeqId = earliestUnflushedSequenceIdForTheRegion.longValue() == HConstants.NO_SEQNUM
          ? flushOpSeqId
          : earliestUnflushedSequenceIdForTheRegion.longValue() - 1;
      } else {
        // use the provided sequence Id as WAL is not being used for this flush.
        flushedSeqId = flushOpSeqId = myseqid;
      }

```

然后为每个 Store 创建 flush context、写 `START_FLUSH` 标记、执行 `memstore.snapshot()`，最后释放 updates 写锁并同步 WAL：

```java
      for (HStore s : storesToFlush) {
        storeFlushCtxs.put(s.getColumnFamilyDescriptor().getName(),
          s.createFlushContext(flushOpSeqId, tracker));
        // for writing stores to WAL
        committedFiles.put(s.getColumnFamilyDescriptor().getName(), null);
      }

      // write the snapshot start to WAL
      if (wal != null && !writestate.readOnly) {
        FlushDescriptor desc = ProtobufUtil.toFlushDescriptor(FlushAction.START_FLUSH,
          getRegionInfo(), flushOpSeqId, committedFiles);
        // No sync. Sync is below where no updates lock and we do FlushAction.COMMIT_FLUSH
        WALUtil.writeFlushMarker(wal, this.getReplicationScope(), getRegionInfo(), desc, false,
          mvcc);
      }

      // Prepare flush (take a snapshot)
      storeFlushCtxs.forEach((name, flush) -> {
        MemStoreSize snapshotSize = flush.prepare();
        totalSizeOfFlushableStores.incMemStoreSize(snapshotSize);
        storeFlushableSize.put(name, snapshotSize);
      });
    } catch (IOException ex) {
      doAbortFlushToWAL(wal, flushOpSeqId, committedFiles);
      throw ex;
    } finally {
      this.updatesLock.writeLock().unlock();
    }
    String s = "Finished memstore snapshotting " + this + ", syncing WAL and waiting on mvcc, "
      + "flushsize=" + totalSizeOfFlushableStores;
    status.setStatus(s);
    doSyncOfUnflushedWALChanges(wal, getRegionInfo());
    return new PrepareFlushResult(storeFlushCtxs, committedFiles, storeFlushableSize, startTime,
      flushOpSeqId, flushedSeqId, totalSizeOfFlushableStores);
```

快照切出后，新写继续进入新的 active segment，但读仍需看到快照；`HStore` 的实现把快照放进 `snapshot` 字段，直到 commit 成功才用 `clearSnapshot` 清除。接下来 `internalFlushCacheAndCommit` 对每个 Store 调 `flushCache`，把 snapshot 用 `StoreFlusher` 写为临时 HFile：

```java
  @Override
  public List<Path> flushSnapshot(MemStoreSnapshot snapshot, long cacheFlushId,
    MonitoredTask status, ThroughputController throughputController, FlushLifeCycleTracker tracker,
    Consumer<Path> writerCreationTracker) throws IOException {
    ArrayList<Path> result = new ArrayList<>();
    int cellsCount = snapshot.getCellsCount();
    if (cellsCount == 0) return result; // don't flush if there are no entries

    // Use a store scanner to find which rows to flush.
    InternalScanner scanner = createScanner(snapshot.getScanners(), tracker);
    StoreFileWriter writer;
    try {
      // TODO: We can fail in the below block before we complete adding this flush to
      // list of store files. Add cleanup of anything put on filesystem if we fail.
      synchronized (flushLock) {
        status.setStatus("Flushing " + store + ": creating writer");
        // Write the map out to the disk
        writer = createWriter(snapshot, false, writerCreationTracker);
        IOException e = null;
        try {
          performFlush(scanner, writer, throughputController);
        } catch (IOException ioe) {
          e = ioe;
          // throw the exception out
          throw ioe;
        } finally {
          if (e != null) {
            writer.close();
          } else {
            finalizeWriter(writer, cacheFlushId, status);
          }
        }
      }
    } finally {
      scanner.close();
    }
    LOG.info("Flushed memstore data size={} at sequenceid={} (bloomFilter={}), to={}",
      StringUtils.byteDesc(snapshot.getDataSize()), cacheFlushId, writer.hasGeneralBloom(),
      writer.getPath());
    result.add(writer.getPath());
    return result;
```

写完临时 HFile 后逐个 `commit`：`StoreEngine.commitStoreFiles(tempFiles, false, false)` 把文件挂进 Store 的 HFile 列表，`completeFlush` 把 snapshot 从 MemStore 清掉；随后写 WAL `COMMIT_FLUSH` 标记（这次 `writeFlushMarker` 的 `sync` 参数为 true），最后 `wal.completeCacheFlush(encodedName, flushedSeqId)` 允许 WAL 清理已被 flush 覆盖的日志，并更新 `maxFlushedSeqId`/`lastFlushOpSeqId`：

```java
      for (Map.Entry<byte[], StoreFlushContext> flushEntry : storeFlushCtxs.entrySet()) {
        StoreFlushContext sfc = flushEntry.getValue();
        boolean needsCompaction = sfc.commit(status);
        if (needsCompaction) {
          compactionRequested = true;
        }
        byte[] storeName = flushEntry.getKey();
        List<Path> storeCommittedFiles = sfc.getCommittedFiles();
        committedFiles.put(storeName, storeCommittedFiles);
        // Flush committed no files, indicating flush is empty or flush was canceled
        if (storeCommittedFiles == null || storeCommittedFiles.isEmpty()) {
          MemStoreSize storeFlushableSize = prepareResult.storeFlushableSize.get(storeName);
          prepareResult.totalFlushableSize.decMemStoreSize(storeFlushableSize);
        }
        flushedOutputFileSize += sfc.getOutputFileSize();
      }
      storeFlushCtxs.clear();

      // Set down the memstore size by amount of flush.
      MemStoreSize mss = prepareResult.totalFlushableSize.getMemStoreSize();
      this.decrMemStoreSize(mss);

      // Increase the size of this Region for the purposes of quota. Noop if quotas are disabled.
      // During startup, quota manager may not be initialized yet.
      if (rsServices != null) {
        RegionServerSpaceQuotaManager quotaManager = rsServices.getRegionServerSpaceQuotaManager();
        if (quotaManager != null) {
          quotaManager.getRegionSizeStore().incrementRegionSize(this.getRegionInfo(),
            flushedOutputFileSize);
        }
      }

      if (wal != null) {
        // write flush marker to WAL. If fail, we should throw DroppedSnapshotException
        FlushDescriptor desc = ProtobufUtil.toFlushDescriptor(FlushAction.COMMIT_FLUSH,
          getRegionInfo(), flushOpSeqId, committedFiles);
        WALUtil.writeFlushMarker(wal, this.getReplicationScope(), getRegionInfo(), desc, true,
          mvcc);
      }
```

如果临时 HFile 写入或 HFile commit 失败，`internalFlushCacheAndCommit` 会写 WAL `ABORT_FLUSH`、`wal.abortCacheFlush`，并抛 `DroppedSnapshotException`；`MemStoreFlusher.flushRegion` 捕获后直接 `server.abort("Replay of WAL required...")`。这是保护逻辑：snapshot 还在内存中但 WAL 已被标记为不需要时，不能继续带着不完整状态服务；abort 后 RegionServer 重启，由 WAL 重放恢复。

---

## 五、设计取舍

- **WAL 先于 MemStore，且 append 与 sync 分离**：append 只负责分配 sequenceId 和排队，sync 才等 HDFS 持久化；这让多个并发写可以共享一次 sync（group commit），但也意味着"append 返回"不等于"可恢复"，必须看 durability 和 sync 结果。`WAL.sync` 失败/超时的设计是 abort 而不是继续重试，因为 MVCC 与 WAL 的序号一旦分叉就无法安全继续。
- **MemStore 的 active/snapshot 双缓冲**：snapshot 期间新写继续进入新 active，不必停写等 HFile；代价是读要合并多个 segment、内存峰值同时包含 active 与 flush 中 snapshot，且 flush 与 compaction 可能互相拖慢（StoreFile 过多时 flush 会被延迟）。`updatesLock` 写锁只用于"切快照"这一小段，flush I/O 在锁外做，这是写延迟可控的关键。
- **128MB / 4×128MB / 40% heap 三层阈值**：128MB 是"想 flush"的软线，4×128MB 是"Region 太忙就拒绝"的硬线，40% heap 是"整个 RS 该挑最大 Region 刷"的全局线。阈值太低会 flush 频繁、小 HFile 多、compaction 压力大；太高则内存峰值大、full GC/长时间 flush 风险高。`requestFlushIfNeeded` 在每个 mini-batch 后检查，但没有把 flush 做成同步步骤；这是在延迟与稳定性之间折中。
- **周期性 flush 的随机延迟**：`PeriodicMemStoreFlusher` 发现很多 Region 同时老化时，给每个 Region 0–300 秒随机延迟，牺牲一点 WAL 回收速度，换取 HDFS 写入平滑；否则集中 flush 会造成磁盘 I/O 尖峰。
- **flush 失败直接 abort RegionServer**：单 Region 继续服务会让"已 flush 但未 commit"的 HFile、MemStore snapshot 和 WAL 状态不一致；abort + WAL replay 虽然恢复慢，但保证一致性。HBase 把 flush 视为"必须成功或换一个干净的进程重来"的操作，这也是 `DroppedSnapshotException` 名字的由来。
- **WAL 共享 vs 隔离**：默认一个 RegionServer 的多个 Region 共享 WAL provider 的 WAL，写入吞吐更高、sync future 可合并；`hbase:meta` 单独用 meta provider，避免用户 Region 的 WAL 压力拖累 meta。`hbase.wal.provider=multiwal` 可按 Region 分组，代价是更多 WAL 文件与 sync 并行度；默认的 AsyncFSWAL 与 FSHLog 在 pipeline 实现上不同（H5 恢复时同一套 WAL 内容/Marker 仍可重放）。

---

## 六、生产视角

### 6.1 默认值与配置速查（HBase 2.6.7）

```properties
# hbase-default.xml / HConstants / WALFactory 默认值（节选）
hbase.hregion.memstore.flush.size=134217728
hbase.hregion.memstore.block.multiplier=4
hbase.regionserver.global.memstore.size=0.4
hbase.regionserver.global.memstore.size.lower.limit=0.95
hbase.regionserver.optionalcacheflushinterval=3600000
hbase.regionserver.flush.per.changes=30000000
hbase.wal.provider=default
hbase.wal.hsync=false
hbase.regionserver.wal.sync.timeout=300000
hbase.regionserver.logroll.period=3600000
```

| 配置/常量 | 默认值 | 作用/注意 |
|---|---|---|
| `hbase.hregion.memstore.flush.size` | 128MB（134217728） | Region 级 flush 请求线；表描述符 `MEMSTORE_FLUSHSIZE` 可覆盖；多 CF 时 `FlushAllLargeStoresPolicy` 按 Store 选择 |
| `hbase.hregion.memstore.block.multiplier` | 4 | Region 自身 MemStore 超过 4×flush size（默认 512MB）时 `checkResources` 抛 `RegionTooBusyException` 并触发 flush |
| `hbase.regionserver.global.memstore.size` / `.lower.limit` | 0.4 / 0.95 | RS 全局 MemStore 上限（堆的 40%）；超过高水位刷最大 Region，直到低于低水位（0.95×上限） |
| `hbase.regionserver.optionalcacheflushinterval` | 3600000ms（1h；系统表 300000ms） | 周期性 flush 的最老编辑时间阈值；配合 `PeriodicMemStoreFlusher` 随机延迟最多 300s |
| `hbase.regionserver.flush.per.changes` | 30000000 | 未 flush 的编辑数量阈值；超过也触发周期性检查 |
| `hbase.wal.provider` | `default` | 默认 `AsyncFSWALProvider`；`filesystem`→`FSHLogProvider`；`multiwal`→`RegionGroupingProvider`；asyncfs 不支持时 default 会回退 FSHLog |
| `hbase.wal.hsync` | `false` | false 时表/USE_DEFAULT 的 Region durability 是 `SYNC_WAL`（hflush）；true→`FSYNC_WAL`（hsync） |
| `hbase.regionserver.wal.sync.timeout` | 300000ms（5 分钟） | 旧键 `hbase.regionserver.hlog.sync.timeout` 仍兼容；超时 `WALSyncTimeoutIOException` → abort RS |
| `hbase.regionserver.logroll.period` | 3600000ms | WAL 滚动周期；另有慢 sync/低副本等触发原因，旧 WAL 要等所有 Region flush 覆盖后才能清理 |
| `hbase.hstore.blockingStoreFiles` / `blockingWaitTime` | 16 / 90000ms | StoreFile 太多时 flush 先延迟并请求 compaction/split，最长等 90s 再强制 flush |
| `hbase.regionserver.flush.policy` | `FlushAllLargeStoresPolicy` | 多 CF 时只 flush 超过下界的 Store（下界默认 `flushSize/family数`，最低 16MB），否则全刷 |
| `hbase.regionserver.memstore.class` | 默认 `DefaultMemStore` | `CompactingMemStore` 属可选内存压缩策略；2.6.7 默认 `MemoryCompactionPolicy.NONE` |

### 6.2 常用检查

- `hbase shell`：`status 'detailed'` 看 Region/RegionServer 负载；`list_regions '表名'` 看 Region 分布；`describe '表名'` 看 `MEMSTORE_FLUSHSIZE` 等表级覆盖。
- HDFS：`hdfs dfs -ls /hbase/WAL` 看 WAL 文件；`hdfs dfs -ls -R /hbase/data` 看 HFile/区域目录（路径以 `hbase.rootdir` 为准）。
- 日志关键词：`Flush requested on`、`Flushing ... column families`、`Flush status journal`、`WAL sync timeout`、`RegionTooBusyException`、`DroppedSnapshotException`、`too many store files`、`Slow sync cost`、`slow sync`。
- 指标观察：RegionServer 的 flush 队列长度、WAL sync 延迟、MemStore 大小（heap/offHeap）、StoreFile 数、blocked updates；这些比单看 CPU 更能解释写延迟。

### 6.3 常见问题与处理

| 现象 | 常见原因 | 处理思路 |
|---|---|---|
| Put 延迟尖刺、日志出现 slow sync | WAL sync 被 HDFS pipeline 拖慢（DataNode 慢/副本重建/网络）；单次 sync 合并了很多写；HBase hsync 开启但磁盘慢 | 查 HDFS DataNode/网络与慢节点；看 `Slow sync cost` 与 `postSync` 指标；评估 `hbase.wal.hsync` 与 WAL 目录/磁盘；不要盲目调小 sync 超时 |
| 报 `RegionTooBusyException: Over memstore limit=...` | Region MemStore 超过 4×flush size（默认 512MB）；flush 队列积压或 StoreFile 太多导致 flush 被延迟 | 查 Region 写热点、flush 队列、compaction/StoreFile 数；确认 `hbase.hregion.memstore.flush.size` 与 `block.multiplier`；先解热点（H7）再调参数 |
| 写请求被 block / 全局内存告警 | RS 全局 MemStore 超 40% 堆（低水位 0.95×上限 38% 堆）；Region 太多或大 Region 集中写入 | 查 `globalMemStoreLimit`/`globalMemStoreLimitLowMark`、最大 Region；调 `hbase.regionserver.global.memstore.size` 时同步评估 BlockCache；排查写倾斜/GC；不要只加堆不调 flush |
| 报 `DroppedSnapshotException` 并触发 RegionServer abort | HDFS 写入/rename/flush 失败，或 flush/commit 标记写 WAL 失败；RegionServer 正在下线 | 查 HDFS 健康、DataNode 磁盘/权限、RegionServer 日志前后文；这是主动保护，重启后靠 WAL 重放恢复；排查根因前不要反复重启 |
| StoreFile 数持续增长、flush 被延迟 | compaction 跟不上（写多/小 flush 多/Region 太大）；StoreFile 超过 16 个后 `flushRegion` 会延迟 | 查 Compaction 队列/吞吐与 HFile 大小；必要时调大 flush size/减少 Region 写并发（H4/H8）；不要单看 `blockingStoreFiles` 调大掩盖问题 |
| 写吞吐突然下降或 WAL 文件很多 | 热点 Region、WAL 频繁 roll、flush 周期太密、所有 Region 同时周期性 flush | 检查 RowKey 分布（H7）、`PeriodicMemStoreFlusher` 日志、WAL `rollWriter` 原因；评估增加 Region、预分区、写批处理/异步客户端；检查 `logroll.period` 与 Region flush 进度 |
| 重启/宕机后疑似丢写 | 使用了 `SKIP_WAL` 或 `ASYNC_WAL`；`hbase.wal.hsync=false` 时依赖 HDFS 本身持久性；HDFS 异常 | 核对表/请求 durability；对不可重建数据慎用 SKIP/ASYNC；明确 hflush 与 hsync 的语义差异；用故障演练验证恢复（H5） |

**调优顺序建议**：先确认没有写热点、Region 不过大、StoreFile 不堆积；再看 WAL sync 延迟和 flush 队列；最后才调 `flush.size`/`global.memstore.size`/`hsync`。不要用 `SKIP_WAL` 换吞吐，除非数据可丢或可重建；也不要把 `flush.size` 调得很小来"求稳"，否则会制造大量小 HFile 和 compaction 压力。

---

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| Put 返回成功时数据在哪？ | 在 WAL（按 durability 同步）+ MemStore；HFile 是异步 flush 之后才有的 | `doMiniBatchMutate`、`doWALAppend`、`internalFlushCacheAndCommit` |
| 为什么先写 WAL 再写 MemStore？ | 进程崩溃时内存会丢，WAL 能重放已确认的写；WAL 还负责分配 sequenceId 和 MVCC 写编号 | `stampSequenceIdAndPublishToRingBuffer`、`FSWALEntry.stampRegionSequenceId` |
| `SYNC_WAL` 与 `FSYNC_WAL` 差在哪？ | `SYNC_WAL` 是 hflush（到 HDFS pipeline），`FSYNC_WAL` 是 hsync（落盘）；默认表/USE_DEFAULT 在 `hbase.wal.hsync=false` 时是 `SYNC_WAL` | `Durability`、`HRegion.sync`、`regionDurability` |
| 为什么默认一次 Put 不一定"很慢"？ | WAL append 与 sync 分离，FSHLog/AsyncFSWAL 可合并多个 sync future（group commit）；MemStore 写内存，flush 异步 | `FSHLog` SyncRunner、`AsyncFSWAL.sync`、`DefaultMemStore` |
| MemStore 什么时候 flush？ | 单 Region 超 128MB、RS 全局超 40% 堆、周期性（默认 1h 或 3000 万编辑）；以及 Region 超 4×flush 阻塞线触发 | `isFlushSize`、`MemStoreFlusher`、`PeriodicMemStoreFlusher` |
| flush 期间写入会停吗？ | 只在切 snapshot 时短暂拿 `updatesLock.writeLock()`；之后写入新 active segment，读合并 active + snapshot | `internalPrepareFlushCache`、`DefaultMemStore.snapshot` |
| flush 失败为什么 abort 而不是重试？ | HFile 临时文件/snapshot/WAL 标记可能处于半完成状态；abort 后靠 WAL 重放恢复一致状态 | `internalFlushCacheAndCommit`、`MemStoreFlusher.flushRegion` |
| `doMiniBatchMutate` 的锁有哪些？ | 行锁（按 row）+ `updatesLock` 读锁（多个写可并行）+ WAL 关键区 disableInterrupts；flush 用 updates 写锁切快照 | `doMiniBatchMutate`、`internalPrepareFlushCache` |

---

## 八、写在最后

把 HBase 的写路径压缩成一句话：**行锁下把改动拼成 WALEdit，WAL 先 append 分配 MVCC 写编号并按 durability sync，再写 MemStore，最后 complete MVCC 让写可见；flush 是后台用 active/snapshot 双缓冲把 MemStore 变成 HFile，并用 WAL START/COMMIT/ABORT 标记保证"不完整不切换"。** 默认的 128MB/4 倍/40% 三层阈值和 hflush 语义，是理解写延迟、RegionTooBusy、flush/compaction 互相影响的钥匙。

下一篇 **H3 · 一次读取的源码路径：RowKey 到 HFile 与 BlockCache**，从 `Get`/`Scan` 的 Region 读锁开始，看 MemStore 与多个 HFile 如何归并、Bloom/Index 如何跳过文件、L1/L2 BlockCache 如何缓存数据块，以及为什么读放大常出现在 compaction 之前。

> **本文校验**：HBase 2.6.7（`rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）；代码片段均来自对应源码文件（节选），默认值来自 `hbase-default.xml`、`HConstants`、`HRegion`、`HStore`、`MemStoreFlusher`、`AbstractFSWAL`、`WALFactory` 等；文中的 `SyncFuture`/group commit 细节按 FSHLog 与 AsyncFSWAL 两条默认实现路径注明。
