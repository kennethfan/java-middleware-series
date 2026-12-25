# RocketMQ 源码深挖 ②/9 · CommitLog 与 ConsumeQueue：存储分离的代价与收益

**RocketMQ 的队列不存数据——所有消息都追加进同一份 CommitLog，每个队列只是一条 20 字节的索引。写入是"一份顺序写"，读取是"先查索引、再随机读"。这种存储分离让队列可以又多又轻，但也让读放大、分发延迟、恢复成本成了永恒的话题。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第二篇（核心篇）。RQ1 讲了"队列不持有日志"，本篇进入**存储层**：CommitLog 怎么顺序写、ConsumeQueue 怎么建、读路径与恢复。
>
> **源码版本**：Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0），涉及 store/.../CommitLog.java、ConsumeQueue.java、DefaultMessageStore.java、MessageDecoder.java、MappedFileQueue.java、common/.../UtilAll.java、store/.../config/MessageStoreConfig.java。

---

## 一、先说人话：一份日志，两种视角

RocketMQ 的存储只有一份"数据"，但它被读成了两个视角：

- **CommitLog（物理视角）**：消息实际存在哪。所有 Topic、所有队列的消息都追加进同一份 CommitLog，写入是纯顺序追加，文件按 1GB 滚动。它只关心"字节写到文件末尾"，不关心这条消息逻辑上属于谁。
- **ConsumeQueue（逻辑视角）**：每个 Topic 的每个队列一条索引。每个队列在磁盘上有一个目录，里面按顺序排着一条条 20 字节的索引条目，每条指向 CommitLog 里的一条消息。它只关心"这个队列的第 N 条消息在 CommitLog 的哪个位置"。

这两份数据的关系可以概括为"**写一份、读两份**"：生产者发送时，broker 只把消息体追加到 CommitLog；后台线程再按顺序扫描 CommitLog，把每条消息"翻译"成对应队列的 20 字节索引。消费者要读消息时，先按 queueOffset 去 ConsumeQueue 取出 20 字节索引，得到 CommitLog 物理偏移和长度，再去 CommitLog 随机读出消息体。

这个设计最关键的地方在于**队列的轻量化**。队列不持有消息体，只持有索引，所以给 Topic 多加一个队列，增加的不是一整份消息存储，而是每个队列目录下每 20 字节一条的索引空间。由此带来两个直接后果：队列数可以设得很大而不至于让磁盘文件和数据副本成倍膨胀；写入路径与队列数量基本解耦，所有队列共享同一条顺序写流水线。代价也同样直接：读一条消息要两次 I/O（索引 + 数据），以及两份数据必须保持一致。

---

## 二、背景：为什么把存储拆开

### 2.1 收益

- **一份顺序写**：所有 Topic、所有队列共享同一个 CommitLog，写入吞吐只跟顺序写速度有关，不随队列数增加。新增队列、新增 Topic 都不会引入新的写入热点文件。
- **队列很轻**：队列不存数据，只存 20 字节/条的索引——队列数、Topic 数可以放心设大，而不用像"每个队列一份独立日志"那样担心文件句柄、副本数和元数据膨胀。
- **page cache 友好**：顺序写 + mmap 让操作系统页缓存自然工作。刚写入的消息和最近被消费的数据大概率还在内存里，索引定位之后的随机读也能命中缓存。

### 2.2 代价

- **读放大**：读一条消息要两步：先读 ConsumeQueue 的 20 字节条目，再按物理偏移去 CommitLog 随机读。索引文件本身也要走一次读取，而且数据不是顺序读的。
- **分发延迟**：消息写入 CommitLog 后，ConsumeQueue 是**后台异步**构建的。生产者收到写入成功时，索引可能还没建好；dispatchBehindBytes 就是"还没分发到的字节数"。
- **恢复复杂**：两份数据要一致。ConsumeQueue 理论上可以从 CommitLog 重建，但重建要顺序扫描 CommitLog，数据量大时恢复很慢；恢复期间 broker 不能对外提供正常写入。
- **副本粒度粗**：复制的是 broker 级的 CommitLog，不是队列级日志；副本与主节点同步的是整份日志，无法只复制某个队列。

### 2.3 文件结构

存储目录下有三类主要文件：

| 目录 | 内容 | 切分方式 | 文件名含义 |
|---|---|---|---|
| commitlog/ | 消息本体，所有队列共享 | 默认 1GB 一个文件 | 起始物理偏移，左补零到 20 位 |
| consumequeue/&lt;topic&gt;/&lt;queueId&gt;/ | 该队列的 20 字节索引 | 默认约 6MB 一个文件（30 万条） | 起始 queueOffset，左补零到 20 位 |
| index/ | 按消息 key 查询的索引（可选路径） | 固定大小文件 | 时间轮转哈希索引 |

文件名都是**偏移量左补零到 20 位**（`UtilAll.offset2FileName` 用 NumberFormat 设置最小整数位 20、关闭分组）。这样做的目的是让文件名的字典序与数值序一致，扫描目录、按 offset 查找文件时可以直接比较文件名，而不必逐个解析整数；同时也避免文件名长度参差不齐导致排序错误。

---

## 三、核心数据结构

![CommitLog 与 ConsumeQueue：存储分离](02-CommitLog与ConsumeQueue-figs/fig1-store.png)

### 3.1 CommitLog 里的一条消息

一条消息在 CommitLog 里是一段连续字节，MessageDecoder 计算 storeSize 时列出了它的字段布局：

| 顺序 | 字段 | 字节数 | 作用 |
|---|---|---|---|
| 1 | TOTALSIZE | 4 | 整条消息总长度，扫描下一条时用来步进 |
| 2 | MAGICCODE | 4 | 魔数，用于校验与版本判断 |
| 3 | BODYCRC | 4 | 消息体 CRC 校验 |
| 4 | QUEUEID | 4 | 所属队列编号 |
| 5 | FLAG | 4 | 消息标记 |
| 6 | QUEUEOFFSET | 8 | 消息在所属队列里的逻辑位置（queue offset） |
| 7 | PHYSICALOFFSET | 8 | 消息在 CommitLog 里的物理位置（physical offset） |
| 8 | SYSFLAG | 4 | 系统标志，含事务类型等 |
| 9 | BORNTIMESTAMP | 8 | 消息产生时间 |
| 10 | BORNHOST | 变长 | 产生消息的客户端地址 |
| 11 | STORETIMESTAMP | 8 | broker 落盘时间 |
| 12 | STOREHOSTADDRESS | 变长 | broker 地址 |
| 13 | RECONSUMETIMES | 4 | 重试消费次数 |
| 14 | Prepared Transaction Offset | 8 | 事务消息的 prepared 偏移 |
| 15 | BODY | 4 + bodyLength | 消息体长度与内容 |
| 16 | TOPIC | 1 + topicLen | Topic 名称长度与内容 |
| 17 | propertiesLength | 2 + propertiesLength | 属性长度与内容（tag、key、延迟级别等都在这里） |

**两个 offset 字段值得单独注意**：

- **QUEUEOFFSET**：消息在它所属队列里的逻辑位置。它是消费者理解"这个队列我读到第几条"的坐标，也是 ConsumeQueue 文件按顺序排列时使用的序号。
- **PHYSICALOFFSET**：消息在 CommitLog 里的物理位置。它才是 ConsumeQueue 索引条目里存的那个值；ConsumeQueue 条目不需要再索引 QUEUEOFFSET，因为队列本身就是按 queueOffset 顺序追加的，第 N 条索引天然对应 queueOffset N。
- **QUEUEID**：消息属于哪个队列，分发线程根据它决定把索引写到哪个队列目录下。

**一条消息同时知道自己"逻辑上在哪"和"物理上在哪"**——存储分离让这两个坐标必须同时成为字段。如果只有逻辑坐标，读数据时找不到位置；如果只有物理坐标，按队列消费时无法判断某条消息该归哪个队列。

### 3.2 ConsumeQueue 的一条索引

```java
// store/src/main/java/org/apache/rocketmq/store/ConsumeQueue.java
/**
 * ConsumeQueue's store unit. Size: CommitLog Physical Offset(8) + Body Size(4) + Tag HashCode(8) = 20 Bytes
 */
public static final int CQ_STORE_UNIT_SIZE = 20;
```

每个队列目录下的文件由一条条定长 20 字节的条目组成：

| 字段 | 字节数 | 含义 |
|---|---|---|
| CommitLog 物理偏移 | 8 | 消息在 CommitLog 中的起始位置 |
| 消息大小 | 4 | 从物理偏移开始读多少字节 |
| Tag 哈希 | 8 | tag 字符串的哈希值，用于按 tag 过滤时先做快速判断 |

分发线程写入一条索引时就是顺序执行三个 put：先写 putLong(offset)，再写 putInt(size)，最后写 putLong(tagsCode)。三者长度相加正好 20 字节，没有对齐填充，也没有变长字段。

**为什么是 20 字节？** 8 + 4 + 8 是读取一条消息所需的最小信息：物理偏移让消费者能定位到 CommitLog，大小让它知道读到哪里，tag 哈希让它在不读消息体的情况下先判断 tag 是否可能匹配。**为什么不存完整消息？** 因为在共享 CommitLog 的设计下，消息体只有一份；如果每个队列再存一份消息体，总存储量会随队列数放大，队列也就不"轻"了。索引只存"去哪找"的信息，这样队列可以又多又轻。

### 3.3 关键默认值

```java
// store/src/main/java/org/apache/rocketmq/store/config/MessageStoreConfig.java
private int mappedFileSizeCommitLog = 1024 * 1024 * 1024;          // 1GB
private int mappedFileSizeConsumeQueue = 300000 * ConsumeQueue.CQ_STORE_UNIT_SIZE;  // 6MB
private boolean flushCommitLogTimed = true;
private FlushDiskType flushDiskType = FlushDiskType.ASYNC_FLUSH;
private int maxTransferBytesOnMessageInMemory = 1024 * 256;
```

- **CommitLog 1GB 一个文件**：文件写满后 appendMessage 返回 END_OF_FILE，由调用方换下一个文件重写该消息。文件大小与扫描、恢复时的粒度直接相关。
- **ConsumeQueue 约 6MB 一个文件**：300000 × 20B，也就是每个队列文件装 30 万条索引。队列文件多了会切下一个文件，文件名用起始 queueOffset。
- **默认异步刷盘**（ASYNC_FLUSH）：写入先到 page cache 就返回，后台按时间/数据量刷盘；`flushCommitLogTimed=true` 表示按定时方式刷盘，而不是每条消息都 fsync。
- **maxTransferBytesOnMessageInMemory**：内存里直接传输的字节上限，影响长轮询/读取路径上如何把数据从 CommitLog 拷出来，超出时走其他读取方式。

这些默认值共同决定了系统的性格：**写入快、延迟低，但单机掉电时最近写入可能只存在于 page cache**；可靠性靠主从副本兜底，而不是每条消息同步落盘。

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
                    return CompletableFuture.completedFuture(
                        new PutMessageResult(PutMessageStatus.MESSAGE_ILLEGAL, result));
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

写入路径上有三个必须讲清楚的机制：

1. **topicQueueLock：按 topic-queue 分配逻辑偏移**。在真正追加之前，先按 (topic, queueId) 维度加锁，调用 assignOffset(msg) 给消息分配 QUEUEOFFSET。为什么要有这一层？同一队列内的 queueOffset 必须连续且不重复，否则消费者按 offset 读 ConsumeQueue 会错位。锁的粒度是单个 topic-queue，不同队列之间可以并行分配偏移。
2. **putMessageLock：CommitLog 全局串行追加**。CommitLog 只有一份，所有 Topic、所有队列的写入最终都要争用这一个追加锁。这是 RocketMQ 写入并发的关键上限：即使有再多队列，同一时刻也只有一条消息在真正执行 append。锁内完成"取最后一个映射文件 → 追加消息 → 处理状态"。
3. **END_OF_FILE：跨文件时整条重写**。如果当前 1GB 文件剩余空间放不下这条消息，appendMessage 会返回 END_OF_FILE；代码不会把消息拆成两半写，而是取下一个新的映射文件，把整条消息重新追加一遍。这样保证任意一条消息在 CommitLog 中连续完整，扫描和校验时只需按 TOTALSIZE 步进，不会遇到跨文件碎片。如果消息本身超过允许的最大尺寸，返回 MESSAGE_SIZE_EXCEEDED / PROPERTIES_SIZE_EXCEEDED，映射为 MESSAGE_ILLEGAL，不会重试。

**注意：CommitLog 只负责"把字节追加进去"**——它记录了 BODY、TOPIC、属性、QUEUEOFFSET、PHYSICALOFFSET，但此时对应队列的 ConsumeQueue 还没有更新，IndexFile 也没有写入。接下来靠后台分发补齐索引。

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

分发线程从 reputFromOffset 开始持续追赶 confirmOffset（可以理解为已经确认写入、可以被分发读到的 CommitLog 范围），循环读取连续的一块 CommitLog 数据，逐条解析成 DispatchRequest，再调用 doDispatch 依次交给各个 CommitLogDispatcher。behind() 返回的差值就是 dispatchBehindBytes 的来源——它衡量"数据已经写入但索引还没建好"的落后量。

真正决定哪些消息写 ConsumeQueue 的是分发器 CommitLogDispatcherBuildConsumeQueue：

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

**这里能看出两个关键事实**：

- **ConsumeQueue 的构建是异步的**：写入返回成功 ≠ 立刻可消费。如果分发线程变慢或落后，消费者会看到旧的索引与旧的 queueOffset，直到后台追上来。dispatchBehindBytes() 就是监控这个延迟的直接指标。
- **事务的 PREPARED / ROLLBACK 消息不进 ConsumeQueue**：它们已经在 CommitLog 里占位（事务回查、回滚需要），但不应该出现在正常消费路径上；只有 TRANSACTION_NOT_TYPE（普通消息）或 TRANSACTION_COMMIT_TYPE（已提交事务消息）才会被写成索引。这与"消息存在"和"消息可消费"在 RocketMQ 里是两个概念一脉相承。

分发循环在每个 DispatchRequest 上还会做其他索引构建（例如按 key 的 IndexFile）；任何一步失败都会影响落后量，所以生产排查时要把 "写入慢" 和 "分发慢" 分开看。

### 4.3 读取：查索引 → 读 CommitLog

消费者按队列拉取时，手上有一个 queueOffset，读取路径是确定的四步：

1. 用 (topic, queueId) 定位该队列的 ConsumeQueue 目录，找到覆盖 queueOffset 的索引文件；
2. 从文件内偏移 queueOffset % 条目数每文件 的位置读出 20 字节条目，解出 commitLogOffset（8B）与 size（4B）；
3. 若带 tag 过滤，先用第 3 个 long 的 tagsCode 做初步匹配，再决定是否读取消息体；
4. 调 `CommitLog.getData(commitLogOffset, size)` 定位 CommitLog 文件内位置，读出消息字节并返回。

CommitLog.getData 的定位方式很直接：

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

**offset % mappedFileSize**：CommitLog 按 1GB 切文件，文件名又是起始偏移，所以先用 findMappedFileByOffset 找到目标文件，再用偏移取模得到文件内位置。selectMappedBuffer 从 mmap 的映射内存里返回一段可读缓冲区，不需要再拷贝一份到堆内；消息的解析由上层按 TOTALSIZE 与 MAGICCODE 完成。

**读放大的真实含义**：如果消费者紧追最新写入，ConsumeQueue 与 CommitLog 的数据大概率都在 page cache，随机读其实就是内存读；如果消费者严重落后，读的是很久以前的冷数据，页缓存早被换出，就是真实磁盘随机读。**所以 RocketMQ 的消费延迟和"读得有多旧"强相关**——积压很深的消费组追赶时，往往比追最新数据更慢。

![写入、分发与读取主链路](02-CommitLog与ConsumeQueue-figs/fig2-io-flow.png)

### 4.4 恢复：两份数据怎么对齐

broker 启动时 DefaultMessageStore.recover 按固定顺序恢复：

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

**为什么要先恢复 ConsumeQueue？** 因为它记录了"索引已经覆盖到哪个物理位置"。这个 maxPhyOffsetOfConsumeQueue 是两份数据的分界线：CommitLog 恢复时以它为参照判断哪些消息已经有索引、哪些需要补建。

正常退出走 recoverNormally：从**倒数第 3 个 CommitLog 文件**开始扫描、校验 CRC（checkMessageAndReturnSize），逐条读取消息并按 TOTALSIZE 前进。为什么从倒数第 3 个文件开始而不是全扫？因为正常退出时前面的文件早已写完且不会再被修改，只有尾部几个文件可能存在"写到一半"的情况；扫描尾部既能把未刷盘的消息扫出来，又能避免重启时全量扫描超大文件。扫描过程中一旦遇到无效字节或校验失败，会把文件截断到最后一条有效消息的位置。每个有效消息都会更新 lastValidMsgPhyOffset，用于决定恢复后的写指针。

异常退出走 recoverAbnormally：结合 maxPhyOffsetOfConsumeQueue 处理"CommitLog 里有、但 ConsumeQueue 没来得及建"的消息。异常退出时可能有消息已经写入 CommitLog 而分发还没完成，恢复要保证这些消息最终被补建索引，否则它们会"存着但消费不到"。异常恢复的扫描与判断更保守，耗时也更长。

最后 recoverTopicQueueTable 恢复每个队列的写位置，让后续写入接着已有的 queueOffset 继续。lastExitOK 来自上次退出是否正常、是否存在 abort 标记；这是整套恢复策略的总开关。

### 4.5 索引重建：ConsumeQueue 丢了也不怕

因为 ConsumeQueue 只存"物理偏移 + 大小 + tag 哈希"，**它完全可以从 CommitLog 重放出来**：

- 分发线程 reputFromOffset 落后 → 启动时或运行中从该位置继续 doReput，把缺的索引补齐。
- ConsumeQueue 文件损坏 → broker 可以删除/截断损坏文件，从 CommitLog 重放重建。
- 极端情况下（recoverAbnormally）以 maxPhyOffsetOfConsumeQueue 为界，未索引的消息要补建。

**代价**：重建要顺序扫描 CommitLog，文件多、数据量大时很慢（恢复时间与数据量成正比）。所以"ConsumeQueue 可以丢"不等于"可以随便丢"——丢索引的代价是一次全量重放，期间 broker 对外不可写，服务恢复时间变长。真正要保护的是 **CommitLog 与副本**；ConsumeQueue 是可由 CommitLog 推导的派生数据。

### 4.6 IndexFile：按 key 查的第三条路

除了 ConsumeQueue，CommitLogDispatcherBuildIndex 还会把消息写进 **IndexFile**（messageIndexEnable 控制，默认开启）——按消息 key 哈希建索引，支持按 key 查询消息（比如排查某笔订单对应的消息）。

它**不是消费路径**（消费者走 ConsumeQueue），是运维/查询用的第三条路；索引文件同样可以从 CommitLog 重建，丢了不影响消费，只影响按 key 查询。分发时写 IndexFile 的耗时也会反映在 dispatchBehindBytes 上，这是"功能越多、分发越重"的一个例子。

### 4.7 副本

RocketMQ 的复制是 **broker 级的**：Master 写 CommitLog，Slave 通过 HA 复制 CommitLog（同步/异步）；Slave 自己再分发构建 ConsumeQueue。也就是说，**复制发生的是 CommitLog，索引在各自节点上再生**。

**不是** Kafka 那种"每个分区独立 ISR"——这也是 RQ1 说的"复制粒度粗"的由来。一个 broker 上的所有队列共享同一份日志与同一条复制流，因此一个慢副本影响的是整台 broker 的复制进度，而不是某个分区的 ISR。

![恢复与一致性决策](02-CommitLog与ConsumeQueue-figs/fig3-recovery.png)

---

## 五、设计取舍

### 5.1 顺序写 vs 读放大

| 路径 | 成本 |
|---|---|
| 写（每次发送） | 追加 CommitLog 一次（顺序写） |
| 分发（后台） | 读 CommitLog、追加 20B 索引（顺序写） |
| 读（每次消费） | 读 ConsumeQueue 的 20B + 按偏移读 CommitLog（随机读） |

**写极快、读有放大**。Kafka 的读是"分区内顺序读 + 零拷贝"，RocketMQ 的读要"索引 + 随机读"，靠 **page cache** 把随机读变成命中内存的读。**如果消费严重落后（读的是很久以前的冷数据），page cache 命不中，读放大就会明显**。这也意味着 RocketMQ 的读性能对"数据新旧"敏感，设计上也更适合"消费大致跟得上写入"的场景。

### 5.2 为什么默认异步刷盘

CommitLog 默认 `ASYNC_FLUSH`：写入即返回（先到 page cache），由后台线程定时刷盘。**可靠性靠多副本（主从）兜底，而不是每条 fsync**。原因在于每条同步刷盘会把写延迟从微秒级拉到磁盘延迟级，顺序写带来的吞吐优势会被 fsync 抵消。

对延迟敏感/可靠性要求高的场景可以改 SYNC_FLUSH，代价是写延迟上升——这个取舍和 Kafka 的 acks 是一个道理：想要单机更稳，就要接受更慢的确认；想要更高吞吐，就要接受单机掉电时尾部消息可能丢失、靠副本弥补。

### 5.3 异步分发的收益与代价

- **收益**：写入路径短（只追加 CommitLog）；ConsumeQueue 的构建不影响发送响应；索引重建可以从日志重放。
- **代价**：写入完成 ≠ 可消费（分发落后）；如果分发线程挂了/慢了，消费会卡在旧的索引上；分发要做解析、写索引、写 IndexFile，本身也可能成为瓶颈。

**监控 dispatchBehindBytes** 就能看到分发是否落后；它和 flushBehindBytes 是两个不同的"落后"：一个是"索引落后于数据"，一个是"磁盘落后于内存"。

### 5.4 恢复的复杂度

因为有两份数据，恢复要处理一致性问题：

- ConsumeQueue 是**可重建的**（从 CommitLog 重放）；但重建期间 broker 对外不可写，服务可用性受损。
- 正常退出可以只扫最后 3 个 CommitLog 文件（快）。
- 异常退出需要更仔细地处理未分发消息，以 maxPhyOffsetOfConsumeQueue 为界补齐。

**RocketMQ 5.x 还提供了基于 RocksDB 的 ConsumeQueue 存储**（enableRocksDBStore、RocksDBConsumeQueue）以及并发分发等优化——存储分离的架构不变，只是索引的载体可以换成 RocksDB。理解上仍按"CommitLog 存数据、ConsumeQueue 存索引"这套模型即可。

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

用 mqadmin brokerStatus 查看 broker 运行时状态（把地址替换为实际值）：mqadmin brokerStatus -n 127.0.0.1:9876 -b 127.0.0.1:10911。它会返回存储层的统计信息，包括写入次数、耗时、读取次数以及分发/刷盘相关指标。

### 6.2 关键指标

RocketMQ 的 StoreStatsService / RunningStats 里常见指标：

| 指标 | 含义 |
|---|---|
| putMessageTimesTotal / putMessageSizeTotal | 写入次数 / 字节数 |
| putMessageEntireTimeMax | 写入最长时间（延迟尖刺） |
| getMessageTimesTotal | 读取次数 |
| dispatchBehindBytes | 分发落后字节数（getConfirmOffset() - reputFromOffset） |
| flushBehindBytes | 刷盘落后字节数 |
| commitLogDiskRatio | CommitLog 磁盘使用比例 |

**dispatchBehindBytes 和 flushBehindBytes 是这套架构独有的两个"落后量"**——一个是索引落后数据，一个是磁盘落后内存。前者持续增长说明分发线程跟不上或磁盘写索引慢；后者增长说明刷盘跟不上写入。两者都要结合磁盘 I/O、日志和负载一起看。

### 6.3 常见问题

| 现象 | 可能原因 | 排查 |
|---|---|---|
| 发送延迟高 | `SYNC_FLUSH`、磁盘慢、putMessageLock 竞争 | putMessageEntireTimeMax、磁盘 IO、是否开启同步刷盘 |
| 写入成功但消费看不到 | 分发落后 / ConsumeQueue 写失败 | dispatchBehindBytes、broker 日志 |
| 消费读延迟高 | page cache 没命中（冷数据）、磁盘慢 | 读的偏移是否落后很远、磁盘 IO |
| broker 启动慢 | 异常退出后恢复、扫描 CommitLog | 恢复日志里的耗时拆分 |
| ConsumeQueue 损坏 | 磁盘满/异常断电 | 日志 consume queue can not write、重建 |

### 6.4 参数与容量

常用存储参数（配置文件中的实际默认值）：

| 参数 | 默认值 | 说明 |
|---|---|---|
| mappedFileSizeCommitLog | 1073741824（1GB） | CommitLog 单文件大小 |
| mappedFileSizeConsumeQueue | 6000000（约 6MB，300000 × 20B） | ConsumeQueue 单文件大小 |
| flushDiskType | ASYNC_FLUSH | 刷盘方式，可选 SYNC_FLUSH |
| flushCommitLogTimed | true | 异步刷盘是否按定时方式触发 |
| fileReservedTime | 72（小时） | 文件保留时间，影响磁盘占用 |

**磁盘容量估算**：CommitLog 数据 ≈ 每日写入量 × 保留天数 × 副本因子；ConsumeQueue 很小，按每条消息 20 字节估算（每条消息只属于一个队列，所以总量大致是 20B/条），默认保留 3 天、按 10 万 TPS 算约 3 × 24 × 3600 × 10000 × 20B ≈ 50GB，再加文件切分与索引文件的额外开销。保留时间由 fileReservedTime（默认 72 小时）控制，超过保留时间且不再被消费引用的文件会被清理。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："CommitLog 和 ConsumeQueue 是什么关系"

**及格**：
> CommitLog 存消息原文，所有队列共享；ConsumeQueue 是每个队列的索引，每条 20 字节指向 CommitLog。

**良好**：
> - **CommitLog**：全局唯一、顺序追加、1GB 一个文件、mmap
> - **ConsumeQueue**：每个 Topic 的每个队列一个目录，条目 20B = 物理偏移(8) + 消息大小(4) + tag 哈希(8)
> - **写入**：只写 CommitLog；后台 ReputMessageService 异步分发写 ConsumeQueue
> - **读取**：按 queue offset 读 ConsumeQueue → 拿物理偏移 → 读 CommitLog
> - **恢复**：先恢复 ConsumeQueue 得到最大物理偏移，再恢复 CommitLog（正常情况从倒数第三个文件开始扫）

**优秀**：
> 补充：
> - CommitLog 消息体字段里有 QUEUEOFFSET（逻辑位置）和 PHYSICALOFFSET（物理位置），还有 TOTALSize、MAGICCODE、BODYCRC、QUEUEID 等
> - 事务的 PREPARED/ROLLBACK 消息在 CommitLogDispatcherBuildConsumeQueue 里被跳过，不写 ConsumeQueue
> - 默认 ASYNC_FLUSH，靠副本兜底；`flushCommitLogTimed=true`
> - dispatchBehindBytes() 反映分发落后；flushBehindBytes() 反映刷盘落后
> - 读放大靠 page cache 缓解；消费追不上时读的是冷数据，性能会变差
> - 写入全局串行在 putMessageLock；topicQueueLock 先保证同一队列的 queueOffset 连续

### 7.2 追问："为什么 ConsumeQueue 不存完整消息，只存 20 字节"

> 为了**省空间、让队列可以很多**。完整消息只有一份（CommitLog）；如果每个队列都存一份消息，等于把所有 Topic 的数据乘以队列数，磁盘和写入量都会随队列数增长。索引只存"去哪找"的信息即可：物理偏移决定位置，大小决定长度，tag 哈希用于过滤；真正的内容统一从 CommitLog 读取。

### 7.3 追问："RocketMQ 为什么写快"

> 所有队列共享一个 CommitLog，写入就是**顺序追加**；ConsumeQueue 是后台异步构建的；默认异步刷盘。写路径上只有一次顺序写 + 内存索引分配，不涉及随机写。即使队列数、Topic 数增加，写入仍然是追加到同一份日志，队列数不会把写路径变复杂。

### 7.4 追问："ConsumeQueue 丢了怎么办？"

> ConsumeQueue 只是索引，数据在 CommitLog 里还在。可以：
> 1. 从 reputFromOffset 继续分发
> 2. 删除损坏的 ConsumeQueue 文件，broker 启动时从 CommitLog 重建
> 3. 极端情况走 recoverAbnormally，以 maxPhyOffsetOfConsumeQueue 为界补齐
>
> 所以真正要保护的是 **CommitLog 和多副本**；ConsumeQueue 可以丢，但重建期间 broker 不可写，且重建耗时与数据量成正比。

### 7.5 追问："为什么 RocketMQ 的读不如 Kafka 快？"

> Kafka 每个分区是一份连续日志：消费就是顺序读，还能零拷贝直达 socket。RocketMQ 消息在共享 CommitLog 里，读一条要先查 ConsumeQueue，再按物理偏移读 CommitLog，是**随机读**。但 CommitLog 是按写入顺序排的，消费者读的是最近写入的数据时，基本都在 **page cache** 里——所以"追着最新数据读"性能很好，"读很久以前的冷数据"才会慢。另外分发的存在意味着刚写入的消息可能还没索引，这也是读路径延迟的一部分。

---

## 八、写在最后

存储分离是 RocketMQ 的核心架构决策，它把一个"队列系统"拆成了两半：

- **CommitLog（物理日志）**：只有一份，顺序写，page cache 友好
- **ConsumeQueue（逻辑索引）**：每个队列一条，20 字节，轻到可以随便建

这条架构主线贯穿整个 RocketMQ：写入快、队列轻，代价是读放大、异步分发、恢复成本。后面的发送（RQ3）、消费（RQ4、RQ5）、事务（RQ6）、延迟（RQ7）都建立在这套存储模型上。

下一篇：**RQ3 · 生产者的三种发送方式与路由发现**——sync/async/oneway、NameServer 路由、队列选择。

---

*本文源码引用自 Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0）的 `CommitLog.java`、ConsumeQueue.java、DefaultMessageStore.java、MessageDecoder.java、MappedFileQueue.java、MessageStoreConfig.java、UtilAll.java、StoreStatsService.java。函数名以该版本为准。*
