# HBase 源码深挖 ⑥/8 · MVCC 与并发读写：版本链、读不阻塞写与 flush 同步点

**HBase 的"读不阻塞写、写不阻塞读"不是数据库事务快照那一套：每个 Region 只有一个 `MultiVersionConcurrencyControl`，写开始 `begin()` 拿递增的 `writeNumber`，它被写进 WAL/`FSWALEntry` 并盖章到 Cell 的 sequenceId；写完（WAL 落盘/进 MemStore）后 `complete`/`completeAndWait` 推进 `readPoint`。读请求在 `RegionScannerImpl` 创建时固定一个 `readPt`（默认是当时 `mvcc.getReadPoint()`；`READ_UNCOMMITTED` 则是 `Long.MAX_VALUE`），`StoreFileScanner`/`SegmentScanner` 跳过 `seqId > readPt` 的 Cell，于是"读不看未完成写、写不阻塞读"；长 Scan 固定旧 `readPt` 时，`HRegion.getSmallestReadPoint()` 用 `min(当前 readPoint, 所有开放 scanner 的 readPt)` 保护老版本，`HStore.upsert`/`MutableSegment.upsert` 与 `Compactor` 据此只清理低于 smallestReadPoint 的旧 Put，避免把长扫描还要读的版本删掉。** 这套机制是 **Region 级轻量 MVCC**：解决单 Region 内读写并发和版本可见性，不是跨行/跨 Region 的全局快照，也不是 RDBMS 的可串行化事务；读不加行锁，同一行的并发写仍由 row lock 串行。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 6 篇（扩展 1/3）。H2 讲了写路径 `mvcc.begin → WAL → MemStore → completeAndWait`，H3 讲了 `StoreScanner`/`StoreFileScanner` 读路径与 BlockCache，H4 讲了 flush/Compaction 如何产生新版本；本篇把它们之间的"可见性"逻辑单独抽出来：writeNumber/readPoint/readPt 三者的关系、MVCC 写队列的推进语义、每层 scanner 如何按 readPt 过滤、`smallestReadPoint` 怎样保护开放扫描器、flush/Compaction/upsert 的同步点与版本清理边界。H7 进入 RowKey 设计、预分区与二级索引，H8 运维调优。
>
> **源码版本**：Apache HBase **2.6.7**（tag `rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）。涉及 `regionserver/MultiVersionConcurrencyControl.java`、`HRegion.java`、`RegionScannerImpl.java`、`StoreScanner.java`、`StoreFileScanner.java`、`SegmentScanner.java`、`DefaultMemStore.java`、`AbstractMemStore.java`、`MutableSegment.java`、`ImmutableSegment.java`、`Segment.java`、`HStore.java`、`compactions/Compactor.java`、`ReadPointCalculationLock.java`、`wal/WALUtil.java`、`client/Query.java`、`client/IsolationLevel.java`。
>
> **易错点先摆出来**：① `readPoint` 是"连续已完成写编号的高水位"，不是最大 writeNumber；队列头部有未完成写时，后面的写即使 `complete` 了也推不动 `readPoint`；② `complete()` 完成即返回但若不满足连续性不会等，`completeAndWait()` 才会等自己的 writeNumber 可见；③ 扫描器的 `readPt` 在创建时固定，flush 后 `StoreScanner.reopenAfterFlush()` 重开 HFile/MemStore scanner 仍沿用同一个 readPt（不会变新）；④ `Get` 每次新建 scanner 取当时 readPoint，所以"写 complete 后下一次 Get 可见"，但一个早先打开的长 Scan 仍看不到；⑤ 读路径不拿行锁，只有写路径按 row lock 串行；⑥ `IsolationLevel.READ_UNCOMMITTED` 只是把 readPoint 设为 `Long.MAX_VALUE` 绕过 MVCC 过滤（脏读，不提供事务）；⑦ `advanceTo` 要求 `readPoint == writePoint`（没有在途写），否则抛 `Already used this mvcc`，它只用于 replay/恢复/flush 等边界推进。

---

## 一、先说人话：一条写的"编号"和一次读的"水位"

| 概念 | 位置 | 含义 |
|---|---|---|
| `writePoint` | `MultiVersionConcurrencyControl` | 单调递增的写编号分配器；`begin()` 对它 +1 得到 `WriteEntry` / `writeNumber` |
| `Cell.sequenceId` | 每个 KeyValue | 由写路径盖章，等于它所属写的 `writeNumber`（WAL `WALKeyImpl` 的 MVCC write entry） |
| `readPoint` | `MultiVersionConcurrencyControl` | 连续已完成写的最高编号（高水位）；`complete` 按队列前缀推进 |
| `readPt` | `RegionScannerImpl` / `StoreScanner` / `StoreFileScanner` / `SegmentScanner` | 某个扫描器创建时冻结的可见性水位；Cell 的 seqId > readPt 就跳过 |
| `smallestReadPoint` | `HRegion.getSmallestReadPoint()` | `min(当前 mvcc.readPoint, 所有注册 RegionScanner 的 readPt)`；用于版本清理/Compaction 保留 |
| `IsolationLevel` | `Query.getIsolationLevel()` / `HRegion.getReadPoint()` | 默认 `READ_COMMITTED` 用 `mvcc.getReadPoint()`；`READ_UNCOMMITTED` 返回 `Long.MAX_VALUE` |

一条写从"拿编号"到"别人可见"的链路是：

1. `HRegion` 写路径（H2 的 `doMiniBatchMutate`）调用 WAL 写入 → `AbstractFSWAL.stampSequenceIdAndPublishToRingBuffer` 在 `key.getMvcc().begin(() -> ...)` 里递增 `writePoint`，拿到 `WriteEntry` 并随 `FSWALEntry` 入 ring buffer；
2. `append` 把 WAL key 的 sequenceId 设成这个 `WriteEntry.writeNumber`（H2 的 `stampRegionSequenceId`）；MemStore 中的 Cell 带同样 seqId；
3. WAL sync 后/写失败后，调用 `complete(writeEntry)`；成功路径 `completeAndWait(writeEntry)` 确保 `readPoint >= writeNumber`；
4. 之后打开的新 scanner 通过 `getReadPoint()` 拿到 ≥ 该 writeNumber 的 `readPt`，就能读到这条写；更早打开的 scanner 的 `readPt` 较小，仍看不到。

**为什么读不阻塞写**：读只是拿着自己的 `readPt` 扫描 HFile/MemStore，跳过 seqId 太大（更新）的版本；写只是 append WAL、插 MemStore，并在 `updatesLock.readLock()` 下短时间操作 active segment；读不持有行锁，写也不等待读结束。**为什么写不阻塞读**：写完成前 Cell 的 seqId > 任何已打开扫描器的 readPt（或正在等待推进），新读拿到的 readPoint 也只包含"连续完成"的写，读永远只消费"已完成写"快照。

---

## 二、背景：为什么是"每 Region 一个 MVCC"

HBase 的存储单元是 Region/Store/StoreFile，而不是单机 B+ 树的页锁事务系统。写路径要先写 WAL、再写 MemStore（或直接刷 HFile），读路径要合并 MemStore 多个 Segment、多个 HFile 和 BlockCache。如果读时对每个 Cell 加锁、或让写等待所有读，延迟会很差；如果读直接看 writePoint（最大写入编号），就会读到"只写了一半/多个子写中只完成一个"的中间状态。MVCC 的设计选择是：

- **按 Region 维护编号**：`HRegion` 构造 `mvcc = new MultiVersionConcurrencyControl(regionName)`；每个 Region 的读写编号独立，Region 间互不阻塞，也不提供跨 Region 一致性；
- **写编号 = 可见性边界**：一次 `begin()` 对应一次"写事务"，其所有 Cell 共享同一个 writeNumber；只有它之前的写全部完成，`readPoint` 才能推进到它，保证"要么看见整条写、要么完全不看见"（同一行/列族的写通常同属一个 batch/MVCC entry；跨 Region/跨行的写不在同一 MVCC 事务里，仍是逐行原子）；
- **读冻结水位**：一次 `Get` 新建 scanner，取当前 readPoint；一次 `Scan` 若服务端持续读，scanner 创建时固定 readPt（除非显式使用 `mvccReadPoint` 或 `READ_UNCOMMITTED`），之后即使新写完成也不改；
- **版本保留靠最老扫描器**：HBase 的版本清理/Compaction 会丢旧版本，但如果有长 Scan 还停在旧 readPt，`getSmallestReadPoint()` 会把它算进去，避免"扫描途中版本被删/合并"。

这与 H2 的"写路径"和 H3 的"读取路径"是同一套编号：H2 里 `mvcc.begin()`/`completeAndWait`、H3 里 `StoreFileScanner.skipKVsNewerThanReadpoint`/`SegmentScanner.updateCurrent` 都是本篇三件套的落地。

---

## 三、核心数据结构与源码

![HBase MVCC 与并发读写：writeNumber、readPt、版本过滤](06-MVCC与并发读写-figs/fig1-mvcc-visibility.png)

### 3.1 `MultiVersionConcurrencyControl`：readPoint/writePoint 与写队列

`MultiVersionConcurrencyControl` 是每 Region 的可见性核心，内部只有两个原子计数、一个写队列、一个等待对象：

```java
public class MultiVersionConcurrencyControl {
  private static final Logger LOG = LoggerFactory.getLogger(MultiVersionConcurrencyControl.class);
  private static final long READPOINT_ADVANCE_WAIT_TIME = 10L;

  final String regionName;
  final AtomicLong readPoint = new AtomicLong(0);
  final AtomicLong writePoint = new AtomicLong(0);
  private final Object readWaiters = new Object();
  /**
   * Represents no value, or not set.
   */
  public static final long NONE = -1;

  // This is the pending queue of writes.
  //
  // TODO(eclark): Should this be an array of fixed size to
  // reduce the number of allocations on the write path?
  // This could be equal to the number of handlers + a small number.
  // TODO: St.Ack 20150903 Sounds good to me.
  private final LinkedList<WriteEntry> writeQueue = new LinkedList<>();
```

`begin()` 在 `writeQueue` 锁内递增 `writePoint`、创建 `WriteEntry(number)` 入队；`begin(Runnable action)` 还会在同一把锁内执行 `action`（WAL 里用来 `ringBuffer.next()` 分配槽位，使槽位顺序与 MVCC 编号顺序一致）。`WriteEntry` 只有 `writeNumber` + `completed` 标志，`markCompleted()`/`isCompleted()` 由 `MultiVersionConcurrencyControl` 内部使用：

```java
  public WriteEntry begin(Runnable action) {
    synchronized (writeQueue) {
      long nextWriteNumber = writePoint.incrementAndGet();
      WriteEntry e = new WriteEntry(nextWriteNumber);
      writeQueue.add(e);
      action.run();
      return e;
    }
  }

  /**
   * Wait until the read point catches up to the write point; i.e. wait on all outstanding mvccs to
   * complete.
   */
  public void await() {
    // Add a write and then wait on reads to catch up to it.
    completeAndWait(begin());
  }

  /**
   * Complete a {@link WriteEntry} that was created by {@link #begin()} then wait until the read
   * point catches up to our write. At the end of this call, the global read point is at least as
   * large as the write point of the passed in WriteEntry. Thus, the write is visible to MVCC
   * readers.
   */
  public void completeAndWait(WriteEntry e) {
    if (!complete(e)) {
      waitForRead(e);
    }
  }
```

`complete()` 是整个可见性推进的关键：它把 `writeEntry` 标记完成，然后从队头开始遍历 `writeQueue`，**只要队头是 completed 就把它移除并把 `nextReadValue` 记为它的 writeNumber**，遇到第一个未完成的就 break；最后如果 `nextReadValue > 0`，才把 `readPoint` 设为它并 `notifyAll` 叫醒等待者。`completeAndWait` 在 `complete` 返回 false（自己的编号还不在连续前缀里）时调用 `waitForRead` 等待；`waitForRead` 每隔 10ms 检查并每 100 次打一次 `STUCK for ... millis` 日志——生产上看到这条日志，说明写队列某个在途写长期不完成，`readPoint` 被卡住：

```java
  public boolean complete(WriteEntry writeEntry) {
    synchronized (writeQueue) {
      writeEntry.markCompleted();
      long nextReadValue = NONE;
      boolean ranOnce = false;
      while (!writeQueue.isEmpty()) {
        ranOnce = true;
        WriteEntry queueFirst = writeQueue.getFirst();

        if (nextReadValue > 0) {
          if (nextReadValue + 1 != queueFirst.getWriteNumber()) {
            throw new RuntimeException("Invariant in complete violated, nextReadValue="
              + nextReadValue + ", writeNumber=" + queueFirst.getWriteNumber());
          }
        }

        if (queueFirst.isCompleted()) {
          nextReadValue = queueFirst.getWriteNumber();
          writeQueue.removeFirst();
        } else {
          break;
        }
      }

      if (!ranOnce) {
        throw new RuntimeException("There is no first!");
      }

      if (nextReadValue > 0) {
        synchronized (readWaiters) {
          readPoint.set(nextReadValue);
          readWaiters.notifyAll();
        }
      }
      return readPoint.get() >= writeEntry.getWriteNumber();
    }
  }
```

这意味着 **MVCC 的推进不是"谁完成谁推进"，而是严格按 `writeQueue` 顺序推进**：写 A（编号 10）还没完成，写 B（编号 11）即使已经 `append`/`complete`，`readPoint` 也只能停在 9，直到 A 完成才能一次跳到 11。这个"队头阻塞（head-of-line）"保证读不会看到 B 却看不到更早的 A；代价是任何长时间未完成/漏调 `complete` 的写都会卡住整个 Region 的可见性。`advanceTo` 则是边界推进（replay/恢复/flush 路径）：它循环 `tryAdvanceTo`，要求当前 `readPoint == writePoint`（队列无在途写），否则抛 `Already used this mvcc; ... too late to tryAdvanceTo`，并且不允许指针倒退：

```java
  public void advanceTo(long newStartPoint) {
    while (true) {
      long seqId = this.getWritePoint();
      if (seqId >= newStartPoint) {
        break;
      }
      if (this.tryAdvanceTo(newStartPoint, seqId)) {
        break;
      }
    }
  }

  /**
   * Step the MVCC forward on to a new read/write basis.
   * @param newStartPoint Point to move read and write points to.
   * @param expected      If not -1 (#NONE)
   * @return Returns false if <code>expected</code> is not equal to the current
   *         <code>readPoint</code> or if <code>startPoint</code> is less than current
   *         <code>readPoint</code>
   */
  boolean tryAdvanceTo(long newStartPoint, long expected) {
    synchronized (writeQueue) {
      long currentRead = this.readPoint.get();
      long currentWrite = this.writePoint.get();
      if (currentRead != currentWrite) {
        throw new RuntimeException("Already used this mvcc; currentRead=" + currentRead
          + ", currentWrite=" + currentWrite + "; too late to tryAdvanceTo");
      }
      if (expected != NONE && expected != currentRead) {
        return false;
      }

      if (newStartPoint < currentRead) {
        return false;
      }

      readPoint.set(newStartPoint);
      writePoint.set(newStartPoint);
    }
```

`begin()` 给 WAL 写路径用时，`complete` 的调用点在 H2 的 `doMiniBatchMutate`：成功路径 `batchOp.completeMiniBatchOperations` 调 `mvcc.completeAndWait`；如果 WAL 或 MemStore 写抛异常，`finally` 中若 `writeEntry != null` 会调用 `mvcc.complete(writeEntry)`（不等待）以清理队列、让后面写和读继续。看 HRegion 的两段：

```java
    /**
     * This method completes mini-batch operations by calling postBatchMutate() CP hook (if
     * required) and completing mvcc.
     */
    public void completeMiniBatchOperations(
      final MiniBatchOperationInProgress<Mutation> miniBatchOp, final WriteEntry writeEntry)
      throws IOException {
      if (writeEntry != null) {
        region.mvcc.completeAndWait(writeEntry);
      }
    }
```

```java
      // NOTE: writeEntry can be null here
      writeEntry = batchOp.writeMiniBatchOperationsToMemStore(miniBatchOp, writeEntry);

      // STEP 6. Complete MiniBatchOperations: If required calls postBatchMutate() CP hook and
      // complete mvcc for last writeEntry
      batchOp.completeMiniBatchOperations(miniBatchOp, writeEntry);
      writeEntry = null;
      success = true;
    } finally {
      // Call complete rather than completeAndWait because we probably had error if walKey != null
      if (writeEntry != null) mvcc.complete(writeEntry);
```

所以"失败写不能一直占着队头"是协议的一部分：即使写失败、MemStore 没写入，也要在 finally 中 `complete` 该 WriteEntry；否则后面所有读的 readPoint 都过不去，Region 会表现出"一直读旧数据/卡 `STUCK for`"。

### 3.2 读点从哪来：`RegionScannerImpl` 构造时冻结 `readPt`

读操作的可见性快照点来自 `RegionScannerImpl` 的构造函数。它先取 `IsolationLevel`（默认 `READ_COMMITTED`，见 `Query.getIsolationLevel()`），然后决定 `readPt`：

- 如果 `Scan` 携带内部 `mvccReadPoint > 0`（例如上层为一致性/重试指定了读点），直接用它；
- 否则如果是带 nonce 的操作，用 `NonceManager` 从 operation context 恢复的 MVCC；
- 否则调用 `region.getReadPoint(isolationLevel)`：`READ_COMMITTED` 返回 `mvcc.getReadPoint()`，`READ_UNCOMMITTED` 返回 `Long.MAX_VALUE`。

随后在 `smallestReadPointCalcLock` 的 RECORDING 模式下把 `(this, readPt)` 放进 `scannerReadPoints`，再初始化 scanners；scanner 关闭或初始化异常时从 map 移除。这样任何时刻 `getSmallestReadPoint` 都能看到所有仍存活的 RegionScanner 的读点：

```java
    this.operationId = scan.getId();

    // synchronize on scannerReadPoints so that nobody calculates
    // getSmallestReadPoint, before scannerReadPoints is updated.
    IsolationLevel isolationLevel = scan.getIsolationLevel();
    long mvccReadPoint = PackagePrivateFieldAccessor.getMvccReadPoint(scan);
    this.scannerReadPoints = region.scannerReadPoints;
    this.rsServices = region.getRegionServerServices();
    region.smallestReadPointCalcLock.lock(ReadPointCalculationLock.LockType.RECORDING_LOCK);
    try {
      if (mvccReadPoint > 0) {
        this.readPt = mvccReadPoint;
      } else if (hasNonce(region, nonce)) {
        this.readPt = rsServices.getNonceManager().getMvccFromOperationContext(nonceGroup, nonce);
      } else {
        this.readPt = region.getReadPoint(isolationLevel);
      }
      scannerReadPoints.put(this, this.readPt);
    } finally {
      region.smallestReadPointCalcLock.unlock(ReadPointCalculationLock.LockType.RECORDING_LOCK);
    }
```

```java
  /** Returns readpoint considering given IsolationLevel. Pass {@code null} for default */
  public long getReadPoint(IsolationLevel isolationLevel) {
    if (isolationLevel != null && isolationLevel == IsolationLevel.READ_UNCOMMITTED) {
      // This scan can read even uncommitted transactions
      return Long.MAX_VALUE;
    }
    return mvcc.getReadPoint();
  }
```

```java
  /**
   * Returns The isolation level of this query. If no isolation level was set for this query object,
   * then it returns READ_COMMITTED.
   */
  public IsolationLevel getIsolationLevel() {
    byte[] attr = getAttribute(ISOLATION_LEVEL);
    return attr == null ? IsolationLevel.READ_COMMITTED : IsolationLevel.fromBytes(attr);
  }
```

注意 `Query.getIsolationLevel()` 的默认值：未设置时是 `READ_COMMITTED`；`IsolationLevel.READ_UNCOMMITTED` 只把读点改成 `Long.MAX_VALUE`，让读越过 MVCC 过滤去读 seqId 更大的 Cell（包括在途/未完成写的 Cell）——这是脏读，不参与锁、不做事务冲突检测；HBase 2.x 只有这两种枚举，没有 `SNAPSHOT`/`SERIALIZABLE`。另外，`readPt` 是 scanner 的 `final` 字段（`RegionScannerImpl` 与 `StoreScanner` 都是 final），一次 Scanner 生命周期内不会变；`Scan.setMvccReadPoint` 是包内 API（`Scan` 里字段 `mvccReadPoint`，`getMvccReadPoint()` package-private），普通用户通常通过 `setIsolationLevel` 控制。

### 3.3 过滤分层：HFile、MemStore Segment 都要按 readPt 跳过新版本

读路径的四个层级都把同一个 `readPt` 传下去：

- `HRegion.getScanner` 用 `RegionScannerImpl` 的 `readPt` 调 `store.getScanner(scan, columns, readPt)`；
- `StoreScanner` 持有 `final long readPt`，构造时传给 HStore 的 MemStore scanners 与 StoreFile scannners，并在 `next`/`seek` 时用它做判断；
- `StoreFileScanner` 对 HFile 的按序 `hfs.next()`：只要 `cur.getSequenceId() > readPt`，就继续往后跳（若开启 `stopSkippingKVsIfNextRow` 且在逆序扫描跨行，则提前停止跳，避免越过行边界）；
- `DefaultMemStore.getScanners(readPt)` 同时取 active 与 snapshot 的 segment scanners；`SegmentScanner.updateCurrent` 遍历 Segment 时只接受 `next.getSequenceId() <= readPoint` 的 Cell，跳过更大的版本。

```java
  protected final long readPt;
  private boolean topChanged = false;

  // These are used to verify the state of the scanner during testing.
  private static AtomicBoolean hasUpdatedReaders;
  private static AtomicBoolean hasSwitchedToStreamRead;

  /** An internal constructor. */
  private StoreScanner(HStore store, Scan scan, ScanInfo scanInfo, int numColumns, long readPt,
    boolean cacheBlocks, ScanType scanType) {
    this.readPt = readPt;
```

```java
  protected boolean skipKVsNewerThanReadpoint() throws IOException {
    // We want to ignore all key-values that are newer than our current
    // readPoint
    Cell startKV = cur;
    while (enforceMVCC && cur != null && (cur.getSequenceId() > readPt)) {
      boolean hasNext = hfs.next();
      setCurrentCell(hfs.getCell());
      if (
        hasNext && this.stopSkippingKVsIfNextRow && getComparator().compareRows(cur, startKV) > 0
      ) {
        return false;
      }
    }

    if (cur == null) {
      return false;
    }

    return true;
  }
```

```java
  protected void updateCurrent() {
    Cell next = null;
    long totalBytesRead = 0;

    try {
      while (iter.hasNext()) {
        next = iter.next();
        if (isScanMetricsEnabled) {
          // Batch collect bytes to reduce method call overhead
          totalBytesRead += Segment.getCellLength(next);
        }
        if (next.getSequenceId() <= this.readPoint) {
          current = next;
          return;// skip irrelevant versions
        }
        // for backwardSeek() stay in the boundaries of a single row
        if (stopSkippingKVsIfNextRow && segment.compareRows(next, stopSkippingKVsRow) > 0) {
          current = null;
          return;
        }
      } // end of while

      current = null; // nothing found
    } finally {
      // Add accumulated bytes before returning
      if (totalBytesRead > 0) {
        ThreadLocalServerSideScanMetrics.addBytesReadFromMemstore(totalBytesRead);
      }
      if (next != null) {
        // in all cases, remember the last KV we iterated to, needed for reseek()
        last = next;
      }
    }
  }
```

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

注意 `StoreFileScanner.skipKVsNewerThanReadpoint` 的 `enforceMVCC`：常规用户读打开 MVCC 过滤（`useMVCC=true`），跳过 seqId > readPt 的 Cell；而在某些特殊扫描（例如需要查看所有版本的内部扫描/Compaction 自身使用不同的 readPoint 语义）里会按调用方传入的策略处理。Compaction 读的不是"当前 readPoint"，而是下一步要讲的 `smallestReadPoint`。

### 3.4 `getSmallestReadPoint`：开放扫描器的"保护水位"

`HRegion.getSmallestReadPoint()` 不是 `mvcc.getReadPoint()`，而是 `min(mvcc.readPoint, 所有 scannerReadPoints.values())`。为什么要用 `ReadPointCalculationLock`？因为 `scannerReadPoints` 是一个 `ConcurrentHashMap`：新 scanner 要往 map 里注册 `readPt`（RECORDING 锁），计算最小值时要独占（CALCULATION 锁），否则计算变小时可能漏掉刚注册的 scanner。`ReadPointCalculationLock` 默认用单个 `ReentrantLock`，配置 `hbase.region.readpoints.read.write.lock.enable=true` 时改用读写锁提高并发：

```java
  /**
   * @return The smallest mvcc readPoint across all the scanners in this region. Writes older than
   *         this readPoint, are included in every read operation.
   */
  public long getSmallestReadPoint() {
    // We need to ensure that while we are calculating the smallestReadPoint
    // no new RegionScanners can grab a readPoint that we are unaware of.
    smallestReadPointCalcLock.lock(ReadPointCalculationLock.LockType.CALCULATION_LOCK);
    try {
      long minimumReadPoint = mvcc.getReadPoint();
      for (Long readPoint : this.scannerReadPoints.values()) {
        minimumReadPoint = Math.min(minimumReadPoint, readPoint);
      }
      return minimumReadPoint;
    } finally {
      smallestReadPointCalcLock.unlock(ReadPointCalculationLock.LockType.CALCULATION_LOCK);
    }
  }
```

这个值有两个直接用途：

1. **Delta/Increment 的 MemStore upsert 清理旧版本**：`HRegion.applyToMemStore` 当 `delta && maxVersions == 1` 时调 `store.upsert(cells, getSmallestReadPoint(), ...)`，传给 `HStore.upsert` → `memstore.upsert(cells, readpoint, ...)`，最终进 `MutableSegment.upsert`：
   - 先 `internalAdd` 新 Cell；
   - 在同一 row/family/qualifier 的 `tailSet`（按 timestamp 倒序）中遍历，只清理 `cur.getTypeByte() == Put` 且 `cur.getSequenceId() <= readpoint` 的旧 Put；
   - 保留至少一个 `versionsVisible >= 1`（对最老 scanner 仍可见的版本），之后多出来的、低于读点的 Put 才能 `it.remove()` 并扣减 MemStore 大小。
   所以即使 `maxVersions=1` 的 delta 操作，也不会把长扫描器仍可能读到的版本删掉：

```java
  public void upsert(Cell cell, long readpoint, MemStoreSizing memStoreSizing,
    boolean sizeAddedPreOperation) {
    internalAdd(cell, false, memStoreSizing, sizeAddedPreOperation);

    // Get the Cells for the row/family/qualifier regardless of timestamp.
    // For this case we want to clean up any other puts
    Cell firstCell = PrivateCellUtil.createFirstOnRowColTS(cell, HConstants.LATEST_TIMESTAMP);
    SortedSet<Cell> ss = this.tailSet(firstCell);
    Iterator<Cell> it = ss.iterator();
    // versions visible to oldest scanner
    int versionsVisible = 0;
    while (it.hasNext()) {
      Cell cur = it.next();

      if (cell == cur) {
        // ignore the one just put in
        continue;
      }
      // check that this is the row and column we are interested in, otherwise bail
      if (CellUtil.matchingRows(cell, cur) && CellUtil.matchingQualifier(cell, cur)) {
        // only remove Puts that concurrent scanners cannot possibly see
        if (cur.getTypeByte() == KeyValue.Type.Put.getCode() && cur.getSequenceId() <= readpoint) {
          if (versionsVisible >= 1) {
            // if we get here we have seen at least one version visible to the oldest scanner,
            // which means we can prove that no scanner will see this version

            // false means there was a change, so give us the size.
            // TODO when the removed cell ie.'cur' having its data in MSLAB, we can not release that
            // area. Only the Cell object as such going way. We need to consider cellLen to be
            // decreased there as 0 only. Just keeping it as existing code now. We need to know the
            // removed cell is from MSLAB or not. Will do once HBASE-16438 is in
            int cellLen = getCellLength(cur);
            long heapSize = heapSizeChange(cur, true);
            long offHeapSize = offHeapSizeChange(cur, true);
            incMemStoreSize(-cellLen, -heapSize, -offHeapSize, -1);
            if (memStoreSizing != null) {
              memStoreSizing.decMemStoreSize(cellLen, heapSize, offHeapSize, 1);
            }
            it.remove();
          } else {
            versionsVisible++;
          }
        }
      } else {
        // past the row or column, done
        break;
      }
    }
  }
```

2. **Compaction 的版本保留与 `cleanSeqId`**：`Compactor.getSmallestReadPoint()` 直接返回 `store.getSmallestReadPoint()`（即 Region 的 smallest）；`compact(...)` 用它创建 `StoreFileScanner`/`StoreScanner`。若 `fd.minSeqIdToKeep > 0` 且列族不是 `isNewVersionBehavior()`，还会 `smallestReadPoint = min(fd.minSeqIdToKeep, smallestReadPoint)` 并设置 `cleanSeqId=true`；写 HFile 时 `cleanSeqId && cell.getSequenceId() <= smallestReadPoint` 的 Cell 可把 seqId 清零/重写，而不影响任何 scanner 的可见性：

```java
  protected final List<Path> compact(final CompactionRequestImpl request,
    InternalScannerFactory scannerFactory, CellSinkFactory<T> sinkFactory,
    ThroughputController throughputController, User user) throws IOException {
    FileDetails fd = getFileDetails(request.getFiles(), request.isAllFiles(), request.isMajor());

    // Find the smallest read point across all the Scanners.
    long smallestReadPoint = getSmallestReadPoint();

    boolean dropCache;
    if (request.isMajor() || request.isAllFiles()) {
      dropCache = this.dropCacheMajor;
    } else {
      dropCache = this.dropCacheMinor;
    }

    InternalScanner scanner = null;
    boolean finished = false;
    List<StoreFileScanner> scanners =
      createFileScanners(request.getFiles(), smallestReadPoint, dropCache);
    T writer = null;
    CompactionProgress progress = new CompactionProgress(fd.maxKeyCount);
    progressSet.add(progress);
    try {
      /* Include deletes, unless we are doing a major compaction */
      ScanType scanType = scannerFactory.getScanType(request);
      ScanInfo scanInfo = preCompactScannerOpen(request, scanType, user);
      scanner = postCompactScannerOpen(request, scanType,
        scannerFactory.createScanner(scanInfo, scanners, scanType, fd, smallestReadPoint), user);
      boolean cleanSeqId = false;
      if (fd.minSeqIdToKeep > 0 && !store.getColumnFamilyDescriptor().isNewVersionBehavior()) {
        // For mvcc-sensitive family, we never set mvcc to 0.
        smallestReadPoint = Math.min(fd.minSeqIdToKeep, smallestReadPoint);
        cleanSeqId = true;
      }
      writer = sinkFactory.createWriter(scanner, fd, dropCache, request.isMajor(),
        request.getWriterCreationTracker());
      finished = performCompaction(fd, scanner, writer, smallestReadPoint, cleanSeqId,
        throughputController, request, progress);
      if (!finished) {
        throw new InterruptedIOException("Aborting compaction of store " + store + " in region "
          + store.getRegionInfo().getRegionNameAsString() + " because it was interrupted.");
      }
```

**结论**：`mvcc.getReadPoint()` 决定"新读能看到什么"，`getSmallestReadPoint()` 决定"老扫描器还可能需要什么、哪些版本不能删"。两个值不同，是 HBase 并发读写的关键区分。

### 3.5 flush 同步点：marker 也走 MVCC，但 `complete` 不等待

flush 与 MVCC 的关系有两层：

1. **分配 `flushOpSeqId`**：`HRegion.getNextSequenceId(wal)` 通过 `mvcc.begin()` + `mvcc.completeAndWait(we)` 拿一个没有实际编辑的写编号，作为 `flushOpSeqId`/marker 的序号；它不是 Cell 数据，但参与 MVCC 队列连续性；
2. **WAL flush marker 的写事务**：`WALUtil.writeFlushMarker`/`writeCompactionMarker` 调用 `doFullMarkerAppendTransaction`：构造 `WALKeyImpl(..., mvcc, ...)` → `wal.appendMarker`（此时分配 WriteEntry 并写 WAL）→ 可选 `wal.sync(trx)` → `mvcc.complete(walKey.getWriteEntry())`；失败路径 catch 里也要 `complete`。注意这里的注释：marker 只做内部状态记录，不是给客户端读的数据，因此用 `complete` 而非 `completeAndWait`：

```java
  private static WALKeyImpl doFullMarkerAppendTransaction(WAL wal,
    NavigableMap<byte[], Integer> replicationScope, RegionInfo hri, final WALEdit edit,
    MultiVersionConcurrencyControl mvcc, Map<String, byte[]> extendedAttributes, boolean sync)
    throws IOException {
    // TODO: Pass in current time to use?
    WALKeyImpl walKey = new WALKeyImpl(hri.getEncodedNameAsBytes(), hri.getTable(),
      EnvironmentEdgeManager.currentTime(), mvcc, replicationScope, extendedAttributes);
    long trx = MultiVersionConcurrencyControl.NONE;
    try {
      trx = wal.appendMarker(hri, walKey, edit);
      if (sync) {
        wal.sync(trx);
      }
      // Call complete only here because these are markers only. They are not for clients to read.
      mvcc.complete(walKey.getWriteEntry());
    } catch (IOException ioe) {
      if (walKey.getWriteEntry() != null) {
        mvcc.complete(walKey.getWriteEntry());
      }
```

```java
  /**
   * Method to safely get the next sequence number.
   * @return Next sequence number unassociated with any actual edit.
   */
  protected long getNextSequenceId(final WAL wal) throws IOException {
    WriteEntry we = mvcc.begin();
    mvcc.completeAndWait(we);
    return we.getWriteNumber();
  }
```

flush 的可见性不靠 `mvcc.advanceTo`：写数据进入 MemStore 时已经通过 `completeAndWait` 让 `readPoint` 覆盖它了；flush 只是把 MemStore snapshot 写成 HFile 并把 `maxFlushedSeqId` 记下（H2/H5 讲过 `FlushDescriptor` START/COMMIT/ABORT marker、`wal.startCacheFlush`、`wal.completeCacheFlush`）。`mvcc.advanceTo(flush.getFlushSequenceNumber())` 出现在 **replay flush/recovery** 路径（`HRegion.java` 约 5943 行：HFile 已恢复后把 readPoint 推到 flush sequence，使新文件可见）；Region 打开和 recovered edits 重放时也是 `mvcc.advanceTo(maxSeqId)`。

flush 期间正在扫的长 Scan 会发生什么？`StoreScanner` 监听 flush/compaction 变化：新 HFile/MemStore scanner 通过 `notifyChangedReadersObservers` 加入 `flushedstoreFileScanners`/`memStoreScannersAfterFlush`，`reopenAfterFlush()` 用 **同一个 `readPt`** 重新 seek 并重建堆，移除旧 MemStore scanner 放入延迟关闭列表。所以 flush 只是改变了数据所在的物理层（MemStore→HFile），不会把正在运行的 Scan 的可见性"变新"或"变旧"：

```java
  protected final boolean reopenAfterFlush() throws IOException {
    // here we can make sure that we have a Store instance so no null check on store.
    Cell lastTop = heap.peek();
    // When we have the scan object, should we not pass it to getScanners() to get a limited set of
    // scanners? We did so in the constructor and we could have done it now by storing the scan
    // object from the constructor
    List<KeyValueScanner> scanners;
    flushLock.lock();
    try {
      List<KeyValueScanner> allScanners =
        new ArrayList<>(flushedstoreFileScanners.size() + memStoreScannersAfterFlush.size());
      allScanners.addAll(flushedstoreFileScanners);
      allScanners.addAll(memStoreScannersAfterFlush);
      scanners = selectScannersFrom(store, allScanners);
      // Clear the current set of flushed store files scanners so that they don't get added again
      flushedstoreFileScanners.clear();
      memStoreScannersAfterFlush.clear();
    } finally {
      flushLock.unlock();
    }

    // Seek the new scanners to the last key
    seekScanners(scanners, lastTop, false, parallelSeekEnabled);
    // remove the older memstore scanner
    for (int i = currentScanners.size() - 1; i >= 0; i--) {
      if (!currentScanners.get(i).isFileScanner()) {
        scannersForDelayedClose.add(currentScanners.remove(i));
      } else {
        // we add the memstore scanner to the end of currentScanners
        break;
      }
    }
    // add the newly created scanners on the flushed files and the current active memstore scanner
    addCurrentScanners(scanners);
    // Combine all seeked scanners with a heap
    resetKVHeap(this.currentScanners, store.getComparator());
    resetQueryMatcher(lastTop);
    if (heap.peek() == null || store.getComparator().compareRows(lastTop, this.heap.peek()) != 0) {
      LOG.info("Storescanner.peek() is changed where before = " + lastTop.toString()
        + ",and after = " + heap.peek());
      topChanged = true;
    } else {
      topChanged = false;
    }
    return topChanged;
  }
```

还有一个细节：`HRegion.shouldFlush`/`shouldFlushStore` 用 `mvcc.getReadPoint()` 与 `maxFlushedSeqId`/`earliestUnflushedSeqId` 的距离来判断"自上次 flush 后积累了多少 seq 区间"，这依赖 MVCC 的 `writeNumber` 连续且与 WAL 写入序列大致同向增长；如果 MVCC 被队头写卡住，`readPoint` 不前进，基于读点的 flush 判断也会滞后（实际 flush 还受 `memstore.flush.size`、时间、WAL 等方法触发）。

---

## 四、关键流程走读

### 4.1 一次 Put 从 begin 到 Get 可见

1. `doMiniBatchMutate` 获取 row lock（同行写串行）与 `updatesLock.readLock()`；
2. `doWALAppend` → `AbstractFSWAL.stampSequenceIdAndPublishToRingBuffer`：`key.getMvcc().begin(runnable)` 分配 writeNumber，`FSWALEntry.stampRegionSequenceId(we)` 把 Cell/Key 的 seqId 设为该 writeNumber；
3. WAL sync（按 Durability）；然后在 `writeMiniBatchOperationsToMemStore` 把 Cell 插入 active MemStore（H2）；
4. `completeMiniBatchOperations` → `region.mvcc.completeAndWait(writeEntry)`：若前面没有未完成写，`complete` 直接把 `readPoint` 推到该 writeNumber；否则等待队列前方完成；
5. 之后的新 `Get`/新 `Scan` 创建 `RegionScannerImpl`，取 `mvcc.getReadPoint()` ≥ 该 writeNumber，StoreFileScanner/SegmentScanner 不会跳过这个 seqId 的 Cell，于是可见；
6. 若 `complete` 前就有读进来：它的 `readPt` < writeNumber（因为该写还在队列里未完成，readPoint 没越过它），所有层过滤掉这个 Cell → 读到旧值，且读完全不等待写。

### 4.2 并发写与读的几种组合

| 场景 | 发生什么 | 结果 |
|---|---|---|
| 写 W1 在途，读 Get | 读拿 `readPt = 当前 readPoint`（W1 writeNumber 还未完成）；W1 的 Cell seqId > readPt（若已写 MemStore） | Get 返回 W1 之前的旧值；不阻塞 |
| W1 完成后再 Get | 若 W1 是队头且前面都已 complete，`readPoint` 推进到 W1；新 Get 的 readPt ≥ W1 | 读到 W1 的值 |
| W1 在途，W2 完成 | W2 在队尾，`complete(W2)` 标记完成但因 W1 未完成不推进 `readPoint`；W2 自己的 `completeAndWait` 会等待 | 新读仍看不到 W2（队头阻塞）；需 W1 完成/释放队列 |
| W1 写 WAL 失败 | `finally` 中 `mvcc.complete(writeEntry)`（不等待）清理队列；MemStore 未写 | readPoint 可以越过 W1（它没有数据），后续写不被永久卡死；但失败本身要看异常处理（写报错/DroppedSnapshot） |
| W1、W2 同行并发 | row lock 使两个写串行（一个拿到锁，另一个等待）；MVCC 再管理可见性 | 同一行不会出现"两写交错利用 writeNumber"的乱序；但不同行可并行拿到不同 writeNumber |
| W1 完成，开放中的 Scan S | S 在 W1 前创建，`readPt_S` 固定在旧值 | S 仍看不到 W1（快照式）；S 关闭后移出 scannerReadPoints |
| S 长时间不关闭，同时 Delta 写/Compaction | `getSmallestReadPoint()` 被 S 的旧 readPt 拉住；upsert 只删 ≤ smallestReadPoint 的 Put，Compactor 同样保留版本 | 扫描器结果稳定；代价是 MemStore/HFile 旧版本/墓碑不能及时清理 |
| Scan 读过程中发生 flush | StoreScanner.reopenAfterFlush 重建 MemStore/HFile scanners，但 readPt 不变 | 已读位置继续；可见性仍为 Scan 创建时水位 |
| `IsolationLevel.READ_UNCOMMITTED` | `HRegion.getReadPoint` 返回 `Long.MAX_VALUE`；扫描器 readPt 极大 | 可越过过滤看到在途写的 Cell；可能读到回滚/未完成状态，是脏读 |

### 4.3 flush 与 MVCC 的同步点

- **snapshot 前的协调**：`internalPrepareFlushCache` 在 `updatesLock.writeLock()` 下完成 WAL `startCacheFlush`、`getNextSequenceId(wal)` 得 `flushOpSeqId`、写 `START_FLUSH` marker、`storeFlushCtxs.forEach(prepare)` 让每个 HStore 在 MemStore 上拍快照；写 marker 的 MVCC writeEntry 在 `WALUtil` 内 append/sync 后 `complete`；快照切换到 snapshot segment（H2 的 active/snapshot）。
- **写数据与可见性**：MemStore 写入时 Cell 的 seqId 已由 `stampRegionSequenceId` 赋值；正常路径的可见性在 `completeAndWait` 已建立；flush 的 `START_FLUSH`/`COMMIT_FLUSH` 是恢复/幂等用的 WAL marker，不改变"读哪些 seqId"的规则（只改变数据放在 HFile 还是 MemStore）。
- **COMMIT**：`internalFlushCacheAndCommit` 把 HStore flush 输出写入文件，写 `COMMIT_FLUSH`（sync=true）→ `wal.completeCacheFlush` → 更新 `maxFlushedSeqId = flushedSeqId`；在恢复/replay flush 分支（`HRegion.java` ~5940）才 `mvcc.advanceTo(flush.getFlushSequenceNumber())` 把回放后的读点推过该 flush，使恢复出的 HFile 对读可见。
- **StoreScanner 重开**：`reopenAfterFlush` 用 `readPt`（final）构造的新 scanners 和旧的 `readPt` 重新 seek；要么新 HFile scanner 看到的 Cell seqId 仍 <= readPt，要么被过滤，结果与 flush 前等价。
- **Compaction**：H4 的 `Compactor` 不按当前 `readPoint` 清理版本，而按 `smallestReadPoint`；它可在不破坏开放 scanner 的前提下把旧版本/删除标记丢弃，并把低于 `smallestReadPoint` 的 seqId 清洗为 0（`cleanSeqId`）以省空间。

### 4.4 版本链与 MemStore/HFile 的读合并

- **MemStore 内**：active/snapshot 的 `Segment` 按 (row, family, qualifier, timestamp, seqId) 排序；`SegmentScanner` 遇到 seqId > readPt 的 Cell 直接跳过（`current` 不置为它），同一 row/qualifier 的多个版本是否全部返回取决于 Scan 的 `versions`/`maxVersions` 与 matcher；默认 `Get` 取最新版本（`versions=1`），时间戳/TTL/Delete 由 `QueryMatcher` 处理（H3）。
- **HFile 内**：`StoreFileScanner` 的 HFileScanner 顺序读同上跳过 seqId > readPt；如果 BlockCache 命中的是包含新版本的数据块，也只在 scanner 输出层被过滤（BlockCache 不按 readPt 存多份）。
- **合并堆**：`StoreScanner` 把 MemStore scanner + 多个 HFile scanner 放入 `KeyValueHeap`，按 key 排序合并；相同 key 的不同版本按 seqId/timestamp 比较，MVCC 过滤已在各底层 scanner 完成。新写入在 MemStore 中，旧版本在 HFile/Snapshot 中，读看到的是"<= readPt 的最新一组版本"。
- **物理清理**：MemStore upsert 只清理 ≤ smallestReadPoint 的 Put（保留至少一个可见版本）；Compaction 依据 smallestReadPoint 决定丢弃旧版本、删除 tombstone（若没有更老版本需要）等，这一步的可见性安全由 `getSmallestReadPoint` 的锁协议保证。

### 4.5 故障/边缘场景

| 场景 | 机制 | 表现/处理 |
|---|---|---|
| 写 WAL 后、MemStore 前崩溃 | Cell 未进 MemStore，readPoint 未推进；RS 重启后 WAL replay 用 H5 的 recovered edits/seqId 重放 | 重启后该写可能可见；客户端若未收到 ACK 可能有重复写风险，按 H2/H5 分析 |
| 在途写长期不 complete | `writeQueue` 队头阻塞；`completeAndWait` 等待；日志 `STUCK for`；readPoint 不前进 | 查 WAL sync 慢/卡、慢客户端写、异常路径是否漏 complete；读会一直看旧值 |
| 长 Scan 不关闭 | scannerReadPoints 保留旧 readPt；`getSmallestReadPoint` 低；upsert/Compaction 保留旧版本 | 关闭 Scanner/超时/限制 scan 生命周期；监控 RPC scanner 租约与旧版本空间 |
| 写失败但未 complete | 队列永远等待/后续写等待；`STUCK` | 代码路径必须在 finally 中 complete；HRegion 已这样做（见 3687/4697） |
| READ_UNCOMMITTED | 绕过 MVCC 过滤 | 可能读到未完成/回滚写；生产默认 READ_COMMITTED |
| 重放/恢复后 advanceTo | `advanceTo` 要求 `readPoint == writePoint`、不能倒退 | 恢复流程在无在途写时调用；异常抛 `Already used this mvcc` 说明调用时还有未完成写 |
| flush 与长 Scan | StoreScanner 重开、readPt 固定；open scanners 保护旧版本 | flush 可继续；长 Scan 仍读旧水位；注意 Compaction/空间压力 |
| 扫描关闭异常 | `RegionScannerImpl.closeInternal`/异常处理 remove scannerReadPoints | 否则 readPoint 泄漏导致 smallestReadPoint 不增长、旧版本堆积 |

---

## 五、设计取舍

- **Region 级 MVCC vs 全局事务**：每个 Region 独立编号，读写在 Region 间无协调，延迟/吞吐好、无需全局事务管理器；代价是 **没有跨行/跨 Region 的原子快照**：Batch Mutations 跨 Region 不是原子事务，Scan 跨多个 Region 也是在各自 Region 固定读点、非同一时刻快照；HBase 行级原子性靠 row lock + WAL/MVCC，单行 Put/Delete 是原子的，跨行多 Put 不保证"所有行一起可见"（除非单行/同 Region 且在同一 MVCC write 内；跨行的 CheckAndMutate 等按行锁语义另行处理）。与 RDBMS 的 SI/可串行化相比，HBase 的"读不阻塞写、写不阻塞读"是乐观的版本过滤，不是事务隔离级别。
- **固定 `readPt` 的 Scan 快照**：扫描时 readPt 固定，保证长 Scan 遍历多个 HFile/MemStore flush 前后看到一致水位，避免"翻到一半出现新版本/旧版本切换"；代价是长 Scan 钉住旧版本，拖慢 Compaction/upsert 清理，增加空间/读放大，且看不到后续新写。`Get` 每次新建 scanner 取最新 readPoint，满足"写后读"；所以同一个客户端"先 Get 后 Scan"或"Scan 打开后再写"看到的结果可能不同，应用要接受 Region 级最终/非事务视图。
- **`complete` vs `completeAndWait` 的取舍**：`complete` 只标记完成/推进能推进的前缀，不等待；`completeAndWait` 保证自己的写对后续读可见，但可能被前面未完成写阻塞（队头延迟放大）。成功路径用 `completeAndWait` 建可见性，marker/失败路径用 `complete` 避免不必要等待，但任何路径都必须 complete 清理队列。队列无硬容量限制，异常漏调完/慢 WAL sync 会表现为队头阻塞和 `STUCK`，因此 WAL sync 超时、慢盘、Region 长 GC 是 MVCC 卡顿的主要来源。
- **`ReadPointCalculationLock` 的单锁默认**：默认 `hbase.region.readpoints.read.write.lock.enable=false` 时 RECORDING/CALCULATION 共用一把 `ReentrantLock`，实现简单；开启后改用读写锁提高 scanner 注册并发，但大量 delta/upsert/Compaction 计算 smallestReadPoint 时读写锁竞争仍在。`scannerReadPoints` 用 ConcurrentHashMap，使读路径注册不阻塞其他读，但 `getSmallestReadPoint` 计算时需阻止新 scanner 插入，否则可能漏算新读点（锁协议必须遵守）。
- **MemStore 多 Segment + HFile 的版本合并**：active/snapshot 的 SegmentScanner 各自按 readPt 过滤，StoreScanner 堆合并，读路径不修改 HFile/版本链；flush 只是移动数据层，StoreScanner 重开保证同一个 readPt 的结果一致。Compaction 才做物理版本清理，依赖 smallestReadPoint；因此"Flush 降内存、Compaction 清版本"与 MVCC 保护解耦，代价是版本清理延迟、读放大与空间放大（H4/H8）。
- **READ_UNCOMMITTED 的定位**：它是"看到未完成写"的调试/特殊用途开关，不是标准隔离级别；不阻止脏读/不回滚，生产默认不用。真正保证"读已提交"的是默认 readPoint 只推进到连续 complete 的写；即使写 WAL 已落盘但尚未 complete，其 Cell 仍不会被默认读看到。

---

## 六、生产视角

### 6.1 默认值/开关速查（HBase 2.6.7）

```properties
# MVCC/读点相关（代码默认 + hbase-default.xml 节选）
# 默认 Query.getIsolationLevel() = READ_COMMITTED
# ReadPointCalculationLock 代码默认（不在 hbase-default.xml 中）
hbase.region.readpoints.read.write.lock.enable=false
# 以下为 hbase-default.xml 默认值
hbase.client.scanner.timeout.period=60000
hbase.client.scanner.caching=2147483647
hbase.client.scanner.max.result.size=2097152
hbase.hregion.max.filesize=10737418240
hbase.hregion.memstore.flush.size=134217728
```

| 项 | 默认值 | 说明 |
|---|---|---|
| IsolationLevel | `READ_COMMITTED` | `Query/Scan/Get` 未设置时；Get 每次取当前 `mvcc.getReadPoint()`；Scan 固定创建时 readPt |
| `hbase.region.readpoints.read.write.lock.enable` | `false` | false：RECORDING/CALCULATION 用同一 ReentrantLock；true：用读写锁（注册共享、计算独占） |
| `mvcc.begin`/`complete` | 代码协议 | 写开始分配 writeNumber；success `completeAndWait`；marker/异常 `complete`；`advanceTo` 仅无在途写 |
| `readPoint` 推进 | 连续前缀 | 队列头未完成会阻塞后面写的可见性（`STUCK for` 日志） |
| MemStore `upsert` | maxVersions==1 的 delta | 只删 `Put` 且 `seqId <= smallestReadPoint` 的多余版本，至少留一版 |
| Compactor 版本清理 | 按 `smallestReadPoint` | `minSeqIdToKeep`/`cleanSeqId` 仅在非 `isNewVersionBehavior` 的列族启用；TTL/Delete 仍受 Compaction 规则约束 |
| `hbase.client.scanner.max.result.size` | 2097152（2MB） | 客户端 scanner 单次 next 的返回上限；大 Scan 要分批拉取，避免一次占太多内存 |
| `hbase.client.scanner.timeout.period` | 60000ms | 客户端 scanner 租约超时；Scan 不关闭会保留服务端 scanner/旧 readPt |
| `hbase.client.scanner.caching` | 2147483647（默认不限） | 客户端每次 next 预取行数；默认极大，生产通常显式调小以控制单次 RPC 内存/延迟 |
| 隔离级别扩展 | 无 | HBase 2.6 只有 READ_COMMITTED / READ_UNCOMMITTED；无快照隔离/串行化 |

### 6.2 排障与观察点

- **日志**：`STUCK for ... millis`（`waitForRead`：在途写阻塞 readPoint）、`Already used this mvcc; ... too late to tryAdvanceTo`（有在途写时调用 advanceTo）、`DroppedSnapshotException`/`WALSyncTimeoutIOException`（写/同步失败影响 complete）、`StoreScanner` reopen/`no longer in filesystem`、`RegionScanner` leak。
- **指标**：Region 读写延迟、`mvcc.readPoint` 与 `writePoint` 差值（在途写积压）、WAL sync 延迟、MemStore 大小/oldest edit age、open scanners/lease、scan 超时、block cache、compaction queue、`smallestReadPoint` 与文件 version 数、HFile old versions。
- **命令**：`hbase shell` 的 `scan`/`get`（观察时间戳/版本）；`status` 看 RS/Region；`hbck` 检查一致性；看 RegionServer 日志的 `STUCK`/`advanceTo`/`flush`；JStack 看 WAL sync/Region lock/row lock 等待；HDFS 看 WAL/oldWALs 空间。
- **常见问题**：

| 现象 | 常见原因 | 处理 |
|---|---|---|
| 读一直看不到刚写入的值 | 新写还没 complete（队头未完成/`STUCK`）；或 Scan 是旧 readPt 打开的长扫描 | 看日志 `STUCK`/WAL sync；Get 是否新建 scanner；确认 Scan 生命周期与是否需要新 Scan |
| 写变慢/卡住，ReadPoint 不前进 | 队头写未完成：WAL sync 慢/超时、慢 Region、异常漏 complete、客户端写大批次 | 查 WAL sync/磁盘/GC/Region 异常日志；确认异常路径 complete；缩小 batch |
| 存储/空间膨胀，旧版本不清理 | 长 Scan 未关闭/scan 租约未超时，scannerReadPoints 保留低 readPt；Delta upsert/Compaction 无法清版本 | 控制 Scan 生命周期/结果大小；查开放 scanner；`hbase.client.scanner.timeout.period`；必要时重启异常 Region/修客户端 |
| 默认读出现"脏"或未提交值 | 查询设置了 `READ_UNCOMMITTED` | 改为 READ_COMMITTED；排查客户端是否误设隔离级别 |
| Region 恢复/批量加载后 advanceTo 异常 | 恢复时仍存在在途写（bug/异常路径）；或 semantics 调用位置不对 | 确认无在途写再 advanceTo；看 `Already used this mvcc` 堆栈；检查 Region recovery/ bulkload 流程 |
| flush/Compaction 后 Scan 看到意外版本/缺失 | StoreScanner 重开逻辑/版本清理与 readPt 保护；或压缩丢弃版本触发条件（TTL/Delete/maxVersions） | 检查扫描器 readPt、smallestReadPoint、Compactor `minSeqIdToKeep`/`isNewVersionBehavior`、TTL/Delete 规则；确认 Scan 是否跨 flush |

---

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| HBase 怎么做到读不阻塞写？ | 读用固定 `readPt` 过滤 `seqId > readPt` 的 Cell；不持有写锁/行锁；写用 row lock + `updatesLock.readLock` 快速更新 | `RegionScannerImpl.readPt`；`StoreFileScanner.skipKVsNewerThanReadpoint`；`SegmentScanner.updateCurrent`；`ReadPointCalculationLock` |
| 写怎么变得可见？ | `mvcc.begin()` 分配 writeNumber 并盖章到 Cell；WAL/内存写后 `complete`（成功 `completeAndWait`）按写队列连续前缀推进 `readPoint` | `MultiVersionConcurrencyControl.begin/complete/completeAndWait`；`AbstractFSWAL.stampSequenceIdAndPublishToRingBuffer`（H2）；`HRegion.completeMiniBatchOperations` |
| `readPoint` 和 `writePoint` 区别？ | writePoint 是最大已分配写编号；readPoint 是连续完成写的最高编号；队列头未完成会卡住 readPoint | `MultiVersionConcurrencyControl.complete` 的 writeQueue 前缀扫描；`waitForRead` |
| 为什么 `completeAndWait` 会等？ | 要保证自己的 writeNumber 在连续完成前缀内，readPoint ≥ 自己；前面写未完成则 `waitForRead` | `completeAndWait`/`waitForRead`；`STUCK for` 日志 |
| Scan 为什么看不到刚写的数据？ | Scan 的 readPt 在 Scanner 创建时固定；新写 seqId 更大被过滤；flush 后 reopenAfterFlush 仍用同 readPt | `RegionScannerImpl`/`StoreScanner` 的 `final readPt`；`reopenAfterFlush` |
| Get 为什么能看到刚写的数据？ | 每次 Get 新建 RegionScanner，取当前 `mvcc.getReadPoint()`；写已 completeAndWait 后 readPoint 覆盖它 | `HRegion.getReadPoint`；`RegionScannerImpl` 构造；H3 Get=Scan |
| 长 Scan 为什么会拖慢清理？ | 开放 Scanner 的 readPt 固定，`getSmallestReadPoint()=min(readPoint, open scanner readPts)`；upsert/Compactor 只删 ≤ smallestReadPoint 的旧版本 | `HRegion.getSmallestReadPoint`；`MutableSegment.upsert`；`Compactor` |
| HBase MVCC 是事务隔离/快照吗？ | 不是。Region 级轻量 MVCC；读固定 readPt 是扫描一致性而非跨 Region 快照；无全局事务，行级写原子；隔离级别仅 READ_COMMITTED/READ_UNCOMMITTED | `IsolationLevel`；`Query.getIsolationLevel`；`MultiVersionConcurrencyControl` 按 Region 实例化 |
| `READ_UNCOMMITTED` 做什么？ | `HRegion.getReadPoint` 返回 `Long.MAX_VALUE`，读跳过 MVCC 过滤看到在途写（脏读）；不提供锁/回滚 | `HRegion.getReadPoint`；`IsolationLevel` |
| flush 怎么和 MVCC 配合？ | flush marker/`getNextSequenceId` 走 MVCC write entry（complete，不等待读）；StoreScanner 重开保持 readPt；replay flush 才 advanceTo | `WALUtil` marker；`HRegion.getNextSequenceId`；`StoreScanner.reopenAfterFlush`；`HRegion` replay flush |

---

## 八、写在最后

把 HBase 的读写并发压缩成一句：**写拿 `writeNumber` 盖章进 WAL/MemStore，`complete` 按队列推进 `readPoint`；读在 Scanner 创建时固定 `readPt`，所有层过滤掉序号更大的版本；`getSmallestReadPoint` 用开放 Scanner 的读点保护老版本，flush/Compaction 据此决定能清什么。** 记住三个区分：`readPoint`（连续完成水位）不是 `writePoint`（最大分配号）；`readPt`（某个 Scanner 冻结的读点）不是当前 `readPoint`；`smallestReadPoint`（保护版本）不是可见性读点。读路径无行锁、写路径 row lock 串行、队列按头推进；长 Scan 是"一致性"的代价也是"版本清理"的阻力。

下一篇 **H7 · RowKey 设计与二级索引：热点、预分区、盐/反转与 HBase 索引方案**，从 `HRegionInfo`/`RegionLocator`/`hbase:meta` 的分布与 `RowKey` 排序出发，讲热点定位、预分区/盐/哈希/反转的取舍、协处理器/索引表/全文检索的边界，以及 H6 的 MVCC 版本链与 H4 的 Region Split 如何共同决定"大 RowKey/大 Cell/大 Region"的工程边界。

> **本文校验**：HBase 2.6.7（`rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）；代码片段均来自对应源码文件（节选），默认值来自 `Query`、`IsolationLevel`、`HConstants`、`hbase-default.xml` 与 `ReadPointCalculationLock` 等；MVCC/读点/版本保护/ flush marker 行为均以 2.6.7 源码为准。
