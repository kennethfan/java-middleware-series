# ZooKeeper 源码深挖 ②/7 · ZNode 与节点类型：一次服务注册的源码路径

**ZNode 不是"带数据的路径"，而是 `DataTree.nodes` 里一条路径到 `DataNode` 的映射：`DataNode` 存 `byte[] data`、`Long acl`（ACL 缓存引用）、`StatPersisted` 和惰性 `Set<String> children`；`DataTree` 另按会话 id 记 `ephemerals`、按路径记 `containers`/`ttls`。注册一个实例走：`ZooKeeper.create`（`CreateRequest.flags = createMode.toFlag()`）→ 服务端 `processPacket` → `PrepRequestProcessor.pRequest2TxnCreate`（校验 path/ACL、**顺序节点在父路径后拼 `%010d` 格式的父 cversion**、生成 `CreateTxn`/`CreateTTLTxn`/`CreateContainerTxn`）→ leader 提议、多数提交（Z4）→ `FinalRequestProcessor` → `ZKDatabase.processTxn` → `DataTree.processTxn` → `createNode`。临时节点 `ephemeralOwner = 会话 id`、不能有子节点、会话过期随 `killSession` 删除；`create` 返回实际路径（顺序节点带后缀），`create2` 还返回 `Stat`。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 ZooKeeper 子系列第 2 篇（核心篇）。Z1 讲了 CAP 定位、quorum 与会话健康检查；Z2 进入**数据结构与注册写路径**：ZNode 由哪些字节/对象组成、7 种 `CreateMode` 在源码里怎么表示、一次 `create` 从客户端到 `DataTree.createNode` 的每个处理者、以及客户端读到的 `Stat` 是怎么算出来的（它不等于持久化的 `StatPersisted`）。
>
> **源码版本**：ZooKeeper **3.9.7**（tag `release-3.9.7`，commit `0cc8919035e246f6a6e3ebb4ef1df15c4243bce7`）。涉及 `server/DataTree.java`、`DataNode.java`、`ZKDatabase.java`、`EphemeralType.java`、`ContainerManager.java`、`PrepRequestProcessor.java`、`FinalRequestProcessor.java`、`ZooKeeperServer.java`、`ZooKeeper.java`、`CreateMode.java`、`zookeeper-jute/src/main/resources/zookeeper.jute`（Stat 定义）等。
>
> **注意**：总纲 Z2 锚点 `DataTree.java` 正确。这个版本里 **`CreateMode` 有 7 种**（含 `CONTAINER` 与两种 `*_WITH_TTL`）；**TTL 节点需要 `-Dzookeeper.extendedTypesEnabled=true`**，否则 `PrepRequestProcessor.validateCreateRequest` 直接抛 `KeeperException.UnimplementedException`。`DataTree` 内部 cversion 与客户端 `stat.cversion` 也不是同一个值（见 3.2）。

---

## 一、先说人话：注册一个实例，ZNode 里发生了什么

```bash
create -e /services/order/10.0.0.5:8080 '{"weight":1}'
```

| 步骤 | 发生了什么 | 关键对象 |
|---|---|---|
| 1. 客户端发 `create` | `flags = CreateMode.EPHEMERAL.toFlag()`（值 1），路径、data、ACL 打包成 `CreateRequest` | `ZooKeeper.create`、`ClientCnxn.submitRequest` |
| 2. 服务端准备事务 | 校验路径/会话/ACL，取父节点记录；父 cversion+1；若是顺序节点，路径拼上父 cversion 的 10 位数字后缀；生成 `CreateTxn` | `PrepRequestProcessor.pRequest2TxnCreate` |
| 3. 提交 | leader 提议、多数派落盘确认（Z4），事务按 zxid 顺序应用 | `CreateTxn`、`TxnHeader` |
| 4. 应用事务 | `DataTree.processTxn` 调 `createNode`：建 `DataNode`、挂到父 `children`、更新父 cversion/pzxid、`ephemerals`/`containers`/`ttls` 登记、记账 `nodeDataSize` | `DataTree.createNode`、`DataNode` |
| 5. 响应 | `FinalRequestProcessor` 构 `CreateResponse(rc.path)`（返回**实际路径**，顺序节点带后缀） | `FinalRequestProcessor` |

消费者随后 `ls /services/order` 看到实例；实例会话过期，Z1 的 `DataTree.killSession` 会删掉这条临时 znode；Z3 再讲消费者如何靠 Watcher 收到通知。

---

## 二、背景：ZNode 为什么设计成"树 + 小字节 + 版本号"

- **层次命名空间**：路径 `/services/order/10.0.0.5:8080` 类似文件系统；父路径必须存在；`/` 是根；`PathUtils.validatePath` 校验合法性
- **只有字节和小元数据**：`byte[] data` ≤ **1MB**，无表结构/二级索引，节点全部放内存（`DataTree`）
- **版本与事务号**：`Stat` 有 `version/cversion/aversion`、`czxid/mzxid/pzxid`、时间；`setData`/`delete` 可带 `version` 做 CAS
- **节点类型服务于过期与顺序**：临时绑定会话（心跳）；顺序由父 cversion 生成后缀（队列/锁）；容器随最后子节点删除而回收；TTL 无子且久未改才清理
- **可复制**：`DataTree` 由按 zxid 排序的事务日志（`SyncRequestProcessor` 落盘、Zab 提交，Z4）重放；各节点重放同一 txn 得到相同树，读可本地返回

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

- **`DataTree.nodes`**：`NodeHashMap` 存路径→`DataNode`；`/`、`/zookeeper` 预置；事务单线程应用，读在节点上 `synchronized`
- **`DataNode`**：`byte[] data`、`Long acl`（ACL 去重引用）、`StatPersisted stat`、惰性 `HashSet children`（只存子节点名）
- **分类索引**：`ephemerals`（会话 id→临时路径集合，`killSession` 时删）、`containers`/`ttls`（特殊节点路径）、`nodeDataSize`（数据字节记账）
- **ACL 去重**：`createNode` 用 `aclCache.convertAcls(acl)` 取引用；删除时 `removeUsage` 归还

### 3.2 Stat 与 StatPersisted：客户端看到的不等于磁盘存的

```text
# zookeeper-jute/src/main/resources/zookeeper.jute（节选）
class Stat {
    long czxid;        long mzxid;        long ctime;      long mtime;
    int version;       int cversion;      int aversion;
    long ephemeralOwner;  int dataLength;  int numChildren;  long pzxid;
}
# 服务端显式持久化的只有：
class StatPersisted {
    long czxid;  long mzxid;  long ctime;  long mtime;
    int version; int cversion; int aversion;
    long ephemeralOwner;  long pzxid;
}
```

```java
// DataNode.java（copyStat 节选）
    public synchronized void copyStat(Stat to) {
        ...
        to.setEphemeralOwner(getClientEphemeralOwner(stat));
        to.setDataLength(data == null ? 0 : data.length);
        int numChildren = 0;
        if (this.children != null) {
            numChildren = children.size();
        }
        // when we do the Cversion we need to translate from the count of the creates
        // to the count of the changes (v3 semantics)
        to.setCversion(stat.getCversion() * 2 - numChildren);
        to.setNumChildren(numChildren);
    }

    private static long getClientEphemeralOwner(StatPersisted stat) {
        EphemeralType ephemeralType = EphemeralType.get(stat.getEphemeralOwner());
        if (ephemeralType != EphemeralType.NORMAL) {
            return 0;
        }
        return stat.getEphemeralOwner();
    }
```

- **`Stat` 11 字段**：`czxid/mzxid/pzxid`、`ctime/mtime`、`version/cversion/aversion`、`ephemeralOwner`、`dataLength`、`numChildren`；**`StatPersisted` 只存 8 个**（无 `dataLength/numChildren`，现算）
- **`cversion` 客户端有换算**：`to.setCversion(stat.getCversion()*2 - numChildren)`（v3 semantics）；**内部 `parent.stat.getCversion()` 才用于顺序后缀与更新父版本**，不要拿客户端 cversion 推断顺序号
- **`ephemeralOwner` 显示归零**：只有 `EphemeralType.NORMAL` 返回真实会话 id；容器/TTL 等非 NORMAL owner 由 `copyStat` 显示为 **0**
- **事务号/版本**：`czxid/mzxid/pzxid` 是 zxid（Z4 讲结构）；`setData` 成功 `version+1`，`setACL` 成功 `aversion+1`；**delete 用 `checkAndIncVersion(nodeRecord.stat.getVersion(), deleteRequest.getVersion(), path)` 校验数据 `version`**

### 3.3 七种 CreateMode 与 ephemeralOwner 编码

```java
// zookeeper-server/src/main/java/org/apache/zookeeper/CreateMode.java（枚举节选）
    PERSISTENT(0, false, false, false, false),
    PERSISTENT_SEQUENTIAL(2, false, true, false, false),
    EPHEMERAL(1, true, false, false, false),
    EPHEMERAL_SEQUENTIAL(3, true, true, false, false),
    CONTAINER(4, false, false, true, false),
    PERSISTENT_WITH_TTL(5, false, false, false, true),
    PERSISTENT_SEQUENTIAL_WITH_TTL(6, false, true, false, true);
```

```java
// server/src/main/java/org/apache/zookeeper/server/EphemeralType.java（节选）
    public static final long CONTAINER_EPHEMERAL_OWNER = Long.MIN_VALUE;
    private static final long EXTENDED_MASK = 0xff00000000000000L;
    private static final long EXTENDED_BIT_TTL = 0x0000;
    ...
    public static EphemeralType get(long ephemeralOwner) {
        if (extendedEphemeralTypesEnabled()) {
            ...
            if ((ephemeralOwner & EXTENDED_MASK) == EXTENDED_MASK) {
                long extendedFeatureBit = getExtendedFeatureBit(ephemeralOwner);
                EphemeralType ephemeralType = extendedFeatureMap.get(extendedFeatureBit);
                ...
                return ephemeralType;
            }
        }
        if (ephemeralOwner == CONTAINER_EPHEMERAL_OWNER) {
            return CONTAINER;
        }
        return (ephemeralOwner == 0) ? VOID : NORMAL;
    }

    public static boolean extendedEphemeralTypesEnabled() {
        return Boolean.getBoolean("zookeeper.extendedTypesEnabled");
    }
```

- **flag 0~6 ↔ `CreateMode.fromFlag(flags)`**；`isSequential/isEphemeral/isContainer/isTTL` 决定 opcode 与事务类型
- **`ephemeralOwner` 多义**：普通临时存**会话 id**（`Prep` 里 `ephemeralOwner=request.sessionId`；`DataTree` 用 `header.getClientId()`）；容器存 `CONTAINER_EPHEMERAL_OWNER=Long.MIN_VALUE`；TTL 存高字节 `0xff` 扩展编码（毫秒值在低位）
- **TTL 需 `zookeeper.extendedTypesEnabled=true`**，否则 `validateCreateRequest` 抛 `UnimplementedException`；TTL 语义是"无子节点且 TTL 内未修改才删"，不是创建后绝对过期
- **容器**由 `ContainerManager` 定期找"cversion>0 且无子节点"的空容器发删除；检查默认 **60s**（`znode.container.checkIntervalMs`）、限速 **10000/分钟**（`znode.container.maxPerMinute`）
- **临时节点不能有子节点**：`Prep` 的 `ephemeralParent` 判定后抛 `NoChildrenForEphemeralsException`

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

- **后缀 = 父内部 cversion 的 `%010d`**：实际路径 = 请求 path + 10 位 0 填充；**在 `PrepRequestProcessor` 生成**（不是 `createNode`），让事务固定实际 path，leader 提议/副本重放一致
- **`newCversion = parentCVersion + 1`** 随 `CreateTxn` 传入；`createNode` 仅在 `parentCVersion > parent.stat.getCversion()` 时更新父节点，避免重放/模糊快照倒退
- **边界**：只保证同一父路径下有序，跨父无全局顺序；flag 由客户端传，合法 0~6

---

## 四、一次服务注册的完整源码路径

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

- 客户端只做格式/合法性初检（path、TTL 参数、ACL 非空）→ 填 `CreateRequest`（`flags=toFlag()`）→ `cnxn.submitRequest`
- **`create2`**（带 `Stat` 重载）走 `OpCode.create2/createTTL`，响应 `Create2Response(path, stat)`；普通 `create` 只返回 path
- **返回实际路径**：顺序节点后缀由服务端追加，客户端必须用返回值

### 4.2 服务端入口：processPacket → firstProcessor

```java
// zookeeper-server/src/main/java/org/apache/zookeeper/server/ZooKeeperServer.java（submitRequest 节选）
            touch(si.cnxn);
            boolean validpacket = Request.isValid(si.type);
            if (validpacket) {
                setLocalSessionFlag(si);
                firstProcessor.processRequest(si);
                if (si.cnxn != null) {
                    incInProcess();
                }
            } else {
                LOG.warn("Received packet at server of unknown type {}", si.type);
            }
```

- **`firstProcessor`**：leader 为 `LeaderRequestProcessor → PrepRequestProcessor → ProposalRequestProcessor → CommitProcessor → FinalRequestProcessor`（Z4 细讲）；follower 经 `FollowerRequestProcessor` 提交给 leader；`processPacket` 前还有 throttle/auth 等处理
- 读请求（getData/getChildren/exists/stat）不走写事务；在 `FinalRequestProcessor` 读 `ZKDatabase`（watcher 见 Z3）

### 4.3 PrepRequestProcessor：校验、ACL、生成事务

```java
// PrepRequestProcessor.java（pRequest2Txn 与 pRequest2TxnCreate 节选）
        switch (type) {
        case OpCode.create:
        case OpCode.create2:
        case OpCode.createTTL:
        case OpCode.createContainer: {
            pRequest2TxnCreate(type, request, record);
            break;
        }
...
        CreateMode createMode = CreateMode.fromFlag(flags);
        validateCreateRequest(path, createMode, request, ttl);
        String parentPath = validatePathForCreate(path, request.sessionId);

        List<ACL> listACL = fixupACL(path, request.authInfo, acl);
        ChangeRecord parentRecord = getRecordForPath(parentPath);

        zks.checkACL(request.cnxn, parentRecord.acl, ZooDefs.Perms.CREATE, request.authInfo, path, listACL);
        int parentCVersion = parentRecord.stat.getCversion();
        if (createMode.isSequential()) {
            path = path + String.format(Locale.ENGLISH, "%010d", parentCVersion);
        }
        ...
        long ephemeralOwner = 0;
        if (createMode.isContainer()) {
            ephemeralOwner = EphemeralType.CONTAINER_EPHEMERAL_OWNER;
        } else if (createMode.isTTL()) {
            ephemeralOwner = EphemeralType.TTL.toEphemeralOwner(ttl);
        } else if (createMode.isEphemeral()) {
            ephemeralOwner = request.sessionId;
        }
        ...
        StatPersisted s = DataTree.createStat(hdr.getZxid(), hdr.getTime(), ephemeralOwner);
        parentRecord = parentRecord.duplicate(request.getHdr().getZxid());
        parentRecord.childCount++;
        parentRecord.stat.setCversion(newCversion);
        parentRecord.stat.setPzxid(request.getHdr().getZxid());
        ...
        addChangeRecord(parentRecord);
        ChangeRecord nodeRecord = new ChangeRecord(request.getHdr().getZxid(), path, s, 0, listACL);
        nodeRecord.data = data;
        ...
        addChangeRecord(nodeRecord);
```

- **顺序**：参数校验 → 父节点/`fixupACL` → `checkACL(parentAcl, CREATE)` → 顺序后缀 → 冲突检查 → 父不能是临时节点 → `newCversion` → 配额 → 生成事务
- **`outstandingChanges`**：`Prep` 把父/新节点 `ChangeRecord` 放入待应用队列，下个请求能看到未提交变更 → 同父并发创建仍拿到连续顺序号/版本
- **事务内容**：path（已加后缀）、data、ACL、`ephemeral` 布尔、`parentCVersion`；TTL/Container 用专门事务类型；ACL 校验、配额 `checkQuota` 都在 Prep

### 4.4 提交与应用：FinalRequestProcessor → DataTree.createNode

```java
// FinalRequestProcessor.java（节选）
    private ProcessTxnResult applyRequest(Request request) {
        ProcessTxnResult rc = zks.processTxn(request);
        ...
```

```java
// ZKDatabase.java（节选）
    public ProcessTxnResult processTxn(TxnHeader hdr, Record txn, TxnDigest digest) {
        return dataTree.processTxn(hdr, txn, digest);
    }
```

```java
// DataTree.java（processTxn 节选）
            case OpCode.create:
                CreateTxn createTxn = (CreateTxn) txn;
                rc.path = createTxn.getPath();
                createNode(
                    createTxn.getPath(),
                    createTxn.getData(),
                    createTxn.getAcl(),
                    createTxn.getEphemeral() ? header.getClientId() : 0,
                    createTxn.getParentCVersion(),
                    header.getZxid(),
                    header.getTime(),
                    null);
                break;
            case OpCode.create2:
                ...
                Stat stat = new Stat();
                createNode(..., stat);
                rc.stat = stat;
                break;
            case OpCode.createTTL:
                createNode(..., EphemeralType.TTL.toEphemeralOwner(createTtlTxn.getTtl()), ...);
                ...
            case OpCode.createContainer:
                createNode(..., EphemeralType.CONTAINER_EPHEMERAL_OWNER, ...);
```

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

- **统一在 `DataTree.processTxn` 按 `header.type` 分派**：`create`（临时则 owner = `header.getClientId()`，即会话 id）、`create2`（额外带出 `Stat`）、`createTTL`/`createContainer`（owner 为 TTL 编码/`Long.MIN_VALUE`）
- **`createNode` 的关键动作**：切父/子名 → 找父（无则 `NoNode`）→ ACL 去重 → 父 cversion/pzxid 更新（带 `preChange/postChange`，用于 digest/顺序）→ `new DataNode` → `parent.addChild` → `nodes.put(path, child)` → 按 owner 类型登记到 `ephemerals`/`containers`/`ttls` → `nodeDataSize` 记账 → 响应带出 `Stat`
- **失败分支**：`NodeExists`（路径已存在，`createNode` 会先设置 `existingChild.acl=acls` 再抛？源码在 `existingChild != null` 时 `existingChild.acl = acls; throw new NodeExistsException()`）；`NoNode` 父不存在；`NoChildrenForEphemerals` 在 Prep 已拦；`Unimplemented` TTL 未开启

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

```java
// DataTree.java（getData / getChildren 节选）
    public byte[] getData(String path, Stat stat, Watcher watcher) throws NoNodeException {
        DataNode n = nodes.get(path);
        if (n == null) {
            throw new NoNodeException();
        }
        byte[] data;
        synchronized (n) {
            n.copyStat(stat);
            if (watcher != null) {
                dataWatches.addWatch(path, watcher);
            }
            data = n.data;
        }
        updateReadStat(path, data == null ? 0 : data.length);
        return data;
    }

    public List<String> getChildren(String path, Stat stat, Watcher watcher) throws NoNodeException {
        ...
        synchronized (n) {
            if (stat != null) {
                n.copyStat(stat);
            }
            children = new ArrayList<>(n.getChildren());
            if (watcher != null) {
                childWatches.addWatch(path, watcher);
            }
        }
        ...
        return children;
    }
```

- `CreateResponse` 只带 path；`Create2` 响应带 `rc.path`+`Stat`（`createNode` 的 `outputStat` 填出，`copyStat` 计算并换算）
- `getData/getChildren` 在 `DataNode` 上加锁读本地 `DataTree`；`getChildren` 返回 `new ArrayList<>(HashSet)`，**顺序不保证**——排序用客户端排序或顺序后缀
- watcher 注册点：`dataWatches.addWatch` / `childWatches.addWatch`（通知流程见 Z3）

---

## 五、设计取舍

- **树 + 路径哈希**：查找/定位 O(1)，但无 schema、不能按内容查询，只能路径 + 遍历子节点
- **内存全量 + txn 重放**：每个节点常驻内存，写只广播事务（path/data/acl）而非整棵树；数据必须小（≤1MB）、节点/子节点数可控
- **children 惰性 HashSet**：叶子省内存；子节点多时 `ls`/watch 贵且无序，大目录要分桶/哈希前缀，别把百万实例挂一个父节点
- **ACL 去重引用**：`Long acl` 指向 `aclCache`；代价是引用计数与 `setACL` 事务；读时 `getACL` 还原
- **类型边界**：临时不能当父节点；顺序后缀只到同父；容器删除是后台定期（60s、10000/分钟），不是瞬间；TTL 需开关且"无子+未改"才删，不是精准过期缓存
- **Stat 双视图**：客户端 `dataLength/numChildren` 现算、`cversion` 经 v3 换算；内部 cversion 才是顺序后缀来源
- **读写成本**：读本地可能旧；写走 leader quorum；高并发建同一父节点由 Prep 串行保证顺序，也容易成写热点

---

## 六、生产视角

### 6.1 注册一个实例的常用命令

```bash
zkCli.sh -server zk1:2181
# 服务根（持久节点，只建一次）
create /services ""
create /services/order ""
# 实例注册：临时节点，data 放小元数据
create -e /services/order/10.0.0.5:8080 '{"weight":1}'
# 顺序节点（锁/队列用，返回带 10 位后缀的实际路径）
create -s /locks/order- 'lock'
# 查看与读取
ls /services/order
get -s /services/order/10.0.0.5:8080
stat /services/order
```

- 路径建议 `/services/{service}/{host}:{port}`，data 只放权重/版本/协议；用返回的**完整路径**做后续删除/监听；data 是字节，自行约定格式

### 6.2 Stat 各字段怎么看

| 字段 | 含义 | 注意 |
|---|---|---|
| `czxid` / `mzxid` / `pzxid` | 创建/最后修改/子节点最后变更的 zxid | 事务顺序号（Z4） |
| `ctime` / `mtime` | 创建/修改时间（毫秒） | 节点时间，不是业务时间 |
| `version` | 数据版本（setData 成功 +1） | 可做 CAS（setData/delete 指定 version） |
| `cversion` | 客户端看到的子节点变化版本 | **经 `copyStat` 换算 `stat.cversion*2 - numChildren`**，不直接等于内部 cversion |
| `aversion` | ACL 版本 | setACL 成功 +1 |
| `ephemeralOwner` | 临时节点会话 id；非临时为 0 | 容器/TTL 在客户端也显示 0（`getClientEphemeralOwner` 只返回 NORMAL） |
| `dataLength` / `numChildren` | 当前数据长度/直接子节点数 | 现算，不在 `StatPersisted` 里 |

### 6.3 常见异常与处理

| 现象/异常 | 原因 | 处理 |
|---|---|---|
| `NodeExistsException` | 路径已存在（顺序节点路径不同，一般不会撞） | 注册前检查/复用路径；用 `create2`/捕获后重试；锁/队列用顺序节点 |
| `NoNodeException` | 父路径或读取路径不存在 | 先建父节点（持久）；检查路径拼接；顺序节点用返回的实际路径 |
| `NoChildrenForEphemeralsException` | 想在临时节点下创建子节点 | 注册用叶子临时节点；父路径用持久节点；容器（Container）适合做会被回收的父节点 |
| `NotEmptyException` | delete 时节点还有子节点 | 先删子或按树递归清理；业务上用容器节点兜底 |
| `BadVersionException` | delete/setData 的 version 与当前不符 | 并发修改失败，重读再试或不做 CAS（版本不匹配属正常）；不要拿客户端 `cversion` 当数据版本 |
| `UnimplementedException` | 创建 TTL 节点但未开扩展类型 | 启动参数 `-Dzookeeper.extendedTypesEnabled=true` 后再使用 TTL |
| `NoAuthException` | 父节点 CREATE 权限不足/ACL 不合法 | 调整 ACL 或认证（Z6/Z7 运维详讲）；`fixupACL` 会校验 |
| 顺序号不连续/对不上 | 后缀来自父内部 cversion，且删除/其他子节点创建都推进；`ls` 不排序 | 不要解析后缀当全局序号；用返回路径与自身排序；顺序号 10 位 0 填充 |
| `ls` 顺序和预期不同 | `getChildren` 返回 `new ArrayList<>(HashSet)`，无序 | 客户端排序或按顺序后缀排 |
| 写入数据失败/过大 | 单 znode data 上限 1MB；数据配额 | 只存小元数据，大配置放外部/配置中心；检查 quota |
| 容器节点一直没被删 | 容器检查默认 **60s** 一次，且只删空且 `cversion>0` 的容器；限速 10000/分钟 | 等待检查周期；确认无子节点；`znode.container.checkIntervalMs`/`maxPerMinute` 可按需调（别关掉） |

### 6.4 关键参数表（ZooKeeper 3.9.7）

| 参数/属性 | 默认 | 说明 |
|---|---|---|
| 单 znode 数据上限 | 1MB（1,048,576 字节） | `ZooKeeper.create` 契约，超过失败 |
| 顺序节点后缀 | 10 位 0 填充 | `%010d` 父内部 cversion；每父独立 |
| `zookeeper.extendedTypesEnabled` | false（系统属性） | 开启 TTL 节点；不开则 TTL 创建 `UnimplementedException` |
| `znode.container.checkIntervalMs` | 60000ms | 容器空节点检查周期；系统属性（`LeaderZooKeeperServer` 读取） |
| `znode.container.maxPerMinute` | 10000 | 每分钟最多删除的容器数，防清理风暴 |
| `CONTAINER_EPHEMERAL_OWNER` | `Long.MIN_VALUE` | 容器节点 `ephemeralOwner` 内部编码；客户端显示 0 |
| 临时节点子节点 | 不允许 | 父节点为 NORMAL ephemeral 时抛 `NoChildrenForEphemerals` |
| `maxClientCnxns` | 60 | 单 IP 连接上限（Z1/Z7） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ZNode 是什么？一次服务注册在 ZooKeeper 里怎么走？"

**良好**：
> ZNode 由路径标识，存 data、ACL、Stat 和 children；父节点必须存在。服务注册用临时节点：`ZooKeeper.create` 发 `CreateRequest`，`PrepRequestProcessor` 校验/生成 `CreateTxn`，leader 提议并经多数提交后，`FinalRequestProcessor → DataTree.processTxn → createNode` 建 `DataNode`、挂父 children、登记 `ephemerals`。会话过期后 `killSession` 删除，消费者靠 watcher 感知（Z3）。

**优秀**（补充源码）：
> - `DataTree`：`NodeHashMap nodes`、`ephemerals`、`containers/ttls`、`aclCache`；`DataNode`：`data`、`Long acl`、`StatPersisted`、惰性 `HashSet children`
> - `StatPersisted` 8 字段；`copyStat` 算 `dataLength/numChildren`，`cversion = stat.cversion*2 - numChildren`；非 NORMAL `ephemeralOwner` 显示 0
> - `Prep.pRequest2TxnCreate`：`%010d` 父内部 cversion；`newCversion=parentCVersion+1`；`checkACL(parentAcl,CREATE)`；owner：临时=sessionId、容器=`Long.MIN_VALUE`、TTL=编码值
> - `FinalRequestProcessor.applyRequest → ZKDatabase.processTxn → DataTree.processTxn`：临时 owner 取 `header.getClientId()`；`create2` 带出 Stat；`createNode` 登记 `ephemerals/containers/ttls`
> - `getChildren` 返回 `new ArrayList<>(HashSet)` 无序；`getData/getChildren` 加锁读并 `copyStat`，watcher 在此 `addWatch`

### 7.2 追问："持久、临时、顺序、容器、TTL 怎么选？"

> 持久：配置/服务根路径，需显式删；临时（EPHEMERAL）：实例注册、存活绑定会话，不能有子节点，会话过期自动删；顺序（PERSISTENT_SEQUENTIAL/EPHEMERAL_SEQUENTIAL）：队列/锁的公平顺序；容器（CONTAINER，owner=`Long.MIN_VALUE`）：可被回收的父节点，`ContainerManager` 定期删空容器（默认 60s 检查、10000/分钟）；TTL（PERSISTENT_WITH_TTL / PERSISTENT_SEQUENTIAL_WITH_TTL）：需 `-Dzookeeper.extendedTypesEnabled=true`，无子节点且 TTL 内未修改才删。7 种对应 `CreateMode` flag 0~6。

### 7.3 追问："顺序节点是怎么保证不重复的？后缀是全局递增吗？"

> 不是全局递增。`PrepRequestProcessor.pRequest2TxnCreate` 取父节点内部 cversion，`String.format("%010d", parentCVersion)` 拼在 path 后，并生成 `newCversion=parentCVersion+1` 的 `CreateTxn`；`DataTree.createNode` 只有在 `parentCVersion > parent.stat.getCversion()` 时才更新父 cversion/pzxid。Prep 把父/新节点 `ChangeRecord` 放进 outstandingChanges，使同父节点并发创建按顺序拿到连续 cversion，事务在 leader 串行提出并经 quorum 提交、重放时 path 已固定。所以只保证同一父路径下有序；不同父路径没有共同顺序。

### 7.4 追问："Stat 里 cversion 和 version 有什么区别？为什么客户端 cversion 看着怪？"

> `version` 是数据版本：`setData` 成功 +1，`setAcl` 用 `aversion`；`cversion` 是子节点变更相关的内部版本，每次子节点创建/更新递增。`DataNode.copyStat` 给客户端返回 `cversion = stat.getCversion()*2 - numChildren`（v3 语义兼容），所以客户端看到的 `cversion` 不是服务端内部值，不能拿它算下一个顺序号；`PrepRequestProcessor` 用的是 `parentRecord.stat.getCversion()`。`dataLength/numChildren` 也在 `copyStat` 现算，不在 `StatPersisted`。

### 7.5 追问："DataNode 和 DataTree 怎么存数据？为什么不存大 JSON？"

> `DataTree` 用 `NodeHashMap` 把所有路径→`DataNode` 放内存；`DataNode` 存 `byte[] data`、`acl` 引用、`StatPersisted` 和惰性 `HashSet children`；相同 ACL 通过 `aclCache.convertAcls` 去重为 `Long` 引用。单 znode data 上限 1MB（`ZooKeeper.create` 契约），且数据要随事务日志复制/快照、重放到每个节点；放大会抬内存、快照、写延迟。大对象放外部存储/对象存储，znode 只放指针/元数据。也无 schema/二级索引，不能按内容查询。

### 7.6 追问："ls 为什么看不到顺序？容器/临时节点怎么清理？"

> `DataTree.getChildren` 返回 `new ArrayList<>(n.getChildren())`，底层是 `HashSet`，顺序不保证；要稳定顺序用 `GetChildren2` 后客户端排序或用顺序节点后缀。临时节点在 `DataTree.killSession`（Z1：会话过期/关会话）时按 `ephemerals.get(session)` 删；容器由 `ContainerManager` 后台定时检查 cversion>0 且无子节点的路径，发出 `deleteContainer` 请求（`LeaderZooKeeperServer` 启动；默认 60s/次、10000/分钟）；TTL 需要扩展属性开启，并且只删"无子节点 + TTL 内未修改"的节点。容器删除是最终一致的清理，不保证最后一子删后立刻消失。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| DataTree | `nodes`（路径→DataNode）+ `ephemerals`（会话→路径集合）+ `containers`/`ttls` + `aclCache` + `nodeDataSize` |
| DataNode | `byte[] data`（≤1MB）、`Long acl`（ACL 去重引用）、`StatPersisted stat`、惰性 `HashSet children`（只存子名） |
| Stat | 11 字段；持久化只有 8 字段 `StatPersisted`；`dataLength/numChildren` 现算；客户端 `cversion = stat.cversion*2 - numChildren`；非 NORMAL owner 显示 0 |
| 类型 | 7 种 `CreateMode`（flag 0~6）：持久/临时×顺序、CONTAINER、两种 TTL；临时不能有子节点；TTL 需 `zookeeper.extendedTypesEnabled=true` |
| ephemeralOwner | 临时=会话 id；容器=`Long.MIN_VALUE`；TTL=高位 `0xff` 编码 |
| 注册链路 | `ZooKeeper.create`（CreateRequest/flags）→ `ZooKeeperServer.processPacket` → `PrepRequestProcessor.pRequest2TxnCreate`（校验/ACL/顺序后缀/事务）→ leader quorum（Z4）→ `FinalRequestProcessor` → `ZKDatabase.processTxn` → `DataTree.processTxn` → `createNode` |
| 顺序节点 | 后缀 = `%010d` 父内部 cversion；`newCversion=parentCVersion+1`；只保证同父有序 |
| 响应/读 | `create` 返回实际 path；`create2` 带 Stat；本地加锁读、`copyStat`；`getChildren` 无序 |
| 清理 | 临时随会话过期 `killSession`；容器后台 `ContainerManager`（默认 60s/10000 每分钟）；TTL 按"无子+未改"清理 |

下一篇：**Z3 · Watcher 机制：一次性触发与惊群**——`WatcherManager`、`dataWatches/childWatches`、通知链路、2n+1 与惊群防护。

---

*本文源码引用自 Apache ZooKeeper 3.9.7（tag `release-3.9.7`，commit `0cc8919035e246f6a6e3ebb4ef1df15c4243bce7`）的 `DataTree.java`、`DataNode.java`、`ZKDatabase.java`、`EphemeralType.java`、`ContainerManager.java`、`PrepRequestProcessor.java`、`FinalRequestProcessor.java`、`ZooKeeperServer.java`、`LeaderZooKeeperServer.java`、`ZooKeeper.java`、`CreateMode.java` 等。函数名、默认值与字段以该版本为准。*
