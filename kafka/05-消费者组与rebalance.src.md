# Kafka 源码深挖 ⑤/10 · 消费者组与 rebalance 协议

**一个分区只能被组内一个消费者消费——那"谁消费哪个分区"由谁决定？新成员加入、成员挂掉、订阅变了，整个组怎么重新分蛋糕？Kafka 的答案是：一个中心化的 GroupCoordinator，加上 JoinGroup → leader 分配 → SyncGroup 三步协议。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第五篇（核心篇）。前四篇讲了存储和生产者，本篇进入**消费端的第一步**：消费者怎么组成一个组、怎么在组内重新分配分区。
>
> **源码版本**：Apache Kafka 3.7.0（tag `3.7.0`），涉及 `core/.../coordinator/group/GroupCoordinator.scala`、`GroupMetadata.scala`、`GroupMetadataManager.scala`、`clients/.../consumer/internals/ConsumerCoordinator.java`、`AbstractCoordinator.java`、`ConsumerConfig.java`、`KafkaConfig.scala`。
>
> **注意**：3.7 里新消费者组协议（KIP-848）还在预览阶段，经典消费者组走的是 `core` 中的 `GroupCoordinator.scala`，本文以经典组为准。

---

## 一、先说人话：消费组和 rebalance 在解决什么

**消费组（consumer group）**解决两件事：

1. **负载均衡**：一个 topic 的多个分区，分给组内多个消费者并行消费
2. **故障转移**：某个消费者挂了，它的分区要让给别人

**rebalance** 就是把分区**重新分配**给组内成员的过程。触发原因很多：

- 新成员加入、成员离开、成员心跳超时
- 订阅的 topic 变了
- topic 的分区数变了（metadata 变化）
- 处理太慢 → poll 超时

整个协议的核心是三步：

```
① JoinGroup  —— 成员上报订阅，组选出 leader
② 分配       —— leader 跑分配策略，算出每个成员拿哪些分区
③ SyncGroup  —— leader 把分配结果交给协调器，协调器分发给每个成员
```

---

## 二、背景：谁在协调这个组

消费组不是客户端间自己协商的——有一个 **GroupCoordinator** 驻留在某个 broker 上负责：

- 维护组成员和组状态
- 触发和推进 rebalance
- 处理心跳、离组
- 保存成员提交的 offset（K6）

### 2.1 协调器怎么选

**同一个 group 由固定一个 broker 负责**，靠 group.id 的哈希：

```scala
// core/src/main/scala/kafka/coordinator/group/GroupMetadataManager.scala
def partitionFor(groupId: String): Int = Utils.abs(groupId.hashCode) % groupMetadataTopicPartitionCount
```

**每个 group 对应 `__consumer_offsets` 主题的一个分区**（默认 50 个分区），该分区的 leader 就是它的协调器。客户端通过 `FindCoordinator` 请求找到协调器地址。

`__consumer_offsets` 是内部主题：默认 50 个分区、副本因子 3（`OffsetsTopicPartitions = 50`、`DefaultOffsetsTopicReplicationFactor = 3`）。

**为什么用日志来管？** 因为协调器的元数据也写入 `__consumer_offsets`，和 offset 一样走日志副本——协调器切换时，新 leader 从日志里恢复组状态。

---

## 三、核心数据结构

![消费者组 rebalance 协议与状态机](05-消费者组与rebalance-figs/fig1-rebalance.png)

### 3.1 GroupMetadata 与五个状态

```scala
// core/src/main/scala/kafka/coordinator/group/GroupMetadata.scala
/**
 * Group is preparing to rebalance
 * transition: some members have joined by the timeout => CompletingRebalance
 *             all members have left the group => Empty
 *             group is removed by partition emigration => Dead
 */
private[group] case object PreparingRebalance extends GroupState {
  val validPreviousStates: Set[GroupState] = Set(Stable, CompletingRebalance, Empty)
}
```

五个状态：

| 状态 | 含义 | 能转到 |
|---|---|---|
| **Empty** | 组里没有成员（可能有历史 offset） | PreparingRebalance |
| **PreparingRebalance** | 等待成员加入，收齐后选 leader | CompletingRebalance / Empty / Dead |
| **CompletingRebalance** | 等 leader 上报分配结果 | Stable / PreparingRebalance |
| **Stable** | 正常消费，可以提交 offset | PreparingRebalance |
| **Dead** | 组元数据准备被清理 | — |

组里还有：

- **generationId**：代数，每次成功 rebalance 递增；用于拒绝旧世代的 offset 提交
- **protocolType / protocolName**：协议类型（`consumer`）和选中的分配策略
- **leaderId**：leader 成员
- **members / pendingMembers**：成员表

### 3.2 客户端成员状态

```java
// clients/src/main/java/org/apache/kafka/clients/consumer/internals/AbstractCoordinator.java
public enum MemberState {
    UNJOINED,             // the client is not part of a group
    PREPARING_REBALANCE,  // the client has sent the join group request, but have not received response
    COMPLETING_REBALANCE, // the client has received join group response, but have not received assignment
    STABLE;               // the client has joined and is sending heartbeats
}
```

**服务端的组状态和客户端的成员状态是两套独立的状态机**，各自推进。

### 3.3 关键默认值

```java
// clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java
.define(SESSION_TIMEOUT_MS_CONFIG, Type.INT, 45000, ...)
.define(HEARTBEAT_INTERVAL_MS_CONFIG, Type.INT, 3000, ...)
.define(PARTITION_ASSIGNMENT_STRATEGY_CONFIG, Type.LIST,
        Arrays.asList(RangeAssignor.class, CooperativeStickyAssignor.class), ...)
.define(ENABLE_AUTO_COMMIT_CONFIG, Type.BOOLEAN, true, ...)
.define(AUTO_COMMIT_INTERVAL_MS_CONFIG, Type.INT, 5000, ...)
.define(MAX_POLL_INTERVAL_MS_CONFIG, Type.INT, 300000, ...)
```

```scala
// core/src/main/scala/kafka/server/KafkaConfig.scala
val GroupMinSessionTimeoutMs = 6000
val GroupMaxSessionTimeoutMs = 1800000
val GroupInitialRebalanceDelayMs = 3000
val GroupMaxSize: Int = Int.MaxValue
```

| 参数 | 默认 | 作用 |
|---|---|---|
| `session.timeout.ms` | 45s | 成员多久没心跳算死 |
| `heartbeat.interval.ms` | 3s | 心跳周期 |
| `max.poll.interval.ms` | 300s | 两次 poll 的最大间隔 |
| `partition.assignment.strategy` | Range + CooperativeSticky | 分配策略 |
| `group.initial.rebalance.delay.ms` | 3s | 新组首次 rebalance 的延迟 |

---

## 四、关键流程

### 4.1 加入组：JoinGroup

客户端发 `JoinGroupRequest`：

```java
// AbstractCoordinator.java
JoinGroupRequest.Builder requestBuilder = new JoinGroupRequest.Builder(
        new JoinGroupRequestData()
                .setGroupId(rebalanceConfig.groupId)
                .setSessionTimeoutMs(this.rebalanceConfig.sessionTimeoutMs)
                .setMemberId(this.generation.memberId)
                .setGroupInstanceId(rebalanceConfig.groupInstanceId.orElse(null))
                .setProtocolType(protocolType())
                .setProtocols(metadata())
                .setRebalanceTimeoutMs(this.rebalanceConfig.rebalanceTimeoutMs)
                .setReason(JoinGroupRequest.maybeTruncateReason(this.rejoinReason))
);
```

请求里带着**订阅列表**和客户端支持的**分配策略**（`protocols`），以及 `reason`（KIP-800 引入了 rejoin 原因，方便排查）。

### 4.2 新成员先拿 memberId

新成员第一次 JoinGroup 时 `memberId` 是 `UNKNOWN_MEMBER_ID`（`""`）。3.7 的协调器要求先拿 ID 再加入：

```scala
// GroupCoordinator.scala（doDynamicNewMemberJoinGroup）
if (requireKnownMemberId) {
  // If member id required, register the member in the pending member list and send
  // back a response to call for another join group request with allocated member id.
  group.addPendingMember(newMemberId)
  addPendingMemberExpiration(group, newMemberId, sessionTimeoutMs)
  responseCallback(JoinGroupResult(newMemberId, Errors.MEMBER_ID_REQUIRED))
} else {
  ...
  addMemberAndRebalance(..., group, responseCallback, reason)
}
```

**流程**：第一次 JoinGroup → 返回 `MEMBER_ID_REQUIRED` + 新 memberId → 客户端带上它**再发一次** JoinGroup → 才真正加入。这是一个防"匿名成员刷爆组"的保护（KIP-394）。

### 4.3 组状态推进：成员到齐才选 leader

成员加入请求会被"park"（挂起），直到所有预期成员都进入 PreparingRebalance：

```scala
// GroupMetadata.scala
def hasAllMembersJoined: Boolean = members.size == numMembersAwaitingJoin && pendingMembers.isEmpty
```

```scala
// GroupCoordinator.scala（onCompleteJoin 节选）
if (group.is(Dead)) {
  ...
} else if (!group.maybeElectNewJoinedLeader() && group.allMembers.nonEmpty) {
  // 所有成员都还没重新加入，推迟完成，直到 session timeout 移除无响应成员
  error(s"Group ${group.groupId} could not complete rebalance because no members rejoined")
  rebalancePurgatory.tryCompleteElseWatch(new DelayedJoin(this, group, group.rebalanceTimeoutMs), ...)
} else {
  group.initNextGeneration()
  ...
}
```

**leader 是组里的首个成员**：

```scala
// GroupMetadata.scala
def add(member: MemberMetadata, callback: JoinCallback = null): Unit = {
  ...
  if (leaderId.isEmpty)
    leaderId = Some(member.memberId)
}
```

`initNextGeneration()` 做三件事：

```scala
// GroupMetadata.scala
def initNextGeneration(): Unit = {
  if (members.nonEmpty) {
    generationId += 1                      // 代数 +1
    protocolName = Some(selectProtocol)    // 选出所有成员都支持的策略
    subscribedTopics = computeSubscribedTopics()
    transitionTo(CompletingRebalance)
  } else {
    ...
    transitionTo(Empty)
  }
}
```

**为什么要有 `group.initial.rebalance.delay.ms`（默认 3 秒）？** 一个空组第一次收到 JoinGroup 时，不立刻完成 rebalance，而是等最多 3 秒让**更多初始成员一起加入**——否则第一个消费者加入就触发一次 rebalance，第二个又触发一次，N 个消费者启动就要 N 次 rebalance。

### 4.4 leader 分配分区

leader 收到 JoinGroup 响应后知道所有成员的订阅，于是运行分配策略算出每个成员的分区列表。**分配是客户端 leader 做的，不是 coordinator 做的**——因为 coordinator 不维护主题分区分布、也不该执行分配算法。

分配结果通过 `SyncGroup` 上报：

```java
// 客户端 leader 的 JoinGroup 响应 → 触发分配 → 发送 SyncGroup 请求（带 assignment）
```

而 follower 收到 JoinGroup 响应后，空手发 SyncGroup 请求，等 coordinator 回传属于自己的 assignment。

### 4.5 SyncGroup：下发 assignment 与回调

协调器收到 leader 的 assignment 后，写入组元数据并分发给所有成员。成员在 `onJoinComplete` 里应用：

```java
// ConsumerCoordinator.java（onJoinComplete 节选）
ConsumerPartitionAssignor assignor = lookupAssignor(assignmentStrategy);
if (assignor == null)
    throw new IllegalStateException("Coordinator selected invalid assignment protocol: " + assignmentStrategy);
...
Assignment assignment = ConsumerProtocol.deserializeAssignment(assignmentBuffer);
SortedSet<TopicPartition> assignedPartitions = new TreeSet<>(COMPARATOR);
assignedPartitions.addAll(assignment.partitions());
...
// 先触发 revoke 回调，再应用新分配，最后触发 assigned 回调
if (protocol == RebalanceProtocol.COOPERATIVE) {
    SortedSet<TopicPartition> revokedPartitions = new TreeSet<>(COMPARATOR);
    revokedPartitions.addAll(ownedPartitions);
    revokedPartitions.removeAll(assignedPartitions);
    if (!revokedPartitions.isEmpty()) {
        firstException.compareAndSet(null, rebalanceListenerInvoker.invokePartitionsRevoked(revokedPartitions));
        requestRejoin("need to revoke partitions and re-join", ...);
    }
}
...
subscriptions.assignFromSubscribed(assignedPartitions);
rebalanceListenerInvoker.invokePartitionsAssigned(addedPartitions);
```

**用户看到的 `onPartitionsRevoked` / `onPartitionsAssigned` 回调就是在这里触发的**。提交 offset 的正确时机是在 revoke 回调里（K6 详谈）。

### 4.6 心跳与重新加入

心跳线程按 `heartbeat.interval.ms` 发 HeartbeatRequest。协调器根据组状态回复：

```scala
// GroupCoordinator.scala（handleHeartbeat）
val err = group.currentState match {
  case Empty => Errors.UNKNOWN_MEMBER_ID
  case CompletingRebalance =>
    completeAndScheduleNextHeartbeatExpiration(group, member); Errors.NONE
  case PreparingRebalance =>
    completeAndScheduleNextHeartbeatExpiration(group, member); Errors.REBALANCE_IN_PROGRESS
  case Stable =>
    completeAndScheduleNextHeartbeatExpiration(group, member); Errors.NONE
  ...
}
```

**收到 `REBALANCE_IN_PROGRESS` 就说明组正在 rebalance，成员要重新 JoinGroup**。

**两种超时**：

- **session 超时**：心跳线程发现超时 → 标记协调器未知，重新发现
- **poll 超时**：两次 poll 间隔超过 `max.poll.interval.ms`（默认 5 分钟）→ 客户端认为"处理太慢"：

```java
// AbstractCoordinator.java
} else if (heartbeat.pollTimeoutExpired(now)) {
    log.warn("consumer poll timeout has expired. This means the time between subsequent calls to poll() " +
            "was longer than the configured max.poll.interval.ms, ...");
    maybeLeaveGroup("consumer poll timeout has expired.");
}
```

**客户端也会主动触发 rebalance**：

```java
// ConsumerCoordinator.java
public boolean rejoinNeededOrPending() {
    if (!subscriptions.hasAutoAssignedPartitions()) return false;

    // metadata 变了（比如分区数变化）→ 重新加入
    if (assignmentSnapshot != null && !assignmentSnapshot.matches(metadataSnapshot)) {
        requestRejoinIfNecessary("cached metadata has changed", ...);
        return true;
    }

    // 订阅变了 → 重新加入
    if (joinedSubscription != null && !joinedSubscription.equals(subscriptions.subscription())) {
        requestRejoinIfNecessary("subscription has changed", ...);
        return true;
    }
    return super.rejoinNeededOrPending();
}
```

### 4.7 分配策略

| 策略 | 思路 | 特点 |
|---|---|---|
| `RangeAssignor`（默认之一） | 按 topic 给每个成员分配连续区间 | 简单；成员数不整除分区数时容易不均 |
| `RoundRobinAssignor` | 所有分区轮询分配 | 更均匀，但可能拆散 topic |
| `StickyAssignor` | 尽量保持原有分配不变，只做必要调整 | 减少 rebalance 抖动 |
| `CooperativeStickyAssignor`（默认之一） | 粘性 + **增量式** rebalance | 先 revoke 再 assign，分两轮，减少停摆 |

默认是 `[RangeAssignor, CooperativeStickyAssignor]`：组里所有人都支持 CooperativeSticky 时选它，否则回退 Range。

**EAGER vs COOPERATIVE**：

- **EAGER**：所有成员先 revoke 全部分区，再重新分配 → 全组停摆
- **COOPERATIVE**：分两轮——第一轮只撤销"要转走的"分区，第二轮再分配 → 减少停摆

---

## 五、设计取舍

### 5.1 为什么中心化协调（而不是成员自协商）

- **唯一状态源**：谁来给每个成员发 assignment？谁来判断成员死活？中心化协调器让这些决策集中在一个地方，避免成员之间互相协商的复杂度
- **协调器可以转移**：协调器所在 broker 挂了，`__consumer_offsets` 对应分区的 leader 会切换，新协调器从日志恢复组状态

**代价**：协调器是单点（虽然可以通过分区 leader 切换恢复）；组很大时，一次 rebalance 要协调 N 个成员。

### 5.2 为什么 leader 分配、coordinator 不分配

- 分配需要**主题的分区信息**（每个 topic 有几个分区、哪些可用）——客户端 leader 本来就有完整 metadata
- 分配策略是**可插拔的客户端协议**（`ConsumerPartitionAssignor`），由客户端实现，coordinator 只转发不解释
- 如果 coordinator 做分配，就要把集群所有 topic 的分区信息也搬过去，职责过重

### 5.3 为什么 rebalance 会"全组停摆"

EAGER 协议下，一旦 rebalance，所有成员先 revoke 所有分区，然后等 JoinGroup → SyncGroup 完成才继续消费。**在这段时间里整个组都无法消费**。这是集中式协议的必然代价。

COOPERATIVE 用"两轮"把它拆成"只撤销要动的"来缓解，但不能完全消除。

### 5.4 静态成员（static membership）

普通成员每次重启都会被当成新成员（memberId 变了），触发 rebalance。配置 `group.instance.id`（KIP-345）后：

- broker 用 `group.instance.id` 识别同一个实例
- 实例重启后，在 session timeout 内重新加入，**不会触发 rebalance**
- 代价：如果实例真的永久下线，要等 session timeout 才能被移除

滚动重启场景下，静态成员能显著减少 rebalance 次数。

---

## 六、生产视角

### 6.1 rebalance 风暴的常见原因

| 现象 | 可能原因 |
|---|---|
| 频繁 rebalance | 消费者处理太慢，`max.poll.interval.ms` 超时 |
| 频繁 rebalance | `session.timeout.ms` 太短、心跳线程卡住 |
| 频繁 rebalance | 消费者频繁重启（发布、OOM） |
| 频繁 rebalance | 主题分区数频繁变化 |
| 频繁 rebalance | 消费组里同时订阅的 topic 不一致，触发全组 metadata 变化 |

### 6.2 调参建议

- **`max.poll.interval.ms`**：要大于"处理一批消息的最坏耗时"。调大之前先调小 `max.poll.records`（默认 500）
- **`session.timeout.ms`** 与 **`heartbeat.interval.ms`**：心跳间隔一般设为 session 的 1/3 左右；Kafka 有 broker 校验范围 [6s, 30min]
- **`group.initial.rebalance.delay.ms`**（broker 配置，默认 3s）：大批量消费者同时启动时，可调大让它们聚齐

### 6.3 观察 rebalance

```bash
# 查看消费组状态、成员、分区分配和 lag
kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --describe --group my-group
```

JMX 指标（`kafka.consumer:type=consumer-coordinator-metrics`）：

- `rebalance-rate-per-hour`：rebalance 频率
- `last-rebalance-seconds-ago`：距上次 rebalance 的时间
- `assigned-partitions`：每个成员拿到的分区数

### 6.4 常见错误码

| 错误 | 含义 | 处理 |
|---|---|---|
| `MEMBER_ID_REQUIRED` | 新成员没有 memberId | 客户端自动重试（带新 ID） |
| `UNKNOWN_MEMBER_ID` | 成员不在组里 | 重新 JoinGroup |
| `ILLEGAL_GENERATION` | 提交 offset 时用的 generation 过期 | 重新加入组后重试 |
| `REBALANCE_IN_PROGRESS` | 组正在 rebalance | 暂停消费，等 rebalance 完成 |
| `FENCED_INSTANCE_ID` | 静态成员被同 id 的新实例顶替 | 检查是否有重复实例 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："说说 Kafka 的 rebalance 流程"

**及格**：
> 消费者加入组时发 JoinGroup，Kafka 选一个 leader，leader 根据订阅和分区做分配，然后通过 SyncGroup 把分配结果下发。

**良好**：
> 1. 客户端先 FindCoordinator 找到负责这个组的 broker（由 group.id hash 决定）
> 2. 所有成员发 JoinGroupRequest（带订阅、session timeout、rebalance timeout）
> 3. 协调器把组状态切到 PreparingRebalance，等所有成员加入后选出 leader（第一个加入的成员），generationId+1，进入 CompletingRebalance
> 4. leader 运行分配策略（Range / CooperativeSticky 等），算出每个成员的分区
> 5. 通过 SyncGroup 上报分配结果，协调器下发给每个成员，组变 Stable
> 6. 成员在 onJoinComplete 中应用分配，触发 onPartitionsRevoked / onPartitionsAssigned 回调

**优秀**：
> 补充：
> - 新成员第一次 JoinGroup 会收到 `MEMBER_ID_REQUIRED`，必须带上分配的 memberId 再加入一次
> - 组成员的 leader 是 `GroupMetadata.add` 里第一个加入的成员（`if (leaderId.isEmpty) leaderId = member.memberId`）
> - 空组第一次加入有 `group.initial.rebalance.delay.ms`（默认 3s）延迟，让初始成员聚齐
> - 心跳收到 `REBALANCE_IN_PROGRESS` 会触发重新加入；`max.poll.interval.ms` 超时后客户端会主动 leaveGroup 再重新加入
> - 静态成员 `group.instance.id` 可以在 session timeout 内重启而不触发 rebalance

### 7.2 追问："怎么减少 rebalance"

> - 处理慢 → 调大 `max.poll.interval.ms` 或减小 `max.poll.records`
> - 会话超时 → 调大 `session.timeout.ms`（同时 `heartbeat.interval.ms` 保持约为其 1/3）
> - 用静态成员（`group.instance.id`）避免重启触发 rebalance
> - 用 `CooperativeStickyAssignor` 做增量 rebalance
> - 消费者不要频繁上下线；监控 rebalance 频率

### 7.3 追问："为什么分区数决定最大并行度"

> 组内一个分区只能被一个成员消费。所以想提高并行度，要么增加分区数，要么增加消费者直到等于分区数。**空闲的消费者会分不到任何分区**。所以分区数要提前规划好，增加分区要注意会不会破坏按 key 的分区顺序。

---

## 八、写在最后

消费组的 rebalance 协议，本质上是把**"谁消费哪个分区"这个分布式一致问题**交给一个中心化的协调器来解决：

- 组状态机（Empty → PreparingRebalance → CompletingRebalance → Stable）保证所有成员在统一的视图中推进
- JoinGroup / SyncGroup 两阶段，让成员加入和分配分开，leader 负责分配
- generationId 让旧世代的提交被拒绝
- 心跳、session、poll 超时三者配合，检测成员死活

**它简单、可靠，但代价是集中式**——协调器的单点、组内全体成员同步停摆。这也是后来 KIP-848 新协议想改进的地方。

下一篇：**K6 · 位移提交与消费语义：at-least-once 的代价**——offset 存在哪、自动提交与手动提交、重复消费与 exactly-once 的边界。

---

*本文源码引用自 Apache Kafka 3.7.0（tag `3.7.0`）的 `GroupCoordinator.scala`、`GroupMetadata.scala`、`GroupMetadataManager.scala`、`ConsumerCoordinator.java`、`AbstractCoordinator.java`、`ConsumerConfig.java`、`KafkaConfig.scala`。函数名以该版本为准。*
