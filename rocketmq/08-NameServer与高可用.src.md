# RocketMQ 源码深挖 ⑧/9 · NameServer 与高可用：为什么不需要 ZK

**Kafka 早期靠 ZooKeeper 选 Controller、存元数据，后来又自己实现了 Raft（KRaft）；RocketMQ 却只用一个"无状态的路由登记处" NameServer。它不做选主、不做数据同步、甚至不持久化路由——为什么这样就够了？因为 RocketMQ 的路由可以从 Broker 重新注册出来，真正的高可用交给了 Broker 主从。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第八篇（核心篇）。RQ7 讲延迟消息；本篇讲**路由与高可用**：NameServer 的路由表、Broker 注册与心跳剔除、Broker 主从复制与切换、以及 5.x 的 DLedger / Controller 模式。
>
> **源码版本**：Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0），涉及 namesrv/.../NamesrvController.java、namesrv/.../routeinfo/RouteInfoManager.java、routeinfo/BrokerHousekeepingService.java、processor/DefaultRequestProcessor.java、common/.../namesrv/NamesrvConfig.java、common/.../BrokerConfig.java、broker/.../BrokerController.java、broker/.../out/BrokerOuterAPI.java、broker/.../slave/SlaveSynchronize.java、store/.../ha/DefaultHAService.java、store/.../config/MessageStoreConfig.java、store/.../config/BrokerRole.java、remoting/.../route/BrokerData.java。

---

## 一、先说人话：NameServer 是什么

NameServer 是 RocketMQ 的**路由注册中心**，但它和 ZooKeeper 完全不是一个定位：

| 能力 | ZooKeeper | RocketMQ NameServer |
|---|---|---|
| 选主 | 支持（临时节点 / ZAB） | **不支持** |
| 强一致 | CP | **AP 倾向**（各节点独立、不互相同步） |
| 元数据持久化 | 持久 | **在内存**（重启后由 Broker 重新注册恢复） |
| 路由查询 | 客户端 watch | 客户端**定时拉取**（默认 30s）+ 按需拉取 |
| 存储的数据 | 集群元数据 / 配置 | topic→queue、broker 地址、存活信息 |

NameServer 里只有**五张内存表**：

```java
// namesrv/.../routeinfo/RouteInfoManager.java
private final static long DEFAULT_BROKER_CHANNEL_EXPIRED_TIME = 1000 * 60 * 2; // 2 分钟

private final Map<String/* topic */, Map<String, QueueData>> topicQueueTable;
private final Map<String/* brokerName */, BrokerData> brokerAddrTable;
private final Map<String/* clusterName */, Set<String/* brokerName */>> clusterAddrTable;
private final Map<BrokerAddrInfo/* brokerAddr */, BrokerLiveInfo> brokerLiveTable;
private final Map<BrokerAddrInfo/* brokerAddr */, List<String>/* Filter Server */> filterServerTable;
```

- **topicQueueTable**：topic → 各 broker 的读/写队列数（路由的核心）；
- **brokerAddrTable**：brokerName → BrokerData（含 brokerId → 地址映射，master 是 0）；
- **clusterAddrTable**：clusterName → brokerName 集合；
- **brokerLiveTable**：broker 地址 → 存活信息（心跳时间、channel、haServerAddr）；
- **filterServerTable**：过滤服务器列表。

这五张表全是内存里的并发 Map，加一把全局读写锁（`lock.readLock()` / writeLock()）保护。**NameServer 不写磁盘、不做快照、不在节点之间同步**——它重启后是一张白纸，等着 Broker 重新注册。这一点决定了它整个设计的边界：NameServer 不是"权威元数据库"，而是"当前路由的缓存视图"。

---

## 二、背景：为什么"无状态"反而够用

RocketMQ 把"元数据一致性"的难题拆成了两个更简单的问题：

1. **路由是派生数据**：路由（topic→queue、broker 地址）可以由 Broker **重新注册**得到。NameServer 宕机重启后不需要恢复任何数据，等 Broker 下一个 30 秒周期重新注册即可；客户端本地也缓存了路由，30 秒刷新窗口内不受影响。
2. **高可用是 Broker 自己的事**：数据副本、主从同步由 Broker 的 HA 服务（DefaultHAService）负责，NameServer 只负责"记地址"。`brokerId=0` 是 master，slave 用独立进程订阅 master 的 CommitLog；主挂了，客户端/运维如何切换是 Broker 侧（DLedger / Controller）或者人工的问题，与 NameServer 无关。

所以 NameServer 不需要选主、不需要 Raft/ZAB、多个 NameServer 节点之间也**不需要同步**——Broker 会向**所有** NameServer 注册，客户端从任意一个 NameServer 拉路由。Broker 挂了，NameServer 负责把它从路由里删掉；NameServer 挂了，Broker 仍然在写数据，只是路由查询和变更感知受影响。

**代价**：

- 路由有延迟（客户端缓存 + 30s 刷新），新增 Topic、扩队列、Broker 上下线，客户端可能先失败一次再刷新；
- NameServer 本身不做 Broker 的自动选主——自动切换要靠 DLedger 或 5.x 的 Controller 模式；
- 多 NameServer 之间不互相同步，理论上某个节点可能短暂落后（Broker 漏了一次注册、或注册请求网络失败），客户端从不同节点拉到的路由可能略有差异。

理解了"路由可重建、副本在 Broker"这两条，后面所有源码细节都是在为这两个前提服务。

---

## 三、核心数据结构与默认值

![NameServer 与高可用](08-NameServer与高可用-figs/fig1-namesrv.png)

### 3.1 存活信息：BrokerLiveInfo

注册时 NameServer 会把 broker 的存活信息放进 brokerLiveTable：

```java
// RouteInfoManager.java
class BrokerLiveInfo {
    private long lastUpdateTimestamp;
    private long heartbeatTimeoutMillis;
    private DataVersion dataVersion;
    private Channel channel;
    private String haServerAddr;
    ...
}
```

registerBroker 写入时创建 `new BrokerLiveInfo(System.currentTimeMillis(), timeoutMillis == null ? DEFAULT_BROKER_CHANNEL_EXPIRED_TIME : timeoutMillis, dataVersion, channel, haServerAddr)`。其中：

- lastUpdateTimestamp：最近一次注册/心跳的时间；
- heartbeatTimeoutMillis：存活超时，默认 2 分钟；
- dataVersion：该 broker 的 Topic 配置版本，用于判断是否需要更新路由；
- channel：Netty 连接，连接断开会立即触发剔除；
- haServerAddr：broker 的 HA 服务地址，slave 注册时需要用。

**"存活"是怎么判定的**：lastUpdateTimestamp + heartbeatTimeoutMillis 是否小于当前时间。过期即认为 Broker 挂了，NameServer 会关闭 channel 并从表里删掉它。brokerAddrTable 里同一 brokerName 下按 brokerId 存地址，同一个 IP:PORT 只允许保留一个 brokerId——注册时 removeIf 会把"同地址但 brokerId 不同"的旧记录清掉，这也是主从切换后地址复用的清理逻辑。

### 3.2 关键默认值

| 配置 | 默认值 | 来源 |
|---|---|---|
| scanNotActiveBrokerInterval | 5s | NamesrvConfig |
| DEFAULT_BROKER_CHANNEL_EXPIRED_TIME | 2 分钟 | RouteInfoManager |
| registerNameServerPeriod | 30s | BrokerConfig（注册周期，封顶 60s） |
| haListenPort | 10912 | MessageStoreConfig |
| brokerRole | ASYNC_MASTER | MessageStoreConfig |
| enableDLegerCommitLog | false | MessageStoreConfig |
| slaveReadEnable | false | BrokerConfig |
| enableSlaveActingMaster | false | BrokerConfig |
| enableControllerMode | false | BrokerConfig |
| clientRequestThreadPoolNums / defaultThreadPoolNums | 8 / 16 | NamesrvConfig |

BrokerRole 只有三个值：

```java
// store/.../config/BrokerRole.java
public enum BrokerRole {
    ASYNC_MASTER,
    SYNC_MASTER,
    SLAVE;
}
```

**brokerId = 0 是 master**（MixAll.MASTER_ID），大于 0 是 slave。角色和 brokerId 是两个独立配置：BrokerRole 决定复制行为（主等待副本的程度），brokerId 决定身份与地址表里的位置。经典主从模式下，slave 可以只读（是否允许消费者从 slave 读由 slaveReadEnable 控制，默认 false，即不允许）。

### 3.3 相关请求码

| 请求 | 请求码 | 用途 |
|---|---|---|
| REGISTER_BROKER | 103 | Broker 注册 |
| UNREGISTER_BROKER | 104 | Broker 注销 |
| GET_ROUTEINFO_BY_TOPIC | 105 | 客户端查主题路由 |
| BROKER_HEARTBEAT | 904 | 5.x broker 心跳 |
| CONTROLLER_REGISTER_BROKER | 1003 | Controller 模式注册 |

---

## 四、关键流程

### 4.1 注册：Broker 向所有 NameServer 注册

Broker 启动后，BrokerController 启动时会注册一次，之后按周期刷新。启动逻辑里，如果没开 DLedger、也没有开启主从复制特殊模式，会在 changeSpecialServiceStatus 后调用 registerBrokerAll(true, false, true)；同时 scheduledExecutorService.scheduleAtFixedRate 周期执行 registerBrokerAll(true, false, brokerConfig.isForceRegister())。初始延迟约 10 秒，周期取 registerNameServerPeriod（默认 30000ms）并限制在 10s～60s 之间。

BrokerOuterAPI.registerBrokerAll 会遍历**所有可用的 NameServer**逐个发送注册请求（oneway 或 sync，取决于调用参数），请求头 RegisterBrokerRequestHeader 带：brokerAddr、brokerId、brokerName、clusterName、haServerAddr、enableActingMaster 等；请求体还带 TopicConfigSerializeWrapper（该 broker 的 Topic 配置和 DataVersion）与过滤服务器列表。**这就是为什么"注册本身就是心跳"**：每个周期都发，brokerLiveTable 的 lastUpdateTimestamp 不断刷新。

NameServer 端 DefaultRequestProcessor 解出 RegisterBrokerRequestHeader 和 RegisterBrokerBody，调用 `RouteInfoManager.registerBroker(...)`。核心写表逻辑：

```java
// RouteInfoManager.java（registerBroker 节选）
this.lock.writeLock().lockInterruptibly();

// 1) clusterAddrTable
Set<String> brokerNames = ConcurrentHashMapUtils.computeIfAbsent(this.clusterAddrTable, clusterName, k -> new HashSet<>());
brokerNames.add(brokerName);

// 2) brokerAddrTable（brokerId → addr，master 是 0）
BrokerData brokerData = this.brokerAddrTable.get(brokerName);
if (null == brokerData) {
    brokerData = new BrokerData(clusterName, brokerName, new HashMap<>());
    this.brokerAddrTable.put(brokerName, brokerData);
}
brokerAddrsMap.entrySet().removeIf(item -> null != brokerAddr && brokerAddr.equals(item.getValue()) && brokerId != item.getKey());
...
brokerAddrsMap.put(brokerId, brokerAddr);

// 3) topicQueueTable（master 或 prime slave 才更新）
if (null != topicConfigWrapper && (isMaster || isPrimeSlave)) {
    ...
    this.createAndUpdateQueueData(brokerName, topicConfig);
}

// 4) brokerLiveTable
BrokerLiveInfo prevBrokerLiveInfo = this.brokerLiveTable.put(brokerAddrInfo,
    new BrokerLiveInfo(System.currentTimeMillis(), timeoutMillis == null ? DEFAULT_BROKER_CHANNEL_EXPIRED_TIME : timeoutMillis,
        topicConfigWrapper == null ? new DataVersion() : topicConfigWrapper.getDataVersion(), channel, haServerAddr));

// 5) filterServerTable
if (filterServerList != null) { ... }

// slave 注册时，返回 master 地址和 haServerAddr 给 slave
if (MixAll.MASTER_ID != brokerId) {
    String masterAddr = brokerData.getBrokerAddrs().get(MixAll.MASTER_ID);
    if (masterAddr != null) {
        BrokerLiveInfo masterLiveInfo = this.brokerLiveTable.get(new BrokerAddrInfo(clusterName, masterAddr));
        if (masterLiveInfo != null) {
            result.setHaServerAddr(masterLiveInfo.getHaServerAddr());
            result.setMasterAddr(masterAddr);
        }
    }
}
```

**几个关键细节**：

- **slave 注册也会更新 brokerAddrTable**（brokerId > 0），但**只有 master 或 prime slave 才更新 topic 路由**（createAndUpdateQueueData）。这样可以避免从节点用自己可能落后的 Topic 配置覆盖路由。
- **slave 注册会拿到 masterAddr 和 haServerAddr**：RegisterBrokerResult 返回给 slave 后，slave 用它建立 HA 连接（SlaveSynchronize 设 master 地址、messageStore.updateHaMasterAddress 更新 HA 地址）。
- **路由更新是"覆盖式"的**：每次注册带完整 TopicConfigSerializeWrapper，NameServer 按它重建该 broker 的 QueueData；DataVersion 用于减少无变化时的更新。
- **同一 IP:PORT 的旧 brokerId 会被清理**：removeIf 删除"地址相同但 brokerId 不同"的旧记录，避免 master/slave 切换后地址表里残留旧身份。

主从切换后，新 master 仍然通过同样的注册流程进入 NameServer；客户端靠路由刷新感知。**NameServer 不判断"谁是 master"**，它只记录 Broker 上报的 brokerId 与 BrokerRole 相关信息；brokerId 变化意味着地址表里的身份变了，NameServer 跟着更新。

### 4.2 心跳与剔除：连接 + 定时扫描

RocketMQ 的"心跳"有三条路径：

**① 注册本身就是心跳**：每 30s registerBrokerAll 更新 brokerLiveTable 的 lastUpdateTimestamp，覆盖所有 NameServer。

**② BROKER_HEARTBEAT 请求（5.x）**：在 enableSlaveActingMaster 或 enableControllerMode 时，Broker 额外定时发 BROKER_HEARTBEAT（brokerHeartbeatInterval 默认 1000ms）。NameServer 端的 DefaultRequestProcessor.brokerHeartbeat 调用 routeInfoManager.updateBrokerInfoUpdateTimestamp(clusterName, brokerAddr)，只刷新存活时间，不重传 Topic 配置。它比 30s 的注册更密，用于 Controller/Acting Master 场景下快速感知存活。

**③ 连接关闭立即剔除**：

```java
// namesrv/.../routeinfo/BrokerHousekeepingService.java
@Override
public void onChannelClose(String remoteAddr, Channel channel) {
    this.namesrvController.getRouteInfoManager().onChannelDestroy(channel);
}

@Override
public void onChannelException(String remoteAddr, Channel channel) {
    this.namesrvController.getRouteInfoManager().onChannelDestroy(channel);
}

@Override
public void onChannelIdle(String remoteAddr, Channel channel) {
    this.namesrvController.getRouteInfoManager().onChannelDestroy(channel);
}
```

通道断开、异常、空闲都会回调 onChannelDestroy(channel)。NameServer 通过 channel 反查 broker 地址，从 brokerLiveTable、filterServerTable 删掉，再从 brokerAddrTable 移除该地址；如果这个 broker 删除后 brokerData 空了，还会清理 clusterAddrTable；如果它是该 broker 的最后一个实例，则把 topic 路由里的相关条目一起清理，避免客户端一直路由到死地址。

**④ 定期扫描超时**：

```java
// RouteInfoManager.java
public void scanNotActiveBroker() {
    try {
        log.info("start scanNotActiveBroker");
        for (Entry<BrokerAddrInfo, BrokerLiveInfo> next : this.brokerLiveTable.entrySet()) {
            long last = next.getValue().getLastUpdateTimestamp();
            long timeoutMillis = next.getValue().getHeartbeatTimeoutMillis();
            if ((last + timeoutMillis) < System.currentTimeMillis()) {
                RemotingHelper.closeChannel(next.getValue().getChannel());
                log.warn("The broker channel expired, {} {}ms", next.getKey(), timeoutMillis);
                this.onChannelDestroy(next.getKey());
            }
        }
    } catch (Exception e) {
        log.error("scanNotActiveBroker exception", e);
    }
}
```

NamesrvController.startScheduleService 里用 scheduleAtFixedRate(scanNotActiveBroker, 5, scanNotActiveBrokerInterval, MILLISECONDS) 启动：**每 5 秒扫一次，默认 2 分钟没心跳就剔除**。这条路径是连接仍保持但 Broker 进程卡死/网络半开时的兜底：通道还在，onChannelClose 不会触发，只能靠超时扫描。

**为什么是 2 分钟**？这是可用性与误判之间的折中：Broker 每 30 秒注册一次，2 分钟允许连续漏掉 4 次注册仍不判死；太短会因为网络抖动误删路由，太长会让客户端在 Broker 真的挂掉后仍然转发一段时间的失败请求。scanNotActiveBrokerInterval=5s 决定发现延迟的精度：最坏情况是"超时 2 分钟 + 最多 5 秒扫描间隔"才剔除。

![注册、路由查询与失效剔除](08-NameServer与高可用-figs/fig2-register-flow.png)

### 4.3 路由查询：客户端拉

NameServer 的 pickupTopicRouteData(topic) 是路由查询的入口：

```java
// RouteInfoManager.java
public TopicRouteData pickupTopicRouteData(final String topic) {
    TopicRouteData topicRouteData = new TopicRouteData();
    ...
    this.lock.readLock().lockInterruptibly();
    Map<String, QueueData> queueDataMap = this.topicQueueTable.get(topic);
    if (queueDataMap != null) {
        topicRouteData.setQueueDatas(new ArrayList<>(queueDataMap.values()));
        ...
        for (String brokerName : brokerNameSet) {
            BrokerData brokerData = this.brokerAddrTable.get(brokerName);
            if (null == brokerData) { continue; }
            BrokerData brokerDataClone = new BrokerData(brokerData);
            brokerDataList.add(brokerDataClone);
            ...
        }
    }
    ...
}
```

它用读锁并发查询 topicQueueTable 拿到各 broker 的 QueueData，再按 brokerName 从 brokerAddrTable 取 BrokerData 副本（new BrokerData(brokerData) 防止外部修改），带上 filterServerTable 组装成 TopicRouteData。返回的是**一份快照**：NameServer 在读锁期间保证内部结构一致，但返回给客户端之后路由可能继续变化。

客户端 MQClientInstance 每 30s 拉一次路由（pollNameServerInterval，RQ3 讲过），发送时发现缺失也会按需拉 GET_ROUTEINFO_BY_TOPIC（请求码 105）。**路由有缓存，所以 NameServer 挂了也不影响已有路由的短暂使用**——只是集群变化（新 broker/topic、broker 下线）感知变慢。客户端还有故障规避与重试（RQ3），路由过期期间某个 broker 地址失效，会通过失败重试验证并触发刷新。

### 4.4 Broker 主从与高可用

**角色配置**：brokerRole 决定复制策略，brokerId=0 是 master，>0 是 slave；默认 brokerRole=ASYNC_MASTER、haListenPort=10912、haMasterAddress 由 slave 配置或注册时返回。ASYNC_MASTER 主写成功即返回（不等 slave），SYNC_MASTER 等 slave 确认（由 GroupTransferService 完成），SLAVE 只读、从 master 拉 CommitLog。**注意一个容易误解的点**：inSyncReplicas 把 master 自己也算作一个副本，默认 1 时 SYNC_MASTER 只等"master 自己"就返回 PUT_OK，要真正等一个 slave 同步需要把 inSyncReplicas 配到 ≥2。

**HA 服务（DefaultHAService）**：

```java
// store/.../ha/DefaultHAService.java（init 节选）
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

- **master**：AcceptSocketService 监听 haListenPort，接收 slave 的 HAConnection，push2SlaveMaxOffset 记录已同步到 slave 的最大偏移；
- **slave**：HAClient 连接 master 的 haServerAddr，拉取 CommitLog 并写入本地；
- GroupTransferService：SYNC_MASTER 的写入请求在这里等 slave 同步完成；
- isSlaveOK 判断 masterPutWhere - push2SlaveMaxOffset &lt; haMaxGapNotInSync，也就是主从差距是否在允许范围内。

**从节点元数据同步（SlaveSynchronize）**：slave 会定期从 master 拉 **Topic 配置、消费进度、延迟进度、订阅组配置、消息请求模式、定时指标**（timerWheelEnable 时）；调度上每 3 秒检查一次，但 syncAll 限频 60 秒（syncTimerCheckPoint 更频繁，约 3 秒）。这意味着 slave 不直接参与路由注册的 Topic 更新（前面说过 prime slave 才有例外），而是靠 SlaveSynchronize 把元数据保持与 master 接近；重启或主从切换后，这些配置可以快速恢复。

**master 挂了会怎样**：

- **经典主从模式（默认）**：slave 只读、**不会自动升主**；发送会失败，消费如果从 master 读也会失败（slaveReadEnable=false 时 slave 不提供读服务）。需要运维改配置/重启切换，或靠客户端重试与故障规避争取恢复时间；
- **DLedger 模式**（enableDLegerCommitLog=true）：CommitLog 走 Raft（DLedgerCommitLog），主挂后由 Raft 自动选举新主；
- **Controller 模式**（5.x，enableControllerMode=true）：独立的 Controller quorum（基于 Raft）管理 Broker 元数据与选主；Broker 通过 ReplicasManager 上报心跳、接收角色变更通知（NotifyBrokerRoleChanged），SyncStateSet 记录同步副本集合；Controller 选主后通知 Broker，NameServer 的路由注册/查询机制仍然保留；
- **Slave Acting Master**（enableSlaveActingMaster=true）：主挂时由最小 brokerId 的 slave 代理 master，NameServer 会把它的写权限去掉；适合不希望部署 Controller 但又想自动接管读写的场景；
- slaveReadEnable 默认 false：不允许消费者从 slave 读，开启要承担主从延迟带来的数据不一致风险。

![存活判定与高可用边界](08-NameServer与高可用-figs/fig3-ha-boundary.png)

### 4.5 一个"Broker 注册不上/路由没更新"的排查

1. 看 broker 配置：namesrvAddr 是否包含全部 NameServer、brokerClusterName/brokerName 是否拼错、brokerId 是否冲突（同一个 brokerName 下 0 是 master，其他为 slave）；
2. 看 broker 日志：registerBrokerAll 是否报错（网络、NameServer 地址不可达、版本/权限拒绝）；
3. 看 NameServer 日志：注册请求是否到达、scanNotActiveBroker 是否有大量过期剔除；
4. 用 mqadmin clusterList / topicRoute 看当前路由与预期是否一致；注意客户端有 30s 缓存，变更后需等待或触发重试；
5. 如果主从切换后路由仍是旧 master：检查 NameServer 的 brokerAddrTable 中旧 brokerId 是否被清理（注册时的 removeIf）、新 master 是否已重新注册、客户端是否已经刷新路由。

---

## 五、设计取舍

### 5.1 为什么不需要 ZK

| 维度 | ZK 模式（Kafka 旧架构） | RocketMQ NameServer |
|---|---|---|
| 协调能力 | 选 Controller、watch、临时节点 | 只存路由，不做协调 |
| 一致性 | CP（ZAB） | 各节点独立（AP 倾向） |
| 运维成本 | 多维护一套 ZK | 无状态，多实例即可 |
| 元数据持久化 | 需要 | 不需要（Broker 重新注册） |
| 故障恢复 | ZK 会话超时、选主 | Broker 重启后重新注册；客户端重拉路由 |

**本质原因**：RocketMQ 把"元数据"设计成**可重建的派生数据**（来自 Broker 注册），并且把"选主/数据一致性"放到了 Broker 侧的 HA 里。NameServer 只是一个可水平扩展的查询入口，**不需要共识**。这和 Kafka 把元数据做成 Raft 日志（KRaft）是两条相反的路线：Kafka 选择"元数据本身强一致"，RocketMQ 选择"元数据可重建、允许短暂不一致"。

### 5.2 代价：路由的"最终一致"

- 客户端路由有最长 30s 的延迟（pollNameServerInterval）；发送失败时靠按需拉取 + 重试兜底；
- NameServer 节点之间不互相同步，客户端可能从不同节点看到略不同的路由（Broker 会向所有节点注册，但某个节点漏注册的窗口内视图不同）；
- Broker 注册失败（网络分区）时，客户端会暂时认为它挂了——反之亦然，最长 2 分钟超时；网络分区恢复后靠下一个周期注册恢复；
- NameServer 重启后路由为空，Broker 需要等下一个注册周期（最长 30s）才恢复路由，这期间新客户端拿不到路由，但已有客户端还有本地缓存；
- 没有 watch 推送，路由变更不能立即通知客户端，实时性弱于 ZK。

### 5.3 主从复制的取舍

- **ASYNC_MASTER（默认）**：写延迟低，但主挂了可能丢少量未同步数据；靠 slave 追平后接管；
- **SYNC_MASTER**：等 slave 确认，可靠但延迟高（等 GroupTransferService）；且 inSyncReplicas 默认 1 包含 master 本身，要真正等 slave 需配 ≥2，否则只是心理上的"同步"；
- **经典主从没有自动切换**：这是和高可用要求之间的缺口——所以有了 DLedger（Raft 版 CommitLog）和 5.x Controller 模式；
- **读从节点**：`slaveReadEnable=false` 默认关闭；打开后可以把读压力分到 slave，但可能读到落后的数据，消费进度和重复消费语义都会受影响，要谨慎评估。

### 5.4 与 Kafka 的对比

| 维度 | Kafka 早期 | Kafka KRaft（3.3+） | RocketMQ |
|---|---|---|---|
| 元数据/协调 | ZooKeeper | 自带的 Raft 元数据日志 | NameServer（无状态）+ Broker 注册 |
| 选主 | Controller 由 ZK 选 | Raft leader | 经典模式靠人工/DLedger/Controller；Controller 模式 Raft |
| 元数据存储 | ZK 节点 | __cluster_metadata 日志 | 内存（可重建） |
| 扩展性 | ZK 是瓶颈 | 日志复制 | NameServer 水平扩展 |

**Kafka 走的是"把元数据变成一条 Raft 日志"的路线（K8 讲过）；RocketMQ 走的是"元数据是可重建缓存"的路线。** 两条路各有关注点：Kafka 强调元数据强一致与控制器高可用，RocketMQ 强调路由层简单无状态与运维轻量。

---

## 六、生产视角

### 6.1 部署要点

- **Broker 配置**：brokerClusterName（集群名，所有 broker 要一致）、brokerName（主从组名，同组一致）、brokerId（0 为 master，>0 为 slave）、namesrvAddr（配全部 NameServer，分号分隔）、brokerRole（ASYNC_MASTER / SYNC_MASTER / SLAVE）、listenPort（默认 10911）、haListenPort（默认 10912）。
- **NameServer 多实例**：因为节点之间不通信，多起几个即可（至少 2 个），Broker 会向全部注册、客户端会轮询选择；不需要给 NameServer 配持久化路径，它的数据本来就在内存里。
- **brokerId 不要冲突**：同一 brokerName 下只能有一个 0（master）；slave 的 brokerId 用 >0 且互不相同；同一 IP:PORT 上换身份时要注意 removeIf 清理旧记录的逻辑。
- **注册周期**：registerNameServerPeriod 默认 30s；默认扫描周期和超时不要随意调太小，否则容易误判。

### 6.2 常用命令与排查

| 目的 | 命令 |
|---|---|
| 查集群 | mqadmin clusterList -n 127.0.0.1:9876 |
| 查 Topic 路由 | mqadmin topicRoute -n 127.0.0.1:9876 -t MyTopic |
| 查 Broker 状态 | mqadmin brokerStatus -n 127.0.0.1:9876 -b 127.0.0.1:10911 |

### 6.3 常见问题

| 现象 | 原因 | 排查 |
|---|---|---|
| Broker 注册不上 | NameServer 地址不通 / clusterName、brokerName 配错 | broker 日志 registerBrokerAll、NameServer 日志 |
| 客户端拿不到路由 | 还没注册 / 路由缓存过期 | 等 30s、mqadmin topicRoute |
| 主挂了发送/消费失败 | 经典模式没有自动切换 | 看 mqadmin clusterList 里 master 是否还在；用 DLedger/Controller 或手动切换 |
| slave 数据落后 | HA 同步慢 / 网络 | haMaxGapNotInSync、connectionCount、push2SlaveMaxOffset |
| 路由里 master 地址不对 | 同一 IP:PORT 上 brokerId 变更（切换） | 检查 registerBroker 的 removeIf 逻辑；重启后重新注册 |
| 消费者读不到 slave 的数据 | slaveReadEnable 默认 false | 需要显式开启（还要注意读一致性的代价） |
| 主从元数据不一致 | SlaveSynchronize 滞后 / 限频 | 看同步日志、配置（syncAll 限频 60s） |
| 切换后旧 master 又被注册回来 | 旧进程未停 / 网络分区恢复 | 先确认旧 master 进程已停止，再重置配置 |

### 6.4 Controller 模式（5.x）

enableControllerMode=true 时，部署上多一组 Controller（通常 3 节点 quorum）：controllerAddr 指向它们，controllerHeartBeatTimeoutMills 控制 Broker 与 Controller 的心跳超时。Broker 通过 ReplicasManager 向 Controller 注册并心跳（brokerHeartbeatInterval 默认 1s）；Controller 负责选主、维护 SyncStateSet（同步副本集合）、通知 Broker 角色变更（NotifyBrokerRoleChanged）。**NameServer 仍负责路由查询**：Broker 的注册/路由发现机制没有消失，Controller 管的是"谁是 master"以及副本集合；这是把"元数据协调"与"路由登记"分给两个组件，各自简单。

### 6.5 监控

- NameServer：进程存活、brokerLiveTable 大小、scanNotActiveBroker 日志、请求线程池水位（clientRequestThreadPoolNums=8 / defaultThreadPoolNums=16）；
- Broker：registerBrokerAll 是否成功、`DefaultHAService.connectionCount`（slave 数）、push2SlaveMaxOffset 与主写入 offset 的差距、SlaveSynchronize 失败日志；
- 路由：mqadmin clusterList / topicRoute 的输出与预期是否一致；客户端是否有 NO_PERMISSION / No route info 报错；
- 主从：haMaxGapNotInSync 是否频繁触发、inSyncReplicas 配置是否与预期一致、enableControllerMode 下 Controller 是否出现 leader 切换。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："RocketMQ 为什么不需要 ZooKeeper"

**及格**：
> RocketMQ 的 NameServer 只存路由信息，不做选主；Broker 会注册到所有 NameServer，所以不需要 ZK 那种一致性协调组件。

**良好**：
> 1. **NameServer 无状态**：路由存在内存的五张表里，Broker 重新注册即可恢复；不需要持久化
> 2. **不做协同**：不选主、不做分布式锁、节点间不互相同步，客户端定时拉取（30s）
> 3. **高可用在 Broker**：主从复制由 DefaultHAService 负责；需要自动选主时用 DLedger/Controller
> 4. **故障剔除**：registerBrokerAll 周期注册 + BrokerHousekeepingService 断连即删 + scanNotActiveBroker 每 5s 扫描（默认 2 分钟超时）
>
> 和 ZK 的对比：ZK 是 CP、有 watch/临时节点，适合做协调；NameServer 是 AP、只做路由发现，简单可扩展。

**优秀**：
> 补充：
> - RouteInfoManager 五张表：topicQueueTable / brokerAddrTable / clusterAddrTable / brokerLiveTable / filterServerTable
> - registerBroker 时 slave 注册返回 masterAddr 和 haServerAddr（RegisterBrokerResult），slave 用 SlaveSynchronize 同步 Topic/offset/订阅组等
> - brokerId=0 是 master；同一 IP:PORT 只能有一条记录（removeIf 清理旧 brokerId）
> - DefaultHAService：master 用 AcceptSocketService 接受 slave 的 HAConnection，slave 用 HAClient；push2SlaveMaxOffset 记录同步进度
> - brokerHeartbeat 请求（5.x）只更新 lastUpdateTimestamp；enableSlaveActingMaster / enableControllerMode 时会定时发
> - inSyncReplicas 默认 1 包含 master，SYNC_MASTER 要等一个 slave 需要配置 ≥2

### 7.2 追问："NameServer 多实例之间数据会不一致吗"

> 会，而且设计上就是**允许的**：NameServer 节点之间不互相同步，每个节点只记录注册到它的 Broker。Broker 会向**所有** NameServer 注册（registerBrokerAll 遍历可用 nodes），所以正常情况下每个节点最终都会有一致的路由；如果某个节点漏掉一次注册，它会在下一个 30s 周期被补上，或者在 2 分钟超时后被剔除。客户端从任意节点拉到的路由可能短暂不一致——所以有重试、故障规避、本地缓存这些兜底。

### 7.3 追问："NameServer 挂了会怎样"

> **客户端已缓存的路由还能用**（30s 刷新周期内不受影响）；NameServer 多实例部署时，Broker 会向所有节点注册，客户端也可切换。**新 Broker 注册不上、路由变化感知变慢**——等 NameServer 恢复后 Broker 会重新注册。NameServer 本身不存持久化数据，重启后靠 Broker 注册重建。

### 7.4 追问："Broker 挂了怎么发现"

> 1. 连接断开：`BrokerHousekeepingService.onChannelClose` → onChannelDestroy → unRegisterBroker 立即删除
> 2. 没断开但无心跳：scanNotActiveBroker 每 5s 扫，lastUpdateTimestamp + heartbeatTimeoutMillis（默认 2 分钟）过期即删除
> 3. 客户端侧：发送/拉取失败后重试 + MQFaultStrategy 故障规避（RQ3）

### 7.5 追问："RocketMQ 怎么做到主从切换"

> **经典模式默认没有自动切换**：slave 只读，master 挂了要人工切换（或依赖客户端重试/逃逸）。**DLedger 模式**用 Raft 处理 CommitLog，主挂自动选主；**Controller 模式**（5.x）用独立的 Controller quorum 选主并通知 Broker（ReplicasManager）；**Slave Acting Master** 让最小 brokerId 的 slave 代理 master（NameServer 去掉它的写权限）。另外 brokerRole 的 SYNC_MASTER 表示等 slave 确认后再返回（inSyncReplicas 包含 master，默认 1 时并不等额外副本），可靠性更高但性能更低。

---

## 八、写在最后

NameServer 的设计可以浓缩成一句话：

> **它不负责"一致"，只负责"登记"——路由是可重建的缓存，真正的可靠性在 Broker 的 HA 与客户端重试里。**

复习这一篇的几个数字：

| 数字 | 含义 |
|---|---|
| 30s | Broker 注册/刷新周期（registerNameServerPeriod） |
| 5s | NameServer 扫描不活跃 broker 的周期 |
| 2min | 默认心跳超时（BROKER_CHANNEL_EXPIRED_TIME） |
| 10912 | HA 监听端口（haListenPort） |
| brokerId=0 | master；>0 为 slave |
| 30/60s | slave 元数据同步（每 3s 检查；syncAll 限频 60s） |

下一篇：**RQ9 · Kafka vs RocketMQ：两种消息模型的源码级对比**——两套源码读完后的最终对照。

---

*本文源码引用自 Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0）的 `NamesrvController.java`、RouteInfoManager.java、BrokerHousekeepingService.java、DefaultRequestProcessor.java、NamesrvConfig.java、BrokerConfig.java、BrokerController.java、BrokerOuterAPI.java、SlaveSynchronize.java、DefaultHAService.java、MessageStoreConfig.java、BrokerRole.java、BrokerData.java。函数名以该版本为准。*
