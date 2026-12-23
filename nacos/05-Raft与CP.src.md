# Nacos 源码深挖 ⑤/8 · Raft 协议：CP 模式、持久实例与配置一致性

**Nacos 2.5.5 的 CP 不是"所有数据都走 Raft"，也不是在 Distro 与 Raft 之间运行时自动切换：它按数据类型与入口静态分流。** 持久实例请求从 `PersistentInstanceRequestHandler` 进入，服务/实例元数据从 `NamingMetadataOperateService` 进入，二者都写 `CPProtocol`；默认实现是 `JRaftProtocol`，由 `ProtocolManager.getCpProtocol()` 在首次使用时初始化，配置 `RaftConfig` 的成员地址是 `ip:(成员 HTTP 端口 - 1000)`（8848→7848），一个 group 一套独立的 `RaftGroupService`/日志/状态机/快照。Naming 在 2.5.5 注册了 3 个 Raft group：`naming_persistent_service_v2`（`PersistentClientOperationServiceImpl`）、`naming_service_metadata`（`ServiceMetadataProcessor`）、`naming_instance_metadata`（`InstanceMetadataProcessor`）。写请求 `protocol.write(WriteRequest)` → `JRaftProtocol.writeAsync` → `JRaftServer.commit`：leader 直接 `applyOperation`，follower 通过 `cliClientService` 把请求转给 leader；多数派复制提交后 `NacosStateMachine.onApply` 调 `RequestProcessor4CP.onApply`，持久实例落到 `PersistentIpPortClientManager` + `PersistentIpPortClient`，元数据落到 `NamingMetadataManager`，并发布 `ClientRegisterServiceEvent`/`ClientDeregisterServiceEvent`/`InstanceMetadataEvent`/`ServiceChangedEvent` 供 N2 推送。读取方面，`PersistentClientOperationServiceImpl.onRequest` 抛 `UnsupportedOperationException`、元数据 processor 的 `onRequest` 返回 null：业务读取走本地已 apply 的 `ServiceStorage`/`NamingMetadataManager`，不通过 CP ReadIndex（写成功只保证 leader 已 apply，follower 本地读可能短暂滞后）。快照由每个 processor 的 `SnapshotOperation` 提供：`PersistentInstanceSnapshotOperation` 导出 `clientManager.showClients()` 的 `ClientSyncData` 为 `persistent_instance.zip`，元数据导出 `service_metadata.zip`/`instance_metadata.zip`，都带 CRC64 校验；JRaft 默认每 30 分钟做快照。**配置模块在 2.5.5 默认 DB 持久化路径下不是 JRaft：** `ConfigOperationService` 先写 DB，再 `ConfigChangePublisher.notifyConfigChange(ConfigDataChangeEvent)`；集群通知由 `ConfigClusterRpcClientProxy.syncConfigChange` 发 `ConfigChangeClusterSyncRequest` 给其它节点，对端 `ConfigChangeClusterSyncRequestHandler`（普通 `RequestHandler`，不是 `RequestProcessor4CP`）收到后 `dumpService.dump(...)`（N6 展开）。Distro（N4）只负责 ephemeral 实例复制；`PersistentIpPortClientManager.isResponsibleClient` 恒 true（注释明确"持久实例依赖 Raft，任何节点都可处理请求"），`PersistentIpPortClientManager.verifyClient`/`syncClientConnected` 抛 `UnsupportedOperationException`，所以 persistent 数据不进 Distro/verify/snapshot 流程。持久实例没有心跳/连接生命周期：连接断了、客户端离线，Raft 状态仍在；健康检查（N3 `PersistentHealthStatusSynchronizer`）通过 `updateInstance` 以 CP 写回全集群。本文也纠正总纲"配置一致性=JRaft"的直觉：JRaft CP 承载的是 **naming 持久实例 + 服务/实例元数据**；配置一致性是 DB + 本地 dump + 集群变更通知，两者边界在 N5/N6 分开讲。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Nacos 子系列共 8 篇（核心 5 + 扩展 3），本文是第 5 篇（核心篇）：Raft/CP。N1 建立 Service/Cluster/Instance 双模型与元数据字段；N2 走通临时实例 gRPC 注册、订阅、推送；N3 讲连接过期、HTTP 心跳与持久健康探测；N4 讲 Distro 的 AP 复制；N5 补齐 CP 侧：`CPProtocol`/`JRaftProtocol`/`JRaftServer`/`NacosStateMachine`、持久实例处理器与 `PersistentClientOperationServiceImpl`、`ServiceMetadataProcessor`/`InstanceMetadataProcessor`、`PersistentHealthStatusSynchronizer`、快照与故障恢复，并划清配置一致性边界。N6 将展开配置发布、监听长轮询、灰度与 Apollo 对比。
>
> **源码版本**：Alibaba Nacos **2.5.5**（tag `2.5.5`，commit `e3c8420a30f59286cb282856320f58785bb87591`）。涉及 `consistency` 模块的 `ConsistencyProtocol`/`CPProtocol`/`RequestProcessor`/`RequestProcessor4CP`；`core` 模块的 `ProtocolManager`、`JRaftProtocol`、`JRaftServer`、`RaftConfig`、`RaftSysConstants`、`RaftOptionsBuilder`、`RaftExecutor`、`JRaftMaintainService`、`NacosStateMachine`、`NacosClosure`、`MemberUtil`；`naming` 模块的 `PersistentInstanceRequestHandler`、`PersistentClientOperationServiceImpl`、`PersistentIpPortClientManager`、`PersistentIpPortClientFactory`、`PersistentInstanceSnapshotOperation`、`NamingMetadataOperateService`、`ServiceMetadataProcessor`、`InstanceMetadataProcessor`、`ServiceMetadataSnapshotOperation`、`InstanceMetadataSnapshotOperation`、`AbstractMetadataSnapshotOperation`、`PersistentHealthStatusSynchronizer`、`Constants`；`config` 模块的 `ConfigOperationService`、`ConfigChangePublisher`、`ConfigClusterRpcClientProxy`、`ConfigChangeClusterSyncRequestHandler`；以及 N2/N3 的 `InstanceRequestHandler`、`NamingMetadataManager`、`ServiceStorage`、`ClientServiceIndexesManager`。
>
> **先纠正六个高频误区**：① "Nacos 2.x 所有数据都走 Raft"——ephemeral 实例走 Distro AP（N4），persistent 实例和命名/实例元数据走 JRaft CP，配置默认走 DB+notify/dump，不在同一协议里。② "Distro 和 Raft 会按节点健康自动切换"——2.5.5 是入口按数据类型分流：`InstanceRequestHandler`（ephemeral）→ Distro；`PersistentInstanceRequestHandler`（persistent）→ `PersistentClientOperationServiceImpl` → CP；`NamingMetadataOperateService` → CP；`PersistentIpPortClientManager.isResponsibleClient` 恒 true，任何节点接收持久请求后由 JRaft 提交/转发，不存在 Distro↔Raft 运行期切换。③ "配置一致性也走 JRaft"——默认 DB 路径下 `ConfigChangeClusterSyncRequestHandler` 只是 `RequestHandler`，不是 `RequestProcessor4CP`，不加入 `naming_persistent_service_v2`/元数据 Raft group；配置先写 DB 再 notify/dump。④ "JRaft 只有一个全局 group"——`JRaftServer.multiRaftGroup` 按 processor 的 `group()` 创建多组，Nacos 2.5.5 naming 有 `naming_persistent_service_v2`、`naming_service_metadata`、`naming_instance_metadata` 三组，各自有 `RaftGroupService`、日志、状态机、leader、快照。⑤ "follower 会直接拒绝写"——`JRaftServer.commit` 对非 leader 走 `invokeToLeader` 转发给 leader，再由 leader Raft 提交；`JRaftProtocol.write` 等 10s、RPC 请求超时 5s。⑥ "CP 写成功后任意节点立刻能通过 CP ReadIndex 读到"——`PersistentClientOperationServiceImpl.onRequest` 不支持、元数据 processor `onRequest` 返回 null，业务读本地已 apply 状态；follower 本地读可能短暂落后 leader，ReadIndex 读路径（默认 `ReadOnlySafe`）存在于 `JRaftServer.get`，但这两类 processor 实际不走它。

---

## 一、先说人话：谁走 JRaft/CP，谁走 Distro/DB

| 数据/入口 | 请求入口 | 一致性协议 | Raft group/路径 | 落地状态与事件 |
|---|---|---|---|---|
| 临时实例注册/心跳/发现 | `NamingGrpcClientProxy`/`InstanceRequestHandler`（N2） | **Distro AP**（N4） | 无 Raft group | `ConnectionBasedClient`/`IpPortBasedClient` + 索引 + 推送 |
| 持久实例注册/更新/注销 | `PersistentInstanceRequestHandler` → `PersistentClientOperationServiceImpl` | **JRaft CP** | `naming_persistent_service_v2` | `PersistentIpPortClientManager`/`IpPortBasedClient`；`ClientRegisterServiceEvent`/`ClientDeregisterServiceEvent`/`InstanceMetadataEvent` |
| 持久实例健康状态 | N3 `HealthCheckTaskV2` 结果 → `PersistentHealthStatusSynchronizer` → `updateInstance` | **JRaft CP** | `naming_persistent_service_v2`（CHANGE） | `onApply` CHANGE 更新实例 `healthy` -> events → N2 推送 |
| 服务元数据（protectThreshold/selector/clusters） | `NamingMetadataOperateService.updateServiceMetadata/addClusterMetadata/delete...` | **JRaft CP** | `naming_service_metadata` | `ServiceMetadataProcessor` → `NamingMetadataManager`；`ServiceChangedEvent`（N2 推送/保护阈值 N3） |
| 实例元数据（weight/enabled/extendData） | `NamingMetadataOperateService.updateInstanceMetadata/delete...` | **JRaft CP** | `naming_instance_metadata` | `InstanceMetadataProcessor` → `NamingMetadataManager` + `ServiceChangedEvent(service,true)` |
| 配置发布/变更 | `ConfigOperationService.publishConfig` | 默认 DB + 集群通知/dump | 非 JRaft group | DB 持久化 → `ConfigDataChangeEvent` → `ConfigChangeClusterSyncRequest` → `dumpService.dump`（N6） |
| 启动/重启恢复 | Raft 日志回放 + 快照 load | JRaft | 每个 group 独立目录/快照 | `NacosStateMachine.onSnapshotLoad` + persisted instance/metadata snapshot ops |

**一句话记法**：ephemeral 看 Distro（N4），persistent + naming metadata 看 JRaft（N5），config 看 DB+notify/dump（N6）。数据进哪条链由入口/Service 的 `ephemeral` 决定，不由节点健康动态切换。

---

## 二、背景：为什么持久实例与元数据必须走 CP

1. **临时实例要 AP 可用性，持久实例要强一致**：临时实例绑定连接/心跳，客户端可随时重新注册，Distro 最终一致足够（N4）；持久实例注册后不随连接断开自动删，客户端离线仍要存在，服务端要保证"任何节点都能接受写，但所有节点按同一顺序 apply"，所以用 Raft 多数派提交 + 复制状态机；`PersistentInstanceRequestHandler` 对任意节点构造 `Service.newService(..., false)`，`PersistentIpPortClientManager.isResponsibleClient` 恒 true 也是这个设计。
2. **服务/实例元数据是全集群共享配置**：`ServiceMetadata.protectThreshold`/`selector`/`clusters` 和 `InstanceMetadata.weight`/`enabled`/`extendData` 影响所有节点的实例过滤、保护阈值与健康探测（N1/N3）；若各节点自行修改，会出现同一服务在不同节点选择/权重不同；`NamingMetadataOperateService` 把修改封装为 `MetadataOperation<T>` 的 `WriteRequest`，按服务/实例元数据 group 写入 CP，Raft 顺序 apply，再通过事件驱动 N2 推送一致。
3. **多 Raft group 隔离状态机**：`JRaftServer.createMultiRaftGroup` 为每个 `RequestProcessor4CP` 的 `group()` 创建独立 `RaftGroupService`/日志/快照，避免"所有业务挂在同一个状态机/一串日志上"：持久实例、服务元数据、实例元数据互不阻塞，组内串行 apply、组间并行；代价是每组要单独选主/心跳/日志/快照，资源与运维复杂度上升。
4. **写转发、多数派提交、状态机 apply**：Raft 写只能由 leader 发起日志复制；`JRaftServer.commit` 在 follower 上通过 `cliClientService` 把请求异步转给 `RouteTable` 中的 leader；leader 把请求 `node.apply` 进日志/状态机；多数派持久化日志后提交并 apply；`JRaftProtocol.write` 最多等 10s、RPC 转发超时默认 5s；无 leader/多数派不可用时写失败（NacosRuntimeException SERVER_ERROR），不会像 Distro 那样"先返回、稍后收敛"。
5. **读路径的取舍**：`JRaftServer.get` 提供 ReadIndex（默认 `ReadOnlySafe`）线性读：leader 确认当前 commit index 后再执行 `processor.onRequest`，失败回退到 leader 读；但 Nacos 2.5.5 的持久实例/元数据 processor 的 `onRequest` 不支持/返回 null，业务查询（`ServiceStorage`、`NamingMetadataManager`）直接读本节点已 apply 的内存状态，写后通过事件/推送让各节点追平；因此 CP 保证的是写入的提交顺序与状态机一致性，不保证任意节点瞬时读到最新（ follower apply 滞后是窗口）。
6. **快照与恢复**：Raft 日志无限增长不可接受；`NacosStateMachine` 在周期快照或维护命令 `doSnapshot` 时调用每个 processor 的 `SnapshotOperation`，生成 zip + CRC64；新节点/重启通过最新快照 + 后续日志回放恢复。快照大小与恢复时长随 persistent client/元数据规模增长，是 N5/N8 的容量点。
7. **配置为什么另走一条路**：配置模块以 DB 为持久化源、本地 dump/cache 为读取源，发布时先写 DB 再 `ConfigChangePublisher.notifyConfigChange` 发 `ConfigDataChangeEvent`，由 `ConfigClusterRpcClientProxy.syncConfigChange` 通知其它节点拉取/dump；`ConfigChangeClusterSyncRequestHandler` 是普通 `RequestHandler`，不是 `RequestProcessor4CP`，不参与 JRaft 多数派提交。代价/收益是 DB 强持久 + 异步集群通知带来最终一致窗口，N6 会讲 dump、长轮询、灰度和与 Apollo 的差异。

---

## 三、核心数据结构与源码

![Nacos Raft/CP：多 Raft group、写提交、状态机与快照恢复](05-Raft与CP-figs/fig1-raft.png)

### 3.1 CP/JRaft 基础层：`RaftSysConstants` / `ProtocolManager` / `JRaftProtocol`

`RaftSysConstants` 给出 JRaft 默认参数（`nacos.core.protocol.raft` 下）：选举超时 5000ms、快照间隔 30 分钟、CLI 线程 4、读模式 `ReadOnlySafe`、Raft RPC 请求超时 5000ms、每 RPC 最大字节 128K：

```java
    public static final int DEFAULT_ELECTION_TIMEOUT = 5000;
    
    /**
     * {@link RaftSysConstants#RAFT_SNAPSHOT_INTERVAL_SECS}
     */
    public static final int DEFAULT_RAFT_SNAPSHOT_INTERVAL_SECS = 30 * 60;
    
    /**
     * {@link RaftSysConstants#RAFT_CLI_SERVICE_THREAD_NUM}
     */
    public static final int DEFAULT_RAFT_CLI_SERVICE_THREAD_NUM = 4;
    
    /**
     * {@link RaftSysConstants#RAFT_READ_INDEX_TYPE}
     */
    public static final String DEFAULT_READ_INDEX_TYPE = "ReadOnlySafe";
    
    /**
     * {@link RaftSysConstants#RAFT_RPC_REQUEST_TIMEOUT_MS}
     */
    public static final int DEFAULT_RAFT_RPC_REQUEST_TIMEOUT_MS = 5000;
```

其余默认值：最大日志条目 1024、单条 RPC body 512K、append buffer 256K、最大随机选举延迟 1000ms、心跳因子 10、apply 批量 32、日志/元数据 fsync（`sync=true`, `sync_meta=false`）、disruptor buffer 16384、replicator pipeline true、最大 in-flight 256、log checksum false；`RaftExecutor` 默认 raft-core 8 线程、raft-cli 4 线程、common 调度 8、snapshot 线程 = core/2=4。

`ProtocolManager` 管理 CPProtocol/APProtocol 生命周期：CP 成员地址用 `ip + ":" + MemberUtil.calculateRaftPort(member)`（`calculateRaftPort = member.getPort() - 1000`，默认 8848→7848）；`getCpProtocol()` 首次调用才延迟初始化 `CPProtocol`、解析 `RaftConfig` 注入 self/members 并调用 `init`，`getApProtocol()` 对称；成员变化事件通过 `ProtocolExecutor` 分发到 AP/CP 的 `memberChange`：

```java
    public static Set<String> toCPMembersInfo(Collection<Member> members) {
        Set<String> nodes = new HashSet<>();
        members.forEach(member -> {
            final String ip = member.getIp();
            final int raftPort = MemberUtil.calculateRaftPort(member);
            nodes.add(ip + ":" + raftPort);
        });
        return nodes;
    }
    
    public CPProtocol getCpProtocol() {
        if (!cpInit){
            synchronized (cpLock) {
                if (!cpInit) {
                    initCPProtocol();
                    cpInit = true;
                }
            }
        }
        return cpProtocol;
    }
```

`JRaftProtocol` 是 `CPProtocol` 默认实现：构造时创建 `JRaftServer`/`JRaftMaintainService`；`init` 启动 `raftServer.init/start`，向 `NotifyCenter` 注册 `RaftEvent` 订阅者，把 leader/term/cluster/errMsg 写入 `ProtocolMetaData` 并注入 `member.extendVal("raftMetaData", metaData)`；`addRequestProcessors` 触发 `createMultiRaftGroup`；`write` 同步等 10s、`getData` 等 5s、`memberChange` 重试 5 次×100ms；`isReady` 委托 `raftServer.isReady()`，`isLeader(group)` 查对应 group 的 `Node`：

```java
    @Override
    public void addRequestProcessors(Collection<RequestProcessor4CP> processors) {
        raftServer.createMultiRaftGroup(processors);
    }
    
    @Override
    public Response getData(ReadRequest request) throws Exception {
        CompletableFuture<Response> future = aGetData(request);
        return future.get(5_000L, TimeUnit.MILLISECONDS);
    }
    
    @Override
    public CompletableFuture<Response> aGetData(ReadRequest request) {
        return raftServer.get(request);
    }
    
    @Override
    public Response write(WriteRequest request) throws Exception {
        CompletableFuture<Response> future = writeAsync(request);
        // Here you wait for 10 seconds, as long as possible, for the request to complete
        return future.get(10_000L, TimeUnit.MILLISECONDS);
    }
    
    @Override
    public CompletableFuture<Response> writeAsync(WriteRequest request) {
        return raftServer.commit(request.getGroup(), request, new CompletableFuture<>());
    }
    
    @Override
    public void memberChange(Set<String> addresses) {
        for (int i = 0; i < 5; i++) {
            if (this.raftServer.peerChange(jRaftMaintainService, addresses)) {
                return;
            }
            ThreadUtils.sleep(100L);
        }
        Loggers.RAFT.warn("peer removal failed");
    }
```

### 3.2 多 Raft group 与状态机：`JRaftServer` / `NacosStateMachine`

`JRaftServer.createMultiRaftGroup` 在 `Nacos home/data/protocol/raft` 下按 group 建目录，复制独立 `NodeOptions`，为每个 processor 创建 `NacosStateMachine(this, processor)`，设置 `snapshotIntervalSecs`（默认 `1800s`；如果 `processor.loadSnapshotOperate()` 为空则置 0 关闭快照），启动独立 `RaftGroupService`/`Node`，更新 `RouteTable`，异步 `registerSelfToCluster`，并周期 `refreshRouteTable`：

```java
        for (RequestProcessor4CP processor : processors) {
            final String groupName = processor.group();
            if (multiRaftGroup.containsKey(groupName)) {
                throw new DuplicateRaftGroupException(groupName);
            }
            
            // Ensure that each Raft Group has its own configuration and NodeOptions
            Configuration configuration = conf.copy();
            NodeOptions copy = nodeOptions.copy();
            JRaftUtils.initDirectory(parentPath, groupName, copy);
            
            // Here, the LogProcessor is passed into StateMachine, and when the StateMachine
            // triggers onApply, the onApply of the LogProcessor is actually called
            NacosStateMachine machine = new NacosStateMachine(this, processor);
            
            copy.setFsm(machine);
            copy.setInitialConf(configuration);
            
            // Set snapshot interval, default 1800 seconds
            int doSnapshotInterval = ConvertUtils.toInt(raftConfig.getVal(RaftSysConstants.RAFT_SNAPSHOT_INTERVAL_SECS),
                    RaftSysConstants.DEFAULT_RAFT_SNAPSHOT_INTERVAL_SECS);
            
            // If the business module does not implement a snapshot processor, cancel the snapshot
            doSnapshotInterval = CollectionUtils.isEmpty(processor.loadSnapshotOperate()) ? 0 : doSnapshotInterval;
            
            copy.setSnapshotIntervalSecs(doSnapshotInterval);
            Loggers.RAFT.info("create raft group : {}", groupName);
            RaftGroupService raftGroupService = new RaftGroupService(groupName, localPeerId, copy, rpcServer, true);
    
            // Because BaseRpcServer has been started before, it is not allowed to start again here
            Node node = raftGroupService.start(false);
            machine.setNode(node);
            RouteTable.getInstance().updateConfiguration(groupName, configuration);
            
            RaftExecutor.executeByCommon(() -> registerSelfToCluster(groupName, localPeerId, configuration));
            
            // Turn on the leader auto refresh for this group
            Random random = new Random();
            long period = nodeOptions.getElectionTimeoutMs() + random.nextInt(5 * 1000);
            RaftExecutor.scheduleRaftMemberRefreshJob(() -> refreshRouteTable(groupName),
                    nodeOptions.getElectionTimeoutMs(), period, TimeUnit.MILLISECONDS);
            multiRaftGroup.put(groupName, new RaftGroupTuple(node, processor, raftGroupService, machine));
        }
    }
```

Naming 注册的 group（`group()`）：`PersistentClientOperationServiceImpl` → `naming_persistent_service_v2`；`ServiceMetadataProcessor` → `naming_service_metadata`；`InstanceMetadataProcessor` → `naming_instance_metadata`（`Constants` 中定义，另有旧 `naming_persistent_service` 常量）。重复 group 会抛 `DuplicateRaftGroupException`；未知 group 查询抛 `NoSuchRaftGroupException`。

`JRaftServer.commit`：leader 直接 `applyOperation(node, data, closure)`；follower 调 `invokeToLeader(group, data, rpcRequestTimeoutMs, closure)`，通过 `cliClientService.getRpcClient().invokeAsync(leaderIp, request, ...)` 转发，超时/失败通过闭包回填；无 leader 抛 `NoLeaderException`：

```java
    public CompletableFuture<Response> commit(final String group, final Message data,
            final CompletableFuture<Response> future) {
        LoggerUtils.printIfDebugEnabled(Loggers.RAFT, "data requested this time : {}", data);
        final RaftGroupTuple tuple = findTupleByGroup(group);
        if (tuple == null) {
            future.completeExceptionally(new IllegalArgumentException("No corresponding Raft Group found : " + group));
            return future;
        }
        
        FailoverClosureImpl closure = new FailoverClosureImpl(future);
        
        final Node node = tuple.node;
        if (node.isLeader()) {
            // The leader node directly applies this request
            applyOperation(node, data, closure);
        } else {
            // Forward to Leader for request processing
            invokeToLeader(group, data, rpcRequestTimeoutMs, closure);
        }
        return future;
    }
```

`applyOperation` 把请求先加 2 字节类型头（Read/Write tag），封装 `Task` 后 `node.apply(task)`，Raft 日志复制/提交后状态机 `NacosStateMachine.onApply` 执行；`NacosStateMachine.onApply` 中 `iter.done()` 非空走 closure 对应的消息，否则解析日志数据；**follower 上 `iter.done()==null` 的 ReadRequest 被忽略**（`applied++/iter.next()`），`WriteRequest` 调 `processor.onApply`，`ReadRequest` 调 `processor.onRequest`；任何异常最终 `iter.setErrorAndRollback(index - applied, ESTATEMACHINE)`：

```java
    public void applyOperation(Node node, Message data, FailoverClosure closure) {
        final Task task = new Task();
        task.setDone(new NacosClosure(data, status -> {
            NacosClosure.NacosStatus nacosStatus = (NacosClosure.NacosStatus) status;
            closure.setThrowable(nacosStatus.getThrowable());
            closure.setResponse(nacosStatus.getResponse());
            closure.run(nacosStatus);
        }));
        
        // add request type field at the head of task data.
        byte[] requestTypeFieldBytes = new byte[2];
        requestTypeFieldBytes[0] = ProtoMessageUtil.REQUEST_TYPE_FIELD_TAG;
        if (data instanceof ReadRequest) {
            requestTypeFieldBytes[1] = ProtoMessageUtil.REQUEST_TYPE_READ;
        } else {
            requestTypeFieldBytes[1] = ProtoMessageUtil.REQUEST_TYPE_WRITE;
        }
        
        byte[] dataBytes = data.toByteArray();
        task.setData((ByteBuffer) ByteBuffer.allocate(requestTypeFieldBytes.length + dataBytes.length)
                .put(requestTypeFieldBytes).put(dataBytes).position(0));
        node.apply(task);
    }
```

```java
            while (iter.hasNext()) {
                Status status = Status.OK();
                try {
                    if (iter.done() != null) {
                        closure = (NacosClosure) iter.done();
                        message = closure.getMessage();
                    } else {
                        final ByteBuffer data = iter.getData();
                        message = ProtoMessageUtil.parse(data.array());
                        if (message instanceof ReadRequest) {
                            //'iter.done() == null' means current node is follower, ignore read operation
                            applied++;
                            index++;
                            iter.next();
                            continue;
                        }
                    }
                    
                    LoggerUtils.printIfDebugEnabled(Loggers.RAFT, "receive log : {}", message);
                    
                    if (message instanceof WriteRequest) {
                        Response response = processor.onApply((WriteRequest) message);
                        postProcessor(response, closure);
                    }
                    
                    if (message instanceof ReadRequest) {
                        Response response = processor.onRequest((ReadRequest) message);
                        postProcessor(response, closure);
                    }
                } catch (Throwable e) {
                    index++;
                    status.setError(RaftError.UNKNOWN, e.toString());
                    Optional.ofNullable(closure).ifPresent(closure1 -> closure1.setThrowable(e));
                    throw e;
                } finally {
                    Optional.ofNullable(closure).ifPresent(closure1 -> closure1.run(status));
                }
                
                applied++;
                index++;
                iter.next();
            }
        } catch (Throwable t) {
            Loggers.RAFT.error("processor : {}, stateMachine meet critical error: {}.", processor, t);
            iter.setErrorAndRollback(index - applied,
                    new Status(RaftError.ESTATEMACHINE, "StateMachine meet critical error: %s.",
                            ExceptionUtil.getStackTrace(t)));
        }
    }
```

`onSnapshotSave`/`onSnapshotLoad` 遍历 `processor.loadSnapshotOperate()` 得到的 `JSnapshotOperation` 执行保存/加载；`onLeaderStart` 记录 leader/term 并发布 `RaftEvent`（`JRaftProtocol` 订阅更新元数据）；`JRaftServer.isReady()` 在 `strictMode=false` 时只要求 `isStarted`，`strictMode=true` 时还要求每个 group 都有 leader。

```java
    public void onSnapshotSave(SnapshotWriter writer, Closure done) {
        for (JSnapshotOperation operation : operations) {
            try {
                operation.onSnapshotSave(writer, done);
            } catch (Throwable t) {
                Loggers.RAFT.error("There was an error saving the snapshot , error : {}, operation : {}", t,
                        operation.info());
                throw t;
            }
        }
    }
    
    @Override
    public boolean onSnapshotLoad(SnapshotReader reader) {
        for (JSnapshotOperation operation : operations) {
            try {
                if (!operation.onSnapshotLoad(reader)) {
                    Loggers.RAFT.error("Snapshot load failed on : {}", operation.info());
                    return false;
                }
            } catch (Throwable t) {
                Loggers.RAFT.error("Snapshot load failed on : {}, has error : {}", operation.info(), t);
                return false;
            }
        }
        return true;
    }
```

读路径 `JRaftServer.get` 先用 `node.readIndex` 线性读，成功后调 `processor.onRequest`；readIndex 失败/异常时 `readFromLeader` 以 commit 读请求方式走 leader 读取（`ReadOnlySafe` 默认）：

```java
    CompletableFuture<Response> get(final ReadRequest request) {
        final String group = request.getGroup();
        CompletableFuture<Response> future = new CompletableFuture<>();
        final RaftGroupTuple tuple = findTupleByGroup(group);
        if (Objects.isNull(tuple)) {
            future.completeExceptionally(new NoSuchRaftGroupException(group));
            return future;
        }
        final Node node = tuple.node;
        final RequestProcessor processor = tuple.processor;
        try {
            node.readIndex(BytesUtil.EMPTY_BYTES, new ReadIndexClosure() {
                @Override
                public void run(Status status, long index, byte[] reqCtx) {
                    if (status.isOk()) {
                        try {
                            Response response = processor.onRequest(request);
                            future.complete(response);
                        } catch (Throwable t) {
                            MetricsMonitor.raftReadIndexFailed();
                            future.completeExceptionally(new ConsistencyException(
                                    "The conformance protocol is temporarily unavailable for reading", t));
                        }
                        return;
                    }
                    MetricsMonitor.raftReadIndexFailed();
                    Loggers.RAFT.error("ReadIndex has error : {}, go to Leader read.", status.getErrorMsg());
                    MetricsMonitor.raftReadFromLeader();
                    readFromLeader(request, future);
                }
            });
            return future;
        } catch (Throwable e) {
            MetricsMonitor.raftReadFromLeader();
            Loggers.RAFT.warn("Raft linear read failed, go to Leader read logic : {}", e.toString());
            // run raft read
            readFromLeader(request, future);
            return future;
        }
    }
```

### 3.3 持久实例链路：`PersistentInstanceRequestHandler` → `PersistentClientOperationServiceImpl`

客户端 `NamingGrpcClientProxy` 对 `ephemeral=false` 的实例走 `PersistentInstanceRequest`（N2）；服务端 `PersistentInstanceRequestHandler.handle` 构造 `Service.newService(namespace, group, serviceName, false)`，`InstanceUtil.setInstanceIdIfEmpty`，按 REGISTER/DE_REGISTER 生成 `clientId = IpPortBasedClient.getClientId(instance.toInetAddr(), false)` 并调 `PersistentClientOperationServiceImpl.registerInstance/deregisterInstance`，发布 `RegisterInstanceTraceEvent`/`DeregisterInstanceTraceEvent`：

```java
    public InstanceResponse handle(PersistentInstanceRequest request, RequestMeta meta) throws NacosException {
        Service service = Service.newService(request.getNamespace(), request.getGroupName(), request.getServiceName(),
                false);
        InstanceUtil.setInstanceIdIfEmpty(request.getInstance(), service.getGroupedServiceName());
        switch (request.getType()) {
            case NamingRemoteConstants.REGISTER_INSTANCE:
                return registerInstance(service, request, meta);
            case NamingRemoteConstants.DE_REGISTER_INSTANCE:
                return deregisterInstance(service, request, meta);
            default:
                throw new NacosException(NacosException.INVALID_PARAM,
                        String.format("Unsupported request type %s", request.getType()));
        }
    }
    
    private InstanceResponse registerInstance(Service service, PersistentInstanceRequest request, RequestMeta meta) {
        Instance instance = request.getInstance();
        String clientId = IpPortBasedClient.getClientId(instance.toInetAddr(), false);
        clientOperationService.registerInstance(service, instance, clientId);
        NotifyCenter.publishEvent(new RegisterInstanceTraceEvent(System.currentTimeMillis(),
                NamingRequestUtil.getSourceIpForGrpcRequest(meta), true, service.getNamespace(), service.getGroup(),
                service.getName(), instance.getIp(), instance.getPort()));
        return new InstanceResponse(NamingRemoteConstants.REGISTER_INSTANCE);
    }
```

`PersistentClientOperationServiceImpl` 构造时从 `ProtocolManager.getCpProtocol()` 取 CP 协议并 `addRequestProcessors(this)`（触发该 group 创建）；`registerInstance` 要求 `!singleton.isEphemeral()`（否则 INVALID_PARAM），序列化 `InstanceStoreRequest(service, instance, clientId)` 为 `WriteRequest(group=naming_persistent_service_v2, ADD, data)` 并 `protocol.write`；`updateInstance` 用 CHANGE、`deregisterInstance` 用 DELETE；`subscribeService`/`unsubscribeService` 抛 `UnsupportedOperationException("No persistent subscribers")`，`onRequest` 抛 `UnsupportedOperationException`，批量注册是 TODO 空实现：

```java
    public PersistentClientOperationServiceImpl(final PersistentIpPortClientManager clientManager) {
        this.clientManager = clientManager;
        this.protocol = ApplicationUtils.getBean(ProtocolManager.class).getCpProtocol();
        this.protocol.addRequestProcessors(Collections.singletonList(this));
    }
    
    @Override
    public void registerInstance(Service service, Instance instance, String clientId) {
        Service singleton = ServiceManager.getInstance().getSingleton(service);
        if (singleton.isEphemeral()) {
            throw new NacosRuntimeException(NacosException.INVALID_PARAM,
                    String.format("Current service %s is ephemeral service, can't register persistent instance.",
                            singleton.getGroupedServiceName()));
        }
        final InstanceStoreRequest request = new InstanceStoreRequest();
        request.setService(service);
        request.setInstance(instance);
        request.setClientId(clientId);
        final WriteRequest writeRequest = WriteRequest.newBuilder().setGroup(group())
                .setData(ByteString.copyFrom(serializer.serialize(request))).setOperation(DataOperation.ADD.name())
                .build();
        
        try {
            protocol.write(writeRequest);
            Loggers.RAFT.info("Client registered. service={}, clientId={}, instance={}", service, clientId, instance);
        } catch (Exception e) {
            throw new NacosRuntimeException(NacosException.SERVER_ERROR, e);
        }
    }
```

状态机 apply：`onApply` 反序列化 `InstanceStoreRequest`，按 ADD/CHANGE/DELETE 分支；**CHANGE 只在 `clientManager.contains(clientId)` 且该 client 已发布该 service 时才执行 `onInstanceRegister`**（`instanceAndServiceExist`），否则直接返回成功；出错返回 `Response.success=false`；`onInstanceRegister` 在 `PersistentIpPortClientManager` 无 client 时创建（`clientConnected` + `new ClientAttributes()`），`getPublishInfo(instance)` 挂到 client，`setLastUpdatedTime`，发 `ClientRegisterServiceEvent` + `InstanceMetadataEvent(..., false)`；`onInstanceDeregister` 移除实例、`setLastUpdatedTime`，无任何发布服务时 `clientManager.clientDisconnected(clientId)`，发 `ClientDeregisterServiceEvent`，有移除实例时发 `InstanceMetadataEvent(..., true)`：

```java
    public Response onApply(WriteRequest request) {
        final Lock lock = readLock;
        lock.lock();
        try {
            final InstanceStoreRequest instanceRequest = serializer.deserialize(request.getData().toByteArray());
            final DataOperation operation = DataOperation.valueOf(request.getOperation());
            switch (operation) {
                case ADD:
                    onInstanceRegister(instanceRequest.service, instanceRequest.instance,
                            instanceRequest.getClientId());
                    break;
                case DELETE:
                    onInstanceDeregister(instanceRequest.service, instanceRequest.getClientId());
                    break;
                case CHANGE:
                    if (instanceAndServiceExist(instanceRequest)) {
                        onInstanceRegister(instanceRequest.service, instanceRequest.instance,
                                instanceRequest.getClientId());
                    }
                    break;
                default:
                    return Response.newBuilder().setSuccess(false).setErrMsg("unsupport operation : " + operation)
                            .build();
            }
            return Response.newBuilder().setSuccess(true).build();
        } catch (Exception e) {
            Loggers.RAFT.warn("Persistent client operation failed. ", e);
            return Response.newBuilder().setSuccess(false)
                    .setErrMsg("Persistent client operation failed. " + e.getMessage()).build();
        } finally {
            lock.unlock();
        }
    }
```

```java
    private void onInstanceRegister(Service service, Instance instance, String clientId) {
        Service singleton = ServiceManager.getInstance().getSingleton(service);
        if (!clientManager.contains(clientId)) {
            clientManager.clientConnected(clientId, new ClientAttributes());
        }
        Client client = clientManager.getClient(clientId);
        InstancePublishInfo instancePublishInfo = getPublishInfo(instance);
        client.addServiceInstance(singleton, instancePublishInfo);
        client.setLastUpdatedTime();
        NotifyCenter.publishEvent(new ClientOperationEvent.ClientRegisterServiceEvent(singleton, clientId));
        NotifyCenter.publishEvent(
                new MetadataEvent.InstanceMetadataEvent(singleton, instancePublishInfo.getMetadataId(), false));
    }
    
    private void onInstanceDeregister(Service service, String clientId) {
        Service singleton = ServiceManager.getInstance().getSingleton(service);
        Client client = clientManager.getClient(clientId);
        if (client == null) {
            Loggers.RAFT.warn("client not exist onInstanceDeregister, clientId : {} ", clientId);
            return;
        }
        final InstancePublishInfo removedInstance = client.removeServiceInstance(singleton);
        client.setLastUpdatedTime();
        if (client.getAllPublishedService().isEmpty()) {
            clientManager.clientDisconnected(clientId);
        }
        NotifyCenter.publishEvent(new ClientOperationEvent.ClientDeregisterServiceEvent(singleton, clientId));
        if (null != removedInstance) {
            NotifyCenter.publishEvent(
                    new MetadataEvent.InstanceMetadataEvent(singleton, removedInstance.getMetadataId(), true));
        }
    }
```

`PersistentIpPortClientManager` 的 `isResponsibleClient` 恒返回 true（源码注释："Because the persistence instance relies on the Raft algorithm, any node can process the request"）；`verifyClient`、`syncClientConnected` 直接抛 `UnsupportedOperationException`——持久实例不参与 Distro verify/snapshot，N4 的 `DistroClientDataProcessor.isInvalidClient` 也会过滤 `!isEphemeral()`：

```java
    /**
     * Because the persistence instance relies on the Raft algorithm, any node can process the request.
     *
     * @param client client
     * @return true
     */
    @Override
    public boolean isResponsibleClient(Client client) {
        return true;
    }
    
    @Override
    public boolean verifyClient(DistroClientVerifyInfo verifyData) {
        throw new UnsupportedOperationException("");
    }
```

健康检查联动（N3）：持久服务的健康检查结果经 `PersistentHealthStatusSynchronizer.instanceHealthStatusChange` 调 `persistentClientOperationService.updateInstance(service, updateInstance, clientId)`，以 CP 的 CHANGE 写全集群；`onApply` 的 CHANGE 只在 client/service 存在时更新 `InstancePublishInfo.healthy`（再发 `ClientRegisterServiceEvent`/`InstanceMetadataEvent`）；因此健康状态变更不是本地直接 set，而是多数派提交后各节点 apply。**持久实例不随客户端断开删除**：`PersistentIpPortClientManager.clientDisconnected` 只在注销/管理操作时发生，N3 的 Heartbeat/Expired 检查不作用于 persistent client（`History`/`verifyClient` 也不支持）。

### 3.4 快照与恢复：`PersistentInstanceSnapshotOperation` / 元数据快照

`PersistentClientOperationServiceImpl.loadSnapshotOperate()` 返回 `PersistentInstanceSnapshotOperation(lock)`；`JRaftServer` 设置默认 30 分钟快照（`nacos.core.protocol.raft.snapshot_interval_secs` 可调），也可通过 `JRaftMaintainService`/`JRaftOps` 的 `doSnapshot` 手工触发。`writeSnapshot` 把 `clientManager.showClients()` 生成的 `ClientSyncData` 压缩为 `instance` 子项写 `persistent_instance.zip` 并记录 CRC64；`readSnapshot` 解压、比对 CRC64，失败抛 `Snapshot checksum failed`，成功调 `loadSnapshot`（先恢复快照，再由 JRaft 回放快照之后的日志）：

```java
        @Override
        protected boolean writeSnapshot(Writer writer) throws IOException {
            final String writePath = writer.getPath();
            final String outputFile = Paths.get(writePath, SNAPSHOT_ARCHIVE).toString();
            final Checksum checksum = new CRC64();
            try (InputStream inputStream = dumpSnapshot()) {
                DiskUtils.compressIntoZipFile("instance", inputStream, outputFile, checksum);
            }
            final LocalFileMeta meta = new LocalFileMeta();
            meta.append(CHECK_SUM_KEY, Long.toHexString(checksum.getValue()));
            return writer.addFile(SNAPSHOT_ARCHIVE, meta);
        }
        
        @Override
        protected boolean readSnapshot(Reader reader) throws Exception {
            final String readerPath = reader.getPath();
            Loggers.RAFT.info("snapshot start to load from : {}", readerPath);
            final String sourceFile = Paths.get(readerPath, SNAPSHOT_ARCHIVE).toString();
            final Checksum checksum = new CRC64();
            byte[] snapshotBytes = DiskUtils.decompress(sourceFile, checksum);
            LocalFileMeta fileMeta = reader.getFileMeta(SNAPSHOT_ARCHIVE);
            if (fileMeta.getFileMeta().containsKey(CHECK_SUM_KEY) && !Objects.equals(
                    Long.toHexString(checksum.getValue()), fileMeta.get(CHECK_SUM_KEY))) {
                throw new IllegalArgumentException("Snapshot checksum failed");
            }
            loadSnapshot(snapshotBytes);
            Loggers.RAFT.info("snapshot success to load from : {}", readerPath);
            return true;
        }
```

`loadSnapshot` 逻辑（源码 359–377 行）：反序列化 `ConcurrentHashMap<String, ClientSyncData>`，旧 clientId 走 `updateSyncDataToClient`，新 clientId 创建 `new IpPortBasedClient(entry.getKey(), false)` 并 `addSyncDataToClient`，快照中不存在的旧 client 交给 `removeDeadClient` 清理；更新/新增/删除都会 `Loggers.RAFT.info("[SNAPSHOT-DATA-*] ...")` 并发 `ClientRegisterServiceEvent`/`ClientDeregisterServiceEvent`，让本地索引与 N2 推送重新收敛。服务/实例元数据有各自的 `ServiceMetadataSnapshotOperation`/`InstanceMetadataSnapshotOperation`（`service_metadata.zip`/`instance_metadata.zip`，同样 CRC64），由 `AbstractMetadataSnapshotOperation` 统一压缩/校验，加载到 `NamingMetadataManager`。

### 3.5 服务/实例元数据的 CP 写：`NamingMetadataOperateService` / 元数据 processor

`NamingMetadataOperateService` 构造时取 `protocolManager.getCpProtocol()`；`updateServiceMetadata`/`deleteServiceMetadata`/`addClusterMetadata` 构造 `WriteRequest(group=Constants.SERVICE_METADATA "naming_service_metadata", ADD/CHANGE/DELETE)`；`updateInstanceMetadata`/`deleteInstanceMetadata` 用 `group=Constants.INSTANCE_METADATA "naming_instance_metadata"`；所有请求 `buildMetadataOperation(service)` 填 namespace/group/serviceName，`submitMetadataOperation` 调 `cpProtocol.write`，成功才返回，失败/异常抛 `NacosRuntimeException(SERVER_ERROR)`：

```java
    private void submitMetadataOperation(WriteRequest operationLog) {
        try {
            Response response = cpProtocol.write(operationLog);
            if (!response.getSuccess()) {
                throw new NacosRuntimeException(NacosException.SERVER_ERROR,
                        "do metadata operation failed " + response.getErrMsg());
            }
        } catch (Exception e) {
            throw new NacosRuntimeException(NacosException.SERVER_ERROR, "do metadata operation failed", e);
        }
    }
```

`ServiceMetadataProcessor` 是 `naming_service_metadata` group 的 `RequestProcessor4CP`，构造时把自身注册到 `cpProtocol.addRequestProcessors(...)`；`onApply` 反序列化 `MetadataOperation<ServiceMetadata>`：ADD 合并 clusters，CHANGE 合并元数据（保留旧 `ephemeral` 与 clusters，只更新 `protectThreshold`/`selector`/`extendData`，源码注释解释"不要直接改旧 metadata 避免读到半状态"），DELETE 移除 metadata、service singleton 与 `serviceStorage` 数据；`onRequest` 返回 null，快照用 `ServiceMetadataSnapshotOperation`：

```java
    public Response onApply(WriteRequest request) {
        readLock.lock();
        try {
            MetadataOperation<ServiceMetadata> op = serializer.deserialize(request.getData().toByteArray(), processType);
            switch (DataOperation.valueOf(request.getOperation())) {
                case ADD:
                    addClusterMetadataToService(op);
                    break;
                case CHANGE:
                    updateServiceMetadata(op);
                    break;
                case DELETE:
                    deleteServiceMetadata(op);
                    break;
                default:
                    return Response.newBuilder().setSuccess(false)
                            .setErrMsg("Unsupported operation " + request.getOperation()).build();
            }
            return Response.newBuilder().setSuccess(true).build();
        } catch (Exception e) {
            Loggers.RAFT.error("onApply {} service metadata operation failed. ", request.getOperation(), e);
            String errorMessage = null == e.getMessage() ? e.getClass().getName() : e.getMessage();
            return Response.newBuilder().setSuccess(false).setErrMsg(errorMessage).build();
        } finally {
            readLock.unlock();
        }
    }
```

`InstanceMetadataProcessor` 是 `naming_instance_metadata` group 的 processor：ADD/CHANGE 调 `updateInstanceMetadata`（更新 `NamingMetadataManager` 后发 `ServiceChangedEvent(service, true)` 触发推送/过滤刷新），DELETE 移除；`onRequest` 返回 null、快照用 `InstanceMetadataSnapshotOperation`：

```java
    private void updateInstanceMetadata(MetadataOperation<InstanceMetadata> op) {
        Service service = Service.newService(op.getNamespace(), op.getGroup(), op.getServiceName());
        service = ServiceManager.getInstance().getSingleton(service);
        namingMetadataManager.updateInstanceMetadata(service, op.getTag(), op.getMetadata());
        NotifyCenter.publishEvent(new ServiceEvent.ServiceChangedEvent(service, true));
    }
    
    private void deleteInstanceMetadata(MetadataOperation<InstanceMetadata> op) {
        Service service = Service.newService(op.getNamespace(), op.getGroup(), op.getServiceName());
        service = ServiceManager.getInstance().getSingleton(service);
        namingMetadataManager.removeInstanceMetadata(service, op.getTag());
    }
```

因此 N1 的 `ServiceMetadata.protectThreshold`/`selector`/`clusters` 与 N3 的保护阈值/健康探测参数、N1 的 `InstanceMetadata.weight/enabled/extendData` 变更都经 CP 写入、全节点 apply；之后由 N2 的 `ServiceChangedEvent` → `NamingSubscriberServiceV2Impl`/`PushDelayTask` 推给订阅客户端。

### 3.6 配置一致性边界：DB + 变更通知/dump，不是 JRaft group

`ConfigOperationService` 发布配置时先调 `configInfoPersistService.insertOrUpdate/addConfigInfo` 写持久化存储，再 `ConfigChangePublisher.notifyConfigChange(new ConfigDataChangeEvent(...))`：

```java
            if (configRequestInfo.getUpdateForExist()) {
                configOperateResult = configInfoPersistService.insertOrUpdate(configRequestInfo.getSrcIp(),
                        configForm.getSrcUser(), configInfo, configAdvanceInfo);
            } else {
                try {
                    configOperateResult = configInfoPersistService.addConfigInfo(configRequestInfo.getSrcIp(),
                            configForm.getSrcUser(), configInfo, configAdvanceInfo);
                } catch (DataIntegrityViolationException ive) {
                    LOGGER.warn("[publish-config-failed] config already exists. dataId: {}, group: {}, namespaceId: {}",
                            configForm.getDataId(), configForm.getGroup(), configForm.getNamespaceId());
                    throw new ConfigAlreadyExistsException(
                            String.format("config already exist, dataId: %s, group: %s, namespaceId: %s",
                                    configForm.getDataId(), configForm.getGroup(), configForm.getNamespaceId()));
                }
            }
        }
        ConfigChangePublisher.notifyConfigChange(
                new ConfigDataChangeEvent(configForm.getDataId(), configForm.getGroup(), configForm.getNamespaceId(),
                        configOperateResult.getLastModified()));
        ConfigTraceService.logPersistenceEvent(configForm.getDataId(), configForm.getGroup(),
                configForm.getNamespaceId(), configRequestInfo.getRequestIpApp(), configOperateResult.getLastModified(),
                InetUtils.getSelfIP(), ConfigTraceService.PERSISTENCE_EVENT, ConfigTraceService.PERSISTENCE_TYPE_PUB,
                configForm.getContent());
        return true;
```

`ConfigChangePublisher.notifyConfigChange` 在非嵌入式存储集群模式向 `NotifyCenter` 发布 `ConfigDataChangeEvent`；`ConfigClusterRpcClientProxy.syncConfigChange` 通过 `ClusterRpcClientProxy.asyncRequest(member, ConfigChangeClusterSyncRequest, callBack)` 通知其它节点；接收端 `ConfigChangeClusterSyncRequestHandler`（继承 `RequestHandler`，不是 `RequestProcessor4CP`）构造 `DumpRequest` 调 `dumpService.dump`：

```java
    public ConfigChangeClusterSyncResponse handle(ConfigChangeClusterSyncRequest configChangeSyncRequest,
            RequestMeta meta) throws NacosException {
        
        checkCompatity(configChangeSyncRequest);
        
        ParamUtils.checkParam(configChangeSyncRequest.getTag());
        DumpRequest dumpRequest = DumpRequest.create(configChangeSyncRequest.getDataId(),
                configChangeSyncRequest.getGroup(), configChangeSyncRequest.getTenant(),
                configChangeSyncRequest.getLastModified(), meta.getClientIp());
        
        dumpRequest.setGrayName(configChangeSyncRequest.getGrayName());
        dumpService.dump(dumpRequest);
        return new ConfigChangeClusterSyncResponse();
    }
```

这条链没有 Raft group、没有多数派提交/leader 转发，配置正确性依赖 DB 持久化 + 各节点 dump/cache 刷新（N6 详细展开发布/监听/灰度）。所以 N5 的"配置一致性"结论是**边界**：JRaft CP 管 naming 持久实例与 naming 元数据，配置默认走 DB+notify/dump、监听靠长轮询（N6）。

---

## 四、关键流程走读

### 4.1 持久实例注册（端到端）

1. 客户端 `NamingGrpcClientProxy` 对 `ephemeral=false` 发 `PersistentInstanceRequest`（N2）；服务端 `PersistentInstanceRequestHandler.handle` 构造 persistent `Service`（`newService(..., false)`），补 instanceId，取 `clientId = IpPortBasedClient.getClientId(toInetAddr, false)`，调 `PersistentClientOperationServiceImpl.registerInstance`。
2. `registerInstance` 检查服务非 ephemeral，构造 `InstanceStoreRequest` + `WriteRequest(group=naming_persistent_service_v2, ADD)`，调 `protocol.write(writeRequest)`；`JRaftProtocol.write` 等最多 10s。
3. `JRaftServer.commit`：leader 节点直接 `applyOperation`；follower 通过 `invokeToLeader` 把请求转发给 `RouteTable` 中的 leader；Raft 复制日志到多数派并提交；`NacosStateMachine.onApply` 遍历已提交日志，`WriteRequest` 调 `PersistentClientOperationServiceImpl.onApply`。
4. 各节点 apply ADD：`onInstanceRegister` 建/取 `PersistentIpPortClient`，把 `getPublishInfo(instance)` 加入 client，发 `ClientRegisterServiceEvent` + `InstanceMetadataEvent(..., false)`；`ClientServiceIndexesManager`/`ServiceStorage` 更新（N2），订阅者收到推送；`RegisterInstanceTraceEvent` 记录链路。
5. `protocol.write` 在 leader 状态机 apply 后返回 Response；客户端拿到 `InstanceResponse`；所有节点通过 Raft apply 达到最终一致（follower 略滞后）。`PersistentIpPortClientManager.verifyClient` 不支持、Distro 不参与，所以没有 Distro verify/snapshot 的秒级延迟，只有 Raft 提交/apply。

### 4.2 持久实例更新、健康状态与注销

1. `updateInstance`（N3 健康检查 `PersistentHealthStatusSynchronizer` 或元数据更新）：CP CHANGE；`onApply` 先 `instanceAndServiceExist`（clientId 存在且该 service 已发布），再走 `onInstanceRegister` 更新 `InstancePublishInfo` 并重发事件；**若 client/service 不存在，CHANGE 静默返回成功不新增实例**（防止健康检查/更新为已删除实例复活数据）。
2. 注销：CP DELETE；`onApply` 调 `onInstanceDeregister` 移除实例；若 client 再无发布服务，`PersistentIpPortClientManager.clientDisconnected` 发 `ClientDisconnectEvent`/`ClientReleaseEvent`（索引清理），再发 `ClientDeregisterServiceEvent` 与 `InstanceMetadataEvent(..., true)`；每个节点各自 apply 各自清理。
3. 持久实例没有心跳/连接过期：客户端断开/进程退出不会删除 persistent 实例（N3 的 `ClientBeatCheckTaskV2`、`ExpiredInstanceChecker` 只针对 `IpPortBasedClient` 的 ephemeral 心跳链）；要下线必须显式 deregister/管理删除；健康检查失败只把 `healthy=false` 通过 CP CHANGE 写入全集群（N3）。
4. 事件/推送：`onInstanceRegister`/`onInstanceDeregister` 发布的 `ClientRegisterServiceEvent`/`ClientDeregisterServiceEvent`/`InstanceMetadataEvent` 由 `ClientServiceIndexesManager` 等消费，进入 N2 的 `ServiceChangedEvent` → 推送；持久元数据的 `ServiceChangedEvent` 同样触发推送/过滤刷新。

### 4.3 写转发、读路径与 leader 变更

1. 任何节点收到 persistent 写：leader 直接 `node.apply`，follower `invokeToLeader`；`RouteTable` 由 `refreshRouteTable` 周期刷新（周期 = electionTimeout + random(0..5000)ms），leader 变更后 `NacosStateMachine.onLeaderStart` 发 `RaftEvent`，`JRaftProtocol` 更新 `ProtocolMetaData`/成员 `raftMetaData`。
2. 写超时/无 leader：`JRaftServer.commit` 找不到 group 抛 `IllegalArgumentException("No corresponding Raft Group found")`；`invokeToLeader` 找不到 leader 抛 `NoLeaderException`；Raft 无法多数派提交时 `protocol.write` 的 `future.get(10s)` 超时，`PersistentClientOperationServiceImpl` 包装为 `NacosRuntimeException(SERVER_ERROR)` 抛给请求方；`NamingMetadataOperateService` 抛 `NacosRuntimeException`。
3. 读路径：`PersistentClientOperationServiceImpl.onRequest` 抛 `UnsupportedOperationException`；`ServiceMetadataProcessor`/`InstanceMetadataProcessor` 的 `onRequest` 返回 null；`NacosStateMachine.onApply` 在 follower 上忽略 ReadRequest；`JRaftServer.get` 的 ReadIndex（默认 `ReadOnlySafe`）只对实现了 `onRequest` 的 processor 有效，Nacos 2.5.5 这两类业务的查询直接读本地 `ServiceStorage`/`NamingMetadataManager`/`PersistentIpPortClientManager` 已 apply 状态。写成功后本地 leader 立即有数据，follower 要等日志复制/apply（通常毫秒级，落后时查询可能旧）；N2 的推送/订阅最终补齐。
4. 新节点加入/重启：`createMultiRaftGroup` 启动 Node 后异步 `registerSelfToCluster`（`JRaftServer.registerSelfToCluster` 循环调 `cliService.addPeer`，直到加入或 shutdown）；节点通过 Raft 日志/快照恢复状态机；成员移除在 `JRaftProtocol.memberChange` → `JRaftServer.peerChange`（新一轮 peers 中移除不在新集合中的旧 peer，由 `JRaftMaintainService` 执行 `removePeers`，重试 5 次×100ms）。

### 4.4 快照、重启恢复与元数据更新

1. 快照触发：JRaft 周期任务按 group `snapshotIntervalSecs`（默认 1800s，processor 无 snapshot 操作则为 0）或手工 `doSnapshot` 调 `NacosStateMachine.onSnapshotSave`，遍历 `loadSnapshotOperate()` 的 `SnapshotOperation`：持久实例写 `persistent_instance.zip`（`ClientSyncData` 映射 + CRC64）；服务元数据写 `service_metadata.zip`；实例元数据写 `instance_metadata.zip`；`AbstractMetadataSnapshotOperation` 统一 zip `metadata` 子项 + CRC64。
2. 快照加载：节点重启/安装快照时 `onSnapshotLoad` 遍历各 operation：持久实例 `PersistentInstanceSnapshotOperation.readSnapshot` 解压、校验 CRC64、`loadSnapshot` 更新/新增/删除 `PersistentIpPortClient` 并发 `[SNAPSHOT-DATA-*]` 事件；元数据快照加载 `NamingMetadataManager.loadServiceMetadataSnapshot/loadInstanceMetadataSnapshot`；CRC64 不匹配抛 `Snapshot checksum failed`，状态机加载失败会阻止该节点就绪/继续 apply。
3. 日志回放：快照后应用日志（`NacosStateMachine.onApply`）补齐；`PersistentClientOperationServiceImpl` 的 `lock` 与 `ServiceMetadataProcessor`/`InstanceMetadataProcessor` 的读写锁用于快照/apply 一致性。
4. 元数据更新：`NamingMetadataOperateService` 写 CP → `ServiceMetadataProcessor` ADD/CHANGE/DELETE 或 `InstanceMetadataProcessor` 更新/删除 → `NamingMetadataManager` 更新 → `InstanceMetadataProcessor` 发 `ServiceChangedEvent(service,true)`；N3 的 `ServiceUtil.selectInstancesWithHealthyProtection` 读取 `ServiceMetadata.protectThreshold/selector/clusters`、N1 的 `InstanceMetadata.weight/enabled` 通过该链在全节点一致。

### 4.5 失败/边界速查

| 场景 | 源码行为 | 处理/排查 |
|---|---|---|
| persistent 注册/更新报错 `SERVER_ERROR`/超时 | `JRaftProtocol.write` `future.get(10s)` 超时；follower 无 leader `NoLeaderException`；`PersistentClientOperationServiceImpl` 捕获后转 `NacosRuntimeException` | 查 Raft group leader/多数派节点、Raft 端口 7848（HTTP 端口-1000）、网络/防火墙、`Loggers.RAFT` 日志；多数派不可用不会返回成功（与 Distro 不同） |
| 持久实例在另一节点查询暂时不存在 | 写只在 leader apply 后响应，follower 等日志复制/apply；业务读本地状态，不经 ReadIndex | 查 `NacosStateMachine.onApply`/`[Client-Add]` 是否在目标节点执行、Raft applied index；等推送/重试；不要用 ephemeral 的 Distro 日志排障 |
| 持久服务注册报 `INVALID_PARAM` | `PersistentClientOperationServiceImpl`/updateInstance 检查 `singleton.isEphemeral()`，ephemeral 服务不能注册 persistent 实例 | 检查 `Service.newService(..., false)` 与 Service 是否先被创建为 ephemeral；N1 的 ephemeral 字段；清空旧 Service/重启元数据（按操作规范） |
| `NoSuchRaftGroupException` / `DuplicateRaftGroupException` | 查询的 group 不在 `multiRaftGroup`；同一 `group()` 被两个 processor 注册；`isLeader(group)` 找不到 Node 也抛 `NoSuchRaftGroupException` | 检查 processor bean 是否重复初始化、三组名称 `naming_persistent_service_v2`/`naming_service_metadata`/`naming_instance_metadata` 是否注册成功；看应用启动日志 `create raft group : ...` |
| `Snapshot checksum failed` | `PersistentInstanceSnapshotOperation.readSnapshot`/`AbstractMetadataSnapshotOperation.readSnapshot` 解压 CRC64 与元数据不一致，抛 `IllegalArgumentException` | 检查快照文件/磁盘损坏/截断、Raft 数据目录 `data/protocol/raft/<group>`、节点重启日志；不要手工改 zip；按 JRaft 快照重试/从其它节点恢复（评估后再操作） |
| 持久实例健康状态不更新 | N3 `HealthCheckTaskV2` 算完调 `PersistentHealthStatusSynchronizer.updateInstance` 走 CP CHANGE；`onApply` CHANGE 要求 client/service 存在；leader/多数派不可用时 CP 写失败 | 查 `HealthCheckTaskV2` 结果、responsible 判断（N3）、`PersistentHealthStatusSynchronizer` 日志、CP 写是否成功、目标 client 是否存在；不是 N2 的推送快照问题 |
| metadata 修改失败/回滚 | `NamingMetadataOperateService.submitMetadataOperation` 收到 `Response.success=false` 或异常抛 `NacosRuntimeException(SERVER_ERROR)`；`onApply` 失败返回 false 不改变状态机 | 查 `naming_service_metadata`/`naming_instance_metadata` group leader 与多数派，`onApply ... failed` 日志，metadata 写入参数/反序列化错误 |
| 快照恢复后短暂重复/缺失事件 | 快照加载调用 `updateSyncDataToClient`/`addSyncDataToClient`/`removeDeadClient`，逐项发 `ClientRegisterServiceEvent`/`ClientDeregisterServiceEvent`，日志 `[SNAPSHOT-DATA-ADD/UPDATE/REMOVE]`；之后日志回放补齐 | 以 Raft applied index/快照日志为准，观察 N2 推送是否重新收敛；快照期间的大数据集会让重启恢复变慢（N8） |
| 配置发布后其它节点未立即生效/误查 JRaft | 默认 DB 路径先写 DB 再 `ConfigChangePublisher.notifyConfigChange`，经 `ConfigClusterRpcClientProxy` 发 `ConfigChangeClusterSyncRequest` 到对端 `ConfigChangeClusterSyncRequestHandler` → `dumpService.dump`；非 JRaft group、无多数派提交 | 查 DB 写入/`ConfigDataChangeEvent`/dump/集群 RPC 与日志；N6 的配置链路；不要查 `naming_*` raft group |
| CP 读延迟/读旧值 | `onRequest` 不支持或返回 null，本地读已 apply 状态；follower apply 落后 leader；`ReadOnlySafe` ReadIndex 只用于实现 onRequest 的 processor | 读关键强一致数据需在 leader 后等待/重试或查 applied state；不要假设 `protocol.write` 返回后所有 follower 立即读到；N2 推送最终一致 |
| Raft 线程/快照/日志磁盘问题 | `RaftExecutor` 线程（core 8/cli 4/snapshot 4 默认）、`data/protocol/raft/<group>` 日志/快照；snapshot 默认 30 分钟，大 persistent client 状态会拖慢快照/恢复 | 监控 Raft metrics、日志/快照磁盘容量、CPU、apply 延迟、snapshot 耗时；调 `snapshot_interval_secs`/快照清理策略（N8），不要直接删日志目录 |
| `isReady()` 返回行为 | `strictMode=false` 只返回 `isStarted`；`strictMode=true` 要求所有 processor group 有 leader；`JRaftProtocol.isLeader(group)` 无 group 抛异常 | 看 `nacos.core.protocol.raft.strict_mode`（`RaftConfig.strictMode`）与 `raftMetaData`/`RaftEvent`；就绪探针不要只看端口 |

---

## 五、设计取舍

- **AP/CP 按数据分而治之**：ephemeral 用 Distro（AP，高可用、最终一致，N4），persistent 和 naming 元数据用 JRaft（CP，多数派提交、有序状态机），config 用 DB+异步通知（N6）；没有"统一协议"的简单，但换来每类数据匹配自己的可用性/一致性要求。代价是心智负担和排障必须按数据分类，不能把 `naming_persistent_service_v2` 的问题拿 Distro 日志查。
- **持久实例强一致 vs 临时实例高可用**：persistent 写多数派提交成功才返回，客户端可离线仍保留数据（需显式注销）；代价是无 leader/少数派时不可写、写延迟受 Raft RTT/fsync（sync=true）影响、没有心跳自动清理（误注册会长期存在，需管理）。ephemeral 随连接/心跳清理但可能短暂不一致。两者用 `ephemeral` 明确区分（N1/N2）。
- **多 Raft group 隔离 vs 成本**：按 group 隔离日志/状态机，元数据更新不阻塞持久实例 apply、一个 group 异常/慢不会拖垮其它 group；代价是每组独立选主、心跳、快照、线程/磁盘、成员变更，Raft 元数据/监控项翻倍；`strictMode` 才会把"所有 group 有 leader"纳入 `isReady`，默认只看 `isStarted`，生产应结合 `raftMetaData`/group leader 监控。
- **写转发 vs 客户端直连 leader**：`JRaftServer.commit` 让 follower 透明转发到 leader，客户端无需知道 leader（N2 客户端只连任意节点）；代价是转发多一跳 RPC、受 `rpc_request_timeout_ms=5000` 和 `protocol.write` 10s 超时约束；leader 未知/切换时写失败，需客户端重试与服务端错误码治理。
- **ReadIndex vs 本地读**：Raft ReadIndex（ReadOnlySafe）能给线性一致读，但 Nacos naming 持久实例/元数据 processor 的 `onRequest` 不支持/返回 null，业务读本地 apply 状态，减少读延迟/leader 压力，代价是 follower 可能读旧；N2 推送/订阅把变更传播到客户端，一致性模型是"写线性一致提交 + 读最终一致快照"。这是 CP 用在注册中心/元数据上的现实折中。
- **快照（Raft snapshot） vs 事件日志重放**：快照控制日志增长、加速新节点/重启恢复，默认 30 分钟/组；代价是快照数据（全部 persistent client 的 `ClientSyncData`、全部 service/instance metadata）内存序列化 + zip/CRC64，对GC/磁盘/恢复时间敏感；元数据用 `NamingMetadataManager` 快照、持久实例用 `PersistentIpPortClientManager.showClients()` 快照，锁/并发控制必须保证快照点一致。
- **配置走 DB+notify 而不是 JRaft**：配置以 DB 为权威源，发布写 DB 后异步通知各节点 dump，配合本地 cache/长轮询（N6）实现高吞吐和跨机房部署；代价是写成功 ≠ 所有节点立即加载、依赖 DB/通知链路，和 naming CP 的多数派语义不同；Nacos 2.5.5 的 JRaft 负载因此集中在 naming persistent/metadata，而非配置。
- **`PersistentHealthStatusSynchronizer` 用 CP 写健康状态**：健康检查结果不是只改本地内存，而是通过 `updateInstance` CHANGE 写入 Raft 状态机，保证各节点 `healthy` 一致、故障转移后仍准确；代价是每次健康翻转都要一次 CP 写（多数派提交），高频抖动会放大 Raft 负载，N3/N8 关注探测频率与稳定性。

---

## 六、生产视角

### 6.1 默认值速查（Nacos 2.5.5）

| 项 | 默认值 | 源码/配置键 |
|---|---|---|
| Raft 选举超时/快照间隔 | `5000ms` / `1800s`（30 分钟；无 snapshot 操作则 0） | `RaftSysConstants.DEFAULT_ELECTION_TIMEOUT`/`DEFAULT_RAFT_SNAPSHOT_INTERVAL_SECS`；`nacos.core.protocol.raft.election_timeout_ms`/`snapshot_interval_secs` |
| Raft RPC 超时/写等/读等 | RPC `5000ms`；`JRaftProtocol.write` 等 `10s`；`getData` 等 `5s` | `RaftSysConstants.DEFAULT_RAFT_RPC_REQUEST_TIMEOUT_MS`、`JRaftProtocol` |
| 读模式 | `ReadOnlySafe`（可配 `ReadOnlyLeaseBased`，非法值抛异常） | `RaftSysConstants.DEFAULT_READ_INDEX_TYPE`、`RaftOptionsBuilder.raftReadIndexType` |
| Raft 复制/批处理 | max byte/RPC 128K、max entries 1024、max body 512K、append buffer 256K、apply batch 32、pipeline true、inflight 256、log checksum false、`sync=true`、`sync_meta=false` | `RaftSysConstants`、`RaftOptionsBuilder` |
| 选举参数 | max election delay 1000ms、heartbeat factor 10（心跳间隔 = electionTimeout/factor） | `RaftSysConstants` |
| 线程池 | raft-core 默认 8、raft-cli 4、raft-common 8、raft-snapshot = core/2（4） | `RaftExecutor.init` |
| Raft 端口/成员 | `calculateRaftPort = 成员 port - 1000`；默认 HTTP 8848 → Raft 7848；CP members 用 `ip:raftPort` | `MemberUtil.calculateRaftPort`、`ProtocolManager.toCPMembersInfo/injectMembers4CP` |
| Naming Raft groups | `naming_persistent_service_v2`、`naming_service_metadata`、`naming_instance_metadata` | `naming/constants/Constants`、三个 processor 的 `group()` |
| 快照归档名 | `persistent_instance.zip`、`service_metadata.zip`、`instance_metadata.zip`；均 CRC64 | `PersistentInstanceSnapshotOperation`、`AbstractMetadataSnapshotOperation`、元数据 snapshot ops |
| 成员变更/就绪 | `memberChange` 最多 5 次×100ms；`strictMode` 默认 false；`isReady` 默认仅 `isStarted` | `JRaftProtocol.memberChange`、`JRaftServer.isReady`、`RaftConfig` |
| 持久实例限制 | `subscribe/unsubscribe`/`onRequest` 抛 `UnsupportedOperationException`；batchRegister TODO；`verifyClient/syncClientConnected` 不支持 | `PersistentClientOperationServiceImpl`、`PersistentIpPortClientManager` |
| 配置一致性 | 默认 DB 写 + `ConfigChangePublisher.notifyConfigChange` + `ConfigChangeClusterSyncRequest` → `dumpService.dump`；非 CP/JRaft group | `ConfigOperationService`、`ConfigChangeClusterSyncRequestHandler` |

### 6.2 监控与排障清单

- **Raft 健康**：每个 group 的 leader/term/follower 数（`ProtocolMetaData`/`RaftEvent`/`raftMetaData`，`JRaftProtocol.isLeader(group)`）、JRaft Node metrics（代码开启 `nodeOptions.setEnableMetrics(true)`）、选举次数、apply 延迟、日志/快照磁盘；重点三组 `naming_persistent_service_v2`、`naming_service_metadata`、`naming_instance_metadata` 是否都有 leader；`strictMode` 是否开启。
- **持久实例链路**：持久注册/注销 QPS、CP 写耗时/超时、`Loggers.RAFT` 的 `Client registered`/`Client unregistered`、`onApply` 失败日志、`PersistentIpPortClientManager` client 数/`PersistentInstanceSnapshotOperation` 快照大小与耗时；N3 的 `PersistentHealthStatusSynchronizer` CP 写失败率。
- **元数据链路**：`NamingMetadataOperateService` 写失败率、`ServiceMetadataProcessor`/`InstanceMetadataProcessor` 的 `onApply` 错误日志、`NamingMetadataManager` 大小、`ServiceChangedEvent` 推送与 N2 推送延迟；保护阈值/权重/启停变更是否在各节点一致。
- **快照与恢复**：`persistent_instance.zip`/`service_metadata.zip`/`instance_metadata.zip` 生成耗时/大小/失败、`Snapshot checksum failed`、`[SNAPSHOT-DATA-*]`、节点重启恢复时间、Raft 日志目录磁盘增长；默认 30 分钟快照是否满足 RTO/磁盘预算。
- **常见故障**：① persistent 写超时/失败：先看三组 leader 与多数派，再查 7848 端口、Raft RPC 5000ms/协议写 10s、磁盘/CPU；② 某节点读不到 persistent：查 Raft apply 是否落后（NacosStateMachine/SQL 无，看日志）；③ 健康状态不更新：查 N3 探测 + `PersistentHealthStatusSynchronizer` + CP 写；④ 元数据改失败：看 group/onApply 错误与锁/反序列化；⑤ `isReady` 假阳性：strictMode=false 时只要 started，需看 group leader；⑥ 配置发布延迟：不要查 naming Raft，按 N6 查 DB/ConfigChangeClusterSync/dump；⑦ 持久实例误注册清理：无心跳过期，需显式 deregister/管理，避免把 persistent 当 ephemeral 使用。

---

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码依据 |
|---|---|---|
| Nacos 2.5.5 哪些数据走 CP/JRaft？ | naming 持久实例（`naming_persistent_service_v2`）与服务元数据（`naming_service_metadata`）、实例元数据（`naming_instance_metadata`） | `Constants`、`PersistentClientOperationServiceImpl`、`ServiceMetadataProcessor`、`InstanceMetadataProcessor` |
| Distro 与 Raft 如何切换？ | 不动态切换；按数据类型/入口分流：ephemeral→Distro；persistent/元数据→CP；配置→DB+notify/dump | `InstanceRequestHandler` vs `PersistentInstanceRequestHandler`、`PersistentIpPortClientManager.isResponsibleClient`、N4 |
| CP/JRaft 初始化与成员？ | `ProtocolManager.getCpProtocol` 延迟初始化 `JRaftProtocol`/`RaftConfig`，CP 成员地址为 `ip:raftPort`（HTTP port-1000，默认 7848），成员变化分发 `memberChange` | `ProtocolManager`、`MemberUtil.calculateRaftPort`、`JRaftProtocol.init/memberChange` |
| 为什么是多个 Raft group？ | 每个 `RequestProcessor4CP` 的 `group()` 一套 `RaftGroupService`/日志/快照/状态机/leader，模块隔离；Naming 有三组 | `JRaftServer.createMultiRaftGroup`、各 processor `group()` |
| follower 收到写怎么办？ | `JRaftServer.commit` leader 直接 `applyOperation`；follower `invokeToLeader` 异步转 leader，超时 5s；`JRaftProtocol.write` 等 10s | `JRaftServer.commit/invokeToLeader`、`JRaftProtocol.write` |
| 状态机如何 apply 与快照？ | `NacosStateMachine.onApply` 调 `processor.onApply/onRequest`，异常 `setErrorAndRollback`；快照遍历 `loadSnapshotOperate()`；默认 30min 快照 | `NacosStateMachine`、`JRaftServer.createMultiRaftGroup` |
| 持久实例注册链路？ | `PersistentInstanceRequestHandler`（服务 ephemeral=false）→ `PersistentClientOperationServiceImpl.registerInstance` → CP `WriteRequest(ADD)` → `onApply` → `onInstanceRegister` + 事件；无心跳/断连不删 | `PersistentInstanceRequestHandler`、`PersistentClientOperationServiceImpl` |
| 持久健康状态如何同步？ | N3 `PersistentHealthStatusSynchronizer` 调 `updateInstance`（CP CHANGE）；`onApply` 要求 client/service 存在后更新 `healthy` 并重发事件；不直接本地改 | `PersistentHealthStatusSynchronizer`、`PersistentClientOperationServiceImpl.onApply` |
| 持久实例快照内容？ | `clientManager.showClients()` 的 `ClientSyncData` 映射 → `persistent_instance.zip` + CRC64；加载更新/新增/删除并回放 Raft 日志 | `PersistentInstanceSnapshotOperation` |
| 元数据如何 CP 写入与生效？ | `NamingMetadataOperateService` 写 `MetadataOperation` 到 `naming_service_metadata`/`naming_instance_metadata`；`ServiceMetadataProcessor`/`InstanceMetadataProcessor` onApply 更新 `NamingMetadataManager`，实例元数据发 `ServiceChangedEvent` | `NamingMetadataOperateService`、两个 processor |
| CP 读是线性的吗？ | 不全是：ReadIndex API 存在，但持久实例 `onRequest` 不支持、元数据 `onRequest` 返回 null；业务读本地已 apply 状态，follower 可能短暂旧；写成功保证 leader apply/多数派提交 | `JRaftServer.get`、两个 `onRequest`、`NacosStateMachine.onApply` |
| 配置一致性走 Raft 吗？ | 默认不走：DB 写 + `ConfigChangePublisher.notifyConfigChange` + `ConfigChangeClusterSyncRequest` → `ConfigChangeClusterSyncRequestHandler.dump`；非 `RequestProcessor4CP`，N6 展开 | `ConfigOperationService`、`ConfigChangeClusterSyncRequestHandler`、`ConfigClusterRpcClientProxy` |
| CP 写失败/无多数派会怎样？ | 不返回成功：无 leader `NoLeaderException`/无 group 异常；`write` 10s 超时后 `NacosRuntimeException(SERVER_ERROR)`；metadata 写 false/异常也抛错 | `JRaftServer.commit`、`JRaftProtocol.write`、`PersistentClientOperationServiceImpl`、`NamingMetadataOperateService` |

---

## 八、写在最后

Nacos 2.5.5 的 CP/Raft 记住"**三组、三入口、两读法、一快照**"：三组为 `naming_persistent_service_v2`、`naming_service_metadata`、`naming_instance_metadata`；入口分别是 `PersistentInstanceRequestHandler`、`NamingMetadataOperateService`；写统一走 `JRaftProtocol.write` → `JRaftServer.commit`（leader apply / follower 转发）→ `NacosStateMachine.onApply` → processor；读为 ReadIndex API（业务 processor 未用）与本地 applied 状态读（业务实际路径）；快照每 30 分钟/组，持久实例 `persistent_instance.zip`、元数据两个 zip 均 CRC64；持久实例无心跳/断连不删，健康状态经 `PersistentHealthStatusSynchronizer` CP 写回全集群；配置默认 DB+notify/dump，不在 JRaft group 里。Distro（N4）与 JRaft（N5）的边界是数据类型，不是运行期自动切换。

下一篇 **N6 · 配置管理与动态监听**，从 `ConfigController`/`ConfigOperationService`/`ConfigChangePublisher`/`ConfigClusterRpcClientProxy`/`ConfigChangeClusterSyncRequestHandler`、`DumpService`/`DumpRequest`、配置缓存与长轮询（`LongPollingService`/`ConfigCacheService` 等）展开配置发布、dump、客户端监听与灰度，并对比 Apollo 的配置分发；同时回看 N5 的配置边界：为什么 Nacos 2.5.5 默认配置一致性是"DB + 通知/dump"而不是 JRaft。

> **本文校验**：Nacos 2.5.5（tag `2.5.5`，commit `e3c8420a30f59286cb282856320f58785bb87591`）；代码片段来自对应源码文件节选，默认值来自 `RaftSysConstants`、`RaftOptionsBuilder`、`RaftExecutor`、`JRaftProtocol`、`JRaftServer`、`ProtocolManager`、`MemberUtil`、`PersistentClientOperationServiceImpl`、`ServiceMetadataProcessor`、`InstanceMetadataProcessor`、`ConfigOperationService` 等；Nacos 2.5.5 naming CP 与 distro AP 为不同协议，配置一致性在默认 DB 模式下走 DB+通知/dump，N5 仅讲边界，配置管理细节在 N6 展开。
