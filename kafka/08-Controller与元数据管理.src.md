# Kafka 源码深挖 ⑧/10 · Controller 与元数据管理：Kafka 的大脑

**Topic 谁建的？分区 leader 挂了谁换的？ISR 是谁改的？broker 上下线谁管？这些决策都出在 Kafka Controller。而元数据究竟存哪，经历了从 ZooKeeper 到 KRaft 的一代切换——后者干脆把元数据本身变成了一条日志。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第八篇（扩展篇）。K7 讲了副本一致性，本篇讲**谁在指挥副本**：Controller 的选举、元数据变更，以及 KRaft 模式。
>
> **源码版本**：Apache Kafka 3.7.0（tag `3.7.0`），涉及 `core/.../controller/KafkaController.scala`、`metadata/.../controller/QuorumController.java`、`Controller.java`、`ReplicationControlManager.java`、`raft/.../KafkaRaftClient.java`、`core/.../server/KafkaConfig.scala`。
>
> **背景**：3.7 同时支持 ZooKeeper 模式和 KRaft 模式。KRaft 自 3.3 起生产可用，ZooKeeper 已标记弃用；本文两种都讲，并以前者作为对比。

---

## 一、先说人话：Controller 到底管什么

Kafka 集群里需要"做决策"的事情，几乎都归 Controller 管：

| 决策 | 说明 |
|---|---|
| Topic 生命周期 | 创建、删除、增加分区 |
| 分区 leader 选举 | leader 挂了/下线，选新的 leader |
| ISR 变更 | 批准 leader 提出的 ISR 收缩/扩展（K7） |
| 副本重分配 | 把分区副本迁移到别的 broker |
| Broker 管理 | 注册、心跳、fenced/live 状态 |
| 配置与安全 | 主题/broker 配置、ACL、配额、feature 版本 |

**同一时间只有一个 active controller**——其他 controller 要么是 standby（KRaft 模式下，从元数据日志 replay 保持热备），要么根本没选上（ZooKeeper 模式下只有 ZK 临时节点持有者是 controller）。

---

## 二、背景：两代 Controller

### 2.1 ZooKeeper 模式

- **选主**：每个 broker 尝试在 ZK 创建临时节点 `/controller`，谁创建成功谁就是 controller
- **元数据**：topic、分区、ISR、broker 这些都存在 ZK 的节点里（如 `/brokers/ids`、`/brokers/topics`）
- **变更通知**：controller 监听 ZK 子节点变化；决定之后通过 `LeaderAndIsrRequest`、`UpdateMetadataRequest` 发给 broker
- **防脑裂**：`controllerEpoch` 递增；请求里带 epoch，旧 controller 的写入会被拒绝

### 2.2 KRaft 模式

KRaft 把元数据**从 ZK 搬进了一条 Kafka 自己的日志**（`__cluster_metadata`）：

- **Controller quorum**：一组 controller 节点，用 Raft 协议选 leader
- **active controller = quorum leader**：只有它能把新的元数据记录写入日志
- **standby controller**：只是 replay 日志，保持内存状态同步
- **元数据记录**：`TopicRecord`、`PartitionRecord`、`PartitionChangeRecord`、`RegisterBrokerRecord` ……

**"元数据就是日志"** 是 KRaft 的核心思想——和 K1 讲的数据日志一样：追加写、带 offset、可以快照、可以回放。

---

## 三、核心数据结构

![Controller 与元数据：ZK 到 KRaft](08-Controller与元数据管理-figs/fig1-controller.png)

### 3.1 两个 Controller 实现

```scala
// core/src/main/scala/kafka/controller/KafkaController.scala（ZooKeeper 版）
class KafkaController(val config: KafkaConfig,
                      zkClient: KafkaZkClient,
                      time: Time,
                      metrics: ControllerMetrics,
                      ...) extends KafkaMetricsGroup {
  ...
  private def onControllerFailover(): Unit = { ... }
  private def register(): Unit = { ... }
  ...
}
```

KRaft 版则是 `QuorumController`，一个**单线程事件驱动的状态机**：

```java
// metadata/src/main/java/org/apache/kafka/controller/QuorumController.java
/**
 * QuorumController implements the main logic of the KRaft (Kafka Raft Metadata) mode controller.
 *
 * The node which is the leader of the metadata log becomes the active controller.  All
 * other nodes remain in standby mode.  Standby controllers cannot create new metadata log
 * entries.  They just replay the metadata log entries that the current active controller
 * has created.
 *
 * The QuorumController is single-threaded.  A single event handler thread performs most
 * operations.  This avoids the need for complex locking.
 *
 * The controller exposes an asynchronous, futures-based API to the world.  This reflects
 * the fact that the controller may have several operations in progress at any given
 * point.  The future associated with each operation will not be completed until the
 * results of the operation have been made durable to the metadata log.
 */
```

**"异步 API + 返回 Future + 单线程状态机"**：请求进来后在事件队列里排好，状态机按顺序处理；只有元数据记录**提交到日志后**，Future 才完成。

### 3.2 Raft 的实现：选举是 Raft，复制是 fetch

```java
// raft/src/main/java/org/apache/kafka/raft/KafkaRaftClient.java
/**
 * This class implements a Kafkaesque version of the Raft protocol. Leader election
 * is more or less pure Raft, but replication is driven by replica fetching and we use Kafka's
 * log reconciliation protocol to truncate the log to a common point following each leader
 * election.
 */
```

也就是说：

- **选主**：纯 Raft（`VoteRequest` 带候选人的最后 log offset，投票者据此判断是否投票）
- **日志复制**：沿用了 Kafka 数据副本的思路——**由 follower 主动 fetch**，用日志对齐协议截断到公共点

### 3.3 元数据记录类型

`QuorumController.replay` 里用 `MetadataRecordType` 分发，覆盖了集群的全部状态：

```java
// QuorumController.java（replay 节选）
MetadataRecordType type = MetadataRecordType.fromId(message.apiKey());
switch (type) {
    case REGISTER_BROKER_RECORD:
        clusterControl.replay((RegisterBrokerRecord) message, offset);
        break;
    case TOPIC_RECORD:
        replicationControl.replay((TopicRecord) message);
        break;
    case PARTITION_RECORD:
        replicationControl.replay((PartitionRecord) message);
        break;
    case PARTITION_CHANGE_RECORD:
        replicationControl.replay((PartitionChangeRecord) message);
        break;
    case CONFIG_RECORD:
        configurationControl.replay((ConfigRecord) message);
        break;
    case FENCE_BROKER_RECORD:
        clusterControl.replay((FenceBrokerRecord) message);
        break;
    case REMOVE_TOPIC_RECORD:
        replicationControl.replay((RemoveTopicRecord) message);
        break;
    case FEATURE_LEVEL_RECORD:
        featureControl.replay((FeatureLevelRecord) message);
        break;
    ...
}
```

### 3.4 关键默认值

```scala
// core/src/main/scala/kafka/server/KafkaConfig.scala
val BrokerHeartbeatIntervalMs = 2000      // broker.heartbeat.interval.ms
val BrokerSessionTimeoutMs = 9000         // broker.session.timeout.ms
val MetadataMaxIdleIntervalMs = 500       // metadata.max.idle.interval.ms

// KRaft 元数据日志
val MetadataLogSegmentBytesProp = "metadata.log.segment.bytes"   // 默认 1GB（复用 LogConfig）
val MetadataSnapshotMaxNewRecordBytes = 20 * 1024 * 1024         // 20MB 新记录后生成快照
val MetadataSnapshotMaxIntervalMs = TimeUnit.HOURS.toMillis(1)   // 最多 1 小时
```

---

## 四、关键流程

### 4.1 ZooKeeper 选主：一个临时节点

```scala
// KafkaController.scala（becomeController 节选）
if (activeControllerId != -1) {
  debug(s"Broker $activeControllerId has been elected as the controller, so stopping the election process.")
  return
}

try {
  val (epoch, epochZkVersion) = zkClient.registerControllerAndIncrementControllerEpoch(config.brokerId)
  controllerContext.epoch = epoch
  controllerContext.epochZkVersion = epochZkVersion
  activeControllerId = config.brokerId

  info(s"${config.brokerId} successfully elected as the controller. Epoch incremented to ${controllerContext.epoch} ...")

  onControllerFailover()
} catch {
  case e: ControllerMovedException => ...
}
```

**`registerControllerAndIncrementControllerEpoch`** 做两件事：在 `/controller` 创建临时节点（会话断了自动释放）+ 递增 controller epoch。ZK 会话过期，临时节点被删，其他 broker 监听到后重新竞选——这就是 ZK 模式下的故障转移。

### 4.2 onControllerFailover：新 controller 上任要做什么

```scala
// KafkaController.scala（节选）
private def onControllerFailover(): Unit = {
    maybeSetupFeatureVersioning()

    info("Registering handlers")
    // 先注册监听器，再读 ZK 里的 source of truth
    val childChangeHandlers = Seq(brokerChangeHandler, topicChangeHandler, topicDeletionHandler, logDirEventNotificationHandler,
      isrChangeNotificationHandler)
    childChangeHandlers.foreach(zkClient.registerZNodeChildChangeHandler)

    val nodeChangeHandlers = Seq(preferredReplicaElectionHandler, partitionReassignmentHandler)
    nodeChangeHandlers.foreach(zkClient.registerZNodeChangeHandlerAndCheckExistence)

    info("Deleting log dir event notifications")
    zkClient.deleteLogDirEventNotifications(controllerContext.epochZkVersion)
    info("Deleting isr change notifications")
    zkClient.deleteIsrChangeNotifications(controllerContext.epochZkVersion)
    info("Initializing controller context")
    initializeControllerContext()

    ...
    // broker 需要先收到 UpdateMetadataRequest 才能处理 LeaderAndIsrRequest
    info("Sending update metadata request")
    sendUpdateMetadataRequest(controllerContext.liveOrShuttingDownBrokerIds.toSeq, Set.empty)

    replicaStateMachine.startup()
    partitionStateMachine.startup()

    info(s"Ready to serve as the new controller with epoch $epoch")
    ...
}
```

这里有个**关键顺序**：先发 `UpdateMetadataRequest`，再启动副本/分区状态机——因为 broker 必须先知道"现在谁是 controller、哪些 broker 活着"，才能处理后续的 `LeaderAndIsrRequest`。

### 4.3 controller epoch：防旧 controller 继续决策

新 controller 上任会递增 `controllerEpoch`。任何状态写入都带 epoch，发现 ZK 里的 epoch 更大就中止：

```scala
// KafkaController.scala（写 leader/isr 时）
val controllerEpoch = leaderIsrAndControllerEpoch.controllerEpoch
if (controllerEpoch > epoch)
  throw new StateChangeFailedException("Leader and isr path written by another controller. This probably " +
    s"means the current controller with epoch $epoch went through a soft failure and another " +
    s"controller was elected with controller epoch $controllerEpoch. Aborting state change by this controller")
```

**这就是"旧的 controller 复活了也别乱动"的保护**：epoch 小的一方没有写权限。

### 4.4 KRaft：Raft 选出 quorum leader，然后单线程处理事件

`QuorumController` 的每个操作在事件线程上执行：

```java
// QuorumController.java（控制器事件 run 节选）
int controllerEpoch = curClaimEpoch;
if (!isActiveController(controllerEpoch)) {
    throw ControllerExceptions.newWrongControllerException(latestController());
}
...
ControllerResult<T> result = op.generateRecordsAndResult();
if (result.records().isEmpty()) {
    // 只读操作：等队列里最新操作完成就可以返回
    ...
} else {
    // 把记录交给 Raft 层提交
    long offset = appendRecords(log, result, maxRecordsPerBatch,
        records -> {
            // 尝试先应用到内存状态，再排队给 Raft 复制
            int recordIndex = 0;
            long nextWriteOffset = offsetControl.nextWriteOffset();
            for (ApiMessageAndVersion message : records) {
                long recordOffset = nextWriteOffset + recordIndex;
                replay(message.message(), Optional.empty(), recordOffset);
                ...
            }
        });
}
```

**流程总结**：

1. 事件线程检查"我还是不是 active controller"
2. 调用具体的 control manager（如 `ReplicationControlManager`）生成 `ControllerResult`（元数据记录 + 应答）
3. 把记录 append 到 Raft 日志，**同时**先应用到内存状态（乐观应用）
4. 日志被 quorum 提交后，Future 完成；如果失败或 leadership 变化，`SnapshotRegistry` 可以回滚到之前的版本

**standby controller 不写日志**——它们只是不断 replay 已提交的记录，保持状态一致（和 K4 的幂等去重是同一个"日志即真相"的思路）。

### 4.4.1 commit 之后：active 推进 purgatory，standby 才 replay

同一段日志，active controller 和 standby controller 的处理方式不同：

```java
// QuorumController.java（QuorumMetaLogListener.handleCommit 节选）
if (isActive) {
    // If the controller is active, the records were already replayed,
    // so we don't need to do it here.
    log.debug("Completing purgatory items up to offset {} and epoch {}.", offset, epoch);

    offsetControl.handleCommitBatch(batch);
    deferredEventQueue.completeUpTo(offsetControl.lastStableOffset());
    deferredUnstableEventQueue.completeUpTo(offsetControl.lastCommittedOffset());

    // The active controller can delete up to the current committed offset.
    snapshotRegistry.deleteSnapshotsUpTo(offsetControl.lastStableOffset());
} else {
    // If the controller is a standby, replay the records that were
    // created by the active controller.
    int recordIndex = 0;
    for (ApiMessageAndVersion message : messages) {
        replay(message.message(), Optional.empty(), longOffset + recordIndex);
        recordIndex++;
    }
}
```

**active**：生成记录时已经把状态应用过了（"optimistic apply"），提交只需推进 offset、完成等待中的 Future、清理旧快照。
**standby**：不做决策，只是**在 commit 时 replay**，追到和 active 一样的状态。

而主动让位（`renounce`）时，所有还没提交完成的请求都会失败：

```java
// QuorumController.java（renounce 节选）
raftClient.resign(curClaimEpoch);
curClaimEpoch = -1;
deferredEventQueue.failAll(ControllerExceptions.
        newWrongControllerException(OptionalInt.empty()));
deferredUnstableEventQueue.failAll(ControllerExceptions.
        newWrongControllerException(OptionalInt.empty()));
offsetControl.deactivate();
clusterControl.deactivate();
```

**没写进日志的变更，不会对外宣称成功**——这正是"日志即真相"。

### 4.5 broker 注册与心跳

KRaft 模式下 broker 要**主动向 controller 注册**：

- 注册请求 → controller 在元数据日志里写 `RegisterBrokerRecord`
- 之后定期发 `BrokerHeartbeatRequest`（默认 2 秒一次）
- 超过 `broker.session.timeout.ms`（默认 9 秒）没心跳 → 被 **fenced**（不能再当 leader/进 ISR）
- 恢复后 heartbeat 让 controller 写 `UnfenceBrokerRecord`

**为什么需要 fenced 状态**：broker 心跳超时可能只是网络分区，但它的旧副本可能还在写数据；先 fence 掉，避免它继续当 leader 造成脑裂。

### 4.6 元数据怎么到达 broker

| 模式 | 传播方式 |
|---|---|
| **ZK** | controller 主动发 `LeaderAndIsrRequest` / `UpdateMetadataRequest` |
| **KRaft** | broker 通过元数据日志（`MetadataRequest` 拉取增量 + `MetadataLoader`）自己同步 |

KRaft 下 broker 会跟 controller quorum 建立连接，像 fetch 一样拉元数据日志，落到本地 `MetadataCache`。**没有了 ZK 这个中间件，broker 只需要理解 Kafka 自己的日志协议。**

### 4.7 元数据日志的快照

KRaft 的元数据日志不能无限增长：

- 新记录超过 **20MB**，或超过 **1 小时**，生成一次**快照**（snapshot）
- 快照里是"某一时刻的全部元数据状态"（topic、分区、ISR、broker……）
- 之后的元数据请求可以从快照 + 增量记录恢复，不用从头 replay

`SnapshotRegistry` 还负责记录每次写的版本，便于回滚未提交的变更。

---

## 五、设计取舍

### 5.1 为什么从 ZooKeeper 换到 KRaft

| 维度 | ZooKeeper 模式 | KRaft 模式 |
|---|---|---|
| 元数据存储 | ZK 节点（两套系统） | Kafka 自己的日志（一套系统） |
| 扩展性 | 数十万分区时会成为瓶颈 | 日志 + 快照，可支撑更大规模 |
| 故障切换 | ZK 会话超时 + 重新选主，较慢 | Raft 选主，秒级 |
| 运维 | 要维护 Kafka + ZK 两套 | 只有 Kafka |
| 一致性 | 两套系统的版本/状态需要同步 | 元数据日志的单一真相源 |

**代价**：KRaft 要实现 Raft、日志快照、迁移（KIP-866）、fenced/registration 等机制——复杂度从"运维两套系统"转移到了"Kafka 内部"。

### 5.2 为什么 Controller 要单线程

`QuorumController` 的注释说得很直白："single-threaded... This avoids the need for complex locking"。

所有元数据变更都排进**同一个事件队列**，由单线程顺序处理：

- 没有锁竞争，没有死锁风险
- 状态变更顺序天然确定
- 内存状态跟着日志 replay，容易回滚

**代价**：单线程的吞吐上限；但元数据变更的频率远低于数据写入，这个代价可以接受。

### 5.3 为什么"只有 leader 能写"

Raft 保证同一个 term 只有一个 leader，且所有写入必须经 quorum 复制。所以：

- **不脑裂**：旧 leader 的请求在 `isActiveController` 检查时被拒绝
- **不丢已确认变更**：Future 完成前必须已写入日志并被 quorum 提交
- **standby 可立即接班**：它已经 replay 了所有已提交记录

### 5.4 快照的取舍

快照太小 → 恢复慢；太频繁 → 写放大。默认 **20MB 新记录 / 最多 1 小时**，是一个"恢复时间 vs 额外 I/O"的平衡。

### 5.5 为什么 broker 要注册和心跳

ZK 模式下 broker 靠临时节点让 controller 知道"活着"；KRaft 没有 ZK，就需要 Kafka 自己的机制：

- broker 注册：把身份、endpoint、支持的版本告诉 controller
- 心跳：存活检测
- fence/unfence：控制它什么时候能当 leader / 进 ISR

这套机制也顺带解决了 ZK 时代"ZOOKEEPER 会话超时"和"broker 存活判断"耦合的问题。

---

## 六、生产视角

### 6.1 KRaft 的配置

```properties
# 所有节点（controller 和 broker 可以同机）
process.roles=controller,broker
node.id=1

# controller quorum 的投票者（静态成员）
controller.quorum.voters=1@host1:9093,2@host2:9093,3@host3:9093

# 元数据日志
metadata.log.dir=/var/lib/kafka/metadata
metadata.log.max.record.bytes.between.snapshots=20971520
metadata.log.max.snapshot.interval.ms=3600000
```

**实践建议**：controller 节点用 3 个（奇数），与 broker 角色尽量分开部署；`controller.quorum.voters` 必须是奇数个。

### 6.2 监控

| 指标 | 关注点 |
|---|---|
| `ActiveControllerCount` | 必须恰好是 1；长时间不是 1 或频繁跳动说明有故障 |
| Controller 事件队列耗时 | KRaft 下 controller 事件处理慢会拖慢元数据操作 |
| Controller 选举频率 | 频繁切换要查网络/GC/磁盘 |
| `OfflinePartitionsCount` | 没有 leader 的分区 |
| `UnderReplicatedPartitions` | 副本不足（K7 讲过） |

### 6.3 查看 KRaft quorum

```bash
# 查看 quorum 状态
kafka-metadata-quorum.sh --bootstrap-server localhost:9092 describe --status

# 查看元数据日志内容
kafka-metadata-shell.sh --snapshot /var/lib/kafka/metadata/__cluster_metadata-0/00000000000000000000-0000000000.checkpoint
```

### 6.4 常见错误

| 错误 | 含义 |
|---|---|
| `NOT_CONTROLLER` | 请求发给了不是 active controller 的 broker（ZK 模式下客户端会重试） |
| `BROKER_NOT_AVAILABLE` | broker 未注册/被 fence |
| `INVALID_REPLICATION_FACTOR` | 副本因子大于可用 broker 数 |
| `INVALID_PARTITIONS` | 分区数不合法/超过限制 |
| `STALE_CONTROLLER_EPOCH` | 请求的 controller epoch 过期（KRaft 里对应 fenced leader） |
| `CONTROLLER_NOT_AVAILABLE` | quorum 不可用（丢多数） |

### 6.5 ZK → KRaft 迁移

3.7 支持在线迁移（KIP-866）——**先把 ZK 元数据复制进 KRaft 元数据日志，再切换**。迁移是逐步的、有状态机的；生产上建议先在测试集群演练。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："Kafka Controller 是干什么的"

**及格**：
> 管理集群元数据：topic 的创建删除、分区 leader 选举、ISR 变更、副本重分配、broker 上下线。同一时间只有一个 active controller。

**良好**：
> - **ZK 模式**：通过 ZK 临时节点选主，元数据存 ZK；变更通过 LeaderAndIsr / UpdateMetadata 请求下发给 broker
> - **KRaft 模式**：controller quorum 用 Raft 选主，元数据存在 Kafka 自己的 `__cluster_metadata` 日志里；只有 quorum leader 能写；standby 只 replay
> - 防脑裂靠 controller epoch / Raft term；旧 leader 的请求会被拒绝

**优秀**：
> 补充源码：
> - KRaft 的 `QuorumController` 是单线程事件状态机，处理请求 → 生成 `ControllerResult` → append 到 Raft 日志 → 提交后 Future 才完成
> - `MetadataRecordType` 覆盖 RegisterBroker/Topic/Partition/PartitionChange/Config/FenceBroker/RemoveTopic/FeatureLevel 等记录
> - controller 元数据写入用 `replay()` 在内存中同步应用，便于快速失败和回滚（`SnapshotRegistry`）
> - 3.7 的 KafkaConfig 默认：`broker.heartbeat.interval.ms=2000`、`broker.session.timeout.ms=9000`
> - 元数据日志快照：每 20MB 新记录或 1 小时生成一次

### 7.2 追问："Controller 挂了会怎样"

> **ZK 模式**：短暂不可用（正在创建的 topic、reassign 等操作会失败或重试）；临时节点 `/controller` 随会话失效被删，其他 broker 竞选成功；新 controller 从 ZK 重新加载元数据，通过 `UpdateMetadataRequest` 下发，然后对分区重新选举 leader（如果需要）。**切换期间可能触发 rebalance 或 leader 变更**。
>
> **KRaft 模式**：Raft 在 quorum 内选新 leader，standby controller 已经 replay 到最新日志，可以立即接班； broker 从元数据日志同步。

### 7.3 追问："为什么 KRaft 比 ZooKeeper 好"

> - 不再依赖第二套系统（ZK），元数据本身是 Kafka 日志，可以用 Kafka 自己的副本/快照/压缩机制
> - 元数据存储的扩展性更好（ZK 节点数、watch 机制在超大规模分区下会成瓶颈；日志可以分片/快照）
> - Controller 故障恢复更快（standby 热备、Raft 选主）
> - 运维更简单（只运维一套系统）；迁移有 KIP-866 的在线迁移方案

---

## 八、写在最后

Controller 这一篇，本质是讲**"集群的元数据由谁维护、怎么保持一致"**：

1. **元数据 = 一条日志**（KRaft）：追加、提交、回放、快照
2. **只有一个 writer**：Raft leader（KRaft）或 ZK 临时节点持有者（ZK）
3. **用 epoch/term 防旧 leader**：请求里带版本，过期的拒绝
4. **变更走顺序状态机**：QuorumController 单线程 + 事件队列，避免锁
5. **broker 通过日志同步元数据**：从 ZK 到 Kafka 日志，减少了一套系统

到这里，Kafka 的核心机制（存储、生产、消费、事务、副本、元数据）就全部讲完了。接着是两篇实战总结：

下一篇：**K9 · 消费积压排查：从 Lag 到参数闭环**——把前面所有机制串起来，看线上 lag 怎么排查。

---

*本文源码引用自 Apache Kafka 3.7.0（tag `3.7.0`）的 `KafkaController.scala`、`QuorumController.java`、`Controller.java`、`ReplicationControlManager.java`、`KafkaRaftClient.java`、`KafkaConfig.scala`。函数名以该版本为准。*
