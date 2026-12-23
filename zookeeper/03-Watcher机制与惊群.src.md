# ZooKeeper 源码深挖 ③/7 · Watcher 机制：一次性触发与惊群

**ZooKeeper 的 Watcher 是"服务端轻量订阅 + 客户端回调"：路径上的 watch 存在 `WatchManager` 的两个 Map 里（`watchTable: path → Set<Watcher>`、`watch2Paths: Watcher → path → WatchStats`）。`getData/exists/getChildren` 在 `DataTree` 里把 `ServerCnxn` 登记进 `dataWatches`/`childWatches`；`createNode/deleteNode/setData` 调 `triggerWatch(path, type, zxid, acl)`。默认 `STANDARD` 模式是一次性的：触发时从集合里移除，只推一条 `NOTIFICATION_XID = -1` 的 `WatcherEvent`；客户端 `ClientCnxn` 收包 → `EventThread` → `ZKWatchManager.materialize` 移除一次性 watcher 并取回调 → `Watcher.process`。3.6+ 的 `addWatch` 提供 `PERSISTENT`/`PERSISTENT_RECURSIVE`（不自动移除）；断线重连时客户端用 `SetWatches/SetWatches2`（带 `lastZxid`，按 128KB 分批）让服务端 `DataTree.setWatches` 补发错过的事件或重新登记；`Expired` 后所有 watch 失效。惊群就是：一个热点父节点被 N 个客户端同时 watch，一次写触发 N 条通知、N 次重读+重注册；常用对策是缩小 watch 粒度、用前驱节点/持久 watch、客户端去抖合并。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 ZooKeeper 子系列第 3 篇（扩展篇）。Z2 讲了一个 ZNode 怎么被创建/读取；Z3 讲它的**变更如何通知到客户端**：服务端注册/触发/ACL 过滤、wire 上的 watcher 事件、客户端回调线程与一次性语义、断连重连后的 `SetWatches`、以及为什么要小心惊群。
>
> **源码版本**：ZooKeeper **3.9.7**（tag `release-3.9.7`，commit `0cc8919035e246f6a6e3ebb4ef1df15c4243bce7`）。涉及 `server/watch/WatchManager.java`、`WatcherMode.java`、`server/DataTree.java`、`server/ServerWatcher.java`、`server/ServerCnxn.java`、`server/NIOServerCnxn.java`、`server/command/WatchCommand.java`、`ZooKeeper.java`、`Watcher.java`、`WatchedEvent.java`、`AddWatchMode.java`、`ClientCnxn.java`、`ZKWatchManager.java`、`client/ZKClientConfig.java` 等。
>
> **注意**：总纲 Z3 锚点 `ZooKeeper.java` 是客户端 API 侧真实入口；服务端核心其实是 `WatchManager` + `DataTree`。3.9.7 的 watch 通知带 **zxid**（`WatchedEvent.getZxid()`），便于判断事件对应哪个事务；另外 **3.9.7 在发送事件前会做 ACL READ 校验**（`NIOServerCnxn.process(event, znodeAcl)`），没有读权限的 watcher 收不到通知，不要把它当 bug。

---

## 一、先说人话：从"看一眼列表"到"收到变更通知"

| 阶段 | 谁做 | 关键代码 |
|---|---|---|
| **注册** | 客户端调 `getData(path, watcher, stat)` / `exists` / `getChildren` / `addWatch` | `ZooKeeper.getData/getChildren/addWatch` → `DataTree.getData/...` → `WatchManager.addWatch` |
| **服务端存储** | 连接（`ServerCnxn`）作为一个 `Watcher` 被登记 | `watchTable[path] = Set<Watcher>`；`watch2Paths` 反向索引，便于断连清理 |
| **变更触发** | 读/写事务应用后 | `DataTree` 在 create/delete/setData 末尾调 `dataWatches.triggerWatch(...)` / `childWatches.triggerWatch(...)` |
| **发送事件** | 把 `WatchedEvent` 包装成 `WatcherEvent` 用 `ReplyHeader(NOTIFICATION_XID=-1)` 推给客户端 | `WatchManager.triggerWatch` → `ServerWatcher.process(event, acl)` → `NIOServerCnxn.process` |
| **客户端派发** | `ClientCnxn` 读包，交给 `EventThread` 单线程队列 | `ClientCnxn.readResponse` → `eventThread.queueEvent` → `ZKWatchManager.materialize` → `Watcher.process` |
| **重连恢复** | 会话重连后重发 watch 列表 | `ClientCnxn.primeConnection` 发 `SetWatches/SetWatches2` → `DataTree.setWatches(relativeZxid, ...)` |

**常见事件**（`Watcher.Event.EventType`）：`NodeCreated`、`NodeDeleted`、`NodeDataChanged`、`NodeChildrenChanged`；连接/会话状态用 `EventType.None`（`SyncConnected`、`Disconnected`、`Expired`、`ConnectedReadOnly`、`AuthFailed`）。watcher 是**一次性**的：触发后服务端移除该 watcher（标准模式），客户端回调里要重新注册才能继续监听。

---

## 二、背景：为什么设计成"一次性 + 轻量推送"

- **服务端不存业务数据副本**：watch 只是回调引用（服务端是 `ServerCnxn`/`ServerWatcher`）；变更时只告诉客户端"哪条路径发生了哪类事件"，客户端自己再读数据
- **一次性避免订阅泄漏与无限补发**：标准 watcher 触发后从 `watchTable` 移除；代价是客户端必须重注册；一次变更只保证看到事件，不保证逐次看到每个中间值
- **2n+1 与 observer**：客户端连到哪里，watch 就存在哪台服务器的 `WatchManager`；写提交后各服务器应用事务并触发本地 watcher，连接可分散；observer 只承接读/watch，不增加 quorum 写容错
- **惊群根源**：热点父路径被 N 个消费者 watch，一次增删触发 N 条事件 + N 次重读与重注册；叠加 `WatchManager` 锁与客户端 `EventThread` 单线程
- **3.6+ 持久 watch**：`addWatch` 的 `PERSISTENT`/`PERSISTENT_RECURSIVE` 不自动移除，减少重注册往返；递归模式触发时每个路径段都要检查（源码注释提示性能下降）

---

## 三、核心数据结构与源码

![Watcher 机制：一次性触发与惊群](03-Watcher机制与惊群-figs/fig1-watch-flow.png)

### 3.1 服务端 WatchManager：两张 Map 与三种模式

```java
// server/src/main/java/org/apache/zookeeper/server/watch/WatchManager.java（字段与 addWatch 节选）
public class WatchManager implements IWatchManager {
    private final Map<String, Set<Watcher>> watchTable = new HashMap<>();
    private final Map<Watcher, Map<String, WatchStats>> watch2Paths = new HashMap<>();
    private int recursiveWatchQty = 0;

    public synchronized boolean addWatch(String path, Watcher watcher, WatcherMode watcherMode) {
        if (isDeadWatcher(watcher)) {
            LOG.debug("Ignoring addWatch with closed cnxn");
            return false;
        }
        Set<Watcher> list = watchTable.get(path);
        if (list == null) {
            list = new HashSet<>(4);
            watchTable.put(path, list);
        }
        list.add(watcher);
        Map<String, WatchStats> paths = watch2Paths.get(watcher);
        if (paths == null) {
            paths = new HashMap<>();
            watch2Paths.put(watcher, paths);
        }
        WatchStats stats = paths.getOrDefault(path, WatchStats.NONE);
        WatchStats newStats = stats.addMode(watcherMode);
        if (newStats != stats) {
            paths.put(path, newStats);
            if (watcherMode.isRecursive()) {
                ++recursiveWatchQty;
            }
            return true;
        }
        return false;
    }
```

```java
// server/src/main/java/org/apache/zookeeper/server/watch/WatcherMode.java（节选）
public enum WatcherMode {
    STANDARD(false, false),
    PERSISTENT(true, false),
    PERSISTENT_RECURSIVE(true, true);
    public static final WatcherMode DEFAULT_WATCHER_MODE = WatcherMode.STANDARD;
}
```

- **`watchTable`（path→watchers）**：触发时按路径找；`watch2Paths` 用于断连清理与模式/去重管理；`Watcher` 就是 `ServerCnxn`（一个连接对同一路径只存一份）
- **三种模式**：`STANDARD` 一次性、`PERSISTENT` 路径级持久（数据+子事件）、`PERSISTENT_RECURSIVE` 覆盖子树
- **小集合起步**：`new HashSet<>(4)`；`recursiveWatchQty` 只做统计
- **`addWatch/triggerWatch/removeWatcher` 都在 `WatchManager` 上 `synchronized`**：高 fan-out 触发会持锁遍历 watcher 集合，这是热点开销来源

### 3.2 triggerWatch：一次性移除、递归匹配与事件构造

```java
// WatchManager.java（triggerWatch 节选）
    public WatcherOrBitSet triggerWatch(String path, EventType type, long zxid, List<ACL> acl, WatcherOrBitSet supress) {
        WatchedEvent e = new WatchedEvent(type, KeeperState.SyncConnected, path, zxid);
        Set<Watcher> watchers = new HashSet<>();
        synchronized (this) {
            PathParentIterator pathParentIterator = getPathParentIterator(path);
            for (String localPath : pathParentIterator.asIterable()) {
                Set<Watcher> thisWatchers = watchTable.get(localPath);
                if (thisWatchers == null || thisWatchers.isEmpty()) { continue; }
                Iterator<Watcher> iterator = thisWatchers.iterator();
                while (iterator.hasNext()) {
                    Watcher watcher = iterator.next();
                    Map<String, WatchStats> paths = watch2Paths.getOrDefault(watcher, Collections.emptyMap());
                    WatchStats stats = paths.get(localPath);
                    ...
                    if (!pathParentIterator.atParentPath()) {
                        watchers.add(watcher);
                        WatchStats newStats = stats.removeMode(WatcherMode.STANDARD);
                        if (newStats == WatchStats.NONE) {
                            iterator.remove();
                            paths.remove(localPath);
                            if (paths.isEmpty()) { watch2Paths.remove(watcher); }
                        } else if (newStats != stats) {
                            paths.put(localPath, newStats);
                        }
                    } else if (stats.hasMode(WatcherMode.PERSISTENT_RECURSIVE)) {
                        watchers.add(watcher);
                    }
                }
                if (thisWatchers.isEmpty()) { watchTable.remove(localPath); }
            }
        }
        if (watchers.isEmpty()) { return null; }
        for (Watcher w : watchers) {
            if (supress != null && supress.contains(w)) { continue; }
            if (w instanceof ServerWatcher) {
                ((ServerWatcher) w).process(e, acl);
            } else {
                w.process(e);
            }
        }
        ...
        return new WatcherOrBitSet(watchers);
    }
```

- **事件带 zxid**：`new WatchedEvent(type, SyncConnected, path, zxid)`；`getZxid()` 用于判断对应事务（3.9.7）
- **一次性**：自身路径先 `removeMode(STANDARD)`；若还有持久模式则保留，否则从两张表删掉
- **递归**：`PathParentIterator` 逐级向上（`/a/b/c`→`/a/b`→`/a`）；自身匹配任意 watcher，父路径只匹配 `PERSISTENT_RECURSIVE`
- **去重/锁**：`supress`（`WatcherOrBitSet`）避免 delete 时同一 watcher 收两条 `NodeDeleted`；锁内收集、锁外 `process(e, acl)`

### 3.3 DataTree：哪些操作触发哪类事件

```java
// server/src/main/java/org/apache/zookeeper/server/DataTree.java（注册节选）
    public byte[] getData(String path, Stat stat, Watcher watcher) throws NoNodeException {
        ...
        synchronized (n) {
            n.copyStat(stat);
            if (watcher != null) {
                dataWatches.addWatch(path, watcher);
            }
            data = n.data;
        }
        ...
    }

    public List<String> getChildren(String path, Stat stat, Watcher watcher) throws NoNodeException {
        ...
        synchronized (n) {
            if (stat != null) { n.copyStat(stat); }
            children = new ArrayList<>(n.getChildren());
            if (watcher != null) {
                childWatches.addWatch(path, watcher);
            }
        }
        ...
    }

    public void addWatch(String basePath, Watcher watcher, int mode) {
        WatcherMode watcherMode = WatcherMode.fromZooDef(mode);
        dataWatches.addWatch(basePath, watcher, watcherMode);
        if (watcherMode != WatcherMode.PERSISTENT_RECURSIVE) {
            childWatches.addWatch(basePath, watcher, watcherMode);
        }
    }
```

```java
// DataTree.java（触发点节选）
// createNode 末尾：
        dataWatches.triggerWatch(path, Event.EventType.NodeCreated, zxid, acl);
        childWatches.triggerWatch(parentName.equals("") ? "/" : parentName,
            Event.EventType.NodeChildrenChanged, zxid, parentAcl);
// deleteNode 末尾：
        WatcherOrBitSet processed = dataWatches.triggerWatch(path, EventType.NodeDeleted, zxid, acl);
        childWatches.triggerWatch(path, EventType.NodeDeleted, zxid, acl, processed);
        childWatches.triggerWatch("".equals(parentName) ? "/" : parentName,
            EventType.NodeChildrenChanged, zxid, parentAcl);
// setData 末尾：
        dataWatches.triggerWatch(path, EventType.NodeDataChanged, zxid, acl);
```

| 操作 | 事件（dataWatches） | 事件（childWatches） |
|---|---|---|
| 创建节点 `path` | `path`：`NodeCreated` | 父路径：`NodeChildrenChanged` |
| 删除节点 `path` | `path`：`NodeDeleted` | `path`：`NodeDeleted`；父路径：`NodeChildrenChanged`（压抑重复通知） |
| 修改数据 | `path`：`NodeDataChanged` | — |
| `exists` 注册 | 走 `dataWatches`（`statNode` 里 `addWatch`）；节点创建/删除/数据变化/子变化都可能让它触发 | — |

- **getData/exists→`dataWatches`**（数据/创建/删除）；**getChildren→`childWatches`**（子列表变化）
- **addWatch**：`PERSISTENT` 同时进 data/child；`PERSISTENT_RECURSIVE` 只进 dataWatches，靠父路径匹配覆盖子树
- **顺序**：DataTree 事务应用时触发事件；ZK 保证客户端先收到事件通知，再看到对应新数据（客户端事件与读响应同经 `ClientCnxn`/`EventThread` 派发）

### 3.4 服务端发送：ServerWatcher 与 ACL READ 校验

```java
// server/src/main/java/org/apache/zookeeper/server/ServerWatcher.java（节选）
public interface ServerWatcher extends Watcher {
    void process(WatchedEvent event, List<ACL> znodeAcl);
}
```

```java
// server/src/main/java/org/apache/zookeeper/server/ServerCnxn.java（节选）
public abstract class ServerCnxn implements Stats, ServerWatcher {
    public void process(WatchedEvent event) {
        process(event, null);
    }
    public abstract void process(WatchedEvent event, List<ACL> znodeAcl);
}
```

```java
// server/src/main/java/org/apache/zookeeper/server/NIOServerCnxn.java（process 节选）
    @Override
    public void process(WatchedEvent event, List<ACL> znodeAcl) {
        try {
            zkServer.checkACL(this, znodeAcl, ZooDefs.Perms.READ, getAuthInfo(), event.getPath(), null);
        } catch (KeeperException.NoAuthException e) {
            ...
            return;
        }
        ReplyHeader h = new ReplyHeader(ClientCnxn.NOTIFICATION_XID, event.getZxid(), 0);
        ...
        WatcherEvent e = event.getWrapper();
        int responseSize = sendResponse(h, e, "notification", null, null, ZooDefs.OpCode.error);
        ServerMetrics.getMetrics().WATCH_BYTES.add(responseSize);
    }
```

- **独立通知包**：`ReplyHeader(NOTIFICATION_XID=-1, event.zxid, 0)` + `WatcherEvent`；不与普通请求共用 xid
- **ACL READ 校验**：3.9.7 发送前用 `znodeAcl` `checkACL(READ)`；失败静默丢弃（日志 `filtered by ACL`），无读权限收不到事件
- **acl 来自 trigger**：create/delete/setData 传当前/父节点 ACL；已删节点 `acl=null`
- 发送走 `NIOServerCnxn.sendResponse → sendBuffer` 入队由 selector 写出；`WATCH_BYTES` 计入监控

### 3.5 客户端接收与派发：EventThread、materialize、Watcher.process

```java
// zookeeper-server/src/main/java/org/apache/zookeeper/ClientCnxn.java（readResponse 通知分支节选）
            case NOTIFICATION_XID:
                WatcherEvent event = new WatcherEvent();
                event.deserialize(bbia, "response");
                ...
                WatchedEvent we = new WatchedEvent(event, replyHdr.getZxid());
                eventThread.queueEvent(we);
                return;
```

```java
// ClientCnxn.java（EventThread 节选）
        public void queueEvent(WatchedEvent event, Set<Watcher> materializedWatchers) {
            if (event.getType() == EventType.None && sessionState == event.getState()) {
                return;
            }
            sessionState = event.getState();
            final Set<Watcher> watchers;
            if (materializedWatchers == null) {
                watchers = watchManager.materialize(event.getState(), event.getType(), event.getPath());
            } else {
                watchers = new HashSet<>(materializedWatchers);
            }
            WatcherSetEventPair pair = new WatcherSetEventPair(watchers, event);
            waitingEvents.add(pair);
        }
        ...
        private void processEvent(Object event) {
            try {
                if (event instanceof WatcherSetEventPair) {
                    WatcherSetEventPair pair = (WatcherSetEventPair) event;
                    for (Watcher watcher : pair.watchers) {
                        try {
                            watcher.process(pair.event);
                        } catch (Throwable t) {
                            LOG.error("Error while calling watcher.", t);
                        }
                    }
                }
                ...
```

```java
// zookeeper-server/src/main/java/org/apache/zookeeper/ZKWatchManager.java（字段与 materialize 节选）
class ZKWatchManager implements ClientWatchManager {
    private final Map<String, Set<Watcher>> dataWatches = new HashMap<>();
    private final Map<String, Set<Watcher>> existWatches = new HashMap<>();
    private final Map<String, Set<Watcher>> childWatches = new HashMap<>();
    private final Map<String, Set<Watcher>> persistentWatches = new HashMap<>();
    private final Map<String, Set<Watcher>> persistentRecursiveWatches = new HashMap<>();
    ...
    public Set<Watcher> materialize(KeeperState state, EventType type, String clientPath) {
        ...
        case NodeDataChanged:
        case NodeCreated:
            synchronized (dataWatches) {
                addTo(dataWatches.remove(clientPath), result);
            }
            synchronized (existWatches) {
                addTo(existWatches.remove(clientPath), result);
            }
            addPersistentWatches(clientPath, type, result);
            break;
        case NodeChildrenChanged:
            synchronized (childWatches) {
                addTo(childWatches.remove(clientPath), result);
            }
            addPersistentWatches(clientPath, type, result);
            break;
        case NodeDeleted:
            synchronized (dataWatches) { addTo(dataWatches.remove(clientPath), result); }
            synchronized (existWatches) { ... remove ... }
            synchronized (childWatches) { addTo(childWatches.remove(clientPath), result); }
            addPersistentWatches(clientPath, type, result);
            break;
        ...
```

- **客户端五张表**：`ZKWatchManager` 存 data/exist/child/persistent/persistentRecursive；同一 `Watcher` 可注册多路径（Set 去重）
- **`materialize` 同步移除一次性 watcher**：NodeCreated/NodeDataChanged 移除 data+exist；NodeChildrenChanged 移除 child；NodeDeleted 移除三类；持久 watcher 保留
- **None 事件**（Disconnected/Expired/AuthFailed）：`materialize` 返回默认 watcher + 所有 watcher；`zookeeper.disableAutoWatchReset=true` 且非 SyncConnected 时清空标准表，默认 false 保留以便重连重发
- **`EventThread` 单线程回调**：同会话事件串行；回调慢会阻塞后续事件；异常被 catch+log，不向外传播，也不异步化

### 3.6 重连恢复：SetWatches 与 DataTree.setWatches

```java
// ClientCnxn.java（primeConnection 重发 watch 节选）
            if (!clientConfig.getBoolean(ZKClientConfig.DISABLE_AUTO_WATCH_RESET)) {
                List<String> dataWatches = watchManager.getDataWatchList();
                List<String> existWatches = watchManager.getExistWatchList();
                List<String> childWatches = watchManager.getChildWatchList();
                List<String> persistentWatches = watchManager.getPersistentWatchList();
                List<String> persistentRecursiveWatches = watchManager.getPersistentRecursiveWatchList();
                ...
                    long setWatchesLastZxid = lastZxid;
                    while (...) {
                        ...
                        if (persistentWatchesBatch.isEmpty() && persistentRecursiveWatchesBatch.isEmpty()) {
                            record = new SetWatches(setWatchesLastZxid, dataWatchesBatch, existWatchesBatch, childWatchesBatch);
                            opcode = OpCode.setWatches;
                        } else {
                            record = new SetWatches2(setWatchesLastZxid, dataWatchesBatch, existWatchesBatch,
                                    childWatchesBatch, persistentWatchesBatch, persistentRecursiveWatchesBatch);
                            opcode = OpCode.setWatches2;
                        }
                        ...
```

```java
// DataTree.java（setWatches 补发/重挂节选）
    public void setWatches(long relativeZxid, List<String> dataWatches, List<String> existWatches, ...) {
        for (String path : dataWatches) {
            DataNode node = getNode(path);
            if (node == null) {
                processWatchEvent(watcher, new WatchedEvent(EventType.NodeDeleted, KeeperState.SyncConnected, path), null);
            } else if (node.stat.getMzxid() > relativeZxid) {
                processWatchEvent(watcher, new WatchedEvent(EventType.NodeDataChanged, ...), new ArrayList<>(getACL(node)));
            } else {
                this.dataWatches.addWatch(path, watcher);
            }
        }
        for (String path : existWatches) {
            DataNode node = getNode(path);
            if (node != null) {
                processWatchEvent(watcher, new WatchedEvent(EventType.NodeCreated, ...), ...);
            } else {
                this.dataWatches.addWatch(path, watcher);
            }
        }
        for (String path : childWatches) {
            ...
            if (node == null) { ... NodeDeleted ... }
            else if (node.stat.getPzxid() > relativeZxid) { ... NodeChildrenChanged ... }
            else { this.childWatches.addWatch(path, watcher); }
        }
        for (String path : persistentWatches) { ... addMode PERSISTENT ... }
        for (String path : persistentRecursiveWatches) { ... addMode PERSISTENT_RECURSIVE ... }
    }
```

- **自动重挂**：默认 `disableAutoWatchReset=false`；同一 session 重连时 `primeConnection` 发 `SetWatches/SetWatches2(lastZxid)`，每批 ≤ **128KB**；持久 watch 走 `SetWatches2`
- **服务端 `DataTree.setWatches`**：data：节点不存在→`NodeDeleted`，`mzxid>relativeZxid`→`NodeDataChanged`，否则重挂；exist：存在→`NodeCreated`，否则重挂；child：不存在→`NodeDeleted`，`pzxid>relativeZxid`→`NodeChildrenChanged`，否则重挂；持久/递归按模式重挂
- **Expired 不是重连**：session 级 watcher 已随会话清理，客户端收 `None/Expired`，必须新建 `ZooKeeper`/会话并重新注册
- `disableAutoWatchReset=true` 时客户端断连/过期清空标准表，需业务重建，一般不建议关

### 3.7 持久 watch 与移除

```java
// ZooKeeper.java（addWatch 与 removeWatches 节选）
    public void addWatch(String basePath, Watcher watcher, AddWatchMode mode)
            throws KeeperException, InterruptedException {
        PathUtils.validatePath(basePath);
        validateWatcher(watcher);
        String serverPath = prependChroot(basePath);
        RequestHeader h = new RequestHeader();
        h.setType(ZooDefs.OpCode.addWatch);
        AddWatchRequest request = new AddWatchRequest(serverPath, mode.getMode());
        ReplyHeader r = cnxn.submitRequest(h, request, new ErrorResponse(),
                new AddWatchRegistration(watcher, basePath, mode));
        ...
    }
```

- **`PERSISTENT`**：路径级持久，数据/子事件持续触发；直到 `removeWatches(..., WatcherType.Any, ...)` 或断连
- **`PERSISTENT_RECURSIVE`**：覆盖路径与子树（含之后新增）；注释提示触发时每段路径都要查、性能下降；客户端 `addPersistentWatches` 对递归过滤了 `NodeChildrenChanged`，别当"每个后代变化一条"
- `removeWatches` 走 `checkWatches/removeWatches` opcode（Children/Data/Any）；`local=true` 可断连时本地移除

---

## 四、关键流程

### 4.1 注册实例 + 消费者 watch 的完整时序

```
实例：create -e /services/order/10.0.0.5:8080 '{"weight":1}'
  → leader 提交 CreateTxn → DataTree.createNode
  → dataWatches.triggerWatch(path, NodeCreated, zxid, acl)
  → childWatches.triggerWatch("/services/order", NodeChildrenChanged, zxid, parentAcl)

消费者（之前 getChildren("/services/order", watcher)）
  → 服务端在 DataTree.getChildren 把 ServerCnxn 写入 childWatches["/services/order"]
  → 事务触发 triggerWatch → 标准 watcher 被移除
  → NIOServerCnxn.process(event, acl) 校验 READ → 发 WatcherEvent(ReplyHeader -1, zxid)
  → 客户端 readResponse 识别 NOTIFICATION_XID → EventThread → materialize 取出并移除本地 watcher
  → 业务 watcher.process(event) → 回调里重新 getChildren(..., watcher) 更新缓存
```

### 4.2 一次 setData / create / delete 的触发面

- `setData`：只触发 `dataWatches` 的 `NodeDataChanged`，不碰 `childWatches`
- `createNode`：路径 data watchers 得 `NodeCreated`；父路径 child watchers 得 `NodeChildrenChanged`
- `deleteNode`：路径 data+child watchers 得 `NodeDeleted`（`processed` 去重）；父路径 child watchers 得 `NodeChildrenChanged`
- 事件都带事务 zxid；`multi` 改多路径会产生多条事件，但同一客户端 `EventThread` 按入队顺序回调

### 4.3 断连重连与会话过期

```
Client 断连（非 session 过期）
  → 收到 WatchedEvent(None, Disconnected)；默认保留 watch 表
  → 同 session 重连 → primeConnection 发 SetWatches(lastZxid)
  → 服务端 DataTree.setWatches：按 mzxid/pzxid 比较 → 补发最终态事件或重新 addWatch
  → 继续收正常事件

Session Expired
  → 服务端 watcher 随会话清理；客户端收到 None/Expired
  → 必须新建 ZooKeeper 实例并重新注册 watch
```

- 重连只按 `relativeZxid` 补**一个**最终态事件，不逐条重放；业务收到后重读最新值
- `disableAutoWatchReset=true` 时断连清表、不自动恢复（不推荐）

### 4.4 惊群场景拆解与防护

| 场景 | 发生了什么 | 防护/替代 |
|---|---|---|
| **热点父节点** | N 个消费者 watch `/services/order`，每次增删 N 条 `NodeChildrenChanged` + N 次重读重注册 | 缩小 watch 到具体子路径；本地缓存+定期拉；高 fan-out 列表换 AP 注册中心/专用推送 |
| **锁竞争** | 所有竞争者 watch 同一父列表 | 只 watch 前驱节点（Z6） |
| **回调重 IO** | `EventThread` 单线程，一个慢回调阻塞后续事件 | 回调只入队，业务线程池处理 |
| **重连风暴** | 大量客户端同时 `SetWatches`（128KB/批）重挂 | 重连退避/连接分散；observer 分摊；合理 `sessionTimeout`/`maxClientCnxns` |
| **重复重注册** | 每次回调都重新 `getData(..., watcher)` | 使用 `PERSISTENT`/`PERSISTENT_RECURSIVE`（接受递归成本）或客户端去抖合并 |
| **ACL 静默无通知** | 发送前 `READ` 校验失败 | 确认权限；ACL 变更后重注册/验证 |

- **本质**：惊群 = "一次写 × N 个 watcher"的广播放大 + N 次重读/重注册；解决靠减少订阅者、缩小触发面、让回调轻、换合适的数据模型
- **2n+1/observer**：每台服务器各自维护连接上的 watcher；observer 可承接更多读/watch 连接但不参与 quorum；瓶颈可能是某台服务的 `WatchManager` 锁或通知带宽

---

## 五、设计取舍

- **一次性 vs 持久**：一次性服务端状态少，但多一次重注册 RTT；持久 watch 省往返但要显式移除、长期占内存，递归 watch 还要逐路径段匹配。默认 `STANDARD`，需持续订阅才 `addWatch`
- **事件+重读 vs 服务端推数据**：ZK 只推"变化信号"，不推 payload，省服务端状态与带宽；代价是客户端重读风暴和 `WatchManager` 锁竞争
- **父列表 watch vs 单节点 watch**：父列表简单但每次增删全员通知；单节点/前驱节点精准但业务需自己定位；持久递归可覆盖子树但成本高
- **自动重挂 vs 禁用**：默认 `SetWatches` 带 `lastZxid` 自动补发；`disableAutoWatchReset=true` 全交给业务，适合极精细场景但容易漏重建
- **只补最终态 vs 逐条补**：重连用 `relativeZxid` 只补一个事件，必须按"事件→重读最新状态"用，不能当变更日志
- **2n+1 与扩展**：多节点/observer 摊薄单机连接与通知，但写 quorum 不变；`maxClientCnxns` 限单 IP 连接；ACL READ 校验保护通知不越权

---

## 六、生产视角

### 6.1 观察 Watcher 的命令

```bash
zkCli.sh -server zk1:2181
# 一次性 watch：读取并注册
get -w /services/order/10.0.0.5:8080
ls -w /services/order
stat -w /services/order
# 持续 watch（3.6+）：PERSISTENT / PERSISTENT_RECURSIVE
addWatch -m persistent /services/order
addWatch -m persistent_recursive /config
# 删除 watch（CLI 支持 removeWatches 可用；Java API 为 removeWatches）
```

```bash
# 服务端四字命令（需先在 zoo.cfg 的 4lw.commands.whitelist 放行）
echo wchs | nc zk1 2181     # 汇总：watcher 数/路径/连接数
echo wchc | nc zk1 2181     # 按 session 列出 watch
echo wchp | nc zk1 2181     # 按路径列出 watch
```

- `wchs/wchc/wchp` 走 `WatchCommand` → `WatchManager` 两表；watch 多时输出大：先 `wchs`，慎用 `wchc/wchp`，别高峰期全量 dump
- 四字命令默认需 `4lw.commands.whitelist` 放行；别设 `*` 暴露公网
- 监控：`WATCH_BYTES`、`No watchers for`、`filtered by ACL`、`Error while calling watcher`、`SessionExpired`；关注连接数、延迟、watch 数

### 6.2 常见问题与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 注册一次后后续变更没收到 | 标准 watch 一次性；或回调没重注册 | 回调里 `getData/getChildren(..., watcher)` 重注册；持续订阅用 `addWatch(PERSISTENT/...)` |
| 断连后收不到事件 | 断连/过期；过期会话已删 watcher | 默认 `SetWatches` 自动重挂；确认未开 `disableAutoWatchReset`；`Expired` 需新建客户端并重建 |
| 收到事件但读到旧值 | 事件只是信号；多次变更合并；或读到落后副本（Z1） | 用事件触发重读；必要时先 `sync()`；不要当逐次变更流 |
| 高 fan-out 路径 CPU/网络飙升 | 惊群：N 个 watcher 同时触发并重读/重注册 | 缩小 watch 粒度/前驱节点；去抖合并；observer 分摊；换架构 |
| 回调卡住后续事件延迟 | `EventThread` 单线程被 `Watcher.process` 阻塞 | 回调只入业务线程池；不做阻塞 IO/sleep |
| 换机器/重启后收不到 watch | 新 session，旧 watcher 全没 | 启动时用带 watcher 的读请求重建 |
| 明明有权限但收不到/持久递归不符预期 | 3.9.7 READ ACL 校验；或递归触发/过滤语义 | 检查认证与 ACL；确认 `AddWatchMode` 语义，递归过深改分层 watch/定时拉取 |
| `wch*` 命令不可用 | 未放行 `4lw.commands.whitelist` | 在 `zoo.cfg` 加白名单（仅内网按需） |

> 其他字段：`SET_WATCHES_MAX_LENGTH=128KB`；`NOTIFICATION_XID=-1`；`WatchedEvent.NO_ZXID=-1`；`WatcherMode.DEFAULT_WATCHER_MODE=STANDARD`；事件发送由 `NIOServerCnxn.sendResponse → sendBuffer` 入队后 selector 写出；`WatchManager` 触发在同步锁内收集 watcher。

### 6.3 关键参数与常量表

| 项 | 默认/值 | 说明 |
|---|---|---|
| `WatcherMode.DEFAULT_WATCHER_MODE` | `STANDARD` | 默认一次性；`addWatch` 可显式 `PERSISTENT`/`PERSISTENT_RECURSIVE` |
| `NOTIFICATION_XID` | `-1` | watcher 通知包的 xid；与普通请求响应区分 |
| `WatchedEvent.getZxid()` | 触发事务 zxid；`NO_ZXID=-1` | 3.9.7 携带触发事件的事务 zxid；老服务端可能 `-1` |
| `SET_WATCHES_MAX_LENGTH` | `128 * 1024` | 重连时 `SetWatches/SetWatches2` 每批最大长度（字符数） |
| `zookeeper.disableAutoWatchReset` | false（自动重挂开启） | true 时断连/非 SyncConnected 清空标准 watch 表；需业务重建 |
| `4lw.commands.whitelist` | 默认白名单 | `wchs/wchc/wchp` 等四字命令需显式放行 |
| 客户端回调线程 | `ClientCnxn.EventThread` 单线程 | 回调慢阻塞后续事件；异常仅 log |
| ACL 校验 | 事件发送前 `READ`（3.9.7） | 无权限静默丢弃，`filtered by ACL` trace |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ZooKeeper 的 Watcher 怎么工作？为什么是一次性的？"

**良好**：
> 客户端在 `getData/exists/getChildren` 时带 watcher 注册，服务端把连接登记到 `WatchManager` 的路径→watcher 表；写事务（create/delete/setData）应用后触发对应路径/父路径的 watch，把事件包推给客户端。客户端 `ClientCnxn` 收到通知交给 `EventThread`，回调业务 `Watcher.process`。标准 watch 一次性：触发后服务端移除 watcher，回调里要重注册。3.6+ 的 `addWatch` 支持 `PERSISTENT`/`PERSISTENT_RECURSIVE` 持久 watch。断线重连时 `SetWatches(lastZxid)` 让服务端补发错过的事件或重挂；会话过期后全部失效。

**优秀**（补充源码）：
> - 服务端 `WatchManager`：`watchTable: path→Set<Watcher>`、`watch2Paths: Watcher→path→WatchStats`；`STANDARD/PERSISTENT/PERSISTENT_RECURSIVE`
> - `triggerWatch(path, type, zxid, acl, supress)`：构造 `WatchedEvent(type, SyncConnected, path, zxid)`；`PathParentIterator` 遍历自身和父路径；自身先 `removeMode(STANDARD)`，无剩余模式则删；父路径只匹配 `PERSISTENT_RECURSIVE`；`supress` 用于 delete 去重
> - `DataTree` 触发：create→`NodeCreated` + 父 `NodeChildrenChanged`；delete→`NodeDeleted`（data+child 去重）+ 父 `NodeChildrenChanged`；setData→`NodeDataChanged`；注册点 `dataWatches`（getData/statNode）与 `childWatches`（getChildren）
> - 发送：`ServerCnxn implements ServerWatcher`；`NIOServerCnxn.process(event, acl)` 先 `checkACL(READ)`，再 `ReplyHeader(NOTIFICATION_XID=-1, event.zxid, 0)` + `WatcherEvent`
> - 客户端：`readResponse` 的 `NOTIFICATION_XID` 分支 → `EventThread.queueEvent` → `ZKWatchManager.materialize`（一次性从本地表移除，持久保留，递归按祖先路径匹配）→ `Watcher.process`；callback 在 `EventThread` 单线程
> - 重连：`primeConnection` 用 `SetWatches/SetWatches2(lastZxid)`（≤128KB/批）；`DataTree.setWatches` 比较 `mzxid/pzxid` 补最终事件或重挂；`Expired` 需新会话
> - 持久：`ZooKeeper.addWatch` 发 `OpCode.addWatch`；`WatcherMode.fromZooDef`；`PERSISTENT_RECURSIVE` 只进 dataWatches，触发时逐级匹配；`removeWatches` 走 `checkWatches/removeWatches`

### 7.2 追问速答

- **断线重连 watch 会不会丢？** 默认 `disableAutoWatchReset=false`，客户端保留表，重连发 `SetWatches(lastZxid)`；服务端按 `relativeZxid` 比较 `mzxid/pzxid` 补一个最终态事件（删/改/子变/创建）或重挂。Expired 后 watcher 随会话清理，必须新建客户端重注册。
- **一次变更触发哪些事件？** create：路径 data `NodeCreated` + 父 child `NodeChildrenChanged`；setData：路径 `NodeDataChanged`；delete：路径 `NodeDeleted` + 父 `NodeChildrenChanged`；exists 走 dataWatches，getChildren 走 childWatches。
- **惊群是什么、怎么治？** 热点父节点 × N 个 watch → 一次写触发 N 条通知 + N 次重读重注册，`WatchManager` 同步锁 + 客户端 `EventThread` + 网络一起抖。治：缩小 watch 路径、锁用前驱节点（Z6）、回调只入队、客户端去抖/合并、持久 watch 减重注册（注意递归匹配成本）、observer 分摊、换架构。
- **回调在哪个线程？** 客户端 `ClientCnxn.EventThread` 单线程，同一会话串行执行；慢回调会延迟后续事件甚至触发会话超时；异常只 log。应丢业务线程池。
- **持久 watch 与普通 watch？** STANDARD 触发即移除；`addWatch` 的 PERSISTENT 路径级持久、PERSISTENT_RECURSIVE 覆盖子树且路径段逐一检查（性能下降），客户端对递归过滤 `NodeChildrenChanged`；要用 `removeWatches` 显式移除，不要长期占内存。
- **为什么收到事件读到的还是旧值？** 事件只是触发信号；多次变更合并、读的是落后 follower/observer（Z1）；应用事件重读最新值，需要更强一致先 `sync()`；3.9.7 ACL READ 失败还会静默丢事件。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 服务端存储 | `WatchManager`：`watchTable`（path→Set\<Watcher\>）+ `watch2Paths`（Watcher→path→WatchStats）；`Watcher` 即 `ServerCnxn` |
| 三种模式 | `STANDARD` 一次性、`PERSISTENT`、`PERSISTENT_RECURSIVE`；标准触发 `removeMode(STANDARD)` |
| 注册/触发 | getData/exists→dataWatches；getChildren→childWatches；addWatch 按模式；create/delete/setData 调 `triggerWatch(path, type, zxid, acl)`；递归按父路径匹配 |
| 事件类型 | NodeCreated/NodeDeleted/NodeDataChanged/NodeChildrenChanged + None（连接状态）；`WatchedEvent` 带 zxid |
| 发送 | `WatcherOrBitSet` 去重；`ServerWatcher.process(event, acl)`；`NIOServerCnxn` 先 READ ACL 校验，再 `ReplyHeader(NOTIFICATION_XID=-1, zxid, 0)` + `WatcherEvent` |
| 客户端 | `ClientCnxn.readResponse` 识别 `NOTIFICATION_XID` → `EventThread` 单线程 → `ZKWatchManager.materialize` 一次性移除 → `Watcher.process` |
| 重连 | 默认自动重挂：`SetWatches/SetWatches2(lastZxid)`，128KB/批；`DataTree.setWatches` 按 `relativeZxid` 比 `mzxid/pzxid` 补最终事件或重挂；Expired 需新会话；`zookeeper.disableAutoWatchReset` 默认 false |
| 惊群 | 热点父节点 × N 个 watcher = N 次通知+N 次重读重注册；缩小 watch 粒度/前驱节点/回调轻/去抖/持久 watch/observer/换架构 |
| 生产 | `wchs/wchc/wchp`（需白名单）看 watch；`WATCH_BYTES`、`filtered by ACL`、`Error while calling watcher`；回调线程别阻塞；3.9.7 ACL READ 过滤 |

下一篇：**Z4 · Zab 协议：崩溃恢复后的一致性**——ZXID、QL/ZE、广播/恢复模式、`ZooKeeperServer` 与 `Leader`/`Follower` 的提交链。

---

*本文源码引用自 Apache ZooKeeper 3.9.7（tag `release-3.9.7`，commit `0cc8919035e246f6a6e3ebb4ef1df15c4243bce7`）的 `WatchManager.java`、`WatcherMode.java`、`DataTree.java`、`ServerWatcher.java`、`ServerCnxn.java`、`NIOServerCnxn.java`、`WatchCommand.java`、`ZooKeeper.java`、`Watcher.java`、`WatchedEvent.java`、`AddWatchMode.java`、`ClientCnxn.java`、`ZKWatchManager.java`、`ZKClientConfig.java` 等。函数名、常量与默认值以该版本为准。*
