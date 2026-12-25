# Kafka 源码深挖 ⑦/10 · ISR、HW 与 Leader Epoch：副本一致性演进

**acks=all 到底在等谁？为什么老版本 Kafka 在某些故障下会丢数据？"高水位"和"日志末尾"差了一条街，这个差值就是数据丢失的窗口。而 Leader Epoch 的引入，正是为了把这个窗口关掉。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第七篇（核心篇）。前六篇讲了存储、生产、消费，本篇讲**数据在多个副本上怎么保持一致**——ISR、HW、Leader Epoch 和它们背后的取舍。
>
> **源码版本**：Apache Kafka 3.7.0（tag 3.7.0），涉及 core/.../cluster/Partition.scala、Replica.scala、core/.../server/ReplicaManager.scala、AbstractFetcherThread.scala、storage/.../epoch/LeaderEpochFileCache.java、storage/.../log/UnifiedLog.scala。
>
> **注意**：本文以 Kafka 3.7 的经典副本协议为准。3.7 里还有 KRaft、增量元数据等演进（K8），但"leader 维护 ISR、HW，follower 主动 fetch、按 Leader Epoch 截断"这条数据面主线在 3.7 仍然成立。

---

## 一、先说人话：LEO、HW 与 ISR

三个词先搞清：

| 名词 | 含义 | 谁维护 |
|---|---|---|
| **LEO**（Log End Offset） | 下一条要写入的 offset，也就是"最后一条 + 1" | 每个副本各自维护 |
| **HW**（High Watermark） | **所有 ISR 成员都已经复制到的位置** | leader 计算后传播给 follower |
| **ISR**（In-Sync Replicas） | 跟得上 leader 的副本集合（包含 leader 自己） | 由 leader 判断、controller 确认 |

**关键关系（简化说法）**：HW = min(ISR 成员的 LEO)。它的直觉是：**HW 之前的数据，至少能被当前 ISR 中的每一个副本重新读出来**；HW 之后的数据可能只存在于 leader 或部分 follower 本地，还不算"已提交"。

示例：leader 的 LEO 是 200，follower 的 LEO 是 180，则 HW 是 180。消费者默认（read_uncommitted）只能读到 180 之前（offset < 180）；180~199 这几条，只有 leader 有，leader 若在此刻挂掉并且无法恢复，它们就会丢。

### 1.1 消费者看到的边界

默认消费者用 read_uncommitted，能读到 HW 之前的数据。这里有两个容易混淆的点：

- **HW 不是 leader 的 LEO**：leader 写入成功不等于副本都复制成功了。
- **HW 不是"已经持久化到磁盘"**：它是"当前 ISR 已复制到"的逻辑位置；Kafka 依赖副本数和随后的一致性协议保证持久性，而不是等所有 follower fsync。

### 1.2 acks 的三种取值

| acks | 含义 | 等待 |
|---|---|---|
| 0 | 发出去就返回 | 不等 |
| 1 | 等 leader 写入本地日志 | leader 的 LEO 前进 |
| all（-1） | 等 **ISR 全部**复制到该消息 | HW 追上这条消息的 offset |

再配合 **min.insync.replicas**（broker 默认 1）：如果 ISR 数量小于它，acks=all 的写入会被拒绝（NotEnoughReplicas），而不是"假装成功"。

**为什么 acks=all 单独不够？** 因为 ISR 会缩水。如果 ISR 只剩 leader 一个，且 `min.insync.replicas=1`，acks=all 也会成功——这时它实际上只写了一个副本。所以生产上推荐 replication.factor=3、min.insync.replicas=2、acks=all 一起用。

还要注意：acks=all 等的是副本把数据 fetch 到本地并推进 LEO，**不是等 follower 把数据 fsync 到磁盘**。Kafka 的持久性主要靠"多副本 + 不丢已提交前缀"，而不是单机同步刷盘。因此副本数、minISR、unclean 选举三者要一起看，单看 acks=all 会得出过于乐观的结论。

---

## 二、背景：副本之间怎么同步

Follower 副本**主动**向 leader 发 fetch 请求（和消费者一样，只是身份是副本）：

1. Follower 的 ReplicaFetcherThread 带上 fetchOffset = 自己的 LEO，向 leader 发 FetchRequest。
2. Leader 把它当一次读取：返回数据，同时更新它记录的 follower 状态：logEndOffset = fetchOffset + 返回字节。
3. Leader 在 maybeIncrementLeaderHW 里重算 HW，可能推进。
4. Follower 收到数据写入本地日志，LEO 前进，更新自己的 HW。

**两个"时间"决定 ISR**：

- **leader 记录 follower 的 LEO**：follower 每次 fetch 都告诉 leader 自己读到哪了。
- **lastCaughtUpTimeMs**：follower 最近一次完全追平 leader 的时间。

`Replica.isCaughtUp` 的判断是：

```java
// core/.../cluster/Replica.scala
def isCaughtUp(leaderEndOffset: Long,
               currentTimeMs: Long,
               replicaMaxLagMs: Long): Boolean = {
  leaderEndOffset == logEndOffset || currentTimeMs - lastCaughtUpTimeMs <= replicaMaxLagMs
}
```

两个条件满足一个就算"跟得上"：要么这次 fetch 时 LEO 正好等于 leader 的 LEO（追平），要么距上次追平的时间还没超过 replica.lag.time.max.ms。第二个条件很重要——leader 还在不停写，follower 不可能永远和 leader 的 LEO 相等；只要它在最近一个阈值窗口内追上过，就仍算同步中。

**相关默认值**：

| 参数 | 默认 | 作用 |
|---|---|---|
| replica.lag.time.max.ms | 30000 | follower 多久没追上就移出 ISR |
| replica.fetch.wait.max.ms | 500 | follower fetch 等数据的最大等待 |
| num.replica.fetchers | 1 | 每个 broker 的副本抓取线程数 |
| min.insync.replicas | 1（broker 默认） | acks=all 要求的 ISR 下限 |
| unclean.leader.election.enable | false | 是否允许从非 ISR 选 leader |

min.insync.replicas 的 broker 默认是 1，但它是**主题级配置**，生产环境通常覆盖成 2。不要因为 broker 默认值是 1 就以为"默认配置最安全"——它只是"最宽松、最可用"的默认。

---

## 三、核心数据结构

![ISR、HW 与 Leader Epoch](07-ISR与副本一致性-figs/fig1-replication.png)

### 3.1 Partition 的副本状态

Partition 保存了：

- **partitionState**（不可变快照）：isr、leader、leaderEpoch、partitionEpoch
- **remoteReplicasMap**：其他副本的 Replica 状态
- **leaderReplicaIdOpt**：谁是 leader
- **leaderLog**：本地日志（只有 leader 是本机时才有）

Replica 里存着 leader 视角下这个 follower 的 logEndOffsetMetadata 和 lastCaughtUpTimeMs。Partition 用不可变快照 + 读锁来避免"读 ISR 时它正在变"的竞态：要么看到变更前的 ISR，要么看到变更后的 ISR，不会看到半更新的集合。

### 3.2 UnifiedLog 上的两个水位

- **logEndOffsetMetadata**：本地 LEO
- **highWatermarkMetadata**：本地 HW
- **leaderEpochCache**：Leader Epoch 的序列

HW 是本地的，leader 和 follower 可能短暂不同：leader 先算出来，再通过 fetch 响应和后续拉取传播给 follower；follower 更新自己的 HW 需要时间和下一次 fetch。**所以"HW 在集群里是一个正在收敛的值"，不是某一刻所有副本严格一致的单一数字。**

### 3.3 LeaderEpochFileCache

每个分区有一个 leader-epoch-checkpoint 文件，记录**每个 leader epoch 的起始 offset**：

`assign(epoch, startOffset)` 把新的 (epoch, startOffset) 追加进缓存，已经存在的 epoch 不允许重新赋值；写成功后同步到 leader-epoch-checkpoint 文件。这个"只增不改"的约束让 epoch 序列本身成为一份不可回退的历史。

**(epoch, startOffset) 的含义**：从这个 offset 开始，leader 是第 epoch 代。epoch 单调递增，写入后不可改——它是一条只追加的"leader 代际日志"。根据 epoch 可以问 leader："这个 epoch 的结束 offset 是多少？" 这正是后面精确截断分歧日志的基础。

### 3.4 ISR 的不变量

- ISR 一定包含当前 leader；正常情况下还包含跟得上的 follower。
- ISR 收缩、扩展都不是 leader 自己拍板：leader 提出变更，由 controller 确认并广播（3.7 的 AlterPartition）。
- HW 不会超过 leader 的 LEO，也不会超过任一参与计算的副本 LEO。
- 消费者的可见位置受 HW（以及事务场景的 LSO）限制，而不是看 leader 自己写到哪。

---

## 四、关键流程

![一次副本写入与 acks=all：fetch、HW 与延迟响应](07-ISR与副本一致性-figs/fig2-replication-ack.png)

### 4.1 Leader 收到 follower fetch 后更新状态

Leader 收到 follower 的 fetch 请求后，updateFollowerFetchState 会做四件事：

1. 更新该 follower 的 logEndOffset、lastCaughtUpTimeMs 等状态
2. 尝试扩展 ISR（maybeExpandIsr）
3. 尝试推进 HW（maybeIncrementLeaderHW）
4. 如果 HW/LW 变了，唤醒挂起的延迟请求（DelayedProduce、DelayedFetch 等）

这一步是整条链路的枢纽：**follower 的一次 fetch 不只是"拉数据"，还告诉 leader "我追到哪儿了"，进而可能改变 HW、ISR 和挂起请求的结果。**

### 4.2 推进 HW：maybeIncrementLeaderHW

```scala
// core/.../cluster/Partition.scala
private def maybeIncrementLeaderHW(leaderLog: UnifiedLog, currentTimeMs: Long = time.milliseconds): Boolean = {
    if (isUnderMinIsr) {
        trace(s"Not increasing HWM because partition is under min ISR(ISR=${partitionState.isr}")
        return false
    }
    val leaderLogEndOffset = leaderLog.logEndOffsetMetadata
    var newHighWatermark = leaderLogEndOffset
    remoteReplicasMap.values.foreach { replica =>
        val replicaState = replica.stateSnapshot

        def shouldWaitForReplicaToJoinIsr: Boolean = {
            replicaState.isCaughtUp(leaderLogEndOffset.messageOffset, currentTimeMs, replicaLagTimeMaxMs) &&
            isReplicaIsrEligible(replica.brokerId)
        }

        // 这里是 "maximal ISR"：正在追上、尚未加入 ISR 的副本也要算进去
        if (replicaState.logEndOffsetMetadata.messageOffset < newHighWatermark.messageOffset &&
            (partitionState.maximalIsr.contains(replica.brokerId) || shouldWaitForReplicaToJoinIsr)
        ) {
            newHighWatermark = replicaState.logEndOffsetMetadata
        }
    }
    leaderLog.maybeIncrementHighWatermark(newHighWatermark) match { ... }
}
```

**两个细节**：

1. **isUnderMinIsr 时 HW 不前进**（ISR 不足 min ISR 时，不再对外承诺新数据的提交）
2. 计算 HW 时用的是 **maximalIsr**（ISR ∪ 正在追赶的副本），所以追赶中的副本不会拖低 HW，但也不会在没追上时就把它算作已提交

newHighWatermark 从 leader 的 LEO 开始，逐个用副本的 LEO 取最小。如果某个副本还在 ISR 里，或者它已经追平、有资格加入 ISR，那它就可能成为决定 HW 的那个"最小 LEO"；已经被判定掉队的副本则不参与。这样既能让 HW 正常推进，又不会把未追上的副本"提前算成同步"。

### 4.3 ISR 收缩：谁在拖后腿

maybeShrinkIsr 会找出 out-of-sync 的副本并收缩 ISR：

maybeShrinkIsr 先用 getOutOfSyncReplicas(replicaLagTimeMaxMs) 找出掉队者，再提交 ISR 收缩；日志里会记录 from/to、leader 的 HW/LEO 以及掉队的副本，便于排查"为什么消费者进度突然前进了"。

**源码注释给了两种"跟不上"的情况**：

1. **Stuck follower**：LEO 超过 replica.lag.time.max.ms 没更新（比如进程卡死）
2. **Slow follower**：一直在 fetch，但没在 maxLagMs 内追上过 leader 的 LEO

判定都靠 Replica.isCaughtUp：**LEO 追平了，或者"最近一次追平的时间"在 replicaLagTimeMaxMs 内**。

**ISR 变更要经 controller 确认**（3.7）：

submitAlterPartition 通过 alterIsrManager.submit 发 AlterPartition，携带 topic-partition、proposed ISR 和 controller epoch，等待 controller 返回。

**Leader 不是自己就把 ISR 改了**——它提出变更（AlterPartition 请求），由 controller 确认后生效。partitionState.isInflight 保证同一时间只有一个 ISR 变更在飞。这样做是为了让 controller 掌握唯一的 ISR 版本，避免 old leader 在脑裂时把 ISR 改成对自己有利的集合。

### 4.4 ISR 扩展：追上了就回来

```scala
// Partition.scala（needsExpandIsr 节选）
private def needsExpandIsr(followerReplica: Replica): Boolean = {
    canAddReplicaToIsr(followerReplica.brokerId) && isFollowerInSync(followerReplica)
}

private def isFollowerInSync(followerReplica: Replica): Boolean = {
    leaderLogIfLocal.exists { leaderLog =>
      val followerEndOffset = followerReplica.stateSnapshot.logEndOffset
      followerEndOffset >= leaderLog.highWatermark &&
      leaderEpochStartOffsetOpt.exists(followerEndOffset >= _)
    }
}
```

**恢复条件**：follower 的 LEO 至少追上 leader 的 **HW**，并且在当前 leader epoch 的起始 offset 之后（不能在旧 epoch 的数据里"假装追平"）。为什么不是追到 leader 的 LEO？因为 leader 还在不断写入，要求 follower 立刻追平最新 LEO 会导致它永远加回不了 ISR；追到 HW 意味着它已经拥有"当前已提交"的完整前缀，剩下的尾巴可以边追边作为 follower 存在。

### 4.5 acks=all 与 min.insync.replicas

写请求进来时，leader 先检查 ISR 大小是否够：

```scala
// Partition.scala（appendRecordsToLeader 节选）
val minIsr = effectiveMinIsr(leaderLog)
val inSyncSize = partitionState.isr.size

// Avoid writing to leader if there are not enough insync replicas to make it safe
if (inSyncSize < minIsr && requiredAcks == -1) {
    throw new NotEnoughReplicasException(s"The size of the current ISR ${partitionState.isr} " +
      s"is insufficient to satisfy the min.isr requirement of $minIsr for partition $topicPartition")
}
```

ReplicaManager 只认三种 acks：-1、1、0。acks=all 且 ISR 足够时，响应会进入 delayedProducePurgatory——**等 HW 追上这条消息的 offset 才返回**。

所以 acks=all 的语义是：

> 请求成功 = 这条消息已经被**当前 ISR 的所有副本**复制（HW 已覆盖它）。

**注意"当前 ISR"**：如果 ISR 缩水了（比如剩 leader 一个），而 `min.insync.replicas=1`，那么 acks=all 也会成功——**此时只保证写到 leader 一人**。这就是为什么生产上要配合 replication.factor=3 + min.insync.replicas=2。

### 4.6 Leader Epoch：修掉"按 HW 截断"的老问题

前面说了：follower 落后或挂了，重新追上 leader 时可能要**截断**自己多出来的日志。

**没有 Leader Epoch 时**，follower 只能按 **HW** 截断。但 HW 是**异步传播**的——它只是"上一次算出来的一个数"，不精确对应"两个副本日志真正一致的前缀"。在切换 leader 的故障序列下，两个副本可能在**同一个 offset 上拥有不同的记录**（日志分歧），按 HW 截断无法可靠处理。

**Leader Epoch 的做法**：给每段历史标上"第几代 leader"。例如 leader-epoch-checkpoint 里记录 epoch 0 从 0 开始、epoch 1 从 100 开始、epoch 2 从 180 开始。

Follower 发现自己的 LEO 超出 leader 时，不再拍脑袋截到 HW，而是**发 OffsetsForLeaderEpoch 问 leader**："epoch X 的日志到哪个 offset 结束？" leader 从自己的 leaderEpochCache 回答：

```java
// LeaderEpochFileCache.java（endOffsetFor 节选）
} else {
    Map.Entry<Integer, EpochEntry> higherEntry = epochs.higherEntry(requestedEpoch);
    if (higherEntry == null) {
        epochAndOffset = new AbstractMap.SimpleImmutableEntry<>(UNDEFINED_EPOCH, UNDEFINED_EPOCH_OFFSET);
    } else {
        Map.Entry<Integer, EpochEntry> floorEntry = epochs.floorEntry(requestedEpoch);
        if (floorEntry == null) {
            epochAndOffset = new AbstractMap.SimpleImmutableEntry<>(requestedEpoch, higherEntry.getValue().startOffset);
        } else {
            // 至少有一个更早 epoch 和一个更晚 epoch：结果是第一个更晚 epoch 的 startOffset
            epochAndOffset = new AbstractMap.SimpleImmutableEntry<>(floorEntry.getValue().epoch, higherEntry.getValue().startOffset);
        }
    }
}
```

**"epoch X 的 end offset" = 下一个更晚 epoch 的 startOffset**。因为 epoch 是按 leader 换代递增的，所以找到"下一个 epoch 的起始位置"，就是"当前 epoch 的结尾"。

Follower 拿到结果后截断：

```scala
// AbstractFetcherThread.scala（getOffsetTruncationState 节选）
endOffsetForEpoch(tp, leaderEpochOffset.leaderEpoch) match {
  case Some(offsetAndEpoch) =>
    val followerEndOffset = offsetAndEpoch.offset
    val followerEpoch = offsetAndEpoch.leaderEpoch
    if (followerEpoch != leaderEpochOffset.leaderEpoch) {
      // follower 不认识这个 epoch → 先截到一个中间点，再发一次 epoch 请求
      val intermediateOffsetToTruncateTo = min(followerEndOffset, replicaEndOffset)
      OffsetTruncationState(intermediateOffsetToTruncateTo, truncationCompleted = false)
    } else {
      val offsetToTruncateTo = min(followerEndOffset, leaderEpochOffset.endOffset)
      OffsetTruncationState(min(offsetToTruncateTo, replicaEndOffset), truncationCompleted = true)
    }
  case None => ...
}
```

**有 epoch 就按 epoch 截断；没有 epoch（旧协议兼容路径）才退回按 HW 截断。** 另外，3.7 的 Fetch 请求会带 **currentLeaderEpoch** 和 **lastFetchedEpoch**——leader 据此可以拒绝过期 fenced leader 的请求（FENCED_LEADER_EPOCH），也能检测 follower 的日志是否已经与当前 leader 产生分歧。这是 KIP-320 的增强。

### 4.7 数值走一遍：ISR 收缩如何影响 HW 和 acks

初始 ISR = {L, B, C}，三者 LEO 都为 100，HW = 100。

1. L 追加到 150；B 追到 130；C 停在 100 → HW = min(150, 130, 100) = 100，C 拖住了 HW。
2. C 超过 replica.lag.time.max.ms 没追上 → 收缩 ISR 为 {L, B} → HW 重算 = min(150, 130) = 130，消费者的可见位置前进了。
3. C 追到 140（≥ HW，且在当前 epoch 起始 offset 之后）→ 扩展 ISR 为 {L, B, C}；HW 暂时还是 130，然后在后续推进中按新 ISR 重新计算。

**收缩 ISR 不只是"踢掉慢副本"——它会立刻改变 HW 的位置**，所以也会改变消费者能读到哪里、以及 acks=all 何时返回。这就是 ISR 抖动会"牵连"吞吐和延迟的原因。

---

## 五、设计取舍

![ISR 缩小/扩展与 Leader Epoch 截断的边界决策](07-ISR与副本一致性-figs/fig3-isr-boundary.png)

### 5.1 acks 三档：延迟 vs 持久性

| acks | 延迟 | 丢数据窗口 |
|---|---|---|
| 0 | 最低 | 发出去就不管，丢的可能性最大 |
| 1 | 中 | leader 写成功但还没复制就挂 → 丢 |
| all | 最高 | 等 ISR 全部复制，但 ISR 缩水后仍可能只剩 leader |

**没有免费的可靠性**：acks=all 要等一次网络往返 + 所有 ISR 的副本；吞吐和延迟都要付出代价。

### 5.2 min.insync.replicas 与复制因子

- `replication.factor=3` + min.insync.replicas=2：允许 1 个副本挂，写入仍成功
- min.insync.replicas=3：任何 1 个副本挂，acks=all 写入就失败（NotEnoughReplicas）——更安全但可用性差
- 如果 replication.factor=3 但 min.insync.replicas=1，acks=all 在 ISR 只剩 leader 时也会成功

**这是"一致性/持久性"和"可用性"的取舍，和 CAP 的思路一致。**

还要分清"副本因子"和"ISR"：副本因子是创建分区时确定的静态副本数，ISR 是当前跟得上 leader 的动态集合。UnderReplicatedPartitions 看的是"有副本没跟上"，不是"副本数配置得少"；一个 RF=3 的分区完全可能因为两个 follower 掉队而进入 under-replicated，此时它的副本数量没变，变的是可用副本集合。排查时要把两者交叉着看。

### 5.3 unclean leader election

unclean.leader.election.enable（默认 false）：当 ISR 全挂时，是否允许从非 ISR 副本里选一个当 leader。

- **false**：宁可分区不可用，也不丢数据
- **true**：可能丢数据（非 ISR 副本没有全部数据）

默认 false 是偏向一致性的选择——**Kafka 的定位是"数据不能丢"优先**。

### 5.4 ISR 为什么由 controller 统一管

如果每个 leader 自己改 ISR，多个 leader 对同一分区的 ISR 可能有不同认知（脑裂）。把 ISR 变更提交给 controller（AlterPartition），由它统一写入元数据、广播 LeaderAndIsr，保证全局一致。代价是 ISR 变更多一次 controller 往返，controller 不可用时 ISR 切换会延迟；但换来的是"谁有资格成为 ISR"只有一个权威版本。

### 5.5 Leader Epoch 的代价

- 每个分区多一个 leader-epoch-checkpoint 文件
- follower 截断前要多发一次 OffsetsForLeaderEpoch 请求
- 协议的版本兼容（FetchRequest 的 lastFetchedEpoch、OffsetsForLeaderEpoch API）

**收益**：日志分歧的截断变精确，不再依赖异步传播的 HW；还能做 leader fencing。

### 5.6 HW 之外：事务场景的 LSO

read_uncommitted 的消费者读到 HW 之前；但事务引入了另一个水位 **LSO（Last Stable Offset）**——第一个未决事务的起点：

lastStableOffset 的实现很直接：如果存在未决事务，且它的起始 offset 小于当前 HW，就返回该起点；否则返回 HW。

- **没有进行中的事务**：LSO = HW
- **有事务没提交/中止**：LSO 停在它开始的地方，read_committed 只能读到 LSO 之前

所以 acks=all 保证的是"已复制"，而"事务可见"还要看 LSO（K4 讲过 read_committed）。

### 5.7 为什么数据面不用 Raft 多数派

Kafka 的数据面没有采用 Raft 的"多数派写入即可提交"模型，而是 leader + 动态 ISR。原因主要是吞吐和延迟：数据消息每条都要等多数派，跨机房复制时延迟会明显放大；动态 ISR 只要求当前跟得上的副本集合，配合 min.insync.replicas 控制提交下限，更适合高吞吐日志。

代价是必须正视"ISR 缩水"和"日志分歧"：多数派协议通常靠 term/index 直接比较日志新旧，Kafka 则用 Leader Epoch 记录每代 leader 的起始 offset，再让 follower 按 epoch 精确截断。KRaft 只在**元数据**层使用 Raft quorum，和这里的数据副本协议是两套机制，不要混为一谈。

### 5.8 失败与边界清单

| 场景 | 结果 | 保护机制 |
|---|---|---|
| ISR 数量低于 min ISR | acks=all 写入被拒 | NotEnoughReplicasException |
| ISR 只剩 leader，minISR=1 | acks=all 也能成功，但只写 leader | 生产应设 RF=3、minISR=2 |
| follower 超过 lag 时间没追上 | 被移出 ISR | isCaughtUp + controller 确认 |
| follower 追到 HW 且 epoch 正确 | 可回到 ISR | needsExpandIsr |
| 旧 leader 发来过期 epoch 的 fetch | 被 fence | FENCED_LEADER_EPOCH |
| follower 日志有分歧 | 按 epoch end offset 截断 | OffsetsForLeaderEpoch |
| 长事务未决 | read_committed 停在 LSO | 事务超时/marker（K4） |

---

## 六、生产视角

### 6.1 推荐配置组合

主题级 `replication.factor=3`、min.insync.replicas=2；生产端 acks=all；broker 级 unclean.leader.election.enable=false、replica.lag.time.max.ms=30000。

**为什么是 3/2/acks=all**：可以容忍 1 个副本失败，写入仍成功且不丢；要连挂 2 个副本，才会影响可用性。如果只给 2 副本 + minISR=2，任意一个副本挂都可能写入失败；如果 3 副本但 minISR=1，则失去了"至少两份"的意义。

### 6.2 监控 ISR 相关指标

- **UnderReplicatedPartitions**：副本数不足的分区数（最重要的可靠性指标）
- **UnderMinIsrPartitionCount**：ISR 低于 min ISR 的分区数
- **IsrShrinksPerSec / IsrExpandsPerSec**：ISR 抖动频率
- **OfflinePartitionsCount**：没有 leader 的分区数

还要看 DelayedProduce / 请求延迟：如果 ISR 频繁抖动，即使没有丢数据，acks=all 的 P99 也会被拖高。

### 6.3 ISR 抖动排查

ISR 频繁 shrink/expand 通常是 follower 跟不上：

- **网络**：follower 到 leader 带宽不足 / 跨机房
- **磁盘**：follower 磁盘慢、写满（日志写不进去）
- **GC**：broker JVM 长时间停顿
- **replica.lag.time.max.ms 太小**：正常波动也被判为掉队

不要只盯 broker 的 CPU；副本落后的根因经常在磁盘、网络或 GC，而不是 leader 本身。

### 6.4 常见错误

| 错误 | 含义 | 处理 |
|---|---|---|
| NotEnoughReplicas | ISR 大小 < min.insync.replicas，写入被拒 | 检查副本健康、ISR 数量 |
| NotEnoughReplicasAfterAppend | 写入后 ISR 不足，未满足 acks=all | 同上 |
| FENCED_LEADER_EPOCH | 请求携带的 leader epoch 过期 | follower 刷新 leader 信息 |
| UNKNOWN_LEADER_EPOCH | 请求的 epoch 比当前 leader 的新 | 更新元数据 |

### 6.5 查看分区的 ISR

用 kafka-topics.sh --bootstrap-server localhost:9092 --describe --topic mytopic 查看，输出里的 Isr: 1,2,3 就是当前 ISR。排查时要同时看 Leader、Replicas 和 Isr：Replicas 是副本集合，Isr 是当前同步集合，两者不同说明有副本掉队；如果 ISR 不等于 Replicas，不能简单认为"副本数少了"，而是有副本没跟上。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："acks=all 能保证消息不丢吗"

**及格**：
> acks=all 会等所有 ISR 副本都确认收到。

**良好**：
> 要分情况：
> 1. acks=all 等的是**当前 ISR** 全部确认，配合 min.insync.replicas 防止 ISR 缩水后仍写入
> 2. 如果 ISR 只剩 leader（`min.insync.replicas=1`），acks=all 也等于单副本写，leader 挂就丢
> 3. unclean.leader.election.enable=false 保证不从不合格的副本选 leader
> 4. 还要看副本因子：replication.factor=3 + min.insync.replicas=2 + acks=all 才算比较稳

**优秀**：
> 补充源码：
> - leader 写前检查 inSyncSize &lt; minIsr &amp;&amp; requiredAcks == -1 → 抛 NotEnoughReplicasException
> - 写完后请求进 delayedProducePurgatory，等 HW 追上才返回
> - HW 由 maybeIncrementLeaderHW 算：从 leader LEO 开始，对 maximalIsr 的副本取 min LEO；ISR 不足 min ISR 时不推进 HW
> - ISR 收缩看 Replica.isCaughtUp：LEO 追平或 currentTimeMs - lastCaughtUpTimeMs &lt;= replica.lag.time.max.ms
> - ISR 扩展要求 follower LEO ≥ leader HW 且 ≥ 当前 leader epoch 的起始 offset
> - ISR 变更通过 AlterPartition 交给 controller 确认，不单方生效

### 7.2 追问："为什么需要 Leader Epoch"

> 老版本用 **HW** 来截断 follower 多出来的日志。但 HW 是异步传播的，不精确对应"两个副本真正一致的前缀"；在 leader 切换的故障下，副本可能在同一个 offset 上有不同 epoch 的数据（日志分歧），按 HW 截断会截错。
>
> Leader Epoch 记录每个 epoch 的起始 offset；follower 重连后发 OffsetsForLeaderEpoch 问 leader"你的 epoch X 到哪个 offset 结束"，按这个精确边界截断。3.7 的 Fetch 请求也带 currentLeaderEpoch / lastFetchedEpoch，能检测分歧和 fence 过期 leader。

### 7.3 追问："unclean.leader.election.enable 为什么默认 false"

> 它允许从非 ISR 副本选 leader，可能丢数据。Kafka 默认偏向"不丢数据"，宁可分区不可用等 ISR 恢复。开启它换可用性，代价是可能丢消息。

### 7.4 面试追问："消费者能看到 HW 之后的数据吗"

> 不能。默认 read_uncommitted 的消费者只能读到 HW 之前；read_committed 更严格，只能读到 LSO 之前（防止读到未决事务的数据）。HW（以及 LSO）之后的数据只存在于 leader 和部分 ISR follower 的本地日志里，尚未被"提交"。

---

## 八、写在最后

副本一致性这一篇的主线，是**"在异步复制中定义什么是已提交"**：

1. **LEO** 是每个副本自己的位置
2. **ISR** 是"跟得上的副本集合"，靠 replica.lag.time.max.ms 的追平时间判定
3. **HW** 是"ISR 都复制到的位置"，消费者只能看到它之前
4. **acks=all** 等 HW 覆盖这条消息；min.insync.replicas 保证 ISR 不能缩得太过
5. **Leader Epoch** 修正了"用 HW 截断日志"的缺陷，让故障后的日志对齐精确可靠

**这些机制背后是一个朴素的交易**：要"不丢数据"，就得在延迟/可用性上付代价；要"高可用"，就得多副本、就要处理副本落后和 leader 切换。Kafka 把交易显式地交给配置——acks、min.insync.replicas、unclean.leader.election.enable。

下一篇：**K8 · Controller 与元数据管理：Kafka 的大脑**——Controller 的选举、分区状态变更、KRaft 模式。

---

*本文源码引用自 Apache Kafka 3.7.0（tag 3.7.0）的 `Partition.scala`、Replica.scala、ReplicaManager.scala、AbstractFetcherThread.scala、LeaderEpochFileCache.java、UnifiedLog.scala、KafkaConfig.scala、LogConfig.java。函数名以该版本为准。*
