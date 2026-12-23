# RocketMQ 源码深挖 ⑧/9 · NameServer 与高可用：为什么不需要 ZK

**Kafka 早期靠 ZooKeeper 选 Controller、存元数据，后来又自己实现了 Raft（KRaft）；RocketMQ 却只用一个"无状态的路由登记处" NameServer。它不做选主、不做数据同步、甚至不持久化路由——为什么这样就够了？因为 RocketMQ 的路由可以从 Broker 重新注册出来，真正的高可用交给了 Broker 主从。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 RocketMQ 子系列第八篇（核心篇）。RQ7 讲延迟消息；本篇讲**路由与高可用**：NameServer 的路由表、Broker 注册与心跳剔除、Broker 主从复制与切换、以及 5.x 的 DLedger / Controller 模式。
>
> **源码版本**：Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`），涉及 `namesrv/.../NamesrvController.java`、`namesrv/.../routeinfo/RouteInfoManager.java`、`routeinfo/BrokerHousekeepingService.java`、`processor/DefaultRequestProcessor.java`、`common/.../namesrv/NamesrvConfig.java`、`common/.../BrokerConfig.java`、`broker/.../BrokerController.java`、`broker/.../out/BrokerOuterAPI.java`、`broker/.../slave/SlaveSynchronize.java`、`store/.../ha/DefaultHAService.java`、`store/.../config/MessageStoreConfig.java`、`store/.../config/BrokerRole.java`、`remoting/.../route/BrokerData.java`。

---

## 一、先说人话：NameServer 是什么

NameServer 是 RocketMQ 的**路由注册中心**，但它和 ZooKeeper 完全不是一个定位：

| 能力 | ZooKeeper | RocketMQ NameServer |
|---|---|---|
| 选主 | 支持（临时节点 / ZAB） | **不支持** |
| 强一致 | CP | **AP 倾向**（各地图独立、不互相同步） |
| 元数据持久化 | 持久 | **在内存**（重启后由 Broker 重新注册恢复） |
| 路由查询 | 客户端 watch | 客户端**定时拉取**（默认 30s）+ 按需拉取 |
| 存储的数据 | 集群元数据 / 配置 | topic→queue、broker 地址、存活信息 |

NameServer 里只有**五张内存表**：

![代码 1](08-NameServer与高可用-figs/code-1.png)

- **topicQueueTable**：topic → 各 broker 的读/写队列数（路由的核心）
- **brokerAddrTable**：brokerName → `BrokerData`（含 brokerId → 地址映射，master 是 0）
- **clusterAddrTable**：clusterName → brokerName 集合
- **brokerLiveTable**：broker 地址 → 存活信息（心跳时间、channel、haServerAddr）
- **filterServerTable**：过滤服务器列表

---

## 二、背景：为什么"无状态"反而够用

RocketMQ 把"元数据一致性"的难题拆成了两个更简单的问题：

1. **路由 = 派生数据**：路由（topic→queue、broker 地址）可以由 Broker **重新注册**得到，NameServer 宕机重启后不需要恢复任何数据
2. **高可用 = Broker 自己的事**：数据副本、主从同步由 Broker 的 HA 服务（`DefaultHAService`）负责，NameServer 只负责"记地址"

所以 NameServer 不需要选主、不需要 Raft/ZAB、多个 NameServer 节点之间也**不需要同步**——Broker 会向**所有** NameServer 注册，客户端从任意一个 NameServer 拉路由。

**代价**：
- 路由有延迟（客户端缓存 + 30s 刷新）
- NameServer 本身不做 Broker 的自动选主——自动切换要靠 DLedger 或 5.x 的 Controller 模式

---

## 三、核心数据结构与默认值

![NameServer 与高可用](08-NameServer与高可用-figs/fig1-namesrv.png)

### 3.1 Broker 注册请求带什么

![代码 2](08-NameServer与高可用-figs/code-2.png)

**注册请求里带着整个 Topic 配置（`TopicConfigSerializeWrapper`）和 `DataVersion`**——NameServer 据此增量更新 `topicQueueTable`。

### 3.2 存活信息

![代码 3](08-NameServer与高可用-figs/code-3.png)
![代码 4](08-NameServer与高可用-figs/code-4.png)

**"存活"是怎么判定的**：`lastUpdateTimestamp` + `heartbeatTimeoutMillis`（默认 2 分钟），过期就认为 Broker 挂了。

### 3.3 关键默认值

![代码 5](08-NameServer与高可用-figs/code-5.png)
![代码 6](08-NameServer与高可用-figs/code-6.png)
![代码 7](08-NameServer与高可用-figs/code-7.png)

`BrokerRole` 只有三个值：`ASYNC_MASTER`、`SYNC_MASTER`、`SLAVE`。**brokerId = 0 是 master**（`MixAll.MASTER_ID`），>0 是 slave。

### 3.4 相关的请求码

![代码 8](08-NameServer与高可用-figs/code-8.png)

---

## 四、关键流程

### 4.1 注册：Broker 向所有 NameServer 注册

Broker 启动后，`BrokerController` 启动时会注册一次，之后按周期刷新：

![代码 9](08-NameServer与高可用-figs/code-9.png)

**默认周期 30s**（`registerNameServerPeriod = 30000`，封顶 60s），首次在 10s 后执行。

`BrokerOuterAPI.registerBrokerAll` 遍历**所有可用的 NameServer**逐个发送（oneway 或 sync）：

![代码 10](08-NameServer与高可用-figs/code-10.png)

### 4.2 NameServer 端：写入五张表

`RouteInfoManager.registerBroker`（写锁）：

![代码 11](08-NameServer与高可用-figs/code-11.png)

**几个细节**：

- **slave 注册也能更新 `brokerAddrTable`**（brokerId > 0），但只让 master / prime slave 更新 topic 路由
- 返回的 `masterAddr` 和 `haServerAddr` 被 slave 用来连主节点（`handleRegisterBrokerResult` → `slaveSynchronize.setMasterAddr` / `messageStore.updateHaMasterAddress`）
- 同一 brokerName 下，brokerId=0 是 master；**brokerId 变化意味 master/slave 切换**（`removeIf` 会删除同 IP:PORT 的旧记录）

### 4.3 心跳与剔除：通道 + 定时扫描

RocketMQ 的"心跳"有两条路径：

**① 注册本身就是心跳**：每 30s `registerBrokerAll` 会更新 `brokerLiveTable` 的 `lastUpdateTimestamp`。

**② `BROKER_HEARTBEAT` 请求（5.x）**：

![代码 12](08-NameServer与高可用-figs/code-12.png)

Broker 端的 `scheduleSendHeartbeat` 在 `enableSlaveActingMaster` / `enableControllerMode` 时开启（`brokerHeartbeatInterval` 默认 1000ms）。

**③ 连接关闭立即剔除**：

![代码 13](08-NameServer与高可用-figs/code-13.png)

通道断开/异常/空闲 → `onChannelDestroy(channel)` → 组装 `UnRegisterBrokerRequestHeader` → `unRegisterBroker`：删 `brokerLiveTable`、`filterServerTable`、`brokerAddrTable` 中的地址、必要时清理 topic 路由。

**④ 定期扫描超时**：

![代码 14](08-NameServer与高可用-figs/code-14.png)

![代码 15](08-NameServer与高可用-figs/code-15.png)

**每 5s 扫一次，默认 2 分钟没心跳就剔除**（`BROKER_CHANNEL_EXPIRED_TIME`）。这比 ZK 的会话超时机制更"粗"，但实现简单、不需要分布式共识。

### 4.4 路由查询：客户端拉

![代码 16](08-NameServer与高可用-figs/code-16.png)

客户端 `MQClientInstance` 每 30s 拉一次路由（`pollNameServerInterval`，RQ3 讲过），发送时发现缺失也会按需拉。**路由有缓存，所以 NameServer 挂了也不影响已有路由的短暂使用**——只是集群变化（新 broker/topic）感知变慢。

### 4.5 Broker 主从与高可用

**角色配置**：

![代码 17](08-NameServer与高可用-figs/code-17.png)
![代码 18](08-NameServer与高可用-figs/code-18.png)

- **brokerId = 0**：master，可读写
- **brokerId > 0**：slave，只读（从节点同步 CommitLog）
- **ASYNC_MASTER**：主写成功即返回，不等 slave
- **SYNC_MASTER**：等 slave 也写成功才返回——但 `inSyncReplicas` 把 master 自己算作 1 个，默认 `inSyncReplicas=1` 时 `handleHA` 直接返回 `PUT_OK`，要等 1 个 slave 需设为 2；具体由 `GroupCommitRequest`（`GroupTransferService`）等待
- **dl.eger / controller**：自动主从切换

**HA 服务（`DefaultHAService`）**：

![代码 19](08-NameServer与高可用-figs/code-19.png)

- **master**：`AcceptSocketService` 监听 `haListenPort`，接收 slave 的 `HAConnection`
- **slave**：`HAClient` 连接 master 的 `haServerAddr`，拉取 CommitLog
- `push2SlaveMaxOffset` 记录已同步到 slave 的偏移；`isSlaveOK` 判断 `masterPutWhere - push2SlaveMaxOffset < haMaxGapNotInSync`
- `GroupTransferService`：`SYNC_MASTER` 的写入请求在这里等 slave 同步完成

**从节点元数据同步（`SlaveSynchronize`）**：

![代码 20](08-NameServer与高可用-figs/code-20.png)

slave 会定期从 master 拉：**Topic 配置、消费进度、延迟进度、订阅组配置、消息请求模式、定时指标**。调度上每 3s 检查一次，但 `syncAll` 限频 60s（`syncTimerCheckPoint` 更频繁，3s）。

**master 挂了会怎样**：

- **经典主从模式**（默认）：slave 是只读的，**不会自动升主**；发送/消费会失败，客户端重试/故障规避（RQ3）；需要运维介入切换（改 brokerId/角色）或使用 DLedger/Controller 模式
- **DLedger 模式**（`enableDLegerCommitLog=true`）：CommitLog 走 Raft（`DLedgerCommitLog`），主挂自动选举
- **Controller 模式**（5.x，`enableControllerMode=true`）：独立的 Controller quorum 用 Raft 管理 Broker 元数据与选主，Broker 通过 `ReplicasManager` 上报心跳、接收角色变更（`NotifyBrokerRoleChanged`）
- **Slave Acting Master**（`enableSlaveActingMaster=true`）：主挂时由最小 brokerId 的 slave 代理 master（NameServer 会把它的写权限去掉）
- `slaveReadEnable` 默认 false：不允许消费者从 slave 读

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

**本质原因**：RocketMQ 把"元数据"设计成**可重建的派生数据**（来自 Broker 注册），并且把"选主/数据一致性"放到了 Broker 侧的 HA 里。NameServer 只是一个可水平扩展的查询入口，**不需要共识**。

### 5.2 代价：路由的"最终一致"

- 客户端路由有最长 30s 的延迟（`pollNameServerInterval`）；发送失败时靠按需拉取 + 重试兜底
- NameServer 节点之间不互相同步，客户端可能从不同节点看到略不同的路由
- Broker 注册失败（网络分区）时，客户端会暂时认为它挂了——反之亦然，最长 2 分钟超时

### 5.3 主从复制的取舍

- **ASYNC_MASTER**（默认）：写延迟低，但主挂了可能丢少量未同步数据
- **SYNC_MASTER**：等 slave 确认，可靠但延迟高（等 `GroupTransferService`）；注意 `inSyncReplicas` 包含 master，默认 1 等于不额外等 slave，要真正等副本需 ≥2
- **经典主从没有自动切换**：这是和高可用要求之间的缺口——所以有了 DLedger（Raft 版 CommitLog）和 5.x Controller 模式

### 5.4 与 Kafka 的对比

| 维度 | Kafka 早期 | Kafka KRaft（3.3+） | RocketMQ |
|---|---|---|---|
| 元数据/协调 | ZooKeeper | 自带的 Raft 元数据日志 | NameServer（无状态）+ Broker 注册 |
| 选主 | Controller 由 ZK 选 | Raft leader | 经典模式靠人工/DLedger/Controller；Controller 模式 Raft |
| 元数据存储 | ZK 节点 | `__cluster_metadata` 日志 | 内存（可重建） |
| 扩展性 | ZK 是瓶颈 | 日志复制 | NameServer 水平扩展 |

**Kafka 走的是"把元数据变成一条 Raft 日志"的路线（K8 讲过）；RocketMQ 走的是"元数据是可重建缓存"的路线。**

---

## 六、生产视角

### 6.1 部署要点

![代码 21](08-NameServer与高可用-figs/code-21.png)

**NameServer 多实例**：因为节点之间不通信，多起几个即可（至少 2 个），Broker 会向全部注册、客户端会轮询选择。

![代码 22](08-NameServer与高可用-figs/code-22.png)

### 6.2 常见问题

| 现象 | 原因 | 排查 |
|---|---|---|
| Broker 注册不上 | NameServer 地址不通 / clusterName、brokerName 配错 | broker 日志 `registerBrokerAll`、NameServer 日志 |
| 客户端拿不到路由 | 还没注册 / 路由缓存过期 | 等 30s、`mqadmin topicRoute` |
| 主挂了发送/消费失败 | 经典模式没有自动切换 | 看 `mqadmin clusterList` 里 master 是否还在；用 DLedger/Controller 或手动切换 |
| slave 数据落后 | HA 同步慢 / 网络 | `haMaxGapNotInSync`、`connectionCount`、`push2SlaveMaxOffset` |
| 路由里 master 地址不对 | 同一 IP:PORT 上 brokerId 变更（切换） | `registerBroker` 的 removeIf 逻辑；重启后重新注册 |
| 消费者读不到 slave 的数据 | `slaveReadEnable` 默认 false | 需要显式开启（还要注意读一致性的代价） |

### 6.2.1 Controller 模式（5.x）补充

`enableControllerMode=true` 时：

![代码 23](08-NameServer与高可用-figs/code-23.png)

- Controller 由一组节点组成（`controller` 模块，基于 DLedger/Raft），Broker 通过 `ReplicasManager` 向 Controller 注册并心跳（`brokerHeartbeatInterval` 默认 1s）
- Controller 负责选主、维护 SyncStateSet（`brokerConfig` 里的注释是"If it is an important basis for the controller to choose the broker master"），并通知 Broker 角色变更
- **NameServer 仍负责路由查询**：Broker 的注册/路由发现机制没有消失，controller 管的是"谁是 master"

### 6.3 监控

- NameServer：进程存活、`brokerLiveTable` 大小、`scanNotActiveBroker` 日志、请求线程池水位
- Broker：`registerBrokerAll` 是否成功、`DefaultHAService.connectionCount`（slave 数）、`push2SlaveMaxOffset` 与主写入 offset 的差距、`SlaveSynchronize` 失败日志
- 路由：`mqadmin clusterList` / `topicRoute` 的输出与预期是否一致

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："RocketMQ 为什么不需要 ZooKeeper"

**及格**：
> RocketMQ 的 NameServer 只存路由信息，不做选主；Broker 会注册到所有 NameServer，所以不需要 ZK 那种一致性协调组件。

**良好**：
> 1. **NameServer 无状态**：路由存在内存的五张表里，Broker 重新注册即可恢复；不需要持久化
> 2. **不做协同**：不选主、不做分布式锁、节点间不互相同步，客户端定时拉取（30s）
> 3. **高可用在 Broker**：主从复制由 `DefaultHAService` 负责；需要自动选主时用 DLedger/Controller
> 4. **故障剔除**：`registerBrokerAll` 周期注册 + `BrokerHousekeepingService` 断连即删 + `scanNotActiveBroker` 每 5s 扫描（默认 2 分钟超时）
>
> 和 ZK 的对比：ZK 是 CP、有 watch/临时节点，适合做协调；NameServer 是 AP、只做路由发现，简单可扩展。

**优秀**：
> 补充：
> - `RouteInfoManager` 五张表：`topicQueueTable` / `brokerAddrTable` / `clusterAddrTable` / `brokerLiveTable` / `filterServerTable`
> - `registerBroker` 时 slave 注册返回 `masterAddr` 和 `haServerAddr`（`RegisterBrokerResult`），slave 用 `SlaveSynchronize` 同步 Topic/offset/订阅组等
> - `brokerId=0` 是 master；同一 IP:PORT 只能有一条记录（`removeIf` 清理旧 brokerId）
> - `DefaultHAService`：master 用 `AcceptSocketService` 接受 slave 的 `HAConnection`，slave 用 `HAClient`；`push2SlaveMaxOffset` 记录同步进度
> - `brokerHeartbeat` 请求（5.x）只更新 `lastUpdateTimestamp`；`enableSlaveActingMaster` / `enableControllerMode` 时会定时发

### 7.1.1 追问："NameServer 多实例之间数据会不一致吗"

> 会，而且设计上就是**允许的**：NameServer 节点之间不互相同步，每个节点只记录注册到它的 Broker。Broker 会向**所有** NameServer 注册（`registerBrokerAll` 遍历可用 nodes），所以正常情况下每个节点最终都会有一致的路由；如果某个节点漏掉一次注册，它会在下一个 30s 周期被补上，或者在 2 分钟超时后被剔除。客户端从任意节点拉到的路由可能短暂不一致——所以有重试、故障规避、本地缓存这些兜底。

### 7.2 追问："NameServer 挂了会怎样"

> **客户端已缓存的路由还能用**（30s 刷新周期内不受影响）；NameServer 多实例部署时，Broker 会向所有节点注册，客户端也可切换。**新 Broker 注册不上、路由变化感知变慢**——等 NameServer 恢复后 Broker 会重新注册。NameServer 本身不存持久化数据，重启后靠 Broker 注册重建。

### 7.3 追问："Broker 挂了怎么发现"

> 1. 连接断开：`BrokerHousekeepingService.onChannelClose` → `onChannelDestroy` → `unRegisterBroker` 立即删除
> 2. 没断开但无心跳：`scanNotActiveBroker` 每 5s 扫，`lastUpdateTimestamp + heartbeatTimeoutMillis`（默认 2 分钟）过期即删除
> 3. 客户端侧：发送/拉取失败后重试 + `MQFaultStrategy` 故障规避（RQ3）

### 7.4 追问："RocketMQ 怎么做到主从切换"

> **经典模式默认没有自动切换**：slave 只读，master 挂了要人工切换（或依赖客户端重试/逃逸）。**DLedger 模式**用 Raft 处理 CommitLog，主挂自动选主；**Controller 模式**（5.x）用独立的 Controller quorum 选主并通知 Broker（`ReplicasManager`）；**Slave Acting Master** 让最小 brokerId 的 slave 代理 master（NameServer 去掉它的写权限）。另外 `brokerRole` 的 `SYNC_MASTER` 表示等 slave 确认后再返回（`inSyncReplicas` 包含 master，默认 1 时并不等额外副本），可靠性更高但性能更低。

---

## 八、写在最后

NameServer 的设计可以浓缩成一句话：

> **它不负责"一致"，只负责"登记"——路由是可重建的缓存，真正的可靠性在 Broker 的 HA 与客户端重试里。**

复习这一篇的几个数字：

| 数字 | 含义 |
|---|---|
| `30s` | Broker 注册/刷新周期（`registerNameServerPeriod`） |
| `5s` | NameServer 扫描不活跃 broker 的周期 |
| `2min` | 默认心跳超时（`BROKER_CHANNEL_EXPIRED_TIME`） |
| `10912` | HA 监听端口（`haListenPort`） |
| `brokerId=0` | master；>0 为 slave |
| `30/60s` | slave 元数据同步（每 3s 检查；`syncAll` 限频 60s） |

下一篇：**RQ9 · Kafka vs RocketMQ：两种消息模型的源码级对比**——两套源码读完后的最终对照。

---

*本文源码引用自 Apache RocketMQ 5.2.0（tag `rocketmq-all-5.2.0`）的 `NamesrvController.java`、`RouteInfoManager.java`、`BrokerHousekeepingService.java`、`DefaultRequestProcessor.java`、`NamesrvConfig.java`、`BrokerConfig.java`、`BrokerController.java`、`BrokerOuterAPI.java`、`SlaveSynchronize.java`、`DefaultHAService.java`、`MessageStoreConfig.java`、`BrokerRole.java`、`BrokerData.java`。函数名以该版本为准。*
