# RocketMQ 源码深挖 ⑨/9 · Kafka vs RocketMQ：两种消息模型的源码级对比

**把两套源码都读完，会发现它们的差别不在 API，而在"一条消息在磁盘上长什么样"：Kafka 的分区本身就是一条独立日志，一切都围绕这条日志生长；RocketMQ 的队列只是一个 20 字节条目的索引，真正的数据躺在所有队列共享的一份 CommitLog 里。这个分岔，决定了副本、事务、延迟、消费协调的所有不同。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第九篇（核心篇，最终篇）。前面八篇把 RocketMQ 拆完了，本篇做**综合对比**：同一个问题（存、生产、消费、一致性、延迟）两家怎么解、各自代价是什么、什么时候选谁。
>
> **对比源码版本**：Apache Kafka 3.7.0（tag 3.7.0）与 Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0）。

---

## 一、一句话说清两种模型

**Kafka：分区是一条日志。** Topic 被切成多个 Partition，每个 Partition 在磁盘上是自己的 `.log` + .index + .timeindex，有自己的副本（ISR）、自己的 leader epoch、自己的 offset；生产者往分区追加批次，消费者按分区内顺序读。分区的边界就是存储、复制、顺序、消费进度的边界。

**RocketMQ：队列只是索引，数据在共享日志里。** Topic 被切成多个 MessageQueue，但所有队列的消息都追加进同一份 CommitLog；每个队列另外有一份 ConsumeQueue，每条索引固定 20 字节，指向 CommitLog 中的物理位置。队列本身不持有一份日志，它是"从共享日志里切出来的逻辑视图"。

| 维度 | Kafka | RocketMQ |
|---|---|---|
| 分片单元 | Partition | MessageQueue（topic + brokerName + queueId） |
| 物理存储 | 每分区独立日志 | 共享 CommitLog + 每队列 ConsumeQueue |
| 索引 | 每分区稀疏索引（8B/条，每 4096B 一条） | 每队列逐条 20B 索引 |
| 副本 | 分区级 ISR、leader epoch | broker 级主从（DLedger / Controller） |
| 元数据 | ZK → KRaft 元数据日志 | NameServer（无状态）+ Broker 注册 |
| 消费协调 | Broker 端 GroupCoordinator | 客户端 RebalanceImpl + 长轮询 |
| 事务 | 幂等 + 事务协调器（流处理 exactly-once） | 半消息 + 本地事务 + 回查（业务最终一致） |
| 延迟 | 无原生延迟 | 18 个延迟等级 + 时间轮 |
| 重试/死信 | 业务自己实现（或重试主题模式） | %RETRY% / %DLQ% 内置 |

![Kafka vs RocketMQ](09-Kafka与RocketMQ对比-figs/fig1-compare.png)

**这张表最重要的一行是"物理存储"**：它不是一个实现细节，而是后面所有能力的根。分片是不是一条独立日志，决定了副本能不能做到分区级、读能不能顺序读 + 零拷贝、容器能不能按分区做精确截断/事务隔离，也决定了"队列很轻"这个特性能不能成立。

---

## 二、存储：一条消息到底怎么写、怎么找

### 2.1 Kafka：分区里的批次头与稀疏索引

```java
// clients/.../record/DefaultRecordBatch.java（批头布局节选）
static final int BASE_OFFSET_OFFSET = 0;
static final int BASE_OFFSET_LENGTH = 8;
static final int LENGTH_OFFSET = BASE_OFFSET_OFFSET + BASE_OFFSET_LENGTH;
static final int LENGTH_LENGTH = 4;
static final int PARTITION_LEADER_EPOCH_OFFSET = LENGTH_OFFSET + LENGTH_LENGTH;
static final int PARTITION_LEADER_EPOCH_LENGTH = 4;
static final int MAGIC_OFFSET = PARTITION_LEADER_EPOCH_OFFSET + PARTITION_LEADER_EPOCH_LENGTH;
static final int MAGIC_LENGTH = 1;
public static final int CRC_OFFSET = MAGIC_OFFSET + MAGIC_LENGTH;
static final int CRC_LENGTH = 4;
static final int ATTRIBUTES_OFFSET = CRC_OFFSET + CRC_LENGTH;
static final int ATTRIBUTE_LENGTH = 2;
public static final int LAST_OFFSET_DELTA_OFFSET = ATTRIBUTES_OFFSET + ATTRIBUTE_LENGTH;
static final int LAST_OFFSET_DELTA_LENGTH = 4;
static final int BASE_TIMESTAMP_OFFSET = LAST_OFFSET_DELTA_OFFSET + LAST_OFFSET_DELTA_LENGTH;
static final int BASE_TIMESTAMP_LENGTH = 8;
static final int MAX_TIMESTAMP_OFFSET = BASE_TIMESTAMP_OFFSET + BASE_TIMESTAMP_LENGTH;
static final int MAX_TIMESTAMP_LENGTH = 8;
static final int PRODUCER_ID_OFFSET = MAX_TIMESTAMP_OFFSET + MAX_TIMESTAMP_LENGTH;
static final int PRODUCER_ID_LENGTH = 8;
static final int PRODUCER_EPOCH_OFFSET = PRODUCER_ID_OFFSET + PRODUCER_ID_LENGTH;
static final int PRODUCER_EPOCH_LENGTH = 2;
static final int BASE_SEQUENCE_OFFSET = PRODUCER_EPOCH_OFFSET + PRODUCER_EPOCH_LENGTH;
static final int BASE_SEQUENCE_LENGTH = 4;
public static final int RECORDS_COUNT_OFFSET = BASE_SEQUENCE_OFFSET + BASE_SEQUENCE_LENGTH;
static final int RECORDS_COUNT_LENGTH = 4;
static final int RECORDS_OFFSET = RECORDS_COUNT_OFFSET + RECORDS_COUNT_LENGTH;
public static final int RECORD_BATCH_OVERHEAD = RECORDS_OFFSET; // 61 字节
```

一个 Kafka 分区里存的是一批批 RecordBatch。批次头固定 **61 字节**，记录 baseOffset、长度、partitionLeaderEpoch、magic、CRC、attributes、lastOffsetDelta、时间戳、producerId/epoch、baseSequence、记录数等，单条 Record 内的 offset 和时间戳用 delta 编码。LogConfig 的段文件默认 **1GB、索引每 4096 字节记一条、索引文件上限 10MB**；OffsetIndex 每个条目 **8 字节**（4B 相对 offset + 4B 物理位置）。

- **每分区独立段文件**：.log、.index、.timeindex，分区内有序；**顺序写 + 零拷贝读**（K2）。
- **稀疏索引**：每约 4KB 才记一条，索引文件小，但定位时要顺序扫一小段才能找到目标批次。
- **批处理**：批次是写入和复制的单位；同批次内多条消息共享一个批头，且有 producerId/epoch/baseSequence 支持幂等和事务的精确判断（去重/事务隔离都依赖这些字段）。

### 2.2 RocketMQ：20 字节索引与共享 CommitLog

```java
// store/.../config/MessageStoreConfig.java
private int mappedFileSizeCommitLog = 1024 * 1024 * 1024;                         // 1GB
private int mappedFileSizeConsumeQueue = 300000 * ConsumeQueue.CQ_STORE_UNIT_SIZE; // 约 6MB
private String messageDelayLevel = "1s 5s 10s 30s 1m 2m 3m 4m 5m 6m 7m 8m 9m 10m 20m 30m 1h 2h";
```

- 所有队列共享一个 **CommitLog（1GB/文件）**，写入是全局顺序追加（putMessageLock 串行，topicQueueLock 先保证同一队列的 queueOffset 连续）；
- 每个队列一份 **ConsumeQueue**，每条消息一条 **20 字节**索引：CommitLog 物理偏移(8B) + 消息大小(4B) + tag 哈希(8B)；单文件约 6MB（30 万条）；
- 消费者读一条消息要两步：先读 ConsumeQueue 的 20B 索引，再按物理偏移去 CommitLog 随机读——**索引 + 随机读，靠 page cache 缓解**；
- CommitLog 只追加、不删除（按保留时间整段清理），ConsumeQueue 由后台异步分发构建（ReputMessageService），写入成功不一定立刻可消费。

**和 Kafka 最本质的区别**：Kafka 的分区是一条自带数据的日志，RocketMQ 的队列只是一条索引，数据在共享 CommitLog 里。因此 RocketMQ 可以有很多很轻的队列（队列数增长主要增加索引，而不是复制一份数据），但读路径要经过索引、随机读；Kafka 每个分区独立付出文件/副本成本，换来顺序读和分区级副本。

### 2.3 生产端默认值对比

```java
// Kafka clients/.../producer/ProducerConfig.java（节选）
.define(ACKS_CONFIG, Type.STRING, "all", ...)                    // acks=all
.define(BATCH_SIZE_CONFIG, Type.INT, 16384, ...)                 // 16KB
.define(LINGER_MS_CONFIG, Type.LONG, 0, ...)                     // 不等待
.define(BUFFER_MEMORY_CONFIG, Type.LONG, 32 * 1024 * 1024L, ...) // 32MB
.define(ENABLE_IDEMPOTENCE_CONFIG, Type.BOOLEAN, true, ...)      // 幂等默认开
.define(MAX_IN_FLIGHT_REQUESTS_PER_CONNECTION, Type.INT, 5, ...) // 在途 5
.define(DELIVERY_TIMEOUT_MS_CONFIG, Type.INT, 120 * 1000, ...)   // 总超时 120s
```

```java
// RocketMQ client/.../producer/DefaultMQProducer.java / DefaultMQProducerImpl.java
private int sendMsgTimeout = 3000;                    // 3s
private int retryTimesWhenSendFailed = 2;             // 同步重试 2 次
private int retryTimesWhenSendAsyncFailed = 2;
private int maxMessageSize = 1024 * 1024 * 4;         // 4MB
```

**对比**：Kafka 默认等 acks=all、幂等开启、批量 16KB、可缓冲 32MB；RocketMQ 默认同步发送 3s 超时、失败重试 2 次（共 3 次尝试）、单条消息上限 4MB，默认不开启"换 broker 重试"。两者的"可靠"默认值其实都偏保守：Kafka 用 acks=all + 幂等兜底，RocketMQ 用超时重试 + 消费端幂等兜底。注意 RocketMQ 的 retryAnotherBrokerWhenNotStoreOK 默认 false——刷盘/从副本超时这类非 SEND_OK 默认不会换 broker 再试，要更可靠得显式打开并处理 SendStatus。

### 2.4 消费端默认值对比

```java
// Kafka clients/.../consumer/ConsumerConfig.java（节选）
.define(FETCH_MIN_BYTES_CONFIG, Type.INT, 1, ...)
.define(FETCH_MAX_WAIT_MS_CONFIG, Type.INT, 500, ...)
.define(FETCH_MAX_BYTES_CONFIG, Type.INT, 50 * 1024 * 1024, ...)
.define(MAX_PARTITION_FETCH_BYTES_CONFIG, Type.INT, 1 * 1024 * 1024, ...)
.define(MAX_POLL_RECORDS_CONFIG, Type.INT, 500, ...)
.define(MAX_POLL_INTERVAL_MS_CONFIG, Type.INT, 300000, ...)
.define(SESSION_TIMEOUT_MS_CONFIG, Type.INT, 45000, ...)
.define(HEARTBEAT_INTERVAL_MS_CONFIG, Type.INT, 3000, ...)
```

```java
// RocketMQ DefaultMQPushConsumer.java
private int consumeThreadMin = 20;
private int consumeThreadMax = 20;
private int pullThresholdForQueue = 1000;        // 单队列缓存条数
private int pullThresholdSizeForQueue = 100;     // 单队列缓存 MB
private int consumeConcurrentlyMaxSpan = 2000;   // 缓存 offset 最大跨度
private int pullBatchSize = 32;
private int consumeMessageBatchMaxSize = 1;
private int maxReconsumeTimes = -1;              // 并发默认 16、顺序默认无限
```

**对比**：Kafka 的消费由业务线程 poll() 驱动，`fetch.max.wait.ms=500` 是拉取最长等待，max.poll.records=500 是一次 poll 最多返回的记录数，max.poll.interval.ms=300000 是两次 poll 的最大间隔（超了消费者被踢出组），session.timeout.ms=45000 是心跳超时；RocketMQ 的 Push 是框架替你拉（PullMessageService + broker 长轮询挂起 15s），业务只写 listener，pullBatchSize=32 / consumeMessageBatchMaxSize=1 分别控制一次拉取条数和一次交给 listener 的条数，缓存条数/大小/跨度是客户端侧流控阈值。**Kafka 把消费节奏交给业务 poll，RocketMQ 把消费节奏收进框架并内置背压**——这是两种 API 形态最直接的后果。

---

## 三、关键流程对比

### 3.1 读路径：顺序读 + 零拷贝 vs 查索引 + 随机读

| | Kafka | RocketMQ |
|---|---|---|
| 读单位 | 分区内的连续日志 | CommitLog 中的一条消息（按物理偏移） |
| 传输 | sendfile 零拷贝（K2） | 读 ConsumeQueue → 读 CommitLog（page cache） |
| 冷数据 | 顺序读，仍较快 | 随机读，page cache 不命中时变慢 |
| 追新数据 | 顺序读，很快 | 通常在 page cache 里，很快 |

**结论**：Kafka 的读更像"流"，RocketMQ 的读更像"按索引取记录"。消费严重落后时，RocketMQ 的读放大更明显——它要按 20B 索引去找 CommitLog 中分散的物理位置，而 Kafka 只是从分区当前位置继续顺序读。

![同一条消息在两边怎么走](09-Kafka与RocketMQ对比-figs/fig2-path-compare.png)

### 3.2 消费协调：Broker 端协调 vs 客户端 rebalance

Kafka 的消费组协调在 Broker 端的 GroupCoordinator：客户端通过 ensureActiveGroup 找到 coordinator，发 JoinGroup / SyncGroup 拿分配结果，靠心跳维持成员资格。组状态由 coordinator 维护，分配方案在成员之间同步；rebalance 时成员要重新加入，期间分区停止消费（stop-the-world 味道），但协调结果一致、易于推理。

RocketMQ 的 rebalance 在客户端 RebalanceImpl：每个消费者定期向 broker 查询组内成员与队列，按分配策略（如 AllocateMessageQueueAveragely）自己算出该拿哪些队列；Broker 只存 offset 和消费者列表，不维护"组成员该拿哪些队列"的权威分配（5.x 也支持 queryAssignment / broker 侧分配，clientRebalance 为 false 时走这条路）。好处是协调逻辑轻、NameServer/Broker 负担小；代价是客户端之间可能瞬时不一致（各自算出的视图不同步），需要靠重试和 rebalance 收敛。

### 3.3 事务：Kafka 的 exactly-once vs RocketMQ 的"本地事务 + 消息"

**Kafka 事务**（K4）是"生产者 + 消费位点 + 事务协调器"的一套流处理语义：

```java
// Kafka clients/.../producer/internals/TransactionManager.java（状态机节选）
private enum State {
    UNINITIALIZED,
    INITIALIZING,
    READY,
    IN_TRANSACTION,
    COMMITTING_TRANSACTION,
    ABORTING_TRANSACTION,
    ABORTABLE_ERROR,
    FATAL_ERROR;
    ...
}
```

- 配置 transactional.id + 幂等生产者（producerId / epoch），事务状态记录在 __transaction_state，由事务协调器管理；
- 提交/回滚通过事务 marker 写入分区，消费者 `isolation.level=read_committed` 时只读到已提交数据，并受 LSO（Last Stable Offset）限制；
- 解决的是"跨分区写入 + 消费位点提交"的原子性，支撑 Kafka Streams 的 exactly-once 流处理。

**RocketMQ 事务消息**（RQ6）是"业务本地事务 + 发消息"的最终一致：

```java
// RocketMQ DefaultMQProducerImpl.java（sendMessageInTransaction 节选）
SendResult sendResult = null;
MessageAccessor.putProperty(msg, MessageConst.PROPERTY_TRANSACTION_PREPARED, "true");
MessageAccessor.putProperty(msg, MessageConst.PROPERTY_PRODUCER_GROUP,
    this.defaultMQProducer.getProducerGroup());
try {
    sendResult = this.send(msg);
} catch (Exception e) {
    throw new MQClientException("send message Exception", e);
}
...
LocalTransactionState localTransactionState = LocalTransactionState.UNKNOW;
switch (sendResult.getSendStatus()) {
    case SEND_OK: {
        localTransactionState = localTransactionListener.executeLocalTransaction(msg, arg);
        ...
    }
    case FLUSH_DISK_TIMEOUT:
    case FLUSH_SLAVE_TIMEOUT:
    case SLAVE_NOT_AVAILABLE:
        localTransactionState = LocalTransactionState.ROLLBACK_MESSAGE;
        break;
}
this.endTransaction(msg, sendResult, localTransactionState, localException);
```

- 半消息写进 RMQ_SYS_TRANS_HALF_TOPIC，本地事务成功后 commit，EndTransactionProcessor 把消息按真实 topic 重写并写 op 记录；失败 rollback；不确定则等 Broker 回查（executeLocalTransaction / checkLocalTransaction）；
- 解决的是"本地 DB 事务与消息发送同成同败"，需要业务实现 TransactionListener 并提供可回查的共享状态。

**两者不是一回事**：

| 维度 | Kafka 事务 | RocketMQ 事务消息 |
|---|---|---|
| 目标 | 生产-消费链路 exactly-once | 本地事务与消息发送最终一致 |
| 状态管理 | Broker 事务协调器（__transaction_state） | 半消息 + 回查业务状态 |
| 消费者可见性 | read_committed / LSO | 提交后重写进真实 topic |
| 业务参与 | 只需用事务 API | 要实现 TransactionListener |
| 重复语义 | 事务保证原子可见性，但消费侧处理副作用仍需幂等 | at-least-once，消费端必须幂等 |

### 3.4 延迟与重试：内置 vs 业务自建

**RocketMQ** 内置：

- 延迟等级 18 档（1s 5s 10s 30s 1m 2m 3m 4m 5m 6m 7m 8m 9m 10m 20m 30m 1h 2h）+ 5.x 时间轮（rmq_sys_wheel_timer，精度 1s、最长 3 天、槽位 TTL 7 天）；
- 消费失败自动进 %RETRY%{group}（delayLevel = 3 + reconsumeTimes，默认 16 次后 %DLQ%），顺序消费默认无限重试并阻塞队列。

**Kafka** 没有原生延迟消息，也没有内置的重试队列/死信队列：

- 业务失败重试一般在消费端实现（seek 回退 / 重试 topic / 暂停分区），或把消息投递到一个"延迟 topic"再用定时任务/外部调度器转投；
- 重试与死信用业务主题模拟（比如 xxx-retry / xxx-dlq + 消费者逻辑），平台只提供原语。

**这是业务开发最直接的差异**：RocketMQ "开箱即用"，Kafka "给你原语，自己组合"。开箱即用意味着更少的业务胶水代码，也意味着平台承担了调度/回查/重试的复杂度与运维成本；原语化意味着更大的自由度（可以按业务定制重试策略、延迟队列），但每条业务线都要自己实现一遍并保证幂等。

### 3.5 元数据与高可用：KRaft vs NameServer + Broker HA

**Kafka 3.7**：KRaft 生产可用，元数据本身是 Raft 日志（__cluster_metadata），active controller 是 quorum leader，standby 只 replay；ZK 模式仍存在但已弃用（K8）。分区级副本由 ISR + leader epoch 管理，分区 leader 挂了从 ISR 选新 leader，截断按 leader epoch 精确处理。

**RocketMQ**：NameServer 是**无状态路由登记处**（五张内存表，不选主、不持久化、节点不同步）；Broker 的主从复制与选主由 HA 负责——DefaultHAService 在 master 侧启动 AcceptSocketService 接收 slave 连接、在 slave 侧启动 HAClient 拉取主日志，GroupTransferService 为 SYNC_MASTER 的写入等待副本确认，HAConnectionStateNotificationService 跟踪连接状态变化：

- **Kafka**：分区级 ISR + leader epoch → 元数据与副本都强一致（KRaft）；代价是要维护 controller/quorum，分区多了元数据也重；
- **RocketMQ**：NameServer 只做登记（AP 倾向）；副本是 broker 级；需要自动选主时上 DLedger / Controller 模式（RQ8 讲过）；经典主从默认不自动切换，inSyncReplicas 默认 1 还包含 master 自己，要真正等 slave 同步得配置 ≥2。

**这里能看出两条路的哲学差异**：Kafka 选择把元数据做成一条强一致的 Raft 日志，RocketMQ 选择把元数据做成可重建的缓存。前者在"谁说了算"上更清晰（controller 权威），后者在"路由层足够简单"上更极致（NameServer 无状态、多实例即可），但把选主/副本一致性交给了 Broker 的 DLedger/Controller 或运维流程。没有免费的午餐，选型时要看团队的技术栈与运维取舍。

---

## 四、设计取舍：优缺点对照

### 4.1 优缺点表

| 维度 | Kafka | RocketMQ |
|---|---|---|
| 吞吐（顺序写 + 零拷贝 + 批量） | 极高 | 高（共享 CommitLog，写入更集中） |
| 单分区/队列的可靠性 | 强（ISR + acks=all + minISR） | broker 主从（DLedger/Controller 可自动切换） |
| 顺序性 | 分区内有序，全局靠业务 | 队列内有序，本地锁 + 单线程消费 |
| 延迟消息 | 无原生支持 | 18 级 + 时间轮 |
| 消息重试/死信 | 无内置 | `%RETRY%` / %DLQ% |
| 事务 | exactly-once 流处理 | 本地事务最终一致 |
| 消费模型 | 业务 poll 拉取 | Push 封装（内部拉 + 长轮询） |
| 消费组协调 | Broker GroupCoordinator | 客户端 Rebalance（5.x 也支持 broker 分配） |
| 元数据/协调 | ZK → KRaft（自带 Raft） | 无状态 NameServer + Broker 注册 |
| 运维 | 集群规模大时分区/元数据管理复杂 | 组件少（NameServer 无状态），运维简单 |
| 生态 | Kafka Streams / Connect / 生态广 | 业务消息场景、RocketMQ Connect / Proxy |

![能力边界与选型决策](09-Kafka与RocketMQ对比-figs/fig3-boundary.png)

**取舍的核心**其实就一句话：**Kafka 把"分区日志"做到极致，用强一致的分区副本和顺序 IO 换吞吐与流式语义；RocketMQ 把"消息功能"做到极致，用共享日志 + 索引和小巧的路由层，换来延迟/事务/重试/死信这些业务开箱即用的能力。**

---

## 五、场景怎么选与迁移成本

### 5.1 场景怎么选

| 场景 | 更合适 | 原因 |
|---|---|---|
| 日志采集、埋点、CDC、流计算 | **Kafka** | 高吞吐顺序写、分区级副本、与 Flink/Spark 生态 |
| 电商订单、支付、延迟关单、定时通知 | **RocketMQ** | 内置延迟消息、事务消息、重试/死信、长轮询 |
| 跨分区 exactly-once 流处理 | **Kafka** | 事务 + read_committed + Streams |
| 顺序消息 + 失败可重试 | **RocketMQ** | 队列锁 + %RETRY% / %DLQ% |
| 超大规模分区（数十万） | 视版本 | Kafka KRaft 提升扩展性；RocketMQ 队列轻但副本粒度粗 |
| 团队不想维护大量组件/只做业务消息 | **RocketMQ** 或 Kafka KRaft | NameServer 无状态；KRaft 去掉 ZK，但元数据/controller 仍需维护 |

### 5.2 迁移成本

两者**没有二进制格式兼容**，也不能直接搬磁盘：

| 项 | 迁移要做什么 |
|---|---|
| 客户端 | 换 SDK、重写 `Producer`/Consumer；同步/异步/单向 API 语义不同 |
| 存储 | 不可直接迁移；通过双写或桥接工具（应用层 / Connector / 自研同步） |
| offset / 消费进度 | Kafka __consumer_offsets vs RocketMQ offset，语义不同，需重建 |
| 事务 | Kafka 事务 vs RocketMQ 事务消息语义完全不同，不能直接平移 |
| 延迟 | Kafka 无原生延迟；RocketMQ 的上游逻辑要改到消费端或外部调度 |
| 重试/死信 | RocketMQ 内置；Kafka 要业务自己补 |
| 顺序 | Kafka 分区内顺序 vs RocketMQ 队列内顺序，key/队列映射要重新设计 |
| 运维 | 部署、监控、调优参数都要换一套 |

**建议**："双写 + 影子消费 + 按业务灰度切换"，先迁非核心 Topic；确认语义（尤其是延迟/事务/重试）在新平台怎么落地。迁移前把三件事想清楚：这些消息是否需要延迟/事务/自动重试；消费端是否已幂等；监控与告警如何在新平台重建。不要只做"API 替换"，事务消息和延迟消息的语义差异是迁移中最容易出事故的地方。

---

## 六、生产视角

### 6.1 部署形态

- **Kafka（KRaft）**：Broker 节点若干 + Controller 节点（3 个左右的 quorum，可合并部署）；不再依赖 ZooKeeper；Topic 分区数/副本数决定并行度与副本开销。
- **RocketMQ**：NameServer 两个以上（无状态，客户端与 Broker 都配全量地址）+ Broker 主从组（master/slave）；需要自动选主时选择 DLedger 或 Controller 模式（Controller 独立 quorum + Broker 经 ReplicasManager 注册/心跳）。
- **资源规划**：Kafka 分区数增长要同步评估文件句柄、副本同步线程和 controller 元数据；RocketMQ 队列数可以更多，但要评估 ConsumeQueue 文件数、rebalance 成本和 broker 级复制粒度粗的问题（RQ1/RQ2）。

### 6.2 调优重点

| 项 | Kafka | RocketMQ |
|---|---|---|
| 批量 | `batch.size`、linger.ms | pullBatchSize、consumeMessageBatchMaxSize |
| 压缩 | compression.type（lz4/zstd） | 消息体压缩 / broker 压缩配置 |
| 可靠性 | acks=all、min.insync.replicas、enable.idempotence | brokerRole、inSyncReplicas、flushDiskType |
| 线程/并发 | num.io.threads、num.network.threads | sendMessageThreadPoolNums、消费线程池 |
| 副本 | ISR / replica.fetch.&#42; | haMaxGapNotInSync、SlaveSynchronize |
| 存储 | log.segment.bytes、retention.&#42; | mappedFileSizeCommitLog、mappedFileSizeConsumeQueue、fileReservedTime |

### 6.3 监控指标对照

| 关注点 | Kafka | RocketMQ |
|---|---|---|
| 副本落后 | UnderReplicatedPartitions | dispatchBehindBytes、connectionCount、slave offset 差距 |
| 写入 | RequestHandlerAvgIdlePercent、BytesInPerSec | putMessageTimesTotal、putMessageEntireTimeMax |
| 消费积压 | records-lag-max | mqadmin consumerProgress、scheduleMessageOffset |
| 元数据/协调 | controller 状态、ActiveControllerCount | brokerLiveTable、NameServer 注册失败日志 |
| 延迟 | 无（没有延迟消息） | scheduleMessageOffset_{level}、时间轮指标 |
| 重试/死信 | 业务自建指标 | %RETRY% 积压、%DLQ% 消息数 |

### 6.4 常见坑对照

| 坑 | Kafka | RocketMQ |
|---|---|---|
| 消费能力不足 | max.poll.records 太大/业务慢导致 rebalance | 缓存超阈值触发流控；消费线程打满 |
| 重复消费 | 事务/幂等不完整或 rebalance 前未提交 offset | 发送重试、消费重试、长轮询超时等导致 at-least-once |
| 顺序问题 | 分区键选错/跨分区即无序 | 发送换队列、顺序消费锁过期、并发发送同一 key |
| 延迟需求 | 需自建延迟 topic + 调度 | 注意等级 clamp、时间轮 1s 精度与 7 天 TTL |
| 副本不一致 | ISR 配置/Acks 设置不当 | inSyncReplicas 误解、经典主从无自动切换 |
| 元数据问题 | controller quorum 健康 | NameServer 多实例短暂不一致、2 分钟超时剔除 |

---

## 七、面试怎么答："Kafka 和 RocketMQ 有什么区别"

**及格**：
> Kafka 吞吐更高，适合日志/流处理；RocketMQ 功能多，支持延迟消息、事务消息、消息重试。

**良好**：
> 1. **存储模型**：Kafka 分区是独立日志，每分区一份 .log/.index；RocketMQ 所有队列共享 CommitLog，每个队列是 20B 的 ConsumeQueue 索引
> 2. **副本**：Kafka 分区级 ISR + leader epoch；RocketMQ 是 broker 级主从（DLedger/Controller 自动切换）
> 3. **元数据**：Kafka ZK → KRaft（Raft 元数据日志）；RocketMQ 无状态 NameServer + Broker 注册
> 4. **消费**：Kafka 业务 poll()，Broker 端 GroupCoordinator 协调；RocketMQ Push 封装 + 长轮询，客户端 rebalance
> 5. **功能**：RocketMQ 内置延迟（18 级 + 时间轮）、事务消息（半消息 + 回查）、重试/死信；Kafka 靠生态/业务实现
> 6. **读路径**：Kafka 顺序读 + 零拷贝；RocketMQ 索引 + 随机读（靠 page cache）

**优秀**：
> 补充源码细节：
> - Kafka DefaultRecordBatch.RECORD_BATCH_OVERHEAD=61，OffsetIndex 条目 8B，默认 4096B 一条索引，`segment.index.bytes=10MB`；LogConfig 段文件默认 1GB
> - RocketMQ ConsumeQueue.CQ_STORE_UNIT_SIZE=20，mappedFileSizeCommitLog=1GB，delayLevel2QueueId(level)=level-1
> - Kafka 幂等/事务默认 enable.idempotence=true、acks=all、max.in.flight=5；RocketMQ 同步发送默认重试 2 次
> - RocketMQ 事务消息是"半消息 + checkLocalTransaction 回查"，Kafka 事务是"transactional.id + 事务协调器 + read_committed"——不是一回事
> - Kafka KRaft 的 QuorumController 单线程状态机；RocketMQ RouteInfoManager 五张内存表 + 每 30s 注册

**追问补充**：

- **"为什么 Kafka 吞吐高？"** 分区内顺序写、批量、压缩、零拷贝、页缓存；副本并行同步。
- **"RocketMQ 为什么能做到延迟/事务？"** 因为它有中心化的调度/回查机制（ScheduleMessageService、TransactionalMessageCheckService），而且队列模型让延迟/重试可以做成独立 topic。
- **"RocketMQ 消费为什么像推送？"** Push 只是封装：PullMessageService 拉 + broker 长轮询挂起。
- **"什么场景选哪个？"** 日志流/流计算/生态 → Kafka；业务消息/延迟/事务/死信 → RocketMQ。

---

## 八、写在最后：RocketMQ 子系列完结

RocketMQ 9 篇到这里全部完成：

| 篇 | 主题 | 一句话 |
|---|---|---|
| RQ1 核心 | 队列而不是分区 | 队列是路由与消费单元，不是独立日志 |
| RQ2 核心 | CommitLog 与 ConsumeQueue | 写一份、读两份：共享日志 + 20B 索引 |
| RQ3 扩展 | 生产者发送与路由 | SYNC/ASYNC/ONEWAY + NameServer 路由 + 重试 |
| RQ4 扩展 | Push 消费与长轮询 | 像推其实是拉；没消息就挂起 15s |
| RQ5 扩展 | 顺序与重试死信 | 队列锁 + 单线程；%RETRY%/%DLQ% |
| RQ6 核心 | 事务消息 | 半消息 + 本地事务 + 回查 |
| RQ7 扩展 | 延迟消息与时间轮 | 18 个等级 + TimerMessageStore |
| RQ8 核心 | NameServer 与高可用 | 无状态路由 + Broker 注册 + 主从 HA |
| RQ9 核心 | Kafka vs RocketMQ | 两种消息模型的源码级对比 |

**RocketMQ 的主线一句话**：

> 队列很轻（20 字节索引），日志很重（共享 CommitLog）；功能很多（延迟/事务/重试），协调很轻（NameServer 无状态）。

到这里，**Java 常用中间件源码深挖** 已经完成三个子系列 + 它们各自的索引：

- **Redis**：12 篇 + 索引
- **Kafka**：10 篇 + 索引
- **RocketMQ**：9 篇（索引待补）

下一个子系列：**MySQL（12 篇）**——从存储结构、索引、SQL 执行到事务、锁与高可用。

---

*本文对比源码为 Apache Kafka 3.7.0（tag 3.7.0）与 Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0）：Kafka 的 `DefaultRecordBatch.java`、LogConfig.java、OffsetIndex.java、ProducerConfig.java、ConsumerConfig.java、AbstractCoordinator.java、TransactionManager.java、QuorumController.java、KafkaRaftClient.java；RocketMQ 的 MessageQueue.java、TopicConfig.java、ConsumeQueue.java、CommitLog.java、MessageStoreConfig.java、DefaultMQProducerImpl.java、DefaultMQPushConsumer.java、RebalanceImpl.java、DefaultHAService.java、BrokerRole.java、MixAll.java、RouteInfoManager.java。函数名以对应版本为准。*
