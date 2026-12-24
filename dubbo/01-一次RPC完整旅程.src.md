# Dubbo 源码深挖 ①/10 · 一次 RPC 调用的完整旅程：从代理到网络，再到业务方法

**Dubbo 3.3.8 的一次 RPC 调用，不是"代理直接发请求"，而是把整条调用链折叠成同一个抽象——`Invoker.invoke(Invocation)`：** 客户端拿到的是 `JavassistProxyFactory`（失败回退 JDK 代理）生成的接口代理，代理的 `InvocationHandler` 只做一件事：把方法名/参数类型/参数值装进 `RpcInvocation`，交给 `InvocationUtil.invoke` 调用 `invoker.invoke(rpcInvocation).recreate()`。此时手里的 `invoker` 已经不是网络客户端，而是 **`ClusterInvoker`**：它外面可能套着 Cluster Filter / InvocationInterceptor / MockCluster 包装；调用进入 `AbstractClusterInvoker.invoke`，先 `list(invocation)` 让 **Directory** 返回候选 Invoker（`RegistryDirectory` 在注册中心通知时把 provider URL 经 `protocol.refer` 转成 Invoker，动态更新），`AbstractDirectory.list` 加锁克隆有效 Invoker、经 **RouterChain**（`StateRouter` 链 + 按优先级排序的 `Router` 链，双主备链保证地址刷新一致）过滤后返回；空路由直接 `NO_INVOKER_AVAILABLE_AFTER_FILTER`。随后 `initLoadBalance` 从 URL 方法参数取 **LoadBalance**（默认 `random`），`FailoverClusterInvoker.doInvoke` 循环最多 **`retries + 1`** 次（`retries` 默认 **2**，即最多 3 次尝试；每次重试前重新 `list` 并重新路由，`select` 用 `selected/invoked` 列表避免重复选同一 provider，默认 `availablecheck=true`、`reselect` 上限 `10`、`sticky=false`），最后一次选中的 provider Invoker 进入 `invokeWithContext`：设置 `RpcContext`（invoker/consumerUrl/remoteAddress/remoteApplication）、写入 `invoked`，调用它的 `invoke`。这层 provider Invoker 内部是 **consumer Filter 链**（`ProtocolFilterWrapper.refer` 用 `DefaultFilterChainBuilder.buildInvokerChain(invoker, REFERENCE_FILTER_KEY, CONSUMER)` 把 `@Activate` Filter 反向包成洋葱），再往里才是协议层：`DubboProtocol.refer` → `new DubboInvoker`；`AbstractInvoker.invoke` 准备 `invocation`（`setInvoker`、合并 invoker/client attachments、invokeMode、requestId、serializationId），`waitForResultIfSync` 对同步调用在 `AsyncRpcResult` 上按 timeout 等结果；`DubboInvoker.doInvoke` 选一个 `ExchangeClient`（多连接用 `AtomicPositiveInteger` 轮询）、`RpcUtils.calculateTimeout` 计算本次超时（`timeout` 默认 **1000ms**）、超时 ≤0 直接 `TIMEOUT_TERMINATE`，构造 `Request`（`data=RpcInvocation`，`twoWay=true`）并 `currentClient.request(request, timeout, executor)`，返回 `CompletableFuture<AppResponse>` 包装的 `AsyncRpcResult`。网络对端：`HeaderExchangeHandler.handleRequest` 收到 Request 后调 `handler.reply(channel, msg)`，把 future 结果写成 `Response`（OK/结果或 SERVICE_ERROR/异常）发回；`DubboProtocol` 的 `ExchangeHandlerAdapter` 判断消息是 `Invocation` 后，按 `serviceKey(port,path,version,group)` 从 `exporterMap` 找到 **provider Invoker**（或回调/stub Invoker），切 TCCL、设 remoteAddress，调用 `invoker.invoke(inv)`——provider Invoker 外层是 **provider Filter 链**（`ProtocolFilterWrapper.export` 用 `SERVICE_FILTER_KEY, PROVIDER` 包装），最内层是 `AbstractProxyInvoker`：`doInvoke` 通过 Javassist `Wrapper.invokeMethod` 调业务对象，把返回值/异常/`CompletableFuture` 包成 `AsyncRpcResult`/`AppResponse`；响应沿 Exchange 返回，客户端 `DefaultFuture.received(channel, response)` 完成 future，同步调用在 `waitForResultIfSync` 里拿到结果（或 `RpcException` 的 TIMEOUT/NETWORK/SERIALIZATION/UNKNOWN 分类），最终 `Result.recreate()` 返回业务返回值或抛出异常。**一句话：代理 → Invocation → Cluster → Directory/Router → LoadBalance → Cluster Invoker/Filter → Protocol Filter → Protocol/Transport → Provider Filter → AbstractProxyInvoker → 业务方法与返回。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Dubbo 子系列 10 篇（核心 5 + 扩展 5），本文第 1 篇（核心）：一次 RPC 调用的完整旅程。源码锁定 **Apache Dubbo Java 3.3.8**（tag `3.3.8`，commit `8307abdbdb970602acb420c1655ea7aace8bf00a`，发布日期 2026-12-21；tag 对象 `b8b9693ad362bbad24ed980a9955ebf4a45b11c5`）。D1 讲调用主链与源码入口；D2 URL 总线、D3 SPI/Adaptive、D4 导出/引用、D5 集群容错与路由、D6 负载均衡、D7 协议/编解码、D8 序列化、D9 超时/重试/线程池、D10 治理与生产。
>
> **先纠正七个误区**：① "调用就是 JDK 动态代理直接写 socket"——代理（默认 Javassist，失败回退 JDK）里的 `InvokerInvocationHandler` 只负责构造 `RpcInvocation` 并调用 `Invoker.invoke`；路由、容错、负载均衡、Filter、协议、网络全部由 Invoker 组合链承担，业务代理不直接碰网络。② "Filter 只有一层且只在 Provider 端"——3.3.8 有 **Cluster Filter/Interceptor 链**（`AbstractCluster` 的 `ClusterFilterInvoker`/`InvocationInterceptorInvoker`，`DefaultFilterChainBuilder.buildClusterInvokerChain` 用 `ClusterFilter`）和 **Protocol Filter 链**（`ProtocolFilterWrapper` 在 `refer` 用 `REFERENCE_FILTER_KEY/CONSUMER`、在 `export` 用 `SERVICE_FILTER_KEY/PROVIDER` 构建）；Consumer 侧有 cluster filter + consumer filter 两层，Provider 侧是 provider filter，顺序不同、扩展点不同（D3/D5 展开）。③ "先负载均衡再路由 / 路由可以放在 LoadBalance 里"——`AbstractClusterInvoker.invoke` 的顺序是 `list(invocation)`（Directory → RouterChain 路由）→ `checkInvokers` → `initLoadBalance` → `doInvoke` → `select`（LoadBalance）；路由先裁剪候选集合，LB 只在路由后的 Invoker 里选，路由为空不会进入 LB。④ "`retries=2` 就是重试 2 次，所以最多调 2 次"——`FailoverClusterInvoker.calculateInvokeTimes` 是 `retries + 1`（默认 `DEFAULT_RETRIES=2` → 最多 3 次尝试）；每次重试前重新 `list` 并重新路由，`select` 排除 `invoked` 过的 provider；`e.isBiz()` 的业务异常不重试直接抛；默认 cluster=`failover`、loadbalance=`random`、`availablecheck=true`、`reselect` 上限 10、`sticky=false`。⑤ "直连 URL 和注册中心 URL 是同一条初始化路径"——`ReferenceConfig.createInvoker`：单个非 registry URL 先 `protocolSPI.refer` 再用 `Cluster.join(StaticDirectory, true)`；registry URL 走 `RegistryProtocol.refer → DynamicDirectory（RegistryDirectory / ServiceDiscoveryRegistryDirectory）`，构建 RouterChain、订阅注册中心、`cluster.join(directory, true)`；多个 registry 时用 `ZoneAwareCluster`；`ProtocolFilterWrapper` 对 registry URL 直接透传，Filter 链实际在 `RegistryDirectory.toInvokers` 对每个 provider URL 调 `protocol.refer` 时建立。⑥ "Provider 收到请求直接反射调用业务对象"——`DubboProtocol.requestHandler.reply` 从 `exporterMap` 按 `serviceKey(port,path,version,group)` 找到 provider Invoker，先经过 export 时建立的 provider Filter 链，再进入 `AbstractProxyInvoker.doInvoke`（Javassist `Wrapper.invokeMethod`），业务异常/AsyncContext/CompletableFuture 都在这一层转换为 `AsyncRpcResult`/`AppResponse`；没找到 exporter 直接 `RemotingException`，不是反射调用。⑦ "同步和异步是两套网络路径"——`DubboInvoker.doInvoke` 无论同步/异步都发 `Request` 并拿 `CompletableFuture<AppResponse>`；`AbstractInvoker.invoke` 只在 `InvokeMode.SYNC` 时 `waitForResultIfSync` 阻塞 `get(timeout)`，异步立即返回 `AsyncRpcResult`；`InvocationUtil.invoke` 统一 `invoker.invoke(...).recreate()`。

---

## 一、一条调用链的 9 个站点

| 阶段 | 关键类型/方法 | 职责 | 默认/注意 |
|---|---|---|---|
| 代理层 | `JavassistProxyFactory.getProxy` → `InvokerInvocationHandler` → `InvocationUtil.invoke` | 业务接口方法 → `RpcInvocation`（service/method/paramTypes/args/targetServiceUniqueName）→ `invoker.invoke()`，最后 `.recreate()` | ProxyFactory 默认 `javassist`，失败回退 JDK 代理 |
| Cluster 包装 | `Cluster.join` → `ClusterFilterInvoker`/`InvocationInterceptorInvoker`/`MockClusterWrapper` | Cluster 外层过滤/拦截器/ Mock 包装；registry 路径由 `RegistryProtocol` 创建 ClusterInvoker | `buildFilterChain` 控制是否构建 cluster filter/interceptor 链 |
| Cluster Invoke | `AbstractClusterInvoker.invoke` → `FailoverClusterInvoker.doInvoke` | 取候选、路由、选 LB、循环重试、设置上下文、调选中 Invoker | cluster 默认 `failover`；`retries=2`（最多 3 次） |
| Directory | `AbstractDirectory.list` → `DynamicDirectory.doList` / `StaticDirectory.doList` | 持有有效 Invoker 集合；加锁克隆、调用 RouterChain；空集合抛错 | RegistryDirectory 空地址有 cachedInvokerUrls 保护（无 EMPTY 协议时） |
| Router | `RouterChain`（main/backup）→ `SingleRouterChain.route` | 先 `StateRouter` 链后普通 `Router`（按 `Router.compareTo` 排序），短路/失败快速返回 | 默认双链（主链/备链）；`shouldFailFast` 默认 true |
| LoadBalance | `AbstractClusterInvoker.initLoadBalance` → `LoadBalance.select` | 在路由后的 Invoker 中选一个；`RandomLoadBalance` 默认，权重受 warmup 影响 | 默认 `random`；`reselect` 上限 10、`availablecheck=true`、`sticky=false` |
| Consumer Filter | `ProtocolFilterWrapper.refer` → `DefaultFilterChainBuilder.buildInvokerChain(..., REFERENCE_FILTER_KEY, CONSUMER)` | `@Activate` consumer filters 反向包成洋葱，包裹协议 Invoker | 对每个 provider URL 的 `protocol.refer` 构建；registry URL 本身跳过 |
| Protocol/Transport | `DubboInvoker.doInvoke` → `ExchangeClient.request` → `HeaderExchangeHandler` | 计算 timeout（默认 1000ms）、构造 `Request`、发送、返回 `CompletableFuture<AppResponse>` | 同步/异步都走；单连接按轮询 `AtomicPositiveInteger` 选 ExchangeClient |
| Provider 链 | `HeaderExchangeHandler.handleRequest` → `DubboProtocol` reply → provider Filter → `AbstractProxyInvoker` → 业务实现 | 按 exporterMap 找 Invoker、provider filter 链、Javassist 调业务、包装结果/异常 | `DubboExporter` 导出时注册；`serviceKey(port,path,version,group)` 定位 |

---

## 二、背景：为什么 Dubbo 把一切折成 Invoker

1. **代理层极薄、协议层可替换**：用户拿到的是接口代理，`InvokerInvocationHandler` 不承担治理与传输；所有能力都表现为 `Invoker<T>`（`getInterface/getUrl/isAvailable/invoke/destroy`）的包装。于是"本地 injvm、dubbo、triple、mock、cluster failover/forking、filter、router"都能用同一套调用入口组合，D2 的 URL 负责把配置参数带进每一层，D3 的 SPI/Adaptive 负责按 URL 选择实现，D4 负责 export/refer 组装，D5–D10 分别展开路由、负载、协议、序列化、超时线程与治理。这就是"一次 RPC 调用可以只用一条 `invoke(Invocation)` 讲完"的原因。
2. **为什么有 Cluster 层而不把重试写进 Protocol**：网络协议只负责"向一个地址发一次请求"；"多个 provider 选谁、失败换谁、路由先筛谁、consumer filter 在哪里插"是集群治理问题。Cluster 把 providers 看成一个逻辑 Invoker（`Cluster join Directory`），协议层（如 `DubboInvoker`）保持简单；代价是默认 `FailoverClusterInvoker` 会带来"重试延迟叠加/非幂等接口重复调用"风险，必须由业务/配置区分 `e.isBiz()` 与网络超时（D9）。Cluster 外层还套 `ClusterFilter`/`InvocationInterceptor`，Protocol 外层套 `Filter`，消费者因此有 cluster 与 consumer 两处扩展点；二者职责不同：ClusterFilter 看得到集群调用语义（路由/容错前后），Consumer Filter 更贴近一次远程调用（可改 attachments/结果），Provider Filter 在服务端业务调用前后。
3. **为什么先 Directory/Router 再 LoadBalance**：路由是硬约束（机房、灰度、标签、条件表达式、Mesh、认证/亲和性等），LB 是候选集合内的软选择；先路由再选可避免选到被路由排除的节点。`RouterChain` 用主备两条 `SingleRouterChain` 保证注册中心地址刷新时旧链与新链不会读到半更新状态；`StateRouter`（运行期状态）与普通 `Router`（规则）分层；`AbstractDirectory.list` 先克隆有效 Invoker 再拿路由锁，避免地址刷新与路由并发修改。
4. **为什么 Provider 端还要 Filter + ProxyInvoker**：`ProtocolFilterWrapper.export` 把 provider `@Activate` 过滤器包在业务 Invoker 外，校验/限流/异常/追踪等横切逻辑在业务方法前统一执行，不依赖协议实现；`AbstractProxyInvoker` 把"Java 接口调用"适配成"Invoker 调用"（业务对象、参数、返回、Checked 异常/异步结果），使不同 Protocol（dubbo/triple/injvm）都只面对 `Invoker`。
5. **同步/异步统一在 Result/Future**：`DubboInvoker` 发送 `Request` 后立即拿 `CompletableFuture<AppResponse>` 并包成 `AsyncRpcResult`；同步只是在 `AbstractInvoker.waitForResultIfSync` 中 `get(timeout)` 阻塞等待，异步/Oneway 返回不同形态或直接不等待。`AbstractProxyInvoker` 也支持业务返回 `CompletableFuture` 或 `RpcContext` AsyncContext，再转为 `AppResponse`；因此超时、异常、取消、future 上下文都需要在整条链上保持（D9）。
**为什么默认用 Javassist 代理而不是 JDK 动态代理**：JDK 代理要求接口类加载器可见、每次反射调用经 `Method.invoke` 有装箱/数组/反射开销；Dubbo 在 `JavassistProxyFactory` 里用 `Proxy.getProxy(interfaces).newInstance(new InvokerInvocationHandler(invoker))` 生成字节码代理，`Wrapper.getWrapper` 生成按方法名/参数类型直接分发到 `doInvoke` 的包装类；两者都只是"入口壳"，业务语义仍在 Invoker 链上；若 Javassist 生成失败（类加载/字节码限制）自动回退 `jdkProxyFactory`，因此生产上看到 proxy 类型/日志不同不一定代表调用链不同，排查要认 `InvokerInvocationHandler`。**为什么用 `RpcInvocation` 作为调用上下文**：它是一次调用私有（非线程安全）的 `Invocation` 实现，携带 service/method/parameterTypes/arguments、attachments（字符串/对象两种，`RpcContext` 进入 `AbstractInvoker.prepareInvocation` 时合入 invoker/client attachments）、invoker、invokeMode、targetServiceUniqueName；Filter/Cluster/Router/LoadBalance 都只读/改这份 invocation（如超时、重试、标签、灰度、调用 ID），而不是修改业务代理；因此同一次调用里的各层看到同一份 `attachments`，跨线程/异步时需按框架方式透传。**URL 是贯穿这些层的配置总线**：`Cluster/Directory/LoadBalance/Router/Filter/Protocol` 的扩展选择与参数（`retries/timeout/loadbalance/cluster/weight/tag` 等）都从 URL 的方法参数/Consumer URL 读取，D2 会细讲；D1 只需记住"每一层都持有 URL，并从 URL 决定行为"。

6. **3.3.8 相比 2.7 的链路变化**：`DefaultFilterChainBuilder` + `ClusterFilter` / `InvocationInterceptor` 双层扩展替代/兼容旧的单一 `ProtocolFilterWrapper` 与 `ClusterInterceptor`；`RouterChain` 的 main/backup 双链和 `StateRouter`/`Router` 分工；`ServiceDiscoveryMigrationInvoker` 支持接口级 `RegistryDirectory` 与应用级 `ServiceDiscoveryRegistryDirectory` 迁移；`RpcDiagnostics` 在 Consumer/Provider/路由/LB/超时阶段打点；`DubboInvoker` 把 timeout 计算与 deadline 检查前移到发送前。读老版本源码时要按版本对号入座。

---

## 三、调用链上段：代理、引用与集群

![Dubbo 一次 RPC 调用完整链路配图](01-一次RPC完整旅程-figs/fig1-rpc-journey.png)

### 3.1 代理与引用组装：proxy 只是外壳

所有调用最终都落到 `Invoker` 这 5 个方法上（`getInterface/getUrl/isAvailable/invoke/destroy` 继承自 `Node`），接口只有 18 行但承载整条链：

```java
public interface Invoker<T> extends Node {

    /**
     * get service interface.
     *
     * @return service interface.
     */
    Class<T> getInterface();

    /**
     * invoke.
     *
     * @param invocation
     * @return result
     * @throws RpcException
     */
    Result invoke(Invocation invocation) throws RpcException;
}
```

`InvokerInvocationHandler`：`Object` 方法直接转给 `invoker`（toString/hashCode/equals/$destroy）；业务方法构造 `RpcInvocation(serviceModel, methodName, serviceName, protocolServiceKey, parameterTypes, args)`，并放入 `CONSUMER_MODEL/METHOD_MODEL`，最后 `InvocationUtil.invoke(invoker, rpcInvocation)`（设置 targetServiceUniqueName、consumerUrl、保存/恢复 `RpcContext`，`invoker.invoke(...).recreate()`）：

```java
    @Override
    public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
        if (method.getDeclaringClass() == Object.class) {
            return method.invoke(invoker, args);
        }
        String methodName = method.getName();
        Class<?>[] parameterTypes = method.getParameterTypes();
        if (parameterTypes.length == 0) {
            if ("toString".equals(methodName)) {
                return invoker.toString();
            } else if ("$destroy".equals(methodName)) {
                invoker.destroy();
                return null;
            } else if ("hashCode".equals(methodName)) {
                return invoker.hashCode();
            }
        } else if (parameterTypes.length == 1 && "equals".equals(methodName)) {
            return invoker.equals(args[0]);
        }
        RpcInvocation rpcInvocation = new RpcInvocation(
                serviceModel,
                method.getName(),
                invoker.getInterface().getName(),
                protocolServiceKey,
                method.getParameterTypes(),
                args);

        if (serviceModel instanceof ConsumerModel) {
            rpcInvocation.put(Constants.CONSUMER_MODEL, serviceModel);
            rpcInvocation.put(Constants.METHOD_MODEL, ((ConsumerModel) serviceModel).getMethodModel(method));
        }
        return InvocationUtil.invoke(invoker, rpcInvocation);
    }
```

`ReferenceConfig.init` 注册 ConsumerModel/serviceMetadata 后调 `createProxy`；`createProxy` 解析或从注册中心聚合 URL、`createInvoker()`、构造 protocol=`consumer` 的 consumerUrl 并 `proxyFactory.getProxy(invoker, generic)`。`createInvoker`：单 URL 直接 `protocolSPI.refer`，非 registry 且未设置 `unloadClusterRelated` 时用 `Cluster.getCluster(..., DEFAULT).join(StaticDirectory, true)`；多 URL 逐个 refer，有 registry 时用 `ZoneAwareCluster`（registry URL 参数 cluster 可覆盖）+ StaticDirectory，无 registry 时用 URL 指定 cluster（默认 failover）+ StaticDirectory；`protocolSPI` 是 `Protocol` 的自适应扩展，`proxyFactory` 是 `ProxyFactory` 自适应扩展（默认 Javassist）：

```java
    private void createInvoker() {
        if (urls.size() == 1) {
            URL curUrl = urls.get(0);
            invoker = protocolSPI.refer(interfaceClass, curUrl);
            // registry url, mesh-enable and unloadClusterRelated is true, not need Cluster.
            if (!UrlUtils.isRegistry(curUrl) && !curUrl.getParameter(UNLOAD_CLUSTER_RELATED, false)) {
                List<Invoker<?>> invokers = new ArrayList<>();
                invokers.add(invoker);
                invoker = Cluster.getCluster(getScopeModel(), Cluster.DEFAULT)
                        .join(new StaticDirectory(curUrl, invokers), true);
            }
        } else {
            List<Invoker<?>> invokers = new ArrayList<>();
            URL registryUrl = null;
            for (URL url : urls) {
                // For multi-registry scenarios, it is not checked whether each referInvoker is available.
                // Because this invoker may become available later.
                invokers.add(protocolSPI.refer(interfaceClass, url));

                if (UrlUtils.isRegistry(url)) {
                    // use last registry url
                    registryUrl = url;
                }
            }

            if (registryUrl != null) {
                // registry url is available
                // for multi-subscription scenario, use 'zone-aware' policy by default
                String cluster = registryUrl.getParameter(CLUSTER_KEY, ZoneAwareCluster.NAME);
                // The invoker wrap sequence would be: ZoneAwareClusterInvoker(StaticDirectory) ->
                // FailoverClusterInvoker
                // (RegistryDirectory, routing happens here) -> Invoker
                invoker = Cluster.getCluster(registryUrl.getScopeModel(), cluster, false)
                        .join(new StaticDirectory(registryUrl, invokers), false);
```

注册中心路径：`RegistryProtocol.doRefer` 构造 consumerUrl，按 group 逗号/`*` 选 `mergeable` cluster，否则取 URL 的 `cluster`（默认 failover），创建 `ServiceDiscoveryMigrationInvoker`（迁移期间兼容接口级地址与实例级服务发现），再经 `RegistryProtocolListener` 链拦截。`doCreateInvoker` 创建 `DynamicDirectory`（默认/迁移实现 `RegistryDirectory` 或 `ServiceDiscoveryRegistryDirectory`）、设置 registry/protocol、注册 consumer URL、`directory.buildRouterChain(urlToRegistry)`、`directory.subscribe(...)`，最后 `cluster.join(directory, true)`：

```java
    public <T> ClusterInvoker<T> getServiceDiscoveryInvoker(
            Cluster cluster, Registry registry, Class<T> type, URL url) {
        DynamicDirectory<T> directory = new ServiceDiscoveryRegistryDirectory<>(type, url);
        return doCreateInvoker(directory, cluster, registry, type);
    }

    public <T> ClusterInvoker<T> getInvoker(Cluster cluster, Registry registry, Class<T> type, URL url) {
        // FIXME, this method is currently not used, create the right registry before enable.
        DynamicDirectory<T> directory = new RegistryDirectory<>(type, url);
        return doCreateInvoker(directory, cluster, registry, type);
    }

    protected <T> ClusterInvoker<T> doCreateInvoker(
            DynamicDirectory<T> directory, Cluster cluster, Registry registry, Class<T> type) {
        directory.setRegistry(registry);
        directory.setProtocol(protocol);
        // all attributes of REFER_KEY
        Map<String, String> parameters =
                new HashMap<>(directory.getConsumerUrl().getParameters());
        URL urlToRegistry = new ServiceConfigURL(
                parameters.get(PROTOCOL_KEY) == null ? CONSUMER : parameters.get(PROTOCOL_KEY),
                parameters.remove(REGISTER_IP_KEY),
                0,
                getPath(parameters, type),
                parameters);
        urlToRegistry = urlToRegistry.setScopeModel(directory.getConsumerUrl().getScopeModel());
        urlToRegistry = urlToRegistry.setServiceModel(directory.getConsumerUrl().getServiceModel());
        if (directory.isShouldRegister()) {
            directory.setRegisteredConsumerUrl(urlToRegistry);
            registry.register(directory.getRegisteredConsumerUrl());
        }
        directory.buildRouterChain(urlToRegistry);
        directory.subscribe(toSubscribeUrl(urlToRegistry));

        return (ClusterInvoker<T>) cluster.join(directory, true);
    }
```

`RegistryDirectory.toInvokers` 在收到地址变更时对每个 provider URL：合并 consumer 参数（`mergeUrl`）、按消费者/提供者可用协议选 `effectiveProtocol`、查旧 map 复用或 `protocol.refer(serviceType, url)` 新建 Invoker；`refreshInvoker` 还处理空地址保护（`EMPTY_PROTOCOL` 禁访；无 `EMPTY` 且缓存非空时回退 `cachedInvokerUrls`）、去重、多 group 合并、`refreshRouter` 预路由、销毁不用 Invoker：

```java
            URL url = mergeUrl(providerUrl);
            // get the effective protocol that this consumer should consume based on consumer side protocol
            // configuration and available protocols in address pool.
            String effectiveProtocol = getEffectiveProtocol(queryProtocols, url);
            if (!effectiveProtocol.equals(url.getProtocol())) {
                url = url.setProtocol(effectiveProtocol);
            }

            // Cache key is url that does not merge with consumer side parameters,
            // regardless of how the consumer combines parameters,
            // if the server url changes, then refer again
            Invoker<T> invoker = oldUrlInvokerMap == null ? null : oldUrlInvokerMap.remove(url);
            if (invoker == null) { // Not in the cache, refer again
                try {
                    boolean enabled = true;
                    if (url.hasParameter(DISABLED_KEY)) {
                        enabled = !url.getParameter(DISABLED_KEY, false);
                    } else {
                        enabled = url.getParameter(ENABLED_KEY, true);
                    }
                    if (enabled) {
                        invoker = protocol.refer(serviceType, url);
                    }
```

`DynamicDirectory.doList` 是所有动态目录的公共路由出口：`forbidden && shouldFailFast` 抛 FORBIDDEN；`multiGroup` 直接返回已合并的 invokers；否则调用 `singleRouterChain.route(getConsumerUrl(), invokers, invocation)`，路由异常/冲突记录并返回空集合（`RoutingConflictException` 直接抛为治理拒绝）：

```java
    @Override
    public List<Invoker<T>> doList(
            SingleRouterChain<T> singleRouterChain, BitList<Invoker<T>> invokers, Invocation invocation) {
        if (forbidden && shouldFailFast) {
            // 1. No service provider 2. Service providers are disabled
            throw new RpcException(
                    RpcException.FORBIDDEN_EXCEPTION,
                    "No provider available from registry " + this
                            + " for service " + getConsumerUrl().getServiceKey() + " on consumer "
                            + NetUtils.getLocalHost()
                            + " use dubbo version " + Version.getVersion()
                            + ", please check status of providers(disabled, not registered or in blocklist).");
        }

        if (multiGroup) {
            return this.getInvokers();
        }

        try {
            // Get invokers from cache, only runtime routers will be executed.
            List<Invoker<T>> result = singleRouterChain.route(getConsumerUrl(), invokers, invocation);
            return result == null ? BitList.emptyList() : result;
        } catch (RoutingConflictException conflict) {
            // Governance rejection is terminal, not a temporarily empty endpoint set.
            throw conflict;
        } catch (Throwable t) {
            // 2-1 - Failed to execute routing.
            logger.error(
                    CLUSTER_FAILED_SITE_SELECTION,
                    "",
                    "",
                    "Failed to execute router: " + getUrl() + ", cause: " + t.getMessage(),
                    t);

            return BitList.emptyList();
        }
    }
```

### 3.2 集群：Directory 路由 → LoadBalance → Failover

`SingleRouterChain.simpleRoute`：先走 `headStateRouter.route`（`StateRouter` 链，运行期状态/应用级路由），若为空且 `shouldFailFast || routers.isEmpty()` 直接返回空；非空则 clone 成普通 list，按顺序调用每个 `Router.route(..., false)`（`RouterResult` 带 `needContinueRoute`，遇到空且 `shouldFailFast` 立即返回，`!needContinueRoute` 停止后续路由），`RouterChain` 的双链切换保证在地址刷新期间 `availableInvokers` 来自旧集合时继续使用 backup 链：

```java
    public List<Invoker<T>> simpleRoute(URL url, BitList<Invoker<T>> availableInvokers, Invocation invocation) {
        List<Router> currentRouters = routers;
        if (hasPreRoutingRouter(currentRouters)) {
            return routeWithPreSelection(url, availableInvokers, invocation, currentRouters, null);
        }
        BitList<Invoker<T>> resultInvokers = availableInvokers.clone();

        // 1. route state router
        resultInvokers = headStateRouter.route(resultInvokers, url, invocation, false, null);
        if (resultInvokers.isEmpty() && (shouldFailFast || routers.isEmpty())) {
            printRouterSnapshot(url, availableInvokers, invocation);
            return BitList.emptyList();
        }

        if (routers.isEmpty()) {
            return resultInvokers;
        }
        List<Invoker<T>> commonRouterResult = resultInvokers.cloneToArrayList();
        // 2. route common router
        for (Router router : routers) {
            // Copy resultInvokers to a arrayList. BitList not support
            int inputSize = commonRouterResult.size();
            RouterResult<Invoker<T>> routeResult = router.route(commonRouterResult, url, invocation, false);
            commonRouterResult = routeResult.getResult();
            RpcDiagnostics.route(
                    invocation,
                    router.getClass().getSimpleName(),
                    inputSize,
                    commonRouterResult.size(),
                    router.isForce(),
                    router.isRuntime());
            if (CollectionUtils.isEmpty(commonRouterResult) && shouldFailFast) {
                printRouterSnapshot(url, availableInvokers, invocation);
                return BitList.emptyList();
            }

            // stop continue routing
            if (!routeResult.isNeedContinueRoute()) {
                return commonRouterResult;
            }
```

Cluster 的 `join(directory, buildFilterChain)`：`buildFilterChain=true` 时 `ClusterFilterInvoker`/`InvocationInterceptorInvoker` 包住 `doJoin` 返回的 ClusterInvoker（`ClusterFilter` 激活 key=`REFERENCE_FILTER_KEY`、group=consumer；若兼容开关 `cluster.interceptor.compatible` 为 true 还会套旧 `ClusterInterceptor` 链）；`MockClusterWrapper` 把任意 Cluster 包成 MockClusterInvoker（mock 逻辑在最外或按配置触发）；`Cluster.DEFAULT=failover`：

```java
    private <T> Invoker<T> buildClusterInterceptors(AbstractClusterInvoker<T> clusterInvoker) {
        AbstractClusterInvoker<T> last = buildInterceptorInvoker(new ClusterFilterInvoker<>(clusterInvoker));

        if (Boolean.parseBoolean(ConfigurationUtils.getProperty(
                clusterInvoker.getDirectory().getConsumerUrl().getScopeModel(),
                CLUSTER_INTERCEPTOR_COMPATIBLE_KEY,
                "false"))) {
            return build27xCompatibleClusterInterceptors(clusterInvoker, last);
        }
        return last;
    }

    @Override
    public <T> Invoker<T> join(Directory<T> directory, boolean buildFilterChain) throws RpcException {
        if (buildFilterChain) {
            return buildClusterInterceptors(doJoin(directory));
        } else {
            return doJoin(directory);
        }
```

`AbstractClusterInvoker.invoke` 的固定顺序：检查 destroyed → `list(invocation)` → `checkInvokers`（空则 `NO_INVOKER_AVAILABLE_AFTER_FILTER`）→ `initLoadBalance`（从 `invokers[0]` 的 URL 方法参数 `loadbalance` 取，缺省 `DEFAULT_LOADBALANCE=random`；无候选时也取默认）→ `attachInvocationIdIfAsync` → `doInvoke(invocation, invokers, loadbalance)`；`RpcDiagnostics` 包住 start/whenComplete；`InvocationProfilerUtils` 标记路由/集群阶段：

```java
    @Override
    public Result invoke(final Invocation invocation) throws RpcException {
        RpcDiagnostics.Call diagnosticCall = RpcDiagnostics.start(getUrl(), invocation, "consumer");
        try {
            checkWhetherDestroyed();

            // binding attachments into invocation.
            //        Map<String, Object> contextAttachments = RpcContext.getClientAttachment().getObjectAttachments();
            //        if (contextAttachments != null && contextAttachments.size() != 0) {
            //            ((RpcInvocation) invocation).addObjectAttachmentsIfAbsent(contextAttachments);
            //        }

            InvocationProfilerUtils.enterDetailProfiler(invocation, () -> "Router route.");
            List<Invoker<T>> invokers = list(invocation);
            InvocationProfilerUtils.releaseDetailProfiler(invocation);

            checkInvokers(invokers, invocation);

            LoadBalance loadbalance = initLoadBalance(invokers, invocation);
            RpcUtils.attachInvocationIdIfAsync(getUrl(), invocation);

            InvocationProfilerUtils.enterDetailProfiler(
                    invocation, () -> "Cluster " + this.getClass().getName() + " invoke.");
            try {
                Result result = doInvoke(invocation, invokers, loadbalance);
```

```java
                if (diagnosticCall != null) {
                    RpcDiagnostics.whenComplete(
                            result,
                            (response, error) -> diagnosticCall.complete(
                                    error != null ? error : response == null ? null : response.getException()));
                }
                return result;
            } finally {
                InvocationProfilerUtils.releaseDetailProfiler(invocation);
            }
        } catch (RuntimeException | Error error) {
            if (diagnosticCall != null) {
                diagnosticCall.complete(error);
            }
            throw error;
        }
    }
```

`invokeWithContext` 在调用真实 provider Invoker 前设置 `RpcContext`（invoker/consumerUrl）、`setRemote` 写 `remoteAddress/remoteApplicationName` 并 `invocation.addInvokedInvoker(invoker)`，调用 `invoker.invoke(invocation)`，finally 恢复 context；这意味着 Consumer Filter/协议层看到的 `RpcContext.getServiceContext().getInvoker()` 是本次选中的 provider Invoker，而不是 ClusterInvoker：

```java
    protected Result invokeWithContext(Invoker<T> invoker, Invocation invocation) {
        RpcDiagnostics.Attempt diagnosticAttempt = RpcDiagnostics.beginAttempt(invoker.getUrl(), invocation);
        Invoker<T> originInvoker = setContext(invoker);
        Result result;
        try {
            if (ProfilerSwitch.isEnableSimpleProfiler()) {
                InvocationProfilerUtils.enterProfiler(
                        invocation,
                        "Invoker invoke. Target Address: " + invoker.getUrl().getAddress());
            }
            setRemote(invoker, invocation);
            result = invoker.invoke(invocation);
            if (diagnosticAttempt != null) {
                RpcDiagnostics.whenComplete(
                        result,
                        (response, error) -> diagnosticAttempt.complete(
                                error != null ? error : response == null ? null : response.getException()));
            }
        } catch (RuntimeException | Error error) {
            if (diagnosticAttempt != null) {
                diagnosticAttempt.complete(error);
            }
            throw error;
        } finally {
            clearContext(originInvoker);
            InvocationProfilerUtils.releaseSimpleProfiler(invocation);
        }
        return result;
```

`initLoadBalance`：优先从候选第一个 Invoker 的 URL 取方法级 `loadbalance` 参数（调用扩展加载器），候选为空时也加载默认 `random`；`loadbalance` 也可以来自 `@Adaptive("loadbalance")` 的 URL 参数（D3/D6）：

```java
    protected LoadBalance initLoadBalance(List<Invoker<T>> invokers, Invocation invocation) {
        ApplicationModel applicationModel = ScopeModelUtil.getApplicationModel(invocation.getModuleModel());
        if (CollectionUtils.isNotEmpty(invokers)) {
            return applicationModel
                    .getExtensionLoader(LoadBalance.class)
                    .getExtension(invokers.get(0)
                            .getUrl()
                            .getMethodParameter(
                                    RpcUtils.getMethodName(invocation), LOADBALANCE_KEY, DEFAULT_LOADBALANCE));
        } else {
            return applicationModel.getExtensionLoader(LoadBalance.class).getExtension(DEFAULT_LOADBALANCE);
        }
    }
```

`FailoverClusterInvoker.doInvoke`：`calculateInvokeTimes(methodName)` = URL 方法参数 `retries`（默认 2）+ 1，且 `RpcContext.getClientAttachment()` 里的 `RETRIES_KEY` 可覆盖（覆盖后移除）；每次 `i>0` 都重新 `list(invocation)` 并 `checkInvokers`；`select(loadbalance, invocation, copyInvokers, invoked)` 选一个；`invoked.add` 并写入 `RpcContext.setInvokers`；`invokeWithContext` 调用成功直接返回，业务异常（`e.isBiz()`）直接抛，否则记录最后一个异常继续（重试循环和错误汇总）：

```java
    @SuppressWarnings({"unchecked", "rawtypes"})
    public Result doInvoke(Invocation invocation, final List<Invoker<T>> invokers, LoadBalance loadbalance)
            throws RpcException {
        List<Invoker<T>> copyInvokers = invokers;
        String methodName = RpcUtils.getMethodName(invocation);
        int len = calculateInvokeTimes(methodName);
        // retry loop.
        RpcException le = null; // last exception.
        List<Invoker<T>> invoked = new ArrayList<>(copyInvokers.size()); // invoked invokers.
        Set<String> providers = new HashSet<>(len);
        for (int i = 0; i < len; i++) {
            // Reselect before retry to avoid a change of candidate `invokers`.
            // NOTE: if `invokers` changed, then `invoked` also lose accuracy.
            if (i > 0) {
                checkWhetherDestroyed();
                copyInvokers = list(invocation);
                // check again
                checkInvokers(copyInvokers, invocation);
            }
            Invoker<T> invoker = select(loadbalance, invocation, copyInvokers, invoked);
            invoked.add(invoker);
            RpcContext.getServiceContext().setInvokers((List) invoked);
            boolean success = false;
            try {
```

```java
            } catch (RpcException e) {
                if (e.isBiz()) { // biz exception.
                    throw e;
                }
                le = e;
            } catch (Throwable e) {
                le = new RpcException(e.getMessage(), e);
            } finally {
                if (!success) {
                    providers.add(invoker.getUrl().getAddress());
                }
            }
        }
        throw new RpcException(
                le.getCode(),
                "Failed to invoke the method "
                        + methodName + " in the service " + getInterface().getName()
                        + ". Tried " + len + " times of the providers " + providers
                        + " (" + providers.size() + "/" + copyInvokers.size()
                        + ") from the registry " + directory.getUrl().getAddress()
                        + " on the consumer " + NetUtils.getLocalHost() + " using the dubbo version "
                        + Version.getVersion() + ". Last error is: "
                        + le.getMessage(),
                le.getCause() != null ? le.getCause() : le);
    }
```

`AbstractClusterInvoker.select` 与 `doSelect` 的补充机制（D5 展开）：`sticky`（默认 false）为 true 且 `stickyInvoker` 可用且不在 `selected` 时直接复用；否则调用 `LoadBalance.select`，若选中的在 `selected` 或 `availableCheck=true` 且不可用，则 `reselect()`（最多 `reselectCount`，默认 10，优先未在 selected 的可用 Invoker），仍无则 `invokers.get((index+1)%size)`；`availablecheck=false` 可关闭可用性筛选。`AbstractLoadBalance.select` 只有 0/1/多三种：空返回 null、单个直接返回、多个走具体策略（Random/RoundRobin/LeastActive/ConsistentHash/ShortestResponse/Adaptive，D6）：

```java
    public <T> Invoker<T> select(List<Invoker<T>> invokers, URL url, Invocation invocation) {
        if (CollectionUtils.isEmpty(invokers)) {
            return null;
        }
        if (invokers.size() == 1) {
            return invokers.get(0);
        }
        return doSelect(invokers, url, invocation);
    }

    protected abstract <T> Invoker<T> doSelect(List<Invoker<T>> invokers, URL url, Invocation invocation);
```

## 四、调用链下段：Filter、协议与 Provider

### 4.1 Protocol Filter 与协议层：从 Invoker 到 DubboInvoker

`ProtocolFilterWrapper` 是 `Protocol` 的 `@Activate(order=100)` SPI 包装器：`export` 对非 registry URL 用 `FilterChainBuilder` 按 `SERVICE_FILTER_KEY`/`PROVIDER` 包 provider Invoker；`refer` 对非 registry URL 按 `REFERENCE_FILTER_KEY`/`CONSUMER` 包 consumer Invoker；registry URL 直接透传（Filter 在 `RegistryDirectory.toInvokers` 对 provider URL 调 `protocol.refer` 时建立）；`FilterChainBuilder` 默认 `DefaultFilterChainBuilder`，按 URL 的 ModuleModel 激活 Filter 并按 `ActivateComparator` 排序：

```java
    public <T> Exporter<T> export(Invoker<T> invoker) throws RpcException {
        if (UrlUtils.isRegistry(invoker.getUrl())) {
            return protocol.export(invoker);
        }
        FilterChainBuilder builder = getFilterChainBuilder(invoker.getUrl());
        return protocol.export(builder.buildInvokerChain(invoker, SERVICE_FILTER_KEY, CommonConstants.PROVIDER));
    }

    private <T> FilterChainBuilder getFilterChainBuilder(URL url) {
        return ScopeModelUtil.getExtensionLoader(FilterChainBuilder.class, url.getScopeModel())
                .getDefaultExtension();
    }

    @Override
    public <T> Invoker<T> refer(Class<T> type, URL url) throws RpcException {
        if (UrlUtils.isRegistry(url)) {
            return protocol.refer(type, url);
        }
        FilterChainBuilder builder = getFilterChainBuilder(url);
        return builder.buildInvokerChain(protocol.refer(type, url), REFERENCE_FILTER_KEY, CommonConstants.CONSUMER);
    }
```

`DefaultFilterChainBuilder.buildInvokerChain`：从 Filter SPI 取 `getActivateExtension(url, key, group)`（支持 URL 中 `-filter` 等参数禁用/启用，D3）；若为空返回 `DiagnosticInvoker`，否则**倒序**把 filter 包成 `CopyOfFilterChainNode`（原 Invoker 作为 next），最外层 `CallbackRegistrationInvoker` 包 `DiagnosticInvoker`；`buildClusterInvokerChain` 同样为 `ClusterFilter` 建链，`buildInterceptor...` 在 `AbstractCluster` 里建 `ClusterInterceptor` 链；这解释了为什么加 Filter 后调用栈是"最后激活的运行在最外/最内"（注意倒序构造导致先激活的 filter 在链头先执行）：

```java
    public <T> Invoker<T> buildInvokerChain(final Invoker<T> originalInvoker, String key, String group) {
        Invoker<T> last = originalInvoker;
        URL url = originalInvoker.getUrl();
        List<ModuleModel> moduleModels = getModuleModelsFromUrl(url);
        List<Filter> filters;
        if (moduleModels != null && moduleModels.size() == 1) {
            filters = ScopeModelUtil.getExtensionLoader(Filter.class, moduleModels.get(0))
                    .getActivateExtension(url, key, group);
        } else if (moduleModels != null && moduleModels.size() > 1) {
            filters = new ArrayList<>();
            List<ExtensionDirector> directors = new ArrayList<>();
            for (ModuleModel moduleModel : moduleModels) {
                List<Filter> tempFilters = ScopeModelUtil.getExtensionLoader(Filter.class, moduleModel)
                        .getActivateExtension(url, key, group);
                filters.addAll(tempFilters);
                directors.add(moduleModel.getExtensionDirector());
            }
            filters = sortingAndDeduplication(filters, directors);

        } else {
            filters = ScopeModelUtil.getExtensionLoader(Filter.class, null).getActivateExtension(url, key, group);
        }

        if (!CollectionUtils.isEmpty(filters)) {
            for (int i = filters.size() - 1; i >= 0; i--) {
                final Filter filter = filters.get(i);
                final Invoker<T> next = last;
                last = new CopyOfFilterChainNode<>(originalInvoker, next, filter);
            }
            return new CallbackRegistrationInvoker<>(new DiagnosticInvoker<>(last, group), filters);
        }

        return new DiagnosticInvoker<>(last, group);
```

经过 consumer filter 链后进入协议层：`AbstractInvoker.invoke` 先 `prepareInvocation`（`inv.setInvoker(this)`、合并 invoker attachments 与 `RpcContext.getClientAttachment()` 的 objectAttachments、`RpcUtils.getInvokeMode(url,inv)`、`attachInvocationIdIfAsync`、`attachInvocationSerializationId`），再 `doInvokeAndReturn`（`doInvoke` 异常时按 biz/非 biz 分类包装成失败 `AsyncRpcResult`），只有 `InvokeMode.SYNC` 才 `waitForResultIfSync` 按 invocation 中 `timeout` 附件的毫秒值（缺省 `Integer.MAX_VALUE`，若存在 `TimeoutCountDown.CALL_ATTRIBUTE` 则由 transport/cluster 控制 deadline，避免二次等待掩盖 DEADLINE_EXCEEDED）调用 `asyncResult.get(timeout, MILLISECONDS)`；异步立即返回：

```java
    public Result invoke(Invocation inv) throws RpcException {
        // if invoker is destroyed due to address refresh from registry, let's allow the current invoke to proceed
        if (isDestroyed()) {
            logger.warn(
                    PROTOCOL_FAILED_REQUEST,
                    "",
                    "",
                    "Invoker for service " + this + " on consumer " + NetUtils.getLocalHost() + " is destroyed, "
                            + ", dubbo version is " + Version.getVersion()
                            + ", this invoker should not be used any longer");
        }

        RpcInvocation invocation = (RpcInvocation) inv;

        // prepare rpc invocation
        prepareInvocation(invocation);

        // do invoke rpc invocation and return async result
        AsyncRpcResult asyncResult = doInvokeAndReturn(invocation);

        // wait rpc result if sync
        waitForResultIfSync(asyncResult, invocation);

        return asyncResult;
```

`DubboInvoker.doInvoke`：设置 `PATH_KEY/VERSION_KEY`；`clientsProvider.getClients()` 单连接直接取，多连接用 `AtomicPositiveInteger.getAndIncrement() % size` 轮询；`RpcUtils.calculateTimeout` 计算本次 timeout 并记录来源；≤0 返回失败 `AsyncRpcResult`（`TIMEOUT_TERMINATE`），否则写 `TIMEOUT_KEY` 到 invocation attachment、构造 `Request`（id、data=`RpcInvocation`、payload、version），`twoWay=true` 后 `currentClient.request(request, timeout, executor).thenApply(AppResponse.class::cast)` 得到 `CompletableFuture<AppResponse>`，包装 `AsyncRpcResult` 并设置 callback executor（Oneway 走 `send` 立即返回）：

```java
    @Override
    protected Result doInvoke(final Invocation invocation) throws Throwable {
        RpcInvocation inv = (RpcInvocation) invocation;
        final String methodName = RpcUtils.getMethodName(invocation);
        inv.setAttachment(PATH_KEY, getUrl().getPath());
        inv.setAttachment(VERSION_KEY, version);

        ExchangeClient currentClient;
        List<? extends ExchangeClient> exchangeClients = clientsProvider.getClients();
        if (exchangeClients.size() == 1) {
            currentClient = exchangeClients.get(0);
        } else {
            currentClient = exchangeClients.get(index.getAndIncrement() % exchangeClients.size());
        }
        RpcContext.getServiceContext().setLocalAddress(currentClient.getLocalAddress());
        try {
            boolean isOneway = RpcUtils.isOneway(getUrl(), invocation);

            String timeoutSource = RpcUtils.timeoutSource(getUrl(), invocation, methodName);
            int timeout = RpcUtils.calculateTimeout(getUrl(), invocation, methodName, DEFAULT_TIMEOUT);
            RpcDiagnostics.stage(
                    invocation,
                    "deadline.resolve",
                    timeout <= 0 ? "failure" : "success",
                    timeout <= 0 ? "TIMEOUT" : "",
                    RpcDiagnostics.fields("timeoutMillis", timeout, "timeoutSource", timeoutSource));
            if (timeout <= 0) {
                return AsyncRpcResult.newDefaultAsyncResult(
                        new RpcException(
                                RpcException.TIMEOUT_TERMINATE,
                                "No time left for making the following call: " + invocation.getServiceName() + "."
                                        + RpcUtils.getMethodName(invocation) + ", terminate directly."),
                        invocation);
            }

            invocation.setAttachment(TIMEOUT_KEY, String.valueOf(timeout));
```

```java
            if (payload != null) {
                request.setPayload(payload);
            }
            request.setData(inv);
            request.setVersion(Version.getProtocolVersion());

            if (isOneway) {
                boolean isSent = getUrl().getMethodParameter(methodName, Constants.SENT_KEY, false);
                request.setTwoWay(false);
                currentClient.send(request, isSent);
                return AsyncRpcResult.newDefaultAsyncResult(invocation);
            } else {
                request.setTwoWay(true);
                ExecutorService executor = getCallbackExecutor(getUrl(), inv);
                CompletableFuture<AppResponse> appResponseFuture =
                        currentClient.request(request, timeout, executor).thenApply(AppResponse.class::cast);
                // save for 2.6.x compatibility, for example, TraceFilter in Zipkin uses com.alibaba.xxx.FutureAdapter
                if (setFutureWhenSync || ((RpcInvocation) invocation).getInvokeMode() != InvokeMode.SYNC) {
                    FutureContext.getContext().setCompatibleFuture(appResponseFuture);
                }
                AsyncRpcResult result = new AsyncRpcResult(appResponseFuture, inv);
                result.setExecutor(executor);
                return result;
            }
```

### 4.2 网络对端与 Provider 业务调用

`HeaderExchangeHandler.handleRequest`：收到 Request 创建同 id/version 的 Response；若 `req.isBroken()`（解码失败）返回 `BAD_REQUEST`；否则调用 `ExchangeHandler.reply`（`DubboProtocol` 的 `requestHandler`），`future.whenComplete` 成功填 `Response.OK` + 结果、失败填 `SERVICE_ERROR` + 异常信息，再 `channel.send(res)`；入站 `received` 对 twoWay Request 调 `handleRequest`，Response 调 `handleResponse` → `DefaultFuture.received(channel,response)` 唤醒等待的 future：

```java
    void handleRequest(final ExchangeChannel channel, Request req) throws RemotingException {
        Response res = new Response(req.getId(), req.getVersion());
        res.setDiagnosticSpan(req.getDiagnosticSpan());
        if (req.isBroken()) {
            Object data = req.getData();

            String msg;
            if (data == null) {
                msg = null;
            } else if (data instanceof Throwable) {
                msg = StringUtils.toString((Throwable) data);
            } else {
                msg = data.toString();
            }
            res.setErrorMessage("Fail to decode request due to: " + msg);
            res.setStatus(Response.BAD_REQUEST);

            channel.send(res);
            return;
        }
        // find handler by message class.
        Object msg = req.getData();
        try {
            CompletionStage<Object> future = handler.reply(channel, msg);
            future.whenComplete((appResult, t) -> {
                try {
                    if (t == null) {
                        res.setStatus(Response.OK);
                        res.setResult(appResult);
                    } else {
                        res.setStatus(Response.SERVICE_ERROR);
                        res.setErrorMessage(StringUtils.toString(t));
                    }
                    res.setDiagnosticSpan(req.getDiagnosticSpan());
                    channel.send(res);
```

`DubboProtocol` 构造的 `requestHandler`：收到非 `Invocation` 抛 RemotingException；`invoker = inv.getInvoker()!=null ? inv.getInvoker() : getInvoker(channel, inv)`；若服务有 ServiceModel 则切换 TCCL；若为回调服务校验方法是否在 `methods` 中（不匹配 warn 并返回 null）；设置 `RpcContext.remoteAddress`，调 `invoker.invoke(inv)` 返回 `result.thenApply(Function.identity())`。`getInvoker` 从 `PATH_KEY` 取 path，stub event 时 port=0，回调时拼 callback service key，按 `serviceKey(port, path, version, group)` 从 `exporterMap` 取 `DubboExporter` 并返回其 Invoker；找不到抛 RemotingException（含 serviceKey 与 exporterMap keys，便于排查版本/分组/端口不匹配）：

```java
                Invocation inv = (Invocation) message;
                Invoker<?> invoker = inv.getInvoker() == null ? getInvoker(channel, inv) : inv.getInvoker();
                // switch TCCL
                if (invoker.getUrl().getServiceModel() != null) {
                    Thread.currentThread()
                            .setContextClassLoader(
                                    invoker.getUrl().getServiceModel().getClassLoader());
                }
                // need to consider backward-compatibility if it's a callback
                if (Boolean.TRUE.toString().equals(inv.getObjectAttachmentWithoutConvert(IS_CALLBACK_SERVICE_INVOKE))) {
                    String methodsStr = invoker.getUrl().getParameters().get("methods");
                    boolean hasMethod = false;
                    if (methodsStr == null || !methodsStr.contains(",")) {
                        hasMethod = inv.getMethodName().equals(methodsStr);
                    } else {
                        String[] methods = methodsStr.split(",");
                        for (String method : methods) {
                            if (inv.getMethodName().equals(method)) {
                                hasMethod = true;
                                break;
                            }
                        }
                    }
                    if (!hasMethod) {
                        logger.warn(
                                PROTOCOL_FAILED_REFER_INVOKER,
                                "",
                                "",
                                new IllegalStateException("The methodName " + inv.getMethodName()
                                                + " not found in callback service interface ,invoke will be ignored."
                                                + " please update the api interface. url is:"
                                                + invoker.getUrl())
                                        + " ,invocation is :" + inv);
                        return null;
                    }
                }
                RpcContext.getServiceContext().setRemoteAddress(channel.getRemoteAddress());
                Result result = invoker.invoke(inv);
                return result.thenApply(Function.identity());
            }
```

Provider 侧最内层 `AbstractProxyInvoker.invoke`：`doInvoke(proxy, methodName, parameterTypes, arguments)`（Javassist 生成的 Wrapper 调用业务实现）→ `wrapWithFuture` 兼容返回 `CompletableFuture` 或 RpcContext AsyncContext → `future.handle` 构造 `AppResponse`（异常转 `result.setException`，成功 setValue）→ `new AsyncRpcResult(appResponseFuture, invocation)`；`InvocationTargetException` 包装为异常 Result，业务成功/失败均在 `AppResponse` 中；这就是 Provider Filter 链底部真正执行业务方法的地方：

```java
            Object value = doInvoke(
                    proxy, invocation.getMethodName(), invocation.getParameterTypes(), invocation.getArguments());

            CompletableFuture<Object> future = wrapWithFuture(value, invocation);
            CompletableFuture<AppResponse> appResponseFuture = future.handle((obj, t) -> {
                RpcDiagnostics.stage(
                        invocation,
                        "provider.business.complete",
                        t == null ? "success" : "failure",
                        t == null ? "" : "BUSINESS",
                        RpcDiagnostics.fields());
                AppResponse result = new AppResponse(invocation);
                if (t != null) {
                    if (t instanceof CompletionException) {
                        result.setException(t.getCause());
                    } else {
                        result.setException(t);
                    }
                } else {
                    result.setValue(obj);
                }
                return result;
            });
            return new AsyncRpcResult(appResponseFuture, invocation);
```

**Provider 侧导出与 Filter 链从哪里来**：`ServiceConfig.export` 通过 `ProxyFactory.getInvoker(proxy, interfaceClass, url)` 得到 `AbstractProxyInvoker`（Javassist 实现，或 JDK 实现），再 `protocol.export(invoker)`；自适应 Protocol 经 `ProtocolFilterWrapper.export` 在非 registry URL 上按 `SERVICE_FILTER_KEY`/`provider` 建 provider Filter 链，然后 `RegistryProtocol.export` 做本地导出：`doLocalExport` 把 `InvokerDelegate(originInvoker, providerUrl)` 交给 `protocol.export` → `DubboProtocol.export` 生成 `DubboExporter(invoker, key, exporterMap)`、`openServer` 绑定/复用 Server（`Exchangers.bind(url, requestHandler)`）；`DubboProtocol` 的 `exporterMap` 以 `serviceKey(port,path,version,group)` 保存 exporter，客户端请求到达后 `getInvoker` 正是用同一套 key 反查 provider Invoker。`Triple` 协议同样走 `Protocol/Invoker/Filter` 抽象（请求编解码、HTTP/2 或 gRPC 语义换到协议实现）；`Injvm` 协议在本地暴露/引用时返回本地 Invoker，不经网络；这说明"从 proxy 到业务方法"的链在协议层是可插拔的，抓问题时要先确认 protocol 是 `dubbo`、`tri` 还是 `injvm`。**为什么返回路径还要过 Result**：Provider 的 `AbstractProxyInvoker` 把业务返回值/异常包进 `AppResponse` 再进 `AsyncRpcResult`，`HeaderExchangeHandler` 把结果写进 `Response.result`；客户端 `DubboInvoker` 拿到 `AppResponse` 后转 `AsyncRpcResult`，同步/异步统一由 `Result.recreate()` 还原——业务异常不会在 Provider Filter 链里被误判为网络异常（`AbstractProxyInvoker` 把 `InvocationTargetException`/Throwable 放入 AppResponse），而协议/网络异常在客户端由 `DubboInvoker`/`AbstractInvoker` 分类成 `RpcException` 的 NETWORK/TIMEOUT/SERIALIZATION；这就是 D1 要强调的"业务失败 vs 调用失败"边界（D9 会继续展开超时与重试的交互）。

---

## 五、一次调用逐段走读（时间线）

1. **代理**：业务调用 `orderService.create(req)` → Javassist/JDK 代理拦截 → `InvokerInvocationHandler.invoke` 生成 `RpcInvocation`（methodName/serviceName/protocolServiceKey/paramTypes/args）→ `InvocationUtil.invoke` 保存 `RpcContext`、设置 targetServiceUniqueName 与 consumerUrl → `invoker.invoke(rpcInvocation).recreate()`。
2. **Cluster 前置**：`ClusterFilterInvoker`/`InvocationInterceptorInvoker`（若启用）先执行；进入 `FailoverClusterInvoker`（或其它 ClusterInvoker）→ `AbstractClusterInvoker.invoke`：checkDestroyed → `list(invocation)` → checkInvokers → `initLoadBalance` → `doInvoke`。
3. **Directory/Router**：`DynamicDirectory.doList` → `AbstractDirectory.list`（拿 routerChain 读锁/刷新读锁、克隆 validInvokers、构造 `SingleRouterChain`）→ `SingleRouterChain.simpleRoute`（StateRouter → 排序 Router，短路/needContinueRoute）→ 返回路由后的候选列表；空列表在 `checkInvokers` 抛 `NO_INVOKER_AVAILABLE_AFTER_FILTER`。
4. **LoadBalance & Failover**：`FailoverClusterInvoker` 计算尝试次数 `retries+1`；`AbstractClusterInvoker.select`（sticky 检查 → doSelect → LB.select → selected/不可用则 reselect）选出 provider Invoker；`invoked.add`；`invokeWithContext` 设 RpcContext/remote 信息并调用 provider Invoker。
5. **Consumer Filter & Protocol**：provider Invoker 外层 `FilterChainBuilder` consumer 链（`DefaultFilterChainBuilder` 生成）逐层执行；进入 `AbstractInvoker.invoke` prepare + doInvoke；`DubboInvoker` 选 ExchangeClient、算 timeout、造 Request、`currentClient.request` 拿到 `CompletableFuture<AppResponse>` 并包成 `AsyncRpcResult`；发送期间记录 `RpcDiagnostics` attempt/stage。
6. **网络/服务端**：Exchange/Netty 收包 → `HeaderExchangeHandler.received`（Request twoWay → handleRequest）→ `ExchangeHandler.reply` → `DubboProtocol` requestHandler 找 provider Invoker → provider Filter 链 → `AbstractProxyInvoker.invoke` → Javassist `Wrapper.invokeMethod` 调业务对象；业务返回/异常/AsyncContext/CompletableFuture → `AppResponse` → Response 发回。
7. **返回**：客户端 `HeaderExchangeHandler.handleResponse` → `DefaultFuture.received` 完成 future → `DubboInvoker` 的 `AsyncRpcResult` 完成；同步调用在 `AbstractInvoker.waitForResultIfSync` 等待（按 timeout 抛 TIMEOUT_EXCEPTION；网络/序列化异常分类为 NETWORK/SERIALIZATION）→ `InvocationUtil` `.recreate()` 返回结果或抛业务异常；`RpcContext` 恢复。
8. **失败分支**：非业务 `RpcException` 被 `FailoverClusterInvoker` 捕获后进入下一轮 `list`/`select`/`invoke`（`invoked` 记录旧 provider，尽量换一个）；`e.isBiz()` 直接抛；全部尝试失败汇总 `providers` 与 `Last error` 抛 `RpcException`；路由/目录/Registry 侧失败可能在更早阶段失败（NO_INVOKER_AVAILABLE_AFTER_FILTER、FORBIDDEN、RoutingConflict）。

**两条初始化路径对照**：

| 场景 | 入口 | Directory/Cluster 组装 | Consumer Filter 位置 |
|---|---|---|---|
| 直连 URL（单 URL，非 registry） | `ReferenceConfig.createInvoker`：`protocolSPI.refer`（ProtocolFilterWrapper 作用） | `Cluster.getCluster(..., DEFAULT).join(new StaticDirectory(url, invokers), true)`；`unloadClusterRelated=true` 则不包 Cluster | `ProtocolFilterWrapper.refer` 直接包在 `DubboInvoker` 外 |
| 单 registry URL | `RegistryProtocol.refer` → `doRefer` → `getMigrationInvoker`/`doCreateInvoker` | `DynamicDirectory`（RegistryDirectory/ServiceDiscovery 迁移）+ `buildRouterChain` + `subscribe` + `cluster.join(directory, true)` | `RegistryDirectory.toInvokers` 对每个 provider URL 调 `protocol.refer` 时建立；registry URL 外层透传 |
| 多 registry URL | `ReferenceConfig.createInvoker` 多 URL 分支 | `ZoneAwareCluster`（`cluster` 参数可覆盖）包 StaticDirectory(registry invokers)，每个 registry invoker 再由 `RegistryProtocol` 生成 | 每个 registry 下的 provider invoker 各自有 consumer filter 链 |
| injvm 本地 | `aggregateUrlFromRegistry` 加入 `injvm://` URL；protocol=injvm | `InjvmProtocol.refer` 返回本地 Invoker（经前端/Cluster 包装；无网络） | 本地 Invoker 也遵循 Invoker 链，具体 Protocol 为 injvm |

---

## 六、设计取舍

- **Invoker 统一抽象 vs 显式角色链**：把 Proxy、Cluster、Directory、Router、Filter、Protocol 全部统一成 `Invoker.invoke`，扩展点可以任意嵌套/替换，是 Dubbo "URL 驱动 + SPI 自适应"的根基；代价是调试时调用栈深（一个同步调用经历代理→InvocationUtil→ClusterFilter→Failover→Directory→RouterChain→LoadBalance→FilterChain→AbstractInvoker→DubboInvoker→Exchange→HeaderExchangeHandler→DubboProtocol→ProviderFilter→AbstractProxyInvoker），`RpcContext` ThreadLocal 与 diagnostics 必须贯穿；async/retry 时 ThreadLocal 传递更复杂（D9）。
- **先路由后 LB、每轮重试重新 list**：路由（条件/标签/机房/灰度/亲和）是强约束，先裁剪再选；Failover 每次重试重新 list 重新路由，能感知 registry 地址变化并避免已失败节点，但会增加每次重试的路由开销（路由规则复杂时 `RouterChain` 性能重要），且 `invoked` 只排除本次调用尝试过的 invoker，不保证全局不重复；cluster filter 在重试外层只执行一次，consumer/protocol filter 在每次 provider Invoker 调用内执行；超时/重试叠加时总耗时可达 attempts×timeout 级别（D9）。
- **Filter 双层分离**：`ClusterFilter`（集群过滤/拦截）能看到一次逻辑调用与重试/路由语义，`Filter`（consumer/provider）关注单次远程调用的上下文/加解密/限流/异常/监控；3.3.8 用 `DefaultFilterChainBuilder` 统一构造并通过 `buildFilterChain` 控制 `Cluster` 外层是否建链，registry 路径把 consumer filter 建在 `RegistryDirectory` 生成的 provider Invoker 上（而不是 registry URL 上），避免重复包链；代价是开发者容易混淆两类 filter 的激活 key、group、生效位置，D3 要按 `@Activate`/扩展名/URL 参数理解。
- **失败语义下沉到 Result/Exception 分类**：协议层把业务异常/超时/网络/序列化分别编码到 `RpcException`（`isBiz/TIMEOUT/NETWORK/SERIALIZATION/UNKNOWN`），`FailoverClusterInvoker` 只重试非 biz，避免把业务失败当网络失败重复执行；`AbstractProxyInvoker` 把 Checked/运行时异常都包装在 `AppResponse` 中，consumer 侧统一 `recreate()` 抛回。代价是业务若想"异常也重试"需要自定义 ClusterInvoker/Filter 或配置，非幂等写接口需设置 `retries=0` 并评估超时。
- **同步 = 阻塞 AsyncRpcResult**：统一 Future 让同步/异步/Oneway/回调共用传输与超时机制，异步不额外占线程；但 `AbstractInvoker.waitForResultIfSync` 会在业务线程 `future.get(timeout)` 阻塞，provider 侧 `AbstractProxyInvoker` 对同步业务会在 provider 线程池中执行（D9）；`TimeoutCountDown.CALL_ATTRIBUTE` 存在时不再让第二个 waiter 超时覆盖 deadline，是 3.3.x 对 deadline 一致性做的细节修正。
- **应用级/接口级服务发现迁移**：`RegistryProtocol.getMigrationInvoker` 返回 `ServiceDiscoveryMigrationInvoker`，兼容 `RegistryDirectory` 与 `ServiceDiscoveryRegistryDirectory`；`ReferenceConfig.createInvoker` 的 `ZoneAwareCluster`/多 registry 与 `buildFilterChain` 开关保证迁移期间过滤链不被重复套；代价是排障要确认当前走的是接口级还是应用级地址模型、是否触发了 migration 双订阅（D10/实践）。

---

## 七、生产视角：默认值、排障与面试映射

### 7.1 关键默认值/规则（Dubbo 3.3.8）

| 项 | 默认/规则 | 来源 |
|---|---|---|
| ProxyFactory / Protocol | `ProxyFactory=javassist`（失败回退 JDK）；`Protocol` 默认 `dubbo` | `@SPI`、`JavassistProxyFactory`、`Protocol` |
| Cluster / LoadBalance | `Cluster.DEFAULT=failover`；`LoadBalance` 默认 `random` | `Cluster`、`LoadBalance`、`AbstractClusterInvoker.initLoadBalance` |
| 超时/重试 | `timeout` 默认 1000ms；`retries` 默认 2（`Failover` 尝试次数=retries+1=3）；`retries` 可被 `RpcContext` 覆盖；超时 ≤0 直接 `TIMEOUT_TERMINATE` | `CommonConstants`、`AbstractClusterInvoker`、`FailoverClusterInvoker`、`DubboInvoker` |
| 选节点 | `availablecheck=true`（选到不可用/已选会 reselect，`reselectCount=10`）；`sticky=false` 默认；`loadbalance` 按方法参数/URL 覆盖 | `AbstractClusterInvoker`、`Constants` |
| 路由 | `RouterChain` 默认双链（主/备）；`shouldFailFast` 默认 true；`StateRouter` 优先普通 `Router` 排序；空路由 `NO_INVOKER_AVAILABLE_AFTER_FILTER`；`RoutingConflictException` 直抛 | `RouterChain`、`SingleRouterChain`、`AbstractDirectory`、`DynamicDirectory` |
| Directory 空保护 | 收到 `EMPTY_PROTOCOL` 禁访；普通空地址且有 `cachedInvokerUrls` 时回退缓存并告警；无缓存返回空 | `RegistryDirectory.refreshInvoker` |
| Filter 链 | `ProtocolFilterWrapper` `@Activate(order=100)`；consumer/protocol 链 key=`REFERENCE_FILTER_KEY` group=`consumer`；provider=`SERVICE_FILTER_KEY` group=`provider`；cluster 链用 `ClusterFilter`/`InvocationInterceptor` | `ProtocolFilterWrapper`、`DefaultFilterChainBuilder`、`AbstractCluster` |
| 线程/同步 | `AbstractInvoker.waitForResultIfSync` 对 SYNC 等待；invokeMode 来自 `RpcUtils.getInvokeMode`；timeout 附件缺省 `Integer.MAX_VALUE` 仅表示不额外阻塞（真实 deadline 仍由 transport/cluster 控制） | `AbstractInvoker`、`InvocationUtil` |
| 3.3.8 诊断 | `RpcDiagnostics.start/stage/route/attempt`、`InvocationProfilerUtils` 打点；`RpcContext.getServiceContext()` 在消费者 `invokeWithContext` 设置、`InvocationUtil` 保存/恢复 | `AbstractClusterInvoker`、`InvocationUtil`、`DubboInvoker` |

**最小可运行观察点**：在消费端日志里确认 `cluster`/`loadbalance`/`retries`/`timeout` 对应 URL 参数（`?cluster=failover&loadbalance=random&retries=2&timeout=1000`），开启 `RpcDiagnostics`/Profiler 时看 `loadbalance.select`、路由链、`provider.business.start/complete`、`deadline.resolve` 等阶段；使用自定义 Filter 时，consumer 侧实现 `org.apache.dubbo.rpc.Filter`（激活 key `reference.filter`/group consumer）与 `ClusterFilter` 区分，provider 侧在 export 链上激活；直连 URL 可绕过注册中心/路由（但仍会经过 `StaticDirectory` 与 Cluster 包装，除非 `unloadClusterRelated=true`），因此直连测试不能替代注册中心路由/负载均衡验证。**幂等与超时的工程规则**：写接口默认关重试（`retries=0`）或使用 failfast；查询接口可保留 failover，但要设清单次 `timeout` 与调用方总超时；Provider 业务慢时不要在 Consumer 侧盲目加 timeout/retries（Provider 仍在执行，重试会放大负载）；`timeout<=0` 的 `TIMEOUT_TERMINATE` 是入口 deadline 已耗尽的快速失败，不是网络断开；重试时看 `providers` 集合判断是否真的换了节点（同一地址重试可能是 `invoked` 去重后的 fallback）。

### 7.2 排障清单：调用卡住/失败先看哪一层

- **先定位失败阶段**：看异常类型与 message：`NO_INVOKER_AVAILABLE_AFTER_FILTER`（Directory/Router 路由后为空或 provider 未注册）、`FORBIDDEN_EXCEPTION`（Directory forbidden/空地址 EMPTY 协议）、`No provider available ... registry`（checkInvokers 空）、`TIMEOUT_TERMINATE`（`DubboInvoker` 入口 timeout 计算 ≤0，通常 deadline 已耗尽）、`TIMEOUT_EXCEPTION`（`AbstractInvoker.waitForResultIfSync` future get 超时或 `DubboInvoker` 捕获 `TimeoutException`；注意重试叠加导致总耗时大于单次 timeout）、`NETWORK_EXCEPTION`（RemotingException）、`SERIALIZATION_EXCEPTION`（序列化失败）、`SERVICE_ERROR`/业务异常（Provider 包装，biz 不重试）、`RoutingConflictException`（路由治理拒绝）。
- **确认当前 Invoker 链**：日志/诊断里看 `cluster`（failover/zone-aware/...）、`loadbalance`（random/...）、`router` 是否启用、registry 是接口级还是应用级（migration）、是否 `uinjvm`/直连；直连 URL 与 registry URL 的 filter 位置不同（直连 consumer filter 直接包 DubboInvoker；registry 在 RegistryDirectory provider Invoker 上）。排查"自定义 Filter 不生效"时先确认是 `Filter` 还是 `ClusterFilter`、`@Activate` 的 key/group/order、URL 是否 `-filter` 禁用了它、以及是否传了 `buildFilterChain=false`/registry URL 透传路径。
- **重试陷阱**：默认 failover+`retries=2` 会把一次调用尝试 3 次；非幂等接口（创建订单/扣款）必须显式 `retries=0` 或改为 failfast/failsafe 等策略；每次都重新路由可能换到另一个 provider（同一业务请求被不同节点重复执行），超时时间不要按"总耗时"误设过小；Provider 业务异常 `isBiz()` 不重试；`RpcContext` 中的 `retries` 会覆盖 URL 配置后从 client attachment 移除（一次性语义）。
- **Provider 找不到服务**：`DubboProtocol.getInvoker` 抛 `Not found exported service: serviceKey ...` 时对照 `serviceKey(port,path,version,group)`：路径是否 `.properties`/generic 归一、group/version 是否一致、请求端口（stub/callback 时 port=0）是否匹配；回调服务检查 `methods`；TCCL 是否被切换（业务类加载器问题）；`exporterMap` 中 key 列表在异常中有输出。
- **性能与诊断**：关注 `RpcDiagnostics` stage（consumer start、loadbalance.select、路由、provider.business.start/complete）、`InvocationProfilerUtils` 路由/集群阶段耗时、`RpcContext` 清理（finally 恢复，防止异步/线程复用泄漏）；sync 调用会占业务线程等待 future，provider 业务在业务线程/线程池执行（D9），高 QPS 下需结合线程池/超时/连接数；`select`/`reselect`/路由规则复杂度在每次调用与每次重试中执行，海量 provider 时压力大；覆盖 `random` 权重含 warmup 计算（`AbstractLoadBalance.getWeight` 对 uptime<warmup 降权，D6）。

### 7.3 面试速答 / 排障映射

| 问题 | 答题要点 |
|---|---|
| 一次 Dubbo 调用经过哪些组件？ | proxy → `InvokerInvocationHandler`/`InvocationUtil` → ClusterFilter/ClusterInvoker（`FailoverClusterInvoker`）→ Directory（`RegistryDirectory`/`DynamicDirectory`）→ RouterChain → LoadBalance（默认 random）→ consumer/Protocol Filter → `DubboInvoker`/ExchangeClient → `HeaderExchangeHandler` → Provider `DubboProtocol` requestHandler → provider Filter → `AbstractProxyInvoker` → 业务实现；返回沿 Response/`DefaultFuture` 回传，`Result.recreate()` 还原结果/异常（d1）。 |
| 路由和负载均衡谁先？ | 先 Directory.list → RouterChain 路由（StateRouter 先、普通 Router 按优先级；空则 fail-fast 或返回空）→ `checkInvokers` → `initLoadBalance` → `select`；路由后为空抛 `NO_INVOKER_AVAILABLE_AFTER_FILTER`，不会进 LB（d1）。 |
| 默认重试几次？哪些异常重试？ | cluster=failover，`retries` 默认 2 → 最多 3 次尝试；每次重试前重新 list/路由，`select` 避开已 `invoked` 的 provider；`e.isBiz()` 业务异常不重试；网络/超时等非 biz 可重试（需幂等评估）；`retries` 可由 `RpcContext` 覆盖（d1/d9）。 |
| Consumer Filter 与 ClusterFilter 区别？ | `ProtocolFilterWrapper.refer` 为每个 provider 建 consumer `Filter` 链（`REFERENCE_FILTER_KEY`/consumer），`export` 建 provider `Filter` 链；`AbstractCluster.ClusterFilterInvoker` 在 Cluster 外层用 `DefaultFilterChainBuilder.buildClusterInvokerChain` 建 `ClusterFilter` 链，另有 `InvocationInterceptor` 链；两者激活点/顺序/能看到的上下文不同（d1/d3/d5）。 |
| Provider 收到请求怎么找到实现？ | `HeaderExchangeHandler.handleRequest` 调 `handler.reply` → `DubboProtocol` requestHandler 的 `getInvoker` 按 `serviceKey(port,path,version,group)` 查 `exporterMap`（`DubboExporter`），或使用 invocation 里携带的 invoker（callback/stub）；切 TCCL、设 remoteAddress、`invoker.invoke(inv)` → provider Filter → `AbstractProxyInvoker.doInvoke`（Javassist Wrapper）→ 业务（d1）。 |
| 同步/异步怎么统一？ | `DubboInvoker.doInvoke` 都发 Request 得到 `CompletableFuture<AppResponse>` 并包 `AsyncRpcResult`；`AbstractInvoker.invoke` 仅在 SYNC 时 `waitForResultIfSync` 阻塞等待（timeout 来自 invocation/TIMEOUT_KEY，或 deadline 由 transport/cluster 控制），异步直接返回；`InvocationUtil` 统一 `.recreate()`；provider `AbstractProxyInvoker` 也包装业务 `CompletableFuture`/AsyncContext（d1/d9）。 |
| 直连与注册中心链路差异？ | 直连单 URL：`ReferenceConfig` 的 `protocolSPI.refer`（ProtocolFilterWrapper 直接建 consumer filter 链）再 `Cluster.join(StaticDirectory, true)` 包 cluster chain；registry：`RegistryProtocol.refer` 建 `DynamicDirectory`、RouterChain、订阅，`cluster.join(directory, true)`，consumer filter 在 `RegistryDirectory.toInvokers` 对 provider URL 调 `protocol.refer` 时建立；多 registry 用 `ZoneAwareCluster`（d1/d4）。 |
| 为什么默认用 Javassist 代理？回退逻辑？ | `JavassistProxyFactory.getProxy` 生成字节码代理减少反射/装箱开销；生成失败回退 `JdkProxyFactory`；两者都只是 `InvokerInvocationHandler` 的壳，调用链不变；`AbstractProxyInvoker` 用 `Wrapper.invokeMethod` 调业务，失败回退 JDK proxy invoker（d1） |
| Filter 的激活/顺序由什么决定？ | `DefaultFilterChainBuilder` 从 `Filter` SPI 取 `getActivateExtension(url,key,group)`，按 `@Activate`/order 排序后倒序包成链（先激活先执行）；`-filter` 等 URL 参数可禁用/替换；`ProtocolFilterWrapper` 区分 `REFERENCE_FILTER_KEY`/`SERVICE_FILTER_KEY`，`ClusterFilter` 走 `buildClusterInvokerChain`（d1/d3） |
| Provider 业务异常会触发 Failover 重试吗？ | 不会。`AbstractProxyInvoker` 把业务异常包装成 `AppResponse`，Provider 返回 `SERVICE_ERROR`/异常 Result；Consumer 侧 `RpcException.isBiz()` 为 true 时 `FailoverClusterInvoker` 直接抛，不进入下一次尝试；只有非 biz 的网络/超时等才重试（d1/d9） |
| 如何区分同步/异步调用对线程的影响？ | SYNC 调用在 `AbstractInvoker.waitForResultIfSync` 用业务线程阻塞等 `AsyncRpcResult.get(timeout)`；ASYNC 返回 Future，不阻塞；Provider 业务在 provider 线程池（dispatcher/threadpool）执行，同步远程调用只是等 future；`RpcContext` 在 invokeWithContext/InvocationUtil 中设置/恢复，跨线程需显式传递（d1/d9） |
| 3.3.8 与 2.7 的调用链有哪些现代变化？ | `DefaultFilterChainBuilder` + `ClusterFilter`/`InvocationInterceptor`/兼容 `ClusterInterceptor`；`RouterChain` main/backup 双链 + `StateRouter`/`Router`；`ServiceDiscoveryMigrationInvoker` 支持接口级/应用级迁移；`RpcDiagnostics` 阶段打点；`DubboInvoker` 提前计算 timeout 与 deadline；排障要按 3.3.8 源码（d1/d3/d10）。 |
| 怎么定位"调用超时"？ | 先看是否 `TIMEOUT_TERMINATE`（入口 timeout ≤0）还是 `TIMEOUT_EXCEPTION`（等待/请求超时）；`retries+1` 次尝试会叠加耗时，每次尝试各自 timeout；查 `timeoutSource`/`RpcDiagnostics` stage、网络/排队/Provider 业务耗时（Provider Filter/Profiler）、是否 sync 阻塞业务线程；非幂等接口把 retries 设 0（d1/d9）。 |

---

## 八、写在最后

Dubbo 的调用主链可以压缩成一句话：**代理只造 `RpcInvocation`，Cluster 决定"哪些/哪个/重试几次"，Directory/Router 先裁剪，LoadBalance 再选，Consumer Filter 与 Protocol 完成一次远程请求，Provider Filter 与 `AbstractProxyInvoker` 把 Invocation 还原成业务方法调用，Future/Result 把结果与异常带回来。** 3.3.8 里请特别注意 5 个默认/事实：`retries=2` 是"额外重试 2 次，共 3 次尝试"、`timeout=1000ms`、cluster=`failover`、loadbalance=`random`、`availablecheck=true/reselect=10/sticky=false`；registry URL 与直连 URL 的组装/Filter 位置不同；`ClusterFilter` 与 `Filter` 是两层；Provider 通过 `exporterMap` 的 serviceKey 找 Invoker 而不是反射直调；同步只是阻塞 `AsyncRpcResult` 的 `get(timeout)`。

下一篇 **D2 · URL 是 Dubbo 的万能配置总线**：拆 `URL` 的 `protocol/username/password/host/port/path/parameters` 与不可变/派生 URL、`URLBuilder`、`ServiceConfigURL`、`URLParam` 方法级参数、`parameters` 在 Proxy/Cluster/Directory/Router/LoadBalance/Filter/Protocol 之间的传递、为什么 Dubbo 用 URL 而不是纯对象配置。

> **本文校验**：Apache Dubbo Java 3.3.8（tag `3.3.8`，commit `8307abdbdb970602acb420c1655ea7aace8bf00a`，tag 对象 `b8b9693ad362bbad24ed980a9955ebf4a45b11c5`）；代码片段来自 3.3.8 源码节选，依据包括 `Invoker`、`Invocation`、`InvokerInvocationHandler`、`InvocationUtil`、`ReferenceConfig`、`RegistryProtocol`、`RegistryDirectory`、`DynamicDirectory`、`AbstractDirectory`、`SingleRouterChain`、`RouterChain`、`AbstractCluster`、`AbstractClusterInvoker`、`FailoverClusterInvoker`、`AbstractLoadBalance`、`ProtocolFilterWrapper`、`DefaultFilterChainBuilder`、`AbstractInvoker`、`DubboInvoker`、`HeaderExchangeHandler`、`DubboProtocol`、`AbstractProxyInvoker`、`JavassistProxyFactory`、`ProxyFactory`、`Protocol` 等；默认值核对 `CommonConstants`/`Constants`。
