# Kafka 源码深挖 ⑦/10 · ISR、HW 与 Leader Epoch：副本一致性演进

**`acks=all` 到底在等谁？为什么老版本 Kafka 在某些故障下会丢数据？"高水位"和"日志末尾"差了一条街，这个差值就是数据丢失的窗口。而 Leader Epoch 的引入，正是为了把这个窗口关掉。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第七篇（核心篇）。前六篇讲了存储、生产、消费，本篇讲**数据在多个副本上怎么保持一致**——ISR、HW、Leader Epoch 和它们背后的取舍。
>
> **源码版本**：Apache Kafka 3.7.0（tag `3.7.0`），涉及 `core/.../cluster/Partition.scala`、`Replica.scala`、`core/.../server/ReplicaManager.scala`、`AbstractFetcherThread.scala`、`storage/.../epoch/LeaderEpochFileCache.java`、`storage/.../log/UnifiedLog.scala`。

---

## 一、先说人话：LEO、HW 与 ISR

三个词先搞清：

| 名词 | 含义 | 谁维护 |
|---|---|---|
| **LEO**（Log End Offset） | 下一条要写入的 offset，也就是"最后一条 + 1" | 每个副本各自维护 |
| **HW**（High Watermark） | **所有 ISR 成员都已经复制到的位置** | leader 计算后传播给 follower |
| **ISR**（In-Sync Replicas） | 跟得上 leader 的副本集合（包含 leader 自己） | 由 leader 判断/提交 |

**关键关系**：`HW = min(ISR 成员的 LEO)`（简化说法）。所以：

```
leader  LEO: 200  HW: 180
follower LEO: 180  HW: 180
           ↑ 180 之前双方都有（HW），180~200 只在 leader 上
```

**消费者默认（`read_uncommitted`）只能读到 HW 之前**——那部分才是"已被 ISR 确认"的数据。HW 之外的数据，丢了影响更小。

### 1.1 `acks` 的三种取值

| acks | 含义 | 等待 |
|---|---|---|
| `0` | 发出去就返回 | 不等 |
| `1` | 等 leader 写入本地日志 | leader 的 LEO 前进 |
| `all`（-1） | 等 **ISR 全部**复制到该消息 | HW 追上该 offset |

再配合 **`min.insync.replicas`**（默认 1）：如果 ISR 数量小于它，`acks=all` 的写入会被拒绝（`NotEnoughReplicas`），而不是"假装成功"。

---

## 二、背景：副本之间怎么同步

Follower 副本**主动**向 leader 发 fetch 请求（和消费者一样，只是身份是副本）：

```
Follower（ReplicaFetcherThread）
   │  FetchRequest(fetchOffset = 自己的 LEO)
   ▼
Leader
   ├─ 把请求当一次读取：返回数据
   ├─ 更新它记录的 follower 状态：logEndOffset = fetchOffset + 返回字节
   └─ 重新计算 HW（maybeIncrementLeaderHW）
Follower 收到数据
   ├─ 写入本地日志（LEO 前进）
   └─ 更新自己的 HW
```

**两个"时间"决定 ISR**：

- **leader 记录 follower 的 LEO**：follower 每次 fetch 都告诉 leader 自己读到哪了
- **`lastCaughtUpTimeMs`**：follower 最近一次完全追平 leader 的时间

```scala
// core/src/main/scala/kafka/cluster/Replica.scala
def isCaughtUp(leaderEndOffset: Long,
               currentTimeMs: Long,
               replicaMaxLagMs: Long): Boolean = {
  leaderEndOffset == logEndOffset || currentTimeMs - lastCaughtUpTimeMs <= replicaMaxLagMs
}
```

**相关默认值**（`KafkaConfig.scala` / `LogConfig.java`）：

```scala
val ReplicaLagTimeMaxMs = 30000L          // replica.lag.time.max.ms：30 秒
val ReplicaFetchWaitMaxMs = 500
val NumReplicaFetchers = 1
```
```java
// storage/src/main/java/org/apache/kafka/storage/internals/log/LogConfig.java
public static final int DEFAULT_MIN_IN_SYNC_REPLICAS = 1;
public static final boolean DEFAULT_UNCLEAN_LEADER_ELECTION_ENABLE = false;
```

---

## 三、核心数据结构

![ISR、HW 与 Leader Epoch](07-ISR与副本一致性-figs/fig1-replication.png)

### 3.1 Partition 的副本状态

`Partition` 保存了：

- **`partitionState`**（不可变快照）：isr、leader、leaderEpoch、partitionEpoch
- **`remoteReplicasMap`**：其他副本的 `Replica` 状态
- **`leaderReplicaIdOpt`**：谁是 leader
- **`leaderLog`**：本地日志（只有 leader 是本机时才有）

`Replica` 里存着 leader 视角下这个 follower 的 `logEndOffsetMetadata` 和 `lastCaughtUpTimeMs`。

### 3.2 UnifiedLog 上的两个水位

- **`logEndOffsetMetadata`**：本地 LEO
- **`highWatermarkMetadata`**：本地 HW
- **`leaderEpochCache`**：Leader Epoch 的序列（后面讲）

### 3.3 LeaderEpochFileCache

每个分区有一个 `leader-epoch-checkpoint` 文件，记录**每个 leader epoch 的起始 offset**：

```java
// storage/src/main/java/org/apache/kafka/storage/internals/epoch/LeaderEpochFileCache.java
/**
 * Assigns the supplied Leader Epoch to the supplied Offset
 * Once the epoch is assigned it cannot be reassigned
 */
public void assign(int epoch, long startOffset) {
    EpochEntry entry = new EpochEntry(epoch, startOffset);
    if (assign(entry)) {
        log.debug("Appended new epoch entry {}. Cache now contains {} entries.", entry, epochs.size());
        writeToFile(true);
    }
}
```

**`(epoch, startOffset)`** 的含义：从这个 offset 开始，leader 是第 `epoch` 代。根据 epoch 可以问 leader："这个 epoch 的结束 offset 是多少？"

---

## 四、关键流程

### 4.1 推进 HW：maybeIncrementLeaderHW

Leader 每次 append 或收到 follower fetch 后，都会尝试推进 HW：

```scala
// core/src/main/scala/kafka/cluster/Partition.scala
private def maybeIncrementLeaderHW(leaderLog: UnifiedLog, currentTimeMs: Long = time.milliseconds): Boolean = {
    if (isUnderMinIsr) {
        trace(s"Not increasing HWM because partition is under min ISR(ISR=${partitionState.isr}")
        return false
    }
    ...
    val leaderLogEndOffset = leaderLog.logEndOffsetMetadata
    var newHighWatermark = leaderLogEndOffset
    remoteReplicasMap.values.foreach { replica =>
        val replicaState = replica.stateSnapshot

        def shouldWaitForReplicaToJoinIsr: Boolean = {
            replicaState.isCaughtUp(leaderLogEndOffset.messageOffset, currentTimeMs, replicaLagTimeMaxMs) &&
            isReplicaIsrEligible(replica.brokerId)
        }

        // 注意这里是 "maximal ISR"：正在追上、尚未加入 ISR 的副本也要算进去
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

1. **`isUnderMinIsr` 时 HW 不前进**（ISR 不足 min ISR 时，不再对外承诺新数据的提交）
2. 计算 HW 时用的是 **`maximalIsr`**（ISR ∪ 正在追赶的副本），所以追赶中的副本不会拖低 HW，但也不会在没追上时就把它算作已提交

### 4.2 ISR 收缩：谁在拖后腿

```scala
// Partition.scala（maybeShrinkIsr 节选）
val outOfSyncReplicaIds = getOutOfSyncReplicas(replicaLagTimeMaxMs)
...
info(s"Shrinking ISR from ${partitionState.isr.mkString(",")} to $newIsrLog. " +
  s"Leader: (highWatermark: ${leaderLog.highWatermark}, " +
  s"endOffset: ${leaderLog.logEndOffset}). " +
  s"Out of sync replicas: $outOfSyncReplicaLog.")
```

```scala
// Partition.scala
def getOutOfSyncReplicas(maxLagMs: Long): Set[Int] = {
    val current = partitionState
    if (!current.isInflight) {
        val candidateReplicaIds = current.isr - localBrokerId
        val currentTimeMs = time.milliseconds()
        val leaderEndOffset = localLogOrException.logEndOffset
        candidateReplicaIds.filter(replicaId => isFollowerOutOfSync(replicaId, leaderEndOffset, currentTimeMs, maxLagMs))
    } else {
        Set.empty
    }
}
```

**源码注释给了两种"跟不上"的情况**：

1. **Stuck follower**：LEO 超过 `replica.lag.time.max.ms` 没更新（比如进程卡死）
2. **Slow follower**：一直在 fetch，但没在 `maxLagMs` 内追上过 leader 的 LEO

判定都靠 `Replica.isCaughtUp`：**LEO 追平了，或者"最近一次追平的时间"在 `replicaLagTimeMaxMs` 内**。

**ISR 变更要经 controller 确认**（3.7）：

```scala
// Partition.scala
private def submitAlterPartition(proposedIsrState: PendingPartitionChange): CompletableFuture[LeaderAndIsr] = {
    debug(s"Submitting ISR state change $proposedIsrState")
    val future = alterIsrManager.submit(
      new TopicIdPartition(topicId.getOrElse(Uuid.ZERO_UUID), topicPartition),
      proposedIsrState.sentLeaderAndIsr,
      controllerEpoch
    )
    ...
}
```

**Leader 不是自己就把 ISR 改了**——它提出变更（`AlterPartition` 请求），由 controller 确认后生效。同时 `partitionState.isInflight` 保证同一时间只有一个 ISR 变更在飞。

### 4.3 ISR 扩展：追上了就回来

```scala
// Partition.scala（needsExpandIsr）
private def needsExpandIsr(followerReplica: Replica): Boolean = {
    canAddReplicaToIsr(followerReplica.brokerId) && isFollowerInSync(followerReplica)
}

private def isFollowerInSync(followerReplica: Replica): Boolean = {
    leaderLogIfLocal.exists { leaderLog =>
      val followerEndOffset = followerReplica.stateSnapshot.logEndOffset
      followerEndOffset >= leaderLog.highWatermark && leaderEpochStartOffsetOpt.exists(followerEndOffset >= _)
    }
}
```

**恢复条件**：follower 的 LEO 至少追上 leader 的 **HW**，并且在当前 leader epoch 的起始 offset 之后（不能在旧 epoch 的数据里"假装追平"）。

### 4.4 acks=all 与 min.insync.replicas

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

`ReplicaManager` 只认三种 acks：

```scala
// ReplicaManager.scala
private def isValidRequiredAcks(requiredAcks: Short): Boolean = {
    requiredAcks == -1 || requiredAcks == 1 || requiredAcks == 0
}
```

`acks=all` 且 ISR 足够时，响应会进入 `delayedProducePurgatory`——**等 HW 追上这条消息的 offset 才返回**。所以 `acks=all` 的语义是：

> 请求成功 = 这条消息已经被**当前 ISR 的所有副本**复制（HW 已覆盖它）

**注意"当前 ISR"**：如果 ISR 缩水了（比如剩 leader 一个），而 `min.insync.replicas=1`，那么 `acks=all` 也会成功——**此时只保证写到 leader 一人**。这就是为什么生产上要配合 `replication.factor=3 + min.insync.replicas=2`。

### 4.5 Leader Epoch：修掉"按 HW 截断"的老问题

前面说了：follower 落后或挂了，重新追上 leader 时可能要**截断**自己多出来的日志。

**没有 Leader Epoch 时**，follower 只能按 **HW** 截断。但 HW 是**异步传播**的——它只是"上一次算出来的一个数"，不精确对应"两个副本日志真正一致的前缀"。在切换 leader 的故障序列下，两个副本可能在**同一个 offset 上拥有不同的记录**（日志分歧），按 HW 截断无法可靠处理。

**Leader Epoch 的做法**：给每段历史标上"第几代 leader"：

```
leader-epoch-checkpoint:
  epoch 0 -> startOffset 0
  epoch 1 -> startOffset 100
  epoch 2 -> startOffset 180
```

Follower 发现自己的 LEO 超出 leader 时，不再拍脑袋截到 HW，而是**发 `OffsetsForLeaderEpoch` 问 leader**："epoch X 的日志到哪个 offset 结束？" leader 从自己的 `leaderEpochCache` 回答：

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
            // We have at least one previous epoch and one subsequent epoch. The result is the first prior epoch
            // and the starting offset of the first subsequent epoch.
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

```scala
// AbstractFetcherThread.scala（maybeTruncate 入口）
private def maybeTruncate(): Unit = {
    val (partitionsWithEpochs, partitionsWithoutEpochs) = fetchTruncatingPartitions()
    if (partitionsWithEpochs.nonEmpty) {
        truncateToEpochEndOffsets(partitionsWithEpochs)
    }
    if (partitionsWithoutEpochs.nonEmpty) {
        truncateToHighWatermark(partitionsWithoutEpochs)
    }
}
```

**有 epoch 就按 epoch 截断；没有 epoch（旧协议兼容路径）才退回按 HW 截断。**

另外，3.7 的 Fetch 请求会带 **`currentLeaderEpoch`** 和 **`lastFetchedEpoch`**——leader 据此可以拒绝过期 fenced leader 的请求（`FENCED_LEADER_EPOCH`），也能检测 follower 的日志是否已经与当前 leader 产生分歧。这是 KIP-320 的增强。

### 4.6 一次 follower fetch 的状态更新：updateFollowerFetchState

leader 收到 follower 的 fetch 请求后，会更新这个 follower 的状态，并顺手尝试扩 ISR 和推进 HW：

```scala
// Partition.scala（updateFollowerFetchState 节选）
inReadLock(leaderIsrUpdateLock) {
  replica.updateFetchStateOrThrow(
    followerFetchOffsetMetadata,
    followerStartOffset,
    followerFetchTimeMs,
    leaderEndOffset,
    brokerEpoch
  )
}
...
// Check if this in-sync replica needs to be added to the ISR.
maybeExpandIsr(replica)

// check if the HW of the partition can now be incremented
// since the replica may already be in the ISR and its LEO has just incremented
val leaderHWIncremented = if (prevFollowerEndOffset != replica.stateSnapshot.logEndOffset) {
  inReadLock(leaderIsrUpdateLock) {
    leaderLogIfLocal.exists(leaderLog => maybeIncrementLeaderHW(leaderLog, followerFetchTimeMs))
  }
} else {
  false
}

// some delayed operations may be unblocked after HW or LW changed
if (leaderLWIncremented || leaderHWIncremented)
  tryCompleteDelayedRequests()
```

**一次 fetch 触发四件事**：更新 follower 的 LEO 与追平时间 → 尝试扩展 ISR → 尝试推进 HW → HW/LW 变了就唤醒挂起的延迟请求（`DelayedProduce`、`DelayedFetch`、`DelayedDeleteRecords`）。

### 4.7 数值走一遍：ISR 收缩如何影响 HW 和 acks

```
t0: ISR = {L, B, C}
    L: LEO 100  B: LEO 100  C: LEO 100   → HW = 100

t1: L 追加到 150；B 追到 130；C 停在 100
    → HW = min(150, 130, 100) = 100      ← C 拖住了 HW

t2: C 超过 replica.lag.time.max.ms 没追上 → 收缩 ISR 为 {L, B}
    → HW 重算 = min(150, 130) = 130      ← 消费者的可见位置前进了

t3: C 追到 140（≥ HW，且当前 epoch）→ 扩展 ISR 为 {L, B, C}
    → HW 暂时还是 130（C 的 140 已不低于，但要在 ISR 中参与计算后的下一次推进）
```

**收缩 ISR 不只是"踢掉慢副本"——它会立刻改变 HW 的位置**，所以也会改变消费者能读到哪里、以及 `acks=all` 何时返回。这就是 ISR 抖动会"牵连"吞吐和延迟的原因。

---

## 五、设计取舍

### 5.1 acks 三档：延迟 vs 持久性

| acks | 延迟 | 丢数据窗口 |
|---|---|---|
| 0 | 最低 | 发出去就不管，丢的可能性最大 |
| 1 | 中 | leader 写成功但还没复制就挂 → 丢 |
| all | 最高 | 等 ISR 全部复制，但 ISR 缩水后仍可能只剩 leader |

**没有免费的可靠性**：`acks=all` 要等一次网络往返 + 所有 ISR 的副本；吞吐和延迟都要付出代价。

### 5.2 min.insync.replicas 与复制因子

- `replication.factor=3` + `min.insync.replicas=2`：允许 1 个副本挂，写入仍成功
- `min.insync.replicas=3`：任何 1 个副本挂，`acks=all` 写入就失败（`NotEnoughReplicas`）——更安全但可用性差
- 如果 `replication.factor=3` 但 `min.insync.replicas=1`，`acks=all` 在 ISR 只剩 leader 时也会成功

**这是"一致性/持久性"和"可用性"的取舍，和 CAP 的思路一致。**

### 5.3 unclean leader election

`unclean.leader.election.enable`（默认 `false`）：当 ISR 全挂时，是否允许从非 ISR 副本里选一个当 leader。

- **false**：宁可分区不可用，也不丢数据
- **true**：可能丢数据（非 ISR 副本没有全部数据）

默认 `false` 是偏向一致性的选择——**Kafka 的定位是"数据不能丢"优先**。

### 5.4 ISR 为什么由 controller 统一管

如果每个 leader 自己改 ISR，多个 leader 对同一分区的 ISR 可能有不同认知（脑裂）。把 ISR 变更提交给 controller（`AlterPartition`），由它统一写入元数据、广播 `LeaderAndIsr`，保证全局一致。

### 5.5 Leader Epoch 的代价

- 每个分区多一个 `leader-epoch-checkpoint` 文件
- follower 截断前要多发一次 `OffsetsForLeaderEpoch` 请求
- 协议的版本兼容（`FetchRequest` 的 `lastFetchedEpoch`、`OffsetsForLeaderEpoch` API）

**收益**：日志分歧的截断变精确，不再依赖异步传播的 HW；还能做 leader fencing。

### 5.6 HW 之外：事务场景的 LSO

`read_uncommitted` 的消费者读到 HW 之前；但事务引入了另一个水位 **LSO（Last Stable Offset）**——第一个未决事务的起点：

```scala
// core/src/main/scala/kafka/log/UnifiedLog.scala
def lastStableOffset: Long = {
  firstUnstableOffsetMetadata match {
    case Some(offsetMetadata) if offsetMetadata.messageOffset < highWatermark =>
      offsetMetadata.messageOffset
    case _ => highWatermark
  }
}
```

- **没有进行中的事务**：LSO = HW
- **有事务没提交/中止**：LSO 停在它开始的地方，`read_committed` 只能读到 LSO 之前

所以 `acks=all` 保证的是"已复制"，而"事务可见"还要看 LSO（K4 讲过 `read_committed`）。

---

## 六、生产视角

### 6.1 推荐配置组合

```properties
# topic 级别
replication.factor=3
min.insync.replicas=2

# producer 级别
acks=all

# broker 级别
unclean.leader.election.enable=false
replica.lag.time.max.ms=30000
```

**为什么是 3/2/`acks=all`**：可以容忍 1 个副本失败，写入仍成功且不丢；要连挂 2 个副本，才会影响可用性。

### 6.2 监控 ISR 相关指标

- **`UnderReplicatedPartitions`**：副本数不足的分区数（最重要的可靠性指标）
- **`UnderMinIsrPartitionCount`**：ISR 低于 min ISR 的分区数
- **`IsrShrinksPerSec` / `IsrExpandsPerSec`**：ISR 抖动频率
- **`OfflinePartitionsCount`**：没有 leader 的分区数

### 6.3 ISR 抖动排查

ISR 频繁 shrink/expand 通常是 follower 跟不上：

- **网络**：follower 到 leader 带宽不足 / 跨机房
- **磁盘**：follower 磁盘慢、写满（日志写不进去）
- **GC**：broker JVM 长时间停顿
- **`replica.lag.time.max.ms` 太小**：正常波动也被判为掉队

### 6.4 常见错误

| 错误 | 含义 | 处理 |
|---|---|---|
| `NotEnoughReplicas` | ISR 大小 < min.insync.replicas，写入被拒 | 检查副本健康、ISR 数量 |
| `NotEnoughReplicasAfterAppend` | 写入后 ISR 不足，未满足 acks=all | 同上 |
| `FENCED_LEADER_EPOCH` | 请求携带的 leader epoch 过期 | follower 刷新 leader 信息 |
| `UNKNOWN_LEADER_EPOCH` | 请求的 epoch 比当前 leader 的新 | 更新元数据 |

### 6.5 查看分区的 ISR

```bash
kafka-topics.sh --bootstrap-server localhost:9092 \
  --describe --topic mytopic

# 输出里的 Isr: 1,2,3 就是当前 ISR
```

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："acks=all 能保证消息不丢吗"

**及格**：
> `acks=all` 会等所有 ISR 副本都确认收到。

**良好**：
> 要分情况：
> 1. `acks=all` 等的是**当前 ISR** 全部确认，配合 `min.insync.replicas` 防止 ISR 缩水后仍写入
> 2. 如果 ISR 只剩 leader（`min.insync.replicas=1`），`acks=all` 也等于单副本写，leader 挂就丢
> 3. `unclean.leader.election.enable=false` 保证不从不合格的副本选 leader
> 4. 还要看副本因子：`replication.factor=3 + min.insync.replicas=2 + acks=all` 才算比较稳

**优秀**：
> 补充源码：
> - lead 写前检查 `inSyncSize < minIsr && requiredAcks == -1` → 抛 `NotEnoughReplicasException`
> - 写完后请求进 `delayedProducePurgatory`，等 HW 追上才返回
> - HW 由 `maybeIncrementLeaderHW` 算：从 leader LEO 开始，对 `maximalIsr` 的副本取 min LEO；ISR 不足 min ISR 时不推进 HW
> - ISR 收缩看 `Replica.isCaughtUp`：LEO 追平或 `currentTimeMs - lastCaughtUpTimeMs <= replica.lag.time.max.ms`
> - ISR 扩展要求 follower LEO ≥ leader HW 且 ≥ 当前 leader epoch 的起始 offset
> - ISR 变更通过 `AlterPartition` 交给 controller 确认，不单方生效

### 7.2 追问："为什么需要 Leader Epoch"

> 老版本用 **HW** 来截断 follower 多出来的日志。但 HW 是异步传播的，不精确对应"两个副本真正一致的前缀"；在 leader 切换的故障下，副本可能在同一个 offset 上有不同 epoch 的数据（日志分歧），按 HW 截断会截错。
>
> Leader Epoch 记录每个 epoch 的起始 offset；follower 重连后发 `OffsetsForLeaderEpoch` 问 leader"你的 epoch X 到哪个 offset 结束"，按这个精确边界截断。3.7 的 Fetch 请求也带 `currentLeaderEpoch` / `lastFetchedEpoch`，能检测分歧和 fence 过期 leader。

### 7.3 追问："`unclean.leader.election.enable` 为什么默认 false"

> 它允许从非 ISR 副本选 leader，可能丢数据。Kafka 默认偏向"不丢数据"，宁可分区不可用等 ISR 恢复。开启它换可用性，代价是可能丢消息。

### 7.4 面试追问："消费者能看到 HW 之后的数据吗"

> 不能。默认 `read_uncommitted` 的消费者只能读到 HW 之前；`read_committed` 更严格，只能读到 LSO 之前（防止读到未决事务的数据）。HW（以及 LSO）之后的数据只存在于 leader 和部分 ISR follower 的本地日志里，尚未被"提交"。

---

## 八、写在最后

副本一致性这一篇的主线，是**"在异步复制中定义什么是已提交"**：

1. **LEO** 是每个副本自己的位置
2. **ISR** 是"跟得上的副本集合"，靠 `replica.lag.time.max.ms` 的追平时间判定
3. **HW** 是"ISR 都复制到的位置"，消费者只能看到它之前
4. **acks=all** 等 HW 覆盖这条消息；`min.insync.replicas` 保证 ISR 不能缩得太过
5. **Leader Epoch** 修正了"用 HW 截断日志"的缺陷，让故障后的日志对齐精确可靠

**这些机制背后是一个朴素的交易**：要"不丢数据"，就得在延迟/可用性上付代价；要"高可用"，就得多副本、就要处理副本落后和 leader 切换。Kafka 把交易显式地交给配置——`acks`、`min.insync.replicas`、`unclean.leader.election.enable`。

下一篇：**K8 · Controller 与元数据管理：Kafka 的大脑**——Controller 的选举、分区状态变更、KRaft 模式。

---

*本文源码引用自 Apache Kafka 3.7.0（tag `3.7.0`）的 `Partition.scala`、`Replica.scala`、`ReplicaManager.scala`、`AbstractFetcherThread.scala`、`LeaderEpochFileCache.java`、`UnifiedLog.scala`、`KafkaConfig.scala`、`LogConfig.java`。函数名以该版本为准。*
