# ZooKeeper 源码深挖 ①/7 · 注册中心到底在选什么：CAP 的具体含义

**注册中心不是"存 IP 的 KV"：它要在实例宕机时摘掉节点、变更时通知订阅者、网络分区时决定"继续可用但可能读到旧成员"还是"宁可拒绝也要唯一视图"。ZooKeeper 选 CP：QuorumMaj.containsQuorum 只看 ackSet.size() &gt; half（half = votingMembers.size() / 2）；3 个 participant 过半 = 2，2 个也要 2（挂 1 台就不可用），observer 不计票。写入必须多数派；默认读在 follower 本地，可能滞后，需要最新视图时先 sync()。健康检查靠会话：客户端按间隔发 ping，服务端每 session 重置过期时间，会话过期后 DataTree.killSession 删掉它创建的临时节点；默认 tickTime=3000ms，session 超时夹在 2×tickTime 到 20×tickTime 之间（3.9.7 源码：默认 6s–60s）。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 ZooKeeper 子系列共 7 篇（核心 5 + 扩展 2），本文是第 1 篇（核心篇）。Z1 先把"注册中心在 CAP 里到底选什么、ZK 的 CP 落在哪些代码上、会话与临时节点为什么是注册中心的健康检查"讲清；Z2 才进入 ZNode/DataTree 与写路径。
>
> **源码版本**：ZooKeeper **3.9.7**（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）。涉及 server/quorum/QuorumPeer.java、server/quorum/flexible/QuorumMaj.java、server/quorum/QuorumPeerConfig.java、server/quorum/QuorumPeerMain.java、server/ZooKeeperServer.java、server/SessionTrackerImpl.java、server/DataTree.java、server/SyncRequestProcessor.java、ZooKeeper.java、ClientCnxn.java、CreateMode.java 等。
>
> **注意**：总纲 Z1 没有源码锚点（—），本文的锚点都是按 Z1 知识点从 ZK 3.9.7 源码新找的。ZooKeeperServer.DEFAULT_TICK_TIME 在此版本为 **3000ms**（不少教程写 2000 是旧版/常见 zoo.cfg 显式配置）；tickTime 是"心跳节拍"而不是 session 超时本身。

---

## 一、先说人话：注册中心到底在选什么

| 注册中心要提供的能力 | 做什么 | CAP 里的关键问题 |
|---|---|---|
| **注册** | 实例启动后写自己的地址/权重/元数据 | 分区时新实例能否注册成功？ |
| **发现/订阅** | 消费者读实例列表，变化时收到通知（ZK 用 Watcher） | 分区时读到新列表还是旧列表？ |
| **健康检查** | 判断实例是否还活着并摘除 | 误判（活着被摘）和漏判（死了还在）怎么平衡？ |
| **一致性** | 所有客户端对"当前成员"有唯一、有序的视图 | 少数派一侧还要不要可用？ |

**CAP 不是"三选二"**：**P（分区容忍）在分布式注册中心里必选**；分区发生时只能在 **C**（一致性优先）和 **A**（可用性优先）之间选：

- **CP**：分区时宁可让少数派不可用/拒绝写入，也要保证成员视图唯一。ZooKeeper 就是这一路。
- **AP**：分区时两边都继续响应，各自提供可能过期/不一致的实例列表，靠租约/TTL/最终一致慢慢收敛。
- **注册中心的实际选择**：配置中心、选主、分布式锁、元数据要"唯一视图" → 选 CP（ZK、etcd、Consul 的 Raft 部分）；大规模服务发现更怕"注册中心不可用导致新实例全注册不上" → 常选 AP（Eureka；Nacos 支持 AP/CP 两种模式按数据分流）。

---

## 二、背景：注册中心为什么会撞上 CAP

- **注册中心是控制面**：实例注册/下线、消费者订阅列表；一次注册失败或看到旧列表都会影响上游路由。脑裂时如果两边都认为自己是完整成员，就会出现两个"唯一 leader"或两个不同的实例列表
- **ZK 的设计选择**：用 leader + 多数派 quorum 做**全序广播**（Zab，Z4）；候选状态变更经 leader 提议、多数确认才生效；少数派凑不够 quorum 就不能卖写，集群状态保持在唯一分支
- **CP 不等于所有读都强一致**：follower/observer 可直接返回本地 DataTree，可能落后于 leader → 默认是**顺序一致性 + 单系统视图**；需要读到"截至此刻已提交写"时，客户端先 `sync()`
- **健康检查不等于应用健康**：ZK 会话只证明"客户端还能按节拍和服务端通信"；GC 卡死、下游挂了但会话还在，ZK 仍认为活着；网络抖动也可能让会话超时、临时节点被删（"活着被摘"）。这是 failure detector 的天然取舍

---

## 三、核心数据结构与入口

![ZooKeeper 注册中心与 CAP](01-注册中心与CAP-figs/fig1-cap-zk.png)

### 3.1 Quorum 与角色：多数派是 CP 的根

```java
// zookeeper-server/src/main/java/org/apache/zookeeper/server/quorum/flexible/QuorumMaj.java（节选）
    private Map<Long, QuorumServer> votingMembers = new HashMap<>();
    private Map<Long, QuorumServer> observingMembers = new HashMap<>();
    protected int half;

    public QuorumMaj(Map<Long, QuorumServer> allMembers) {
        this.allMembers = allMembers;
        for (QuorumServer qs : allMembers.values()) {
            if (qs.type == LearnerType.PARTICIPANT) {
                votingMembers.put(Long.valueOf(qs.id), qs);
            } else {
                observingMembers.put(Long.valueOf(qs.id), qs);
            }
        }
        half = votingMembers.size() / 2;
    }

    /**
     * Verifies if a set is a majority. Assumes that ackSet contains acks only
     * from votingMembers
     */
    public boolean containsQuorum(Set<Long> ackSet) {
        return (ackSet.size() > half);
    }
```

- **containsQuorum(ackSet) = ackSet.size() &gt; half，`half = votingMembers.size() / 2`**：2 个要 2 票（挂 1 台即无 quorum）；3 个要 2 票（容 1 台）；5 个要 3 票（容 2 台）；偶数不增容错
- **只有 PARTICIPANT 进 votingMembers**；observer 在 observingMembers，不投票、不计 quorum——扩展读/跨机房读，不提升写可用性
- QuorumMaj 是默认 QuorumVerifier；QuorumPeer 在 LOOKING/FOLLOWING/LEADING/OBSERVING 间切换，选主与 Zab 见 Z4/Z5

QuorumPeer.ServerState 有四个取值，角色与状态是两件事：PARTICIPANT 在启动或失去 leader 后处于 LOOKING（选举中，不提供正常读写），选出 leader 后当选者进入 LEADING、其余投票成员进入 FOLLOWING；OBSERVER 进入 OBSERVING，只接收 leader 的 INFORM 并服务本地读，不参与投票与提交确认。状态切换的边界是“是否形成多数派、是否完成同步”：只有 LEADING 会提议新写，FOLLOWING/OBSERVING 只能按 leader 的提交顺序应用，LOOKING 期间不对外提供一致性视图。

### 3.2 配置与启动：谁投票、谁是观察者

| 配置项 | 3.9.7 中的默认/约束 | 作用 |
|---|---|---|
| tickTime | ZooKeeperServer.DEFAULT_TICK_TIME = 3000（毫秒） | 心跳与超时的基本节拍 |
| initLimit / syncLimit | 无默认值，解析时若为 0 直接报错 | 初始化/同步超时按 tick 数换算 |
| electionAlg | 3，且只支持 3 | 选主算法 |
| peerType | PARTICIPANT | 未在 server.X 末尾标 :observer 时该节点投票 |
| maxClientCnxns | 60 | 单 IP 客户端连接上限（Z7 展开） |
| server.X | host:2888:3888&#91;:observer&#93; | 定义成员、角色与通信端口 |

解析顺序是先读 key/value 得到全局默认值，再按 server.X 逐条构建成员；peerType=observer 时全局默认角色变为观察者，单个 server.X 末尾的 :observer 也能单独覆盖。配置解析完成后才构造 QuorumPeer，所以“谁投票、谁观察”在启动前已经确定，运行中要改必须走动态重配置流程。

QuorumPeerMain.runFromConfig 的顺序不能颠倒：读取配置 → 建 QuorumPeer 与 ZKDatabase → quorumPeer.initialize()（回放快照与事务日志，得到本地 DataTree 与最高 zxid）→ quorumPeer.start()（进入 LOOKING，发起/参与选举）→ join() 等线程结束。先 initialize() 再 start()，是为了让节点带着正确的本地状态参加选举和同步；否则会在空状态上比较 zxid，既可能丢历史，也无法判断自己落后多少。

- **peerType 默认 PARTICIPANT**；可全局配 peerType=observer，或按节点 server.X=host:2888:3888:observer；server.&#42; 决定 voting/observing 成员
- **electionAlg 只支持 3**；QuorumPeerMain 解析配置 → runFromConfig → 建 QuorumPeer/ZKDatabase → quorumPeer.start() → join()，内部按 ServerState 跑 LOOKING/LEADING/FOLLOWING 分支
- **tickTime 默认 3000ms**；initLimit/syncLimit 若为 0 解析时直接抛异常（必填）；maxClientCnxns=60 限制单 IP 连接数（Z7 展开）

### 3.3 会话与临时节点：注册中心的"健康检查"

ZooKeeperServer 的默认 tickTime 是 3000ms；setMinSessionTimeout(-1) 取 tickTime&#42;2，setMaxSessionTimeout(-1) 取 tickTime&#42;20。这两个上下限不是客户端说了算：processConnectRequest 会把客户端请求的 timeout 夹进区间，再写入 ServerCnxn。约束意义是防止极短会话在 GC/网络抖动下频繁过期，也防止极长会话让死实例长时间留在成员列表里。

```java
// ZooKeeperServer.java（processConnectRequest 中 session timeout 的夹取节选）
        int sessionTimeout = request.getTimeOut();
        ...
        int minSessionTimeout = getMinSessionTimeout();
        if (sessionTimeout < minSessionTimeout) {
            sessionTimeout = minSessionTimeout;
        }
        int maxSessionTimeout = getMaxSessionTimeout();
        if (sessionTimeout > maxSessionTimeout) {
            sessionTimeout = maxSessionTimeout;
        }
        cnxn.setSessionTimeout(sessionTimeout);
```

- 逻辑：客户端请求的 timeout 先被 tickTime&#42;2 抬高、再被 tickTime&#42;20 压低，最后设到 ServerCnxn

SessionTrackerImpl.run 是一个单线程到期队列循环：先用 sessionExpiryQueue.getWaitTime() 取下一批到期前的等待时间，时间未到就 Thread.sleep(waitTime)；到点后 poll() 取出所有已到期会话，先 setSessionClosing(sessionId) 标记会话正在关闭，再交给 expirer.expire(s)。标记关闭必须在删除前做，这样同一时刻到达的请求不会一边看到“会话还可写”、一边节点已被清掉。真正的删除由 expire 下调到 DataTree.killSession，过期处理本身不做业务判断。

DataTree 在 createNode 末尾按 ephemeralOwner 分派：普通临时节点把路径加入 ephemerals&#91;sessionId&#93;，容器路径进 containers，TTL 路径进 ttls；这三类索引就是后续清理的依据。killSession(session, zxid) 先从 ephemerals 中 remove(session) 拿到该会话的路径集合，再逐条删除节点，删除按事务 zxid 执行并触发对应 watcher。先摘下索引再删除，保证清理过程中重复调用不会重复删同一节点，也让“会话过期”表现为一次受控的批量删除，而不是散落在各处的被动扫描。

- **会话超时**：min = tickTime&#42;2、max = tickTime&#42;20（可显式改）；默认 tickTime=3000 → **6s–60s**；客户端请求的 timeout 被夹到区间内
- **过期清理**：SessionTrackerImpl 轮询 sessionExpiryQueue → expire(s) → DataTree.killSession(session, zxid) 按 ephemerals 登记路径删掉该会话的临时节点
- **临时节点不能有子节点**；CreateMode 有 PERSISTENT/EPHEMERAL/两种 SEQUENTIAL/CONTAINER/两种 TTL；**顺序节点**后缀 10 位 0 填充（ZooKeeper.create 注释：fixed length of 10 digits, 0 padded）；TTL 节点无子节点且 TTL 内未修改才删
- **数据上限**：单 znode ≤ **1MB**（1,048,576 字节），只放地址/权重/少量 metadata

ClientCnxn 把会话超时拆成三份时间预算：connectTimeout = sessionTimeout / hostProvider.size()，即候选地址越多，单个地址的建连预算越小，避免一个不可达地址吃掉全部时间；readTimeout = sessionTimeout &#42; 2 / 3，用于判断当前连接是否已经失联；expirationTimeout = sessionTimeout &#42; 4 / 3。三者都从同一个 sessionTimeout 派生，因此客户端判死、发送 ping 和服务端到期使用同一量纲，但触发点不同。

```java
// ClientCnxn.java（SendThread 的会话超时与 ping 节选）
                    if (clientCnxnSocket.getIdleRecv() > readTimeout) {
                        String warnInfo = String.format(
                            "Client session timed out, have not heard from server in %dms for session id 0x%s",
                            clientCnxnSocket.getIdleRecv(), Long.toHexString(sessionId));
                        ...
                        changeZkState(States.CLOSED);
                        throw new SessionTimeoutException(warnInfo);
                    }
                    ...
                    int timeToNextPing = readTimeout / 2 - clientCnxnSocket.getIdleSend()
                        - ((clientCnxnSocket.getIdleSend() > 1000) ? 1000 : 0);
                    if (timeToNextPing <= 0 || clientCnxnSocket.getIdleSend() > MAX_SEND_PING_INTERVAL) {
                        sendPing();
                        clientCnxnSocket.updateLastSend();
                    }
```

- **客户端超时**：connectTimeout = sessionTimeout/地址数；readTimeout = sessionTimeout&#42;2/3；expirationTimeout = sessionTimeout&#42;4/3
- **ping**：空闲或在 readTimeout 一半前发 ping（PING_XID=-2）；服务端 touchSession 续期；超过 readTimeout 没收到任何包 → SessionTimeoutException，状态置 CLOSED；过期前用 sessionId/sessionPasswd 重连可续同一会话
- **边界**：检测的是**会话存活**不是业务可用；CONNECTED 只说明会话通道活着；要表达 readiness 需应用层额外标记/探活

![会话状态与失效判定](01-注册中心与CAP-figs/fig3-session-states.png)

### 3.4 CP 的读边界：读可能旧，sync() 才追最新

| 客户端状态 | 含义 | isAlive / isConnected |
|---|---|---|
| CONNECTING | 正在建立 TCP 连接 | true / false |
| ASSOCIATING | 已发连接请求，等待会话建立 | true / false |
| CONNECTED | 会话已建立，可正常收发 | true / true |
| CONNECTEDREADONLY | 少数派只读模式下的连接 | true / true |
| CLOSED | 正常或异常关闭 | false / false |
| AUTH_FAILED | 认证失败 | false / false |
| NOT_CONNECTED | 尚未连接/未就绪 | true / false |

两个判定方法故意分开：isAlive() 只是“没有进入 CLOSED/AUTH_FAILED”，重连窗口里仍为真；isConnected() 才表示此刻能发请求。业务健康检查如果只看 isAlive，会把正在重连的实例误判为健康；应使用 isConnected，或者干脆以注册/探活结果为准。

```java
// ZooKeeper.java（sync 节选）
    /**
     * Synchronous sync. Flushes channel between process and leader.
     */
    public void sync(final String path) throws KeeperException, InterruptedException {
        ...
        RequestHeader h = new RequestHeader();
        h.setType(ZooDefs.OpCode.sync);
        SyncRequest request = new SyncRequest();
        SyncResponse response = new SyncResponse();
        request.setPath(serverPath);
        ReplyHeader r = cnxn.submitRequest(h, request, response, null);
        if (r.getErr() != 0) {
            throw KeeperException.create(KeeperException.Code.get(r.getErr()), clientPath);
        }
    }
```

ReadOnlyZooKeeperServer 只在少数派一侧启用，且 QuorumPeer 的 LOOKING 分支要检查系统属性 readonlymode.enabled 为 true 才会创建它，**默认关闭**。它只接受 read-only 客户端，请求链最前面的 ReadOnlyRequestProcessor 会丢弃所有改状态请求，因此数据可能落后但不会被本地改写。它解决的是“被分区隔离后仍然可读”，不是“少数派也能写”；写仍然需要 quorum，所以它不改变 CP 的定位。

- **默认读**：follower/observer 读本地 DataTree，可能落后于 leader → 默认顺序一致 + 单系统视图，不是默认强线性一致读
- **最新已提交**：先 sync()，把客户端到 leader 的通道 flush 一次再读；代价是一次 leader 往返
- **可选只读模式**：QuorumPeer 的 LOOKING 分支检查 Boolean.getBoolean("readonlymode.enabled")，为 true 才启动 ReadOnlyZooKeeperServer（**默认关闭**）；它只服务 read-only 客户端，ReadOnlyRequestProcessor 丢弃写请求，客户端状态 CONNECTEDREADONLY。**默认 ZK 是写需 quorum、分区少数派不可用的 CP；只读模式也只是读降级**

### 3.5 为什么写慢、读快：sync 到磁盘的请求管道

```java
// server/src/main/java/org/apache/zookeeper/server/SyncRequestProcessor.java（类注释节选）
/**
 * This RequestProcessor logs requests to disk. It batches the requests to do
 * the io efficiently. The request is not passed to the next RequestProcessor
 * until its log has been synced to disk.
 *
 * SyncRequestProcessor is used in 3 different cases
 * 1. Leader - Sync request to disk and forward it to AckRequestProcessor which
 *             send ack back to itself.
 * 2. Follower - Sync request to disk and forward request to
 *             SendAckRequestProcessor which send the packets to leader.
 * ... Observer - Sync committed request to disk ... never send ack back ...
 */
```

- 写要经 leader 提议、follower 落盘（SyncRequestProcessor 批量 fsync txn log）再回 ack；**quorum 是"多数 participant 持久化 ack"**；读可走 follower 本地
- 所以 ZK 适合**元数据/配置/锁/选举**这类需要唯一顺序的少量写，不适合海量实例列表的极高频读写

---

## 四、关键流程

### 4.1 启动到集群可用

1. zkServer.sh start 进入 QuorumPeerMain，读取 zoo.cfg：tickTime 默认 3000ms，initLimit/syncLimit 必填，server.X 定义成员与角色（末尾 :observer 标观察者），dataDir 指定数据目录。
2. runFromConfig 构造 QuorumPeer、创建 QuorumVerifier（默认 QuorumMaj）和 ZKDatabase。
3. initialize() 回放快照和事务日志，得到本地 DataTree 与最高 zxid。
4. start() 后节点进入 LOOKING，按 electionAlg=3 参与选举；多数派选出 leader 后，leader 进入 LEADING，其余 participant 进入 FOLLOWING，observer 进入 OBSERVING。
5. 集群可用后，客户端可连任意节点：写请求转给 leader 并经 quorum 提交，读请求一般直接由本地 DataTree 返回。

### 4.2 注册一个实例（注册中心的闭环）

1. 实例启动，客户端发起连接，服务端把请求的 sessionTimeout 夹到 &#91;2×tickTime, 20×tickTime&#93;，分配 sessionId。
2. 实例执行 create -e /services/order/&lt;地址&gt; &lt;小元数据&gt;，写请求经当前连接转给 leader。
3. leader 把创建事务排进 zxid 顺序，follower 落盘并 ACK，多数派确认后提交；节点对外可见。
4. 消费者 getChildren("/services/order", watcher) 读到当前列表，并在服务端注册一次性 watch。
5. 实例正常关闭时调用 closeSession，临时节点立即删除；异常断连则停止 ping，服务端会话到期后由 SessionTrackerImpl 触发 `DataTree.killSession` 删除。
6. 两种路径都会在 DataTree 应用删除事务时触发 watcher，客户端收到事件后重新读取列表并重新注册。

- 注册必须在业务 ready 后；主动关闭会话可立即摘除；异常断连等 sessionTimeout。GC/网络抖动导致误过期时，旧临时节点被删，重连后是新 session，需要重新注册

![实例注册到摘除的端到端流程](01-注册中心与CAP-figs/fig2-register-lifecycle.png)

### 4.3 分区时 ZK 一侧发生什么

- **少数派**：凑不齐 quorum → 无法选主/提交写；leader 维持不了多数会退位 → LOOKING → 写失败/连接断开；readonlymode.enabled 默认 false，少数派默认不可用
- **多数派**：选出新 leader 继续提交，状态唯一；旧 leader 恢复后作为 follower 接受更新状态
- **客户端**：ConnectionLoss 表示结果丢失（写可能已提交也可能没提交），需要幂等/检查；SessionExpired 表示会话过期、临时节点已删，需重建会话并重新注册

### 4.4 AP 对照：为什么不是所有注册中心都选 ZK

| 注册中心 | CAP | 分区时行为 | 适合 |
|---|---|---|---|
| **ZooKeeper** | CP（默认） | 少数派不能写；读可能旧，可 sync()；只读模式默认关 | 选主、锁、配置元数据 |
| **Eureka** | AP | peer 复制、self-preservation 保留注册表，可能返回过期实例 | 大规模服务发现 |
| **Nacos** | AP/CP 双模式 | 临时实例走 AP（Distro），持久实例/配置走 CP | 发现 + 配置混合 |
| **etcd / Consul** | CP（Raft） | 多数派才能提交，少数派不可用 | 配置、KVS、租约 |

- 选型看"分区时要保什么"：要唯一成员/不双主 → ZK 的 CP；宁要旧实例也别注册中心整体不可用 → AP 注册中心 + 客户端缓存/重试。ZK 少数派不可用是设计成本，不是配置错误

---

## 五、设计取舍

- **CP vs AP**：CP 用分区时不可用换唯一视图；AP 用可能旧列表换可用。选主/锁/配置要 CP，大规模发现更常选 AP 或双模式
- **quorum 规模**：3 容 1、5 容 2；偶数不增容错；2 个无容错；observer 扩读不提写可用；跨可用区部署但 RTT 抬高写延迟
- **sessionTimeout/tickTime**：默认 tickTime=3000ms，session 夹在 2×~20×（6s–60s）。短超时摘除快但 GC/网络抖动误判多；长超时死实例残留久；调参结合 GC、RTT、规模
- **临时节点 vs 持久/TTL**：注册用临时；配置/顺序用持久；容器适合锁/选主结构；TTL 无子节点且 TTL 内未改才删；单 znode ≤1MB，临时节点不能有子节点
- **写 quorum+fsync，读本地**：写贵、读可扩展但可能旧；注册/发现尽量少写，Watcher/本地缓存分摊读；最新读才 `sync()`，别放热路径
- **健康检查语义**：会话=连接存活而非业务 ready；区分 liveness（临时节点）与 readiness（应用探针），不要指望 ZK 主动 HTTP/TCP 探活

---

## 六、生产视角

### 6.1 一个可用的最小配置

最小可用配置包含：tickTime（例如 2000ms；不配则源码默认 3000ms）、必填的 initLimit=10 与 syncLimit=5、指向持久盘的 dataDir、客户端端口 clientPort=2181，以及三个 participant 的 `server.1=zk1:2888:3888` 等。server.4=zk4:2888:3888:observer 加上 :observer 即成为观察者，不计票；maxClientCnxns 默认 60。dataDir 必须放在持久盘上，因为写延迟由事务日志 fsync 决定；participant 选 3 或 5 个并跨故障域部署。

- tickTime=2000 时 session 区间 4s–40s；不配 tickTime 时源码默认 3000ms → 6s–60s；客户端请求的 timeout 一定被夹到区间
- initLimit、syncLimit 必配（不配解析报错）；electionAlg 只支持 3；dataDir 要持久盘（txn log fsync 决定写延迟/一致性）；participant 用 3/5 并跨故障域

### 6.2 常用检查

- zkServer.sh status 看角色；日志关注 LOOKING/Leading/Following/选举/SessionExpired
- 四字命令 stat/srvr/mntr 需 4lw.commands.whitelist 放行；生产按需最小化
- mntr 看 OutstandingRequests、AvgLatency/MaxLatency、OpenFileDescriptorCount；GC、fsync、网络抖动都会影响 session 与写延迟
- 客户端统计 SessionExpired/ConnectionLoss，与服务端过期日志、实例列表闪断对齐

### 6.3 常见问题与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 实例从列表消失又出现 | 会话超时/误判：GC、网络抖动、timeout 太短 | 看服务端过期日志与 GC/网络；调大 sessionTimeout；客户端重连+重新注册 |
| 实例挂了但列表还在很久 | sessionTimeout 太长，或网络半开/进程假死 | 按故障域调小超时；应用 readiness 摘流；监控连接 |
| 分区时所有写失败 | 该侧为少数派（CP 设计） | 客户端重试/切多数派地址；确认 3 节点跨故障域 |
| 2 节点挂 1 台不可用 | half=1，需 2/2 票 | 部署 3 个 participant |
| 消费者读到旧实例 | 连到 follower/observer 读本地 DataTree | 需要最新时先 sync()；别假设 follower 实时 |
| 启动报 initLimit is not set / Invalid electionAlg | 配置缺项/旧配置 | 补齐 initLimit/syncLimit；electionAlg 保持 3 |
| 单次写入报数据过大 | znode 数据 > 1MB | 只存必要元数据，大配置/JSON 别放 znode |

### 6.4 参数表（ZooKeeper 3.9.7）

| 参数 | 默认 | 作用 / 注意 |
|---|---|---|
| tickTime | 3000ms | 心跳节拍；session 上下限与选举/同步超时基于它 |
| minSessionTimeout / maxSessionTimeout | 2× / 20× tickTime | 客户端请求被夹取到区间 |
| initLimit / syncLimit | 无默认，必填 | 初始化/同步超时 tick 数 |
| maxClientCnxns | 60 | 单 IP 连接数限制（Z7） |
| electionAlg | 3（仅支持 3） | 选举算法 |
| server.X | — | participant；加 :observer 为观察者 |
| peerType | participant | 全局可设 observer |
| 单 znode 数据 | 上限 1MB | 超限抛异常 |
| 顺序节点后缀 | 10 位 0 填充 | Z6 锁/队列使用 |
| readonlymode.enabled | false（系统属性） | 只读模式，默认关闭 |
| 4lw.commands.whitelist | 默认白名单 | 四字命令放行；生产慎配 |
| snapRetainCount / purgeInterval | 3 / 0 | 快照保留 / 自动清理关闭 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ZooKeeper 是 CP 还是 AP？为什么？"

**良好**：
> ZK 默认是 CP：用多数派 quorum 选主并提交写（QuorumMaj.containsQuorum：ackSet.size() &gt; votingMembers.size()/2），少数派凑不够多数就不能写，保证成员/状态唯一。分区时少数派不可用；3 个节点容忍 1 台，2 个挂 1 台就不可用。读在 follower 本地可能滞后，要最新读先 sync()；所以默认是顺序一致而非强线性一致读。

**优秀**（补充源码）：
> - QuorumMaj：`half = votingMembers.size()/2`、containsQuorum(ackSet)=ackSet.size()&gt;half；observer 在 observingMembers 不计票
> - QuorumPeer.ServerState：LOOKING/FOLLOWING/LEADING/OBSERVING；QuorumPeerConfig 默认 peerType=PARTICIPANT、electionAlg=3；tickTime 默认 DEFAULT_TICK_TIME=3000
> - 写：SyncRequestProcessor 注释说明 leader/follower 落盘后才 ack、observer 只持久化已提交事务不 ack（Zab/选主在 Z4/Z5）
> - 读：ZooKeeper.sync 发 OpCode.sync "Flushes channel between process and leader"；QuorumPeer 仅在 readonlymode.enabled=true 才在 LOOKING 启动 ReadOnlyZooKeeperServer，其 ReadOnlyRequestProcessor 丢弃写请求
> - 会话：setMinSessionTimeout(tickTime&#42;2)/setMaxSessionTimeout(tickTime&#42;20)；processConnectRequest clamp；SessionTrackerImpl.run 轮询到期队列 → DataTree.killSession

### 7.2 追问："ZK 的健康检查怎么做？临时节点为什么适合注册中心？"

> 客户端会话 + ping：ClientCnxn 按 readTimeout=sessionTimeout&#42;2/3 发 ping；服务端 SessionTrackerImpl 到期 expire(s) → DataTree.killSession 删除 ephemerals 中该会话的节点。注册用 EPHEMERAL 节点，进程/网络断了会话过期节点自动删除 → watcher 通知消费者（Z3）。**这是存活探测，不是业务健康**：GC 卡住/下游挂了/未 ready 不会识别，误判会让临时节点抖动。

### 7.3 追问："分区时为什么不会双主/双写？3 节点和 5 节点怎么选？observer 有用吗？"

> 少数派凑不够 quorum 不能选主和提交写，节点回 LOOKING；多数派选新 leader 继续提交，旧 leader 恢复后作为 follower 接受更新状态（Z4/Z5）。3 个 participant 容 1 台、5 个容 2 台，写延迟随 participant/RTT 增加；observer 不投票不计 quorum，只能扩读/跨机房读，不能提升写可用性；2 个无容错（half=1 要 2 票）。readonlymode.enabled 默认关，开了也只允许少数派只读。

### 7.4 追问："为什么不用 Eureka？SessionExpired 和 ConnectionLoss 区别？"

> 看分区保一致还是可用：ZK CP（唯一视图，适合锁/选主/配置元数据），Eureka AP（self-preservation、peer 复制，返回过期实例但注册中心不易整体不可用），Nacos 双模式，etcd/Consul 是 Raft CP。ConnectionLoss 是本次请求结果丢失（写可能已提交或没提交，重试需幂等/查状态）；SessionExpired 是会话超时已过期，临时节点已删，需要新会话并重新注册。二者分别对应 ClientCnxn 的 SessionTimeoutException/状态 CLOSED 和服务端 SessionTrackerImpl 过期清理。

### 7.5 追问："为什么 znode 不适合存大对象？顺序节点有什么用？"

> ZooKeeper.create 注释：单 znode 数据上限 1MB；znode 要在内存 DataTree、经多数派落盘复制，值越大写延迟/内存/快照越大；只放小元数据/配置指针。顺序节点自动加 10 位 0 填充递增序号，适合公平锁/队列（Z6）；临时节点不能有子节点，注册路径别设计成"临时父 + 子节点"。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 注册中心 | 注册/发现/健康检查/变更通知/唯一成员视图；CAP 中 P 必选，分区时选 C 或 A |
| ZK 的 CP 证据 | QuorumMaj.containsQuorum = ackSet.size() &gt; half，`half = votingMembers.size()/2`；observer 不计票；默认写需多数派、fsync 后 ack |
| quorum | 3 容 1、5 容 2；2 无容错；observer 扩读不提写可用 |
| 读语义 | follower 本地读可能旧；ZooKeeper.sync() flush 客户端到 leader 通道；readonlymode.enabled 默认 false，只读模式也丢弃写 |
| 健康检查 | 会话 + ping：ClientCnxn readTimeout=2/3 session；SessionTrackerImpl 过期 → DataTree.killSession 删临时节点；tickTime 默认 3000ms，session 夹在 2×~20×tickTime |
| CreateMode | 持久/临时/顺序/Container/TTL；顺序后缀 10 位 0 填充；单 znode ≤1MB；临时节点不能有子节点 |
| 选型 | ZK CP（锁/选举/元数据）；Eureka AP（大规模发现）；Nacos 双模式；etcd/Consul CP（Raft） |

下一篇：**Z2 · ZNode 与节点类型：一次服务注册的源码路径**——DataTree、DataNode、Stat 与 create 请求全链路。

---

*本文源码引用自 Apache ZooKeeper 3.9.7（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）的 QuorumMaj.java、QuorumPeer.java、QuorumPeerConfig.java、QuorumPeerMain.java、ZooKeeperServer.java、SessionTrackerImpl.java、DataTree.java、SyncRequestProcessor.java、ReadOnlyZooKeeperServer.java、ZooKeeper.java、ClientCnxn.java、CreateMode.java 等。函数名与默认值以该版本为准。*
