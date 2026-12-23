# Kafka 源码深挖 ③/10 · Producer.send 的完整旅程

**`producer.send(record)` 只是把消息扔进一个队列就返回了——它到底做了什么？从拦截器、等 Metadata、序列化、选分区、进 RecordAccumulator 的 Deque，到 Sender 线程攒批、发 ProduceRequest、重试和回调，一次 `send` 背后是一条两线程的生产线。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Kafka 子系列第三篇（核心篇）。前两篇讲了日志的存和读，本篇进入**生产端**：一条消息从 `send()` 调用到 broker 落盘之前经历了什么。
>
> **源码版本**：Apache Kafka 3.7.0（tag `3.7.0`），涉及 `clients/.../producer/KafkaProducer.java`、`internals/RecordAccumulator.java`、`Sender.java`、`ProducerBatch.java`、`BufferPool.java`、`BuiltInPartitioner.java`、`ProducerConfig.java`。

---

## 一、先说人话：`send` 是异步的

![代码 1](03-Producer.send的完整旅程-figs/code-1.png)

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

![代码 2](03-Producer.send的完整旅程-figs/code-2.png)

**记住这个分工**：用户线程只负责"进队列"，所有网络等待、超时和重试都在 Sender 线程完成。

---

## 三、核心数据结构

![Producer.send 的完整旅程](03-Producer.send的完整旅程-figs/fig1-producer.png)

### 3.1 关键默认值

![代码 3](03-Producer.send的完整旅程-figs/code-3.png)

**Kafka 3.x 的默认值值得注意**：`acks` 默认 `all`、`enable.idempotence` 默认 `true`、`max.in.flight` 默认 5——**默认就开启幂等生产者**（K4 详解）。

### 3.2 RecordAccumulator：按分区组织的批次队列

![代码 4](03-Producer.send的完整旅程-figs/code-4.png)

**每个分区一个 `Deque<ProducerBatch>`**：队列头部的批次是正在被 Sender 发送的，尾部的是还在接收新消息的当前批次。

### 3.3 ProducerBatch 与 BufferPool

`ProducerBatch` 持有 `MemoryRecordsBuilder` 和一个 `Thunk` 列表（每个 Thunk 存回调 + `FutureRecordMetadata`）。`BufferPool` 管理 32MB 的缓冲池：

![代码 5](03-Producer.send的完整旅程-figs/code-5.png)

**这个 `allocate` 会阻塞**——这就是 `max.block.ms` 覆盖的第二种等待（第一种是等元数据）。

---

## 四、关键流程

### 4.1 send：先过拦截器

![代码 6](03-Producer.send的完整旅程-figs/code-6.png)

**拦截器在 `send()` 入口调用**（3.7 的实现），可以修改 record，并且按约定不抛异常。

### 4.2 doSend：核心的五步

![代码 7](03-Producer.send的完整旅程-figs/code-7.png)

### 4.3 waitOnMetadata：拿不到就等

![代码 8](03-Producer.send的完整旅程-figs/code-8.png)

**没有元数据时 `send()` 会阻塞在 `metadata.awaitUpdate`**，由 Sender 线程负责拉取元数据并唤醒。超时抛 `TimeoutException`——这就是 `max.block.ms` 的典型报错。

### 4.4 选分区：`partition()`

![代码 9](03-Producer.send的完整旅程-figs/code-9.png)

![代码 10](03-Producer.send的完整旅程-figs/code-10.png)

**有 key 用 `murmur2(key) mod 分区数`**（保证同 key 进同分区）；**没 key 返回 `UNKNOWN_PARTITION`**，交给 `RecordAccumulator` 决定——这时会用 `BuiltInPartitioner` 的 **sticky batch**（黏性分批）策略：一批消息先粘在一个分区上，等该分区的批次满了再换下一个分区。

### 4.5 append：攒进当前批

![代码 11](03-Producer.send的完整旅程-figs/code-11.png)

`tryAppend` 判断当前批还有没有空间：

![代码 12](03-Producer.send的完整旅程-figs/code-12.png)

`ProducerBatch.tryAppend` 里用 `recordsBuilder.hasRoomFor(...)` 判断空间：

![代码 13](03-Producer.send的完整旅程-figs/code-13.png)

批满了、没有空间了 → 走 `BufferPool.allocate` 申请新 buffer → `appendNewBatch` 建新批：

![代码 14](03-Producer.send的完整旅程-figs/code-14.png)

### 4.6 Sender：什么时候发

Sender 线程的主循环：

![代码 15](03-Producer.send的完整旅程-figs/code-15.png)

`sendProducerData` 里先问 Accumulator 哪些节点可以发：

![代码 16](03-Producer.send的完整旅程-figs/code-16.png)

**什么时候一个批次算"可发"？** 答案在 `RecordAccumulator.batchReady`：

![代码 17](03-Producer.send的完整旅程-figs/code-17.png)

**四个关键条件**：批次满（`full`）、等够了 linger 时间（`expired`）、内存被打满有线程在等（`exhausted`）、或者被显式 flush/close。

> **注意 `linger.ms=0` 的含义**：`waitedTimeMs >= 0` 永远成立，所以只要批次有 leader、网络就绪，它**马上就可发**。这解释了"为什么 linger.ms=0 时批量效果有限"：只有 Sender 还没被调度到的瞬间，新消息才能挤进同一个批。

### 4.7 组装请求并发送

![代码 18](03-Producer.send的完整旅程-figs/code-18.png)

同一个 broker 上的多个分区的批次会**合并进一个 `ProduceRequest`**，一次网络往返发出去。响应回来后由 `handleProduceResponse` 处理：成功则完成 Future、触发回调；失败则判断是否可重试，重试时批次重新入队。

### 4.8 响应处理：成功、重试、拆分、失败

broker 返回 `ProduceResponse` 后，`handleProduceResponse` 会调用 `completeBatch`：

![代码 19](03-Producer.send的完整旅程-figs/code-19.png)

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

![代码 20](03-Producer.send的完整旅程-figs/code-20.png)

**不要盲目调大 `buffer.memory`**——缓冲区是堆外/堆内存预算的一部分，还得看生产者的实例数和部署密度。

### 6.3 怎么观察"是不是在攒批"

- JMX：`kafka.producer:type=producer-metrics,name=batch-size-avg`、`record-send-rate`
- `kafka.producer:type=producer-metrics,name=bufferpool-wait-time-total`（在缓冲池等待的时间）
- `record-queue-time-max`：消息在缓冲里等了多久

如果 `batch-size-avg` 远小于 `batch.size`，说明批量效果不好——可能是 `linger.ms` 太小、消息太稀疏，或者分区太多太分散。

### 6.4 回调在哪个线程执行

**回调（`Callback.onCompletion`）是在 Sender 线程里执行的**：

![代码 21](03-Producer.send的完整旅程-figs/code-21.png)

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
