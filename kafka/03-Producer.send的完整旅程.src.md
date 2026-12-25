# Kafka 源码深挖 ③/10 · Producer.send 的完整旅程

**producer.send(record) 只是把消息扔进一个队列就返回了——它到底做了什么？从拦截器、等 Metadata、序列化、选分区、进 RecordAccumulator 的 Deque，到 Sender 线程攒批、发 ProduceRequest、重试和回调，一次 send 背后是一条两线程的生产线。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第三篇（核心篇）。前两篇讲了日志的存和读，本篇进入**生产端**：一条消息从 send() 调用到 broker 落盘之前经历了什么。
>
> **源码版本**：Apache Kafka 3.7.0（tag 3.7.0），涉及 clients/.../producer/KafkaProducer.java、internals/RecordAccumulator.java、Sender.java、ProducerBatch.java、BufferPool.java、BuiltInPartitioner.java、ProducerConfig.java。

---

## 一、先说人话：send 是异步的

Future&lt;RecordMetadata&gt; future = producer.send(record); 这行调用**并不是把消息同步发到 broker**。它做的是：

1. 在**用户线程**里完成：拦截器 → 等元数据 → 序列化 → 选分区 → 追加到内存缓冲
2. 立刻返回一个 Future
3. **Sender 线程**在后台把缓冲里的批次真正发出去，完成后设置 Future 结果

所以数据什么时候真正到 broker，取决于两件事：**缓冲有没有攒到可以发送的条件**，以及**网络和 broker 的处理速度**。

**这条流水线有两个线程、一个缓冲**：

| 角色 | 做什么 | 关键类 |
|---|---|---|
| **用户线程**（调用 send 的线程） | 拦截、序列化、选分区、写入缓冲 | KafkaProducer、RecordAccumulator |
| **缓冲** | 按 topic-partition 存的 Deque&lt;ProducerBatch&gt; | RecordAccumulator、BufferPool |
| **Sender 线程** | 判断批次是否可发、组装请求、网络 I/O、处理响应和重试 | Sender、NetworkClient |

### 1.1 Future 什么时候完成

send() 返回的 Future 有两个状态来源：

- **成功**：broker 返回 ack（受 acks 配置影响），ProducerBatch 完成，Future 拿到 RecordMetadata（含 offset、时间戳）
- **失败**：重试耗尽、delivery.timeout.ms 超时，或者不可重试的错误

在它完成之前：消息可能还在 RecordAccumulator 的队列里、也可能在去 broker 的路上。**调用 `future.get()` 会阻塞当前线程直到完成**，调用 flush() 会等缓冲区里的所有记录都发完。

### 1.2 三个超时不要混

| 配置 | 默认 | 管什么 |
|---|---|---|
| max.block.ms | 60s | 用户线程在 send() 里等 metadata 或等 buffer 的最长时间 |
| request.timeout.ms | 30s | 一次网络请求等响应的最长时间 |
| delivery.timeout.ms | 120s | 一条消息从进入缓冲到最终成功/失败的硬上限 |

**max.block.ms 只管"调用 send 时已经阻塞的那一段"**，不管后面的网络和重试；request.timeout.ms 只管一次请求；delivery.timeout.ms 才覆盖包括 linger、重试、退避在内的全程。delivery.timeout.ms 不建议小于 linger.ms + request.timeout.ms，否则批次还没发或第一次请求还没回来，总期限就已经到了。

### 1.3 "异步"不等于"绝对不会阻塞"

send() 在两种情况下会阻塞调用线程：

1. **等元数据**：不知道 topic 的分区/leader，waitOnMetadata 会等待
2. **等缓冲内存**：BufferPool.allocate 发现 32MB 预算耗尽，会把当前线程挂起等别人归还

所以"异步"的准确含义是：**网络发送和响应处理不在调用线程里做**，而不是"调用线程永远不等待"。正常路径上追加到已有 batch 是非阻塞的；只有批次不可用、需要新建批次且内存不够时，才会触发第二类等待。

---

## 二、背景：两个容易忽略的问题

### 2.1 为什么要等 Metadata

一个分区在哪个 broker 上（leader 是谁）是集群的元数据，生产者并不天生知道。**如果拿不到 topic 的分区信息，就不知道该往哪个 broker 发。**

所以 doSend 的第一步就是 waitOnMetadata——必要时阻塞等待元数据，最多等 max.block.ms（默认 60 秒）。这也是为什么创建 producer 后第一次 send 往往比后续慢：第一次需要从集群拉回 topic 的分区、leader 和副本信息。

### 2.2 为什么要攒批

K1 讲过 RecordBatch 固定 61 字节批头，压缩、CRC 都是批级的。如果每条消息单独发一个请求：

- 每条都要一次网络往返、一次批头、一次 CRC
- 压缩率极低

所以生产者把同分区、同批次的消息**累积到一个 ProducerBatch**，等批次满或等待时间到再发。攒批的参数就是 batch.size 和 linger.ms。

这里有两个边界需要说清楚：batch.size 是"攒批目标"，不是单条消息的硬上限——一条很大的消息可以单独占一个比 batch.size 更大的批次；真正限制单次请求大小的是 max.request.size。另外，一个 ProducerBatch **只能属于一个 topic-partition**，不同分区不能混进同一个批，否则分区和顺序都会乱。

### 2.3 一条消息的时序：两个线程各做什么

用户线程从 send() 进入：先过拦截器，doSend 里等 metadata、序列化、选分区、accumulator.append() 入队；需要时由 sender.wakeup() 叫醒后台线程。Sender 线程醒来后执行 ready()、drain()、sendProduceRequest()，再用 client.poll() 收响应；响应按成功、可重试、批太大、最终失败分流，分别进入 completeBatch、reenqueueBatch、拆批或 failBatch。完整时序见本章后面的图 2。

**记住这个分工**：用户线程只负责"进队列"，所有网络等待、超时和重试都在 Sender 线程完成。用户线程和 Sender 线程之间不是"发一次、等一次"的 RPC 同步调用，而是通过线程安全的 Deque、BufferPool 和 `Sender.wakeup()` 交接。

---

## 三、核心数据结构

![Producer.send 的完整旅程](03-Producer.send的完整旅程-figs/fig1-producer.png)

### 3.1 关键默认值

Kafka 3.7 里与生产端最相关的一组默认值：

| 参数 | 默认值 | 作用 |
|---|---|---|
| buffer.memory | 32MB | 所有未发送批次共享的缓冲总预算 |
| batch.size | 16KB | 每个分区的攒批目标 |
| linger.ms | 0 | 批次最多额外等多久 |
| acks | all | leader 等 ISR 确认后才返回 |
| enable.idempotence | true | 默认开启幂等生产者 |
| max.in.flight.requests.per.connection | 5 | 每个连接允许的在途请求数 |
| retries | 极大（Integer.MAX_VALUE） | 可重试错误的次数上限，实际由总超时兜底 |
| retry.backoff.ms | 100ms | 重试之间的退避 |
| delivery.timeout.ms | 120s | 从 send 到完成的总期限 |
| max.block.ms | 60s | 用户线程等 metadata / buffer 的期限 |

**Kafka 3.x 的默认值值得注意**：acks=all、`enable.idempotence=true`、max.in.flight=5——**默认就开启幂等生产者**（K4 详解）。新版本用户不需要额外配置就获得了"重试不重复写"的保护；但这也意味着生产端的默认语义是偏可靠的，延迟和吞吐要按自己的场景再调。

### 3.2 RecordAccumulator：按分区组织的批次队列

RecordAccumulator 的核心结构是"topic → 分区 → 队列"：

- topicInfoMap 按 topic 查 TopicInfo
- TopicInfo 里按 partition 查 Deque&lt;ProducerBatch&gt;
- **队列尾部**是当前正在接收新消息的 active batch
- **队列头部**（或已被 drain 的批次）是正在发送/等待响应的批次

同一分区只在一个 Deque 上操作，追加时对 dq 加锁；不同分区互不阻塞。这样的结构让"同分区顺序"和"不同分区并行"同时成立：分区内的消息按队列顺序发送，分区之间可以并行。

### 3.3 ProducerBatch 与 BufferPool

ProducerBatch 持有 MemoryRecordsBuilder 和一个 Thunk 列表（每个 Thunk 存回调 + FutureRecordMetadata）。它还保存本次批次的 producerId/epoch/baseSequence（在 drain 时设置，K4 会讲）、attempts、size 等信息。**batch 满了之后会 closeForRecordAppends，不再接收新消息**；这时回调/失败处理也会以批为单位完成。

BufferPool 管理 32MB 的缓冲池：

1. 总账由 nonPooledAvailableMemory 和 free list 共同构成；
2. 申请大小正好等于 poolableSize（默认等于 batch.size）时，优先从 free list 复用；
3. 其他尺寸按需分配，记账在 nonPooled 部分；
4. 内存不够时把当前线程加入 waiters 阻塞等待，最多等 max.block.ms；
5. 响应完成或批次失败后归还 buffer，唤醒等待者。

**为什么不用普通的 new byte&#91;&#93;？** 每条消息都新建 buffer 会造成大量短命对象，触发 GC；而且未发送消息的总量需要有一个硬预算。BufferPool 用"预算法 + 复用 + 阻塞"同时解决了对象生命周期和背压问题。代价就是用户线程可能被卡在 allocate 上，以及 buffer.memory 配得过大时堆外/堆内存压力被隐藏。

---

## 四、关键流程

![Producer 两线程时序：send 到 Future 完成](03-Producer.send的完整旅程-figs/fig2-sequence.png)

### 4.1 send：先过拦截器

KafkaProducer.send() 先调用 interceptors.onSend(record)，再进入 doSend。拦截器可以修改 record，按约定**不抛异常**；如果后续流程出现异常，还会有 onSendError 钩子。拦截器的意义是：在同一处做 trace、审计、统一加 header，而不需要包装每个业务调用点。

### 4.2 doSend：核心的五步

```java
// KafkaProducer.java（节选）
private Future<RecordMetadata> doSend(ProducerRecord<K, V> record, Callback callback) {
    AppendCallbacks appendCallbacks = new AppendCallbacks(callback, this.interceptors, record);
    try {
        throwIfProducerClosed();
        ClusterAndWaitTime clusterAndWaitTime = waitOnMetadata(
            record.topic(), record.partition(), nowMs, maxBlockTimeMs);
        Cluster cluster = clusterAndWaitTime.cluster;

        byte[] serializedKey = keySerializer.serialize(record.topic(), record.headers(), record.key());
        byte[] serializedValue = valueSerializer.serialize(record.topic(), record.headers(), record.value());

        int partition = partition(record, serializedKey, serializedValue, cluster);
        int serializedSize = AbstractRecords.estimateSizeInBytesUpperBound(apiVersions.maxUsableProduceMagic(),
            compressionType, serializedKey, serializedValue, record.headers());
        ensureValidRecordSize(serializedSize);

        RecordAccumulator.RecordAppendResult result = accumulator.append(
            record.topic(), partition, record.timestamp(), serializedKey, serializedValue,
            record.headers(), appendCallbacks, remainingWaitMs, abortOnNewBatch, nowMs, cluster);

        if (result.batchIsFull || result.newBatchCreated) {
            this.sender.wakeup();
        }
        return result.future;
    } catch (ApiException e) {
        // 回调、错误计数、拦截器 onSendError
        return new FutureFailure(e);
    }
}
```

这段代码的顺序很重要：**先确认 producer 没关闭，再拿元数据和分区，再序列化、估大小，最后才分配缓冲**。如果 topic 不存在、max.block.ms 内拿不到 metadata、序列化失败、消息超过 max.request.size，都不会进入缓冲队列。append 结束后只在两种情况下 wakeup Sender：**当前批满了**，或**创建了新批**；否则 Sender 仍在按已有的 linger 期限等待，不需要被每条消息叫醒。

### 4.3 waitOnMetadata：拿不到就等

```java
// KafkaProducer.java（节选）
private ClusterAndWaitTime waitOnMetadata(String topic, Integer partition, long nowMs, long maxWaitMs)
        throws InterruptedException {
    Cluster cluster = metadata.fetch();
    metadata.add(topic, nowMs);

    Integer partitionsCount = cluster.partitionCountForTopic(topic);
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
        // 更新 cluster 和 partitionsCount，继续下一轮
    } while (partitionsCount == null || (partition != null && partition >= partitionsCount));
    return new ClusterAndWaitTime(cluster, elapsed);
}
```

**没有元数据时 send() 会阻塞在 metadata.awaitUpdate**，同时通过 sender.wakeup() 让 Sender 线程去拉元数据；Sender 拉到后会唤醒等待者。超时抛 TimeoutException——这就是 max.block.ms 的典型报错。循环的意义是：一次唤醒可能只拿到部分信息（比如 topic 有了但分区数不够），所以要重新检查直到满足条件或超时。

### 4.4 选分区：partition()

```java
// KafkaProducer.java
private int partition(ProducerRecord<K, V> record, byte[] serializedKey,
                      byte[] serializedValue, Cluster cluster) {
    if (record.partition() != null)
        return record.partition();

    if (partitioner != null) {
        return partitioner.partition(
            record.topic(), record.key(), serializedKey, record.value(), serializedValue, cluster);
    }

    if (serializedKey != null && !partitionerIgnoreKeys) {
        return BuiltInPartitioner.partitionForKey(serializedKey,
            cluster.partitionsForTopic(record.topic()).size());
    } else {
        return RecordMetadata.UNKNOWN_PARTITION;
    }
}

// BuiltInPartitioner.java
public static int partitionForKey(final byte[] serializedKey, final int numPartitions) {
    return Utils.toPositive(Utils.murmur2(serializedKey)) % numPartitions;
}
```

**显式指定 partition** 优先级最高；否则看有没有自定义 partitioner；再否则**有 key 用 murmur2(key) mod 分区数**，保证同 key 进同分区；**没 key 返回 UNKNOWN_PARTITION**，交给 RecordAccumulator 决定——这时会用 BuiltInPartitioner 的 **sticky batch**（黏性分批）策略：一批消息先粘在一个分区上，等该分区的批次满了再换下一个分区。

为什么要 sticky，而不是每条随机？随机会把消息打散到所有分区，每个分区都攒不成大 batch；sticky 让连续消息集中到一个分区的同一批里，直到批满或需要切换，从而在"没有 key"时也尽量提高批量。murmur2 还避免了 Java hashCode 在不同版本/不同实现上的不稳定性。

### 4.5 append：攒进当前批

```java
// RecordAccumulator.java（节选）
if (partition == RecordMetadata.UNKNOWN_PARTITION) {
    partitionInfo = topicInfo.builtInPartitioner.peekCurrentPartitionInfo(cluster);
    effectivePartition = partitionInfo.partition();
} else {
    partitionInfo = null;
    effectivePartition = partition;
}
...
RecordAppendResult appendResult = tryAppend(timestamp, key, value, headers, callbacks, dq, nowMs);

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

tryAppend 判断当前批还有没有空间：有就追加并返回 Future，同时把回调和 Future 记进 Thunk；没有就返回 null，调用方把旧批 closeForRecordAppends，再申请新 buffer、创建新批并 dq.addLast(batch)。新建批次后会返回 newBatchCreated=true，触发 Sender wakeup。

这里有几个边界：

- **旧批没空间不是丢消息**，而是关闭旧批、换新批继续追加；
- **一个批只能属于一个分区**，所以 effectivePartition 在进入队列前必须确定；
- 如果 BufferPool.allocate 被 max.block.ms 限制，调用线程会在这里等；**这是 send 的第二个阻塞点**；
- 追加成功但还没有任何可发送条件时，消息就安静地待在 active batch 里，直到批次满、linger.ms 到期、内存紧张或显式 flush。

### 4.6 Sender：什么时候发

Sender 线程的主循环先 sendProducerData，再 client.poll；前者判断并发送，后者等待响应和连接事件。

sendProducerData 的顺序是：**accumulator.ready() 找出可发节点 → drain() 取批次 → 检查过期批次 → sendProduceRequests() 发请求**。响应由 client.poll 收回来，再进入 handleProduceResponse。

**什么时候一个批次算"可发"？** 答案在 RecordAccumulator.batchReady：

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

**可发条件不是只有 batch.size 满了**：full（批满/队列里还有旧批）、expired（等够 linger）、exhausted（缓冲池满了有人在等，必须发出去释放内存）、closed、flushInProgress、transactionCompleting 都能成为触发条件。如果批次正在退避（backingOff），即使可发也会先等退避时间到，避免打爆刚恢复的 broker。

> **注意 `linger.ms=0` 的含义**：waitedTimeMs &gt;= 0 永远成立，所以只要批次有 leader、网络就绪，它**马上就可发**。这解释了"为什么 linger.ms=0 时批量效果有限"：只有 Sender 还没被调度到的瞬间，新消息才能挤进同一个批。

### 4.7 组装请求并发送

同一个 broker 上的多个分区的批次会**合并进一个 ProduceRequest**，一次网络往返发出去。请求里每个分区有自己的 records 字节、batch 序列元数据；响应回来后由 handleProduceResponse 按分区处理。Sender 在 drain 时会从 deque 取走批次，并把它们放进 incomplete 集合；响应成功、失败或重新入队后才从集合里移除。这样做的效果是：**发送中的批不会被用户线程重新改到；用户线程可以安全地继续往新 active batch 追加。**

drain 还要处理一些细节：按节点分组、遵守单请求大小限制、必要时拆批（splitAndReenqueue），以及给批次分配 PID/sequence（这是 K4 幂等部分的内容）。所以"用户线程写队列"和"Sender 取队列"之间不是无锁并发，而是靠 deque 锁、批次状态和 incomplete 集合共同约定边界。

### 4.8 响应处理：成功、重试、拆分、失败

broker 返回 ProduceResponse 后，completeBatch 按错误类型分支：

```java
// Sender.java（completeBatch 节选）
if (error == Errors.MESSAGE_TOO_LARGE && batch.recordCount > 1 && !batch.isDone()) {
    this.accumulator.splitAndReenqueue(batch);
    maybeRemoveAndDeallocateBatch(batch);
    this.sensors.recordBatchSplit();
} else if (error != Errors.NONE) {
    if (canRetry(batch, response, now)) {
        reenqueueBatch(batch, now);
    } else if (error == Errors.DUPLICATE_SEQUENCE_NUMBER) {
        completeBatch(batch, response);
    } else {
        failBatch(batch, response, batch.attempts() < this.retries);
    }
}
```

**四种结果**：

| 情况 | 处理 |
|---|---|
| 批太大（MESSAGE_TOO_LARGE）且含多条记录 | 拆成小批重新入队，不消耗重试次数 |
| 可重试的错误（如 leader 变更、超时） | reenqueueBatch，按 retry.backoff.ms 退避后重试 |
| 重复序列号（幂等场景） | 不报错，直接当作成功完成 |
| 其他错误 / 重试耗尽 | failBatch，回调收到异常，Future 完成失败 |

另外，**delivery.timeout.ms 到期**的批次会被 expiredBatches 找出并 failBatch——这是防止批次无限等待重试的总时限（默认 120 秒）。retries 虽然默认很大，但不是无限重试的充分条件：总期限到了，批次仍会失败。拆批是一个例外：它把一条大请求拆成多个小请求，重试计数不增加，但总 delivery 期限仍要遵守。

---

## 五、设计取舍

![批次的一生：队列、在途、重试与缓冲回收](03-Producer.send的完整旅程-figs/fig3-batch-lifecycle.png)

### 5.1 批量 vs 延迟

| 参数 | 默认 | 调大的效果 | 代价 |
|---|---|---|---|
| batch.size | 16KB | 更大的批 → 压缩率↑、吞吐↑ | 单条消息延迟↑、内存占用↑ |
| linger.ms | 0 | 等地更久，批量更充分 | 端到端延迟↑ |
| buffer.memory | 32MB | 允许更多未发送数据 | JVM/堆外内存压力↑ |

**追求吞吐**：batch.size 调大、linger.ms 设 5~20ms。
**追求低延迟**：保持 `linger.ms=0`，接受批量效果有限。

这不是"越大越好"的配置题：批量只有在有并发写入时才有意义，如果业务本身就是低频单条发送，调大 linger.ms 只会让每条消息多等几毫秒。反过来，如果写入很密集但 batch.size 很小，发送请求数会上升，压缩率也会下降。

### 5.2 缓冲池：为什么不用普通堆分配

每条消息都新建 ByteBuffer 会造成大量短命对象，触发 GC。BufferPool 的设计是：

- 总共 32MB，**按 batch.size（16KB）为粒度复用**
- 发完的 buffer 归还到 free list，下次 16KB 请求直接 pollFirst()
- 预算耗尽时阻塞等待，直到有 buffer 归还——形成**背压**

**代价**：max.block.ms 内拿不到 buffer 就抛 TimeoutException，且 send() 从"非阻塞"变"可能阻塞"。这也解释了为什么 buffer.memory 不是越大越好：它把内存压力从 GC 转移成了"发送线程可能被卡住"和"长驻内存"，需要和实例数、堆外/堆内存预算一起考虑。

### 5.3 异步：send 返回 Future 的意义

- 调用方不被 broker 网络延迟卡住
- 可以一次发很多条、用 Future.get() 或回调处理结果
- 配合 flush()/close() 等待所有消息完成

**代价**：错误处理更复杂——错误可能以三种方式暴露：调用时抛异常、回调的 onCompletion、或者 Future 的 get() 抛 ExecutionException。不要在异步回调里阻塞等待，也不要在发送后立刻假设消息已经落盘。

### 5.4 为什么默认开幂等（acks=all + enable.idempotence=true）

Kafka 3.x 把幂等默认打开，配合 max.in.flight=5：

- 无幂等时，max.in.flight &gt; 1 + 重试可能导致**乱序**（K4 详谈）
- 幂等生产者用 ProducerId + sequence 去重，broker 拒绝重复的批

**这意味着新版本默认就是"至少一次 + 不重复"的语义**，要更强的保证才需要事务（K4）。注意：幂等和事务都不是"业务 exactly once"的同义词——消费-处理-生产这条链路要端到端一致，还需要消费位移和输出放在同一个事务边界里。

### 5.5 为什么按分区建队列，而不是全局一个队列

如果所有消息进一个全局队列，会出现三个问题：

1. **批次混杂**：不同分区的消息进同一个 ProducerBatch，而一个批只能属于一个分区——批就没法攒了
2. **顺序破坏**：一个分区内需要按追加顺序发送，全局队列无法保证
3. **锁竞争**：所有分区共享一个队列锁，高并发下竞争严重

按 topic-partition 分队列后：**每个分区独立攒批、独立发送、独立保证顺序**。代价是分区数很多时队列/批对象变多，内存和锁数量增加——这也是为什么不要盲目开很多分区。

---

## 六、生产视角

### 6.1 常见超时在哪里发生

| 现象 | 位置 | 相关配置 |
|---|---|---|
| Topic xxx not present in metadata after 60000 ms | waitOnMetadata | max.block.ms、元数据刷新 |
| send 阻塞在 BufferPool.allocate | 缓冲池满了 | buffer.memory、delivery.timeout.ms |
| Expiring N record(s) ... | expiredBatches | delivery.timeout.ms |
| 回调持续收到 TimeoutException | 重试/请求超时被总期限兜底 | delivery.timeout.ms、request.timeout.ms |
| RecordTooLargeException | 单条消息超过 max.request.size | max.request.size、消息大小 |

### 6.2 调优建议

吞吐优先可以设 `batch.size=65536`、linger.ms=10、buffer.memory=67108864、compression.type=lz4；只看延迟就保持 linger.ms=0，但别把 batch.size 设得过大，否则单条延迟不可控。

**不要盲目调大 buffer.memory**——缓冲区是堆外/堆内存预算的一部分，还得看生产者的实例数和部署密度。如果每个业务线程都创建 producer，问题会从"缓冲池"变成"每个实例都持有 32MB + 连接"，更严重。

### 6.3 怎么观察"是不是在攒批"

- JMX：kafka.producer:type=producer-metrics,name=batch-size-avg、record-send-rate
- kafka.producer:type=producer-metrics,name=bufferpool-wait-time-total（在缓冲池等待的时间）
- record-queue-time-max：消息在缓冲里等了多久

如果 batch-size-avg 远小于 batch.size，说明批量效果不好——可能是 linger.ms 太小、消息太稀疏，或者分区太多太分散。

### 6.4 回调在哪个线程执行

**回调（Callback.onCompletion）是在 Sender 线程里执行的**：ProducerBatch.completeFutureAndFireCallbacks 会遍历所有 Thunk，逐个设置 Future 结果并调用用户回调；回调抛出的异常会被捕获并打日志，避免一条消息的回调异常中断整个批的收尾。

**两个结论**：

1. **回调不能做耗时操作**——它会卡住 Sender 线程，进而拖慢所有分区的发送
2. **回调里抛异常会被 catch 并打日志**，不会影响其它消息——但也不要把业务逻辑依赖在回调的异常里

### 6.5 KafkaProducer 是线程安全的吗

是。KafkaProducer 设计上允许多个线程共享同一个实例：

- 用户线程的 send() 并发调用：RecordAccumulator 按分区维护队列，对 deque 加锁
- 网络 I/O 和重试：只有**一个 Sender 线程**在跑

所以在实践中通常一个应用一个 producer 实例，避免每个线程新建一个（每个 producer 都有独立的 32MB 缓冲和网络连接）。flush() 会阻塞直到缓冲区中所有记录完成，close() 会等待并释放资源；这两个操作不要在回调里调用，否则会形成线程自锁式的等待。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："说下 KafkaProducer 的发送流程"

**及格**：
> send 是异步的。拦截器处理 → 拿 metadata → 序列化 → 选分区 → 放进 RecordAccumulator 缓冲 → Sender 线程批量发送。

**良好**：
> 分用户线程和 Sender 线程：
> 1. send() 先过 interceptors.onSend()
> 2. doSend 里 waitOnMetadata()（无元数据时阻塞最多 max.block.ms）
> 3. 序列化 key/value，partition() 选分区（显式指定 → 自定义 partitioner → key 的 murmur2 → 否则 UNKNOWN 交给 sticky partitioner）
> 4. accumulator.append() 尝试往当前 ProducerBatch 追加；满了就 BufferPool.allocate() 新 buffer、建新批
> 5. Sender 线程 sendProducerData()：ready() 找到可发节点 → drain() 取批次 → sendProduceRequest() 发给 broker → poll 收响应

**优秀**：
> 补充源码细节：
> - 攒批可发的条件在 batchReady：full &#124;&#124; waitedTimeMs &gt;= lingerMs &#124;&#124; exhausted &#124;&#124; closed &#124;&#124; flushInProgress() &#124;&#124; transactionCompleting
> - `linger.ms=0` 时 expired 恒为真，所以立即发送——批量效果有限
> - BufferPool 以 batch.size 为粒度复用 buffer，总预算 buffer.memory 默认 32MB，不够时阻塞（背压）
> - append 后只在 batchIsFull &#124;&#124; newBatchCreated 时 sender.wakeup()
> - 3.7 默认 acks=all、enable.idempotence=true、max.in.flight=5
> - delivery.timeout.ms 是总期限，request.timeout.ms 只是单次请求，max.block.ms 只管调用线程等待

### 7.2 追问："send 会阻塞吗"

> **会，但只在两处**：
> 1. 等 metadata：max.block.ms（默认 60s）
> 2. 等 buffer：BufferPool.allocate 在缓冲池耗尽时阻塞（同样受 max.block.ms 限制）
>
> 正常写入缓冲是非阻塞的。真正的网络发送在 Sender 线程异步完成，结果通过 Future/回调返回。send 返回不代表 broker 已收到，Future.get() 也不一定立即成功。

### 7.3 追问："一条消息什么时候算发送成功"

> acks=0 时，broker 不返回确认，客户端本地发出就可能算完成；acks=1 等 leader 写入；acks=all 等 ISR 确认。**"send 返回"只表示消息进了缓冲**，Future 完成才代表 broker 侧的确认结果已按 acks 返回。而 acks=all 在 3.7 默认配合 min.insync.replicas，副本不足时请求会失败，这正是 K7 的一致性话题。

---

## 八、写在最后

回头看 Producer.send 的设计，它其实在三个维度上做了取舍：

1. **异步**：用户线程只负责"进队列"，发送交给 Sender——代价是错误处理和顺序性更复杂
2. **批量**：把 61 字节批头的固定成本摊薄——代价是延迟和内存
3. **缓冲池**：避免短命对象造成 GC——代价是内存预算和阻塞背压

理解了这条两线程流水线，后面几篇就顺了：

- 幂等与事务：acks=all 之后还差什么 → K4
- 消费者组：Sender 发出的批怎么被消费 → K5
- 副本同步：acks=all 到底等谁 → K7

下一篇：**K4 · 幂等与事务生产者：PID 与 sequence 的魔法**。

---

*本文源码引用自 Apache Kafka 3.7.0（tag 3.7.0）的 `KafkaProducer.java`、RecordAccumulator.java、Sender.java、ProducerBatch.java、BufferPool.java、BuiltInPartitioner.java、ProducerConfig.java。函数名以该版本为准。*
