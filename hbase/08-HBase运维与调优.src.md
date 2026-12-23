# HBase 源码深挖 ⑧/8 · HBase 运维与调优：内存预算、Flush/Compaction、BlockCache 与故障处置

**HBase 调优不是背一组"最优参数"，而是给 RegionServer 做一份收支平衡的预算**：堆内存要分给 MemStore（默认 40%）、BlockCache（默认 40%）并留出空闲堆给 RPC/GC/其他对象；磁盘/IO 要分给 WAL sync、Flush、Compaction、WAL 分裂与复制；CPU/线程要分给 RPC handlers、FlushHandler、Compaction、Split、WAL sync。HBase 2.6.7 中，`HRegionServer` 启动时先 `MemorySizeUtil.validateRegionServerHeapMemoryAllocation(conf)` 校验内存比例，再创建 `BlockCache`、`MemStoreFlusher`、`HeapMemoryManager`、`CompactSplit`；Region 内 `HRegion.shouldFlushStore` 按"未 Flush 的编辑数/最老编辑时间"决定 Flush，`MemStoreFlusher.reclaimMemStoreMemory` 在全局 MemStore 高于高水位（默认 0.4×堆，lower limit 0.95）时阻塞写并唤醒 Flush；`hbase.hstore.blockingStoreFiles` 默认 **16**、`hbase.hstore.blockingWaitTime` 默认 **90000ms** 会在 StoreFile 过多时延迟 Flush 并请求 Split/Compaction。BlockCache 默认 `LRU`（`LruBlockCache`，堆内 0.4），2.6.7 可选 `IndexOnlyLRU`/`TinyLFU`/`AdaptiveLRU`，`BucketCache` 默认**不启用**且只支持 combined 模式；`HeapMemoryManager` 虽默认启动 Chore，但未配置 min/max 区间时 `tunerOn=false`，不会自动调。故障侧仍回到 H1–H7：RS 失联走 SCP（H5），读点/MVCC 卡住看 `STUCK for` 与长 Scanner（H6），索引/CP 异常看 `hbase.coprocessor.abortonerror` 与 bulk load（H7）。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 8 篇（扩展 3/3），也是 HBase 子系列收官。H1 讲了三层骨架/ZK，H2 写路径 WAL/MemStore，H3 读路径 BlockCache，H4 Compaction/Split/Merge，H5 高可用/Procedure V2/WAL 分裂，H6 MVCC 与并发读写，H7 RowKey/预分区/二级索引与 Coprocessor。本篇不再重复机制细节，而是把前面的源码结论落到**内存预算、Flush/Compaction 运维、BlockCache 选型、RPC/Scanner 隔离、故障处置与容量规划**，给出 2.6.7 的默认值、关键源码开关和能落地的检查清单。
>
> **源码版本**：Apache HBase **2.6.7**（tag `rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）。涉及 `regionserver/HRegionServer.java`、`regionserver/HeapMemoryManager.java`、`regionserver/MemStoreFlusher.java`、`regionserver/HRegion.java`、`regionserver/HStore.java`、`io/hfile/BlockCacheFactory.java`、`io/hfile/LruBlockCache.java`、`io/hfile/bucket/BucketCache.java`、`regionserver/RegionServerAccounting.java`、`ipc/RpcServer.java`、`hbase-default.xml`、`HConstants.java`、`CompactionConfiguration.java`（H4 已核）、`hbase-client` 的 `Scan`/默认值。
>
> **本篇先纠正五个常见误区**：① `hbase.regionserver.global.memstore.size=0.4` 与 `hfile.block.cache.size=0.4` 是**各自占 -Xmx 的比例**，不是"堆的 40% 给 memstore 后再 40% 给 cache"；两者与 `MemorySizeUtil` 要求的最小空闲堆比例相加不能超过 100%。② `hbase.hstore.blockingStoreFiles` 2.6.7 默认是 **16**（不是旧资料里的 10 或 7），`blockingWaitTime=90000ms`；StoreFile 太多时延迟 Flush/触发 compaction，而不是立刻丢弃写。③ `hbase.client.scanner.caching` 2.6.7 默认是 **Integer.MAX_VALUE（2147483647）**，不是 100；单次返回受 `hbase.client.scanner.max.result.size=2MB` 约束，长 Scan 仍要客户端/服务端调优。④ `hbase.bucketcache.size` 默认空/0 即**默认不启用** BucketCache；且 HBase 2.0 起只有 combined 模式，`hbase.bucketcache.combinedcache.enabled=false` 也只会告警不会切回非组合模式。⑤ `HeapMemoryManager` 不是"默认一直在动态调"：当 `hbase.regionserver.global.memstore.size.min.range`/`.max.range` 与 `hfile.block.cache.size.min.range`/`.max.range` 未设置而等于当前比例时，`doInit` 将 `tuningEnabled=false`；且调优只调比例/边界，不会绕过空闲堆限制。

---

## 一、先说人话：RegionServer 的三本预算账

| 预算 | 主要消费者 | HBase 2.6.7 默认/关键点 | 典型信号 |
|---|---|---|---|
| **堆** | MemStore、BlockCache、RPC/请求对象、JVM/框架开销 | `global.memstore.size=0.4`、`hfile.block.cache.size=0.4`、最小空闲堆校验；MSLAB chunk 2MB/max alloc 256KB | GC 长暂停、`heapOccupancyPercent` 告警、Blocking updates、OOM |
| **磁盘/IO** | WAL append+sync、Flush 写 HFile、Compaction 读旧写新、WAL split、Replication | Flush 128MB/4×block/30M changes/1h；Compaction min 3/max 10/ratio 1.2、blockingStoreFiles 16、throughput 50–100MB/s | Compaction 队列积压、Flush 延迟、`oldWALs` 堆积、`hbase.hstore.blockingStoreFiles` |
| **CPU/线程** | RPC handlers、FlushHandler、Compaction、Split、WAL sync、HDFS reader | `regionserver.handler.count=30`、callqueue factor 0.1、read/scan ratio 0、flusher count 2 | handler 忙/队列排队、RPC 超时、`hbase.rpc.timeout=60000`、长 Scan 独占 |

运维调优的起点不是改参数，而是**先找到瓶颈属于哪本账**：CPU 满了加内存/调 GC 没用；GC 高了调 Compaction 也没用。建议永远按"指标 → 线程栈/日志 → 源码路径 → 一次只改一个变量 → 观察 P99/吞吐/错误率"的顺序。

---

## 二、背景：为什么默认值是这些数

HBase 默认值围绕"RegionServer 在写入峰值不能 OOM、读缓存尽量命中、Flush/Compaction 不拖垮在线请求"折中：

- **MemStore 40% + BlockCache 40% + 空闲堆**：写先落 WAL 再进 MemStore（H2），读靠 BlockCache（H3）；MemStore 太大→Flush 频繁/GC 压力大，太小→小文件多、Compaction 压力大；BlockCache 太大→MemStore/其他对象被挤、GC 代际变化；HBase 用 `MemorySizeUtil.validateRegionServerHeapMemoryAllocation` 在启动时拒绝"MemStore+BlockCache+最低空闲堆 > 堆"的危险配置。
- **全局 MemStore 高水位/低水位**：每个 Region 的 `hbase.hregion.memstore.flush.size=128MB` 是局部触发；全 RegionServer 还要有全局上限 `hbase.regionserver.global.memstore.size=0.4`（`lower.limit=0.95` 即上限的 95%）：高于低水位只唤醒 Flush，高于高水位则 `reclaimMemStoreMemory` **阻塞写**直到降下来。
- **Flush 与 Compaction 的阻塞关系**：Flush 把 MemStore snapshot 写成 HFile，若 StoreFile 数超过 `blockingStoreFiles=16`，`MemStoreFlusher.flushRegion` 会把 Flush 延迟最多 `blockingWaitTime=90s`，并尝试请求 Split 或系统 Compaction 来清理文件（meta Region 不受此约束）；这就是"compaction 跟不上 → flush 被拖 → 写被 block"的链条。
- **BlockCache 的取舍**：`LruBlockCache` 默认按 25% single / 50% multi / 25% memory 优先级驱逐，`hfile.block.cache.size=0.4` 占堆；`BucketCache` 可把缓存放到 offheap/file 以省 GC/扩容量，但默认关闭且只有 combined 模式；2.6.7 还支持 `IndexOnlyLRU`/`TinyLFU`/`AdaptiveLRU` 策略（`hfile.block.cache.policy` 默认 LRU）。
- **线程与队列**：RPC handler 默认 30（官方注释说按 CPU 调、太多反而适得其反）；`hbase.ipc.server.callqueue.handler.factor=0.1` 把队列分成 handler 数的 0.1 倍；默认 read.ratio=0、scan.ratio=0 表示读写/长短读共享队列，重 Scan 可能挤占普通 Get/Put，所以有了 read/scan ratio 隔离选项。

---

## 三、核心数据结构与源码

![HBase 运维与调优：内存预算、Flush、BlockCache 与 Compaction](08-HBase运维与调优-figs/fig1-ops-tuning.png)

### 3.1 内存预算：启动校验、BlockCache 与 HeapMemoryManager

`HRegionServer` 构造时先校验堆内存分配，再创建 `RegionServerAccounting` 与 `BlockCache`（Master 不承载表时跳过 BlockCache/MOB cache）；后续 `startHeapMemoryManager` 与 `initializeMemStoreChunkCreator` 按全局 MemStore 估算与 offheap 设置初始化 MSLAB chunk pool：

```java
      this.startcode = EnvironmentEdgeManager.currentTime();
      this.conf = conf;
      this.dataFsOk = true;
      this.masterless = conf.getBoolean(MASTERLESS_CONFIG_NAME, false);
      this.eventLoopGroupConfig = setupNetty(this.conf);
      MemorySizeUtil.validateRegionServerHeapMemoryAllocation(conf);
      HFile.checkHFileVersion(this.conf);
      checkCodecs(this.conf);
      this.userProvider = UserProvider.instantiate(conf);
      FSUtils.setupShortCircuitRead(this.conf);
```

```java
        clusterConnection == null ? null : clusterConnection.getConnectionMetrics());
      // init superusers and add the server principal (if using security)
      // or process owner as default super user.
      Superusers.initialize(conf);
      regionServerAccounting = new RegionServerAccounting(conf);

      boolean isMasterNotCarryTable =
        this instanceof HMaster && !LoadBalancer.isTablesOnMaster(conf);

      // no need to instantiate block cache and mob file cache when master not carry table
      if (!isMasterNotCarryTable) {
        blockCache = BlockCacheFactory.createBlockCache(conf);
        // The call below, instantiates the DataTieringManager only when
        // the configuration "hbase.regionserver.datatiering.enable" is set to true.
        DataTieringManager.instantiate(conf, onlineRegions);
        mobFileCache = new MobFileCache(conf);
```

```java
  protected void initializeMemStoreChunkCreator() {
    if (MemStoreLAB.isEnabled(conf)) {
      // MSLAB is enabled. So initialize MemStoreChunkPool
      // By this time, the MemstoreFlusher is already initialized. We can get the global limits from
      // it.
      Pair<Long, MemoryType> pair = MemorySizeUtil.getGlobalMemStoreSize(conf);
      long globalMemStoreSize = pair.getFirst();
      boolean offheap = this.regionServerAccounting.isOffheap();
      // When off heap memstore in use, take full area for chunk pool.
      float poolSizePercentage = offheap
        ? 1.0F
        : conf.getFloat(MemStoreLAB.CHUNK_POOL_MAXSIZE_KEY, MemStoreLAB.POOL_MAX_SIZE_DEFAULT);
      float initialCountPercentage = conf.getFloat(MemStoreLAB.CHUNK_POOL_INITIALSIZE_KEY,
        MemStoreLAB.POOL_INITIAL_SIZE_DEFAULT);
      int chunkSize = conf.getInt(MemStoreLAB.CHUNK_SIZE_KEY, MemStoreLAB.CHUNK_SIZE_DEFAULT);
      float indexChunkSizePercent = conf.getFloat(MemStoreLAB.INDEX_CHUNK_SIZE_PERCENTAGE_KEY,
        MemStoreLAB.INDEX_CHUNK_SIZE_PERCENTAGE_DEFAULT);
      // init the chunkCreator
      ChunkCreator.initialize(chunkSize, offheap, globalMemStoreSize, poolSizePercentage,
        initialCountPercentage, this.hMemManager, indexChunkSizePercent);
    }
  }

  private void startHeapMemoryManager() {
    if (this.blockCache != null) {
      this.hMemManager =
        new HeapMemoryManager(this.blockCache, this.cacheFlusher, this, regionServerAccounting);
      this.hMemManager.start(getChoreService());
    }
  }
```

`HeapMemoryManager` 负责 MemStore 与 BlockCache 两个比例的动态调优。它在 `doInit` 中读取当前的 `globalMemStorePercent`/`blockCachePercent` 与各自的 min/max range（`hbase.regionserver.global.memstore.size.min.range`/`.max.range`、`hfile.block.cache.size.min.range`/`.max.range`，默认都回退到当前比例）；**当 min=max=当前值时 `tuningEnabled=false`**，所以默认配置下只启动 Chore 而不产生调参动作：

```java
  private boolean doInit(Configuration conf) {
    boolean tuningEnabled = true;
    globalMemStorePercent = MemorySizeUtil.getGlobalMemStoreHeapPercent(conf, false);
    blockCachePercent = MemorySizeUtil.getBlockCacheHeapPercent(conf);
    MemorySizeUtil.validateRegionServerHeapMemoryAllocation(conf);
    // Initialize max and min range for memstore heap space
    globalMemStorePercentMinRange =
      conf.getFloat(MEMSTORE_SIZE_MIN_RANGE_KEY, globalMemStorePercent);
    globalMemStorePercentMaxRange =
      conf.getFloat(MEMSTORE_SIZE_MAX_RANGE_KEY, globalMemStorePercent);
    if (globalMemStorePercent < globalMemStorePercentMinRange) {
      LOG.warn(
        "Setting {} to {} (lookup order: {} -> {}), "
          + "because supplied value greater than initial memstore size.",
        MEMSTORE_SIZE_MIN_RANGE_KEY, globalMemStorePercent, MEMSTORE_MEMORY_SIZE_KEY,
        MEMSTORE_SIZE_KEY);
      globalMemStorePercentMinRange = globalMemStorePercent;
      conf.setFloat(MEMSTORE_SIZE_MIN_RANGE_KEY, globalMemStorePercentMinRange);
    }
    if (globalMemStorePercent > globalMemStorePercentMaxRange) {
      LOG.warn(
        "Setting {} to {} (lookup order: {} -> {}), "
          + "because supplied value less than initial memstore size.",
        MEMSTORE_SIZE_MAX_RANGE_KEY, globalMemStorePercent, MEMSTORE_MEMORY_SIZE_KEY,
        MEMSTORE_SIZE_KEY);
      globalMemStorePercentMaxRange = globalMemStorePercent;
      conf.setFloat(MEMSTORE_SIZE_MAX_RANGE_KEY, globalMemStorePercentMaxRange);
    }
    if (
      globalMemStorePercent == globalMemStorePercentMinRange
        && globalMemStorePercent == globalMemStorePercentMaxRange
    ) {
      tuningEnabled = false;
    }
```

```java
    // Initialize max and min range for block cache
    blockCachePercentMinRange = conf.getFloat(BLOCK_CACHE_SIZE_MIN_RANGE_KEY, blockCachePercent);
    blockCachePercentMaxRange = conf.getFloat(BLOCK_CACHE_SIZE_MAX_RANGE_KEY, blockCachePercent);
    if (blockCachePercent < blockCachePercentMinRange) {
      LOG.warn(
        "Setting {} to {} (lookup order: {} -> {}), "
          + "because supplied value greater than initial block cache size.",
        BLOCK_CACHE_SIZE_MIN_RANGE_KEY, blockCachePercent, HFILE_BLOCK_CACHE_MEMORY_SIZE_KEY,
        HFILE_BLOCK_CACHE_SIZE_KEY);
      blockCachePercentMinRange = blockCachePercent;
      conf.setFloat(BLOCK_CACHE_SIZE_MIN_RANGE_KEY, blockCachePercentMinRange);
    }
    if (blockCachePercent > blockCachePercentMaxRange) {
      LOG.warn(
        "Setting {} to {} (lookup order: {} -> {}), "
          + "because supplied value less than initial block cache size.",
        BLOCK_CACHE_SIZE_MAX_RANGE_KEY, blockCachePercent, HFILE_BLOCK_CACHE_MEMORY_SIZE_KEY,
        HFILE_BLOCK_CACHE_SIZE_KEY);
      blockCachePercentMaxRange = blockCachePercent;
      conf.setFloat(BLOCK_CACHE_SIZE_MAX_RANGE_KEY, blockCachePercentMaxRange);
    }
    if (
      tuningEnabled && blockCachePercent == blockCachePercentMinRange
        && blockCachePercent == blockCachePercentMaxRange
    ) {
      tuningEnabled = false;
    }

    checkHeapMemoryLimits(MEMSTORE_SIZE_MAX_RANGE_KEY, globalMemStorePercentMaxRange,
      BLOCK_CACHE_SIZE_MIN_RANGE_KEY, blockCachePercentMinRange);
    checkHeapMemoryLimits(MEMSTORE_SIZE_MIN_RANGE_KEY, globalMemStorePercentMinRange,
      BLOCK_CACHE_SIZE_MAX_RANGE_KEY, blockCachePercentMaxRange);

    return tuningEnabled;
```

启用调优后，`tune()` 读取 `blockCache` 统计与 `regionServerAccounting` 的 MemStore 使用量，交给 `HeapMemoryTuner`（默认 `DefaultHeapMemoryTuner`，可用 `hbase.regionserver.heapmemory.tuner.class` 替换，周期 `hbase.regionserver.heapmemory.tuner.period=60000ms`）；若新比例让 `memstore + blockcache + minFreeHeap > 1` 则跳过，否则调用 `blockCache.setMaxSize()` 与 `memStoreFlusher.setGlobalMemStoreLimit()` 生效：

```java
        if (isHeapMemoryUsageExceedingLimit(memstoreSize, blockCacheSize)) {
          LOG.info("Current heap configuration from HeapMemoryTuner exceeds "
            + "the allowed heap usage. At least " + minFreeHeapFraction
            + " of the heap must remain free to ensure stable RegionServer operation. "
            + MEMSTORE_SIZE_KEY + " is " + memstoreSize + " and " + HFILE_BLOCK_CACHE_SIZE_KEY
            + " is " + blockCacheSize);
          // NOTE: In the future, we might adjust values to not exceed limits,
          // but for now tuning is skipped if over threshold.
        } else {
          int memStoreDeltaSize =
            (int) ((memstoreSize - globalMemStorePercent) * CONVERT_TO_PERCENTAGE);
          int blockCacheDeltaSize =
            (int) ((blockCacheSize - blockCachePercent) * CONVERT_TO_PERCENTAGE);
          metricsHeapMemoryManager.updateMemStoreDeltaSizeHistogram(memStoreDeltaSize);
          metricsHeapMemoryManager.updateBlockCacheDeltaSizeHistogram(blockCacheDeltaSize);
          long newBlockCacheSize = (long) (maxHeapSize * blockCacheSize);
          // we could have got an increase or decrease in size for the offheap memstore
          // also if the flush had happened due to heap overhead. In that case it is ok
          // to adjust the onheap memstore limit configs
          long newMemstoreSize = (long) (maxHeapSize * memstoreSize);
          LOG.info("Setting block cache heap size to " + newBlockCacheSize
            + " and memstore heap size to " + newMemstoreSize);
          blockCachePercent = blockCacheSize;
          blockCache.setMaxSize(newBlockCacheSize);
          globalMemStorePercent = memstoreSize;
          // Internally sets it to RegionServerAccounting
          // TODO : Set directly on RSAccounting??
          memStoreFlusher.setGlobalMemStoreLimit(newMemstoreSize);
          for (HeapMemoryTuneObserver observer : tuneObservers) {
            // Risky.. If this newMemstoreSize decreases we reduce the count in offheap chunk pool
            observer.onHeapMemoryTune(newMemstoreSize, newBlockCacheSize);
          }
        }
```

注意：`global.memstore.memory.size`（绝对字节数）会优先于百分比 `global.memstore.size`，`hfile.block.cache.memory.size` 同理；`HeapMemoryManager` 校验的是范围值（`checkHeapMemoryLimits` 用 max memstore 与 min blockcache，反之亦然），配置时不要只改百分比却忽略区间与最小空闲堆。

### 3.2 Flush：Region 内触发条件与全局高水位阻塞

`HRegion` 构造时读 `flushCheckInterval`（`hbase.regionserver.optionalcacheflushinterval=3600000ms`）与 `flushPerChanges`（`hbase.regionserver.flush.per.changes=30,000,000`；上限 1,000,000,000），默认常量与系统表 5 分钟间隔在 `HRegion` 中定义：

```java
  /** Conf key for the periodic flush interval */
  public static final String MEMSTORE_PERIODIC_FLUSH_INTERVAL =
    ConfigKey.INT("hbase.regionserver.optionalcacheflushinterval");
  /** Default interval for the memstore flush */
  public static final int DEFAULT_CACHE_FLUSH_INTERVAL = 3600000;
  /** Default interval for System tables memstore flush */
  public static final int SYSTEM_CACHE_FLUSH_INTERVAL = 300000; // 5 minutes

  /** Conf key to force a flush if there are already enough changes for one region in memstore */
  public static final String MEMSTORE_FLUSH_PER_CHANGES = "hbase.regionserver.flush.per.changes";
  public static final long DEFAULT_FLUSH_PER_CHANGES = 30000000; // 30 millions
  /**
   * The following MAX_FLUSH_PER_CHANGES is large enough because each KeyValue has 20+ bytes
   * overhead. Therefore, even 1G empty KVs occupy at least 20GB memstore size for a single region
   */
  public static final long MAX_FLUSH_PER_CHANGES = 1000000000; // 1G
```

Region 级 Flush 判定（`shouldFlushStore`）看两条：WAL 中该 Store 最老未 Flush 编辑与该 Region 当前 `mvcc.getReadPoint()` 的差值超过 `flushPerChanges`，或该 Store 最老编辑时间超过 `flushCheckInterval`；再叠加 H2 的 128MB/4×block 等局部阈值：

```java
  boolean shouldFlushStore(HStore store) {
    long earliest = this.wal.getEarliestMemStoreSeqNum(getRegionInfo().getEncodedNameAsBytes(),
      store.getColumnFamilyDescriptor().getName()) - 1;
    if (earliest > 0 && earliest + flushPerChanges < mvcc.getReadPoint()) {
      if (LOG.isDebugEnabled()) {
        LOG.debug("Flush column family " + store.getColumnFamilyName() + " of "
          + getRegionInfo().getEncodedName() + " because unflushed sequenceid=" + earliest
          + " is > " + this.flushPerChanges + " from current=" + mvcc.getReadPoint());
      }
      return true;
    }
    if (this.flushCheckInterval <= 0) {
      return false;
    }
    long now = EnvironmentEdgeManager.currentTime();
    if (store.timeOfOldestEdit() < now - this.flushCheckInterval) {
      if (LOG.isDebugEnabled()) {
        LOG.debug("Flush column family: " + store.getColumnFamilyName() + " of "
          + getRegionInfo().getEncodedName() + " because time of oldest edit="
          + store.timeOfOldestEdit() + " is > " + this.flushCheckInterval + " from now =" + now);
      }
      return true;
    }
    return false;
  }
```

`MemStoreFlusher` 是 RegionServer 级 Flush 调度器：默认 FlushHandler 线程数 `hbase.hstore.flusher.count=2`；`flushRegion` 遇到 StoreFile 数超过 `blockingStoreFiles`（默认 16）时会延迟 Flush 最多 `blockingWaitTime`（默认 90s），期间请求 Split/系统 Compaction，meta Region 豁免；超过等待上限才强行 Flush：

```java
  public MemStoreFlusher(final Configuration conf, final HRegionServer server) {
    super();
    this.conf = conf;
    this.server = server;
    this.threadWakeFrequency = conf.getLong(HConstants.THREAD_WAKE_FREQUENCY, 10 * 1000);
    this.blockingWaitTime = conf.getInt("hbase.hstore.blockingWaitTime", 90000);
    int handlerCount = 0;
    if (server != null) {
      handlerCount = getHandlerCount(conf);
      LOG.info("globalMemStoreLimit="
        + TraditionalBinaryPrefix
          .long2String(this.server.getRegionServerAccounting().getGlobalMemStoreLimit(), "", 1)
        + ", globalMemStoreLimitLowMark="
        + TraditionalBinaryPrefix.long2String(
          this.server.getRegionServerAccounting().getGlobalMemStoreLimitLowMark(), "", 1)
        + ", Offheap=" + (this.server.getRegionServerAccounting().isOffheap()));
    }
    this.flushHandlers = new FlushHandler[handlerCount];
  }
```

```java
  private int getHandlerCount(Configuration conf) {
    int handlerCount = conf.getInt("hbase.hstore.flusher.count", 2);
    if (handlerCount < 1) {
      LOG.warn(
        "hbase.hstore.flusher.count was configed to {} which is less than 1, " + "corrected to 1",
        handlerCount);
      handlerCount = 1;
    }
    return handlerCount;
  }
```

```java
  private boolean flushRegion(final FlushRegionEntry fqe) {
    HRegion region = fqe.region;
    if (!region.getRegionInfo().isMetaRegion() && isTooManyStoreFiles(region)) {
      if (fqe.isMaximumWait(this.blockingWaitTime)) {
        LOG.info("Waited " + (EnvironmentEdgeManager.currentTime() - fqe.createTime)
          + "ms on a compaction to clean up 'too many store files'; waited "
          + "long enough... proceeding with flush of "
          + region.getRegionInfo().getRegionNameAsString());
      } else {
        // If this is first time we've been put off, then emit a log message.
        if (fqe.getRequeueCount() <= 0) {
          // Note: We don't impose blockingStoreFiles constraint on meta regions
          LOG.warn("{} has too many store files({}); delaying flush up to {} ms",
            region.getRegionInfo().getEncodedName(), getStoreFileCount(region),
            this.blockingWaitTime);
          final CompactSplit compactSplitThread = server.getCompactSplitThread();
          if (!compactSplitThread.requestSplit(region)) {
            try {
              compactSplitThread.requestSystemCompaction(region, Thread.currentThread().getName());
            } catch (IOException e) {
              e = e instanceof RemoteException ? ((RemoteException) e).unwrapRemoteException() : e;
              LOG.error("Cache flush failed for region "
                + Bytes.toStringBinary(region.getRegionInfo().getRegionName()), e);
            }
          }
        }

        // Put back on the queue. Have it come back out of the queue
        // after a delay of this.blockingWaitTime / 100 ms.
        this.flushQueue.add(fqe.requeue(this.blockingWaitTime / 100));
        // Tell a lie, it's not flushed but it's ok
        return true;
      }
    }
    return flushRegion(region, false, fqe.families, fqe.getTracker());
  }
```

全局 MemStore 高于高水位时，`reclaimMemStoreMemory` 在 `blockSignal` 上阻塞更新线程，唤醒 Flush 线程并每 5s 检查一次 `isAboveHighWaterMark()`，直到降到高水位以下；低于高水位但高于低水位时仅唤醒 Flush（不阻塞写）。因此"写突然 block"时优先看全局 MemStore 是否顶到高水位、Flush 队列是否被 StoreFile 数拖住：

```java
  public void reclaimMemStoreMemory() {
    Span span =
      TraceUtil.getGlobalTracer().spanBuilder("MemStoreFluser.reclaimMemStoreMemory").startSpan();
    try (Scope scope = span.makeCurrent()) {
      FlushType flushType = isAboveHighWaterMark();
      if (flushType != FlushType.NORMAL) {
        span.addEvent("Force Flush. We're above high water mark.");
        long start = EnvironmentEdgeManager.currentTime();
        long nextLogTimeMs = start;
        synchronized (this.blockSignal) {
          boolean blocked = false;
          long startTime = 0;
          boolean interrupted = false;
          try {
            flushType = isAboveHighWaterMark();
            while (flushType != FlushType.NORMAL && !server.isStopped()) {
              if (!blocked) {
                startTime = EnvironmentEdgeManager.currentTime();
                if (!server.getRegionServerAccounting().isOffheap()) {
                  logMsg("global memstore heapsize",
                    server.getRegionServerAccounting().getGlobalMemStoreHeapSize(),
                    server.getRegionServerAccounting().getGlobalMemStoreLimit());
                } else {
                  switch (flushType) {
                    case ABOVE_OFFHEAP_HIGHER_MARK:
                      logMsg("the global offheap memstore datasize",
                        server.getRegionServerAccounting().getGlobalMemStoreOffHeapSize(),
                        server.getRegionServerAccounting().getGlobalMemStoreLimit());
                      break;
                    case ABOVE_ONHEAP_HIGHER_MARK:
                      logMsg("global memstore heapsize",
                        server.getRegionServerAccounting().getGlobalMemStoreHeapSize(),
                        server.getRegionServerAccounting().getGlobalOnHeapMemStoreLimit());
                      break;
                    default:
                      break;
                  }
                }
              }
              blocked = true;
```

### 3.3 BlockCache：LRU/其他策略、BucketCache 与 combined 模式

`BlockCacheFactory.createBlockCache` 先创建堆内 L1 BlockCache：`hfile.block.cache.size=0.4`（或 `hfile.block.cache.memory.size` 绝对值），策略由 `hfile.block.cache.policy` 控制，2.6.7 支持四种（默认 `LRU`）：`LRU`→`LruBlockCache`、`IndexOnlyLRU`→`IndexOnlyLruBlockCache`、`TinyLFU`→`TinyLfuBlockCache`、`AdaptiveLRU`→`LruAdaptiveBlockCache`，未知值抛 `IllegalArgumentException`：

```java
  public static BlockCache createBlockCache(Configuration conf,
    Map<String, HRegion> onlineRegions) {
    FirstLevelBlockCache l1Cache = createFirstLevelCache(conf);
    if (l1Cache == null) {
      return null;
    }
    boolean useExternal = conf.getBoolean(EXTERNAL_BLOCKCACHE_KEY, EXTERNAL_BLOCKCACHE_DEFAULT);
    if (useExternal) {
      BlockCache l2CacheInstance = createExternalBlockcache(conf);
      return l2CacheInstance == null
        ? l1Cache
        : new InclusiveCombinedBlockCache(l1Cache, l2CacheInstance);
    } else {
      // otherwise use the bucket cache.
      BucketCache bucketCache = createBucketCache(conf, onlineRegions);
      if (!conf.getBoolean("hbase.bucketcache.combinedcache.enabled", true)) {
        // Non combined mode is off from 2.0
        LOG.warn(
          "From HBase 2.0 onwards only combined mode of LRU cache and bucket cache is available");
      }
      return bucketCache == null ? l1Cache : new CombinedBlockCache(l1Cache, bucketCache);
    }
```

```java
  private static FirstLevelBlockCache createFirstLevelCache(final Configuration c) {
    final long cacheSize = MemorySizeUtil.getOnHeapCacheSize(c);
    if (cacheSize < 0) {
      return null;
    }
    String policy = c.get(BLOCKCACHE_POLICY_KEY, BLOCKCACHE_POLICY_DEFAULT);
    int blockSize = c.getInt(BLOCKCACHE_BLOCKSIZE_KEY, HConstants.DEFAULT_BLOCKSIZE);
    LOG.info("Allocating BlockCache size=" + StringUtils.byteDesc(cacheSize) + ", blockSize="
      + StringUtils.byteDesc(blockSize));
    if (policy.equalsIgnoreCase("LRU")) {
      return new LruBlockCache(cacheSize, blockSize, true, c);
    } else if (policy.equalsIgnoreCase("IndexOnlyLRU")) {
      return new IndexOnlyLruBlockCache(cacheSize, blockSize, true, c);
    } else if (policy.equalsIgnoreCase("TinyLFU")) {
      return new TinyLfuBlockCache(cacheSize, blockSize, ForkJoinPool.commonPool(), c);
    } else if (policy.equalsIgnoreCase("AdaptiveLRU")) {
      return new LruAdaptiveBlockCache(cacheSize, blockSize, true, c);
    } else {
      throw new IllegalArgumentException("Unknown policy: " + policy);
    }
  }
```

L2 要么是外部 BlockCache（`hbase.blockcache.use.external=true` 时按 `hbase.blockcache.external.class` 创建，失败回退 L1），要么是 `BucketCache`。`createBucketCache` 必须配置 `hbase.bucketcache.ioengine`（如 `offheap`/`file`/`mmap`），否则直接返回 null（不启用）；设置了 engine 但 `hbase.bucketcache.size <= 0` 会抛 `IllegalStateException`；BucketCache 有 writer 线程（默认 3）与队列（默认 64），`hbase.lru...` 之外的 bucket 优先比例在 `BucketCache` 内部配置：

```java
  private static BucketCache createBucketCache(Configuration c,
    Map<String, HRegion> onlineRegions) {
    // Check for L2. ioengine name must be non-null.
    String bucketCacheIOEngineName = c.get(BUCKET_CACHE_IOENGINE_KEY, null);
    if (bucketCacheIOEngineName == null || bucketCacheIOEngineName.length() <= 0) {
      return null;
    }

    int blockSize = c.getInt(BLOCKCACHE_BLOCKSIZE_KEY, HConstants.DEFAULT_BLOCKSIZE);
    final long bucketCacheSize = MemorySizeUtil.getBucketCacheSize(c);
    if (bucketCacheSize <= 0) {
      throw new IllegalStateException("bucketCacheSize <= 0; Check " + BUCKET_CACHE_SIZE_KEY
        + " setting and/or server java heap size");
    }
```

L1/L2 组合时的关键约束：HBase 2.0 起只有 combined 模式（`CombinedBlockCache`），`hbase.bucketcache.combinedcache.enabled` 默认 true；若显式设 false 只会打日志警告并仍返回 combined，而不是切回老的纯 LRU+独立 L2 模式。`LruBlockCache` 的默认驱逐与优先级参数（25% single / 50% multi / 25% memory，min factor 0.95、acceptable 0.99、hard cap 1.2）：

```java
  /* Default Configuration Parameters */

  /* Backing Concurrent Map Configuration */
  static final float DEFAULT_LOAD_FACTOR = 0.75f;
  static final int DEFAULT_CONCURRENCY_LEVEL = 16;

  /* Eviction thresholds */
  private static final float DEFAULT_MIN_FACTOR = 0.95f;
  static final float DEFAULT_ACCEPTABLE_FACTOR = 0.99f;

  /* Priority buckets */
  private static final float DEFAULT_SINGLE_FACTOR = 0.25f;
  private static final float DEFAULT_MULTI_FACTOR = 0.50f;
  private static final float DEFAULT_MEMORY_FACTOR = 0.25f;

  private static final float DEFAULT_HARD_CAPACITY_LIMIT_FACTOR = 1.2f;

  private static final boolean DEFAULT_IN_MEMORY_FORCE_MODE = false;
```

### 3.4 Compaction / Split / WAL / RPC 的运维相关默认值

- **Flush/Compaction 文件数**：`hbase.hstore.blockingStoreFiles=16`、`blockingWaitTime=90000`、`hbase.hstore.flusher.count=2`；H4 已核 `hbase.hstore.compaction.min` 代码默认 3、max 10、ratio 1.2、min.size 128MB、majorcompaction 7 天±50%、默认 `SteppingSplitPolicy`、`hbase.hregion.max.filesize=10GB`、`hbase.regionserver.region.split.policy=SteppingSplitPolicy`。注意 2.6.7 `hbase.hstore.compaction.throughput.lower.bound=52428800`（50MB/s）、`higher.bound=104857600`（100MB/s）是聚合 Compaction 的目标吞吐区间（`CompactionConfiguration` 读取），不要和大块盘顺序写能力混为一谈。
- **WAL/高可用**：`zookeeper.session.timeout=90000`，ZK `initLimit=10`/`syncLimit=5`（tickTime 由 `hbase.zookeeper.property.tickTime` 控制）；WAL 默认 `hbase.wal.hsync=false`（H2：默认 `SYNC_WAL` 走 `hflush` 语义，不是每写 `hsync`）；RS 失联/SCP 流程见 H5。长 GC 超过 ZK 会话超时会触发 RS 被判死、SCP 与 WAL 分裂，所以 GC 调优不仅是延迟问题，也是高可用问题。
- **RPC/Scanner**：`hbase.regionserver.handler.count=30`、`hbase.ipc.server.callqueue.handler.factor=0.1`、`hbase.ipc.server.callqueue.read.ratio=0`、`hbase.ipc.server.callqueue.scan.ratio=0`（默认读写、长短 Scan 共用队列）；`hbase.rpc.timeout=60000`、`hbase.client.operation.timeout=1200000`、`hbase.client.retries.number=15`、`hbase.client.pause=100`；`hbase.client.scanner.caching=2147483647`、`hbase.client.scanner.timeout.period=60000`、`hbase.client.scanner.max.result.size=2097152`（2MB）。Scan 在服务端有租约（超时未续会被清理），长 Scan 会占 handler、固定 MVCC readPt（H6）并延迟版本清理。

### 3.5 故障处置主线（用 H1–H7 的结论做决策）

- **Region 长时间 RIT / 集群卡初始化**：先分"Master 状态（Procedure V2/SCP/meta）"与"RS 本地（WAL/Flush/磁盘/GC）"。见 H5：SCP meta 优先、WAL 分裂 worker、`hbase:meta` 是否 online；H1：ZK `/hbase/master`、`/hbase/rs` 与 MasterRegion。
- **读不到新写 / 长 Scan 拖慢版本清理**：H6 的 `STUCK for`（MVCC 写队列头阻塞）、固定 `readPt` 与 `getSmallestReadPoint`；长 Scan 不关会保留旧版本/阻碍 upsert/Compaction。
- **写入突然变慢/block**：全局 MemStore 高水位（`reclaimMemStoreMemory` 阻塞写）、`blockingStoreFiles` 延迟 Flush、Compaction 吞吐不足、WAL sync/磁盘慢、RPC handler 被 Scan 占满。
- **RS 异常退出/重启循环**：默认 `hbase.coprocessor.abortonerror=true` 下 CP 异常、`Fatal` 类错误、GC/OOM、LFS lease 丢失；看 RS 日志 `Aborting region server`、`DroppedSnapshotException`、`hbase.coprocessor` 异常与 ZK session expired。
- **磁盘/空间**：WAL `oldWALs` 堆积（复制/SCP 卡）、HFile 旧版本未 Compaction、Snapshot/归档 recovered edits、HDFS 副本/回收站；不要直接删 WAL/HFile，先确认引用。

---

## 四、关键流程走读

### 4.1 一次"写入变慢/block"的定位树

1. **RS 日志**：`Memstore is above high water mark and block ... ms` → 全局 MemStore；`has too many store files(16); delaying flush up to 90000 ms` → compact/flush 跟不上。
2. **RS 指标**：`globalMemStoreSize`/`globalMemStoreLimit`、`MemStoreSize`、`BlockCacheSize`、`CompactionQueueSize`、`FlushQueueSize`、`updatesBlockedMsHighWater`、`blocksCached`/`cacheMiss`、`RpcQueue`/handler 占用、GC pause。
3. **线程栈/日志**：检查 `MemStoreFlusher` 的 `flushHandlers`（默认 2 个）是否被大 Region/慢盘卡住；检查 `CompactSplit` 是否因 Compaction 队列长/吞吐限制（50–100MB/s）积压；检查 `hbase.hstore.flusher.count` 是否不足以消化 Flush 队列；检查是否长 Scan/大量 RPC 占满 handler。
4. **处理**：优先重启/隔离异常 Region 或 RS（先确认 H5 的 SCP/meta 状态）；调整时一次只动一项：如临时增加 `hbase.hstore.flusher.count`、为高写/高读集群评估 `read.ratio`/`scan.ratio` 隔离、缩短/终止长 Scan（客户端 caching/超时）、评估 `hfile.block.cache.size` 与 `global.memstore.size` 的总和/空闲堆、排查 Compaction 是否被 `blockingStoreFiles`/吞吐/磁盘 IO 拖住。

### 4.2 内存与 GC 调优的最小心智模型

1. **堆是有限的**：`-Xmx` 下，MemStore 0.4×Xmx + BlockCache 0.4×Xmx + 最小空闲堆 <= Xmx（`validateRegionServerHeapMemoryAllocation` 检查），不要把两者都调到 0.5 以上；堆越大 Full GC 暂停越长，G1/CMS 参数只是手段。
2. **BlockCache 放堆外/文件**：大读多集群考虑 `BucketCache`（`hbase.bucketcache.ioengine=offheap` 或 `file`/`mmap` + `hbase.bucketcache.size` 设置 MB），把缓存从堆移到 offheap/file 以减少 GC 压力；但默认 `bucketcache.size` 为空/0 即不启用，必须显式配置 engine+size；用 file 引擎要把 `hbase.bucketcache.persistent.path` 指向足够大的本地盘/SSD；`combinedcache.enabled=false` 无效。
3. **MemStore 不是越大越好**：增大 `hbase.hregion.memstore.flush.size`/全局 memstore 上限能减少 Flush/小文件，但会增加 Flush 时的 GC/停顿和故障重建时间；`hbase.hregion.memstore.block.multiplier=4` 是 Region 级写 block 阈值（MemStore 超过 `flush.size × 4` 时 block 写入，H2）；调大前先看 Flush/Compaction 是否能跟上。
4. **Flush/Compaction 与 GC 是一盘棋**：Flush/Compaction 是后台大对象/多线程读写，开启太多 FlushHandler/Compaction 线程或 throughput 过高会抢在线 CPU/IO 并增加 GC 压力；2.6.7 默认 `flusher.count=2`、聚合 Compaction 目标 50–100MB/s、`blockingStoreFiles=16`，在磁盘/CPU 足够时再逐步提高。

### 4.3 BlockCache 选型与容量估算

- **默认 LRU + 堆内 0.4Xmx**：通用读多场景；`LruBlockCache` 优先级 25/50/25，数据块/索引/元数据按优先级驱逐；观测 `cacheHitRatio`、`evictedCount`、`cacheMiss`、BlockCache 大小与 GC。读命中低且堆充足可评估提高 `hfile.block.cache.size`（同时下调 memstore 或确认空闲堆），但注意 MemStore 与 BlockCache 是竞争关系而不是固定各半。
- **策略切换**：`hfile.block.cache.policy=IndexOnlyLRU` 适合只缓存索引/少数据块；`TinyLFU` using `ForkJoinPool.commonPool()`，适合命中率敏感、访问偏斜；`AdaptiveLRU` 自适应；切换前在业务流量上验证命中率/P99，策略是 2.6.7 的 L1 实现选择，不改变 `hfile.block.cache.size` 预算。
- **BucketCache（offheap/file）**：先设 `hbase.bucketcache.ioengine=offheap`（或 file/mmap）+ `hbase.bucketcache.size`（MB 总容量），再设 `hfile.block.cache.size`（L1 堆内）；BucketCache 的 writer 线程默认 3、队列 64，`hbase.bucketcache.bucket.sizes` 各项必须是 256 倍数；`hbase.bucketcache.ioengine.errors.tolerated.duration` 控制 IO 错误容忍。offheap 必须给容器/进程预留 native 内存，file/mmap 要留本地盘空间并处理持久化/恢复。
- **L2 外部缓存**：`hbase.blockcache.use.external=true` 可创建 `MemcachedBlockCache` 等（失败回退 L1），网络 L2 延迟/可用性需单独 SLO；默认 false，不启用。

### 4.4 Compaction 与 Split 运维

- **指标**：每 Region/RS 的 `compactionQueueSize`、`compactionTime`、`compactMajor`/`minor`、StoreFile 数（对比 `blockingStoreFiles=16`）、`hfileSize`、旧版本/删除比例、`blockingStoreFiles` 警告、`FlushQueueSize`。
- **默认策略回顾（H4）**：`ExploringCompactionPolicy`；min 3/max 10/ratio 1.2/offpeak ratio 5.0/min.size 128MB、major 7 天±50%、`hbase.regionserver.compaction.enabled=true`、`blockingStoreFiles=16`、`blockingWaitTime=90000`；默认 `SteppingSplitPolicy` + `hbase.hregion.max.filesize=10GB`。Major compaction 不是"清理删除数据的唯一方式"，`Compactor.getScanType` 只有在 `request.isAllFiles()`（major/all-files）时用 `COMPACT_DROP_DELETES`，否则 `RETAIN`（H4）。
- **调优方向**：写多小文件多 → 检查 Flush 频率（`memstore.flush.size`、全局高水位）、FlushHandler 数、Compaction 吞吐与磁盘；读多但旧版本多 → 检查 major compaction 窗口/offpeak、是否被长 Scanner 的 `smallestReadPoint` 阻止清理（H6）；`blockingStoreFiles` 频繁告警 → 首先看 Compaction 吞吐/积压与磁盘 IO，不要盲目把阈值调很高（会积累读放大、拖慢 Flush/恢复）。
- **Split/Merge**：H4 的 `SteppingSplitPolicy`（同 RS 首 Region 256MB，否则 10GB±12.5%，`regionSplitLimit=1000`）、Split/Merge 都走 Procedure V2 + Reference 文件；工厂 Region 数受 `hbase.hregion.max.filesize`、数据量、RowKey 分布（H7）影响；Region 数不是越小越好（并行度/倾斜）也不是越大越好（Meta/Assignment/Flush/Compaction 小文件、GC）。

### 4.5 故障处置速查表

| 场景/症状 | 先查 | 处理（注意回滚边界） |
|---|---|---|
| RS 写入被 block / 延迟暴涨 | `globalMemStoreSize` vs limit、`Memstore is above high water mark`、`blockingStoreFiles`、FlushQueue/CompactionQueue | 查是否 Flush/Compaction 跟不上或磁盘慢；临时隔离异常 Region/RS；不要同时调大 memstore 和缓存导致无空闲堆；优先清理 Compaction 积压/长 Scan |
| RS 频繁 GC/OOM | GC 日志、堆大小、MemStore/BlockCache 实际、offheap 使用、MSLAB chunk | 核对 `validateRegionServerHeapMemoryAllocation`；评估 BlockCache offheap/BucketCache；降低高并发大 Scan/批量写；增加容器内存/合理 -Xmx；检查 CP/大对象/泄漏 |
| 读缓存命中低/延迟高 | BlockCache 命中/驱逐、`hfile.block.cache.size`、block size、策略、是否 offheap | 读多可提缓存预算（同时确认空闲堆/MemStore）；评估 LRU→TinyLFU/AdaptiveLRU/IndexOnlyLRU；BucketCache 需要 engine+size+本地盘；确认扫描范围/RowKey（H7） |
| Compaction 长期积压 / StoreFile 超 16 | Compaction queue、吞吐限制、磁盘 IO、`blockingStoreFiles`、`blockingWaitTime`、TTL/版本数 | 查小文件产生源（Flush/批量导入/高写）、提高吞吐需磁盘余量；不要无限调大 blockingStoreFiles；长 Scan 固定 readPt 会阻碍 Compaction 清理（H6） |
| RegionServer 被 ZK 判死/反复重启 | RS 日志 GC pause、`zookeeper.session.timeout=90000`、`Aborting region server`、ZK session expired、HDFS 卡顿 | 先看是否长 GC/网络/HDFS；GC 调优 + ZK 超时匹配；恢复后走 SCP/WAL split（H5）；不要同时重启 Master/大量 RS 放大风暴 |
| ServerCrashProcedure 卡住/`hbase:meta` 不可用 | H5：SCP 状态、meta WAL split、`hbase:meta` Region 状态、WAL split worker | 先确认 meta 分支是否在 `SPLIT_META_LOGS`/`ASSIGN_META`，WAL 是否仍在；按 H5/H2 处理；不要在元数据不可用时做大规模建表/分裂 |
| 读不到新写 / 脏读 / 长 Scan 慢 | H6：`STUCK for`、写队列/mvcc、Scan readPt、Scanner 租约、`hbase.client.scanner.timeout.period`、caching/max result | 查 WAL sync、慢写/未 complete；缩短 Scan/调整 caching；确认隔离级别不是 `READ_UNCOMMITTED`；清理僵尸 Scanner |
| Region 长期 RIT / 上线慢 | H5 SCP/Assign、H4 Split/Merge Procedure、meta 表、副本数、HDFS | 按状态机查 Procedure 当前 state、worker/RS 在线、meta 状态；一次只修一个故障源；RIT 期间避免重启全部 RS |
| RPC 超时 / handler 忙 / 长 Scan 挤占 | `regionserver.handler.count=30`、callqueue 队列、read/scan ratio=0 默认、RPC timeout=60000、operation timeout=1200000 | 评估调 handlers（按 CPU，不是越大越好）、read/scan ratio 隔离、客户端超时/重试（15 次/pause 100ms）；长 Scan 限流/分页；查慢磁盘/GC |
| 磁盘满 / `oldWALs` 增长 | WAL 归档/清理、Replication peer 延迟、Snapshot、recovered edits、HDFS 配额 | 查复制/SCP/Compaction 卡点；不要直接删 WAL/oldWALs；扩展/清理合规快照；H5 的 WAL split 卡住会挡住旧 WAL 清理 |
| 索引/CP 异常导致 RS abort 或数据漂移 | H7：`hbase.coprocessor.abortonerror=true`、CP 日志、`TableDescriptor` CP、bulk load/快照/复制 | 测试集群复现；评估 abort 策略；重建/对账索引；CP 跨 Region 写无事务；不要在 CP 内做重逻辑/同步同表查询 |

---

## 五、设计取舍

- **MemStore 与 BlockCache 的预算分配**：默认 0.4/0.4 是写读兼顾的起点；写多读少可以给 MemStore 更多（减少 Flush/小文件）但要确认 Flush 能力与 GC；读多写少可以给 BlockCache 更多（提高命中）但要确认 MemStore 仍足以平滑写入；两者不能挤占最小空闲堆。绝对大小配置（`hbase.regionserver.global.memstore.memory.size`/`hfile.block.cache.memory.size`）适合容器/单机固定容量，但升级/扩内存时要同步，百分比更适合动态堆。
- **动态 HeapMemoryManager vs 静态参数**：静态参数可预测、易审计；`HeapMemoryManager` 可按负载在 min/max 区间内动态调整 MemStore/BlockCache 比例，但默认区间等于当前值等于关闭；启用后要理解 `heapOccupancyLowWatermark` 告警会暂停调优、`isHeapMemoryUsageExceedingLimit` 会拒绝超过空闲堆的调整，以及调大 `blockCache` 可能挤占 MemStore 的动态交互。生产如无明确读写潮汐曲线，先静态调好再评估开启动态调优；自定义 `HeapMemoryTuner` 要通过代码评审/压测。
- **LruBlockCache vs TinyLFU/AdaptiveLRU/IndexOnlyLRU**：LRU 成熟可预期；TinyLFU 对扫描污染/偏斜访问可能更抗污染，但共享 `ForkJoinPool.commonPool()`、实现行为需压测；AdaptiveLRU 自适应但同样要验证；IndexOnlyLRU 只适合"索引/元数据缓存收益大于数据块"或数据块命中极低的场景。`BucketCache` 用 offheap/file 换堆空间和更大缓存，代价是多一层分配/写回/失败恢复与本地盘/容器内存管理；`combinedcache.enabled=false` 在 2.6.7 无效。
- **Flusher/Compaction 并发度 vs 在线延迟**：默认 `hbase.hstore.flusher.count=2`、Compaction 聚合吞吐目标 50–100MB/s 是保守值；提高可缩短 Flush/Compaction 排队与 StoreFile 积累，但会抢 CPU/IO/增加 GC 与 P99 抖动。合理顺序通常是：先修复导致小文件/旧版本的根因（批量写、TTL/版本、RowKey 热点 H7、长 Scan H6），再调容量/并发。
- **收益与复杂度**：`hbase.hstore.blockingStoreFiles` 调高能减少"Flush 等待 Compaction"的延迟，但会让 StoreFile 数量/读放大/恢复变慢；`hbase.hstore.blockingWaitTime` 调低会让更新更快 block，调高会拖长写停顿；`hbase.client.scanner.caching` 默认极大（2.6.7 的 2147483647）配合 2MB 单次结果上限，看似安全但会让客户端一次拉取大量行/占用服务端资源，生产更常显式设置较小的 caching + 合理超时/超时清理，避免长 Scan 固定 readPt/占 handler。
- **不要绕过的边界**：`-Xmx`/容器 limit、offheap/direct memory、本地盘（BucketCache persistent）、HDFS 容量/带宽、ZK session timeout/HDFS 超时、JVM GC 与高可用（ZK 判死/SCP）是一套系统；任何单项"魔法参数"都可能把瓶颈推到另一层。容量与故障演练（kill RS/长 GC/磁盘慢/Compaction 积压）比静态调参更可靠。

---

## 六、生产视角

### 6.1 默认值速查（HBase 2.6.7）

```properties
# 内存（hbase-default.xml / HRegionServer / HeapMemoryManager）
hbase.regionserver.global.memstore.size=0.4
hbase.regionserver.global.memstore.size.lower.limit=0.95
hbase.regionserver.global.memstore.memory.size=
hfile.block.cache.size=0.4
hfile.block.cache.memory.size=
hfile.block.cache.policy=LRU
hbase.bucketcache.size=
hbase.bucketcache.ioengine=
hbase.bucketcache.combinedcache.enabled=true
# MemStore / Flush
hbase.hregion.memstore.flush.size=134217728
hbase.hregion.memstore.block.multiplier=4
hbase.hregion.memstore.mslab.enabled=true
hbase.hregion.memstore.mslab.chunksize=2097152
hbase.hregion.memstore.mslab.max.allocation=262144
hbase.regionserver.optionalcacheflushinterval=3600000
hbase.regionserver.flush.per.changes=30000000
hbase.hstore.flusher.count=2
hbase.hstore.blockingStoreFiles=16
hbase.hstore.blockingWaitTime=90000
# Compaction / Split（H4）
hbase.regionserver.compaction.enabled=true
hbase.hstore.compaction.max=10
hbase.hstore.compaction.min.size=134217728
hbase.hstore.compaction.ratio=1.2
hbase.hstore.compaction.throughput.lower.bound=52428800
hbase.hstore.compaction.throughput.higher.bound=104857600
hbase.hregion.majorcompaction=604800000
hbase.hregion.majorcompaction.jitter=0.50
hbase.hregion.max.filesize=10737418240
hbase.regionserver.region.split.policy=org.apache.hadoop.hbase.regionserver.SteppingSplitPolicy
# RPC / Scanner / ZK
hbase.regionserver.handler.count=30
hbase.ipc.server.callqueue.handler.factor=0.1
hbase.ipc.server.callqueue.read.ratio=0
hbase.ipc.server.callqueue.scan.ratio=0
hbase.rpc.timeout=60000
hbase.client.operation.timeout=1200000
hbase.client.retries.number=15
hbase.client.pause=100
hbase.client.scanner.caching=2147483647
hbase.client.scanner.timeout.period=60000
hbase.client.scanner.max.result.size=2097152
zookeeper.session.timeout=90000
```

| 项 | 2.6.7 默认/说明 |
|---|---|
| `HeapMemoryManager` | 默认启动 Chore，但 min/max 区间未设置时 `tunerOn=false`；`hbase.regionserver.heapmemory.tuner.class` 默认 `DefaultHeapMemoryTuner`，周期 60000ms；开启需配置 memstore/blockcache 的 min/max range |
| `hbase.bucketcache.size`/`ioengine` | 默认空/0 → 不使用 BucketCache；启用必须设 ioengine（offheap/file/mmap 等）+ size（MB），size<=0 抛 `IllegalStateException` |
| `hbase.bucketcache.combinedcache.enabled` | 默认 true；设 false 仅告警（2.0 起只支持 combined 模式） |
| BlockCache 策略 | `hfile.block.cache.policy` 默认 `LRU`；可选 `IndexOnlyLRU`/`TinyLFU`/`AdaptiveLRU`；L1 仍受 `hfile.block.cache.size`（或 memory.size）控制 |
| `hbase.hstore.compaction.min` | hbase-default 里为空，由 `CompactionConfiguration` 代码默认解析为 3（H4）；offpeak/ratio/min.size 同 H4 |
| `hbase.hstore.flusher.count` | 2；`MemStoreFlusher` 读取，可在运行时配置变更时调整线程数（onConfigurationChange） |
| `hbase.client.scanner.caching` | 2147483647（非 100）；与 2MB max result、timeout 60s 共同决定 Scan 拉取/租约行为 |
| `zookeeper.session.timeout` | 90000ms；ZK tickTime/initLimit/syncLimit 决定 session 上限（H1）；GC/网络长暂停会导致 RS 被判死并触发 SCP |
| 端口 | Master RPC 16000、Master Info 16010；RS RPC 16020、RS Info 16030；Master UI 看 Region/Procedure/RIT/慢操作，RS UI 看 Region/BlockCache/Compaction |

### 6.2 监控清单

- **RS/JVM**：heap used/committed/max、GC pause/频率/Full GC 次数、direct/offheap、线程数/死锁、文件描述符、磁盘/网络；`HeapMemoryManager` 的 heap occupancy/alarm、tuner 是否启用、blocked/unblocked flush、cache miss、eviction。
- **MemStore/Flush/Compaction**：`globalMemStoreSize`/limit、每 Region memStoreSize、`updatesBlockedMsHighWater`、FlushQueueSize/Flush 时间、`blockingStoreFiles` 告警、CompactionQueueSize/Compaction 吞吐与大小、major/minor 次数、StoreFile 数与大小、旧版本/TTL 清理。
- **BlockCache**：hit/miss/eviction、当前大小与 max、L1/L2、`bucketCache` 持久化/IO 错误、`cacheMiss` 比例。
- **RPC/Scan**：handler 活跃/队列长度、callqueue 分桶、RPC P99/P999、超时/重试、scanner 数/租约/超时、`hbase.client.scanner.max.result.size` 相关大响应。
- **HBase 集群**：Master/RIT/SCP、`hbase:meta` 可用性/latency、Region 数/在线 RS 数、RegionServer 上下线、WAL `oldWALs` 大小/文件数、复制延迟、ZK session/znode；H5 的 Procedure/SCP 指标与 H6 的 MVCC `STUCK` 日志。

### 6.3 常用诊断命令

- `hbase shell`：`status 'detailed'`（RS/Region/请求）、`list_regions 'table'`、`describe`、`scan 'hbase:meta'`、`zk_dump`、`list_procedures`（如 shell 版本支持）、`split`/`compact`/`major_compact` 需谨慎。
- `hbase hbck -details`：检查 `hbase:meta` 与 HDFS/Region 一致性（只读优先；修复命令先备份/确认版本）。
- JVM：`jcmd <pid> GC.heap_info`、`jstack`（查 `MemStoreFlusher`/`CompactSplit`/RPC handler/`STUCK` MVCC）、`jstat -gcutil`；HDFS `hdfs dfs -ls /hbase/WALs /hbase/oldWALs`、`hdfs dfsadmin -report`；OS `iostat`/`vmstat`/`pidstat`。
- 日志关键词：`Memstore is above high water mark`、`too many store files`、`Blocking updates`、`Flush`、`Compaction`、`Aborting region server`、`STUCK for`、`Already used this mvcc`、`Scanned ... stale`、`RegionScanner`/扫描租约超时、`hbase.coprocessor`/`DoNotRetryIOException`、`ServerCrashProcedure`、`hbase:meta`；结合 H1–H7 的源码位置定位。

---

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 依据/关联篇 |
|---|---|---|
| HBase 堆内存默认怎么分？ | MemStore 0.4×堆、BlockCache 0.4×堆，加上最小空闲堆约束；不能各自简单叠加超过堆；可用绝对 memory.size 覆盖百分比 | `validateRegionServerHeapMemoryAllocation`、`hfile.block.cache.size`、`global.memstore.size`、H3 |
| 写什么时候会 block？ | 全局 MemStore 高于高水位 → `reclaimMemStoreMemory` 阻塞写直到降下来；Region MemStore 超 `flush.size×block.multiplier(4)` 也会 block；StoreFile 超 16 会延迟 Flush 最多 90s | `MemStoreFlusher.reclaimMemStoreMemory`、`flushRegion`、`HRegion`/`HStore`（H2） |
| `blockingStoreFiles` 默认多少？ | 2.6.7 默认 16，`blockingWaitTime=90000ms`；超过时 Flush 被延迟并请求 Split/Compaction（meta 豁免），达到等待上限才强行 Flush | `MemStoreFlusher.flushRegion`、`HStore.DEFAULT_BLOCKING_STOREFILE_COUNT` |
| FlushHandler 默认几个？ | `hbase.hstore.flusher.count=2`；可配置，但增大要评估 CPU/IO/GC | `MemStoreFlusher` 构造与 `getHandlerCount` |
| BlockCache 默认策略和大小？ | 默认 `LRU`，`hfile.block.cache.size=0.4`；2.6.7 可选 `IndexOnlyLRU`/`TinyLFU`/`AdaptiveLRU`；Lru 优先级 25/50/25 | `BlockCacheFactory.createFirstLevelCache`、`LruBlockCache` 默认常量 |
| BucketCache 默认开启吗？ | 不。`hbase.bucketcache.size` 默认空/0；启用要配 ioengine+size；2.0 起只支持 combined，`combinedcache.enabled=false` 只会告警 | `BlockCacheFactory.createBucketCache`、`hbase.bucketcache.*` |
| HeapMemoryManager 默认在调优吗？ | 默认 min=max=当前比例 → `tunerOn=false`；配置 min/max range 后才动态调；默认 tuner 是 `DefaultHeapMemoryTuner`，周期 60s，且受最小空闲堆约束 | `HeapMemoryManager.doInit/tune` |
| 长 Scan 为什么影响大？ | 占 RPC handler + 冻结 MVCC readPt（H6）+ 可能阻塞版本清理/Compaction + 超时/租约；默认 caching 极大（2147483647）但 max result 2MB | H6、`hbase.client.scanner.*`、`HRegion` Scanner 租约 |
| RPC 线程怎么调？ | 默认 handler 30；按 CPU/读写比例调，太多反而上下文/内存竞争；callqueue `handler.factor=0.1`、read/scan ratio 默认 0（共享队列） → 可用 ratio 隔离读写/长短 Scan | `hbase-default.xml`、`RpcServer` 队列配置 |
| Compaction 吞吐默认目标？ | 2.6.7 `throughput.lower.bound=50MB/s`、`higher.bound=100MB/s`（聚合目标区间）；min 3/max 10/ratio 1.2/min.size 128MB、major 7d±50% | `CompactionConfiguration`（H4）、`hbase-default.xml` |
| RS 挂/TTL/GC 与高可用关系？ | 长 GC/网络导致 ZK session（90s）过期 → Master SCP → WAL 分裂/meta 优先；调优要覆盖 GC、ZK、HDFS、Compaction 全链路 | H1、H5；`zookeeper.session.timeout` |
| 运维调优的先后顺序？ | 先定位资源账（堆/IO/CPU）与故障源（小文件、长 Scan、热点 RowKey、GC、磁盘、RPC），再改一个参数并观察指标/回滚；容量规划先于魔法参数 | 本篇 + H1–H7 |

---

## 八、写在最后

HBase 运维调优可以收束成三本账和三句话：**内存账**——MemStore 与 BlockCache 都是 -Xmx 的比例，默认各 0.4，还要留出空闲堆；`HeapMemoryManager` 默认并未真正调优，`BucketCache` 默认关闭且只支持 combined 模式；**IO 账**——Flush 由 Region 内 128MB/30M changes/1h 与全局 0.4 高水位共同驱动，`blockingStoreFiles=16`/`blockingWaitTime=90s` 会把 Compaction 积压传导为 Flush/写阻塞，WAL/Compaction/复制/SCP 分裂共享磁盘；**线程/延迟账**——RPC handler 30、Flusher 2、callqueue 默认不区分读写/长短 Scan，长 Scan 同时占 handler 与固定 MVCC readPt（H6），GC 长暂停会触发 ZK 判死/SCP（H5）。排障顺序永远是先看指标/日志/线程栈与源码路径，再动一个变量并验证回滚；容量与故障演练比任何单点"最优参数"更重要。

至此 HBase 子系列 8 篇（核心 5 + 扩展 3）全部完成。接下来整理 **HBase 子系列索引**（知识地图、8 篇导航与封面），并同步 `00-系列总纲.md` / README 的进度与总字数；之后继续下一子系列 Nacos。

> **本文校验**：HBase 2.6.7（`rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）；代码片段来自 `HRegionServer`、`HeapMemoryManager`、`MemStoreFlusher`、`HRegion`、`BlockCacheFactory`、`LruBlockCache`、`HStore` 等（节选）；默认值来自 `hbase-default.xml`、`hbase-default.xml` 源码默认（global.memstore 0.4/lower 0.95、bucket cache 空/0、combined 默认 true、HeapMemoryManager 默认关闭调优）、`HRegion` 常量、`HStore`、`BlockCacheFactory`、`MemStoreFlusher` 等；2.2 的 `globalMemstore`/cache 默认值与本篇一致，但 `blockingStoreFiles`、`flush.per.changes`、BlockCache 策略选项等以 2.6.7 源码为准。
