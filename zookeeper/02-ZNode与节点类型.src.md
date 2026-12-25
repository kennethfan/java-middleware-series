# ZooKeeper 源码深挖 ②/7 · ZNode 与节点类型：一次服务注册的源码路径

**ZNode 不是"带数据的路径"，而是 DataTree.nodes 里一条路径到 DataNode 的映射：DataNode 存 byte&#91;&#93; data、Long acl（ACL 缓存引用）、StatPersisted 和惰性 Set&lt;String&gt; children；DataTree 另按会话 id 记 ephemerals、按路径记 containers/ttls。注册一个实例走：ZooKeeper.create（CreateRequest.flags = createMode.toFlag()）→ 服务端 processPacket → PrepRequestProcessor.pRequest2TxnCreate（校验 path/ACL、**顺序节点在父路径后拼 %010d 格式的父 cversion**、生成 CreateTxn/CreateTTLTxn/CreateContainerTxn）→ leader 提议、多数提交（Z4）→ FinalRequestProcessor → ZKDatabase.processTxn → DataTree.processTxn → createNode。临时节点 ephemeralOwner = 会话 id、不能有子节点、会话过期随 killSession 删除；create 返回实际路径（顺序节点带后缀），create2 还返回 Stat。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 ZooKeeper 子系列第 2 篇（核心篇）。Z1 讲了 CAP 定位、quorum 与会话健康检查；Z2 进入**数据结构与注册写路径**：ZNode 由哪些字节/对象组成、7 种 CreateMode 在源码里怎么表示、一次 create 从客户端到 DataTree.createNode 的每个处理者、以及客户端读到的 Stat 是怎么算出来的（它不等于持久化的 StatPersisted）。
>
> **源码版本**：ZooKeeper **3.9.7**（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）。涉及 server/DataTree.java、DataNode.java、ZKDatabase.java、EphemeralType.java、ContainerManager.java、PrepRequestProcessor.java、FinalRequestProcessor.java、ZooKeeperServer.java、ZooKeeper.java、CreateMode.java、zookeeper-jute/src/main/resources/zookeeper.jute（Stat 定义）等。
>
> **注意**：总纲 Z2 锚点 DataTree.java 正确。这个版本里 **CreateMode 有 7 种**（含 CONTAINER 与两种 &#42;_WITH_TTL）；**TTL 节点需要 -Dzookeeper.extendedTypesEnabled=true**，否则 PrepRequestProcessor.validateCreateRequest 直接抛 KeeperException.UnimplementedException。DataTree 内部 cversion 与客户端 stat.cversion 也不是同一个值（见 3.2）。

---

## 一、先说人话：注册一个实例，ZNode 里发生了什么

先看输入：一条 create 请求由 path、data、ACL 和 flags 四部分组成，flags 来自 CreateMode.toFlag()；-e 只是命令行对 EPHEMERAL 的简写。父路径必须已经存在，ZK 不会像 mkdir -p 那样自动补建；data 是任意字节，不是 JSON 字段结构。下面按服务端处理顺序拆成五步，每一步都说明它在改什么。

| 步骤 | 发生了什么 | 关键对象 |
|---|---|---|
| 1. 客户端发 create | flags = CreateMode.EPHEMERAL.toFlag()（值 1），路径、data、ACL 打包成 CreateRequest | ZooKeeper.create、ClientCnxn.submitRequest |
| 2. 服务端准备事务 | 校验路径/会话/ACL，取父节点记录；父 cversion+1；若是顺序节点，路径拼上父 cversion 的 10 位数字后缀；生成 CreateTxn | PrepRequestProcessor.pRequest2TxnCreate |
| 3. 提交 | leader 提议、多数派落盘确认（Z4），事务按 zxid 顺序应用 | CreateTxn、TxnHeader |
| 4. 应用事务 | DataTree.processTxn 调 createNode：建 DataNode、挂到父 children、更新父 cversion/pzxid、ephemerals/containers/ttls 登记、记账 nodeDataSize | DataTree.createNode、DataNode |
| 5. 响应 | FinalRequestProcessor 构 `CreateResponse(rc.path)`（返回**实际路径**，顺序节点带后缀） | FinalRequestProcessor |

消费者随后 ls /services/order 看到实例；实例会话过期，Z1 的 DataTree.killSession 会删掉这条临时 znode；Z3 再讲消费者如何靠 Watcher 收到通知。

---

## 二、背景：ZNode 为什么设计成"树 + 小字节 + 版本号"

- **层次命名空间**：路径 /services/order/10.0.0.5:8080 类似文件系统；父路径必须存在；/ 是根；`PathUtils.validatePath` 校验合法性
- **只有字节和小元数据**：byte&#91;&#93; data ≤ **1MB**，无表结构/二级索引，节点全部放内存（DataTree）
- **版本与事务号**：Stat 有 version/cversion/aversion、czxid/mzxid/pzxid、时间；setData/delete 可带 version 做 CAS
- **节点类型服务于过期与顺序**：临时绑定会话（心跳）；顺序由父 cversion 生成后缀（队列/锁）；容器随最后子节点删除而回收；TTL 无子且久未改才清理
- **可复制**：DataTree 由按 zxid 排序的事务日志（SyncRequestProcessor 落盘、Zab 提交，Z4）重放；各节点重放同一 txn 得到相同树，读可本地返回

---

## 三、核心数据结构与源码

![ZNode 与一次服务注册路径](02-ZNode与节点类型-figs/fig1-znode-create.png)

### 3.1 DataTree 与 DataNode：路径哈希表 + 节点树

```java
// server/src/main/java/org/apache/zookeeper/server/DataTree.java（字段节选）
    private final NodeHashMap nodes;
    private final Map<Long, HashSet<String>> ephemerals = new ConcurrentHashMap<>();
    private final Set<String> containers = Collections.newSetFromMap(new ConcurrentHashMap<>());
    private final Set<String> ttls = Collections.newSetFromMap(new ConcurrentHashMap<>());
    private final ReferenceCountedACLCache aclCache = new ReferenceCountedACLCache();
    private final AtomicLong nodeDataSize = new AtomicLong(0);
    ...
    DataTree(DigestCalculator digestCalculator) {
        this.digestCalculator = digestCalculator;
        nodes = new NodeHashMapImpl(digestCalculator);
        nodes.put("", root);
        nodes.putWithoutDigest(rootZookeeper, root);
        ...
    }
```

```java
// server/src/main/java/org/apache/zookeeper/server/DataNode.java（字段与 children 节选）
public class DataNode implements Record {
    byte[] data;
    Long acl;
    public StatPersisted stat;
    private Set<String> children = null;
    ...
    public DataNode(byte[] data, Long acl, StatPersisted stat) {
        this.data = data;
        this.acl = acl;
        this.stat = stat;
    }

    public synchronized boolean addChild(String child) {
        if (children == null) {
            // let's be conservative on the typical number of children
            children = new HashSet<>(8);
        }
        return children.add(child);
    }
```

- **DataTree.nodes**：NodeHashMap 存路径→DataNode；/、/zookeeper 预置；事务单线程应用，读在节点上 synchronized
- **DataNode**：byte&#91;&#93; data、Long acl（ACL 去重引用）、StatPersisted stat、惰性 HashSet children（只存子节点名）
- **分类索引**：ephemerals（会话 id→临时路径集合，killSession 时删）、containers/ttls（特殊节点路径）、nodeDataSize（数据字节记账）
- **ACL 去重**：createNode 用 aclCache.convertAcls(acl) 取引用；删除时 removeUsage 归还

### 3.2 Stat 与 StatPersisted：客户端看到的不等于磁盘存的

Stat 是客户端看到的 11 个字段；服务端真正持久化的 StatPersisted 有 9 个字段，少了 dataLength 与 numChildren。对应关系如下：

| 字段 | 持久化于 StatPersisted | 说明 |
|---|---|---|
| czxid / mzxid / pzxid | 是 | 创建/最后修改/子节点最后变更的 zxid |
| ctime / mtime | 是 | 创建/修改时间（毫秒） |
| version / cversion / aversion | 是 | 数据/子节点/ACL 版本，内部 cversion 另有换算 |
| ephemeralOwner | 是 | 临时节点会话 id；非 NORMAL 类型存内部编码 |
| dataLength | 否，现算 | `data == null ? 0 : data.length` |
| numChildren | 否，现算 | 当前 children 集合大小 |

为什么拆成两套：dataLength/numChildren 是当前 DataNode 的派生值，和子节点集合、数据字节强相关，没必要每次事务都落盘；读时在 DataNode 锁内现算，天然和当前状态一致。反过来，凡是写路径需要比较的版本号、zxid、owner 都必须持久化，重放事务才知道节点处于什么状态。

copyStat 是在持有 DataNode 锁时把内部 StatPersisted 复制成客户端可见 Stat：先拷版本、时间、zxid 等持久字段，再补三个派生值——dataLength 取当前 data.length（null 记 0），numChildren 取 children 集合大小，cversion 用 stat.getCversion()&#42;2 - numChildren 换算成 v3 语义；ephemeralOwner 通过 getClientEphemeralOwner 返回，只有 EphemeralType.NORMAL 才暴露真实会话 id，容器/TTL 等非 NORMAL 类型统一显示 0。锁内完成复制再出锁，避免读到一半子节点/数据变化；这也解释了为什么客户端 cversion 与服务端内部值不同。

- **Stat 11 字段**：czxid/mzxid/pzxid、ctime/mtime、version/cversion/aversion、ephemeralOwner、dataLength、numChildren；**StatPersisted 只存 9 个**（无 dataLength/numChildren，现算）
- **cversion 客户端有换算**：to.setCversion(stat.getCversion()&#42;2 - numChildren)（v3 semantics）；**内部 parent.stat.getCversion() 才用于顺序后缀与更新父版本**，不要拿客户端 cversion 推断顺序号
- **ephemeralOwner 显示归零**：只有 EphemeralType.NORMAL 返回真实会话 id；容器/TTL 等非 NORMAL owner 由 copyStat 显示为 **0**
- **事务号/版本**：czxid/mzxid/pzxid 是 zxid（Z4 讲结构）；setData 成功 version+1，setACL 成功 aversion+1；**delete 用 checkAndIncVersion(nodeRecord.stat.getVersion(), deleteRequest.getVersion(), path) 校验数据 version**

### 3.3 七种 CreateMode 与 ephemeralOwner 编码

七种模式与 flag 的对应关系如下：

| flag | CreateMode | 临时 | 顺序 | 容器 | TTL |
|---|---|---|---|---|---|
| 0 | PERSISTENT | 否 | 否 | 否 | 否 |
| 1 | EPHEMERAL | 是 | 否 | 否 | 否 |
| 2 | PERSISTENT_SEQUENTIAL | 否 | 是 | 否 | 否 |
| 3 | EPHEMERAL_SEQUENTIAL | 是 | 是 | 否 | 否 |
| 4 | CONTAINER | 否 | 否 | 是 | 否 |
| 5 | PERSISTENT_WITH_TTL | 否 | 否 | 否 | 是 |
| 6 | PERSISTENT_SEQUENTIAL_WITH_TTL | 否 | 是 | 否 | 是 |

客户端把模式编码为 flags 随 CreateRequest 发出，服务端用 CreateMode.fromFlag(flags) 还原；isSequential/isEphemeral/isContainer/isTTL 四个布尔决定请求 opcode 与生成哪种事务对象。flag 是协议的一部分，不能只在客户端校验；服务端在 Prep 阶段会再检查一次组合是否合法。

ephemeralOwner 是一个多义字段：EphemeralType.get 先判断扩展类型开关 zookeeper.extendedTypesEnabled，开启且高字节掩码匹配 EXTENDED_MASK 时按扩展 feature bit 识别 TTL 等类型；未开启或非扩展编码时，ephemeralOwner == Long.MIN_VALUE 判为容器，0 判为 VOID（非临时），其余非 0 值就是普通临时节点的会话 id。因此 TTL 关闭时必须拒绝 TTL 创建，不能等到 DataTree 应用事务才失败；容器 owner 用 Long.MIN_VALUE 表示，客户端 copyStat 过滤后显示 0，避免把内部编码暴露成“会话 id”。

- **flag 0~6 ↔ CreateMode.fromFlag(flags)**；isSequential/isEphemeral/isContainer/isTTL 决定 opcode 与事务类型
- **ephemeralOwner 多义**：普通临时存**会话 id**（Prep 里 ephemeralOwner=request.sessionId；DataTree 用 header.getClientId()）；容器存 CONTAINER_EPHEMERAL_OWNER=Long.MIN_VALUE；TTL 存高字节 0xff 扩展编码（毫秒值在低位）
- **TTL 需 zookeeper.extendedTypesEnabled=true**，否则 validateCreateRequest 抛 UnimplementedException；TTL 语义是"无子节点且 TTL 内未修改才删"，不是创建后绝对过期
- **容器**由 ContainerManager 定期找"cversion>0 且无子节点"的空容器发删除；检查默认 **60s**（znode.container.checkIntervalMs）、限速 **10000/分钟**（znode.container.maxPerMinute）
- **临时节点不能有子节点**：Prep 的 ephemeralParent 判定后抛 NoChildrenForEphemeralsException

![存储结构与节点生命周期](02-ZNode与节点类型-figs/fig3-node-lifecycle.png)

### 3.4 顺序节点：后缀不是全局计数器，是父节点 cversion

```java
// server/src/main/java/org/apache/zookeeper/server/PrepRequestProcessor.java（pRequest2TxnCreate 节选）
        int parentCVersion = parentRecord.stat.getCversion();
        if (createMode.isSequential()) {
            path = path + String.format(Locale.ENGLISH, "%010d", parentCVersion);
        }
        validatePath(path, request.sessionId);
        try {
            if (getRecordForPath(path) != null) {
                throw new KeeperException.NodeExistsException(path);
            }
        } catch (KeeperException.NoNodeException e) {
            // ignore this one
        }
        boolean ephemeralParent = EphemeralType.get(parentRecord.stat.getEphemeralOwner()) == EphemeralType.NORMAL;
        if (ephemeralParent) {
            throw new KeeperException.NoChildrenForEphemeralsException(path);
        }
        int newCversion = parentRecord.stat.getCversion() + 1;
        ...
        if (type == OpCode.createContainer) {
            request.setTxn(new CreateContainerTxn(path, data, listACL, newCversion));
        } else if (type == OpCode.createTTL) {
            request.setTxn(new CreateTTLTxn(path, data, listACL, newCversion, ttl));
        } else {
            request.setTxn(new CreateTxn(path, data, listACL, createMode.isEphemeral(), newCversion));
        }
```

- **后缀 = 父内部 cversion 的 %010d**：实际路径 = 请求 path + 10 位 0 填充；**在 PrepRequestProcessor 生成**（不是 createNode），让事务固定实际 path，leader 提议/副本重放一致
- **newCversion = parentCVersion + 1** 随 CreateTxn 传入；createNode 仅在 parentCVersion &gt; parent.stat.getCversion() 时更新父节点，避免重放/模糊快照倒退
- **边界**：只保证同一父路径下有序，跨父无全局顺序；flag 由客户端传，合法 0~6

---

## 四、一次服务注册的完整源码路径

![一次 create 的端到端路径](02-ZNode与节点类型-figs/fig2-create-path.png)

### 4.1 客户端：ZooKeeper.create → CreateRequest

```java
// zookeeper-server/src/main/java/org/apache/zookeeper/ZooKeeper.java（create 节选）
    public String create(
        final String path,
        byte[] data,
        List<ACL> acl,
        CreateMode createMode) throws KeeperException, InterruptedException {
        final String clientPath = path;
        PathUtils.validatePath(clientPath, createMode.isSequential());
        EphemeralType.validateTTL(createMode, -1);
        validateACL(acl);
        final String serverPath = prependChroot(clientPath);

        RequestHeader h = new RequestHeader();
        h.setType(createMode.isContainer() ? ZooDefs.OpCode.createContainer : ZooDefs.OpCode.create);
        CreateRequest request = new CreateRequest();
        CreateResponse response = new CreateResponse();
        request.setData(data);
        request.setFlags(createMode.toFlag());
        request.setPath(serverPath);
        request.setAcl(acl);
        ReplyHeader r = cnxn.submitRequest(h, request, response, null);
        ...
        return response.getPath();   // chroot 时再截掉前缀
    }
```

- 客户端只做格式/合法性初检（path、TTL 参数、ACL 非空）→ 填 CreateRequest（flags=toFlag()）→ cnxn.submitRequest
- **create2**（带 Stat 重载）走 `OpCode.create2/createTTL`，响应 Create2Response(path, stat)；普通 create 只返回 path
- **返回实际路径**：顺序节点后缀由服务端追加，客户端必须用返回值

### 4.2 服务端入口：processPacket → firstProcessor

submitRequest 是所有服务端请求的统一入口：先 touch(si.cnxn) 续期该连接所属会话，再用 Request.isValid(si.type) 挡住未知包类型，最后把请求交给 firstProcessor.processRequest(si) 并记录在途请求数。firstProcessor 的链按角色不同：leader 依次经过请求预处理、提议、提交、最终应用；follower 先把写请求转发给 leader，读请求可以在本地处理。这个入口不区分读写语义，只做会话续期和合法性检查，真正的分类在后面的处理器里。

- **firstProcessor**：leader 为 LeaderRequestProcessor → PrepRequestProcessor → ProposalRequestProcessor → CommitProcessor → FinalRequestProcessor（Z4 细讲）；follower 经 FollowerRequestProcessor 提交给 leader；processPacket 前还有 throttle/auth 等处理
- 读请求（getData/getChildren/exists/stat）不走写事务；在 FinalRequestProcessor 读 ZKDatabase（watcher 见 Z3）

### 4.3 PrepRequestProcessor：校验、ACL、生成事务

pRequest2Txn 按 type 分派，创建类请求统一进 pRequest2TxnCreate。这一段是写路径的“确定性准备”阶段，顺序如下：

1. 用 CreateMode.fromFlag(flags) 还原节点类型，validateCreateRequest 检查 TTL 开关、ACL/路径等约束；
2. validatePathForCreate 校验父路径与会话，fixupACL 规范化 ACL，再取父节点记录；
3. checkACL(parentAcl, CREATE) 校验当前会话是否能在父节点下创建；
4. 若是顺序节点，把父节点内部 cversion 以 %010d 拼到路径末尾，并做存在性检查；
5. 若父节点是普通临时节点，直接抛 NoChildrenForEphemeralsException；
6. 计算 newCversion = parentCVersion + 1，按类型生成 CreateTxn/CreateTTLTxn/CreateContainerTxn；
7. 根据类型决定 ephemeralOwner：临时=会话 id、容器=Long.MIN_VALUE、TTL=扩展编码；构造新节点的 StatPersisted 和父节点的 ChangeRecord，把 childCount、cversion、pzxid 记进待应用变更。

关键不变量是：这些校验、顺序号和 owner 一旦在 Prep 阶段确定，就写进事务；后续 leader 提议、follower 落盘、所有副本重放同一事务时不再重新计算，所以同一 zxid 在每个节点得到同一棵树。Prep 还把父子 ChangeRecord 放进 outstandingChanges，让同一父节点上的下一个请求能看到尚未提交的 cversion，从而拿到连续的顺序号。

- **顺序**：参数校验 → 父节点/fixupACL → checkACL(parentAcl, CREATE) → 顺序后缀 → 冲突检查 → 父不能是临时节点 → newCversion → 配额 → 生成事务
- **outstandingChanges**：Prep 把父/新节点 ChangeRecord 放入待应用队列，下个请求能看到未提交变更 → 同父并发创建仍拿到连续顺序号/版本
- **事务内容**：path（已加后缀）、data、ACL、ephemeral 布尔、parentCVersion；TTL/Container 用专门事务类型；ACL 校验、配额 checkQuota 都在 Prep

### 4.4 提交与应用：FinalRequestProcessor → DataTree.createNode

事务提交后进入应用阶段：FinalRequestProcessor.applyRequest 调 zks.processTxn(request)，ZKDatabase.processTxn 再转给 DataTree.processTxn。这里不重新做校验（Prep 已做），只按事务类型把变更落到树和索引上，并返回 ProcessTxnResult（错误码、路径、Stat），供 FinalRequestProcessor 组响应。应用必须按 zxid 顺序、在每个副本上确定性执行，否则不同节点会得到不同子树。

读路径则直接走本地 DataTree：getData/getChildren 不经过写事务，不消耗 zxid，也不触发 quorum。它们只在 DataNode 上加锁复制当前数据/子节点，读完即返回，因此快但可能落后于 leader；这一点在 Z1 的读边界里已经说明。

DataTree.processTxn 按 header.getType() 分派：create 用 CreateTxn，临时节点 owner 取 header.getClientId()（会话 id）；create2 同样创建，但额外把 Stat 放进 ProcessTxnResult；createTTL 把 TTL 转成扩展 owner；createContainer 传 CONTAINER_EPHEMERAL_OWNER。分派只决定传什么参数给 createNode，真正的节点创建与索引登记都在 createNode 完成。这样客户端请求类型与服务端事务类型解耦：同一个 createNode 承载所有创建形态，重放时也只需看事务头。

```java
// DataTree.java（createNode 节选）
        int lastSlash = path.lastIndexOf('/');
        String parentName = path.substring(0, lastSlash);
        String childName = path.substring(lastSlash + 1);
        StatPersisted stat = createStat(zxid, time, ephemeralOwner);
        DataNode parent = nodes.get(parentName);
        if (parent == null) {
            throw new NoNodeException();
        }
        ...
        Long acls = aclCache.convertAcls(acl);
        ...
        nodes.preChange(parentName, parent);
        if (parentCVersion == -1) {
            parentCVersion = parent.stat.getCversion();
            parentCVersion++;
        }
        if (parentCVersion > parent.stat.getCversion()) {
            parent.stat.setCversion(parentCVersion);
            parent.stat.setPzxid(zxid);
        }
        DataNode child = new DataNode(data, acls, stat);
        parent.addChild(childName);
        nodes.postChange(parentName, parent);
        nodeDataSize.addAndGet(getNodeSize(path, child.data));
        nodes.put(path, child);
        EphemeralType ephemeralType = EphemeralType.get(ephemeralOwner);
        if (ephemeralType == EphemeralType.CONTAINER) {
            containers.add(path);
        } else if (ephemeralType == EphemeralType.TTL) {
            ttls.add(path);
        } else if (ephemeralOwner != 0) {
            HashSet<String> list = ephemerals.computeIfAbsent(ephemeralOwner, k -> new HashSet<>());
            synchronized (list) {
                list.add(path);
            }
        }
```

- **统一在 DataTree.processTxn 按 header.type 分派**：create（临时则 owner = header.getClientId()，即会话 id）、create2（额外带出 Stat）、createTTL/createContainer（owner 为 TTL 编码/Long.MIN_VALUE）
- **createNode 的关键动作**：切父/子名 → 找父（无则 NoNode）→ ACL 去重 → 父 cversion/pzxid 更新（带 preChange/postChange，用于 digest/顺序）→ new DataNode → parent.addChild → nodes.put(path, child) → 按 owner 类型登记到 ephemerals/containers/ttls → nodeDataSize 记账 → 响应带出 Stat
- **失败分支**：NodeExists（路径已存在，createNode 会先设置 existingChild.acl=acls 再抛？源码在 existingChild != null 时 existingChild.acl = acls; throw new NodeExistsException()）；NoNode 父不存在；NoChildrenForEphemerals 在 Prep 已拦；Unimplemented TTL 未开启

### 4.5 响应与读取：实际路径/Stat 从哪来

```java
// FinalRequestProcessor.java（响应节选）
            case OpCode.create: {
                lastOp = "CREA";
                rsp = new CreateResponse(rc.path);
                err = Code.get(rc.err);
                requestPathMetricsCollector.registerRequest(request.type, rc.path);
                break;
            }
            case OpCode.create2:
            case OpCode.createTTL:
            case OpCode.createContainer: {
                lastOp = "CREA";
                rsp = new Create2Response(rc.path, rc.stat);
                err = Code.get(rc.err);
                requestPathMetricsCollector.registerRequest(request.type, rc.path);
                break;
            }
```

getData/getChildren 都是本地读：拿到 DataNode 后在节点锁内 copyStat，把数据/子节点复制出来；读请求若带 watcher，则在同一临界区调用 dataWatches.addWatch(path, watcher) 或 childWatches.addWatch(path, watcher)。把“读状态”和“挂 watch”放在同一把节点锁里，是为了避免读完之后、挂 watch 之前节点恰好被改，导致客户端错过通知。getChildren 返回 new ArrayList&lt;&gt;(n.getChildren())，底层 children 是 HashSet，所以返回顺序不保证；需要稳定顺序时客户端要自己排序或使用顺序节点后缀。

- CreateResponse 只带 path；Create2 响应带 rc.path+Stat（createNode 的 outputStat 填出，copyStat 计算并换算）
- getData/getChildren 在 DataNode 上加锁读本地 DataTree；getChildren 返回 new ArrayList&lt;&gt;(HashSet)，**顺序不保证**——排序用客户端排序或顺序后缀
- watcher 注册点：dataWatches.addWatch / childWatches.addWatch（通知流程见 Z3）

---

## 五、设计取舍

- **树 + 路径哈希**：查找/定位 O(1)，但无 schema、不能按内容查询，只能路径 + 遍历子节点
- **内存全量 + txn 重放**：每个节点常驻内存，写只广播事务（path/data/acl）而非整棵树；数据必须小（≤1MB）、节点/子节点数可控
- **children 惰性 HashSet**：叶子省内存；子节点多时 ls/watch 贵且无序，大目录要分桶/哈希前缀，别把百万实例挂一个父节点
- **ACL 去重引用**：Long acl 指向 aclCache；代价是引用计数与 setACL 事务；读时 getACL 还原
- **类型边界**：临时不能当父节点；顺序后缀只到同父；容器删除是后台定期（60s、10000/分钟），不是瞬间；TTL 需开关且"无子+未改"才删，不是精准过期缓存
- **Stat 双视图**：客户端 `dataLength/numChildren` 现算、cversion 经 v3 换算；内部 cversion 才是顺序后缀来源
- **读写成本**：读本地可能旧；写走 leader quorum；高并发建同一父节点由 Prep 串行保证顺序，也容易成写热点

---

## 六、生产视角

### 6.1 注册一个实例的常用命令

生产排查可以用 zkCli.sh -server zk1:2181 建路径和执行 create -e、ls、get -s、stat：服务根和业务根用持久节点只建一次；实例注册用临时节点并把权重/协议等小元数据放 data；锁/队列用 create -s 并保存服务端返回的完整路径；ls 只用来观察子节点集合，get -s/stat 查看 data 与 Stat。CLI 与 Java 客户端走的是同一套服务端路径，命令行只是把请求参数包装了一层。

- 路径建议 /services/{service}/{host}:{port}，data 只放权重/版本/协议；用返回的**完整路径**做后续删除/监听；data 是字节，自行约定格式

### 6.2 Stat 各字段怎么看

| 字段 | 含义 | 注意 |
|---|---|---|
| czxid / mzxid / pzxid | 创建/最后修改/子节点最后变更的 zxid | 事务顺序号（Z4） |
| ctime / mtime | 创建/修改时间（毫秒） | 节点时间，不是业务时间 |
| version | 数据版本（setData 成功 +1） | 可做 CAS（setData/delete 指定 version） |
| cversion | 客户端看到的子节点变化版本 | **经 copyStat 换算 stat.cversion&#42;2 - numChildren**，不直接等于内部 cversion |
| aversion | ACL 版本 | setACL 成功 +1 |
| ephemeralOwner | 临时节点会话 id；非临时为 0 | 容器/TTL 在客户端也显示 0（getClientEphemeralOwner 只返回 NORMAL） |
| dataLength / numChildren | 当前数据长度/直接子节点数 | 现算，不在 StatPersisted 里 |

### 6.3 常见异常与处理

| 现象/异常 | 原因 | 处理 |
|---|---|---|
| NodeExistsException | 路径已存在（顺序节点路径不同，一般不会撞） | 注册前检查/复用路径；用 create2/捕获后重试；锁/队列用顺序节点 |
| NoNodeException | 父路径或读取路径不存在 | 先建父节点（持久）；检查路径拼接；顺序节点用返回的实际路径 |
| NoChildrenForEphemeralsException | 想在临时节点下创建子节点 | 注册用叶子临时节点；父路径用持久节点；容器（Container）适合做会被回收的父节点 |
| NotEmptyException | delete 时节点还有子节点 | 先删子或按树递归清理；业务上用容器节点兜底 |
| BadVersionException | delete/setData 的 version 与当前不符 | 并发修改失败，重读再试或不做 CAS（版本不匹配属正常）；不要拿客户端 cversion 当数据版本 |
| UnimplementedException | 创建 TTL 节点但未开扩展类型 | 启动参数 `-Dzookeeper.extendedTypesEnabled=true` 后再使用 TTL |
| NoAuthException | 父节点 CREATE 权限不足/ACL 不合法 | 调整 ACL 或认证（Z6/Z7 运维详讲）；fixupACL 会校验 |
| 顺序号不连续/对不上 | 后缀来自父内部 cversion，且删除/其他子节点创建都推进；ls 不排序 | 不要解析后缀当全局序号；用返回路径与自身排序；顺序号 10 位 0 填充 |
| ls 顺序和预期不同 | getChildren 返回 new ArrayList&lt;&gt;(HashSet)，无序 | 客户端排序或按顺序后缀排 |
| 写入数据失败/过大 | 单 znode data 上限 1MB；数据配额 | 只存小元数据，大配置放外部/配置中心；检查 quota |
| 容器节点一直没被删 | 容器检查默认 **60s** 一次，且只删空且 cversion&gt;0 的容器；限速 10000/分钟 | 等待检查周期；确认无子节点；znode.container.checkIntervalMs/maxPerMinute 可按需调（别关掉） |

### 6.4 关键参数表（ZooKeeper 3.9.7）

| 参数/属性 | 默认 | 说明 |
|---|---|---|
| 单 znode 数据上限 | 1MB（1,048,576 字节） | ZooKeeper.create 契约，超过失败 |
| 顺序节点后缀 | 10 位 0 填充 | %010d 父内部 cversion；每父独立 |
| zookeeper.extendedTypesEnabled | false（系统属性） | 开启 TTL 节点；不开则 TTL 创建 UnimplementedException |
| znode.container.checkIntervalMs | 60000ms | 容器空节点检查周期；系统属性（LeaderZooKeeperServer 读取） |
| znode.container.maxPerMinute | 10000 | 每分钟最多删除的容器数，防清理风暴 |
| CONTAINER_EPHEMERAL_OWNER | Long.MIN_VALUE | 容器节点 ephemeralOwner 内部编码；客户端显示 0 |
| 临时节点子节点 | 不允许 | 父节点为 NORMAL ephemeral 时抛 NoChildrenForEphemerals |
| maxClientCnxns | 60 | 单 IP 连接上限（Z1/Z7） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ZNode 是什么？一次服务注册在 ZooKeeper 里怎么走？"

**良好**：
> ZNode 由路径标识，存 data、ACL、Stat 和 children；父节点必须存在。服务注册用临时节点：ZooKeeper.create 发 CreateRequest，PrepRequestProcessor 校验/生成 CreateTxn，leader 提议并经多数提交后，FinalRequestProcessor → DataTree.processTxn → createNode 建 DataNode、挂父 children、登记 ephemerals。会话过期后 killSession 删除，消费者靠 watcher 感知（Z3）。

**优秀**（补充源码）：
> - DataTree：NodeHashMap nodes、ephemerals、containers/ttls、aclCache；DataNode：data、Long acl、StatPersisted、惰性 HashSet children
> - StatPersisted 9 字段；copyStat 算 dataLength/numChildren，cversion = stat.cversion&#42;2 - numChildren；非 NORMAL ephemeralOwner 显示 0
> - Prep.pRequest2TxnCreate：%010d 父内部 cversion；newCversion=parentCVersion+1；checkACL(parentAcl,CREATE)；owner：临时=sessionId、容器=Long.MIN_VALUE、TTL=编码值
> - FinalRequestProcessor.applyRequest → ZKDatabase.processTxn → DataTree.processTxn：临时 owner 取 header.getClientId()；create2 带出 Stat；createNode 登记 ephemerals/containers/ttls
> - getChildren 返回 new ArrayList&lt;&gt;(HashSet) 无序；getData/getChildren 加锁读并 copyStat，watcher 在此 addWatch

### 7.2 追问："持久、临时、顺序、容器、TTL 怎么选？"

> 持久：配置/服务根路径，需显式删；临时（EPHEMERAL）：实例注册、存活绑定会话，不能有子节点，会话过期自动删；顺序（PERSISTENT_SEQUENTIAL/EPHEMERAL_SEQUENTIAL）：队列/锁的公平顺序；容器（CONTAINER，owner=Long.MIN_VALUE）：可被回收的父节点，ContainerManager 定期删空容器（默认 60s 检查、10000/分钟）；TTL（PERSISTENT_WITH_TTL / PERSISTENT_SEQUENTIAL_WITH_TTL）：需 `-Dzookeeper.extendedTypesEnabled=true`，无子节点且 TTL 内未修改才删。7 种对应 CreateMode flag 0~6。

### 7.3 追问："顺序节点是怎么保证不重复的？后缀是全局递增吗？"

> 不是全局递增。PrepRequestProcessor.pRequest2TxnCreate 取父节点内部 cversion，String.format("%010d", parentCVersion) 拼在 path 后，并生成 newCversion=parentCVersion+1 的 CreateTxn；DataTree.createNode 只有在 parentCVersion &gt; parent.stat.getCversion() 时才更新父 cversion/pzxid。Prep 把父/新节点 ChangeRecord 放进 outstandingChanges，使同父节点并发创建按顺序拿到连续 cversion，事务在 leader 串行提出并经 quorum 提交、重放时 path 已固定。所以只保证同一父路径下有序；不同父路径没有共同顺序。

### 7.4 追问："Stat 里 cversion 和 version 有什么区别？为什么客户端 cversion 看着怪？"

> version 是数据版本：setData 成功 +1，setAcl 用 aversion；cversion 是子节点变更相关的内部版本，每次子节点创建/更新递增。DataNode.copyStat 给客户端返回 cversion = stat.getCversion()&#42;2 - numChildren（v3 语义兼容），所以客户端看到的 cversion 不是服务端内部值，不能拿它算下一个顺序号；PrepRequestProcessor 用的是 parentRecord.stat.getCversion()。dataLength/numChildren 也在 copyStat 现算，不在 StatPersisted。

### 7.5 追问："DataNode 和 DataTree 怎么存数据？为什么不存大 JSON？"

> DataTree 用 NodeHashMap 把所有路径→DataNode 放内存；DataNode 存 byte&#91;&#93; data、acl 引用、StatPersisted 和惰性 HashSet children；相同 ACL 通过 aclCache.convertAcls 去重为 Long 引用。单 znode data 上限 1MB（ZooKeeper.create 契约），且数据要随事务日志复制/快照、重放到每个节点；放大会抬内存、快照、写延迟。大对象放外部存储/对象存储，znode 只放指针/元数据。也无 schema/二级索引，不能按内容查询。

### 7.6 追问："ls 为什么看不到顺序？容器/临时节点怎么清理？"

> DataTree.getChildren 返回 new ArrayList&lt;&gt;(n.getChildren())，底层是 HashSet，顺序不保证；要稳定顺序用 GetChildren2 后客户端排序或用顺序节点后缀。临时节点在 DataTree.killSession（Z1：会话过期/关会话）时按 ephemerals.get(session) 删；容器由 ContainerManager 后台定时检查 cversion>0 且无子节点的路径，发出 deleteContainer 请求（LeaderZooKeeperServer 启动；默认 60s/次、10000/分钟）；TTL 需要扩展属性开启，并且只删"无子节点 + TTL 内未修改"的节点。容器删除是最终一致的清理，不保证最后一子删后立刻消失。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| DataTree | nodes（路径→DataNode）+ ephemerals（会话→路径集合）+ containers/ttls + aclCache + nodeDataSize |
| DataNode | byte&#91;&#93; data（≤1MB）、Long acl（ACL 去重引用）、StatPersisted stat、惰性 HashSet children（只存子名） |
| Stat | 11 字段；持久化只有 9 字段 StatPersisted；dataLength/numChildren 现算；客户端 cversion = stat.cversion&#42;2 - numChildren；非 NORMAL owner 显示 0 |
| 类型 | 7 种 CreateMode（flag 0~6）：持久/临时×顺序、CONTAINER、两种 TTL；临时不能有子节点；TTL 需 `zookeeper.extendedTypesEnabled=true` |
| ephemeralOwner | 临时=会话 id；容器=Long.MIN_VALUE；TTL=高位 0xff 编码 |
| 注册链路 | ZooKeeper.create（CreateRequest/flags）→ ZooKeeperServer.processPacket → PrepRequestProcessor.pRequest2TxnCreate（校验/ACL/顺序后缀/事务）→ leader quorum（Z4）→ FinalRequestProcessor → ZKDatabase.processTxn → DataTree.processTxn → createNode |
| 顺序节点 | 后缀 = %010d 父内部 cversion；newCversion=parentCVersion+1；只保证同父有序 |
| 响应/读 | create 返回实际 path；create2 带 Stat；本地加锁读、copyStat；getChildren 无序 |
| 清理 | 临时随会话过期 killSession；容器后台 ContainerManager（默认 60s/10000 每分钟）；TTL 按"无子+未改"清理 |

下一篇：**Z3 · Watcher 机制：一次性触发与惊群**——WatcherManager、dataWatches/childWatches、通知链路、2n+1 与惊群防护。

---

*本文源码引用自 Apache ZooKeeper 3.9.7（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）的 DataTree.java、DataNode.java、ZKDatabase.java、EphemeralType.java、ContainerManager.java、PrepRequestProcessor.java、FinalRequestProcessor.java、ZooKeeperServer.java、LeaderZooKeeperServer.java、ZooKeeper.java、CreateMode.java 等。函数名、默认值与字段以该版本为准。*
