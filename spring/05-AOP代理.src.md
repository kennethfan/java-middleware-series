# Spring 源码深挖 ⑤/12 · AOP 代理：@EnableAspectJAutoProxy、AbstractAutoProxyCreator、JDK/CGLIB 与 Advisor 匹配

**Spring Framework 6.2.19 的 AOP 是“代理对象 + Advisor 匹配 + 拦截器链”三件套，SP5 聚焦前两件（代理怎么创建、Advisor 怎么找到与筛选），调用链本身留给 SP6**：① **开启与注册**：`@EnableAspectJAutoProxy` 通过 `@Import(AspectJAutoProxyRegistrar.class)` 让 `AspectJAutoProxyRegistrar` 调 `AopConfigUtils.registerAspectJAnnotationAutoProxyCreatorIfNecessary(registry)`，在固定 bean 名 `org.springframework.aop.config.internalAutoProxyCreator` 注册/升级自动代理创建器；`AopConfigUtils.APC_PRIORITY_LIST` 升级顺序是 `InfrastructureAdvisorAutoProxyCreator` → `AspectJAwareAdvisorAutoProxyCreator` → `AnnotationAwareAspectJAutoProxyCreator`，已有 bean 定义时按优先级升级类名（不重复注册）；新注册的 bean 定义 `role=ROLE_INFRASTRUCTURE`、`order=Ordered.HIGHEST_PRECEDENCE`（保证自动代理创建器以 BPP 身份尽量早执行）；`proxyTargetClass=true` 调 `AopConfigUtils.forceAutoProxyCreatorToUseClassProxying` 给定义加 `proxyTargetClass=true` 属性；`exposeProxy=true` 调 `forceAutoProxyCreatorToExposeProxy` 加 `exposeProxy=true`；`@EnableAspectJAutoProxy` 的默认 `proxyTargetClass=false`、`exposeProxy=false`，且只作用于当前 ApplicationContext（父子容器需各自声明）；它需要 classpath 有 `aspectjweaver`（`@Aspect` 注解与切点解析由 AspectJ 提供）；Spring Boot 的 `AopAutoConfiguration` 默认 `spring.aop.proxy-target-class=true`（CGLIB 子类代理），可用 `spring.aop.proxy-target-class=false` 切回 JDK 接口代理。② **自动代理创建器**：`AbstractAutoProxyCreator` 继承 `ProxyProcessorSupport`，实现 `SmartInstantiationAwareBeanPostProcessor`、`BeanFactoryAware`、`Ordered`（默认 `order=Ordered.LOWEST_PRECEDENCE`，但 AopConfigUtils 注册的定义设 `HIGHEST_PRECEDENCE`）；核心状态：`targetSourcedBeans`（自定义 TargetSource 直接返回代理的 bean）、`earlyBeanReferences`（SP4 的提前引用 marker，raw bean→缓存 key）、`proxyTypes`（缓存代理 Class，`predictBeanType`/`determineBeanType` 用于类型预测）、`advisedBeans`（是否已判断需代理/无需代理）、`customTargetSourceCreators`、`interceptorNames`/`applyCommonInterceptorsFirst`；`getEarlyBeanReference`（三级缓存提前暴露时调用）把 `earlyBeanReferences.put(cacheKey,bean)` 后 `wrapIfNecessary(bean,beanName,cacheKey)` 返回提前代理；`postProcessBeforeInstantiation` 是实例化前短路：若 bean 已由自定义 TargetSource 处理过、或已判定无需代理/是基础设施类/`shouldSkip` 则返回 null；若 `getCustomTargetSource` 返回 TargetSource，则直接用该 TargetSource 创建代理并 `targetSourcedBeans.add(beanName)`，返回代理让后续实例化完全跳过；`postProcessAfterInitialization` 是正常路径：`earlyBeanReferences.remove(cacheKey)!=bean` 才 `wrapIfNecessary`（SP4：提前代理已生成时不再二次代理，最终代理由 `doCreateBean` 的 early reference 收口）；`wrapIfNecessary`：`targetSourcedBeans` 直接返回 bean；`advisedBeans` 为 FALSE 直接返回；`isInfrastructureClass`（`Advice`/`Pointcut`/`Advisor`/`AopInfrastructureBean`，AspectJ 子类再排除 `@Aspect` 类）或 `shouldSkip`（`isOriginalInstance` 按 `ORIGINAL_INSTANCE_SUFFIX` 跳过、AspectJ 子类跳过 aspect bean 自身）时标记 FALSE 返回 raw bean；否则 `getAdvicesAndAdvisorsForBean(beanClass,beanName,null)`，结果 `DO_NOT_PROXY` 标记 FALSE 返回 raw，否则标记 TRUE、`createProxy(beanClass,beanName,specificInterceptors,new SingletonTargetSource(bean))`、缓存 `proxyTypes` 并返回代理；`createProxy`/`buildProxy`：`new ProxyFactory().copyFrom(this)` 复制代理配置（proxyTargetClass/optimize/opaque/exposeProxy/frozen），若 `proxyFactory.isProxyTargetClass()` 且 beanClass 是 JDK 代理类或 lambda，则把其接口全部加入（introduction 场景需要），否则若 `shouldProxyTargetClass(beanClass,beanName)`（`AutoProxyUtils.shouldProxyTargetClass` 读 bean 定义 `preserveTargetClass` 属性，如 `@EnableTransactionManagement` 等框架设置）则 `setProxyTargetClass(true)`，否则 `evaluateProxyInterfaces(beanClass,proxyFactory)`；`buildAdvisors` 把 common interceptors 和 specific advisors 转成 `Advisor` 加入，`proxyFactory.setTargetSource(targetSource)`、`customizeProxyFactory`、`setFrozen(freezeProxy)`、`setPreFiltered(advisorsPreFiltered())`，最后 `proxyFactory.getProxy(classLoader)`（或 `getProxyClass` 用于类型预测）。`ProxyProcessorSupport.evaluateProxyInterfaces`：取目标类全部接口，过滤掉配置回调接口（`InitializingBean`/`DisposableBean`/`Closeable`/`AutoCloseable` 以及直接扩展 `Aware` 的接口）和内部语言接口（`GroovyObject`/`cglib.proxy.Factory`/`bytebuddy.MockAccess`），且接口必须有方法；有“合理接口”就把全部 targetInterfaces 加进 ProxyFactory（保留 introduction 扩展能力），否则直接 `setProxyTargetClass(true)` 用 CGLIB。③ **Advisor 发现与匹配**：`AbstractAdvisorAutoProxyCreator` 实现 `getAdvicesAndAdvisorsForBean`：`findEligibleAdvisors(beanClass,beanName)` → `findCandidateAdvisors()`（`BeanFactoryAdvisorRetrievalHelper.findAdvisorBeans()` 找容器/父容器的 `Advisor` bean，排除正在创建的 bean/`isEligibleAdvisorBean` 不通过者，并缓存；`InfrastructureAdvisorAutoProxyCreator` 只接受 `ROLE_INFRASTRUCTURE` 的 Advisor bean）→ `findAdvisorsThatCanApply`（用 `ProxyCreationContext` ThreadLocal 设置当前 proxied beanName 供切点里 `bean(...)` 之类使用，然后 `AopUtils.findAdvisorsThatCanApply`）→ `extendAdvisors`（子类钩子；AspectJ 子类在这里加入 `ExposeInvocationInterceptor` 相关 advisor）→ `sortAdvisors`（默认 `AnnotationAwareOrderComparator.sort` 按 `@Order`/`Ordered`；AspectJ 子类覆盖为 `AspectJPrecedenceComparator` + `PartialOrder.sort`，同一 aspect 内按 advice 类型/声明顺序，跨 aspect 按 `@Order`/默认顺序）→ 返回空则 `DO_NOT_PROXY`，否则 `List.toArray()`；`findAdvisorsThatCanApply` 里 `AopUtils.canApply(Pointcut,targetClass,hasIntroductions)`：先 `pc.getClassFilter().matches(targetClass)`，`MethodMatcher.TRUE` 直接 true；否则收集 `ClassUtils.getUserClass(targetClass)`（非 JDK Proxy 时）+ 所有接口，遍历 `ReflectionUtils.getAllDeclaredMethods`，用 `MethodMatcher.matches(method,targetClass)`（或 `IntroductionAwareMethodMatcher` 带 introductions 标记）寻找任意匹配方法；`findAdvisorsThatCanApply` 先处理 `IntroductionAdvisor`（按 classFilter）并设 `hasIntroductions`，再处理 `PointcutAdvisor`，没有 Pointcut 的普通 Advisor 默认适用；最终只保留能匹配至少一个方法的切面；该类 `advisorsPreFiltered()` 返回 true，代理侧可跳过 ClassFilter 再次校验。④ **@Aspect 展开**：`AnnotationAwareAspectJAutoProxyCreator` 在 `initBeanFactory` 创建默认 `ReflectiveAspectJAdvisorFactory` 与 `BeanFactoryAspectJAdvisorsBuilder`；`findCandidateAdvisors` = 父类 Advisor beans + `aspectJAdvisorsBuilder.buildAspectJAdvisors()`；`isInfrastructureClass` 额外排除 `@Aspect` 类（`aspectJAdvisorFactory.isAspect(beanClass)`），`isEligibleAspectBean` 支持 includePatterns（`aop:include`）；`BeanFactoryAspectJAdvisorsBuilder.buildAspectJAdvisors`：首次调用用 `BeanFactoryUtils.beanNamesForTypeIncludingAncestors(beanFactory,Object.class,true,false)` 扫全部 beanName（`isEligibleBean` 过滤），用 `beanFactory.getType(beanName,false)`（不提前实例化）判断 `advisorFactory.isAspect(beanType)`；`AspectMetadata` 的 per-clause 为 `PerClauseKind.SINGLETON` 时用 `BeanFactoryAspectInstanceFactory`，若 aspect bean 是 singleton 就缓存 `advisorsCache`，否则缓存 factory；per-target/per-this 时 aspect bean 不能是 singleton（否则抛 `IllegalArgumentException`），用 `PrototypeAspectInstanceFactory` 缓存 factory；后面每次只从 `advisorsCache` 取或重新 `advisorFactory.getAdvisors(factory)`；`ReflectiveAspectJAdvisorFactory.getAdvisors`：`validate` 检查 aspect 合法性，包 `LazySingletonAspectInstanceFactoryDecorator` 保证只实例化一次，遍历 `getAdvisorMethods`（`USER_DECLARED_METHODS` 排除 `@Pointcut` 方法，方法顺序按 advice 注解种类 `Around→Before→After→AfterReturning→AfterThrowing`，再按方法名排序；5.2.7 起 `declarationOrderInAspect` 固定传 0，因为 JDK 反射不保证声明顺序，改由 `AspectJPrecedenceComparator` 和 `@Order` 处理）；`getAdvisor` → `getPointcut`（把注解里的切点表达式做成 `AspectJExpressionPointcut(candidateAspectClass,new String[0],new Class<?>[0])`）→ `new InstantiationModelAwarePointcutAdvisorImpl(expressionPointcut, candidateAdviceMethod, this, aspectInstanceFactory, declarationOrderInAspect, aspectName)`，不兼容的 advice 记录 debug 后忽略；per-target aspect 非空时在 advisors 头插 `SyntheticInstantiationAdvisor`；再扫描 `@DeclareParents` 字段生成 introduction advisor。⑤ **ProxyFactory 与 JDK/CGLIB 选择**：`ProxyFactory` 继承 `ProxyCreatorSupport`（`AopProxyFactory`、`AopProxyFactory` 默认 `DefaultAopProxyFactory.INSTANCE`、listeners、`createAopProxy()` 调用 `getAopProxyFactory().createAopProxy(this)`）再继承 `AdvisedSupport`（`targetSource`、`interfaces`、`advisors`、`advisorChainFactory=DefaultAdvisorChainFactory.INSTANCE`、`methodCache`/`cachedInterceptors`、`preFiltered`；`getTargetSource` 默认 `EmptyTargetSource`，`setTarget` 建 `SingletonTargetSource`；`addAdvisors`/`addAdvice` 把 Advice 适配为 `DefaultPointcutAdvisor`，`frozen` 时抛 `AopConfigException`；`getInterceptorsAndDynamicInterceptionAdvice` 按 `MethodCacheKey` 缓存 `DefaultAdvisorChainFactory` 的结果，`adviceChanged` 清缓存）；`ProxyFactory.getProxy()` → `createAopProxy().getProxy()`；`DefaultAopProxyFactory.createAopProxy(AdvisedSupport config)` 规则（6.2）：`config.isOptimize() || config.isProxyTargetClass() || !config.hasUserSuppliedInterfaces()` 成立时，取 `targetClass`（无 targetClass 且无接口抛 `AopConfigException("TargetSource cannot determine target class: Either an interface or a target is required for proxy creation.")`），若 targetClass 为 null/接口/JDK `Proxy` 类/lambda 类 → `JdkDynamicAopProxy`，否则 `ObjenesisCglibAopProxy`；上述条件不成立时直接 `JdkDynamicAopProxy`；`hasUserSuppliedInterfaces` 排除 `SpringProxy` 接口和 `IntroductionAdvisor` 引入的接口（只看用户显式提供的接口/自身接口），因此**默认无用户接口走 CGLIB、有接口走 JDK**；`optimize=true` 也强制 CGLIB/Objenesis（但对接口/lambda 仍 JDK）；`@EnableAspectJAutoProxy(proxyTargetClass=true)`/Boot 默认 true 时优先 CGLIB，但若目标是接口则目标类本身是接口，仍走 JDK；`@EnableTransactionManagement` 等框架可能设 `preserveTargetClass` 属性。⑥ **JDK 动态代理**：`JdkDynamicAopProxy` 实现 `InvocationHandler`、`AopProxy`、`Serializable`；`getProxy` 用 `Proxy.newProxyInstance(classLoader, AopProxyUtils.completeProxiedInterfaces(advised), this)`（补齐 `SpringProxy`/`Advised`/`DecoratingProxy` 等）；`invoke` 先处理 `equals/hashCode`（若 target 未定义）、`DecoratingProxy.getDecoratedClass`、`Advised` 接口方法（`opaque=false` 时通过反射直接调 `advised`），`exposeProxy` 时 `AopContext.setCurrentProxy(proxy)`；取 `targetSource.getTarget()`（延迟到调用时），`targetClass`、`chain = advised.getInterceptorsAndDynamicInterceptionAdvice(method,targetClass)`；chain 为空直接 `AopUtils.invokeJoinpointUsingReflection(target,method,args)`，否则 `new ReflectiveMethodInvocation(proxy,target,method,args,targetClass,chain).proceed()`；返回值为 target 自身且返回类型兼容时替换为 proxy（避免 `this` 泄漏 raw）；原始类型返回 null 抛 `AopInvocationException`；finally 释放非静态 TargetSource 并恢复 `AopContext`；JDK 代理只能代理接口方法，注入时若按实现类注入会 `BeanNotOfRequiredTypeException`（SP3）；`AopContext.currentProxy()` 需要 `exposeProxy=true`（或 `@EnableAspectJAutoProxy(exposeProxy=true)`/`proxyFactory.setExposeProxy(true)`），否则 ThreadLocal 为空抛 `IllegalStateException`。⑦ **CGLIB 子类代理**：`CglibAopProxy` 用 `Enhancer` 以 target 类为 superclass 生成子类（若 targetClass 本身是 CGLIB 代理类则取其 superclass 并把额外接口 add 进 advised）；`setSuperclass`、`setInterfaces(AopProxyUtils.completeProxiedInterfaces(advised))`、`SpringNamingPolicy`、`ClassLoaderAwareGeneratorStrategy`、`callbackFilter=ProxyCallbackFilter`、`setCallbackTypes`、生成 proxy class/instance；`getCallbacks(rootClass)` 构造回调数组：`DynamicAdvisedInterceptor`（正常 advice 调用）、`StaticUnadvisedInterceptor`/`DynamicUnadvisedInterceptor`（无 advice 直接 target）、`StaticUnadvisedExposedInterceptor`/`DynamicUnadvisedExposedInterceptor`（exposeProxy 时直接 target 也设 AopContext）、`StaticDispatcher`/`SerializableNoOp`、`EqualsInterceptor`/`HashCodeInterceptor`；`ProxyCallbackFilter.accept(method)` 根据方法是否 advice 匹配、是否 equals/hashCode、targetSource 是否 static、exposeProxy 等选择 callback index；`DynamicAdvisedInterceptor.intercept`：`exposeProxy` 设置 `AopContext`，`targetSource.getTarget()`，`chain=advised.getInterceptorsAndDynamicInterceptionAdvice(method,targetClass)`，空 chain 反射调用 target，否则 `ReflectiveMethodInvocation(...).proceed()`，finally release target/restore AopContext；`ObjenesisCglibAopProxy` 用 Objenesis 直接实例化代理类（绕过构造器，适合无默认构造器/构造器有参数场景），失败则反射默认构造器/给定参数构造器；`CglibAopProxy` 的 `validateClassIfNecessary` 对 final 类/final 方法/private/static/package-private（跨 ClassLoader）告警或限制；CGLIB 不能代理 final 类、final/private/static 方法，构造器不被 advice 拦截（`setInterceptDuringConstruction(false)`），非 final 的 public/protected 方法可被覆写拦截；代理类是 target 子类（可按类注入/`instanceof`），但 `this` 调用仍是 raw 对象内部调用，不经代理。**先纠正七个误区**：① “Spring AOP 像 AspectJ 编译期织入一样能拦截字段/构造器/任意方法”——Spring AOP 是运行时代理，只拦截 Spring bean 通过代理进入的方法调用（方法执行 join point），不拦截字段/构造器/静态方法/对象内部 `this` 调用（自调用）；AspectJ 语法不等于 AspectJ 织入（除非用 AspectJ LTW/编译织入）；② “@EnableAspectJAutoProxy 默认 CGLIB/默认 JDK 二选一”——默认 `proxyTargetClass=false`，`DefaultAopProxyFactory` 结合 `hasUserSuppliedInterfaces` 与 `evaluateProxyInterfaces` 决定：有合理接口走 JDK，无合理接口会被 `setProxyTargetClass(true)` 走 CGLIB；`proxyTargetClass=true`/Boot 默认下仍对接口目标走 JDK；`optimize=true` 也偏向 CGLIB；③ “JDK 代理能代理所有方法/CGLIB 能代理所有方法”——JDK 只代理接口方法；CGLIB 不能代理 final 类、final/private/static 方法，构造器不拦截；JDK 代理对象只实现接口（`instanceof` 实现类 false），CGLIB 是子类；私有方法/自调用都不会触发 advice；④ “@Aspect 类也会被当作普通 bean 代理/加个 @Aspect 就生效”——`AnnotationAwareAspectJAutoProxyCreator.isInfrastructureClass` 排除 aspect 类，`AspectJAware.shouldSkip` 也跳过 aspect bean 自身；aspect 必须是容器 bean（`@Component`/`@Bean`/扫描）、`aspectjweaver` 在 classpath；per-target/per-this 的 aspect 不能是 singleton；@Pointcut 方法被排除；⑤ “@Aspect 内 advice 执行顺序等于注解声明顺序/所有 advice 同序”——`ReflectiveAspectJAdvisorFactory` 的 adviceMethodComparator 按 `Around→Before→After→AfterReturning→AfterThrowing` 再按方法名排序（5.2.7 起 declarationOrder=0）；实际 @After 在 finally 中晚于 @AfterReturning/@AfterThrowing 执行；同一 aspect 内由 `AspectJPrecedenceComparator` 排，跨 aspect 按 `@Order`/`Ordered`，排序由 `AspectJAwareAdvisorAutoProxyCreator.sortAdvisors` 的偏序排序处理；⑥ “ProxyFactory 配置随时能改/Advisor 越多越先执行/链直接调”——`AdvisedSupport.addAdvisors` 在 frozen 时抛 `AopConfigException`；`getInterceptorsAndDynamicInterceptionAdvice` 按方法缓存（`methodCache`），`adviceChanged` 清缓存；Advisor 顺序按 `sortAdvisors`（AspectJ 偏序/`@Order`）而非 add 顺序；实际调用由 `ReflectiveMethodInvocation.proceed()` 按链递归，SP6 展开；JDK `equals/hashCode`（target 未定义时）由代理自己处理，`toString` 等也可能走拦截；⑦ “`this` 就是代理/注入实现类在 JDK 代理下还行/`@Transactional` 自调用有效”——代理对象的 `this` 是 target（raw bean），自调用 `this.foo()` 不经过代理，事务/缓存/异步/自定义切面都不生效；JDK 代理只能按接口注入（按实现类注入会 `BeanNotOfRequiredTypeException`/类型不匹配）；CGLIB 可注入实现类但 `this` 仍是 raw；需要自调用走代理时用 `AopContext.currentProxy()`（开启 exposeProxy）或拆分 bean/注入自身代理；`@Aspect` 默认 singleton 实例，advice 方法切忌保存可变状态（并发共享）。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 5 篇（核心）：AOP 代理。源码锁定 **Spring Framework 6.2.19**（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① Spring AOP 是运行时代理，仅拦截经代理的方法调用，不拦字段/构造器/自调用；② 默认 `proxyTargetClass=false`，有合理接口走 JDK、无合理接口被设 CGLIB；Boot 默认 `proxy-target-class=true`；接口目标仍 JDK；③ JDK 只接口方法，CGLIB 不能 final 类/final/private/static 方法，构造器不拦截；④ @Aspect 类不被代理，aspect 必须是容器 bean，需 aspectjweaver；per-target aspect 不能 singleton；⑤ advice 方法顺序 Around→Before→After→AfterReturning→AfterThrowing（再按方法名），declarationOrder 固定 0；@After 在 finally 中最后执行；跨 aspect 按 @Order；⑥ frozen 的 ProxyFactory 加 Advisor 抛异常；方法级拦截器缓存按 methodCache，adviceChanged 清；排序由 sortAdvisors 决定；⑦ `this` 是 raw target，自调用不走代理（@Transactional 自调用失效），JDK 代理按接口注入，自调用需 AopContext.currentProxy()/拆 bean。

---

## 一、开启与注册：@EnableAspectJAutoProxy 与 AopConfigUtils

![Spring AOP proxy](05-AOP代理-figs/fig1-aop-proxy.png)

`@EnableAspectJAutoProxy` 本身只做导入：`@Import(AspectJAutoProxyRegistrar.class)`；`AspectJAutoProxyRegistrar.registerBeanDefinitions` 调 `AopConfigUtils.registerAspectJAnnotationAutoProxyCreatorIfNecessary(registry)` 注册或升级自动代理创建器，再读 `proxyTargetClass`/`exposeProxy` 属性并分别调用 `AopConfigUtils.forceAutoProxyCreatorToUseClassProxying` / `forceAutoProxyCreatorToExposeProxy`。`AopConfigUtils` 的固定 bean 名是 `org.springframework.aop.config.internalAutoProxyCreator`，升级链按 `InfrastructureAdvisorAutoProxyCreator` → `AspectJAwareAdvisorAutoProxyCreator` → `AnnotationAwareAspectJAutoProxyCreator` 递增；已有定义时当前优先级低才改 beanClassName（不重复注册），新建时 `RootBeanDefinition` + `role=INFRASTRUCTURE` + `order=HIGHEST_PRECEDENCE`，确保它以 BPP 身份较早执行：

```java
@Target(ElementType.TYPE)
@Retention(RetentionPolicy.RUNTIME)
@Documented
@Import(AspectJAutoProxyRegistrar.class)
public @interface EnableAspectJAutoProxy {

	/**
	 * Indicate whether subclass-based (CGLIB) proxies are to be created as opposed
	 * to standard Java interface-based proxies. The default is {@code false}.
	 */
	boolean proxyTargetClass() default false;

	/**
	 * Indicate that the proxy should be exposed by the AOP framework as a {@code ThreadLocal}
	 * for retrieval via the {@link org.springframework.aop.framework.AopContext} class.
	 * Off by default, i.e. no guarantees that {@code AopContext} access will work.
	 * @since 4.3.1
	 */
	boolean exposeProxy() default false;
```

```java
	@Override
	public void registerBeanDefinitions(
			AnnotationMetadata importingClassMetadata, BeanDefinitionRegistry registry) {

		AopConfigUtils.registerAspectJAnnotationAutoProxyCreatorIfNecessary(registry);

		AnnotationAttributes enableAspectJAutoProxy =
				AnnotationConfigUtils.attributesFor(importingClassMetadata, EnableAspectJAutoProxy.class);
		if (enableAspectJAutoProxy != null) {
			if (enableAspectJAutoProxy.getBoolean("proxyTargetClass")) {
				AopConfigUtils.forceAutoProxyCreatorToUseClassProxying(registry);
			}
			if (enableAspectJAutoProxy.getBoolean("exposeProxy")) {
				AopConfigUtils.forceAutoProxyCreatorToExposeProxy(registry);
			}
		}
	}
```

```java
	private static BeanDefinition registerOrEscalateApcAsRequired(
			Class<?> cls, BeanDefinitionRegistry registry, @Nullable Object source) {

		Assert.notNull(registry, "BeanDefinitionRegistry must not be null");

		if (registry.containsBeanDefinition(AUTO_PROXY_CREATOR_BEAN_NAME)) {
			BeanDefinition beanDefinition = registry.getBeanDefinition(AUTO_PROXY_CREATOR_BEAN_NAME);
			if (!cls.getName().equals(beanDefinition.getBeanClassName())) {
				int currentPriority = findPriorityForClass(beanDefinition.getBeanClassName());
				int requiredPriority = findPriorityForClass(cls);
				if (currentPriority < requiredPriority) {
					beanDefinition.setBeanClassName(cls.getName());
				}
			}
			return null;
		}

		RootBeanDefinition beanDefinition = new RootBeanDefinition(cls);
		beanDefinition.setSource(source);
		beanDefinition.setRole(BeanDefinition.ROLE_INFRASTRUCTURE);
		beanDefinition.getPropertyValues().add("order", Ordered.HIGHEST_PRECEDENCE);
		registry.registerBeanDefinition(AUTO_PROXY_CREATOR_BEAN_NAME, beanDefinition);
		return beanDefinition;
```

`@EnableTransactionManagement`/`@EnableCaching` 等通过 `AutoProxyRegistrar` 先注册 `InfrastructureAdvisorAutoProxyCreator`（只认 `ROLE_INFRASTRUCTURE` 的 Advisor bean）；同一容器再开启 `@EnableAspectJAutoProxy` 时，`AopConfigUtils` 会把同一个 `internalAutoProxyCreator` 升级成 `AnnotationAwareAspectJAutoProxyCreator`，因此容器中只有一个自动代理创建器 BPP，不会出现两套代理。`@EnableAspectJAutoProxy` 只作用于当前 ApplicationContext（父/子容器各自声明），且需要 `aspectjweaver` 在 classpath；Spring Boot 的 `AopAutoConfiguration` 通过 `spring.aop.proxy-target-class` 默认 true（CGLIB）配置同一自动代理器，`spring.aop.auto=false` 可关闭自动 AOP 配置。

## 二、AbstractAutoProxyCreator：三个 BPP 时点与代理创建

`AbstractAutoProxyCreator` 在 SP2 生命周期中扮演 `SmartInstantiationAwareBeanPostProcessor`：`postProcessBeforeInstantiation`（实例化前）、`getEarlyBeanReference`（SP4 三级缓存提前暴露）、`postProcessAfterInitialization`（初始化后）；它对每个 bean 只创建一个代理（`advisedBeans` 缓存判断，`proxyTypes` 缓存代理类），并用 `cacheKey`（beanName；FactoryBean 为 `&beanName`）区分：

```java

	/** Default is no common interceptors. */
	private String[] interceptorNames = new String[0];

	private boolean applyCommonInterceptorsFirst = true;

	@Nullable
	private TargetSourceCreator[] customTargetSourceCreators;

	@Nullable
	private BeanFactory beanFactory;

	private final Set<String> targetSourcedBeans = ConcurrentHashMap.newKeySet(16);

	private final Map<Object, Object> earlyBeanReferences = new ConcurrentHashMap<>(16);

	private final Map<Object, Class<?>> proxyTypes = new ConcurrentHashMap<>(16);

	private final Map<Object, Boolean> advisedBeans = new ConcurrentHashMap<>(256);

```

```java
	@Override
	public Object getEarlyBeanReference(Object bean, String beanName) {
		Object cacheKey = getCacheKey(bean.getClass(), beanName);
		this.earlyBeanReferences.put(cacheKey, bean);
		return wrapIfNecessary(bean, beanName, cacheKey);
	}

	@Override
	@Nullable
	public Object postProcessBeforeInstantiation(Class<?> beanClass, String beanName) {
		Object cacheKey = getCacheKey(beanClass, beanName);

		if (!StringUtils.hasLength(beanName) || !this.targetSourcedBeans.contains(beanName)) {
			if (this.advisedBeans.containsKey(cacheKey)) {
				return null;
			}
			if (isInfrastructureClass(beanClass) || shouldSkip(beanClass, beanName)) {
				this.advisedBeans.put(cacheKey, Boolean.FALSE);
				return null;
			}
		}

		// Create proxy here if we have a custom TargetSource.
		// Suppresses unnecessary default instantiation of the target bean:
		// The TargetSource will handle target instances in a custom fashion.
		TargetSource targetSource = getCustomTargetSource(beanClass, beanName);
		if (targetSource != null) {
			if (StringUtils.hasLength(beanName)) {
				this.targetSourcedBeans.add(beanName);
			}
			Object[] specificInterceptors = getAdvicesAndAdvisorsForBean(beanClass, beanName, targetSource);
			Object proxy = createProxy(beanClass, beanName, specificInterceptors, targetSource);
			this.proxyTypes.put(cacheKey, proxy.getClass());
			return proxy;
		}

		return null;
```

```java
	@Override
	@Nullable
	public Object postProcessAfterInitialization(@Nullable Object bean, String beanName) {
		if (bean != null) {
			Object cacheKey = getCacheKey(bean.getClass(), beanName);
			if (this.earlyBeanReferences.remove(cacheKey) != bean) {
				return wrapIfNecessary(bean, beanName, cacheKey);
			}
		}
		return bean;
	}
```

`postProcessBeforeInstantiation` 的捷径是自定义 `TargetSource`：`getCustomTargetSource` 遍历 `customTargetSourceCreators`，第一个返回非 null 的就用该 TargetSource + 匹配到的 advisors 直接 `createProxy`，加入 `targetSourcedBeans` 并返回代理（覆盖正常实例化）；若没有自定义 TargetSource，则返回 null 走正常实例化。`getEarlyBeanReference` 是 SP4 循环依赖下提前暴露时创建代理的入口，写入 `earlyBeanReferences` marker 后 `wrapIfNecessary`；`postProcessAfterInitialization` 看到 marker 仍等于当前 bean（`earlyBeanReferences.remove(cacheKey)==bean`）就跳过 wrap，避免二次代理；marker 不存在（正常路径）才 wrap。`wrapIfNecessary` 的全部跳过条件与代理创建如下：

```java
	protected Object wrapIfNecessary(Object bean, String beanName, Object cacheKey) {
		if (StringUtils.hasLength(beanName) && this.targetSourcedBeans.contains(beanName)) {
			return bean;
		}
		if (Boolean.FALSE.equals(this.advisedBeans.get(cacheKey))) {
			return bean;
		}
		if (isInfrastructureClass(bean.getClass()) || shouldSkip(bean.getClass(), beanName)) {
			this.advisedBeans.put(cacheKey, Boolean.FALSE);
			return bean;
		}

		// Create proxy if we have advice.
		Object[] specificInterceptors = getAdvicesAndAdvisorsForBean(bean.getClass(), beanName, null);
		if (specificInterceptors != DO_NOT_PROXY) {
			this.advisedBeans.put(cacheKey, Boolean.TRUE);
			Object proxy = createProxy(
					bean.getClass(), beanName, specificInterceptors, new SingletonTargetSource(bean));
			this.proxyTypes.put(cacheKey, proxy.getClass());
			return proxy;
		}

		this.advisedBeans.put(cacheKey, Boolean.FALSE);
		return bean;
	}
```

```java
	private Object buildProxy(Class<?> beanClass, @Nullable String beanName,
			@Nullable Object[] specificInterceptors, TargetSource targetSource, boolean classOnly) {

		if (this.beanFactory instanceof ConfigurableListableBeanFactory clbf) {
			AutoProxyUtils.exposeTargetClass(clbf, beanName, beanClass);
		}

		ProxyFactory proxyFactory = new ProxyFactory();
		proxyFactory.copyFrom(this);

		if (proxyFactory.isProxyTargetClass()) {
			// Explicit handling of JDK proxy targets and lambdas (for introduction advice scenarios)
			if (Proxy.isProxyClass(beanClass) || ClassUtils.isLambdaClass(beanClass)) {
				// Must allow for introductions; can't just set interfaces to the proxy's interfaces only.
				for (Class<?> ifc : beanClass.getInterfaces()) {
					proxyFactory.addInterface(ifc);
				}
			}
		}
		else {
			// No proxyTargetClass flag enforced, let's apply our default checks...
			if (shouldProxyTargetClass(beanClass, beanName)) {
				proxyFactory.setProxyTargetClass(true);
			}
			else {
				evaluateProxyInterfaces(beanClass, proxyFactory);
			}
		}
```

```java
		Advisor[] advisors = buildAdvisors(beanName, specificInterceptors);
		proxyFactory.addAdvisors(advisors);
		proxyFactory.setTargetSource(targetSource);
		customizeProxyFactory(proxyFactory);

		proxyFactory.setFrozen(this.freezeProxy);
		if (advisorsPreFiltered()) {
			proxyFactory.setPreFiltered(true);
		}

		// Use original ClassLoader if bean class not locally loaded in overriding class loader
		ClassLoader classLoader = getProxyClassLoader();
		if (classLoader instanceof SmartClassLoader smartClassLoader && classLoader != beanClass.getClassLoader()) {
			classLoader = smartClassLoader.getOriginalClassLoader();
		}
		return (classOnly ? proxyFactory.getProxyClass(classLoader) : proxyFactory.getProxy(classLoader));
```

`isInfrastructureClass` 默认排除 `Advice`/`Pointcut`/`Advisor`/`AopInfrastructureBean`（AspectJ 子类再排除 `@Aspect`）；`shouldSkip` 默认按 `AutoProxyUtils.isOriginalInstance` 检查 `ORIGINAL_INSTANCE_SUFFIX`（AspectJ 子类再检查 aspectName 相等）；`buildAdvisors` 把 common interceptors（`interceptorNames`，可含 advice/advisor 类型）和 specific advisors 转成 `Advisor[]`，`applyCommonInterceptorsFirst` 默认 true 让通用拦截器排在前面；`ProxyFactory.copyFrom(this)` 把 `ProxyConfig` 的 `proxyTargetClass`/`optimize`/`opaque`/`exposeProxy`/`frozen` 复制过来；`shouldProxyTargetClass` 读 bean 定义的 `preserveTargetClass` 属性（`AutoProxyUtils`）；`evaluateProxyInterfaces` 过滤掉配置回调和内部语言接口，有合理接口则全部加入、否则强制 CGLIB：

```java
	/**
	 * Check the interfaces on the given bean class and apply them to the {@link ProxyFactory},
	 * if appropriate.
	 * <p>Calls {@link #isConfigurationCallbackInterface} and {@link #isInternalLanguageInterface}
	 * to filter for reasonable proxy interfaces, falling back to a target-class proxy otherwise.
	 * @param beanClass the class of the bean
	 * @param proxyFactory the ProxyFactory for the bean
	 */
	protected void evaluateProxyInterfaces(Class<?> beanClass, ProxyFactory proxyFactory) {
		Class<?>[] targetInterfaces = ClassUtils.getAllInterfacesForClass(beanClass, getProxyClassLoader());
		boolean hasReasonableProxyInterface = false;
		for (Class<?> ifc : targetInterfaces) {
			if (!isConfigurationCallbackInterface(ifc) && !isInternalLanguageInterface(ifc) &&
					ifc.getMethods().length > 0) {
				hasReasonableProxyInterface = true;
				break;
			}
		}
		if (hasReasonableProxyInterface) {
			// Must allow for introductions; can't just set interfaces to the target's interfaces only.
			for (Class<?> ifc : targetInterfaces) {
				proxyFactory.addInterface(ifc);
			}
		}
		else {
			proxyFactory.setProxyTargetClass(true);
		}
	}
```

当 `proxyTargetClass` 显式为 true 时，`buildProxy` 中只对 `Proxy.isProxyClass(beanClass)` 或 lambda 类做接口补充（允许 introduction），普通类直接 CGLIB；这也是为什么 `@EnableAspectJAutoProxy(proxyTargetClass=true)` 或 Boot 默认配置下，即便 bean 有接口也通常得到 CGLIB 子类（除非目标本身就是接口/lambda/JDK 代理类）。`determineBeanType`/`predictBeanType` 用 `proxyTypes`（`postProcessBeforeInstantiation` 的自定义 TargetSource 分支会提前缓存代理类）支持依赖注入前的类型预测，避免为了判断类型提前实例化；`advisorsPreFiltered()` 在 `AbstractAdvisorAutoProxyCreator` 中返回 true，表示传入的 advisors 已经过 `AopUtils.findAdvisorsThatCanApply` 过滤，创建 ProxyFactory 时 `setPreFiltered(true)` 可省去运行时重复的 ClassFilter 早期过滤。

## 三、Advisor 的来源与匹配：AbstractAdvisorAutoProxyCreator 与 AopUtils

`AbstractAdvisorAutoProxyCreator` 把“找候选 Advisor”和“判断是否能作用到该 bean”拆开：候选来源默认是 `BeanFactoryAdvisorRetrievalHelper.findAdvisorBeans()`（容器 + 父容器的 `Advisor` bean，跳过正在创建中的 bean，按 `isEligibleAdvisorBean` 过滤并缓存；`InfrastructureAdvisorAutoProxyCreator` 覆写为只接受 `ROLE_INFRASTRUCTURE` 的 Advisor 定义），`findEligibleAdvisors` 再过滤、扩展、排序；`findAdvisorsThatCanApply` 会设置 `ProxyCreationContext.setCurrentProxiedBeanName(beanName)` 并在 finally 清理（切点 @AspectJ 表达式中的 `bean(...)`/`@annotation` 等评估可读取当前目标 beanName）：

```java
	protected Object[] getAdvicesAndAdvisorsForBean(
			Class<?> beanClass, String beanName, @Nullable TargetSource targetSource) {

		List<Advisor> advisors = findEligibleAdvisors(beanClass, beanName);
		if (advisors.isEmpty()) {
			return DO_NOT_PROXY;
		}
		return advisors.toArray();
	}

	/**
	 * Find all eligible Advisors for auto-proxying this class.
	 * @param beanClass the clazz to find advisors for
	 * @param beanName the name of the currently proxied bean
	 * @return the empty List, not {@code null},
	 * if there are no pointcuts or interceptors
	 * @see #findCandidateAdvisors
	 * @see #sortAdvisors
	 * @see #extendAdvisors
	 */
	protected List<Advisor> findEligibleAdvisors(Class<?> beanClass, String beanName) {
		List<Advisor> candidateAdvisors = findCandidateAdvisors();
		List<Advisor> eligibleAdvisors = findAdvisorsThatCanApply(candidateAdvisors, beanClass, beanName);
		extendAdvisors(eligibleAdvisors);
		if (!eligibleAdvisors.isEmpty()) {
			try {
				eligibleAdvisors = sortAdvisors(eligibleAdvisors);
			}
			catch (BeanCreationException ex) {
				throw new AopConfigException("Advisor sorting failed with unexpected bean creation, probably due " +
						"to custom use of the Ordered interface. Consider using the @Order annotation instead.", ex);
			}
		}
		return eligibleAdvisors;
```

```java
	protected List<Advisor> findCandidateAdvisors() {
		Assert.state(this.advisorRetrievalHelper != null, "No BeanFactoryAdvisorRetrievalHelper available");
		return this.advisorRetrievalHelper.findAdvisorBeans();
	}

	/**
	 * Search the given candidate Advisors to find all Advisors that
	 * can apply to the specified bean.
	 * @param candidateAdvisors the candidate Advisors
	 * @param beanClass the target's bean class
	 * @param beanName the target's bean name
	 * @return the List of applicable Advisors
	 * @see ProxyCreationContext#getCurrentProxiedBeanName()
	 */
	protected List<Advisor> findAdvisorsThatCanApply(
			List<Advisor> candidateAdvisors, Class<?> beanClass, String beanName) {

		ProxyCreationContext.setCurrentProxiedBeanName(beanName);
		try {
			return AopUtils.findAdvisorsThatCanApply(candidateAdvisors, beanClass);
		}
		finally {
			ProxyCreationContext.setCurrentProxiedBeanName(null);
		}
```

`AopUtils.canApply(Pointcut,targetClass,hasIntroductions)` 是“切点是否能命中该目标类”的静态判定：先 `ClassFilter.matches(targetClass)`；`MethodMatcher.TRUE` 直接 true；否则遍历 `ClassUtils.getUserClass(targetClass)`（非 JDK 代理类时）与其全部接口的声明方法，用 `MethodMatcher.matches(method,targetClass)`（或 `IntroductionAwareMethodMatcher` 带 `hasIntroductions`）找任意匹配；`findAdvisorsThatCanApply` 先筛 `IntroductionAdvisor`（只做 classFilter）并决定是否有 introductions，再筛 `PointcutAdvisor`；没有 Pointcut 的 `Advisor`（如 `DefaultPointcutAdvisor` 默认 `Pointcut.TRUE`）视为可适用；注意这只是“类级别是否可能匹配”，具体方法调用时仍由 `DefaultAdvisorChainFactory` 对目标方法做 `MethodMatcher` 判定（含运行时动态切点）：

```java
	public static boolean canApply(Pointcut pc, Class<?> targetClass, boolean hasIntroductions) {
		Assert.notNull(pc, "Pointcut must not be null");
		if (!pc.getClassFilter().matches(targetClass)) {
			return false;
		}

		MethodMatcher methodMatcher = pc.getMethodMatcher();
		if (methodMatcher == MethodMatcher.TRUE) {
			// No need to iterate the methods if we're matching any method anyway...
			return true;
		}

		IntroductionAwareMethodMatcher introductionAwareMethodMatcher = null;
		if (methodMatcher instanceof IntroductionAwareMethodMatcher iamm) {
			introductionAwareMethodMatcher = iamm;
		}

		Set<Class<?>> classes = new LinkedHashSet<>();
		if (!Proxy.isProxyClass(targetClass)) {
			classes.add(ClassUtils.getUserClass(targetClass));
		}
		classes.addAll(ClassUtils.getAllInterfacesForClassAsSet(targetClass));

		for (Class<?> clazz : classes) {
			Method[] methods = ReflectionUtils.getAllDeclaredMethods(clazz);
			for (Method method : methods) {
				if (introductionAwareMethodMatcher != null ?
						introductionAwareMethodMatcher.matches(method, targetClass, hasIntroductions) :
						methodMatcher.matches(method, targetClass)) {
					return true;
				}
			}
		}

		return false;
	}
```

```java
	public static List<Advisor> findAdvisorsThatCanApply(List<Advisor> candidateAdvisors, Class<?> clazz) {
		if (candidateAdvisors.isEmpty()) {
			return candidateAdvisors;
		}
		List<Advisor> eligibleAdvisors = new ArrayList<>();
		for (Advisor candidate : candidateAdvisors) {
			if (candidate instanceof IntroductionAdvisor && canApply(candidate, clazz)) {
				eligibleAdvisors.add(candidate);
			}
		}
		boolean hasIntroductions = !eligibleAdvisors.isEmpty();
		for (Advisor candidate : candidateAdvisors) {
			if (candidate instanceof IntroductionAdvisor) {
				// already processed
				continue;
			}
			if (canApply(candidate, clazz, hasIntroductions)) {
				eligibleAdvisors.add(candidate);
			}
		}
		return eligibleAdvisors;
	}

	/**
```

AspectJ 子类在排序和扩展上有专门处理：`AspectJAwareAdvisorAutoProxyCreator.sortAdvisors` 用 `AspectJPrecedenceComparator` 产生 `PartiallyComparableAdvisorHolder`，再 `PartialOrder.sort` 做偏序排序（同一 aspect 内 after 类/声明顺序规则；跨 aspect 按 `@Order`/默认顺序），失败回退父类 `AnnotationAwareOrderComparator.sort`；`extendAdvisors` 调 `AspectJProxyUtils.makeAdvisorChainAspectJCapableIfNecessary`，在链头加入 `ExposeInvocationInterceptor` 相关 Advisor（供 `ProceedingJoinPoint`/`AspectJ` 切点通过 `ExposeInvocationInterceptor.currentInvocation()` 取当前 `MethodInvocation`），并让这些 advisor 以合适优先级存在；`shouldSkip` 额外跳过 aspect bean 自身（按 `AspectJPointcutAdvisor.getAspectName().equals(beanName)`），`afterSingletonsInstantiated`/`destroy` 清理 `ShadowMatchUtils` 缓存：

```java
	@Override
	protected List<Advisor> sortAdvisors(List<Advisor> advisors) {
		List<PartiallyComparableAdvisorHolder> partiallyComparableAdvisors = new ArrayList<>(advisors.size());
		for (Advisor advisor : advisors) {
			partiallyComparableAdvisors.add(
					new PartiallyComparableAdvisorHolder(advisor, DEFAULT_PRECEDENCE_COMPARATOR));
		}
		List<PartiallyComparableAdvisorHolder> sorted = PartialOrder.sort(partiallyComparableAdvisors);
		if (sorted != null) {
			List<Advisor> result = new ArrayList<>(advisors.size());
			for (PartiallyComparableAdvisorHolder pcAdvisor : sorted) {
				result.add(pcAdvisor.getAdvisor());
			}
			return result;
		}
		else {
			return super.sortAdvisors(advisors);
		}
	}

	/**
	 * Add an {@link ExposeInvocationInterceptor} to the beginning of the advice chain.
	 * <p>This additional advice is needed when using AspectJ pointcut expressions
	 * and when using AspectJ-style advice.
	 */
	@Override
	protected void extendAdvisors(List<Advisor> candidateAdvisors) {
		AspectJProxyUtils.makeAdvisorChainAspectJCapableIfNecessary(candidateAdvisors);
	}
```

## 四、@Aspect 展开：AnnotationAwareAspectJAutoProxyCreator 与 AdvisorFactory

`AnnotationAwareAspectJAutoProxyCreator` 在 `initBeanFactory` 中建 `ReflectiveAspectJAdvisorFactory`（默认）和 `BeanFactoryAspectJAdvisorsBuilder`（带 eligible 过滤适配器）；`findCandidateAdvisors` 是“普通 Advisor bean + @Aspect 生成的 Advisor”的并集；`isInfrastructureClass` 额外把 aspect 类判为基础设施（不代理），`isEligibleAspectBean` 支持 includePatterns（XML `<aop:include>` 等）：

```java
	protected void initBeanFactory(ConfigurableListableBeanFactory beanFactory) {
		super.initBeanFactory(beanFactory);
		if (this.aspectJAdvisorFactory == null) {
			this.aspectJAdvisorFactory = new ReflectiveAspectJAdvisorFactory(beanFactory);
		}
		this.aspectJAdvisorsBuilder =
				new BeanFactoryAspectJAdvisorsBuilderAdapter(beanFactory, this.aspectJAdvisorFactory);
	}


	@Override
	protected List<Advisor> findCandidateAdvisors() {
		// Add all the Spring advisors found according to superclass rules.
		List<Advisor> advisors = super.findCandidateAdvisors();
		// Build Advisors for all AspectJ aspects in the bean factory.
		if (this.aspectJAdvisorsBuilder != null) {
			advisors.addAll(this.aspectJAdvisorsBuilder.buildAspectJAdvisors());
		}
		return advisors;
	}

	@Override
	protected boolean isInfrastructureClass(Class<?> beanClass) {
		// Previously we setProxyTargetClass(true) in the constructor, but that has too
		// broad an impact. Instead we now override isInfrastructureClass to avoid proxying
		// aspects. I'm not entirely happy with that as there is no good reason not
		// to advise aspects, except that it causes advice invocation to go through a
		// proxy, and if the aspect implements, for example, the Ordered interface it will be
		// proxied by that interface and fail at runtime as the advice method is not
		// defined on the interface. We could potentially relax the restriction about
		// not advising aspects in the future.
		return (super.isInfrastructureClass(beanClass) ||
				(this.aspectJAdvisorFactory != null && this.aspectJAdvisorFactory.isAspect(beanClass)));
	}
```

`BeanFactoryAspectJAdvisorsBuilder.buildAspectJAdvisors` 首次扫描全部 beanName（`BeanFactoryUtils.beanNamesForTypeIncludingAncestors(..., Object.class, true, false)`，`getType(beanName,false)` 避免提前实例化），用 `advisorFactory.isAspect` 判断；`AspectMetadata` 的 per-clause 为 SINGLETON 时用 `BeanFactoryAspectInstanceFactory`（singleton aspect 缓存 advisors；非 singleton 缓存 factory），per-target/per-this 必须是非 singleton aspect bean（否则 `IllegalArgumentException`），用 `PrototypeAspectInstanceFactory`；不兼容的 aspect 捕获异常 debug 后跳过；`@Aspect` 类被 `isInfrastructureClass`/`shouldSkip` 双重排除，所以 aspect 自身不会进入 AOP 代理；Spring AOP 仅支持 AspectJ 的 method-execution 切点（`execution`、`@annotation`、`@within` 等能映射为方法匹配的切点，不支持 field/constructor/bean 级 AspectJ 织入）：

```java
	public List<Advisor> buildAspectJAdvisors() {
		List<String> aspectNames = this.aspectBeanNames;

		if (aspectNames == null) {
			synchronized (this) {
				aspectNames = this.aspectBeanNames;
				if (aspectNames == null) {
					List<Advisor> advisors = new ArrayList<>();
					aspectNames = new ArrayList<>();
					String[] beanNames = BeanFactoryUtils.beanNamesForTypeIncludingAncestors(
							this.beanFactory, Object.class, true, false);
					for (String beanName : beanNames) {
						if (!isEligibleBean(beanName)) {
							continue;
						}
						// We must be careful not to instantiate beans eagerly as in this case they
						// would be cached by the Spring container but would not have been weaved.
						Class<?> beanType = this.beanFactory.getType(beanName, false);
						if (beanType == null) {
							continue;
						}
						if (this.advisorFactory.isAspect(beanType)) {
							try {
								AspectMetadata amd = new AspectMetadata(beanType, beanName);
								if (amd.getAjType().getPerClause().getKind() == PerClauseKind.SINGLETON) {
									MetadataAwareAspectInstanceFactory factory =
											new BeanFactoryAspectInstanceFactory(this.beanFactory, beanName);
									List<Advisor> classAdvisors = this.advisorFactory.getAdvisors(factory);
									if (this.beanFactory.isSingleton(beanName)) {
										this.advisorsCache.put(beanName, classAdvisors);
									}
									else {
										this.aspectFactoryCache.put(beanName, factory);
									}
									advisors.addAll(classAdvisors);
```

`ReflectiveAspectJAdvisorFactory.getAdvisors` 把一个 @Aspect bean 转成一组 Advisor：先 `validate`，用 `LazySingletonAspectInstanceFactoryDecorator` 包一层保证 aspect 实例只创建一次（延迟到首次 advice 调用）；遍历 `getAdvisorMethods`（排除 `@Pointcut` 方法，按 advice 注解 `Around→Before→After→AfterReturning→AfterThrowing` + 方法名排序）；对每个方法 `getAdvisor` 创建 `AspectJExpressionPointcut` 切点，再创建 `InstantiationModelAwarePointcutAdvisorImpl`（内含 advice 类型、切点、aspect 实例工厂、aspectName、declarationOrder）；per-target 时在头插 `SyntheticInstantiationAdvisor`；最后扫描 `@DeclareParents` 字段生成 introduction advisor；`getPointcut` 从 advice 注解取切点表达式并 `setExpression`，`AspectJExpressionPointcut` 使用 AspectJ `PointcutParser`/`ShadowMatch` 做类与方法的匹配（有缓存，`ShadowMatchUtils`），`getClassFilter`/`getMethodMatcher` 暴露给 AOP 匹配使用；`getAdvisor` 的 `declarationOrderInAspect` 固定 0（Spring 5.2.7+），保证 JDK 反射顺序不稳定的情况下排序一致，真正的同 aspect advice 顺序由 `AspectJPrecedenceComparator` + 注解种类决定：

```java
	public List<Advisor> getAdvisors(MetadataAwareAspectInstanceFactory aspectInstanceFactory) {
		Class<?> aspectClass = aspectInstanceFactory.getAspectMetadata().getAspectClass();
		String aspectName = aspectInstanceFactory.getAspectMetadata().getAspectName();
		validate(aspectClass);

		// We need to wrap the MetadataAwareAspectInstanceFactory with a decorator
		// so that it will only instantiate once.
		MetadataAwareAspectInstanceFactory lazySingletonAspectInstanceFactory =
				new LazySingletonAspectInstanceFactoryDecorator(aspectInstanceFactory);

		List<Advisor> advisors = new ArrayList<>();
		for (Method method : getAdvisorMethods(aspectClass)) {
			if (method.equals(ClassUtils.getMostSpecificMethod(method, aspectClass))) {
				// Prior to Spring Framework 5.2.7, advisors.size() was supplied as the declarationOrderInAspect
				// to getAdvisor(...) to represent the "current position" in the declared methods list.
				// However, since Java 7 the "current position" is not valid since the JDK no longer
				// returns declared methods in the order in which they are declared in the source code.
				// Thus, we now hard code the declarationOrderInAspect to 0 for all advice methods
				// discovered via reflection in order to support reliable advice ordering across JVM launches.
				// Specifically, a value of 0 aligns with the default value used in
				// AspectJPrecedenceComparator.getAspectDeclarationOrder(Advisor).
				Advisor advisor = getAdvisor(method, lazySingletonAspectInstanceFactory, 0, aspectName);
				if (advisor != null) {
					advisors.add(advisor);
				}
			}
		}

		// If it's a per target aspect, emit the dummy instantiating aspect.
		if (!advisors.isEmpty() && lazySingletonAspectInstanceFactory.getAspectMetadata().isLazilyInstantiated()) {
			Advisor instantiationAdvisor = new SyntheticInstantiationAdvisor(lazySingletonAspectInstanceFactory);
			advisors.add(0, instantiationAdvisor);
		}

		// Find introduction fields.
		for (Field field : aspectClass.getDeclaredFields()) {
```

```java
	public Advisor getAdvisor(Method candidateAdviceMethod, MetadataAwareAspectInstanceFactory aspectInstanceFactory,
			int declarationOrderInAspect, String aspectName) {

		validate(aspectInstanceFactory.getAspectMetadata().getAspectClass());

		AspectJExpressionPointcut expressionPointcut = getPointcut(
				candidateAdviceMethod, aspectInstanceFactory.getAspectMetadata().getAspectClass());
		if (expressionPointcut == null) {
			return null;
		}

		try {
			return new InstantiationModelAwarePointcutAdvisorImpl(expressionPointcut, candidateAdviceMethod,
					this, aspectInstanceFactory, declarationOrderInAspect, aspectName);
		}
		catch (IllegalArgumentException | IllegalStateException ex) {
			if (logger.isDebugEnabled()) {
				logger.debug("Ignoring incompatible advice method: " + candidateAdviceMethod, ex);
			}
			return null;
		}
```

`@Aspect` 类里常见 advice 会转换为对应 Spring Advice（SP6 展开）：`@Before` → `AspectJMethodBeforeAdvice`（包装为 MethodBeforeAdviceInterceptor）、`@Around` → `AspectJAroundAdvice`、`@After` → `AspectJAfterAdvice`（finally）、`@AfterReturning` → `AspectJAfterReturningAdvice`（AfterReturningAdviceInterceptor）、`@AfterThrowing` → `AspectJAfterThrowingAdvice`（异常抛出时）；这些对象最终都作为 Advisor 加入代理，调用时经 `DefaultAdvisorChainFactory` + `DefaultAdvisorAdapterRegistry` 适配为 `MethodInterceptor` 链；`@Order` 标在 aspect 类或 advisor bean 上，经 `AspectJPrecedenceComparator`/`AnnotationAwareOrderComparator` 决定多个 aspect/advisor 的嵌套顺序（值越小优先级越高、进入 join point 时先执行、退出时后执行）；`@EnableAspectJAutoProxy` 只影响当前容器，父子容器可各自启用/不同 `proxyTargetClass`。

## 五、ProxyFactory 与 JDK/CGLIB 选择

`ProxyFactory` 是编程式 AOP 的入口：继承 `ProxyCreatorSupport`（`createAopProxy()` 调 `AopProxyFactory`）和 `AdvisedSupport`（`TargetSource`、`interfaces`、`advisors`、`advisorChainFactory`、方法缓存）；`getProxy()`/`getProxy(classLoader)` 调 `createAopProxy().getProxy(...)`，`getProxyClass` 只生成代理类（类型预测用）；`AdvisedSupport.hasUserSuppliedInterfaces` 排除 `SpringProxy` 与 `IntroductionAdvisor` 引入的接口，决定是否“用户显式提供接口”；`AdvisedSupport.addAdvisors` 在 `frozen=true` 时抛 `AopConfigException("Cannot add advisor: Configuration is frozen.")`；`addAdvice` 把 Advice 包成 `DefaultPointcutAdvisor(advice)`（IntroductionInfo 走 `DefaultIntroductionAdvisor`，DynamicIntroductionAdvice 必须作为 IntroductionAdvisor 添加）；`getInterceptorsAndDynamicInterceptionAdvice` 先查 `methodCache`（MethodCacheKey）或共享 `cachedInterceptors`，未命中调用 `DefaultAdvisorChainFactory`，命中后缓存；`adviceChanged`/`copyFrom`/`setTargetSource` 等会清缓存：

```java
	public Object getProxy() {
		return createAopProxy().getProxy();
	}

	/**
	 * Create a new proxy according to the settings in this factory.
	 * <p>Can be called repeatedly. Effect will vary if we've added
	 * or removed interfaces. Can add and remove interceptors.
	 * <p>Uses the given class loader (if necessary for proxy creation).
	 * @param classLoader the class loader to create the proxy with
	 * (or {@code null} for the low-level proxy facility's default)
	 * @return the proxy object
	 */
	public Object getProxy(@Nullable ClassLoader classLoader) {
		return createAopProxy().getProxy(classLoader);
```

`DefaultAopProxyFactory.createAopProxy` 是 JDK/CGLIB 选择的核心规则：`optimize || proxyTargetClass || !hasUserSuppliedInterfaces` 时走“目标类代理”判断（targetClass 必须可确定，否则抛 `AopConfigException`；targetClass 为 null、接口、JDK Proxy 类、lambda 类 → JDK 代理，否则 `ObjenesisCglibAopProxy`）；否则 → JDK 代理。注意 `hasUserSuppliedInterfaces` 为 false 在“目标类无接口/只有 `SpringProxy` 等”时成立，配合 `ProxyProcessorSupport.evaluateProxyInterfaces`（无合理接口就 `setProxyTargetClass(true)`）导致**无接口的普通类默认 CGLIB**，有接口默认 JDK；`proxyTargetClass=true`（或 Boot 默认）对普通类强制 CGLIB 子类，但对目标类型就是接口/JDK Proxy/lambda 仍回退 JDK；`optimize=true` 改变代理创建优化（CGLIB 仍对类；接口目标 JDK）；`proxyTargetClass=false` 也不保证 JDK，因为 `evaluateProxyInterfaces` 可能因没有合理接口而把它设成 true：

```java
	@Override
	public AopProxy createAopProxy(AdvisedSupport config) throws AopConfigException {
		if (config.isOptimize() || config.isProxyTargetClass() || !config.hasUserSuppliedInterfaces()) {
			Class<?> targetClass = config.getTargetClass();
			if (targetClass == null && config.getProxiedInterfaces().length == 0) {
				throw new AopConfigException("TargetSource cannot determine target class: " +
						"Either an interface or a target is required for proxy creation.");
			}
			if (targetClass == null || targetClass.isInterface() ||
					Proxy.isProxyClass(targetClass) || ClassUtils.isLambdaClass(targetClass)) {
				return new JdkDynamicAopProxy(config);
			}
			return new ObjenesisCglibAopProxy(config);
		}
		else {
			return new JdkDynamicAopProxy(config);
		}
	}
```

`DefaultAopProxyFactory` 没有 `DefaultAopProxyFactory` 之外的 CGLIB 依赖问题：Spring 6 使用 `org.springframework.cglib` 内嵌 repackage 的 CGLIB（`Enhancer`/`MethodInterceptor`/`CallbackFilter`/`Objensis` 等），不要求用户单独加 cglib 依赖；`Objenesis` 用于无默认构造器时绕过构造器实例化代理类；`ProxyFactory` 默认 `targetSource=EmptyTargetSource`，没有目标只靠 advisors 时可使用 introductions；`AopProxy` 是代理对象抽象，JDK 与 CGLIB 都实现 `getProxy`/`getProxy(classLoader)`/`getProxyClass`；`ProxyFactory.getProxy(TargetSource)` 静态方法强制 `proxyTargetClass=true`（用于 TargetSource 无接口场景）。

## 六、JDK 动态代理与 CGLIB 子类

`JdkDynamicAopProxy` 是 `InvocationHandler` 实现：`getProxy` 用 `Proxy.newProxyInstance(loader, AopProxyUtils.completeProxiedInterfaces(advised), this)` 创建代理，`completeProxiedInterfaces` 会在用户接口基础上补齐 `SpringProxy`、`Advised`、`DecoratingProxy`（可选）；`invoke` 先处理 `equals`/`hashCode`（目标类没有自定义时，避免走 advice）、`DecoratingProxy`、`Advised` 的配置访问方法（`opaque=false` 时），再处理 `exposeProxy`（`AopContext.setCurrentProxy(proxy)`）、延迟取 `targetSource.getTarget()`、按方法取拦截器链 `advised.getInterceptorsAndDynamicInterceptionAdvice(method,targetClass)`；空链直接 `AopUtils.invokeJoinpointUsingReflection`，否则创建 `ReflectiveMethodInvocation(proxy,target,method,args,targetClass,chain).proceed()`；返回值若为 target 自身且返回类型兼容则替换成 proxy（避免把 raw target 暴露给调用方），原始返回类型遇 null 抛 `AopInvocationException`；finally 释放非 static TargetSource、恢复 `AopContext`：

```java
	@Override
	public Object getProxy() {
		return getProxy(ClassUtils.getDefaultClassLoader());
	}

	@Override
	public Object getProxy(@Nullable ClassLoader classLoader) {
		if (logger.isTraceEnabled()) {
			logger.trace("Creating JDK dynamic proxy: " + this.advised.getTargetSource());
		}
		return Proxy.newProxyInstance(determineClassLoader(classLoader), this.cache.proxiedInterfaces, this);
```

```java
				// Make invocation available if necessary.
				oldProxy = AopContext.setCurrentProxy(proxy);
				setProxyContext = true;
			}

			// Get as late as possible to minimize the time we "own" the target,
			// in case it comes from a pool.
			target = targetSource.getTarget();
			Class<?> targetClass = (target != null ? target.getClass() : null);

			// Get the interception chain for this method.
			List<Object> chain = this.advised.getInterceptorsAndDynamicInterceptionAdvice(method, targetClass);

			// Check whether we have any advice. If we don't, we can fall back on direct
			// reflective invocation of the target, and avoid creating a MethodInvocation.
			if (chain.isEmpty()) {
				// We can skip creating a MethodInvocation: just invoke the target directly
				// Note that the final invoker must be an InvokerInterceptor so we know it does
				// nothing but a reflective operation on the target, and no hot swapping or fancy proxying.
				Object[] argsToUse = AopProxyUtils.adaptArgumentsIfNecessary(method, args);
				retVal = AopUtils.invokeJoinpointUsingReflection(target, method, argsToUse);
			}
			else {
				// We need to create a method invocation...
				MethodInvocation invocation =
						new ReflectiveMethodInvocation(proxy, target, method, args, targetClass, chain);
				// Proceed to the joinpoint through the interceptor chain.
				retVal = invocation.proceed();
			}
```

`CglibAopProxy` 用 CGLIB `Enhancer`：以目标类为 superclass（若 targetClass 本身是 CGLIB 代理类则取其父类并补充接口），接口用 `AopProxyUtils.completeProxiedInterfaces(advised)`，`SpringNamingPolicy` 命名、`ClassLoaderAwareGeneratorStrategy` 处理类加载，`ProxyCallbackFilter` 按方法选择回调类型；`getCallbacks` 创建 `DynamicAdvisedInterceptor`（正常 advice）、`StaticUnadvisedInterceptor`/`DynamicUnadvisedInterceptor`（无 advice 直调 target）、`StaticUnadvisedExposedInterceptor`/`DynamicUnadvisedExposedInterceptor`（exposeProxy 时也设置 AopContext）、`StaticDispatcher`/`SerializableNoOp`、`EqualsInterceptor`/`HashCodeInterceptor`；`ProxyCallbackFilter.accept` 根据方法是否被 advice 匹配、targetSource 是否 static、exposeProxy 等返回回调下标；`DynamicAdvisedInterceptor.intercept` 与 JDK 的 `invoke` 结构相同（exposeProxy、targetSource、chain、空链反射/否则 ReflectiveMethodInvocation、finally 释放/恢复）；`ObjenesisCglibAopProxy` 用 Objenesis 直接创建代理类实例（绕过构造器，适配无默认构造器/带参构造器的 target），Objenesis 失败才尝试默认/给定参数构造器：

```java
			// Validate the class, writing log messages as necessary.
			validateClassIfNecessary(proxySuperClass, classLoader);

			// Configure CGLIB Enhancer...
			Enhancer enhancer = createEnhancer();
			if (classLoader != null) {
				enhancer.setClassLoader(classLoader);
				if (classLoader instanceof SmartClassLoader smartClassLoader &&
						smartClassLoader.isClassReloadable(proxySuperClass)) {
					enhancer.setUseCache(false);
				}
			}
			enhancer.setSuperclass(proxySuperClass);
			enhancer.setInterfaces(AopProxyUtils.completeProxiedInterfaces(this.advised));
			enhancer.setNamingPolicy(SpringNamingPolicy.INSTANCE);
			enhancer.setAttemptLoad(enhancer.getUseCache() && AotDetector.useGeneratedArtifacts());
			enhancer.setStrategy(KotlinDetector.isKotlinType(proxySuperClass) ?
					new ClassLoaderAwareGeneratorStrategy(classLoader) :
					new ClassLoaderAwareGeneratorStrategy(classLoader, undeclaredThrowableStrategy)
			);

			Callback[] callbacks = getCallbacks(rootClass);
			Class<?>[] types = new Class<?>[callbacks.length];
			for (int x = 0; x < types.length; x++) {
				types[x] = callbacks[x].getClass();
			}
			// fixedInterceptorMap only populated at this point, after getCallbacks call above
			ProxyCallbackFilter filter = new ProxyCallbackFilter(
					this.advised.getConfigurationOnlyCopy(), this.fixedInterceptorMap, this.fixedInterceptorOffset);
			enhancer.setCallbackFilter(filter);
			enhancer.setCallbackTypes(types);
```

```java
	@Override
	protected Object createProxyClassAndInstance(Enhancer enhancer, Callback[] callbacks) {
		Class<?> proxyClass = enhancer.createClass();
		Object proxyInstance = null;

		if (objenesis.isWorthTrying()) {
			try {
				proxyInstance = objenesis.newInstance(proxyClass, enhancer.getUseCache());
			}
			catch (Throwable ex) {
				logger.debug("Unable to instantiate proxy using Objenesis, " +
						"falling back to regular proxy construction", ex);
			}
		}

		if (proxyInstance == null) {
			// Regular instantiation via default constructor...
			try {
				Constructor<?> ctor = (this.constructorArgs != null ?
						proxyClass.getDeclaredConstructor(this.constructorArgTypes) :
						proxyClass.getDeclaredConstructor());
				ReflectionUtils.makeAccessible(ctor);
				proxyInstance = (this.constructorArgs != null ?
						ctor.newInstance(this.constructorArgs) : ctor.newInstance());
			}
			catch (Throwable ex) {
				throw new AopConfigException("Unable to instantiate proxy using Objenesis, " +
						"and regular proxy instantiation via default constructor fails as well", ex);
			}
		}

		((Factory) proxyInstance).setCallbacks(callbacks);
		return proxyInstance;
	}
```

```java
		@Override
		@Nullable
		public Object intercept(Object proxy, Method method, Object[] args, MethodProxy methodProxy) throws Throwable {
			Object oldProxy = null;
			boolean setProxyContext = false;
			Object target = null;
			TargetSource targetSource = this.advised.getTargetSource();
			try {
				if (this.advised.exposeProxy) {
					// Make invocation available if necessary.
					oldProxy = AopContext.setCurrentProxy(proxy);
					setProxyContext = true;
				}
				// Get as late as possible to minimize the time we "own" the target, in case it comes from a pool...
				target = targetSource.getTarget();
				Class<?> targetClass = (target != null ? target.getClass() : null);
				List<Object> chain = this.advised.getInterceptorsAndDynamicInterceptionAdvice(method, targetClass);
				Object retVal;
				// Check whether we only have one InvokerInterceptor: that is,
				// no real advice, but just reflective invocation of the target.
				if (chain.isEmpty()) {
					// We can skip creating a MethodInvocation: just invoke the target directly.
					// Note that the final invoker must be an InvokerInterceptor, so we know
					// it does nothing but a reflective operation on the target, and no hot
					// swapping or fancy proxying.
					Object[] argsToUse = AopProxyUtils.adaptArgumentsIfNecessary(method, args);
					retVal = AopUtils.invokeJoinpointUsingReflection(target, method, argsToUse);
				}
				else {
					// We need to create a method invocation...
					retVal = new ReflectiveMethodInvocation(proxy, target, method, args, targetClass, chain).proceed();
				}
				return processReturnType(proxy, target, method, args, retVal);
```

`AdvisedSupport.getInterceptorsAndDynamicInterceptionAdvice` 是两类代理共同的“取链”入口：方法缓存命中直接返回，未命中由 `DefaultAdvisorChainFactory` 按 `advisors` 与目标方法/类生成拦截器列表（可能含 `InterceptorAndDynamicMethodMatcher` 做运行时动态切点检查，SP6 展开）；`CglibAopProxy.validateClassIfNecessary` 会对 `final` 类/`final` 方法/private 方法/跨 ClassLoader 的 package-private 方法做告警（final 方法无法被覆写，调用不会进入代理）；`CglibAopProxy` 的 `setInterceptDuringConstruction(false)` 让构造器中调用方法不经过代理；`JdkDynamicAopProxy` 只能代理接口，目标类若没有接口或按实现类注入，会因类型不匹配/`BeanNotOfRequiredTypeException` 暴露问题；`CglibAopProxy` 生成的是目标类子类，`instanceof` 目标类为 true，但 `this` 引用仍是 raw 对象：

```java
	public List<Object> getInterceptorsAndDynamicInterceptionAdvice(Method method, @Nullable Class<?> targetClass) {
		List<Object> cachedInterceptors;
		if (this.methodCache != null) {
			// Method-specific cache for method-specific pointcuts
			MethodCacheKey cacheKey = new MethodCacheKey(method);
			cachedInterceptors = this.methodCache.get(cacheKey);
			if (cachedInterceptors == null) {
				cachedInterceptors = this.advisorChainFactory.getInterceptorsAndDynamicInterceptionAdvice(
						this, method, targetClass);
				this.methodCache.put(cacheKey, cachedInterceptors);
			}
		}
		else {
			// Shared cache since there are no method-specific advisors (see below).
			cachedInterceptors = this.cachedInterceptors;
			if (cachedInterceptors == null) {
				cachedInterceptors = this.advisorChainFactory.getInterceptorsAndDynamicInterceptionAdvice(
						this, method, targetClass);
				this.cachedInterceptors = cachedInterceptors;
			}
		}
		return cachedInterceptors;
```

## 七、代理边界、排障与面试速答

### 7.1 默认值速查

- **开启**：`@EnableAspectJAutoProxy`：`@Import(AspectJAutoProxyRegistrar.class)`；`proxyTargetClass=false`、`exposeProxy=false` 默认；需要 `aspectjweaver`；`AopConfigUtils`：`AUTO_PROXY_CREATOR_BEAN_NAME="org.springframework.aop.config.internalAutoProxyCreator"`，APC 升级链 `InfrastructureAdvisorAutoProxyCreator`→`AspectJAwareAdvisorAutoProxyCreator`→`AnnotationAwareAspectJAutoProxyCreator`；新定义 `role=ROLE_INFRASTRUCTURE`、`order=Ordered.HIGHEST_PRECEDENCE`；`forceAutoProxyCreatorToUseClassProxying` 加 `proxyTargetClass=true`，`forceAutoProxyCreatorToExposeProxy` 加 `exposeProxy=true`；Boot `AopAutoConfiguration` 默认 `spring.aop.proxy-target-class=true`、`spring.aop.auto=true`。
- **AbstractAutoProxyCreator**：`extends ProxyProcessorSupport`，实现 `SmartInstantiationAwareBeanPostProcessor`/`BeanFactoryAware`/`Ordered`；`order` 默认 `Ordered.LOWEST_PRECEDENCE`（注册定义覆盖为 HIGHEST）；状态：`targetSourcedBeans`、`earlyBeanReferences`（ConcurrentHashMap，raw→cacheKey 的 marker）、`proxyTypes`、`advisedBeans`、`customTargetSourceCreators`、`interceptorNames`、`applyCommonInterceptorsFirst=true`；`getCacheKey`：有 beanName 用 beanName（FactoryBean 前加 `&`），否则 Class；`postProcessBeforeInstantiation`：`targetSourcedBeans.contains`/`advisedBeans` 已缓存返回 null；`isInfrastructureClass`/`shouldSkip` → `advisedBeans=FALSE` 返回 null；`getCustomTargetSource` 存在 → `createProxy` 后加入 targetSourcedBeans 返回代理；`getEarlyBeanReference`：`earlyBeanReferences.put(cacheKey,bean)`+`wrapIfNecessary`；`postProcessAfterInitialization`：`earlyBeanReferences.remove(cacheKey)!=bean` 才 `wrapIfNecessary`；`wrapIfNecessary`：跳过 targetSourced/advised FALSE/infrastructure/shouldSkip；`getAdvicesAndAdvisorsForBean` 为 `DO_NOT_PROXY` → FALSE 返回 raw；否则 `createProxy(...,new SingletonTargetSource(bean))`、缓存 proxyTypes；`createProxy`→`buildProxy`：`new ProxyFactory().copyFrom(this)`；`proxyTargetClass` 时 JDK Proxy/lambda 补接口；否则 `shouldProxyTargetClass`（preserveTargetClass）→true 或 `evaluateProxyInterfaces`；`Advisor[] advisors = buildAdvisors`（common interceptors + specific，`applyCommonInterceptorsFirst=true`）；`proxyFactory.setTargetSource`、`setFrozen(freezeProxy)`、`setPreFiltered(advisorsPreFiltered)`；`getProxy(classLoader)`/`getProxyClass`；`ProxyProcessorSupport.evaluateProxyInterfaces`：过滤配置回调接口（InitializingBean/DisposableBean/Closeable/AutoCloseable/直接扩展 Aware 的接口）与内部语言接口（GroovyObject/cglib Factory/bytebuddy MockAccess），接口需有方法；有合理接口→全部 targetInterfaces 加入；否则 `setProxyTargetClass(true)`；`isInfrastructureClass`：Advice/Pointcut/Advisor/AopInfrastructureBean（AspectJ 再排除 @Aspect）；`shouldSkip`：`AutoProxyUtils.isOriginalInstance`（`ORIGINAL_INSTANCE_SUFFIX`），AspectJ 子类再按 aspectName 跳过 aspect bean。
- **Advisor 发现/匹配**：`AbstractAdvisorAutoProxyCreator.findCandidateAdvisors`=`BeanFactoryAdvisorRetrievalHelper.findAdvisorBeans()`（容器+父容器 Advisor bean，跳过创建中的 bean，缓存，`isEligibleAdvisorBean` 过滤；Infrastructure 只 ROLE_INFRASTRUCTURE）；`findEligibleAdvisors`=findCandidate→findAdvisorsThatCanApply→extendAdvisors→sortAdvisors；`findAdvisorsThatCanApply` 设 `ProxyCreationContext.setCurrentProxiedBeanName`（ThreadLocal）并清；`AopUtils.canApply`：ClassFilter→MethodMatcher.TRUE→遍历 targetClass（非 JDK Proxy 时用 userClass）及接口方法，同一方法匹配任意方法即 true（`IntroductionAwareMethodMatcher` 带 hasIntroductions）；`findAdvisorsThatCanApply` 先 IntroductionAdvisor（classFilter）再 PointcutAdvisor（无 Pointcut 默认适用）；`advisorsPreFiltered=true`；默认 `sortAdvisors=AnnotationAwareOrderComparator.sort`；AspectJ 子类 `AspectJPrecedenceComparator`+`PartialOrder.sort`，`extendAdvisors` 加 `ExposeInvocationInterceptor`，`shouldSkip` 跳过 aspect 自身；`afterSingletonsInstantiated`/`destroy` 清 `ShadowMatchUtils` 缓存；`ProxyCreationContext` ThreadLocal 供切点评估读当前 beanName。
- **@Aspect**：`AnnotationAwareAspectJAutoProxyCreator`：`initBeanFactory` 建 `ReflectiveAspectJAdvisorFactory`/`BeanFactoryAspectJAdvisorsBuilder`；`findCandidateAdvisors`=父类+`buildAspectJAdvisors()`；`isInfrastructureClass` 排除 aspect；`isEligibleAspectBean` 支持 includePatterns；`BeanFactoryAspectJAdvisorsBuilder`：`aspectBeanNames` volatile、`advisorsCache`/`aspectFactoryCache`；`buildAspectJAdvisors` 首次扫描全部 beanName（`beanNamesForTypeIncludingAncestors(...Object.class,true,false)`，`getType(name,false)` 不提前实例化），`isEligibleBean`+`advisorFactory.isAspect`，`AspectMetadata` per-clause：SINGLETON→`BeanFactoryAspectInstanceFactory`（singleton aspect 缓存 advisors，否则缓存 factory），per-target/per-this 必须非 singleton（否则 `IllegalArgumentException`）→`PrototypeAspectInstanceFactory`；不兼容 aspect debug 跳过；`advisorsCache` 按 aspectName 取；`ReflectiveAspectJAdvisorFactory`：`validate`、`LazySingletonAspectInstanceFactoryDecorator`、`getAdvisorMethods` 排除 @Pointcut、adviceMethodComparator `Around→Before→After→AfterReturning→AfterThrowing` 再按方法名、declarationOrder 固定 0（5.2.7+）、per-target 头插 `SyntheticInstantiationAdvisor`、`@DeclareParents` 生成 introduction advisor；`getAdvisor`→`AspectJExpressionPointcut`（AspectJ PointcutParser/ShadowMatch，有缓存）+`InstantiationModelAwarePointcutAdvisorImpl`；切点仅方法执行 join point（Spring AOP 不支持字段/构造器 AspectJ 织入）；`@Aspect` 需容器 bean + aspectjweaver；advice 方法顺序/`@Order` 规则。
- **ProxyFactory/选择**：`ProxyFactory extends ProxyCreatorSupport extends AdvisedSupport`；`ProxyConfig`：`proxyTargetClass=false`、`optimize=false`、`opaque=false`、`exposeProxy=false`、`frozen=false`（`setFrozen` 在 AutoProxyCreator 为 `freezeProxy`）；`AdvisedSupport`：`targetSource=EmptyTargetSource`、`interfaces`（List，顺序）、`advisors`、`advisorChainFactory=DefaultAdvisorChainFactory.INSTANCE`、`methodCache`/`cachedInterceptors`、`preFiltered=false`；`hasUserSuppliedInterfaces` 排除 SpringProxy/IntroductionAdvisor 接口；`addAdvisors` frozen 抛 `AopConfigException`；`addAdvice`→DefaultPointcutAdvisor/DefaultIntroductionAdvisor；`getInterceptorsAndDynamicInterceptionAdvice` 按 `MethodCacheKey` 缓存，`adviceChanged` 清；`ProxyCreatorSupport.createAopProxy` 调 `AopProxyFactory`（默认 `DefaultAopProxyFactory.INSTANCE`）；`DefaultAopProxyFactory.createAopProxy`：optimize 为 true、proxyTargetClass 为 true 或无用户提供接口时 targetClass null/interfaces/JDK Proxy/lambda→`JdkDynamicAopProxy`，否则 `ObjenesisCglibAopProxy`；不成立→JDK；targetClass 不可确定且无接口抛 `AopConfigException("TargetSource cannot determine target class: Either an interface or a target is required for proxy creation.")`；`ProxyFactory.getProxy(TargetSource)` 强制 proxyTargetClass=true；`getProxyClass` 只生成类。
- **JDK/CGLIB**：JDK：`JdkDynamicAopProxy` implements InvocationHandler/AopProxy/Serializable；`Proxy.newProxyInstance(loader, completeProxiedInterfaces(advised), this)`（补齐 SpringProxy/Advised/DecoratingProxy）；invoke 处理 equals/hashCode（target 未定义时）、DecoratingProxy、Advised 方法（opaque=false）、exposeProxy→AopContext.setCurrentProxy、targetSource.getTarget、chain=`getInterceptorsAndDynamicInterceptionAdvice`；空链→`AopUtils.invokeJoinpointUsingReflection`，否则 `ReflectiveMethodInvocation(...).proceed()`；返回 target 自身且类型兼容→proxy；原始类型 null→`AopInvocationException`；finally release/restore；CGLIB：`CglibAopProxy`（Enhancer superclass target，若目标为 CGLIB 类取 superclass 补接口；completeProxiedInterfaces；SpringNamingPolicy/ClassLoaderAwareGeneratorStrategy；ProxyCallbackFilter；callbacks：DynamicAdvisedInterceptor/Static/DynamicUnadvised(Exposed)Interceptor/StaticDispatcher/SerializableNoOp/EqualsInterceptor/HashCodeInterceptor；`DynamicAdvisedInterceptor.intercept` 同 JDK invoke 结构；`ObjenesisCglibAopProxy` Objenesis 创建实例（绕过构造器）失败回退构造器；`validateClassIfNecessary` 告警 final 类/final 方法/private/跨 ClassLoader package-private；`setInterceptDuringConstruction(false)`；不能代理 final 类、final/private/static 方法，构造器不拦截）；CGLIB 代理是子类（`instanceof` 目标类 true），JDK 只接口（按实现类注入失败）；`AopContext.currentProxy()` 需 exposeProxy=true，否则 IllegalStateException。
- **Boot/AspectJ 补充**：Boot `AopAutoConfiguration` 默认 `spring.aop.proxy-target-class=true`、`spring.aop.auto=true`；AspectJ LTW/编译织入不是 Spring AOP 默认路径（需 `@EnableLoadTimeWeaving` 或 AspectJ 编译器）；`@EnableAspectJAutoProxy` 每个 context 单独开启；`@Aspect` 默认 singleton 且无状态（并发安全）；`@Order`/`Ordered` 影响 aspect 顺序；`@Around` 必须调用 `proceed()` 才会执行目标方法；`ProceedingJoinPoint`/`JoinPoint` 参数由 `ExposeInvocationInterceptor` 支撑。

### 7.2 排障清单

- **没有进入切面/advice 不执行**：确认类是否是 Spring bean（非手动 `new`）、是否通过代理调用（外部调用；同类内部 `this.method()` 自调用绕过代理）、方法是否 public 且非 final/static/private（CGLIB 限制）、JDK 代理是否按接口注入且接口方法被子类/接口声明（类特有方法不会被 JDK 代理）；确认 `@EnableAspectJAutoProxy` 在对应容器、`aspectjweaver` 在 classpath、`@Aspect` 类本身是 bean（`@Component`/`@Bean`/扫描）；确认切点表达式匹配目标方法（`execution(* com.x.FooService.*(..))` 的包名/返回值/参数/修饰符；`@annotation` 需注解在方法上；`this`/`target` 与代理类型关系；Spring AOP 不匹配字段/构造器/私有方法）；确认 `@Order` 不是让切面互相覆盖（多重代理/顺序）；确认没有被 `@Conditional`/profile 跳过或 `excludeFilters` 排除；确认 `proxyTargetClass` 与接口注入一致（否则类型转换失败而不是 advice 不执行）。
- **AopConfigException/代理创建失败**：`Could not generate CGLIB subclass of class ...: Common causes ... final class or non-visible class` → 类/方法 final、类不可见（private 内部类/package-private 跨 ClassLoader）、目标类是 JDK 代理/lambda 被强制 CGLIB；改 `proxyTargetClass=false`/抽接口/去 final/放宽可见性；`Unable to instantiate proxy using Objenesis` → 目标类没有可用构造器且 Objenesis 失败（通常类/模块访问问题）；`TargetSource cannot determine target class: Either an interface or a target is required...` → ProxyFactory 没设 target/targetClass 且没接口；`Cannot add advisor: Configuration is frozen.` → frozen 后改 advisor，创建前配置或关闭 frozen；`AopInvocationException: Null return value from advice does not match primitive return type` → advice 返回 null 而目标方法返回基本类型；`IllegalStateException: Cannot find current proxy: Set 'exposeProxy' property on 'Advised' to expose it`（AopContext.currentProxy 未开启 exposeProxy）；`NoClassDefFoundError: org/aspectj/lang/annotation/Aspect` 或 `PointcutParser` → 缺 aspectjweaver / `@EnableAspectJAutoProxy` 依赖；`BeanNotOfRequiredTypeException: Bean named 'x' is expected to be of type 'XImpl' but was actually of type 'jdk.proxy...'` → JDK 代理按实现类注入，改为接口/`proxyTargetClass=true`。
- **@Aspect/顺序/状态坑**：aspect bean 默认 singleton，advice 内不要放共享可变状态（用 ThreadLocal/局部变量）；`@Around` 不调 `proceed()` 会吞掉目标方法；`@Around` 未返回目标值导致业务返回 null；`@Before` 抛异常阻止目标执行；`@After` 在 finally 中执行（晚于 `@AfterReturning`/`@AfterThrowing`），`@AfterReturning`/`@AfterThrowing` 互斥；`@AfterThrowing` 可处理/不处理异常（`throwing` 参数匹配类型）；`@Order` 决定跨 aspect 嵌套顺序（值小在外层先入后出）；同一 aspect 内 advice 顺序按类型 `Around→Before→After→AfterReturning→AfterThrowing` + 方法名（declarationOrder 0），不要依赖源码声明顺序；`perthis`/`pertarget` aspect 不能声明 singleton（`IllegalArgumentException`）；`@Pointcut` 方法不会被当作 advice；`@Aspect` 类被排除代理（不会被自身切面增强），不要把业务逻辑写在 aspect 里；`@Aspect` 多实例/原型注意缓存（`PrototypeAspectInstanceFactory`）；`@DeclareParents` introduction 会加接口，JDK 代理接口列表变化。
- **代理类型/自调用/事务/异步**：JDK 代理对象只实现接口（`getClass().getSimpleName()` 含 `$Proxy`，`instanceof XImpl` false）；CGLIB 是子类，final 类/方法失败；按实现类注入 JDK 代理失败；`this` 是 raw target，自调用 `this.foo()` 不会经过代理，`@Transactional`/`@Async`/`@Cacheable`/自定义切面在自调用、private/final/static 方法上不生效（SP7/SP8 展开）；`AopContext.currentProxy()` 需要 `exposeProxy=true`，且它返回当前线程 ThreadLocal 的 proxy，异步线程不继承（用 `AopContext` 的 NamedThreadLocal 非 Inheritable）；`@Async` 的代理/线程切换与事务上下文不同；`@Transactional` 与自定义 AOP 顺序（默认 `@Order`/`Ordered`，`@EnableTransactionManagement` 的 advisor 是 `Ordered.LOWEST_PRECEDENCE`，可通过 `order` 属性调整）；嵌套代理/多重代理（`@EnableCaching`+`@EnableAspectJAutoProxy` 共用 internalAutoProxyCreator 并 escalate；自定义 BPP 返回代理可能与自动代理叠加）；循环依赖 + 提前代理见 SP4（raw vs wrapped、earlyBeanReferences、allowRawInjectionDespiteWrapping）。
- **Advisor/切点/performance**：`AopUtils.canApply` 是类级别快速过滤，运行时还会做方法级 `MethodMatcher`/动态切点；每调用 `getInterceptorsAndDynamicInterceptionAdvice` 先查 `methodCache`（`MethodCacheKey`），但 `AdvisedSupport` 每次 `adviceChanged` 会清；代理方法调用链有反射/参数适配/`MethodInvocation` 创建开销，热点方法不要滥用精细动态切点；`@Aspect` 表达式正则/类型匹配缓存由 AspectJ `ShadowMatchUtils` 提供，`AspectJAwareAdvisorAutoProxyCreator` 在 `afterSingletonsInstantiated`/`destroy` 清缓存；`evaluateProxyInterfaces` 过滤 Spring 回调接口（避免 `InitializingBean` 充当业务接口产生奇怪代理）；`@EnableAspectJAutoProxy(proxyTargetClass=true)`/Boot 默认 CGLIB 可能让 `@Autowired` 按类注入正常，但 final 类/方法限制仍在；`@EnableAspectJAutoProxy(exposeProxy=true)` 有 ThreadLocal 开销，仅自调用需要时开启；`AOP` 代理对 final/private/static/构造器/自调用/字段无解，必要时用 AspectJ 编译期/加载期织入（LTW）或重构（抽取服务接口/拆分 bean/注入自身）。
- **AOP 代理与 DI/SP4 的交叉**：AOP 代理由 `postProcessAfterInitialization`（或 `getEarlyBeanReference`）产生，SP4 的提前引用、`earlyBeanReferences`、`raw vs wrapped` 异常都与此相关；`@Autowired` 注入接口时拿到代理、按实现类拿到 CGLIB 子类（Boot 默认）或失败（JDK）；`FactoryBean`/`&` 名称与代理：`targetSourcedBeans`、`proxyTypes` 以 `&` 作 cacheKey；`@Lazy` 注入代理（SP3）与 AOP 代理叠加时可能双重代理/依赖代理顺序；`BeanPostProcessor` 自身/`Advisor`/`Pointcut` 被 `isInfrastructureClass` 跳过（避免代理基础设施造成 ClassCastException 或自切）；`@Aspect` 中的依赖注入（aspect 本身是 bean，由容器注入）与依赖 aspect 初始化顺序的循环（可 `@Lazy`）。
- **常见问题速查**：`@EnableAspectJAutoProxy` 默认 JDK、Boot 默认 CGLIB；`@EnableAspectJAutoProxy(proxyTargetClass=true)` 不等于所有 bean CGLIB（接口/JDK Proxy/lambda 仍 JDK）；`@Aspect` 需要 bean/`aspectjweaver`；`@Aspect` 类不代理；`@Around` 必须 `proceed()`；`@After` 最后执行；`AopContext.currentProxy()` 需 exposeProxy；`this` 自调用不走代理；`@Transactional` 自调用失效；`ProxyFactory` frozen 后不能加 advisor；`AopConfigException` 多由 final/类不可见/JDK 代理按实现型注入/缺 aspectjweaver 引发；`isInfrastructureClass` 跳过 Advice/Pointcut/Advisor/AopInfrastructureBean/@Aspect；`ProxyCreationContext` ThreadLocal 只在 Advisor 匹配期间有 beanName；`ExposeInvocationInterceptor` 由 AspectJ 子类加入链头。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| @EnableAspectJAutoProxy 做了什么/自动代理器如何注册？ | `@Import(AspectJAutoProxyRegistrar)`→`AopConfigUtils.registerAspectJAnnotationAutoProxyCreatorIfNecessary`；固定 bean 名 `org.springframework.aop.config.internalAutoProxyCreator`；APC 升级链 Infrastructure→AspectJAware→AnnotationAware，现有定义按优先级改 beanClassName 不重复注册；新定义 role=INFRASTRUCTURE、order=HIGHEST_PRECEDENCE；`proxyTargetClass`/`exposeProxy` 通过 `forceAutoProxyCreatorTo...` 写属性；默认 false/false，需 aspectjweaver，当前 context 生效；Boot 默认 `spring.aop.proxy-target-class=true`。 |
| AbstractAutoProxyCreator 的代理时机/流程？ | 实现 SmartInstantiationAwareBPP+BeanFactoryAware+Ordered；`postProcessBeforeInstantiation`：自定义 TargetSource→立即 createProxy 返回并记 targetSourcedBeans；否则基础设施/已判定无需代理返回 null；`getEarlyBeanReference`：earlyBeanReferences.put(cacheKey,bean)+wrapIfNecessary（SP4 提前代理）；`postProcessAfterInitialization`：marker 不等于 bean 才 wrapIfNecessary；`wrapIfNecessary`：跳过 targetSourced/advisedBeans FALSE/infrastructure（Advice/Pointcut/Advisor/AopInfrastructureBean/@Aspect）/shouldSkip（original instance/aspect 自身）；`getAdvicesAndAdvisorsForBean`=DO_NOT_PROXY 则 FALSE 返回 raw，否则 createProxy(SingletonTargetSource(bean))、缓存 proxyTypes；`buildProxy`：ProxyFactory.copyFrom→proxyTargetClass/JDK Proxy/lambda 补接口→shouldProxyTargetClass(preserveTargetClass)/evaluateProxyInterfaces（过滤配置回调/内部语言接口，合理接口→加全部，否则 setProxyTargetClass(true)）→buildAdvisors（common+specific，common first）→setTargetSource/frozen/preFiltered→getProxy；`proxyTypes` 供 predict/determineBeanType；`advisorsPreFiltered=true`（AbstractAdvisor 子类）。 |
| Advisor 如何找/筛选/排序？ | `AbstractAdvisorAutoProxyCreator`：findCandidateAdvisors=`BeanFactoryAdvisorRetrievalHelper.findAdvisorBeans`（容器+父容器 Advisor，跳过创建中、缓存、isEligibleAdvisorBean；Infrastructure 只 ROLE_INFRASTRUCTURE）；findEligibleAdvisors=findCandidates→findAdvisorsThatCanApply（ThreadLocal ProxyCreationContext 设 beanName；`AopUtils.findAdvisorsThatCanApply`；`AopUtils.canApply`：ClassFilter→MethodMatcher.TRUE→遍历 userClass+接口方法，匹配任一 true；返回空 DO_NOT_PROXY）→extendAdvisors→sortAdvisors（AnnotationAwareOrderComparator；AspectJ 子类 AspectJPrecedenceComparator+PartialOrder，extendAdvisors 加 ExposeInvocationInterceptor，shouldSkip aspect 自身，清 ShadowMatchUtils 缓存）；`advisorsPreFiltered=true` 运行时可跳过 ClassFilter；无 Pointcut 的 Advisor 默认适用；IntroductionAdvisor 只看 ClassFilter。 |
| @Aspect 如何变成 Advisor？ | AnnotationAwareAspectJAutoProxyCreator：initBeanFactory 建 ReflectiveAspectJAdvisorFactory/BeanFactoryAspectJAdvisorsBuilder；findCandidateAdvisors=父类+aspectJAdvisorsBuilder.buildAspectJAdvisors()；isInfrastructureClass 排除 aspect；isEligibleAspectBean 支持 includePatterns；builder 首次扫描全部 beanName（getType(name,false) 防提前实例化）、isEligibleBean+isAspect；AspectMetadata per-clause：SINGLETON→BeanFactoryAspectInstanceFactory（singleton 缓存 advisors 否则缓存 factory）；per-target/per-this 必须非 singleton（否则 IllegalArgumentException）→PrototypeAspectInstanceFactory；ReflectiveAspectJAdvisorFactory.getAdvisors：validate、LazySingletonAspectInstanceFactoryDecorator、getAdvisorMethods（排除 @Pointcut，按 Around→Before→After→AfterReturning→AfterThrowing 再按方法名；declarationOrder=0 5.2.7+）、@DeclareParents introduction、per-target SyntheticInstantiationAdvisor；getAdvisor→AspectJExpressionPointcut（PointcutParser/ShadowMatch 缓存）+InstantiationModelAwarePointcutAdvisorImpl；@Aspect 需容器 bean/aspectjweaver，只支持方法执行切点。 |
| ProxyFactory 如何选择 JDK/CGLIB？ | ProxyFactory extends ProxyCreatorSupport extends AdvisedSupport；ProxyCreatorSupport.createAopProxy→AopProxyFactory（默认 DefaultAopProxyFactory）；DefaultAopProxyFactory：optimize 为 true、proxyTargetClass 为 true 或无用户提供接口时 targetClass 必须可确定（否则 `AopConfigException("TargetSource cannot determine target class...")`）：targetClass null/接口/JDK Proxy/lambda→JdkDynamicAopProxy，否则 ObjenesisCglibAopProxy；不成立→JDK；hasUserSuppliedInterfaces 排除 SpringProxy/IntroductionAdvisor 接口；ProxyProcessorSupport.evaluateProxyInterfaces 过滤回调/内部语言接口，有合理接口加全部，否则 setProxyTargetClass(true)；proxyTargetClass=true 仍对接口/lambda 回退 JDK；optimize 也偏 CGLIB；ProxyFactory.getProxy(TargetSource) 强制 proxyTargetClass=true；ProxyConfig 默认 proxyTargetClass=false、optimize=false、opaque=false、exposeProxy=false、frozen=false；AdvisedSupport.addAdvisors frozen 抛异常，addAdvice 包装 DefaultPointcutAdvisor；getInterceptors... 按 MethodCacheKey 缓存，adviceChanged 清。 |
| JDK 与 CGLIB 代理如何工作/限制？ | JDK：JdkDynamicAopProxy（InvocationHandler/AopProxy）；Proxy.newProxyInstance(completeProxiedInterfaces)（SpringProxy/Advised/DecoratingProxy）；invoke 处理 equals/hashCode（target 未定义时）/DecoratingProxy/Advised；exposeProxy→AopContext.setCurrentProxy；targetSource.getTarget；chain=advised.getInterceptors...；空链反射 invoke target，否则 ReflectiveMethodInvocation.proceed；返回 target 自身且类型兼容→proxy；原始类型 null→AopInvocationException；finally release/restore；CGLIB：CglibAopProxy（Enhancer 子类；target 是 CGLIB 类取 superclass 补接口；completeProxiedInterfaces；SpringNamingPolicy/ClassLoaderAwareGeneratorStrategy；ProxyCallbackFilter；callbacks DynamicAdvisedInterceptor/Static(Dynamic)Unadvised(Exposed)Interceptor/StaticDispatcher/SerializableNoOp/Equals/HashCodeInterceptor；DynamicAdvisedInterceptor 结构与 JDK invoke 相同；ObjenesisCglibAopProxy 用 Objenesis 绕过构造器实例化；validateClassIfNecessary 告警 final class/final method/private/跨 loader package-private；setInterceptDuringConstruction(false)）；CGLIB 不能 final 类/final/private/static 方法，构造器不拦截；JDK 仅接口方法/按接口注入，CGLIB 子类可按实现类注入；this 自调用都不走代理；AopContext.currentProxy 需 exposeProxy。 |
| 常见坑/排障？ | 切面不生效先查：是否 Spring bean、外部调用（自调用失效）、方法 public 非 final/static/private、JDK 接口 vs 实现类注入、切点表达式、@EnableAspectJAutoProxy 当前 context、aspectjweaver、@Aspect bean 注册、@Order/多代理；`AopConfigException`：CGLIB final/不可见类、ProxyFactory 无 target/接口、frozen 后 addAdvisor、`AopInvocationException` primitive null；`BeanNotOfRequiredTypeException` JDK 代理按实现类注入；`IllegalStateException` AopContext 未 exposeProxy；缺 aspectjweaver → NoClassDefFoundError；@Aspect singleton 状态并发；@Around 不 proceed/不返回；@After 最后；@AfterReturning/AfterThrowing 互斥；per-target aspect 不能 singleton；AOP 不拦字段/构造器/自调用/private/final/static；Spring AOP 非 AspectJ LTW；Boot 默认 CGLIB 不代表接口目标不用 JDK；SP4 提前代理/raw vs wrapped；SP7/SP8 事务自调用/传播/顺序。 |

## 八、写在最后

SP5 的主线：**开启/注册**（`@EnableAspectJAutoProxy`→`AspectJAutoProxyRegistrar`→`AopConfigUtils` 升级 `internalAutoProxyCreator`，默认 JDK/无合理接口 CGLIB，Bean 默认 `proxyTargetClass=true`）→**自动代理器**（`AbstractAutoProxyCreator` 在 `postProcessBeforeInstantiation`/`getEarlyBeanReference`/`postProcessAfterInitialization` 三个 BPP 时点判断 `wrapIfNecessary`，`buildProxy` 用 `ProxyFactory.copyFrom` 复制配置、`evaluateProxyInterfaces`/`shouldProxyTargetClass` 决定接口或类代理、`buildAdvisors` 合并通用与特定 Advisor、`ProxyFactory.getProxy` 生成代理）→**Advisor 发现与匹配**（`AbstractAdvisorAutoProxyCreator.findCandidateAdvisors` 从容器/父容器取 Advisor；`findAdvisorsThatCanApply` 设 `ProxyCreationContext` 后由 `AopUtils.canApply` 做 ClassFilter+MethodMatcher 类级预筛；`extendAdvisors`/`sortAdvisors` 处理 `ExposeInvocationInterceptor` 与 AspectJ 偏序；`@Aspect` 由 `AnnotationAwareAspectJAutoProxyCreator`+`BeanFactoryAspectJAdvisorsBuilder`+`ReflectiveAspectJAdvisorFactory` 转成 `InstantiationModelAwarePointcutAdvisorImpl`，切点走 `AspectJExpressionPointcut` 缓存）→**代理实现**（`DefaultAopProxyFactory` 在 `optimize/proxyTargetClass/无用户接口` 时按目标类型选 JDK 或 CGLIB；JDK 代理只代理接口并用 `InvocationHandler` 取拦截器链；CGLIB 用 `Enhancer` 子类+`Objenesis` 实例化；两者调用时都经 `AdvisedSupport.getInterceptorsAndDynamicInterceptionAdvice` 取链，空链反射、非空交给 `ReflectiveMethodInvocation.proceed()`）。下一篇 SP6 进入 **AOP 拦截器链**：`DefaultAdvisorChainFactory` 如何对每个方法做切点匹配、`DefaultAdvisorAdapterRegistry` 如何把 `MethodBeforeAdvice`/`AfterReturningAdvice`/`ThrowsAdvice`/`MethodInterceptor` 适配成 `MethodInterceptor`、`ReflectiveMethodInvocation.proceed` 的递归/索引/拦截器顺序、`ExposeInvocationInterceptor`/`AspectJMethodBeforeAdvice`/`AspectJAroundAdvice`/`AspectJAfterAdvice`/`AspectJAfterReturningAdvice`/`AspectJAfterThrowingAdvice` 的真实执行语义、`MethodInvocationProceedingJoinPoint` 与 `ProceedingJoinPoint`、以及动态切点（`InterceptorAndDynamicMethodMatcher`）与 `@Around`/异常/返回值的处理细节；再之后 SP7/SP8 会看到 `@Transactional` 如何用同一套 Advisor/代理与拦截器链实现事务。

> **本文校验**：Spring Framework 6.2.19（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 `EnableAspectJAutoProxy`、`AspectJAutoProxyRegistrar`、`AopConfigUtils`、`AbstractAutoProxyCreator`、`ProxyProcessorSupport`、`AbstractAdvisorAutoProxyCreator`、`AspectJAwareAdvisorAutoProxyCreator`、`InfrastructureAdvisorAutoProxyCreator`、`AnnotationAwareAspectJAutoProxyCreator`、`BeanFactoryAspectJAdvisorsBuilder`、`ReflectiveAspectJAdvisorFactory`、`AopUtils`、`ProxyCreationContext`、`ProxyFactory`、`ProxyCreatorSupport`、`AdvisedSupport`、`DefaultAopProxyFactory`、`JdkDynamicAopProxy`、`CglibAopProxy`、`ObjenesisCglibAopProxy` 等；默认值与行为以 6.2.19 源码为准。
