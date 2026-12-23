# HBase 源码深挖 ④/8 · LSM-Tree 的合并与分裂：Compaction、Region Split 与 Merge

**HBase 的写放大和读放大，最终都汇到 Compaction 与 Split/Merge 这条线：** 每次 flush 产生新 HFile，H3 的读路径就要多归并一个文件；`HStore.requestCompaction` 用默认的 `ExploringCompactionPolicy` 选出一组 HFile，逐 Cell 扫描、归并、清理墓碑/旧版本，再写回新 HFile，旧文件删除、读放大下降——但重写又消耗 I/O（写放大）。Region 太大时，`SteppingSplitPolicy` 触发 `HRegion.checkSplit`，`CompactSplit.requestSplit` 把 split 请求交给 Master；`SplitTableRegionProcedure` 关闭父 Region，为两个子 Region **创建指向父 HFile 的 reference/link 文件**（不是复制数据），更新 `hbase:meta`，再打开子 Region。Merge 方向相反：`MergeTableRegionsProcedure` 关掉相邻的两个 Region，在合并后的新 Region 目录里为原 HFile 建 reference，更新 meta、打开新 Region；父目录由 CatalogJanitor 等清理。默认参数：compaction min 3、max 10、ratio 1.2、min size 128MB、major period 7 天 ±50%；split 默认 `SteppingSplitPolicy`、`hbase.hregion.max.filesize=10GB`（jitter ±12.5%）、`regionSplitLimit=1000`；normalizer 默认关闭。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 4 篇（核心篇）。H2 讲 flush 生成 HFile，H3 讲读放大与 BlockCache，H4 讲 LSM 的 Compaction 与 Region Split/Merge：它既解释"读放大为何周期性下降"，也解释"写放大为何持续存在"以及"Region 为什么移动边界却不搬数据"。H5 讲 SCP 与 WAL 恢复，H6 讲 MVCC/版本链，H7 讲 RowKey 与预分区，H8 讲运维调优。
>
> **源码版本**：Apache HBase **2.6.7**（tag `rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）。涉及 `regionserver/HStore.java`、`regionserver/CompactSplit.java`、`regionserver/SplitRequest.java`、`regionserver/HRegion.java`、`regionserver/HRegionServer.java`、`regionserver/compactions/CompactionConfiguration.java`、`RatioBasedCompactionPolicy.java`、`ExploringCompactionPolicy.java`、`SortedCompactionPolicy.java`、`Compactor.java`、`regionserver/RegionSplitPolicy.java`、`SteppingSplitPolicy.java`、`IncreasingToUpperBoundRegionSplitPolicy.java`、`ConstantSizeRegionSplitPolicy.java`、`master/assignment/SplitTableRegionProcedure.java`、`MergeTableRegionsProcedure.java`、`regionserver/HRegionFileSystem.java`、`regionserver/DefaultStoreEngine.java` 等。
>
> **注意（与旧资料/直觉不同）**：① 2.6.7 默认 `CompactionPolicy` 是 `ExploringCompactionPolicy`（`DefaultStoreEngine` 的默认类），不是老文章常写的 `RatioBasedCompactionPolicy`；② major compaction 只是"是否以 major 为目标"，**墓碑/TTL/旧版本是否真正删除由 `request.isAllFiles()` 决定**（`Compactor` 的 `getScanType`：allFiles→`COMPACT_DROP_DELETES`，否则 `COMPACT_RETAIN_DELETES`），文件数超过 `maxFiles=10` 时会被拆成多轮；③ 2.0 起默认 split 策略是 `SteppingSplitPolicy`，它只统计**当前 RegionServer 上同表的 Region 数**：只有 1 个时为 `2×flushSize`（默认 256MB），否则直接按 `hbase.hregion.max.filesize`（默认 10GB，±12.5% jitter）；④ split/merge 都不复制 HFile 数据，而是在新 Region 目录里创建 reference/HFileLink；**split 之后 HFile 数量不会减少**，需要后续 Compaction 把子 Region 的 reference 转为实体文件；merge 前还要求父 Region 没有未清理的 merge 引用。

---

## 一、先说人话：合并、分裂、合并 Region 各解决什么

| 机制 | 触发/入口 | 做什么 | 结果/边界 |
|---|---|---|---|
| **Minor Compaction** | flush 后 `MemStoreFlusher` 发现需要；`CompactionChecker` 周期检查；用户 compact | 从 `HStore` 的多个 HFile 中按策略选一组，多路归并重写；不全选时不丢删除标记/TTL 过期数据 | 减少文件数、降低 H3 读放大；代价是写 I/O 放大 |
| **Major Compaction** | 用户 `major_compact`/`Admin.majorCompact`；`triggerMajorCompaction`；`CompactionChecker` 发现 `shouldPerformMajorCompaction` | 目标是合并 Store 的全部 HFile（`isAllFiles` 时用 `COMPACT_DROP_DELETES`） | 清理 Delete 墓碑、TTL 过期、旧版本；文件数下降最彻底；I/O 峰值最大 |
| **Region Split** | `CompactSplit.requestSplit`（flush 完成后）或用户 split | 父 Region 关闭；在子目录生成引用父 HFile 的 Reference/HFileLink；Meta 写入两个子 Region；打开子 Region | 只切分 RowKey 范围和负载，不立即减少 HFile/Compaction 工作 |
| **Region Merge** | 用户/工具/Normalizer 提交 `MergeTableRegionsProcedure` | 关闭待合并的相邻 Region；为新 Region 创建指向原 HFile 的 reference；Meta 更新并打开新 Region | 减少 Region 数量/元数据开销；原 HFile 的引用要等后续 Compaction/清理 |
| **Normalizer** | Master 的 Normalizer（表级开关开启时） | 用 split/merge 让表 Region 的分布、大小更均匀 | `hbase.table.normalization.enabled` 默认 false；开启后才有自动 merge |

**三条因果链**：

- `flush 产生小 HFile` → 文件数、读放大上升 → Compaction 合并 → 文件减少、读放大下降、磁盘临时占用上升（写放大）；
- `Region 写大/热点` → Split 把范围切小、分散到更多 RegionServer → Region 数上升；太小/太多 → Merge 回收；
- `Split/Merge 不搬运 HFile 内容` → 只改目录引用 + Meta 状态；所以很快，但留下 reference 文件，需要后续 Compaction 把引用合并/实体化，CatalogJanitor 清理孤儿目录。

---

## 二、背景：LSM 的写放大、读放大与 Region 边界

### 2.1 Compaction 是 LSM 的"整理房间"

LSM 写路径把随机写变成顺序 HFile，但 flush 每产生一个 HFile，读路径就多一个 `StoreFileScanner`、多一次 Bloom/index/block seek（H3）。Compaction 把多个有序 HFile 归并成一个或少数几个有序 HFile：

- **减少文件数**：读放大下降，尤其是范围 Scan 和多次 seek 的点查；
- **清理逻辑删除**：Delete 墓碑、TTL 过期、超出 `maxVersions` 的旧版本只有在包含它们的全部文件被合并时才能真正丢掉；
- **代价**：把旧数据和未过期数据重写一遍，消耗 HDFS 带宽、磁盘和 CPU；频繁 flush、小文件多时写放大特别明显。

HBase 同时提供 minor 与 major：minor 按策略选择子集，尽量用少量 I/O 把文件数拉回可接受范围；major 试图覆盖全部文件并彻底清墓碑/TTL，但更重。源码里"是否丢弃 deletes"不只看名字，而看 `CompactionRequestImpl.isAllFiles()`；`SortedCompactionPolicy.selectCompaction` 在 `removeExcessFiles` 后计算 `isAllFiles`、`isMajor` 再传给请求。

### 2.2 Region Split：增长到阈值才切，不是每写一行就切

Region 按 RowKey 范围分片，Region 内文件随 flush/compaction 增长。当某个 Store 的大小/文件量/阻塞率满足策略阈值，`RegionSplitPolicy` 让 `checkSplit` 返回 midKey，RegionServer 请求 Master 执行 Split 过程。默认 `SteppingSplitPolicy` 的目标是：

- 表在本 RS 只有 1 个 Region 时，初始阈值是 `2 × memstoreFlushSize`（默认 256MB）——让表尽快从单 Region 分散出去；
- 此后按 `hbase.hregion.max.filesize`（默认 10GB，带 `hbase.hregion.max.filesize.jitter=0.25`，即 ±12.5% 的随机浮动）作为阈值；
- `RegionSplitPolicy.canSplit` 排除 meta/namespace 表、不可用 Region、带 reference 的 Store；`getSplitPoint` 选择**最大的 Store** 的 mid key 作为切分点；`HStore.getSplitPoint` 在存在 reference 时返回空，防止引用文件继续分裂；
- `hbase.regionserver.regionSplitLimit`（默认 1000）是 RegionServer 级别的软上限，`CompactSplit.shouldSplitRegion` 在在线 Region 数超过 90% 上限时只告警、不再自动 split。

### 2.3 Merge：减少小 Region，但受引用和开关约束

Merge 只对**同表、相邻/重叠、在线、默认副本**的 Region 成立；表级/集群级 merge 开关、快照、表正在修改、父 Region 还有未清理 merge 引用时会拒绝。合并后的 Region 范围覆盖原 Region 的 start/end；新目录里不是复制 HFile，而是建 `Reference`（引用父 HFile 的整个区间）指回原文件。父 Region 的文件要等这些引用被 Compaction 处理、引用计数归零后，CatalogJanitor/清理流程才会删父目录。

---

## 三、核心数据结构与源码

![HBase 合并与分裂：Compaction、Region Split 与 Merge](04-Compaction与Region分裂-figs/fig1-compaction-split.png)

### 3.1 Compaction 参数与文件选择

`CompactionConfiguration` 把主要参数集中在一个 Store 实例上：min/max 文件数、compaction ratio、off-peak ratio、最小/最大文件大小、major 周期/jitter、stuck 阈值。构造函数的默认值直接说明默认策略行为：

```java
  CompactionConfiguration(Configuration conf, StoreConfigInformation storeConfigInfo) {
    this.conf = conf;
    this.storeConfigInfo = storeConfigInfo;

    maxCompactSize = conf.getLong(HBASE_HSTORE_COMPACTION_MAX_SIZE_KEY, Long.MAX_VALUE);
    offPeakMaxCompactSize =
      conf.getLong(HBASE_HSTORE_COMPACTION_MAX_SIZE_OFFPEAK_KEY, maxCompactSize);
    minCompactSize =
      conf.getLong(HBASE_HSTORE_COMPACTION_MIN_SIZE_KEY, storeConfigInfo.getMemStoreFlushSize());
    minFilesToCompact = Math.max(2, conf.getInt(HBASE_HSTORE_COMPACTION_MIN_KEY,
      /* old name */ conf.getInt("hbase.hstore.compactionThreshold", 3)));
    if (shouldEnableHistoricalCompactionFiles(conf)) {
      // If historical file writing is enabled, we bump up the min value by one as DualFileWriter
      // compacts files into two files, live and historical, instead of one. This also eliminates
      // infinite re-compaction when the min value is set to 2
      minFilesToCompact += 1;
    }
    maxFilesToCompact = conf.getInt(HBASE_HSTORE_COMPACTION_MAX_KEY, 10);
    compactionRatio = conf.getFloat(HBASE_HSTORE_COMPACTION_RATIO_KEY, 1.2F);
    offPeakCompactionRatio = conf.getFloat(HBASE_HSTORE_COMPACTION_RATIO_OFFPEAK_KEY, 5.0F);

    throttlePoint = conf.getLong("hbase.regionserver.thread.compaction.throttle",
      2 * maxFilesToCompact * storeConfigInfo.getMemStoreFlushSize());
    majorCompactionPeriod =
      conf.getLong(HConstants.MAJOR_COMPACTION_PERIOD, HConstants.DEFAULT_MAJOR_COMPACTION_PERIOD);
    majorCompactionJitter =
      conf.getFloat(HConstants.MAJOR_COMPACTION_JITTER, HConstants.DEFAULT_MAJOR_COMPACTION_JITTER);
    minLocalityToForceCompact = conf.getFloat(HBASE_HSTORE_MIN_LOCALITY_TO_SKIP_MAJOR_COMPACT, 0f);

```

- `minFilesToCompact` 最小 3（`hbase.hstore.compaction.min`，旧名 `hbase.hstore.compactionThreshold`），`maxFilesToCompact` 为 10；
- `compactionRatio` 1.2、off-peak `5.0`，off-peak 仅当 `hbase.offpeak.start.hour` 和 `end.hour` 都启用；
- `minCompactSize` 默认等于 Store 的 `memstoreFlushSize`（默认 128MB），`maxCompactSize` 默认 `Long.MAX_VALUE`；
- 默认 major 周期来自 `HConstants.DEFAULT_MAJOR_COMPACTION_PERIOD`（7 天），jitter 0.5（±50%），`hbase.hregion.majorcompaction=0` 可关掉定时 major；
- throttle 默认 `2 × maxFiles × memstoreFlushSize`（约 2.5GB 级别），用于把重 compaction 放到长队列，避免短队列被大 compaction 占满。

**默认 StoreEngine 的策略类**：`DefaultStoreEngine` 的 `DEFAULT_COMPACTION_POLICY_CLASS = ExploringCompactionPolicy.class`，`DEFAULT_COMPACTOR_CLASS = DefaultCompactor.class`，`DEFAULT_STORE_FLUSHER_CLASS = DefaultStoreFlusher.class`；可用 `hbase.hstore.defaultengine.compactionpolicy.class` 换类。`HStore.requestCompaction` 在 `storeEngine.readLock` 下创建 `CompactionContext`，先给 Coprocessor `preCompactSelection` 覆盖选择的机会，否则 `compaction.select(...)`，结束后 `addToCompactingFiles` 把选中的文件标记为 compacting：

```java
        if (!compaction.hasSelection()) {
          boolean isUserCompaction = priority == Store.PRIORITY_USER;
          boolean mayUseOffPeak =
            offPeakHours.isOffPeakHour() && offPeakCompactionTracker.compareAndSet(false, true);
          try {
            compaction.select(this.filesCompacting, isUserCompaction, mayUseOffPeak,
              forceMajor && filesCompacting.isEmpty());
          } catch (IOException e) {
            if (mayUseOffPeak) {
              offPeakCompactionTracker.set(false);
            }
            throw e;
          }
          assert compaction.hasSelection();
          if (mayUseOffPeak && !compaction.getRequest().isOffPeak()) {
            // Compaction policy doesn't want to take advantage of off-peak.
            offPeakCompactionTracker.set(false);
          }
        }
        if (this.getCoprocessorHost() != null) {
          this.getCoprocessorHost().postCompactSelection(this,
            ImmutableList.copyOf(compaction.getRequest().getFiles()), tracker,
            compaction.getRequest(), user);
        }
        // Finally, we have the resulting files list. Check if we have any files at all.
        request = compaction.getRequest();
        Collection<HStoreFile> selectedFiles = request.getFiles();
        if (selectedFiles.isEmpty()) {
          return Optional.empty();
        }

        addToCompactingFiles(selectedFiles);
```

**SortedCompactionPolicy 的通用筛选**：先排除正在 compacting 的文件（`getCurrentEligibleFiles`），判断 `mightBeStuck`（候选文件接近 `blockingFileCount`），必要时 `skipLargeFiles`（超过 `maxCompactSize` 的文件不参与 minor）；`isTryingMajor` 由"用户强制 major 且全文件"或"周期 major 且候选数 < maxFiles"决定；最后 `createCompactionRequest` 生成 `CompactionRequestImpl`，再 `removeExcessFiles` 限制最多 `maxFiles` 个，并计算最终的 `isAllFiles` / `isMajor` / `isOffPeak`：

```java
  public CompactionRequestImpl selectCompaction(Collection<HStoreFile> candidateFiles,
    List<HStoreFile> filesCompacting, boolean isUserCompaction, boolean mayUseOffPeak,
    boolean forceMajor) throws IOException {
    // Preliminary compaction subject to filters
    ArrayList<HStoreFile> candidateSelection = new ArrayList<>(candidateFiles);
    // Stuck and not compacting enough (estimate). It is not guaranteed that we will be
    // able to compact more if stuck and compacting, because ratio policy excludes some
    // non-compacting files from consideration during compaction (see getCurrentEligibleFiles).
    int futureFiles = filesCompacting.isEmpty() ? 0 : 1;
    boolean mayBeStuck = (candidateFiles.size() - filesCompacting.size() + futureFiles)
        >= storeConfigInfo.getBlockingFileCount();

    candidateSelection = getCurrentEligibleFiles(candidateSelection, filesCompacting);
    LOG.debug("Selecting compaction from " + candidateFiles.size() + " store files, "
      + filesCompacting.size() + " compacting, " + candidateSelection.size() + " eligible, "
      + storeConfigInfo.getBlockingFileCount() + " blocking");

    // If we can't have all files, we cannot do major anyway
    boolean isAllFiles = candidateFiles.size() == candidateSelection.size();
    if (!(forceMajor && isAllFiles)) {
      candidateSelection = skipLargeFiles(candidateSelection, mayUseOffPeak);
      isAllFiles = candidateFiles.size() == candidateSelection.size();
    }

    // Try a major compaction if this is a user-requested major compaction,
    // or if we do not have too many files to compact and this was requested as a major compaction
    boolean isTryingMajor = (forceMajor && isAllFiles && isUserCompaction)
      || (((forceMajor && isAllFiles) || shouldPerformMajorCompaction(candidateSelection))
        && (candidateSelection.size() < comConf.getMaxFilesToCompact()));
    // Or, if there are any references among the candidates.
    boolean isAfterSplit = StoreUtils.hasReferences(candidateSelection);

    CompactionRequestImpl result = createCompactionRequest(candidateSelection,
      isTryingMajor || isAfterSplit, mayUseOffPeak, mayBeStuck);
    result.setAfterSplit(isAfterSplit);

    ArrayList<HStoreFile> filesToCompact = Lists.newArrayList(result.getFiles());
    removeExcessFiles(filesToCompact, isUserCompaction, isTryingMajor);
    result.updateFiles(filesToCompact);

    isAllFiles = (candidateFiles.size() == filesToCompact.size());
    result.setOffPeak(!filesToCompact.isEmpty() && !isAllFiles && mayUseOffPeak);
    result.setIsMajor(isTryingMajor && isAllFiles, isAllFiles);

    return result;
```

**ExploringCompactionPolicy 的默认选择算法**：它不是简单从最老文件开始，而是枚举 `start..end` 的每个子区间（文件数在 `minFiles..maxFiles`），过滤掉总大小超过 `maxCompactSize` 的候选；对总大小达到 `minCompactSize` 的集合，用 `filesInRatio` 检查大小是否满足 ratio（每个文件不能远大于其余文件之和 × ratio；ratio 默认 1.2 或 off-peak 5.0）；在合法集合里优先选**文件数最多**的，文件数相同选**总 size 最小**的；若卡在 stuck 状态，还会选最小集合兜底：

```java
  public List<HStoreFile> applyCompactionPolicy(List<HStoreFile> candidates, boolean mightBeStuck,
    boolean mayUseOffPeak, int minFiles, int maxFiles) {
    final double currentRatio =
      mayUseOffPeak ? comConf.getCompactionRatioOffPeak() : comConf.getCompactionRatio();

    // Start off choosing nothing.
    List<HStoreFile> bestSelection = new ArrayList<>(0);
    List<HStoreFile> smallest = mightBeStuck ? new ArrayList<>(0) : null;
    long bestSize = 0;
    long smallestSize = Long.MAX_VALUE;

    int opts = 0, optsInRatio = 0, bestStart = -1; // for debug logging
    // Consider every starting place.
    for (int start = 0; start < candidates.size(); start++) {
      // Consider every different sub list permutation in between start and end with min files.
      for (int currentEnd = start + minFiles - 1; currentEnd < candidates.size(); currentEnd++) {
        List<HStoreFile> potentialMatchFiles = candidates.subList(start, currentEnd + 1);

        // Sanity checks
        if (potentialMatchFiles.size() < minFiles) {
          continue;
        }
        if (potentialMatchFiles.size() > maxFiles) {
          continue;
        }

        // Compute the total size of files that will
        // have to be read if this set of files is compacted.
        long size = getTotalStoreSize(potentialMatchFiles);

        // Store the smallest set of files. This stored set of files will be used
        // if it looks like the algorithm is stuck.
        if (mightBeStuck && size < smallestSize) {
          smallest = potentialMatchFiles;
          smallestSize = size;
        }

        if (size > comConf.getMaxCompactSize(mayUseOffPeak)) {
          continue;
        }

        ++opts;
        if (
          size >= comConf.getMinCompactSize() && !filesInRatio(potentialMatchFiles, currentRatio)
        ) {
          continue;
        }

        ++optsInRatio;
        if (isBetterSelection(bestSelection, bestSize, potentialMatchFiles, size, mightBeStuck)) {
          bestSelection = potentialMatchFiles;
          bestSize = size;
          bestStart = start;
        }
      }
    }
    if (bestSelection.isEmpty() && mightBeStuck) {
      LOG.debug("Exploring compaction algorithm has selected " + smallest.size() + " files of size "
        + smallestSize + " because the store might be stuck");
      return new ArrayList<>(smallest);
    }
    LOG.debug(
      "Exploring compaction algorithm has selected {}  files of size {} starting at "
        + "candidate #{} after considering {} permutations with {} in ratio",
      bestSelection.size(), bestSize, bestStart, opts, optsInRatio);
    return new ArrayList<>(bestSelection);
```

对比 `RatioBasedCompactionPolicy` 的默认算法（也是 Exploring 的父类）：它从最老文件开始，若当前文件大于 `max(minCompactSize, 后续文件总和 × ratio)` 就把它跳过；当候选数少于 `minFiles` 或已到末尾时停止，选出剩余后缀；stuck 情况下把最老文件留出 `minFiles` 个、压缩剩下的最新文件：

```java
  protected ArrayList<HStoreFile> applyCompactionPolicy(ArrayList<HStoreFile> candidates,
    boolean mayUseOffPeak, boolean mayBeStuck) throws IOException {
    if (candidates.isEmpty()) {
      return candidates;
    }

    // we're doing a minor compaction, let's see what files are applicable
    int start = 0;
    double ratio = comConf.getCompactionRatio();
    if (mayUseOffPeak) {
      ratio = comConf.getCompactionRatioOffPeak();
      LOG.info("Running an off-peak compaction, selection ratio = " + ratio);
    }

    // get store file sizes for incremental compacting selection.
    final int countOfFiles = candidates.size();
    long[] fileSizes = new long[countOfFiles];
    long[] sumSize = new long[countOfFiles];
    for (int i = countOfFiles - 1; i >= 0; --i) {
      HStoreFile file = candidates.get(i);
      fileSizes[i] = file.getReader().length();
      // calculate the sum of fileSizes[i,i+maxFilesToCompact-1) for algo
      int tooFar = i + comConf.getMaxFilesToCompact() - 1;
      sumSize[i] = fileSizes[i] + ((i + 1 < countOfFiles) ? sumSize[i + 1] : 0)
        - ((tooFar < countOfFiles) ? fileSizes[tooFar] : 0);
    }

    while (
      countOfFiles - start >= comConf.getMinFilesToCompact() && fileSizes[start]
          > Math.max(comConf.getMinCompactSize(), (long) (sumSize[start + 1] * ratio))
    ) {
      ++start;
    }
    if (start < countOfFiles) {
      LOG.info("Default compaction algorithm has selected " + (countOfFiles - start)
        + " files from " + countOfFiles + " candidates");
    } else if (mayBeStuck) {
      // We may be stuck. Compact the latest files if we can.
      int filesToLeave = candidates.size() - comConf.getMinFilesToCompact();
      if (filesToLeave >= 0) {
        start = filesToLeave;
      }
```

**Major 的选择条件**：`RatioBasedCompactionPolicy.shouldPerformMajorCompaction` 按 `storeConfigInfo` 的最老时间判断是否超过 major 周期；`getNextMajorCompactTime` 会以 jitter 调整周期；若只有一个 HFile，则只有在"这个文件已经是 major 结果但 HDFS block locality 低于阈值"或"TTL 已过期"时才强制再 major，避免对单个健康文件做无意义重写：

```java
  /*
   * @param filesToCompact Files to compact. Can be null.
   * @return True if we should run a major compaction.
   */
  @Override
  public boolean shouldPerformMajorCompaction(Collection<HStoreFile> filesToCompact)
    throws IOException {
    boolean result = false;
    long mcTime = getNextMajorCompactTime(filesToCompact);
    if (filesToCompact == null || filesToCompact.isEmpty() || mcTime == 0) {
      return result;
    }
    // TODO: Use better method for determining stamp of last major (HBASE-2990)
    long lowTimestamp = StoreUtils.getLowestTimestamp(filesToCompact);
    long now = EnvironmentEdgeManager.currentTime();
    if (lowTimestamp > 0L && lowTimestamp < (now - mcTime)) {
      String regionInfo;
      if (this.storeConfigInfo != null && this.storeConfigInfo instanceof HStore) {
        regionInfo = ((HStore) this.storeConfigInfo).getRegionInfo().getRegionNameAsString();
      } else {
        regionInfo = this.toString();
      }
      // Major compaction time has elapsed.
      long cfTTL = HConstants.FOREVER;
      if (this.storeConfigInfo != null) {
        cfTTL = this.storeConfigInfo.getStoreFileTtl();
      }
      if (filesToCompact.size() == 1) {
        // Single file
        HStoreFile sf = filesToCompact.iterator().next();
        OptionalLong minTimestamp = sf.getMinimumTimestamp();
        long oldest = minTimestamp.isPresent() ? now - minTimestamp.getAsLong() : Long.MIN_VALUE;
        if (sf.isMajorCompactionResult() && (cfTTL == Long.MAX_VALUE || oldest < cfTTL)) {
          float blockLocalityIndex = sf.getHDFSBlockDistribution()
            .getBlockLocalityIndex(DNS.getHostname(comConf.conf, DNS.ServerType.REGIONSERVER));
          if (blockLocalityIndex < comConf.getMinLocalityToForceCompact()) {
            LOG.debug("Major compaction triggered on only store " + regionInfo
              + "; to make hdfs blocks local, current blockLocalityIndex is " + blockLocalityIndex
              + " (min " + comConf.getMinLocalityToForceCompact() + ")");
            result = true;
          } else {
            LOG.debug("Skipping major compaction of " + regionInfo
              + " because one (major) compacted file only, oldestTime " + oldest + "ms is < TTL="
              + cfTTL + " and blockLocalityIndex is " + blockLocalityIndex + " (min "
              + comConf.getMinLocalityToForceCompact() + ")");
          }
        } else if (cfTTL != HConstants.FOREVER && oldest > cfTTL) {
          LOG.debug("Major compaction triggered on store " + regionInfo
            + ", because keyvalues outdated; time since last major compaction "
            + (now - lowTimestamp) + "ms");
          result = true;
        }
      } else {
        LOG.debug("Major compaction triggered on store " + regionInfo
          + "; time since last major compaction " + (now - lowTimestamp) + "ms");
        result = true;
      }
    }
    return result;
  }
```

### 3.2 Compaction 的执行与提交

`HStore.compact` 执行 `CompactionContext.compact(throughputController,user)` 得到新文件，再 `doCompaction`：`commitStoreFiles(newFiles, true, true)` 把临时目录的新 HFile 提交进 Store；`replaceStoreFiles(filesToCompact, sfs, true)` 替换文件列表并写 Compaction WAL marker；`refreshStoreSizeAndTotalBytes()` 更新统计。源码注释给出幂等的提交顺序：临时目录写新文件 → rename 到实际目录 → 追加并 sync WAL compaction marker → 删除旧输入文件；在任一步崩溃都能靠 marker/重试收敛：

```java
  public List<HStoreFile> compact(CompactionContext compaction,
    ThroughputController throughputController, User user) throws IOException {
    assert compaction != null;
    CompactionRequestImpl cr = compaction.getRequest();
    StoreFileWriterCreationTracker writerCreationTracker =
      storeFileWriterCreationTrackerFactory.get();
    if (writerCreationTracker != null) {
      cr.setWriterCreationTracker(writerCreationTracker);
      storeFileWriterCreationTrackers.add(writerCreationTracker);
    }
    try {
      // Do all sanity checking in here if we have a valid CompactionRequestImpl
      // because we need to clean up after it on the way out in a finally
      // block below
      long compactionStartTime = EnvironmentEdgeManager.currentTime();
      assert compaction.hasSelection();
      Collection<HStoreFile> filesToCompact = cr.getFiles();
      assert !filesToCompact.isEmpty();
      synchronized (filesCompacting) {
        // sanity check: we're compacting files that this store knows about
        // TODO: change this to LOG.error() after more debugging
        Preconditions.checkArgument(filesCompacting.containsAll(filesToCompact));
      }

      // Ready to go. Have list of files to compact.
      LOG.info("Starting compaction of " + filesToCompact + " into tmpdir="
        + getRegionFileSystem().getTempDir() + ", totalSize="
        + TraditionalBinaryPrefix.long2String(cr.getSize(), "", 1));

      return doCompaction(cr, filesToCompact, user, compactionStartTime,
        compaction.compact(throughputController, user));
    } finally {
      finishCompactionRequest(cr);
    }
  }

  protected List<HStoreFile> doCompaction(CompactionRequestImpl cr,
    Collection<HStoreFile> filesToCompact, User user, long compactionStartTime, List<Path> newFiles)
    throws IOException {
    // Do the steps necessary to complete the compaction.
    setStoragePolicyFromFileName(newFiles);
    List<HStoreFile> sfs = storeEngine.commitStoreFiles(newFiles, true, true);
    if (this.getCoprocessorHost() != null) {
      for (HStoreFile sf : sfs) {
        getCoprocessorHost().postCompact(this, sf, cr.getTracker(), cr, user);
      }
    }
    replaceStoreFiles(filesToCompact, sfs, true);

    long outputBytes = getTotalSize(sfs);

    // At this point the store will use new files for all new scanners.
    refreshStoreSizeAndTotalBytes(); // update store size.

    long now = EnvironmentEdgeManager.currentTime();
    if (
      region.getRegionServerServices() != null
        && region.getRegionServerServices().getMetrics() != null
    ) {
      region.getRegionServerServices().getMetrics().updateCompaction(
        region.getTableDescriptor().getTableName().getNameAsString(), cr.isMajor(),
        now - compactionStartTime, cr.getFiles().size(), newFiles.size(), cr.getSize(),
        outputBytes);

    }

    logCompactionEndMessage(cr, sfs, now, compactionStartTime);
    return sfs;
  }
```

`Compactor` 的 `getScanType` 决定读取语义：`request.isAllFiles() ? COMPACT_DROP_DELETES : COMPACT_RETAIN_DELETES`；`Compactor.compact` 创建 `StoreFileScanner` 列表、`StoreScanner`、`StoreFileWriter`，逐个 Cell 写入新 HFile；`finished=false` 时 `abortWriter(writer)` 删除临时输出，不会把半成品替换到 Store。Compaction 不是"复制文件"：它会把多路文件的内容重新归并、过滤后再写，所以磁盘临时空间峰值约等于输入+输出。

**触发源**：`HRegionServer.CompactionChecker` 是周期 Chore（默认每 `hbase.regionserver.compaction.check.period`≈`threadWakeFrequency` 检查），对每个在线 Region 的每个 Store 调 `needsCompaction()` 或 `shouldPerformMajorCompaction()`，命中就 `requestSystemCompaction` 或 `triggerMajorCompaction` 后 `requestCompaction`：

```java
    protected void chore() {
      for (HRegion hr : this.instance.onlineRegions.values()) {
        // If region is read only or compaction is disabled at table level, there's no need to
        // iterate through region's stores
        if (hr == null || hr.isReadOnly() || !hr.getTableDescriptor().isCompactionEnabled()) {
          continue;
        }
        for (HStore s : hr.stores.values()) {
          try {
            long multiplier = s.getCompactionCheckMultiplier();
            assert multiplier > 0;
            if (iteration % multiplier != 0) {
              continue;
            }
            if (s.needsCompaction()) {
              // Queue a compaction. Will recognize if major is needed.
              this.instance.compactSplitThread.requestSystemCompaction(hr, s,
                getName() + " requests compaction");
            } else if (s.shouldPerformMajorCompaction()) {
              s.triggerMajorCompaction();
              if (
                majorCompactPriority == DEFAULT_PRIORITY
                  || majorCompactPriority > hr.getCompactPriority()
              ) {
                this.instance.compactSplitThread.requestCompaction(hr, s,
                  getName() + " requests major compaction; use default priority", Store.NO_PRIORITY,
                  CompactionLifeCycleTracker.DUMMY, null);
              } else {
                this.instance.compactSplitThread.requestCompaction(hr, s,
                  getName() + " requests major compaction; use configured priority",
                  this.majorCompactPriority, CompactionLifeCycleTracker.DUMMY, null);
              }
            }
          } catch (IOException e) {
            LOG.warn("Failed major compaction check on " + hr, e);
          }
        }
      }
      iteration = (iteration == Long.MAX_VALUE) ? 0 : (iteration + 1);
    }
```

### 3.3 Region Split 策略与 split point

`RegionSplitPolicy` 的默认类是 `SteppingSplitPolicy`，抽象方法 `shouldSplit()` 由子类实现；`canSplit` 排除 meta/namespace、不可用 Region、存在 `HStore.canSplit` 失败（如 references）的 Region；`getSplitPoint` 遍历所有 Store，从**最大 Store** 取 splitPoint：

```java
  private static final Class<? extends RegionSplitPolicy> DEFAULT_SPLIT_POLICY_CLASS =
    SteppingSplitPolicy.class;

  /**
   * The region configured for this split policy. As of hbase-2.0.0, RegionSplitPolicy can be
   * instantiated on the Master-side so the Phoenix local-indexer can block default hbase behavior.
   * This is an exotic usage. Should not trouble any other users of RegionSplitPolicy.
   */
  protected HRegion region;

  /**
   * Upon construction, this method will be called with the region to be governed. It will be called
   * once and only once.
   */
  protected void configureForRegion(HRegion region) {
    Preconditions.checkState(this.region == null, "Policy already configured for region {}",
      this.region);

    this.region = region;
  }

  /** Returns true if the specified region should be split. */
  protected abstract boolean shouldSplit();

  /** Returns {@code true} if the specified region can be split. */
  protected boolean canSplit() {
    return !region.getRegionInfo().isMetaRegion() && region.isAvailable()
      && !TableName.NAMESPACE_TABLE_NAME.equals(region.getRegionInfo().getTable())
      && region.getStores().stream().allMatch(HStore::canSplit);
  }

  /**
   * @return the key at which the region should be split, or null if it cannot be split. This will
   *         only be called if shouldSplit previously returned true.
   */
  protected byte[] getSplitPoint() {
    List<HStore> stores = region.getStores();

    byte[] splitPointFromLargestStore = null;
    long largestStoreSize = 0;
    for (HStore s : stores) {
      Optional<byte[]> splitPoint = s.getSplitPoint();
      // Store also returns null if it has references as way of indicating it is not splittable
      long storeSize = s.getSize();
      if (splitPoint.isPresent() && largestStoreSize < storeSize) {
        splitPointFromLargestStore = splitPoint.get();
        largestStoreSize = storeSize;
      }
    }

    return splitPointFromLargestStore;
  }
```

`SteppingSplitPolicy.getSizeToCheck` 只有一行决定默认行为：当前 RS 上同表 Region 数为 1 时用 `initialSize`（`IncreasingToUpperBoundRegionSplitPolicy.configureForRegion` 计算：显式 `hbase.increasing.policy.initial.size`，否则 `2 × memstoreFlushSize`，默认 256MB），否则用 `getDesiredMaxFileSize()`（`hbase.hregion.max.filesize` 默认 10GB，带 jitter）：

```java
@InterfaceAudience.Private
public class SteppingSplitPolicy extends IncreasingToUpperBoundRegionSplitPolicy {
  @Override
  public String toString() {
    return "SteppingSplitPolicysuper{" + super.toString() + "}";
  }

  /**
   * @return flushSize * 2 if there's exactly one region of the table in question found on this
   *         regionserver. Otherwise max file size. This allows a table to spread quickly across
   *         servers, while avoiding creating too many regions.
   */
  @Override
  protected long getSizeToCheck(final int tableRegionsCount) {
    return tableRegionsCount == 1 ? this.initialSize : getDesiredMaxFileSize();
  }
}
```

`HRegion.checkSplit` 的组合逻辑：meta/namespace 不能 split、closing 不能 split；非 force 时必须 `splitPolicy.shouldSplit()`；取得 splitPoint 后经 `splitRestriction` 限制、校验 split row 落在 Region 内，才返回 midKey：

```java
  public Optional<byte[]> checkSplit(boolean force) {
    // Can't split META
    if (
      this.getRegionInfo().isMetaRegion()
        || TableName.NAMESPACE_TABLE_NAME.equals(this.getRegionInfo().getTable())
    ) {
      return Optional.empty();
    }

    // Can't split a region that is closing.
    if (this.isClosing()) {
      return Optional.empty();
    }

    if (!force && !splitPolicy.shouldSplit()) {
      return Optional.empty();
    }

    byte[] ret = splitPolicy.getSplitPoint();
    if (ret != null && ret.length > 0) {
      ret = splitRestriction.getRestrictedSplitPoint(ret);
    }

    if (ret != null) {
      try {
        checkRow(ret, "calculated split");
      } catch (IOException e) {
        LOG.error("Ignoring invalid split for region {}", this, e);
        return Optional.empty();
      }
      return Optional.of(ret);
    } else {
      return Optional.empty();
    }
  }
```

`HStore.getSplitPoint` 会拒绝带 reference 的 Store，返回 `storeFileManager.getSplitPoint()`；因此一个刚 split/merge 完、还持有指针文件的 Region 不会立刻再次分裂，避免把引用层级继续叠加：

```java
  public Optional<byte[]> getSplitPoint() {
    this.storeEngine.readLock();
    try {
      // Should already be enforced by the split policy!
      assert !this.getRegionInfo().isMetaRegion();
      // Not split-able if we find a reference store file present in the store.
      if (hasReferences()) {
        LOG.trace("Not splittable; has references: {}", this);
        return Optional.empty();
      }
      return this.storeEngine.getStoreFileManager().getSplitPoint();
    } catch (IOException e) {
      LOG.warn("Failed getting store size for {}", this, e);
    } finally {
      this.storeEngine.readUnlock();
    }
    return Optional.empty();
  }
```

### 3.4 Region Split 过程：父关闭、子建引用、Meta 切换

`MemStoreFlusher.flushRegion` 在 flush 成功后会 `checkSplit`，若需要就调用 `CompactSplit.requestSplit`；`HRegionServer` 的 `splits` 线程池（`hbase.regionserver.thread.split` 默认 1）执行 `SplitRequest`，`SplitRequest` 不自己切 HFile，而是向 Master 发 `RegionStateTransition READY_TO_SPLIT`（包含父 Region 与两个子 RegionInfo）；Master 的 `AssignmentManager` 提交 `SplitTableRegionProcedure`。

`SplitTableRegionProcedure.executeFromState` 的状态序列把每一步的职责写得很清楚：prepare（检查快照/表修改/Region 状态/开关）→ preSplit CP → 关闭/卸载父 Region → 检查关闭 → createDaughterRegions → 写 max sequence id 文件 → meta 前/后 CP、更新 meta → 打开子 Region → postSplit CP：

```java
  protected Flow executeFromState(MasterProcedureEnv env, SplitTableRegionState state)
    throws InterruptedException {
    LOG.trace("{} execute state={}", this, state);

    try {
      switch (state) {
        case SPLIT_TABLE_REGION_PREPARE:
          if (prepareSplitRegion(env)) {
            setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_PRE_OPERATION);
            break;
          } else {
            return Flow.NO_MORE_STATE;
          }
        case SPLIT_TABLE_REGION_PRE_OPERATION:
          preSplitRegion(env);
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_CLOSE_PARENT_REGION);
          break;
        case SPLIT_TABLE_REGION_CLOSE_PARENT_REGION:
          addChildProcedure(createUnassignProcedures(env));
          // createUnassignProcedures() can throw out IOException. If this happens,
          // it wont reach state SPLIT_TABLE_REGIONS_CHECK_CLOSED_REGION and no parent regions
          // is closed as all created UnassignProcedures are rolled back. If it rolls back with
          // state SPLIT_TABLE_REGION_CLOSE_PARENT_REGION, no need to call openParentRegion(),
          // otherwise, it will result in OpenRegionProcedure for an already open region.
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGIONS_CHECK_CLOSED_REGIONS);
          break;
        case SPLIT_TABLE_REGIONS_CHECK_CLOSED_REGIONS:
          checkClosedRegions(env);
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_CREATE_DAUGHTER_REGIONS);
          break;
        case SPLIT_TABLE_REGION_CREATE_DAUGHTER_REGIONS:
          removeNonDefaultReplicas(env);
          createDaughterRegions(env);
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_WRITE_MAX_SEQUENCE_ID_FILE);
          break;
        case SPLIT_TABLE_REGION_WRITE_MAX_SEQUENCE_ID_FILE:
          writeMaxSequenceIdFile(env);
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_PRE_OPERATION_BEFORE_META);
          break;
        case SPLIT_TABLE_REGION_PRE_OPERATION_BEFORE_META:
          preSplitRegionBeforeMETA(env);
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_UPDATE_META);
          break;
        case SPLIT_TABLE_REGION_UPDATE_META:
          updateMeta(env);
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_PRE_OPERATION_AFTER_META);
          break;
        case SPLIT_TABLE_REGION_PRE_OPERATION_AFTER_META:
          preSplitRegionAfterMETA(env);
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_OPEN_CHILD_REGIONS);
          break;
        case SPLIT_TABLE_REGION_OPEN_CHILD_REGIONS:
          addChildProcedure(createAssignProcedures(env));
          setNextState(SplitTableRegionState.SPLIT_TABLE_REGION_POST_OPERATION);
          break;
        case SPLIT_TABLE_REGION_POST_OPERATION:
          postSplitRegion(env);
          return Flow.NO_MORE_STATE;
        default:
          throw new UnsupportedOperationException(this + " unhandled state=" + state);
      }
```

`createDaughterRegions` 在表目录下为两个子 Region 创建 splits 目录，对每个 HFile 调用 `splitStoreFile` 生成上半/下半引用，`commitDaughterRegion` 提交引用文件；然后在 `updateMeta` 中 `AssignmentManager.markRegionAsSplit(parent, parentRS, daughterOne, daughterTwo)` 把父 Region 标记为 split 并在 `hbase:meta` 中写入两个 daughters，随后由 AssignProcedure 打开它们：

```java
  public void createDaughterRegions(final MasterProcedureEnv env) throws IOException {
    final MasterFileSystem mfs = env.getMasterServices().getMasterFileSystem();
    final Path tabledir = CommonFSUtils.getTableDir(mfs.getRootDir(), getTableName());
    final FileSystem fs = mfs.getFileSystem();
    HRegionFileSystem regionFs = HRegionFileSystem.openRegionFromFileSystem(
      env.getMasterConfiguration(), fs, tabledir, getParentRegion(), false);
    regionFs.createSplitsDir(daughterOneRI, daughterTwoRI);

    Pair<List<Path>, List<Path>> expectedReferences = splitStoreFiles(env, regionFs);

    assertSplitResultFilesCount(fs, expectedReferences.getFirst().size(),
      regionFs.getSplitsDir(daughterOneRI));
    regionFs.commitDaughterRegion(daughterOneRI, expectedReferences.getFirst(), env);
    assertSplitResultFilesCount(fs, expectedReferences.getFirst().size(),
      new Path(tabledir, daughterOneRI.getEncodedName()));

    assertSplitResultFilesCount(fs, expectedReferences.getSecond().size(),
      regionFs.getSplitsDir(daughterTwoRI));
    regionFs.commitDaughterRegion(daughterTwoRI, expectedReferences.getSecond(), env);
    assertSplitResultFilesCount(fs, expectedReferences.getSecond().size(),
      new Path(tabledir, daughterTwoRI.getEncodedName()));
  }
```

`HRegionFileSystem.splitStoreFile` 创建引用文件：文件名是原 HFile 名加父 Region 编码后缀，落在子 Region 的 splits 目录；检查 splitRow 与 HFile 首尾 key：若 splitRow 落在 HFile 之外，则不需要给该子 Region 建引用（数据全在另一半）；如果 splitRow 恰好落在边界外，甚至可以用 HFileLink 直接链接；引用在后续 Compaction/reference 计数清理前保留：

```java
    // Write reference with same file id only with the other region name as
    // suffix and into the new region location (under same family).
    Path p = new Path(splitDir, f.getPath().getName() + "." + parentRegionName);
    if (fs.exists(p)) {
      LOG.warn("Found an already existing split file for {}. Assuming this is a recovery.", p);
      return p;
    }
    boolean createLinkFile = false;
    if (splitPolicy == null || !splitPolicy.skipStoreFileRangeCheck(familyName)) {
      // Check whether the split row lies in the range of the store file
      // If it is outside the range, return directly.
      f.initReader();
      try {
        Cell splitKey = PrivateCellUtil.createFirstOnRow(splitRow);
        Optional<Cell> lastKey = f.getLastKey();
        Optional<Cell> firstKey = f.getFirstKey();
        if (top) {
          // check if larger than last key.
          // If lastKey is null means storefile is empty.
          if (!lastKey.isPresent()) {
            return null;
          }
          if (f.getComparator().compare(splitKey, lastKey.get()) > 0) {
            return null;
          }
          if (firstKey.isPresent() && f.getComparator().compare(splitKey, firstKey.get()) <= 0) {
            LOG.debug("Will create HFileLink file for {}, top=true", f.getPath());
            createLinkFile = true;
          }
```

注意：**Split 不修改父 HFile 的内容，也不把父 HFile 拷贝成两份**。子 Region 只是通过 Reference 的 top/bottom 区间读父文件的一部分；H3 的 `StoreFileReader` 在读取 reference 时按引用边界过滤。父 Region 关闭后，两个子 Region 都打开前，meta 是唯一权威；这正是 H1 中所说"Region 迁移/分裂不等于 HDFS 数据整体搬家"的具体实现。

### 3.5 Region Merge 过程：相邻范围 + reference + Meta 切换

Merge 要求同表、相邻或（force 时）重叠、非 default replica、在线 Region，且不能有重复；`checkRegionsToMerge` 还检查 Region 没有 `hbase:meta` merge qualifier：

```java
  private static void checkRegionsToMerge(MasterProcedureEnv env, final RegionInfo[] regions,
    final boolean force) throws MergeRegionException {
    long count = Arrays.stream(regions).distinct().count();
    if (regions.length != count) {
      throw new MergeRegionException("Duplicate regions specified; cannot merge a region to "
        + "itself. Passed in " + regions.length + " but only " + count + " unique.");
    }
    if (count < 2) {
      throw new MergeRegionException("Need two Regions at least to run a Merge");
    }
    RegionInfo previous = null;
    for (RegionInfo ri : regions) {
      if (previous != null) {
        if (!previous.getTable().equals(ri.getTable())) {
          String msg = "Can't merge regions from different tables: " + previous + ", " + ri;
          LOG.warn(msg);
          throw new MergeRegionException(msg);
        }
        if (!force && !ri.isAdjacent(previous) && !ri.isOverlap(previous)) {
          String msg = "Unable to merge non-adjacent or non-overlapping regions '"
            + previous.getShortNameToLog() + "', '" + ri.getShortNameToLog() + "' when force=false";
          LOG.warn(msg);
          throw new MergeRegionException(msg);
        }
      }

      if (ri.getReplicaId() != RegionInfo.DEFAULT_REPLICA_ID) {
        throw new MergeRegionException("Can't merge non-default replicas; " + ri);
      }
      try {
        checkOnline(env, ri);
      } catch (DoNotRetryRegionException dnrre) {
        throw new MergeRegionException(dnrre);
      }

      previous = ri;
    }
  }
```

`MergeTableRegionsProcedure.executeFromState` 的状态机：prepare（快照/表修改/merge switch、表级 merge 开关、Region online/mergeable、merge 引用检查）→ preMerge CP → 关闭父 Region → checkClosed → createMergedRegion → 写 max sequence id → preMergeCommit/update meta → postMergeCommit → 打开 merged Region → post：

```java
  protected Flow executeFromState(final MasterProcedureEnv env, MergeTableRegionsState state) {
    LOG.trace("{} execute state={}", this, state);
    try {
      switch (state) {
        case MERGE_TABLE_REGIONS_PREPARE:
          if (!prepareMergeRegion(env)) {
            assert isFailed() : "Merge region should have an exception here";
            return Flow.NO_MORE_STATE;
          }
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_PRE_MERGE_OPERATION);
          break;
        case MERGE_TABLE_REGIONS_PRE_MERGE_OPERATION:
          preMergeRegions(env);
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_CLOSE_REGIONS);
          break;
        case MERGE_TABLE_REGIONS_CLOSE_REGIONS:
          addChildProcedure(createUnassignProcedures(env));
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_CHECK_CLOSED_REGIONS);
          break;
        case MERGE_TABLE_REGIONS_CHECK_CLOSED_REGIONS:
          checkClosedRegions(env);
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_CREATE_MERGED_REGION);
          break;
        case MERGE_TABLE_REGIONS_CREATE_MERGED_REGION:
          removeNonDefaultReplicas(env);
          createMergedRegion(env);
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_WRITE_MAX_SEQUENCE_ID_FILE);
          break;
        case MERGE_TABLE_REGIONS_WRITE_MAX_SEQUENCE_ID_FILE:
          writeMaxSequenceIdFile(env);
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_PRE_MERGE_COMMIT_OPERATION);
          break;
        case MERGE_TABLE_REGIONS_PRE_MERGE_COMMIT_OPERATION:
          preMergeRegionsCommit(env);
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_UPDATE_META);
          break;
        case MERGE_TABLE_REGIONS_UPDATE_META:
          updateMetaForMergedRegions(env);
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_POST_MERGE_COMMIT_OPERATION);
          break;
        case MERGE_TABLE_REGIONS_POST_MERGE_COMMIT_OPERATION:
          postMergeRegionsCommit(env);
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_OPEN_MERGED_REGION);
          break;
        case MERGE_TABLE_REGIONS_OPEN_MERGED_REGION:
          addChildProcedure(createAssignProcedures(env));
          setNextState(MergeTableRegionsState.MERGE_TABLE_REGIONS_POST_OPERATION);
          break;
        case MERGE_TABLE_REGIONS_POST_OPERATION:
          postCompletedMergeRegions(env);
          return Flow.NO_MORE_STATE;
        default:
          throw new UnsupportedOperationException(this + " unhandled state=" + state);
      }
```

`HRegionFileSystem.mergeStoreFile` 为每个原 HFile 在新 Region 的 merges 目录创建 `Reference.createTopReference(mergedRegion.startKey)`（整体引用，不做半文件切分），然后 `commitMergedRegion` 把引用放进 StoreFileTracker；`createMergedRegion` 遍历所有待合并 Region 的所有 family/HFile 生成引用，并在 RegionStates 里登记 MERGING_NEW：

```java
  public Path mergeStoreFile(RegionInfo mergingRegion, String familyName, HStoreFile f,
    StoreFileTracker tracker) throws IOException {
    Path referenceDir = new Path(getMergesDir(regionInfoForFs), familyName);
    // A whole reference to the store file.
    Reference r = Reference.createTopReference(mergingRegion.getStartKey());
    // Add the referred-to regions name as a dot separated suffix.
    // See REF_NAME_REGEX regex above. The referred-to regions name is
    // up in the path of the passed in <code>f</code> -- parentdir is family,
    // then the directory above is the region name.
    String mergingRegionName = mergingRegion.getEncodedName();
    // Write reference with same file id only with the other region name as
    // suffix and into the new region location (under same family).
    Path p = new Path(referenceDir, f.getPath().getName() + "." + mergingRegionName);
    tracker.createReference(r, p);
    return p;
  }
```

合并完成后，原 Region 目录不会被立即物理删除：HBase 会保留 parent references，等 Compaction 处理引用并释放后，CatalogJanitor 等清理流程才会删除父目录/旧 Region 元数据。因此 **Merge 也不是数据搬迁**；它把"读/写路由"从多个小 Region 收敛到一个大 Region，代价是后续 Compaction 需要消化 references，且合并前必须等每个原 Region 的引用/合并开关检查通过。

---

## 四、关键流程走读

### 4.1 Minor Compaction 端到端

1. **触发**：flush 完成后 `MemStoreFlusher.flushRegion` 依据 `flushResult.isCompactionNeeded()` / `region.checkSplit()` 调 `CompactSplit`；`CompactionChecker` 周期调 `HStore.needsCompaction()` 或 major 检查；用户 `compact()` 直接调 `HStore.requestCompaction`。
2. **选择**：`HStore.requestCompaction` → `storeEngine.createCompaction` → `CompactionContext.select` → `SortedCompactionPolicy.selectCompaction`：eligible 文件（排除 compacting）、`skipLargeFiles`、`createCompactionRequest`（默认 Exploring 枚举区间、按 ratio/大小选最佳集合）、`removeExcessFiles`；`HStore` 把选中文件放入 `filesCompacting`，得到 `CompactionRequestImpl`。
3. **排队**：`CompactSplit.requestCompactionInternal` 先 `selectNow`；根据 `store.throttleCompaction(request.getSize())` 选择 `longCompactions` 或 `shortCompactions` 线程池（默认各 1 线程，可由 `hbase.regionserver.thread.compaction.large/small` 调），提交 `CompactionRunner`。
4. **执行**：`HRegion.compact` → `HStore.compact` → `CompactionContext.compact` → `DefaultCompactor.compact`：`StoreFileScanner` 打开选中 HFile，`StoreScanner` 做 `ScanType.COMPACT_*` 扫描，`StoreFileWriter` 写新 HFile 到 `.tmp`；扫描时用 `smallestReadPoint` 处理并发读写/MVCC。
5. **提交**：`HStore.doCompaction`：`commitStoreFiles` 提交新文件；`replaceStoreFiles` 替换旧文件列表并写 Compaction WAL marker；`refreshStoreSizeAndTotalBytes`；`finishCompactionRequest` 解锁 compacting。失败时 `abortWriter` 清理临时文件，原 files 保留，可重试。
6. **效果**：文件数减少、读放大下降；但旧数据读/写/删空间在合并期间存在，HDFS 临时占用上升；`MemStoreFlusher` 若发现 StoreFile 过多，也会在 flush 前连系 compaction/split（见 H2 的 `blockingStoreFiles`）。

### 4.2 Major Compaction：什么时候真删 deletes/旧版本？

- `CompactionRequestImpl.setIsMajor(isMajor, isAllFiles)`：`isAllFiles` 是所有候选文件是否全部参与；`isMajor` 是目标为 major。`isAllFiles` 才决定 `Compactor` 使用 `COMPACT_DROP_DELETES`；如果只是 major 请求但因 maxFiles=10 或 skipLargeFiles 没能全选，仍然用 `COMPACT_RETAIN_DELETES`，不会丢 Delete/TTL 所需上下文。
- `SortedCompactionPolicy.selectCompaction` 只有在 `candidateSelection.size() < maxFilesToCompact` 时才把 `isTryingMajor` 置真（除非用户 force 且全文件），所以文件很多时可能先做几轮 minor（把文件数压到 10 以下），后续再由 major 清理。
- 默认定时 major 周期 7 天 ±50% jitter；`hbase.hregion.majorcompaction=0` 关闭定时 major，转由运维/外部调度。用户 major 会 `triggerMajorCompaction`，但 `selectCompaction` 仍受 `skipLargeFiles`/maxFiles 约束。
- Major 同时清理 TTL 过期 Cell、超出 `maxVersions` 的版本和 Delete 墓碑（具体由 `CompactionScanQueryMatcher` 的 `ScanType` 和 `ColumnTracker` 决定）；完成之前旧 HFile 仍在，读路径仍按 H3 的 matcher 过滤，不会"读提前看到被删掉的数据"。

### 4.3 Region Split 端到端

1. **判断**：`MemStoreFlusher.flushRegion` 或外部 `checkSplit` 调用 `HRegion.checkSplit`；`splitPolicy.shouldSplit()`（默认 Stepping：同 RS 上同表 Region 数决定 256MB 或 10GB）；`getSplitPoint` 取最大 Store 的 midKey；`HRegion` 校验并返回 midKey。
2. **请求**：`CompactSplit.requestSplit(region)` 检查 `shouldSplitRegion`（在线 Region 数 < `regionSplitLimit`，默认 1000，90% 时告警）和优先级；把 `SplitRequest` 提交到 `splits` 线程；`SplitRequest.requestRegionSplit` 向 Master 发送 `READY_TO_SPLIT` + 两个子 RegionInfo，不直接操作目录。
3. **Master 过程**：`SplitTableRegionProcedure`：`prepareSplitRegion` 检查 snapshot/table modify/状态/开关，把 RegionState 置 `SPLITTING`；关闭父 Region（`createUnassignProcedures`）；`createDaughterRegions` 生成 splits 下 reference 文件并 commit；写 `max sequence id file`；`updateMeta` 调 `AssignmentManager.markRegionAsSplit` 在 `hbase:meta` 写入子 Region；`createAssignProcedures` 打开两个 daughters；`postSplitRegion` 完成。
4. **数据面**：父 HFile 未搬迁；子 Region 的 `Reference` 有 top/bottom 标记和 splitRow，读取时只扫描对应区间；子 Region 首次打开/后续 Compaction 会把 reference 参与合并，最终变成各自独立的 HFile；旧父目录/无用 reference 由清理流程回收。
5. **失败/反向**：prepare/关闭/创建阶段可回滚（`rollbackState`），但 `updateMeta`/`openChildRegions` 后进入 point-of-no-return，不能回滚，只能重试完成；这也是 Split/SCP 都在 ProcedureExecutor 上执行、可恢复的原因（H5）。

### 4.4 Region Merge 端到端

1. **发起**：`Admin.mergeRegionsAsync`/工具/Normalizer 提交 `MergeTableRegionsProcedure`；`checkRegionsToMerge` 检查至少 2 个、去重、同表、相邻/重叠、默认 replica、online；prepare 检查 snapshot/table modify、merge 开关（集群/表级）、Region 无 merge qualifier、Region 可 merge。
2. **关闭与引用**：`createUnassignProcedures` 关闭并卸载原 Region；`createMergedRegion` 在表目录为新 Region 创建目录，遍历原 Region 每个 CF 的 HFile，在 `merges/<family>` 下创建 `Reference.createTopReference` 引用，`commitMergedRegion` 写入 tracker；`writeMaxSequenceIdFile` 保证重放/sequence id 对齐。
3. **Meta 与打开**：`preMergeRegionsCommit` → `updateMetaForMergedRegions` 更新 `hbase:meta`（删除父条目，写入 merged Region）→ `postMergeRegionsCommit` → `createAssignProcedures` 打开 merged Region。
4. **收尾**：原 Region 目录/引用在后续清理与 compaction 中回收；`hasMergeRegions` 阻止合并未清理的父 Region；`hbase:meta` 的 merge qualifier 清理后才能再次 merge。
5. **Normalizer**：Master 的 Normalizer 可自动发起 split/merge。默认 `hbase.table.normalization.enabled=false`（表级可覆盖）；`hbase.normalizer.merge.enabled=true`（开启归一化后允许 merge），`hbase.normalizer.merge.min.region.count=3`、`min_region_age.days=3`、`min_region_size.mb=1`、`max_request_max_number_of_regions=100`。

### 4.5 故障/边界

| 场景 | 机制 | 结果 |
|---|---|---|
| Compaction 中断/失败 | `Compactor` 写 `.tmp`，`finished=false` → `abortWriter`；旧 HFiles 保留 | 无数据丢失；重试；成功后才 replace + WAL marker |
| RS 重启时 compaction 中 | 新 RS 依据 compaction marker/文件目录和 reference 清理；幂等 | 重复输出/残留 tmp 被忽略/清理 |
| StoreFile 过多阻塞 flush | `blockingStoreFiles=16`、`blockingWaitTime=90s`；先请求 Compaction/Split | 写入阻塞窗口变短；避免 HFile 爆炸；需排查 compaction 吞吐 |
| Split 中 RS 挂 | ProcedureExecutor 重试/恢复；父 Region 状态、子目录/引用、meta 操作是分步的；`updateMeta` 后不可回滚 | 重试完成或依赖 SCP/Assignment 恢复；不会出现两份父 Region 同时读写 |
| 有 reference 时又触发 split | `HStore.canSplit()`/`getSplitPoint` 拒绝；`canSplit` 要求所有 Store 可 split | 等 Compaction 处理 references 后再 split |
| Merge 被拒 | merge switch 关闭、表关闭 merge、存在 merge qualifier、非相邻、非 online、非 default replica、快照/表修改中 | 返回错误/跳过；先在表/集群打开 merge、等待引用清理或做 major compact |
| Normalizer 未生效 | `hbase.table.normalization.enabled` 默认 false；表级属性未打开；min region count/age/size 条件不满足 | 手动 merge/split 或显式开启；不要期望默认自动合并 |

---

## 五、设计取舍

- **Exploring vs RatioBased**：RatioBased 只从最老文件起向后选后缀，简单、O(n)；Exploring 枚举所有 start/end 组合（n≤10 时约 55 个子区间），优先"一次消掉更多文件、总 I/O 更小"，对倾斜的文件大小更有效；代价是选择阶段 CPU 略高（相对 HFile I/O 可忽略）。默认用 Exploring，是在读放大下降速度与 Compaction 频次之间做更细的权衡；文件数/区间极端大时仍受 maxFiles=10 限制。
- **min 3 / max 10 / ratio 1.2**：`min=3` 让小文件先攒一攒，避免每两个文件就 compaction；`max=10` 控制单次重写规模与 tail latency；ratio 1.2 保证合并集合的大小关系合理，不把巨大文件反复搭进小 compaction。调大 max/降低 ratio 会让单次 compaction 更"重"但减少次数；调太小则 compaction 频繁、写放大高。
- **off-peak ratio 5.0**：夜间允许更宽松的 ratio，使更大的文件集合也能被合并，利用低峰 I/O 清理积压；只在配置了 `hbase.offpeak.start/end.hour` 时生效（默认 -1 关闭）；`throttle` 默认 2.5GB 左右，用来把大 compaction 放到 long pool，避免短请求（小 compaction）排队。
- **major 7 天 ±50% + 0 关闭**：major 重写整个 Store 的所有 HFile、清 Delete/TTL，成本最大；固定周期+jitter 防止全局同一时刻 major 风暴、给运维留手动抽象；`0` 禁用定时 major 后，需要外部调度或接受 Delete/TTL 清除延迟。是否真正删 deletes 还要求 `isAllFiles=true`，不能把"major 请求"与"彻底清理"画等号。
- **split 阈值按 RS 局部 Region 数**：`SteppingSplitPolicy` 用"当前 RS 上同表 Region 数"而不是全局 Region 数，目的是让新建表快速扩散到多个 RS（第一个区域 256MB 就触发），同时防止已经分散后继续切太碎（随后用 10GB 上限）。它带来一个反直觉：Region 分布不均/同 RS 上 Region 数不同，会让表在不同 RS 的切分阈值不同；`hbase.hregion.max.filesize` 是软阈值（带 ±12.5% jitter，可被 `hbase.hregion.split.overallfiles=false` 按最大 Store 判断），不是"超过就保证切"。
- **为什么 split/merge 用 Reference 而不是复制**：HDFS 上复制 GB 级 HFile 会同时打爆网络与 DataNode 空间；Reference 是廉价的小文件，指向父 HFile 的 byte range，split/merge 因此快速、元数据主导。代价是：
  1. 读路径需通过 reference 解析父文件并按边界过滤（H3 的 StoreFileReader/StoreFileScanner）；
  2. 引用文件让 Region 暂时不能再 split；
  3. 只有 Compaction 把 references 合并/重写后，父文件空间才能释放；父目录清理由 CatalogJanitor/Compactor 配合，不能手动删。
- **自动 split vs 手动/预分区**：自动 split 适合从 1 个 Region 起步、不确定 RowKey 分布的表；写热点/大表更适合预分区（H7），避免早期反复 split 产生 references 和 compaction 压力。merge 适合事后收敛过多小 Region、降低 meta/RegionServer 开销；表默认 Normalizer 关闭，自动 merge 只能作为运维策略显式启用。

---

## 六、生产视角

### 6.1 默认值速查（HBase 2.6.7）

```properties
# hbase-default.xml / CompactionConfiguration / DefaultStoreEngine / CompactSplit 默认值（节选）
hbase.hstore.compaction.min=3
hbase.hstore.compaction.max=10
hbase.hstore.compaction.ratio=1.2
hbase.hstore.compaction.ratio.offpeak=5.0
hbase.hstore.compaction.min.size=134217728
hbase.hstore.compaction.max.size=9223372036854775807
hbase.hregion.majorcompaction=604800000
hbase.hregion.majorcompaction.jitter=0.50
hbase.regionserver.thread.compaction.throttle=2684354560
hbase.hregion.max.filesize=10737418240
hbase.hregion.max.filesize.jitter=0.25
hbase.hregion.split.overallfiles=false
hbase.regionserver.regionSplitLimit=1000
hbase.regionserver.region.split.policy=org.apache.hadoop.hbase.regionserver.SteppingSplitPolicy
hbase.regionserver.thread.compaction.small=1
hbase.regionserver.thread.compaction.large=1
hbase.regionserver.thread.split=1
hbase.table.normalization.enabled=false
hbase.normalizer.merge.enabled=true
hbase.normalizer.merge.min.region.count=3
hbase.normalizer.merge.min_region_age.days=3
hbase.normalizer.merge.min_region_size.mb=1
```

| 配置/常量 | 默认值 | 作用/注意 |
|---|---|---|
| `hbase.hstore.compaction.min` / `.max` | 3 / 10 | minor compaction 的候选文件数上下限；旧键 `hbase.hstore.compactionThreshold=3` 仍被读取（`min` 未配置时） |
| `hbase.hstore.compaction.ratio` / `.ratio.offpeak` | 1.2 / 5.0 | 文件大小与其余文件总和的比例；off-peak 5.0 更激进，需配 `hbase.offpeak.start.hour/end.hour`（默认 -1 关） |
| `hbase.hstore.compaction.min.size` / `.max.size` | 128MB / `Long.MAX` | 小于 min 的文件可直接入选；大于 max 的文件 minor 跳过（默认不限制）；`hbase.hstore.compaction.max.size.offpeak` 可另设 |
| `hbase.hregion.majorcompaction` / `.jitter` | 7 天 / 0.5 | 周期 major（±50% jitter）；设 0 关闭定时 major；`hbase.regionserver.compactionChecker.majorCompactPriority` 控制优先级 |
| `hbase.regionserver.thread.compaction.throttle` | 2.5GB（2×10×128MB） | compaction size 超过它进 long pool；`hbase.regionserver.thread.compaction.small/large` 默认各 1 线程 |
| `hbase.hstore.defaultengine.compactionpolicy.class` | `ExploringCompactionPolicy` | 替换默认策略；`hbase.hstore.compaction.date.tiered.*` 为可选的日期分层策略（默认不启用） |
| `hbase.hregion.max.filesize` / `.jitter` | 10GB / 0.25（±12.5%） | 默认 split 阈值基准；`hbase.hregion.split.overallfiles=false` 时按最大 Store 判断，true 按 Region 总大小 |
| `hbase.regionserver.region.split.policy` | `SteppingSplitPolicy` | 首个同表 Region 阈值 256MB（2×flush），否则 10GB±jitter；其他可选 ConstantSize/Busy/Disabled/KeyPrefix/DelimitedKeyPrefix 等 |
| `hbase.regionserver.regionSplitLimit` | 1000 | RS 在线 Region 数软上限；超过 90% 只告警，达到后不再自动 split |
| `hbase.regionserver.thread.split` | 1 | RS 执行 SplitRequest（发 Master 状态转移）的线程数；不是实际搬迁数据线程 |
| `hbase.table.normalization.enabled` / `hbase.normalizer.merge.enabled` | false / true | Normalizer 默认关闭；开启后自动 merge 仍要求 region count≥3、age≥3 天、size≥1MB 等 |
| `hbase.hstore.blockingStoreFiles` / `blockingWaitTime`（H2 已见） | 16 / 90s | StoreFile 过多会延迟 flush 并请求 Compaction/Split；compaction 积压会反压写入 |
| `hbase.regionserver.compaction.enabled` | true | 全局/表级 `COMPACTION_ENABLED` 关闭时， compaction 请求被跳过；排查时注意 |

### 6.2 常用检查

- `hbase shell`：`compact '表名'`/`major_compact '表名'` 触发手动 compaction；`list_regions '表名'` 看 Region 分布；`describe '表名'` 看表级 `COMPACTION_ENABLED`、split policy 等；`status 'detailed'` 看 RegionServer 负载。`Admin.mergeRegionsAsync`（或管理工具）发起 merge。
- HDFS：`hdfs dfs -ls -R /hbase/data/<ns>/<table>/<region>/<family>` 看 HFile 数量、`.tmp`、`splits`/`merges` 目录与 reference 文件（文件名带 `.父/子Region编码` 后缀）；`hbase:meta` 中 Region 状态/范围用于核对 split/merge 结果。
- 日志关键词：`Starting compaction of`、`Completed`、`Compaction`、`major compaction`、`Splitting`、`split`、`merge`、`Too many store files`、`CompactionChecker`、`normalizer`。
- 指标观察：Compaction 队列长度/耗时/输入输出字节、StoreFile 数量与大小分布、major compaction 频率、split/merge 次数、HDFS 临时空间、写阻塞时间、Region 数。

### 6.3 常见问题与处理

| 现象 | 常见原因 | 处理思路 |
|---|---|---|
| 读性能逐渐变差（H3 的读放大） | StoreFile 数量增多、Compaction 不跑/被禁用；Region 内 HFile 分布/大文件比例失衡；major 被 maxFiles/TTL/ratio 阻挡 | 看 StoreFile 数与 `Completed compaction` 日志；检查 `compaction.enabled`、`blockingStoreFiles`、long/short 队列；临时 `compact`/`major_compact` 需避开高峰；评估 ratio/offpeak/min/max 与 Region 大小 |
| 写延迟升高/写阻塞（`Too many store files`） | Compaction 吞吐不足，flush 被 `blockingStoreFiles=16` 延迟；RS CPU/磁盘/队列饱和；Region 过大或写倾斜 | 查 Compaction 队列与 `starting compaction` 耗时、Region 大小与 RowKey 热点；增加 compaction 线程/磁盘吞吐（谨慎），优先生成更均匀的预分区/降低写放大 |
| 周期性 major 引发 I/O 风暴/GC | 默认 7 天 major ±50% + 同时 flush/COMPACTION 并发；大 Store 重写；HDFS/网络拥塞 | 评估 `hbase.hregion.majorcompaction=0` 后手动/低峰调度 major；调 jitter/线程/吞吐控制；大 Region/大表预分区；监控临时空间与 compaction 输入字节 |
| 自动 split 不触发/表只有一个 Region | 默认 Stepping：首个 Region 阈值 2×flush=256MB（不是 10GB）；`hbase.hregion.max.filesize` 过大；`overallfiles=false` 按最大 Store；Store 带 reference 不能 split；`regionSplitLimit` 限制；split policy 被改 Disabled/Constant/Busy | 看 Region 大小/StoreFile 最大 Store、`checkSplit` 日志与 policy 类；确认不是只有 1 个 Region 的 256MB 阈值在等待；检查 `regionSplitLimit`/references/开关 |
| Region 数过多、Meta 压力/负载碎 | 自动 split 反复触发；无 merge/normalizer；RowKey/预分区粒度太细 | 用 `Admin.mergeRegionsAsync` 合并相邻小 Region；显式开启 Normalizer 并调整 min count/age/size；做预分区规划（H7）；不要手工删 Region 目录 |
| Merge 失败/被跳过 | 集群或表 merge switch 关闭；Region 不是相邻/重叠、非 default replica、非 online；存在未清理 merge reference（`hasMergeRegions`）；快照/表修改中 | 检查 `MergeTableRegionsProcedure` 失败状态与 `hbase:meta` merge qualifier；先 `major_compact` 清理/等待 CatalogJanitor；确认开关和 Region 状态；不要强删父目录 |
| Split 后 Region 无法继续 split/出现父引用 | 转发后子 Region 仍有 reference（`HStore.getSplitPoint` 拒绝）；父文件未清理 | 等 Compaction 处理 references；必要时 major compact 子 Region；确认没有遗留 splits 目录/错误引用；`hbase.hbck` 类工具核对 Meta/HDFS 一致性 |
| Region 合并/分裂后 Meta 与 HDFS 不一致 | procedure 中途失败/RS 挂；Meta 写成功但子目录未完成 | 依赖 ProcedureExecutor 重试/SCP 恢复（H5）；检查 `hbase:meta` 的 Region 状态、HDFS splits/merges 目录、Master 日志；不要直接删除 `.regioninfo`/reference 文件 |
| 开启 Normalizer 后仍不 merge | `hbase.table.normalization.enabled` 默认 false；表未设 normalization；region count/age/min size 不满足；merge switch 关闭；存在 references | 逐条核对表/集群开关与阈值（min 3 个、age 3 天、size 1MB）；先清理 references；用 `merge_region`/Admin 手动验证一次 |

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| minor 和 major compaction 的区别？ | minor 按策略选子集、尽量压低文件数；major 目标是全部文件、`isAllFiles` 时用 `COMPACT_DROP_DELETES` 清 Delete/TTL/旧版本；major 也受 maxFiles/ratio 约束，不保证一次处理所有文件 | `SortedCompactionPolicy.selectCompaction`、`Compactor.getScanType`、`RatioBasedCompactionPolicy.shouldPerformMajorCompaction` |
| 默认 compaction 策略是哪个？选择逻辑？ | 2.6.7 默认 `ExploringCompactionPolicy`：枚举子区间、maxFiles=10/min=3、超 maxSize 排除、按 ratio 检查、优先多文件再小 size；stuck 选最小集合 | `DefaultStoreEngine`、`ExploringCompactionPolicy.applyCompactionPolicy` |
| 为什么 Compaction 不会丢数据？ | 先写 `.tmp` 新 HFile → 提交/替换 → 写 Compaction WAL marker → 删除旧文件；失败 `abortWriter` 保留旧文件；marker 使 RS 故障后重放幂等 | `HStore.compact/doCompaction/replaceStoreFiles`、`Compactor` |
| Split 为什么不复制数据？ | 父 Region 关闭，子 Region 的 splits 目录生成指向父 HFile 的 Reference/HFileLink；Meta 写两个子 Region 后打开；后续 Compaction 才实体化 | `HRegionFileSystem.splitStoreFile`、`SplitTableRegionProcedure.createDaughterRegions` |
| 默认 split 阈值多少？ | `SteppingSplitPolicy`：当前 RS 上同表仅 1 个 Region → 2×flush（256MB）；否则 `hbase.hregion.max.filesize`（10GB ±12.5% jitter）；按最大 Store 或总大小（overallfiles 默认 false） | `SteppingSplitPolicy`、`IncreasingToUpperBoundRegionSplitPolicy`、`ConstantSizeRegionSplitPolicy` |
| Merge 的前置条件？ | 同表、相邻/重叠、在线、默认副本；merge switch/表级开关打开；无未清理 merge qualifier；快照/表修改中拒绝 | `MergeTableRegionsProcedure.checkRegionsToMerge/prepareMergeRegion` |
| Merge 后的 HFile 何时消失？ | 合并创建 top reference 指向原 HFile；父 Region 被关闭，CatalogJanitor/Compaction 清理引用后删除父目录；不会在 Merge 瞬间复制/重写数据 | `HRegionFileSystem.mergeStoreFile`、`MergeTableRegionsProcedure.createMergedRegion` |
| Compaction 与读放大的关系？ | Compaction 减少 HFile 数、清理 Tombstone/TTL/旧版本 → H3 的候选文件数、seek 次数、扫描 Cell 数下降；但写 I/O/临时空间增加，且 split/merge 产生的 reference 也要靠 Compaction 消化 | `HStore`/`CompactSplit`/`CompactionConfiguration`（与 H3 读路径联动） |

---

## 八、写在最后

把 H4 压缩成两句：**Compaction 是 LSM 的整理器——默认 `ExploringCompactionPolicy` 在 min/max/ratio/size 约束下选一组 HFile 重新归并，`isAllFiles` 才真正丢 Delete/TTL/旧版本；先写临时文件、提交、写 WAL marker 再删旧文件，读放大下降、写放大和临时空间上升。Split/Merge 是 Region 范围的路由调整——默认 Stepping 在局部 Region 数 1 个时用 256MB、否则用 10GB；Split 关父、建子引用、写 Meta、开子；Merge 关相邻父、建新引用、写 Meta、开新 Region；二者都不复制 HFile，后续 Compaction 消化 references，CatalogJanitor 收尾。**

下一篇 **H5 · 高可用与恢复：ZooKeeper、Procedure V2 与 WAL 分裂**，从 `ProcedureExecutor` 状态机和 `ServerCrashProcedure` 开始，讲 RegionServer 崩溃后 WAL 如何 split/replay、Region assignment 如何重做、以及 Master 故障切换与 Procedure 恢复。

> **本文校验**：HBase 2.6.7（`rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）；代码片段均来自对应源码文件（节选），默认值来自 `hbase-default.xml`、`HConstants`、`CompactionConfiguration`、`DefaultStoreEngine`、`CompactSplit`、`ConstantSizeRegionSplitPolicy`、`SteppingSplitPolicy`、`HRegionServer` 等；关于策略类默认值以 `DefaultStoreEngine` 源码为准。
