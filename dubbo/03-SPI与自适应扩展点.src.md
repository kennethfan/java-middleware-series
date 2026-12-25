# Dubbo 源码深挖 ③/10 · SPI 与自适应扩展点：ExtensionLoader、@Adaptive、@Activate 与 ScopeModel

**Dubbo 3.3.8 的扩展体系是"一套 SPI 容器 + 三种声明 + 两种代理 + 四层 Scope"：** 扩展接口标 @SPI（可带默认实现名与 ExtensionScope，默认 APPLICATION）；实现类通过 META-INF/dubbo/internal/（框架内部，最高优先、不允许用户覆盖）、META-INF/dubbo/（正常，可覆盖）、META-INF/services/（JDK ServiceLoader 兼容，最低优先、可覆盖）三个目录的 name=className 文件注册；ExtensionLoader 为该 SPI 建立 cachedClasses（name→Class 的 Holder，带 ReentrantLock 双重加载）、cachedInstances（name→带包装实例的 Holder，wrap=false 用 name_origin 缓存原始实例）、extensionInstances（Class→未包装实例，Scope 内共享）、cachedAdaptiveInstance/cachedAdaptiveClass、cachedActivates/cachedActivateGroups/cachedActivateValues、cachedWrapperClasses、exceptions 等缓存；**自适应扩展**分两类：实现类自身标 @Adaptive（如 AdaptiveExtensionInjector）则直接作为该 SPI 的自适应实现（只能有一个，重复抛错），否则 AdaptiveClassCodeGenerator 为接口生成 &lt;接口简单名&gt;$Adaptive 类（如 Protocol$Adaptive，用 Compiler SPI 编译/实例化，Native Image 时加载预生成类）——@Adaptive 方法会从 **URL 参数** 选扩展名：先看方法参数里有没有 URL（或参数对象上 getUrl()/其它返回 URL 的 getter）；有 Invocation 参数就用 url.getMethodParameter(methodName, key, default)，否则 url.getParameter(key, default)；key 为 @Adaptive 指定的值，未指定则把接口简单名 camelCase 拆点（Protocol→protocol，Cluster→cluster）；key 为 protocol 时优先 url.getProtocol()；找不到取值且接口 @SPI 有默认名时用默认名，仍为空就 IllegalStateException；非 @Adaptive 方法在生成类中直接抛 UnsupportedOperationException；最终通过 ScopeModelUtil.getOrDefault(url.getScopeModel(), 接口.class).getExtensionLoader(接口).getExtension(extName) 获取实现并调用。**激活扩展**用 @Activate（group 匹配分组、value 匹配 URL 参数/任意方法级参数，支持 key:value 精确匹配、order 排序、旧 before/after 兼容、onClass 控制类存在才加载）；getActivateExtension(url, key, group) 先扫 cachedActivates 按 group/value 过滤出自动激活集合，合并 URL 显式 key 列表（支持 -name 排除、-default 禁用全部默认、default 占位控制显式前后顺序），以 ActivateComparator（order、before/after、同 order 用类名打破平局）排序返回。**包装（AOP）**：任何实现类只要有"唯一参数为 SPI 接口类型"的构造器就被识别为 Wrapper（如 ProtocolFilterWrapper/ProtocolListenerWrapper），getExtension(name) 在返回前按 WrapperComparator（@Wrapper.order 或 @Activate.order，同 order 用 comparator 保证不相等）排序后**反向**包成洋葱；@Wrapper(matches/mismatches) 可限定包装的扩展名；getExtension(name, false) 可绕过包装取原始实例。**依赖注入与生命周期**：ExtensionLoader 扫描实现类的 public 单参 setter（跳过基本类型、@DisableInject、ScopeModelAware/ExtensionAccessorAware 的 setter），通过 ExtensionInjector SPI 注入依赖；AdaptiveExtensionInjector（自身 @Adaptive）收集 spi、scopeBean 等注入器，SpiExtensionInjector 对任意有实现类的 SPI 返回其 getAdaptiveExtension()，Spring 环境还提供 scopeBean（把 Spring Bean 注入扩展）；实例创建按 postProcessBeforeInitialization → injectExtension → postProcessAfterInitialization →（若实现 Lifecycle）initialize 顺序，Wrapper 包完后也会再走 postprocess/inject；ExtensionPostProcessor 可介入所有扩展实例；ExtensionAccessorAware 在 after 阶段拿到 ExtensionDirector。**四层 Scope（3.x 重点）**：ExtensionScope = FRAMEWORK（全框架/多应用共享，只能拿 FrameworkModel）、APPLICATION（一应用多模块共享，默认）、MODULE（每模块独立）、SELF（特殊 SPI 每 scope 自己创建，如 ExtensionInjector）；ExtensionDirector 按 FrameworkModel → ApplicationModel → ModuleModel 组成父子链，持有 extensionLoadersMap/extensionScopeMap，getExtensionLoader 先查本地，再查 parent（除 SELF），最后只在当前 scope 与 @SPI.scope 匹配时创建；因此 ExtensionLoader.getExtensionLoader(Protocol.class) 从模块拿到的可能与应用/框架主任共享同一实例，且**不要再用静态 ExtensionLoader.getExtensionLoader**（已 @Deprecated，仅委托 ApplicationModel.defaultModel().getDefaultModule()）。**默认值**：@SPI 默认 scope=APPLICATION、value=""（无默认名）；Protocol=dubbo/FRAMEWORK、ProxyFactory=javassist/FRAMEWORK、LoadBalance=random（@Adaptive("loadbalance")）、Cluster=failover（join 上 @Adaptive 无值→读 cluster）；@Adaptive 生成类在 ExtensionLoader 中懒生成/缓存；ExtensionLoader 读资源用 SoftReference 的 urlListMapCache，资源按加载策略排序（internal→dubbo→services），重复扩展名在非 override 策略下抛 IllegalStateException。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Dubbo 子系列 10 篇（核心 5 + 扩展 5），本文第 3 篇（核心）：SPI 与自适应扩展点。源码锁定 **Apache Dubbo Java 3.3.8**（tag 3.3.8，commit 8307abdbdb970602acb420c1655ea7aace8bf00a，tag 对象 b8b9693ad362bbad24ed980a9955ebf4a45b11c5，发布日期 2026-12-21）。D1 调用主链；D2 URL；D3 SPI/Adaptive/Activate；D4 export/refer；D5 集群；D6 负载均衡；D7 协议；D8 序列化；D9 超时/线程池；D10 治理/生产。
>
> **先纠正七个误区**：① "SPI 就是 Java ServiceLoader 换个名字"——Dubbo SPI 有 @SPI 默认值、@Adaptive URL 自适应选择、@Activate 按 group/value/order 批量激活、Wrapper 自动 AOP、setter 依赖注入、Scope 隔离、带原因的异常诊断；META-INF/services/ 只是兼容 JDK 的加载目录之一（最低优先），Dubbo 主目录是 META-INF/dubbo/ 与 META-INF/dubbo/internal/。② "@Adaptive 只能标在接口方法上"——@Adaptive 可标在**类**上（该类自身作为自适应实现，如 AdaptiveExtensionInjector，每个 SPI 只能有一个）或方法上（代码生成 &lt;Simple&gt;$Adaptive）；标注在类上时不会被当作普通扩展名注册，而是放进 cachedAdaptiveClass。③ "@Adaptive 生成类会遍历参数找 URL/反射调用任意对象"——代码生成器只接受方法参数中的 URL，或参数对象上 public 无参返回 URL 的 getter（优先 getUrl()，否则第一个找到的）；若两者都没有，生成阶段直接 IllegalStateException；有 Invocation 参数时用 url.getMethodParameter(methodName,key,default)，没有则 url.getParameter(...)；无值 @Adaptive 的 key 由接口名 camelCase 拆点（LoadBalance 未显式时会是 load.balance），Protocol/Cluster 则得到 protocol/cluster；Protocol 特殊地直接取 url.getProtocol()。④ "getExtension 每次都 new / 包装链每次重建"——getExtension(name) 结果缓存在 cachedInstances（Holder 双重检查，wrap=false key 加 _origin）；raw 实例按 Class 缓存在 extensionInstances，wrapper 链在首次构建时按 WrapperComparator 排序、@Wrapper 匹配并包好（getExtension(name,true) 缓存最终包装实例）；getExtension(name,false) 才返回未包装 raw；Wrapper 链中有 @Wrapper(matches/mismatches) 过滤；生命周期 initialize 在包装完成之后调用。⑤ "@Activate 只看注解顺序，与 URL 无关"——getActivateExtension(url,key,group) 用 cachedActivateGroups 匹配 group、cachedActivateValues 匹配 value（URL 参数或 URL 任意方法级参数，key:value 精确匹配），再与 URL 显式 key 列表合并（-name 排除、-default 关自动激活、default 占位），最后按 ActivateComparator 排序（order、旧 before/after、同 order 按类名比较；不是简单注解声明顺序）。⑥ "Wrapper 就是 Filter，@SPI/@Adaptive/@Activate 三个注解一样"——@SPI 声明扩展点（默认名 + Scope），@Adaptive 声明"按 URL 在运行时选实现"（生成方法代理），@Activate 声明"满足 group/URL 条件时被批量激活"（Filer/Router 链等）；Wrapper 是"实现类有单参数 SPI 构造器 + 可选 @Wrapper 注解"的隐式 AOP 包装，与 Filter 不是同一机制（Filter 只是被 @Activate 激活并包成链的 SPI 之一）。⑦ "SPI 实例在进程里只有一份/没有 Scope 概念"——3.x 默认 @SPI(scope=APPLICATION)，由 ExtensionDirector 父子链按 Framework/Application/Module 共享或隔离，ExtensionScope.SELF 如 ExtensionInjector 每个 scope 自建；ScopeModel 由 URL/容器传入，生成的自适应类用 ScopeModelUtil.getOrDefault(url.getScopeModel(), 接口.class) 获取 ExtensionLoader；静态 ExtensionLoader.getExtensionLoader 已废弃；直接把 2.x 的"全局静态 ExtensionLoader"经验套到 3.3.8 会在多应用/多模块/多 Scope 下出现实例隔离/注入错误。

---

## 一、三种扩展声明与作用

| 注解 | 位置 | 作用 | 典型例子 |
|---|---|---|---|
| @SPI | 接口 | 声明这是 Dubbo SPI；value 默认扩展名、scope 默认 APPLICATION（FRAMEWORK/APPLICATION/MODULE/SELF） | Protocol @SPI("dubbo", scope=FRAMEWORK)、LoadBalance @SPI("random")、Cluster @SPI("failover") |
| @Adaptive | 类或方法 | 类：该类是自适应实现（每 SPI 至多一个）；方法：生成 &lt;接口&gt;$Adaptive，按 URL 参数选择扩展名 | Protocol.export/refer、LoadBalance.select @Adaptive("loadbalance")、ProxyFactory.getProxy @Adaptive({PROXY_KEY})、AdaptiveExtensionInjector 类级 @Adaptive |
| @Activate | 类或方法 | 批量激活：group 匹配入口组；value 匹配 URL 参数（或任意方法级参数，key:value 精确匹配）；order 排序；before/after 旧兼容；onClass 控制依赖类存在才加载 | ProtocolFilterWrapper @Activate(order=100)、Filter/FilterChain、Router 等 |
| @Wrapper | 类 | 包装器匹配：matches/mismatches 扩展名、order 排序；普通类有单参数 SPI 类型构造器也自动识别为 Wrapper | ProtocolFilterWrapper 等 |

```java
public @interface SPI {

    /**
     * default extension name
     */
    String value() default "";

    /**
     * scope of SPI, default value is application scope.
     */
    ExtensionScope scope() default ExtensionScope.APPLICATION;
}
```

Activate 的其余属性：before/after（旧顺序，deprecated）、order（默认 0，越小越前）、onClass（所有类存在才 loadClassIfActive 返回 true）；getActivateExtension 对 group 为空时返回 true、value 为空时无条件激活（只要 group 匹配）；value="key" 要求 URL 参数或任意方法级参数非空，value="key:value" 要值精确相等；isActive 会先 url.getParameter(key)，为空再 url.getAnyMethodParameter(key)。ActivateComparator 比较：先看是否 before/after 适用于对方扩展名，再 order，同 order 用类简单名比较避免 TreeMap 相等冲突；onClass 不满足的扩展在 loadClass 时被跳过（不进入缓存，不报错）。

**为什么要有三个注解而不是一个**：@SPI 是声明（这个接口是扩展点、默认实现、作用域）；@Adaptive 是"选择策略"（运行时怎么从 URL 决定用哪个实现，既可代码生成也可手写）；@Activate 是"装配策略"（什么时候把哪些实现按什么顺序组成链）。以 D1 的 Protocol 为例：Protocol 接口 @SPI("dubbo") + export/refer 方法 @Adaptive → 生成 Protocol$Adaptive，调用 refer 时按 URL protocol 选 DubboProtocol（dubbo://）或 TripleProtocol（tri://）；而 ProtocolFilterWrapper 通过构造器 ProtocolFilterWrapper(Protocol) 被识别为 Wrapper，自动包在每个协议实现外；Filter 实现（如 ContextFilter、ExceptionFilter）通过 `@Activate(group=CONSUMER/PROVIDER, order=...)` 被 DefaultFilterChainBuilder 收集，形成 consumer/provider 过滤链。三者职责正交，混用会导致扩展不可预测：把实现类写成 @Adaptive 会绕过普通 name 注册（每 SPI 只能一个且不再是按 name 选的普通扩展）；把 Filter 的 group 写错则 getActivateExtension 直接过滤掉；把 @SPI 漏写则 ExtensionDirector.getExtensionLoader 抛 "not annotated with @SPI"。

---

## 二、ScopeModel 与 ExtensionDirector：SPI 实例的作用域

ExtensionScope：FRAMEWORK（全框架共享，只能获取 FrameworkModel）、APPLICATION（同一应用的所有模块共享，默认）、MODULE（每模块独立，可拿三层模型）、SELF（特殊 SPI 每 scope 自己创建，如 ExtensionInjector）：

```java
public enum ExtensionScope {

    /**
     * The extension instance is used within framework, shared with all applications and modules.
     *
     * <p>Framework scope SPI extension can only obtain {@link FrameworkModel},
     * cannot get the {@link ApplicationModel} and {@link ModuleModel}.</p>
     *
     * <p></p>
     * Consideration:
     * <ol>
     * <li>Some SPI need share data between applications inside framework</li>
     * <li>Stateless SPI is safe shared inside framework</li>
     * </ol>
     */
    FRAMEWORK,
```

ExtensionDirector 持 extensionLoadersMap（Class→ExtensionLoader）与 extensionScopeMap（Class→scope），getExtensionLoader(type)：校验类型是接口且带 @SPI → 本地 map 查 → 若 scope==SELF 则用 createExtensionLoader0 立即建 → 否则查 parent.getExtensionLoader(type) → 父链也没有且当前 director 的 scope 与 @SPI.scope 匹配才创建。FrameworkModel/ApplicationModel/ModuleModel 各有 director，因此 APPLICATION SPI 由 ApplicationDirector 持有、模块共享；MODULE 由每个 ModuleDirector 持有；FRAMEWORK 由 FrameworkDirector 持有；URL/自适应生成类经 ScopeModelUtil.getOrDefault(url.getScopeModel(), 接口.class) 获取 extension loader。

3.x 中 ExtensionLoader.getExtensionLoader 静态方法已 @Deprecated，只委托 ApplicationModel.defaultModel().getDefaultModule().getExtensionLoader(type)；ExtensionLoader 构造器改为包级私有，必须经 ExtensionDirector/ScopeModel 获取；ExtensionPostProcessor 列表和 ScopeModel 由 director 持有，ScopeModelAware/ExtensionAccessorAware 负责给扩展实例注入模型/director；`ScopeModel.getClassLoaders()` 用于 SPI 资源扫描，避免串 classloader；ExtensionPostProcessor 可在初始化前后替换实例（Spring 的 ScopeBeanExtensionInjector、Scope/模型注入都基于此）。

**Scope 选择对实例的影响（举例）**：同一 JVM 里有两个 ApplicationModel（例如多租户/多应用测试）时，FRAMEWORK 的 Protocol/ProxyFactory 共享同一 ExtensionLoader/实例，APPLICATION 的 LoadBalance/Cluster/Filter 在各自应用内共享、跨应用隔离；若某 SPI 标 MODULE，每个 ModuleModel 的 getExtensionLoader 会创建自己的 loader（实例独立），适合携带模块级配置/状态的扩展。ScopeModelAware 扩展在 ScopeModel 变化时会收到 setScopeModel 回调（具体由 ExtensionPostProcessor/ScopeModelAccessor 实现）；ExtensionAccessorAware 扩展拿到 ExtensionAccessor（通常是 ExtensionDirector）后可继续 getExtensionLoader 获取其它 SPI。URL.getScopeModel()（D2 的 attributes）决定自适应生成类从哪个 ScopeModel 取 ExtensionLoader；若 URL 没有 ScopeModel，ScopeModelUtil.getOrDefault 取默认模型，跨应用/模块使用裸 URL 可能拿到错误 Scope 的实现；插件/三方扩展拿不到预期 Scope 时先检查 URL 的 ScopeModel 与创建 URL 的模型，而不是只查 SPI 文件。

把四个 Scope 的影响压缩成一张"实例归属表"，排查"同一个 SPI 为什么拿到两个不同实例"时先对表：

| Scope | ExtensionLoader 由谁持有 | 实例共享范围 | 典型 SPI / 注意 |
|---|---|---|---|
| FRAMEWORK | FrameworkDirector | 整个框架共享，跨 Application 复用 | Protocol、ProxyFactory；只能拿 FrameworkModel，不能拿应用/模块模型 |
| APPLICATION（默认） | ApplicationDirector | 同一应用的所有 Module 共享 | LoadBalance、Cluster、Filter 等绝大多数 SPI；跨应用隔离 |
| MODULE | 每个 ModuleDirector | 每个模块独立 | 适合携带模块级配置/状态的扩展；URL 的 ScopeModel 必须指向正确模块 |
| SELF | 每个 scope 自己创建 | 不共享，随所在 scope 存在 | ExtensionInjector 等特殊 SPI；获取时立即 createExtensionLoader0 |

**为什么默认是 APPLICATION 而不是单例**：把"进程级共享"改成"应用级共享"后，同一 JVM 里多应用/多租户不会互相污染扩展状态；需要跨应用共享的无状态 SPI（如协议实现）才显式标 FRAMEWORK，需要模块隔离的才标 MODULE。ExtensionDirector 的"先本地查 → 再 parent 查 → 最后按 scope 创建"就是这条规则的实现；父子链让子 director 能复用父 scope 的 loader，而不会反向污染父链。

---

## 三、ExtensionLoader 的缓存、加载与错误诊断

![Dubbo SPI 加载、自适应与激活](03-SPI与自适应扩展点-figs/fig1-spi-extension.png)

![一次 getExtension 的加载、缓存与装配时序](03-SPI与自适应扩展点-figs/fig2-extension-load.png)

图 1 是 SPI 全貌的知识地图；图 2 把"一次 getExtension(name) 到底发生了什么"按时间顺序拆开：先查 cachedInstances，未命中再保证 cachedClasses 已加载（internal → dubbo → services），把每个类分成 Adaptive/Wrapper/普通扩展，创建 raw 实例、注入属性、经过 ExtensionPostProcessor，需要时按 WrapperComparator 倒序包成 AOP 链，最后 Lifecycle.initialize() 并缓存。两张图的关系是"地图 + 一次装配的慢动作"：图 1 回答有哪些机制，图 2 回答这些机制按什么顺序触发、失败停在哪一步。

ExtensionLoader 的缓存字段（3.3.8）：extensionInstances 按 Class 存未包装实例；cachedNames Class→name；cachedClasses Holder<Map<name,Class>>；cachedActivates name→注解、cachedActivateGroups/cachedActivateValues；cachedInstances name→Holder<实例>；cachedAdaptiveInstance Holder 与 cachedAdaptiveClass、cachedDefaultName；cachedWrapperClasses；exceptions 记录资源行加载失败；unacceptableExceptions；urlListMapCache 为静态 SoftReference 资源内容缓存；loadExtensionClassesLock 为 ReentrantLock；strategies 为按 Prioritized 排序的 LoadingStrategy&#91;&#93;（ServiceLoader 加载）：

```java
    private final ConcurrentMap<Class<?>, Object> extensionInstances = new ConcurrentHashMap<>(64);

    private final Class<?> type;

    private final ExtensionInjector injector;

    private final ConcurrentMap<Class<?>, String> cachedNames = new ConcurrentHashMap<>();

    private final ReentrantLock loadExtensionClassesLock = new ReentrantLock();
    private final Holder<Map<String, Class<?>>> cachedClasses = new Holder<>();

    private final Map<String, Object> cachedActivates = Collections.synchronizedMap(new LinkedHashMap<>());
    private final Map<String, Set<String>> cachedActivateGroups = Collections.synchronizedMap(new LinkedHashMap<>());
    private final Map<String, String[][]> cachedActivateValues = Collections.synchronizedMap(new LinkedHashMap<>());
    private final ConcurrentMap<String, Holder<Object>> cachedInstances = new ConcurrentHashMap<>();
    private final Holder<Object> cachedAdaptiveInstance = new Holder<>();
    private volatile Class<?> cachedAdaptiveClass = null;
    private String cachedDefaultName;
    private volatile Throwable createAdaptiveInstanceError;

    private Set<Class<?>> cachedWrapperClasses;

    private final Map<String, IllegalStateException> exceptions = new ConcurrentHashMap<>();
```

加载过程：getExtensionClasses() 用 cachedClasses Holder 双重检查 + loadExtensionClassesLock；loadExtensionClasses() 先 cacheDefaultExtensionName() 从接口 @SPI.value 取默认名（逗号分隔多于 1 个抛 "More than 1 default extension name"），再遍历 LoadingStrategy 调 loadDirectory(extensionClasses, strategy, type.getName())，若类型是 ExtensionInjector 还兼容加载 ExtensionFactory 旧接口；loadDirectoryInternal 按 strategy.directory() 拼文件名 META-INF/dubbo/internal/&lt;fqcn&gt; 等，从 scopeModel.getClassLoaders() 或 ClassLoader.getSystemResources 找资源；specialSPILoadingStrategyMap 对框架内部关键 SPI 限制只从特定策略/ExtensionLoader 类加载器加载（避免扫描应用 classloader 拖慢启动）；兼容层会把 org.apache 换成 com.alibaba 再试一次：

LoadingStrategy 三个实现：DubboInternalLoadingStrategy 目录 META-INF/dubbo/internal/、priority=MAX_PRIORITY（int 最小值，排序最前）、overridden=false；DubboLoadingStrategy 目录 META-INF/dubbo/、priority=NORMAL、overridden=true；ServicesLoadingStrategy 目录 META-INF/services/、priority=MIN_PRIORITY（int 最大值，排序最后）、overridden=true。因此正常覆盖顺序是 internal（先载入、被覆盖会报错）→ dubbo → services（最后载入可覆盖前面的）；同一文件内重复名/不同类在未 overridden 时 saveInExtensionClass 记入 unacceptableExceptions 并抛 IllegalStateException("Duplicate extension ...")。

loadResource：按行读资源文件（getResourceContent 去 # 注释、trim、空行跳过，按 java.net.URL 缓存在 SoftReference map）；每行按第一个 = 切 name/clazz，无 = 则只有类名（name=null）；Class.forName(clazz, true, classLoader) **会初始化类**（静态初始化副作用/依赖缺失在此抛错）；忽略 included/excluded 包、非 ExtensionLoader 类加载器包；loadClass 校验 type.isAssignableFrom(clazz)，loadClassIfActive 对有 @Activate.onClass 的类检查所有 onClass 类存在，不存在则跳过；再分三类：有 @Adaptive 进 cacheAdaptiveClass（同 SPI 第二个 adaptive 类抛 More than 1 adaptive class）；有单参数 SPI 构造器进 cacheWrapperClass；否则按 resource name（或 @Extension 注解值；都没有则根据类名去掉 SPI 简单名再 lower 的 findAnnotationName 规则）拆逗号、缓存 activate 注解、登记 name→clazz（重复则报错）；行加载异常记入 exceptions，findException 在 "No such extension..." 时拼接可能原因（如依赖类缺失/构造失败），这是 Dubbo SPI 比裸 ServiceLoader 的诊断优势。

**资源加载的边界与兼容**：ExtensionLoader 的 loadDirectoryInternal 对 specialSPILoadingStrategyMap 命中的 SPI 只从 ExtensionLoader 自身 classloader 加载（避免扫描应用 classpath 导致启动慢或被用户同名类覆盖）；普通 SPI 则从 scopeModel.getClassLoaders() 的各个 classloader 聚合资源；setLoadingStrategies 可替换加载策略（测试/扩展框架），默认从 ServiceLoader&lt;LoadingStrategy&gt; 读取并按 Prioritized 排序；Dubbo2CompactUtils.isEnabled() 时同时扫描 com.alibaba 旧包与 org.apache 包资源（兼容 2.x SPI 配置文件）；getResourceContent 的 SoftReference 缓存按资源 URL 缓存内容，# 注释、trim、空行都在读取时过滤，因此文件格式错误/依赖类缺失的错误会定位到 异常信息（resource URL, line）。loadClassIfActive 对 @Activate.onClass 的检查是"所有 onClass 类都在 classLoader 中才加载"，可避免可选依赖（如某些日志/序列化/环境类）缺失时整个 SPI 加载失败；loadClass 把异常按行捕获到 exceptions，getExtension 找不到时通过 findException 汇总所有以 name 开头的行异常/说明（包括 "no related exception was found, please check whether related SPI module is missing"），这是排查 "No such extension" 时最直接的源码线索。

getExtension(name)/getExtension(name, wrap)：空 name 抛错；"true" 返回默认扩展（@SPI 默认名，无默认返回 null，getExtension 外层对 null 抛 IllegalArgumentException）；cachedInstances 用 name（wrap=true）或 name+"_origin"（wrap=false）的 Holder 双重检查；createExtension 从 cachedClasses 取 Class，若无/在 unacceptableExceptions 抛 findException；raw 实例先查 extensionInstances（按 Class 缓存），没有则 createExtensionInstance→postProcessBeforeInitialization→injectExtension→postProcessAfterInitialization；wrap=true 时对 cachedWrapperClasses 按 WrapperComparator 排序后反转，逐个检查 @Wrapper.matches/mismatches（若注解存在，matches 为空或不含当前 name、mismatches 不含当前 name 才包），用 wrapperClass.getConstructor(type).newInstance(instance) 包 + 同样 postProcess/inject；最后 initExtension（若实例是 Lifecycle 调 initialize()，warning：被 wrapper 包后可能不再是 Lifecycle）；getDefaultExtension 用 cachedDefaultName 调 getExtension；getExtensionClasses 缓存未加载前调用会触发加载。getExtension 的 double-check Holder 代码：

```java
    public T getExtension(String name, boolean wrap) {
        checkDestroyed();
        if (StringUtils.isEmpty(name)) {
            throw new IllegalArgumentException("Extension name == null");
        }
        if ("true".equals(name)) {
            return getDefaultExtension();
        }
        String cacheKey = name;
        if (!wrap) {
            cacheKey += "_origin";
        }
        final Holder<Object> holder = getOrCreateHolder(cacheKey);
        Object instance = holder.get();
        if (instance == null) {
            synchronized (holder) {
                instance = holder.get();
                if (instance == null) {
                    instance = createExtension(name, wrap);
                    holder.set(instance);
                }
            }
        }
        return (T) instance;
    }
```

createExtension 的 wrapper 循环（WrapperComparator 排序反转、@Wrapper 匹配、postProcess/inject）：

```java
            if (wrap) {
                List<Class<?>> wrapperClassesList = new ArrayList<>();
                if (cachedWrapperClasses != null) {
                    wrapperClassesList.addAll(cachedWrapperClasses);
                    wrapperClassesList.sort(WrapperComparator.COMPARATOR);
                    Collections.reverse(wrapperClassesList);
                }

                if (CollectionUtils.isNotEmpty(wrapperClassesList)) {
                    for (Class<?> wrapperClass : wrapperClassesList) {
                        Wrapper wrapper = wrapperClass.getAnnotation(Wrapper.class);
                        boolean match = (wrapper == null)
                                || ((ArrayUtils.isEmpty(wrapper.matches())
                                                || ArrayUtils.contains(wrapper.matches(), name))
                                        && !ArrayUtils.contains(wrapper.mismatches(), name));
                        if (match) {
                            instance = (T) wrapperClass.getConstructor(type).newInstance(instance);
                            instance = postProcessBeforeInitialization(instance, name);
                            injectExtension(instance);
                            instance = postProcessAfterInitialization(instance, name);
                        }
                    }
                }
            }

            // Warning: After an instance of Lifecycle is wrapped by cachedWrapperClasses, it may not still be Lifecycle
            // instance, this application may not invoke the lifecycle.initialize hook.
            initExtension(instance);
            return instance;
```

Wrapper 的匹配注解：matches（空=全部）、mismatches、order（默认 0，WrapperComparator 会优先读 @Activate.order 否则 @Wrapper.order；排序时相同 order 也通过 n1&gt;n2?1:-1 不返回 0，避免 Set/TreeMap 互相覆盖）；包装构造器必须 public 且唯一参数类型恰为 SPI 接口。

**资源加载阶段的状态表**（对应被删掉的 loadResource 循环与 loadClass 分类源码）：

| 步骤 | 做什么 | 失败 / 边界 |
|---|---|---|
| getExtensionClasses | cachedClasses Holder 双重检查，未加载时拿 loadExtensionClassesLock | 并发请求只触发一次加载；失败也会被后续调用感知 |
| cacheDefaultExtensionName | 读接口 @SPI.value，按逗号切默认名 | 多于 1 个默认名直接抛 IllegalStateException；无默认名时 getExtension("true") 返回 null，再由外层抛 IllegalArgumentException |
| loadDirectory | 按 LoadingStrategy.priority 依次加载 internal → dubbo → services | internal 的 overridden=false，同名覆盖直接报错；dubbo/services 可覆盖前者 |
| 读资源文件 | 按行读，# 后是注释，trim、跳过空行；每行按第一个 = 切 name/clazz；Class.forName(..., true, ...) 会初始化类 | 类缺失、静态初始化异常、格式错误按行记入 exceptions，等到 getExtension 时才汇总成带原因的错误 |
| 过滤与兼容 | 检查 included/excluded 包、onClass 所需的类是否存在；特殊 SPI 只从 ExtensionLoader 自身 classloader 扫描；兼容 com.alibaba 旧包 | onClass 不满足时类被跳过，不会让整个 SPI 加载失败 |
| 分类 | 有 @Adaptive → cachedAdaptiveClass；有单参数 SPI 构造器 → cachedWrapperClasses；其余登记 name→Class 并缓存 @Activate 元数据 | 同一 SPI 出现第二个 @Adaptive 类、重复扩展名、非接口子类都会报错 |

**从 getExtension 到最终实例的装配表**（对应被删掉的 createExtension/injectExtension 等源码）：

| 顺序 | 动作 | 状态变化 / 缓存 |
|---|---|---|
| 1 | 校验 name；"true" 走 getDefaultExtension；wrap=false 时缓存键加 _origin | 空 name 抛 IllegalArgumentException |
| 2 | cachedInstances 的 Holder 双重检查；未命中时 synchronized(holder) 再查 | 同一 name 只创建一次，包装后的实例与 raw 实例分开缓存 |
| 3 | createExtension 查 cachedClasses；类不存在或在 unacceptableExceptions 中则 findException 抛出 | 这里才把加载期 exceptions 里与 name 相关的行原因展示出来 |
| 4 | raw 实例先查 extensionInstances（按 Class 共享），没有则 createExtensionInstance | 同一 SPI 的不同 name 若指向同一 Class，复用同一个 raw 实例 |
| 5 | postProcessBeforeInitialization → injectExtension（遍历 public setter）→ postProcessAfterInitialization | 注入失败只记录日志，不中断实例创建；@DisableInject 的 setter 跳过 |
| 6 | wrap=true 时按 WrapperComparator 排序后反转，逐个检查 `@Wrapper.matches/mismatches` 并用 getConstructor(type) 包装 | 每个 wrapper 包一层后仍走 before/inject/after；getExtension(name,false) 完全绕过 |
| 7 | 最后 initExtension：若实例是 Lifecycle 调 initialize() | 源码 warning：最外层 wrapper 若未实现 Lifecycle，raw 实例的 initialize 可能不会被调用 |
| 8 | 把最终实例放进 cachedInstances Holder | 后续同名请求直接命中；getAdaptiveExtension 则使用 cachedAdaptiveInstance 并缓存创建失败原因 |

**为什么缓存要分"按 Class"和"按 name"两类**：getExtension(name) 的结果受 wrapper 链与 name 影响，必须按 name 缓存；而 raw 实例只由 Class 决定、可被多个别名共享，放在 extensionInstances 里避免重复构造。这也解释了一个常见现象：同一个 SPI 类用不同 name 访问，getExtension(name) 得到的可能是不同的包装链，但 getExtension(name,false) 拿到的 raw 实例是同一个；改了 raw 实例的状态会影响所有别名，所以扩展实现应尽量无状态。

---

## 四、Adaptive 自适应：生成类如何根据 URL 选实现

![Adaptive 选择扩展名与 Scope 的决策图](03-SPI与自适应扩展点-figs/fig3-adaptive-scope.png)

图 3 把"@Adaptive 生成类里到底生成了什么判断"拆成决策链：先确认参数里有没有 URL（没有就找参数对象的 getUrl() 等 getter），再决定按方法级参数还是 URL 级参数取扩展名；@Adaptive.value 为空时用接口名的 camelCase 拆点，protocol 键有特例（直接读 url.getProtocol()）；取不到时用 @SPI 默认名，仍为空才是 IllegalStateException。拿到扩展名后，用 ScopeModelUtil.getOrDefault(url.getScopeModel(), 接口.class) 找到正确的 ExtensionLoader，最后 getExtension(extName)。这解释了为什么 D1/D2 中一行 protocol/cluster/loadbalance 参数就能选中实现，也解释了"Scope 选错导致拿到另一个应用实例"的排障方向。

**类级 vs 方法级 @Adaptive**：如果 loadClass 发现实现类上有 @Adaptive，它进 cachedAdaptiveClass（不再作为普通 name 注册），getAdaptiveExtensionClass 直接返回该类；否则若接口有至少一个方法标 @Adaptive，生成 &lt;接口简单名&gt;$Adaptive（包名同接口，实现接口，非 @Adaptive 方法抛 UnsupportedOperationException），createAdaptiveExtensionClass() 用 AdaptiveClassCodeGenerator 生成字符串、取 Compiler SPI 编译并加载；Native Image 下先尝试加载 &lt;接口&gt;$Adaptive（预生成类）。getAdaptiveExtension() 的 cachedAdaptiveInstance Holder 双重检查：创建失败记录 createAdaptiveInstanceError，后续调用直接抛缓存错误；成功创建走 newInstance→postProcessBeforeInitialization→injectExtension→postProcessAfterInitialization→initExtension。

生成器的类声明/方法生成：generate() 要求接口有 @Adaptive 方法（无则拒绝生成）；输出 package/imports（ScopeModel/ScopeModelUtil）、public class &lt;Simple&gt;$Adaptive implements &lt;接口&gt;，遍历所有方法：有 @Adaptive 生成参数检查 + URL 获取 + extName 查找 + ScopeModel/ExtensionLoader/getExtension 调用；无 @Adaptive 生成 throw new UnsupportedOperationException(...)；generate(true) 按方法签名排序（便于测试稳定）。

generateMethodContent：取方法 @Adaptive 注解；若参数直接有 URL 用 generateUrlNullCheck（null 抛 IllegalArgumentException("url == null")）；否则 generateUrlAssignmentIndirectly 扫描参数对象的 public 无参 getter，找返回 URL 的方法（优先 getUrl，否则第一个找到；都没有则生成阶段抛 IllegalStateException）；若方法参数含 Invocation，生成 if (argN == null) throw...; String methodName = argN.getMethodName();；然后生成 extName 赋值、extName null 检查（IllegalStateException("Failed to get extension (...) name from url (...) use keys(...)")）、ScopeModel 赋值、扩展获取与调用（返回类型非 void 加 return）。

generateExtNameAssignment：从 @Adaptive.value() 的最后一个 key 往前构造嵌套 getParameter/getMethodParameter（方法有 Invocation 时用 getMethodParameter(methodName, key, default)，否则 getParameter(key, default)；最后 key 用 defaultExtName，若无 default 则不带默认值）；key 为 "protocol" 时特殊用 url.getProtocol()（带默认 url.getProtocol()==null ? default : url.getProtocol()），所以 Protocol.export/refer 的 @Adaptive 无值也能从 URL protocol 选 dubbo/tri/injvm；多 key 时前一个 key 的 getParameter 结果作为后一个的默认值（嵌套 fallback）；getMethodAdaptiveValue 在 value 为空时用 StringUtils.camelToSplitName(type.getSimpleName(), ".")（FooBar → foo.bar；LoadBalance 显式 @Adaptive("loadbalance")；Cluster→cluster；ProxyFactory 用 PROXY_KEY 即 proxy）：

```java
    private String generateExtNameAssignment(String[] value, boolean hasInvocation) {
        // TODO: refactor it
        String getNameCode = null;
        for (int i = value.length - 1; i >= 0; --i) {
            if (i == value.length - 1) {
                if (null != defaultExtName) {
                    if (!CommonConstants.PROTOCOL_KEY.equals(value[i])) {
                        if (hasInvocation) {
                            getNameCode = String.format(
                                    "url.getMethodParameter(methodName, \"%s\", \"%s\")", value[i], defaultExtName);
                        } else {
                            getNameCode = String.format("url.getParameter(\"%s\", \"%s\")", value[i], defaultExtName);
                        }
                    } else {
                        getNameCode = String.format(
                                "( url.getProtocol() == null ? \"%s\" : url.getProtocol() )", defaultExtName);
                    }
                } else {
                    if (!CommonConstants.PROTOCOL_KEY.equals(value[i])) {
                        if (hasInvocation) {
                            getNameCode = String.format(
                                    "url.getMethodParameter(methodName, \"%s\", \"%s\")", value[i], defaultExtName);
                        } else {
                            getNameCode = String.format("url.getParameter(\"%s\")", value[i]);
                        }
                    } else {
                        getNameCode = "url.getProtocol()";
                    }
                }
```

生成类执行时最终 `ScopeModel scopeModel = ScopeModelUtil.getOrDefault(url.getScopeModel(), 接口.class); 接口 extension = (接口) scopeModel.getExtensionLoader(接口.class).getExtension(extName); extension.method(args)`；如果 url 的 scopeModel 为空，getOrDefault 会回落默认 ScopeModel（取决于当前上下文）——因此独立使用 SPI 时不要直接把无 scope 的裸 URL 传给生成类（可通过 url.setScopeModel(moduleModel) 挂上；D2 中 URL attributes/ScopeModel 的语义在此体现）。ExtensionInjector 本身也通过 @Adaptive 类实现：AdaptiveExtensionInjector 标 @Adaptive，其 initialize() 从 ExtensionLoader&lt;ExtensionInjector&gt; 取所有实现（adaptive/spi/Spring scopeBean）依次调用 getInstance，形成依赖注入的注入器链；SpiExtensionInjector 对任意"有实现的 SPI 接口"返回其 getAdaptiveExtension()。

generateExtNameAssignment 生成了所有"从 URL 到扩展名"的分支，排障时可以直接按这张表对照生成的 $Adaptive 类：

| 情形 | 生成代码的行为 | 默认 / 边界 |
|---|---|---|
| 方法参数里有 URL | 先判空，再使用该 URL | url == null 抛 IllegalArgumentException |
| 没有 URL 参数，但参数对象有 public 无参 getUrl() 等 getter | 生成 invoker.getUrl() / directory.getUrl() 一类取法 | 找不到任何返回 URL 的 getter → **生成阶段**就抛 IllegalStateException |
| 方法参数里有 Invocation | url.getMethodParameter(methodName, key, default) | 方法级没配则回退 URL 级；methods 未声明会命中 strict 过滤 |
| 没有 Invocation | url.getParameter(key, default) | 只读 URL 级，方法级参数不生效 |
| @Adaptive.value 为空 | 接口简单名 camelCase 拆点：FooBar → foo.bar | 例如 Cluster → cluster；Protocol/LoadBalance 等已显式声明 key |
| key 为 protocol | 特例：url.getProtocol()，空则回落默认名 | 所以 dubbo:///tri:///injvm:// 能自动选 Protocol 实现 |
| 多 key 列表 | 从最后一个 key 往前嵌套，前一个取不到用后一个做默认 | 列表顺序就是 fallback 顺序 |
| 取不到扩展名 | 有默认名用默认；仍为空抛 IllegalStateException | 错误信息会带上 URL 与尝试过的 keys，便于定位拼写/缺失 |
| 取到扩展名后 | ScopeModelUtil.getOrDefault(url.getScopeModel(), 接口.class).getExtensionLoader(...).getExtension(extName) | 裸 URL 没有 ScopeModel 时落到默认 scope，跨应用可能拿错实例 |

**为什么 URL 参数优先、getter 次之**：生成类不依赖任何具体类型，只依赖"能从参数拿到 URL"这个契约；直接传 URL 最明确，找不到时才反射扫描参数对象的 getter，并通过 getUrl() 优先匹配。生成阶段失败而不是运行期返回 null，是为了把"扩展接口设计不可自适应"的问题在启动/测试时暴露出来；这也是自定义 SPI 方法应把 URL 作为参数或让参数类型提供 getUrl() 的原因。

**生成的 $Adaptive 类长什么样（以 Protocol / LoadBalance 为例）**：Protocol$Adaptive.refer(Class type, URL url) 大致是 if (url == null) throw...; String extName = (url.getProtocol()==null ? "dubbo" : url.getProtocol()); if (extName == null) throw...; ScopeModel scopeModel = ScopeModelUtil.getOrDefault(url.getScopeModel(), Protocol.class); Protocol extension = (Protocol) scopeModel.getExtensionLoader(Protocol.class).getExtension(extName); return extension.refer(type,url);；LoadBalance$Adaptive.select(List invokers, URL url, Invocation invocation) 因为方法参数有 Invocation，用 url.getMethodParameter(invocation.getMethodName(), "loadbalance", "random")；ProxyFactory$Adaptive.getProxy(Invoker invoker) 没有直接 URL 参数，但 Invoker 有 getUrl()（参数对象 getter 返回 URL），生成代码会调 invoker.getUrl().getParameter("proxy","javassist")；Cluster$Adaptive.join(Directory directory, boolean buildFilterChain) 用 directory.getUrl().getParameter("cluster","failover")（Directory 接口有 getUrl()）。这解释了为什么 D1/D2 里的 protocol/proxy/cluster/loadbalance URL 参数无需在调用处显式写 if/else，也解释了"方法参数没有 URL 但对象有 getUrl()"也能自适应的原因。若自定义接口方法参数既没有 URL 也没有返回 URL 的 getter，AdaptiveClassCodeGenerator 会在生成阶段抛 IllegalStateException("...not found url parameter or url attribute...")，启动/首次获取自适应扩展时即失败——在写自定义 SPI 时应优先把 URL 直接作为方法参数，或给参数类型提供 getUrl()。

---

## 五、依赖注入、PostProcessor 与激活扩展

**Setter 注入**：injectExtension 遍历实例的 public 方法，发现 setXxx(P) 且单参数、非基本类型（且未标 @DisableInject、非 ScopeModelAware/ExtensionAccessorAware 被忽略的 setter）时，取属性名（setFoo→foo），调 injector.getInstance(P, property)；拿到非 null 则 method.invoke，异常打日志不中断创建；injector 是该 ExtensionLoader 初始化时从 ExtensionInjector 自适应扩展拿到的（**ExtensionInjector 自身 injector=null 防递归**）；SpiExtensionInjector 返回 loader.getAdaptiveExtension()，AdaptiveExtensionInjector.initialize 收集所有 ExtensionInjector 实现（adaptive、spi、Spring 模块的 scopeBean）；ScopeBeanExtensionInjector 可从 Spring 容器按类型/名字注入 bean；DisableInject 可跳过某个 setter；ScopeModelAware/ExtensionAccessorAware 的 setter 由 postprocessor/framework 回调处理，不走普通注入，避免把 ScopeModel 当成普通 SPI 依赖。

**初始化顺序与 PostProcessor**：普通扩展：createExtensionInstance（用 InstantiationStrategy，如有 ScopeModelAccessor postprocessor 可参与构造）→postProcessBeforeInitialization→injectExtension→postProcessAfterInitialization（若 ExtensionAccessorAware 调 setExtensionAccessor(extensionDirector)）→initExtension（Lifecycle.initialize）→若 wrap 则逐层 Wrapper 再走 before/after/inject；自适应扩展：newInstance→same before/inject/after→initExtension。ExtensionPostProcessor 是 SPI 扩展点（框架注册到 ExtensionDirector），可在前后替换实例；这个设计与 Spring BeanPostProcessor 类似，作用域是 ExtensionLoader 管理的所有扩展。

**激活扩展**：getActivateExtension(url, values, group) 以 TreeMap&lt;Class&lt;?&gt;,T&gt;(activateComparator) 收集；先构造 namesSet；若未包含 -default，则遍历 cachedActivates（name→注解）→group/value 缓存（首次构建 cachedActivateGroups/cachedActivateValues），满足 isMatchGroup(group,groups)、isActive(values,url)、且不在显式 -name 排除中则 getExtension(name) 放入 map；isActive 对 value 键对检查 URL 参数→getAnyMethodParameter，key:value 精确等值；随后处理显式 names：跳过 -name，default 占位处插入全部自动激活列表（实现"显式前/自动居中/显式后"）；无 default 时把显式 name 也按 getExtensionClass 放入同一 TreeMap，最终按 ActivateComparator 顺序返回（因此显式列表和自动激活统一按 order/注解排序，而不是按字符串顺序；-default 则完全不自动扫描）。

```java

        if (namesSet.contains(DEFAULT_KEY)) {
            // will affect order
            // `ext1,default,ext2` means ext1 will happens before all of the default extensions while ext2 will after
            // them
            ArrayList<T> extensionsResult = new ArrayList<>(activateExtensionsMap.size() + names.size());
            for (String name : names) {
                if (name.startsWith(REMOVE_VALUE_PREFIX) || namesSet.contains(REMOVE_VALUE_PREFIX + name)) {
                    continue;
                }
                if (DEFAULT_KEY.equals(name)) {
                    extensionsResult.addAll(activateExtensionsMap.values());
                    continue;
                }
                if (containsExtension(name)) {
                    extensionsResult.add(getExtension(name));
                }
            }
            return extensionsResult;
        } else {
            // add extensions, will be sorted by its order
            for (String name : names) {
                if (name.startsWith(REMOVE_VALUE_PREFIX) || namesSet.contains(REMOVE_VALUE_PREFIX + name)) {
                    continue;
                }
                if (DEFAULT_KEY.equals(name)) {
                    continue;
                }
                if (containsExtension(name)) {
                    activateExtensionsMap.put(getExtensionClass(name), getExtension(name));
                }
            }
            return new ArrayList<>(activateExtensionsMap.values());
        }
```

getActivateExtensions()（无 URL）返回所有带 @Activate 的扩展按 comparator 排序（不按 group/value 过滤），用于框架查询/展示；getSupportedExtensions() 返回 TreeSet 名称；getSupportedExtensionInstances() 取所有实例并按 Prioritized 排序；getExtension("true") 默认扩展；这些 API 在 D3 的排障/测试中用于枚举扩展名与默认实现。

激活扩展的输入只有 URL 参数、显式 name 列表与 group 三类，但组合规则容易记反，列成表：

| 输入 / 条件 | 规则 | 结果与边界 |
|---|---|---|
| url 中配置的显式 name 列表 | 跑完自动激活后按顺序追加；-name 表示排除 | 排除优先于同名出现；containsExtension(name) 才加入 |
| 显式列表里的 -default | 关闭自动扫描 | 只保留显式列出的扩展；连 @Activate 自动激活都不扫描 |
| 显式列表里的 default 占位 | 在占位处插入全部自动激活的扩展 | ext1,default,ext2 表示 ext1 在全部自动扩展前、ext2 在之后 |
| 没有 default 占位 | 显式 name 与自动激活放进同一个 TreeMap，按 comparator 排序 | 最终顺序不是字符串顺序，而是 order/before/after |
| `@Activate.group` | 与传入 group 匹配；group 为空时匹配所有 | group 不匹配则该扩展不会出现在这次链里 |
| @Activate.value 为空 | 只要 group 匹配就激活 | 适合全局 Filter |
| @Activate.value 为 key | 要求 URL 参数或任意方法级参数中 key 非空 | 先 getParameter(key)，为空再 getAnyMethodParameter(key) |
| @Activate.value 为 key:value | 参数值必须精确等于 value | 值不相等则不激活；适合按配置开关的 Filter/Router |
| order / before / after | ActivateComparator 先看旧 before/after 是否适用，再比 order，同 order 用类简单名 | 相同 order 也保证非 0 比较结果，避免 TreeMap 键冲突 |
| onClass | 加载时检查指定类是否都在 classloader 中 | 缺失时该类直接跳过，不进入缓存，也不报错 |

**为什么显式列表和自动激活要放在同一个 TreeMap**：Filter/Router 链的顺序必须稳定且可解释，显式配置只能表达"我关心哪些/排除哪些"，真正的先后仍应由 @Activate.order 与 before/after 决定；否则同一个 Filter 在不同 URL 下会因配置字符串顺序不同而改变执行顺序，行为和性能都不可预测。default 占位的意义是让使用者能在"所有自动扩展"的前后插入自己指定的扩展，而不必复制整条自动列表。

---

## 六、典型 SPI 声明与 Default 速查

| SPI | @SPI 默认/Scope | @Adaptive 读取的 key | 说明 |
|---|---|---|---|
| Protocol | dubbo / FRAMEWORK | 无值 → url.getProtocol()（protocol）；export/refer 都 @Adaptive | 因此 URL dubbo:// 选 DubboProtocol、tri:// 选 Triple、injvm:// 选 Injvm |
| ProxyFactory | javassist / FRAMEWORK | @Adaptive({PROXY_KEY})→proxy | JavassistProxyFactory 失败回退 JdkProxyFactory（D1） |
| LoadBalance | random / APPLICATION | @Adaptive("loadbalance")；方法有 Invocation→方法级参数 | url.getMethodParameter(methodName,"loadbalance","random")，D2/D6 |
| Cluster | failover / APPLICATION | join 上 @Adaptive 无值→cluster | url.getParameter("cluster","failover")；D1/D5 |
| ExtensionInjector | 无默认 / SELF（源码 `@SPI(scope=ExtensionScope.SELF)`） | 类级 @Adaptive（AdaptiveExtensionInjector） | 注入器链：adaptive→spi→scopeBean；injector 自身不注入防递归 |

> 说明：ExtensionInjector 的 SPI 声明是 @SPI(scope = ExtensionScope.SELF)，默认无实现名；它的自适应实现 AdaptiveExtensionInjector 标在类上；@SPI 默认 Scope 为 APPLICATION（SPI.java 的 scope() default ExtensionScope.APPLICATION）。

ExtensionLoader 的 Strategy 加载顺序与覆盖关系（**先 internal 后 dubbo 后 services**）：internal 目录（META-INF/dubbo/internal/，最高优先，overridden=false，用户不能覆盖）；dubbo 目录（META-INF/dubbo/，normal，overridden=true，可覆盖前面）；services 目录（META-INF/services/，最低优先，overridden=true，最后加载覆盖前面；每行 key 可逗号别名）。loadClass 后：@Adaptive 类→cachedAdaptiveClass；单参数构造器→cachedWrapperClasses；其余→按 name 进 extensionClasses 并缓存 @Activate；重复名/重复 Adaptive 类/非子类型/构造失败都会直接 IllegalStateException 或记 exceptions 并在 getExtension 时经 findException 抛出带原因的错误。

---

## 七、排障、默认值与面试速答

**默认/常量速查**：@SPI.scope 默认 APPLICATION；ExtensionScope 四个值 FRAMEWORK/APPLICATION/MODULE/SELF；Activate.group 默认 {}、value 默认 {}、before/after 默认 {}、order 默认 0、onClass 默认 {}；@Adaptive.value 默认 {}；Wrapper.matches/mismatches 默认 {}、order 默认 0；加载策略 priority：MAX_PRIORITY=Integer.MIN_VALUE（DubboInternal 最前）、NORMAL_PRIORITY=0（Dubbo）、MIN_PRIORITY=Integer.MAX_VALUE（Services 最后）；WrapperComparator 同 order 用 n1&gt;n2?1:-1 不返回 0；ActivateComparator 同 order 用 o1.getSimpleName().compareTo(o2.getSimpleName()) 打破平局；getExtension(name,false) 的缓存 key 是 name+"_origin"；getExtension("true") 走默认扩展；@SPI 的 value 被 cacheDefaultExtensionName 按逗号切分，多于 1 个直接抛错。默认 SPI：Protocol=dubbo/FRAMEWORK、ProxyFactory=javassist/FRAMEWORK、LoadBalance=random、Cluster=failover、ExtensionInjector=SELF/无默认；它们的 @Adaptive 参数键分别是 protocol（或 url.getProtocol()）、proxy、loadbalance、cluster、类级 @Adaptive。

### 7.1 排障清单

- **"No such extension X by name"**：先看 exceptions 中 resource line 的错误（类不在 classpath、依赖类缺失导致 Class.forName 失败、构造器异常、不是 SPI 接口子类）；检查 SPI 资源文件名是否等于接口全限定名、目录是否正确（META-INF/dubbo/、META-INF/dubbo/internal/、META-INF/services/），key=className 是否用 = 且无空格问题（trim 会处理首尾空白，# 后算注释）；检查同名重复（非 overridden 的 internal 重复会抛）；检查 @Activate.onClass 不满足时类被跳过；检查 ScopeModel 的 classLoader 是否包含该资源（scopeModel.getClassLoaders()，应用/模块/框架各自 classloader）；检查 ExtensionLoader 实例是否来自预期的 ExtensionDirector。
- **@Adaptive 生成类报 "No such extension null" / "Failed to get extension name from url"**：确认接口方法参数有 URL 或有 public 无参返回 URL 的 getter（如 Invocation/Invoker 的 getUrl()）；确认 URL 中对应参数键存在或 @SPI 有默认名；确认 key 推导符合预期（@Adaptive 无值→接口简单名 camelCase 拆点；Protocol 用 url.getProtocol()；ProxyFactory 用 proxy；LoadBalance 用 loadbalance/方法级；Cluster 用 cluster）；确认方法有 Invocation 时取的是 methodName 方法级参数（D2）；检查 ScopeModel 是否为空导致 ScopeModelUtil.getOrDefault 落到错误/默认 director；检查类加载器/生成类 (接口$Adaptive) 是否能被编译器生成（Native Image 需预生成）。
- **自定义 Filter/Router/Wrapper 不生效**：先看是 Filter（@Activate(group=...) + URL key/value）还是 Wrapper（必须有单参数 SPI 构造器；`@Wrapper.matches/mismatches` 是否匹配；order 是否正确）；注册文件是否在 META-INF/dubbo/ 且 key 唯一；@Activate group 是否传了正确 group（如 consumer/provider）；value 键值是否在 URL 或方法级参数；filter/router 显式 URL 参数是否用了 -name 排除或 -default；getActivateExtension 排序是 ActivateComparator（order 小在前、同 order 类名打破平局），不是 SPI 文件行顺序；Wrapper 排序是 WrapperComparator（先按 order，再反向包链）；ProtocolFilterWrapper 对 registry URL 不包 consumer filter 而是 provider Invoker 上包（D1），别把"registry URL 的 filter 参数"当唯一依据。
- **SPI 实例注入为 null/未注入**：setter 必须 public 且只有一个参数、参数类型不是 primitive、无 @DisableInject；目标类型必须是 @SPI 接口且有实现（SpiExtensionInjector 只在 loader.getSupportedExtensions() 非空时返回 getAdaptiveExtension()）；ExtensionInjector 自身不注入；Spring 环境看 scopeBean 注入器是否生效；ScopeModelAware/ExtensionAccessorAware setter 被豁免，由框架回调；注入异常只会被记录日志，不会抛断初始化（需查日志 "Failed to inject"）；同一 SPI 的 Scope 不同（FRAMEWORK/APPLICATION/MODULE/SELF）会导致拿到的实例不同，确认 URL/模型的 ScopeModel 和当前模块 director。
- **Wrapper 链/生命周期问题**：getExtension(name,false) 不走 wrapper；getExtension(name) 才走（默认 wrap=true）；Lifecycle.initialize 在 wrapper 包完后调用，若最外层 Wrapper 未实现 Lifecycle，raw 的 initialize 可能不被调用（源码 warning）；Wrapper 的 postProcess/inject 每层都会再走；WrapperComparator 读取 @Activate.order 优先于 @Wrapper.order，order 相同用 comparator 非 0 规则；@Activate.onClass 不满足时类根本不加载，不会被当作 wrapper；@Adaptive 类本身不能同时是普通扩展或 wrapper；ExtensionScope.SELF SPI 的 ExtensionLoader 每 scope 独立，实例不跨 scope 共享。

### 7.2 面试速答

| 问题 | 答题要点 |
|---|---|
| Dubbo SPI 与 JDK ServiceLoader 区别？ | Dubbo 有 @SPI（默认实现/Scope）、@Adaptive（按 URL 动态选实现，类级或生成 $Adaptive）、@Activate（按 group/URL value 批量激活 + order/before/after/onClass）、Wrapper AOP、setter 注入、Scope（FRAMEWORK/APPLICATION/MODULE/SELF）、目录 internal/dubbo/services 与覆盖规则、带原因的错误诊断；JDK SPI 按接口全名一次性列出实现，无 URL 自适应/分组/包装/注入需求。 |
| ExtensionLoader 有哪些核心缓存？ | cachedClasses（name→Class，Holder+锁）、cachedInstances（name→包装后实例，_origin 缓存未包装）、extensionInstances（Class→raw，scope 内共享）、cachedAdaptiveInstance/cachedAdaptiveClass、cachedActivates/groups/values、cachedWrapperClasses、exceptions/unacceptableExceptions、urlListMapCache（SoftReference 资源内容）、strategies 按 LoadingStrategy 优先顺序。 |
| @Adaptive 生成类如何选实现？ | 优先参数中 URL 或参数对象返回 URL 的 getter；有 Invocation 用 url.getMethodParameter(methodName,key,default)，否则 url.getParameter；@Adaptive value 为 key 数组，无值用接口简单名 camel 拆点；protocol 特殊用 url.getProtocol()；无默认且取不到抛 IllegalStateException；最终按 ScopeModelUtil.getOrDefault(url.getScopeModel(),接口.class) 取 ExtensionLoader 并 getExtension(extName)；类级 @Adaptive 直接复用实现类（每 SPI 限一个）。 |
| Wrapper 如何识别/排序？ | public 构造器唯一参数恰为 SPI 接口类型即 Wrapper（ProtocolFilterWrapper）；@Wrapper(matches/mismatches/order) 约束匹配；createExtension 对 cachedWrapperClasses 按 WrapperComparator（优先 @Activate.order，否则 @Wrapper.order，同 order 用类名/不相等规则）排序后反转逐个包装；getExtension(name,false) 返回 raw 绕过；包装后每层仍 postProcess/inject；最后才 Lifecycle.initialize。 |
| @Activate 激活/排序规则？ | getActivateExtension(url,key,group) 先用 cachedActivates + group 匹配 + isActive（URL 参数或 getAnyMethodParameter，支持 key:value）自动收集；显式 name 列表可追加，-name 排除，-default 关闭默认扫描，default 占位控制显式前后；统一放 TreeMap&lt;&gt;(activateComparator) 排序；ActivateComparator：before/after 兼容 → order → 同 order 类名，order 小在前；@Activate.onClass 不满足在加载时跳过。 |
| 3.x 的 ScopeModel 怎么影响 SPI？ | @SPI(scope=...) 默认 APPLICATION；ExtensionDirector 父子链（Framework→Application→Module），getExtensionLoader 本地→parent→匹配 scope 创建，SELF 每 scope 自建；同 Application 内模块共享 APPLICATION 实例、MODULE 隔离、FRAMEWORK 跨应用共享；生成的自适应类用 URL 的 ScopeModel 取 ExtensionLoader；静态 ExtensionLoader.getExtensionLoader 已废弃；ScopeModel 还控制 classloader 扫描范围与 ScopeModelAware。 |
| SPI 报错如何定位？ | 看 No such extension ... possible causes（exceptions 中资源行/Class.forName/构造异常）；查资源目录/文件名/key=class/重复名/类是否实现接口/是否被 @Activate.onClass 跳过/classloader 是否能看到资源/ExtensionDirector Scope；@Adaptive 查 URL 参数/默认名/方法 URL 参数或 getter/ScopeModel；注入查 setter/public/primitive/@DisableInject/实现是否存在/注入器链；Wrapper 查构造器/@Wrapper matches/order/Lifecycle。 |

---

## 八、写在最后

D3 记住"**一个容器、三种声明、四层 Scope**"：ExtensionLoader 用 @SPI 找扩展点、@Adaptive 在 URL 上运行时代理、@Activate 按 group/value/order 批量组装 Filter/Router 链；ExtensionDirector 按 Framework/Application/Module/SELF 隔离 SPI 实例，ExtensionScope 默认 APPLICATION，静态 ExtensionLoader.getExtensionLoader 已废弃；加载走 META-INF/dubbo/internal→META-INF/dubbo→META-INF/services，internal 最优先不可覆盖，dubbo/services 可覆盖，重复名/重复 adaptive 类/非子类直接失败；cachedClasses/cachedInstances/extensionInstances/cachedAdaptiveInstance/cachedWrapperClasses 等缓存决定"何时加载、何时 new、wrap 与否"；@Adaptive 生成 &lt;接口&gt;$Adaptive（类级 @Adaptive 则直接使用）、从 URL/方法级参数取 key、protocol 特殊取 url.getProtocol()、缺省用 @SPI 默认名、ScopeModelUtil.getOrDefault 取 Scope 的 ExtensionLoader；@Activate 由 ActivateComparator 排序（order、before/after、同类名），支持 -name/-default/default/key:value/onClass；Wrapper 识别单参数 SPI 构造器，WrapperComparator 排序反向包链，`@Wrapper.matches/mismatches` 过滤；注入通过 ExtensionInjector 链（adaptive→spi→scopeBean）完成 setter 注入，ExtensionPostProcessor 与 Lifecycle 负责前后处理/初始化，ExtensionAccessorAware 拿 director。D1 的 proxy/cluster/directory/filter/protocol 能在 URL 上"变出实现"，靠的正是这套 SPI/Adaptive/Activate/Wrapper 机制。

下一篇 **D4 · 服务暴露与引用源码**：从 ServiceConfig.export（Protocol.export、RegistryProtocol.export、DubboProtocol.export、DubboExporter、openServer、注册/订阅/notify）与 ReferenceConfig.get（protocol.refer、RegistryProtocol.doRefer、Directory.subscribe、Cluster.join、ProxyFactory.getProxy）两端拆解导出/引用、延迟暴露、本地 injvm、服务唯一 key、注册中心元数据/override/configurator、以及 ScopeModel/ServiceModel 的装配。

> **本文校验**：Apache Dubbo Java 3.3.8（tag 3.3.8，commit 8307abdbdb970602acb420c1655ea7aace8bf00a，tag 对象 b8b9693ad362bbad24ed980a9955ebf4a45b11c5）；代码片段来自 3.3.8 源码节选，依据包括 SPI、Adaptive、Activate、ExtensionScope、ExtensionDirector、ExtensionLoader、AdaptiveClassCodeGenerator、ExtensionInjector、SpiExtensionInjector、AdaptiveExtensionInjector、ExtensionFactory、ExtensionPostProcessor、Wrapper、WrapperComparator、ActivateComparator、LoadingStrategy、DubboInternalLoadingStrategy、DubboLoadingStrategy、ServicesLoadingStrategy、LoadBalance、Protocol、Cluster 等；默认值与加载顺序以源码为准。
