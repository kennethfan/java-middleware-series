# ZooKeeper 源码深挖 ③/7 · Watcher 机制：一次性触发与惊群

**ZooKeeper 的 Watcher 是"服务端轻量订阅 + 客户端回调"：路径上的 watch 存在 WatchManager 的两个 Map 里（watchTable: path → Set&lt;Watcher&gt;、watch2Paths: Watcher → path → WatchStats）。getData/exists/getChildren 在 DataTree 里把 ServerCnxn 登记进 dataWatches/childWatches；createNode/deleteNode/setData 调 triggerWatch(path, type, zxid, acl)。默认 STANDARD 模式是一次性的：触发时从集合里移除，只推一条 NOTIFICATION_XID = -1 的 WatcherEvent；客户端 ClientCnxn 收包 → EventThread → ZKWatchManager.materialize 移除一次性 watcher 并取回调 → Watcher.process。3.6+ 的 addWatch 提供 PERSISTENT/PERSISTENT_RECURSIVE（不自动移除）；断线重连时客户端用 SetWatches/SetWatches2（带 lastZxid，按 128KB 分批）让服务端 DataTree.setWatches 补发错过的事件或重新登记；Expired 后所有 watch 失效。惊群就是：一个热点父节点被 N 个客户端同时 watch，一次写触发 N 条通知、N 次重读+重注册；常用对策是缩小 watch 粒度、用前驱节点/持久 watch、客户端去抖合并。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 ZooKeeper 子系列第 3 篇（扩展篇）。Z2 讲了一个 ZNode 怎么被创建/读取；Z3 讲它的**变更如何通知到客户端**：服务端注册/触发/ACL 过滤、wire 上的 watcher 事件、客户端回调线程与一次性语义、断连重连后的 SetWatches、以及为什么要小心惊群。
>
> **源码版本**：ZooKeeper **3.9.7**（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）。涉及 server/watch/WatchManager.java、WatcherMode.java、server/DataTree.java、server/ServerWatcher.java、server/ServerCnxn.java、server/NIOServerCnxn.java、server/command/WatchCommand.java、ZooKeeper.java、Watcher.java、WatchedEvent.java、AddWatchMode.java、ClientCnxn.java、ZKWatchManager.java、client/ZKClientConfig.java 等。
>
> **注意**：总纲 Z3 锚点 ZooKeeper.java 是客户端 API 侧真实入口；服务端核心其实是 WatchManager + DataTree。3.9.7 的 watch 通知带 **zxid**（WatchedEvent.getZxid()），便于判断事件对应哪个事务；另外 **3.9.7 在发送事件前会做 ACL READ 校验**（NIOServerCnxn.process(event, znodeAcl)），没有读权限的 watcher 收不到通知，不要把它当 bug。

---

## 一、先说人话：从"看一眼列表"到"收到变更通知"

| 阶段 | 谁做 | 关键代码 |
|---|---|---|
| **注册** | 客户端调 getData(path, watcher, stat) / exists / getChildren / addWatch | `ZooKeeper.getData/getChildren/addWatch` → DataTree.getData/... → WatchManager.addWatch |
| **服务端存储** | 连接（ServerCnxn）作为一个 Watcher 被登记 | watchTable&#91;path&#93; = Set&lt;Watcher&gt;；watch2Paths 反向索引，便于断连清理 |
| **变更触发** | 读/写事务应用后 | DataTree 在 create/delete/setData 末尾调 dataWatches.triggerWatch(...) / childWatches.triggerWatch(...) |
| **发送事件** | 把 WatchedEvent 包装成 WatcherEvent 用 ReplyHeader(NOTIFICATION_XID=-1) 推给客户端 | WatchManager.triggerWatch → ServerWatcher.process(event, acl) → NIOServerCnxn.process |
| **客户端派发** | ClientCnxn 读包，交给 EventThread 单线程队列 | ClientCnxn.readResponse → eventThread.queueEvent → ZKWatchManager.materialize → Watcher.process |
| **重连恢复** | 会话重连后重发 watch 列表 | ClientCnxn.primeConnection 发 SetWatches/SetWatches2 → DataTree.setWatches(relativeZxid, ...) |

**常见事件**（Watcher.Event.EventType）：NodeCreated、NodeDeleted、NodeDataChanged、NodeChildrenChanged；连接/会话状态用 EventType.None（SyncConnected、Disconnected、Expired、ConnectedReadOnly、AuthFailed）。watcher 是**一次性**的：触发后服务端移除该 watcher（标准模式），客户端回调里要重新注册才能继续监听。

---

## 二、背景：为什么设计成"一次性 + 轻量推送"

- **服务端不存业务数据副本**：watch 只是回调引用（服务端是 `ServerCnxn`/ServerWatcher）；变更时只告诉客户端"哪条路径发生了哪类事件"，客户端自己再读数据
- **一次性避免订阅泄漏与无限补发**：标准 watcher 触发后从 watchTable 移除；代价是客户端必须重注册；一次变更只保证看到事件，不保证逐次看到每个中间值
- **2n+1 与 observer**：客户端连到哪里，watch 就存在哪台服务器的 WatchManager；写提交后各服务器应用事务并触发本地 watcher，连接可分散；observer 只承接读/watch，不增加 quorum 写容错
- **惊群根源**：热点父路径被 N 个消费者 watch，一次增删触发 N 条事件 + N 次重读与重注册；叠加 WatchManager 锁与客户端 EventThread 单线程
- **3.6+ 持久 watch**：addWatch 的 PERSISTENT/PERSISTENT_RECURSIVE 不自动移除，减少重注册往返；递归模式触发时每个路径段都要检查（源码注释提示性能下降）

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

三种模式的区别可以收成一张表：

| 模式 | 触发后 | 覆盖范围 | 登记方式 |
|---|---|---|---|
| STANDARD | 从服务端移除 | 自身路径的事件 | getData/exists/getChildren 带 watcher |
| PERSISTENT | 保留 | 路径级数据与子事件 | addWatch(basePath, watcher, PERSISTENT) |
| PERSISTENT_RECURSIVE | 保留 | 路径及整个子树 | addWatch(basePath, watcher, PERSISTENT_RECURSIVE) |

默认模式是 STANDARD。模式不是存在 Watcher 对象上的，而是存在 watch2Paths 的每个 WatchStats 里：同一连接可以先以标准模式盯一个路径，再以持久模式盯同一个路径，触发时只移除标准那一位，持久位保留。recursiveWatchQty 只是统计当前递归 watch 数量，便于观测递归订阅的成本。

- **watchTable（path→watchers）**：触发时按路径找；watch2Paths 用于断连清理与模式/去重管理；Watcher 就是 ServerCnxn（一个连接对同一路径只存一份）
- **三种模式**：STANDARD 一次性、PERSISTENT 路径级持久（数据+子事件）、PERSISTENT_RECURSIVE 覆盖子树
- **小集合起步**：new HashSet&lt;&gt;(4)；recursiveWatchQty 只做统计
- **addWatch/triggerWatch/removeWatcher 都在 WatchManager 上 synchronized**：高 fan-out 触发会持锁遍历 watcher 集合，这是热点开销来源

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

- **事件带 zxid**：new WatchedEvent(type, SyncConnected, path, zxid)；getZxid() 用于判断对应事务（3.9.7）
- **一次性**：自身路径先 removeMode(STANDARD)；若还有持久模式则保留，否则从两张表删掉
- **递归**：PathParentIterator 逐级向上（/a/b/c→/a/b→/a）；自身匹配任意 watcher，父路径只匹配 PERSISTENT_RECURSIVE
- **去重/锁**：supress（WatcherOrBitSet）避免 delete 时同一 watcher 收两条 NodeDeleted；锁内收集、锁外 process(e, acl)

### 3.3 DataTree：哪些操作触发哪类事件

注册发生在读请求内部，并且与读状态共用同一把节点锁：getData、exists、stat 把 ServerCnxn 登记进 dataWatches&#91;path&#93;，getChildren 登记进 childWatches&#91;path&#93;；addWatch 则按模式登记，PERSISTENT 同时进两张表，PERSISTENT_RECURSIVE 只进 dataWatches，触发时再沿父路径逐级匹配。把注册和读取放在同一个临界区，是为了保证“读到旧状态并挂 watch”之间没有变更窗口；否则状态刚变、watch 还没挂上，这次事件就永远丢了。

创建、删除、修改都在 DataTree 应用事务的末尾触发：createNode 对自身路径触发 dataWatches 的 NodeCreated，并对父路径（根的 "" 特殊处理为 "/"）触发 childWatches 的 NodeChildrenChanged；deleteNode 先对自身触发 dataWatches 的 NodeDeleted，再用返回的 WatcherOrBitSet 作为 suppress 调 childWatches.triggerWatch(path, NodeDeleted)，避免同一 watcher 因同时挂 data/child 而收到两次 NodeDeleted，随后对父路径触发 NodeChildrenChanged；setData 只触发 dataWatches 的 NodeDataChanged。触发点放在事务应用末尾，保证事件看到的是新状态；删除时自身通知带被删节点的 ACL，父路径通知带父 ACL，供连接层做读权限过滤。

| 操作 | 事件（dataWatches） | 事件（childWatches） |
|---|---|---|
| 创建节点 path | path：NodeCreated | 父路径：NodeChildrenChanged |
| 删除节点 path | path：NodeDeleted | path：NodeDeleted；父路径：NodeChildrenChanged（压抑重复通知） |
| 修改数据 | path：NodeDataChanged | — |
| exists 注册 | 走 dataWatches（statNode 里 addWatch）；节点创建/删除/数据变化/子变化都可能让它触发 | — |

- **getData/exists→dataWatches**（数据/创建/删除）；**getChildren→childWatches**（子列表变化）
- **addWatch**：PERSISTENT 同时进 data/child；PERSISTENT_RECURSIVE 只进 dataWatches，靠父路径匹配覆盖子树
- **顺序**：DataTree 事务应用时触发事件；ZK 保证客户端先收到事件通知，再看到对应新数据（客户端事件与读响应同经 ClientCnxn/EventThread 派发）

### 3.4 服务端发送：ServerWatcher 与 ACL READ 校验

服务端把连接对象本身当作 watcher：ServerWatcher 在 Watcher 基础上增加了 process(WatchedEvent, List&lt;ACL&gt;) 重载，ServerCnxn 实现它，供 WatchManager 在发送前带上节点 ACL 做读权限判断；无 ACL 场景的旧 process(WatchedEvent) 仍然保留。因此 watchTable 里存的是连接而不是客户端对象，同一连接在同一路径上只占一份集合元素；连接断开时用 watch2Paths 反向找出它挂过的路径并清理。

这个接口设计直接影响通知能不能越权：WatchManager.triggerWatch 只知道“哪个连接在等这个路径”，并不知道这个连接有没有读权限；把 znodeAcl 一路传到 ServerWatcher.process，由连接层在真正发包前用当前会话的 authInfo 做 READ 校验，才把“订阅”与“授权”分开。3.9.7 中校验失败会记录日志并直接返回，客户端不会收到任何错误，表现为“事件静默丢失”，排查时不要误判为 watch 没挂上。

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

- **独立通知包**：`ReplyHeader(NOTIFICATION_XID=-1, event.zxid, 0)` + WatcherEvent；不与普通请求共用 xid
- **ACL READ 校验**：3.9.7 发送前用 znodeAcl checkACL(READ)；失败静默丢弃（日志 filtered by ACL），无读权限收不到事件
- **acl 来自 trigger**：create/delete/setData 传当前/父节点 ACL；已删节点 acl=null
- 发送走 NIOServerCnxn.sendResponse → sendBuffer 入队由 selector 写出；WATCH_BYTES 计入监控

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

客户端侧是“一条发送线程 + 一条事件线程”。ClientCnxn.SendThread 从 socket 读到 NOTIFICATION_XID 后构造 WatchedEvent，交给 EventThread.queueEvent；EventThread 是每个客户端一个的单线程队列：queueEvent 对重复的同一状态 None 事件直接丢弃，再用 watchManager.materialize 取出该路径/事件类型对应的本地 watcher 集合（持久 watch 不取出），封装成 WatcherSetEventPair 入队。事件线程串行取出事件对，对里面每个 watcher 调 process；单个回调抛异常只记录日志，不影响队列里后面的事件。因为所有回调在同一条线程上串行，回调里做阻塞 IO 或 sleep 会推迟后续事件；正确做法是回调只做入队，把慢处理交给业务线程池。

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

- **客户端五张表**：ZKWatchManager 存 data/exist/child/persistent/persistentRecursive；同一 Watcher 可注册多路径（Set 去重）
- **materialize 同步移除一次性 watcher**：NodeCreated/NodeDataChanged 移除 data+exist；NodeChildrenChanged 移除 child；NodeDeleted 移除三类；持久 watcher 保留
- **None 事件**（Disconnected/Expired/AuthFailed）：materialize 返回默认 watcher + 所有 watcher；zookeeper.disableAutoWatchReset=true 且非 SyncConnected 时清空标准表，默认 false 保留以便重连重发
- **EventThread 单线程回调**：同会话事件串行；回调慢会阻塞后续事件；异常被 catch+log，不向外传播，也不异步化

### 3.6 重连恢复：SetWatches 与 DataTree.setWatches

自动重挂逻辑在 ClientCnxn.primeConnection：只要 disableAutoWatchReset 为 false（默认），客户端就把本地五张表里的 data/exist/child/persistent/persistentRecursive 路径取出来，按 128KB 一批组装 SetWatches/SetWatches2 发给服务端，并带上客户端最后看到的事务号 lastZxid。若这一批没有持久 watch，就用旧版 SetWatches；有持久 watch 时用 SetWatches2，把两类持久路径一起带上。分批是必要的：watch 多时单包会超过协议限制，必须拆包，且每批都带同一个 lastZxid，服务端才能按同一基准判断该补发事件还是重新挂上。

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

- **自动重挂**：默认 disableAutoWatchReset=false；同一 session 重连时 primeConnection 发 SetWatches/SetWatches2(lastZxid)，每批 ≤ **128KB**；持久 watch 走 SetWatches2
- **服务端 DataTree.setWatches**：data：节点不存在→NodeDeleted，mzxid&gt;relativeZxid→NodeDataChanged，否则重挂；exist：存在→NodeCreated，否则重挂；child：不存在→NodeDeleted，pzxid&gt;relativeZxid→NodeChildrenChanged，否则重挂；持久/递归按模式重挂
- **Expired 不是重连**：session 级 watcher 已随会话清理，客户端收 None/Expired，必须新建 ZooKeeper/会话并重新注册
- disableAutoWatchReset=true 时客户端断连/过期清空标准表，需业务重建，一般不建议关

![模式与重连判定](03-Watcher机制与惊群-figs/fig3-mode-reconnect.png)

### 3.7 持久 watch 与移除

客户端 API 侧，ZooKeeper.addWatch 走 OpCode.addWatch，请求是 AddWatchRequest(basePath, mode.getMode())，并由 AddWatchRegistration 把 watcher 记到对应的本地持久表；普通 getData/getChildren 的 watcher 则由各自的 registration 记到 data/exist/child 表。removeWatches 走 checkWatches/removeWatches opcode，可以按 Children/Data/Any 类型移除，local=true 时允许在断连状态直接删本地表。登记与移除必须成对，否则持久 watch 会长期占据服务端内存和连接。

- **PERSISTENT**：路径级持久，数据/子事件持续触发；直到 removeWatches(..., WatcherType.Any, ...) 或断连
- **PERSISTENT_RECURSIVE**：覆盖路径与子树（含之后新增）；注释提示触发时每段路径都要查、性能下降；客户端 addPersistentWatches 对递归过滤了 NodeChildrenChanged，别当"每个后代变化一条"
- removeWatches 走 checkWatches/removeWatches opcode（Children/Data/Any）；local=true 可断连时本地移除

---

## 四、关键流程

### 4.1 注册实例 + 消费者 watch 的完整时序

![一次通知的端到端旅程](03-Watcher机制与惊群-figs/fig2-notify-path.png)

1. 实例用 create -e 提交 CreateTxn，DataTree.createNode 应用后触发 dataWatches 的 NodeCreated，同时触发父路径 childWatches 的 NodeChildrenChanged。
2. 消费者此前用 getChildren("/services/order", watcher) 注册，服务端把它的 ServerCnxn 放进 childWatches&#91;"/services/order"&#93;；本次触发时标准 watcher 被移除。
3. 服务端 `NIOServerCnxn.process(event, acl)` 校验 READ 权限，通过后发送 ReplyHeader(NOTIFICATION_XID=-1, zxid) 与 WatcherEvent。
4. 客户端 readResponse 识别 NOTIFICATION_XID，交给 EventThread；materialize 取出并移除本地一次性 watcher。
5. 业务 Watcher.process 在回调里重新执行 getChildren(..., watcher)，更新缓存并重新订阅。

### 4.2 一次 setData / create / delete 的触发面

- setData：只触发 dataWatches 的 NodeDataChanged，不碰 childWatches
- createNode：路径 data watchers 得 NodeCreated；父路径 child watchers 得 NodeChildrenChanged
- deleteNode：路径 data+child watchers 得 NodeDeleted（processed 去重）；父路径 child watchers 得 NodeChildrenChanged
- 事件都带事务 zxid；multi 改多路径会产生多条事件，但同一客户端 EventThread 按入队顺序回调

### 4.3 断连重连与会话过期

客户端断连但会话未过期时，会收到 WatchedEvent(None, Disconnected)；默认保留本地 watch 表，同 session 重连后 primeConnection 发 SetWatches(lastZxid)，服务端 DataTree.setWatches 按 mzxid/pzxid 比较，补一个最终态事件或者重新 addWatch，之后继续正常收事件。若是 Session Expired，服务端的 watcher 已随会话清理，客户端只能新建 ZooKeeper 实例并重新注册，不能把旧表的 watcher 当作还能用。

- 重连只按 relativeZxid 补**一个**最终态事件，不逐条重放；业务收到后重读最新值
- disableAutoWatchReset=true 时断连清表、不自动恢复（不推荐）

### 4.4 惊群场景拆解与防护

| 场景 | 发生了什么 | 防护/替代 |
|---|---|---|
| **热点父节点** | N 个消费者 watch /services/order，每次增删 N 条 NodeChildrenChanged + N 次重读重注册 | 缩小 watch 到具体子路径；本地缓存+定期拉；高 fan-out 列表换 AP 注册中心/专用推送 |
| **锁竞争** | 所有竞争者 watch 同一父列表 | 只 watch 前驱节点（Z6） |
| **回调重 IO** | EventThread 单线程，一个慢回调阻塞后续事件 | 回调只入队，业务线程池处理 |
| **重连风暴** | 大量客户端同时 SetWatches（128KB/批）重挂 | 重连退避/连接分散；observer 分摊；合理 sessionTimeout/maxClientCnxns |
| **重复重注册** | 每次回调都重新 getData(..., watcher) | 使用 PERSISTENT/PERSISTENT_RECURSIVE（接受递归成本）或客户端去抖合并 |
| **ACL 静默无通知** | 发送前 READ 校验失败 | 确认权限；ACL 变更后重注册/验证 |

- **本质**：惊群 = "一次写 × N 个 watcher"的广播放大 + N 次重读/重注册；解决靠减少订阅者、缩小触发面、让回调轻、换合适的数据模型
- **2n+1/observer**：每台服务器各自维护连接上的 watcher；observer 可承接更多读/watch 连接但不参与 quorum；瓶颈可能是某台服务的 WatchManager 锁或通知带宽

---

## 五、设计取舍

- **一次性 vs 持久**：一次性服务端状态少，但多一次重注册 RTT；持久 watch 省往返但要显式移除、长期占内存，递归 watch 还要逐路径段匹配。默认 STANDARD，需持续订阅才 addWatch
- **事件+重读 vs 服务端推数据**：ZK 只推"变化信号"，不推 payload，省服务端状态与带宽；代价是客户端重读风暴和 WatchManager 锁竞争
- **父列表 watch vs 单节点 watch**：父列表简单但每次增删全员通知；单节点/前驱节点精准但业务需自己定位；持久递归可覆盖子树但成本高
- **自动重挂 vs 禁用**：默认 SetWatches 带 lastZxid 自动补发；`disableAutoWatchReset=true` 全交给业务，适合极精细场景但容易漏重建
- **只补最终态 vs 逐条补**：重连用 relativeZxid 只补一个事件，必须按"事件→重读最新状态"用，不能当变更日志
- **2n+1 与扩展**：多节点/observer 摊薄单机连接与通知，但写 quorum 不变；maxClientCnxns 限单 IP 连接；ACL READ 校验保护通知不越权

---

## 六、生产视角

### 6.1 观察 Watcher 的命令

生产上可用 get -w、ls -w、stat -w 注册一次性 watch，用 addWatch -m persistent、addWatch -m persistent_recursive 注册持久 watch；Java API 对应 getData/getChildren/exists 的带 watcher 重载和 addWatch，移除用 removeWatches。CLI 的 -w 只是“带 watch 的读”，不是另一套订阅机制，服务端看到的仍然是同一张 watchTable。

四字命令 wchs 给出 watch 汇总（watcher 数、路径数、连接数），wchc 按连接列出，wchp 按路径列出；它们都读 WatchManager 的两张表，watch 多时输出很大，先看 wchs，避免在高峰期全量 dump。这些命令需在 4lw.commands.whitelist 中放行，不要把白名单配成 &#42; 暴露到公网。

- wchs/wchc/wchp 走 WatchCommand → WatchManager 两表；watch 多时输出大：先 wchs，慎用 wchc/wchp，别高峰期全量 dump
- 四字命令默认需 4lw.commands.whitelist 放行；别设 &#42; 暴露公网
- 监控：WATCH_BYTES、No watchers for、filtered by ACL、Error while calling watcher、SessionExpired；关注连接数、延迟、watch 数

### 6.2 常见问题与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 注册一次后后续变更没收到 | 标准 watch 一次性；或回调没重注册 | 回调里 getData/getChildren(..., watcher) 重注册；持续订阅用 addWatch(PERSISTENT/...) |
| 断连后收不到事件 | 断连/过期；过期会话已删 watcher | 默认 SetWatches 自动重挂；确认未开 disableAutoWatchReset；Expired 需新建客户端并重建 |
| 收到事件但读到旧值 | 事件只是信号；多次变更合并；或读到落后副本（Z1） | 用事件触发重读；必要时先 sync()；不要当逐次变更流 |
| 高 fan-out 路径 CPU/网络飙升 | 惊群：N 个 watcher 同时触发并重读/重注册 | 缩小 watch 粒度/前驱节点；去抖合并；observer 分摊；换架构 |
| 回调卡住后续事件延迟 | EventThread 单线程被 Watcher.process 阻塞 | 回调只入业务线程池；不做阻塞 IO/sleep |
| 换机器/重启后收不到 watch | 新 session，旧 watcher 全没 | 启动时用带 watcher 的读请求重建 |
| 明明有权限但收不到/持久递归不符预期 | 3.9.7 READ ACL 校验；或递归触发/过滤语义 | 检查认证与 ACL；确认 AddWatchMode 语义，递归过深改分层 watch/定时拉取 |
| wch&#42; 命令不可用 | 未放行 4lw.commands.whitelist | 在 zoo.cfg 加白名单（仅内网按需） |

> 其他字段：SET_WATCHES_MAX_LENGTH=128KB；NOTIFICATION_XID=-1；WatchedEvent.NO_ZXID=-1；WatcherMode.DEFAULT_WATCHER_MODE=STANDARD；事件发送由 NIOServerCnxn.sendResponse → sendBuffer 入队后 selector 写出；WatchManager 触发在同步锁内收集 watcher。

### 6.3 关键参数与常量表

| 项 | 默认/值 | 说明 |
|---|---|---|
| WatcherMode.DEFAULT_WATCHER_MODE | STANDARD | 默认一次性；addWatch 可显式 PERSISTENT/PERSISTENT_RECURSIVE |
| NOTIFICATION_XID | -1 | watcher 通知包的 xid；与普通请求响应区分 |
| `WatchedEvent.getZxid()` | 触发事务 zxid；NO_ZXID=-1 | 3.9.7 携带触发事件的事务 zxid；老服务端可能 -1 |
| SET_WATCHES_MAX_LENGTH | 128 &#42; 1024 | 重连时 SetWatches/SetWatches2 每批最大长度（字符数） |
| zookeeper.disableAutoWatchReset | false（自动重挂开启） | true 时断连/非 SyncConnected 清空标准 watch 表；需业务重建 |
| 4lw.commands.whitelist | 默认白名单 | wchs/wchc/wchp 等四字命令需显式放行 |
| 客户端回调线程 | ClientCnxn.EventThread 单线程 | 回调慢阻塞后续事件；异常仅 log |
| ACL 校验 | 事件发送前 READ（3.9.7） | 无权限静默丢弃，filtered by ACL trace |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ZooKeeper 的 Watcher 怎么工作？为什么是一次性的？"

**良好**：
> 客户端在 getData/exists/getChildren 时带 watcher 注册，服务端把连接登记到 WatchManager 的路径→watcher 表；写事务（create/delete/setData）应用后触发对应路径/父路径的 watch，把事件包推给客户端。客户端 ClientCnxn 收到通知交给 EventThread，回调业务 Watcher.process。标准 watch 一次性：触发后服务端移除 watcher，回调里要重注册。3.6+ 的 addWatch 支持 PERSISTENT/PERSISTENT_RECURSIVE 持久 watch。断线重连时 SetWatches(lastZxid) 让服务端补发错过的事件或重挂；会话过期后全部失效。

**优秀**（补充源码）：
> - 服务端 WatchManager：watchTable: path→Set&lt;Watcher&gt;、watch2Paths: Watcher→path→WatchStats；STANDARD/PERSISTENT/PERSISTENT_RECURSIVE
> - triggerWatch(path, type, zxid, acl, supress)：构造 WatchedEvent(type, SyncConnected, path, zxid)；PathParentIterator 遍历自身和父路径；自身先 removeMode(STANDARD)，无剩余模式则删；父路径只匹配 PERSISTENT_RECURSIVE；supress 用于 delete 去重
> - DataTree 触发：create→NodeCreated + 父 NodeChildrenChanged；delete→NodeDeleted（data+child 去重）+ 父 NodeChildrenChanged；setData→NodeDataChanged；注册点 dataWatches（getData/statNode）与 childWatches（getChildren）
> - 发送：ServerCnxn implements ServerWatcher；NIOServerCnxn.process(event, acl) 先 checkACL(READ)，再 `ReplyHeader(NOTIFICATION_XID=-1, event.zxid, 0)` + WatcherEvent
> - 客户端：readResponse 的 NOTIFICATION_XID 分支 → EventThread.queueEvent → ZKWatchManager.materialize（一次性从本地表移除，持久保留，递归按祖先路径匹配）→ Watcher.process；callback 在 EventThread 单线程
> - 重连：primeConnection 用 SetWatches/SetWatches2(lastZxid)（≤128KB/批）；DataTree.setWatches 比较 mzxid/pzxid 补最终事件或重挂；Expired 需新会话
> - 持久：ZooKeeper.addWatch 发 OpCode.addWatch；WatcherMode.fromZooDef；PERSISTENT_RECURSIVE 只进 dataWatches，触发时逐级匹配；removeWatches 走 checkWatches/removeWatches

### 7.2 追问速答

- **断线重连 watch 会不会丢？** 默认 disableAutoWatchReset=false，客户端保留表，重连发 SetWatches(lastZxid)；服务端按 relativeZxid 比较 mzxid/pzxid 补一个最终态事件（删/改/子变/创建）或重挂。Expired 后 watcher 随会话清理，必须新建客户端重注册。
- **一次变更触发哪些事件？** create：路径 data NodeCreated + 父 child NodeChildrenChanged；setData：路径 NodeDataChanged；delete：路径 NodeDeleted + 父 NodeChildrenChanged；exists 走 dataWatches，getChildren 走 childWatches。
- **惊群是什么、怎么治？** 热点父节点 × N 个 watch → 一次写触发 N 条通知 + N 次重读重注册，WatchManager 同步锁 + 客户端 EventThread + 网络一起抖。治：缩小 watch 路径、锁用前驱节点（Z6）、回调只入队、客户端去抖/合并、持久 watch 减重注册（注意递归匹配成本）、observer 分摊、换架构。
- **回调在哪个线程？** 客户端 ClientCnxn.EventThread 单线程，同一会话串行执行；慢回调会延迟后续事件甚至触发会话超时；异常只 log。应丢业务线程池。
- **持久 watch 与普通 watch？** STANDARD 触发即移除；addWatch 的 PERSISTENT 路径级持久、PERSISTENT_RECURSIVE 覆盖子树且路径段逐一检查（性能下降），客户端对递归过滤 NodeChildrenChanged；要用 removeWatches 显式移除，不要长期占内存。
- **为什么收到事件读到的还是旧值？** 事件只是触发信号；多次变更合并、读的是落后 follower/observer（Z1）；应用事件重读最新值，需要更强一致先 sync()；3.9.7 ACL READ 失败还会静默丢事件。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 服务端存储 | WatchManager：watchTable（path→Set\<Watcher\>）+ watch2Paths（Watcher→path→WatchStats）；Watcher 即 ServerCnxn |
| 三种模式 | STANDARD 一次性、PERSISTENT、PERSISTENT_RECURSIVE；标准触发 removeMode(STANDARD) |
| 注册/触发 | getData/exists→dataWatches；getChildren→childWatches；addWatch 按模式；create/delete/setData 调 triggerWatch(path, type, zxid, acl)；递归按父路径匹配 |
| 事件类型 | NodeCreated/NodeDeleted/NodeDataChanged/NodeChildrenChanged + None（连接状态）；WatchedEvent 带 zxid |
| 发送 | WatcherOrBitSet 去重；ServerWatcher.process(event, acl)；NIOServerCnxn 先 READ ACL 校验，再 ReplyHeader(NOTIFICATION_XID=-1, zxid, 0) + WatcherEvent |
| 客户端 | ClientCnxn.readResponse 识别 NOTIFICATION_XID → EventThread 单线程 → ZKWatchManager.materialize 一次性移除 → Watcher.process |
| 重连 | 默认自动重挂：SetWatches/SetWatches2(lastZxid)，128KB/批；DataTree.setWatches 按 relativeZxid 比 mzxid/pzxid 补最终事件或重挂；Expired 需新会话；zookeeper.disableAutoWatchReset 默认 false |
| 惊群 | 热点父节点 × N 个 watcher = N 次通知+N 次重读重注册；缩小 watch 粒度/前驱节点/回调轻/去抖/持久 watch/observer/换架构 |
| 生产 | wchs/wchc/wchp（需白名单）看 watch；WATCH_BYTES、filtered by ACL、Error while calling watcher；回调线程别阻塞；3.9.7 ACL READ 过滤 |

下一篇：**Z4 · Zab 协议：崩溃恢复后的一致性**——ZXID、QL/ZE、广播/恢复模式、ZooKeeperServer 与 Leader/Follower 的提交链。

---

*本文源码引用自 Apache ZooKeeper 3.9.7（tag release-3.9.7，commit 0cc8919035e246f6a6e3ebb4ef1df15c4243bce7）的 `WatchManager.java`、WatcherMode.java、DataTree.java、ServerWatcher.java、ServerCnxn.java、NIOServerCnxn.java、WatchCommand.java、ZooKeeper.java、Watcher.java、WatchedEvent.java、AddWatchMode.java、ClientCnxn.java、ZKWatchManager.java、ZKClientConfig.java 等。函数名、常量与默认值以该版本为准。*
