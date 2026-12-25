# Kafka 源码深挖 ⑤/10 · 消费者组与 rebalance 协议

**一个分区只能被组内一个消费者消费——那"谁消费哪个分区"由谁决定？新成员加入、成员挂掉、订阅变了，整个组怎么重新分蛋糕？Kafka 的答案是：一个中心化的 GroupCoordinator，加上 JoinGroup → leader 分配 → SyncGroup 三步协议。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第五篇（核心篇）。前四篇讲了存储和生产者，本篇进入**消费端的第一步**：消费者怎么组成一个组、怎么在组内重新分配分区。
>
> **源码版本**：Apache Kafka 3.7.0（tag 3.7.0），涉及 core/.../coordinator/group/GroupCoordinator.scala、GroupMetadata.scala、GroupMetadataManager.scala、clients/.../consumer/internals/ConsumerCoordinator.java、AbstractCoordinator.java、ConsumerConfig.java、KafkaConfig.scala。
>
> **注意**：3.7 里新消费者组协议（KIP-848）还在预览阶段，经典消费者组走的是 core 中的 GroupCoordinator.scala，本文以经典组为准。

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

| 步骤 | 谁做 | 做什么 |
|---|---|---|
| **JoinGroup** | 成员 → 协调器 | 成员上报订阅；协调器等成员到齐、选 leader |
| **分配** | 客户端 leader | 按分配策略算出每个成员拿哪些分区 |
| **SyncGroup** | leader → 协调器 → 成员 | leader 上报分配结果，协调器下发给每个成员 |

### 1.1 三条不能破的约束

- **一个分区在同一时刻只能属于组内一个成员**。否则两个消费者同时拉同一个分区，offset 提交会互相覆盖，业务上就是重复消费。
- **成员对"这一代分配"要有一致的认知**。每进入新一轮 rebalance（成员到齐、切到 CompletingRebalance）时 generationId 递增；成员提交 offset 时带上 generation，协调器据此拒绝上一代的迟到提交。
- **撤销旧分配（revoke）必须发生在应用新分配（assign）之前**。不让旧拥有者先停下来，分区就可能短暂被两个实例消费。这也是 onPartitionsRevoked 回调存在的原因：它给了你"交出分区前最后提交一次 offset"的机会。

### 1.2 rebalance 的代价

rebalance 不是免费的：EAGER 协议下，一旦开始，所有成员先放弃所有分区，再等 JoinGroup 和 SyncGroup 完成，**这期间整个组都无法正常消费**。所以"rebalance 频率"本身就是生产环境要监控的指标，而不是理论概念。后面讲的 `CooperativeStickyAssignor` 和静态成员，都是为了缓解这个问题。

---

## 二、背景：谁在协调这个组

消费组不是客户端间自己协商的——有一个 **GroupCoordinator** 驻留在某个 broker 上负责：

- 维护组成员和组状态
- 触发和推进 rebalance
- 处理心跳、离组
- 保存成员提交的 offset（K6）

### 2.1 协调器怎么选

**同一个 group 由固定一个 broker 负责**，靠 group.id 的哈希：`GroupMetadataManager.partitionFor` 计算 Utils.abs(groupId.hashCode) % groupMetadataTopicPartitionCount，把 group 映射到 __consumer_offsets 的一个分区。

**每个 group 对应 __consumer_offsets 主题的一个分区**（默认 50 个分区），该分区的 leader 就是它的协调器。客户端通过 FindCoordinator 请求找到协调器地址。多个 group 的 hash 可能落在同一个分区，共享同一个协调器，这没关系——协调器可以服务多个组，只要每个组的状态按 group.id 隔离即可。

__consumer_offsets 是内部主题：默认 50 个分区、副本因子 3。消费位移和组元数据都会写入这个日志；协调器宕机后，该分区的 leader 切换，新协调器从日志恢复状态。**为什么用日志来管？** 因为协调器的元数据也写入 __consumer_offsets，和 offset 一样走日志副本——协调器切换时，新 leader 从日志里恢复组状态，不需要再维护一套独立数据库。

### 2.2 协调器做什么、不做什么

协调器的职责边界要说清楚：

- **做**：成员注册、等待成员到齐、选 leader、保存分配、下发分配、处理心跳/离组、校验 generation、超时清理
- **不做**：不计算分区分配。分配策略运行在客户端 leader 上，协调器只负责把 leader 上报的结果分发给成员

原因是分配需要主题的分区 metadata，客户端本来就有最新视图；而且 ConsumerPartitionAssignor 是可插拔的客户端协议，协调器如果硬编码分配算法，就无法支持自定义策略。协调器只把 assignment 当作一段不透明的字节保存和转发。

---

## 三、核心数据结构

![消费者组 rebalance 协议与状态机](05-消费者组与rebalance-figs/fig1-rebalance.png)

### 3.1 GroupMetadata 与五个状态

GroupMetadata 是协调器上某个组的全部运行时状态，除了状态机，还有：

- **generationId**：代数，每次进入新一轮分配（CompletingRebalance）时递增；用于拒绝旧世代的 offset 提交
- **protocolType / protocolName**：协议类型（consumer）和选中的分配策略
- **leaderId**：leader 成员
- **members / pendingMembers**：已经加入的成员、还在等待 memberId 的成员
- **subscribedTopics**：组内订阅的 topic 集合

五个组状态：

| 状态 | 含义 | 典型转入 |
|---|---|---|
| **Empty** | 组里没有成员（可能有历史 offset） | 成员加入 → PreparingRebalance |
| **PreparingRebalance** | 等成员加入，收齐后选 leader | 成员到齐 → CompletingRebalance；成员全退 → Empty |
| **CompletingRebalance** | 等 leader 上报分配结果 | SyncGroup 完成 → Stable；再次触发 → PreparingRebalance |
| **Stable** | 正常消费，可以提交 offset | 新成员/离组/超时/订阅变化 → PreparingRebalance |
| **Dead** | 组元数据准备被清理 | 终态，不再服务 |

GroupMetadata.add 里有一个很关键的规则：**第一个加入的成员成为 leader**（`if (leaderId.isEmpty) leaderId = Some(member.memberId)`）。选 leader 不靠额外投票，也不靠 broker 指定，单纯是"组里第一个加入的人"；如果 leader 挂了，下一个成员会在新的 rebalance 中被选出来。initNextGeneration 则在成员到齐后做三件事：generationId += 1、选出所有成员都支持的协议（selectProtocol）、计算订阅集合并把状态切到 CompletingRebalance。

### 3.2 客户端成员状态

客户端 AbstractCoordinator 侧的四个成员状态：

| 状态 | 含义 |
|---|---|
| UNJOINED | 还没加入组 |
| PREPARING_REBALANCE | 已发 JoinGroup，等响应 |
| COMPLETING_REBALANCE | 已收到 JoinGroup，等分配 |
| STABLE | 已拿到分配，正常发心跳 |

**服务端的组状态和客户端的成员状态是两套独立的状态机**，各自推进。协调器不知道某个客户端本地正在应用 assignment，客户端也不知道协调器此刻是否在等别的成员；两边靠请求/响应和超时同步。这种"两套状态机 + 超时"的设计简化了实现，但也意味着异常时要靠 generation、memberId 和重试来处理。

### 3.3 关键默认值

| 参数 | 默认 | 作用 |
|---|---|---|
| session.timeout.ms | 45s | 成员多久没心跳算死 |
| heartbeat.interval.ms | 3s | 心跳周期 |
| max.poll.interval.ms | 300s | 两次 poll 的最大间隔 |
| partition.assignment.strategy | Range + CooperativeSticky | 分配策略 |
| group.initial.rebalance.delay.ms | 3s | 新组首次 rebalance 的延迟（broker 配置） |
| enable.auto.commit | true | 是否自动提交 offset（K6） |
| max.poll.records | 500 | 一次 poll 最多返回多少条 |

broker 端还会校验 session.timeout.ms 的合法范围（group.min.session.timeout.ms=6000 到 group.max.session.timeout.ms=1800000），客户端设得过大或过小会直接收到配置错误。心跳间隔要明显小于 session timeout（通常设为 1/3 左右），否则一次网络抖动就可能导致误判死亡。

---

## 四、关键流程

![加入组的端到端时序：FindCoordinator 到分区生效](05-消费者组与rebalance-figs/fig2-join-sequence.png)

### 4.1 先找协调器

客户端启动 subscribe() 后，会先发 FindCoordinator 找到 group 对应的协调器。协调器地址不是写死的，而是由 __consumer_offsets 的 leader 决定的；因此协调器发生切换时，客户端可能收到 NOT_COORDINATOR，然后重新发现，再继续 JoinGroup。**客户端必须能容忍协调器切换**，不能把第一次找到的地址缓存成永久地址。

### 4.2 加入组：JoinGroup

客户端发 JoinGroupRequest：

```java
// AbstractCoordinator.java
JoinGroupRequest.Builder requestBuilder = new JoinGroupRequest.Builder(
        new JoinGroupRequestData()
                .setGroupId(rebalanceConfig.groupId)
                .setSessionTimeoutMs(rebalanceConfig.sessionTimeoutMs)
                .setMemberId(this.generation.memberId)
                .setGroupInstanceId(rebalanceConfig.groupInstanceId.orElse(null))
                .setProtocolType(protocolType())
                .setProtocols(metadata())
                .setRebalanceTimeoutMs(rebalanceConfig.rebalanceTimeoutMs)
                .setReason(JoinGroupRequest.maybeTruncateReason(this.rejoinReason))
);
```

请求里带着**订阅列表**和客户端支持的**分配策略**（protocols），以及 reason（KIP-800 引入了 rejoin 原因，方便排查"为什么又 rebalance 了"）；rebalanceTimeoutMs 决定协调器最多等这次 rebalance 多久。**协调器不会只看一个成员就立刻分配**——它要等这一轮预期的成员都发出 JoinGroup，或者等到超时把没来的成员移除。

### 4.3 新成员先拿 memberId

新成员第一次 JoinGroup 时 memberId 是 UNKNOWN_MEMBER_ID（""）。3.7 的协调器要求先拿 ID 再加入：

```scala
// GroupCoordinator.scala（doDynamicNewMemberJoinGroup 节选）
if (requireKnownMemberId) {
  group.addPendingMember(newMemberId)
  addPendingMemberExpiration(group, newMemberId, sessionTimeoutMs)
  responseCallback(JoinGroupResult(newMemberId, Errors.MEMBER_ID_REQUIRED))
} else {
  ...
  addMemberAndRebalance(..., group, responseCallback, reason)
}
```

**流程**：第一次 JoinGroup → 返回 MEMBER_ID_REQUIRED + 新 memberId → 客户端带上它**再发一次** JoinGroup → 才真正加入。pendingMembers 有 session timeout 的过期清理，避免有人无限挂着占位。这是 KIP-394 引入的防"匿名成员刷爆组"保护：协调器必须先确认成员能拿到一个可追踪的 ID，才允许它影响 rebalance 的成员集合。

### 4.4 成员到齐才选 leader

成员加入请求会被"park"（挂起），直到所有预期成员都进入 PreparingRebalance。判断条件是：

```scala
// GroupMetadata.scala
def hasAllMembersJoined: Boolean = members.size == numMembersAwaitingJoin && pendingMembers.isEmpty

// GroupCoordinator.scala（onCompleteJoin 节选）
if (group.is(Dead)) {
  ...
} else if (!group.maybeElectNewJoinedLeader() && group.allMembers.nonEmpty) {
  error(s"Group ${group.groupId} could not complete rebalance because no members rejoined")
  rebalancePurgatory.tryCompleteElseWatch(new DelayedJoin(this, group, group.rebalanceTimeoutMs), ...)
} else {
  group.initNextGeneration()
  ...
}
```

如果没有任何成员重新加入，协调器不会在一个空集合上完成 rebalance，而是把这次完成放进 rebalancePurgatory 延迟等待，直到 rebalanceTimeoutMs；否则一个网络抖动就可能让组提前完成、把还没报到的成员踢掉。**这就是"等成员到齐"的具体实现：不是死循环等待，而是用延迟队列和一个明确的超时。**

### 4.5 leader 分配与 generation

成员到齐后，initNextGeneration 做三件事：成员非空时 generationId += 1、`protocolName = Some(selectProtocol)`、subscribedTopics = computeSubscribedTopics()，并 transitionTo(CompletingRebalance)；成员为空则 transitionTo(Empty)。

- generationId += 1：告诉所有成员"这是一代新分配"，旧的 offset 提交会被拒绝
- selectProtocol：从所有成员都支持的策略里选一个（不是由某个成员单方面决定）
- 切换到 CompletingRebalance：等 leader 算完并上报

**为什么 group.initial.rebalance.delay.ms（默认 3 秒）存在？** 一个空组第一次收到 JoinGroup 时，不立刻完成 rebalance，而是等最多 3 秒让**更多初始成员一起加入**——否则第一个消费者加入就触发一次 rebalance，第二个又触发一次，N 个消费者启动就要 N 次 rebalance。代价是"第一个消费者单独启动时，会多等最多 3 秒才拿到分区"。这是启动抖动与 rebalance 次数之间的取舍。

### 4.6 SyncGroup：下发 assignment 与回调

协调器收到 leader 的 assignment 后，写入组元数据并分发给所有成员。成员在 onJoinComplete 里应用：

```java
// ConsumerCoordinator.java（onJoinComplete 节选）
ConsumerPartitionAssignor assignor = lookupAssignor(assignmentStrategy);
if (assignor == null)
    throw new IllegalStateException("Coordinator selected invalid assignment protocol: " + assignmentStrategy);
Assignment assignment = ConsumerProtocol.deserializeAssignment(assignmentBuffer);
SortedSet<TopicPartition> assignedPartitions = new TreeSet<>(COMPARATOR);
assignedPartitions.addAll(assignment.partitions());

if (protocol == RebalanceProtocol.COOPERATIVE) {
    SortedSet<TopicPartition> revokedPartitions = new TreeSet<>(COMPARATOR);
    revokedPartitions.addAll(ownedPartitions);
    revokedPartitions.removeAll(assignedPartitions);
    if (!revokedPartitions.isEmpty()) {
        firstException.compareAndSet(null, rebalanceListenerInvoker.invokePartitionsRevoked(revokedPartitions));
        requestRejoin("need to revoke partitions and re-join", ...);
    }
}
subscriptions.assignFromSubscribed(assignedPartitions);
rebalanceListenerInvoker.invokePartitionsAssigned(addedPartitions);
```

**用户看到的 onPartitionsRevoked / onPartitionsAssigned 回调就是在这里触发的**。注意这个顺序：

1. 新分配与旧拥有分区求差，得到需要撤销的分区
2. 先触发 revoke 回调（提交 offset 的最后时机）
3. 再应用新的 assignment
4. 最后触发 assigned 回调（初始化消费状态）

在 EAGER 协议下，revoke 的会是全部旧分区；在 COOPERATIVE 协议下，第一轮只撤销"要转走的"分区，然后触发一次 rejoin，第二轮再分配。这样不需要让全组停摆，但需要处理"两轮之间只拥有部分分区"的中间状态。

**回调在消费者 poll 线程执行**，不是心跳线程。不要在 onPartitionsRevoked 里做耗时操作——它拖慢的是整个组的 rebalance 完成时间；在这里提交 offset 之前要确保处理完当前批次的业务，避免下一轮分配前还没提交导致重复消费。

### 4.7 心跳与超时

心跳线程按 heartbeat.interval.ms 发 HeartbeatRequest；协调器根据组状态回复：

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

**收到 REBALANCE_IN_PROGRESS 就说明组正在 rebalance，成员要重新 JoinGroup**。协调器与客户端之间是双向的：客户端主动发 JoinGroup，协调器通过心跳响应把"组里正在变"告诉客户端，避免客户端一直以为自己是 STABLE。

**两种超时要分清**：

- **session 超时**：成员太久没心跳（进程死了、网络断了、心跳线程卡住）→ 协调器移除成员，触发 rebalance
- **poll 超时**：两次 poll 间隔超过 max.poll.interval.ms（默认 5 分钟）→ 通常进程还活着、心跳还在发，但业务处理太慢；客户端会主动 maybeLeaveGroup("consumer poll timeout has expired.")，然后重新加入

**为什么心跳活着还需要 poll 超时？** 心跳线程只能证明"进程还在通信"，不能证明"消费者还在处理消息"。如果业务代码卡住 10 分钟，心跳线程仍然能保持 session，但分区长时间不消费、offset 不推进；max.poll.interval.ms 就是用来检测这种"活着但不干活"的成员。Kafka 客户端会在心跳线程里检查 poll 计时器，超时就主动离组，触发分区转移。

### 4.8 哪些变化会主动触发 rejoin

除了心跳/超时，客户端还会在下列情况主动重新加入：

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

**订阅变化和 metadata 变化都会触发 rejoin**。前者是业务调用 subscribe() 换了 topic 列表；后者是主题分区数变了（扩容）或 leader 变化导致客户端缓存的 metadata 和参与分配时快照不一致。注意这里比较的是"assignment 使用的快照"和"当前 metadata"——如果只是某个分区的 leader 换了，不一定会改变分配；但分区数变化一定会要求重新分配。

### 4.9 分配策略与 EAGER / COOPERATIVE

| 策略 | 思路 | 特点 |
|---|---|---|
| RangeAssignor（默认之一） | 按 topic 给每个成员分配连续区间 | 简单；成员数不整除分区数时容易不均 |
| RoundRobinAssignor | 所有分区轮询分配 | 更均匀，但可能拆散 topic |
| StickyAssignor | 尽量保持原有分配不变，只做必要调整 | 减少 rebalance 抖动 |
| CooperativeStickyAssignor（默认之一） | 粘性 + **增量式** rebalance | 先 revoke 再 assign，分两轮，减少停摆 |

默认是 &#91;RangeAssignor, CooperativeStickyAssignor&#93;：组里所有人都支持 CooperativeSticky 时选它，否则回退 Range。**EAGER vs COOPERATIVE** 的关键差别在于：

- **EAGER**：所有成员先 revoke 全部分区，再重新分配 → 全组停摆
- **COOPERATIVE**：分两轮——第一轮只撤销"要转走的"分区，第二轮再分配 → 减少停摆，但需要两次 rejoin

Cooperative 的代价是状态转换更复杂：成员可能在两轮之间处于"部分拥有"的状态，回调也分两次触发；如果应用在 revoke 里提交 offset，要确保提交的是当前拥有的分区，而不是旧的全量分区。

### 4.10 静态成员

普通成员每次重启都会被当成新成员（memberId 变了），触发 rebalance。配置 group.instance.id（KIP-345）后：

- broker 用 group.instance.id 识别同一个实例
- 实例重启后，在 session.timeout.ms 内重新加入，**不会触发 rebalance**
- 代价：如果实例真的永久下线，要等 session timeout 才能被移除

滚动重启场景下，静态成员能显著减少 rebalance 次数。但它也带来一个风险：如果同一个 group.instance.id 被两个实例同时使用，后加入的实例会顶掉前一个（FENCED_INSTANCE_ID），前者必须停止消费。**静态成员不是"永不超时"，只是"短时间内允许原身份回来"**；如果实例下线超过 session timeout，协调器仍会移除它并重新分配。

### 4.11 协调器切换与失败边界

协调器所在 broker 切换时，新 leader 从 __consumer_offsets 恢复 group metadata；客户端可能收到 NOT_COORDINATOR / COORDINATOR_NOT_AVAILABLE，重新 FindCoordinator 后继续 JoinGroup 或心跳。对于已经在 Stable 的组，协调器恢复后成员通常需要重新确认/加入；期间若有成员丢失心跳，仍会触发 rebalance。**不要把"协调器高可用"理解成"rebalance 期间不丢消息"**：rebalance 只保证重新分配，消费语义还要看 offset 提交时机（K6）。

---

## 五、设计取舍

![rebalance 状态与超时边界](05-消费者组与rebalance-figs/fig3-rebalance-states.png)

### 5.1 为什么中心化协调（而不是成员自协商）

- **唯一状态源**：谁来给每个成员发 assignment？谁来判断成员死活？中心化协调器让这些决策集中在一个地方，避免成员之间互相协商的复杂度
- **协调器可以转移**：协调器所在 broker 挂了，__consumer_offsets 对应分区的 leader 会切换，新协调器从日志恢复组状态

**代价**：协调器是单点（虽然可以通过分区 leader 切换恢复）；组很大时，一次 rebalance 要协调 N 个成员。更重要的是，中心化协调天然有"等待成员到齐"的窗口，这个窗口就是 rebalance 停摆的来源之一。

### 5.2 为什么 leader 分配、coordinator 不分配

- 分配需要**主题的分区信息**——客户端 leader 本来就有完整 metadata
- 分配策略是**可插拔的客户端协议**（ConsumerPartitionAssignor），由客户端实现，coordinator 只转发不解释
- 如果 coordinator 做分配，就要把集群所有 topic 的分区信息也搬过去，职责过重

这个设计还有一个实际好处：升级分配策略只需要客户端升级，不必改 broker 协议；自定义策略（比如按机房、按权重分配）也能在客户端实现。代价是 leader 客户端要承担一次 O(分区数 × 成员数) 的计算，并且在分配期间若 metadata 变了，需要重新 rejoin。

### 5.3 为什么 rebalance 会"全组停摆"

EAGER 协议下，一旦 rebalance，所有成员先 revoke 所有分区，然后等 JoinGroup → SyncGroup 完成才继续消费。**在这段时间里整个组都无法消费**。这是集中式协议的必然代价。COOPERATIVE 用"两轮"把它拆成"只撤销要动的"来缓解，但不能完全消除：如果分区需要从 A 转给 B，B 拿到新分区前也要等一轮协调。

### 5.4 静态成员（static membership）

普通成员每次重启都会被当成新成员（memberId 变了），触发 rebalance。配置 `group.instance.id` 后 broker 用该 ID 识别实例，实例在 session timeout 内重启不需要重新分配；代价是实例真的永久下线时要等 session timeout 才能移除。滚动发布时应优先使用静态成员，并把同一 ID 的并发实例问题通过发布会/发布系统控制住，避免 FENCED_INSTANCE_ID。

### 5.5 失败与边界清单

| 场景 | 发生什么 | 系统怎么处理 |
|---|---|---|
| 新成员第一次加入 | 没有 memberId | 返回 MEMBER_ID_REQUIRED + 新 ID，客户端重试 |
| 成员心跳超时 | 协调器认为成员已死 | 从组中移除，触发 PreparingRebalance |
| 业务处理太慢 | 心跳正常但 poll 间隔超限 | 客户端主动离组，触发 rebalance |
| 分区数变化 | metadata 与快照不一致 | rejoinNeededOrPending 触发重新加入 |
| 旧成员提交 offset | generation 过期 | ILLEGAL_GENERATION，提交失败 |
| 静态成员被顶替 | 同 instance.id 新实例加入 | 旧实例收到 FENCED_INSTANCE_ID |
| leader 挂了 | 组里没有分配者 | 新一轮选第一个加入的成员作为 leader |
| 协调器切换 | 连接失败/不属于此协调器 | 重新 FindCoordinator，再继续协议 |

---

## 六、生产视角

### 6.1 rebalance 风暴的常见原因

| 现象 | 可能原因 |
|---|---|
| 频繁 rebalance | 消费者处理太慢，max.poll.interval.ms 超时 |
| 频繁 rebalance | session.timeout.ms 太短、心跳线程卡住 |
| 频繁 rebalance | 消费者频繁重启（发布、OOM） |
| 频繁 rebalance | 主题分区数频繁变化 |
| 频繁 rebalance | 消费组里同时订阅的 topic 不一致，触发全组 metadata 变化 |

### 6.2 调参建议

- **max.poll.interval.ms**：要大于"处理一批消息的最坏耗时"。调大之前先调小 max.poll.records（默认 500），否则只是把超时推后、内存风险变大。
- **session.timeout.ms** 与 **heartbeat.interval.ms**：心跳间隔一般设为 session 的 1/3 左右；Kafka 有 broker 校验范围 [6s, 30min]。不要把 session 设得比业务 GC 停顿还短，否则一次 Full GC 就可能被误判死亡。
- **group.initial.rebalance.delay.ms**（broker 配置，默认 3s）：大批量消费者同时启动时，可调大让它们聚齐，减少启动期的连续 rebalance。
- **分配策略**：默认 Range + CooperativeSticky 对多数场景足够；自己的订阅拓扑不均衡时再考虑自定义或 RoundRobin，但要注意粘性/增量带来的两轮 rebalance 逻辑。

### 6.3 观察 rebalance

可以用 kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group my-group 查看消费组状态、成员、分区分配和 lag；也可以看 JMX 指标（`kafka.consumer:type=consumer-coordinator-metrics`）中的 rebalance 频率、距上次 rebalance 时间、每个成员的分配分区数。**更好的做法是把 rebalance 原因也打出来**：KIP-800 的 rejoin reason 会出现在日志和请求里，知道"是订阅变了还是 poll 超时"比只看频率更有用。

### 6.4 常见错误码

| 错误 | 含义 | 处理 |
|---|---|---|
| MEMBER_ID_REQUIRED | 新成员没有 memberId | 客户端自动重试（带新 ID） |
| UNKNOWN_MEMBER_ID | 成员不在组里 | 重新 JoinGroup |
| ILLEGAL_GENERATION | 提交 offset 时用的 generation 过期 | 重新加入组后重试 |
| REBALANCE_IN_PROGRESS | 组正在 rebalance | 暂停消费，等 rebalance 完成 |
| FENCED_INSTANCE_ID | 静态成员被同 id 的新实例顶替 | 检查是否有重复实例 |
| NOT_COORDINATOR | 该 broker 不是这个组的协调器 | 重新 FindCoordinator |

### 6.5 分区数、并行度与空消费者

组内一个分区只能被一个成员消费，所以**最大并行度等于分区数**：消费者数量超过分区数时，多出来的成员分不到分区、处于空转状态；反过来，分区数远大于消费者数时，单个成员要串行处理多个分区，延迟会上升。增加分区能提高并行度，但会改变按 key 的分区映射，可能破坏依赖"同 key 同分区"的顺序语义。所以分区数不是"越多越好"，而是吞吐、顺序和 rebalance 成本之间的规划结果。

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
> - 新成员第一次 JoinGroup 会收到 MEMBER_ID_REQUIRED，必须带上分配的 memberId 再加入一次
> - 组成员的 leader 是 GroupMetadata.add 里第一个加入的成员（`if (leaderId.isEmpty) leaderId = Some(...)`）
> - 空组第一次加入有 group.initial.rebalance.delay.ms（默认 3s）延迟，让初始成员聚齐
> - 心跳收到 REBALANCE_IN_PROGRESS 会触发重新加入；max.poll.interval.ms 超时后客户端会主动 leaveGroup 再重新加入
> - 静态成员 group.instance.id 可以在 session timeout 内重启而不触发 rebalance
> - 两套状态机：协调器的 GroupMetadata 状态和客户端 MemberState，靠 generation、memberId 和超时对齐

### 7.2 追问："怎么减少 rebalance"

> - 处理慢 → 调大 max.poll.interval.ms 或减小 max.poll.records
> - 会话超时 → 调大 session.timeout.ms（同时 heartbeat.interval.ms 保持约为其 1/3）
> - 用静态成员（group.instance.id）避免重启触发 rebalance
> - 用 CooperativeStickyAssignor 做增量 rebalance
> - 消费者不要频繁上下线；监控 rebalance 频率和 rejoin reason

### 7.3 追问："为什么分区数决定最大并行度"

> 组内一个分区只能被一个成员消费。所以想提高并行度，要么增加分区数，要么增加消费者直到等于分区数。**空闲的消费者会分不到任何分区**。所以分区数要提前规划好，增加分区要注意会不会破坏按 key 的分区顺序。

### 7.4 追问："generationId 有什么用"

> generationId 是这一代分配的"版本号"。成员到齐、进入新一轮 CompletingRebalance 时递增，客户端提交 offset 时带上它；协调器如果发现提交的 generation 不是当前代，就返回 ILLEGAL_GENERATION。这样上一代成员迟到的提交不会覆盖新一代的进度，是 consumer group 的 fencing 机制。它和幂等生产者的 producer epoch 思想类似：**不靠锁，靠单调递增的版本拒绝旧实例**。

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

*本文源码引用自 Apache Kafka 3.7.0（tag 3.7.0）的 `GroupCoordinator.scala`、GroupMetadata.scala、GroupMetadataManager.scala、ConsumerCoordinator.java、AbstractCoordinator.java、ConsumerConfig.java、KafkaConfig.scala。函数名以该版本为准。*
