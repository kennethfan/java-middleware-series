# Dubbo 源码深挖 ②/10 · URL 是 Dubbo 的万能配置总线：从字符串解析到 Invoker 链的配置枢纽

**在 Dubbo 3.3.8 里，URL 不是"发请求的地址"那么简单，而是贯穿整条调用链的配置总线：** `URL` 把 `protocol/username/password/host/port/path` 与一组 `parameters`、一组非参数的 `attributes`（如 ScopeModel/ServiceModel）装在一起；`Invoker`、`Directory`、`Router`、`LoadBalance`、`Filter`、`Protocol` 每一层都持有 `URL`，并通过它决定**用哪个 SPI 实现、用哪种策略、带什么超时/重试/权重/灰度标签/连接参数**。例如 `ReferenceConfig` 用 URL 的 `protocol` 参数选 Protocol（缺省 `dubbo`），用 `cluster` 选 Cluster（缺省 `failover`）；`AbstractClusterInvoker.initLoadBalance` 用 URL 的**方法级参数** `loadbalance`（缺省 `random`）；`AbstractLoadBalance.getWeight` 从 URL 读 `weight/warmup/timestamp`；`DubboProtocol.getClients` 从 URL 读 `connections/shareConnections`；`RouterChain.buildSingleChain` 用 `getActivateExtension(url, ROUTER_KEY)` 激活路由扩展；`ProtocolFilterWrapper` 用 URL 判断是否 registry URL、并收集 `@Activate` filter。**3.3.8 的 URL 内部不是一张扁平的 map，而是组合对象**：`URL` = `URLAddress`（`PathURLAddress`：protocol/username/password/path/host/port）+ `URLParam`（参数表，Copy-on-Write，使用 `DynamicParamTable` 压缩常用键 + `EXTRA_PARAMS` + `METHOD_PARAMETERS`）+ `attributes`（ScopeModel/ServiceModel 等上下文）。`URL` 类注释写"Immutable, ThreadSafe"：`URLAddress/URLParam` 是 COW（`addParameter/removeParameter/clearParameters/setProtocol` 都返回新 URL，`returnURL` 复用未变的 address 或 param 对象）；`attributes` 的语义随实现类不同——`ServiceConfigURL`（`URL.valueOf`/`URLBuilder.build` 的产物）的 `putAttribute/removeAttribute/addAttributes` 会复制 attributes 并返回**新 ServiceConfigURL**，而 `URLBuilder` 的 `putAttribute/removeAttribute` 原地修改 builder 自身；`getAttributes()` 直接暴露内部 Map，拿到后直接 `put` 仍会绕过 COW。不论哪种实现，`equals/hashCode` **只比较 URLAddress+URLParam、不含 attributes**（`URL` 作为 Map key/缓存 key 时这点很关键）。字符串构造走 `URL.valueOf` → `URLStrParser`：`parseDecodedStr/parseEncodedStr` 解析 `[protocol://][username:password@]host[:port][/path][?k=v&k2=v2]`，支持 `;` 分隔、`=` 值/flag（无等号时 value=key）、忽略 `#`、处理 IPv6 scope、用 `URLItemCache` 做 protocol intern/path/参数键值 LRU 复用；`URLBuilder` 是可变的构造器（继承 `ServiceConfigURL`），`from(URL)` 拷贝、`set*`/`addParameter` 链式修改、`build()` 返回新的 `ServiceConfigURL`（会去掉 path 开头 `/`、把负 port 归零、拒绝 password 无 username）；`URLParam` 因为 `DynamicParamTable` 与运行环境绑定**不支持 Java 序列化**，需要序列化 URL 时用 `toSerializableURL()` 转成 `URLPlainParam`（关闭压缩、保留普通参数/方法参数，可序列化）。**方法级参数**是 URL 配置总线的核心语法：`URLParam` 把 `METHOD_PARAMETERS` 存为 `方法名 -> (参数名 -> 值)`（key 形态 `method.param`，若 URL 带 `methods` 参数则只收集已声明方法，否则任意含 `.` 的键会被解析成 method.param）；`getMethodParameterStrict` 要求 `methods` 包含该方法，`getMethodParameter` 方法级取不到则**回退到 URL 级同名参数**；`getParameter(key, Class)`/`getMethodPositiveParameter` 等做类型转换/正数校验。D2 的主线就是：**一个 URL 字符串如何变成 URL 对象，如何在各层被读取、派生、传递，以及哪些做法会踩坑。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Dubbo 子系列 10 篇（核心 5 + 扩展 5），本文第 2 篇（核心）：URL 是 Dubbo 的万能配置总线。源码锁定 **Apache Dubbo Java 3.3.8**（tag `3.3.8`，commit `8307abdbdb970602acb420c1655ea7aace8bf00a`，tag 对象 `b8b9693ad362bbad24ed980a9955ebf4a45b11c5`，发布日期 2026-12-21）。D1 调用主链；D2 URL 配置总线；D3 SPI/Adaptive/Activate；D4 export/refer；D5 集群容错/路由；D6 负载均衡；D7 协议/编解码；D8 序列化；D9 超时/重试/线程池；D10 治理/生产。
>
> **先纠正七个误区**：① "URL 是一个不可变字符串对象，改参数/属性一定不影响别人/一定新建对象"——`URLAddress/URLParam` 是 Copy-on-Write：`url.addParameter(...)`/`setHost(...)` 返回新 URL，原 URL 不变；`ServiceConfigURL` 的 `putAttribute/removeAttribute/addAttributes` 也复制 attributes 并返回新 ServiceConfigURL，但 `URLBuilder`（可变构造器）的 `putAttribute/removeAttribute` 原地改 builder 自身，基类 `URL` 默认方法同样原地改 attributes；`getAttributes()` 返回内部 Map，直接修改会绕过 COW。`URL.equals/hashCode` 不包含 attributes；由同一 URL 派生 address/param 的 `ServiceConfigURL` 通过 `newURL` 复用同一 attributes Map 引用（若外部直接改该 Map 会共享），把 URL 当缓存键时不要把 attributes 当作 identity；`URLParam` 本身不可序列化（`DynamicParamTable` 与运行环境相关），要序列化用 `toSerializableURL()` → `URLPlainParam`。② "URL 参数就是 query string 的 key=value，没有方法级覆盖"——`URLParam` 把 `METHOD_PARAMETERS` 单独存为 `key -> method -> value`，支持 `timeout=3000` 全局 + `sayHello.timeout=5000` 方法级；`getMethodParameterStrict` 在 URL 存在 `methods` 参数时要求该方法在 `methods` 列表中；`getMethodParameter` 方法级缺失时回退到 URL 级 `getParameter(key)`；`getMethodPositiveParameter` 还会把 ≤0 的值替换为默认值（或按源码规则校验），D1 的 `retries/loadbalance/timeout`、D6 的 `weight/warmup` 都依赖这套规则。③ "URLBuilder 和 URL 一样也是不可变的"——`URLBuilder extends ServiceConfigURL`，字段是可变的，`setProtocol/setHost/addParameter/removeParameter` 都返回 `this`；`build()` 才生成 `ServiceConfigURL`（trim path 前导 `/`、port<0 改 0、password 无 username 抛错）。注意 3.3.8 源码中 `URLBuilder.addMethodParameter*` 只写 builder 自己的 `methodParameters` 供 builder 的 `getMethodParameter` 使用，`build()` 没有把该 map 写入最终 `parameters`——要生成带方法级参数的最终 URL，使用 `URL.valueOf("...?method1.timeout=...")` 或在 `parameters` 中写入 `方法名.参数名` 键，别假设 builder 会保留这个 map（以 3.3.8 源码为准）。④ "URL 解析只看协议和 host，path/参数随便"——`URLStrParser` 解析 `[protocol://][username:password@]host[:port][/path][?k=v]`，path 前导 `/` 会被去掉（`PathURLAddress` 构造也会 trim `/`），参数以 `&` 或 `;` 分隔、无 `=` 时 value=key、`#` 之后被忽略；`parseEncodedStr` 做 percent-decode（`parseRawURLToArrays`/`decodeComponent`），`parseDecodedStr` 不再解码；`URL.valueOf(url, encoded)` 的 encoded 参数决定路径，`URL.encode`/`decode` 是 UTF-8；`URLItemCache` 对 protocol intern、path/参数 key/value 做 LRU 复用，降低重复启动时对象数。⑤ "URL 只是传输用，跟扩展选择无关"——扩展点通过 URL 参数激活/选择：`@Adaptive` 方法从 URL 取 `protocol/proxy/cluster/loadbalance/registry/serialization` 等参数；`getActivateExtension(url, key, group)` 按 URL 的 `@Activate` 条件（如 group/order/参数开关）激活 Filter/Router；`Cluster.getCluster(scopeModel, url.getParameter(CLUSTER_KEY, ...))`、`LoadBalance` 的方法级 `loadbalance`、`RouterChain` 的 `router`、`ProtocolFilterWrapper` 的 registry 判断都是 URL 驱动；URL 还是 RegistryDirectory 的 `urlInvokerMap` key 的一部分（identity）。⑥ "URL 是不可变的所以可以随便作为 ConcurrentHashMap key，改 attributes 没关系"——identity 只看 `URLAddress + URLParam`（`equals/hashCode` 比较 address/param、hashCode 缓存 address/param）；只要不动 address/param，作为 map key 稳定；`ServiceConfigURL.putAttribute` 会产生新 URL（attributes 变），但 identity 不变，所以两个仅在 attributes/ScopeModel 上不同的 URL 在 Map 里仍是同一个 key；`URLBuilder`（以及直接改 `getAttributes()` 返回的内部 Map）会原地改 attributes，因此不要让共享 URL 的 attributes 承载每次调用的可变业务上下文；不要把业务上下文/ScopeModel 当作 identity 或依赖其变化触发 map 重建。⑦ "3.3.8 里随便把 URL 放进 DTO/序列化没问题"——`URLParam` 明确不支持序列化（DynamicParamTable 与当前运行环境绑定），`URL` 直接 Java 序列化会带 `URLParam` 非序列化/不可移植；`URLPlainParam.toURLPlainParam` 会复制普通参数、关闭压缩并生成可序列化的参数表；跨进程/存库/消息传输应使用 `url.toSerializableURL()`（或只传字符串再用 `URL.valueOf` 重建）。此外 `URL` 的 `getProtocol/getHost/getPort/...` 来自 `URLAddress`，`getParameter(key)` 只查 `URLParam`，而 `getRawParameter/key` 对 protocol/username/password/host/port/path 这些"特殊键"做合成读取；`toMap()` 会把这些特殊键补进 map；`getServiceInterface()` 优先 `interface` 参数、否则 path；`getServiceKey()` 形如 `group/interface:version`。

---

## 一、URL 的结构：一个对象装下协议、地址、路径、参数与属性

`URL` 由 `URLAddress`（`PathURLAddress` 实现：protocol、username、password、path、host、port）和 `URLParam`（参数/方法参数）两个不可变语义的组件构成，`attributes` 是额外可变属性 Map（ScopeModel/ServiceModel 等）；`serviceKey/protocolServiceKey` 是 transient 缓存；`cachedURLs` 只被 `cacheableValueOf` 使用：

```java
public /*final**/ class URL implements Serializable {

    private static final long serialVersionUID = -1985165475234910535L;

    private static final Map<String, URL> cachedURLs = new LRUCache<>();

    private final URLAddress urlAddress;
    private final URLParam urlParam;

    // ==== cache ====

    private transient String serviceKey;
    private transient String protocolServiceKey;
    protected volatile Map<String, Object> attributes;

    protected URL() {
        this.urlAddress = null;
        this.urlParam = URLParam.parse(new HashMap<>());
        this.attributes = null;
    }

    public URL(URLAddress urlAddress, URLParam urlParam) {
        this(urlAddress, urlParam, null);
    }

    public URL(URLAddress urlAddress, URLParam urlParam, Map<String, Object> attributes) {
        this.urlAddress = urlAddress;
        this.urlParam = null == urlParam ? URLParam.parse(new HashMap<>()) : urlParam;

        if (attributes != null && !attributes.isEmpty()) {
            this.attributes = attributes;
        } else {
            this.attributes = null;
        }
    }
```

`URLAddress` 基类只含 `host/port` 与缓存字段；`PathURLAddress` 在此基础上保存 protocol/username/password/path，构造时 trim 前导 `/`，`getAddress()` 形如 `host:port`，`getIp()` 解析 host；`setProtocol/setHost/setPort/setPath` 都返回新 `PathURLAddress`（COW）：

```java
    public PathURLAddress(String protocol, String username, String password, String path, String host, int port) {
        this(protocol, username, password, path, host, port, null);
    }

    public PathURLAddress(
            String protocol, String username, String password, String path, String host, int port, String rawAddress) {
        super(host, port, rawAddress);

        this.protocol = protocol;
        this.username = username;
        this.password = password;

        // trim the beginning "/"
        while (path != null && path.startsWith("/")) {
            path = path.substring(1);
        }
        if (path != null) {
            path = path.intern();
        }
        this.path = path;
    }

    public String getProtocol() {
        return protocol;
    }

    public URLAddress setProtocol(String protocol) {
        return new PathURLAddress(protocol, username, password, path, host, port, rawAddress);
```

`URL` 字符串解析入口：`URL.valueOf(String)` 调 `URLStrParser.parseDecodedStr`；`valueOf(url, encoded=true)` 调 `parseEncodedStr`；`cacheableValueOf` 使用 LRU `cachedURLs` 缓存（只缓存通过该方法解析的 URL）；`valueOf(url, reserveParams...)` 先解析再只保留指定参数、清空其他参数后返回新 URL：

```java
    public static URL cacheableValueOf(String url) {
        URL cachedURL = cachedURLs.get(url);
        if (cachedURL != null) {
            return cachedURL;
        }
        cachedURL = valueOf(url, false);
        cachedURLs.put(url, cachedURL);
        return cachedURL;
    }

    /**
     * parse decoded url string, formatted dubbo://host:port/path?param=value, into strutted URL.
     *
     * @param url, decoded url string
     * @return
     */
    public static URL valueOf(String url) {
        return valueOf(url, false);
    }

    public static URL valueOf(String url, ScopeModel scopeModel) {
        return valueOf(url).setScopeModel(scopeModel);
    }

    /**
     * parse normal or encoded url string into strutted URL:
     * - dubbo://host:port/path?param=value
     * - URL.encode("dubbo://host:port/path?param=value")
     *
     * @param url,     url string
     * @param encoded, encoded or decoded
     * @return
     */
    public static URL valueOf(String url, boolean encoded) {
        if (encoded) {
            return URLStrParser.parseEncodedStr(url);
        }
        return URLStrParser.parseDecodedStr(url);
    }
```

`URL.getRawParameter` 的"特殊键"分支：`protocol/username/password/host/port/path` 不存于 `URLParam`，而是从 `URLAddress` 合成返回；其余键才走 `urlParam.getParameter`。这解释了为什么 `getParameter("protocol")` 与 `getRawParameter("protocol")` 可能不同，以及 `toMap()` 为什么要再补这些键：

```java
    public String getRawParameter(String key) {
        if (PROTOCOL_KEY.equals(key)) {
            return urlAddress.getProtocol();
        }
        if (USERNAME_KEY.equals(key)) {
            return urlAddress.getUsername();
        }
        if (PASSWORD_KEY.equals(key)) {
            return urlAddress.getPassword();
        }
        if (HOST_KEY.equals(key)) {
            return urlAddress.getHost();
        }
        if (PORT_KEY.equals(key)) {
            return String.valueOf(urlAddress.getPort());
        }
        if (PATH_KEY.equals(key)) {
            return urlAddress.getPath();
        }
        return urlParam.getParameter(key);
    }
```

`URL.toMap`/`toOriginalMap`：把普通参数拷贝后调用 `addSpecialKeys`，后者把非 null 的 protocol/username/password/host/port/path/address 补进 map（注意 `toMap()` 面向"包含 URL 地址信息的扁平 map"，而 `getParameters()` 只含 URLParam 的普通/方法参数；序列化/打日志/DTO 转换时别混用）：

```java
    public Map<String, String> toOriginalMap() {
        Map<String, String> map = new HashMap<>(getOriginalParameters());
        return addSpecialKeys(map);
    }

    public Map<String, String> toMap() {
        Map<String, String> map = new HashMap<>(getParameters());
        return addSpecialKeys(map);
    }

    private Map<String, String> addSpecialKeys(Map<String, String> map) {
        if (getProtocol() != null) {
            map.put(PROTOCOL_KEY, getProtocol());
        }
        if (getUsername() != null) {
            map.put(USERNAME_KEY, getUsername());
        }
        if (getPassword() != null) {
            map.put(PASSWORD_KEY, getPassword());
        }
        if (getHost() != null) {
            map.put(HOST_KEY, getHost());
        }
        if (getPort() > 0) {
            map.put(PORT_KEY, String.valueOf(getPort()));
        }
        if (getPath() != null) {
            map.put(PATH_KEY, getPath());
        }
        if (getAddress() != null) {
            map.put(ADDRESS_KEY, getAddress());
        }
        return map;
    }
```

---

## 二、为什么 Dubbo 用 URL 当配置总线

1. **统一所有扩展点的配置载体**：Dubbo SPI（D3）的 `@Adaptive` 方法通过参数 URL 读取键值决定实现；Filter/Router 等通过 `@Activate` 按 URL 条件激活。若每种扩展都有自己的配置对象，调用链上每一层都要新增 getter/配置适配；用 URL 后，新增参数只需约定 key，`filter`/`router`/`loadbalance`/`timeout`/`retries` 等都可统一通过 `?key=value`、`method.key=value` 或 URL attributes 传递。代价是**弱类型/弱校验**：参数拼写错误不会编译期报错，运行时静默取默认值，只能靠文档/测试/监控发现（D10 常见“配置不生效”根因）；因此源码里频繁出现 `getParameter(KEY, DEFAULT)` 与 `getMethodParameter(method, KEY, DEFAULT)`。
2. **让配置随调用链自然传播**：`ReferenceConfig` 从消费端配置生成 consumer URL/registry URL/provider URL（HTTP 风格的 `dubbo://...?...`），`RegistryDirectory` 对每个 provider URL `mergeUrl(consumer参数)` 后再 `protocol.refer`；`AbstractDirectory` 从 URL 的 `refer` 属性或 queryString 还原 `queryMap`并生成 `consumerUrl`；因此同一份 URL 既携带"服务是谁（interface/group/version）"、"怎么连（protocol/host/port）"、"怎么治理（timeout/retries/weight/tag）"，也携带"去哪注册（registry）"；不同层读取自己关心的 key，其他 key 透传。这也是为什么排查 Dubbo 问题最后往往落到"打印某一层的 URL"——它保存了该层当前看到的全部配置快照（但注意 attributes 与动态覆盖）。
3. **URL 作为 SPI 选择器与注册中心地址模型**：`registry://host:port/org.apache.dubbo.registry.RegistryService?registry=...` 这类 URL 的 protocol 选 Registry、path 选服务接口、parameters 带 registry 参数；`Cluster`/`Protocol`/`ProxyFactory`/`LoadBalance` 等 `@Adaptive` 方法从 URL 取 `cluster/protocol/proxy/loadbalance` 参数；`URL` 还是 `RegistryDirectory.urlInvokerMap` 的 key（`URL` equals/hashCode = URLAddress+URLParam），provider 地址变化会生成不同 URL，从而触发 invoker 的复用/销毁与重建。
4. **不变性与 Copy-on-Write 的性能设计**：URL 在调用链上被大量共享、作为 Map key 缓存；`URLAddress/URLParam` 采用不可变 + 修改返回新对象，`returnURL` 若新 address/param 与旧对象相同直接复用（`if (urlAddress == newURLAddress) return this`），减少重复构造；`URLParam` 用 `DynamicParamTable` 压缩常见 key（如 side/version 等）为 BitSet+value 数组，把 `EXTRA_PARAMS` 留给非常见 key，`METHOD_PARAMETERS` 单独存放，`ADD_PARAMETER_ON_MOVE_THRESHOLD=1` 在少量修改时使用移动/数组路径、超过阈值再转 map 复制。代价是序列化/调试复杂：`URLParam` 不能直接 Java 序列化、内部结构与当前环境绑定，因此需要 `URLPlainParam`/`toSerializableURL()`；`URL.toString()` 也会重新拼接参数，不能假设它就是原始字符串（`rawParam` 只在未修改时保留，`getRawParam()` 可能重新 `toString()`）。
5. **可读的字符串是运维与调试接口**：`toFullString`/`toIdentityString`/`toServiceString`/`toParameterString` 提供不同视角的 URL 文本；`toString` 隐藏 username/password（`appendUser=false, appendParameter=true`），`toFullString` 展示身份与参数；`toServiceKey`/`getServiceKey` 提供 `group/interface:version` 键；`URL.encode/decode` 以及 `parseDecodedStr/parseEncodedStr` 处理特殊字符。代价是 URL 长、字符串拼接开销/日志长度，以及参数编码/解码不一致导致的“参数复制丢失或 value 被二次编码”（例如 `addParameterAndEncoded` 会先 encode，之后再 `getParameter` 得到的是编码后的值，需要 `getParameterAndDecoded` 或 `decode`）。

---

## 三、URLParam：压缩参数、COW 与方法参数

`URLParam` 的字段：`rawParam`（未修改的原始串，仅缓存用途）、`KEY`（BitSet 标记常见键存在）、`VALUE`（每个存在的常见键对应 value-offset 数组）、`EXTRA_PARAMS`（非常见键 map）、`METHOD_PARAMETERS`（方法级参数：`参数名 -> (方法名 -> 值)`）、`enableCompressed`（压缩开关）：

```java
    private final String rawParam;

    /**
     * using bit to save if index exist even if value is default value
     */
    private final BitSet KEY;

    /**
     * an array which contains value-offset
     */
    private final int[] VALUE;

    /**
     * store extra parameters which key not match in {@link DynamicParamTable}
     */
    private final Map<String, String> EXTRA_PARAMS;

    /**
     * store method related parameters
     * <p>
     * K - key
     * V -
     * K - method
     * V - value
     * <p>
     * e.g. method1.mock=true => ( mock, (method1, true) )
     */
    private final Map<String, Map<String, String>> METHOD_PARAMETERS;
```

`URLParam.parse(Map)`：把 map 每个 key 交给 `DynamicParamTable.getKeyIndex(true,key)`：索引 ≥0 的**常见键**写入 `KEY/VALUE`（压缩路径，不做方法拆解）；索引 <0 的**非常见键**写入 `EXTRA_PARAMS`，并且含 `.` 的 key 还会按第一个 `.` 拆成 `method.param` 写入 `METHOD_PARAMETERS`（`method` 放子 map）；同时兼容旧版 `default.` 前缀：带 `default.` 的 key 会额外以去掉前缀后的 key 写入（`skipIfPresent=true`）；`URLParam` 构造后 `EXTRA_PARAMS/METHOD_PARAMETERS` unmodifiable，每次 add/remove 返回新 `URLParam`：

```java
    public static URLParam parse(Map<String, String> params, String rawParam) {
        if (CollectionUtils.isNotEmptyMap(params)) {
            int capacity = (int) (params.size() / .75f) + 1;
            BitSet keyBit = new BitSet(capacity);
            Map<Integer, Integer> valueMap = new HashMap<>(capacity);
            Map<String, String> extraParam = new HashMap<>(capacity);
            Map<String, Map<String, String>> methodParameters = new HashMap<>(capacity);

            for (Map.Entry<String, String> entry : params.entrySet()) {
                String key = entry.getKey();
                String value = entry.getValue();
                addParameter(keyBit, valueMap, extraParam, methodParameters, key, value, false);
                // compatible with lower versions registering "default." keys
                if (key.startsWith(DEFAULT_KEY_PREFIX)) {
                    addParameter(
                            keyBit,
                            valueMap,
                            extraParam,
                            methodParameters,
                            key.substring(DEFAULT_KEY_PREFIX.length()),
                            value,
                            true);
                }
            }
            return new URLParam(keyBit, valueMap, extraParam, methodParameters, rawParam);
        } else {
```

方法级参数读取：`getMethodParameter(method,key)` 先严格执行 `getMethodParameterStrict`，取不到就回退 `getParameter(key)`；`getMethodParameterStrict` 先看 URL 是否有 `methods` 参数——若存在且不包含该方法返回 null；再查 `METHOD_PARAMETERS.get(key)` 的 method 值。因此：**URL 没有 `methods` 时，任意带 `.` 的 key 都可能被拆为 method.param；有 `methods` 时只收集声明的方法**（配置 `method.timeout` 时最好显式写 `methods`，避免被其他方法误解析或漏解析）：

```java
    /**
     * Get method related parameter. If not contains, use getParameter(key) instead.
     * Specially, in some situation like `method1.1.callback=true`, key is `1.callback`.
     *
     * @param method method name
     * @param key    key
     * @return value
     */
    public String getMethodParameter(String method, String key) {
        String strictResult = getMethodParameterStrict(method, key);
        return StringUtils.isNotEmpty(strictResult) ? strictResult : getParameter(key);
    }

    /**
     * Get method related parameter. If not contains, return null.
     * Specially, in some situation like `method1.1.callback=true`, key is `1.callback`.
     *
     * @param method method name
     * @param key    key
     * @return value
     */
    public String getMethodParameterStrict(String method, String key) {
        String methodsString = getParameter(METHODS_KEY);
        if (StringUtils.isNotEmpty(methodsString)) {
            if (!methodsString.contains(method)) {
                return null;
            }
        }

        Map<String, String> methodMap = METHOD_PARAMETERS.get(key);
        if (CollectionUtils.isNotEmptyMap(methodMap)) {
            return methodMap.get(method);
        } else {
            return null;
        }
    }
```

`URLParam.initMethodParameters(parameters)` 展示解析规则：有 `methods` 时按声明的 method 前缀（`method + "."`）扫描每个 key，取之后的部分作为 `realKey`；没有 `methods` 时按 key 第一个 `.` 切分 method/realKey（没有点的 key 不进入方法参数）；`URL.putMethodParameter` 只是 `methodParameters.computeIfAbsent(method).put(key,value)`：

```java
    public static Map<String, Map<String, String>> initMethodParameters(Map<String, String> parameters) {
        Map<String, Map<String, String>> methodParameters = new HashMap<>();
        if (parameters == null) {
            return methodParameters;
        }

        String methodsString = parameters.get(METHODS_KEY);
        if (StringUtils.isNotEmpty(methodsString)) {
            String[] methods = methodsString.split(",");
            for (Map.Entry<String, String> entry : parameters.entrySet()) {
                String key = entry.getKey();
                for (String method : methods) {
                    String methodPrefix = method + '.';
                    if (key.startsWith(methodPrefix)) {
                        String realKey = key.substring(methodPrefix.length());
                        URL.putMethodParameter(method, realKey, entry.getValue(), methodParameters);
                    }
                }
            }
        } else {
            for (Map.Entry<String, String> entry : parameters.entrySet()) {
                String key = entry.getKey();
                int methodSeparator = key.indexOf('.');
                if (methodSeparator > 0) {
                    String method = key.substring(0, methodSeparator);
                    String realKey = key.substring(methodSeparator + 1);
                    URL.putMethodParameter(method, realKey, entry.getValue(), methodParameters);
                }
            }
        }
        return methodParameters;
    }
```

`URL` 方法参数 getter：`URL.getMethodParameter(method,key[,default])` 委托 `urlParam.getMethodParameter`；`getMethodParameterStrict` 同理；`getMethodPositiveParameter` 取 `getMethodParameter` 后对非正数返回默认值（如 `getMethodPositiveParameter(method,key,default)`，在负载均衡权重/超时等场景避免 0/负数造成异常）；`getMethodParameterAndDecoded` 额外 URL decode。D1 的 `retries/loadbalance/timeout`、D6 的 `weight/warmup` 都通过这里读取：

```java
    public String getMethodParameter(String method, String key) {
        return urlParam.getMethodParameter(method, key);
    }

    public String getMethodParameterStrict(String method, String key) {
        return urlParam.getMethodParameterStrict(method, key);
    }

    public String getMethodParameter(String method, String key, String defaultValue) {
        String value = getMethodParameter(method, key);
        return StringUtils.isEmpty(value) ? defaultValue : value;
    }

```

`URLPlainParam`：继承 `URLParam`，构造时 `enableCompressed=false` 并在 `toURLPlainParam` 把 `urlParam.getParameters()` 复制到 `EXTRA_PARAMS`（BitSet 为空、关闭压缩），实现 `Serializable`；`URL.toSerializableURL()` 返回 `newURL(URLPlainParam.toURLPlainParam(urlParam))`（`ServiceConfigURL.newURL` 保留 attributes）；`URLParam` 明确注释不支持序列化（`DynamicParamTable` 与运行环境相关）。跨进程传 URL 时应 `toSerializableURL()` 或传字符串再 `URL.valueOf`：

```java
/**
 * Act like URLParam, will not use DynamicParamTable to compress parameters,
 * which can support serializer serialization and deserialization.
 * DynamicParamTable is environment hard related.
 */
public class URLPlainParam extends URLParam implements Serializable {

    private static final long serialVersionUID = 4722019979665434393L;

    protected URLPlainParam(
            BitSet key,
            int[] value,
            Map<String, String> extraParams,
            Map<String, Map<String, String>> methodParameters,
            String rawParam) {
        super(key, value, extraParams, methodParameters, rawParam);
        this.enableCompressed = false;
    }

    public static URLPlainParam toURLPlainParam(URLParam urlParam) {
        Map<String, String> params = Collections.unmodifiableMap(new HashMap<>(urlParam.getParameters()));
        return new URLPlainParam(
                new BitSet(), new int[0], params, urlParam.getMethodParameters(), urlParam.getRawParam());
    }
```

`URL` 的修改操作都是 COW：`addParameter(key,value)` 调 `urlParam.addParameter` 后 `returnURL(newParam)`；`addParameterIfAbsent/addParameters/addParametersIfAbsent` 同理；`removeParameter(s)/clearParameters` 返回新 URL；`setProtocol/setHost/setPort/setPath/setAddress` 修改 `URLAddress` 后 `returnURL(newAddress)`；若新旧对象引用相同，`returnURL` 直接返回 `this`（减少无变化构造）：

```java
    public URL addParameter(String key, String value) {
        URLParam newParam = urlParam.addParameter(key, value);
        return returnURL(newParam);
    }

    public URL addParameterIfAbsent(String key, String value) {
        URLParam newParam = urlParam.addParameterIfAbsent(key, value);
        return returnURL(newParam);
    }

    /**
     * Add parameters to a new url.
     *
     * @param parameters parameters in key-value pairs
     * @return A new URL
     */
    public URL addParameters(Map<String, String> parameters) {
        URLParam newParam = urlParam.addParameters(parameters);
        return returnURL(newParam);
    }

    public URL addParametersIfAbsent(Map<String, String> parameters) {
        URLParam newURLParam = urlParam.addParametersIfAbsent(parameters);
        return returnURL(newURLParam);
    }
```

`URL.equals/hashCode`：只比较/哈希 `URLAddress` 和 `URLParam`，`hashCode` 惰性缓存；**attributes 不参与**。`URLAddress.equals` 比较 protocol/username/password/path/host/port，`URLParam.equals` 比较参数/方法参数（`URLParam` 的 `equals`在 858+ 行）；因此只要不修改 address/param（它们 COW），把 URL 放入 Map/Set 安全；`ServiceConfigURL` 修改 attributes 返回新 URL，但新旧 URL 在 Map 中仍相等（identity 不含 attributes）；`URLBuilder` 原地改 attributes；所以不要把 attributes/ScopeModel 当 identity：

```java
    private volatile int hashCodeCache = -1;

    @Override
    public int hashCode() {
        if (hashCodeCache == -1) {
            hashCodeCache = Objects.hash(urlAddress, urlParam);
        }
        return hashCodeCache;
    }

    @Override
    public boolean equals(Object obj) {
        if (this == obj) {
            return true;
        }
        if (obj == null) {
            return false;
        }
        if (!(obj instanceof URL)) {
            return false;
        }
        URL other = (URL) obj;
        return Objects.equals(this.getUrlAddress(), other.getUrlAddress())
                && Objects.equals(this.getUrlParam(), other.getUrlParam());
    }
```

`attributes` 操作分三种实现：基类 `URL` 的 `putAttribute/removeAttribute/addAttributes` 原地改 Map 并返回 `this`；`ServiceConfigURL`（`URL.valueOf`/`URLBuilder.build` 返回的常用实现）override 为复制 attributes 后返回**新 ServiceConfigURL**（COW），但 `newURL(urlAddress,urlParam)` 会把当前 attributes Map 引用传给新 URL，且 `getAttributes()` 直接返回内部 Map（直接 `put` 会绕过 COW）；`URLBuilder` 的 `putAttribute/removeAttribute` 原地改 builder 自身（可变构造器）。`setScopeModel(scopeModel)` 就是调用 `putAttribute(CommonConstants.SCOPE_MODEL, scopeModel)`，对 ServiceConfigURL 会产生新对象；**attributes 不参与 equals/hashCode**，debug 时不要依赖 attributes 参与 URL 去重：

```java
    @Override
    public URL addAttributes(Map<String, Object> attributeMap) {
        Map<String, Object> newAttributes = new HashMap<>();
        if (this.attributes != null) {
            newAttributes.putAll(this.attributes);
        }
        newAttributes.putAll(attributeMap);
        return new ServiceConfigURL(getUrlAddress(), getUrlParam(), newAttributes);
    }

    @Override
    public ServiceConfigURL putAttribute(String key, Object obj) {
        Map<String, Object> newAttributes = new HashMap<>();
        if (attributes != null) {
            newAttributes.putAll(attributes);
        }
        newAttributes.put(key, obj);
        return new ServiceConfigURL(getUrlAddress(), getUrlParam(), newAttributes);
    }

    @Override
    public URL removeAttribute(String key) {
        Map<String, Object> newAttributes = new HashMap<>();
        if (attributes != null) {
            newAttributes.putAll(attributes);
        }
        newAttributes.remove(key);
        return new ServiceConfigURL(getUrlAddress(), getUrlParam(), newAttributes);
    }
```

---

## 四、解析、构造与字符串形态

**字符串解析**：`URL.valueOf(str)` → `URLStrParser.parseDecodedStr(str)`；`URL.valueOf(str, true)` → `parseEncodedStr`（`parseEncodedStr` 会先 decode URL body/params，再 `parseDecodedStr` 的逻辑）；`URL.cacheableValueOf(str)` 用 `cachedURLs`（LRU）缓存结果。`parseDecodedStr` 用第一个 `?` 切 body/params：有参数时 `pathEndIdx=indexOf('?')`，否则 `pathEndIdx=length`；`parseURLBody` 解析 protocol（支持 `://` 与 `:/`）、`username:password@`、IPv6 scope-id、host:port、path（去掉前导 `/`），忽略 `#` 之后，protocol 走 `URLItemCache.intern`、path 走 `URLItemCache.checkPath`，最终 `new ServiceConfigURL(...)`：

```java
    public static URL parseDecodedStr(String decodedURLStr) {
        Map<String, String> parameters = null;
        int pathEndIdx = decodedURLStr.indexOf('?');
        if (pathEndIdx >= 0) {
            parameters = parseDecodedParams(decodedURLStr, pathEndIdx + 1);
        } else {
            pathEndIdx = decodedURLStr.length();
        }

        String decodedBody = decodedURLStr.substring(0, pathEndIdx);
        return parseURLBody(decodedURLStr, decodedBody, parameters);
    }
```

**编码/解码**：`URL.encode(String)`/`decode(String)` 是 UTF-8 的 `URLEncoder/URLDecoder`；`URLStrParser.parseEncodedStr` 对 path/params 做 percent-decode（`decodeComponent`），`parseDecodedStr` 假定输入已解码；`URL.parseRawURLToArrays` 之类用于 raw URL 缓存/快速解析；`addParameterAndEncoded` 在加入前先 encode；读编码值用 `getParameterAndDecoded`。若把已编码值再次 `addParameterAndEncoded` 会二次编码，排查时打印 `getParameterAndDecoded` 与 `getRawParameter` 对照（`getParameter` 不自动 decode）。

**`URLBuilder`（可变构造器）**：继承 `ServiceConfigURL`，字段 `protocol/username/password/host/port/path/parameters/attributes/methodParameters`，无参构造初始化为空 map；构造器直接赋字段；`from(URL)` 复制所有字段（parameters/attributes 新建 HashMap 拷贝）；`build()` 校验 password 不能无 username、port 小于 0 修正为 0、path 循环去掉前导 `/`，返回 `new ServiceConfigURL(...)`（不保留 builder 自身后加入的 methodParameters，见下）：

```java
public final class URLBuilder extends ServiceConfigURL {
    private String protocol;

    private String username;

    private String password;

    // by default, host to registry
    private String host;

    // by default, port to registry
    private int port;

    private String path;

    private final Map<String, String> parameters;

    private final Map<String, Object> attributes;

    private Map<String, Map<String, String>> methodParameters;

    public URLBuilder() {
        protocol = null;
        username = null;
        password = null;
        host = null;
        port = 0;
        path = null;
        parameters = new HashMap<>();
        attributes = new HashMap<>();
        methodParameters = new HashMap<>();
    }
```

```java
    public static URLBuilder from(URL url) {
        String protocol = url.getProtocol();
        String username = url.getUsername();
        String password = url.getPassword();
        String host = url.getHost();
        int port = url.getPort();
        String path = url.getPath();
        Map<String, String> parameters = new HashMap<>(url.getParameters());
        Map<String, Object> attributes = new HashMap<>(url.getAttributes());
        return new URLBuilder(protocol, username, password, host, port, path, parameters, attributes);
    }

    public ServiceConfigURL build() {
        if (StringUtils.isEmpty(username) && StringUtils.isNotEmpty(password)) {
            throw new IllegalArgumentException("Invalid url, password without username!");
        }
        port = Math.max(port, 0);
        // trim the leading "/"
        int firstNonSlash = 0;
        if (path != null) {
            while (firstNonSlash < path.length() && path.charAt(firstNonSlash) == '/') {
                firstNonSlash++;
            }
            if (firstNonSlash >= path.length()) {
                path = "";
            } else if (firstNonSlash > 0) {
                path = path.substring(firstNonSlash);
            }
        }
        return new ServiceConfigURL(protocol, username, password, host, port, path, parameters, attributes);
    }
```

`URLBuilder` 的 `addParameter/removeParameter/clearParameters` 直接修改自己的 `parameters` 并返回 `this`；`addMethodParameter`/`addMethodParameterIfAbsent` 写 `methodParameters`（`URL.putMethodParameter`）供 builder 自身 `getMethodParameter` 读；**3.3.8 `build()` 只传 `parameters/attributes`，并未把 builder.methodParameters 合并进最终 URL**，所以用 builder 添加方法参数后 `build()` 得到的新 `ServiceConfigURL` 看不到这些方法参数——这是源码级易错点；需要方法级参数时用带 `methods` + `method.key` 的字符串解析/参数 map，或 `URL.valueOf()` 后对 `URL` 使用带完整键的 `addParameter`：

```java
    public URLBuilder addParameter(String key, String value) {
        if (StringUtils.isEmpty(key) || StringUtils.isEmpty(value)) {
            return this;
        }

        parameters.put(key, value);
        return this;
    }

    public URLBuilder addMethodParameter(String method, String key, String value) {
        if (StringUtils.isEmpty(method) || StringUtils.isEmpty(key) || StringUtils.isEmpty(value)) {
            return this;
        }
        URL.putMethodParameter(method, key, value, methodParameters);
        return this;
    }
```

**`ServiceConfigURL`（URL 默认实现）**：继承 `URL`，保存序列化/字符串/参数/identity 等缓存（`full/string/identity/parameter` 及 `urls/numbers/methodNumbers`），所有构造最终都组合 `PathURLAddress` + `URLParam.parse(parameters)`；`newURL(URLAddress,URLParam)` 返回新的 `ServiceConfigURL(urlAddress,urlParam,attributes)`（属性沿用当前 Map）；`addAttributes` 在这里也返回新 attributes Map（与服务端 `URL.addAttributes` 不同，需注意继承链）；`toSerializableURL` 等行为由父类实现：

```java
    public ServiceConfigURL(
            String protocol,
            String username,
            String password,
            String host,
            int port,
            String path,
            Map<String, String> parameters) {
        this(new PathURLAddress(protocol, username, password, path, host, port), URLParam.parse(parameters), null);
    }

    public ServiceConfigURL(
            String protocol,
            String username,
            String password,
            String host,
            int port,
            String path,
            Map<String, String> parameters,
            Map<String, Object> attributes) {
        this(
                new PathURLAddress(protocol, username, password, path, host, port),
                URLParam.parse(parameters),
                attributes);
    }

    @Override
    protected <T extends URL> T newURL(URLAddress urlAddress, URLParam urlParam) {
        return (T) new ServiceConfigURL(urlAddress, urlParam, attributes);
    }
```

**字符串输出**：`toString()` 隐藏 username/password 且附加参数（`buildString(false,true)`）；`toFullString()` 含身份（`buildString(true,true)`）；`toIdentityString()` 只含身份不含参数（`buildString(true,false)`）；`toParameterString()` 只参数；`toServiceString()` 含 service key 与参数；`toMap()/toOriginalMap()` 补特殊键；`toConfiguration()` 转 InmemoryConfiguration；`URL.toJavaURL()` 转 `java.net.URL`（不推荐用于 Dubbo 内部 URL，因 `java.net.URL` 对未知 protocol 需要 handler）。调试时建议同时打印 `url.toFullString()`、`url.getServiceKey()`、`url.getProtocolServiceKey()`（后者对非 consumer URL 追加 `+protocol`）；不要直接用 `toString()` 判断 identity（它不含 userinfo 且参数顺序/`rawParam` 可能不同）。

---

## 五、URL 如何穿过调用链

**Reference 阶段（D1/D4）**：`ReferenceConfig.createProxy` 用 `referenceParameters` 构造 `consumerUrl = new ServiceConfigURL("consumer", ...)`（path=interface，参数带 side=consumer? 等），`createInvoker` 用 `protocolSPI.refer(interfaceClass, curUrl)`（URL 的 protocol 决定 Protocol 实现）；多 registry 时用 `registryUrl.getParameter(CLUSTER_KEY, ZoneAwareCluster.NAME)` 选 Cluster；`getProxy` 调用 `proxyFactory.getProxy(invoker)`（URL `proxy` 参数决定代理实现，默认 javassist）。`ReferenceConfig` 的 consumerUrl 还会 `setScopeModel`、`setServiceModel`（attributes），并 publish service definition：

```java
        URL consumerUrl = new ServiceConfigURL(
                CONSUMER_PROTOCOL,
                referenceParameters.get(REGISTER_IP_KEY),
                0,
                referenceParameters.get(INTERFACE_KEY),
                referenceParameters);
        consumerUrl = consumerUrl.setScopeModel(getScopeModel());
        consumerUrl = consumerUrl.setServiceModel(consumerModel);
        MetadataUtils.publishServiceDefinition(consumerUrl, consumerModel.getServiceModel(), getApplicationModel());

        // create service proxy
        return (T) proxyFactory.getProxy(invoker, ProtocolUtils.isGeneric(generic));
```

**Directory/Registry 阶段**：`AbstractDirectory` 构造时从 `url` 移除 `REFER_KEY`/`MONITOR_KEY` 属性（`url.removeAttribute` 注意是原地 attributes 修改），取 `refer` attribute（若为 Map）作为 `queryMap`，并读取 `CONSUMER_URL_KEY`；否则用 `StringUtils.parseQueryString(url.getParameterAndDecoded(REFER_KEY))` 解析；`consumerUrl` 若不存在则用 `queryMap` 的 `register.ip`/`path`/`protocol` 等拼出，再 `addParameters(queryMap)`；这说明**同一个 registry URL 中嵌套了 REFER_KEY（参考参数）与 provider URL 信息**，Directory 必须把它们拆开，否则会把 registry 的 host/port/protocol 误当 provider 的：

```java
        this.url = url.removeAttribute(REFER_KEY).removeAttribute(MONITOR_KEY);

        Map<String, String> queryMap;
        Object referParams = url.getAttribute(REFER_KEY);
        if (referParams instanceof Map) {
            queryMap = (Map<String, String>) referParams;
            this.consumerUrl = (URL) url.getAttribute(CONSUMER_URL_KEY);
        } else {
            queryMap = StringUtils.parseQueryString(url.getParameterAndDecoded(REFER_KEY));
        }

        // remove some local only parameters
        applicationModel = url.getOrDefaultApplicationModel();
        this.queryMap =
                applicationModel.getBeanFactory().getBean(ClusterUtils.class).mergeLocalParams(queryMap);

        if (consumerUrl == null) {
            String host =
                    isNotEmpty(queryMap.get(REGISTER_IP_KEY)) ? queryMap.get(REGISTER_IP_KEY) : this.url.getHost();
            String path = isNotEmpty(queryMap.get(PATH_KEY)) ? queryMap.get(PATH_KEY) : queryMap.get(INTERFACE_KEY);
            String consumedProtocol = isNotEmpty(queryMap.get(PROTOCOL_KEY)) ? queryMap.get(PROTOCOL_KEY) : CONSUMER;

            URL consumerUrlFrom = this.url
                    .setHost(host)
                    .setPort(0)
                    .setProtocol(consumedProtocol)
                    .setPath(path);
            if (isUrlFromRegistry) {
                // reserve parameters if url is already a consumer url
                consumerUrlFrom = consumerUrlFrom.clearParameters();
            }
            this.consumerUrl = consumerUrlFrom.addParameters(queryMap);
        }
```

`RegistryDirectory.toInvokers` 对每个 provider URL `mergeUrl(providerUrl)`（合并 consumer query 参数、override configurators、本地参数）→ `getEffectiveProtocol` → 旧 map 复用或 `protocol.refer(serviceType, url)`；所以 provider Invoker 的 URL 是"provider 地址 + 合并后的参数"，并非原始 provider URL；排查“为什么 provider 侧 timeout/weight 与我配的不一样”要打印 `RegistryDirectory.mergeUrl` 后的 URL（参数优先级：override > -D > consumer > provider，D1 注释/源码常量可见）：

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

**Router 阶段**：`RouterChain.buildSingleChain(interfaceClass,url)` 通过 `ExtensionLoader.getActivateExtension(url, ROUTER_KEY)` 按 URL 的 `@Activate` 条件创建 Router/StateRouter（如 condition/tag/affinity/mesh 等）；`RouterChain.buildChain` 生成主备两条 `SingleRouterChain`；`AbstractDirectory.list` 把 `consumerUrl`（非 provider URL）传给 `singleChain.route`；路由规则里的 `method`/`arguments`/attachments/URL 参数均从这次 `invocation` 与 `consumerUrl` 读取；D1 的 `SingleRouterChain.simpleRoute` 展示执行顺序（StateRouter 先，Router 按 compareTo 优先级，short-circuit/needContinueRoute）。

**LoadBalance 阶段**：`AbstractClusterInvoker.initLoadBalance` 从 `invokers[0].getUrl().getMethodParameter(methodName, LOADBALANCE_KEY, DEFAULT_LOADBALANCE)` 读方法级 `loadbalance`（默认 random）；`AbstractLoadBalance.select` 单候选直接返回，多个候选交具体策略；`getWeight` 从 provider URL 取方法级 `weight`（缺省 100）、URL `warmup`（缺省 600000ms）和 `timestamp`，对启动未满 warmup 的节点按 `calculateWarmupWeight` 降权（最低 1）；**权重、预热、负载策略都能按 URL/方法覆盖**：

```java
    protected int getWeight(Invoker<?> invoker, Invocation invocation) {
        int weight;
        URL url = invoker.getUrl();
        if (invoker instanceof ClusterInvoker) {
            url = ((ClusterInvoker<?>) invoker).getRegistryUrl();
        }

        // Multiple registry scenario, load balance among multiple registries.
        if (REGISTRY_SERVICE_REFERENCE_PATH.equals(url.getServiceInterface())) {
            weight = url.getParameter(WEIGHT_KEY, DEFAULT_WEIGHT);
        } else {
            weight = url.getMethodParameter(RpcUtils.getMethodName(invocation), WEIGHT_KEY, DEFAULT_WEIGHT);
            if (weight > 0) {
                long timestamp = invoker.getUrl().getParameter(TIMESTAMP_KEY, 0L);
                if (timestamp > 0L) {
                    long uptime = System.currentTimeMillis() - timestamp;
                    if (uptime < 0) {
                        return 1;
                    }
                    int warmup = invoker.getUrl().getParameter(WARMUP_KEY, DEFAULT_WARMUP);
                    if (uptime > 0 && uptime < warmup) {
                        weight = calculateWarmupWeight((int) uptime, warmup, weight);
                    }
                }
            }
        }
        return Math.max(weight, 0);
    }
```

**Protocol/Transport 阶段**：`DubboProtocol.getClients` 从 URL 读 `connections`（缺省 0 表示共享连接）、`shareConnections`（缺省 `DEFAULT_SHARE_CONNECTIONS`，可由 application config 覆盖）；`connections>0` 时按 URL 的 connections 建独占连接，否则按 `url.getAddress()` 共享 `SharedClientsProvider`，多次 refer 增加引用计数；同理 `DubboInvoker` 用 URL 的 `timeout`/`payload`/`path`/`version`/`group`/`connections`，`ProtocolFilterWrapper` 用 `UrlUtils.isRegistry(url)` 决定是否包 Filter，`RouterChain/ExtensionLoader` 用 URL 参数激活扩展。URL 参数既控制 SPI 实现选择，也控制连接/线程/超时等运行时资源，改一个 URL key 可能影响多次真实请求：

```java
    private ClientsProvider getClients(URL url) {
        int connections = url.getParameter(CONNECTIONS_KEY, 0);
        // whether to share connection
        // if not configured, connection is shared, otherwise, one connection for one service
        if (connections == 0) {
            /*
             * The xml configuration should have a higher priority than properties.
             */
            String shareConnectionsStr = StringUtils.isBlank(url.getParameter(SHARE_CONNECTIONS_KEY, (String) null))
                    ? ConfigurationUtils.getProperty(
                            url.getOrDefaultApplicationModel(), SHARE_CONNECTIONS_KEY, DEFAULT_SHARE_CONNECTIONS)
                    : url.getParameter(SHARE_CONNECTIONS_KEY, (String) null);
            connections = Integer.parseInt(shareConnectionsStr);

            return getSharedClient(url, connections);
        }

        List<ExchangeClient> clients =
                IntStream.range(0, connections).mapToObj((i) -> initClient(url)).collect(Collectors.toList());
        return new ExclusiveClientsProvider(clients);
```

**参数查找顺序与特殊键**：URL 的 normal getter（如 `getProtocol/getHost/getPort/getPath/getUsername/getPassword`）走 `URLAddress`；`getParameter(key)` 走 `URLParam`；`getRawParameter(key)` 先处理 6 个特殊键再 fallback `URLParam`；`getMethodParameter` 先方法级 strict 再 URL 级；`getMethodPositiveParameter` 在非正数时返回默认值；`getParameter(key, Class)` 通过 `ConverterUtil` 类型转换；`URL.getParameter` 空字符串/缺失时使用默认值（`getParameter(key,default)` 用 `StringUtils.isEmpty` 判断）；`URL.valueOf` 的 `reserveParams` 只保留指定参数（其他清空）。排查配置不生效时按这个顺序核对：**consumer/provider URL → RegistryDirectory mergeUrl 后的 URL → method-level key → `methods` 声明 → 是否被 override/动态配置/本地参数覆盖**。

---

## 六、设计取舍与易错点

- **COW 不可变 vs attributes/Builder 的例外**：`URLAddress/URLParam` COW 使得 URL 可安全共享、做缓存 key、跨层传递且不会被下游修改；`ServiceConfigURL` 的 attributes 修改也是 COW（返回新 URL）但不参与 equals/hashCode：好处是避免 URL identity 因框架模型不同而分裂缓存，坏处是 identity 相同的两个 URL 可能有不同 ScopeModel/业务属性，缓存/Map 查找时只按 address+param 命中。例外是 `URLBuilder`（可变构造器）和直接改 `getAttributes()` 返回的内部 Map（绕过 COW）；`URL.setScopeModel` 对 ServiceConfigURL 会返回新 URL，别忽略返回值直接丢弃，否则以为设置生效（在 URLBuilder 上则原地生效）。
- **压缩参数性能 vs 可读/可序列化**：URLParam 压缩将高频 key 编码为 BitSet/数组，减少内存与 GC，且 Copy-on-Write 在添加少量参数时只复制数组/Map；但参数顺序/字符串输出需重建、`getParameters()` 需展开（可能产生临时 map）、`URLParam` 不能序列化（要 `URLPlainParam`），调试时不能依赖内部数组结构。3.3.8 的 3 层结构（URLAddress/URLParam/attributes）相比 2.x 的扁平字段/map 更复杂，读源码时要先分清 address（连接身份）与 param（治理参数）。
- **方法级参数解析歧义**：没有 `methods` 参数时，任何 `a.b` 形式 key 都会被当成方法 `a` 的参数 `b`，若 URL 里存在非方法参数的点号 key（如 metadata/扩展配置键），可能被误解析/方法级读取意外命中；反之声明 `methods` 后，未列出的方法参数会被忽略。实践：**显式声明 `methods`、方法级参数用明确 method 前缀**，避免用 `a.b` 作为普通业务参数名；排查 `getMethodParameter` 取不到时检查 `methods` 是否包含该方法、key 是否带对前缀、是否被 URL 级参数覆盖（回退顺序）。
- **URLBuilder 的 build() 丢方法参数（3.3.8 源码事实）**：`URLBuilder.addMethodParameter` 仅写 builder 自己的 `methodParameters`；`build()` 只把 `parameters/attributes` 交给 `ServiceConfigURL`。若你用 builder 创建 URL 并期望 `method.timeout` 生效，请在 parameters 中放 `"method.timeout"` 键或直接 `URL.valueOf` 解析；该行为可能是实现演进遗留，升级版本需复核（D3/D10 会把 URL/SPI/Adaptive 联动讲完）。
- **编码/序列化**：`URL.encode` 与 `parseEncodedStr`、`addParameterAndEncoded`、`getParameterAndDecoded` 成对使用，混用会导致双重编码/值不匹配；`URL.valueOf(str,true)` 与 `URL.valueOf(str,false)` 不能互换（未编码字符串用 encoded=true 会误解 percent/`+`）；把 URL 放进 DTO/缓存/数据库用 `toSerializableURL` 或字符串，不要直接序列化 `URLParam`（DynamicParamTable 与运行环境绑定）；`toString()` 隐藏 userinfo、`toFullString` 才含 userinfo，日志/告警需注意脱敏。
- **URL 作为身份与缓存 key**：`URL.equals/hashCode` 包含 `URLAddress`（protocol/user/pass/path/host/port）和 `URLParam`（参数/方法参数）但不含 attributes；同一个 URL 对象改 attributes 不改 identity，反之只改 protocol 或参数（COW 产生新对象）会改变 identity；`RegistryDirectory.urlInvokerMap`、`URL.cachedURLs`、各层缓存都以 URL 为 key，registry 合并 provider/consumer 参数后 URL 变化可能导致 Invoker 重建/连接复用/共享 count 变化，性能排查需观察 URL identity 是否抖动。
- **可读性与安全**：URL 包含 provider 地址/参数，直接日志打印可能泄漏 token/password（`toString()` 已隐藏 password/username，但 `toFullString()` 不隐藏）；`getBackupAddress/getBackupUrls` 从 `backup` 参数派生备用地址（见 `URLAddress`/`URL`）；`interface` 参数优先于 path（`getServiceInterface`），path 前导斜杠被规范化；构造 URL 时 `URLBuilder.build` 规范化 path/port，`URL.valueOf` 走 parser 也会 trim path 前导 `/`；手写字符串拼 URL 要 URL encode，避免 `?`/`&`/中文/空格破坏解析。

---

## 七、默认值、源码速查与面试/排障

### 7.1 默认行为速查（Dubbo 3.3.8）

| 项 | 默认/规则 | 源码位置 |
|---|---|---|
| URL 组成 | `URLAddress`（PathURLAddress：protocol/username/password/path/host/port）+ `URLParam`（KEY/VALUE/EXTRA_PARAMS/METHOD_PARAMETERS）+ `attributes` | `URL`、`PathURLAddress`、`URLParam` |
| 不可变/COW | address/param COW，修改返回新 URL；`returnURL` 引用相同则返回 `this`；ServiceConfigURL 的 attributes 操作返回新 URL（不参与 equals）；URLBuilder 的 put/removeAttribute 原地修改 builder；`getAttributes()` 暴露内部 Map | `URL.returnURL/addParameter`、`ServiceConfigURL.putAttribute/removeAttribute/addAttributes`、`URLBuilder` |
| 解析 | `valueOf(str)`→`parseDecodedStr`；`valueOf(str,true)`→`parseEncodedStr`；`cacheableValueOf` LRU；params 支持 `&`/`;`、无 `=` 时 value=key；`#` 后忽略；path 去前导 `/`；protocol intern/path/param LRU | `URL`、`URLStrParser`、`URLItemCache` |
| 字符串输出 | `toString` 不含 userinfo+含参数；`toFullString` 含 userinfo；`toIdentityString` 仅身份不含参数；`toParameterString` 仅参数；`toMap` 补 protocol/username/password/host/port/path/address 特殊键 | `URL` |
| 参数读取 | `getParameter` URLParam；`getRawParameter` 特殊键合成；`getMethodParameter` 方法级 strict 回退 URL 级；`getMethodParameterStrict` 有 `methods` 时要求声明；`getMethodPositiveParameter` 非正数返回默认值；`getParameter(key,Class)` ConverterUtil 转换 | `URL`、`URLParam` |
| 方法参数 | `METHOD_PARAMETERS`：`key→(method→value)`；无 `methods` 时任意 `a.b` 拆为 method.param；有 `methods` 只收集声明前缀；`getMethodParameterStrict` 受 `methods` 过滤 | `URLParam.initMethodParameters`、`getMethodParameter*` |
| 序列化 | `URLParam` 不可序列化（DynamicParamTable 环境相关）；`toSerializableURL()`→`URLPlainParam`（关闭压缩）；跨进程传字符串/URLPlainParam | `URLParam` 注释、`URLPlainParam`、`URL.toSerializableURL` |
| 构造器 | `URLBuilder` 可变、继承 ServiceConfigURL；`from(URL)` 复制；`build()` 返回 ServiceConfigURL（path 去前导 `/`、port≥0、password 无 username 抛错）；3.3.8 `addMethodParameter` 的 map 不会被 `build()` 合并 | `URLBuilder` |
| identity | `equals/hashCode` 只含 URLAddress+URLParam，不含 attributes；`URLParam` 含参数/方法参数；hashCode 惰性缓存 | `URL.equals/hashCode`、`URLAddress.equals` |
| URL 作为 SPI 配置 | protocol→Protocol、proxy→ProxyFactory、cluster→Cluster、loadbalance→LoadBalance（方法级）、router→RouterFactory/Activate、registry→Registry、serialization→Serialization 等；`@Activate` 按 URL 条件激活 Filter/Router | `URL`、各 SPI `@Adaptive`/`getActivateExtension`、`ReferenceConfig`、`AbstractDirectory`、`AbstractLoadBalance`、`DubboProtocol` |

### 7.2 排障清单：URL 相关的问题先查什么

- **配置不生效**：先打印该层 URL（`toFullString`/`toMap`/`getParameters`）确认 key 是否存在、值是什么；检查方法级参数是否因 `methods` 未声明被忽略、是否被 URL 级同名参数回退、是否被动态 override/RegistryDirectory.mergeUrl/本地参数覆盖；检查 key 拼写与来源（`-D`/环境变量/annotation/properties/registry config）；`getMethodPositiveParameter` 会把 0/负数替换默认值，timeout/weight 设 0 可能表现成默认行为。
- **URL 解析异常/乱码**：确认输入是 encoded 还是 decoded（`URL.valueOf(str,true/false)` 不能混用）；检查 `%`/`+`/中文/`&`/`;`/`#`/`?` 是否需要 `URL.encode`；path 前导 `/` 会被去掉、host 为空/端口 0 的处理；IPv6 scope-id 由 parser 特殊处理；`toString` 不含 userinfo，`toFullString` 才含，日志中缺失 username/password 不一定是解析丢；`addParameterAndEncoded` 与 `getParameterAndDecoded` 要成对。
- **URL 作为 key 的缓存问题**：确认是否修改了 URL 的 address/param（COW 才变 identity）还是只改 attributes（不改 identity）；`URLBuilder` 的 build 返回新对象，而 builder 本身继承 URL 也可以被当 URL 用；attributes 共享可能导致跨调用污染（scopeModel/serviceModel）；缓存的 URL 文本、rawParam、methodParameters 变动时检查 `URLParam` 的 COW 是否真的生成新对象（add 相同值/remove 不存在参数可能返回 `this`）。
- **SPI/Filter/Router 不加载**：看 URL 是否有对应键（`protocol`/`cluster`/`loadbalance`/`filter`/`router`），`@Activate` 条件（group/value/order）是否匹配；URL 中 `-filter`/`filter` 值/ExtensionLoader 激活规则（D3）；`ProtocolFilterWrapper` 对 registry URL 不建 consumer Filter，实际建在 provider URL；`RouterChain` 的 RouterFactory 激活依赖 URL 参数；方法级参数需要 `methods` 或正确 `method.key`。
- **序列化/跨进程**：直接 Java 序列化 `URL` 发现 `URLParam`/DynamicParamTable 问题，改 `toSerializableURL()` 或字符串；序列化后 attributes 可能含 ScopeModel/ServiceModel（不可/不应跨进程）；`URLPlainParam` 只保留普通/方法参数（无压缩），反序列化后 `URL` 仍可用；检查是否使用 `URL.valueOf` 重建并 `setScopeModel`（新对象 attributes 不一定恢复）。

### 7.3 面试速答

| 问题 | 答题要点 |
|---|---|
| Dubbo URL 是什么？为什么用它？ | 统一配置载体：地址（protocol/user/pass/host/port/path）+ 参数（普通/方法级）+ attributes（框架模型）；贯穿 Proxy/Cluster/Directory/Router/LoadBalance/Filter/Protocol，被 Adaptive 选 SPI、被 Activate 激活扩展、作为 RegistryDirectory 缓存 key；替代每层私有配置对象，代价是弱类型/拼写错误难发现。 |
| 3.3.8 的 URL 内部结构？ | `URL` = `URLAddress`（`PathURLAddress`）+ `URLParam`（BitSet/value 压缩 + EXTRA_PARAMS + METHOD_PARAMETERS）+ `attributes`；`URLAddress/URLParam` COW，`attributes` 可变；`URLParam` 不可序列化，`URLPlainParam`/`toSerializableURL` 可序列化。 |
| URL 是线程安全的不可变对象吗？ | 类注释写 Immutable/ThreadSafe；address/param 是 COW 不可变语义，修改返回新 URL（returnURL 无变化复用 this）；ServiceConfigURL 的 put/removeAttribute 也返回新 URL，URLBuilder 的 put/removeAttribute 原地修改 builder，getAttributes() 返回内部 Map（直接改绕过 COW）；equals/hashCode 只含 address/param，不含 attributes；由同一 URL 派生 address/param 的新 URL 共享原 attributes Map 引用。 |
| 方法级参数如何解析/覆盖？ | `URLParam.METHOD_PARAMETERS` 存参数名→方法→值，key 为 `method.key`；若 URL 带 `methods` 只收集声明方法，否则任意含点 key 都拆；`getMethodParameterStrict` 受 `methods` 约束，`getMethodParameter` 找不到回退 URL 级，`getMethodPositiveParameter` 非正数返回默认；典型例子 `timeout`/`retries`/`loadbalance`/`weight`。 |
| URLBuilder 与 URL 的区别？ | URLBuilder 是可变 builder（继承 ServiceConfigURL），`from` 拷贝，`set*`/`addParameter` 链式原地改，`build()` 生成 ServiceConfigURL（规范 path/port/username）；3.3.8 `addMethodParameter` 写入 builder 的 methodParameters 但 `build()` 不合并到最终参数（易错点）；URL 自身 COW 修改返回新对象。 |
| URL 怎么选 SPI/扩展？ | `@Adaptive` 方法参数 URL：protocol/registry/proxy/cluster/loadbalance/serialization 等键决定实现；`@Activate` 按 URL 的参数/group/order 激活 Filter/Router；`AbstractClusterInvoker.initLoadBalance` 读方法级 loadbalance；`RouterChain.buildSingleChain` 用 `getActivateExtension(url, ROUTER_KEY)`；`ReferenceConfig` 用 URL protocol/cluster/proxy。 |
| URL 作为 Map key 有什么坑？ | equals/hashCode 只含 URLAddress+URLParam，不含 attributes；只有在 address/param 变化（COW 新对象）时 identity 变，改 attributes 不改 key；attributes 共享可变，ScopeModel/ServiceModel 不适合作为 identity；`RegistryDirectory.urlInvokerMap`、`URL.cacheableValueOf` 缓存依赖这个语义。 |
| URL 字符串解析/编码注意什么？ | `URLStrParser` 处理 protocol://user:pass@host:port/path?params，path 去前导 `/`、ignore `#`、params `&`/`;`、无 `=` value=key；`valueOf(str,encoded)` 区分已编码/未编码，`parseEncodedStr` percent-decode，`URL.encode/decode` UTF-8；`addParameterAndEncoded` 与 `getParameterAndDecoded` 成对，`cacheableValueOf` LRU 缓存；`toFullString` 含 userinfo，`toString` 隐藏。 |

---

## 八、写在最后

读完 D2 记住三层：**地址层（URLAddress/PathURLAddress）放 protocol/user/pass/host/port/path；参数层（URLParam）放普通参数、方法级参数、压缩表；属性层（attributes）放 ScopeModel/ServiceModel 等可变上下文**。URL 是 Dubbo 的配置总线：从 `ReferenceConfig` 生成 consumer URL，到 `RegistryProtocol` 构造 registry URL 与 directory，`AbstractDirectory` 拆 `REFER_KEY` 得到 consumer/query 参数，`RegistryDirectory` 合并 provider/consumer URL 后 `protocol.refer`，再到 `RouterChain`/`LoadBalance`/`Filter`/`Protocol` 用 URL 的键激活扩展和读取运行时参数，最终 provider URL 的 `timeout/weight/connections/...` 决定调用行为。记住 3.3.8 的 5 个细节：URL address/param 是 COW、attributes 可变且不进 equals/hashCode；URLParam 带压缩/方法参数/不可序列化（序列化走 URLPlainParam/toSerializableURL）；`URL.valueOf` 解析 vs `URLBuilder.build` 构造（build 不合并 builder 的 methodParameters）；方法级参数用 `methods` + `method.key`，读取有 strict→URL 级回退/`getMethodPositiveParameter`；`toMap` 会补特殊键而 `getParameters` 不会，`toString` 隐藏 userinfo。

下一篇 **D3 · SPI 与自适应扩展点**：从 `ExtensionLoader` 三重缓存（extensionInstances/adaptiveExtension/activateExtensions 或 3.x 新版结构）、`@SPI` 默认值、`@Adaptive` 动态生成/方法级 URL 参数、`@Activate` 排序与 URL 条件、Wrapper/AOP 机制、`ExtensionScope`/`ScopeModel` 在 3.x 的变化，讲清楚为什么 D1/D2 里的 URL key 能变出 Protocol/Cluster/LoadBalance/Filter/Router。

> **本文校验**：Apache Dubbo Java 3.3.8（tag `3.3.8`，commit `8307abdbdb970602acb420c1655ea7aace8bf00a`，tag 对象 `b8b9693ad362bbad24ed980a9955ebf4a45b11c5`）；代码片段来自 3.3.8 源码节选，依据包括 `URL`、`URLAddress`、`PathURLAddress`、`URLParam`、`URLPlainParam`、`URLBuilder`、`URLStrParser`、`ServiceConfigURL`、`URLItemCache`、`URLAddress`、`URL` 构造/解析/方法参数/attributes/equals/Getters、`AbstractDirectory`、`RegistryDirectory`、`AbstractLoadBalance`、`DubboProtocol`、`ReferenceConfig` 等；默认值/方法参数规则以 `CommonConstants`/`Constants` 与源码实现为准。
