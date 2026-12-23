# Kafka 源码深挖 ③/10 · Producer.send 的完整旅程

**`producer.send(record)` 只是把消息扔进一个队列就返回了——它到底做了什么？从拦截器、等 Metadata、序列化、选分区、进 RecordAccumulator 的 Deque，到 Sender 线程攒批、发 ProduceRequest、重试和回调，一次 `send` 背后是一条两线程的生产线。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第三篇（核心篇）。前两篇讲了日志的存和读，本篇进入**生产端**：一条消息从 `send()` 调用到 broker 落盘之前经历了什么。
>
> **源码版本**：Apache Kafka 3.7.0（tag `3.7.0`），涉及 `clients/.../producer/KafkaProducer.java`、`internals/RecordAccumulator.java`、`Sender.java`、`ProducerBatch.java`、`BufferPool.java`、`BuiltInPartitioner.java`、`ProducerConfig.java`。

---

## 一、先说人话：`send` 是异步的

```java
Future<RecordMetadata> future = producer.send(record);
```

这行调用**并不是把消息同步发到 broker**。它做的是：

1. 在**用户线程**里完成：拦截器 → 等元数据 → 序列化 → 选分区 → 追加到内存缓冲
2. 立刻返回一个 `Future`
3. **Sender 线程**在后台把缓冲里的批次真正发出去，完成后设置 Future 结果

所以数据什么时候真正到 broker，取决于两件事：**缓冲有没有攒到可以发送的条件**，以及**网络和 broker 的处理速度**。

**这条流水线有两个线程、一个缓冲**：

| 角色 | 做什么 | 关键类 |
|---|---|---|
| **用户线程**（调用 `send` 的线程） | 拦截、序列化、选分区、写入缓冲 | `KafkaProducer`、`RecordAccumulator` |
| **缓冲** | 按 `topic-partition` 存的 `Deque<ProducerBatch>` | `RecordAccumulator`、`BufferPool` |
| **Sender 线程** | 判断批次是否可发、组装请求、网络 I/O、处理响应和重试 | `Sender`、`NetworkClient` |

### 1.1 Future 什么时候完成

`send()` 返回的 `Future` 有两个状态来源：

- **成功**：broker 返回 ack（受 `acks` 配置影响），`ProducerBatch` 完成，Future 拿到 `RecordMetadata`（含 offset、时间戳）
- **失败**：重试耗尽、`delivery.timeout.ms` 超时，或者不可重试的错误

在它完成之前：消息可能还在 `RecordAccumulator` 的队列里、也可能在去 broker 的路上。**调用 `future.get()` 会阻塞当前线程直到完成**，调用 `flush()` 会等缓冲区里的所有记录都发完。

---

## 二、背景：两个容易忽略的问题

### 2.1 为什么要等 Metadata

一个分区在哪个 broker 上（leader 是谁）是集群的元数据，生产者并不天生知道。**如果拿不到 topic 的分区信息，就不知道该往哪个 broker 发。**

所以 `doSend` 的第一步就是 `waitOnMetadata`——必要时阻塞等待元数据，最多等 `max.block.ms`（默认 60 秒）。

### 2.2 为什么要攒批

K1 讲过 `RecordBatch` 固定 61 字节批头，压缩、CRC 都是批级的。如果每条消息单独发一个请求：

- 每条都要一次网络往返、一次批头、一次 CRC
- 压缩率极低

所以生产者把同分区、同批次的消息**累积到一个 `ProducerBatch`**，等批次满或等待时间到再发。攒批的参数就是 `batch.size` 和 `linger.ms`。

### 2.3 一条消息的时序：两个线程各做什么

```
用户线程（send 调用方）                        Sender 线程
  send(record)
   → interceptors.onSend()
   → doSend()
      ├ waitOnMetadata() ──────────────────────→ 拉取/刷新 metadata
      ├ serialize()
      ├ partition()
      └ accumulator.append()
          → 追加到 Deque / 满则 BufferPool.allocate()
          → sender.wakeup() ───────────────────→ 被唤醒
                                                   ready() → drain()
                                                   sendProduceRequest()
                                                   client.poll() ← 等 broker 响应
                                                   handleProduceResponse()
                                                   ├ 成功 → completeBatch() → 回调/Future
                                                   ├ 可重试 → reenqueueBatch() 重新入队
                                                   └ 失败 → failBatch()
```

**记住这个分工**：用户线程只负责"进队列"，所有网络等待、超时和重试都在 Sender 线程完成。

---

## 三、核心数据结构

![Producer.send 的完整旅程](03-Producer.send的完整旅程-figs/fig1-producer.png)

### 3.1 关键默认值

```java
// clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java
.define(BUFFER_MEMORY_CONFIG, Type.LONG, 32 * 1024 * 1024L, atLeast(0L), ...)
.define(ACKS_CONFIG, Type.STRING, "all", ...)
.define(BATCH_SIZE_CONFIG, Type.INT, 16384, atLeast(0), ...)
.define(LINGER_MS_CONFIG, Type.LONG, 0, atLeast(0), ...)
.define(DELIVERY_TIMEOUT_MS_CONFIG, Type.INT, 120 * 1000, atLeast(0), ...)
.define(MAX_BLOCK_MS_CONFIG, Type.LONG, 60 * 1000, atLeast(0), ...)
.define(REQUEST_TIMEOUT_MS_CONFIG, Type.INT, 30 * 1000, atLeast(0), ...)
.define(ENABLE_IDEMPOTENCE_CONFIG, Type.BOOLEAN, true, ...)
.define(MAX_IN_FLIGHT_REQUESTS_PER_CONNECTION, Type.INT, 5, atLeast(1), ...)
```

**Kafka 3.x 的默认值值得注意**：`acks` 默认 `all`、`enable.idempotence` 默认 `true`、`max.in.flight` 默认 5——**默认就开启幂等生产者**（K4 详解）。

### 3.2 RecordAccumulator：按分区组织的批次队列

```java
// clients/src/main/java/org/apache/kafka/clients/producer/internals/RecordAccumulator.java（字段简化）
public class RecordAccumulator {
    private final BufferPool free;                      /* 缓冲区池 */
    private final int batchSize;                        /* 每个批次的目标大小 */
    private final long lingerMs;                        /* 等待攒批的时间 */
    private final ConcurrentMap<String, TopicInfo> topicInfoMap = new ConcurrentHashMap<>();
    ...
}

// TopicInfo 内（简化）
public static final class TopicInfo {
    public final ConcurrentMap<Integer, Deque<ProducerBatch>> batches;  /* 分区 → 批次队列 */
    ...
}
```

**每个分区一个 `Deque<ProducerBatch>`**：队列头部的批次是正在被 Sender 发送的，尾部的是还在接收新消息的当前批次。

### 3.3 ProducerBatch 与 BufferPool

`ProducerBatch` 持有 `MemoryRecordsBuilder` 和一个 `Thunk` 列表（每个 Thunk 存回调 + `FutureRecordMetadata`）。`BufferPool` 管理 32MB 的缓冲池：

```java
// clients/src/main/java/org/apache/kafka/clients/producer/internals/BufferPool.java
public ByteBuffer allocate(int size, long maxTimeToBlockMs) throws InterruptedException {
    ...
    // 1) 正好是 poolableSize（默认等于 batch.size）→ 从空闲列表直接拿
    if (size == poolableSize && !this.free.isEmpty())
        return this.free.pollFirst();

    // 2) 内存够 → 分配
    if (this.nonPooledAvailableMemory + freeListSize >= size) {
        freeUp(size);
        this.nonPooledAvailableMemory -= size;
    } else {
        // 3) 内存不够 → 阻塞等待，最多 maxTimeToBlockMs
        ...
        this.waiters.addLast(moreMemory);
        ...
    }
}
```

**这个 `allocate` 会阻塞**——这就是 `max.block.ms` 覆盖的第二种等待（第一种是等元数据）。

---

## 四、关键流程

### 4.1 send：先过拦截器

```java
// clients/src/main/java/org/apache/kafka/clients/producer/KafkaProducer.java
public Future<RecordMetadata> send(ProducerRecord<K, V> record, Callback callback) {
    // intercept the record, which can be potentially modified; this method does not throw exceptions
    ProducerRecord<K, V> interceptedRecord = this.interceptors.onSend(record);
    return doSend(interceptedRecord, callback);
}
```

**拦截器在 `send()` 入口调用**（3.7 的实现），可以修改 record，并且按约定不抛异常。

### 4.2 doSend：核心的五步

```java
// KafkaProducer.java（节选）
private Future<RecordMetadata> doSend(ProducerRecord<K, V> record, Callback callback) {
    AppendCallbacks appendCallbacks = new AppendCallbacks(callback, this.interceptors, record);
    try {
        throwIfProducerClosed();
        // ① 等元数据
        ClusterAndWaitTime clusterAndWaitTime = waitOnMetadata(
            record.topic(), record.partition(), nowMs, maxBlockTimeMs);
        Cluster cluster = clusterAndWaitTime.cluster;

        // ② 序列化
        byte[] serializedKey = keySerializer.serialize(...);
        byte[] serializedValue = valueSerializer.serialize(...);

        // ③ 选分区
        int partition = partition(record, serializedKey, serializedValue, cluster);

        // ④ 估算大小、校验
        int serializedSize = AbstractRecords.estimateSizeInBytesUpperBound(...);
        ensureValidRecordSize(serializedSize);

        // ⑤ 追加到 RecordAccumulator
        RecordAccumulator.RecordAppendResult result = accumulator.append(
            record.topic(), partition, timestamp, serializedKey, serializedValue,
            headers, appendCallbacks, remainingWaitMs, abortOnNewBatch, nowMs, cluster);
        ...
        if (result.batchIsFull || result.newBatchCreated) {
            this.sender.wakeup();   // 叫醒 Sender 线程
        }
        return result.future;
    } catch (ApiException e) {
        // 回调、错误计数、拦截器 onSendError
        ...
        return new FutureFailure(e);
    }
}
```

### 4.3 waitOnMetadata：拿不到就等

```java
// KafkaProducer.java（节选）
private ClusterAndWaitTime waitOnMetadata(String topic, Integer partition, long nowMs, long maxWaitMs)
        throws InterruptedException {
    Cluster cluster = metadata.fetch();
    metadata.add(topic, nowMs);

    Integer partitionsCount = cluster.partitionCountForTopic(topic);
    // 有缓存就直接返回
    if (partitionsCount != null && (partition == null || partition < partitionsCount))
        return new ClusterAndWaitTime(cluster, 0);

    long remainingWaitMs = maxWaitMs;
    long elapsed = 0;
    do {
        metadata.add(topic, nowMs + elapsed);
        int version = metadata.requestUpdateForTopic(topic);
        sender.wakeup();
        try {
            metadata.awaitUpdate(version, remainingWaitMs);
        } catch (TimeoutException ex) {
            throw new TimeoutException(
                String.format("Topic %s not present in metadata after %d ms.", topic, maxWaitMs));
        }
        ...
    } while (partitionsCount == null || (partition != null && partition >= partitionsCount));
    return new ClusterAndWaitTime(cluster, elapsed);
}
```

**没有元数据时 `send()` 会阻塞在 `metadata.awaitUpdate`**，由 Sender 线程负责拉取元数据并唤醒。超时抛 `TimeoutException`——这就是 `max.block.ms` 的典型报错。

### 4.4 选分区：`partition()`

```java
// KafkaProducer.java
private int partition(ProducerRecord<K, V> record, byte[] serializedKey,
                      byte[] serializedValue, Cluster cluster) {
    if (record.partition() != null)
        return record.partition();

    if (partitioner != null) {
        int customPartition = partitioner.partition(
            record.topic(), record.key(), serializedKey, record.value(), serializedValue, cluster);
        ...
        return customPartition;
    }

    if (serializedKey != null && !partitionerIgnoreKeys) {
        // hash the keyBytes to choose a partition
        return BuiltInPartitioner.partitionForKey(serializedKey,
            cluster.partitionsForTopic(record.topic()).size());
    } else {
        return RecordMetadata.UNKNOWN_PARTITION;
    }
}
```

```java
// clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java
public static int partitionForKey(final byte[] serializedKey, final int numPartitions) {
    return Utils.toPositive(Utils.murmur2(serializedKey)) % numPartitions;
}
```

**有 key 用 `murmur2(key) mod 分区数`**（保证同 key 进同分区）；**没 key 返回 `UNKNOWN_PARTITION`**，交给 `RecordAccumulator` 决定——这时会用 `BuiltInPartitioner` 的 **sticky batch**（黏性分批）策略：一批消息先粘在一个分区上，等该分区的批次满了再换下一个分区。

### 4.5 append：攒进当前批

```java
// RecordAccumulator.java
if (partition == RecordMetadata.UNKNOWN_PARTITION) {
    partitionInfo = topicInfo.builtInPartitioner.peekCurrentPartitionInfo(cluster);
    effectivePartition = partitionInfo.partition();
} else {
    partitionInfo = null;
    effectivePartition = partition;
}
...
// 先尝试追加到队列最后一个已存在的批次
RecordAppendResult appendResult = tryAppend(timestamp, key, value, headers, callbacks, dq, nowMs);
```

`tryAppend` 判断当前批还有没有空间：

```java
// RecordAccumulator.java
private RecordAppendResult tryAppend(...) {
    ProducerBatch last = deque.peekLast();
    if (last != null) {
        FutureRecordMetadata future = last.tryAppend(timestamp, key, value, headers, callback, nowMs);
        if (future == null) {          // 放不下了
            last.closeForRecordAppends();
        } else {
            return new RecordAppendResult(future, deque.size() > 1 || last.isFull(), false, false, ...);
        }
    }
    return null;
}
```

`ProducerBatch.tryAppend` 里用 `recordsBuilder.hasRoomFor(...)` 判断空间：

```java
// ProducerBatch.java
public FutureRecordMetadata tryAppend(long timestamp, byte[] key, byte[] value,
                                      Header[] headers, Callback callback, long now) {
    if (!recordsBuilder.hasRoomFor(timestamp, key, value, headers)) {
        return null;
    } else {
        this.recordsBuilder.append(timestamp, key, value, headers);
        ...
        thunks.add(new Thunk(callback, future));
        this.recordCount++;
        return future;
    }
}
```

批满了、没有空间了 → 走 `BufferPool.allocate` 申请新 buffer → `appendNewBatch` 建新批：

```java
// RecordAccumulator.java
MemoryRecordsBuilder recordsBuilder = recordsBuilder(buffer, apiVersions.maxUsableProduceMagic());
ProducerBatch batch = new ProducerBatch(new TopicPartition(topic, partition), recordsBuilder, nowMs);
FutureRecordMetadata future = Objects.requireNonNull(
    batch.tryAppend(timestamp, key, value, headers, callbacks, nowMs));
dq.addLast(batch);
incomplete.add(batch);
```

### 4.6 Sender：什么时候发

Sender 线程的主循环：

```java
// clients/src/main/java/org/apache/kafka/clients/producer/internals/Sender.java
void runOnce() {
    ...
    long currentTimeMs = time.milliseconds();
    long pollTimeout = sendProducerData(currentTimeMs);
    client.poll(pollTimeout, currentTimeMs);
}
```

`sendProducerData` 里先问 Accumulator 哪些节点可以发：

```java
// Sender.java（节选）
private long sendProducerData(long now) {
    // 1) 哪些分区的批次可以发了
    RecordAccumulator.ReadyCheckResult result = this.accumulator.ready(metadata, now);
    ...
    // 2) 过滤掉网络层还不能发的节点
    ...
    // 3) 取出可发节点对应的批次
    Map<Integer, List<ProducerBatch>> batches =
        this.accumulator.drain(metadata, result.readyNodes, this.maxRequestSize, now);
    addToInflightBatches(batches);
    ...
    // 4) 超时的批次直接失败
    List<ProducerBatch> expiredBatches = this.accumulator.expiredBatches(now);
    ...
    // 5) 每个节点组一个 ProduceRequest 发出去
    sendProduceRequests(batches, now);
    ...
}
```

**什么时候一个批次算"可发"？** 答案在 `RecordAccumulator.batchReady`：

```java
// RecordAccumulator.java
private long batchReady(boolean exhausted, TopicPartition part, Node leader,
                        long waitedTimeMs, boolean backingOff, int backoffAttempts,
                        boolean full, long nextReadyCheckDelayMs, Set<Node> readyNodes) {
    if (!readyNodes.contains(leader) && !isMuted(part)) {
        long timeToWaitMs = backingOff ? retryBackoff.backoff(...) : lingerMs;
        boolean expired = waitedTimeMs >= timeToWaitMs;
        boolean sendable = full
                || expired
                || exhausted
                || closed
                || flushInProgress()
                || transactionCompleting;
        if (sendable && !backingOff) {
            readyNodes.add(leader);
        } else {
            long timeLeftMs = Math.max(timeToWaitMs - waitedTimeMs, 0);
            nextReadyCheckDelayMs = Math.min(timeLeftMs, nextReadyCheckDelayMs);
        }
    }
    return nextReadyCheckDelayMs;
}
```

**四个关键条件**：批次满（`full`）、等够了 linger 时间（`expired`）、内存被打满有线程在等（`exhausted`）、或者被显式 flush/close。

> **注意 `linger.ms=0` 的含义**：`waitedTimeMs >= 0` 永远成立，所以只要批次有 leader、网络就绪，它**马上就可发**。这解释了"为什么 linger.ms=0 时批量效果有限"：只有 Sender 还没被调度到的瞬间，新消息才能挤进同一个批。

### 4.7 组装请求并发送

```java
// Sender.java（节选）
private void sendProduceRequest(long now, int destination, short acks, int timeout,
                                List<ProducerBatch> batches) {
    ...
    ProduceRequest.Builder requestBuilder = ProduceRequest.forMagic(minUsedMagic,
            new ProduceRequestData()
                    .setAcks(acks)
                    .setTimeoutMs(timeout)
                    .setTransactionalId(transactionalId)
                    .setTopicData(tpd));
    RequestCompletionHandler callback = response ->
        handleProduceResponse(response, recordsByPartition, time.milliseconds());

    String nodeId = Integer.toString(destination);
    ClientRequest clientRequest = client.newClientRequest(nodeId, requestBuilder, now, acks != 0,
            requestTimeoutMs, callback);
    client.send(clientRequest, now);
}
```

同一个 broker 上的多个分区的批次会**合并进一个 `ProduceRequest`**，一次网络往返发出去。响应回来后由 `handleProduceResponse` 处理：成功则完成 Future、触发回调；失败则判断是否可重试，重试时批次重新入队。

### 4.8 响应处理：成功、重试、拆分、失败

broker 返回 `ProduceResponse` 后，`handleProduceResponse` 会调用 `completeBatch`：

```java
// Sender.java（completeBatch 节选）
if (error == Errors.MESSAGE_TOO_LARGE && batch.recordCount > 1 && !batch.isDone()) {
    // 批太大：拆成小批重新入队（不消耗重试次数）
    this.accumulator.splitAndReenqueue(batch);
    maybeRemoveAndDeallocateBatch(batch);
    this.sensors.recordBatchSplit();
} else if (error != Errors.NONE) {
    if (canRetry(batch, response, now)) {
        reenqueueBatch(batch, now);                    // 可重试：放回队列
    } else if (error == Errors.DUPLICATE_SEQUENCE_NUMBER) {
        completeBatch(batch, response);                // 幂等去重：当作成功
    } else {
        failBatch(batch, response, batch.attempts() < this.retries);  // 最终失败
    }
    ...
}
```

**四种结果**：

| 情况 | 处理 |
|---|---|
| 批太大（`MESSAGE_TOO_LARGE`） | 拆成小批重新入队，不消耗重试次数 |
| 可重试的错误（如 leader 变更、超时） | `reenqueueBatch`，按 `retry.backoff.ms` 退避后重试 |
| 重复序列号（幂等场景） | 不报错，直接当作成功完成 |
| 其他错误 / 重试耗尽 | `failBatch`，回调收到异常，Future 完成失败 |

另外，**`delivery.timeout.ms` 到期**的批次会被 `expiredBatches` 找出并 `failBatch`——这是防止批次无限等待重试的总时限（默认 120 秒）。

---

## 五、设计取舍

### 5.1 批量 vs 延迟

| 参数 | 默认 | 调大的效果 | 代价 |
|---|---|---|---|
| `batch.size` | 16KB | 更大的批 → 压缩率↑、吞吐↑ | 单条消息延迟↑、内存占用↑ |
| `linger.ms` | 0 | 等地更久，批量更充分 | 端到端延迟↑ |
| `buffer.memory` | 32MB | 允许更多未发送数据 | JVM/堆外内存压力↑ |

**追求吞吐**：`batch.size` 调大、`linger.ms` 设 5~20ms。
**追求低延迟**：保持 `linger.ms=0`，接受批量效果有限。

### 5.2 缓冲池：为什么不用普通堆分配

每条消息都新建 `ByteBuffer` 会造成大量短命对象，触发 GC。`BufferPool` 的设计是：

- 总共 32MB，**按 `batch.size`（16KB）为粒度复用**
- 发完的 buffer 归还到 free list，下次 16KB 请求直接 `pollFirst()`
- 预算耗尽时阻塞等待，直到有 buffer 归还——形成**背压**

**代价**：`max.block.ms` 内拿不到 buffer 就抛 `TimeoutException`，且 `send()` 从"非阻塞"变"可能阻塞"。

### 5.3 异步：send 返回 Future 的意义

- 调用方不被 broker 网络延迟卡住
- 可以一次发很多条、用 `Future.get()` 或回调处理结果
- 配合 `flush()`/`close()` 等待所有消息完成

**代价**：错误处理更复杂——错误可能以三种方式暴露：调用时抛异常、回调的 `onCompletion`、或者 Future 的 `get()` 抛 `ExecutionException`。

### 5.4 为什么默认开幂等（`acks=all` + `enable.idempotence=true`）

Kafka 3.x 把幂等默认打开，配合 `max.in.flight=5`：

- 无幂等时，`max.in.flight > 1` + 重试可能导致**乱序**（K4 详谈）
- 幂等生产者用 `ProducerId + sequence` 去重，broker 拒绝重复的批

**这意味着新版本默认就是"至少一次 + 不重复"的语义**，要更强的保证才需要事务（K4）。

### 5.5 为什么按分区建队列，而不是全局一个队列

如果所有消息进一个全局队列，会出现三个问题：

1. **批次混杂**：不同分区的消息进同一个 `ProducerBatch`，而一个批只能属于一个分区——批就没法攒了
2. **顺序破坏**：一个分区内需要按追加顺序发送，全局队列无法保证
3. **锁竞争**：所有分区共享一个队列锁，高并发下竞争严重

按 `topic-partition` 分队列后：**每个分区独立攒批、独立发送、独立保证顺序**。代价是分区数很多时队列/批对象变多，内存和锁数量增加——这也是为什么不要盲目开很多分区。

---
---

## 六、生产视角

### 6.1 常见超时在哪里发生

| 现象 | 位置 | 相关配置 |
|---|---|---|
| `Topic xxx not present in metadata after 60000 ms` | `waitOnMetadata` | `max.block.ms`、元数据刷新 |
| send 阻塞在 `BufferPool.allocate` | 缓冲池满了 | `buffer.memory`、`delivery.timeout.ms` |
| `Expiring N record(s) ...` | `expiredBatches` | `delivery.timeout.ms` |
| `TimeoutException: Expiring ...` 回调 | 重试耗尽/超时 | `delivery.timeout.ms`、`request.timeout.ms`、`retries` |

### 6.2 调优建议

```properties
# 吞吐优先
batch.size=65536
linger.ms=10
buffer.memory=67108864
compression.type=lz4

# 只看延迟：保持 linger.ms=0，别把 batch.size 设太大
```

**不要盲目调大 `buffer.memory`**——缓冲区是堆外/堆内存预算的一部分，还得看生产者的实例数和部署密度。

### 6.3 怎么观察"是不是在攒批"

- JMX：`kafka.producer:type=producer-metrics,name=batch-size-avg`、`record-send-rate`
- `kafka.producer:type=producer-metrics,name=bufferpool-wait-time-total`（在缓冲池等待的时间）
- `record-queue-time-max`：消息在缓冲里等了多久

如果 `batch-size-avg` 远小于 `batch.size`，说明批量效果不好——可能是 `linger.ms` 太小、消息太稀疏，或者分区太多太分散。

### 6.4 回调在哪个线程执行

**回调（`Callback.onCompletion`）是在 Sender 线程里执行的**：

```java
// ProducerBatch.java（completeFutureAndFireCallbacks）
produceFuture.set(baseOffset, logAppendTime, recordExceptions);
for (int i = 0; i < thunks.size(); i++) {
    try {
        Thunk thunk = thunks.get(i);
        if (thunk.callback != null) {
            if (recordExceptions == null) {
                thunk.callback.onCompletion(thunk.future.value(), null);
            } else {
                thunk.callback.onCompletion(null, recordExceptions.apply(i));
            }
        }
    } catch (Exception e) {
        log.error("Error executing user-provided callback on message for topic-partition '{}'", topicPartition, e);
    }
}
```

**两个结论**：

1. **回调不能做耗时操作**——它会卡住 Sender 线程，进而拖慢所有分区的发送
2. **回调里抛异常会被 catch 并打日志**，不会影响其它消息——但也不要把业务逻辑依赖在回调的异常里

### 6.5 KafkaProducer 是线程安全的吗

是。`KafkaProducer` 设计上允许多个线程共享同一个实例：

- 用户线程的 `send()` 并发调用：`RecordAccumulator` 按分区维护队列，对 deque 加锁（`synchronized (dq)`）
- 网络 I/O 和重试：只有**一个 Sender 线程**在跑

所以在实践中通常一个应用一个 producer 实例，避免每个线程新建一个（每个 producer 都有独立的 32MB 缓冲和网络连接）。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："说下 KafkaProducer 的发送流程"

**及格**：
> send 是异步的。拦截器处理 → 拿 metadata → 序列化 → 选分区 → 放进 RecordAccumulator 缓冲 → Sender 线程批量发送。

**良好**：
> 分用户线程和 Sender 线程：
> 1. `send()` 先过 `interceptors.onSend()`
> 2. `doSend` 里 `waitOnMetadata()`（无元数据时阻塞最多 `max.block.ms`）
> 3. 序列化 key/value，`partition()` 选分区（显式指定 → 自定义 partitioner → key 的 murmur2 → 否则 UNKNOWN 交给 sticky partitioner）
> 4. `accumulator.append()` 尝试往当前 `ProducerBatch` 追加；满了就 `BufferPool.allocate()` 新 buffer、建新批
> 5. Sender 线程 `sendProducerData()`：`ready()` 找到可发节点 → `drain()` 取批次 → `sendProduceRequest()` 发给 broker

**优秀**：
> 补充源码细节：
> - 攒批可发的条件在 `batchReady`：`full || waitedTimeMs >= lingerMs || exhausted || closed || flushInProgress()`
> - `linger.ms=0` 时 `expired` 恒为真，所以立即发送——批量效果有限
> - `BufferPool` 以 `batch.size` 为粒度复用 buffer，总预算 `buffer.memory` 默认 32MB，不够时阻塞（背压）
> - append 后只在 `batchIsFull || newBatchCreated` 时 `sender.wakeup()`
> - 3.7 默认 `acks=all`、`enable.idempotence=true`、`max.in.flight=5`

### 7.2 追问："send 会阻塞吗"

> **会，但只在两处**：
> 1. 等 metadata：`max.block.ms`（默认 60s）
> 2. 等 buffer：`BufferPool.allocate` 在缓冲池耗尽时阻塞（同样受 `max.block.ms` 限制）
>
> 正常写入缓冲是非阻塞的。真正的网络发送在 Sender 线程异步完成，结果通过 Future/回调返回。

---

## 八、写在最后

回头看 `Producer.send` 的设计，它其实在三个维度上做了取舍：

1. **异步**：用户线程只负责"进队列"，发送交给 Sender——代价是错误处理和顺序性更复杂
2. **批量**：把 61 字节批头的固定成本摊薄——代价是延迟和内存
3. **缓冲池**：避免短命对象造成 GC——代价是内存预算和阻塞背压

理解了这条两线程流水线，后面几篇就顺了：

- 幂等与事务：`acks=all` 之后还差什么 → K4
- 消费者组：Sender 发出的批怎么被消费 → K5
- 副本同步：`acks=all` 到底等谁 → K7

下一篇：**K4 · 幂等与事务生产者：PID 与 sequence 的魔法**。

---

*本文源码引用自 Apache Kafka 3.7.0（tag `3.7.0`）的 `KafkaProducer.java`、`RecordAccumulator.java`、`Sender.java`、`ProducerBatch.java`、`BufferPool.java`、`BuiltInPartitioner.java`、`ProducerConfig.java`。函数名以该版本为准。*
