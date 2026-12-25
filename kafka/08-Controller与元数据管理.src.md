# Kafka 源码深挖 ⑧/10 · Controller 与元数据管理：Kafka 的大脑

**Topic 谁建的？分区 leader 挂了谁换的？ISR 是谁改的？broker 上下线谁管？这些决策都出在 Kafka Controller。而元数据究竟存哪，经历了从 ZooKeeper 到 KRaft 的一代切换——后者干脆把元数据本身变成了一条日志。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第八篇（扩展篇）。K7 讲了副本一致性，本篇讲**谁在指挥副本**：Controller 的选举、元数据变更，以及 KRaft 模式。
>
> **源码版本**：Apache Kafka 3.7.0（tag 3.7.0），涉及 core/.../controller/KafkaController.scala、metadata/.../controller/QuorumController.java、Controller.java、ReplicationControlManager.java、raft/.../KafkaRaftClient.java、core/.../server/KafkaConfig.scala。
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

### 1.1 为什么必须只有一个决策者

如果两个 controller 同时决定"这个分区的新 leader 是谁"，broker 可能收到互相矛盾的 LeaderAndIsr；如果两个 controller 同时对 ISR 做不同版本的收缩，K7 的 HW 计算就会失去统一依据。所以 Controller 设计的第一条不变量是 **single writer**：任何时刻只有一个节点能写元数据、发决策。

但"只有一个"还不够，还要解决"旧 controller 复活后继续写"的问题。两代实现用了同一个思路：

- **ZK 模式**：controller 自己在 ZK 节点和数据里带 controllerEpoch，旧 epoch 的写入被拒绝
- **KRaft 模式**：Raft 用 term/leader epoch 保证同一任期只有一个 leader，元数据日志的提交也按 term 排序

### 1.2 元数据是"先落日志，再宣称成功"

KRaft 模式把元数据当普通日志来写：所有变更先变成 MetadataRecord（TopicRecord、PartitionRecord 等），append 到 __cluster_metadata 日志，被 quorum 提交之后，对应的 Future 才完成。**没有写进日志的变更，不会对外宣称成功。** 这一点后续会反复出现：active controller 可以先在内存里乐观应用，但不能在提交前向调用方承诺成功；如果主动让位（renounce），未提交的请求必须失败，内存状态要能回滚。

### 1.3 三种角色不要混淆

- **Controller active**：唯一能处理元数据变更、生成元数据记录、向 broker 发决策（或让 broker 拉日志）的节点。
- **Controller standby**：只 replay 已提交日志，不接写入决策；在 KRaft 里可以很快接班。
- **Broker**：业务数据的读写者；它本身不是 controller，但会注册、发心跳、从元数据日志同步集群视图。

在 KRaft 里，controller 和 broker 角色可以同机部署（`process.roles=controller,broker`），也可以在物理上分开；这是部署选择，不改变协议角色。

---

## 二、背景：两代 Controller

### 2.1 ZooKeeper 模式

- **选主**：每个 broker 尝试在 ZK 创建临时节点 `/controller`，谁创建成功谁就是 controller
- **元数据**：topic、分区、ISR、broker 这些都存在 ZK 的节点里（如 /brokers/ids、/brokers/topics）
- **变更通知**：controller 监听 ZK 子节点变化；决定之后通过 LeaderAndIsrRequest、UpdateMetadataRequest 发给 broker
- **防脑裂**：controllerEpoch 递增；请求里带 epoch，旧 controller 的写入会被拒绝

ZK 模式的核心是"用 ZK 的临时节点表达 leader 身份，用 ZK 的版本和 watch 表达变更通知"。会话断开时临时节点自动删除，其他 broker 就能竞选；这解决了"谁当 controller"，但元数据本身仍存在第二套系统里，controller 要把 ZK 状态转换成 broker 能理解的请求。

### 2.2 KRaft 模式

KRaft 把元数据**从 ZK 搬进了一条 Kafka 自己的日志**（__cluster_metadata）：

- **Controller quorum**：一组 controller 节点，用 Raft 协议选 leader
- **active controller = quorum leader**：只有它能把新的元数据记录写入日志
- **standby controller**：只 replay 日志，保持内存状态同步
- **元数据记录**：TopicRecord、PartitionRecord、PartitionChangeRecord、RegisterBrokerRecord……

**"元数据就是日志"** 是 KRaft 的核心思想——和 K1 讲的数据日志一样：追加写、带 offset、可以快照、可以回放。区别在于数据日志由业务写入，元数据日志由 controller 生成；数据日志的副本是 broker，元数据日志的副本是 controller quorum。

### 2.3 KRaft 的选主是 Raft，复制是 fetch

Raft 层并不是重新发明一套复制网络。KafkaRaftClient 的注释说得很清楚：

- **选主**：纯 Raft，VoteRequest 带候选人的最后 log offset，投票者据此判断是否投票
- **日志复制**：沿用 Kafka 数据副本的思路——**由 follower 主动 fetch**，用日志对齐协议截断到公共点

所以 KRaft 是"Raft 的选举 + Kafka 式的 fetch 复制"。这也解释了为什么它能在 Kafka 现有副本机制上演化出来：不需要另搭一套复制协议，只需要把 Raft 的 term、投票和提交规则嵌入到元数据日志里。

---

## 三、核心数据结构

![Controller 与元数据：ZK 到 KRaft](08-Controller与元数据管理-figs/fig1-controller.png)

### 3.1 两个 Controller 实现

ZK 版是 KafkaController（监听 ZK、驱动状态机），KRaft 版是 QuorumController（事件队列驱动的状态机）。二者做同一件事：把"请求/事件"转换成"元数据变更 + 对 broker 的决策"，但实现方式不同：

- ZK 版：controller 读写 ZK 节点，再主动把 LeaderAndIsr / UpdateMetadata 推给 broker；组件多，时序依赖 watch 和临时节点。
- KRaft 版：所有元数据变更写成 MetadataRecord，追加到 __cluster_metadata；active 先应用、提交后 Future 完成，standby 在 commit 时 replay。

### 3.2 QuorumController：单线程事件状态机

QuorumController 是一个**单线程事件驱动的状态机**：

- 请求进来后在事件队列里排好
- 单个事件线程按顺序处理
- 调用具体 control manager 生成 ControllerResult（元数据记录 + 应答）
- 记录 append 到 Raft 日志，**同时**先应用到内存状态（乐观应用）
- 日志被 quorum 提交后，Future 才完成；如果失败或 leadership 变化，SnapshotRegistry 可以回滚到之前的版本

**"异步 API + 返回 Future + 单线程状态机"**：请求进来后可能同时有多个操作在处理中，但它们的元数据变更在事件队列里是串行的；调用方拿到 Future，只有元数据记录**提交到日志后**才完成。用单线程换来的是没有复杂锁、没有死锁，状态变更顺序确定——这对"元数据必须线性一致"的组件比吞吐更重要。

### 3.3 元数据记录类型

`QuorumController.replay` 里用 MetadataRecordType 分发，覆盖了集群的全部状态：RegisterBroker、Topic、Partition、PartitionChange、Config、FenceBroker、RemoveTopic、FeatureLevel 等。每一条记录都是一个独立的事实（"某个 broker 注册了"、"某个分区变了"），而不是"某一时刻的整份状态"；整份状态由 replay 这些记录得到。这就是元数据日志和普通 KV 存储最大的区别：**状态是记录投影出来的，日志才是持久化载体。**

### 3.4 关键默认值

| 参数 | 默认 | 作用 |
|---|---|---|
| broker.heartbeat.interval.ms | 2000 | broker 向 controller 发心跳的间隔 |
| broker.session.timeout.ms | 9000 | 多久没心跳被 fence |
| metadata.max.idle.interval.ms | 500 | 元数据日志空闲时的检查/提交节奏 |
| metadata.log.segment.bytes | 1GB | 元数据日志段大小（复用 LogConfig） |
| metadata.log.max.record.bytes.between.snapshots | 20MB | 新记录达到该量级生成快照 |
| metadata.log.max.snapshot.interval.ms | 1 小时 | 距上次快照最长时间 |

这些值体现了 Controller 的节奏：broker 心跳是秒级，快照是"按量或按时间"两级触发。快照太频繁会写放大，太少则新 controller 恢复要 replay 更多日志。

### 3.5 Controller 状态与不变量

- **活跃数**：正常集群 ActiveControllerCount 恰好为 1。
- **持久化顺序**：记录先进入日志、被 quorum 提交，再有对外可见的成功结果。
- **只读请求**：不产生记录的请求可以用当前内存状态直接回复；产生记录的请求必须等提交。
- **standby**：不写日志，只 replay 已提交记录；replay 到哪，状态就跟到哪。
- **fencing**：epoch/term 过期的请求被拒绝；broker 心跳超时先 fence，避免旧副本继续当 leader。

---

## 四、关键流程

![一次元数据变更的端到端路径：请求、日志、提交与下发](08-Controller与元数据管理-figs/fig2-metadata-write.png)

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

**registerControllerAndIncrementControllerEpoch** 做两件事：在 /controller 创建临时节点（会话断了自动释放）+ 递增 controller epoch。ZK 会话过期，临时节点被删，其他 broker 监听到后重新竞选——这就是 ZK 模式下的故障转移。注意"创建节点"和"递增 epoch"是一个原子动作：只创建节点但不递增 epoch，旧 controller 的写入可能和新 controller 冲突。

### 4.2 onControllerFailover：新 controller 上任要做什么

```scala
// KafkaController.scala（节选）
private def onControllerFailover(): Unit = {
    maybeSetupFeatureVersioning()

    val childChangeHandlers = Seq(brokerChangeHandler, topicChangeHandler, topicDeletionHandler,
      logDirEventNotificationHandler, isrChangeNotificationHandler)
    childChangeHandlers.foreach(zkClient.registerZNodeChildChangeHandler)

    val nodeChangeHandlers = Seq(preferredReplicaElectionHandler, partitionReassignmentHandler)
    nodeChangeHandlers.foreach(zkClient.registerZNodeChangeHandlerAndCheckExistence)

    zkClient.deleteLogDirEventNotifications(controllerContext.epochZkVersion)
    zkClient.deleteIsrChangeNotifications(controllerContext.epochZkVersion)
    initializeControllerContext()

    // broker 需要先收到 UpdateMetadataRequest 才能处理 LeaderAndIsrRequest
    info("Sending update metadata request")
    sendUpdateMetadataRequest(controllerContext.liveOrShuttingDownBrokerIds.toSeq, Set.empty)

    replicaStateMachine.startup()
    partitionStateMachine.startup()
}
```

这里有个**关键顺序**：先注册监听器，再清理旧通知、初始化上下文，**先发 UpdateMetadataRequest，再启动副本/分区状态机**——因为 broker 必须先知道"现在谁是 controller、哪些 broker 活着"，才能处理后续的 LeaderAndIsrRequest。这个顺序就是 failover 时的一致性边界：顺序反了，broker 可能会用旧元数据执行新决策。

### 4.3 controller epoch：防旧 controller 继续决策

新 controller 上任会递增 controllerEpoch。任何状态写入都带 epoch，发现 ZK 里的 epoch 更大就中止：

```scala
// KafkaController.scala（写 leader/isr 时）
val controllerEpoch = leaderIsrAndControllerEpoch.controllerEpoch
if (controllerEpoch > epoch)
  throw new StateChangeFailedException("Leader and isr path written by another controller. This probably " +
    s"means the current controller with epoch $epoch went through a soft failure and another " +
    s"controller was elected with controller epoch $controllerEpoch. Aborting state change by this controller")
```

**这就是"旧的 controller 复活了也别乱动"的保护**：epoch 小的一方没有写权限。哪怕旧 controller 在 GC 后恢复、继续向 broker 发请求，broker 也会因为收到的 epoch 过期而拒绝。这个机制和 K4 的 producer epoch、K5 的 generationId 是同一个思路：**用单调递增的版本号实现 fencing，而不是依赖时钟或网络假设。**

### 4.4 KRaft 的选举与写入

KRaft 里 active controller 是 quorum 的 leader，由 Raft 选出来。写入路径是：

1. 客户端/ broker 把请求发给 active controller
2. QuorumController 在事件线程检查 isActiveController(curClaimEpoch)，不是 current leader 就抛 WrongControllerException
3. 调用 control manager 生成 ControllerResult
4. 记录 append 到元数据日志，同时乐观应用到内存
5. quorum 提交后 Future 完成；standby 在 commit 回调里 replay

Raft 保证了同一个 term 至多一个 leader，但"网络分区后旧 leader 以为自己是 leader"仍然可能发生；isActiveController 检查就是为了在应用层再挡一次。**没有提交的日志，不算成功；没有写入权的 leader，不算 active。**

### 4.5 QuorumController 的事件执行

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

这段代码里有两个"先"：

- **先检查 active**：避免旧 leader 处理请求；
- **先乐观 replay，再等 Raft 提交**：让内存状态立刻可用于后续请求，但如果提交失败或 renounce，需要依靠 SnapshotRegistry 回滚。

**这两个"先"不是相互矛盾的**：active 必须能乐观地继续处理（否则吞吐太低），但对外承诺必须等提交；回滚能力把它们连起来。

### 4.6 commit 之后：active 推进，standby replay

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

而主动让位（renounce）时，controller 调用 `raftClient.resign(curClaimEpoch)`，把 curClaimEpoch 置为 -1，并对两个 deferred 队列执行 failAll，让所有等待提交的操作以 WrongControllerException 失败；随后停用 offsetControl 和 clusterControl。这些等待中的请求还没有被日志提交，所以不能返回成功。

**没写进日志的变更，不会对外宣称成功**——这正是"日志即真相"。

### 4.7 元数据记录如何 replay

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

注意这里的 replay 不产生新记录、不做决策，只是按记录类型更新内存状态。它必须**确定性**：同样的记录顺序、同样的初始快照，active 和 standby 必须得到同样的状态；否则 standby 接班后就会和旧 active 分叉。这也是为什么记录里要带 offset、时间戳和版本，而不能包含"当前时间"之类的非确定值。

### 4.8 broker 注册与心跳

KRaft 模式下 broker 要**主动向 controller 注册**：

- 注册请求 → controller 在元数据日志里写 RegisterBrokerRecord
- 之后定期发 BrokerHeartbeatRequest（默认 2 秒一次）
- 超过 broker.session.timeout.ms（默认 9 秒）没心跳 → 被 **fenced**（不能再当 leader/进 ISR）
- 恢复后 heartbeat 让 controller 写 UnfenceBrokerRecord

**为什么需要 fenced 状态**：broker 心跳超时可能只是网络分区，但它的旧副本可能还在写数据；先 fence 掉，避免它继续当 leader 造成脑裂。fencing 不是"从集群删除"，而是"暂时取消它的 leader/ISR 资格"；恢复心跳后还能 unfence，重新参与分配。

### 4.9 元数据怎么到达 broker

| 模式 | 传播方式 |
|---|---|
| **ZK** | controller 主动发 LeaderAndIsrRequest / UpdateMetadataRequest |
| **KRaft** | broker 通过元数据日志（MetadataRequest 拉取增量 + MetadataLoader）自己同步 |

KRaft 下 broker 会跟 controller quorum 建立连接，像 fetch 一样拉元数据日志，落到本地 MetadataCache。**没有了 ZK 这个中间件，broker 只需要理解 Kafka 自己的日志协议。** 这也带来一个边界：broker 的元数据视图可能短暂落后于 controller，所以请求里会带 controller epoch 或 leader epoch；过期视图下的请求会被拒绝，而不是静默用旧状态执行。

### 4.10 元数据日志的快照

KRaft 的元数据日志不能无限增长：

- 新记录超过 **20MB**，或超过 **1 小时**，生成一次**快照**（snapshot）
- 快照里是"某一时刻的全部元数据状态"（topic、分区、ISR、broker……）
- 之后的元数据请求可以从快照 + 增量记录恢复，不用从头 replay

SnapshotRegistry 还负责记录每次写的版本，便于回滚未提交的变更。快照频率是一个权衡：太频繁会带来额外写放大；太少则恢复时间变长。

---

## 五、设计取舍

![Controller 状态、fencing 与失败边界](08-Controller与元数据管理-figs/fig3-controller-boundary.png)

### 5.1 为什么从 ZooKeeper 换到 KRaft

| 维度 | ZooKeeper 模式 | KRaft 模式 |
|---|---|---|
| 元数据存储 | ZK 节点（两套系统） | Kafka 自己的日志（一套系统） |
| 扩展性 | 数十万分区时会成为瓶颈 | 日志 + 快照，可支撑更大规模 |
| 故障切换 | ZK 会话超时 + 重新选主，较慢 | Raft 选主，秒级 |
| 运维 | 要维护 Kafka + ZK 两套 | 只有 Kafka |
| 一致性 | 两套系统的版本/状态需要同步 | 元数据日志的单一真相源 |

**代价**：KRaft 要实现 Raft、日志快照、迁移（KIP-866）、fenced/registration 等机制——复杂度从"运维两套系统"转移到了"Kafka 内部"。这不是"没有成本"，而是把成本从运维侧搬进了代码，换来部署简单和更大的扩展空间。

### 5.2 为什么 Controller 要单线程

QuorumController 的注释说得很直白："single-threaded... This avoids the need for complex locking"。

所有元数据变更都排进**同一个事件队列**，由单线程顺序处理：

- 没有锁竞争，没有死锁风险
- 状态变更顺序天然确定
- 内存状态跟着日志 replay，容易回滚

**代价**：单线程的吞吐上限；但元数据变更的频率远低于数据写入，这个代价可以接受。

### 5.3 为什么"只有 leader 能写"

Raft 保证同一个 term 只有一个 leader，且所有写入必须经 quorum 复制。所以：

- **不脑裂**：旧 leader 的请求在 isActiveController 检查时被拒绝
- **不丢已确认变更**：Future 完成前必须已写入日志并被 quorum 提交
- **standby 可立即接班**：它已经 replay 了所有已提交记录

### 5.4 快照的取舍

快照太小 → 恢复慢；太频繁 → 写放大。默认 **20MB 新记录 / 最多 1 小时**，是一个"恢复时间 vs 额外 I/O"的平衡。快照不是"状态备份"那么简单，它还必须与日志 offset 对齐：快照覆盖了哪个 offset，之后从该 offset 之后的记录 replay，才能得到正确状态。

### 5.5 为什么 broker 要注册和心跳

ZK 模式下 broker 靠临时节点让 controller 知道"活着"；KRaft 没有 ZK，就需要 Kafka 自己的机制：

- broker 注册：把身份、endpoint、支持的版本告诉 controller
- 心跳：存活检测
- fence/unfence：控制它什么时候能当 leader / 进 ISR

这套机制也顺带解决了 ZK 时代"会话超时"和"broker 存活判断"耦合的问题，让 controller 可以独立控制"是否允许该 broker 参与副本"。

### 5.6 失败与边界清单

| 场景 | 结果 | 恢复机制 |
|---|---|---|
| ZK 临时节点消失 | 旧 controller 丢失身份 | 其他 broker 竞选；epoch 递增 |
| 旧 controller 恢复继续发请求 | epoch 过期被拒 | controllerEpoch 校验 |
| KRaft quorum 不足多数 | 无法提交，active 也可能被换 | Raft 选举；请求失败 |
| active 在提交前主动让位 | 未提交请求失败、乐观状态回滚 | renounce + `SnapshotRegistry` |
| standby 落后 | 只能 replay，不能接写 | commit 回调追日志 |
| broker 心跳超时 | 被 fence，不能当 leader/进 ISR | heartbeat 恢复后 unfence |
| 元数据日志过长 | 恢复慢、磁盘增长 | 20MB/1h 快照 |

---

## 六、生产视角

### 6.1 KRaft 的配置

- `process.roles=controller,broker`：同机/分机部署
- node.id：节点唯一
- controller.quorum.voters：controller quorum 的静态成员
- metadata.log.dir：元数据日志目录
- metadata.log.max.record.bytes.between.snapshots=20971520
- metadata.log.max.snapshot.interval.ms=3600000

**实践建议**：controller 节点用 3 个（或 5 个）奇数，与 broker 角色尽量分开部署；controller.quorum.voters 要在所有节点一致配置。3 个 controller 可容忍 1 个故障，5 个可容忍 2 个；偶数个不会提高容错，反而增加多数派门槛。

### 6.2 监控

| 指标 | 关注点 |
|---|---|
| ActiveControllerCount | 正常应恰好是 1；长时间不是 1 或频繁跳动说明有故障 |
| Controller 事件队列耗时 | KRaft 下 controller 事件处理慢会拖慢元数据操作 |
| Controller 选举频率 | 频繁切换要查网络/GC/磁盘 |
| OfflinePartitionsCount | 没有 leader 的分区 |
| UnderReplicatedPartitions | 副本不足（K7 讲过） |

Controller 自身的 CPU、堆、元数据日志目录磁盘和网络也很重要：controller 不是数据面，但所有分区/ISR/leader 变更都要经过它；当它变慢时，表现为元数据操作超时、分区切换变慢，而不是数据面吞吐直接下降。

### 6.3 查看 KRaft quorum

可以用 kafka-metadata-quorum.sh --bootstrap-server localhost:9092 describe --status 查看 quorum 状态，用 kafka-metadata-shell.sh --snapshot &lt;checkpoint&gt; 查看元数据日志/快照内容。排查 controller 异常时，先确认 quorum 是否有 leader、active controller 是否唯一，再看 controller 日志里的选举和 renounce。

### 6.4 常见错误

| 错误 | 含义 |
|---|---|
| NOT_CONTROLLER | 请求发给了不是 active controller 的 broker（ZK 模式下客户端会重试） |
| BROKER_NOT_AVAILABLE | broker 未注册/被 fence |
| INVALID_REPLICATION_FACTOR | 副本因子大于可用 broker 数 |
| INVALID_PARTITIONS | 分区数不合法/超过限制 |
| STALE_CONTROLLER_EPOCH | 请求的 controller epoch 过期（KRaft 里对应 fenced leader） |
| CONTROLLER_NOT_AVAILABLE | quorum 不可用（丢多数） |

### 6.5 ZK → KRaft 迁移

3.7 支持在线迁移（KIP-866）——**先把 ZK 元数据复制进 KRaft 元数据日志，再切换**。迁移是逐步的、有状态机的；生产上建议先在测试集群演练，重点验证 broker 注册、元数据同步、controller quorum 和快照行为，再考虑生产迁移。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："Kafka Controller 是干什么的"

**及格**：
> 管理集群元数据：topic 的创建删除、分区 leader 选举、ISR 变更、副本重分配、broker 上下线。同一时间只有一个 active controller。

**良好**：
> - **ZK 模式**：通过 ZK 临时节点选主，元数据存 ZK；变更通过 LeaderAndIsr / UpdateMetadata 请求下发给 broker
> - **KRaft 模式**：controller quorum 用 Raft 选主，元数据存在 Kafka 自己的 __cluster_metadata 日志里；只有 quorum leader 能写；standby 只 replay
> - 防脑裂靠 controller epoch / Raft term；旧 leader 的请求会被拒绝

**优秀**：
> 补充源码：
> - KRaft 的 QuorumController 是单线程事件状态机，处理请求 → 生成 ControllerResult → append 到 Raft 日志 → 提交后 Future 才完成
> - MetadataRecordType 覆盖 RegisterBroker/Topic/Partition/PartitionChange/Config/FenceBroker/RemoveTopic/FeatureLevel 等记录
> - controller 元数据写入用 replay() 在内存中同步应用，便于快速失败和回滚（SnapshotRegistry）
> - 3.7 的 KafkaConfig 默认：`broker.heartbeat.interval.ms=2000`、broker.session.timeout.ms=9000
> - 元数据日志快照：每 20MB 新记录或 1 小时生成一次

### 7.2 追问："Controller 挂了会怎样"

> **ZK 模式**：短暂不可用（正在创建的 topic、reassign 等操作会失败或重试）；临时节点 /controller 随会话失效被删，其他 broker 竞选成功；新 controller 从 ZK 重新加载元数据，通过 UpdateMetadataRequest 下发，然后对分区重新选举 leader（如果需要）。**切换期间可能触发 rebalance 或 leader 变更**。
>
> **KRaft 模式**：Raft 在 quorum 内选新 leader，standby controller 已经 replay 到最新日志，可以立即接班；broker 从元数据日志同步。

### 7.3 追问："为什么 KRaft 比 ZooKeeper 好"

> - 不再依赖第二套系统（ZK），元数据本身是 Kafka 日志，可以用 Kafka 自己的副本/快照/压缩机制
> - 元数据存储的扩展性更好（ZK 节点数、watch 机制在超大规模分区下会成瓶颈；日志可以分片/快照）
> - Controller 故障恢复更快（standby 热备、Raft 选主）
> - 运维更简单（只运维一套系统）；迁移有 KIP-866 的在线迁移方案

### 7.4 追问："KRaft 的 controller 和普通 broker 是同一套日志机制吗"

> 数据面日志是业务消息，副本由 broker 维护，提交靠 ISR + HW；元数据日志是 controller 生成的元数据记录，副本由 controller quorum 维护，提交靠 Raft quorum。**二者共享"日志即真相"的思想，但副本协议和提交规则不同**：数据面是 leader + ISR，元数据面是 Raft。不要把 KRaft 的多数派提交直接套到数据面 acks=all 上。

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

*本文源码引用自 Apache Kafka 3.7.0（tag 3.7.0）的 `KafkaController.scala`、QuorumController.java、Controller.java、ReplicationControlManager.java、KafkaRaftClient.java、KafkaConfig.scala。函数名以该版本为准。*
