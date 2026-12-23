# ZooKeeper 源码深挖 ④/7 · Zab 协议：崩溃恢复后的一致性

**Zab（ZooKeeper Atomic Broadcast）用"一个 epoch 一个 leader + 多数派持久化"把写变成全序广播。ZXID = `epoch << 32 | counter`（`ZxidUtils`）；新 leader 上任从 `(newEpoch<<32)` 开始编 counter。广播模式：leader `propose` 发 `PROPOSAL(zxid, txn)` → follower 先把事务写 txn log、fsync 后才由 `SendAckRequestProcessor` 回 `ACK(zxid)` → leader `processAck → tryToCommit` 用 `SyncedLearnerTracker.hasAllQuorums`（投票成员过半数）判定，按 zxid 顺序 `commit(zxid)` 向 followers 发 `COMMIT`、给 observers 发 `INFORM`，同时交 `CommitProcessor` 本地应用 → follower 收到 `COMMIT` 用 `FollowerZooKeeperServer.commit(zxid)` 核对 `pendingTxns` 队首，交 `CommitProcessor → FinalRequestProcessor` 应用到 `DataTree`。恢复模式：选举（Z5）选 zxid 最大的候选后，新 leader `getEpochToPropose` 与参与者凑够 quorum 提升 epoch；`LearnerHandler` 比较 follower 的 lastZxid 决定 `DIFF`/`TRUNC`/`SNAP`，follower `syncWithLeader` 追平并落盘后回 `NEWLEADER` ACK；leader `waitForNewLeaderAck` 凑够 quorum 才 `startZkServer`；再发 `UPTODATE` 才回到广播模式。旧 epoch 末尾未提交的事务（overhang）若在新 leader 历史里会被恢复同步补齐，多出来的 follower 尾巴被 `TRUNC` 截掉；已 `COMMIT` 的事务不会丢。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 ZooKeeper 子系列第 4 篇（核心篇）。Z2 讲 ZNode 的创建，Z3 讲 Watcher 通知，Z4 讲**写请求在服务端怎么获得顺序、怎么在崩溃后不丢不重**：Zab 广播模式、恢复模式、ZXID、overhang、`Leader`/`LearnerHandler`/`Learner`/`FollowerZooKeeperServer` 的交互、以及 `CommitProcessor`/`SyncRequestProcessor` 如何保证"先落盘再 ACK、按 zxid 顺序应用"。
>
> **源码版本**：ZooKeeper **3.9.7**（tag `release-3.9.7`，commit `0cc8919035e246f6a6e3ebb4ef1df15c4243bce7`）。涉及 `server/quorum/Leader.java`、`LearnerHandler.java`、`Learner.java`、`Follower.java`、`FollowerZooKeeperServer.java`、`LeaderZooKeeperServer.java`、`ProposalRequestProcessor.java`、`SendAckRequestProcessor.java`、`FollowerRequestProcessor.java`、`SyncedLearnerTracker.java`、`server/CommitProcessor.java`、`server/SyncRequestProcessor.java`、`server/ZooKeeperServer.java`、`server/ZKDatabase.java`、`server/persistence/FileTxnSnapLog.java`、`server/util/ZxidUtils.java`、`server/quorum/QuorumPeer.java`、`server/quorum/QuorumPeerConfig.java`、`zookeeper.jute` 等。
>
> **注意**：3.9.7 中 `QuorumPeer.ZabState` 为 `ELECTION → DISCOVERY → SYNCHRONIZATION → BROADCAST`，`SyncMode` 为 `NONE/DIFF/SNAP/TRUNC`（`QuorumPeer.java`）；`electionAlg` 只接受 3（Z5 讲 FastLeaderElection）；`tickTime` 默认 3000ms、`initLimit/syncLimit` 没有默认值且必须显式配置（Z1 已核对）。网络/进程故障模型是 crash-recovery，不含拜占庭容错。

---

## 一、先说人话：一次写，何时算"已提交"

| 阶段 | 谁做什么 | 关键源码/包 |
|---|---|---|
| 1. 分配 zxid | leader 的 `PrepRequestProcessor` 后，`ProposalRequestProcessor` 调 `leader.propose(request)` | `Leader.propose`：`QuorumPacket(PROPOSAL, request.zxid, data, null)` |
| 2. 复制 | leader 发 `PROPOSAL`；本地同时进 `SyncRequestProcessor` 落盘并自 ACK | `Leader.sendPacket`、`AckRequestProcessor` |
| 3. follower 落盘并 ACK | 收到 `PROPOSAL` → `fzk.logRequest` → `SyncRequestProcessor` 写 txn log + flush → `SendAckRequestProcessor` 发 `ACK(zxid)` | `Follower.processPacket` |
| 4. 判定提交 | leader `processAck` 记票；`tryToCommit` 要求 `hasAllQuorums()` 且前序已提交 | `SyncedLearnerTracker`、`Leader.tryToCommit` |
| 5. 广播 COMMIT | leader 发 `COMMIT` 给 followers、`INFORM` 给 observers，并本地 `commitProcessor.commit(request)` | `Leader.commit/inform` |
| 6. 应用 | follower 收到 `COMMIT`：`fzk.commit(zxid)` 核对 `pendingTxns` 队首，交 `CommitProcessor → FinalRequestProcessor` | `FollowerZooKeeperServer.commit` |

- **提交≠本机立即生效**：leader 凑够多数派持久化后广播 `COMMIT` 并交 `CommitProcessor`；follower 收到 `COMMIT` 才应用；但 `COMMIT` 发出后不会因换主丢失
- **写全走 leader**：`FollowerRequestProcessor` 把写请求用 `Learner.request`（`REQUEST, zxid=-1`）转给 leader，等广播 `PROPOSAL/COMMIT` 后本地应用；读可本地返回
- **observer** 不参与 ACK 与 quorum，只收 `INFORM`，可能滞后但能扩读（Z1/Z3）
- **恢复**：`LearnerHandler.syncFollower` 选 `DIFF/TRUNC/SNAP`，`NEWLEADER`/`UPTODATE` 屏障后全体对齐同一前缀才开始新写

---

## 二、背景：为什么需要 Zab，而不是普通主从复制

- **全序状态机复制**：每个写事务（create/setData/delete/session 过期等）必须在所有服务端按同一 zxid 顺序应用，顺序不同则 `DataTree`、临时节点、Watcher 事件都会分叉
- **单 leader 的崩溃窗口**：leader 已提议但未提交、部分 follower 已落盘 ACK、旧 leader 被分区仍自认 leader——必须保证"已提交不丢、未提交不分叉"
- **多数派 quorum（2n+1 容忍 n 台）**：提交需投票成员多数持久化；新 leader 也由多数选出，两个多数派必相交，故新 leader 阵营至少一人见过已提交 zxid；配合"选 zxid 最大者"（Z5）不丢已提交
- **epoch 栅栏**：高 32 位即 epoch；新 leader 提升 epoch 并让多数派确认后才提议；旧 epoch 包不会被新 epoch 接受
- **overhang**：旧 leader 未提交、但部分 follower 已落盘的尾巴；新 leader 自己也有则随恢复同步变成历史的一部分，没有则用 `TRUNC` 把 follower 尾巴截掉；恢复后所有节点前缀一致
- **读本地、写 quorum**：读可本地 follower/observer 返回（Z1）；写受 leader 单点定序 + fsync + 多数派 RTT 限制；快照 `snapCount` 默认 100000 条，避免每次全量快照
- **crash-recovery 模型**：不假设拜占庭；只处理崩溃/断连/延迟/磁盘尾部丢失。发生不可解释的 zxid 错位（`UNMATCHED_TXN_COMMIT`）时进程直接退出，不带着错位状态继续服务

---

## 三、核心数据结构与源码

![Zab：广播与崩溃恢复](04-Zab协议与崩溃恢复-figs/fig1-zab-flow.png)

### 3.1 ZXID、QuorumPacket 与协议状态

```java
// zookeeper-server/src/main/java/org/apache/zookeeper/server/util/ZxidUtils.java（节选）
public class ZxidUtils {
    public static long getEpochFromZxid(long zxid) { return zxid >> 32L; }
    public static long getCounterFromZxid(long zxid) { return zxid & 0xffffffffL; }
    public static long makeZxid(long epoch, long counter) {
        return (epoch << 32L) | (counter & 0xffffffffL);
    }
    public static String zxidToString(long zxid) { return Long.toHexString(zxid); }
}
```

```text
# zookeeper-jute/src/main/resources/zookeeper.jute（模块 QuorumPacket 节选）
module org.apache.zookeeper.server.quorum {
    class QuorumPacket {
        int type;       // Request, Ack, Commit, Ping
        long zxid;
        buffer data;    // Only significant when type is request
        vector<org.apache.zookeeper.data.Id> authinfo;
    }
}
```

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/Leader.java（包类型常量节选）
    static final int DIFF = 13;
    static final int TRUNC = 14;
    static final int SNAP = 15;
    static final int OBSERVERINFO = 16;
    static final int NEWLEADER = 10;
    static final int FOLLOWERINFO = 11;
    static final int UPTODATE = 12;
    public static final int LEADERINFO = 17;
    public static final int ACKEPOCH = 18;
    static final int REQUEST = 1;
    public static final int PROPOSAL = 2;
    static final int ACK = 3;
    static final int COMMIT = 4;
    static final int PING = 5;
    static final int REVALIDATE = 6;
    static final int SYNC = 7;
    static final int INFORM = 8;
    static final int COMMITANDACTIVATE = 9;
    static final int INFORMANDACTIVATE = 19;
```

- **ZXID 排序**：先比 epoch（高 32 位），再比 counter（低 32 位）；换届不依赖旧 counter 连续
- **counter 从 0 开始**：leader 上任 `setZxid(makeZxid(epoch, 0))`；低 32 位为 0 的控制包 `processAck` 会忽略
- **rollover**：`propose` 见低 32 位全 `0xffffffff` 就强制重选（`XidRolloverException`+shutdown）；`zookeeper.testingonly.initialZxid` 仅测试
- **状态**：`QuorumPeer.ZabState`：`ELECTION→DISCOVERY→SYNCHRONIZATION→BROADCAST`；`SyncMode`：`NONE/DIFF/SNAP/TRUNC`

### 3.2 广播模式（一）：leader 提议、收集 ACK、按序提交

```java
// Leader.java（propose 节选）
    public Proposal propose(Request request) throws XidRolloverException {
        if ((request.zxid & 0xffffffffL) == 0xffffffffL) {
            String msg = "zxid lower 32 bits have rolled over, forcing re-election, and therefore new epoch start";
            shutdown(msg);
            throw new XidRolloverException(msg);
        }
        byte[] data = request.getSerializeData();
        QuorumPacket pp = new QuorumPacket(Leader.PROPOSAL, request.zxid, data, null);
        Proposal p = new Proposal(request, pp);
        synchronized (this) {
            p.addQuorumVerifier(self.getQuorumVerifier());
            ...
            lastProposed = p.packet.getZxid();
            outstandingProposals.put(lastProposed, p);
            sendPacket(pp);
        }
        ServerMetrics.getMetrics().PROPOSAL_COUNT.add(1);
        return p;
    }
```

```java
// Leader.java（processAck / tryToCommit 节选）
    public synchronized void processAck(long sid, long zxid, SocketAddress followerAddr) {
        if (!allowedToCommit) { return; }
        if ((zxid & 0xffffffffL) == 0) { return; }
        if (outstandingProposals.size() == 0) { return; }
        if (lastCommitted >= zxid) { return; }
        Proposal p = outstandingProposals.get(zxid);
        if (p == null) { return; }
        p.addAck(sid);
        boolean hasCommitted = tryToCommit(p, zxid, followerAddr);
        ...
    }

    public synchronized boolean tryToCommit(Proposal p, long zxid, SocketAddress followerAddr) {
        // make sure that ops are committed in order
        if (outstandingProposals.containsKey(zxid - 1)) {
            return false;
        }
        // a proposal must be accepted by a quorum
        if (!p.hasAllQuorums()) {
            return false;
        }
        outstandingProposals.remove(zxid);
        if (p.request != null) {
            toBeApplied.add(p);
        }
        if (p.request.getHdr().getType() == OpCode.reconfig) {
            ...
            commitAndActivate(zxid, designatedLeader);
            informAndActivate(p, designatedLeader);
        } else {
            p.request.logLatency(ServerMetrics.getMetrics().QUORUM_ACK_LATENCY);
            commit(zxid);
            inform(p);
        }
        zk.commitProcessor.commit(p.request);
        ...
        return true;
    }
```

```java
// Leader.java（commit / inform / sendPacket 节选）
    public void commit(long zxid) {
        synchronized (this) {
            lastCommitted = zxid;
        }
        QuorumPacket qp = new QuorumPacket(Leader.COMMIT, zxid, null, null);
        sendPacket(qp);
        ServerMetrics.getMetrics().COMMIT_COUNT.add(1);
    }

    public void inform(Proposal proposal) {
        QuorumPacket qp = new QuorumPacket(Leader.INFORM, proposal.request.zxid, proposal.packet.getData(), null);
        sendObserverPacket(qp);
    }

    void sendPacket(QuorumPacket qp) {
        synchronized (forwardingFollowers) {
            for (LearnerHandler f : forwardingFollowers) {
                f.queuePacket(qp);
            }
        }
    }
```

```java
// SyncedLearnerTracker.java（节选）
    public boolean hasAllQuorums() {
        for (QuorumVerifierAcksetPair qvAckset : qvAcksetPairs) {
            if (!qvAckset.getQuorumVerifier().containsQuorum(qvAckset.getAckset())) {
                return false;
            }
        }
        return true;
    }
```

- **PROPOSAL 自带完整事务**：`request.getSerializeData()` 是 `QuorumPacket.data`，follower 解码为 `TxnHeader + Record`；leader 的 `Proposal` 同时挂 `qvAcksetPairs`（用于 reconfig 时“旧配置多数 + 新配置多数”都满足才提交）
- **按序提交**：`tryToCommit` 先看 `outstandingProposals.containsKey(zxid - 1)`——前一个 zxid 还没提交就不提交后面的；`outstandingProposals` 是 `ConcurrentHashMap`，`toBeApplied` 是 `ConcurrentLinkedQueue`（供 `ToBeAppliedRequestProcessor` 与 follower 追赶）
- **ack 来源**：`LearnerHandler` 收到 follower 的 `ACK` 调 `leader.processAck(sid, zxid, addr)`；leader 自己的 `AckRequestProcessor` 也会 `processAck` 记上自己。只有投票成员进入 `qvAckset`（`SyncedLearnerTracker.addAck` 只加 `VotingMembers`），observer 的 ACK 不算
- **`Leader.propose` 发往 `forwardingFollowers`**：`sendPacket` 只发给已同步完成、正在转发事务的 follower（`LearnerHandler` 同步结束加入该集合）；新接入还没追平的 learner 不参与正常广播
- **热点在 leader**：`propose`、`processAck`、`tryToCommit` 都在 `synchronized(this)` 下操作 `outstandingProposals/lastProposed`，所有写在这个单点排队

### 3.3 广播模式（二）：follower 落盘后 ACK，COMMIT 后按序应用

```java
// Follower.java（processPacket 节选）
        case Leader.PROPOSAL:
            TxnLogEntry logEntry = SerializeUtils.deserializeTxn(qp.getData());
            TxnHeader hdr = logEntry.getHeader();
            ...
            lastQueued = hdr.getZxid();
            ...
            fzk.logRequest(logEntry.toRequest());
            break;
        case Leader.COMMIT:
            fzk.commit(qp.getZxid());
            break;
```

```java
// FollowerZooKeeperServer.java（logRequest / commit 节选）
    public void logRequest(Request request) {
        if ((request.zxid & 0xffffffffL) != 0) {
            pendingTxns.add(request);
        }
        syncProcessor.processRequest(request);
    }

    public void commit(long zxid) {
        if (pendingTxns.size() == 0) {
            LOG.warn("Committing " + Long.toHexString(zxid) + " without seeing txn");
            return;
        }
        long firstElementZxid = pendingTxns.element().zxid;
        if (firstElementZxid != zxid) {
            LOG.error("Committing zxid 0x" + Long.toHexString(zxid)
                      + " but next pending txn 0x" + Long.toHexString(firstElementZxid));
            ServiceUtils.requestSystemExit(ExitCode.UNMATCHED_TXN_COMMIT.getValue());
        }
        Request request = pendingTxns.remove();
        request.logLatency(ServerMetrics.getMetrics().COMMIT_PROPAGATION_LATENCY);
        commitProcessor.commit(request);
    }
```

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/SendAckRequestProcessor.java（节选）
    public void processRequest(Request si) {
        if (si.type != OpCode.sync) {
            QuorumPacket qp = new QuorumPacket(Leader.ACK, si.getHdr().getZxid(), null, null);
            si.logLatency(ServerMetrics.getMetrics().PROPOSAL_ACK_CREATION_LATENCY);
            learner.writePacket(qp, false);
        }
    }

    public void flush() throws IOException {
        learner.writePacket(null, true);
    }
```

- **`pendingTxns` FIFO + 队首校验**：每条真实事务（低 32 位非 0）入队；`COMMIT` 取队首，zxid 不等则 `SystemExit(UNMATCHED_TXN_COMMIT)`——宁可退出也不应用错位事务
- **ACK 在 fsync 之后**：`syncProcessor = new SyncRequestProcessor(this, new SendAckRequestProcessor(getFollower()))`；先批量 append + flush（fsync），再由 `SendAckRequestProcessor` 发 `ACK`；`flush()` 会刷网络缓冲
- **应用/转发**：`fzk.commit(zxid)` 把队首交 `commitProcessor`（保 session 顺序 + zxid 提交顺序）→ `FinalRequestProcessor` 应用 `DataTree`；写请求由 `FollowerRequestProcessor → Learner.request` 转发 leader（`createSession/closeSession` 非本地会话也走广播）

### 3.4 提交屏障：CommitProcessor 与 leader 应用

```java
// server/src/main/java/org/apache/zookeeper/server/CommitProcessor.java（节选）
    protected boolean needCommit(Request request) {
        switch (request.type) {
        case OpCode.create:
        case OpCode.create2:
        case OpCode.createTTL:
        case OpCode.createContainer:
        case OpCode.delete:
        case OpCode.deleteContainer:
        case OpCode.setData:
        case OpCode.multi:
        case OpCode.createSession:
        case OpCode.closeSession:
            return true;
        default:
            return false;
        }
    }

    public void commit(Request request) {
        if (stopped || request == null) { return; }
        request.commitRecvTime = Time.currentElapsedTime();
        ServerMetrics.getMetrics().COMMITS_QUEUED.add(1);
        committedRequests.add(request);
        wakeup();
    }
```

- **CommitProcessor 职责**：读请求可放行；写请求（`needCommit=true`）按 session 挂在 `pendingRequests`，等 `commit(request)` 到达才放行；`committedRequests` 保证写按 zxid 顺序进下游；原因即 Z1 读边界，不能让读越过未提交/未应用的写
- **leader 链**：`LeaderRequestProcessor → PrepRequestProcessor → ProposalRequestProcessor → CommitProcessor → ToBeAppliedRequestProcessor → FinalRequestProcessor`；`tryToCommit` 调 `commitProcessor.commit(p.request)` 并把 `p` 入 `toBeApplied`，`ToBeAppliedRequestProcessor` 在下游处理完后移除
- **leader 自落盘**：`ProposalRequestProcessor` 内建 `SyncRequestProcessor(zks, new AckRequestProcessor(leader))`；先 `propose` 再 `syncProcessor.processRequest` 落本地日志，flush 后 `AckRequestProcessor` 给 leader 记票
- **唯一提交源**：follower 只有收到 leader `COMMIT` 才 `commitProcessor.commit`，不会凭 `PROPOSAL` 自行应用

### 3.5 恢复模式（一）：新 epoch、握手与 NEWLEADER 提交屏障

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/Leader.java（getEpochToPropose 节选）
    public long getEpochToPropose(long sid, long lastAcceptedEpoch) throws InterruptedException, IOException {
        synchronized (connectingFollowers) {
            if (!waitingForNewEpoch) {
                return epoch;
            }
            if (lastAcceptedEpoch >= epoch) {
                epoch = lastAcceptedEpoch + 1;
            }
            if (isParticipant(sid)) {
                connectingFollowers.add(sid);
            }
            QuorumVerifier verifier = self.getQuorumVerifier();
            if (connectingFollowers.contains(self.getMyId()) && verifier.containsQuorum(connectingFollowers)) {
                waitingForNewEpoch = false;
                self.setAcceptedEpoch(epoch);
                connectingFollowers.notifyAll();
            } else {
                ...
                if (waitingForNewEpoch) {
                    throw new InterruptedException("Timeout while waiting for epoch from quorum");
                }
            }
            return epoch;
        }
    }
```

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/Learner.java（registerWithLeader 节选）
        long lastLoggedZxid = self.getLastLoggedZxid();
        QuorumPacket qp = new QuorumPacket();
        qp.setType(pktType);                       // FOLLOWERINFO / OBSERVERINFO
        qp.setZxid(ZxidUtils.makeZxid(self.getAcceptedEpoch(), 0));
        // data: LearnerInfo(sid, protocolVersion, configVersion)
        writePacket(qp, true);
        readPacket(qp);
        final long newEpoch = ZxidUtils.getEpochFromZxid(qp.getZxid());
        if (qp.getType() == Leader.LEADERINFO) {
            ...
            QuorumPacket ackNewEpoch = new QuorumPacket(Leader.ACKEPOCH, lastLoggedZxid, epochBytes, null);
            writePacket(ackNewEpoch, true);
            return ZxidUtils.makeZxid(newEpoch, 0);
        }
```

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/LearnerHandler.java（run 节选）
            // 1) 收 FOLLOWERINFO/OBSERVERINFO → 2) 发 LEADERINFO(epoch) 收 ACKEPOCH
            long newEpoch = learnerMaster.getEpochToPropose(this.getSid(), lastAcceptedEpoch);
            long newLeaderZxid = ZxidUtils.makeZxid(newEpoch, 0);
            ...
            // 3) 比较 peerLastZxid，决定 DIFF/SNAP/TRUNC 并排队 PROPOSAL/COMMIT
            boolean needSnap = syncFollower(peerLastZxid, learnerMaster);
            if (needSnap) {
                zxidToSend = db.getDataTreeLastProcessedZxid();
                oa.writeRecord(new QuorumPacket(Leader.SNAP, zxidToSend, null, null), "packet");
                ...
            } else {
                ...
            }
            // 4) 发 NEWLEADER，等 follower 的 ACK（NEWLEADER-ACK）
            QuorumPacket newLeaderQP = new QuorumPacket(Leader.NEWLEADER, newLeaderZxid, ...);
            ...
            qp = new QuorumPacket();
            ia.readRecord(qp, "packet");
            if (qp.getType() != Leader.ACK) { ... return; }
            learnerMaster.waitForNewLeaderAck(getSid(), qp.getZxid());
            ...
            learnerMaster.waitForStartup();
            // 5) 所有人就绪后发 UPTODATE
            queuedPackets.add(new QuorumPacket(Leader.UPTODATE, -1, null, null));
```

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/Learner.java（syncWithLeader NEWLEADER 分支节选）
                case Leader.NEWLEADER:
                    ...
                    writeToTxnLog = true;
                    // 先把已 COMMIT 的 packets 持久化，再回 ACK
                    while (!packetsCommitted.isEmpty()) {
                        long zxid = packetsCommitted.removeFirst();
                        ...
                    }
                    self.setCurrentEpoch(newEpoch);
                    sock.setSoTimeout(self.tickTime * self.syncLimit);
                    self.setSyncMode(QuorumPeer.SyncMode.NONE);
                    writePacket(new QuorumPacket(Leader.ACK, newLeaderZxid, null, null), true);
                    break;
```

- **epoch 双保险**：选举（Z5）按 `(epoch,zxid)` 选 leader 后，`getEpochToPropose` 还要求参与者 quorum 上报 `lastAcceptedEpoch`，取 `max+1` 为 epoch；`registerWithLeader` 收到 `LEADERINFO` 的更高 epoch 才回 `ACKEPOCH`，已接受同 epoch 回 `-1`（不计 ack）
- **两级确认**：`waitForEpochAck` 统计 `StateSummary` 不比 leader 新且 `lastZxid != -1` 的投票者 quorum；`waitForNewLeaderAck` 统计 `NEWLEADER` ACK quorum 后才 `startZkServer()`、改 `ZabState`
- **屏障顺序**：先 DIFF/SNAP/TRUNC 同步 → `NEWLEADER` → follower 先持久化已提交事务再回 ACK → leader 等 quorum 并 `startZkServer` → 发 `UPTODATE` → follower 退出同步循环进入正常收发
- **startZkServer**：`lastCommitted = zk.getZxid()`、`zk.startup()`、`setlastProcessedZxid(zk.getZxid())`，在多数派同步后启动服务；epoch/`NEWLEADER` 等待超时 `initLimit*tickTime`（默认 3000ms，`initLimit` 无默认必须配置），超时 shutdown/重选

### 3.6 恢复模式（二）：DIFF / TRUNC / SNAP 怎么选

```java
// LearnerHandler.java（syncFollower 节选）
            if (peerLastZxid == lastProcessedZxid) {
                // same zxid - no DIFF/SNAP needed
            } else if (peerLastZxid > maxCommittedLog) {
                // Newer than committedLog: queue TRUNC to maxCommittedLog
                queueOpPacket(Leader.TRUNC, maxCommittedLog);
                needSnap = false;
                needOpPacket = false;
            } else if ((maxCommittedLog >= peerLastZxid) && (minCommittedLog <= peerLastZxid)) {
                // follower within committedLog range: send committed proposals
                Iterator<Proposal> itr = db.getCommittedLog().iterator();
                queueCommittedProposals(itr, peerLastZxid, null, maxCommittedLog);
                needSnap = false;
            } else if (peerLastZxid < minCommittedLog && txnLogSyncEnabled) {
                // use txnlog + committedLog; fallback to snapshot if gap
                ...
            } else {
                needSnap = true;
            }
```

```java
// server/src/main/java/org/apache/zookeeper/server/persistence/FileTxnSnapLog.java（restore / replay 节选）
    public long restore(DataTree dt, Map<Long, Integer> sessions, PlayBackListener listener) throws IOException {
        long deserializeResult = snapLog.deserialize(dt, sessions);
        ...
        RestoreFinalizer finalizer = () -> {
            long highestZxid = fastForwardFromEdits(dt, sessions, listener);
            ...
            return highestZxid;
        };
        ...
        return finalizer.run();
    }

    public long fastForwardFromEdits(DataTree dt, Map<Long, Integer> sessions, PlayBackListener listener) throws IOException {
        TxnIterator itr = txnLog.read(dt.lastProcessedZxid + 1);
        long highestZxid = dt.lastProcessedZxid;
        ...
        while (true) {
            hdr = itr.getHeader();
            if (hdr == null) { return dt.lastProcessedZxid; }
            ...
            processTransaction(hdr, dt, sessions, itr.getTxn());
            listener.onTxnLoaded(hdr, itr.getTxn(), itr.getDigest());
            if (!itr.next()) { break; }
        }
        return highestZxid;
    }
```

- **DIFF**：follower 落后不多且在 leader 内存 `committedLog` 保留窗口内（`minCommittedLog ≤ peerLastZxid ≤ maxCommittedLog`），从 `committedLog` 取 `(peerLastZxid, max]` 的已提交 proposal 补发；落后 `minCommittedLog` 之前时可拼 txn log + committedLog（有 gap 则回退 SNAP）
- **TRUNC**：`peerLastZxid > maxCommittedLog`（follower 有 leader 没有的尾巴）→ 发 `TRUNC(maxCommittedLog)`；`Learner` 收到后 `setSyncMode(TRUNC)`、`zk.getZKDatabase().truncateLog(zxid)`，失败则 `QUORUM_PACKET_ERROR` 退出
- **SNAP**：太旧/断层/gap 时发 `SNAP`（以 `db.getDataTreeLastProcessedZxid()` 为 zxid），follower 反序列化快照重建 `DataTree` 并 `takeSnapshot`；`LearnerHandler` 有 `syncThrottler` 控制并发同步
- **overhang 落点**：新 leader `Leader.lead → zk.loadData()` 回放其 txn log（`fastForwardFromEdits` + `onTxnLoaded` 入 `committedLog`）；它携带的旧 epoch 尾巴随之成为历史、同步给 follower；follower 才有的尾巴被 `TRUNC`。恢复后所有节点前缀一致（prefix），`committedLog` 是内存最近一段已提交 proposal（`addCommittedProposal` 维护 min/max，超 `commitLogCount` 丢头部）

### 3.7 磁盘持久化：SyncRequestProcessor 的"先 fsync 再 ACK"

```java
// server/src/main/java/org/apache/zookeeper/server/SyncRequestProcessor.java（run / flush 节选）
            while (true) {
                Request si = queuedRequests.poll(pollTime, TimeUnit.MILLISECONDS);
                if (si == null) {
                    flush();
                    si = queuedRequests.take();
                }
                ...
                boolean done = false;
                ...
                if (!si.isThrottled() && zks.getZKDatabase().append(si)) {
                    if (shouldSnapshot()) {
                        ...
                        zks.getZKDatabase().rollLog();
                    }
                }
                ...
                flush();
                ...
            }

    private boolean shouldSnapshot() {
        int logCount = zks.getZKDatabase().getTxnCount();
        long logSize = zks.getZKDatabase().getTxnSize();
        return (logCount > (snapCount / 2 + randRoll))
               || (snapSizeInBytes > 0 && logSize > (snapSizeInBytes / 2 + randSize));
    }
```

- **先 fsync 再 ACK**：`append(si)` → `flush()`（`FileTxnLog` 提交 fsync）→ `nextProcessor`（follower=`SendAckRequestProcessor`，leader=`AckRequestProcessor`）才 ACK；“多数派已 ACK”=“多数派已持久化”
- **group commit**：`SyncRequestProcessor` 按队列批处理；`zookeeper.flushDelay` 默认 0（不额外等待）、`zookeeper.maxBatchSize` 默认 1000；flush 时多个 pending 请求一起刷盘，下游 flush 再刷网络
- **快照**：`snapCount` 默认 **100000**（最小 2）；`logCount > snapCount/2 + randRoll` 时 roll log/触发快照；随机化避免全员同时快照（Z7）
- **启动与 NEWLEADER 落盘**：`loadData()` 若 DB 已初始化取 `getDataTreeLastProcessedZxid()`，否则 `loadDataBase → snapLog.restore`（snapshot + txn log replay）；`restore` 空库有 `autoCreateDB/trustEmptySnapshot` 保护；follower 在 `NEWLEADER` 前持久化 `packetsCommitted` 再回 ACK（ZOOKEEPER-3911 注释），避免 ACK 后宕机造成“leader 以为已同步”

---

## 四、关键流程与故障场景

### 4.1 正常写：从客户端到多数派落盘、COMMIT、应用

```
client write → follower FollowerRequestProcessor → Learner.request → REQUEST → leader LearnerHandler
  → PrepRequestProcessor 定 zxid → ProposalRequestProcessor
       ├─ Leader.propose → PROPOSAL(zxid, txn) → forwardingFollowers
       └─ SyncRequestProcessor 落 leader 本地 txn log → AckRequestProcessor → leader.processAck(self)
follower 收到 PROPOSAL：
  Follower.processPacket → fzk.logRequest → SyncRequestProcessor append+fsync
      → SendAckRequestProcessor → ACK(zxid) → leader
leader：
  LearnerHandler 读 ACK → leader.processAck(sid, zxid) → tryToCommit（前序已提交 + hasAllQuorums）
  → commit(zxid) 发 COMMIT（observer 收 INFORM）→ commitProcessor.commit → ToBeApplied → FinalRequestProcessor → DataTree
follower 收到 COMMIT：
  fzk.commit(zxid) 校验 pendingTxns 队首 == zxid → commitProcessor.commit → FinalRequestProcessor → DataTree
observer：
  收 INFORM(zxid, data) 直接应用（不 ACK、可能滞后）
```

### 4.2 崩溃点分析

| 崩溃点 | 现状 | 恢复结果 |
|---|---|---|
| 无 follower 落盘/未达 quorum | 仅 leader 或少数 follower 有 PROPOSAL | 不提交；新 leader 无它则丢弃，有它则随恢复同步（overhang 被带入） |
| 多数派 ACK 后、发 COMMIT 前 | quorum 已持久化 PROPOSAL，无人收 COMMIT、客户端无响应 | 新 leader 选 zxid 最大者必含该 zxid → DIFF/SNAP 补齐，成为新历史一部分 |
| 已发 COMMIT 后 | 多数已持有/应用，部分未收 COMMIT | 新 leader 含它；未应用者经 DIFF+COMMIT 补齐；已应用者不回退 |
| follower 落盘 ACK 后、COMMIT 前崩溃 | follower txn log 有 PROPOSAL 无 COMMIT | 重启后 `peerLastZxid` 可能领先 → 被 `TRUNC`（新主没有）或 DIFF（新主有） |
| follower 落后超过保留窗口 | 本地 zxid 很旧 | `SNAP` 重建 DataTree，再追平 |
| 旧 leader 被分区 | 少数派，无法凑 quorum | 新 epoch 由多数选出；旧 epoch 包被拒；修复后旧主被 TRUNC/SNAP 对齐 |

- **已提交不丢**：提交=`hasAllQuorums`；新 leader 由多数派出，两多数派相交 → 至少一人含已提交 zxid；选 zxid 最大 → 新 leader 不比它小；再经 epoch/NEWLEADER 两个 quorum 屏障与 DIFF/SNAP 同步，全体拥有该前缀
- **读可能旧**：follower 收到 COMMIT 才应用；需要读己写用 `sync` 或连 leader
- **同步期间不接待新写**：leader 在 `startZkServer` 前不开放；follower 在 `UPTODATE` 前不进入常规 `processPacket`；同步事务按 `packetsNotLogged/packetsCommitted` 队列处理，`NEWLEADER` 前落盘
- **observer**：`OBSERVERINFO` 注册后归 `observingLearners`，不进 `forwardingFollowers`、不参与 quorum，只收 INFORM

---

## 五、设计取舍

- **先落盘再 ACK vs 延迟**：提交=多数派持久化，每次写等最慢多数派 fsync+RTT；`SyncRequestProcessor` 批量/group commit 摊薄但增 tail latency；`zookeeper.flushDelay=0`、`zookeeper.maxBatchSize=1000` 可调
- **全序 vs 吞吐**：`tryToCommit` 必须等 `zxid-1` 已提交且 quorum 满足；leader `propose/processAck` 串行；follower `pendingTxns` 队首不等则退出——用一致性换掉并发复杂度
- **DIFF/SNAP/TRUNC**：DIFF 依赖 `committedLog` 窗口，最省；SNAP 传整份快照+重建+`takeSnapshot`，有磁盘/带宽峰值（`syncThrottler` 限并发）；TRUNC 只截尾巴不传数据，但会丢弃未提交 overhang（协议允许）
- **epoch/超时**：epoch 与 NEWLEADER 两轮 quorum；等待超时 `initLimit*tickTime`，太小/GC/磁盘慢会反复选主；`tickTime` 默认 3000ms，`initLimit/syncLimit` 必须显式配置
- **2n+1 vs observer**：quorum 越大容错越高、写等待面越大；observer 收 INFORM 只读不投票，扩读/Watcher 但可能旧值；`syncLimit` 控制 follower 落后容忍
- **持久化/恢复**：snapshot+txn log；`snapCount` 小→快照频繁/峰值多，大→重启回放久；`restore` 空库/缺 snapshot 有保护；不含拜占庭容错

---

## 六、生产视角

### 6.1 观察 Zab 状态与日志

```bash
# 服务端状态（需按需放行 4lw / 使用 zkServer.sh）
zkServer.sh status
echo srvr | nc zk1 2181       # Mode: leader/follower, Zxid, Node count, Connections
echo mntr | nc zk1 2181       # 指标：zk_znode_count、zk_outstanding_requests 等
```

- `srvr` 输出含 `Mode: leader/follower`、`Zxid: 0x...`、连接/节点数；`mntr` 有 `zk_znode_count`、`zk_outstanding_requests` 等

日志关键词（3.9.7）：
- `LEADING - LEADER ELECTION TOOK`、`FOLLOWING - LEADER ELECTION TOOK`、`Have quorum of supporters, sids: [...]`
- `Getting a diff from the leader 0x...`、`Getting a snapshot from leader`、`Sending TRUNC to follower zxidToSend=0x...`、`Using committedLog for peer sid` / `Use txnlog and committedLog for peer sid`
- `Proposal` / `COMMIT` 相关 metrics（`PROPOSAL_COUNT`、`COMMIT_COUNT`、`DIFF_COUNT`、`SNAP_COUNT`、`QUORUM_ACK_LATENCY`）
- 异常：`Committing zxid 0x... but next pending txn 0x...`（`UNMATCHED_TXN_COMMIT` 退出）、`Follower is ahead of the leader`（状态摘要领先）、`Timeout while waiting for epoch`/`NEWLEADER`（initLimit/网络）、`zxid lower 32 bits have rolled over`（强制重选）、`Committing zxid ... not first!`（提交顺序异常）

### 6.2 常见故障与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 重启/选主后恢复很慢 | follower 太旧触发 `SNAP`（大快照传输+加载）或 txn log 回放太多 | 调小 `snapCount` 增加快照频率；启用 `autopurge` 清理旧快照/日志；升盘/网络；排查 GC |
| 反复选主、集群不可用 | `initLimit/syncLimit` 配太小 / 磁盘 fsync 慢 / GC 长停顿，epoch/NEWLEADER ack 超时 | 合理设 `initLimit`（默认无，需按 `tickTime` 乘数）、`syncLimit`；`tickTime` 默认 3000ms；优化磁盘/降低堆停顿；看 `Timeout while waiting for epoch` |
| follower 掉队后被踢/频繁 SNAP | 磁盘/网络慢；大批量写入；`syncLimit * tickTime` 太紧 | 检查 follower 磁盘 fsync、GC、网络；调 `syncLimit`/网络；`observer` 分流读，不参与 quorum |
| `UNMATCHED_TXN_COMMIT` 退出 | COMMIT 与 `pendingTxns` 队首 zxid 不符 | 查磁盘/版本/手动改日志；保留现场 txn log+snapshot；从健康节点拷数据目录重建 |
| 启动失败/`EMPTY_SNAPSHOT_WARNING` | snapshot 缺失但 txn log 有数据；`autoCreateDB` 未允许 | 查 `dataDir/dataLogDir` 是否错/丢；别随意清空数据；从其他节点快照+日志恢复 |
| 写延迟高 | 多数派 fsync/网络 RTT/leader 热点 | 看 `QUORUM_ACK_LATENCY`、fdatasync；dataLogDir 独立快盘；合并写/减热点 |
| 只有旧 leader 自认 leader | 网络分区后旧主成少数派 | 多数派已选新 epoch；旧主凑不齐 quorum 不能提交；网络恢复后被 TRUNC/SNAP 对齐 |
| 读旧数据 | 读到未 COMMIT/未应用的 follower/observer | 关键读连 leader；读己写用 `sync`；了解 Z1 读边界 |

### 6.3 关键参数与常量（ZK 3.9.7）

| 参数/项 | 默认/值 | 说明 |
|---|---|---|
| `tickTime` | 3000ms | 心跳/超时基本单位（`DEFAULT_TICK_TIME`） |
| `initLimit` | **无默认，必须配置**（0 报错） | 初始化/同步超时 = `initLimit * tickTime`；`getEpochToPropose`/epoch/NEWLEADER 等待用它 |
| `syncLimit` | **无默认，必须配置**（0 报错） | follower 与 leader 心跳超时 = `syncLimit * tickTime`；太久无响应视为失联 |
| `zookeeper.snapCount` | 100000（最小 2） | 触发快照/roll log 的事务数阈值（带随机化） |
| `zookeeper.flushDelay` / `zookeeper.maxBatchSize` | 0 / 1000 | SyncRequestProcessor 批提交调优；flushDelay=0 不额外等待，maxBatchSize=0 不按条数 flush |
| `autopurge.purgeInterval` / `snapRetainCount` | 0（关） / 3 | 自动清理旧快照/日志（Z7） |
| `electionAlg` | 3（只支持 3） | FastLeaderElection（Z5） |
| `commitProcessor.numWorkerThreads` | CPU 核数 | CommitProcessor worker 线程数 |
| QuorumPacket 类型 | PROPOSAL=2, ACK=3, COMMIT=4, INFORM=8, NEWLEADER=10, FOLLOWERINFO=11, UPTODATE=12, DIFF=13, TRUNC=14, SNAP=15, LEADERINFO=17, ACKEPOCH=18 | 见 `Leader.java` 常量；请求/同步包都复用 `QuorumPacket` |
| ZXID 布局 | `epoch << 32` 拼接 `counter` | `ZxidUtils.makeZxid/getEpochFromZxid/getCounterFromZxid`；低 32 位全 1 触发重选 |
| quorum 规则 | `QuorumMaj`：`containsQuorum(ackSet)=ackSet.size()>votingMembers.size()/2` | Z1 已核对；observer 不计入 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："Zab 协议是什么？广播模式和恢复模式各做什么？"

**良好**：
> Zab 是 ZooKeeper 的原子广播协议，保证写事务按全序到达所有副本、多数派持久化后才提交、崩溃恢复后已提交不丢。广播模式：leader 给事务分配 zxid 发 PROPOSAL，follower 写 txn log 并 fsync 后回 ACK；leader 收到多数派 ACK 后发 COMMIT（observer 收 INFORM），各节点按 zxid 顺序应用。恢复模式：leader 挂了就重新选举，选 zxid 最大的节点；新 leader 提升 epoch，和 follower 做 DIFF/TRUNC/SNAP 同步，用 NEWLEADER 确认多数派已同步，再 UPTODATE 进入广播。

**优秀**（补充源码）：
> - `ZxidUtils`：`zxid = epoch<<32 | counter`；新 leader `setZxid(makeZxid(epoch,0))`；低 32 位 `0xffffffff` 触发 `XidRolloverException` 重选
> - 广播：`Leader.propose` 发 `PROPOSAL` 入 `outstandingProposals`；`processAck → tryToCommit` 先查 `zxid-1` 保序，再 `hasAllQuorums`（`SyncedLearnerTracker` 只计 voting members）→ `commit` 发 COMMIT、`inform` 发 observer、`commitProcessor.commit`；leader 本地 `SyncRequestProcessor → AckRequestProcessor` 自 ACK
> - follower：`Follower.processPacket` 的 PROPOSAL → `fzk.logRequest`（入 `pendingTxns`，经 `SyncRequestProcessor → SendAckRequestProcessor`）；COMMIT → `fzk.commit(zxid)` 校验队首交 `CommitProcessor`
> - 应用：`CommitProcessor` 让写请求按 session 等到 commit 到达、按提交序放行；`FinalRequestProcessor` 应用 `DataTree`；`ToBeAppliedRequestProcessor` 支撑追赶
> - 恢复：`LearnerHandler.run`：FOLLOWERINFO→LEADERINFO/ACKEPOCH；`syncFollower` 按 zxid 选 DIFF/TRUNC/SNAP；NEWLEADER→`waitForNewLeaderAck` quorum→`startZkServer`→UPTODATE
> - 持久化/epoch：`SyncRequestProcessor` append+flush 后才 ACK；`FileTxnSnapLog.restore`=snapshot+`fastForwardFromEdits`；`Leader.lead` 先 `loadData()`；`getEpochToPropose` 取 `max(lastAcceptedEpoch)+1` 且需 quorum；`waitForEpochAck` 也需 quorum；`ZabState`：ELECTION→DISCOVERY→SYNCHRONIZATION→BROADCAST

### 7.2 追问："ZXID 为什么拆成 epoch 和 counter？会不会回绕？"

> ZXID 64 位，高 32 位 epoch（leader 任期）、低 32 位 counter（同一任期内事务计数）。epoch 让不同 leader 的历史有可比较、可栅栏的先后，新 leader 不继承旧 counter；选举按 (epoch, zxid) 比较，避免旧 epoch 的提议混入。counter 理论会耗尽：`Leader.propose` 若低 32 位全为 1 强制重新选举（`XidRolloverException`），以新 epoch 继续；`processAck` 对 `(zxid & 0xffffffff)==0` 的控制包直接忽略。

### 7.3 追问："什么是 overhang？Zab 怎么处理？"

> overhang 指旧 leader 已提出、甚至被部分 follower 落盘，但还没达到多数派提交/没发 COMMIT 就崩溃的事务尾巴。新 leader 通过选举产生（选 zxid 最大者），它自己的磁盘日志可能包含这段尾巴（`zk.loadData()` 回放 txn log 后会成为其历史/committedLog 的一部分）——恢复时通过 DIFF/SNAP 同步给多数派，这部分即成为新历史中的已提交事务；而如果某个 follower 的日志比新 leader 多（包含新 leader 没有的尾巴），新 leader 用 `TRUNC(maxCommittedLog)` 截掉。`NEWLEADER` quorum ACK 后所有人前缀一致（prefix），不会出现"部分节点有、部分节点没有"的已提交分歧。

### 7.4 追问："新 leader 怎么让 follower 追平？DIFF、TRUNC、SNAP 的区别？"

> `LearnerHandler.syncFollower`：`peerLastZxid == lastProcessedZxid` 直接完成；`peerLastZxid > maxCommittedLog`（follower 有 leader 没有的尾巴）→ `TRUNC(maxCommittedLog)`；`minCommittedLog ≤ peerLastZxid ≤ maxCommittedLog` → 从 `committedLog` 取 `(peerLastZxid, max]` 发 DIFF；落后 `minCommittedLog` 前且 `txnLogSyncEnabled` 时可拼 txn log+committedLog，否/gap → `SNAP`。同步完发 `NEWLEADER`，follower 持久化已 COMMIT 事务才回 ACK，leader 凑 quorum 后 `startZkServer` 再发 `UPTODATE`。follower 在 `Learner.syncWithLeader` 处理：TRUNC 会 `truncateLog`（失败退出），SNAP 反序列化快照并 `takeSnapshot`。

### 7.5 追问："为什么 follower 收到 PROPOSAL 不直接应用？为什么还要 COMMIT？"

> 收到 PROPOSAL 只能说明 leader 提议了，还不能确定是否被多数派接受；follower 先写 txn log + fsync 再 ACK，但只有 leader 的 `COMMIT` 才表示 `tryToCommit` 已满足 `hasAllQuorums` 和顺序条件。`FollowerZooKeeperServer` 用 `pendingTxns` FIFO 核对 COMMIT 的 zxid，再 `commitProcessor.commit(request)` 放行；`CommitProcessor` 拦住未提交写请求（读请求可放行），确保不提前暴露未提交状态、读不越过前面的写。若 COMMIT 与队首不匹配直接 `UNMATCHED_TXN_COMMIT` 退出，防止错误应用。

### 7.6 追问："为什么已提交的事务不会因 leader 崩溃丢失？"

> 提交门槛是 `hasAllQuorums()`：投票成员过半数已把 PROPOSAL 写 txn log 并 fsync。新 leader 也由多数选出，两个多数派必相交，故新 leader 阵营至少一人见过该 zxid；选举选 zxid 最大者（Z5），新 leader 不会比它小；再由 `waitForEpochAck`/`waitForNewLeaderAck` 两个 quorum 屏障 + DIFF/SNAP 让全体拿到同一前缀。若 leader 在多数派 ACK 后、COMMIT 前崩溃，新 leader 仍必含该事务并在恢复中补齐——"ACK 即承诺"。

### 7.7 追问："observer 和 follower 的区别？为什么 observer 收 INFORM？"

> follower 收 PROPOSAL→落盘 ACK→收 COMMIT→应用，参与投票/quorum；observer 不投票、不计入 `hasAllQuorums`，leader 只向它发 `INFORM`（带完整提案数据），收到即应用且不回 ACK，可滞后但能承接大量读/Watcher 连接（Z1/Z3）。`LearnerHandler` 用 `OBSERVERINFO` 把它归入 `observingLearners`，`sendObserverPacket` 只发 INFORM。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| ZXID | `epoch<<32` 拼接 `counter`；新任期 counter 从 0；低 32 位全 1 → 强制重选 |
| 广播模式 | `propose(PROPOSAL)` → follower 落 txn log + fsync → `ACK` → leader `processAck`；`tryToCommit` 保序 + `hasAllQuorums` → `COMMIT`（observer `INFORM`）→ `CommitProcessor` → `DataTree` |
| 持久化 | `SyncRequestProcessor` append+flush 后才由 `SendAckRequestProcessor`/`AckRequestProcessor` ACK；`snapCount` 默认 100000 触发快照/roll |
| follower 写入 | 写请求转发 leader（`Learner.request`）；PROPOSAL 入 `pendingTxns` + 落盘；`fzk.commit(zxid)` 队首校验后交 `CommitProcessor` |
| leader 管道 | `LeaderRequestProcessor → PrepRequestProcessor → ProposalRequestProcessor → CommitProcessor → ToBeApplied → FinalRequestProcessor`；`ProposalRequestProcessor` 同时 propose + 本地 `SyncRequestProcessor` 落盘 |
| 恢复握手 | `FOLLOWERINFO → LEADERINFO(newEpoch) → ACKEPOCH`；`syncFollower` 选 `DIFF/TRUNC/SNAP`；`NEWLEADER → NEWLEADER-ACK quorum → startZkServer → UPTODATE`；`ZabState`：ELECTION→DISCOVERY→SYNCHRONIZATION→BROADCAST |
| epoch 共识 | `getEpochToPropose`：`max(lastAcceptedEpoch)+1`，需 connectingFollowers 过半数；`waitForEpochAck`/`waitForNewLeaderAck` 各需 quorum，超时 `initLimit*tickTime` |
| overhang | 旧 epoch 未提交尾巴；新 leader 有则随 DIFF/SNAP 进入历史，follower 多出的尾巴被 `TRUNC` 截断；恢复后全体前缀一致 |
| 崩溃恢复 | `Leader.lead → zk.loadData()`；`FileTxnSnapLog.restore` = snapshot + `fastForwardFromEdits` txn log 回放；`ZKDatabase.loadDataBase` 返回最高 zxid |
| 2n+1/observer | 多数派交集 + 选 zxid 最大保证已提交不丢；observer 只收 INFORM、不 ACK/不投票、可滞后但扩读 |
| 参数 | `tickTime=3000`；`initLimit/syncLimit` 必须配置；`snapCount=100000`；`autopurge.purgeInterval=0`（关）/`snapRetainCount=3`；`electionAlg=3` |

下一篇：**Z5 · Leader 选举源码解析**——FastLeaderElection 的投票消息、`(epoch, zxid)` 比较、选票过半、`QuorumPeer` 状态机与选主失败重试。

---

*本文源码引用自 Apache ZooKeeper 3.9.7（tag `release-3.9.7`，commit `0cc8919035e246f6a6e3ebb4ef1df15c4243bce7`）的 `Leader.java`、`LearnerHandler.java`、`Learner.java`、`Follower.java`、`FollowerZooKeeperServer.java`、`LeaderZooKeeperServer.java`、`ProposalRequestProcessor.java`、`SendAckRequestProcessor.java`、`FollowerRequestProcessor.java`、`SyncedLearnerTracker.java`、`CommitProcessor.java`、`SyncRequestProcessor.java`、`ZooKeeperServer.java`、`ZKDatabase.java`、`FileTxnSnapLog.java`、`ZxidUtils.java`、`QuorumPeer.java`、`QuorumPeerConfig.java`、`zookeeper.jute` 等。函数名、常量与默认值以该版本为准。*
