# Nacos 源码深挖 ④/8 · Distro 协议：AP 的最终一致

**Distro 是 Nacos 2.x 临时实例数据的 AP 内部复制协议，不是 Raft，也不是 N1/N2 的客户端 gRPC 命名链路：** DistroClientDataProcessor 监听 ClientChangedEvent/ClientDisconnectEvent/ClientVerifyFailedEvent，只把**本节点负责的 ephemeral client 的发布实例 + revision + 批量实例**（ClientSyncData，不含订阅者、不含 persistent 实例）通过 DistroProtocol.sync 发给其它节点；发送不是立即完成，而是先写入 DistroDelayTask（默认延迟 **1000ms**、按 (resourceKey, resourceType, targetServer) 合并），延迟引擎每 100ms 扫描、到期交给 DistroSyncChangeTask/DistroSyncDeleteTask；执行时从 DistroDataStorage 取**当时最新**的 client 数据，经 DistroClientTransportAgent → ClusterRpcClientProxy → 对端 DistroDataRequestHandler → DistroProtocol.onReceive → DistroClientDataProcessor.processData 落地，再写本地 Client/索引并发布事件供 N2 推送。发送失败由 DistroClientTaskFailedHandler 以 **3000ms** 重试重新入延迟队列；每 **5000ms** DistroVerifyTimedTask 发送 DistroClientVerifyInfo(clientId, revision) 做校验：对端 verifyClient 匹配（revision 相等或远端旧版本为 0）则续期（ConnectionBasedClient.setLastRenewTime()，或对 IpPortBasedClient 调度 ClientBeatUpdateTask），不匹配/缺失返回失败，源端 DistroVerifyCallbackWrapper 发布 ClientVerifyFailedEvent → DistroClientDataProcessor.syncToVerifyFailedServer 以 **0 延迟 ADD** 立即补发完整数据。节点启动用 DistroLoadDataTask 从其它节点拉 getDatumSnapshot 快照（**排除 ConnectionBasedClient 和 persistent 实例**，只加载 ephemeral IpPortBasedClient），失败每 **30000ms** 重试，加载完成才 finishInitial；ConnectionBasedClient 的原生 gRPC 连接客户端和在途修改由 ClientChangedEvent/ClientDisconnectEvent 同步 + verify 续期兜底。Distro 以最终一致为目标（延迟窗口 + 异步 RPC + 失败重试），因此 N2 的客户端订阅推送与 N3 的连接/心跳清理看到的都是**本地状态**，跨节点一致由 Distro 完成；persistent 实例走 CP/Raft（N5），配置等其它数据也不在 Distro 里。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Nacos 子系列共 8 篇（核心 5 + 扩展 3），本文是第 4 篇（核心篇）：Distro 协议。N1 给出 Service/Cluster/Instance 双模型，N2 走通注册→订阅→推送，N3 解释连接过期、HTTP 心跳与持久探测；N4 补齐"临时实例数据怎么在 Nacos 节点之间复制、校验、补偿、启动加载"这一层：DistroProtocol、DistroClientDataProcessor、DistroMapper、DistroDelayTask/DistroDelayTaskProcessor、DistroSyncChangeTask/DistroSyncDeleteTask、DistroClientTransportAgent、DistroVerifyTimedTask/DistroVerifyExecuteTask、DistroLoadDataTask、DistroDataRequestHandler，以及 2.x 客户端类型 ConnectionBasedClient 与 IpPortBasedClient 在 Distro 中的不同角色。N5 将讲 Raft/CP 如何承载持久实例等强一致数据，N6 展开配置管理。
>
> **源码版本**：Alibaba Nacos **2.5.5**（tag 2.5.5，commit e3c8420a30f59286cb282856320f58785bb87591）。涉及 core 模块的 core/distributed/distro/&#42;（DistroProtocol、DistroConfig、DistroConstants、DistroData、DistroKey、DistroComponentHolder、DistroDataProcessor、DistroDataStorage、DistroTransportAgent、DistroFailedTaskHandler、DistroDelayTask、DistroDelayTaskProcessor、DistroDelayTaskExecuteEngine、DistroSyncChangeTask、DistroSyncDeleteTask、AbstractDistroExecuteTask、DistroVerifyTimedTask、DistroVerifyExecuteTask、DistroLoadDataTask、DistroRecord）、common 的 NacosDelayTaskExecuteEngine；naming 模块的 DistroClientDataProcessor、DistroClientTransportAgent、DistroClientTaskFailedHandler、DistroClientComponentRegistry、DistroClientVerifyInfo、DistroMapper、DistroDataRequestHandler、DistroDataRequest/DistroDataResponse、DistroFilter、DistroTagGeneratorImpl、ConnectionBasedClientManager、EphemeralIpPortClientManager、ClientManagerDelegate、AbstractClient、ClientSyncData、ClientAttributes、ClientEvent；以及 N2/N3 的 ClientServiceIndexesManager、ClientBeatUpdateTask、ClientConfig、SwitchDomain。
>
> **先纠正六个高频误区**：① "Distro 会同步所有 Nacos 数据"——DistroClientDataProcessor.isInvalidClient 只接受 ephemeral 且 clientManager.isResponsibleClient(client) 的 Client；persistent 实例由 CP/Raft（N5）复制；服务元数据、命名空间、配置等不在 Distro 客户端数据路径内，由各自模块处理。② "Distro 同步订阅者，客户端在别的节点重连也能继续收推送"——AbstractClient.generateSyncData() 生成的 ClientSyncData 只有 clientId/attributes/namespaces/groupNames/serviceNames/instancePublishInfos/batchInstanceData，**没有 subscribers**；订阅是客户端连接本地状态（N2），换节点/重连后客户端重新 subscribe 并重新建立 subscriberIndexes。③ "同步是同步 RPC，失败立即补"——DistroProtocol.sync 只把任务放进 DistroDelayTaskExecuteEngine 延迟队列（默认 syncDelayMillis=1000），由 100ms 周期的引擎扫描到期后才执行；失败再以 syncRetryDelayMillis=3000 重排；syncToVerifyFailedServer 的补发才是 delay=0。④ "verify 失败/异常都靠事件立刻修复"——只有对端返回失败响应时，DistroVerifyCallbackWrapper.onResponse 才发布 ClientVerifyFailedEvent 触发 ADD 0 延迟补发；请求异常（onException）只回调失败计数、不发布修复事件，依赖下一个 5s verify 周期再试。⑤ "启动时新节点什么都能从旧节点拉回来"——DistroClientDataProcessor.getDatumSnapshot 只收集 ephemeral 且**非 ConnectionBasedClient** 的 client（持久实例、gRPC 连接绑定实例都不进 snapshot）；DistroLoadDataTask 等待 allMembersWithoutSelf 非空且 storage 注册、每个类型只要一个远端快照加载成功就 finishInitial，全部失败按 loadDataRetryDelayMillis=30000 重试。⑥ "DistroMapper 按服务名哈希，所有请求固定落一个节点"——2.x v2 客户端 responsibility：ConnectionBasedClientManager.isResponsibleClient 直接看 isNative()（本节点直连）；EphemeralIpPortClientManager.isResponsibleClient 用 DistroMapper.responsible(client.getResponsibleId())，DistroMapper 把 UP/SUSPICIOUS 节点按地址排序后做 Math.abs(tag.hashCode()%Integer.MAX_VALUE) % servers.size()；ConnectionBasedClient 不走哈希环。

---

## 一、先说人话：Distro 做四件事

| 场景 | 触发者 | 数据/动作 | 目标节点 | 代码路径 |
|---|---|---|---|---|
| **实例变更复制** | 本节点负责的 ephemeral client 增删实例（ClientChangedEvent） | 该 client 的 ClientSyncData（实例列表 + revision + 批量数据）；ADD/CHANGE | 除自己外全部成员 | DistroClientDataProcessor.syncToAllServer → DistroProtocol.sync → DistroSyncChangeTask → DistroClientTransportAgent → 远端 DistroDataRequestHandler |
| **断连删除复制** | 负责节点 ClientDisconnectEvent | 对端按 DELETE 执行 clientManager.clientDisconnected(clientId)，清理副本、索引 | 全部成员 | syncToAllServer → DistroDelayTask(DELETE) → DistroSyncDeleteTask |
| **周期校验/修复** | DistroVerifyTimedTask 每 verifyIntervalMillis=5000 调度 | 发 DistroClientVerifyInfo(clientId, revision)；对端 verifyClient 判断并续期；失败发布 ClientVerifyFailedEvent | 每个远端成员 | DistroVerifyExecuteTask → DistroClientTransportAgent.syncVerifyData → DistroClientDataProcessor.processVerifyData/verifyClient；失败→立即 ADD |
| **启动快照加载** | DistroProtocol.startDistroTask 构造时提交 DistroLoadDataTask | 从远端拉 getDatumSnapshot（只含 ephemeral IpPortBasedClient）；processSnapshot 写入本地副本并 finishInitial | 任意存活成员，逐个尝试 | DistroLoadDataTask → DistroClientDataProcessor.processSnapshot；失败 30000ms 重试 |
| **HTTP 写请求路由** | 标注 @CanDistro 的 HTTP 接口（N2 的 HTTP/OpenAPI/兼容路径） | 非本节点负责的请求由 DistroFilter HTTP 代理到 DistroMapper.mapSrv(tag)；2.x 内部数据复制本身走内部 RPC，不经此 filter | 负责节点 | DistroFilter → `DistroMapper.responsible/mapSrv`；DistroTagGeneratorImpl 用 DistroIpPortTagGenerator |
| **失败重试** | 同步/删除执行失败或回调 onFailed | 重新生成同 key/action 的 DistroDelayTask，延迟 syncRetryDelayMillis=3000 再执行 | 原目标节点 | AbstractDistroExecuteTask.handleFailedTask → DistroClientTaskFailedHandler.retry |

**一句话记法**：变更事件 → DistroClientDataProcessor（负责性过滤）→ DistroProtocol.sync（目标包装）→ **延迟合并队列**（默认 1s）→ 执行时取最新数据 → **内部 RPC** → 对端 DistroDataRequestHandler → DistroProtocol.onReceive → DistroClientDataProcessor.processData → Client/索引/事件（N2 推送）。**verify** 5s 一轮做 revision 对账；**load** 启动时拉快照；**failed** 3s 重试；全部围绕"最终一致"。

---

## 二、背景：为什么是 Distro，而不是让所有数据走 Raft

1. **AP/CP 分层**：Nacos 的临时实例生命周期与连接/心跳绑定（N3），追求注册发现高可用与最终一致；节点间复制用 Distro（AP，无 quorum、无多数派阻塞）。持久化实例等需要强一致的数据走 CP（Raft/N5）；配置等其它数据不在 Distro 客户端数据内。DistroClientDataProcessor.isInvalidClient 明确要求 client.isEphemeral() 且 isResponsibleClient(client)，AbstractClient 与 ClientSyncData 也只带 publisher 不带 subscribers——数据范围是刻意的。
2. **为什么要 push + verify + snapshot 三件套**：只 push，网络丢包/节点短暂下线/未加入成员会漏数据；只轮询/verify，变更传播延迟高且流量大；所以主路径是按 key 合并的延迟 push（syncDelayMillis=1000 合并短时抖动），周期 verify 用 revision（ClientConstants.REVISION 属性 + DistroClientVerifyInfo）低成本对账，发现不一致后用 ADD 立即重发完整 client；新节点/重启则用 DistroLoadDataTask 拉全量 snapshot（getDatumSnapshot），避免逐 key 空白期。DistroRecord 记录 total/successful/failedSyncCount 与 failedVerifyCount。
3. **为什么"负责节点"很重要**：DistroMapper 用排序后的健康节点列表 + hash(client responsibility tag) % size 选负责节点（IpPortBasedClient 走 DistroMapper.responsible(responsibleTag)；ConnectionBasedClient 则以 isNative 直连 Tcp/gRPC 连接的节点负责）。只有负责节点的 native client 改动才发起 Distro 同步（isInvalidClient 过滤），副本节点收到同步后创建 isNative=false 的 client（ClientFactory.newSyncedClient），副本上再发生 ClientChangedEvent 也不会回环同步；这避免 N 节点环形复制风暴。"谁负责"同时决定 EphemeralIpPortClientManager 的 verifyClient 是否作为"对端"去续期/补发，以及 N3 里非 native ConnectionBasedClient 的 ExpiredClientCleaner 过期判断。
4. **为什么同步不带 subscribers**：订阅者是"某个客户端连接在此节点上发的 subscribe 请求"（N2 SubscribeServiceRequestHandler → Client.addServiceSubscriber → ClientSubscribeServiceEvent）；连接断了/换节点后原订阅也不该由源节点替客户端继续收推送；客户端重连会自动重新订阅（N2 getServiceInfoBySubscribe/tryToSubscribe）。因此 ClientSyncData 只同步"这个 client 发布了哪些服务实例"，副本只服务该 client 的实例数据查询/推送索引，订阅关系留在连接本地。
5. **为什么延迟合并 + 异步回调 + 重试**：同一客户端短时间频繁注册/注销（重启、扩缩容、批量心跳）会产生大量事件；DistroDelayTask 按 DistroKey（含 targetServer）合并，周期扫描器每 100ms 处理到期任务，降低 RPC 次数。`DistroClientTransportAgent.supportCallbackTransport()=true`，用 ClusterRpcClientProxy.asyncRequest 加超时（sync 3000ms、verify 3000ms、load snapshot 30000ms）避免阻塞业务线程；失败任务回队列重试。代价是传播不是瞬时：正常 syncDelay 窗口 + RPC/超时 + 扫描周期，故障时最长可叠加 verify/reTry 窗口。
6. **为什么启动快照排除 ConnectionBasedClient**：getDatumSnapshot 只收集 ephemeral 且 !(client instanceof ConnectionBasedClient) 的 client。ConnectionBasedClient 以 gRPC 连接 id 为 clientId，连接只存在于源节点；别的节点复制它没有意义（客户端不会用源节点的连接 id 连新节点），连接断开由源节点 ClientDisconnectEvent 清理并靠 N3 的 ExpiredClientCleaner 3min 兜底；能通过 HTTP 1.x 复制的只有 IpPortBasedClient（心跳客户端）的临时实例。因此新节点加入后不会把别的节点的 gRPC 连接客户端"假装"成自己本地实例。
7. **旧 HTTP 兼容路径**：DistroFilter 对 @CanDistro 的 HTTP 接口按 DistroMapper.responsible(distroTag) 判断，非负责节点通过 HttpClient 代理到 mapSrv（连接/读超时 2000ms，拒绝来自 peer server 的二次代理）；DistroTagGeneratorImpl 当前固定使用 DistroIpPortTagGenerator（按 IP:port 责任标签）。2.x 的 naming 数据同步走内部 RPC DistroDataRequestHandler，DistroFilter 主要承接旧 HTTP/OpenAPI 路由语义。

---

## 三、核心数据结构与源码

![Nacos Distro：变更推送、revision 校验、启动快照与失败重试](04-Distro最终一致-figs/fig1-distro.png)

### 3.1 配置常量与启动入口：DistroConstants / DistroProtocol / DistroMapper

Distro 的默认时间都在 DistroConstants 中，并都有对应的动态配置键：同步延迟 DEFAULT_DATA_SYNC_DELAY_MILLISECONDS=1000ms（nacos.core.protocol.distro.data.sync.delayMs）、同步超时 3000ms（...sync.timeoutMs）、重试延迟 3000ms（...sync.retryDelayMs）、verify 周期 5000ms（...verify.intervalMs）、verify 超时 3000ms（...verify.timeoutMs）、启动加载重试 30000ms（...load.retryDelayMs）、加载超时 30000ms（...load.timeoutMs）。这些常量只是默认值，线上会被动态配置覆盖；排障时先从 DistroConfig 读当前生效值，不要把源码默认值当成实际运行值。

DistroProtocol 构造时调用 startDistroTask：standalone 模式直接把 isInitialized=true 返回，不启动 verify/load；集群模式启动 DistroVerifyTimedTask（按 verifyIntervalMillis 周期调度）和异步 DistroLoadDataTask。isInitialized 只在加载成功回调 onSuccess 时置 true、失败置 false；sync 本身不检查该标志（所以变更推送可在加载期间进入延迟队列），但 verify 任务会检查 storage 的 isFinishInitial()，未初始化完成就跳过校验并打日志。这个顺序保证新节点先拉快照，再做 revision 对账，避免在空副本上误判“对端数据不一致”。

DistroProtocol.sync 对 memberManager.allMembersWithoutSelf() 中每个远端成员调 syncToTarget：把原始 DistroKey(resourceKey, resourceType) 扩展成带 targetServer 的 key（DistroKey 含目标地址，因此合并发生在“同 key 同目标”的粒度），构造 DistroDelayTask 并放入延迟引擎；默认延迟 1000ms，verify 失败修复用 0ms。下面保留这个“同步入口只入队、不直接发 RPC”的锚点：

```java
    public void sync(DistroKey distroKey, DataOperation action) {
        sync(distroKey, action, DistroConfig.getInstance().getSyncDelayMillis());
    }
    
    /**
     * Start to sync data to all remote server.
     *
     * @param distroKey distro key of sync data
     * @param action    the action of data operation
     * @param delay     delay time for sync
     */
    public void sync(DistroKey distroKey, DataOperation action, long delay) {
        for (Member each : memberManager.allMembersWithoutSelf()) {
            syncToTarget(distroKey, action, each.getAddress(), delay);
        }
    }
    
    /**
     * Start to sync to target server.
     *
     * @param distroKey    distro key of sync data
     * @param action       the action of data operation
     * @param targetServer target server
     * @param delay        delay time for sync
     */
    public void syncToTarget(DistroKey distroKey, DataOperation action, String targetServer, long delay) {
        DistroKey distroKeyWithTarget = new DistroKey(distroKey.getResourceKey(), distroKey.getResourceType(),
                targetServer);
        DistroDelayTask distroDelayTask = new DistroDelayTask(distroKeyWithTarget, action, delay);
        distroTaskEngineHolder.getDelayTaskExecuteEngine().addTask(distroKeyWithTarget, distroDelayTask);
        if (Loggers.DISTRO.isDebugEnabled()) {
            Loggers.DISTRO.debug("[DISTRO-SCHEDULE] {} to {}", distroKey, targetServer);
        }
```

DistroMapper 决定 IpPortBasedClient 的负责节点：成员变化时只选 UP/SUSPICIOUS 节点，按地址排序生成不可变 healthyList，所有节点顺序一致；responsible(tag) 的判定顺序是：Distro 关闭或 standalone → true；healthyList 为空（配置/成员未就绪）→ false；本节点地址不在列表 → true（不在成员内就自己负责）；否则计算 distroHash(tag) % servers.size()，看是否落在本节点地址在列表中的首次/末次出现区间。distroHash=Math.abs(tag.hashCode()%Integer.MAX_VALUE)；mapSrv(tag) 返回哈希命中的节点，异常/空/关闭时回退本地；ignoreExpireEvent() 返回 true。注意 ConnectionBasedClientManager.isResponsibleClient 不查 DistroMapper，只看 client instanceof ConnectionBasedClient &amp;&amp; isNative()；EphemeralIpPortClientManager.isResponsibleClient 才调用 responsible(((IpPortBasedClient) client).getResponsibleId())。因此 gRPC 连接型客户端由其连接所在节点负责，HTTP 临时客户端按 IP:port 哈希归属，两类 client 的负责性判断不能混用。

### 3.2 DistroClientDataProcessor：数据范围、事件入口与落地

DistroClientDataProcessor 同时实现 DistroDataStorage 与 DistroDataProcessor（TYPE="Nacos:Naming:v2:ClientData"），作为 SmartSubscriber 只订阅 ClientChangedEvent、ClientDisconnectEvent、ClientVerifyFailedEvent。onEvent 在 standalone 直接返回；ClientVerifyFailedEvent 走 syncToVerifyFailedServer，其余走 syncToAllServer。这个“三类事件”的入口决定了 Distro 只有三条触发线：实例/连接变化、连接断开、校验失败；订阅变化、元数据事件、配置事件都不在这里，避免把不该复制的数据带上 AP 链路。

syncToVerifyFailedServer 先按 clientId 取 client，isInvalidClient 过滤后构造 DistroKey(clientId, TYPE)，用 syncToTarget(..., ADD, targetServer, 0L) 立即补发；syncToAllServer 对 ClientDisconnectEvent 发 DELETE，对 ClientChangedEvent 发 CHANGE。isInvalidClient 是数据范围与防回环的核心：client == null &#124;&#124; !client.isEphemeral() &#124;&#124; !clientManager.isResponsibleClient(client) 都视为无效；persistent 实例由 CP/Raft（N5）复制，非负责副本的 ClientChangedEvent 也被过滤，避免副本收到同步后再次扇出形成复制风暴。下面保留这个“责任/生命周期过滤 + 事件到操作”的锚点：

```java
    private void syncToVerifyFailedServer(ClientEvent.ClientVerifyFailedEvent event) {
        Client client = clientManager.getClient(event.getClientId());
        if (isInvalidClient(client)) {
            return;
        }
        DistroKey distroKey = new DistroKey(client.getClientId(), TYPE);
        // Verify failed data should be sync directly.
        distroProtocol.syncToTarget(distroKey, DataOperation.ADD, event.getTargetServer(), 0L);
    }
    
    private void syncToAllServer(ClientEvent event) {
        Client client = event.getClient();
        if (isInvalidClient(client)) {
            return;
        }
        if (event instanceof ClientEvent.ClientDisconnectEvent) {
            DistroKey distroKey = new DistroKey(client.getClientId(), TYPE);
            distroProtocol.sync(distroKey, DataOperation.DELETE);
        } else if (event instanceof ClientEvent.ClientChangedEvent) {
            DistroKey distroKey = new DistroKey(client.getClientId(), TYPE);
            distroProtocol.sync(distroKey, DataOperation.CHANGE);
        }
    }
    
    private boolean isInvalidClient(Client client) {
        // Only ephemeral data sync by Distro, persist client should sync by raft.
        return null == client || !client.isEphemeral() || !clientManager.isResponsibleClient(client);
    }
```

接收端 processData 按 DistroData.getType() 分发：ADD/CHANGE 反序列化 ClientSyncData 后调 handlerClientSyncData；DELETE 取 distroKey.resourceKey 作为 clientId 调 clientManager.clientDisconnected(deleteClientId)；其它类型返回 false。handlerClientSyncData 先 syncClientConnected(clientId, attributes) 创建/复用副本 client（副本 isNative=false），再 upgradeClient(client, clientSyncData)。upgradeClient 的顺序是：先处理批量实例数据（processBatchInstanceDistroData），再用数组下标还原 namespace/group/service 与对应 InstancePublishInfo；对每个实例，只有与本地不一致才 addServiceInstance，并发布 ClientRegisterServiceEvent 与 InstanceMetadataEvent；随后遍历本地已发布服务，把同步包里没有的 service 删除并发布 ClientDeregisterServiceEvent；最后用同步包 attributes 里的 REVISION 覆盖本地 revision。下面保留这个“按差异合并 + 删除多余 + 更新 revision”的锚点：

```java
    private void upgradeClient(Client client, ClientSyncData clientSyncData) {
        Set<Service> syncedService = new HashSet<>();
        // process batch instance sync logic
        processBatchInstanceDistroData(syncedService, client, clientSyncData);
        List<String> namespaces = clientSyncData.getNamespaces();
        List<String> groupNames = clientSyncData.getGroupNames();
        List<String> serviceNames = clientSyncData.getServiceNames();
        List<InstancePublishInfo> instances = clientSyncData.getInstancePublishInfos();
        
        for (int i = 0; i < namespaces.size(); i++) {
            Service service = Service.newService(namespaces.get(i), groupNames.get(i), serviceNames.get(i));
            Service singleton = ServiceManager.getInstance().getSingleton(service);
            syncedService.add(singleton);
            InstancePublishInfo instancePublishInfo = instances.get(i);
            if (!instancePublishInfo.equals(client.getInstancePublishInfo(singleton))) {
                client.addServiceInstance(singleton, instancePublishInfo);
                NotifyCenter.publishEvent(
                        new ClientOperationEvent.ClientRegisterServiceEvent(singleton, client.getClientId()));
                NotifyCenter.publishEvent(
                        new MetadataEvent.InstanceMetadataEvent(singleton, instancePublishInfo.getMetadataId(), false));
            }
        }
        for (Service each : client.getAllPublishedService()) {
            if (!syncedService.contains(each)) {
                client.removeServiceInstance(each);
                NotifyCenter.publishEvent(
                        new ClientOperationEvent.ClientDeregisterServiceEvent(each, client.getClientId()));
            }
        }
        client.setRevision(clientSyncData.getAttributes().<Integer>getClientAttribute(ClientConstants.REVISION, 0));
    }
```

副本上 addServiceInstance 也会触发 ClientChangedEvent，但因为 isResponsibleClient 为 false，会被 isInvalidClient 过滤掉，不会回环；upgradeClient 里的 ClientRegisterServiceEvent/ClientDeregisterServiceEvent 则继续进入 N2 的索引与推送链，让副本节点上的订阅者看到变化。也就是说“同步不产生二次同步，但会产生本地推送”，这是 Distro 与 N2 的分工。

processVerifyData 反序列化 DistroClientVerifyInfo 后调 clientManager.verifyClient(verifyData)：返回 true 表示本地副本存在且 revision 一致，false 由上层返回 FAIL 响应。processSnapshot 反序列化 ClientSyncDatumSnapshot，对其中每个 ClientSyncData 逐个 handlerClientSyncData。getDatumSnapshot 只收集 ephemeral 且非 ConnectionBasedClient 的 client；getVerifyData 则收集 ephemeral 且 isResponsibleClient 的 client，生成 DistroClientVerifyInfo(clientId, revision) 并设 type=VERIFY——verify 包含 native ConnectionBasedClient，snapshot 不含它，这个差异直接决定“新节点能否从快照恢复 gRPC 临时实例”。下面保留 verify 数据范围的锚点：

```java
    @Override
    public List<DistroData> getVerifyData() {
        List<DistroData> result = null;
        for (String each : clientManager.allClientId()) {
            Client client = clientManager.getClient(each);
            if (null == client || !client.isEphemeral()) {
                continue;
            }
            if (clientManager.isResponsibleClient(client)) {
                DistroClientVerifyInfo verifyData = new DistroClientVerifyInfo(client.getClientId(),
                        client.getRevision());
                DistroKey distroKey = new DistroKey(client.getClientId(), TYPE);
                DistroData data = new DistroData(distroKey,
                        ApplicationUtils.getBean(Serializer.class).serialize(verifyData));
                data.setType(DataOperation.VERIFY);
                if (result == null) {
                    result = new LinkedList<>();
                }
                result.add(data);
            }
        }
        return result;
    }
```

DistroClientComponentRegistry 在 @PostConstruct 里注册 DataStorage/DataProcessor/TransportAgent/FailedTaskHandler；ClientManagerDelegate 按 clientId 是否含 IP:port 分隔符分派到 ConnectionBasedClientManager、PersistentIpPortClientManager、EphemeralIpPortClientManager，并把 isResponsibleClient/verifyClient 委托给具体 manager。这个委托层是“不同 client 类型用不同负责性/校验语义”的统一入口，排查时先确认 clientId 属于哪一类，再看对应 manager 的规则。

### 3.3 客户端类型差异：ConnectionBasedClient vs IpPortBasedClient 的 verify 与过期

ConnectionBasedClientManager.verifyClient 的规则与 N3 相同：client 存在且 revision 匹配（或远端旧版本 revision=0）就 client.setLastRenewTime() 返回 true，否则打 &#91;DISTRO-VERIFY-FAILED&#93; ConnectionBasedClient&#91;...&#93; revision local=..., remote=... 返回 false。这里续的是副本的 lastRenewTime，供 N3 的 ExpiredClientCleaner 判断 3 分钟副本过期，不是实例的心跳时间。

EphemeralIpPortClientManager.verifyClient 在 revision 匹配后不是只改时间，而是通过 NamingExecuteTaskDispatcher 调度 ClientBeatUpdateTask，把该 client 下所有实例的 lastHeartBeatTime 与 client lastUpdatedTime 一起刷新；revision 不匹配时打日志返回 false。这解释了为什么 HTTP 客户端的 lastHeartBeatTime 可能不是客户端直接发 beat 刷新的，而是 Distro verify 成功后由副本本地任务刷新。IpPortBasedClient 的副本过期条件在 5s 一次的 ExpiredClientCleaner 中：ephemeral 且（无发布实例且 noUpdatedTime&gt;30s 且（无订阅或 noUpdatedTime&gt;10s））或 noUpdatedTime &gt; clientExpiredTime(3min)；到期 clientDisconnected 并发布断连/释放事件。也就是说，空发布实例的 IpPort client 只需 30s 就可能被清理，而 ConnectionBasedClient 副本是 3 分钟、且看的是 lastRenewTime；两类副本的清理窗口不要混用。

ConnectionBasedClient 的本节点 native 连接断开由 N3 的连接关闭直接清理，非 native 副本才依赖 verify 续期/过期；IpPortBasedClient 则靠 HTTP 心跳/30s 删除或 Distro verify 的 ClientBeatUpdateTask 续期。理解这一点后，N3 的“15s/30s”和“3 分钟”就能对上：前者是 IpPort 客户端的心跳与删除窗口，后者是两类副本的共同兜底窗口，但触发字段不同。

### 3.4 延迟合并与执行：DistroDelayTask → DistroDelayTaskProcessor → AbstractDistroExecuteTask

DistroDelayTask 保存 DistroKey、action、createTime。merge(task) 的规则是：如果当前任务与旧任务 action 不同且当前 createTime 早于旧任务，就采用旧任务的 action/createTime（让更新的语义不被旧任务覆盖），并继承旧任务的 lastProcessTime；否则保留当前任务。延迟引擎 addTask 对同 key 先 newTask.merge(existTask) 再 put(newTask)，加上 DistroKey 带 targetServer，实际效果是同目标同资源 key 的任务只保留一个，且动作以较新的变更为主。下面保留这个合并判断的锚点：

```java
    @Override
    public void merge(AbstractDelayTask task) {
        if (!(task instanceof DistroDelayTask)) {
            return;
        }
        DistroDelayTask oldTask = (DistroDelayTask) task;
        if (!action.equals(oldTask.getAction()) && createTime < oldTask.getCreateTime()) {
            action = oldTask.getAction();
            createTime = oldTask.getCreateTime();
        }
        setLastProcessTime(oldTask.getLastProcessTime());
    }
```

DistroDelayTaskProcessor.process 按 action 构造执行任务：DELETE → DistroSyncDeleteTask；CHANGE/ADD → DistroSyncChangeTask，再交给 executeWorkersManager。NacosDelayTaskExecuteEngine 默认每 100ms 扫描到期任务，DistroDelayTaskExecuteEngine 把处理器查找 key 归一为 resourceType。DistroSyncChangeTask.doExecute 在真正执行时才从 DistroDataStorage.getDistroData(distroKey) 取当前最新数据，取不到就 warn 并视为成功跳过，取出后把 type 设为 CHANGE 交给 transport 异步发送；DistroSyncDeleteTask 只发 key/type 为 DELETE 的空数据。因此延迟队列里存的不是旧 payload，而是“目标 + 动作”，执行时再取最新，避免把中间态推成最终态。

AbstractDistroExecuteTask.run 按 resourceType 找 transport agent，找不到就 warn 返回；supportCallbackTransport() 为 true 时走 doExecuteWithCallback(new DistroExecuteCallback())，否则同步 executeDistroTask。executeDistroTask 中 doExecute() 返回 false 或抛异常都会 handleFailedTask；handleFailedTask 找 DistroFailedTaskHandler，找不到则丢弃并 warn，否则调用其 retry。DistroClientTaskFailedHandler 生成新的 DistroDelayTask(distroKey, action, syncRetryDelayMillis=3000) 重新入延迟队列；DistroExecuteCallback.onFailed 同样触发失败处理。这里“失败重试 3s”不是立即重发，而是回到延迟队列重新参与合并，所以连续失败可能被后续新事件合并掉，表现为“最后一次状态最终送达”，这正是最终一致的设计。

DistroSyncChangeTask/DistroSyncDeleteTask 都继承 AbstractDistroExecuteTask，使用同一套失败重试；区别只在 doExecute 是否读取 storage、发送的数据类型不同。排查同步失败时要区分是“任务没入队/被合并”“transport 没找到/目标不健康”“RPC 超时/回调失败”“对端处理返回 false”哪一段，日志关键字分别是 &#91;DISTRO-SCHEDULE&#93;、&#91;DISTRO-START&#93;/&#91;DISTRO-END&#93;、&#91;DISTRO-FAILED&#93; 与 failedSyncCount。

### 3.5 传输、校验与启动快照：RPC agent / verify 任务 / load 任务

DistroClientTransportAgent 的 supportCallbackTransport()=true。syncData 先判断目标不存在（isNoExistTarget）→ callback.onSuccess()；目标成员 null/非 UP/RPC 未运行（checkTargetServerStatusUnhealthy）→ warn 并 callback.onFailed(null)；正常则 clusterRpcClientProxy.asyncRequest(member, new DistroDataRequest(data, type), new DistroRpcCallbackWrapper(...))，超时 syncTimeoutMillis=3000，成功/失败记录 NamingTpsMonitor 并回调。syncVerifyData 用 DistroVerifyCallbackWrapper，超时 verifyTimeoutMillis=3000；响应失败时发布 ClientVerifyFailedEvent(clientId, targetServer)，请求异常（onException）只回调失败、不发布修复事件。getDatumSnapshot 走 SNAPSHOT，超时 loadDataTimeoutMillis=30000。这个“响应失败发事件、请求异常等下一轮”的差异是 N4 修复链路最容易踩的坑。

DistroVerifyTimedTask 每 verifyIntervalMillis=5000 运行：对每个 storage，若 isFinishInitial()==false 直接跳过并打日志；否则 getVerifyData()，对每个远端成员把 DistroVerifyExecuteTask 加入执行引擎（key 为 targetServer+type）。DistroVerifyExecuteTask 逐条发 verify，失败只 DistroRecord.verifyFail()，实际修复由源端收到 FAIL 响应后发布的 ClientVerifyFailedEvent 完成；verify 请求异常/超时不会发事件，只能等下一轮 5s。verify 的规模是“负责 client 数 × 远端节点数 / 5s”，大客户端/大集群要单独评估（N8 展开）。

对端 RPC 入口 DistroDataRequestHandler（@InvokeSource(cluster)）按 dataOperation 分发：VERIFY→onVerify、SNAPSHOT→onSnapshot、ADD/CHANGE/DELETE→onReceive、QUERY→onQuery；未知类型返回空响应，异常统一 ResponseCode.FAIL。onVerify 最终走 DistroClientDataProcessor.processVerifyData/verifyClient，onSnapshot 走 getDatumSnapshot（服务端生成快照返回给请求方），onReceive 走 processData。

DistroLoadDataTask.run 调 load()；未完成则按 loadDataRetryDelayMillis=30000 重新提交，完成则 loadCallback.onSuccess()（`DistroProtocol.isInitialized=true`）。load() 先等待 allMembersWithoutSelf 非空、再等待 storage 已注册（每轮 sleep 1s），然后对每个 resourceType 调 loadAllDataSnapshotFromRemote：遍历远端成员，getDatumSnapshot(address) → dataProcessor.processSnapshot(distroData)，任一成功就 dataStorage.finishInitial() 并返回 true，异常则换下一个成员，全部失败返回 false。下面保留这个“任一成员成功即可完成初始加载、失败换成员重试”的锚点：

```java
    private boolean loadAllDataSnapshotFromRemote(String resourceType) {
        DistroTransportAgent transportAgent = distroComponentHolder.findTransportAgent(resourceType);
        DistroDataProcessor dataProcessor = distroComponentHolder.findDataProcessor(resourceType);
        if (null == transportAgent || null == dataProcessor) {
            Loggers.DISTRO.warn("[DISTRO-INIT] Can't find component for type {}, transportAgent: {}, dataProcessor: {}",
                    resourceType, transportAgent, dataProcessor);
            return false;
        }
        for (Member each : memberManager.allMembersWithoutSelf()) {
            long startTime = System.currentTimeMillis();
            try {
                Loggers.DISTRO.info("[DISTRO-INIT] load snapshot {} from {}", resourceType, each.getAddress());
                DistroData distroData = transportAgent.getDatumSnapshot(each.getAddress());
                Loggers.DISTRO.info("[DISTRO-INIT] it took {} ms to load snapshot {} from {} and snapshot size is {}.",
                        System.currentTimeMillis() - startTime, resourceType, each.getAddress(),
                        getDistroDataLength(distroData));
                boolean result = dataProcessor.processSnapshot(distroData);
                Loggers.DISTRO
                        .info("[DISTRO-INIT] load snapshot {} from {} result: {}", resourceType, each.getAddress(),
                                result);
                if (result) {
                    distroComponentHolder.findDataStorage(resourceType).finishInitial();
                    return true;
                }
            } catch (Exception e) {
                Loggers.DISTRO.error("[DISTRO-INIT] load snapshot {} from {} failed.", resourceType, each.getAddress(), e);
            }
        }
        return false;
    }
```

注意快照不包含 ConnectionBasedClient（连接 id 只对源节点有意义），也不包含 persistent client（CP/N5）；因此新节点的 gRPC 临时实例视图依靠 N2 的注册/订阅重新建立，而不是 Distro 快照。新节点上线后 DistroMapper.healthyList 更新，IpPortBasedClient 的哈希归属可能迁移，旧负责节点的副本后续按 verify/ownership 自然淘汰；AP 模式允许迁移窗口内的短暂不一致。DistroFilter 是旧 HTTP 兼容路由：只对 @CanDistro 接口生效，本节点 responsible(tag) 为 true 直接放行，否则若 UA 含 NACOS_SERVER_HEADER（peer 请求）返回 400 防二次代理，否则按 mapSrv(tag) 用 HttpClient 代理（连接/读超时 2000ms）；2.x 内部数据复制走内部 RPC，不经过该 filter。

---

## 四、关键流程走读

![图 2 · 一次实例变更的 Distro 复制链路：事件、延迟合并、RPC 与远端落地](04-Distro最终一致-figs/fig2-distro-flow.png)

### 4.1 实例注册后的复制链路（ephemeral）

1. 客户端 NamingService.registerInstance 在负责节点落地（N2）：EphemeralClientOperationServiceImpl/持久路径之外的 ephemeral IpPortBasedClient 或 ConnectionBasedClient 调 client.addServiceInstance → AbstractClient.addServiceInstance 发布 ClientEvent.ClientChangedEvent(this)。
2. DistroClientDataProcessor.onEvent 收到 ClientChangedEvent → syncToAllServer → isInvalidClient 过滤（必须 ephemeral + 负责节点）→ distroProtocol.sync(DistroKey(clientId, "Nacos:Naming:v2:ClientData"), CHANGE)。
3. DistroProtocol.sync 对每个 allMembersWithoutSelf() 调 syncToTarget：构造带目标地址的 DistroKey/DistroDelayTask(delay=1000ms)；同 key 的多次变更在 DistroDelayTaskExecuteEngine 合并。
4. 延迟引擎每 100ms 扫描，任务到期后 DistroDelayTaskProcessor 建 DistroSyncChangeTask 交给 executeWorkersManager；执行时 DistroSyncChangeTask.doExecuteWithCallback 从 DistroDataStorage.getDistroData(key) 取当前 client 的最新 generateSyncData()（若 client 已不存在则 log skip 视为成功），设置 type=CHANGE 后调用 DistroClientTransportAgent.syncData。
5. DistroClientTransportAgent 检查成员 UP/RPC 可用，发 DistroDataRequest；成功回调 DistroRecord.syncSuccess()；响应失败或异常走 AbstractDistroExecuteTask 失败路径 → DistroClientTaskFailedHandler.retry 延迟 3000ms 重试。
6. 对端 DistroDataRequestHandler 按 CHANGE → DistroProtocol.onReceive → DistroDataProcessor.processData → DistroClientDataProcessor.processData：反序列化 ClientSyncData → clientManager.syncClientConnected 创建/复用副本 Client（isNative=false）→ upgradeClient 对比并更新实例、删除同步包未包含的旧 service、setRevision；同时发布 ClientRegisterServiceEvent/ClientDeregisterServiceEvent/InstanceMetadataEvent。
7. 副本节点上的 ClientServiceIndexesManager 消费这些事件更新 publisherIndexes 并触发 ServiceChangedEvent → N2 的 NamingSubscriberServiceV2Impl 调度推送；副本 addServiceInstance 自身发出的 ClientChangedEvent 因 isResponsibleClient=false 被 Distro 处理器忽略，不会反向扇出。

### 4.2 verify 周期与修复链路

1. DistroVerifyTimedTask 每 5000ms 运行；对 DistroClientDataProcessor 等 storage，若 isFinishInitial() 为 true，调用 getVerifyData()：遍历所有 client，筛出 ephemeral 且 clientManager.isResponsibleClient(client) 的 client，生成 DistroClientVerifyInfo(clientId, revision)（Client.revision 由 AbstractClient 维护，ConnectionBasedClient.recalculateRevision 用 atomicLong.incrementAndGet，IpPortBasedClient 用 DistroUtils.hash(client) 计算内容哈希；generateSyncData 把 revision 放入 ClientAttributes 的 REVISION 属性同步到副本）。
2. 对每个远端成员，DistroVerifyExecuteTask 逐条调用 DistroClientTransportAgent.syncVerifyData → 对端 DistroDataRequestHandler(VERIFY) → DistroProtocol.onVerify → DistroClientDataProcessor.processVerifyData → ClientManagerDelegate.verifyClient → 具体 manager：
   - ConnectionBasedClientManager.verifyClient：client 存在且 revision 相等（或远端版本 0）→ setLastRenewTime() true；不匹配 → 日志 &#91;DISTRO-VERIFY-FAILED&#93; false。
   - EphemeralIpPortClientManager.verifyClient：client 存在且 revision 相等（或远端版本 0）→ NamingExecuteTaskDispatcher.dispatchAndExecuteTask(clientId, new ClientBeatUpdateTask(client)) 续实例心跳与 lastUpdatedTime，true；不匹配 false。
3. 对端返回 ResponseCode.SUCCESS → 源端 DistroVerifyCallbackWrapper.onResponse 成功；返回 FAIL → 源端发布 ClientVerifyFailedEvent(clientId, targetServer)；DistroClientDataProcessor.onEvent 进 syncToVerifyFailedServer：isInvalidClient 通过则 distroProtocol.syncToTarget(distroKey, ADD, targetServer, 0L)。
4. 0 延迟 ADD 任务被延迟引擎扫描后构造 DistroSyncChangeTask（action 为 ADD 但处理器与 CHANGE 共用 DistroSyncChangeTask，发送时 type 取 storage 返回的 CHANGE），把源节点最新 client 全量推给失败的 target；target 重新 processData 更新实例/revision。若 verify 请求异常（超时/网络异常），DistroVerifyCallbackWrapper.onException 只回调 onFailed，不发布修复事件，等下一轮 5s verify（同时该失败会计入 DistroRecord.verifyFail）；若源节点到目标节点不可达，DistroClientTransportAgent 的 checkTargetServerStatusUnhealthy 也会拦截并 fail。
5. 观察：verify 是 **每个负责 client 每个远端成员** 一条 DistroVerifyExecuteTask 的任务（按 targetServer+type 聚合到执行池），大规模 client 时 verify 量为 负责 client 数 × 远端节点数，默认 5s 一轮；这也是 N4 的容量边界（N8 再展开容量治理）。

### 4.3 启动/重启时的快照加载（warmup）

1. DistroProtocol 构造在集群模式提交 DistroLoadDataTask；任务先等 memberManager.allMembersWithoutSelf() 非空、再等 getDataStorageTypes() 非空（每 1s 轮询），然后对每个类型执行 loadAllDataSnapshotFromRemote。
2. 对每个远端成员：DistroClientTransportAgent.getDatumSnapshot(address) → 远端 DistroDataRequestHandler(SNAPSHOT) → DistroProtocol.onSnapshot(TYPE) → DistroClientDataProcessor.getDatumSnapshot（收集 ephemeral 且非 ConnectionBasedClient 的 client → ClientSyncDatumSnapshot）→ 返回；源端 processSnapshot 反序列化，逐个 handlerClientSyncData（syncClientConnected + upgradeClient）写入本地副本。
3. 任一远端成功即 dataStorage.finishInitial()（`DistroClientDataProcessor.isFinishInitial=true`）并返回；若所有远端都失败/异常，返回 false，run 校验 checkCompleted() 不通过后 GlobalExecutor.submitLoadDataTask(this, 30000ms) 重试。DistroProtocol.isInitialized 在 loadCallback.onSuccess() 才为 true；DistroVerifyTimedTask 在此之前跳过该类型校验。
4. 快照不包含 ConnectionBasedClient（连接 id 只对源节点有意义），也不包含 persistent client（CP/N5）；因此**gRPC 临时实例的新节点发现依靠 N2 的注册/订阅重新建立，不是 Distro 快照**。新节点上线后 DistroMapper 的 healthyList 更新，IpPortBasedClient 的哈希归属可能迁移；旧负责节点的副本后续按 verify/ownership 自然淘汰/更新（AP 模式允许迁移窗口内的短暂不一致）。

### 4.4 断连与删除

1. 2.x gRPC 客户端连接断开：ConnectionBasedClientManager.clientDisconnected 移除 client → client.release() → 发布 ClientDisconnectEvent(client, isResponsible) 与 ClientReleaseEvent。负责人（isResponsibleClient 即 isNative）的 ClientDisconnectEvent 被 DistroClientDataProcessor 消费 → distroProtocol.sync(DistroKey(clientId, TYPE), DELETE) → 延迟 1000ms 后 DistroSyncDeleteTask 发空 DELETE（DistroSyncDeleteTask 只放 key/type，不读 storage）。
2. 对端 DistroDataRequestHandler 收到 DELETE → DistroProtocol.onReceive → DistroClientDataProcessor.processData 的 DELETE 分支：clientManager.clientDisconnected(deleteClientId)，副本 Client 被移除、释放，并发布 ClientDisconnectEvent/ClientReleaseEvent；本地 ClientServiceIndexesManager 清理 publisher/subscriber 索引 → ServiceChangedEvent → N2 推送最新空快照/服务变化（ServiceChangedEvent 推送给订阅者）。
3. 非负责副本的 ClientDisconnectEvent 在处理器入口被 isInvalidClient 过滤，不会再次发起 DELETE 回环；HTTP 1.x IpPortBasedClient 的断连/心跳超时删除同理经 ClientChangedEvent/ClientDeregisterServiceEvent 触发 N3 的 30s 实例删除与 DistroClientDataProcessor 的 CHANGE（N3：ExpiredInstanceChecker 直接 client.removeServiceInstance + ClientDeregisterServiceEvent/InstanceMetadataEvent；removeServiceInstance 在 AbstractClient 里发布 ClientChangedEvent，负责节点再同步 CHANGE）。
4. 注意 DistroClientDataProcessor.processData(DELETE) 直接按 deleteClientId 调 clientDisconnected，不校验本地是否为负责副本；对端收到源节点负责的 DELETE 后只要本地有该 client 副本就清理，属于预期。

![图 3 · Distro 副本一致性状态与失败分支：重试、verify、快照](04-Distro最终一致-figs/fig3-distro-failure.png)

### 4.5 失败/边界速查

| 场景 | 源码行为 | 处理/排查 |
|---|---|---|
| 副本稍后才看到变更 | 延迟任务 1s + 引擎 100ms 扫描 + 异步 RPC；同 key 合并 | 正常 1–2s 最终一致；看 &#91;DISTRO-START&#93;/&#91;DISTRO-END&#93;、DistroRecord.successfulSyncCount |
| 同步失败/响应 FAIL | 回调 onFailed 或 doExecute false/异常 → handleFailedTask → DistroClientTaskFailedHandler 延迟 3s 重试；目标非 UP/RPC 不可用也会失败 | 看 &#91;DISTRO-FAILED&#93;/failedSyncCount、目标节点状态和集群 RPC；网络恢复后重试收敛 |
| 漏掉变更（丢包/节点抖动） | 5s verify 发送 revision；对端 revision 不匹配或 client 缺失 → FAIL 响应 → ClientVerifyFailedEvent → 源端 0 延迟 ADD 补发完整 client | 看 &#91;DISTRO-VERIFY-FAILED&#93;、failedVerifyCount、NamingTpsMonitor.distroVerifyFail、&#91;Client-Add&#93; |
| verify 超时/网络异常 | DistroVerifyCallbackWrapper.onException 只回调 onFailed，**不发** ClientVerifyFailedEvent，不立即补发 | 等下一轮 5s verify；查 verify 超时 3000ms、线程池/网络；不能只等修复事件 |
| 新节点启动一直没数据/verify 跳过 | DistroLoadDataTask 等 peer 列表/storage 注册；snapshot 全部失败按 30s 重试；isFinishInitial=false 时 verify 跳过 | 看 &#91;DISTRO-INIT&#93;：等待 server list/storage、SNAPSHOT 超时（30s）、DistroProtocol.isInitialized |
| 新节点看不到 gRPC 实例 | getDatumSnapshot 排除 ConnectionBasedClient 和 persistent | 设计如此：gRPC 实例依赖连接/重连重注册，不通过快照复制 |
| 客户端换节点后无推送 | ClientSyncData 不含 subscribers；订阅是连接本地状态（N2） | 确认客户端重新 subscribe、新节点 subscribeService/subscriberIndexes；Distro 只复制 publisher |
| 两节点都写同一 client / 旧数据覆盖 | 仅负责节点同步（isNative 或 DistroMapper.responsible）；AP 无 quorum，分区/误判时存在写窗口 | 查 DistroMapper 的 healthyList 是否一致、distroEnabled、节点成员/网络；恢复后用 verify 收敛；强一致找 N5 |
| IpPortBasedClient 副本被 5s cleaner 删 | ExpiredClientCleaner：无发布 >30s 且（无订阅或 >10s），或整体 >3min；verify 成功会调度 ClientBeatUpdateTask 续期 | 查 EphemeralIpPortClientManager.verifyClient revision 与 ClientBeatUpdateTask；区分 N3 的 ConnectionBasedClient 3min 规则 |
| HTTP @CanDistro 请求转发/400 | DistroFilter 非负责节点按 mapSrv HTTP 代理（2s 超时）；peer UA 拒绝二次代理 | 看 &#91;DISTRO-FILTER&#93;/DistroMapper；2.x 内部数据同步走 RPC，不走此 filter |

## 五、设计取舍

- **AP 最终一致 vs CP 强一致**：Distro 无 quorum/leader，单节点可写、分区可短暂双写，靠 revision verify 修复；换来临时实例注册发现在多数派不可用时仍可用。代价是跨节点延迟窗口（正常 1–2s，故障叠加 verify/重试）和 `DistroMapper.healthyList` 不一致时的冲突可能；持久实例走 Raft（N5）；配置等其它数据不在 Distro 范围，避免误用 AP。
- **Push 主路径 + Verify 对账 + Snapshot 冷启动**：纯 push 会丢/落后，纯全量轮询流量大；延迟合并 push 1s、5s 轻量 verify（只带 clientId/revision）、失败才发完整 client、新节点拉 snapshot。代价是 verify 量为 负责 client 数 × 远端节点数（5s 一轮），大集群/大客户端需监控与调参（N8），故障修复有秒级延迟。
- **延迟合并 + 执行时取最新数据**：DistroDelayTask 同 key 合并保留最新动作，DistroSyncChangeTask 执行时才 getData，避免把旧事件 payload 推成最终状态；代价是传播至少一个 syncDelay 周期，且删除后用 ADD/CHANGE 反复切换时依赖合并规则与顺序（DistroKey 含 targetServer，同目标同 key 才合并）。
- **只同步 publisher、不同步 subscriber**：数据面更小、无订阅回环；订阅是连接本地状态，客户端重连/换节点重新 subscribe（N2）；代价是切换节点需重新订阅，且新节点不能代替旧连接保持推送。ConnectionBasedClient 也不进 snapshot，连接 id 只对源节点有意义；IpPortBasedClient 可由快照恢复副本。
- **异步回调 + 延迟重试 vs 同步**：ClusterRpcClientProxy.asyncRequest 加超时避免阻塞业务线程，失败按 3s 重试且同 key 合并避免风暴；代价是链路跨异步线程、异常（verify onException）不会触发即时补发，只能等下一轮 verify，因此监控必须区分"响应 FAIL 修复"与"请求异常/超时"。supportCallbackTransport=false 的 transport 才走同步 doExecute（2.x DistroClientTransportAgent 恒为 true）。
- **旧 HTTP DistroFilter 保留**：@CanDistro HTTP 接口仍按 DistroMapper 代理分流；2.x 数据复制走内部 RPC，排障不要把它当 Distro 主链路；代理有 2s 超时与 peer UA 防循环，HTTPS/鉴权/网络策略变化时容易成为兼容接口瓶颈。

## 六、生产视角

### 6.1 默认值速查（Nacos 2.5.5）

| 项 | 默认值 | 配置键/源码 |
|---|---|---|
| Distro 同步延迟 | 1000ms | DistroConstants.DEFAULT_DATA_SYNC_DELAY_MILLISECONDS；nacos.core.protocol.distro.data.sync.delayMs；DistroProtocol.sync |
| Distro 同步超时 | 3000ms | nacos.core.protocol.distro.data.sync.timeoutMs；DistroRpcCallbackWrapper.getTimeout() |
| Distro 同步重试延迟 | 3000ms | nacos.core.protocol.distro.data.sync.retryDelayMs；DistroClientTaskFailedHandler.retry |
| Distro verify 周期/超时 | 5000ms / 3000ms | nacos.core.protocol.distro.data.verify.intervalMs / verify.timeoutMs；DistroVerifyTimedTask/DistroVerifyCallbackWrapper |
| Distro 快照加载重试/超时 | 30000ms / 30000ms | nacos.core.protocol.distro.data.load.retryDelayMs / load.timeoutMs；DistroLoadDataTask/getDatumSnapshot |
| 延迟引擎扫描周期 | 100ms | NacosDelayTaskExecuteEngine 默认 scheduleWithFixedDelay(..., 100, 100, MILLISECONDS) |
| Distro 开关/成员过期配置 | distroEnabled=true；distroServerExpiredMillis=10s；distroThreshold=0.7F（SwitchDomain 字段；v2 复制链路主要用 distroEnabled） | SwitchDomain |
| 客户端副本过期 | `ClientConfig.clientExpiredTime=3min`（nacos.naming.client.expired.time）；IpPortBasedClient 另有 30s 空发布/10s 空订阅/3min 规则 | ClientConstants、ClientConfig、ConnectionBasedClientManager、EphemeralIpPortClientManager |
| 数据范围/类型 | TYPE="Nacos:Naming:v2:ClientData"；ClientSyncData 含 clientId/attributes(REVISION)/namespaces/groupNames/serviceNames/instancePublishInfos/batchInstanceData；无 subscribers | DistroClientDataProcessor.TYPE、ClientSyncData、AbstractClient.generateSyncData |
| RPC 入口/operation | DistroDataRequestHandler：VERIFY/SNAPSHOT/ADD/CHANGE/DELETE/QUERY；@InvokeSource(RemoteConstants.LABEL_SOURCE_CLUSTER) | DistroDataRequestHandler、DistroDataRequest |
| HTTP 路由代理超时 | 连接 2000ms、读 2000ms；@CanDistro 才生效 | DistroFilter |

### 6.2 监控与排障清单

- **同步/重试**：DistroRecord 的 totalSyncCount/successfulSyncCount/failedSyncCount/failedVerifyCount；NamingTpsMonitor.distroSyncSuccess/Fail、distroVerifySuccess/Fail；&#91;DISTRO-START&#93;→&#91;DISTRO-END&#93; 延迟、延迟引擎/执行池积压与拒绝。
- **verify**：&#91;DISTRO-VERIFY-FAILED&#93;（local/remote revision）、ClientVerifyFailedEvent、DistroVerifyTimedTask 跳过日志（storage 未 finishInitial）；估算 verify QPS = 负责 client 数 × 远端节点数 / 5s，关注大客户端/大集群。
- **启动加载**：&#91;DISTRO-INIT&#93;（等待 server list/storage、snapshot 耗时/大小/结果、失败重试）、DistroProtocol.isInitialized、DistroClientDataProcessor.isFinishInitial；SNAPSHOT 超时 30s、远端 DistroDataRequestHandler 可用性。
- **一致性核对**：对比各节点 publisherIndexes、Client.revision、实例数；看 &#91;Client-Add&#93;/&#91;Client-Delete&#93;、upgradeClient 是否执行、verify 失败后 revision 是否更新；区分副本本地状态与客户端订阅快照（N2）。
- **常见故障**：① 单节点视图落后：查节点 UP/RPC、&#91;DISTRO-FAILED&#93;/verify timeout，必要时等 verify 或确认 ClientVerifyFailedEvent 补发；② verify 失败无补发：确认是 FAIL 响应（会补发）还是异常/超时（不发事件，等下一轮）；③ 新节点启动无数据：看 &#91;DISTRO-INIT&#93; 卡点与 SNAPSHOT；④ 换节点无推送：查客户端重新 subscribe；⑤ 误把 Distro 当持久实例/配置通道：检查 !ephemeral 过滤，持久实例查 Raft/N5；⑥ 延迟/verify 压力大：评估 syncDelayMillis/verifyIntervalMillis、扩容节点、查 RPC 网络，不要只靠放大超时掩盖问题。

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| Distro 同步哪些数据？ | 负责节点的 ephemeral Client 发布实例 + revision + 批量实例（ClientSyncData）；不同步 subscribers 与 persistent | `DistroClientDataProcessor.isInvalidClient`、AbstractClient.generateSyncData |
| 谁负责发起？ | isResponsibleClient：ConnectionBasedClient 仅 isNative；IpPortBasedClient 由 DistroMapper.responsible 哈希；非负责副本事件被过滤防回环 | DistroClientDataProcessor、ConnectionBasedClientManager、EphemeralIpPortClientManager、DistroMapper |
| 为什么延迟/怎么合并？ | DistroProtocol.sync 默认 delay 1000ms 入 DistroDelayTaskExecuteEngine（100ms 扫描）；同 key DistroDelayTask.merge 保留最新动作；执行时取最新数据 | DistroProtocol、DistroDelayTask、NacosDelayTaskExecuteEngine、DistroSyncChangeTask |
| 失败怎么重试？ | AbstractDistroExecuteTask 失败/回调 onFailed → DistroClientTaskFailedHandler.retry 延迟 3000ms 再入队 | AbstractDistroExecuteTask、DistroClientTaskFailedHandler |
| verify 做什么/如何修复？ | 每 5s 发 DistroClientVerifyInfo(clientId, revision)；对端匹配则续期，不匹配/缺失返回 FAIL → 源端发布 ClientVerifyFailedEvent → ADD delay=0 补发完整 client；异常/超时不发事件，等下一轮 | DistroVerifyTimedTask、DistroClientTransportAgent、DistroClientDataProcessor |
| 两类 client 的 verify 差异？ | ConnectionBasedClient 匹配后 setLastRenewTime()；IpPortBasedClient 匹配后调度 ClientBeatUpdateTask 刷新实例心跳与 client lastUpdatedTime | ConnectionBasedClientManager、EphemeralIpPortClientManager.verifyClient |
| 启动怎么加载？ | DistroLoadDataTask 等 peer/storage，逐个远端 getDatumSnapshot→processSnapshot，任一成功 finishInitial；失败 30s 重试；快照排除 ConnectionBasedClient 与 persistent | DistroProtocol、DistroLoadDataTask、DistroClientDataProcessor.getDatumSnapshot |
| 断连如何传播？ | 负责节点 ClientDisconnectEvent → sync DELETE（delay 1s）→ DistroSyncDeleteTask → 对端 processData(DELETE) → clientDisconnected 清副本；副本事件被 isInvalidClient 过滤 | DistroClientDataProcessor、DistroSyncDeleteTask、DistroDataRequestHandler |
| 为什么不复制 subscribers？ | 订阅是连接本地状态，换节点/重连后重新 subscribe；ClientSyncData 无 subscriber 字段 | AbstractClient.generateSyncData、ClientSyncData、N2 doSubscribe |
| 为什么不能替代 Raft？ | AP 无 quorum，分区/健康列表不一致可双写与短暂不一致，靠 verify 收敛；持久实例要 CP 强一致，走 Raft（N5）；配置等不走 Distro | DistroProtocol/DistroMapper、isInvalidClient |

## 八、写在最后

Nacos 2.5.5 的 Distro 协议记住"**一个处理器 + 三个时间尺度 + 两条校验**"：DistroClientDataProcessor 只同步负责节点的 ephemeral client 发布数据（无 subscribers/persistent），ClientChangedEvent/ClientDisconnectEvent 触发延迟 1s 合并推送与删除；verify 每 5s 用 DistroClientVerifyInfo(clientId, revision) 对账，失败响应触发 0 延迟 ADD，异常走下一轮；同步失败 3s 重试；启动快照加载失败 30s 重试且只恢复 ephemeral IpPortBasedClient，ConnectionBasedClient 不进快照。DistroMapper 对 IpPortBasedClient 做排序健康列表哈希，ConnectionBasedClient 由 native 连接决定；`ConnectionBasedClient.verifyClient` 续 lastRenewTime，EphemeralIpPortClientManager.verifyClient 调度 ClientBeatUpdateTask 续实例心跳，正好接上 N3 的 3 分钟副本过期与 15s/30s 心跳链。

下一篇 **N5 · Raft 与 CP：持久实例如何走多数派提交**，从 Nacos 的 ProtocolManager/JRaftServer/CPProtocol、PersistentClientOperationServiceImpl/PersistentHealthStatusSynchronizer 讲清 Distro（AP）与 Raft（CP）的边界：哪些请求走 N4 的最终一致，哪些必须走 Raft 多数派提交；PersistentInstanceRequestHandler 与 N3 的 PersistentHealthStatusSynchronizer 如何把持久实例健康状态写入 CP 并同步到全集群；以及 Nacos 2.5.5 里 CP 读写的延迟、重试、快照与恢复。

> **本文校验**：Nacos 2.5.5（tag 2.5.5，commit e3c8420a30f59286cb282856320f58785bb87591）；代码片段来自对应源码文件节选，默认值来自 DistroConstants、DistroConfig、DistroMapper、DistroClientDataProcessor、DistroDelayTask/DistroClientTaskFailedHandler、NacosDelayTaskExecuteEngine、EphemeralIpPortClientManager、DistroVerifyTimedTask、DistroLoadDataTask、DistroFilter、SwitchDomain 等；2.x 的 AP 数据复制（Distro）与 CP（Raft）为不同一致性协议，N4 仅覆盖 Distro 客户端数据路径，持久实例强一致在 N5 展开、配置管理在 N6 展开。
