# RocketMQ 源码深挖 ⑨/9 · Kafka vs RocketMQ：两种消息模型的源码级对比

**把两套源码都读完，会发现它们的差别不在 API，而在"一条消息在磁盘上长什么样"：Kafka 的分区本身就是一条独立日志，一切都围绕这条日志生长；RocketMQ 的队列只是一个 20 字节条目的索引，真正的数据躺在所有队列共享的一份 CommitLog 里。这个分岔，决定了副本、事务、延迟、消费协调的所有不同。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第九篇（核心篇，最终篇）。前面八篇把 RocketMQ 拆完了，本篇做**综合对比**：同一个问题（存、生产、消费、一致性、延迟）两家怎么解、各自代价是什么、什么时候选谁。
>
> **对比源码版本**：Apache Kafka 3.7.0（tag `3.7.0`）与 Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`）。

---

## 一、一句话说清两种模型

**Kafka：分区是一条日志。**

```
Topic
 └── Partition 0 ── .log / .index / .timeindex（独立文件、独立副本、独立 offset）
 └── Partition 1 ── ...
```

**RocketMQ：队列只是索引，数据在共享日志里。**

```
                ┌─────────────────────────────────────┐
                │  CommitLog：所有队列共享，顺序追加，1GB 文件 │
                └─────────────────────────────────────┘
                       ▲            ▲            ▲
        topicA/queue0  │  topicA/queue1 │  topicB/queue0 ...  ← 每队列一条 20B 索引
```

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
| 重试/死信 | 业务自己实现（或重试主题模式） | `%RETRY%` / `%DLQ%` 内置 |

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

```java
// storage/.../LogConfig.java（Kafka 3.7）
public static final int DEFAULT_SEGMENT_BYTES = 1024 * 1024 * 1024; // 1GB
public static final int DEFAULT_INDEX_INTERVAL_BYTES = 4096;        // 每 4KB 一条索引
public static final int DEFAULT_SEGMENT_INDEX_BYTES = 10 * 1024 * 1024; // 索引文件上限 10MB
```
```java
// storage/.../OffsetIndex.java
private static final int ENTRY_SIZE = 8;   // 4B 相对 offset + 4B 物理位置
```

- 每分区独立段文件（.log/.index/.timeindex），**顺序写 + 零拷贝读**（K2）
- 稀疏索引：每 4096 字节才记一条 → 索引小，但找消息要多读一点点
- 分区内有序：**offset 是分区内的逻辑位置**

### 2.2 RocketMQ：20 字节索引与共享 CommitLog

```java
// store/.../ConsumeQueue.java
/**
 * ConsumeQueue's store unit. Size: CommitLog Physical Offset(8) + Body Size(4) + Tag HashCode(8) = 20 Bytes
 */
public static final int CQ_STORE_UNIT_SIZE = 20;
```
```java
// store/.../config/MessageStoreConfig.java
private int mappedFileSizeCommitLog = 1024 * 1024 * 1024;                         // 1GB
private int mappedFileSizeConsumeQueue = 300000 * ConsumeQueue.CQ_STORE_UNIT_SIZE; // 约 6MB
private String messageDelayLevel = "1s 5s 10s 30s 1m 2m 3m 4m 5m 6m 7m 8m 9m 10m 20m 30m 1h 2h";
```

- 所有队列共享一个 CommitLog，写入是全局顺序追加（`putMessageLock` 串行）
- 每个队列一份 ConsumeQueue，**每条消息一条 20B 索引**（物理偏移 8 + 大小 4 + tag 哈希 8）→ 消费查索引再随机读 CommitLog
- 队列可以很多很轻，但存在**读放大**（K1、RQ2 讲过）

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
// RocketMQ client/.../producer/DefaultMQProducerImpl.java / DefaultMQProducer.java
private int sendMsgTimeout = 3000;                    // 3s
private int retryTimesWhenSendFailed = 2;             // 同步重试 2 次
private int retryTimesWhenSendAsyncFailed = 2;
private int maxMessageSize = 1024 * 1024 * 4;         // 4MB
```

**对比**：Kafka 默认等 `acks=all` 且幂等开启；RocketMQ 默认同步发送 3s 超时、失败重试 2 次（总 3 次尝试），默认不开启"换 broker 重试"。两者的"可靠"默认值其实都偏保守。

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

**对比**：Kafka 的消费由业务线程 `poll()` 驱动；RocketMQ 的 Push 是框架替你拉（`PullMessageService` + 长轮询），业务只写 listener。

---

## 三、关键流程对比

![Kafka vs RocketMQ](09-Kafka与RocketMQ对比-figs/fig1-compare.png)

### 3.1 读路径：顺序读 + 零拷贝 vs 查索引 + 随机读

| | Kafka | RocketMQ |
|---|---|---|
| 读单位 | 分区内的连续日志 | CommitLog 中的一条消息（按物理偏移） |
| 传输 | `sendfile` 零拷贝（K2） | 读 ConsumeQueue → 读 CommitLog（page cache） |
| 冷数据 | 顺序读，仍较快 | 随机读，page cache 不命中时变慢 |
| 追新数据 | 顺序读，很快 | 通常在 page cache 里，很快 |

**结论**：Kafka 的读更像"流"，RocketMQ 的读更像"按索引取记录"。消费严重落后时，RocketMQ 的读放大更明显。

### 3.2 消费协调：Broker 端协调 vs 客户端 rebalance

Kafka 的消费组协调在 Broker 端的 `GroupCoordinator`，客户端发 `JoinGroup`/`SyncGroup`：

```java
// Kafka clients/.../consumer/internals/AbstractCoordinator.java（节选）
boolean ensureActiveGroup(final Timer timer) {
    // always ensure that the coordinator is ready because we may have been disconnected
    // when sending heartbeats and does not necessarily require us to rejoin the group.
    if (!ensureCoordinatorReady(timer)) {
        return false;
    }

    startHeartbeatThreadIfNeeded();
    return joinGroupIfNeeded(timer);
}
```

RocketMQ 的 rebalance 在客户端 `RebalanceImpl`，由客户端定期计算自己该拿哪些队列：

```java
// RocketMQ client/.../impl/consumer/RebalanceImpl.java（节选）
public boolean doRebalance(final boolean isOrder) {
    boolean balanced = true;
    Map<String, SubscriptionData> subTable = this.getSubscriptionInner();
    if (subTable != null) {
        for (final Map.Entry<String, SubscriptionData> entry : subTable.entrySet()) {
            final String topic = entry.getKey();
            try {
                if (!clientRebalance(topic) && tryQueryAssignment(topic)) {
                    boolean result = this.getRebalanceResultFromBroker(topic, isOrder);
                    ...
                } else {
                    boolean result = this.rebalanceByTopic(topic, isOrder);
                    ...
                }
            } catch (Throwable e) { ... }
        }
    }
    return balanced;
}
```

**对比**：

- **Kafka**：协调者是 Broker（`GroupCoordinator`），成员通过 JoinGroup/SyncGroup 同步组状态；客户端只负责心跳和提交 offset → 组状态一致性强，但 rebalance 期间会 stop-the-world
- **RocketMQ**：协调在客户端（`RebalanceImpl` 拉路由 + 本地分配），Broker 只存 offset；5.x 也支持 "broker 分配"（`clientRebalance` 为 false 时走 `queryAssignment`）→ 更轻，但客户端之间可能瞬时不一致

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

- `transactional.id` + `producerId/epoch` + `__transaction_state` + 事务 marker
- 消费者 `isolation.level=read_committed`，受 LSO 限制
- 解决的是"跨分区写入 + 消费位点"的原子性（exactly-once 流处理）

**RocketMQ 事务消息**（RQ6）是"业务本地事务 + 发消息"的最终一致：

```java
// RocketMQ DefaultMQProducerImpl.java（节选）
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
switch (sendResult.getSendStatus()) {
    case SEND_OK: {
        localTransactionState = localTransactionListener.executeLocalTransaction(msg, arg);
        ...
    }
    ...
}
this.endTransaction(msg, sendResult, localTransactionState, localException);
```

- 半消息 + `executeLocalTransaction` + `endTransaction` + `checkLocalTransaction` 回查
- 解决的是"本地 DB 事务与消息发送同成同败"

**两者不是一回事**：

| 维度 | Kafka 事务 | RocketMQ 事务消息 |
|---|---|---|
| 目标 | 生产-消费链路 exactly-once | 本地事务与消息发送最终一致 |
| 状态管理 | Broker 事务协调器 | 半消息 + 回查业务状态 |
| 消费者可见性 | `read_committed` / LSO | 提交后重写进真实 topic |
| 业务参与 | 只需用事务 API | 要实现 `TransactionListener` |

### 3.4 延迟与重试：内置 vs 业务自建

**RocketMQ** 内置：

- 延迟等级 18 档（`1s 5s 10s 30s 1m 2m 3m 4m 5m 6m 7m 8m 9m 10m 20m 30m 1h 2h`）+ 5.x 时间轮（`rmq_sys_wheel_timer`，精度 1s、最长 3 天）
- 消费失败自动进 `%RETRY%{group}`（`delayLevel = 3 + reconsumeTimes`，默认 16 次后 `%DLQ%`）

**Kafka** 没有原生延迟消息，也没有内置的重试队列/死信队列：

- 业务失败重试一般在消费端实现（`seek` 回退/重试 topic/暂停分区）
- 需要延迟时可以"投递到延迟 topic + 定时消费"或用外部调度

**这是业务开发最直接的差异**：RocketMQ "开箱即用"，Kafka "给你原语，自己组合"。

### 3.5 元数据与高可用：KRaft vs NameServer + Broker HA

**Kafka 3.7**：KRaft 生产可用，元数据本身是 Raft 日志（`__cluster_metadata`），active controller 是 quorum leader，standby 只 replay；ZK 模式仍存在但已弃用（K8）。

**RocketMQ**：NameServer 是**无状态路由登记处**（五张内存表，不选主、不持久化、节点不同步）；Broker 的主从复制与选主由 HA 负责：

```java
// RocketMQ store/.../ha/DefaultHAService.java（节选）
public void init(final DefaultMessageStore defaultMessageStore) throws IOException {
    this.defaultMessageStore = defaultMessageStore;
    this.acceptSocketService = new DefaultAcceptSocketService(defaultMessageStore.getMessageStoreConfig());
    this.groupTransferService = new GroupTransferService(this, defaultMessageStore);
    if (this.defaultMessageStore.getMessageStoreConfig().getBrokerRole() == BrokerRole.SLAVE) {
        this.haClient = new DefaultHAClient(this.defaultMessageStore);
    }
    this.haConnectionStateNotificationService = new HAConnectionStateNotificationService(this, defaultMessageStore);
}
```

```java
// RocketMQ store/.../config/BrokerRole.java
public enum BrokerRole {
    ASYNC_MASTER,
    SYNC_MASTER,
    SLAVE;
}
```

- **Kafka**：分区级 ISR + leader epoch → 元数据与副本都"强一致"（KRaft）；代价是要维护 controller/quorum，分区多了元数据也重
- **RocketMQ**：NameServer 只做登记（AP 倾向）；副本是 broker 级；需要自动选主时上 DLedger / Controller 模式（RQ8 讲过）

---

## 四、设计取舍：优缺点对照

### 4.1 优缺点表

| 维度 | Kafka | RocketMQ |
|---|---|---|
| 吞吐（顺序写 + 零拷贝 + 批量） | 极高 | 高（共享 CommitLog，写入更集中） |
| 单分区/队列的可靠性 | 强（ISR + acks=all + minISR） | broker 主从（DLedger/Controller 可自动切换） |
| 顺序性 | 分区内有序，全局靠业务 | 队列内有序，本地锁 + 单线程消费 |
| 延迟消息 | 无原生支持 | 18 级 + 时间轮 |
| 消息重试/死信 | 无内置 | `%RETRY%` / `%DLQ%` |
| 事务 | exactly-once 流处理 | 本地事务最终一致 |
| 消费模型 | 业务 `poll` 拉取 | Push 封装（内部拉 + 长轮询） |
| 消费组协调 | Broker GroupCoordinator | 客户端 Rebalance（5.x 也支持 broker 分配） |
| 元数据/协调 | ZK → KRaft（自带 Raft） | 无状态 NameServer + Broker 注册 |
| 运维 | 集群规模大时分区/元数据管理复杂 | 组件少（NameServer 无状态），运维简单 |
| 生态 | Kafka Streams / Connect / 生态广 | 业务消息场景、RocketMQ Connect / Proxy |

**取舍的核心**其实就一句话：**Kafka 把"分区日志"做到极致，用强一致的分区副本和顺序 IO 换吞吐与流式语义；RocketMQ 把"消息功能"做到极致，用共享日志 + 索引和小巧的路由层，换来延迟/事务/重试/死信这些业务开箱即用的能力。**

## 五、场景怎么选与迁移成本

### 5.1 场景怎么选

| 场景 | 更合适 | 原因 |
|---|---|---|
| 日志采集、埋点、CDC、流计算 | **Kafka** | 高吞吐顺序写、分区级副本、与 Flink/Spark 生态 |
| 电商订单、支付、延迟关单、定时通知 | **RocketMQ** | 内置延迟消息、事务消息、重试/死信、长轮询 |
| 跨分区 exactly-once 流处理 | **Kafka** | 事务 + `read_committed` + Streams |
| 顺序消息 + 失败可重试 | **RocketMQ** | 队列锁 + `%RETRY%` / `%DLQ%` |
| 超大规模分区（数十万） | 视版本 | Kafka KRaft 提升扩展性；RocketMQ 队列轻但副本粒度粗 |
| 团队不想维护 ZK/KRaft 复杂度 | **RocketMQ** 或 Kafka KRaft | NameServer 无状态；KRaft 去 ZK |

### 5.2 迁移成本

两者**没有二进制格式兼容**，也不能直接搬磁盘：

| 项 | 迁移要做什么 |
|---|---|
| 客户端 | 换 SDK、重写 `Producer`/`Consumer`；同步/异步/单向 API 语义不同 |
| 存储 | 不可直接迁移；通过双写或桥接工具（应用层 / Connector / 自研同步） |
| offset / 消费进度 | Kafka `__consumer_offsets` vs RocketMQ offset，语义不同，需重建 |
| 事务 | Kafka 事务 vs RocketMQ 事务消息语义完全不同，不能直接平移 |
| 延迟 | Kafka 无原生延迟；RocketMQ 的上游逻辑要改到消费端或外部调度 |
| 重试/死信 | RocketMQ 内置；Kafka 要业务自己补 |
| 顺序 | Kafka 分区内顺序 vs RocketMQ 队列内顺序，key/队列映射要重新设计 |
| 运维 | 部署、监控、调优参数都要换一套 |

**建议**："双写 + 影子消费 + 按业务灰度切换"，先迁非核心 Topic；确认语义（尤其是延迟/事务/重试）在新平台怎么落地。

---

## 六、生产视角

### 6.1 部署形态

```
Kafka（KRaft）：  broker × N + controller × 3（可合并部署）
RocketMQ：       NameServer × 2+  +  broker（master/slave）× N
                 （或 controller 模式：controller × 3 + broker）
```

### 6.2 调优重点

| 项 | Kafka | RocketMQ |
|---|---|---|
| 批量 | `batch.size`、`linger.ms` | `pullBatchSize`、`consumeMessageBatchMaxSize` |
| 压缩 | `compression.type`（lz4/zstd） | 消息体压缩 / broker 压缩配置 |
| 可靠性 | `acks=all`、`min.insync.replicas`、`enable.idempotence` | `brokerRole`、`inSyncReplicas`、`flushDiskType` |
| 线程/并发 | `num.io.threads`、`num.network.threads` | `sendMessageThreadPoolNums`、消费线程池 |
| 副本 | ISR / `replica.fetch.*` | `haMaxGapNotInSync`、`SlaveSynchronize` |
| 存储 | `log.segment.bytes`、`retention.*` | `mappedFileSizeCommitLog`、`mappedFileSizeConsumeQueue`、`fileReservedTime` |

### 6.3 监控指标对照

| 关注点 | Kafka | RocketMQ |
|---|---|---|
| 副本落后 | `UnderReplicatedPartitions` | `dispatchBehindBytes`、`connectionCount`、slave offset 差距 |
| 写入 | `RequestHandlerAvgIdlePercent`、`BytesInPerSec` | `putMessageTimesTotal`、`putMessageEntireTimeMax` |
| 消费积压 | `records-lag-max` | `mqadmin consumerProgress`、`scheduleMessageOffset` |
| 元数据/协调 | controller 状态、`ActiveControllerCount` | `brokerLiveTable`、NameServer 注册失败日志 |
| 延迟 | 无（没有延迟消息） | `scheduleMessageOffset_{level}`、时间轮指标 |

---

## 七、面试怎么答："Kafka 和 RocketMQ 有什么区别"

**及格**：
> Kafka 吞吐更高，适合日志/流处理；RocketMQ 功能多，支持延迟消息、事务消息、消息重试。

**良好**：
> 1. **存储模型**：Kafka 分区是独立日志，每分区一份 .log/.index；RocketMQ 所有队列共享 CommitLog，每个队列是 20B 的 ConsumeQueue 索引
> 2. **副本**：Kafka 分区级 ISR + leader epoch；RocketMQ 是 broker 级主从（DLedger/Controller 自动切换）
> 3. **元数据**：Kafka ZK → KRaft（Raft 元数据日志）；RocketMQ 无状态 NameServer + Broker 注册
> 4. **消费**：Kafka 业务 `poll()`，Broker 端 GroupCoordinator 协调；RocketMQ Push 封装 + 长轮询，客户端 rebalance
> 5. **功能**：RocketMQ 内置延迟（18 级 + 时间轮）、事务消息（半消息+回查）、重试/死信；Kafka 靠生态/业务实现
> 6. **读路径**：Kafka 顺序读 + 零拷贝；RocketMQ 索引 + 随机读（靠 page cache）

**优秀**：
> 补充源码细节：
> - Kafka `DefaultRecordBatch.RECORD_BATCH_OVERHEAD=61`，`OffsetIndex` 条目 8B，默认 4096B 一条索引，`segment.index.bytes=10MB`
> - RocketMQ `ConsumeQueue.CQ_STORE_UNIT_SIZE=20`，`mappedFileSizeCommitLog=1GB`，`delayLevel2QueueId(level)=level-1`
> - Kafka 幂等/事务默认 `enable.idempotence=true`、`acks=all`、`max.in.flight=5`；RocketMQ 同步发送默认重试 2 次
> - RocketMQ 事务消息是"半消息 + `checkLocalTransaction` 回查"，Kafka 事务是"transactional.id + 事务协调器 + `read_committed`"——不是一回事
> - Kafka KRaft 的 `QuorumController` 单线程状态机；RocketMQ `RouteInfoManager` 五张内存表 + 每 30s 注册

**追问补充**：
- **"为什么 Kafka 吞吐高？"** 分区内顺序写、批量、压缩、零拷贝、页缓存；副本并行同步
- **"RocketMQ 为什么能做到延迟/事务？"** 因为它有中心化的调度/回查机制（`ScheduleMessageService`、`TransactionalMessageCheckService`），而且队列模型让延迟/重试可以做成独立 topic
- **"RocketMQ 消费为什么像推送？"** Push 只是封装：`PullMessageService` 拉 + broker 长轮询挂起
- **"什么场景选哪个？"** 日志流/流计算/生态 → Kafka；业务消息/延迟/事务/死信 → RocketMQ

---

## 八、写在最后：RocketMQ 子系列完结

RocketMQ 9 篇到这里全部完成：

| 篇 | 主题 | 一句话 |
|---|---|---|
| RQ1 核心 | 队列而不是分区 | 队列是路由与消费单元，不是独立日志 |
| RQ2 核心 | CommitLog 与 ConsumeQueue | 写一份、读两份：共享日志 + 20B 索引 |
| RQ3 扩展 | 生产者发送与路由 | SYNC/ASYNC/ONEWAY + NameServer 路由 + 重试 |
| RQ4 扩展 | Push 消费与长轮询 | 像推其实是拉；没消息就挂起 15s |
| RQ5 扩展 | 顺序与重试死信 | 队列锁 + 单线程；`%RETRY%`/`%DLQ%` |
| RQ6 核心 | 事务消息 | 半消息 + 本地事务 + 回查 |
| RQ7 扩展 | 延迟消息与时间轮 | 18 个等级 + `TimerMessageStore` |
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

*本文对比源码为 Apache Kafka 3.7.0（tag `3.7.0`）与 Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`）：Kafka 的 `DefaultRecordBatch.java`、`LogConfig.java`、`OffsetIndex.java`、`ProducerConfig.java`、`ConsumerConfig.java`、`AbstractCoordinator.java`、`TransactionManager.java`、`QuorumController.java`、`KafkaRaftClient.java`；RocketMQ 的 `MessageQueue.java`、`TopicConfig.java`、`ConsumeQueue.java`、`CommitLog.java`、`MessageStoreConfig.java`、`DefaultMQProducerImpl.java`、`DefaultMQPushConsumer.java`、`RebalanceImpl.java`、`DefaultHAService.java`、`BrokerRole.java`、`MixAll.java`、`RouteInfoManager.java`。函数名以对应版本为准。*
