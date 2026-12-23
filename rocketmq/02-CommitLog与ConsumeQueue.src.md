# RocketMQ 源码深挖 ②/9 · CommitLog 与 ConsumeQueue：存储分离的代价与收益

**RocketMQ 的队列不存数据——所有消息都追加进同一份 CommitLog，每个队列只是一条 20 字节的索引。写入是"一份顺序写"，读取是"先查索引、再随机读"。这种存储分离让队列可以又多又轻，但也让读放大、分发延迟、恢复成本成了永恒的话题。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第二篇（核心篇）。RQ1 讲了"队列不持有日志"，本篇进入**存储层**：CommitLog 怎么顺序写、ConsumeQueue 怎么建、读路径与恢复。
>
> **源码版本**：Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`），涉及 `store/.../CommitLog.java`、`ConsumeQueue.java`、`DefaultMessageStore.java`、`MessageDecoder.java`、`MappedFileQueue.java`、`common/.../UtilAll.java`、`store/.../config/MessageStoreConfig.java`。

---

## 一、先说人话：一份日志，两种视角

RocketMQ 的存储只有一份"数据"：

```
             写（生产者）
                 │
                 ▼
  ┌────────────────────────────────────┐
  │  CommitLog：全局一份，顺序追加        │  ← 物理偏移（physical offset）
  │  所有 Topic、所有队列的消息都在这     │
  └────────────────────────────────────┘
                 │ 后台异步分发
                 ▼
  ┌────────────────────┐   ┌────────────────────┐
  │ ConsumeQueue       │   │ ConsumeQueue       │
  │ topicA / queue0    │   │ topicA / queue1    │  ← 逻辑队列（queue offset）
  │ 每条 20 字节索引   │   │ 每条 20 字节索引   │
  └────────────────────┘   └────────────────────┘
```

- **CommitLog（物理）**：消息实际存在哪，所有 Topic/队列共享；写入是**纯顺序追加**
- **ConsumeQueue（逻辑）**：每个 Topic 的每个队列一条索引，每条索引 20 字节，指向 CommitLog 中的一条消息

**"写一份、读两份"**——写入只写 CommitLog；读完要经过 ConsumeQueue 的索引，再去 CommitLog 取消息体。

---

## 二、背景：为什么把存储拆开

### 2.1 收益

- **一份顺序写**：所有 Topic、所有队列共享同一个 CommitLog，写入吞吐只跟顺序写速度有关，不随队列数增加
- **队列很轻**：队列不存数据，只存 20 字节/条的索引——队列数、Topic 数可以放心设大
- **page cache 友好**：顺序写 + mmap 让操作系统页缓存自然工作

### 2.2 代价

- **读放大**：读一条消息要两步：先读 ConsumeQueue 的 20 字节，再按偏移去 CommitLog 随机读
- **分发延迟**：消息写入 CommitLog 后，ConsumeQueue 是**后台异步**构建的——`dispatchBehindBytes` 就是"还没分发到的字节数"
- **恢复复杂**：两份数据要一致；ConsumeQueue 可以重建，但重建要扫描 CommitLog

### 2.3 文件结构

```
store/
├── commitlog/
│   ├── 00000000000000000000        ← 1GB 一个文件
│   └── 000000001073741824
├── consumequeue/
│   └── TopicA/0/00000000000000000000   ← 每个队列一个 6MB 文件
└── index/                               ← 按 key 查的 IndexFile（可选）
```

文件名都是**偏移量左补零到 20 位**（`UtilAll.offset2FileName`）：

```java
// common/src/main/java/org/apache/rocketmq/common/UtilAll.java
public static String offset2FileName(final long offset) {
    final NumberFormat nf = NumberFormat.getInstance();
    nf.setMinimumIntegerDigits(20);
    nf.setMaximumFractionDigits(0);
    nf.setGroupingUsed(false);
    return nf.format(offset);
}
```

---

## 三、核心数据结构

![CommitLog 与 ConsumeQueue：存储分离](02-CommitLog与ConsumeQueue-figs/fig1-store.png)

### 3.1 CommitLog 里的一条消息

一条消息在 CommitLog 里的布局（`MessageDecoder` 计算 `storeSize` 的注释）：

```java
// common/src/main/java/org/apache/rocketmq/common/message/MessageDecoder.java
storeSize = 4 // 1 TOTALSIZE
    + 4 // 2 MAGICCODE
    + 4 // 3 BODYCRC
    + 4 // 4 QUEUEID
    + 4 // 5 FLAG
    + 8 // 6 QUEUEOFFSET
    + 8 // 7 PHYSICALOFFSET
    + 4 // 8 SYSFLAG
    + 8 // 9 BORNTIMESTAMP
    + bornhostLength // 10 BORNHOST
    + 8 // 11 STORETIMESTAMP
    + storehostAddressLength // 12 STOREHOSTADDRESS
    + 4 // 13 RECONSUMETIMES
    + 8 // 14 Prepared Transaction Offset
    + 4 + bodyLength // 14 BODY
    + 1 + topicLen // 15 TOPIC
    + 2 + propertiesLength // 16 propertiesLength
    + 0;
```

**几个字段值得注意**：

- **`QUEUEOFFSET`**：消息在它所属队列里的逻辑位置（queue offset）
- **`PHYSICALOFFSET`**：消息在 CommitLog 里的物理位置（这就是 ConsumeQueue 索引里存的值）
- **`QUEUEID`**：消息属于哪个队列

**一条消息同时知道自己"逻辑上在哪"和"物理上在哪"**——存储分离让这两个坐标必须是字段。

### 3.2 ConsumeQueue 的一条索引

```java
// store/src/main/java/org/apache/rocketmq/store/ConsumeQueue.java
/**
 * ConsumeQueue's store unit. Size: CommitLog Physical Offset(8) + Body Size(4) + Tag HashCode(8) = 20 Bytes
 */
public static final int CQ_STORE_UNIT_SIZE = 20;
```

```
┌─────────────────┬──────────────┬──────────────┐
│ CommitLog 物理偏移 (8B) │ 消息大小 (4B) │ Tag 哈希 (8B)  │
└─────────────────┬──────────────┬──────────────┘
```

写入就是三个 put：

```java
// ConsumeQueue.java（putMessagePositionInfo 内）
this.byteBufferIndex.putLong(offset);
this.byteBufferIndex.putInt(size);
this.byteBufferIndex.putLong(tagsCode);
```

**为什么是 20 字节？** 8 + 4 + 8。**只有物理偏移 + 大小，读的时候就能直接去 CommitLog 取数据；tag 哈希用于按 tag 过滤时的快速判断。**

### 3.3 关键默认值

```java
// store/src/main/java/org/apache/rocketmq/store/config/MessageStoreConfig.java
private int mappedFileSizeCommitLog = 1024 * 1024 * 1024;          // 1GB
private int mappedFileSizeConsumeQueue = 300000 * ConsumeQueue.CQ_STORE_UNIT_SIZE;  // 6MB
private boolean flushCommitLogTimed = true;
private FlushDiskType flushDiskType = FlushDiskType.ASYNC_FLUSH;
private int maxTransferBytesOnMessageInMemory = 1024 * 256;
```

- CommitLog **1GB 一个文件**，ConsumeQueue **约 6MB 一个文件**（30 万条索引）
- **默认异步刷盘**（`ASYNC_FLUSH`），配合 `flushCommitLogTimed` 定时刷盘——不是每条消息 fsync

---

## 四、关键流程

### 4.1 写入：CommitLog.asyncPutMessage

```java
// store/src/main/java/org/apache/rocketmq/store/CommitLog.java
public CompletableFuture<PutMessageResult> asyncPutMessage(final MessageExtBrokerInner msg) {
    ...
    MappedFile mappedFile = this.mappedFileQueue.getLastMappedFile();
    ...
    topicQueueLock.lock(topicQueueKey);
    try {
        if (needAssignOffset) {
            defaultMessageStore.assignOffset(msg);       // 分配 queue offset
        }
        ...
        putMessageLock.lock();                           // 全局追加锁
        try {
            ...
            result = mappedFile.appendMessage(msg, this.appendMessageCallback, putMessageContext);
            switch (result.getStatus()) {
                case PUT_OK:
                    onCommitLogAppend(msg, result, mappedFile);
                    break;
                case END_OF_FILE:
                    // 当前 1GB 文件写满了：换下一个文件，把这条消息重写一遍
                    mappedFile = this.mappedFileQueue.getLastMappedFile(0);
                    result = mappedFile.appendMessage(msg, this.appendMessageCallback, putMessageContext);
                    ...
                    break;
                case MESSAGE_SIZE_EXCEEDED:
                case PROPERTIES_SIZE_EXCEEDED:
                    return CompletableFuture.completedFuture(new PutMessageResult(PutMessageStatus.MESSAGE_ILLEGAL, result));
                ...
            }
        } finally {
            putMessageLock.unlock();
        }
        ...
    } finally {
        topicQueueLock.unlock(topicQueueKey);
    }
    ...
}
```

**写入的三个关键点**：

1. **`topicQueueLock`**：按 topic-queue 加锁，分配 `queueOffset`
2. **`putMessageLock`**：所有写入串行（CommitLog 是共享的）——这是写入并发的上限
3. **`END_OF_FILE`**：跨文件时把消息在新文件重写（不是拆成两半）

**CommitLog 只负责"把字节追加进去"**——ConsumeQueue 此时还没更新。

### 4.2 分发：ReputMessageService 异步构建 ConsumeQueue

消息写进 CommitLog 后，后台线程把它"翻译"成索引：

```java
// store/src/main/java/org/apache/rocketmq/store/DefaultMessageStore.java
class ReputMessageService extends ServiceThread {
    protected volatile long reputFromOffset = 0;

    public long behind() {
        return DefaultMessageStore.this.getConfirmOffset() - this.reputFromOffset;
    }

    public boolean isCommitLogAvailable() {
        return this.reputFromOffset < DefaultMessageStore.this.getConfirmOffset();
    }
    ...
}
```

`doReput` 里循环读取 CommitLog 的连续块、逐条解析成 `DispatchRequest`，再 `doDispatch` 到各个 `CommitLogDispatcher`：

```java
// DefaultMessageStore.java（CommitLogDispatcherBuildConsumeQueue）
class CommitLogDispatcherBuildConsumeQueue implements CommitLogDispatcher {
    @Override
    public void dispatch(DispatchRequest request) throws RocksDBException {
        final int tranType = MessageSysFlag.getTransactionValue(request.getSysFlag());
        switch (tranType) {
            case MessageSysFlag.TRANSACTION_NOT_TYPE:
            case MessageSysFlag.TRANSACTION_COMMIT_TYPE:
                putMessagePositionInfo(request);   // 写 20B 索引
                break;
            case MessageSysFlag.TRANSACTION_PREPARED_TYPE:
            case MessageSysFlag.TRANSACTION_ROLLBACK_TYPE:
                break;                              // 半消息/回滚消息不进 ConsumeQueue
        }
    }
}
```

**这里能看出两个事实**：

- **ConsumeQueue 的构建是异步的**：写入返回 ≠ 立刻可消费；分发落后由 `dispatchBehindBytes()` 反映
- **事务的 PREPARED / ROLLBACK 消息不进 ConsumeQueue**——它们要在 CommitLog 里，但不该被正常消费者读到（RQ6 细讲）

### 4.3 读取：查索引 → 读 CommitLog

```
Consumer 拉取 queueOffset=100 的消息
  → 读 topic/queueId 的 ConsumeQueue，取第 100 条 20B 索引
  → 得到 (commitLogOffset, size)
  → CommitLog.getData(commitLogOffset, size)
  → 返回消息体
```

`CommitLog.getData` 的定位方式很直接：

```java
// CommitLog.java
public SelectMappedBufferResult getData(final long offset, final boolean returnFirstOnNotFound) {
    int mappedFileSize = this.defaultMessageStore.getMessageStoreConfig().getMappedFileSizeCommitLog();
    MappedFile mappedFile = this.mappedFileQueue.findMappedFileByOffset(offset, returnFirstOnNotFound);
    if (mappedFile != null) {
        int pos = (int) (offset % mappedFileSize);   // 在 1GB 文件里的位置
        SelectMappedBufferResult result = mappedFile.selectMappedBuffer(pos);
        return result;
    }
    return null;
}
```

**`offset % mappedFileSize`**：CommitLog 按 1GB 切文件，偏移取模就能定位到文件内位置。

### 4.4 恢复：两份数据怎么对齐

broker 启动时 `DefaultMessageStore.recover`：

```java
// DefaultMessageStore.java（recover 节选）
// 1) 先恢复 ConsumeQueue，得到它已经索引到的最大物理偏移
this.recoverConsumeQueue();
long maxPhyOffsetOfConsumeQueue = this.consumeQueueStore.getMaxPhyOffsetInConsumeQueue();

// 2) 再按退出状态选择 CommitLog 的恢复方式
if (lastExitOK) {
    this.commitLog.recoverNormally(maxPhyOffsetOfConsumeQueue);
} else {
    this.commitLog.recoverAbnormally(maxPhyOffsetOfConsumeQueue);
}

// 3) 最后恢复 topicQueueTable（每个队列写到了哪）
this.recoverTopicQueueTable();
```

**为什么要先恢复 ConsumeQueue？** 因为它记录了"索引已经覆盖到哪个物理位置"。`CommitLog.recoverNormally(maxPhyOffsetOfConsumeQueue)` 从**倒数第 3 个文件**开始扫描、校验 CRC：

```java
// CommitLog.java（recoverNormally 节选）
int index = mappedFiles.size() - 3;
if (index < 0) {
    index = 0;
}
...
while (true) {
    DispatchRequest dispatchRequest = this.checkMessageAndReturnSize(byteBuffer, checkCRCOnRecover, checkDupInfo);
    int size = dispatchRequest.getMsgSize();
    // Normal data
    if (dispatchRequest.isSuccess() && size > 0) {
        lastValidMsgPhyOffset = processOffset + mappedFileOffset;
        mappedFileOffset += size;
        ...
    } else if (dispatchRequest.isSuccess() && size == 0) {
        // 到文件末尾，切到下一个文件
        ...
    } ...
}
```

**扫描时出现的无效字节会被截断**（把文件截到最后有效消息处）。

**异常退出**（有 abort 文件）时会走 `recoverAbnormally`——它需要结合 `maxPhyOffsetOfConsumeQueue` 把未分发的消息补建 ConsumeQueue。

### 4.5 索引重建：ConsumeQueue 丢了也不怕

因为 ConsumeQueue 只存"物理偏移 + 大小 + tag 哈希"，**它完全可以从 CommitLog 重放出来**：

- 分发线程 `reputFromOffset` 落后 → 启动时或运行中从该位置继续 `doReput`
- ConsumeQueue 文件损坏 → broker 可以删除/截断后从 CommitLog 重建
- 极端情况下（`recoverAbnormally`）以 `maxPhyOffsetOfConsumeQueue` 为界，未索引的消息要补建

**代价**：重建要顺序扫描 CommitLog，文件多的时候很慢（恢复时间与数据量成正比）。

### 4.6 IndexFile：按 key 查的第三条路

除了 ConsumeQueue，`CommitLogDispatcherBuildIndex` 还会把消息写进 **IndexFile**（`messageIndexEnable` 默认开启）——按消息 key 哈希建索引，支持按 key 查消息（比如排查某笔订单）。

它**不是消费路径**（消费者走 ConsumeQueue），是运维/查询用的；丢了同样可以重建。

### 4.7 副本

RocketMQ 的复制是 **broker 级的**：Master 写 CommitLog，Slave 通过 HA 复制 CommitLog（同步/异步）；Slave 自己再分发构建 ConsumeQueue。

**不是** Kafka 那种"每个分区独立 ISR"——这也是 RQ1 说的"复制粒度粗"的由来。

---

## 五、设计取舍

### 5.1 顺序写 vs 读放大

| 路径 | 成本 |
|---|---|
| 写（每次发送） | 追加 CommitLog 一次（顺序写） |
| 分发（后台） | 读 CommitLog、追加 20B 索引（顺序写） |
| 读（每次消费） | 读 ConsumeQueue 的 20B + 按偏移读 CommitLog（随机读） |

**写极快、读有放大**。Kafka 的读是"分区内顺序读 + 零拷贝"，RocketMQ 的读要"索引 + 随机读"，靠 **page cache** 把随机读变成命中内存的读。**如果消费严重落后（读的是很久以前的冷数据），page cache 命不中，读放大就会明显**。

### 5.2 为什么默认异步刷盘

CommitLog 默认 `ASYNC_FLUSH`：写入即返回（先到 page cache），由后台线程定时刷盘。**可靠性靠多副本（主从）兜底，而不是每条 fsync**。

对延迟敏感/可靠性要求高的场景可以改 `SYNC_FLUSH`，代价是写延迟上升——这个取舍和 Kafka 的 `acks` 是一个道理。

### 5.3 异步分发的收益与代价

- **收益**：写入路径短（只追加 CommitLog）；ConsumeQueue 的构建不影响发送响应
- **代价**：写入完成 ≠ 可消费（分发落后）；如果分发线程挂了/慢了，消费会卡在旧的索引上

**监控 `dispatchBehindBytes`** 就能看到分发是否落后。

### 5.4 恢复的复杂度

因为有两份数据，恢复要处理一致性问题：

- ConsumeQueue 是**可重建的**（从 CommitLog 重放）；但重建期间 broker 对外不可写
- 正常退出可以只扫最后 3 个 CommitLog 文件（快）
- 异常退出需要更仔细地处理未分发消息

**RocketMQ 5.x 还提供了基于 RocksDB 的 ConsumeQueue 存储**（`enableRocksDBStore`、`RocksDBConsumeQueue`）以及并发分发等优化——存储分离的架构不变，只是索引的载体可以换。

### 5.5 和 Kafka 的存储放在一起看

| 维度 | Kafka | RocketMQ |
|---|---|---|
| 写入单位 | 分区追加（每分区一份日志） | 全局 CommitLog 追加（所有队列共享） |
| 读取单位 | 分区内顺序读 + 零拷贝（sendfile） | 先读 20B 索引，再随机读 CommitLog |
| 索引 | 每分区稀疏索引（offset → 位置，4KB 间隔） | 每队列 ConsumeQueue（每条消息 20B，无间隔） |
| 分发 | 无（写日志即可） | 有（ReputMessageService 异步建索引） |
| 恢复 | 分区级截断 + leader epoch | 先恢复 ConsumeQueue，再扫 CommitLog（倒数第三个文件起） |
| 副本粒度 | 分区级 ISR | broker 级主从 |

**一句话**：Kafka 把"索引开销"换成"分区文件开销"；RocketMQ 把"分区文件开销"换成"读放大 + 分发"。**没有免费的午餐。**

---

## 六、生产视角

### 6.1 看存储状态

```bash
# broker 运行时状态（包含存储相关统计）
mqadmin brokerStatus -n 127.0.0.1:9876 -b 127.0.0.1:10911
```

### 6.2 关键指标

RocketMQ 的 `StoreStatsService` / `RunningStats` 里常见指标：

| 指标 | 含义 |
|---|---|
| `putMessageTimesTotal` / `putMessageSizeTotal` | 写入次数 / 字节数 |
| `putMessageEntireTimeMax` | 写入最长时间（延迟尖刺） |
| `getMessageTimesTotal` | 读取次数 |
| `dispatchBehindBytes` | 分发落后字节数（`getConfirmOffset() - reputFromOffset`） |
| `flushBehindBytes` | 刷盘落后字节数 |
| `commitLogDiskRatio` | CommitLog 磁盘使用比例 |

**`dispatchBehindBytes` 和 `flushBehindBytes` 是这套架构独有的两个"落后量"**——一个是索引落后数据，一个是磁盘落后内存。

### 6.3 常见问题

| 现象 | 可能原因 | 排查 |
|---|---|---|
| 发送延迟高 | `SYNC_FLUSH`、磁盘慢、`putMessageLock` 竞争 | `putMessageEntireTimeMax`、磁盘 IO |
| 写入成功但消费看不到 | 分发落后 / ConsumeQueue 写失败 | `dispatchBehindBytes`、broker 日志 |
| 消费读延迟高 | page cache 没命中（冷数据）、磁盘慢 | 读的偏移是否落后很远、磁盘 IO |
| broker 启动慢 | 异常退出后恢复、扫描 CommitLog | 恢复日志里的耗时拆分 |
| ConsumeQueue 损坏 | 磁盘满/异常断电 | 日志 `consume queue can not write`、重建 |

### 6.4 参数

```properties
# CommitLog 单文件大小（1GB）
mappedFileSizeCommitLog=1073741824

# ConsumeQueue 单文件大小（300000 条 * 20B）
mappedFileSizeConsumeQueue=6000000

# 刷盘方式：ASYNC_FLUSH（默认） / SYNC_FLUSH
flushDiskType=ASYNC_FLUSH
```

**磁盘容量估算**：CommitLog 数据 ≈ 每日写入量 × 保留天数 × 副本因子；ConsumeQueue 很小（20B/条，默认保留 3 天约 3 × 24 × 3600 × 10000 × 20B ≈ 50GB/10 万 TPS·天），但也要考虑。**保留时间**由 `fileReservedTime`（默认 72 小时）控制。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："CommitLog 和 ConsumeQueue 是什么关系"

**及格**：
> CommitLog 存消息原文，所有队列共享；ConsumeQueue 是每个队列的索引，每条 20 字节指向 CommitLog。

**良好**：
> - **CommitLog**：全局唯一、顺序追加、1GB 一个文件、mmap
> - **ConsumeQueue**：每个 Topic 的每个队列一个目录，条目 20B = 物理偏移(8) + 消息大小(4) + tag 哈希(8)
> - **写入**：只写 CommitLog；后台 `ReputMessageService` 异步分发写 ConsumeQueue
> - **读取**：按 queue offset 读 ConsumeQueue → 拿物理偏移 → 读 CommitLog
> - **恢复**：先恢复 ConsumeQueue 得到最大物理偏移，再恢复 CommitLog（正常情况从倒数第三个文件开始扫）

**优秀**：
> 补充：
> - CommitLog 消息体字段里有 `QUEUEOFFSET`（逻辑位置）和 `PHYSICALOFFSET`（物理位置）
> - 事务的 PREPARED/ROLLBACK 消息在 `CommitLogDispatcherBuildConsumeQueue` 里被跳过，不写 ConsumeQueue
> - 默认 `ASYNC_FLUSH`，靠副本兜底；`flushCommitLogTimed=true`
> - `dispatchBehindBytes()` 反映分发落后；`flushBehindBytes()` 反映刷盘落后
> - 读放大靠 page cache 缓解；消费追不上时读的是冷数据，性能会变差

### 7.2 追问："为什么 ConsumeQueue 不存完整消息，只存 20 字节"

> 为了**省空间、让队列可以很多**。完整消息只有一份（CommitLog）；如果每个队列都存一份消息，等于把所有 Topic 的数据乘以队列数。索引只存"去哪找"的信息即可。

### 7.3 追问："RocketMQ 为什么写快"

> 所有队列共享一个 CommitLog，写入就是**顺序追加**；ConsumeQueue 是后台异步构建的；默认异步刷盘。写路径上只有一次顺序写 + 内存索引分配，不涉及随机写。

### 7.4 追问："ConsumeQueue 丢了怎么办？"

> ConsumeQueue 只是索引，数据在 CommitLog 里还在。可以：
> 1. 从 `reputFromOffset` 继续分发
> 2. 删除损坏的 ConsumeQueue 文件，broker 启动时从 CommitLog 重建
> 3. 极端情况走 `recoverAbnormally`，以 `maxPhyOffsetOfConsumeQueue` 为界补齐
>
> 所以真正要保护的是 **CommitLog 和多副本**；ConsumeQueue 可以丢。

### 7.5 追问："为什么 RocketMQ 的读不如 Kafka 快？"

> Kafka 每个分区是一份连续日志：消费就是顺序读，还能零拷贝直达 socket（K2）。
> RocketMQ 消息在共享 CommitLog 里，读一条要先查 ConsumeQueue，再按物理偏移读 CommitLog，是**随机读**。
> 但 CommitLog 是按写入顺序排的，消费者读的是最近写入的数据时，基本都在 **page cache** 里——所以"追着最新数据读"性能很好，"读很久以前的冷数据"才会慢。

---

## 八、写在最后

存储分离是 RocketMQ 的核心架构决策，它把一个"队列系统"拆成了两半：

- **CommitLog（物理日志）**：只有一份，顺序写，page cache 友好
- **ConsumeQueue（逻辑索引）**：每个队列一条，20 字节，轻到可以随便建

这条架构主线贯穿整个 RocketMQ：写入快、队列轻，代价是读放大、异步分发、恢复成本。后面的发送（RQ3）、消费（RQ4、RQ5）、事务（RQ6）、延迟（RQ7）都建立在这套存储模型上。

下一篇：**RQ3 · 生产者的三种发送方式与路由发现**——sync/async/oneway、NameServer 路由、队列选择。

---

*本文源码引用自 Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`）的 `CommitLog.java`、`ConsumeQueue.java`、`DefaultMessageStore.java`、`MessageDecoder.java`、`MappedFileQueue.java`、`MessageStoreConfig.java`、`UtilAll.java`、`StoreStatsService.java`。函数名以该版本为准。*
