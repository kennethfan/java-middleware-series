# HBase 源码深挖 ③/8 · 一次读取的源码路径：RowKey 到 HFile 与 BlockCache

**HBase 的读不是"拿 RowKey 直接查一个 HFile"：`RSRpcServices.get` 接到 `HRegion.get`；`HRegion.getInternal` 把 `Get` 包成 `new Scan(get)`，开一个 `RegionScannerImpl`；`RegionScannerImpl` 按列族向 `HStore` 要 `StoreScanner`，`HStore.getScanners` 把落在 key range 内的 HFile 生成 `StoreFileScanner`，再叠加 `DefaultMemStore` 的 active 和 snapshot 两个 scanner。`StoreScanner` 先用 TTL、key range、Bloom 过滤候选文件，再 seek 所有 scanner 并建 `KeyValueHeap` 归并；`ScanQueryMatcher` 对堆顶 Cell 判版本、Delete、TTL，返回 INCLUDE/SKIP/SEEK；HFile 内部由 `HFileBlockIndex` 定位数据块，`HFileReaderImpl.readBlock` 用 `BlockCacheKey` 查 BlockCache，miss 才从 HDFS 读、解压、解码并回填。默认 `hfile.block.cache.size=0.4`（40% 堆）、L1 为 `LruBlockCache`，`BucketCache` 默认关闭；默认 Bloom 是 `ROW`，只对点查 `Get` 生效，范围 Scan 不会拿 Bloom 跳文件。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 3 篇（核心篇）。H2 走到 flush 生成 HFile；H3 从 HFile 开始往下读，拆 `RegionScannerImpl`/`StoreScanner`/`HFileReaderImpl`/`BlockCache` 四层。H4 讲 Compaction 与 Region Split（为什么 HFile 会变多、合并后读放大变化），H5 讲 SCP 与 WAL 恢复，H6 深入 MVCC 版本链，H7 讲 RowKey 设计与二级索引，H8 讲读缓存/GC/容量调优。
>
> **源码版本**：Apache HBase **2.6.7**（tag `rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）。涉及 `regionserver/HRegion.java`、`regionserver/RegionScannerImpl.java`、`regionserver/HStore.java`、`regionserver/StoreScanner.java`、`regionserver/StoreFileScanner.java`、`regionserver/StoreFileReader.java`、`regionserver/HStoreFile.java`、`regionserver/KeyValueHeap.java`、`regionserver/RSRpcServices.java`、`io/hfile/HFileReaderImpl.java`、`io/hfile/HFileBlockIndex.java`、`io/hfile/CacheConfig.java`、`io/hfile/LruBlockCache.java`、`io/hfile/CombinedBlockCache.java`、`io/hfile/BlockCacheFactory.java`、`util/BloomFilterFactory.java` 等。
>
> **注意（与口口相传的简化版不同）**：① `Get` 和 `Scan` 在服务端共用 `RegionScannerImpl`/`StoreScanner` 路径，`Get` 只是 `new Scan(get)` 后取一次 `next`；② 默认 Bloom 类型是 `ROW`，`passesBloomFilter` 中非 `Get` 的扫描分支直接返回 `true`，**范围 Scan 基本不靠 Bloom 省文件**；③ 没配 `hbase.bucketcache.ioengine` 时只有 L1 `LruBlockCache`，默认没有 L2 `BucketCache`；L2 开了之后 `CombinedBlockCache` 把 index/bloom/meta 块放 L1、数据块放 L2；④ `CacheConfig` 默认 `cacheDataOnRead=true`，`hfile.block.cache.size=0.4`，但 `Scan.cacheBlocks` 默认也是 true——大 Scan 若不关，会把 BlockCache 冲掉。

---

## 一、先说人话：一次 Get/Scan 到底经过谁

| 步骤 | 组件 | 做什么 | 关键源码 |
|---|---|---|---|
| 1 | RPC | `GetRequest`/`ScanRequest` 到 RegionServer | `RSRpcServices.get` / `scan` |
| 2 | Region 入口 | `Get → Scan`，拿 Region 操作读锁 | `HRegion.getInternal`、`getScanner` |
| 3 | RegionScanner | 记录 readPt，按列族创建 HStore scanner | `RegionScannerImpl.initializeScanners` |
| 4 | HStore | 收集 key range 命中的 HFile + MemStore scanners | `HStore.getScanners` |
| 5 | StoreScanner | TTL/KeyRange/Bloom 过滤文件，seek 后建堆 | `StoreScanner` 构造、`selectScannersFrom` |
| 6 | KeyValueHeap | 多路归并，堆顶检查 MVCC/TTL/版本/Delete | `KeyValueHeap`、`ScanQueryMatcher` |
| 7 | HFile | block index 定位 → 查 BlockCache → miss 读 HDFS | `HFileBlockIndex`、`HFileReaderImpl.readBlock` |
| 8 | 结果 | 按批/大小/时间限制返回 RPC；Scanner 有租约 | `ScannerContext`、`RSRpcServices.scan` |

**三个常见直觉都不准确**：

- **"Get 就是按 RowKey 直接 hash 查一条"**：HBase 没有行级 hash 索引；`Get` 会创建一个单行 Scan，走 Bloom、BlockIndex、`StoreScanner` 和 `KeyValueHeap`，再按 `maxVersions`/TTL/Delete 过滤，只是它是 `isGetScan`，能利用 Bloom，并且命中 `DONE` 时提前退出。
- **"开了 Bloom 所有读都更快"**：默认 `ROW` Bloom 只回答"这个 RowKey 在这个 HFile 里是否可能存在"，主要用于点查；范围 Scan 的起点/终点是范围，Bloom 对"区间是否有数据"没有意义，源码直接返回 `true`。多列/稀疏列点查可选 `ROWCOL`，固定长度前缀用 `ROWPREFIX_FIXED_LENGTH`。
- **"BlockCache 缓存的是 Result 或 Row"**：它缓存的是 HFile 的**块**：data/index/bloom/meta 等，key 由文件名、偏移、块类型、编码等组成；不是行缓存。`Get` 结果也不会放进 BlockCache；同一行反复 `Get` 仍要靠 block 命中 + 堆归并 + matcher。

---

## 二、背景：LSM 读放大从哪来

HBase 的同一行可能分散在多个版本位置：

1. **MemStore**：当前 active segment（未 flush 的写）+ flush 中保留的 snapshot segment；
2. **多个 StoreFile（HFile）**：每次 flush 产生一个新 HFile，Compaction 前可能有 N 个；每个 HFile 内部按 RowKey 有序，带 data block index、Bloom、meta 等；
3. **多版本 + Delete/TTL**：同一 row/family/qualifier 可能有多个 timestamp 版本；Delete 是墓碑、TTL 是带过期时间的隐藏规则，需要读时判断，直到 Compaction 清理（H4）。

因此一次点查的成本 ≈ **候选 StoreFile 数 × 每个文件定位成本（Bloom/KeyRange/TTL 过滤 + block index 查找 + 可能的 block cache miss/IO + block 内查找）**，再叠加 MemStore scanner 与多版本过滤。范围 Scan 还要按 row 逐个推进、跳过不匹配的列/版本，并且受每批返回行数、字节数、RPC 时长和 scanner 租约约束。这就是"读放大"（read amplification）：逻辑读一个 key，物理上可能碰多个文件、多个 block、多次解压；Compaction 减少文件数、Bloom 跳文件、BlockCache 降低 HDFS IO、KeyRange/TTL 过滤和 `nextIndexedKey` 减少无效 seek，都是在压这项成本。

两种读形态的差别：

- **Get（点查）**：`Scan(get)` 设成 getScan；`ROW` Bloom 生效；`StoreFileScanner` 只需要在排序堆里找目标行；`StoreScanner` 命中 `DONE` 会提前返回；结果按 `cloneIfNecessary` 从 off-heap buffer 拷贝到堆上。
- **Scan（范围）**：范围很大时不能靠 Bloom；`SelectScannersFrom` 靠 key range/TTL 先筛 HFile，`StoreFileScanner` 在文件内 seek 到 startRow，再由 `KeyValueHeap` 顺序归并；`ScannerContext` 提供 batch/size/time 限制；客户端以 `Scan` 租约和分页形式多次 `next`。

H3 只讲到"单次读如何拿到结果"；Region 位置如何由 `hbase:meta` 定位（H1）、HFile 如何由 flush/compaction 生成（H2/H4）、SCP 后如何恢复（H5）不在本篇展开。

---

## 三、核心数据结构与源码

![HBase 读取路径：StoreScanner 到 HFile 与 BlockCache](03-读取路径与BlockCache-figs/fig1-read-path.png)

### 3.1 RPC → RegionScanner：Get 也是 Scan

`RSRpcServices.get` 拿到 Region 后把 protobuf `Get` 转成 `Get`，再调用 `region.get(clientGet)`：

```java
      Get clientGet = ProtobufUtil.toGet(get);
      if (get.getExistenceOnly() && region.getCoprocessorHost() != null) {
        existence = region.getCoprocessorHost().preExists(clientGet);
      }
      if (existence == null) {
        if (context != null) {
          r = get(clientGet, (region), null, context);
        } else {
          // for test purpose
          r = region.get(clientGet);
        }
```

`HRegion.get(Get)` 先 `prepareGet`（校验 RowKey/family），再进入 `getInternal`。核心是 `Scan scan = new Scan(get)`：**Get 被适配成单行 Scan**，通过 `getScanner` 打开 `RegionScannerImpl`，`scanner.next(tmp)` 取结果后 clone 到堆上：

```java
  private List<Cell> getInternal(Get get, boolean withCoprocessor, long nonceGroup, long nonce)
    throws IOException {
    List<Cell> results = new ArrayList<>();
    long before = EnvironmentEdgeManager.currentTime();

    // pre-get CP hook
    if (withCoprocessor && (coprocessorHost != null)) {
      if (coprocessorHost.preGet(get, results)) {
        metricsUpdateForGet(results, before);
        return results;
      }
    }
    Scan scan = new Scan(get);
    if (scan.getLoadColumnFamiliesOnDemandValue() == null) {
      scan.setLoadColumnFamiliesOnDemand(isLoadingCfsOnDemandDefault());
    }
    try (RegionScanner scanner = getScanner(scan, null, nonceGroup, nonce)) {
      List<Cell> tmp = new ArrayList<>();
      scanner.next(tmp);
      // Copy EC to heap, then close the scanner.
      // This can be an EXPENSIVE call. It may make an extra copy from offheap to onheap buffers.
      // See more details in HBASE-26036.
      for (Cell cell : tmp) {
        results.add(CellUtil.cloneIfNecessary(cell));
      }
    }

    // post-get CP hook
    if (withCoprocessor && (coprocessorHost != null)) {
      coprocessorHost.postGet(get, results);
    }

    metricsUpdateForGet(results, before);

    return results;
  }
```

`RegionScannerImpl` 构造时先决定 `readPt`：如果 scan 带了指定 `mvccReadPoint` 就用它，否则按隔离级别从 Region 取 `getReadPoint`；这个读点就是本次扫描的 MVCC 可见性边界（H6 详拆）。随后它按 `scan.getFamilyMap()` 遍历每个列族，调用对应 `HStore.getScanner`，并把所有列族 scanner 丢进一个 `KeyValueHeap`：

```java
  private void initializeScanners(Scan scan, List<KeyValueScanner> additionalScanners)
    throws IOException {
    // Here we separate all scanners into two lists - scanner that provide data required
    // by the filter to operate (scanners list) and all others (joinedScanners list).
    List<KeyValueScanner> scanners = new ArrayList<>(scan.getFamilyMap().size());
    List<KeyValueScanner> joinedScanners = new ArrayList<>(scan.getFamilyMap().size());
    // Store all already instantiated scanners for exception handling
    List<KeyValueScanner> instantiatedScanners = new ArrayList<>();
    // handle additionalScanners
    if (additionalScanners != null && !additionalScanners.isEmpty()) {
      scanners.addAll(additionalScanners);
      instantiatedScanners.addAll(additionalScanners);
    }

    try {
      for (Map.Entry<byte[], NavigableSet<byte[]>> entry : scan.getFamilyMap().entrySet()) {
        HStore store = region.getStore(entry.getKey());
        KeyValueScanner scanner = store.getScanner(scan, entry.getValue(), this.readPt);
        instantiatedScanners.add(scanner);
        if (
          this.filter == null || !scan.doLoadColumnFamiliesOnDemand()
            || this.filter.isFamilyEssential(entry.getKey())
        ) {
          scanners.add(scanner);
        } else {
          joinedScanners.add(scanner);
        }
      }
      initializeKVHeap(scanners, joinedScanners, region);
    } catch (Throwable t) {
      throw handleException(instantiatedScanners, t);
    }
  }

  protected void initializeKVHeap(List<KeyValueScanner> scanners,
    List<KeyValueScanner> joinedScanners, HRegion region) throws IOException {
    this.storeHeap = new KeyValueHeap(scanners, comparator);
    if (!joinedScanners.isEmpty()) {
      this.joinedHeap = new KeyValueHeap(joinedScanners, comparator);
    }
  }
```

所以 `RegionScannerImpl` 本质是"**多列族 scanner 的堆**"：`storeHeap` 负责合并列族，`joinedHeap` 用于 `hbase.client.scan.loadColumnFamiliesOnDemand` 的按需列族加载；RPC 层从它取行/批结果，再经 `RSRpcServices.scan` 按 `ScannerContext` 限制返回。

### 3.2 HStore/StoreScanner：MemStore + 多个 HFile 的合并入口

`DefaultMemStore.getScanners(readPt)` 返回当前 active segment 和 snapshot segments 的 scanners；注释说明 scanner 从旧到新排列：

```java
  @Override
  /**
   * This method is protected under {@link HStore#lock} read lock. <br/>
   * Scanners are ordered from 0 (oldest) to newest in increasing order.
   */
  public List<KeyValueScanner> getScanners(long readPt) throws IOException {
    List<KeyValueScanner> list = new ArrayList<>();
    addToScanners(getActive(), readPt, list);
    addToScanners(getSnapshotSegments(), readPt, list);
    return list;
  }
```

`HStore.getScanners` 先按 `StoreFileManager.getFilesForScan(startRow, stopRow, ...)` 找出与 Scan 区间重叠的 HFile，给它们建 `StoreFileScanner`，再把 MemStore scanners 追加到后面；注释里特意说明顺序从旧实现的反向改成文件在前后、MemStore 在最后，但真正的顺序由 `CellComparator`（含 MVCC/timestamp）在堆里决定：

```java
  public List<KeyValueScanner> getScanners(boolean cacheBlocks, boolean usePread,
    boolean isCompaction, ScanQueryMatcher matcher, byte[] startRow, boolean includeStartRow,
    byte[] stopRow, boolean includeStopRow, long readPt, boolean onlyLatestVersion)
    throws IOException {
    Collection<HStoreFile> storeFilesToScan;
    List<KeyValueScanner> memStoreScanners;
    this.storeEngine.readLock();
    try {
      storeFilesToScan = this.storeEngine.getStoreFileManager().getFilesForScan(startRow,
        includeStartRow, stopRow, includeStopRow, onlyLatestVersion);
      memStoreScanners = this.memstore.getScanners(readPt);
      // NOTE: here we must increase the refCount for storeFiles because we would open the
      // storeFiles and get the StoreFileScanners for them.If we don't increase the refCount here,
      // HStore.closeAndArchiveCompactedFiles called by CompactedHFilesDischarger may archive the
      // storeFiles after a concurrent compaction.Because HStore.requestCompaction is under
      // storeEngine lock, so here we increase the refCount under storeEngine lock. see HBASE-27484
      // for more details.
      HStoreFile.increaseStoreFilesRefeCount(storeFilesToScan);
    } finally {
      this.storeEngine.readUnlock();
    }
    try {
      // First the store file scanners

      // TODO this used to get the store files in descending order,
      // but now we get them in ascending order, which I think is
      // actually more correct, since memstore get put at the end.
      List<StoreFileScanner> sfScanners = StoreFileScanner.getScannersForStoreFiles(
        storeFilesToScan, cacheBlocks, usePread, isCompaction, false, matcher, readPt);
      List<KeyValueScanner> scanners = new ArrayList<>(sfScanners.size() + 1);
      scanners.addAll(sfScanners);
      // Then the memstore scanners
      scanners.addAll(memStoreScanners);
      return scanners;
    } catch (Throwable t) {
      clearAndClose(memStoreScanners);
      throw t instanceof IOException ? (IOException) t : new IOException(t);
    } finally {
      HStoreFile.decreaseStoreFilesRefeCount(storeFilesToScan);
    }
  }
```

`StoreScanner` 的构造是读路径的枢纽：它创建 `UserScanQueryMatcher`、调用 `selectScannersFrom(store, store.getScanners(...))` 过滤文件、决定 lazy seek（仅显式列查询且没有非 Get 过滤时启用）、并行 seek（`parallelSeekEnabled`，默认关闭），最后 `resetKVHeap` 建堆：

```java
  public StoreScanner(HStore store, ScanInfo scanInfo, Scan scan, NavigableSet<byte[]> columns,
    long readPt) throws IOException {
    this(store, scan, scanInfo, columns != null ? columns.size() : 0, readPt, scan.getCacheBlocks(),
      ScanType.USER_SCAN);
    if (columns != null && scan.isRaw()) {
      throw new DoNotRetryIOException("Cannot specify any column for a raw scan");
    }
    matcher = UserScanQueryMatcher.create(scan, scanInfo, columns, oldestUnexpiredTS, now,
      store.getCoprocessorHost());

    store.addChangedReaderObserver(this);

    List<KeyValueScanner> scanners = null;
    try {
      // Pass columns to try to filter out unnecessary StoreFiles.
      scanners = selectScannersFrom(store,
        store.getScanners(cacheBlocks, scanUsePread, false, matcher, scan.getStartRow(),
          scan.includeStartRow(), scan.getStopRow(), scan.includeStopRow(), this.readPt,
          isOnlyLatestVersionScan(scan)));

      // Seek all scanners to the start of the Row (or if the exact matching row
      // key does not exist, then to the start of the next matching Row).
      // Always check bloom filter to optimize the top row seek for delete
      // family marker.

      // Filters must only see real Cells. A lazy seek can expose a synthetic Cell
      // for the scan start row, so disable it for non-Get filters.
      boolean useLazySeek =
        explicitColumnQuery && lazySeekEnabledGlobally && !(scan.hasFilter() && !scan.isGetScan());
      seekScanners(scanners, matcher.getStartKey(), useLazySeek, parallelSeekEnabled);

      // set storeLimit
      this.storeLimit = scan.getMaxResultsPerColumnFamily();

      // set rowOffset
      this.storeOffset = scan.getRowOffsetPerColumnFamily();
      addCurrentScanners(scanners);
      // Combine all seeked scanners with a heap
      resetKVHeap(scanners, comparator);
    } catch (IOException e) {
      clearAndClose(scanners);
      // remove us from the HStore#changedReaderObservers here or we'll have no chance to
      // and might cause memory leak
      store.deleteChangedReaderObserver(this);
      throw e;
    }
  }
```

`selectScannersFrom` 逐 scanner 调 `shouldUseScanner`：它把不满足 TTL/key range/Bloom 的 `StoreFileScanner` 直接关闭，只留下可能含目标数据的文件；这一步是"在真正 seek/读 block 之前"完成的：

```java
  protected List<KeyValueScanner> selectScannersFrom(HStore store,
    List<? extends KeyValueScanner> allScanners) {
    boolean memOnly;
    boolean filesOnly;
    if (scan instanceof InternalScan) {
      InternalScan iscan = (InternalScan) scan;
      memOnly = iscan.isCheckOnlyMemStore();
      filesOnly = iscan.isCheckOnlyStoreFiles();
    } else {
      memOnly = false;
      filesOnly = false;
    }

    List<KeyValueScanner> scanners = new ArrayList<>(allScanners.size());

    // We can only exclude store files based on TTL if minVersions is set to 0.
    // Otherwise, we might have to return KVs that have technically expired.
    long expiredTimestampCutoff = minVersions == 0 ? oldestUnexpiredTS : Long.MIN_VALUE;

    // include only those scan files which pass all filters
    for (KeyValueScanner kvs : allScanners) {
      boolean isFile = kvs.isFileScanner();
      if ((!isFile && filesOnly) || (isFile && memOnly)) {
        kvs.close();
        continue;
      }

      if (kvs.shouldUseScanner(scan, store, expiredTimestampCutoff)) {
        scanners.add(kvs);
      } else {
        kvs.close();
      }
    }
    return scanners;
  }
```

`StoreFileScanner.shouldUseScanner` 把判断委托给 `StoreFileReader` 的三个过滤器；`passesTimerangeFilter` 检查 HFile 的 `timeRange` 是否覆盖请求范围且最大时间不早于 TTL 下界；`passesKeyRangeFilter` 用最小/最大 key 判断和 Scan 起点、终点是否重叠：

```java
  public boolean shouldUseScanner(Scan scan, HStore store, long oldestUnexpiredTS) {
    // if the file has no entries, no need to validate or create a scanner.
    byte[] cf = store.getColumnFamilyDescriptor().getName();
    TimeRange timeRange = scan.getColumnFamilyTimeRange().get(cf);
    if (timeRange == null) {
      timeRange = scan.getTimeRange();
    }
    return reader.passesTimerangeFilter(timeRange, oldestUnexpiredTS)
      && reader.passesKeyRangeFilter(scan)
      && reader.passesBloomFilter(scan, scan.getFamilyMap().get(cf));
  }
```

**Bloom 的边界在 `passesBloomFilter` 里最清楚**：`ROW` 只有在 `scan.isGetScan()` 时才查；`ROWCOL` 在单列点查时查，多列时留到 seekExact 再做；`ROWPREFIX_FIXED_LENGTH` 做前缀判断；`default`（包括 `NONE`）直接返回 true。`scan.isGetScan()` 是 `Get` 被包装成 `Scan` 后的标记，所以范围 `Scan` 即使文件有 ROW Bloom 也不会被跳过：

```java
  boolean passesBloomFilter(Scan scan, final SortedSet<byte[]> columns) {
    byte[] row = scan.getStartRow();
    switch (this.bloomFilterType) {
      case ROW:
        if (!scan.isGetScan()) {
          return true;
        }
        return passesGeneralRowBloomFilter(row, 0, row.length);

      case ROWCOL:
        if (!scan.isGetScan()) {
          return true;
        }
        if (columns != null && columns.size() == 1) {
          byte[] column = columns.first();
          // create the required fake key
          Cell kvKey = PrivateCellUtil.createFirstOnRow(row, HConstants.EMPTY_BYTE_ARRAY, column);
          return passesGeneralRowColBloomFilter(kvKey);
        }

        // For multi-column queries the Bloom filter is checked from the
        // seekExact operation.
        return true;
      case ROWPREFIX_FIXED_LENGTH:
        return passesGeneralRowPrefixBloomFilter(scan);
      default:
        if (scan.isGetScan()) {
          bloomFilterMetrics.incrementEligible();
        }
        return true;
    }
  }
```

Key range 过滤读取 HFile 的 first/last key，空文件直接排除；与 Scan 的 startRow/stopRow（反向 Scan 则交换两侧）做比较。Bloom 和 key range 都是"文件级/元数据级"过滤，下一步才是 block index：

```java
  public boolean passesKeyRangeFilter(Scan scan) {
    Optional<Cell> firstKeyKV = this.getFirstKey();
    Optional<Cell> lastKeyKV = this.getLastKey();
    if (!firstKeyKV.isPresent() || !lastKeyKV.isPresent()) {
      // the file is empty
      return false;
    }
    if (
      Bytes.equals(scan.getStartRow(), HConstants.EMPTY_START_ROW)
        && Bytes.equals(scan.getStopRow(), HConstants.EMPTY_END_ROW)
    ) {
      return true;
    }
    byte[] smallestScanRow = scan.isReversed() ? scan.getStopRow() : scan.getStartRow();
    byte[] largestScanRow = scan.isReversed() ? scan.getStartRow() : scan.getStopRow();
    boolean nonOverLapping =
      (getComparator().compareRows(firstKeyKV.get(), largestScanRow, 0, largestScanRow.length) > 0
        && !Bytes.equals(scan.isReversed() ? scan.getStartRow() : scan.getStopRow(),
          HConstants.EMPTY_END_ROW))
        || getComparator().compareRows(lastKeyKV.get(), smallestScanRow, 0, smallestScanRow.length)
            < 0;
    return !nonOverLapping;
  }
```

### 3.3 HFile 内部：BlockIndex、BlockCache 与读 block

`HFileScannerImpl.seekTo` 走的是 `reader.getDataBlockIndexReader().loadDataBlockWithScanInfo(...)`；`currentBlock` 和 `nextIndexedKey` 用于避免在 compaction/连续扫描时重复读同一个块，`rewind` 控制是否在块内回到起点：

```java
    public int seekTo(Cell key, boolean rewind) throws IOException {
      HFileBlockIndex.BlockIndexReader indexReader = reader.getDataBlockIndexReader();
      BlockWithScanInfo blockWithScanInfo = indexReader.loadDataBlockWithScanInfo(key, curBlock,
        cacheBlocks, pread, isCompaction, getEffectiveDataBlockEncoding(), reader);
      if (blockWithScanInfo == null || blockWithScanInfo.getHFileBlock() == null) {
        // This happens if the key e.g. falls before the beginning of the file.
        return -1;
      }
      return loadBlockAndSeekToKey(blockWithScanInfo.getHFileBlock(),
        blockWithScanInfo.getNextIndexedKey(), rewind, key, false);
    }
```

`CellBasedKeyBlockIndexReader.loadDataBlockWithScanInfo` 先 `rootBlockContainingKey(key)` 在根 key 数组里二分，然后从 root block 指向的 intermediate/leaf index 层逐层 `locateNonRootIndexEntry`，直到拿到 data block 的 offset 和 onDiskSize；index 层级的 `expectedBlockType` 按 `INTERMEDIATE_INDEX`、`LEAF_INDEX`、`DATA` 切换，并且 `shouldCache = cacheBlocks || (lookupLevel < searchTreeLevel)`——**index block 即使扫描关闭数据块缓存也尽量缓存**：

```java
    public BlockWithScanInfo loadDataBlockWithScanInfo(Cell key, HFileBlock currentBlock,
      boolean cacheBlocks, boolean pread, boolean isCompaction,
      DataBlockEncoding expectedDataBlockEncoding, CachingBlockReader cachingBlockReader)
      throws IOException {
      int rootLevelIndex = rootBlockContainingKey(key);
      if (rootLevelIndex < 0 || rootLevelIndex >= blockOffsets.length) {
        return null;
      }

      // the next indexed key
      Cell nextIndexedKey = null;

      // Read the next-level (intermediate or leaf) index block.
      long currentOffset = blockOffsets[rootLevelIndex];
      int currentOnDiskSize = blockDataSizes[rootLevelIndex];

      if (rootLevelIndex < blockKeys.length - 1) {
        nextIndexedKey = blockKeys[rootLevelIndex + 1];
      } else {
        nextIndexedKey = KeyValueScanner.NO_NEXT_INDEXED_KEY;
      }

      int lookupLevel = 1; // How many levels deep we are in our lookup.
      int index = -1;

      HFileBlock block = null;
      KeyOnlyKeyValue tmpNextIndexKV = new KeyValue.KeyOnlyKeyValue();
      while (true) {
        try {
          // Must initialize it with null here, because if don't and once an exception happen in
          // readBlock, then we'll release the previous assigned block twice in the finally block.
          // (See HBASE-22422)
          block = null;
          if (currentBlock != null && currentBlock.getOffset() == currentOffset) {
            // Avoid reading the same block again, even with caching turned off.
            // This is crucial for compaction-type workload which might have
            // caching turned off. This is like a one-block cache inside the
            // scanner.
            block = currentBlock;
          } else {
            // Call HFile's caching block reader API. We always cache index
            // blocks, otherwise we might get terrible performance.
            boolean shouldCache = cacheBlocks || (lookupLevel < searchTreeLevel);
            BlockType expectedBlockType;
            if (lookupLevel < searchTreeLevel - 1) {
              expectedBlockType = BlockType.INTERMEDIATE_INDEX;
            } else if (lookupLevel == searchTreeLevel - 1) {
              expectedBlockType = BlockType.LEAF_INDEX;
            } else {
              // this also accounts for ENCODED_DATA
              expectedBlockType = BlockType.DATA;
            }
            block = cachingBlockReader.readBlock(currentOffset, currentOnDiskSize, shouldCache,
              pread, isCompaction, true, expectedBlockType, expectedDataBlockEncoding);
          }

          if (block == null) {
            throw new IOException("Failed to read block at offset " + currentOffset
              + ", onDiskSize=" + currentOnDiskSize);
          }

          // Found a data block, break the loop and check our level in the tree.
          if (block.getBlockType().isData()) {
            break;
          }
```

根 block 的 key 查找本身就是 `Bytes.binarySearch(blockKeys, key, comparator)`；注释里说明找到的是满足 `blockKeys[j] < key <= blockKeys[j+1]` 的 j，key 小于首 key 时返回 -1，意味着该文件不含此 key：

```java
    @Override
    public int rootBlockContainingKey(Cell key) {
      // Here the comparator should not be null as this happens for the root-level block
      int pos = Bytes.binarySearch(blockKeys, key, comparator);
      // pos is between -(blockKeys.length + 1) to blockKeys.length - 1, see
      // binarySearch's javadoc.

      if (pos >= 0) {
        // This means this is an exact match with an element of blockKeys.
        assert pos < blockKeys.length;
        return pos;
      }

      // Otherwise, pos = -(i + 1), where blockKeys[i - 1] < key < blockKeys[i],
      // and i is in [0, blockKeys.length]. We are returning j = i - 1 such that
      // blockKeys[j] <= key < blockKeys[j + 1]. In particular, j = -1 if
      // key < blockKeys[0], meaning the file does not contain the given key.

      int i = -pos - 1;
      assert 0 <= i && i <= blockKeys.length;
      return i - 1;
    }
```

`HFileReaderImpl.readBlock` 的缓存 key 由文件名、family、region、块偏移、是否主副本、块类型、是否归档组成（还有 expectedDataBlockEncoding 校验）；它先看 `cacheConf.shouldReadBlockFromCache(expectedBlockType)`，hit 就校验块类型/编码直接返回，miss 才走 `fsBlockReader.readBlockData`：

```java
        if (cacheConf.shouldReadBlockFromCache(expectedBlockType) && !cacheOnly) {
          if (useLock) {
            lockEntry = offsetLock.getLockEntry(dataBlockOffset);
          }
          // Try and get the block from the block cache. If the useLock variable is true then this
          // is the second time through the loop and it should not be counted as a block cache miss.
          HFileBlock cachedBlock = getCachedBlock(cacheKey, cacheBlock, useLock, updateCacheMetrics,
            expectedBlockType, expectedDataBlockEncoding);
          if (cachedBlock != null) {
            if (LOG.isTraceEnabled()) {
              LOG.trace("Block for file {} is coming from Cache {}",
                Bytes.toString(cachedBlock.getHFileContext().getTableName()), cachedBlock);
            }
            span.addEvent("block cache hit", attributes);
            assert cachedBlock.isUnpacked() : "Packed block leak.";
            if (cachedBlock.getBlockType().isData()) {
              if (updateCacheMetrics) {
                HFile.DATABLOCK_READ_COUNT.increment();
              }
              // Validate encoding type for data blocks. We include encoding
              // type in the cache key, and we expect it to match on a cache hit.
              if (cachedBlock.getDataBlockEncoding() != dataBlockEncoder.getDataBlockEncoding()) {
                // Remember to release the block when in exceptional path.
                cacheConf.getBlockCache().ifPresent(cache -> {
                  returnAndEvictBlock(cache, cacheKey, cachedBlock);
                });
                throw new IOException("Cached block under key " + cacheKey + " "
                  + "has wrong encoding: " + cachedBlock.getDataBlockEncoding() + " (expected: "
                  + dataBlockEncoder.getDataBlockEncoding() + "), path=" + path);
              }
            }
            // Cache-hit. Return!
            return cachedBlock;
          }
```

miss 路径先从 HDFS 读原始 block，校验 block type，`hfileBlock.unpack` 解压/解码；若 `cacheBlock && cacheOnRead`，按 `cacheCompressed ? ... : unpacked` 决定缓存压缩块还是解压块并 `cacheBlock` 回填，最后把解压后的块返回给 scanner；`finally` 里释放 `offsetLock` 锁条目：

```java
        span.addEvent("block cache miss", attributes);
        // Load block from filesystem.
        HFileBlock hfileBlock = fsBlockReader.readBlockData(dataBlockOffset, onDiskBlockSize, pread,
          !isCompaction, shouldUseHeap(expectedBlockType, cacheBlock));
        try {
          validateBlockType(hfileBlock, expectedBlockType);
        } catch (IOException e) {
          hfileBlock.release();
          throw e;
        }
        BlockType.BlockCategory category = hfileBlock.getBlockType().getCategory();
        final boolean cacheCompressed = cacheConf.shouldCacheCompressed(category);
        final boolean cacheOnRead =
          cacheConf.shouldCacheBlockOnRead(category, getHFileInfo(), conf);

        // Don't need the unpacked block back and we're storing the block in the cache compressed
        if (cacheOnly && cacheCompressed && cacheOnRead) {
          HFileBlock blockNoChecksum = BlockCacheUtil.getBlockForCaching(cacheConf, hfileBlock);
          cacheConf.getBlockCache().ifPresent(cache -> {
            LOG.debug("Skipping decompression of block {} in prefetch", cacheKey);
            // Cache the block if necessary
            if (cacheBlock && cacheOnRead) {
              cache.cacheBlock(cacheKey, blockNoChecksum, cacheConf.isInMemory(), cacheOnly);
            }
          });

          if (updateCacheMetrics && hfileBlock.getBlockType().isData()) {
            HFile.DATABLOCK_READ_COUNT.increment();
          }
          return blockNoChecksum;
        }
        HFileBlock unpacked = hfileBlock.unpack(hfileContext, fsBlockReader);
        HFileBlock unpackedNoChecksum = BlockCacheUtil.getBlockForCaching(cacheConf, unpacked);
        // Cache the block if necessary
        cacheConf.getBlockCache().ifPresent(cache -> {
          if (cacheBlock && cacheOnRead) {
            // Using the wait on cache during compaction and prefetching.
            cache.cacheBlock(cacheKey,
              cacheCompressed
                ? BlockCacheUtil.getBlockForCaching(cacheConf, hfileBlock)
                : unpackedNoChecksum,
              cacheConf.isInMemory(), cacheOnly);
          }
        });
        if (unpacked != hfileBlock) {
          // End of life here if hfileBlock is an independent block.
          hfileBlock.release();
        }
        if (updateCacheMetrics && hfileBlock.getBlockType().isData()) {
          HFile.DATABLOCK_READ_COUNT.increment();
        }

        return unpackedNoChecksum;
      }
    } finally {
      if (lockEntry != null) {
        offsetLock.releaseLockEntry(lockEntry);
      }
    }
  }
```

### 3.4 BlockCache：默认 L1 LRU，L2 可选

`CacheConfig` 默认 `cacheDataOnRead=true`；它的 `shouldCacheBlockOnRead` 有个重要特例：即使关闭数据块缓存，INDEX 和 BLOOM 类块仍然尽量缓存；`shouldReadBlockFromCache` 对 BLOOM/INDEX 也总是返回 true，所以点查和范围 Scan 的索引/过滤块不会因 `cacheBlocks=false` 而完全没有缓存：

```java
  public boolean shouldCacheBlockOnRead(BlockCategory category) {
    return cacheDataOnRead || category == BlockCategory.INDEX || category == BlockCategory.BLOOM
      || (prefetchOnOpen && (category != BlockCategory.META && category != BlockCategory.UNKNOWN));
  }

  public boolean shouldCacheBlockOnRead(BlockCategory category, HFileInfo hFileInfo,
    Configuration conf) {
    Optional<Boolean> cacheFileBlock = Optional.of(true);
    // For DATA blocks only, if BucketCache is in use, we don't need to cache block again
    if (getBlockCache().isPresent() && category.equals(BlockCategory.DATA)) {
      Optional<Boolean> result = getBlockCache().get().shouldCacheFile(hFileInfo, conf);
      if (result.isPresent()) {
        cacheFileBlock = result;
      }
    }
    return shouldCacheBlockOnRead(category) && cacheFileBlock.get();
  }
```

`BlockCacheFactory` 的默认 L1 是 `LruBlockCache`（`hfile.block.cache.policy=LRU`）；如果配了 `hbase.bucketcache.ioengine`（offheap/file/mmap/pmem），会创建 `BucketCache` 作为 L2 并返回 `CombinedBlockCache`；未启用 L2 时直接返回 L1。`CombinedBlockCache.cacheBlock` 把 meta 类块（index/bloom/file-info 等）放 L1、把数据块放 L2；`getBlock` 先用 `containsBlock` 判断是否在 L1，在 L1 查 L1，否则查 L2，避免对未命中 key 在两层重复计数：

```java
  @Override
  public void cacheBlock(BlockCacheKey cacheKey, Cacheable buf, boolean inMemory,
    boolean waitWhenCache) {
    boolean metaBlock = isMetaBlock(buf.getBlockType());
    if (metaBlock) {
      l1Cache.cacheBlock(cacheKey, buf, inMemory);
    } else {
      l2Cache.cacheBlock(cacheKey, buf, inMemory, waitWhenCache);
    }
  }

  @Override
  public void cacheBlock(BlockCacheKey cacheKey, Cacheable buf) {
    cacheBlock(cacheKey, buf, false);
  }

  @Override
  public Cacheable getBlock(BlockCacheKey cacheKey, boolean caching, boolean repeat,
    boolean updateCacheMetrics) {
    Cacheable block = null;
    // We don't know the block type. We should try to get it on one of the caches only,
    // but not both otherwise we'll over compute on misses. Here we check if the key is on L1,
    // if so, call getBlock on L1 and that will compute the hit. Otherwise, we'll try to get it from
    // L2 and whatever happens, we'll update the stats there.
    boolean existInL1 = l1Cache.containsBlock(cacheKey);
    // if we know it's in L1, just delegate call to l1 and return it
    if (existInL1) {
      block = l1Cache.getBlock(cacheKey, caching, repeat, false);
    } else {
      block = l2Cache.getBlock(cacheKey, caching, repeat, false);
    }
    if (updateCacheMetrics) {
      boolean metaBlock = isMetaBlock(cacheKey.getBlockType());
      if (metaBlock) {
        if (!existInL1 && block != null) {
          LOG.warn("Cache key {} had block type {}, but was found in L2 cache.", cacheKey,
            cacheKey.getBlockType());
          updateBlockMetrics(block, cacheKey, l2Cache, caching);
        } else {
          updateBlockMetrics(block, cacheKey, l1Cache, caching);
        }
      } else {
        if (existInL1) {
          updateBlockMetrics(block, cacheKey, l1Cache, caching);
        } else {
          updateBlockMetrics(block, cacheKey, l2Cache, caching);
        }
      }
    }
    return block;
  }
```

`LruBlockCache` 用三个优先级桶防扫描污染缓存：`SINGLE`（只访问一次，扫描型）、`MULTI`（多次访问）、`MEMORY`（CF 设 `IN_MEMORY`）；默认占比 25%/50%/25%，acceptable 0.99 触发 eviction、min 0.95 作为 eviction 目标，硬上限 1.2×，单 block 超过 `hbase.lru.max.block.size`（默认 16MB）不缓存：

```java
  /* Eviction thresholds */
  private static final float DEFAULT_MIN_FACTOR = 0.95f;
  static final float DEFAULT_ACCEPTABLE_FACTOR = 0.99f;

  /* Priority buckets */
  private static final float DEFAULT_SINGLE_FACTOR = 0.25f;
  private static final float DEFAULT_MULTI_FACTOR = 0.50f;
  private static final float DEFAULT_MEMORY_FACTOR = 0.25f;

  private static final float DEFAULT_HARD_CAPACITY_LIMIT_FACTOR = 1.2f;

  private static final boolean DEFAULT_IN_MEMORY_FORCE_MODE = false;

  /* Statistics thread */
  private static final int STAT_THREAD_PERIOD = 60 * 5;
  private static final String LRU_MAX_BLOCK_SIZE = "hbase.lru.max.block.size";
  private static final long DEFAULT_MAX_BLOCK_SIZE = 16L * 1024L * 1024L;
```

---

## 四、关键流程走读

### 4.1 一次 Get：Bloom → 文件 seek → 堆归并 → 返回

把点查串成可复述的时序：

1. RPC `get` 定位 Region，转 `Get`；`HRegion.get` 检查 family，`getInternal` 生成 `Scan(get)`；
2. `RegionScannerImpl` 取 `readPt`，对涉及的列族逐个 `HStore.getScanner`；
3. `HStore.getScanners` 取 key range 命中 HFile 的 `StoreFileScanner` + `DefaultMemStore` 的 active/snapshot scanners；
4. `StoreScanner.selectScannersFrom` 对每个文件做 TTL、key range、Bloom 过滤；`shouldUseScanner` 为 false 的文件不建真正的 HFile 读取；
5. `seekScanners` 对每个 scanner 调 `seek(startKey)`；点查时可能用 lazy seek（Bloom 命中才真正 `requestSeek`）；打开 `KeyValueHeap` 归并；
6. `StoreScanner.next` 取堆顶 Cell 调 `ScanQueryMatcher.match`；如果是 `INCLUDE` 收集，命中去重/版本够了的 `DONE` 在 Get 下提前结束；
7. 所有 Cell 由 `RegionScannerImpl` 汇总，`HRegion.getInternal` 做 `cloneIfNecessary` 后返回；`RSRpcServices` 通过 `toResult` 回传，或者通过 cell scanner 零拷贝回传（`quota.addGetResult` 统计）。

多点查/批量 Get 在很多客户端实现中会拆成多个 Get RPC 或按 Region 批处理；服务端每个 Get 仍是这条路径，只是每个 Get 的 `readPt`、scanner、matcher 粒度独立。

### 4.2 一次 Scan：租约、Context 限制与多批 next

Scan 比 Get 多出"跨 RPC 的扫描上下文"：

- `RSRpcServices.scan` 在首次请求时创建 `RegionScanner`，把它挂在 `scanners` 表和 LeaseManager 上；scanner 的 lease timeout 来自 `hbase.client.scanner.timeout.period`（默认 60000ms）。每次 `next` 会临时移除 lease，处理完再放回；如果客户端长时间不再来，LeaseManager 会关闭 scanner，后续 `next` 报 `UnknownScannerException`（"Scanner was closed (timed out?) ..."），并提示检查 `hbase.client.scanner.timeout.period`。
- `ScannerContext` 会跟踪 batch 行数、data size、heap size、time limit；`StoreScanner.next` 每取一个 cell 更新进度，达到限制就返回 partial result 并带 `MORE_VALUES`，让客户端下一次 RPC 继续；`checkBatchLimit`/`checkSizeLimit` 可发生在行内或行间（`LimitScope`）。
- `nextRaw` 会调用 `nextInternal`，后者先 `storeHeap.peek()`，检查 `shouldStop`（到达 stopRow 或 matcher 说没有更多行），再按 filter/rowkey 过滤、收集同一 row 的 cells；如果整行被行级 filter 排除，会 `nextRow`/hint 跳到下一行。
- `hbase.table.max.rowsize` 默认 1GB：单行读取累计超过上限时抛 `RowTooBigException`；`hbase.server.scanner.max.result.size` 默认 100MB 是单次 RPC 扫描结果上限（单行大于该上限仍会完整返回该行），客户端默认 `hbase.client.scanner.max.result.size` 是 2MB，通常通过 `setCaching`/`setBatch`/`setMaxResultSize` 控制分页。

服务端 `scan` 返回的 `moreResultsInRegion`、`moreResults` 以及客户端 scanner 的 `shipped` 回调共同维护游标；`OutOfOrderScannerNextException` 是并发/重试乱序的保护。`ScannerContext` 的默认限制来自 `scan.getBatch()` 等，不是无限内存：长 Scan 必须按批走，靠租约和上下文把状态保持在 RegionServer 上。

### 4.3 HFile 读取与 BlockCache 命中

`HFileBlockIndex` 返回的 `BlockWithScanInfo` 包含 data block 和 `nextIndexedKey`；`HFileScannerImpl.loadBlockAndSeekToKey` 更新 `curBlock` 后，在当前 block buffer 内二分找 key（`blockSeek`）。下一次 `reseekTo(key)` 如果发现 key 仍小于 `nextIndexedKey`，直接在当前 block 内找，不再回到 index：

- **Index block**：root-level index 的 key/offset/size 常驻 reader；非 root 层按需从 HDFS/BlockCache 读；`lookupLevel < searchTreeLevel` 时 `shouldCache` 强制为 true，避免 index 反复读盘。
- **Data block**：由 `readBlock` 用 `BlockCacheKey` 查缓存；命中还要校验 block type、data block encoding（不匹配会 evict 并抛错，提示 block 可能来自编码变更前的缓存）；未命中读 HDFS、unpack、按配置缓存。
- **Bloom block**：`CompoundBloomFilter` 本身持有 bloom chunks 的 `CellBasedKeyBlockIndexReader`，按 chunk 读 block；Bloom 误判只会让读去查不存在的 HFile/块（false positive），不会漏掉真实存在的 key（no false negative）。

BlockCache 的回收由 `LruBlockCache` 后台 eviction 线程处理：acceptable 0.99 触发扫描，按 SINGLE/MULTI/MEMORY 比例释放到 min 0.95；`hbase.lru.max.block.size=16MB` 的单块超过则不缓存。`cacheCompressed` 默认 false，即缓存解压/解码后的 block；如果开启 `hbase.block.data.cachecompressed=true`，缓存压缩块能省堆/offheap 空间，但每次取出要再解压，CPU 换内存。

### 4.4 可见性、版本、Delete、TTL：matcher 与 MVCC

- **MVCC 读点**：`RegionScannerImpl` 创建时确定 `readPt`；`StoreFileScanner` 在 seek/reseek 和 `next` 后调用 `skipKVsNewerThanReadpoint`，只要 `cur.getSequenceId() > readPt` 就跳过（或跳到下一版本），这保证读不会看到尚未完成 MVCC complete 的写。MemStore scanner 同样按 readPt/seqId 过滤；H6 会讲 memstore 版本链和 writeEntry 的细节。
- **版本/TTL/Delete**：`StoreScanner` 对堆顶 Cell 调 `matcher.match(cell)`，按 `maxVersions`、TimeRange、TTL、Delete 家族/列墓碑和 Filter 决定 `INCLUDE`、`INCLUDE_AND_SEEK_NEXT_COL/ROW`、`SKIP`、`SEEK_NEXT_ROW/COL`、`SEEK_NEXT_USING_HINT`、`DONE/DONE_SCAN`。`SKIP` 只是 `heap.next()`，`SEEK_NEXT_ROW/COL` 会用 `seekToNextRow/Column` 或 `reseek` 跳到更后位置，减少逐 cell 扫描。
- **Delete/TTL 不会在读时改写文件**：读时只能把墓碑/过期 cell 过滤掉；真正的空间回收要等 Compaction（H4）。因此大量 Delete 或短 TTL 的表，读路径会继续看到多个旧 HFile/旧版本，直到 compaction 合并掉。
- **Filter 与 limit**：Filter 在 `RegionScannerImpl` 层做行级/列级过滤（如 `FilterList`、前缀过滤），`StoreScanner` 的 matcher 负责底层版本/删除/时间；`ScannerContext` 的 batch/size/time 限制可以打断当前行返回 partial result；`hasFilterRow` 为 true 时限制会被强制在行边界生效，避免 mid-row 返回导致行级 filter 判断不完整。

### 4.5 失败与边界

| 场景 | 机制 | 处理/表现 |
|---|---|---|
| 读期间 HFile 被 flush/compaction 替换 | Store/StoreScanner 的 changedReaderObserver；`StoreScanner` 的 `checkFlushed`/`reopenAfterFlush` | 扫描重建 scanner 并重新 seek，不中断已打开的结果 |
| Region split/move 或 RS 挂 | 客户端缓存位置失效；`RegionScanner` 所在 RegionServer 不可用 | 客户端重试/刷新 meta，可能报 `NotServingRegionException`；重开 scanner |
| Scanner 长时间不再调用 | `LeaseManager` 的 scanner lease（默认 60s） | lease 过期关闭 scanner，后续 `UnknownScannerException` |
| BlockCache 中 block 类型/编码不匹配 | `validateBlockType`/encoding 比较 | evict 问题块、抛错或回读 HDFS；防止错块解码 |
| Row 太大 | `hbase.table.max.rowsize` 默认 1GB | 抛 `RowTooBigException`；需要拆 RowKey/限制列数 |
| BlockCache 关闭或太小 | `CacheConfig`；`hfile.block.cache.size=0` 或无 BucketCache | 每次 seek 读 HDFS/unpack；延迟上升，但数据仍正确（HFile index 仍应缓存） |

---

## 五、设计取舍

- **Bloom 只解决"文件是否存在"的概率问题**：Bloom 有空间成本（默认 ROW，每 HFile 的 Bloom 块由 `io.storefile.bloom.block.size=128KB` 切块）、写入构造成本和极小误判；换来点查跳过大量 HFile/块。它对范围 Scan 帮助有限，因此 **不要用 Bloom 为范围扫描背书**；也不要把 ROWCOL 当默认到处开，它更占空间、构建更贵，适合列多、每个 Get 只取单列的场景。
- **Block cache 用块而非行**：HFile block 默认 64KB（`HConstants.DEFAULT_BLOCKSIZE`），按块读能顺序利用 HDFS 预读/压缩/编码，也避免行缓存的高对象开销；代价是一次读会解压整块（即使只要一行），并占缓存空间。BlockCacheKey 包含 offset/type/encoding，保证块复用不会把 index 当 data。
- **L1 LRU 的优先级是抗扫描污染的折中**：SINGLE/MULTI/MEMORY 25/50/25 的桶空间比例防止大 Scan 把热点 MULTI/MEMORY 块全部冲掉；`acceptable=0.99`、`min=0.95` 触发异步 eviction；`hbase.lru.max.block.size=16MB` 防止巨大块破坏 cache 平衡。`Scan.cacheBlocks=false` 是应用层最直接的"别污染缓存"手段。
- **L1 堆内 vs L2 offheap/file**：默认只用 L1（40% 堆），内存访问快但受 GC/堆限制；配 BucketCache 可把数据块放到 offheap/文件/mmap，降低 GC 压力、扩大容量，但增加序列化/桶分配/管理复杂度，且 L1 仍需装 index/bloom/meta。索引块总是尽量缓存，因为 index miss 会多一次 HDFS 往返且影响所有后续 seek。
- **为什么默认不启用 parallel seek**：`StoreScanner` 的 `parallelSeek` 可在多 StoreFile 场景并行 seek（`hbase.storescanner.parallel.seek.enable=false` 默认），但线程池/锁/CPU 开销与尾延迟复杂；文件少时收益有限。lazy seek 只在"显式列点查"时启用，Bloom 命中才真正读，这是用少量假 key 换掉无效 seek；范围 Scan/带 Filter 的 Get 不允许 lazy seek，避免 filter 看到合成 Cell。
- **Get 走 Scan 统一接口**：牺牲一点特化路径的简洁性，换来一套 scanner/matcher/filter/版本/Deletes 逻辑在 Get 和 Scan 完全一致；`Get` 的优化（`get` 标记、提前 `DONE`、lazy seek、Bloom）是这套统一路径上的特化分支。
- **MVCC 读点让读不阻塞写**：读无需锁住正在写的行/版本；`StoreFileScanner`/MemStoreScanner 通过 readPt 跳过未提交或更新的 sequenceId。代价是扫描期间保留旧版本/snapshot 可能需要更多内存/文件，且长事务扫描会延迟空间回收。

---

## 六、生产视角

### 6.1 默认值速查（HBase 2.6.7）

```properties
# hbase-default.xml / HConstants / CacheConfig / ColumnFamilyDescriptorBuilder 默认值（节选）
hfile.block.cache.size=0.4
hfile.block.cache.policy=LRU
hbase.bucketcache.ioengine=
hbase.bucketcache.size=0.0
hbase.lru.blockcache.single.percentage=0.25
hbase.lru.blockcache.multi.percentage=0.50
hbase.lru.blockcache.memory.percentage=0.25
hfile.block.cache.memory.size=
hbase.block.data.cachecompressed=false
hbase.rs.cacheblocksonwrite=false
io.storefile.bloom.block.size=131072
io.storefile.bloom.enabled=true
Scan.cacheBlocks=true
hbase.table.max.rowsize=1073741824
hbase.server.scanner.max.result.size=104857600
hbase.client.scanner.max.result.size=2097152
hbase.client.scanner.timeout.period=60000
hbase.storescanner.parallel.seek.enable=false
```

| 配置/常量 | 默认值 | 作用/注意 |
|---|---|---|
| `hfile.block.cache.size` / `.policy` | `0.4` / `LRU` | L1 占最大堆 40%；`TinyLFU` 可选；数据/索引/Bloom 块共享 L1（L2 未启用时） |
| `hbase.bucketcache.ioengine` / `.size` | 空 / 0.0 | 默认不启用 L2；配置 offheap/file/mmap/pmem 和 MB 大小后启用 BucketCache；需要评估 offheap 与堆外内存 |
| `LruBlockCache` 桶/阈值 | SINGLE 25%、MULTI 50%、MEMORY 25%；min 0.95、acceptable 0.99 | 扫描型块放 SINGLE，`IN_MEMORY` CF 放 MEMORY；`hbase.lru.max.block.size=16MB` |
| `hbase.block.data.cachecompressed` | `false` | 默认缓存解压/解码后数据块；true 省空间但增加解压 CPU；`hbase.rs.cacheblocksonwrite=false` 默认不写时缓存 |
| Bloom 默认类型 | `ROW`（CF 默认） | 仅点查生效；`io.storefile.bloom.enabled` 总开关；`io.storefile.bloom.block.size=128KB`；ROWCOL/前缀更省/更费视列模式 |
| `hbase.table.max.rowsize` | 1GB（1073741824） | 单行读取上限，超过抛 `RowTooBigException`；与 `hbase.server.scanner.max.result.size` 100MB 不是同一概念 |
| `hbase.server.scanner.max.result.size` / `hbase.client.scanner.max.result.size` | 100MB / 2MB | 单次 RPC 结果上限；单行超上限仍完整返回；客户端按 caching/batch 分页 |
| `hbase.client.scanner.timeout.period` | 60000ms | 服务端 scanner lease；长时间不 `next` 被关闭会报 `UnknownScannerException`；长 Scan 需续期 |
| `Scan.cacheBlocks` | `true` | 大范围 Scan 常设 `false` 避免污染 L1；index/Bloom 块仍由 CacheConfig 强制缓存 |
| `hbase.storescanner.parallel.seek.enable` | `false` | 多 StoreFile 并行 seek 默认关；CPU/尾延迟与收益需要评估 |
| `hbase.rpc.timeout` | 60000ms | 客户端 RPC 超时；Scan 分页/租约过期还受 `hbase.client.scanner.timeout.period` 影响 |

### 6.2 常用检查

- `hbase shell`：`get '表','行键'`、`scan '表', {LIMIT => 10}`、`describe '表'` 查看 `BLOOMFILTER`/`BLOCKCACHE`/`VERSIONS`/TTL 等列族属性。
- HDFS：`hdfs dfs -ls /hbase/data/<ns>/<table>/<region>/<cf>` 看 HFile 数量；文件过多说明 Compaction 压力/写放大（H4）。
- 日志/指标关键词：`Block cache`、`block cache hit`、`BytesReadFromBlockCache`、`Slow Block`、`Region is too busy`？读侧重点找 `block cache miss`、`RowTooBigException`、`Scanner was closed (timed out?)`、`UnknownScannerException`、`NotServingRegionException`、`OutOfOrderScannerNextException`。
- 读性能核心指标：读延迟 P99、block cache hit ratio（L1/L2 分项）、HFile 数/Region、StoreFile 平均大小、scanner lease 超时、GC pause、RPC 队列。

### 6.3 常见问题与处理

| 现象 | 常见原因 | 处理思路 |
|---|---|---|
| 点查慢、block cache hit 低 | BlockCache 太小/被 Scan 冲刷；候选 HFile 多；Bloom 关闭或类型不对；HDFS 读慢/磁盘冷 | 查 L1/L2 miss 与 eviction、Region HFile 数、Scan 是否 `CACHE_BLOCKS` 为 true 污染缓存；热点表提高缓存/限制 Scan 缓存；评估 Bloom 类型；查 HDFS 延迟 |
| 范围 Scan 慢、返回慢 | 全表/大范围；`cacheBlocks=true` 冲刷缓存；batch/caching 小导致 RPC 多；filter 低效；StoreFile 多 | 缩窄 start/stop row、只选必要列、服务端 Filter 下推；设置合理 `setCaching`/`setBatch`；大 Scan 设 `setCacheBlocks(false)`；看 HFile 数与 Compaction |
| `UnknownScannerException: Scanner was closed (timed out?)` | 客户端两次 `next` 间隔超过 `hbase.client.scanner.timeout.period`（默认 60s）；GC/网络卡顿；长批处理 | 缩短每批处理时间/调大超时（谨慎，长租约占服务端内存）；避免一次大 batch 长时间占用；检查客户端 GC/线程池 |
| `RowTooBigException` | 单行超过 `hbase.table.max.rowsize`（默认 1GB），或一次扫描累计超过限制 | 拆 RowKey、减少单行 cell/列数、改 schema；确认是 `Get` 还是 Scan 触发的 mid-row 判断；不要只调大上限掩盖建模问题 |
| `NotServingRegionException` / region 迁移期间读失败 | Region 被 split/move，旧位置缓存失效 | 客户端重试/刷新 meta；检查 Master 分配状态/SCP；读路径本身无问题，是位置失效 |
| 缓存切换/Compaction 后突然变慢 | HFile 被替换，BlockCache 中旧文件块失效；新文件冷缓存；Compaction 后 index/Bloom 重建 | 预期内的冷启动；监控 cache warm、Compaction 速率；避免在高峰做大范围 compaction；保证 index/Bloom 缓存容量 |
| 大量 Delete/TTL 后读仍慢、存储不降 | Compaction 未清理墓碑/旧版本；扫描仍看到多个旧 HFile | 检查 `hbase.hstore.compaction` 配置与 major compaction 触发（H4）；读侧无法删除文件，必须等 Compaction |

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| Get 为什么不走 RowKey 哈希？ | 没有行级索引；Get 被包成单行 Scan，走 StoreScanner、Bloom、BlockIndex、堆归并和 matcher | `HRegion.getInternal`、`RegionScannerImpl`、`StoreScanner` |
| MemStore 和 HFile 怎么一起读？ | 每个列族一个 `StoreScanner`；HStore 把 HFile scanners 与 active/snapshot MemStore scanners 交给 `KeyValueHeap` 按 CellComparator 归并 | `HStore.getScanners`、`DefaultMemStore.getScanners` |
| Bloom 为什么可以跳过 HFile？ | Bloom 无假阴性；miss 可确定文件不含该 key；默认 ROW 仅对 `isGetScan()` 生效，范围 Scan 返回 true | `StoreFileReader.passesBloomFilter` |
| HFile 内如何找 key？ | root/leaf block index 二分定位 data block offset；块内二分/顺序找 key；`nextIndexedKey` 避免重复 seek | `HFileBlockIndex`、`HFileReaderImpl`、`HFileScannerImpl` |
| BlockCache 缓存什么？ | HFile 的 block（data/index/bloom/meta），key 含文件名、offset、block type、encoding；不是行缓存 | `HFileReaderImpl.readBlock`、`BlockCacheKey`、`CacheConfig` |
| L1 和 L2 的区别？ | 默认只有 L1 LruBlockCache（40% 堆）；配 BucketCache 后 L2 存数据块，meta/index/bloom 在 L1；L1 先查 | `BlockCacheFactory`、`CombinedBlockCache` |
| 读怎么保证不看到未提交写？ | `RegionScannerImpl` 取 `readPt`；StoreFileScanner/MemStoreScanner 跳过 sequenceId > readPt 的 cell；写完成在 MVCC complete | `RegionScannerImpl`、`StoreFileScanner.skipKVsNewerThanReadpoint` |
| 为什么大 Scan 会拖慢集群？ | 顺序扫描大量 data block，若 `cacheBlocks=true` 会挤掉热点 MULTI/MEMORY 块；长扫描占 scanner lease/内存；读放大叠加 | `Scan.cacheBlocks`、`LruBlockCache` 优先级、`CacheConfig` |

---

## 八、写在最后

HBase 读路径可以记成一句：**Get 也是 Scan；RegionScanner 按列族建 StoreScanner；HStore 拼 HFile+MemStore scanners；StoreScanner 先 TTL/KeyRange/Bloom 筛文件、seek 后建 KeyValueHeap；matcher 按 readPt/版本/Delete/TTL 过滤；HFile 用多级 BlockIndex 定位 block，先查 BlockCache（L1 默认 LRU 40% 堆，L2 BucketCache 可选）再读 HDFS；index/Bloom 块优先缓存，数据块可关 `cacheBlocks` 防扫描污染。**

下一篇 **H4 · LSM-Tree 的合并与分裂：Compaction、Region Split 与 Merge**，从 `CompactSplit` / `HStore.compact` 开始，讲 Minor/Major Compaction 的文件选择、`hbase.hstore.compaction` 参数、flush 后的 split/merge 触发、`RegionSplitPolicy`/`SteppingSplitPolicy`，以及它如何反过来改变 H3 的读放大。

> **本文校验**：HBase 2.6.7（`rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）；代码片段均来自对应源码文件（节选），默认值来自 `hbase-default.xml`、`HConstants`、`CacheConfig`、`ColumnFamilyDescriptorBuilder`、`LruBlockCache`、`HFileReaderImpl` 等；Bloom 类型/适用范围与 BlockCache 默认层级按 2.6.7 源码行为描述。
