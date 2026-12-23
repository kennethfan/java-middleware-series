# HBase 源码深挖 ⑤/8 · 高可用与恢复：ZooKeeper、Procedure V2 与 WAL 分裂

**HBase 的高可用不是"ZooKeeper 帮 HBase 存恢复数据"：ZK 用临时节点解决"谁是主、谁在线上、meta 在哪"的协调；恢复状态在 Master 本地 Region（`MasterData` / `master:store`）和 HDFS 上的 WAL/HFile。** HBase 2.6.7 的 active Master 用 `RegionProcedureStore` 把 Procedure 持久化到 `master:store` 的 `proc:d` 列，由 `ProcedureExecutor` 执行状态机；active 挂掉后，新主先打开 `MasterRegion`（把死主 WAL 重命名 `-dead`、恢复 lease、经 `recovered.wals` 回放），再从 `master:store` 加载未完成 Procedure，恢复锁与状态机后继续/回滚。RegionServer 挂掉时，`/hbase/rs` 临时节点消失触发 `RegionServerTracker → ServerManager.expireServer → AssignmentManager.submitServerCrash`，`ServerCrashProcedure`（SCP）接手：若死的是 meta 宿主先分 meta WAL 并上线 `hbase:meta`，随后把普通 Region 标记 crashed、用 `SplitWALProcedure` 把每个 WAL 派给活 RS 的 `SplitWALRemoteProcedure → SplitWALCallable → SplitLogWorker.splitLog → WALSplitter`，拆出的 `recovered.edits` 由 `HRegion` 打开时按 store maxSeqId 重放；最后 `TransitRegionStateProcedure` 重新分配 Region。默认 `hbase.split.wal.zk.coordinated=false`（ZK 版 split 已 deprecated），分 WAL 的默认协调者是 Procedure V2，而不是 ZK 的 `/hbase/splitlog`。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 5 篇（核心篇），也是核心篇收官。H1 讲了 `/hbase/master`、`/hbase/rs`、SCP 触发；H2/H4 讲了 WAL、flush、Compaction 的状态；本篇把"进程崩溃后如何靠这些状态恢复"串起来：Master 故障切换、Procedure V2 状态机、SCP 状态机、分布式 WAL 分裂、recovered edits 重放、Region 重新分配。H6 深入 MVCC/版本链，H7 RowKey/二级索引，H8 运维调优。
>
> **源码版本**：Apache HBase **2.6.7**（tag `rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）。涉及 `master/HMaster.java`、`master/ServerManager.java`、`master/SplitWALManager.java`、`master/procedure/ServerCrashProcedure.java`、`SplitWALProcedure.java`、`SplitWALRemoteProcedure.java`、`master/assignment/AssignmentManager.java`、`RegionStateStore.java`、`master/region/MasterRegion.java`、`master/region/MasterRegionFactory.java`、`procedure2/ProcedureExecutor.java`、`Procedure.java`、`procedure2/store/region/RegionProcedureStore.java`、`wal/WALSplitter.java`、`wal/WALSplitUtil.java`、`regionserver/HRegion.java`、`regionserver/SplitLogWorker.java`、`regionserver/SplitWALCallable.java`、`regionserver/HRegionServer.java` 等。
>
> **注意（与旧资料/直觉不同）**：① 2.6.7 的 Master Procedure Store 默认是 **`RegionProcedureStore`**（存在 MasterRegion 的 `master:store`，`proc:d` 列），不是老的 `WALProcedureStore`（`MasterProcWALs`）；如果发现旧目录会由 `tryMigrate` 自动搬过来；② WAL 分裂默认走 **Procedure V2**：`hbase.split.wal.zk.coordinated` 默认 `false` 且已 deprecated，ZK 版 `SplitLogManager/SplitLogWorker` 协调路径仅兼容/测试用途；③ `SplitWALProcedure` 是**每个 WAL 一个 Procedure**，worker 数 = 在线 RegionServer 数 × `hbase.regionserver.wal.max.splitters`（默认 2）；④ SCP 对 meta 宿主和非 meta 宿主走两套状态分支，非 meta 步骤会 `yield` 等 `hbase:meta` 在线；⑤ 默认 WAL split 产出 `recovered.edits/<19 位 seqId>`，不是直接写 HFile（`hbase.wal.split.to.hfile=false`）；⑥ `hbase.master.scp.retain.assignment=false` 默认不保留原 assignment，故障恢复后 Region 会被重新分配而非尽量回到原 RS。

---

## 一、先说人话：崩溃后谁恢复什么

| 故障 | 发现者/信号 | 恢复主线 | 最终生效 |
|---|---|---|---|
| **Active Master 挂** | ZK `/hbase/master` 临时节点消失；备主 watch | 备主竞选成功 → `finishActiveMasterInitialization` 创建 `MasterRegion` → 回放死主 WAL/`recovered.wals` → `RegionProcedureStore.load` 加载 procedure → `ProcedureExecutor` 重放/回滚 | 集群重新有 active Master；未完成的 Procedure 继续；DDL/分配/SCP 恢复 |
| **RegionServer 挂** | `/hbase/rs/<ServerName>` 临时节点消失（或显式停 RS 删除） | `RegionServerTracker` → `ServerManager.expireServer` → `AssignmentManager.submitServerCrash` → `ServerCrashProcedure` | 死 RS 上 Region 标记 crashed；WAL 分裂；Region 重 assign；replication 队列接管 |
| **meta 所在 RS 挂** | 同上，SCP 的 `carryingMeta=true` | SCP 先 split meta WAL → `assignRegions(FIRST_META_REGIONINFO)` → 等 meta online | `hbase:meta` 可用后，其他 Region 的恢复/分配才能推进 |
| **WAL 恢复** | SCP `createSplittingWalProcedures` 或 move/hbc | `SplitWALManager` → `SplitWALProcedure` → 活 RS 执行 `SplitWALCallable` → `SplitLogWorker.splitLog` → `WALSplitter` | 每个 Region 的 `recovered.edits` 文件写出并最终归档/删除 |
| **Region 打开** | AssignmentManager 分配后 RegionServer `openRegion` | `HRegion.initializeRegionInternals` → `replayRecoveredEditsIfAny` → `internalFlushcache` | MemStore 写回并 flush；删除已应用 recovered edits；状态回到 RS |
| **Master Procedure 状态** | MasterRegion 的 `master:store` 中 `proc:d` | `RegionProcedureStore.load` → `ProcedureTree` → `ProcedureExecutor.loadProcedures` | Procedure 的 state/subprocs/locks 恢复；失败者进入 rollback |

**三个容易混淆的"高可用真相"**：

- **ZK 不是恢复日志**：Procedure/WAL 数据在 HDFS（MasterRegion/WAL/HFile），ZK 只存小状态（master、backup、rs、running、meta 位置）和做事件通知；把 ZK 当"恢复数据库"会误判 `Meta`/RS 丢失后的行为。
- **Master 故障切换后继续执行 Procedure，但不是每个动作只执行一次**：`ProcedureExecutor` 以 At-Least-Once 语义运行状态机——持久化状态、重启加载、依赖 Procedure/RegionState 幂等与 rollback；`Procedure` 的 rollback 可能被多次调用，必须幂等。
- **WAL 分裂是"拆分归属、生成可重放文件"**：`WALSplitter` 不直接修改原 RS 的 HFile，而是把 WALEntry 按 encodedRegionName + store 过滤，写到各 Region 的 `recovered.edits/`（或直写 HFile 的非默认模式）；Region 真正恢复发生在 `openRegion` 时对 recovered edits 的重放。

---

## 二、背景：为什么恢复要设计成 Procedure V2 + WAL 分裂

RegionServer 可能在任何时刻崩溃：它内存里有 MemStore，HDFS 上有 WAL 和已 flush 的 HFile；WAL 是多个 Region 共享的（H2/H4 讲过 flush 用 START/COMMIT marker 协调）。要让 Region 恢复，必须：

1. **确认目标 Region 现在归谁**：旧 RS 消失后，Master 把它的 Region 标为 crashed，并以 `hbase:meta` 为最终分配记录；
2. **把共享 WAL 拆成"每个 Region 自己的 edits"**：因为一条 WAL 里交错着多个 Region、多个 CF 的 edit，且有的 edit 已经被 flush 进 HFile（seqId ≤ store maxSeqId），要过滤掉重复的，只保留未落盘的部分；
3. **保证跨 RS/Master 的恢复流程不会因再次失败而丢状态**：每一步都必须是可重试的状态机——因此 SCP/SplitWAL/Assign 都是 Procedure V2，Procedure 状态持久化到 MasterRegion；
4. **保证恢复的并发正确性**：Region 不能一边被打开服务、一边还在被恢复；`recovered.edits` 重放时要拿 MVCC/序列号、走 flush 阈值、处理 compaction marker/TTL/Delete；`RegionStateStore` 则负责写 `hbase:meta` 状态。

Master 本身是 active/backup 结构（H1）：active 处理全部 Procedure，backup 只等 `/hbase/master`；如果 active 故障，新 master 必须先恢复 Procedure 状态和 MasterRegion，不能"从零开始"——否则正在进行的建表/分裂/SCP 会留下半完成状态。这就是 `ProcedureExecutor + ProcedureStore` 的价值：**把每一步的进度落盘，重启可重放、失败可回滚**。

---

## 三、核心数据结构与源码

![HBase 高可用与恢复：ZK 选主、Procedure V2、SCP 与 WAL 分裂](05-高可用与WAL恢复-figs/fig1-ha-recovery.png)

### 3.1 ZK 触发：`/hbase/rs` 消失到提交 SCP

RS 的存活由 ZK 临时节点 `/hbase/rs/<ServerName>` 表达（H1 讲过启动注册路径）；RS 停止、崩溃或 ZK 会话超时后节点消失，`RegionServerTracker` 刷新在线名单，Master 的 `ServerManager.expireServer` 把 Server 从 online 移到 dead，并提交 SCP。这里 `submitServerCrash(serverName, true, force)` 的第二个参数 `true` 表示需要 split WAL（除非集群正在关闭）：

```java
        master.stop("Cluster shutdown set; onlineServer=0");
      }
      return Procedure.NO_PROC_ID;
    }
    LOG.info("Processing expiration of " + serverName + " on " + this.master.getServerName());
    long pid = master.getAssignmentManager().submitServerCrash(serverName, true, force);
    if (pid == Procedure.NO_PROC_ID) {
      // skip later processing as we failed to submit SCP
      return Procedure.NO_PROC_ID;
    }
    storage.expired(serverName);
    // Tell our listeners that a server was removed
    if (!this.listeners.isEmpty()) {
      this.listeners.stream().forEach(l -> l.serverRemoved(serverName));
    }
    return pid;
  }
```

`expireServer` 还会删除 draining znode、更新 `DeadServer` 列表、通知监听器；`AssignmentManager.submitServerCrash` 负责创建 `ServerCrashProcedure` 并放进 ProcedureScheduler。注意：**SCP 是 Master 侧 Procedure**，它在 `master:store` 中持久化、可被新 Master 恢复；不是 RS 自己恢复自己。

### 3.2 `ServerCrashProcedure`：meta 优先、WAL 分裂、再分配

`ServerCrashProcedure extends StateMachineProcedure<MasterProcedureEnv, ServerCrashState>`，其状态机以 `carryingMeta`/`shouldSplitWal`/Region 列表为输入：

- 若死 RS 携带 `hbase:meta`：先 `markRegionsAsCrashed(meta)` → `SPLIT_META_LOGS` → 删除 meta WAL split 目录并检查 → `ASSIGN_META`；`hbase:meta` 上线后才处理其他 Region；
- 普通分支：`GET_REGIONS` 取 `AssignmentManager.getRegionsOnServer` → `markRegionsAsCrashed` → `SPLIT_LOGS`（per-WAL 子 Procedure）→ `DELETE_SPLIT_WALS_DIR` 检查 WAL 是否已全部 split → `ASSIGN` → `CLAIM_REPLICATION_QUEUES` → `FINISH`；
- 在所有非 meta 状态前有 `waitMetaLoaded` 检查，meta 不在线就抛 `ProcedureSuspendedException` 让 SCP yield，避免"在 meta 不可用时做无效分配"；
- 默认 `hbase.split.wal.zk.coordinated=false` 时走 `SplitWALManager.splitWALs` 生成 `SplitWALProcedure` 子过程；打开旧开关才会走 `zkCoordinatedSplitLogs`（HBase 2.6.7 中已 deprecated）。

先看 meta 分支（`SPLIT_META_LOGS` → `ASSIGN_META`）：

```java
      switch (state) {
        case SERVER_CRASH_START:
          LOG.info("Start " + this);
          // If carrying meta, process it first. Else, get list of regions on crashed server.
          if (this.carryingMeta) {
            env.getAssignmentManager().markRegionsAsCrashed(
              Collections.singletonList(RegionInfoBuilder.FIRST_META_REGIONINFO), this);
            setNextState(ServerCrashState.SERVER_CRASH_SPLIT_META_LOGS);
          } else {
            setNextState(ServerCrashState.SERVER_CRASH_GET_REGIONS);
          }
          break;
        case SERVER_CRASH_SPLIT_META_LOGS:
          if (
            env.getMasterConfiguration().getBoolean(HBASE_SPLIT_WAL_COORDINATED_BY_ZK,
              DEFAULT_HBASE_SPLIT_COORDINATED_BY_ZK)
          ) {
            zkCoordinatedSplitMetaLogs(env);
            setNextState(ServerCrashState.SERVER_CRASH_ASSIGN_META);
          } else {
            am.getRegionStates().metaLogSplitting(serverName);
            addChildProcedure(createSplittingWalProcedures(env, true));
            setNextState(ServerCrashState.SERVER_CRASH_DELETE_SPLIT_META_WALS_DIR);
          }
          break;
        case SERVER_CRASH_DELETE_SPLIT_META_WALS_DIR:
          if (isSplittingDone(env, true)) {
            setNextState(ServerCrashState.SERVER_CRASH_ASSIGN_META);
            am.getRegionStates().metaLogSplit(serverName);
          } else {
            setNextState(ServerCrashState.SERVER_CRASH_SPLIT_META_LOGS);
          }
          break;
        case SERVER_CRASH_ASSIGN_META:
          assignRegions(env, Arrays.asList(RegionInfoBuilder.FIRST_META_REGIONINFO));
          setNextState(ServerCrashState.SERVER_CRASH_GET_REGIONS);
          break;
```

再看普通 Region 的 WAL split、计数检查、assign 与 replication 接管：

```java
        case SERVER_CRASH_GET_REGIONS:
          this.regionsOnCrashedServer = getRegionsOnCrashedServer(env);
          // Where to go next? Depends on whether we should split logs at all or
          // if we should do distributed log splitting.
          if (regionsOnCrashedServer != null) {
            LOG.info("{} had {} regions", serverName, regionsOnCrashedServer.size());
            if (LOG.isTraceEnabled()) {
              this.regionsOnCrashedServer.stream().forEach(ri -> LOG.trace(ri.getShortNameToLog()));
            }
            env.getAssignmentManager().markRegionsAsCrashed(regionsOnCrashedServer, this);
          }
          if (!this.shouldSplitWal) {
            setNextState(ServerCrashState.SERVER_CRASH_ASSIGN);
          } else {
            setNextState(ServerCrashState.SERVER_CRASH_SPLIT_LOGS);
          }
          break;
        case SERVER_CRASH_SPLIT_LOGS:
          if (
            env.getMasterConfiguration().getBoolean(HBASE_SPLIT_WAL_COORDINATED_BY_ZK,
              DEFAULT_HBASE_SPLIT_COORDINATED_BY_ZK)
          ) {
            zkCoordinatedSplitLogs(env);
            setNextState(ServerCrashState.SERVER_CRASH_ASSIGN);
          } else {
            am.getRegionStates().logSplitting(this.serverName);
            addChildProcedure(createSplittingWalProcedures(env, false));
            setNextState(ServerCrashState.SERVER_CRASH_DELETE_SPLIT_WALS_DIR);
          }
          break;
        case SERVER_CRASH_DELETE_SPLIT_WALS_DIR:
          if (isSplittingDone(env, false)) {
            cleanupSplitDir(env);
            setNextState(ServerCrashState.SERVER_CRASH_ASSIGN);
            am.getRegionStates().logSplit(this.serverName);
          } else {
            setNextState(ServerCrashState.SERVER_CRASH_SPLIT_LOGS);
          }
          break;
        case SERVER_CRASH_ASSIGN:
          // If no regions to assign, skip assign and skip to the finish.
          // Filter out meta regions. Those are handled elsewhere in this procedure.
          // Filter changes this.regionsOnCrashedServer.
          if (filterDefaultMetaRegions()) {
            if (LOG.isTraceEnabled()) {
              LOG.trace("Assigning regions " + RegionInfo.getShortNameToLog(regionsOnCrashedServer)
                + ", " + this + "; cycles=" + getCycles());
            }
            assignRegions(env, regionsOnCrashedServer);
          }
          setNextState(ServerCrashState.SERVER_CRASH_CLAIM_REPLICATION_QUEUES);
          break;
```

`hbase:meta` 的恢复优先是硬约束：其他 Region 的 assignment/meta 更新都要先操作 meta 表；如果死的是 meta 宿主且先不恢复它，整个集群的 Region 恢复都会卡住。`claimReplicationQueues` 是把死 RS 的 replication 队列（peer/queue 所有权）转到活 RS，防止复制停摆。

### 3.3 `SplitWALProcedure`：每个 WAL 一个 Procedure，远程执行

`SplitWALManager` 在 HMaster 中初始化（仅当不走 ZK 协调时），其 worker 数是"在线 RS 数 × 每 RS 最大 splitter 数"（`hbase.regionserver.wal.max.splitters`，默认 2）。`splitWALs(crashedServer, splitMeta)` 列出该死亡 Server 的 WAL 目录中的待拆分文件（meta WAL 与普通 WAL 可按 `splitMeta` 过滤），为每个文件创建一个 `SplitWALProcedure`：

```java
  public SplitWALManager(MasterServices master) throws IOException {
    this.master = master;
    this.conf = master.getConfiguration();
    this.splitWorkerAssigner = new WorkerAssigner(this.master,
      conf.getInt(HBASE_SPLIT_WAL_MAX_SPLITTER, DEFAULT_HBASE_SPLIT_WAL_MAX_SPLITTER),
      new ProcedureEvent<>("split-WAL-worker-assigning"));
    this.rootDir = master.getMasterFileSystem().getWALRootDir();
    this.fs = master.getMasterFileSystem().getWALFileSystem();
    this.walArchiveDir = new Path(this.rootDir, HConstants.HREGION_OLDLOGDIR_NAME);
  }

  public List<Procedure> splitWALs(ServerName crashedServer, boolean splitMeta) throws IOException {
    try {
      // 1. list all splitting files
      List<FileStatus> splittingFiles = getWALsToSplit(crashedServer, splitMeta);
      // 2. create corresponding procedures
      return createSplitWALProcedures(splittingFiles, crashedServer);
    } catch (IOException e) {
      LOG.error("Failed to create procedures for splitting WALs of {}", crashedServer, e);
      throw e;
    }
  }
```

`SplitWALProcedure` 的状态机只有三步：`ACQUIRE_SPLIT_WAL_WORKER`（从 `SplitWALManager` 的 `WorkerAssigner` 拿一个活 RS worker，没空闲就 suspend/yield）→ `DISPATCH_WAL_TO_WORKER`（加 `SplitWALRemoteProcedure` 子过程）→ `RELEASE_SPLIT_WORKER`（检查原 WAL 文件是否消失；成功就释放 worker，否则重试或超时退避）：

```java
  protected Flow executeFromState(MasterProcedureEnv env, MasterProcedureProtos.SplitWALState state)
    throws ProcedureSuspendedException, ProcedureYieldException, InterruptedException {
    SplitWALManager splitWALManager = env.getMasterServices().getSplitWALManager();
    switch (state) {
      case ACQUIRE_SPLIT_WAL_WORKER:
        worker = splitWALManager.acquireSplitWALWorker(this);
        setNextState(MasterProcedureProtos.SplitWALState.DISPATCH_WAL_TO_WORKER);
        return Flow.HAS_MORE_STATE;
      case DISPATCH_WAL_TO_WORKER:
        assert worker != null;
        addChildProcedure(new SplitWALRemoteProcedure(worker, crashedServer, walPath));
        setNextState(MasterProcedureProtos.SplitWALState.RELEASE_SPLIT_WORKER);
        return Flow.HAS_MORE_STATE;
      case RELEASE_SPLIT_WORKER:
        boolean finished;
        try {
          finished = splitWALManager.isSplitWALFinished(walPath);
        } catch (IOException ioe) {
          if (retryCounter == null) {
            retryCounter = ProcedureUtil.createRetryCounter(env.getMasterConfiguration());
          }
          long backoff = retryCounter.getBackoffTimeAndIncrementAttempts();
          LOG.warn("Failed to check whether splitting wal {} success, wait {} seconds to retry",
            walPath, backoff / 1000, ioe);
          setTimeout(Math.toIntExact(backoff));
          setState(ProcedureProtos.ProcedureState.WAITING_TIMEOUT);
          skipPersistence();
          throw new ProcedureSuspendedException();
        }
        splitWALManager.releaseSplitWALWorker(worker);
        if (!finished) {
          LOG.warn("Failed to split wal {} by server {}, retry...", walPath, worker);
          setNextState(MasterProcedureProtos.SplitWALState.ACQUIRE_SPLIT_WAL_WORKER);
          return Flow.HAS_MORE_STATE;
        }
        ServerCrashProcedure.updateProgress(env, getParentProcId());
        return Flow.NO_MORE_STATE;
      default:
        throw new UnsupportedOperationException("unhandled state=" + state);
    }
  }
```

`SplitWALRemoteProcedure` 是 Master → RS 的远程 Procedure：通过 `RSProcedureDispatcher` 调度执行 `SplitWALCallable`；成功时 `archive(walPath)`（移动到 `oldWALs`），收到 `DoNotRetryIOException` 时认为"选错/该 RS 无法处理"并让上层换 worker，其他异常返回 false 以重试：

```java
  protected boolean complete(MasterProcedureEnv env, Throwable error) {
    if (error == null) {
      try {
        env.getMasterServices().getSplitWALManager().archive(walPath);
      } catch (IOException e) {
        LOG.warn("Failed split of {}; ignore...", walPath, e);
      }
      return true;
    } else {
      if (error instanceof DoNotRetryIOException) {
        LOG.warn("Sent {} to wrong server {}, try another", walPath, targetServer, error);
        return true;
      } else {
        LOG.warn("Failed split of {}, retry...", walPath, error);
        return false;
      }
    }
  }
```

RS 端 `SplitWALCallable.doCall` 先拿进程内 per-WAL 锁，然后调用 `SplitLogWorker.splitLog(...)`；后者解析 WAL 根路径并调用 `WALSplitter.splitLogFile(...)`；若返回非 DONE 则抛出 `PREEMPTED/RESIGNED/ERROR` 让远程 Procedure 决定换 RS/重试：

```java
  @Override
  protected void doCall() throws Exception {
    // grab a lock
    splitWALLock = splitWALLocks.acquireLock(walPath);
    try {
      switch (SplitLogWorker.splitLog(walPath, null, rs.getConfiguration(), rs, rs,
        rs.getWalFactory())) {
        case DONE:
          break;
        case PREEMPTED:
          throw new PreemptedWALSplitException(this.walPath);
        case RESIGNED:
          throw new ResignedWALSplitException(this.walPath);
        default:
          throw new ErrorWALSplitException(this.walPath);
      }
    } finally {
      splitWALLock.unlock();
    }
  }
```

这里的关键设计：**分 WAL 的实际工作不在 Master 上执行**，而是调度到线上 RegionServer（读写 HDFS、查询 store 的最大 seqId、写 recovered edits）；Master 只持久化 Procedure 状态和做重试/调度。这避免了 Master 的 CPU/内存/磁盘成为恢复瓶颈，也利用了 RS 的本地/HDFS 能力。

### 3.4 `WALSplitter`：按 region 和 seqId 过滤，写 `recovered.edits`

`WALSplitter.splitLogFile`（ZK/旧路径与 `SplitLogWorker` 调用）和 `SplitWALCallable` 最终都会打开 WAL、读 `WAL.Entry`，对每条 Entry：

- 跳过 replication marker edit；
- 按 `(tableName, encodedRegionName)` 过滤，若 region 目录已不存在（表被删/Region 被清理）直接跳过；
- 用 `lastFlushedSequenceId`（来自 `LastSequenceId` / `sequenceIdChecker`）判断 `lastFlushedSequenceId >= entry.getKey().getSequenceId()` 则跳过——这些 edit 已经在 HFile 里；
- meta marker（Compaction/Close/Open 等）只在 `outputSink.keepRegionEvent(entry)` 时保留，否则跳过；
- 合法 edit 放入 `EntryBuffers`，由 `OutputSink` 写到对应 Region 的 recovered edits 文件（默认 `<regionDir>/recovered.edits/019d`（由 `WALSplitUtil` 定义）；写临时文件后 rename 为 19 位定长 seqId 名）。

`WALSplitter` 的主循环可以看这一段（逐 entry 跳过已落盘/已删除 Region）：

```java
      while ((entry = getNextLogLine(walReader, wal, this.skipErrors)) != null) {
        if (WALEdit.isReplicationMarkerEdit(entry.getEdit())) {
          // Skip processing the replication marker edits.
          if (LOG.isDebugEnabled()) {
            LOG.debug("Ignoring Replication marker edits.");
          }
          continue;
        }
        byte[] region = entry.getKey().getEncodedRegionName();
        String encodedRegionNameAsStr = Bytes.toString(region);
        Long lastFlushedSequenceId = lastFlushedSequenceIds.get(encodedRegionNameAsStr);
        if (lastFlushedSequenceId == null) {
          if (
            !(isRegionDirPresentUnderRoot(entry.getKey().getTableName(), encodedRegionNameAsStr))
          ) {
            // The region directory itself is not present in the FS. This indicates that
            // the region/table is already removed. We can just skip all the edits for this
            // region. Setting lastFlushedSequenceId as Long.MAX_VALUE so that all edits
            // will get skipped by the seqId check below.
            // See more details at https://issues.apache.org/jira/browse/HBASE-24189
            LOG.info("{} no longer in filesystem; skipping all edits.", encodedRegionNameAsStr);
            lastFlushedSequenceId = Long.MAX_VALUE;
          } else {
            if (sequenceIdChecker != null) {
              RegionStoreSequenceIds ids = sequenceIdChecker.getLastSequenceId(region);
              Map<byte[], Long> maxSeqIdInStores = new TreeMap<>(Bytes.BYTES_COMPARATOR);
              for (StoreSequenceId storeSeqId : ids.getStoreSequenceIdList()) {
                maxSeqIdInStores.put(storeSeqId.getFamilyName().toByteArray(),
                  storeSeqId.getSequenceId());
              }
              regionMaxSeqIdInStores.put(encodedRegionNameAsStr, maxSeqIdInStores);
              lastFlushedSequenceId = ids.getLastFlushedSequenceId();
              if (LOG.isDebugEnabled()) {
                LOG.debug("Last flushed sequenceid for " + encodedRegionNameAsStr + ": "
                  + TextFormat.shortDebugString(ids));
              }
            }
            if (lastFlushedSequenceId == null) {
              lastFlushedSequenceId = -1L;
            }
          }
          lastFlushedSequenceIds.put(encodedRegionNameAsStr, lastFlushedSequenceId);
        }
        editsCount++;
        if (lastFlushedSequenceId >= entry.getKey().getSequenceId()) {
          editsSkipped++;
          continue;
        }
        // Don't send Compaction/Close/Open region events to recovered edit type sinks.
        if (entry.getEdit().isMetaEdit() && !outputSink.keepRegionEvent(entry)) {
          editsSkipped++;
          continue;
        }
        entryBuffers.appendEntry(entry);
```

`WALSplitUtil` 定义了 recovered edits 目录和文件名规则：目录是 `<regionDir>/recovered.edits`，完成后的文件名按最后一条 edit 的 seqId 格式化为 `%019d`，这样 Region 打开时按序读取并可按文件名/seqId 跳过已重放文件：

```java
  static Path getCompletedRecoveredEditsFilePath(Path srcPath, long maximumEditWALSeqNum) {
    String fileName = formatRecoveredEditsFileName(maximumEditWALSeqNum);
    return new Path(srcPath.getParent(), fileName);
  }

  static String formatRecoveredEditsFileName(final long seqid) {
    return String.format("%019d", seqid);
  }

  /**
   * @param regionDir This regions directory in the filesystem.
   * @return The directory that holds recovered edits files for the region <code>regionDir</code>
   */
  public static Path getRegionDirRecoveredEditsDir(final Path regionDir) {
    return new Path(regionDir, HConstants.RECOVERED_EDITS_DIR);
  }
```

注意 `WAL_SPLIT_TO_HFILE` 默认为 `false`：默认写 recovered edits 文本/二进制 WAL 格式文件，而不是直接写 HFile；这是为了保持 Region 打开/重放的一致性（HRegion 的 `replayRecoveredEdits` 走与 WAL replay 相同的 store/seqId/flush/matcher 路径）。

### 3.5 Region 打开：重放 recovered edits、flush、清理

Region 被 Master 分配到某个 RS 后，`HRegion` 在 `initializeRegionInternals` 里先 `initializeStores` 得到每个 store 的 maxSeqId，再在 `shouldReplayRecoveredEdits` 为真时依次调用 `startReplayingFromWAL`、`replayRecoveredEditsIfAny`、`loadRecoveredHFilesIfAny`，最后 `mvcc.advanceTo(maxSeqId)`：

```java
    long maxSeqId = initializeStores(reporter, status);
    this.mvcc.advanceTo(maxSeqId);
    if (!isRestoredRegion && ServerRegionReplicaUtil.shouldReplayRecoveredEdits(this)) {
      Collection<HStore> stores = this.stores.values();
      try {
        // update the stores that we are replaying
        stores.forEach(HStore::startReplayingFromWAL);
        // Recover any edits if available.
        maxSeqId =
          Math.max(maxSeqId, replayRecoveredEditsIfAny(maxSeqIdInStores, reporter, status));
        // Recover any hfiles if available
        maxSeqId = Math.max(maxSeqId, loadRecoveredHFilesIfAny(stores));
        // Make sure mvcc is up to max.
        this.mvcc.advanceTo(maxSeqId);
      } finally {
        // update the stores that we are done replaying
        stores.forEach(HStore::stopReplayingFromWAL);
      }
    }
```

`replayRecoveredEdits` 打开每个 recovered edits 文件，逐条 `WAL.Entry` 检查：只把 `encodedRegionName` 匹配、`key.sequenceId > maxSeqIdInStores[family]` 的 cell 重放；若 cell 的 row 不在 Region 范围则跳过；重放时设置 `currentReplaySeqId`，`restoreEdit(store, cell, memStoreSizing)` 写入 MemStore，并按 `isFlushSize` 触发 `internalFlushcache`：

```java
            if (
              checkRowWithinBoundary && !rowIsInRange(this.getRegionInfo(), cell.getRowArray(),
                cell.getRowOffset(), cell.getRowLength())
            ) {
              LOG.warn("Row of {} is not within region boundary for region {}", cell, this);
              skippedEdits++;
              continue;
            }
            // Now, figure if we should skip this edit.
            if (
              key.getSequenceId()
                  <= maxSeqIdInStores.get(store.getColumnFamilyDescriptor().getName())
            ) {
              skippedEdits++;
              continue;
            }
            PrivateCellUtil.setSequenceId(cell, currentReplaySeqId);

            restoreEdit(store, cell, memStoreSizing);
            editsCount++;
          }
          MemStoreSize mss = memStoreSizing.getMemStoreSize();
          incMemStoreSize(mss);
          flush = isFlushSize(this.memStoreSizing.getMemStoreSize());
          if (flush) {
            internalFlushcache(null, currentEditSeqId, stores.values(), status, false,
              FlushLifeCycleTracker.DUMMY);
          }
```

`replayRecoveredEditsIfAny` 末尾还会 `internalFlushcache(null, seqId, ...)` 把重放数据落盘，然后删除/归档已应用的 recovered edits（默认 `hbase.region.archive.recovered.edits=false`，直接删除；设 true 可保留用于排障）；在 Region 关闭/失败时 WAL marker 与 seqId 文件配合保证可幂等重试。**顺序不能反**：先重放未落盘 edit，再开放服务；否则读会看到旧 HFile 而漏掉已 ACK 的写。

### 3.6 Master 故障切换：ZooKeeper 选主之后恢复 Procedure Store

`HMaster` 的 `createProcedureExecutor` 在 active 初始化阶段执行：`procedureStore = new RegionProcedureStore(this, masterRegion, leaseRecovery)`，创建 `ProcedureExecutor`，按 `hbase.master.procedure.threads`（默认 `max(cpu/4,16)`）分配线程，`procedureStore.start(numThreads)`、`procedureExecutor.init(numThreads, abortOnCorruption)`；注意这里只初始化、暂不启动 worker（注释说明 startWorkers 由后续阶段调用）：

```java
  private void createProcedureExecutor() throws IOException {
    final String procedureDispatcherClassName =
      conf.get(HBASE_MASTER_RSPROC_DISPATCHER_CLASS, DEFAULT_HBASE_MASTER_RSPROC_DISPATCHER_CLASS);
    final RSProcedureDispatcher procedureDispatcher = ReflectionUtils.instantiateWithCustomCtor(
      procedureDispatcherClassName, new Class[] { MasterServices.class }, new Object[] { this });
    final MasterProcedureEnv procEnv = new MasterProcedureEnv(this, procedureDispatcher);
    procedureStore = new RegionProcedureStore(this, masterRegion,
      new MasterProcedureEnv.FsUtilsLeaseRecovery(this));
    procedureStore.registerListener(new ProcedureStoreListener() {

      @Override
      public void abortProcess() {
        abort("The Procedure Store lost the lease", null);
      }
    });
    MasterProcedureScheduler procedureScheduler = procEnv.getProcedureScheduler();
    procedureExecutor = new ProcedureExecutor<>(conf, procEnv, procedureStore, procedureScheduler);
    configurationManager.registerObserver(procEnv);

    int cpus = Runtime.getRuntime().availableProcessors();
    int defaultNumThreads = Math.max((cpus > 0 ? cpus / 4 : 0),
      MasterProcedureConstants.DEFAULT_MIN_MASTER_PROCEDURE_THREADS);
    int numThreads =
      conf.getInt(MasterProcedureConstants.MASTER_PROCEDURE_THREADS, defaultNumThreads);
    if (numThreads <= 0) {
      LOG.warn("{} is set to {}, which is invalid, using default value {} instead",
        MasterProcedureConstants.MASTER_PROCEDURE_THREADS, numThreads, defaultNumThreads);
      numThreads = defaultNumThreads;
    }
    final boolean abortOnCorruption =
      conf.getBoolean(MasterProcedureConstants.EXECUTOR_ABORT_ON_CORRUPTION,
        MasterProcedureConstants.DEFAULT_EXECUTOR_ABORT_ON_CORRUPTION);
    procedureStore.start(numThreads);
    // Just initialize it but do not start the workers, we will start the workers later by calling
    // startProcedureExecutor. See the javadoc for finishActiveMasterInitialization for more
    // details.
    procedureExecutor.init(numThreads, abortOnCorruption);
    if (!procEnv.getRemoteDispatcher().start()) {
      throw new HBaseIOException("Failed start of remote dispatcher");
    }
  }
```

`RegionProcedureStore` 用 `master:store` 表的 `proc:d` 列保存 Procedure protobuf；`load(ProcedureLoader)` 扫描该列、解析每个 Procedure、`ProcedureTree.build` 构造父子关系，把合法/损坏的 Procedure 分别交给 loader；最大 `procId` 从 row key 中取出，保证新 Procedure id 单调递增：

```java
  public void load(ProcedureLoader loader) throws IOException {
    List<ProcedureProtos.Procedure> procs = new ArrayList<>();
    long maxProcId = 0;

    try (RegionScanner scanner =
      region.getRegionScanner(new Scan().addColumn(PROC_FAMILY, PROC_QUALIFIER))) {
      List<Cell> cells = new ArrayList<>();
      boolean moreRows;
      do {
        moreRows = scanner.next(cells);
        if (cells.isEmpty()) {
          continue;
        }
        Cell cell = cells.get(0);
        cells.clear();
        maxProcId = Math.max(maxProcId,
          Bytes.toLong(cell.getRowArray(), cell.getRowOffset(), cell.getRowLength()));
        if (cell.getValueLength() > 0) {
          ProcedureProtos.Procedure proto = ProcedureProtos.Procedure.parser()
            .parseFrom(cell.getValueArray(), cell.getValueOffset(), cell.getValueLength());
          procs.add(proto);
        }
      } while (moreRows);
    }
    loader.setMaxProcId(maxProcId);
    ProcedureTree tree = ProcedureTree.build(procs);
    loader.load(tree.getValidProcs());
    loader.handleCorrupted(tree.getCorruptedProcs());
  }
```

这里有个重要编码：**删除不是直接删 row**——先把 `proc:d` 写成空字节数组（row 保留用于最大 procId 计算），`cleanup()` 再批量真正删除；这也是 `RegionProcedureStore` 文档里"need to retain max procedure id"的原因。

`ProcedureExecutor.load` 从 `ProcedureStore` 加载并重建内存状态（rollbackStack、procedures map、nonce key 映射）；`loadProcedures` 按状态把 Procedure 分到 runnable/failed/waiting/waitingTimeout 列表，恢复锁、处理 timeout、再压入调度器：

```java
  private void load(final boolean abortOnCorruption) throws IOException {
    Preconditions.checkArgument(completed.isEmpty(), "completed not empty: %s", completed);
    Preconditions.checkArgument(rollbackStack.isEmpty(), "rollback state not empty: %s",
      rollbackStack);
    Preconditions.checkArgument(procedures.isEmpty(), "procedure map not empty: %s", procedures);
    Preconditions.checkArgument(scheduler.size() == 0, "scheduler queue not empty: %s", scheduler);

    store.load(new ProcedureStore.ProcedureLoader() {
      @Override
      public void setMaxProcId(long maxProcId) {
        assert lastProcId.get() < 0 : "expected only one call to setMaxProcId()";
        lastProcId.set(maxProcId);
      }

      @Override
      public void load(ProcedureIterator procIter) throws IOException {
        loadProcedures(procIter);
      }

      @Override
      public void handleCorrupted(ProcedureIterator procIter) throws IOException {
        int corruptedCount = 0;
        while (procIter.hasNext()) {
          Procedure<?> proc = procIter.next();
          LOG.error("Corrupt " + proc);
          corruptedCount++;
        }
        if (abortOnCorruption && corruptedCount > 0) {
          throw new IOException("found " + corruptedCount + " corrupted procedure(s) on replay");
        }
      }
    });
  }

  private void restoreLock(Procedure<TEnvironment> proc, Set<Long> restored) {
    proc.restoreLock(getEnvironment());
    restored.add(proc.getProcId());
  }

  private void restoreLocks(Deque<Procedure<TEnvironment>> stack, Set<Long> restored) {
    while (!stack.isEmpty()) {
      restoreLock(stack.pop(), restored);
    }
  }
```

在 `init` 中先恢复 store lease、启动调度器、执行 `load(abortOnCorruption)`；`startWorkers` 之后才真正开始从 scheduler 取 Procedure 执行。每个 Worker 从 scheduler 拿到 RUNNABLE Procedure，获取逻辑锁（表/Region/Namespace 锁）后执行；执行结果通过 `updateStoreOnExec` 落盘：

```java
  private void updateStoreOnExec(RootProcedureState<TEnvironment> procStack,
    Procedure<TEnvironment> procedure, Procedure<TEnvironment>[] subprocs) {
    if (subprocs != null && !procedure.isFailed()) {
      if (LOG.isTraceEnabled()) {
        LOG.trace("Stored " + procedure + ", children " + Arrays.toString(subprocs));
      }
      store.insert(procedure, subprocs);
    } else {
      LOG.trace("Store update {}", procedure);
      if (procedure.isFinished() && !procedure.hasParent()) {
        // remove child procedures
        final long[] childProcIds = procStack.getSubprocedureIds();
        if (childProcIds != null) {
          store.delete(procedure, childProcIds);
          for (int i = 0; i < childProcIds.length; ++i) {
            procedures.remove(childProcIds[i]);
          }
        } else {
          store.update(procedure);
        }
      } else {
        store.update(procedure);
      }
    }
  }
```

`updateStoreOnExec` 中：有子 Procedure 时 `store.insert(procedure, subprocs)`；Procedure 已完成且无父时，除了删除/更新自己还删除其 child procedures；否则 `store.update(procedure)`。因此重启时看到的是一棵树的持久化快照；`ProcedureExecutor` 的 `loadProcedures` 能重建栈和锁。`Procedure` 的 rollback 在 FAILED 状态会反复执行直到成功，rollback 方法必须幂等；默认 `hbase.procedure.abort.on.corruption=false` 意味着遇到损坏 Procedure 只告警/跳过，Master 继续运行（可能留下 RIT 状态，需要人工/hbck 处理）。

### 3.7 MasterRegion：Procedure Store 的底座与死主 WAL 回放

`MasterRegionFactory` 创建的是 `master:store`（`MasterData` 目录下的本地 Region），ColumnFamily 包含 `proc`、`rs`、`state`、`catalog`；它也拥有自己的 WAL，位于 WAL 根目录的 `WALs/<master-server-name>`。当新 Master 打开 `MasterRegion` 时，`open` 会先创建 `recovered.wals` 目录、调用 `replayWALs`：把 WAL 根目录下每个 WAL 目录（除当前 master 自己尚未创建的外）标记/重命名为 `<name>-dead`，对其中的每个 WAL 文件做 `RecoverLeaseFSUtils.recoverFileLease`，rename 到 `recovered.wals` 目录，然后由 `HRegion.openHRegionFromTableDir`（带 `RECOVERED_EDITS_IGNORE_EOF=true`）回放，最后才加载 Procedure：

```java
  private static void replayWALs(Configuration conf, FileSystem walFs, Path walRootDir,
    Path walsDir, RegionInfo regionInfo, String serverName, Path replayEditsDir)
    throws IOException {
    for (FileStatus walDir : walFs.listStatus(walsDir)) {
      if (!walDir.isDirectory()) {
        continue;
      }
      if (walDir.getPath().getName().startsWith(serverName)) {
        LOG.warn("This should not happen in real production as we have not created our WAL "
          + "directory yet, ignore if you are running a local region related UT");
      }
      Path deadWALDir;
      if (!walDir.getPath().getName().endsWith(DEAD_WAL_DIR_SUFFIX)) {
        deadWALDir =
          new Path(walDir.getPath().getParent(), walDir.getPath().getName() + DEAD_WAL_DIR_SUFFIX);
        if (!walFs.rename(walDir.getPath(), deadWALDir)) {
          throw new IOException("Can not rename " + walDir + " to " + deadWALDir
            + " when recovering lease of proc store");
        }
        LOG.info("Renamed {} to {} as it is dead", walDir.getPath(), deadWALDir);
      } else {
        deadWALDir = walDir.getPath();
        LOG.info("{} is already marked as dead", deadWALDir);
      }
      for (FileStatus walFile : walFs.listStatus(deadWALDir)) {
        Path replayEditsFile = new Path(replayEditsDir, walFile.getPath().getName());
        RecoverLeaseFSUtils.recoverFileLease(walFs, walFile.getPath(), conf);
        if (!walFs.rename(walFile.getPath(), replayEditsFile)) {
          throw new IOException("Can not rename " + walFile.getPath() + " to " + replayEditsFile
            + " when recovering lease for local region");
        }
        LOG.info("Renamed {} to {}", walFile.getPath(), replayEditsFile);
      }
      LOG.info("Delete empty local region wal dir {}", deadWALDir);
      walFs.delete(deadWALDir, true);
    }
```

这意味着 Master 故障转移的真实恢复发生在三处：① `MasterRegion` 自身先重放 MasterRegion WAL（Procedure Store 的底层 edit）；② `RegionProcedureStore.load` 从 `master:store` 读 procedure 状态；③ `ProcedureExecutor` 恢复 Procedure 状态机/锁并继续运行。ZK 的 `/hbase/master` 只决定谁能进入这一阶段；MasterRegion 的 WAL 负责数据完整性。

另外，若集群从老版本升级，还存在 `MasterProcWALs`（`WALProcedureStore`）目录：`RegionProcedureStore.tryMigrate` 会探测该目录，用 `WALProcedureStore` 读出旧 Procedure 并写入 MasterRegion，检查不支持/损坏的 Procedure（如旧的 `RecoverMetaProcedure`）后删除旧目录。迁移失败会让新 Master 启动失败——这是"升级前先让旧 active 完成/回滚 Procedure"的原因。

---

## 四、关键流程走读

### 4.1 RegionServer 崩溃到 Region 恢复（端到端）

1. **发现**：RS 进程停止/崩溃/ZK session 过期 → 临时节点 `/hbase/rs/<ServerName>` 删除 → Master `RegionServerTracker.nodeChildrenChanged` 刷新，旧集合差集触发 `ServerManager.expireServer(sn)`；
2. **提交 SCP**：`expireServer` 调 `AssignmentManager.submitServerCrash(serverName, true, force)`；SCP 在 `master:store` 持久化；
3. **meta 分支**：若死 RS 带 `hbase:meta`（`carryingMeta=true`），先 `markRegionsAsCrashed(meta)`、`SPLIT_META_LOGS`（仅处理 meta WAL），`isSplittingDone(..., true)` 后再 `ASSIGN_META` 把 meta 分配到可用 RS；`hbase:meta` online 后 SCP 继续；
4. **普通 Region**：`GET_REGIONS` 取死 RS 上 Region 列表（`AssignmentManager.getRegionsOnServer`），`markRegionsAsCrashed` 把状态转为 RIT/crashed 并进入 AssignmentManager；`SPLIT_LOGS` 为每个 WAL 建 `SplitWALProcedure`；
5. **WAL 分裂**：`SplitWALProcedure` 拿 worker → `SplitWALRemoteProcedure` → 活 RS `SplitWALCallable` → `SplitLogWorker.splitLog` → `WALSplitter` 写 recovered edits；SCP 轮询 `isSplittingDone` 直到 `getWALsToSplit(...).size()==0`，然后清理 WAL split 目录并 `logSplit`；
6. **重新分配**：`ASSIGN` 用 `assignRegions`（`TransitRegionStateProcedure.assign`）把 Region 分配给活 RS；目标 RS 打开 Region 时 `HRegion.initializeRegionInternals` 重放 recovered edits、flush、清理，Region 上线；
7. **收尾**：`CLAIM_REPLICATION_QUEUES` 接管 replication 队列，`FINISH` 清理 dead server 并结束 SCP。`hbase.master.scp.retain.assignment` 默认 false，表示不强制回到原 RS，优先可用性/负载均衡；`true` 才尽量保留原 assignment（例如需要数据本地性时）。

### 4.2 WAL 分裂内部：为什么可以多次重试

`SplitWALProcedure`/`SplitWALRemoteProcedure` 的每一步都可以重跑：

- **Worker 崩溃**：`SplitWALProcedure` 在 `RELEASE_SPLIT_WORKER` 检查 `isSplitWALFinished(walPath)`（原路径文件不见了才完成）；如果 worker 挂了，原 WAL 仍在，Procedure 重试或重新 dispatch 到别的 RS；`SplitWALRemoteProcedure.complete` 对一般错误返回 false 交给 retry，只有 `DoNotRetryIOException` 才换服务器（仍保留重试）。`SplitWALRemoteProcedure` 本身是 `ServerRemoteProcedure`，Master 重启会重新发起远程调用；RS 端 `SplitWALCallable` 用 `KeyLocker<String>` 对同一个 WAL 加锁防止同一 RS 并发 split 两次。
- **WAL split 部分完成**：`WALSplitter.OutputSink` 写 recovered edits 时临时文件 + rename；原 WAL 只有在 `SplitWALRemoteProcedure.complete` 成功后才 `archive(walPath)`；如果中途崩溃，旧 WAL 仍在，重新 split 会跳过已 flush 的 seqId 并覆盖/继续写 recovered edits（target 名由最后 edit seqId 决定）。
- **Region 已删/已移动**：`WALSplitter` 若发现 region 目录不在（表被删除/清理），把 `lastFlushedSequenceId` 设为 `Long.MAX_VALUE`，该 Region 的所有 edit 都跳过，避免为已删除 Region 生成孤儿 recovered edits。
- **来源 WAL 已部分 flush**：`sequenceIdChecker.getLastSequenceId(region)` 返回 store 级 maxSeqId；`lastFlushedSequenceId >= entry.seqId` 的 edit 不会写入 recovered edits，避免重复重放（重放幂等还要靠 Region 打开时再校验 `key.seqId > store maxSeqId`）。
- **WAL 损坏/EOF**：`WALSplitter` 对 `CorruptedLogFileException` 记录 corrupt 标志并按重试/跳过策略处理；`SplitLogWorker.splitLog` 对 `FileNotFoundException` 返回 DONE（WAL 已被处理/不可用），`InterruptedIOException` 返回 RESIGNED；`hbase.hlog.split.skip.errors` 默认 false（宁可失败重试，不静默跳过）。
- **meta WAL**：`SplitWALManager.getWALsToSplit(serverName, splitMeta)` 用 `META_FILTER`/`NON_META_FILTER` 区分；`SplitWALProcedure.hasMetaTableRegion()` 根据 WAL 文件名判断；SCP 先完成 meta split（`isSplittingDone(env,true)`），从而让 `hbase:meta` 先上线。

### 4.3 Region 打开时 recovered edits 如何重放

`HRegion.initializeRegionInternals` 的 `replayRecoveredEditsIfAny` 细节：

- 读 `recovered.edits` 下按 seqId 排序的所有文件（WAL 根目录和旧路径兼容，以及 HBASE-20734 的 wrong dir 修正）；
- 对每个文件 `replayRecoveredEdits`：过滤 replication/非本 Region/meta edit（但有 CompactionDescriptor 的 meta edit 会在 Region 匹配时调用 `replayWALCompactionMarker`，处理未完成的 Compaction）；目标 family 不存在则跳过并记录 `No family for cell`；`rowIsInRange` 检查边界；
- 只重放 `key.sequenceId > maxSeqIdInStores[family]`；`PrivateCellUtil.setSequenceId(cell, currentReplaySeqId)`，`restoreEdit` 写 MemStore；达到 `isFlushSize` 时 `internalFlushcache`；
- 完成后 `internalFlushcache(null, seqId, ...)` 落 HFile；删除 recovered edits（`hbase.region.archive.recovered.edits=true` 才归档为伪 HFile）；`replayRecoveredEditsIfAny` 返回最大值并入 `mvcc.advanceTo(maxSeqId)`；
- `loadRecoveredHFilesIfAny` 还会加载 HBASE-20734 等遗留 recovered HFile；最后写 Region 的 `max seq id file`（`WALSplitUtil.writeRegionSequenceIdFile`），避免再次重放；
- `RECOVERED_EDITS_IGNORE_EOF` 默认 false：`EOFException` 会 move aside bad edits 并 abort，属于保护机制；在 MasterRegion 中由于不经过 WAL split 可能 unclean WAL，`MasterRegion.open` 会显式设为 true。

### 4.4 Master 故障切换端到端

1. **选主**：active Master 依赖 `/hbase/master` 临时节点（H1）；session 过期/进程退出 → ZK 删除节点 → 备主通过 `ActiveMasterManager` watch 触发抢节点；ZK session 超时是故障检测延迟的一部分；
2. **新 active 启动**：`finishActiveMasterInitialization` 先创建 `MasterRegion`（`MasterRegionFactory.create`），再 `tryMigrateMetaLocationsFromZooKeeper`、`createProcedureExecutor`；
3. **MasterRegion 恢复**：`MasterRegion.open` → `replayWALs` 处理死主 WAL（`-dead` + lease recovery + `recovered.wals`）→ `HRegion.openHRegionFromTableDir` 回放；
4. **Procedure Store 加载**：`RegionProcedureStore.load` 扫描 `master:store` 的 `proc:d`，`ProcedureTree.build`；
5. **ProcedureExecutor 初始化**：`init` 中 `store.recoverLease`、`load`、`loadProcedures` 重建 `procedures`/`rollbackStack`/锁/非空 nonce，并区分 runnable/failed/waiting；此时 worker 尚未启动；
6. **继续初始化**：`InitMetaProcedure`（如果 meta 还未部署）、创建 AssignmentManager/ServerManager/等，`startProcedureExecutor` 启动 worker；加载的 SCP/DDL/分配 Procedure 继续执行或进入 rollback；
7. **ZK/集群状态**：新 active 写 `/hbase/master`、`/hbase/running`（H1），客户端/RS 重新发现新主；`hbase:meta` 的位置可能从 MasterRegion/ZK 引导得到；`MasterRegion` 与 Procedure Store 都在 HDFS，因此新主可以恢复旧主留下的所有持久 Procedure 状态。

### 4.5 故障与边界

| 场景 | 机制 | 结果/处理 |
|---|---|---|
| active Master 在 Procedure 执行中崩溃 | Procedure 在 `master:store`/MasterRegion WAL 有最近状态；新主 load 后按 state 继续或 rollback | At-Least-Once；执行步骤需幂等；`Procedure.beforeReplay` 恢复锁；外部远程调用会重试 |
| Master 在 MasterRegion WAL 写入中崩溃 | `MasterRegion.open` 将死 WAL 目录 `-dead`、`recoverFileLease`、rename 到 `recovered.wals`；`HRegion` 重放 | 只要 HDFS 数据完整，可恢复；`RECOVERED_EDITS_IGNORE_EOF=true` 在 MasterRegion 中允许不干净 EOF |
| RS 反复挂，SCP 重试 | SCP 持久化在 master:store；`SplitWALProcedure` 可重试、切换 worker；`TransitRegionStateProcedure` 等 meta/RS | `procedure.abort.on.corruption` 默认 false 可能跳过损坏 Procedure 留下 RIT；`hbase.master.scp.retain.assignment` 默认 false 重新分配 |
| meta Region 挂在死 RS | SCP meta 分支单独 split meta WAL、先 assign meta；其他 SCP 在 `waitMetaLoaded` 处 yield | meta 恢复前集群分配阻塞；需要排查 `hbase:meta` 状态和 meta WAL split 进度 |
| WAL 损坏/EOF/找不到 | `WALSplitter` corrupt 标志、`hlog.split.skip.errors=false`；`FileNotFoundException` 视作已完成；`EOF` 在 Region replay 默认 move aside/abort | 不建议开启 skip errors；损坏文件保留排查；`recovered.edits` 文件名/seqId 用于核对 |
| 旧 `MasterProcWALs` 存在 | `RegionProcedureStore.tryMigrate` 读旧 WALProcedureStore，检查不支持 Procedure/损坏；成功后删除旧目录 | 升级前让旧主完成 Procedure；迁移失败导致新主启动失败，需修复/回滚到旧版本 |
| WAL 仍存在导致 SCP 循环 | `SplitWALProcedure` `isSplitWALFinished` 检查原路径；worker 报错/超时；`SplitWALManager.deleteWALDir`；`isSplittingDone` | 查看 `WALs/<crashed>-dead`/split 目录、worker 日志、SplitWAL Procedure 状态；`archive` 到 oldWALs 是否成功 |
| 已 ACK 的写"丢失" | 可能 `SKIP_WAL`/`ASYNC_WAL`（H2）、WAL split 跳过已落盘 seqId、Region 打开重放失败、HDFS 丢文件 | 核对 durability/MVCC/WAL seq；`recovered.edits` 是否生成并重放；HDFS 健康与 `hbase:meta` 分配 |

---

## 五、设计取舍

- **Master 状态放 MasterRegion（RegionProcedureStore）而非独立 WALProcedureStore**：复用 HRegion 的 WAL/flush/Compaction、MVCC/SequenceId 机制，Procedure 作为普通单元格存储在 `master:store`；统一了恢复路径，但也让 master 本地 Region 成为关键路径（MasterRegion WAL 同步/flush 失败会导致 master abort，见 `MasterRegion` 的 `WALSyncTimeoutIOException`/lease 处理）。旧的 `WALProcedureStore/MasterProcWALs` 只留迁移路径（`tryMigrate`）。
- **Procedure V2 替代 ZK 协调 WAL split**：ZK 的 `SplitLogManager/SplitLogWorker` 需要 `/hbase/splitlog` 任务节点 + watch/worker 协调；Procedure V2 把每个 WAL 变成可持久化、可重试、可切 worker 的 Procedure，且与 SCP/meta 前置顺序集成，避免"ZK 协调状态"和"Master Procedure 状态"两套真相。代价：Master 要持久化大量 SplitWAL Procedure、调度远程调用，SCP 结束时需要轮询原 WAL 是否消失；`hbase.regionserver.wal.max.splitters`（默认 2）限制每 RS 并发 splitter，避免恢复风暴压垮线上 RS。
- **SCP 的 meta 优先 + yield**：`hbase:meta` 是恢复其它 Region 的前置；SCP 把 meta 从普通路径剥离、先 split meta WAL/assign meta，并在 `waitMetaLoaded` 时 suspend 其他 Procedure，保证顺序且不让 worker 忙等。代价是 meta 恢复成为单点瓶颈（H5 生产应监控 `hbase:meta`/meta replica，默认 `hbase.meta.replica.count=1` 见 H1）。
- **At-Least-Once + 幂等 rollback**：ProcedureStore 在每次状态变更附近持久化；worker 崩溃或 Master 切换会重放。`Procedure` 的 `rollback()` 可能调用多次，`updateStoreOnExec` 需要处理 children/delete/update 的先后；`abortOnCorruption=false` 让集群"先起来"但可能丢 procedure，严格场景可设 true。远程 Procedure（`SplitWALRemoteProcedure`、Assign/Unassign 等）必须用 `ServerRemoteProcedure` 的幂等/重试语义。
- **recovered edits vs 直接写 HFile**：默认 `hbase.wal.split.to.hfile=false`，先写轻量 recovered edits（按 Region/seqId 文件），打开 Region 时走通用 WAL replay 路径，保证与 flush 阈值、Compaction marker、TTL/Delete/matcher、MVCC 一致；直接写 HFile（`wal.split.to.hfile=true`）可省一次 replay/flush，但要自己维护 HFile 格式、seqId/compaction marker 兼容，风险高，默认关闭。`hbase.region.archive.recovered.edits=true` 便于事后排障，代价是占空间。
- **SCP retain assignment 默认 false**：`hbase.master.scp.retain.assignment` 让 Region 尽量回到原 RS（数据本地性/机架亲和）还是快速重分配到任意 RS。默认 false 优先快速恢复；true 在 RS 与 DataNode 同机部署、网络/本地读更重要的场景有价值，但要接受原 RS 恢复慢时 Region 长时间 RIT。

---

## 六、生产视角

### 6.1 默认值速查（HBase 2.6.7）

```properties
# hbase-default.xml / HConstants / MasterProcedureConstants / MasterRegionFactory 默认值（节选）
hbase.master.procedure.threads=<max(cpu/4, 16)>
hbase.procedure.abort.on.corruption=false
hbase.master.scp.retain.assignment=false
hbase.split.wal.zk.coordinated=false
hbase.regionserver.wal.max.splitters=2
hbase.procedure.worker.keep.alive.time.msec=60000
hbase.procedure.cleaner.evict.ttl=900000
hbase.procedure.cleaner.acked.evict.ttl=300000
hbase.master.store.region.maxwals=10
hbase.master.store.region.flush.size=134217728
hbase.master.store.region.flush.per.changes=1000000
hbase.master.store.region.flush.interval.ms=900000
hbase.master.store.region.compact.min=4
hbase.master.store.region.walroll.period.ms=900000
hbase.master.store.ringbuffer.slot.count=128
hbase.wal.split.to.hfile=false
hbase.hlog.split.skip.errors=false
hbase.region.archive.recovered.edits=false
```

| 配置/常量 | 默认值 | 作用/注意 |
|---|---|---|
| `hbase.master.procedure.threads` | `max(cpu/4, 16)`（最少 16） | ProcedureExecutor worker 线程数；`maxPoolSize=10*numThreads` 在 `ProcedureExecutor.init` 设置；线程太多会放大并发 |
| `hbase.procedure.abort.on.corruption` | `false` | 加载到损坏 Procedure 时默认只告警继续；严格集群设 true（启动失败而不是带病运行）；可能留下 RIT |
| `hbase.master.scp.retain.assignment` | `false` | SCP 默认不保留旧 assignment，快速重分配；true 用于偏好原 RS/数据本地性，但恢复慢 |
| `hbase.split.wal.zk.coordinated` | `false`（deprecated） | 默认走 Procedure V2 `SplitWALProcedure`；只有切回旧 ZK split 才为 true，2.6.7 不建议 |
| `hbase.regionserver.wal.max.splitters` | `2` | 每个在线 RS 并发 split WAL 的 worker 上限；总 worker=在线 RS 数×该值；恢复高峰可适度调整但会抢线上 I/O |
| `ProcedureExecutor` 清理 TTL | evict 15min / acked 5min | 已完成 Procedure 在内存保留时间；影响 completed map 内存与重复 id 检查 |
| `hbase.master.store.region.*` | maxwals 10 / flush 128MB / flush.per.changes 1,000,000 / flush interval 15min / compact.min 4 / walroll 15min / ring buffer 128 | MasterRegion（`MasterData`、`master:store`）自身 flush/Compaction/WAL 滚动参数；不要与业务表参数混淆 |
| `hbase.wal.split.to.hfile` | `false` | 默认拆为 recovered.edits；true 直接写 HFile（更复杂，默认关闭） |
| `hbase.hlog.split.skip.errors` | `false` | WAL split 遇到损坏是否跳过；生产保持 false，避免静默丢数据；外部排障才考虑 |
| `hbase.region.archive.recovered.edits` | `false` | 重放成功后默认删除 recovered edits；true 归档保留用于 debug，占空间 |
| `hbase.meta.replica.count`（H1 已见） | `1` | meta 只有一个默认副本时，meta RS 崩溃恢复影响集群；可评估 meta replica 但需配套运维 |
| `hbase.hregion.recovered.edits.ignore.eof` | `false` | Region replay 遇到 EOF 默认 move aside/abort；MasterRegion 打开时显式忽略 EOF（因为其 WAL 不经过 split） |

### 6.2 常用检查

- `hbase shell`：`status 'detailed'` 看 RS 在线/Region 数；`list_regions '表名'`；`zk_dump` 看 `/hbase/master`、`/hbase/rs`、`/hbase/running` 等（H1）；`hbase hbck -details` 检查 `hbase:meta` 与 HDFS Region 一致性（使用前确认版本/权限）。
- HDFS：`hdfs dfs -ls /hbase/WALs` 看在线 WAL、`<crashed-server>-dead`、split 目录；`hdfs dfs -ls -R /hbase/oldWALs` 看已归档 WAL；`hdfs dfs -ls -R /hbase/data/<ns>/<table>/<region>/recovered.edits` 看待重放 edits；`/hbase/MasterData` 或 `d fs -ls /hbase/MasterData` 看 MasterRegion（以实际 root/wal 根为准，WAL 可能在独立 WAL FS）。
- 日志关键词：`Starting ServerCrashProcedure`、`Splitting WALs`、`Acquired split WAL worker`、`Processed ... edits across ... Regions`、`Starting Region Procedure Store`、`Loaded ... in RegionProcedureStore`、`Replaying edits from`、`Applied ... skipped`、`Removed crashed server`、`SplitWALProcedure`、`Procedure ... rollback`。
- Master UI/日志：Procedure 队列、completed/rollback、SCP 状态；`RegionServer` 的 RIT、`OPENING`/`CLOSING`、`SPLITTING`/`MERGING`、`REOPEN`。
- 指标：Procedure 执行耗时/排队、SCP 数量/耗时/失败、WAL split 文件数/字节/耗时、recovered edits 大小、`hbase:meta` 可用性、RIT 数量、MasterRegion WAL sync/flush 延迟、oldWALs 空间。

### 6.3 常见问题与处理

| 现象 | 常见原因 | 处理思路 |
|---|---|---|
| 某 RS 挂后 Region 长时间 RIT / SCP 卡住 | WAL split 未完成（worker 不足、WAL 损坏、HDFS 慢）；meta 不在线导致 SCP yield；Procedure 循环报错；`SplitWALProcedure` 反复重试 | 看 Master 日志 SCP 当前 state、`SplitWALProcedure`/worker 日志、`WALs/<sn>-dead` 是否仍在；确认 `hbase:meta` online；检查 HDFS 健康/worker 数（splitter 默认每 RS 2）；不要反复重启 Master 掩盖 |
| Master 反复切换后 `Master is initializing` | 新主加载 Procedure/MasterRegion 失败；`MasterProcWALs` 迁移异常；旧主未完 Procedure 不兼容；损坏 Procedure；HDFS WAL lease 未恢复 | 看新主日志 `RegionProcedureStore`/`MasterRegion`/`ProcedureExecutor`、是否 `tryMigrate`；旧版本 Procedure 需回到旧版本完成/回滚；检查 HDFS lease/权限；必要时 hbck/人工处理 RIT（谨慎） |
| `hbase:meta` 所在 RS 崩溃，业务 Region 全卡 | SCP meta 分支尚未 split/assign；meta WAL 在死 RS；meta 单副本 | 盯 SCP meta 状态（`SPLIT_META_LOGS`/`ASSIGN_META`）与 `hbase:meta` Region 状态；先恢复 meta 再处理其他 Region；评估 meta replica/元数据拆分（H1/H8） |
| 大量 `recovered.edits` 残留/打开 Region 慢 | recovered edits 很大（WAL 积累多、flush 少）；重放时频繁 flush；Region 打开前 cleanup 失败；`WAL_SPLIT_TO_HFILE`/archive 配置 | 看 WAL 大小与 recovered edits 大小；调 WAL split/Region open 并发需谨慎；检查 HDFS 延迟与 Region 大小；大 Region 的 replay 成本高，必要时预分区限制 Region 大小 |
| 启动时看到旧 `MasterProcWALs` 或报 unsupported procedure | 从 HBase 2.1/旧版升级；旧 WALProcedureStore 中有不支持的 Procedure（如 RecoverMetaProcedure）或损坏 | 升级前让旧主完成所有 Procedure；按日志处理/回滚到旧版本完成再升级；不要手工删旧目录来"绕过"（可能丢 Procedure 状态） |
| RS 挂了又回来造成重复 Region / 双写 | ZK session 过期后旧 RS 实际仍在暂停/GC；它继续尝试服务已被分配的 Region；startcode/旧实例被 Master 拒收 | 依赖 startcode 与 `YouAreDeadException`/SCP 重新分配；排查长 GC、ZK session、网络；`hbase.master.scp.retain.assignment` 不是 fencing 机制 |
| WAL 文件不断在 oldWALs 堆积 | WAL 未被 split/清理；Region 未 flush/恢复慢；日志清理器停止/磁盘不足；replication 延迟 | 检查 `oldWALs` 清理 Chore、SCP/split 完成、Region flush/Compaction、HDFS 空间；replication peer 卡住也会保留 WAL；不要直接 rm WAL（先确认无引用） |
| 怀疑丢数据 | `SKIP_WAL/ASYNC_WAL`（H2）；WAL split 开了 skip errors；`recovered.edits` 被删/重放失败；HDFS 丢副本/表被删 | 检查表/请求 durability、`hbase.hlog.split.skip.errors`、`archive.recovered.edits`；核对 Region seqId/max seq、HDFS 健康；用备份/快照/H5 过程审计，而不是直接重试写入 |

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| ZooKeeper 在 HBase HA 里做什么？ | 选主（`/hbase/master` 临时节点）、备主登记、RS 名单（`/hbase/rs`）、集群状态/meta 位置引导；不做数据/WAL 存储 | `MasterAddressTracker`、`RegionServerTracker`、`ZNodePaths`（H1）；`ServerManager.expireServer` |
| Master 挂了怎么办？ | 备主抢节点；新主打开 MasterRegion（回放死主 WAL）→ RegionProcedureStore.load → ProcedureExecutor 恢复状态/锁并继续或回滚 → 启动 worker | `MasterRegion.replayWALs`、`RegionProcedureStore.load`、`ProcedureExecutor.init/loadProcedures`、`HMaster.createProcedureExecutor` |
| 2.6.7 Procedure 存在哪？和旧版本差在哪？ | 存在 MasterRegion 的 `master:store` `proc:d` 列（`MasterData` 目录 + MasterRegion WAL）；旧版是 `WALProcedureStore/MasterProcWALs`；存在旧目录会自动迁移 | `MasterRegionFactory`、`RegionProcedureStore`、`RegionProcedureStore.tryMigrate` |
| Procedure 执行语义是什么？ | At-Least-Once：状态持久化、重启重放/回滚；`rollback` 可多次执行；`updateStoreOnExec` 持久化 insert/update/delete | `ProcedureExecutor.executeProcedure/updateStoreOnExec`、`Procedure` 状态文档 |
| RS 崩溃怎么触发恢复？ | `/hbase/rs` 临时节点消失 → `ServerManager.expireServer` → `AssignmentManager.submitServerCrash` → `ServerCrashProcedure` | `ServerManager.expireServer`、`ServerCrashProcedure` |
| WAL split 怎么工作？ | SCP 为每个 WAL 建 `SplitWALProcedure`；派到活 RS 执行 `SplitWALCallable` → `SplitLogWorker.splitLog` → `WALSplitter`；按 region/seqId 写 recovered.edits；成功后 archive 原 WAL | `SplitWALManager`、`SplitWALProcedure`、`SplitWALRemoteProcedure`、`SplitWALCallable`、`WALSplitter` |
| 为什么 SCP 要分 meta 优先？ | 其他 Region 操作依赖 `hbase:meta`；死 RS 带 meta 时先 split meta WAL、assign meta；普通 SCP 在 meta 不在线时 suspend | `ServerCrashProcedure` 的 meta 分支与 `waitMetaLoaded` |
| recovered edits 怎么重放？ | Region 打开时 `replayRecoveredEditsIfAny` 读 recovered.edits，按 `seqId > store maxSeqId` 过滤，设置 sequenceId 写 MemStore，按 flush 阈值刷盘，最后删/归档 recovered edits 并推进 MVCC | `HRegion.initializeRegionInternals`、`replayRecoveredEdits`、`WALSplitUtil` |
| 会不会重复写/丢写？ | WAL split 只保留未 flush 的 seqId；Region replay 再次按 store maxSeqId 过滤；WAL sync/durability 决定已 ACK 的边界（H2）；At-Least-Once Procedure 需要幂等 | `WALSplitter`、`HRegion.replayRecoveredEdits`、H2 的 `doWALAppend/sync` |

---

## 八、写在最后

HBase HA 的两条线可以背成一句：**控制面用 ZK 临时节点选主/发现 RS，恢复状态用 HDFS 上的 MasterRegion（`master:store` 的 `proc:d`）和 ProcedureExecutor 的 At-Least-Once 状态机；数据面 RS 崩溃后由 `ServerCrashProcedure` 按"meta 优先 → WAL split（SplitWALProcedure 派活 RS，WALSplitter 生成 recovered.edits）→ Region 重新分配 → 打开 Region 时重放 recovered edits"恢复。** 记住三个"不是"：ZK 不是恢复日志；WAL split 默认不是 ZK 协调；split 出来的不是 HFile，而是按 Region/seqId 的 recovered edits。

下一篇 **H6 · MVCC 与并发读写：版本链、读不阻塞写与 flush 同步点**，从 `MultiVersionConcurrencyControl` 的 `WriteEntry`/`readPoint` 开始，解释 H2 写入路径里的 `mvcc.begin/completeAndWait`、H3 里 `StoreFileScanner` 的 `skipKVsNewerThanReadpoint`、以及 MemStore snapshot/flush 如何与 MVCC 协作。

> **本文校验**：HBase 2.6.7（`rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）；代码片段均来自对应源码文件（节选），默认值来自 `hbase-default.xml`、`HConstants`、`MasterProcedureConstants`、`MasterRegionFactory`、`ProcedureExecutor` 等；"Master Procedure Store 为 RegionProcedureStore"与"默认 Procedure V2 WAL split"均以 2.6.7 源码为准。
