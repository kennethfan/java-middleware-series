# Elasticsearch 源码深挖 ⑤/10 · 写入流程：refresh、flush 与 translog

**一条文档写进 ES，先写 Lucene 内存缓冲、再写 translog；`refresh` 把缓冲刷成新 segment 并打开新 reader，文档才"可搜"；`flush` 才做 Lucene commit、滚动并清理 translog。所以"NRT"的"近"在 `refresh_interval`（默认 1 秒）里，而"不丢"靠 translog：`REQUEST` 每条请求 fsync 一次，`ASYNC` 每 5 秒后台 fsync 一次。写入被拒，则多半来自 `write` 线程池队列、`indexing_pressure` 或索引内存控制器。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第五篇（核心篇）。E4 讲了 segment 不可变与 merge；这一篇讲**写入路径**：写入怎么进内存/translog、refresh 怎么让文档可见、flush 怎么做 Lucene commit 并清理 translog、以及写入拒绝怎么发生。
>
> **源码版本**：Elasticsearch **8.15.0**（tag `v8.15.0`，commit `1a77947f34deddb41af25e6f0ddb8e830159c179`）+ Lucene **9.11.1**（tag `releases/lucene/9.11.1`，commit `0c087dfdd10e0f6f3f6faecc6af4415e671a9e69`）。涉及 `index/DocumentsWriterPerThread.java`、`DocumentsWriter.java`、`FlushByRamOrCountsPolicy.java`、`IndexWriterConfig.java`、`DirectoryReader.java`、`IndexWriter.java`、`engine/InternalEngine.java`、`engine/Engine.java`、`translog/Translog.java`、`TranslogWriter.java`、`TranslogConfig.java`、`index/IndexSettings.java`、`indices/IndexService.java`、`shard/IndexShard.java`、`indices/IndexingMemoryController.java`、`index/IndexingPressure.java`、`threadpool/ThreadPool.java` 等。
>
> **注意**：总纲 E5 的锚点 `DocumentWriter` 在 Lucene 9.11.1 中已不存在（8.x 里是 `DocumentsWriter` + `DocumentsWriterPerThread`），本文以真实类名为准。文中的"flush"有两种：Lucene 的 **DWPT flush（内存缓冲→segment）** 与 ES 的 **`_flush`（Lucene commit + translog 清理）**，下文会明确区分。

---

## 一、三件事别混：写入、refresh、flush

| 动作 | 做了什么 | 文档可搜？ | 崩溃会丢？ | 主要触发 |
|---|---|---|---|---|
| **index** | 写 Lucene 内存缓冲（DWPT）+ 写 translog | ❌ 否 | 看 translog 是否 fsync | 每次写请求 |
| **refresh** | DWPT flush 成新 segment，打开新 NRT reader | ✅ 是 | 仍可能丢（未 Lucene commit） | 默认每 1 秒；`?refresh` |
| **flush（ES `_flush`）** | Lucene commit（落 `segments_N`）+ 滚动/清理 translog | ✅ | 不丢（已提交段 + translog） | translog 阈值、显式 `_flush` |
| **translog fsync** | 把 translog 缓冲写盘并 `fsync` | 不影响可见性 | 决定 durability | `REQUEST` 每请求 / `ASYNC` 每 5s |

**一句话流程**：

```
写入 → Lucene 内存缓冲 + translog
       ↓ refresh（默认 1s）
     DWPT flush → 新 segment → NRT reader 打开 → 可搜
       ↓ flush（阈值 / 显式）
     Lucene commit（segments_N）→ translog roll + trimUnreferencedReaders
```

---

## 二、背景：Lucene 为什么需要 translog 和 refresh

- **Lucene 的 commit 很贵**：要 flush 所有缓冲、fsync 新文件、写 `segments_N`、fsync 目录；如果每条文档都 commit，写入吞吐不可接受
- **不 commit 就不持久**：新 segment 只在打开 NRT reader 后对搜可见，但进程崩溃时最后 commit 之后的段可能丢失/损坏——于是有了 **translog**（写前日志）：先把操作记下来，崩溃恢复时重放
- **不能立刻可搜**：Lucene 写入在 DWPT 内存缓冲里，`getReader`/refresh 才 flush 成段并打开新 reader；ES 的 `refresh` 就是这个"近实时"开关
- **ES 写入还有分片/副本**：写请求在 primary 上执行（`index` 写 Lucene + translog），同步到副本；`index.write.wait_for_active_shards` 决定等几个活跃分片确认

**所以 ES 的写入模型 = "Lucene 写缓冲 + translog 持久性 + 周期 refresh + 周期 flush"**；三者各管：可见性、持久性、磁盘/恢复成本。

---

## 三、核心数据结构与入口

![写入流程：refresh、flush 与 translog](05-refresh-flush与translog-figs/fig1-write.png)

### 3.1 Lucene 写缓冲：DocumentsWriter 与 DWPT

```java
// lucene/core/src/java/org/apache/lucene/index/IndexWriterConfig.java（默认值节选）
  public static final int DEFAULT_MAX_BUFFERED_DOCS = DISABLE_AUTO_FLUSH;
  public static final double DEFAULT_RAM_BUFFER_SIZE_MB = 16.0;
  public static final int DEFAULT_RAM_PER_THREAD_HARD_LIMIT_MB = 1945;
```

- 写入先进 **DWPT（DocumentsWriterPerThread）** 的内存缓冲；一个 IndexWriter 有 **线程池**，每个线程独立 DWPT（`DocumentsWriterPerThreadPool`），减少争用
- `DocumentsWriter` 是所有 DWPT 的总管：管理删除队列、flush 队列、内存记账
- **默认按 RAM 触发**：`maxBufferedDocs = -1`，`ramBufferSizeMB = 16MB`；`ramPerThreadHardLimitMB = 1945MB` 是单个 DWPT 的硬上限

```java
// lucene/core/src/java/org/apache/lucene/index/FlushByRamOrCountsPolicy.java（onChange 节选）
  public void onChange(DocumentsWriterFlushControl control, DocumentsWriterPerThread perThread) {
    if (perThread != null
        && flushOnDocCount()
        && perThread.getNumDocsInRAM() >= indexWriterConfig.getMaxBufferedDocs()) {
      control.setFlushPending(perThread);
    } else if (flushOnRAM()) {
      final long limit = (long) (indexWriterConfig.getRAMBufferSizeMB() * 1024.d * 1024.d);
      final long activeRam = control.activeBytes();
      final long deletesRam = control.getDeleteBytesUsed();
      if (deletesRam >= limit && activeRam >= limit && perThread != null) {
        flushDeletes(control);
        flushActiveBytes(control, perThread);
      } else if (deletesRam >= limit) {
        flushDeletes(control);
      } else if (activeRam + deletesRam >= limit && perThread != null) {
        flushActiveBytes(control, perThread);
      }
    }
  }
```

- **FlushPolicy** 决定何时把某个 DWPT 标为 `flushPending`：达到 `maxBufferedDocs`（若启用）或活跃内存 + 删除内存超过 `ramBufferSizeMB`
- 注意是**按 DWPT 标记**（`findLargestNonPendingWriter` 选最大者），不是所有线程一起清；所以写入可以持续进行，flush 是细粒度流水线

### 3.2 DWPT flush：写缓冲变成不可变 segment

```java
// lucene/core/src/java/org/apache/lucene/index/DocumentsWriterPerThread.java（flush 节选）
  FlushedSegment flush(DocumentsWriter.FlushNotifications flushNotifications) throws IOException {
    assert flushPending.get() == Boolean.TRUE;
    assert numDocsInRAM > 0;
    segmentInfo.setMaxDoc(numDocsInRAM);
    final SegmentWriteState flushState =
        new SegmentWriteState(
            infoStream, directory, segmentInfo, fieldInfos.finish(),
            pendingUpdates, new IOContext(new FlushInfo(numDocsInRAM, lastCommittedBytesUsed)));
    ...
      sortMap = indexingChain.flush(flushState);
    ...
      final SegmentCommitInfo segmentInfoPerCommit =
          new SegmentCommitInfo(
              segmentInfo, 0, flushState.softDelCountOnFlush, -1L, -1L, -1L,
              StringHelper.randomId());
    ...
  }
```

- `indexingChain.flush(flushState)` 把内存里的倒排、doc values、stored fields 写成新的 segment 文件
- 新段是**不可变的**（E4）；返回 `FlushedSegment` 后由 `DocumentsWriter` 处理 `flushControl`，加入待发布列表

### 3.3 NRT reader：refresh 的 Lucene 侧入口

```java
// lucene/core/src/java/org/apache/lucene/index/DirectoryReader.java（节选）
  /**
   * Open a near real time IndexReader from the {@link org.apache.lucene.index.IndexWriter}.
   */
  public static DirectoryReader open(final IndexWriter writer) throws IOException {
    return open(writer, true, false);
  }
  ...
  public static DirectoryReader openIfChanged(DirectoryReader oldReader, IndexWriter writer)
      throws IOException {
    return openIfChanged(oldReader, writer, true);
  }
```

- **`DirectoryReader.open(writer)`**：打开一个能看见 writer 当前内存缓冲 + 已写段的 NRT reader
- **`openIfChanged(oldReader, writer)`**：没有变化返回 null；有变化才打开新的 reader（ES 的 `ReferenceManager` 就是按"有新变化才 refresh"管理 reader）
- `open(writer, applyAllDeletes, writeAllDeletes)`：是否把缓冲中的删除也应用到这个 reader，以及是否把删除写成文件而不是随 reader 带在内存
- 注意：**refresh 不做 Lucene commit**；新段文件即使写了，commit 点仍是旧的 `segments_N`，所以"可搜"不等于"已提交持久"

### 3.4 ES 引擎：InternalEngine 的 index / refresh / flush

```java
// server/src/main/java/org/elasticsearch/index/engine/InternalEngine.java（index 节选）
    public IndexResult index(Index index) throws IOException {
        final boolean doThrottle = index.origin().isRecovery() == false;
        try (var ignored1 = acquireEnsureOpenRef()) {
            ...
                final IndexingStrategy plan = indexingStrategyForOperation(index);
                ...
                    if (index.origin() == Operation.Origin.PRIMARY) {
                        index = new Index(
                            index.uid(), index.parsedDoc(),
                            generateSeqNoForOperationOnPrimary(index), ...);
                        ...
                    } else {
                        markSeqNoAsSeen(index.seqNo());
                    }
                    ...
                    if (plan.indexIntoLucene || plan.addStaleOpToLucene) {
                        indexResult = indexIntoLucene(index, plan);
                    } else {
                        indexResult = new IndexResult(...);
                    }
                }
                if (index.origin().isFromTranslog() == false) {
                    final Translog.Location location;
                    if (indexResult.getResultType() == Result.Type.SUCCESS) {
                        location = translog.add(new Translog.Index(index, indexResult));
                    } else if (indexResult.getSeqNo() != SequenceNumbers.UNASSIGNED_SEQ_NO) {
                        ...
                    } else {
                        location = null;
                    }
                    indexResult.setTranslogLocation(location);
                }
                ...
                localCheckpointTracker.markSeqNoAsProcessed(indexResult.getSeqNo());
                ...
```

- **`indexingStrategyForOperation`**：判定 create / update / noop（版本、`if_seq_no`、`version_type` 等）
- **Primary 生成 seqNo**（`generateSeqNoForOperationOnPrimary`）；**Replica 复用请求里的 seqNo**（`markSeqNoAsSeen`）
- **`indexIntoLucene`**：create 走 `addDocs` → `IndexWriter.addDocument`；update 走 `updateDocs` → `IndexWriter.updateDocument`；stale op 走 `addStaleDocs`
- **`translog.add(new Translog.Index(...))`**：写 translog 并拿到 `Location`（后续持久性追踪用）
- **`localCheckpointTracker`**：记录已处理/已持久化的 seqNo，局部/全局 checkpoint 的基础

```java
// server/src/main/java/org/elasticsearch/index/engine/InternalEngine.java（indexIntoLucene 节选）
        index.parsedDoc().updateSeqID(index.seqNo(), index.primaryTerm());
        index.parsedDoc().version().setLongValue(plan.versionForIndexing);
        try {
            if (plan.addStaleOpToLucene) {
                addStaleDocs(index.docs(), indexWriter);
            } else if (plan.useLuceneUpdateDocument) {
                updateDocs(index.uid(), index.docs(), indexWriter);
            } else {
                addDocs(index.docs(), indexWriter);
            }
            return new IndexResult(plan.versionForIndexing, index.primaryTerm(), index.seqNo(), ...);
```

### 3.5 Translog：translog 文件、缓冲与 fsync

```java
// server/src/main/java/org/elasticsearch/index/translog/Translog.java（add 节选）
    public Location add(final Operation operation) throws IOException {
        try (ReleasableBytesStreamOutput out = new ReleasableBytesStreamOutput(bigArrays)) {
            writeOperationWithSize(out, operation);
            final BytesReference bytes = out.bytes();
            readLock.lock();
            try {
                ensureOpen();
                ...
                return current.add(bytes, operation.seqNo());
            } finally {
                readLock.unlock();
            }
        } ...
    }
```

```java
// server/src/main/java/org/elasticsearch/index/translog/TranslogWriter.java（add 节选）
    public Translog.Location add(final BytesReference data, final long seqNo) throws IOException {
        long bufferedBytesBeforeAdd = this.bufferedBytes;
        if (bufferedBytesBeforeAdd >= forceWriteThreshold) {
            writeBufferedOps(Long.MAX_VALUE, bufferedBytesBeforeAdd >= forceWriteThreshold * 4);
        }
        ...
            data.writeTo(buffer);
        ...
            nonFsyncedSequenceNumbers.add(seqNo);
        ...
    }
```

```java
// TranslogWriter.java（syncUpTo 节选）
                    try {
                        // Write ops will release operations.
                        writeAndReleaseOps(toWrite);
                        assert channel.position() == checkpointToSync.offset;
                    } catch (final Exception ex) { ... }
                    // now do the actual fsync outside of the synchronized block such that
                    // we can continue writing to the buffer etc.
                    try {
                        assert lastSyncedCheckpoint.offset != checkpointToSync.offset || toWrite.length() == 0;
                        if (lastSyncedCheckpoint.offset != checkpointToSync.offset && fsync) {
                            channel.force(false);
                        }
                        Checkpoint.write(checkpointChannel, checkpointPath, checkpointToSync, fsync);
                    } catch (final Exception ex) { ... }
```

- **写缓冲**：每条操作先编码进 `TranslogWriter` 的 `buffer`；`bufferedBytes >= forceWriteThreshold`（`TranslogConfig.DEFAULT_BUFFER_SIZE = 1MB`）才触发 `writeBufferedOps`
- **fsync**：`syncUpTo` 在写锁外执行 `channel.force(false)`，同时把 checkpoint 写盘；`syncNeeded()` 看 offset/globalCheckpoint/minTranslogGeneration 是否变化
- **generation 滚动**：当前 translog 超过 `index.translog.generation_threshold_size`（默认 64MB）时 `shouldRollGeneration()` → 新 translog 文件
- **删除旧 translog**：由 `TranslogDeletionPolicy` 按 Lucene commit 引用的最小 generation 与 checkpoint 决定；flush 后 `trimUnreferencedReaders()` 清掉不再需要的文件

```java
// Translog.java（Durability 枚举）
    public enum Durability {
        /** Async durability - translogs are synced based on a time interval. */
        ASYNC,
        /** Request durability - translogs are synced for each high level request (bulk, index, delete) */
        REQUEST
    }
```

### 3.6 ES 侧的默认值与调度

```java
// server/src/main/java/org/elasticsearch/index/IndexSettings.java（节选）
    public static final Setting<TimeValue> INDEX_TRANSLOG_SYNC_INTERVAL_SETTING = Setting.timeSetting(
        "index.translog.sync_interval", TimeValue.timeValueSeconds(5), ...);
    public static final Setting<Translog.Durability> INDEX_TRANSLOG_DURABILITY_SETTING = Setting.enumSetting(
        Translog.Durability.class, "index.translog.durability", Translog.Durability.REQUEST, ...);
    public static final TimeValue DEFAULT_REFRESH_INTERVAL = new TimeValue(1, TimeUnit.SECONDS);
    public static final Setting<TimeValue> INDEX_REFRESH_INTERVAL_SETTING = Setting.timeSetting(
        "index.refresh_interval", ... DEFAULT_REFRESH_INTERVAL ...);
    public static final Setting<ByteSizeValue> INDEX_TRANSLOG_FLUSH_THRESHOLD_SIZE_SETTING = Setting.byteSizeSetting(
        "index.translog.flush_threshold_size", new ByteSizeValue(10, ByteSizeUnit.GB), ...);
    public static final Setting<TimeValue> INDEX_TRANSLOG_FLUSH_THRESHOLD_AGE_SETTING = Setting.timeSetting(
        "index.translog.flush_threshold_age", new TimeValue(1, TimeUnit.MINUTES), ...);
    public static final Setting<ByteSizeValue> INDEX_TRANSLOG_GENERATION_THRESHOLD_SIZE_SETTING = Setting.byteSizeSetting(
        "index.translog.generation_threshold_size", new ByteSizeValue(64, ByteSizeUnit.MB), ...);
```

```java
// server/src/main/java/org/elasticsearch/indices/IndexService.java（节选）
    static final class AsyncRefreshTask extends BaseAsyncTask {
        AsyncRefreshTask(IndexService indexService) {
            super(indexService, indexService.threadPool.executor(ThreadPool.Names.REFRESH),
                  indexService.getIndexSettings().getRefreshInterval());
        }
        protected void runInternal() { indexService.maybeRefreshEngine(false); }
    }

    static final class AsyncTranslogFSync extends BaseAsyncTask {
        AsyncTranslogFSync(IndexService indexService) {
            super(indexService, indexService.threadPool.executor(ThreadPool.Names.FLUSH),
                  indexService.getIndexSettings().getTranslogSyncInterval());
        }
        protected void runInternal() { indexService.maybeFSyncTranslogs(); }
    }
```

- **刷新任务**：`AsyncRefreshTask` 在 `REFRESH` 线程池按 `index.refresh_interval`（默认 1 秒）调度
- **fsync 任务**：只有 `durability=ASYNC` 时创建 `AsyncTranslogFSync`（`updateFsyncTaskIfNecessary`），在 `FLUSH` 线程池每 `index.translog.sync_interval`（默认 5 秒）调用 `maybeFSyncTranslogs` → `shard.sync()`
- **`REQUEST` 模式**不创建该定时任务；每个写请求结束时同步 fsync（`IndexShard.syncAfterWrite`）

### 3.7 内存控制与写入拒绝

```java
// server/src/main/java/org/elasticsearch/indices/IndexingMemoryController.java（节选）
    public static final Setting<TimeValue> SHARD_INACTIVE_TIME_SETTING = Setting.positiveTimeSetting(
        "indices.memory.shard_inactive_time", TimeValue.timeValueMinutes(5), ...);
    public static final Setting<TimeValue> SHARD_MEMORY_INTERVAL_TIME_SETTING = Setting.positiveTimeSetting(
        "indices.memory.interval", TimeValue.timeValueSeconds(5), ...);
```

- **`indices.memory.index_buffer_size = 10%`**（堆的 10%，`min_index_buffer_size = 48MB`，`max_index_buffer_size = -1` 不设上限）：所有分片的索引内存预算
- **每 5 秒**检查一次；超过预算时优先 refresh 占用最大的分片（`shard.writeIndexingBuffer()` / 让刷新释放），超过 1.5× 预算会 **throttle** 写入线程；分片 **5 分钟**无写入视为 inactive，可在 refresh 时减少内存占用

```java
// server/src/main/java/org/elasticsearch/index/IndexingPressure.java（节选）
    public static final Setting<ByteSizeValue> MAX_INDEXING_BYTES = Setting.memorySizeSetting(
        "indexing_pressure.memory.limit", "10%", Setting.Property.NodeScope);
    ...
    public IndexingPressure(Settings settings) {
        this.primaryAndCoordinatingLimits = MAX_INDEXING_BYTES.get(settings).getBytes();
        this.replicaLimits = (long) (this.primaryAndCoordinatingLimits * 1.5);
    }
    ...
    public Releasable markCoordinatingOperationStarted(int operations, long bytes, boolean forceExecution) {
        ...
        if (forceExecution == false && totalBytes > primaryAndCoordinatingLimits) {
            ...
            throw new EsRejectedExecutionException("rejected execution of coordinating operation [...", false);
        }
```

- **`indexing_pressure.memory.limit = 10%`**（堆）；副本写入限额是其 **1.5 倍**（15%）
- 协调+主分片在途写入字节超过限额 → 抛 `EsRejectedExecutionException`；副本超过自己的限额同理
- 另有 **`write` 线程池**：固定大小 `allocatedProcessors`，队列 **10000**；队列满同样拒绝

```java
// server/src/main/java/org/elasticsearch/threadpool/ThreadPool.java（节选）
        entry(Names.WRITE, ThreadPoolType.FIXED),
        ...
            Names.WRITE,
            new FixedExecutorBuilder(settings, Names.WRITE, allocatedProcessors, 10000,
                                     new TaskTrackingConfig(true, 0.1))
```

---

## 四、关键流程

### 4.1 写请求：从 Bulk 到 Lucene/translog

```
Bulk/Index 请求
  → 路由到 primary（routing）
  → IndexShard.applyIndexOperationOnPrimary → index(engine, operation)
    → InternalEngine.index
      ① indexingStrategyForOperation（create/update/noop）
      ② primary 生成 seqNo；replica 用请求 seqNo
      ③ indexIntoLucene：addDocs / updateDocs / addStaleDocs
      ④ translog.add：写操作进 translog 缓冲
      ⑤ localCheckpointTracker.markSeqNoAsProcessed
  → 请求结束：REQUEST 持久性下 fsync translog（syncAfterWrite）→ 返回客户端
  → 复制到 replicas（按 seqNo）
```

- **此时文档还不可搜**：它在 Lucene 的 DWPT 内存缓冲里；要等 refresh 把缓冲 flush 成段并换 reader
- **`update` 的底层**：`indexStrategyForOperation` 找到旧文档版本 → `updateDocs`（delete+add，E4）
- **translog 在 Lucene 写入之后写**：确保文档已经进入 Lucene 缓冲；崩溃后重放时从 Lucene commit + translog 恢复（会去重）

### 4.2 refresh：文档从"写了"到"可搜"

```java
// server/src/main/java/org/elasticsearch/index/shard/IndexShard.java（scheduledRefresh 节选）
    public void scheduledRefresh(ActionListener<Boolean> listener) {
        ActionListener.run(listener, l -> {
            verifyNotClosed();
            boolean listenerNeedsRefresh = refreshListeners.refreshNeeded();
            final Engine engine = getEngine();
            if (isReadAllowed() && (listenerNeedsRefresh || engine.refreshNeeded())) {
                if (listenerNeedsRefresh == false
                    && engine.allowSearchIdleOptimization()
                    && isSearchIdle()
                    && indexSettings.isExplicitRefresh() == false
                    && active.get()) {
                    // 搜索空闲：跳过本次定时刷新
                    engine.maybePruneDeletes();
                    l.onResponse(false);
                    return;
                } else {
                    engine.maybeRefresh("schedule", l.map(Engine.RefreshResult::refreshed));
                    return;
                }
            }
            engine.maybePruneDeletes();
            l.onResponse(false);
        });
    }
```

```java
// server/src/main/java/org/elasticsearch/index/engine/InternalEngine.java（refresh 节选）
    private RefreshResult refresh(String source, SearcherScope scope, boolean block) throws EngineException {
        final long localCheckpointBeforeRefresh = localCheckpointTracker.getProcessedCheckpoint();
        boolean refreshed = false;
        long segmentGeneration = RefreshResult.UNKNOWN_GENERATION;
        try {
            if (store.tryIncRef()) {
                try {
                    ReferenceManager<ElasticsearchDirectoryReader> referenceManager = getReferenceManager(scope);
                    ...
                    if (block) {
                        referenceManager.maybeRefreshBlocking();
                        refreshed = true;
                    } else {
                        refreshed = referenceManager.maybeRefresh();
                    }
                    if (refreshed) {
                        final ElasticsearchDirectoryReader current = referenceManager.acquire();
                        try {
                            segmentGeneration = Math.max(current.getIndexCommit().getGeneration(), ...);
                        } finally {
                            referenceManager.release(current);
                        }
                    }
                } finally {
                    store.decRef();
                }
                if (refreshed) {
                    lastRefreshedCheckpointListener.updateRefreshedCheckpoint(localCheckpointBeforeRefresh);
                }
            }
```

- **两条路径**：定时刷新（`AsyncRefreshTask` → `IndexService.maybeRefreshEngine` → 每个 shard `scheduledRefresh`）与**显式刷新**（`?refresh=true` 或 `refresh=wait_for` 触发 refresh listener）
- **`refreshNeeded`**：Lucene 有未刷的变更（DWPT 缓冲 / 新删除）才需要真正换 reader；否则空跑
- **`ReferenceManager.maybeRefresh/maybeRefreshBlocking`**：内部调用 `DirectoryReader.openIfChanged(old, writer)`；有变化才新建 reader 并替换，旧 reader 等引用释放后关闭（不阻塞正在进行的查询）
- **`search idle` 优化**：`index.search.idle.after`（默认 30 秒）没有搜索请求且未显式配置 refresh 时，跳过定时 refresh，避免空转；下一次搜索访问会注册 listener 触发刷新
- **refresh 之后**：文档可被搜索；**但 Lucene 还没 commit**，最新段没有进入 `segments_N`，如果此时崩溃，恢复靠 translog 重放（此时段文件可能还没 fsync 或没提交）

### 4.3 flush：Lucene commit + translog 滚动清理

```java
// server/src/main/java/org/elasticsearch/index/engine/Engine.java（flush 节选）
    public void flush(boolean force, boolean waitIfOngoing) throws EngineException {
        PlainActionFuture<FlushResult> future = new PlainActionFuture<>();
        flush(force, waitIfOngoing, future);
        future.actionGet();
    }
    ...
    public final void flush(boolean force, boolean waitIfOngoing, ActionListener<FlushResult> listener) {
        try (var ignored = acquireEnsureOpenRef()) {
            flushHoldingLock(force, waitIfOngoing, listener);
        }
    }
```

```java
// server/src/main/java/org/elasticsearch/index/engine/InternalEngine.java（flushHoldingLock 节选）
            boolean hasUncommittedChanges = hasUncommittedChanges();
            if (hasUncommittedChanges
                || force
                || shouldPeriodicallyFlush()
                || getProcessedLocalCheckpoint() > Long.parseLong(
                    lastCommittedSegmentInfos.userData.get(SequenceNumbers.LOCAL_CHECKPOINT_KEY))) {
                ensureCanFlush();
                Translog.Location commitLocation = getTranslogLastWriteLocation();
                try {
                    translog.rollGeneration();
                    ...
                    preCommitSegmentGeneration.set(lastCommittedSegmentInfos.getGeneration() + 1);
                    commitIndexWriter(indexWriter, translog);
                    logger.trace("finished commit for flush");
                    // we need to refresh in order to clear older version values
                    refresh("version_table_flush", SearcherScope.INTERNAL, true);
                    translog.trimUnreferencedReaders();
                    ...
                } ...
            }
```

```java
// InternalEngine.java（shouldPeriodicallyFlush 节选）
    private boolean shouldPeriodicallyFlush(long flushThresholdSizeInBytes, long flushThresholdAgeInNanos) {
        ensureOpen();
        if (shouldPeriodicallyFlushAfterBigMerge.get()) {
            return true;
        }
        final long localCheckpointOfLastCommit = Long.parseLong(
            lastCommittedSegmentInfos.userData.get(SequenceNumbers.LOCAL_CHECKPOINT_KEY)
        );
        final long translogGenerationOfLastCommit = translog.getMinGenerationForSeqNo(
            localCheckpointOfLastCommit + 1
        ).translogFileGeneration;
        if (translog.sizeInBytesByMinGen(translogGenerationOfLastCommit) < flushThresholdSizeInBytes
            && relativeTimeInNanosSupplier.getAsLong() - lastFlushTimestamp < flushThresholdAgeInNanos) {
            return false;
        }
        ...
```

- **触发条件**：有未提交变更 +（`force` 或 translog 超过 `flush_threshold_size=10GB` 或距上次 flush 超过 `flush_threshold_age=1min` 或本地 checkpoint 落后）
- **步骤**：`translog.rollGeneration()`（当前 translog 落定，开新 generation）→ `commitIndexWriter(indexWriter, translog)`（`IndexWriter.commit`：全量 flush DWPT + 写 `segments_N` + fsync）→ 内部 refresh（清 version map）→ `translog.trimUnreferencedReaders()`（删除已被 commit 覆盖的旧 translog）→ `waitForCommitDurability`（确认 commit 已持久）
- **周期性触发**：后台 `AsyncAfter`/flush 线程（`flush_threshold_size` / `flush_threshold_age`）；也可以显式 `POST /index/_flush`
- **注意**：ES flush 中的 **Lucene commit** 是"真正持久"的分界；`_flush` 不做 merge（E4 的 merge 是另一条后台线）

### 4.4 translog fsync：durability 的两种模式

```
REQUEST（默认）:
  index/bulk/delete 请求结束 → IndexShard.syncAfterWrite(location) 
    → engine.asyncEnsureTranslogSynced(location) → TranslogWriter.syncUpTo
    → writeBufferedOps + channel.force(false) + 写 checkpoint
  返回客户端前，translog 已 fsync

ASYNC:
  写请求不等待 fsync；返回客户端
  IndexService.AsyncTranslogFSync（每 sync_interval=5s）
    → maybeFSyncTranslogs → 每个 shard 调 shard.sync() 若 syncNeeded
    → TranslogWriter.syncUpTo(...)
```

- **`REQUEST`**：每条请求结束做一次 fsync（批量请求一次 fsync 覆盖整批）→ 丢数据窗口最小，但增加请求延迟（fsync 开销）
- **`ASYNC`**：后台每 5 秒 fsync → 吞吐更好，但节点崩溃最多丢约 5 秒的写入
- **`TranslogWriter.syncUpTo`**：先持写锁 `writeAndReleaseOps` 把缓冲写入 `FileChannel`，锁外 `channel.force(false)`；checkpoint 写盘后才更新 `lastSyncedCheckpoint`
- **`syncNeeded()`**：`totalOffset != lastSyncedCheckpoint.offset || globalCheckpoint != ... || minTranslogGeneration != ...`，避免无变更时多余 fsync

### 4.5 崩溃恢复：从 Lucene commit + translog 重放

- ES 启动/分片恢复时，先读 Lucene 最后一个 commit 的 `segments_N`，得到 commit 的**本地 checkpoint**
- 读取 commit 之后的 translog 操作（按 seqNo），重放到引擎：**已经存在于 Lucene 的文档（seqNo ≤ commit checkpoint）跳过**，其余 `index` 重放
- 重放完成后得到一个包含最新操作的新索引状态；未提交的文档在重放后也可搜（会触发 refresh/open reader）
- **代价**：如果 flush 阈值太大、translog 很大，恢复重放时间长；所以 `translog.flush_threshold_size` / `threshold_age` 同时是"磁盘空间 vs 恢复时间"的取舍

---

## 五、设计取舍

### 5.1 每条写都 commit vs 每 N 条 flush

- 每条 commit：持久性最好，但每次都要 flush DWPT + fsync 多个文件 + 写 `segments_N`，吞吐极低
- 周期 flush + translog：写入只拼内存 + 追加 translog；崩溃重放 translog 恢复；代价是恢复时间和 translog 磁盘占用
- **ES 的选择**：translog 保证"已确认写入"在节点崩溃后不丢（按 durability）；flush 控制 translog 长度和恢复时间

### 5.2 refresh vs flush

- **refresh**：把内存缓冲变成新段并打开 reader，成本主要是 flush 新段 + 打开 reader；**不做 Lucene commit、不清理 translog**
- **flush**：Lucene commit + roll/trim translog；更重、改变 commit 点、允许回收 translog，但不产生新的"可搜变化"（它包含所有已 refresh 的段；commit 之前会 flush 所有 DWPT）
- 所以：**数据可搜靠 refresh，数据可恢复靠 flush+translog**；`refresh_interval` 影响可见延迟，`translog.flush_threshold_*` 影响恢复时间和磁盘

### 5.3 refresh_interval 的取舍

- 默认 1 秒：写入后平均 0.5 秒可搜；段数量与写入速率成正比（merge 跟得上即可）
- 调大（如 30s）：写入吞吐更高、段更少，但可见延迟变大（不适合写后立即查）
- 设为 `-1`：关闭定时 refresh，完全手动 `?refresh=true`；适合批量导入；导入完成后显式 refresh 再对外查询
- 搜索空闲优化（30s）：无搜索时跳过定时 refresh，降低空转开销；下次搜索时强制刷新

### 5.4 durability 的取舍

- `REQUEST`（默认）：更安全（单请求级持久），多一次 fsync；对高写入吞吐场景可用 `ASYNC`
- `ASYNC`：每 5 秒 fsync，吞吐更高，但节点宕机可能丢 5 秒数据
- **不是"不丢"与"丢一点"的抽象选择**：还要配合副本（primary fsync 后同步副本？ES 的副本复制是请求级别，副本收到并写入后 ack）；单节点仍要配合 `wait_for_active_shards`

### 5.5 内存缓冲与写入拒绝

- **Lucene RAM buffer 16MB** 是单 IndexWriter 的阈值；**ES 索引内存预算 `indices.memory.index_buffer_size=10%`** 是节点级阈值
- 超过索引内存预算 → refresh 最大分片 / throttle 写入；**在途写入字节超 `indexing_pressure` 10%（副本 15%）→ 拒绝**；**`write` 线程池队列 10000 满 → 拒绝**
- 取舍：内存大 → 批处理多、段少、吞吐高；内存小 → flush 频繁、段多、merge 压力大；写入拒绝是保护节点不 OOM 的保险丝

---

## 六、生产视角

### 6.1 看写入、refresh、flush、translog

```json
GET /my_index/_stats?level=shards

GET /my_index/_stats/refresh,flush,merges,indexing
```

- `_stats` 里关注：`indexing.index_total`、`refresh.total` / `refresh.time_in_millis`、`flush.total` / `flush.time_in_millis`、`merges`、`translog.operations` / `translog.uncommitted_operations`
- `GET /my_index/_recovery?human` 看恢复重放；`GET _nodes/stats/indices` 看 `indexing_pressure`（`indexing_pressure.memory`、`rejections`）与 `translog`

### 6.2 批量导入

- 导入前 `PUT /my_index/_settings {"index.refresh_interval": "-1", "index.number_of_replicas": 0}`（按需）
- 导入后 `POST /my_index/_refresh`，恢复 `refresh_interval`、副本；如需释放空间 `POST /my_index/_forcemerge?max_num_segments=1`（只读索引，E4）
- 不要用 `?refresh=true` 逐条写；`refresh=wait_for` 是"等下一次 refresh 完成后返回"，但大量并发 `wait_for` 会造成 refresh 风暴

### 6.3 关键参数

| 参数 | 默认 | 作用 |
|---|---|---|
| `index.refresh_interval` | 1s（`-1` 关闭） | 定时 refresh 间隔；搜索空闲 30s 会跳过 |
| `index.translog.durability` | `REQUEST` | 每请求 fsync；`ASYNC` 按间隔批量 |
| `index.translog.sync_interval` | 5s | `ASYNC` 的 fsync 间隔 |
| `index.translog.flush_threshold_size` | 10GB | translog 未提交量达到即触发 flush |
| `index.translog.flush_threshold_age` | 1m | 超过时间也触发 flush |
| `index.translog.generation_threshold_size` | 64MB | translog 滚动 generation 的阈值 |
| `indices.memory.index_buffer_size` | 10% | 节点级索引内存预算（floor 48MB） |
| `indices.memory.shard_inactive_time` | 5m | 分片无写入视为 inactive |
| `indices.memory.interval` | 5s | 内存控制器检查周期 |
| `indexing_pressure.memory.limit` | 10% | 在途写入内存上限（副本 1.5×） |
| `thread_pool.write.size` / `queue_size` | CPU / 10000 | 写线程池与队列 |

### 6.4 写入拒绝与常见坑

| 现象 | 原因 / 处理 |
|---|---|
| `EsRejectedExecutionException: rejected execution` | `write` 线程池队列满（10000）或 `indexing_pressure` 超限；看 `GET _nodes/stats/thread_pool`、`indexing_pressure`；降写入速率 / 扩容 / 调大 `index.refresh_interval` 降低段压力 |
| `es_rejected_execution_exception` 持续 | 写入量 > 节点处理能力；检查 merge/flush/refresh 是否占满 IO；不要盲目调大队列，会延迟失败、拖垮节点 |
| 写入后立刻查不到 | refresh 未发生（默认 1s；或 `refresh_interval=-1`）；写后读用 `?refresh=wait_for`/`true` 或 `GET` 文档（实时） |
| `refresh=wait_for` 造成刷新风暴 | 大量并发写后读请求每一条都触发 refresh；改批量导入后手动 refresh，或只对关键读用 |
| 磁盘被 translog 占满 | flush 阈值 10GB/1min 未触发（写入量小/长期无 flush）或 translog 删除策略问题；看 `translog` stats，手动 `POST _flush` |
| 节点宕机丢最新写入 | `durability=ASYNC`（最多 5 秒）；改 `REQUEST` 或接受权衡 |
| 恢复很慢 | translog 太大 / `flush_threshold_size` 太大；降低阈值、增大 flush 频率（代价是更多小段） |
| 内存高/GC 抖动 | 索引缓冲 10% + fielddata/聚合 + 段过多；看 `indices.memory`、`indexing_pressure`、`_stats` |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："一条数据写入 ES 的完整流程"

**及格**：
> 写到 primary shard 的 Lucene 缓冲，同时写 translog；refresh 后可以被搜索；flush 时落 Lucene commit 并清理 translog；然后同步到副本。

**良好**：
> 1. 请求路由到 primary；`InternalEngine.index`：生成 seqNo、判断 create/update、写 Lucene（addDocument/updateDocument）、写 translog
> 2. translog 持久性：`REQUEST` 每请求 fsync；`ASYNC` 每 5 秒由 `AsyncTranslogFSync` fsync
> 3. refresh（默认 1s）：DWPT flush 成新 segment，`ReferenceManager` 用 `DirectoryReader.openIfChanged` 打开新 NRT reader；文档可搜
> 4. flush：`translog.rollGeneration` → `IndexWriter.commit`（全量 flush + `segments_N`）→ 内部 refresh → `trimUnreferencedReaders`
> 5. 副本：主分片执行后同步副本，按 seqNo 确认；`wait_for_active_shards` 控制等待
> 6. 写入拒绝：write 线程池队列、`indexing_pressure`、索引内存控制器 throttle

**优秀**：
> 补充源码：
> - Lucene：`IndexWriterConfig` `ramBufferSizeMB=16`、`maxBufferedDocs=-1`；`FlushByRamOrCountsPolicy.onChange` 超限 `setFlushPending`；`DocumentsWriterPerThread.flush` 写新 segment；`DirectoryReader.open(IndexWriter)` / `openIfChanged(old, writer)`
> - `InternalEngine.index`：`indexingStrategyForOperation` → `generateSeqNoForOperationOnPrimary` → `indexIntoLucene`（`addDocs/updateDocs/addStaleDocs`）→ `translog.add(new Translog.Index(...))` → `localCheckpointTracker.markSeqNoAsProcessed`
> - `InternalEngine.refresh`：`ReferenceManager.maybeRefresh/maybeRefreshBlocking`、`getIndexCommit().getGeneration()`、`lastRefreshedCheckpointListener`
> - `InternalEngine.flushHoldingLock`：`hasUncommittedChanges || force || shouldPeriodicallyFlush || checkpoint stale` → `translog.rollGeneration` → `commitIndexWriter` → `refresh(internal)` → `trimUnreferencedReaders` → `waitForCommitDurability`
> - `shouldPeriodicallyFlush`：`translog.sizeInBytesByMinGen` vs `flush_threshold_size(10GB)`；`relativeTimeInNanos - lastFlushTimestamp` vs `flush_threshold_age(1min)`
> - `TranslogWriter.add`：缓冲达 `forceWriteThreshold`（`TranslogConfig.DEFAULT_BUFFER_SIZE=1MB`）触发 `writeBufferedOps`；`syncUpTo` 锁外 `channel.force(false)` + checkpoint；`syncNeeded()`；`shouldRollGeneration`（64MB）
> - `IndexSettings`：`refresh_interval=1s`、`translog.durability=REQUEST`、`sync_interval=5s`、`flush_threshold_size=10GB`、`flush_threshold_age=1m`、`generation_threshold_size=64MB`
> - `IndexService`：`AsyncRefreshTask`（REFRESH 线程池）、`AsyncTranslogFSync`（FLUSH 线程池，仅 ASYNC 时创建）
> - `IndexShard.scheduledRefresh`（search idle 跳过）、`IndexShard.flush` → `Engine.flush(force, waitIfOngoing)`
> - `IndexingMemoryController`：`indices.memory.index_buffer_size=10%`、floor 48MB、5s 检查、5min inactive、throttle（>1.5×）；`IndexingPressure`：`indexing_pressure.memory.limit=10%`、副本 1.5×、`EsRejectedExecutionException`；`ThreadPool` write: size=CPU、queue=10000

### 7.2 追问："refresh 和 flush 的区别"

> refresh 把 DWPT 缓冲 flush 成新 segment 并打开 NRT reader，使文档可搜；不做 Lucene commit，也不清理 translog。flush（`_flush`）执行 Lucene commit（写 `segments_N`）、滚动 translog 并 `trimUnreferencedReaders` 清理旧 translog，是持久性与磁盘回收的分界；它更重，不改变可搜内容（commit 前会 flush 全部缓冲）。

### 7.3 追问："translog 有什么用？durability 怎么选"

> Lucene commit 太贵，写入先追加 translog（写前日志），崩溃恢复时从最后 commit + translog 重放，保证已确认写入不丢。`index.translog.durability=REQUEST` 每个写请求（bulk 一批）结束 fsync 一次，默认；`ASYNC` 不每请求 fsync，后台 `AsyncTranslogFSync` 每 `sync_interval`（5s）调 `shard.sync()`，吞吐高但宕机可能丢约 5 秒。选 `REQUEST` 求稳，`ASYNC` 要接受丢失窗口或用副本补偿。

### 7.4 追问："为什么 ES 近实时不是实时"

> Lucene 写入先进 DWPT 内存缓冲，不能直接搜；必须 refresh 把缓冲 flush 成段并换新 reader，才可见。ES 默认 `refresh_interval=1s` 定时 refresh，另有 `search idle` 优化（30s 无搜索跳过），所以写入到可搜通常有百毫秒到 1 秒级延迟。`?refresh=true` 强制刷新，`refresh=wait_for` 等下次刷新完成。

### 7.5 追问："写入拒绝怎么排查"

> 先看拒绝类型：`EsRejectedExecutionException` 来自 `write` 线程池队列满（默认 10000）或 `indexing_pressure` 超限（`indexing_pressure.memory.limit=10%`，副本 1.5×）；再看索引内存控制器是否在 throttle（`indices.memory.index_buffer_size=10%`）。查 `_nodes/stats/thread_pool`、`_nodes/stats/indices/indexing_pressure`、`_stats` 的 refresh/flush/merge 耗时；处理方向：降写入速率/重试、扩容、降低段/merge 压力、优化 mapping/批量大小；不要单纯调大队列。

### 7.6 追问："refresh 生成很多小段怎么办"

> 段多了靠 merge 合并（E4：TieredMergePolicy 选段，ConcurrentMergeScheduler 执行）；写入速率高 + refresh 频繁时小段更多，merge/IO 压力大。批量导入时把 `refresh_interval` 设为 `-1` 或调大，导入后手动刷新/forcemerge（只读索引）；不要频繁 `forcemerge` 活跃索引。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 写入 | Lucene 内存缓冲（DWPT）+ translog；`InternalEngine.index` 生成 seqNo → `indexIntoLucene` → `translog.add` |
| refresh | DWPT flush → 新 segment → `ReferenceManager` 换 NRT reader；默认 1s；不做 commit；`search idle` 30s 跳过 |
| flush | `translog.rollGeneration` → `commitIndexWriter` → refresh → `trimUnreferencedReaders`；阈值 10GB / 1min |
| translog | `DEFAULT_BUFFER_SIZE=1MB`；`syncUpTo` 锁外 `channel.force(false)`；`syncNeeded`；generation 64MB |
| durability | `REQUEST` 每请求 fsync（默认）；`ASYNC` 每 5s `AsyncTranslogFSync` |
| 写入拒绝 | write 线程池（CPU / 队列 10000）；`indexing_pressure` 10% / 副本 15%；内存控制器 10% / 48MB / 5s / 5min / throttle 1.5× |
| 恢复 | Lucene commit 之后的 translog 按 seqNo 重放；flush 阈值决定恢复时间与磁盘占用 |

下一篇：**E6 · query-then-fetch：两阶段查询与 BM25 打分**——QueryPhase、FetchPhase、相关性。

---

*本文源码引用自 Elasticsearch 8.15.0（tag `v8.15.0`）与 Lucene 9.11.1（tag `releases/lucene/9.11.1`）的 `IndexWriterConfig.java`、`FlushByRamOrCountsPolicy.java`、`DocumentsWriterPerThread.java`、`DocumentsWriter.java`、`DirectoryReader.java`、`IndexWriter.java`、`InternalEngine.java`、`Engine.java`、`IndexShard.java`、`IndexService.java`、`Translog.java`、`TranslogWriter.java`、`TranslogConfig.java`、`IndexSettings.java`、`IndexingMemoryController.java`、`IndexingPressure.java`、`ThreadPool.java` 等。函数名以该版本为准。*
