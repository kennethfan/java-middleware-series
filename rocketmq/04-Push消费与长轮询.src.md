# RocketMQ 源码深挖 ④/9 · Push 消费的真相：拉取 + 长轮询

**DefaultMQPushConsumer 叫 Push，但它并不是 broker 推给你的——真正做的是"客户端循环拉 + broker 长轮询挂起"。挂起让"没消息"时不空转，有新消息时 broker 立刻唤醒请求，于是业务看起来像被"推"了。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第四篇（扩展篇）。RQ3 讲生产端，本篇讲**消费端的第一层**：Push 消费者怎么拉、长轮询怎么挂起与唤醒、流控怎么做；RQ5 再讲顺序/重试/死信。
>
> **源码版本**：Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0），涉及 client/.../impl/consumer/DefaultMQPushConsumerImpl.java、PullMessageService.java、PullRequest.java、ProcessQueue.java、PullAPIWrapper.java、ConsumeMessageConcurrentlyService.java、DefaultMQPushConsumer.java、broker/.../longpolling/PullRequestHoldService.java、broker/.../processor/DefaultPullMessageResultHandler.java、BrokerConfig.java。

---

## 一、先说人话：Push 消费是"拉"出来的

你在代码里做的是调用 registerMessageListener 注册一个 `MessageListenerConcurrently`，在 consumeMessage 方法里返回 CONSUME_SUCCESS 或 RECONSUME_LATER。看起来 broker 把消息"推"给了你。实际发生的事情分成三段：

- **客户端主动拉**：后台线程 PullMessageService 循环从内部队列里取出 PullRequest，向 broker 发起拉取请求。业务代码只注册了 MessageListener，拉取节奏完全由框架控制。
- **broker 长轮询等待**：如果当前没有新消息，broker 不立即返回空结果，而是把这个拉取请求挂起，等到有新消息到达或者挂起超时才响应。
- **客户端分发消费**：拉回来的消息先放进队列对应的 ProcessQueue，再由消费线程池取出、执行你的 listener；消费完更新进度，再继续下一轮拉取。

**"Push = 拉 + 长轮询 + 本地封装"**。业务的 MessageListener 看起来像被推送的回调，但传输层始终是客户端发起的拉请求。理解这一点，"为什么没有消息时客户端不空转"、"为什么消费慢会反压拉取"、"为什么拉取是异步的"就都有了答案。

---

## 二、背景：两条后台线程

`DefaultMQPushConsumerImpl.start()` 启动时，会启动消费客户端实例，里面跑着几个后台服务：

| 线程 | 作用 |
|---|---|
| PullMessageService | 取 PullRequest → 调用 pullMessage() 发拉取请求 |
| RebalanceService | 定期触发 rebalance，分配/回收队列（RQ5 细讲） |
| PullRequestHoldService（broker 侧） | 挂起/唤醒长轮询请求 |
| 消费线程池（consumeExecutor） | 执行 MessageListener，并发消费消息 |

客户端拉取服务的主循环很直接：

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

take() 是阻塞取队列：没有待拉取的请求时线程挂起，不占 CPU；取出请求后按模式分派——普通 Pull 请求走 pullMessage，5.x 新增的 POP 模式请求走 popMessage。整条线程把"循环取任务、异常不退出"作为基本结构，单个请求的异常不会让拉取服务停止。

**一个队列一个 PullRequest**。PullRequest 的字段很简洁：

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

- consumerGroup、messageQueue：归属的消费组与队列；
- processQueue：这个队列在客户端的本地缓存与消费状态；
- nextOffset：下一次要拉取的 queueOffset，是拉取游标；
- previouslyLocked：与顺序消费的锁状态有关，用于标记上一次是否已锁定队列。

### 2.1 从分配到拉取：PullRequest 是这么来的

rebalance 把某个队列分给当前消费者后，RebalanceImpl.updateProcessQueueTableInRebalance 会为这个队列创建一个 ProcessQueue 和一个 PullRequest：先移除旧队列的脏 offset，创建新的 ProcessQueue 并 setLocked(true)，然后调用 computePullFromWhereWithException(mq) 从 broker 查询该队列已提交的消费进度，得到 nextOffset。如果 nextOffset &gt;= 0，就把队列的 ProcessQueue 注册进 processQueueTable，并构造 PullRequest 加入待分派列表。

几个细节决定了启动时序：

- **nextOffset 来自 broker 的已提交进度**：新队列不是从 0 开始，而是从组内上次提交的消费进度继续，否则 rebalance 后会把消息重复消费一遍。
- **pq.setLocked(true)**：新队列初始化为已锁（顺序消费要靠这个锁保证同一队列同时只被一个消费线程处理）。
- **dispatchPullRequest(pullRequestList, 500)**：由 RebalancePushImpl 实现，按延迟参数调度；延迟 &lt;= 0 时立刻 executePullRequestImmediately，否则延迟 500ms。所以**分配完成 → 500ms 后开始拉**，这是消费启动阶段的第一个固有延迟点；rebalance 后新队列的消费不会瞬间开始。
- **computePullFromWhereWithException 失败**：该队列这次不加入拉取列表，等待下一轮 rebalance 或下次查询；这避免了"拿不到进度还乱拉"导致重复消费或错位。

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

- **msgTreeMap**：按 queueOffset 排序的消息缓存。拉回来的消息先放这里，消费时按偏移顺序取；TreeMap 天然按 offset 有序，便于计算最小/最大偏移与跨度。
- **msgCount / msgSize**：缓存的消息条数与字节数——**流控就是看这两个值**，它们被客户端线程与拉取回调并发读写，所以用原子类型。
- **consumeLock**：读写锁，保护缓存结构在拉取、消费、清理之间的并发访问。
- **consumingMsgOrderlyTreeMap**：顺序消费时"正在消费"的消息单独放一份，便于顺序消费提交/回滚时知道哪些已取出。
- **queueOffsetMax**：已进入本队列的最大偏移；**dropped**：队列被回收时标记为 dropped，后续 PullRequest 直接丢弃；lastPullTimestamp / lastConsumeTimestamp 用于判断这个队列最近是否活跃（如长时间没有拉取/消费会被检查）。

### 3.2 消费者默认值

DefaultMQPushConsumer 里与拉取、消费队列、流控直接相关的默认值：

| 配置 | 默认值 | 作用 |
|---|---|---|
| consumeThreadMin / consumeThreadMax | 20 / 20 | 消费线程池核心/最大线程数 |
| consumeConcurrentlyMaxSpan | 2000 | 并发消费时缓存允许的最大偏移跨度 |
| pullThresholdForQueue | 1000 | 单队列缓存消息条数阈值 |
| pullThresholdSizeForQueue | 100 | 单队列缓存大小阈值（MB） |
| pullThresholdForTopic | -1 | 按 Topic 聚合的缓存阈值，-1 表示不启用 |
| pullInterval | 0 | 两次拉取之间的间隔（毫秒），0 表示拉到就继续拉 |
| consumeMessageBatchMaxSize | 1 | 单次提交给 listener 的消息条数 |
| pullBatchSize | 32 | 单次拉取请求最多带回的条数 |
| maxReconsumeTimes | -1 | 最大重试次数（并发消费默认 16，见 RQ5） |
| consumeTimeout | 15 | 消费超时（分钟） |

这里要区分**拉取批量**和**消费批量**：pullBatchSize 是"一次网络请求最多拉回多少条"，consumeMessageBatchMaxSize 是"一次交给 listener 多少条"。默认拉 32 条回来，但一次只消费 1 条；如果想减少 listener 调用次数，可以调大 consumeMessageBatchMaxSize，但这会同时增大单次处理失败时重试的粒度。

### 3.3 关键常量

| 常量 | 值 | 含义 |
|---|---|---|
| pullTimeDelayMillsWhenException | 3000ms | 普通拉取异常后的延迟 |
| PULL_TIME_DELAY_MILLS_WHEN_CACHE_FLOW_CONTROL | 50ms | 缓存流控触发的延迟 |
| PULL_TIME_DELAY_MILLS_WHEN_BROKER_FLOW_CONTROL | 20ms | broker 返回流控时的延迟 |
| PULL_TIME_DELAY_MILLS_WHEN_SUSPEND | 1000ms | 消费者暂停时的延迟 |
| BROKER_SUSPEND_MAX_TIME_MILLIS | 15000ms | broker 侧长轮询最多挂起时间 |
| CONSUMER_TIMEOUT_MILLIS_WHEN_SUSPEND | 30000ms | 客户端等待长轮询响应的超时 |
| `BrokerConfig.longPollingEnable` | true | 是否开启长轮询 |
| BrokerConfig.shortPollingTimeMills | 1000ms | 关闭长轮询后的短轮询等待时间 |
| RequestCode.PULL_MESSAGE | 11 | 拉消息请求码 |

**15 秒与 30 秒的关系**：broker 最多挂起 15 秒，而客户端等待超时是 30 秒，留出余量让 broker 先响应；不会出现"双方同时超时"导致响应被丢弃或误判。关闭长轮询后 broker 最多等 1 秒就返回空结果，退化为近似"每秒拉一次"的短轮询。

---

## 四、关键流程

### 4.1 客户端：pullMessage 的四道检查

pullMessage 在真正发请求前先做流控和状态检查：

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

1. **dropped**：队列被回收（rebalance 移除了它）→ 这个拉取请求直接丢弃，不再发送。已发出的异步请求即使之后返回，回调里也会发现 dropped 并放弃处理。
2. **isPause()**：消费者暂停（例如队列被回收或服务被 suspend）→ 延迟 1000ms 再试，不丢请求。
3. **缓存条数 / 大小超阈值**：cachedMessageCount &gt; pullThresholdForQueue 或 cachedMessageSizeInMiB &gt; pullThresholdSizeForQueue → 延迟 50ms 再拉。注意比较符是"超过阈值才延迟"，正好等于阈值仍允许拉取，这是边界上的细节。
4. **并发消费最大跨度 getMaxSpan() &gt; consumeConcurrentlyMaxSpan**：只对非顺序消费生效。maxSpan 是缓存里最大 offset 与最小 offset 的差；即使条数不多，如果某条消息一直没被消费，后面的消息也会把跨度拉大，此时暂停拉取以防"前面卡住、后面全堆在内存里"。

**任何一道不通过都不会发请求**——消费端"内存里堆太多"就这样被挡住。四个检查的顺序也有讲究：先丢弃失效请求，再看暂停，最后看缓存量；这样被丢弃或暂停的请求不会做无意义的阈值计算与网络发送。

### 4.2 发起拉取：拉请求怎么构造

通过四道检查后，构造拉取请求头并异步发送：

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

- **sysFlag 的第 2 位是 suspend 标志**：拉取普通 Push 消费时固定传 true，告诉 broker"没消息可以挂起"。另外三位分别表示是否携带 commitOffset、是否有订阅表达式、是否有类过滤器；broker 据此决定如何过滤和是否记录偏移。
- **CommunicationMode.ASYNC**：拉取是异步的，pullCallback 处理结果。为什么必须异步？因为长轮询可能挂起 15 秒，如果同步等待，PullMessageService 的唯一线程会被一个队列卡住，其他队列就没法拉取了；异步 + 回调让"一个拉取线程管所有队列"成为可能。
- **参数里带着 PullBatchSize 与最大字节数**：pullBatchSize 控制单次最多返回条数，字节上限防止一次响应过大把客户端内存打满；两者同时生效，先达到哪个限制就停在哪个。
- **CONSUMER_TIMEOUT_MILLIS_WHEN_SUSPEND**：客户端侧等待超时 30 秒，比 broker 最大挂起 15 秒大，保证 broker 的响应有足够时间回到客户端。

请求头由 PullAPIWrapper 组装成 PullMessageRequestHeader，包含消费组、Topic、queueId、queueOffset、maxMsgNums、sysFlag、commitOffset、suspendTimeoutMillis、订阅表达式与版本、maxMsgBytes、expressionType、brokerName 等字段；随后 MQClientAPIImpl.pullMessage 以请求码 PULL_MESSAGE（11）发出。这些字段里，queueOffset 是拉取游标，maxMsgNums 是批量上限，suspendTimeoutMillis 与 sysFlag 共同决定 broker 能不能挂起以及挂多久。

![拉取与长轮询主链路](04-Push消费与长轮询-figs/fig2-longpoll-flow.png)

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

**四个状态**（PullStatus）的处置各不相同：

- **FOUND**：有消息。先推进 nextOffset 为 nextBeginOffset，再把消息放进 ProcessQueue（putMessage 会更新缓存条数/大小并返回是否需要立即分发），然后提交给消费服务；最后根据 pullInterval 决定是立刻再拉（默认 0 → 立刻）还是延迟再拉。**"立刻再拉"意味着只要还有消息，拉取与消费就形成流水线**，不必等消费完这一批才拉下一批。
- **NO_NEW_MSG**：没有新消息（broker 正常返回了空结果）。更新 nextOffset，调用 correctTagsOffset 修正偏移，立刻再拉。注意这通常发生在长轮询超时返回后，客户端立刻再次发起新的长轮询请求。
- **NO_MATCHED_MSG**：拉到消息但全部被过滤（如 tag 不匹配）。同样更新偏移、修正 tag 偏移后立刻再拉，避免一直卡在这批不匹配的消息上。
- **OFFSET_ILLEGAL**：偏移非法（如队列被截断、offset 超出范围、消费进度异常）。标记 ProcessQueue 为 dropped，更新本地偏移并触发 rebalance，让该队列重新分配并从合法位置开始；如果不处理，会陷入反复拉取非法偏移的死循环。

**异常处理**：普通异常（网络超时、broker 暂时不可用）延迟 pullTimeDelayMillsWhenException（3 秒）再拉，避免异常风暴；broker 返回 FLOW_CONTROL（broker 侧限流）时走更短的 PULL_TIME_DELAY_MILLS_WHEN_BROKER_FLOW_CONTROL（20 毫秒），让客户端快速重试，而不是长时间干等。延迟重试与立刻重试的区别，本质是在"尽快追上消息"和"避免把异常放大成请求风暴"之间取平衡。

### 4.4 长轮询（Broker 端）：没消息就挂起

Broker 收到 PULL_MESSAGE，由 DefaultPullMessageResultHandler 处理结果。当查询不到可返回消息时返回 PULL_NOT_FOUND：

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

- **只有同时满足三个条件才挂起**：结果是 PULL_NOT_FOUND（真的没消息可拉）、客户端请求带了 suspend 标志、brokerAllowSuspend 允许挂起。任一条件不满足就立即返回空结果。
- **挂起时长**：开启长轮询时用请求头里的 suspendTimeoutMillis（客户端传的是 15 秒）；关闭长轮询 longPollingEnable=false 时改用 shortPollingTimeMills（默认 1 秒），退化为短轮询。
- **return null**：不写响应、不关闭连接，把原始请求挂起来。这是"长轮询"与"立即返回空结果"的本质区别：请求还在路上，只是响应被延后。
- **挂到哪里**：PullRequestHoldService.suspendPullRequest(topic, queueId, pullRequest) 按 topic@queueId 把请求放进内存表，并给 requestCommand 标记 suspended = true。

Broker 端用一个以 topic@queueId 为键的并发表保存挂起请求。PullRequestHoldService 里维护 ConcurrentMap&lt;String, ManyPullRequest&gt; pullRequestTable（初始容量 1024）：suspendPullRequest 先按 topic@queueId 查表，没有就用 ManyPullRequest 新建并 putIfAbsent（并发创建时复用已有对象，不会丢请求），然后给请求的 requestCommand 标记 suspended = true，再把它加入 ManyPullRequest。

pullRequestTable 的值 ManyPullRequest 保存同一队列上的多个挂起请求（多个消费者或同一消费者的多次拉取可能同时挂起）。putIfAbsent 保证并发创建时只有一份 ManyPullRequest；suspendPullRequest 只是把请求登记进表并打标记，不涉及线程阻塞——**挂起是"把响应延迟"而不是"占住一个 broker 线程"**，这正是长轮询能支撑大量等待请求的原因。

**唤醒的两条路**：

1. **有新消息**：消息写入并分发后，broker 调用 notifyMessageArrived(topic, queueId, maxOffset)；PullRequestHoldService.notifyMessageArriving 遍历该队列挂起的请求，若 newestOffset &gt; pullFromThisOffset（有新消息超过了请求要拉取的偏移）且消息过滤匹配，就调用 executeRequestWhenWakeup 重新处理请求并返回消息。
2. **超时**：PullRequestHoldService 的后台循环周期性检查；开启长轮询时每 5 秒 waitForRunning(5 &#42; 1000) 后执行 checkHoldRequest，对每个请求判断 System.currentTimeMillis() &gt;= suspendTimestamp + timeoutMillis，到期则 executeRequestWhenWakeup 唤醒（此时通常返回 PULL_NOT_FOUND）。另外 notifyMessageArriving 里也会做同样的超时判断，作为有新消息到达时的顺带检查。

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

**为什么有两层兜底？** 新消息通知是主路径：消息一到就能唤醒请求，延迟最低。但通知可能因为竞态、异常或过滤不匹配而没唤醒某个请求，周期性扫描 + 超时判断保证任何挂起请求最终都会响应，不会永久卡住。扫描周期 5 秒是一个可接受的兜底延迟，既不会空转太频繁，也能保证"极端情况下最多卡几秒"。

**这就是"长轮询"**：没有消息时不立刻返回（省掉空轮询的 QPS 和 CPU），把请求挂起来；有新消息或超时才响应——既降低延迟（新消息立刻到），又降低 QPS（不空转）。对消费者而言，调用体验仍然像"持续收到消息"，只是这个"持续"是由一次次的拉请求 + 挂起 + 唤醒组成的。

### 4.5 消费：拉取和消费是两条线

FOUND 时回调把消息放进 ProcessQueue，再调用 `consumeMessageService.submitConsumeRequest(...)`。以并发消费服务为例：submitConsumeRequest 按 consumeMessageBatchMaxSize 把本次拉回的消息切成若干批，每批构造一个 ConsumeRequest 提交到消费线程池；如果线程池拒绝（RejectedExecutionException），不会丢弃，而是调用 submitConsumeRequestLater 延迟重投（默认延迟 5 秒），等线程池有容量再执行。

**拉取线程和消费线程是彻底分开的两条线**：

- **拉取线程**（PullMessageService）只负责把消息从 broker 拿回来放进 ProcessQueue，不执行 MessageListener，所以不会被业务处理阻塞；
- **消费线程池**执行 listener.consumeMessage(...)，业务返回 CONSUME_SUCCESS / RECONSUME_LATER，消费结果再驱动进度提交与重试逻辑（RQ5）。

**消费慢 → 缓存堆积 → 流控（4.1 节）→ 暂停拉取**。这正是"消费背压"的闭环：消费能力下降不会直接导致无限拉取堆积，而是通过 ProcessQueue 的条数、大小、跨度过阈值把拉取延迟，让内存中的消息保持有界。

![缓存、挂起与背压状态](04-Push消费与长轮询-figs/fig3-backpressure.png)

### 4.6 消费线程池是怎么被喂饱的

ConsumeMessageConcurrentlyService 内部维护一个 ThreadPoolExecutor，核心/最大线程数由 consumeThreadMin / consumeThreadMax 控制（默认都是 20，即默认固定 20 个消费线程）。submitConsumeRequest 按 consumeMessageBatchMaxSize（默认 1）切批后 consumeExecutor.submit(consumeRequest)。

这里要再看一遍拒绝路径：**线程池满 → RejectedExecutionException → submitConsumeRequestLater(consumeRequest) 延迟重投（默认 5 秒）**。这意味着消费线程不足时，消息不会丢，但会以"延迟重投"的方式积压在 ProcessQueue 里；ProcessQueue 的条数/跨度继续上涨，最终触发 pullMessage 的 50ms 流控延迟，拉取变慢。整条背压链就是：**消费线程池打满 → 消费延迟 → 缓存堆积 → 流控停拉 → 堆积不再无序扩大**。

所以调优时不能只看"拉取参数"：如果消费线程总是打满，继续拉更多消息只会让缓存阈值更快触发；应该先加 consumeThreadMax、调大 consumeMessageBatchMaxSize 或优化 listener 耗时，再考虑调整缓存阈值。阈值调大只是让缓存容量更大，并没有提升处理能力，反而增加内存风险。

---

## 五、设计取舍

### 5.1 Push 语义 vs Pull 实现

| 维度 | 纯 Pull（Kafka 风格） | RocketMQ Push |
|---|---|---|
| 谁控制拉取节奏 | 业务 poll() 循环 | 框架后台 PullMessageService |
| 没有消息时 | 业务自己控制超时/空转 | broker 挂起，最长 15s |
| 编程模型 | poll() 返回记录 | 注册 MessageListener，像被推送 |
| 消费并发 | 业务自己管 | 消费线程池 |

**Push 只是编程模型，不是传输模型**。DefaultMQPushConsumer 名字里的 Push 是"像推送一样给你用"——业务不用写轮询循环，但真正的拉取、挂起、缓存、流控、线程池，都由框架在后台完成。它把"拉"的复杂度收进客户端，把"消费一条消息"的接口暴露给业务。

### 5.2 长轮询的收益与代价

- **收益**：新消息延迟低（挂起请求被立刻唤醒）；没有消息时不空转（减少网络 QPS）；客户端不需要自己实现退避/等待逻辑；
- **代价**：broker 要维护挂起请求表（pullRequestTable + ManyPullRequest + 每个请求的 Channel/RemotingCommand/过滤器状态）；PullRequestHoldService 需要周期性兜底扫描（每 5 秒）以及超时判断；挂起期间占用连接与内存，客户端异常断连后需要等唤醒时写响应失败才清理。

### 5.3 流控为什么是"拉"侧做

缓存已经在客户端内存里了，只有**停止继续拉**才能防止 OOM：

- pullThresholdForQueue = 1000 条 / pullThresholdSizeForQueue = 100 MB：单队列缓存上限；
- consumeConcurrentlyMaxSpan = 2000：缓存里最老和最新 offset 的跨度上限，防止"某条消息一直没消费、后面的消息把跨度拉大"；
- 顺序消费不检查 maxSpan（!this.consumeOrderly 才检查），因为顺序消费的缓存语义与并发消费不同，顺序消息的卡住要由顺序消费机制处理，而不是用并发跨度流控。

同时 consumeThreadMin/Max 默认都是 **20**，即默认固定 20 个消费线程；要让消费能力更弹性，需要显式调节这两个值。流控阈值与线程数要匹配：线程少而阈值大，只会让消息堆在内存里。

### 5.4 为什么拉取是异步的

pullKernelImpl 用 CommunicationMode.ASYNC + PullCallback。因为长轮询可能挂 15s，如果同步等待，PullMessageService 线程会被阻塞——一个消费者有多个队列时就没法并发拉取了。异步 + 回调让"一个拉取线程管所有队列"成为可能：发出请求后马上能处理下一个 PullRequest，结果来了再在回调里入缓存、提交消费、决定下一次拉取。

这也带来一个设计后果：**同一个队列在某一时刻可能有一个已发出的异步拉取请求**，PullRequest 被从队列取出处理后要等回调再次 executePullRequest 才会重新入队，从而避免同一队列并发发出重复拉取；回调里的状态判断（如 dropped）就是防止已经失效的请求继续处理。

### 5.5 长轮询 / 短轮询

`BrokerConfig.longPollingEnable` 默认 **true**。关闭后退化为短轮询：shortPollingTimeMills=1000——没消息时最多挂起 1 秒就返回空结果，行为接近"每秒拉一次"。**一般不要关**：短轮询下消费者会在没有消息时持续发请求，QPS 与连接压力都上升；长轮询是 RocketMQ 消费端降低空转、同时保持低延迟的关键设计。

---

## 六、生产视角

### 6.1 常用参数

配置点集中在三处：

- **消费线程**：consumeThreadMin / consumeThreadMax 默认都是 20；吞吐不足且 CPU/业务允许时适当增大，但线程过多会加剧上下文切换。
- **缓存与流控**：pullThresholdForQueue=1000（条）、pullThresholdSizeForQueue=100（MB）、consumeConcurrentlyMaxSpan=2000（跨度）；调大只增加允许堆积的内存，不提升处理能力。
- **拉取批量与间隔**：pullBatchSize=32（一次拉取条数）、consumeMessageBatchMaxSize=1（一次消费批量）、pullInterval=0（默认立刻再拉）。
- **超时与消费**：consumeTimeout=15（分钟）；maxReconsumeTimes=-1（并发消费默认 16，见 RQ5）。

### 6.2 常见现象与日志

| 日志/现象 | 含义 |
|---|---|
| the pull request is dropped | ProcessQueue 已被回收，正常（rebalance 后旧请求被丢弃） |
| so do flow control | 缓存超阈值，正在背压 |
| pull message later because not locked in broker | 顺序消费时队列未锁，稍后重试 |
| consumer was paused | 消费者被 suspend（如队列被回收/暂停） |
| 消息"卡住" | 看 rebalance 是否分到了队列、ProcessQueue 是否 dropped、broker 是否挂起后没唤醒（靠 5s 扫描/超时兜底） |

### 6.3 监控

- **消费进度**：mqadmin consumerProgress -n 127.0.0.1:9876 -g 消费组，查看每个队列的 diff（堆积）与上次消费时间；
- **消费 TPS / RT**：`DefaultMQPushConsumerImpl.getConsumerStatsManager()` 上报（incPullRT / incPullTPS 等）；
- **broker 端**：拉取 QPS、长轮询挂起数、消息堆积、PULL_MESSAGE 处理耗时；
- **客户端线程状态**：消费线程池活跃线程数、队列长度、ProcessQueue 缓存条数与大小、是否频繁出现流控日志。

### 6.4 一个典型陷阱

**消费线程池打满 + 流控**：消费变慢 → ProcessQueue 缓存超过阈值 → 拉取被延迟 50ms → 消费吞吐进一步下降，看起来像"卡住"。如果业务处理确实慢，**加消费线程 / 用批量消费 / 优化业务**，而不是调大阈值让内存爆。consumeThreadMax 和 consumeMessageBatchMaxSize 是更直接的吞吐手段；调大 pullThresholdForQueue/pullThresholdSizeForQueue 只是延后流控触发，代价是内存峰值上升和故障时恢复更慢。

另一个陷阱是**长轮询挂起后客户端断连**：broker 挂起请求持有 Channel，有新消息或超时唤醒时如果写响应失败，只记录日志并释放，不会阻塞其他请求；客户端重连后会用自己的 nextOffset 重新拉取，不会丢消息，但断连期间消费延迟会上升。排查"消费停滞"时要先区分是客户端没发拉请求、broker 挂起未唤醒，还是消费线程卡在业务里。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："RocketMQ 的 Push 消费者是怎么实现的"

**及格**：
> Push 消费者其实是拉模式：后台线程去 broker 拉消息，拉到后交给消费线程池执行 listener；没有消息时用长轮询挂起。

**良好**：
> 1. DefaultMQPushConsumer 注册 MessageListener，启动 PullMessageService 循环取 PullRequest → pullMessage()
> 2. 异步拉取（`PullAPIWrapper.pullKernelImpl`，PULL_MESSAGE 请求码 11），sysFlag 带 suspend 标志，broker 端最多挂起 15 秒（BROKER_SUSPEND_MAX_TIME_MILLIS）
> 3. broker 端 DefaultPullMessageResultHandler 在 PULL_NOT_FOUND 时调 PullRequestHoldService.suspendPullRequest 挂起并 return null；有新消息（notifyMessageArriving）或超时（executeRequestWhenWakeup）再响应
> 4. 客户端回调把消息放进 ProcessQueue，提交消费线程池；并发消费默认 20 线程、批量 1、一次拉 32 条
> 5. 流控：pullThresholdForQueue=1000、pullThresholdSizeForQueue=100 MB、consumeConcurrentlyMaxSpan=2000，超了延迟拉起

**优秀**：
> 补充：
> - 拉取是异步的（CommunicationMode.ASYNC + PullCallback），否则长轮询会阻塞拉取线程
> - 回调里 FOUND 后立刻 executePullRequestImmediately 再拉（流水线）；pullInterval 可控制间隔
> - 四个 PullStatus：FOUND / NO_NEW_MSG / NO_MATCHED_MSG / OFFSET_ILLEGAL；OFFSET_ILLEGAL 会 setDropped(true) 并触发 rebalance
> - PullRequestHoldService 每 5 秒兜底扫一次 pullRequestTable（checkHoldRequest）
> - 长轮询开关在 BrokerConfig.longPollingEnable（默认 true）；关闭后退化成短轮询 1s
> - 消费线程池拒绝时 submitConsumeRequestLater 延迟重投，不丢消息但会加剧缓存堆积，最终反压拉取

### 7.2 追问："长轮询和短轮询有什么区别"

> - **短轮询**：没消息也立刻返回，客户端立刻再拉 → 空转、QPS 高
> - **长轮询**：没消息时 broker 把请求挂起（默认最多 15s），有新消息立刻唤醒返回 → 低延迟 + 低 QPS
> - 实现：PullRequest 挂到 PullRequestHoldService 的 pullRequestTable（key=topic@queueId），ManyPullRequest 存同一队列的多个请求；超时与每 5 秒扫描兜底

### 7.3 追问："消费积压（lag）怎么排查"

> 1. mqadmin consumerProgress 看每个队列的 diff；
> 2. 看消费者线程数、消费耗时、是否频繁 rebalance；
> 3. 看日志有没有 do flow control（缓存超阈值）或 not locked in broker（顺序消费）；
> 4. 看 broker 端是否 PULL_NOT_FOUND 挂起（正常）；拉消息是否慢（网络/磁盘）；
> 5. 业务处理本身慢是最常见原因——加消费线程/批量/优化逻辑。

### 7.4 追问："和 Kafka 的 poll 有什么区别"

> Kafka 的 poll() 是业务线程直接拉，天然异步批量；RocketMQ 的 Push 是框架替你拉，业务只写 listener。两者本质都是"客户端拉"，但 RocketMQ 还多了长轮询挂起、服务端过滤、ProcessQueue 缓存与流控。

### 7.5 追问："长轮询挂起期间客户端断了怎么办"

> broker 挂起的是 PullRequest（持有 Channel 和原始 RemotingCommand）。连接断开后：
> - 期间若有消息到达，executeRequestWhenWakeup 会重新处理并尝试 writeResponse，写失败只记日志；
> - 挂起请求最终会因超时被唤醒，同样尝试写响应；
> - 客户端重连后会重新发起拉取（offset 还是它记住的 nextOffset），不会因此丢消息。
>
> **长轮询不改变语义**：消息是否被消费取决于 offset 提交（RQ5/RQ6），挂起只是延迟响应。

---

## 八、写在最后

RocketMQ 消费端第一层的三句话：

1. **Push 是假象**：后台 PullMessageService 一直在拉；业务只写 listener，拉取节奏由框架控制；
2. **长轮询是精髓**：没消息就挂起，新消息或超时再唤醒；挂起靠表而不是占线程，15 秒/30 秒/5 秒三个数字构成完整时序；
3. **流控在拉侧**：ProcessQueue 缓存超阈值就不拉了，消费线程池才是吞吐瓶颈；消费慢最终会沿着缓存、阈值、延迟反压回拉取。

下一篇（RQ5）继续往下：顺序消费、重试队列 %RETRY%、死信队列 %DLQ%——为什么消费失败的消息会跑到别的 Topic 里。

---

*本文源码引用自 Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0）的 `DefaultMQPushConsumerImpl.java`、PullMessageService.java、PullRequest.java、ProcessQueue.java、PullAPIWrapper.java、ConsumeMessageConcurrentlyService.java、DefaultMQPushConsumer.java、PullRequestHoldService.java、DefaultPullMessageResultHandler.java、BrokerConfig.java、RequestCode.java。函数名以该版本为准。*
