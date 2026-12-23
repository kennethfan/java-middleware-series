# RocketMQ 源码深挖 ④/9 · Push 消费的真相：拉取 + 长轮询

**`DefaultMQPushConsumer` 叫 Push，但它并不是 broker 推给你的——真正做的是"客户端循环拉 + broker 长轮询挂起"。挂起让"没消息"时不空转，有新消息时 broker 立刻唤醒请求，于是业务看起来像被"推"了。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第四篇（扩展篇）。RQ3 讲生产端，本篇讲**消费端的第一层**：Push 消费者怎么拉、长轮询怎么挂起与唤醒、流控怎么做；RQ5 再讲顺序/重试/死信。
>
> **源码版本**：Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`），涉及 `client/.../impl/consumer/DefaultMQPushConsumerImpl.java`、`PullMessageService.java`、`PullRequest.java`、`ProcessQueue.java`、`PullAPIWrapper.java`、`ConsumeMessageConcurrentlyService.java`、`DefaultMQPushConsumer.java`、`broker/.../longpolling/PullRequestHoldService.java`、`broker/.../processor/DefaultPullMessageResultHandler.java`、`BrokerConfig.java`。

---

## 一、先说人话：Push 消费是"拉"出来的

你在代码里写的是：

```java
consumer.registerMessageListener((MessageListenerConcurrently) (msgs, ctx) -> {
    // 处理消息
    return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
});
```

看起来 broker 把消息"推"给了你。实际上是：

- 后台线程 **`PullMessageService`** 循环从队列里取 `PullRequest`，向 broker **拉**消息
- 拉回来的消息放进 `ProcessQueue`，提交给**消费线程池**执行你的 listener
- 没有消息时，broker 不立即返回，而是把请求**挂起**（长轮询），有消息或超时才响应

**"Push = 拉 + 长轮询 + 本地封装"**。业务只需写 listener，不用自己管拉取循环。

---

## 二、背景：两条后台线程

`DefaultMQPushConsumerImpl.start()` 启动时，会启动消费客户端实例，里面跑着几个后台服务：

| 线程 | 作用 |
|---|---|
| `PullMessageService` | 取 `PullRequest` → 调用 `pullMessage()` 发拉取请求 |
| `RebalanceService` | 定期触发 rebalance，分配/回收队列（RQ5） |
| `PullRequestHoldService`（broker 侧） | 挂起/唤醒长轮询请求 |

```java
// client/.../impl/consumer/PullMessageService.java
public void run() {
    while (!this.isStopped()) {
        try {
            MessageRequest messageRequest = this.messageRequestQueue.take();
            if (messageRequest.getMessageRequestMode() == MessageRequestMode.POP) {
                this.popMessage((PopRequest) messageRequest);
            } else {
                this.pullMessage((PullRequest) messageRequest);
            }
        } catch (InterruptedException ignored) {
        } catch (Exception e) {
            logger.error("Pull Message Service Run Method exception", e);
        }
    }
}
```

**一个队列一个 `PullRequest`**。`PullRequest` 的字段很简洁：

```java
// client/.../impl/consumer/PullRequest.java
public class PullRequest implements MessageRequest {
    private String consumerGroup;
    private MessageQueue messageQueue;
    private ProcessQueue processQueue;
    private long nextOffset;
    private boolean previouslyLocked = false;
    ...
}
```

### 2.1 从分配到拉取：PullRequest 是这么来的

rebalance 分到新队列后，`RebalanceImpl.updateProcessQueueTableInRebalance` 会为每个队列建一个 `ProcessQueue` 和一个 `PullRequest`：

```java
// client/.../impl/consumer/RebalanceImpl.java（节选）
this.removeDirtyOffset(mq);
ProcessQueue pq = createProcessQueue();
pq.setLocked(true);
long nextOffset = -1L;
try {
    nextOffset = this.computePullFromWhereWithException(mq);
} catch (Exception e) {
    log.info("doRebalance, {}, compute offset failed, {}", consumerGroup, mq);
    continue;
}

if (nextOffset >= 0) {
    ProcessQueue pre = this.processQueueTable.putIfAbsent(mq, pq);
    if (pre != null) {
        log.info("doRebalance, {}, mq already exists, {}", consumerGroup, mq);
    } else {
        PullRequest pullRequest = new PullRequest();
        pullRequest.setConsumerGroup(consumerGroup);
        pullRequest.setNextOffset(nextOffset);
        pullRequest.setMessageQueue(mq);
        pullRequest.setProcessQueue(pq);
        pullRequestList.add(pullRequest);
        changed = true;
    }
}
...
this.dispatchPullRequest(pullRequestList, 500);
```

**几个细节**：

- `nextOffset` 来自 `computePullFromWhereWithException(mq)`——从 broker 查该队列已提交的消费进度
- `pq.setLocked(true)`：新队列初始化为已锁（顺序消费要靠它）
- `dispatchPullRequest(pullRequestList, 500)`：由 `RebalancePushImpl` 实现，`delay<=0` 就立刻 `executePullRequestImmediately`，否则延迟 500ms
- 所以**分配完成 → 500ms 后开始拉**，这是消费启动的第一个延迟点

---

## 三、核心数据结构与配置

![Push 消费的真相：拉取 + 长轮询](04-Push消费与长轮询-figs/fig1-push.png)

### 3.1 ProcessQueue：客户端把拉回的消息缓存在这里

```java
// client/.../impl/consumer/ProcessQueue.java
private final TreeMap<Long, MessageExt> msgTreeMap = new TreeMap<>();
private final AtomicLong msgCount = new AtomicLong();
private final AtomicLong msgSize = new AtomicLong();
private final ReadWriteLock consumeLock = new ReentrantReadWriteLock();
private final TreeMap<Long, MessageExt> consumingMsgOrderlyTreeMap = new TreeMap<>();
private volatile long queueOffsetMax = 0L;
private volatile boolean dropped = false;
private volatile long lastPullTimestamp = System.currentTimeMillis();
private volatile long lastConsumeTimestamp = System.currentTimeMillis();
```

- **`msgTreeMap`**：按 queueOffset 排的消息缓存
- **`msgCount` / `msgSize`**：缓存的消息条数/字节数——**流控就是看这两个**
- **`dropped`**：队列被回收时标记为 dropped，后续 `PullRequest` 直接丢弃
- **`consumingMsgOrderlyTreeMap`**：顺序消费时"正在消费"的消息

### 3.2 消费者默认值

```java
// client/.../consumer/DefaultMQPushConsumer.java
private int consumeThreadMin = 20;                 // 消费线程数下限
private int consumeThreadMax = 20;                 // 消费线程数上限
private int consumeConcurrentlyMaxSpan = 2000;     // 并发消费最大跨度
private int pullThresholdForQueue = 1000;          // 单队列缓存条数阈值
private int pullThresholdSizeForQueue = 100;       // 单队列缓存大小阈值（MB）
private int pullThresholdForTopic = -1;            // 按 Topic 聚合阈值（-1 不启用）
private long pullInterval = 0;                     // 两次拉取间隔
private int consumeMessageBatchMaxSize = 1;        // 单次消费批量
private int pullBatchSize = 32;                    // 单次拉取条数
private int maxReconsumeTimes = -1;                // 重试次数（并发消费默认 16，见 RQ5）
private long consumeTimeout = 15;                  // 消费超时（分钟）
```

### 3.3 关键常量

```java
// DefaultMQPushConsumerImpl.java
private long pullTimeDelayMillsWhenException = 3000;
private static final long PULL_TIME_DELAY_MILLS_WHEN_CACHE_FLOW_CONTROL = 50;
private static final long PULL_TIME_DELAY_MILLS_WHEN_BROKER_FLOW_CONTROL = 20;
private static final long PULL_TIME_DELAY_MILLS_WHEN_SUSPEND = 1000;
private static final long BROKER_SUSPEND_MAX_TIME_MILLIS = 1000 * 15;    // 挂起 15s
private static final long CONSUMER_TIMEOUT_MILLIS_WHEN_SUSPEND = 1000 * 30; // 客户端等 30s
```
```java
// common/.../BrokerConfig.java
private boolean longPollingEnable = true;
private long shortPollingTimeMills = 1000;
```
```java
// remoting/.../protocol/RequestCode.java
public static final int PULL_MESSAGE = 11;
```

---

## 四、关键流程

### 4.1 客户端：pullMessage 的四道检查

```java
// DefaultMQPushConsumerImpl.java
public void pullMessage(final PullRequest pullRequest) {
    final ProcessQueue processQueue = pullRequest.getProcessQueue();
    if (processQueue.isDropped()) {
        log.info("the pull request[{}] is dropped.", pullRequest.toString());
        return;
    }
    ...
    if (this.isPause()) {
        this.executePullRequestLater(pullRequest, PULL_TIME_DELAY_MILLS_WHEN_SUSPEND);
        return;
    }

    long cachedMessageCount = processQueue.getMsgCount().get();
    long cachedMessageSizeInMiB = processQueue.getMsgSize().get() / (1024 * 1024);

    if (cachedMessageCount > this.defaultMQPushConsumer.getPullThresholdForQueue()) {
        this.executePullRequestLater(pullRequest, PULL_TIME_DELAY_MILLS_WHEN_CACHE_FLOW_CONTROL);
        ...
        return;
    }

    if (cachedMessageSizeInMiB > this.defaultMQPushConsumer.getPullThresholdSizeForQueue()) {
        this.executePullRequestLater(pullRequest, PULL_TIME_DELAY_MILLS_WHEN_CACHE_FLOW_CONTROL);
        ...
        return;
    }

    if (!this.consumeOrderly) {
        if (processQueue.getMaxSpan() > this.defaultMQPushConsumer.getConsumeConcurrentlyMaxSpan()) {
            this.executePullRequestLater(pullRequest, PULL_TIME_DELAY_MILLS_WHEN_CACHE_FLOW_CONTROL);
            ...
            return;
        }
    }
    ...
}
```

**四道检查**：

1. **`dropped`**：队列被回收 → 丢弃
2. **`isPause()`**：消费者暂停 → 延迟 1000ms
3. **缓存条数 / 大小超阈值** → 延迟 50ms（背压）
4. **并发消费最大跨度 `getMaxSpan()` 超 2000** → 延迟 50ms

**任何一道不通过都不会拉**——消费端"内存里堆太多"就这样被挡住。

### 4.2 发起拉取：拉请求怎么构造

```java
// DefaultMQPushConsumerImpl.java（buildSysFlag + pullKernelImpl）
int sysFlag = PullSysFlag.buildSysFlag(
    commitOffsetEnable, // commitOffset
    true, // suspend —— 长轮询开关
    subExpression != null, // subscription
    classFilter // class filter
);
...
this.pullAPIWrapper.pullKernelImpl(
    pullRequest.getMessageQueue(),
    subExpression,
    subscriptionData.getExpressionType(),
    subscriptionData.getSubVersion(),
    pullRequest.getNextOffset(),
    this.defaultMQPushConsumer.getPullBatchSize(),
    this.defaultMQPushConsumer.getPullBatchSizeInBytes(),
    sysFlag,
    commitOffsetValue,
    BROKER_SUSPEND_MAX_TIME_MILLIS,
    CONSUMER_TIMEOUT_MILLIS_WHEN_SUSPEND,
    CommunicationMode.ASYNC,
    pullCallback
);
```

- **拉取是异步的**（`CommunicationMode.ASYNC`），回调里处理结果
- `sysFlag` 里的 **suspend 位为 true**：告诉 broker"没消息可以挂起"
- `brokerSuspendMaxTimeMillis = 15000`：broker 最多挂起 15 秒
- `timeoutMillis = 30000`：客户端等 30 秒

```java
// client/.../impl/consumer/PullAPIWrapper.java（组装请求头）
PullMessageRequestHeader requestHeader = new PullMessageRequestHeader();
requestHeader.setConsumerGroup(this.consumerGroup);
requestHeader.setTopic(mq.getTopic());
requestHeader.setQueueId(mq.getQueueId());
requestHeader.setQueueOffset(offset);
requestHeader.setMaxMsgNums(maxNums);
requestHeader.setSysFlag(sysFlagInner);
requestHeader.setCommitOffset(commitOffset);
requestHeader.setSuspendTimeoutMillis(brokerSuspendMaxTimeMillis);
requestHeader.setSubscription(subExpression);
requestHeader.setSubVersion(subVersion);
requestHeader.setMaxMsgBytes(maxSizeInBytes);
requestHeader.setExpressionType(expressionType);
requestHeader.setBrokerName(mq.getBrokerName());
```

然后 `MQClientAPIImpl.pullMessage` 发 `PULL_MESSAGE`（请求码 11）。

### 4.3 回调：拿到结果之后

```java
// DefaultMQPushConsumerImpl.java（PullCallback.onSuccess 节选）
pullResult = DefaultMQPushConsumerImpl.this.pullAPIWrapper.processPullResult(
    pullRequest.getMessageQueue(), pullResult, subscriptionData);

switch (pullResult.getPullStatus()) {
    case FOUND:
        pullRequest.setNextOffset(pullResult.getNextBeginOffset());
        ...
        boolean dispatchToConsume = processQueue.putMessage(pullResult.getMsgFoundList());
        DefaultMQPushConsumerImpl.this.consumeMessageService.submitConsumeRequest(
            pullResult.getMsgFoundList(), processQueue, pullRequest.getMessageQueue(), dispatchToConsume);

        if (DefaultMQPushConsumerImpl.this.defaultMQPushConsumer.getPullInterval() > 0) {
            DefaultMQPushConsumerImpl.this.executePullRequestLater(pullRequest,
                DefaultMQPushConsumerImpl.this.defaultMQPushConsumer.getPullInterval());
        } else {
            DefaultMQPushConsumerImpl.this.executePullRequestImmediately(pullRequest);
        }
        break;
    case NO_NEW_MSG:
    case NO_MATCHED_MSG:
        pullRequest.setNextOffset(pullResult.getNextBeginOffset());
        DefaultMQPushConsumerImpl.this.correctTagsOffset(pullRequest);
        DefaultMQPushConsumerImpl.this.executePullRequestImmediately(pullRequest);
        break;
    case OFFSET_ILLEGAL:
        ...
        pullRequest.getProcessQueue().setDropped(true);
        ...
        break;
}
```

**四个状态**（`PullStatus`）：

- **FOUND**：有消息 → 放进 `ProcessQueue` → 提交消费 → **立刻再拉**
- **NO_NEW_MSG / NO_MATCHED_MSG**：没新消息 / 过滤后无匹配 → 立刻再拉
- **OFFSET_ILLEGAL**：偏移非法 → 标记 `dropped` + 更新偏移 + 触发 rebalance

**异常处理**：普通异常 → 延迟 3 秒再拉；broker 返回 `FLOW_CONTROL` → 延迟 20 毫秒再拉。

### 4.4 长轮询（Broker 端）：没消息就挂起

Broker 收到 `PULL_MESSAGE`，`DefaultPullMessageResultHandler` 处理结果：

```java
// broker/.../processor/DefaultPullMessageResultHandler.java
case ResponseCode.PULL_NOT_FOUND:
    final boolean hasSuspendFlag = PullSysFlag.hasSuspendFlag(requestHeader.getSysFlag());
    final long suspendTimeoutMillisLong = hasSuspendFlag ? requestHeader.getSuspendTimeoutMillis() : 0;

    if (brokerAllowSuspend && hasSuspendFlag) {
        long pollingTimeMills = suspendTimeoutMillisLong;
        if (!this.brokerController.getBrokerConfig().isLongPollingEnable()) {
            pollingTimeMills = this.brokerController.getBrokerConfig().getShortPollingTimeMills();
        }

        String topic = requestHeader.getTopic();
        long offset = requestHeader.getQueueOffset();
        int queueId = requestHeader.getQueueId();
        PullRequest pullRequest = new PullRequest(request, channel, pollingTimeMills,
            this.brokerController.getMessageStore().now(), offset, subscriptionData, messageFilter);
        this.brokerController.getPullRequestHoldService().suspendPullRequest(topic, queueId, pullRequest);
        return null;
    }
```

**关键点**：

- 只有 `PULL_NOT_FOUND` + `suspend` 标志 + `brokerAllowSuspend` 才挂起
- **`return null`**：不写响应，连接保持
- 请求挂到 `PullRequestHoldService.pullRequestTable`（key = `topic@queueId`）

`PullRequestHoldService`：

```java
// broker/.../longpolling/PullRequestHoldService.java
protected ConcurrentMap<String/* topic@queueId */, ManyPullRequest> pullRequestTable =
    new ConcurrentHashMap<>(1024);

public void suspendPullRequest(final String topic, final int queueId, final PullRequest pullRequest) {
    String key = this.buildKey(topic, queueId);
    ManyPullRequest mpr = this.pullRequestTable.get(key);
    if (null == mpr) {
        mpr = new ManyPullRequest();
        ManyPullRequest prev = this.pullRequestTable.putIfAbsent(key, mpr);
        if (prev != null) {
            mpr = prev;
        }
    }
    pullRequest.getRequestCommand().setSuspended(true);
    mpr.addPullRequest(pullRequest);
}

@Override
public void run() {
    ...
    if (this.brokerController.getBrokerConfig().isLongPollingEnable()) {
        this.waitForRunning(5 * 1000);
    } else {
        this.waitForRunning(this.brokerController.getBrokerConfig().getShortPollingTimeMills());
    }
    this.checkHoldRequest();
    ...
}
```

**唤醒的两条路**：

1. **有新消息**：消息落盘/分发后，broker 调 `notifyMessageArrived(topic, queueId, maxOffset)`；`PullRequestHoldService.notifyMessageArriving` 检查 `newestOffset > pullFromThisOffset` 且过滤匹配 → `executeRequestWhenWakeup` → 重新走 `processRequest` 返回消息
2. **超时**：`System.currentTimeMillis() >= request.getSuspendTimestamp() + request.getTimeoutMillis()` → 唤醒并返回 `PULL_NOT_FOUND`

```java
// PullRequestHoldService.java（notifyMessageArriving 节选）
if (newestOffset > request.getPullFromThisOffset()) {
    boolean match = request.getMessageFilter().isMatchedByConsumeQueue(tagsCode,
        new ConsumeQueueExt.CqExtUnit(tagsCode, msgStoreTime, filterBitMap));
    if (match) {
        this.brokerController.getPullMessageProcessor().executeRequestWhenWakeup(
            request.getClientChannel(), request.getRequestCommand());
        continue;
    }
}
if (System.currentTimeMillis() >= (request.getSuspendTimestamp() + request.getTimeoutMillis())) {
    this.brokerController.getPullMessageProcessor().executeRequestWhenWakeup(
        request.getClientChannel(), request.getRequestCommand());
    continue;
}
```

**这就是"长轮询"**：没有消息时不立刻返回（省掉空转），把请求挂起来；有新消息或超时才响应——既降低延迟（新消息立刻到）又降低 QPS（不空轮询）。

### 4.5 消费：拉取和消费是两条线

`FOUND` 时回调把消息放进 `ProcessQueue`，然后 `consumeMessageService.submitConsumeRequest(...)`。

```java
// ConsumeMessageConcurrentlyService.java（submitConsumeRequest 节选）
public void submitConsumeRequest(
    final List<MessageExt> msgs,
    final ProcessQueue processQueue,
    final MessageQueue messageQueue,
    final boolean dispatchToConsume) {
    final int consumeBatchSize = this.defaultMQPushConsumer.getConsumeMessageBatchMaxSize();
    if (msgs.size() <= consumeBatchSize) {
        ConsumeRequest consumeRequest = new ConsumeRequest(msgs, processQueue, messageQueue);
        try {
            this.consumeExecutor.submit(consumeRequest);
        } catch (RejectedExecutionException e) {
            this.submitConsumeRequestLater(consumeRequest);
        }
    } else {
        for (int total = 0; total < msgs.size(); ) {
            List<MessageExt> msgThis = new ArrayList<>(consumeBatchSize);
            for (int i = 0; i < consumeBatchSize; i++, total++) {
                if (total < msgs.size()) {
                    msgThis.add(msgs.get(total));
                } else {
                    break;
                }
            }

            ConsumeRequest consumeRequest = new ConsumeRequest(msgThis, processQueue, messageQueue);
            ...
            this.consumeExecutor.submit(consumeRequest);
        }
    }
}
```

**拉取线程（`PullMessageService`）和消费线程（`consumeExecutor`）是分开的**：

- 拉取只管把消息拿回来，不阻塞
- 消费线程池执行 `listener.consumeMessage(...)`，返回 `CONSUME_SUCCESS` / `RECONSUME_LATER`

**消费慢 → 缓存堆积 → 流控（4.1 节）→ 暂停拉取**。这正是"消费背压"的闭环。

### 4.6 消费线程池是怎么被喂饱的

`ConsumeMessageConcurrentlyService` 内部有一个 `ThreadPoolExecutor`（核心/最大线程数由 `consumeThreadMin` / `consumeThreadMax` 控制，默认 20/20）。`submitConsumeRequest` 按 `consumeMessageBatchMaxSize`（默认 1）把一次拉回的消息切批，然后 `consumeExecutor.submit(consumeRequest)`。

`RejectedExecutionException` 时不丢弃：`submitConsumeRequestLater(consumeRequest)` 延迟重投（默认 5 秒，见 `ConsumeMessageConcurrentlyService`）。所以**线程池满 → 消费延迟 → ProcessQueue 堆积 → 流控停拉**，整条背压链就串起来了。

---

## 五、设计取舍

### 5.1 Push 语义 vs Pull 实现

| 维度 | 纯 Pull（Kafka 风格） | RocketMQ Push |
|---|---|---|
| 谁控制拉取节奏 | 业务 `poll()` 循环 | 框架后台 `PullMessageService` |
| 没有消息时 | 业务自己控制超时/空转 | broker 挂起，最长 15s |
| 编程模型 | `poll()` 返回记录 | 注册 `MessageListener`，像被推送 |
| 消费并发 | 业务自己管 | 消费线程池 |

**Push 只是编程模型，不是传输模型**。`DefaultMQPushConsumer` 名字里的 Push 是"像推送一样给你用"。

### 5.2 长轮询的收益与代价

- **收益**：新消息延迟低（挂起请求被立刻唤醒）；没有消息时不空转（减少网络/QPS）
- **代价**：broker 要维护挂起请求表（`pullRequestTable` + `ManyPullRequest`）；`PullRequestHoldService` 需要周期性兜底扫描（每 5 秒）——所以即使唤醒漏了，也会靠扫描/超时兜底

### 5.3 流控为什么是"拉"侧做

缓存已经在客户端内存里了，只有**停止继续拉**才能防止 OOM：

- `pullThresholdForQueue = 1000` 条 / `pullThresholdSizeForQueue = 100` MB
- `consumeConcurrentlyMaxSpan = 2000`：缓存里最老和最新 offset 跨度不能太大（防止某些消息一直没消费导致后面全堆着）

同时 `consumeThreadMin/Max` 默认都是 **20**，即默认固定 20 个消费线程。

### 5.4 为什么拉取是异步的

`pullKernelImpl` 用 `CommunicationMode.ASYNC` + `PullCallback`。因为长轮询可能挂 15s，如果同步等待，`PullMessageService` 线程会被阻塞——一个消费者有多个队列时就没法并发拉取了。异步 + 回调让"一个拉取线程管所有队列"成为可能。

### 5.5 长轮询 / 短轮询

`BrokerConfig.longPollingEnable` 默认 **true**。关闭后退化为短轮询：`shortPollingTimeMills=1000`——挂起最多 1 秒，行为接近"每秒拉一次"。**一般不要关**。

---

## 六、生产视角

### 6.1 常用参数

```properties
# 消费线程数（默认都是 20）
# consumer.setConsumeThreadMin(20);
# consumer.setConsumeThreadMax(20);

# 单队列缓存阈值（默认 1000 条 / 100MB）
# consumer.setPullThresholdForQueue(1000);
# consumer.setPullThresholdSizeForQueue(100);

# 并发消费最大跨度（默认 2000）
# consumer.setConsumeConcurrentlyMaxSpan(2000);

# 每次拉取条数（默认 32）、消费批量（默认 1）
# consumer.setPullBatchSize(32);
# consumer.setConsumeMessageBatchMaxSize(1);

# 拉取间隔（默认 0，即拿到就立刻再拉）
# consumer.setPullInterval(0);
```

### 6.2 常见现象与日志

| 日志/现象 | 含义 |
|---|---|
| `the pull request is dropped` | ProcessQueue 已被回收，正常（rebalance 后旧请求被丢弃） |
| `so do flow control` | 缓存超阈值，正在背压 |
| `pull message later because not locked in broker` | 顺序消费时队列未锁，稍后重试 |
| `consumer was paused` | 消费者被 suspend（如队列被回收/暂停） |
| 消息"卡住" | 看 rebalance 是否分到了队列、ProcessQueue 是否 dropped、broker 是否挂起后没唤醒（靠 5s 扫描/超时兜底） |

### 6.3 监控

- 消费进度：`mqadmin consumerProgress -n 127.0.0.1:9876 -g 消费组`（每个队列的 diff/上次消费时间）
- 消费 TPS / RT：`DefaultMQPushConsumerImpl.getConsumerStatsManager()` 上报（`incPullRT` / `incPullTPS`）
- broker 端：拉取 QPS、长轮询挂起数、消息堆积

### 6.4 一个典型陷阱

**消费线程池打满 + 流控**：

```
消费变慢 → ProcessQueue 缓存超过阈值 → 拉取被延迟 50ms → 消费吞吐进一步下降（看起来"卡住"）
```

如果业务处理确实慢，**加消费线程 / 用批量消费**，而不是调大阈值让内存爆。`consumeThreadMax` 和 `consumeMessageBatchMaxSize` 是更直接的吞吐手段。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："RocketMQ 的 Push 消费者是怎么实现的"

**及格**：
> Push 消费者其实是拉模式：后台线程去 broker 拉消息，拉到后交给消费线程池执行 listener；没有消息时用长轮询挂起。

**良好**：
> 1. `DefaultMQPushConsumer` 注册 `MessageListener`，启动 `PullMessageService` 循环取 `PullRequest` → `pullMessage()`
> 2. 异步拉取（`PullAPIWrapper.pullKernelImpl`，`PULL_MESSAGE` 请求码 11），`sysFlag` 带 suspend 标志，broker 端最多挂起 15 秒（`BROKER_SUSPEND_MAX_TIME_MILLIS`）
> 3. broker 端 `DefaultPullMessageResultHandler` 在 `PULL_NOT_FOUND` 时调 `PullRequestHoldService.suspendPullRequest` 挂起并 `return null`；有新消息（`notifyMessageArriving`）或超时（`executeRequestWhenWakeup`）再响应
> 4. 客户端回调把消息放进 `ProcessQueue`，提交消费线程池；并发消费默认 20 线程、批量 1、一次拉 32 条
> 5. 流控：`pullThresholdForQueue=1000`、`pullThresholdSizeForQueue=100` MB、`consumeConcurrentlyMaxSpan=2000`，超了延迟拉起

**优秀**：
> 补充：
> - 拉取是异步的（`CommunicationMode.ASYNC` + `PullCallback`），否则长轮询会阻塞拉取线程
> - 回调里 FOUND 后立刻 `executePullRequestImmediately` 再拉（流水线）；`pullInterval` 可控制间隔
> - 四个 PullStatus：FOUND / NO_NEW_MSG / NO_MATCHED_MSG / OFFSET_ILLEGAL；OFFSET_ILLEGAL 会 `setDropped(true)` 并触发 rebalance
> - `PullRequestHoldService` 每 5 秒兜底扫一次 `pullRequestTable`（`checkHoldRequest`）
> - 长轮询开关在 `BrokerConfig.longPollingEnable`（默认 true）；关闭后退化成短轮询 1s

### 7.2 追问："长轮询和短轮询有什么区别"

> - **短轮询**：没消息也立刻返回，客户端立刻再拉 → 空转、QPS 高
> - **长轮询**：没消息时 broker 把请求挂起（默认最多 15s），有新消息立刻唤醒返回 → 低延迟 + 低 QPS
> - 实现：`PullRequest` 挂到 `PullRequestHoldService` 的 `pullRequestTable`（key=`topic@queueId`），`ManyPullRequest` 存同一队列的多个请求

### 7.3 追问："消费积压（lag）怎么排查"

> 1. `mqadmin consumerProgress` 看每个队列的 diff
> 2. 看消费者线程数、消费耗时、是否频繁 rebalance
> 3. 看日志有没有 `do flow control`（缓存超阈值）或 `not locked in broker`（顺序消费）
> 4. 看 broker 端是否 `PULL_NOT_FOUND` 挂起（正常）；拉消息是否慢（网络/磁盘）
> 5. 业务处理本身慢是最常见原因——加消费线程/批量/优化逻辑

### 7.4 追问："和 Kafka 的 poll 有什么区别"

> Kafka 的 `poll()` 是业务线程直接拉，天然异步批量；RocketMQ 的 Push 是框架替你拉，业务只写 listener。两者本质都是"客户端拉"，但 RocketMQ 还多了长轮询挂起、服务端过滤、ProcessQueue 缓存与流控。

### 7.5 追问："长轮询挂起期间客户端断了怎么办"

> broker 挂起的是 `PullRequest`（持有 `Channel` 和原始 `RemotingCommand`）。连接断开后：
> - 期间若有消息到达，`executeRequestWhenWakeup` 会重新处理并尝试 `writeResponse`，写失败只记日志
> - 挂起请求最终会因超时被唤醒，同样尝试写响应
> - 客户端重连后会重新发起拉取（offset 还是它记住的 nextOffset），不会因此丢消息
>
> **长轮询不改变语义**：消息是否被消费取决于 offset 提交（RQ5/RQ6），挂起只是延迟响应。

---

## 八、写在最后

RocketMQ 消费端第一层的三句话：

1. **Push 是假象**：后台 `PullMessageService` 一直在拉
2. **长轮询是精髓**：没消息就挂起，新消息或超时再唤醒
3. **流控在拉侧**：`ProcessQueue` 缓存超阈值就不拉了，消费线程池才是吞吐瓶颈

下一篇（RQ5）继续往下：顺序消费、重试队列 `%RETRY%`、死信队列 `%DLQ%`——为什么消费失败的消息会跑到别的 Topic 里。

---

*本文源码引用自 Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`）的 `DefaultMQPushConsumerImpl.java`、`PullMessageService.java`、`PullRequest.java`、`ProcessQueue.java`、`PullAPIWrapper.java`、`ConsumeMessageConcurrentlyService.java`、`DefaultMQPushConsumer.java`、`PullRequestHoldService.java`、`DefaultPullMessageResultHandler.java`、`BrokerConfig.java`、`RequestCode.java`。函数名以该版本为准。*
