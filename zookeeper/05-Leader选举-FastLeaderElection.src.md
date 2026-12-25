# ZooKeeper 源码深挖 ⑤/7 · Leader 选举源码解析

**3.9.7 的 Leader 选举就是 FastLeaderElection：QuorumPeer.run() 处于 LOOKING 时调用 makeLEStrategy().lookForLeader()。一轮选举先 logicalclock.incrementAndGet()，用本机 (myId, lastLoggedZxid, currentEpoch) 组成初始提案，通过 QuorumCnxManager 给所有投票者发 Notification；收票时比较 totalOrderPredicate：先比 peerEpoch（被提名 leader 的 epoch），再比 zxid，再比 sid（节点 id）；voteSet.hasAllQuorums() 用过半数投票者确认，再等 finalizeWait=200ms 看有没有更高提案，并用 checkLeader 确认被选者确实在 LEADING，才 setPeerState 返回 Vote → Leader.lead()/Follower.followLeader()。选举通信由 QuorumCnxManager 管理：election 端口（常见 3888）TCP 连接、sid 大者向小者发起并去重、WorkerSender/WorkerReceiver 通过发送/接收队列异步收发。observer 不投票；2n+1 下 quorum 为 &gt; votingMembers.size()/2；动态配置要求新旧配置都过 quorum。延迟节点可用 outofelection 直接跟随已成立的 leader；无 quorum 则指数退避重试（200ms→60s）。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 ZooKeeper 子系列第 5 篇（核心篇）。Z4 讲了 leader 任期内 Zab 如何广播/恢复；Z5 讲** leader 怎么被选出来**：QuorumPeer 状态机、FastLeaderElection 的消息与选票比较、quorum 终止条件、outofelection 迟到加入、QuorumCnxManager 连接管理，以及 3.9.7 与旧版大纲的差异。
>
> **源码版本**：ZooKeeper **3.9.7**（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）。涉及 server/quorum/FastLeaderElection.java、QuorumCnxManager.java、QuorumPeer.java、QuorumPeerConfig.java、Vote.java、quorum/flexible/QuorumMaj.java、SyncedLearnerTracker.java、Election.java。
>
> **与总纲锚点的差异**：总纲写的 LeaderElection.java（旧 alg 0/1 实现）在 3.9.7 源码树中**已不存在**；QuorumCnxManager 等仍在，但选举算法只保留 **FastLeaderElection**。QuorumPeerConfig 对 electionAlg != 3 直接抛 ConfigException；QuorumPeer.createElectionAlgorithm 的 case 1/2 抛 UnsupportedOperationException("Election Algorithm 1/2 is not supported.")。electionAlg 默认 3。另外选举里有两个"epoch"别混：logicalclock（本轮选举时钟/electionEpoch）和 peerEpoch（被提名 leader 的 ZXID epoch）。

---

## 一、先说人话：谁的数据最新、谁当 leader

| 阶段 | 谁做什么 | 关键源码 |
|---|---|---|
| **进入 LOOKING** | 启动、与 leader 断连、epoch/配置变化会让节点回到 LOOKING | QuorumPeer.run：setCurrentVote(makeLEStrategy().lookForLeader()) |
| **发起本轮** | logicalclock++，用本机 (id, lastLoggedZxid, currentEpoch) 作初始提案 | FastLeaderElection.lookForLeader |
| **广播提案** | 封 Notification(leader, zxid, electionEpoch, peerEpoch, state, sid, qv) 发给所有投票者 | sendNotifications → ToSend → QuorumCnxManager.toSend |
| **收票/换票** | 更高 electionEpoch 同步时钟重提；同轮按 (peerEpoch, zxid, sid) 取最大更新提案 | totalOrderPredicate、updateProposal、WorkerReceiver |
| **凑够多数** | 统计同轮 recvset 或历史 outofelection 是否过 quorum，并确认 leader 状态 | getVoteTracker、hasAllQuorums、checkLeader、finalizeWait |
| **切换角色** | 返回 Vote → setPeerState 设 LEADING/FOLLOWING/OBSERVING → `leader.lead()`/follower.followLeader() | setPeerState、leaveInstance、QuorumPeer.run |

**一句话规则**：LOOKING 节点各自提名自己；谁的数据/epoch 更新就改投谁；同轮投票者过半支持同一提名 → 当选（200ms 确认无更高提案，且被提名者确认在当 leader）。

---

## 二、背景：为什么需要选举，为什么是 FastLeaderElection

- **没有专职协调者**：ZK 每个 peer 对等，leader 只是当前任期负责广播的人（Z4）；leader 崩溃/断连/任期推进都要选一个**拥有最新已提交历史**的节点
- **为什么选 (peerEpoch, zxid, sid) 最大**：peerEpoch 是候选已接受的 leader epoch，越新说明见过的任期越新；同 epoch 比 zxid（数据越全），再相同比 sid 作确定性 tie-break。结合 Z4 的"多数派持久化 + 交集"，避免选出丢已提交事务的 leader
- **为什么 quorum**：防网络分区两边各选各的造成脑裂；QuorumMaj.containsQuorum = ackSet.size() &gt; votingMembers.size()/2（observer 不计入 votingMembers，Z1）
- **两个 epoch**：logicalclock/electionEpoch 是选举轮次时钟（每轮 +1，用于丢过期票）；peerEpoch 是被提名 leader 的 ZXID epoch，候选人排序主要看它
- **为什么 checkLeader**：quorum 票数够≠被提名者活着并承认；candidate≠自己时要求它的通知 state=LEADING；candidate==自己时要求 `logicalclock == electionEpoch`
- **为什么 finalizeWait=200ms**：凑够多数后再等一个短窗口吸收更高提案，减少"刚宣布又收到更优票"的反复选主
- **为什么 outofelection**：集群已有 leader 时，迟到/重启节点进入 LOOKING，会收到 FOLLOWING/LEADING 通知；只要这类通知过多数且 checkLeader 通过，就直接跟随现 leader，不把集群拉回完整选举
- **2n+1/observer**：奇数 participant 容忍 n 台；observer 不投票（LearnerType.OBSERVER，初始值 Long.MIN_VALUE）；server.X=host:quorumPort:electionPort&#91;:participant&#124;observer&#93; 声明角色
- **3.9.7 只剩 alg 3**：旧 LeaderElection 与 legacy 算法已移除，electionAlg 只允许 3；本文基于 FastLeaderElection

---

## 三、核心数据结构与源码

![FastLeaderElection：选票、quorum 与状态切换](05-Leader选举-FastLeaderElection-figs/fig1-fle-flow.png)

### 3.1 QuorumPeer 状态机与选举启动

QuorumPeer 的 ServerState 有 LOOKING/FOLLOWING/LEADING/OBSERVING 四个值，LearnerType 只有 PARTICIPANT/OBSERVER 两种角色。启动选举前若当前是 LOOKING，先构造 currentVote = new Vote(myid, lastLoggedZxid, currentEpoch)；createElectionAlgorithm 在 3.9.7 中对 case 1/2 直接抛 UnsupportedOperationException，case 3 才会创建 QuorumCnxManager、启动 Listener 与 FastLeaderElection 并 start()。这意味着 electionAlg 不只是配置默认值，还是版本兼容边界：旧配置写 0/1/2 会在配置解析或这里失败。

QuorumPeer.run 是按 ServerState 分支的循环：处于 LOOKING 时调用 makeLEStrategy().lookForLeader()，结果写入 currentVote；随后按 setPeerState 设出的 LEADING/FOLLOWING/OBSERVING 进入 leader.lead()/follower.followLeader()/observer.observeLeader()；这些角色方法异常退出时 updateServerState() 会把状态打回 LOOKING。所以选举不是一次性启动步骤，而是与 Zab 恢复/正常跟随共用的状态机：只要 leader 失联、同步失败或 epoch 变化，节点会再次回到 LOOKING。

配置侧，QuorumPeerConfig 解析到 electionAlg 时如果不是 3 直接抛 ConfigException；tickTime 默认 3000ms，initLimit/syncLimit 没有默认值且为 0 时报错；server.X=host:quorumPort:electionPort&#91;:participant&#124;observer&#93; 第四段可显式指定角色。election 端口与 quorum 端口各自监听，election 端口用于选主消息，不要和客户端端口混用；dataDir/myid 必须唯一且出现在 server.X 中。

- **主循环即状态机**：LOOKING 只跑 lookForLeader()；返回 Vote 写 currentVote；结束前 setPeerState 设为 LEADING/FOLLOWING/OBSERVING；lead()/followLeader() 异常退出时 updateServerState() 回 LOOKING
- **startLeaderElection**：currentVote = new Vote(myid, lastLoggedZxid, currentEpoch)；本轮真正提案在 lookForLeader 里 updateProposal(getInitId(), getInitLastLoggedZxid(), getPeerEpoch())
- **createElectionAlgorithm(3)**：建 QuorumCnxManager → 启动 Listener → new FastLeaderElection(this, qcm); fle.start()；1/2 抛 UnsupportedOperationException

### 3.2 选票、通知与网络消息

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/FastLeaderElection.java（Notification / ToSend 字段节选）
    public static class Notification {
        public static final int CURRENTVERSION = 0x2;
        int version;
        long leader;        // Proposed leader
        long zxid;          // zxid of the proposed leader
        long electionEpoch; // Election round / logicalclock
        QuorumPeer.ServerState state; // current state of sender
        long sid;           // Address of sender
        QuorumVerifier qv;
        long peerEpoch;     // epoch of the proposed leader
    }

    public static class ToSend {
        enum mType { crequest, challenge, notification, ack }
        long leader;
        long zxid;
        long electionEpoch;
        ServerState state;
        long sid;           // recipient
        long peerEpoch;
        byte[] configData;
        ...
    }
```

Vote 的相等比较分两种语义：只要有一方处于 LOOKING，就比较 id/zxid/electionEpoch/peerEpoch 四项完全一致，因为 LOOKING 阶段同一提名必须同一轮次；双方都不是 LOOKING 时，版本兼容优先比较 id（老版本不带 peerEpoch），都带 peerEpoch 则比较 id + peerEpoch。这决定了 getVoteTracker 统计哪些票算“支持当前提案”：不是 leader 相同就算，轮次和 epoch 也必须匹配。

- **字段别搞反**：leader 是提名谁；zxid/peerEpoch 是**被提名者**的 last logged zxid/epoch；electionEpoch 是发送者轮次 logicalclock；sid/state 是发送者 id/状态；qv 是动态配置兼容数据
- **线上格式**：WorkerSender 编码 buildMsg(state.ordinal(), leader, zxid, electionEpoch, peerEpoch, configData)；WorkerReceiver 兼容 28/40 字节旧版，版本 >0x1 附加 configData（reconfig）
- **Vote.equals**：LOOKING 票比 id/zxid/electionEpoch/peerEpoch；非 LOOKING 通知比 id/peerEpoch（滚动升级兼容）
- **身份过滤**：WorkerReceiver 以连接层对端 sid 为准；validVoter(sid)&amp;&amp;validVoter(n.leader) 才算数；observer sid 不在 votingMembers，消息直接回包不计票

### 3.3 lookForLeader：一轮选举的主循环

```java
// FastLeaderElection.java（lookForLeader 开头与终止节选）
    public Vote lookForLeader() throws InterruptedException {
        ...
        Map<Long, Vote> recvset = new HashMap<>();
        Map<Long, Vote> outofelection = new HashMap<>();
        int notTimeout = minNotificationInterval;

        synchronized (this) {
            logicalclock.incrementAndGet();
            updateProposal(getInitId(), getInitLastLoggedZxid(), getPeerEpoch());
        }
        LOG.info("New election. My id = {}, proposed zxid=0x{}",
            self.getMyId(), Long.toHexString(proposedZxid));
        sendNotifications();

        SyncedLearnerTracker voteSet = null;
        while ((self.getPeerState() == ServerState.LOOKING) && (!stop)) {
            Notification n = recvqueue.poll(notTimeout, TimeUnit.MILLISECONDS);
            if (n == null) {
                if (manager.haveDelivered()) {
                    sendNotifications();
                } else {
                    manager.connectAll();
                }
                notTimeout = Math.min(notTimeout << 1, maxNotificationInterval);
                ...
            } else if (validVoter(n.sid) && validVoter(n.leader)) {
                switch (n.state) {
                case LOOKING:
                    ...
                    // 本轮/更高轮次/同轮比较
                    ...
                    recvset.put(n.sid, new Vote(n.leader, n.zxid, n.electionEpoch, n.peerEpoch));
                    voteSet = getVoteTracker(recvset, new Vote(proposedLeader, proposedZxid,
                                            logicalclock.get(), proposedEpoch));
                    if (voteSet.hasAllQuorums()) {
                        while ((n = recvqueue.poll(finalizeWait, TimeUnit.MILLISECONDS)) != null) {
                            if (totalOrderPredicate(n.leader, n.zxid, n.peerEpoch,
                                    proposedLeader, proposedZxid, proposedEpoch)) {
                                recvqueue.put(n);
                                break;
                            }
                        }
                        if (n == null) {
                            setPeerState(proposedLeader, voteSet);
                            Vote endVote = new Vote(proposedLeader, proposedZxid,
                                    logicalclock.get(), proposedEpoch);
                            leaveInstance(endVote);
                            return endVote;
                        }
                    }
                    break;
                case FOLLOWING:
                    Vote resultFN = receivedFollowingNotification(recvset, outofelection, voteSet, n);
                    if (resultFN != null) { return resultFN; }
                    break;
                case LEADING:
                    Vote resultLN = receivedLeadingNotification(recvset, outofelection, voteSet, n);
                    if (resultLN != null) { return resultLN; }
                    break;
                default: break;
                }
            }
        }
        return null;
    }
```

setPeerState(proposedLeader, voteSet) 决定胜者角色：若提名的 leader 就是自己，置 LEADING 并记下 leadingVoteSet；否则调用 learningState()——PARTICIPANT 变 FOLLOWING，OBSERVER 变 OBSERVING。lookForLeader 在数票并等完 finalizeWait 之后才调用它，返回的 Vote 携带最终 (leader, zxid, electionEpoch, peerEpoch)，由 QuorumPeer.run 写入 currentVote 并进入相应角色流程。

- **初始化**：logicalclock++；updateProposal(getInitId(), getInitLastLoggedZxid(), getPeerEpoch())；sendNotifications() 发给 getCurrentAndNextConfigVoters()（当前+下一份配置投票者）
- **超时/退避**：recvqueue.poll(notTimeout) 为空时：manager.haveDelivered() 则重发，否则 manager.connectAll()；notTimeout = min(notTimeout &lt;&lt; 1, maxNotificationInterval)（初始 200ms，上限 60000ms；由 zookeeper.fastleader.minNotificationInterval/maxNotificationInterval 控制）
- **LOOKING 票规则**：n.electionEpoch &gt; logicalclock → 同步轮次、清空 recvset、按 totalOrderPredicate 重评提案并重发；&lt; → 丢弃旧轮次；== 且 totalOrderPredicate(n.leader,n.zxid,n.peerEpoch, proposedLeader,proposedZxid,proposedEpoch) → updateProposal 后重发
- **写入选票**：recvset.put(n.sid, new Vote(n.leader,n.zxid,n.electionEpoch,n.peerEpoch))；getVoteTracker(recvset, 当前提案) 构造 SyncedLearnerTracker
- **终止**：hasAllQuorums() 后等 finalizeWait=200ms 吸收更优提案；无更优 → setPeerState(proposedLeader, voteSet) 返回 Vote(proposedLeader,proposedZxid,logicalclock,proposedEpoch)；leaveInstance 清空 recvqueue；learningState() 按 LearnerType 给 FOLLOWING/OBSERVING

### 3.4 比较规则、quorum 判定与 checkLeader

```java
// FastLeaderElection.java（totalOrderPredicate 节选）
    protected boolean totalOrderPredicate(long newId, long newZxid, long newEpoch,
                                          long curId, long curZxid, long curEpoch) {
        if (self.getQuorumVerifier().getWeight(newId) == 0) {
            return false;
        }
        /*
         * We return true if one of the following three cases hold:
         * 1- New epoch is higher
         * 2- New epoch is the same as current epoch, but new zxid is higher
         * 3- New epoch is the same as current epoch, new zxid is the same
         *    as current zxid, but server id is higher.
         */
        return ((newEpoch > curEpoch)
                || ((newEpoch == curEpoch)
                    && ((newZxid > curZxid)
                        || ((newZxid == curZxid)
                            && (newId > curId)))));
    }
```

```java
// FastLeaderElection.java（getVoteTracker / checkLeader 节选）
    protected SyncedLearnerTracker getVoteTracker(Map<Long, Vote> votes, Vote vote) {
        SyncedLearnerTracker voteSet = new SyncedLearnerTracker();
        voteSet.addQuorumVerifier(self.getQuorumVerifier());
        if (self.getLastSeenQuorumVerifier() != null
            && self.getLastSeenQuorumVerifier().getVersion() > self.getQuorumVerifier().getVersion()) {
            voteSet.addQuorumVerifier(self.getLastSeenQuorumVerifier());
        }
        for (Map.Entry<Long, Vote> entry : votes.entrySet()) {
            if (vote.equals(entry.getValue())) {
                voteSet.addAck(entry.getKey());
            }
        }
        return voteSet;
    }

    protected boolean checkLeader(Map<Long, Vote> votes, long leader, long electionEpoch) {
        boolean predicate = true;
        if (leader != self.getMyId()) {
            if (votes.get(leader) == null) {
                predicate = false;
            } else if (votes.get(leader).getState() != ServerState.LEADING) {
                predicate = false;
            }
        } else if (logicalclock.get() != electionEpoch) {
            predicate = false;
        }
        return predicate;
    }
```

QuorumMaj 构造时把 PARTICIPANT 放进 votingMembers、OBSERVER 放进 observingMembers，`half = votingMembers.size()/2`；containsQuorum(ackSet) 只判断 ackSet.size() &gt; half。所以 3 个投票节点要 2 票、5 个要 3 票，observer 无论多少都不影响写 quorum；两节点时 half=1 要 2 票，挂一台就选不出/提交不了。FastLeaderElection 用同一套多数派规则判断选票是否结束，Zab 用同一规则判断提交。

- **totalOrderPredicate 是三元组比较**：peerEpoch 高者胜；同 peerEpoch 比 zxid；都相同比 sid 大者胜；getWeight(newId)==0 的非投票者（observer）不参与；注意它比较的是 newEpoch/curEpoch（调用处传 peerEpoch，不是 electionEpoch）
- **getVoteTracker**：把当前 QuorumVerifier 加入 tracker；若 lastSeenQuorumVerifier 版本更高（正在 reconfig）也加入 → hasAllQuorums() 要求当前配置和下一份配置都满足多数；只统计 vote.equals(entry.getValue()) 的 sid
- **checkLeader**：leader != 自己时要求 votes.get(leader) 存在且其 state == LEADING（说明它已知自己是 leader 并向我们发过通知）；leader == 自己时只要求 logicalclock == electionEpoch
- **QuorumMaj**：half = votingMembers.size() / 2；ackSet.size() &gt; half 即过半数；observer 分到 observingMembers，不进 votingMembers；3 节点需 2 票、5 节点需 3 票；偶数节点会警告非最优（QuorumPeerConfig.parseDynamicConfig：numParticipators &lt;= 2 无容错警告）

![收票与失败判定](05-Leader选举-FastLeaderElection-figs/fig3-vote-decision.png)

### 3.5 outofelection：迟到节点直接跟随现有 leader

```java
// FastLeaderElection.java（receivedFollowingNotification 节选）
    private Vote receivedFollowingNotification(Map<Long, Vote> recvset, Map<Long, Vote> outofelection,
                                               SyncedLearnerTracker voteSet, Notification n) {
        if (n.electionEpoch == logicalclock.get()) {
            recvset.put(n.sid, new Vote(n.leader, n.zxid, n.electionEpoch, n.peerEpoch, n.state));
            voteSet = getVoteTracker(recvset,
                new Vote(n.version, n.leader, n.zxid, n.electionEpoch, n.peerEpoch, n.state));
            if (voteSet.hasAllQuorums() && checkLeader(recvset, n.leader, n.electionEpoch)) {
                setPeerState(n.leader, voteSet);
                Vote endVote = new Vote(n.leader, n.zxid, n.electionEpoch, n.peerEpoch);
                leaveInstance(endVote);
                return endVote;
            }
        }
        outofelection.put(n.sid,
            new Vote(n.version, n.leader, n.zxid, n.electionEpoch, n.peerEpoch, n.state));
        voteSet = getVoteTracker(outofelection,
            new Vote(n.version, n.leader, n.zxid, n.electionEpoch, n.peerEpoch, n.state));
        if (voteSet.hasAllQuorums() && checkLeader(outofelection, n.leader, n.electionEpoch)) {
            synchronized (this) {
                logicalclock.set(n.electionEpoch);
                setPeerState(n.leader, voteSet);
            }
            Vote endVote = new Vote(n.leader, n.zxid, n.electionEpoch, n.peerEpoch);
            leaveInstance(endVote);
            return endVote;
        }
        return null;
    }
```

- **recvset/outofelection**：前者存本轮/LOOKING 票；后者存 FOLLOWING/LEADING 通知（非 LOOKING 节点不再发起新提案）
- **迟到加入**：LOOKING 节点收到 F/LEADING 通知，若 leader 在 outofelection/recvset 过多数且 checkLeader 通过就直接跟随并退出；receivedLeadingNotification 对 LEADING 先走同样逻辑，QuorumOracleMaj 场景另有 Oracle 询问分支
- **WorkerReceiver 的回应**：非 LOOKING 节点收到 LOOKING 通知时回发自己的 currentVote（含 electionEpoch 与 LEADING/FOLLOWING）——这是 outofelection 来源；迟到节点不必重选已有主的集群
- **同轮与历史票**：receivedFollowingNotification 对 n.electionEpoch == logicalclock 的 FOLLOWING/LEADING 通知也写入 recvset 计数，过多数且 checkLeader 通过即跟随；否则写入 outofelection，历史通知过多数且 checkLeader 通过时把 logicalclock 同步到对端 electionEpoch 后跟随；reconfig 时新旧配置都进 tracker

### 3.6 QuorumCnxManager：选举连接怎么建、消息怎么收发

```java
// server/src/main/java/org/apache/zookeeper/server/quorum/QuorumCnxManager.java（入站连接处理节选）
            // 读对端 sid（首个 long），处理 OBSERVER_ID 随机负数 id
            ...
            authServer.authenticate(sock, din);
            if (sid < self.getMyId()) {
                // 对端 id 更小：关闭这条入站连接，改由本端反向发起连接
                SendWorker sw = senderWorkerMap.get(sid);
                if (sw != null) { sw.finish(); }
                closeSocket(sock);
                if (electionAddr != null) {
                    connectOne(sid, electionAddr);
                } else {
                    connectOne(sid);
                }
            } else if (sid == self.getMyId()) {
                LOG.warn("We got a connection request from a server with our own ID.");
            } else {
                SendWorker sw = new SendWorker(sock, sid);
                RecvWorker rw = new RecvWorker(sock, din, sid, sw);
                sw.setRecv(rw);
                SendWorker vsw = senderWorkerMap.get(sid);
                if (vsw != null) { vsw.finish(); }
                senderWorkerMap.put(sid, sw);
                queueSendMap.putIfAbsent(sid, new CircularBlockingQueue<>(SEND_CAPACITY));
                sw.start();
                rw.start();
            }
```

toSend(sid, buffer) 先处理目标：如果目标就是自己（loopback），直接把消息塞进 recvQueue，本地一票也参与统计；否则取得该 sid 的 queueSendMap（没有就建容量受限的队列），入队后调用 connectOne(sid) 确保连接存在。这个分支解释了为什么自投不需要网络，也说明“消息入队”和“连接建立”是解耦的：发送线程只负责入队，连接由 CnxManager 异步建立和重试。

WorkerSender 从 sendqueue 取 ToSend，把 state.ordinal()、leader、zxid、electionEpoch、peerEpoch、configData 按协议编码成 buildMsg，再交给 manager.toSend。它不直接操作 socket，所以发送队列满或连接未建时不会阻塞 lookForLeader 的收票循环，而是由 CnxManager 侧处理重连与重发。

WorkerReceiver 是收包线程：从 CnxManager 的 recvQueue 取消息，用连接层确认的对端 sid 过滤 validVoter(sid) 和 validVoter(n.leader)。若自己在 LOOKING，就把通知投递到 recvqueue 给 lookForLeader；若自己非 LOOKING 而对方在 LOOKING，就回发 currentVote（带当前 state、electionEpoch、peerEpoch）；对非投票者的消息则直接回 currentVote 或丢弃。这个回包正是 outofelection 的数据来源，让迟到节点能直接跟随已有 leader。

- **连接去重**：election 端口 Listener accept；读对端 sid 后，**若对端 sid < 自己的 sid，关闭入站并主动 connectOne(对端)**；若 sid &gt; 自己 保留连接并起 SendWorker/RecvWorker；每对节点最终一条连接，**sid 较大方发起/维持**；sid == myId 只告警
- **loopback**：mySid == sid 时 toSend 直接塞 recvQueue，自己这票也统计到
- **收发链路**：sendqueue → WorkerSender.buildMsg → manager.toSend → queueSendMap&#91;sid&#93; → SendWorker；对端 RecvWorker → recvQueue → WorkerReceiver 解析入 recvqueue（非投票者即回 currentVote，收到 LOOKING 询问也回）→ lookForLeader
- **重试/告警**：connectAll() 重连；haveDelivered() 判断发送队列空；SASL/SSL authServer.authenticate；Notification time out、Cannot open channel...

---

## 四、流程与故障场景

### 4.1 一次正常选举（3 节点，A=1、B=2、C=3，假设 B 数据最新）

![一轮选举的端到端流程](05-Leader选举-FastLeaderElection-figs/fig2-election-flow.png)

1. A/B/C 进入 LOOKING，各自 logicalclock++ 并构造自己的提案，向 current+next voters 广播 Notification。
2. 收到 LOOKING 通知后，若 electionEpoch 更大，同步时钟、清空 recvset 并按 totalOrderPredicate 重新评估；更小则丢弃；相等则比较 (peerEpoch, zxid, sid)，更优就 updateProposal 并重发。
3. 把对端这一票写入 recvset，用 getVoteTracker 统计支持当前提案的投票者；hasAllQuorums() 成立后等 finalizeWait=200ms，期间出现更优提案就放回队列继续。
4. 没有更优提案时调用 checkLeader（非自己当选要求对方 state=LEADING；自己当选要求 logicalclock == electionEpoch），通过则 setPeerState 并返回 Vote。
5. 收到 FOLLOWING/LEADING 通知的迟到节点走 outofelection：同轮先入 recvset，否则入 outofelection；凑够多数且 checkLeader 通过就直接跟随，省掉一轮新选举。

- **改投后旧票失效**：getVoteTracker 每次按当前 proposed 值过滤 recvset，之前投给 A 的票不会算到新提案 B 头上
- **同轮可能多次换提案**：遇到更优 (peerEpoch, zxid, sid) 即更新并重发；N 小所以收敛快
- **选完**：QuorumPeer.run 的 setCurrentVote(v) 记录结果，随后进入 Z4 的 Leader.lead()/Follower.followLeader()（含 epoch/NEWLEADER 同步）；leaveInstance 只清 recvqueue

### 4.2 排序例子

| 候选 | peerEpoch | zxid | sid | 结果 |
|---|---|---|---|---|
| A | 1 | 0x...001000000010 | 1 | 输 B（同 epoch、zxid 低） |
| B | 1 | 0x...001000000011 | 2 | 输 C（同 epoch/zxid，sid 2<3） |
| C | 1 | 0x...001000000011 | 3 | 胜（同 epoch、zxid 最大、sid tie-break 大） |
| D | 2 | 0x...002000000001 | 1 | 胜（epoch 2>1，即使 zxid 数值小） |

- **peerEpoch 优先于 zxid**：epoch 是第几任 leader，旧 epoch 数据再大不能压过新 epoch；zxid 只在同 epoch 有意义
- **electionEpoch 不参与比较**：它只隔离选举轮次；收到更大轮次说明对方进入新一轮，本机同步时钟、清 recvset 后重评

### 4.3 故障/边界场景

| 场景 | 发生什么 | 结果/处理 |
|---|---|---|
| 3 节点只活 1 台 | 只有自己 1 票，&gt; half=1 不满足 | 一直 LOOKING，退避重发/重连；无写服务（只读模式另受 readonlymode.enabled 控制，Z1） |
| 分区两边各 1 台 | 两边都不够多数 | 都不出 leader，不会脑裂 |
| leader 崩溃，余 2 台存活 | 断连回 LOOKING，互投/换票 | 2 票 > 1 选新 leader，进入 Z4 恢复同步 |
| 节点重启/迟到启动 | LOOKING 发提案；已有节点回 `currentVote(state=F/LEADING)` | outofelection 过多数 + checkLeader 通过 → 直接跟随，不推翻集群 |
| 收到旧轮次票 | electionEpoch &lt; logicalclock | 丢弃，不写 recvset |
| 网络闪断 | recvqueue.poll 超时，发送队列空则重发，否则 connectAll() | 指数退避（200ms→60s）重试；leader 与 quorum 失联会异常退出回 LOOKING |
| myid 重复/不在配置 | 构造时 if (!getView().containsKey(myid)) throw；QCM 收 own id 告警 | 启动失败或连接告警；核对 dataDir/myid 与 server.X |
| 动态配置变更 | Notification 带 qv；tracker 要求当前+下一配置都过多数 | 不一致会触发 restarting leader election（WorkerReceiver 日志） |

---

## 五、设计取舍

- **全对全广播 vs 环/树形**：每个 LOOKING 节点向所有投票者发通知，O(N²) 消息，但 ensemble 通常 3/5/7 台，换简单、快速收敛和任意重启容忍；规模靠 observer/多集群，而非扩大 participant
- **选最"新"者 vs 先到先得**：按 (peerEpoch, zxid, sid) 最大保证最新历史胜出（Z4 安全性），代价是可能换票重发；sid tie-break 避免平票活锁
- **200ms finalize + 指数退避**：降低"刚宣布就遇更高票"的翻转；退避 200ms→60s 防选举风暴/分区空转；代价是切换延迟至少百毫秒级到秒级
- **outofelection 与 checkLeader**：让迟到节点直接跟随现有 leader，省一轮选举；checkLeader 防止跟随已崩溃/未承认的候选；两者一起保证"新节点加入不打断老集群"
- **QuorumCnxManager 单连接**：sid 大者主动连小者，每对节点仅一条 TCP 连接；`queueSendMap/recvQueue` 缓冲 + connectAll 重试；election 端口必须与 quorum 端口分开配置
- **只剩 alg 3**：移除 legacy 算法减代码面，升级旧配置写 electionAlg 0/1/2 会启动失败
- **observer/2 节点**：observer 不计入 quorum；2 节点按多数派无容错，QuorumOracleMaj 是特殊 Oracle 场景分支，生产不推荐

---

## 六、生产视角

### 6.1 观察选举状态与日志

排查时先看 zkServer.sh status 与 echo srvr &#124; nc zk1 2181 的 Mode/Zxid/Connections/Outstanding；日志里重点搜 New election（新轮次）、Notification（收票）、PeerState set to LOOKING（打回选举）、Notification time out/Cannot open channel（连接/端口）、Got a connection request ... own ID（myid 重复）。

日志关键词：
- New election. My id = 2, proposed zxid=0x...：进入新一轮（logicalclock++）
- Notification: my state:LOOKING; n.sid:..., n.leader:..., n.round:0x..., n.peerEpoch:0x..., n.zxid:0x...：收到通知
- PeerState set to LOOKING：updateServerState 打回选举
- Notification time out: ... ms / Cannot open channel ... at election address / Got a connection request ... own ID：等待超时/端口地址错/myid 重复
- Have quorum of supporters, sids: &#91;...&#93;（`Leader.lead`，Z4）：选举完成进入恢复；only synced with sids 说明同步未达 quorum

### 6.2 常见故障与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 全集群一直 LOOKING、无 leader | 存活 participant 不过半；election 端口不通；server.X/myid 错；网络分区 | 确认过半在线；nc 测 election/quorum 端口；核对 myid 与 server.X；看 Notification time out/Cannot open channel |
| 选主反复切换、抖动 | 节点频繁重启/GC 停顿/网络闪断；tickTime/initLimit/syncLimit 不合理；Z4 恢复超时打回 LOOKING | 查 New election 频率与 GC/磁盘；合理设 tickTime、initLimit、syncLimit；修网络；扩 observer 不解决 quorum 故障 |
| 选举慢 | notTimeout 指数退避到 60s；建连/回包慢；数据日志大导致读 lastZxid 慢 | 查 election 端口连通；控制快照/日志规模（Z7）；按日志时间戳定位广播、接收、同步段 |
| 启动直接报错 | myid 不在 server.X（My id X not in the peer list）；initLimit/syncLimit 未配（0 报错）；electionAlg != 3 | 核对 dataDir/myid 与 server.&lt;id&gt;=host:quorumPort:electionPort&#91;:role&#93;；补齐配置 |
| Got connection request ... own ID | 两台节点同 myid | myid 必须唯一；修正重启 |
| 选出的 leader 不是数据最新者？ | 排序按 (peerEpoch,zxid,sid)；数据目录被混用/人为改 epoch 才可能异常 | srvr 看各节点 Zxid/epoch；检查是否从旧备份恢复或改快照；Z4 恢复同步会校验一致性 |
| observer 被计入投票 | server.X 没标 :observer/peerType 未配 | server.X 末尾加 :observer；srvr 确认 Mode: observer |
| 2 节点挂 1 台就不可用 | 普通多数派要求 2 票全到；启动时告警 No server failure will be tolerated | 生产至少 3 个 participant |

### 6.3 关键参数与常量（ZK 3.9.7）

| 参数/项 | 默认/值 | 说明 |
|---|---|---|
| electionAlg | 3（只支持 3） | 3=FastLeaderElection；非 3 抛 ConfigException |
| tickTime | 3000ms | 心跳/超时基本单位 |
| initLimit / syncLimit | 无默认，必须配置（0 报错） | 初始/跟随同步超时 = limit&#42;tickTime；epoch/NEWLEADER 等也受 initLimit 约束（Z4） |
| finalizeWait | 200ms（FastLeaderElection static final） | 凑够多数后再等 200ms 吸收更优提案 |
| zookeeper.fastleader.minNotificationInterval | 200ms | 收票等待下限；默认等于 finalizeWait |
| zookeeper.fastleader.maxNotificationInterval | 60000ms | 退避上限 |
| server.X | host:quorumPort:electionPort（第四段可写 participant 或 observer） | 端口显式（常用 2888:3888）；角色默认 participant；observer 不投票 |
| dataDir/myid | 无默认（文件必需） | 节点 id 数字，必须在 server.X 中且唯一 |
| QuorumMaj 多数 | ackSet.size() &gt; votingMembers.size()/2 | observer 不进 votingMembers；3 节点 2 票、5 节点 3 票 |
| readonlymode.enabled | false（系统属性） | 隔离时允许 LOOKING 启只读服务（Z1）；不参与选主 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ZooKeeper 的 FastLeaderElection 怎么选 leader？"

**良好**：
> LOOKING 节点发起选举：把自己的 (myid, lastLoggedZxid, currentEpoch) 作为提案，把 (leader, zxid, electionEpoch, peerEpoch, state, sid) 的通知广播给所有投票者。收到票时按 (peerEpoch, zxid, sid) 最大更新提案；统计本轮投票，支持同一提案的投票者过半数后，再等 200ms 确认无更高提案，并检查 leader 确实在 LEADING，然后切换成 LEADING/FOLLOWING 进入 Zab 恢复。observer 不投票。3.9.7 只剩 electionAlg=3 的 FastLeaderElection。

**优秀**（补充源码）：
> - QuorumPeer.run：LOOKING → setCurrentVote(makeLEStrategy().lookForLeader())；结束前 setPeerState(proposedLeader, voteSet) 决定 LEADING/FOLLOWING/OBSERVING；异常 updateServerState() 回 LOOKING
> - lookForLeader：recvset（本轮 LOOKING 票）+ outofelection（F/LEADING 历史通知）；logicalclock++、updateProposal(getInitId(), getInitLastLoggedZxid(), getPeerEpoch())、sendNotifications()
> - totalOrderPredicate：先 peerEpoch，再 zxid，再 sid；getWeight(newId)==0 拒绝；electionEpoch 只做轮次隔离
> - 收票/终止：recvset.put(n.sid, Vote)；getVoteTracker(recvset, 当前提案)（当前+下一配置）→ hasAllQuorums()（QuorumMaj: ackSet.size() &gt; votingMembers.size()/2）→ finalizeWait=200ms 无更优 → checkLeader → setPeerState 返回 Vote；leaveInstance 清 recvqueue
> - receivedFollowingNotification：同轮 F/LEADING 通知也进 recvset 计数；否则进 outofelection，过多数 + checkLeader 过则同步 logicalclock 并跟随
> - 超时：notTimeout 200ms 翻倍至 60000ms；haveDelivered() 否则 connectAll()
> - QuorumCnxManager：入站 sid &lt; myId 时关连接并反向 connectOne（sid 大者连小者，每对单连接）；queueSendMap/recvQueue；WorkerSender/WorkerReceiver、loopback、own id 告警
> - 配置：QuorumPeerConfig 对 electionAlg != 3 抛 ConfigException；createElectionAlgorithm case 1/2 抛 UnsupportedOperationException

### 7.2 追问："为什么比较 (peerEpoch, zxid, sid)？两个 epoch 区别？"

> peerEpoch 是候选的 ZXID 高 32 位（第几任 leader），zxid 是它最后日志事务号（数据新旧），sid 是 tie-break；epoch>zxid>id 保证新任期/更全数据优先，结合 Z4 多数派提交与 quorum 交集，不选出丢已提交事务的 leader。electionEpoch 是本机 logicalclock（第几轮），只做轮次隔离（更大同步时钟/清 recvset 重评，更小丢），不参与排名。checkLeader：非自己当选需 leader 状态 LEADING，自己当选需轮次匹配。

### 7.3 追问："为什么等 200ms？什么时候算选完？"

> hasAllQuorums() 后进入 finalizeWait=200ms 窗口：有更优提案就放回队列继续，200ms 内无更优才 setPeerState 返回 Vote；避免刚宣布就收到更高 zxid 的票导致反复选主，代价是过半数后多约 200ms。minNotificationInterval 默认 200ms，超时按 notTimeout = min(notTimeout &lt;&lt; 1, 60000) 退避。

### 7.4 追问："outofelection 是什么？迟到节点为什么不用重选？"

> 已有 leader 时，F/LEADING 节点会给 LOOKING 询问回发 currentVote（带 state/electionEpoch）；迟到节点把非 LOOKING 通知放 outofelection，同一 leader 过多数且 checkLeader 通过（leader 在 LEADING）就直接跟随并同步 logicalclock。避免一个人重启把整个集群拉进无谓的新选举。

### 7.5 追问："QuorumCnxManager 为何能保证每对节点一条连接？myid 配错会怎样？"

> 收到入站连接读对端 sid：sid &lt; myId 则关闭并主动 connectOne(sid)；sid &gt; myId 则保留并起 SendWorker/RecvWorker；最终 sid 大者发起/维持唯一连接。mySid == sid 直接 loopback（自投也计）。myid 重复会 sid == myId 告警/连接反复重建；myid 不在 server.X 会在 QuorumPeer 构造抛 My id X not in the peer list；observer sid 不在 votingMembers，不参与计票。

### 7.6 追问："observer、2 节点、旧 LeaderElection 的情况？"

> observer LearnerType=OBSERVER，不进 votingMembers，初始 id/zxid/peerEpoch 为 Long.MIN_VALUE，不投票，只跟随现 leader。普通多数派 2 节点挂 1 台只剩 1 票，half=1 要求 &gt;1，无法选主；QuorumOracleMaj 只用于特定 Oracle 仲裁场景，不是普通玩法；生产至少 3 个 participant（偶数告警）。3.9.7 已移除旧 `LeaderElection.java`，electionAlg 只认 3，其他值 ConfigException。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 入口/状态 | QuorumPeer.run 的 LOOKING 分支 → makeLEStrategy().lookForLeader()；返回后进 leader.lead()/follower.followLeader()；异常 updateServerState() 回 LOOKING |
| 3.9.7 变化 | 旧 `LeaderElection.java` 移除；electionAlg 只支持 3（默认 3，非 3 ConfigException/UnsupportedOperationException）；实现为 FastLeaderElection + QuorumCnxManager |
| 一轮启动 | recvset/outofelection；logicalclock++；updateProposal(getInitId(), getInitLastLoggedZxid(), getPeerEpoch())；sendNotifications() 给 current+next voters |
| 比较规则 | totalOrderPredicate：peerEpoch → zxid → sid 取最大；electionEpoch 只做轮次隔离（更大同步/清票/重评，更小丢） |
| 终止 | getVoteTracker（当前+下一配置过多数）+ finalizeWait=200ms + checkLeader（非自己需 leader state=LEADING，自己需 logicalclock==electionEpoch）→ setPeerState 返回 Vote |
| 超时/退避 | minNotificationInterval=200ms，翻倍到 maxNotificationInterval=60000ms；空队列时 haveDelivered() 则重发否则 connectAll() |
| outofelection | 迟到节点用 FOLLOWING/LEADING 通知凑多数 + checkLeader 直接跟随现 leader；logicalclock 同步对端轮次；WorkerReceiver 对 LOOKING 询问回 currentVote |
| QuorumCnxManager | election 端口 Listener；sid &lt; myId 关闭入站反向 connectOne（sid 大者连小者，单连接）；queueSendMap/recvQueue；WorkerSender/WorkerReceiver；mySid==sid loopback；own id 告警 |
| 多数/observer | QuorumMaj：ackSet.size() &gt; votingMembers.size()/2；observer 不投票；2 节点无普通多数容错；server.X 第四段可写 participant 或 observer；dataDir/myid 唯一且在列表 |
| 配置 | tickTime=3000；initLimit/syncLimit 无默认必须配置；electionAlg=3；finalizeWait=200ms 不可配；zookeeper.fastleader.min/maxNotificationInterval 200/60000ms |

下一篇：**Z6 · 典型应用：分布式锁与选主**——临时顺序节点、watch 前驱节点、羊群效应与 Curator 实践。

---

*本文源码引用自 Apache ZooKeeper 3.9.7（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）的 FastLeaderElection.java、QuorumCnxManager.java、QuorumPeer.java、QuorumPeerConfig.java、Vote.java、QuorumMaj.java、SyncedLearnerTracker.java、Election.java 等。函数名、常量与默认值以该版本为准。*
