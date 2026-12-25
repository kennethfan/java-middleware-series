# Spring 源码深挖 ⑤/12 · AOP 代理：@EnableAspectJAutoProxy、AbstractAutoProxyCreator、JDK/CGLIB 与 Advisor 匹配

**Spring Framework 6.2.19 的 AOP 是“代理对象 + Advisor 匹配 + 拦截器链”三件套，SP5 聚焦前两件——代理怎么创建、Advisor 怎么找到并筛选，调用链本身留给 SP6。** ① **开启与注册**：@EnableAspectJAutoProxy 通过 @Import(AspectJAutoProxyRegistrar.class) 让 AspectJAutoProxyRegistrar 调 AopConfigUtils.registerAspectJAnnotationAutoProxyCreatorIfNecessary(registry)，在固定 bean 名 org.springframework.aop.config.internalAutoProxyCreator 注册或升级自动代理创建器；升级链是 InfrastructureAdvisorAutoProxyCreator → AspectJAwareAdvisorAutoProxyCreator → AnnotationAwareAspectJAutoProxyCreator，已有定义按优先级改类名，不重复注册；新定义的 role=ROLE_INFRASTRUCTURE、order=Ordered.HIGHEST_PRECEDENCE，确保它作为 BeanPostProcessor 尽量早执行。② **自动代理创建器**：AbstractAutoProxyCreator 同时实现 SmartInstantiationAwareBeanPostProcessor、BeanFactoryAware、Ordered，在 postProcessBeforeInstantiation（可短路，主要服务自定义 TargetSource）、getEarlyBeanReference（SP4 三级缓存提前代理）、postProcessAfterInitialization（正常代理）三个时点工作；wrapIfNecessary 判断是否需要代理，buildProxy 用 ProxyFactory 选择 JDK/CGLIB 并加入 Advisors。③ **Advisor 来源与匹配**：AbstractAdvisorAutoProxyCreator 从容器/父容器取 Advisor bean，AopUtils.findAdvisorsThatCanApply 用 ClassFilter + MethodMatcher 做类级预筛；@Aspect 类由 AnnotationAwareAspectJAutoProxyCreator 的 BeanFactoryAspectJAdvisorsBuilder + ReflectiveAspectJAdvisorFactory 转成 InstantiationModelAwarePointcutAdvisorImpl。④ **代理实现**：DefaultAopProxyFactory 依据 optimize、proxyTargetClass 与 hasUserSuppliedInterfaces 选择 JdkDynamicAopProxy 或 ObjenesisCglibAopProxy；JDK 代理基于接口，CGLIB 是目标类子类。⑤ **边界**：Spring AOP 只拦截经代理的外部方法调用，不拦字段、构造器、自调用、private/final/static 方法；this 始终是 raw target，自调用不走代理；@Aspect 类本身不会被代理；@Around 必须调用 proceed()；Bean 默认 proxyTargetClass=true 是 Boot 的默认值，不是 Spring AOP 的默认值。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 5 篇（核心）：AOP 代理。源码锁定 **Spring Framework 6.2.19**（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① Spring AOP 是运行时代理，仅拦截经代理的方法调用，不拦字段/构造器/自调用；② @EnableAspectJAutoProxy 默认 proxyTargetClass=false，有合理接口走 JDK、无合理接口会被设 CGLIB；Boot 默认 proxy-target-class=true；接口目标仍走 JDK；③ JDK 只代理接口方法，CGLIB 不能代理 final 类、final/private/static 方法，构造器不拦截；④ @Aspect 类不被代理，aspect 必须是容器 Bean，且需要 aspectjweaver；per-target/per-this aspect 不能是 singleton；⑤ 同一 aspect 内 advice 顺序是 Around→Before→After→AfterReturning→AfterThrowing（再按方法名），declarationOrder 固定 0；@After 在 finally 中最后执行；跨 aspect 按 @Order；⑥ frozen 的 ProxyFactory 再加 Advisor 抛异常；方法级拦截器缓存按 methodCache，adviceChanged 清缓存；排序由 sortAdvisors 决定；⑦ this 是 raw target，自调用不走代理（@Transactional 自调用失效），JDK 代理按接口注入，自调用需 AopContext.currentProxy() 或拆分 Bean。

---

## 一、开启与注册：@EnableAspectJAutoProxy 与 AopConfigUtils

![Spring AOP proxy](05-AOP代理-figs/fig1-aop-proxy.png)

@EnableAspectJAutoProxy 本身只做导入：@Import(AspectJAutoProxyRegistrar.class)；它有两个属性，proxyTargetClass 默认 false、exposeProxy 默认 false。AspectJAutoProxyRegistrar.registerBeanDefinitions 先调用 AopConfigUtils.registerAspectJAnnotationAutoProxyCreatorIfNecessary(registry)，再读取这两个属性：为 true 时分别调用 AopConfigUtils.forceAutoProxyCreatorToUseClassProxying(registry) 与 forceAutoProxyCreatorToExposeProxy(registry)，把属性写到自动代理创建器的 BeanDefinition 上。它只作用于当前 ApplicationContext；父子容器各自声明、各自生效。@Aspect 的解析依赖 AspectJ，classpath 必须存在 aspectjweaver（或对应 AspectJ 依赖）。

AopConfigUtils 的固定 bean 名是 org.springframework.aop.config.internalAutoProxyCreator。registerOrEscalateApcAsRequired 的逻辑是：若 registry 中已有该定义，比较当前类与目标类在 APC_PRIORITY_LIST 中的优先级，只有当前优先级低于目标才 setBeanClassName 升级，且不重新注册；若没有定义，则新建 RootBeanDefinition(cls)，设 source、role=ROLE_INFRASTRUCTURE、属性 order=Ordered.HIGHEST_PRECEDENCE，再注册。这个“优先级升级”设计让 @EnableTransactionManagement、@EnableCaching 与 @EnableAspectJAutoProxy 可以共处于同一容器：例如先由事务开启注册 InfrastructureAdvisorAutoProxyCreator，再由 AOP 开启升级为 AnnotationAwareAspectJAutoProxyCreator，容器中始终只有一个自动代理 BPP，不会出现两套代理叠加。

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
}
```

registerAspectJAnnotationAutoProxyCreatorIfNecessary 最终调用的是 registerOrEscalateApcAsRequired(AnnotationAwareAspectJAutoProxyCreator.class, registry, source)；而 registerAutoProxyCreatorIfNecessary 注册的是 InfrastructureAdvisorAutoProxyCreator，它只接受 ROLE_INFRASTRUCTURE 的 Advisor bean。forceAutoProxyCreatorToUseClassProxying/forceAutoProxyCreatorToExposeProxy 都是对这个固定 BeanDefinition 的属性做 add；若定义还没出现会先注册基础设施版本。Spring Boot 的 AopAutoConfiguration 通过 spring.aop.proxy-target-class 默认 true 创建同一自动代理创建器；`spring.aop.auto=false` 可关闭自动 AOP 配置。注意“Boot 默认 CGLIB”与“@EnableAspectJAutoProxy 默认 JDK”是两个层次：后者是 Spring Framework 注解的默认值，前者是 Boot 自动配置改写的属性。

@EnableAspectJAutoProxy 在 refresh 的 BDRPP/BFPP 阶段由配置类解析器处理（SP1 的 ConfigurationClassPostProcessor），它注册的是 BeanDefinition，不是立刻创建代理。真正代理发生在随后 Bean 创建过程中 AbstractAutoProxyCreator 的 BPP 回调里。因此，“加了 @EnableAspectJAutoProxy 但 Bean 没被代理”要从 Bean 是否经过 BeanPostProcessor、切点是否匹配、是否自调用等方向查，而不是只看注解是否生效。

## 二、AbstractAutoProxyCreator：三个 BPP 时点与代理创建

AbstractAutoProxyCreator 继承 ProxyProcessorSupport，实现 SmartInstantiationAwareBeanPostProcessor、BeanFactoryAware、Ordered；作为自动代理器注册时 order=HIGHEST_PRECEDENCE，但类本身的默认字段是 Ordered.LOWEST_PRECEDENCE。它的核心状态有：targetSourcedBeans（由自定义 TargetSource 直接生成代理的 Bean）、earlyBeanReferences（SP4 提前引用 marker）、proxyTypes（缓存代理 Class，供 predictBeanType/determineBeanType 做类型预测）、advisedBeans（缓存“是否需要代理”的布尔结果）、customTargetSourceCreators、interceptorNames（通用拦截器）与 applyCommonInterceptorsFirst（默认 true）。

它在生命周期里有三个入口。postProcessBeforeInstantiation 在实例化前被调用：若该 Bean 已由 TargetSource 处理过、或 advisedBeans 已缓存判断结果，直接返回 null；若 isInfrastructureClass（Advice/Pointcut/Advisor/AopInfrastructureBean，AspectJ 子类再加 @Aspect）或 shouldSkip（原始实例后缀、aspect bean 自身等）成立，缓存 FALSE 并返回 null；若 getCustomTargetSource 找到自定义 TargetSource，则直接 getAdvicesAndAdvisorsForBean + createProxy，把名称加入 targetSourcedBeans、缓存代理类型并返回代理，从而跳过目标 Bean 的默认实例化。getEarlyBeanReference 在 SP4 的提前暴露阶段调用：先写 earlyBeanReferences.put(cacheKey, bean)，再 wrapIfNecessary，保证循环依赖方拿到的早期引用与最终代理一致。postProcessAfterInitialization 在初始化后调用：如果 `earlyBeanReferences.remove(cacheKey) == bean`，说明提前代理已完成，直接返回 bean；否则 wrapIfNecessary。

wrapIfNecessary 是所有“是否代理”判断的汇合点。先跳过 targetSourcedBeans 已处理、advisedBeans 已判定不需要、isInfrastructureClass/shouldSkip 成立的 Bean；然后向 getAdvicesAndAdvisorsForBean 要匹配的拦截器/Advisor，若返回 DO_NOT_PROXY 就把 advisedBeans 记为 FALSE 并返回原 Bean；否则记 TRUE，createProxy 生成代理，并用 SingletonTargetSource(bean) 包装目标对象。这里的 DO_NOT_PROXY 是 new Object&#91;&#93;{DO_NOT_PROXY} 的标记，不是 null。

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

createProxy 最终走 buildProxy。它先 new ProxyFactory() 并 copyFrom(this) 复制 ProxyConfig 的 proxyTargetClass、optimize、opaque、exposeProxy、frozen 等设置；若 proxyFactory.isProxyTargetClass() 为 true，对 JDK 代理类/lambda 只补接口，普通类直接走 CGLIB；否则先看 shouldProxyTargetClass(beanClass, beanName)（读定义上的 preserveTargetClass 等属性），再 evaluateProxyInterfaces。evaluateProxyInterfaces 会过滤调配置回调接口与被认为“不合理”的接口；存在有方法的业务接口就全部加入，否则 setProxyTargetClass(true)。随后 buildAdvisors 把 interceptorNames 对应的通用拦截器与 specificInterceptors 合并（applyCommonInterceptorsFirst 决定顺序），ProxyFactory.setTargetSource、setFrozen(freezeProxy)、setPreFiltered(advisorsPreFiltered())，最后用原 ClassLoader（必要时回退 SmartClassLoader.getOriginalClassLoader）调 getProxy 或 getProxyClass。proxyTypes 保存代理 Class，使得依赖注入时的类型预测不必提前创建代理。

下图把“一个 Bean 从不代理到生成代理”的过程画成端到端流程。输入是“Bean 定义 + 目标实例 + 容器里的 Advisor”；输出是“原 Bean 或代理对象”。图中的分支对应 wrapIfNecessary 的跳过、DO_NOT_PROXY、自定义 TargetSource 短路和提前引用路径：

![图 2 · 一次 AOP 代理创建的端到端流程](05-AOP代理-figs/fig2-proxy-flow.png)

按图 2 的顺序可以把创建过程读成六步：第一步，Bean 实例化完成后进入 postProcessAfterInitialization（或 SP4 的 getEarlyBeanReference），得到 cacheKey；第二步，如果这个 Bean 是 Advised/Advice/Pointcut/Advisor 等基础设施类型，或者是 @Aspect 本身，直接判定 FALSE、不代理；第三步，getAdvicesAndAdvisorsForBean 从容器取候选 Advisor，并用 AopUtils.findAdvisorsThatCanApply 做类级过滤，再排序；第四步，如果过滤后为空，返回 DO_NOT_PROXY，缓存 FALSE 并返回原始 Bean；第五步，有 Advisor 时 createProxy 构造 ProxyFactory，复制配置、按 proxyTargetClass 与接口情况决定 JDK/CGLIB、加入 Advisors 与 SingletonTargetSource；第六步，getProxy 生成代理，缓存 proxyTypes 与 advisedBeans=TRUE。输入是“目标实例 + 候选 Advisor 集合”，输出是“原 Bean 或代理”；其中任何一步短路都会决定这个 Bean 此后是否还会进入下一轮 BPP 判断。

getEarlyBeanReference 与 postProcessAfterInitialization 的配合是 SP4 提前代理的关键：无循环依赖时，getEarlyBeanReference 从不调用，postProcessAfterInitialization 正常 wrapIfNecessary；有循环依赖时，getEarlyBeanReference 先 wrapIfNecessary 并把原始 bean 记入 earlyBeanReferences，依赖方拿到提前代理，随后 postProcessAfterInitialization 看到 marker 等于当前 bean 就跳过二次包装。若其它 BeanPostProcessor 在 afterInitialization 阶段返回了新对象，可能触发“早期引用是 raw、最终对象是包装”的不一致（SP4 的 BeanCurrentlyInCreationException），所以多个 BPP 的顺序和是否返回新对象需要一起考虑。

## 三、Advisor 的来源与匹配：AbstractAdvisorAutoProxyCreator 与 AopUtils

AbstractAdvisorAutoProxyCreator 把“找候选 Advisor”和“判断能否作用于该 Bean”拆开。默认候选来源是 BeanFactoryAdvisorRetrievalHelper.findAdvisorBeans()：遍历容器与父容器中的 Advisor bean，跳过正在创建中的 bean，按 isEligibleAdvisorBean 过滤并缓存；InfrastructureAdvisorAutoProxyCreator 覆写为只接受 ROLE_INFRASTRUCTURE 的 Advisor 定义。findEligibleAdvisors 依次执行 findCandidateAdvisors → findAdvisorsThatCanApply → extendAdvisors → sortAdvisors，最后返回给 wrapIfNecessary 的 getAdvicesAndAdvisorsForBean。findAdvisorsThatCanApply 会在调用 AopUtils 前设置 ProxyCreationContext.setCurrentProxiedBeanName(beanName)，并在 finally 清空，这个 ThreadLocal 供 bean(...)、@annotation 等切点表达式在匹配时读取当前目标 beanName。

AopUtils.canApply(Pointcut, targetClass, hasIntroductions) 做的是“类级快速判定”：先看 `ClassFilter.matches(targetClass)`；若 MethodMatcher 是 MethodMatcher.TRUE 直接返回 true；否则遍历 ClassUtils.getUserClass(targetClass)（目标不是 JDK 代理类时）与它的全部接口，逐个方法看 MethodMatcher.matches（若实现 IntroductionAwareMethodMatcher 就带 hasIntroductions 参数）。任一方法匹配就返回 true。注意它只回答“这个切点是否可能命中这个类”；真正的方法调用时还会由 DefaultAdvisorChainFactory 用 MethodMatcher 做方法级/运行时判定（SP6），所以类级匹配通过不代表每个方法都会进 advice。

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

Advisor 匹配是“声明式类筛选 + 运行时方法筛选”两级：canApply 阶段只要求目标类上存在任意一个匹配方法，因此即使某个具体方法不在切点内，类也可能被代理；最终方法是否进链由 MethodMatcher 在调用时判断。这会带来“Bean 被代理了但方法没进 advice”的现象，不是代理失效；反过来，类级匹配通过也不代表每个方法都会生成拦截器。理解这两级过滤，排查时才能区分“没有代理”和“代理了但方法未命中”。另外，ProxyCreationContext 的 beanName 只在 Advisor 匹配期间可用，切点求值时若需要读取目标 Bean 名应在匹配上下文中完成，不要把它缓存到切面实例里。

AopUtils.findAdvisorsThatCanApply 先筛 IntroductionAdvisor（它只带 ClassFilter，引入接口），用 canApply(candidate, clazz) 判断；确定 hasIntroductions 后，再筛普通 PointcutAdvisor，调用 canApply(candidate, clazz, hasIntroductions)。没有 Pointcut 的 Advisor（如 DefaultPointcutAdvisor 默认 Pointcut.TRUE）会被当作可适用。advisorsPreFiltered() 在 AbstractAdvisorAutoProxyCreator 中返回 true，表示这些 Advisor 已经过类级预筛，创建 ProxyFactory 时 setPreFiltered(true) 可以省去运行时重复的早期 ClassFilter 判断。sortAdvisors 默认用 AnnotationAwareOrderComparator（读 Ordered/@Order/@Priority）；AspectJ 子类覆写为 AspectJPrecedenceComparator + PartialOrder.sort，处理同一 aspect 内的 After 顺序与跨 aspect 的声明顺序，排序失败会回退父类；extendAdvisors 由 AspectJProxyUtils.makeAdvisorChainAspectJCapableIfNecessary 在链头加入 ExposeInvocationInterceptor 对应的 Advisor，让 ProceedingJoinPoint/AspectJ 切点能通过 ExposeInvocationInterceptor.currentInvocation() 取到当前调用。

AspectJ 子类还覆写了 shouldSkip：按 AspectJPointcutAdvisor.getAspectName().equals(beanName) 跳过 aspect bean 自身，避免“切面代理自己”；afterSingletonsInstantiated/destroy 清理 ShadowMatchUtils 缓存。ProxyCreationContext 的 ThreadLocal 只在 Advisor 匹配期间有效，业务代码不要依赖它。findCandidateAdvisors 的缓存由 BeanFactoryAdvisorRetrievalHelper 管，启动后通常不再扫描容器；如果运行期动态注册新的 Advisor bean，需要考虑自动代理器是否已经缓存了之前的判断，必要时刷新或重建 Bean（生产上不建议运行期热加 Advisor）。

## 四、@Aspect 展开：AnnotationAwareAspectJAutoProxyCreator 与 AdvisorFactory

AnnotationAwareAspectJAutoProxyCreator 在 initBeanFactory 中创建 ReflectiveAspectJAdvisorFactory（默认实现）与 BeanFactoryAspectJAdvisorsBuilder，后者的适配器带 eligible 过滤；findCandidateAdvisors 返回“普通 Advisor bean + @Aspect 生成的 Advisor”的并集；isInfrastructureClass 额外把 aspect 类判为基础设施，避免 aspect 自己被代理；isEligibleAspectBean 支持 includePatterns（XML &lt;aop:include&gt; 等）。BeanFactoryAspectJAdvisorsBuilder.buildAspectJAdvisors 首次执行时扫描全部 beanName（BeanFactoryUtils.beanNamesForTypeIncludingAncestors(..., Object.class, true, false)，并通过 getType(beanName, false) 避免提前实例化），用 advisorFactory.isAspect 识别 aspect；AspectMetadata 的 per-clause 为 SINGLETON 时用 BeanFactoryAspectInstanceFactory，singleton aspect 缓存 advisors，非 singleton 缓存 factory；per-target/per-this 必须是非 singleton aspect bean，否则抛 IllegalArgumentException，并使用 PrototypeAspectInstanceFactory；不兼容的 aspect 捕获异常后 debug 跳过。@Aspect 类被双重排除（isInfrastructureClass 与 shouldSkip），所以 aspect 本身不会进入 AOP 代理。

ReflectiveAspectJAdvisorFactory.getAdvisors 把一个 @Aspect bean 翻成一组 Advisor。它先 validate(aspectClass)，用 LazySingletonAspectInstanceFactoryDecorator 包装 aspect 实例工厂，保证 singleton aspect 只实例化一次且延迟到首次 advice 调用；然后遍历 getAdvisorMethods（排除 @Pointcut 方法），对每个方法调 getAdvisor 创建 AspectJExpressionPointcut 切点，并封装成 InstantiationModelAwarePointcutAdvisorImpl（内部带 advice 类型、切点、aspect 实例工厂、aspectName、declarationOrder）；per-target 时在 advice 列表头部插入 SyntheticInstantiationAdvisor，保证 aspect 实例按目标创建；最后扫描 @DeclareParents 字段生成 introduction advisor。getAdvisorMethods 的排序是 Around→Before→After→AfterReturning→AfterThrowing，再按方法名；getAdvisor 的 declarationOrderInAspect 从 Spring 5.2.7 起固定为 0，避免 JDK 反射顺序不稳定导致跨 JVM 的 advice 顺序变化。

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
}
```

@Aspect 的实例模型决定了 advisor 的缓存方式：默认 singleton aspect 在所有目标之间共享实例，advisors 可以缓存；perthis 为每个代理实例创建 aspect，pertarget 为每个目标实例创建 aspect，因此这类 aspect bean 必须声明为 prototype，否则 buildAspectJAdvisors 会抛 IllegalArgumentException。这也是为什么带状态的切面不能用 singleton，而应把状态放到方法参数或 ThreadLocal。另一类常见误用是把 @Aspect 类直接 new 出来当工具类用，或指望它被别的切面拦截：Spring 明确把 aspect 判为基础设施类，不代理它，避免 advice 调用自身形成递归代理；aspect 要成为切面，必须先是容器 Bean，再由自动代理器扫描。

@Aspect 类里的常见 advice 会转换为 Spring 自己的 Advice 类型（SP6 会逐类展开）：@Before → AspectJMethodBeforeAdvice（再包成 MethodBeforeAdviceInterceptor）、@Around → AspectJAroundAdvice、@After → AspectJAfterAdvice（finally 执行）、@AfterReturning → AspectJAfterReturningAdvice（再包成 AfterReturningAdviceInterceptor）、@AfterThrowing → AspectJAfterThrowingAdvice；这些最终都作为 Advisor 加入代理。@Pointcut 方法本身不生成 advice，它只是供其他 advice 注解引用的切点定义。showAspectJAdviceMethod 的调用参数绑定（JoinPoint、JoinPoint.StaticPart、@annotation 参数、this/target 等）由 AbstractAspectJAdvice 完成，属于 SP6 的参数绑定主题。Spring AOP 只支持 AspectJ 的方法执行类切点（execution、@annotation、@within 等能映射为方法匹配的表达式），不支持 field/constructor 级 AspectJ 织入，也不使用 AspectJ 编译器做字节码增强；这是“Spring AOP 是运行时代理”的直接结果。

Spring Boot 的 AopAutoConfiguration 默认关闭代理目标类与开启代理的配置：`spring.aop.proxy-target-class=true`（CGLIB）、spring.aop.auto=true；spring.aop.proxy-target-class=false 时若目标有接口会走 JDK。@EnableAspectJAutoProxy 默认的 exposeProxy=false 意味着 AopContext.currentProxy() 不可用，只有需要 this 自调用转代理、或某些需要拿到当前代理的扩展才打开 exposeProxy=true，它会带来 ThreadLocal 读写开销，并且不会跨线程传递。

## 五、ProxyFactory 与 JDK/CGLIB 选择

ProxyFactory 是编程式 AOP 的入口，继承 ProxyCreatorSupport（负责 createAopProxy）与 AdvisedSupport（负责 TargetSource、接口、Advisors、方法缓存）。getProxy()/getProxy(ClassLoader) 都调用 createAopProxy().getProxy(...)；getProxyClass 只生成代理 Class（类型预测用）。ProxyConfig 的默认值是 proxyTargetClass=false、optimize=false、opaque=false、exposeProxy=false、frozen=false；AdvisedSupport 默认 targetSource=EmptyTargetSource、advisorChainFactory=DefaultAdvisorChainFactory、preFiltered=false。addAdvisor/addAdvisors 在 frozen=true 时抛 AopConfigException("Cannot add advisor: Configuration is frozen.")；addAdvice 会把 Advice 包成 DefaultPointcutAdvisor（IntroductionInfo 走 DefaultIntroductionAdvisor，DynamicIntroductionAdvice 必须作为 IntroductionAdvisor 添加）。

JDK/CGLIB 的选择核心在 DefaultAopProxyFactory.createAopProxy：当 optimize 或 proxyTargetClass 为 true，或者 hasUserSuppliedInterfaces 为 false 时，先检查目标类是否可确定（targetClass 为 null 且没有接口会抛 AopConfigException）；如果 targetClass 是 null、接口、JDK 代理类或 lambda 类，则仍用 JdkDynamicAopProxy；否则用 ObjenesisCglibAopProxy。不满足前面的条件时直接 JdkDynamicAopProxy。hasUserSuppliedInterfaces 会排除 SpringProxy 与 IntroductionAdvisor 自动引入的接口，只统计“用户显式提供”的接口。因此“有接口 → JDK、无接口 → CGLIB”只是默认行为，显式 proxyTargetClass=true 会强制普通类走 CGLIB，但接口/lambda/JDK 代理类仍然只能 JDK。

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

ProxyFactory 是编程式 API 的入口，也是自动代理器内部真正使用的对象。它的配置来自两个来源：一是 ProxyConfig 的通用开关（是否代理目标类、是否暴露代理、是否冻结、是否优化），二是 AdvisedSupport 的接口、Advisor、TargetSource、拦截器工厂与方法缓存。自动代理器在 buildProxy 中 copyFrom(this) 把自身作为 ProxyConfig 的设置复制过来，因此 @EnableAspectJAutoProxy(proxyTargetClass=true) 或 Boot 的 `spring.aop.proxy-target-class=true` 最终都体现在 ProxyFactory.isProxyTargetClass() 上。冻结（frozen）不是性能开关那么简单：冻结之后的 ProxyFactory 不允许再改变 Advisor/接口，适合单例代理在启动后保持结构稳定；preFiltered 则告诉拦截器链工厂“这些 Advisor 已经过类级过滤”，可以跳过一部分匹配。理解这两个开关，才能解释为什么“运行期动态加 Advisor”在自动代理的单例上通常不生效，以及为什么在 frozen 的代理上再 addAdvisor 会直接抛 AopConfigException。

AbstractAutoProxyCreator.buildProxy 在创建 ProxyFactory 时会先调用 copyFrom(this)，把自动代理器上的 proxyTargetClass、exposeProxy、frozen、optimize 等设置复制过来；如果 proxyTargetClass 没被显式设置，则调用 shouldProxyTargetClass 与 evaluateProxyInterfaces：evaluateProxyInterfaces 过滤配置回调接口与内部语言接口（如 GroovyObject、CGLIB Factory 等），有合理业务接口则全部加入，否则强制 setProxyTargetClass(true)。这就是“@EnableAspectJAutoProxy 默认 proxyTargetClass=false，但一个没有接口的普通类仍然被 CGLIB 代理”的原因；而 @EnableAspectJAutoProxy(proxyTargetClass=true) 或 Boot 默认配置下，即使有接口也通常走 CGLIB（目标本身是接口/lambda/JDK 代理类除外）。ProxyFactory.getProxy(TargetSource) 静态方法会强制 proxyTargetClass=true，常用于没有接口但需要 TargetSource 的场景。

下图把代理类型选择、Advisor 匹配与“何时跳过”的边界画成决策图。它与图 2 的创建流程互补：图 2 回答“创建过程中每一步做什么”，图 3 回答“在哪些条件下不代理、选 JDK 还是 CGLIB、哪些限制会让代理失效”。

![图 3 · 代理类型选择、跳过条件与生效边界](05-AOP代理-figs/fig3-proxy-decision.png)

ProxyFactory 的方法级拦截器缓存由 AdvisedSupport.getInterceptorsAndDynamicInterceptionAdvice 完成：有方法级 Advisor（methodCache 非空）时按 MethodCacheKey 缓存，没有方法级 Advisor 时使用共享的 cachedInterceptors；adviceChanged、copyFrom、setTargetSource、增删 Advisor/接口等操作会清掉缓存。frozen=true 的代理不能再加 Advisor/Advice；setPreFiltered(true) 表示 Advisors 已经类级过滤，运行时跳过一部分早期 ClassFilter。AspectJ 子类的 sortAdvisors 用偏序排序（PartialOrder.sort），失败回退 AnnotationAwareOrderComparator；extendAdvisors 在链头加入 ExposeInvocationInterceptor；@Aspect 自身的 isInfrastructureClass 和 shouldSkip 让切面不被自身切点命中。

## 六、JDK 动态代理与 CGLIB 子类

JdkDynamicAopProxy 是 InvocationHandler 与 AopProxy 的实现：getProxy 用 Proxy.newProxyInstance(loader, completeProxiedInterfaces(advised), this) 创建代理，completeProxiedInterfaces 会在用户接口基础上补齐 SpringProxy、Advised、DecoratingProxy 等接口。invoke 先处理 equals/hashCode（目标类没有自定义时，避免走 advice）、DecoratingProxy 与 Advised 的配置访问方法（opaque=false 时），再处理 exposeProxy（`AopContext.setCurrentProxy(proxy)`）；随后从 targetSource.getTarget() 取得目标，按 method 与 targetClass 调 advised.getInterceptorsAndDynamicInterceptionAdvice 取链；链为空就直接 AopUtils.invokeJoinpointUsingReflection，否则 new ReflectiveMethodInvocation(proxy, target, method, args, targetClass, chain).proceed()；返回值若是目标对象自身且返回类型兼容，要替换成 proxy，避免把 raw target 暴露给调用方；原始返回类型遇到 null 会抛 AopInvocationException；finally 中释放非静态 TargetSource 并恢复 AopContext。

```java
// JdkDynamicAopProxy.invoke 的核心片段
if (this.advised.exposeProxy) {
    oldProxy = AopContext.setCurrentProxy(proxy);
    setProxyContext = true;
}
target = targetSource.getTarget();
Class<?> targetClass = (target != null ? target.getClass() : null);
List<Object> chain = this.advised.getInterceptorsAndDynamicInterceptionAdvice(method, targetClass);

if (chain.isEmpty()) {
    Object[] argsToUse = AopProxyUtils.adaptArgumentsIfNecessary(method, args);
    retVal = AopUtils.invokeJoinpointUsingReflection(target, method, argsToUse);
}
else {
    MethodInvocation invocation =
            new ReflectiveMethodInvocation(proxy, target, method, args, targetClass, chain);
    retVal = invocation.proceed();
}
```

JdkDynamicAopProxy.invoke 里最先被处理的往往不是业务方法，而是 Object 方法与 Spring 的代理控制接口：equals/hashCode 在目标类没有自定义实现时按代理自身处理，避免无意义地进入拦截器链；Advised 接口的方法（getAdvisors、getTargetSource 等）在 opaque=false 时直接暴露，使调用方可以通过强转拿到代理配置，但 opaque=true 时不会暴露。DecoratingProxy 返回目标类（用于代理的装饰器场景）；SpringProxy 只是一个标记接口，用来判断某对象是否是 Spring AOP 代理（AopUtils.isAopProxy）。真正进入业务方法的路径是：exposeProxy 时设置 AopContext 的 ThreadLocal；取 TargetSource 的目标（可能来自池、可能每次新建，所以用完要 release）；取拦截器链；空链直接反射调用，非空链交给 ReflectiveMethodInvocation.proceed()；返回值若恰好是 raw target 且返回类型能接收代理，则替换为 proxy，避免把 raw 引用泄露出去。这条路径也解释了为什么自调用不经过代理：this 是 raw target，this.foo() 是普通 Java 调用，根本不会经过 JdkDynamicAopProxy.invoke 或 CGLIB 的 DynamicAdvisedInterceptor。

CglibAopProxy 使用 Spring 内置 repackage 的 CGLIB（org.springframework.cglib）：以目标类为 Enhancer.setSuperclass（若 targetClass 本身是 CGLIB 代理类，则取其父类并补充接口），用 AopProxyUtils.completeProxiedInterfaces(advised) 补接口，SpringNamingPolicy 命名，ClassLoaderAwareGeneratorStrategy 处理类加载，ProxyCallbackFilter 按方法选择回调类型，最后 getCallbacks 创建 DynamicAdvisedInterceptor、StaticUnadvisedInterceptor/DynamicUnadvisedInterceptor、StaticUnadvisedExposedInterceptor/DynamicUnadvisedExposedInterceptor、StaticDispatcher、SerializableNoOp、EqualsInterceptor、HashCodeInterceptor 等回调。DynamicAdvisedInterceptor.intercept 与 JDK 的 invoke 结构一致：exposeProxy、targetSource、取链、空链反射或 ReflectiveMethodInvocation.proceed()。ObjenesisCglibAopProxy 用 Objenesis 直接创建代理类实例（绕过构造器），失败才尝试默认/给定参数构造器；validateClassIfNecessary 会对 final 类、final 方法、private 方法、跨 ClassLoader 的 package-private 方法做告警，setInterceptDuringConstruction(false) 让构造器内部调用不进代理。

JDK 与 CGLIB 的边界需要记牢：JDK 代理只实现接口，目标类没有接口且未强制 CGLIB 时会走 JDK，但按实现类注入会失败（BeanNotOfRequiredTypeException）；CGLIB 生成的是目标类子类，instanceof 目标类为 true，但 final 类不能继承、final/private/static 方法不能被覆写，构造器中的调用不进入代理。两者都是“外部调用经过代理”，this.method() 自调用时 this 是 raw target，不会经过代理；CGLIB 通过 MethodInterceptor 拦截的是代理类上的方法调用，而不是 raw 对象内部调用。@Transactional、@Async、@Cacheable 和自定义切面都建立在这个“必须从代理入口调用”的前提上；自调用失效不是注解的 bug，而是代理模型决定的。

## 七、代理边界、排障与面试速答

### 7.1 默认值速查

- **开启**：@EnableAspectJAutoProxy 默认 proxyTargetClass=false、exposeProxy=false，需要 aspectjweaver；AopConfigUtils 固定 Bean 名 org.springframework.aop.config.internalAutoProxyCreator，APC 升级链 InfrastructureAdvisorAutoProxyCreator→AspectJAwareAdvisorAutoProxyCreator→AnnotationAwareAspectJAutoProxyCreator；新定义 role=ROLE_INFRASTRUCTURE、order=Ordered.HIGHEST_PRECEDENCE；forceAutoProxyCreatorToUseClassProxying/forceAutoProxyCreatorToExposeProxy 设置对应属性；Boot 默认 spring.aop.proxy-target-class=true、spring.aop.auto=true。
- **AbstractAutoProxyCreator**：继承 ProxyProcessorSupport，实现 SmartInstantiationAwareBeanPostProcessor/BeanFactoryAware/Ordered；类字段 order 默认 LOWEST_PRECEDENCE，自动代理注册时覆盖为 HIGHEST_PRECEDENCE；状态有 targetSourcedBeans、earlyBeanReferences、proxyTypes、advisedBeans、customTargetSourceCreators、interceptorNames、applyCommonInterceptorsFirst=true；getCacheKey 有 beanName 用 beanName（FactoryBean 加 &amp;），否则用 Class；postProcessBeforeInstantiation 对自定义 TargetSource 直接 createProxy，否则返回 null；getEarlyBeanReference 写 marker 后 wrapIfNecessary；postProcessAfterInitialization 在 marker 不等于当前 bean 时才 wrap；wrapIfNecessary 跳过 targetSourced/advised FALSE/基础设施/shouldSkip，无 Advisor 时记 FALSE 返回 raw；createProxy→buildProxy 复制 ProxyConfig、选接口或 CGLIB、合并 common/specific Advisors、设置 TargetSource/frozen/preFiltered，再 getProxy 或 getProxyClass。
- **Advisor 发现/匹配**：findCandidateAdvisors=BeanFactoryAdvisorRetrievalHelper.findAdvisorBeans()（容器+父容器，跳过创建中的 Bean，缓存，isEligibleAdvisorBean 过滤；基础设施版本只接受 ROLE_INFRASTRUCTURE）；findEligibleAdvisors = findCandidates→findAdvisorsThatCanApply→extendAdvisors→sortAdvisors；findAdvisorsThatCanApply 设 ProxyCreationContext ThreadLocal 并清理；AopUtils.canApply：ClassFilter→MethodMatcher.TRUE→遍历 userClass 与接口方法，任一匹配即 true；findAdvisorsThatCanApply 先 IntroductionAdvisor（仅 ClassFilter）再普通 PointcutAdvisor；advisorsPreFiltered=true；默认 AnnotationAwareOrderComparator 排序；AspectJ 子类用 AspectJPrecedenceComparator+PartialOrder.sort（失败回退），extendAdvisors 加 ExposeInvocationInterceptor，shouldSkip 跳过 aspect 自身；afterSingletonsInstantiated/destroy 清 ShadowMatchUtils 缓存。
- **@Aspect**：AnnotationAwareAspectJAutoProxyCreator 的 findCandidateAdvisors = 父类 + buildAspectJAdvisors；isInfrastructureClass 排除 aspect；isEligibleAspectBean 支持 includePatterns；BeanFactoryAspectJAdvisorsBuilder 首次扫描全部 beanName（getType(name,false) 防提前实例化），per-clause SINGLETON 用 BeanFactoryAspectInstanceFactory（singleton 缓存 advisors，否则缓存 factory），per-target/per-this 必须非 singleton，否则 IllegalArgumentException，用 PrototypeAspectInstanceFactory；ReflectiveAspectJAdvisorFactory.getAdvisors：validate、LazySingletonAspectInstanceFactoryDecorator、getAdvisorMethods（排除 @Pointcut，按 Around→Before→After→AfterReturning→AfterThrowing 再按方法名）、declarationOrder 固定 0、per-target 前插 SyntheticInstantiationAdvisor、@DeclareParents introduction；getAdvisor 建 AspectJExpressionPointcut 与 InstantiationModelAwarePointcutAdvisorImpl；Spring AOP 只支持方法执行类切点。
- **ProxyFactory/选择**：ProxyFactory extends ProxyCreatorSupport extends AdvisedSupport；ProxyConfig 默认 proxyTargetClass=false、optimize=false、opaque=false、exposeProxy=false、frozen=false；AdvisedSupport 默认 targetSource=EmptyTargetSource、advisorChainFactory=DefaultAdvisorChainFactory、preFiltered=false；hasUserSuppliedInterfaces 排除 SpringProxy/IntroductionAdvisor 接口；addAdvisors 在 frozen 时抛 AopConfigException；addAdvice 包装成 DefaultPointcutAdvisor/DefaultIntroductionAdvisor；getInterceptorsAndDynamicInterceptionAdvice 按 MethodCacheKey 缓存，adviceChanged 清；DefaultAopProxyFactory：optimize &#124;&#124; proxyTargetClass &#124;&#124; !hasUserSuppliedInterfaces 时，targetClass 为 null 且无接口抛 AopConfigException，targetClass 为 null/接口/JDK 代理/lambda 用 JdkDynamicAopProxy，否则 ObjenesisCglibAopProxy；其余情况用 JdkDynamicAopProxy；ProxyFactory.getProxy(TargetSource) 强制 proxyTargetClass=true。
- **JDK/CGLIB**：JDK 的 JdkDynamicAopProxy 用 Proxy.newProxyInstance + completeProxiedInterfaces，invoke 处理 equals/hashCode/DecoratingProxy/Advised、exposeProxy、TargetSource、取链、空链反射、非空 ReflectiveMethodInvocation.proceed()、返回值替换与 finally 释放；CGLIB 的 CglibAopProxy 用 Enhancer 子类 + ProxyCallbackFilter，回调包含 DynamicAdvisedInterceptor/Static(Dynamic)Unadvised(Exposed)Interceptor/StaticDispatcher/SerializableNoOp/Equals/HashCode，ObjenesisCglibAopProxy 用 Objenesis 绕过构造器，validateClassIfNecessary 对 final/私有/跨 Loader 方法告警；final 类/final/private/static 方法、构造器不拦截；JDK 仅接口，CGLIB 子类；this 自调用绕过代理；AopContext.currentProxy() 需 exposeProxy=true。
- **Boot/AspectJ 补充**：Boot 默认 spring.aop.proxy-target-class=true、spring.aop.auto=true；AspectJ LTW/编译织入不是 Spring AOP 默认路径；@EnableAspectJAutoProxy 每个 context 单独开启；@Aspect 默认 singleton，应无状态；@Order/Ordered 影响 aspect 顺序；@Around 不调 proceed() 会吞目标方法；ProceedingJoinPoint/JoinPoint 参数依赖 ExposeInvocationInterceptor。

### 7.2 排障清单

- **没有进入切面/advice 不执行**：确认类是否是 Spring Bean（不是手动 new）、是否通过代理外部调用（同类 this.method() 自调用绕过代理）、方法是否 public 且非 final/static/private（CGLIB 限制）、JDK 代理是否按接口注入且接口方法存在；确认 @EnableAspectJAutoProxy 在对应容器、aspectjweaver 在 classpath、@Aspect 类本身是 Bean；确认切点表达式匹配目标方法（包名/返回值/参数/修饰符、@annotation 注解位置、this/target 语义；Spring AOP 不匹配字段/构造器/私有方法）；@Order 不决定“是否执行”，只决定顺序；确认没有被条件/profile 跳过或被扫描排除；确认 proxyTargetClass 与注入类型一致（否则是类型转换失败，而不是 advice 不执行）。
- **AopConfigException/代理创建失败**：Could not generate CGLIB subclass of class ...: Common causes ... final class or non-visible class 检查 final/不可见/跨 ClassLoader，或强制 CGLIB 了 JDK 代理/lambda；Unable to instantiate proxy using Objenesis 通常是构造器/模块访问限制；TargetSource cannot determine target class: Either an interface or a target is required for proxy creation. 表示 ProxyFactory 没有 target/targetClass 也没有接口；Cannot add advisor: Configuration is frozen. 表示 frozen 后修改 Advisor；AopInvocationException: Null return value from advice does not match primitive return type 表示 advice 返回 null 而目标返回基本类型；IllegalStateException/AopContext.currentProxy 错误表示没有开启 exposeProxy；缺 aspectjweaver 会在 @Aspect/AspectJExpressionPointcut 处报 NoClassDefFoundError；BeanNotOfRequiredTypeException 的 jdk.proxy 提示按实现类注入了 JDK 代理。
- **@Aspect/顺序/状态坑**：aspect 默认 singleton，advice 内不要放共享可变状态；@Around 不调 proceed() 会吞目标方法，不返回目标值会导致业务返回 null；@Before 抛异常阻止目标执行；@After 在 finally 中执行，晚于 @AfterReturning/@AfterThrowing；同一 aspect 内 advice 顺序按 Around→Before→After→AfterReturning→AfterThrowing，再按方法名（declarationOrder 0），不要依赖源码声明顺序；per-this/per-target aspect 不能声明为 singleton；@Pointcut 方法不会成为 advice；@Aspect 类不会被代理；@DeclareParents 引入接口会改变代理接口列表。
- **代理类型/自调用/事务/异步**：JDK 代理只实现接口（instanceof XImpl 为 false），CGLIB 子类 instanceof XImpl 为 true；final 类/方法不能 CGLIB；按实现类注入 JDK 代理失败；this 自调用不走代理，@Transactional/@Async/@Cacheable 在自调用、private/final/static 方法上不生效；AopContext.currentProxy() 需要 exposeProxy=true，它使用普通 ThreadLocal，不会跨线程；@Transactional 的 advisor 默认排序是 Ordered.LOWEST_PRECEDENCE，可通过 order 调整，与自定义 AOP 的顺序要配合；多个代理叠加（缓存+事务+Aspect）时注意切面顺序与代理层级；循环依赖 + 提前代理见 SP4。
- **Advisor/切点/性能**：AopUtils.canApply 只是类级预筛，运行时还会做方法级/动态切点；代理调用有反射、参数适配、MethodInvocation 创建开销，热点方法不要滥用精细动态切点；@Aspect 的切点匹配由 AspectJ ShadowMatchUtils 缓存，AspectJ 子类在 afterSingletonsInstantiated/destroy 清缓存；evaluateProxyInterfaces 过滤配置回调接口，避免 InitializingBean 等作为业务接口被代理；@EnableAspectJAutoProxy(exposeProxy=true) 有 ThreadLocal 开销，仅在需要自调用转代理时开启；AOP 无法处理 final/private/static/构造器/字段/自调用，必要时用 AspectJ LTW 或重构（拆 Bean、抽接口、注入自身）。
- **AOP 与 DI/SP4 的交叉**：AOP 代理由 postProcessAfterInitialization 或 getEarlyBeanReference 产生，SP4 的提前引用、earlyBeanReferences、raw-vs-wrapped 都与此相关；@Autowired 注入接口拿到代理、按实现类注入拿到 CGLIB 子类（Boot 默认）或失败（JDK）；FactoryBean/&amp; 名称的 cacheKey 处理；@Lazy 注入代理（SP3）与 AOP 代理可能叠加；BeanPostProcessor/Advisor/Pointcut 会被 isInfrastructureClass 跳过；@Aspect 自身的依赖注入与 aspect 初始化顺序可能形成循环，可用 @Lazy 或调整顺序。
- **常见问题速查**：@EnableAspectJAutoProxy 默认 JDK、Boot 默认 CGLIB；@EnableAspectJAutoProxy(proxyTargetClass=true) 不等于所有 Bean 都用 CGLIB（接口/lambda/JDK 代理类仍 JDK）；@Aspect 需要 Bean 与 aspectjweaver；@Aspect 类不被代理；@Around 必须 proceed()；@After 最后执行；AopContext.currentProxy() 需要 exposeProxy；this 自调用不走代理；@Transactional 自调用失效；ProxyFactory frozen 后不能加 Advisor；AopConfigException 多由 final/类不可见/强制 CGLIB 接口类型/缺 aspectjweaver 引发；isInfrastructureClass 跳过 Advice/Pointcut/Advisor/AopInfrastructureBean/@Aspect；ProxyCreationContext ThreadLocal 只在 Advisor 匹配期间有值；ExposeInvocationInterceptor 由 AspectJ 子类加入链头。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| @EnableAspectJAutoProxy 做了什么/自动代理器如何注册？ | @Import(AspectJAutoProxyRegistrar)→AopConfigUtils.registerAspectJAnnotationAutoProxyCreatorIfNecessary；固定 bean 名 org.springframework.aop.config.internalAutoProxyCreator；APC 升级链 Infrastructure→AspectJAware→AnnotationAware，已有定义按优先级改 beanClassName，不重复注册；新定义 role=INFRASTRUCTURE、order=HIGHEST_PRECEDENCE；proxyTargetClass/exposeProxy 通过 forceAutoProxyCreatorTo... 写属性；默认 false/false，需要 aspectjweaver，当前 context 生效；Boot 默认 `spring.aop.proxy-target-class=true`。 |
| AbstractAutoProxyCreator 的代理时机/流程？ | 实现 SmartInstantiationAwareBPP+BeanFactoryAware+Ordered；postProcessBeforeInstantiation 对自定义 TargetSource 直接 createProxy，否则跳过基础设施/已判定无需代理的 Bean；getEarlyBeanReference 写 marker 后 wrapIfNecessary（SP4 提前代理）；postProcessAfterInitialization 在 marker 不等于当前 Bean 时 wrap；wrapIfNecessary 跳过 targetSourced/advised FALSE/基础设施（Advice/Pointcut/Advisor/AopInfrastructureBean/@Aspect）/shouldSkip（原始实例、aspect 自身）；getAdvicesAndAdvisorsForBean 返回 DO_NOT_PROXY → FALSE 返回 raw，否则 createProxy(SingletonTargetSource(bean)) 并缓存 proxyTypes；buildProxy：ProxyFactory.copyFrom→proxyTargetClass/JDK Proxy/lambda 补接口→shouldProxyTargetClass 或 evaluateProxyInterfaces→buildAdvisors（common+specific，common 在前）→setTargetSource/frozen/preFiltered→getProxy。 |
| Advisor 如何找/筛选/排序？ | AbstractAdvisorAutoProxyCreator：findCandidateAdvisors=BeanFactoryAdvisorRetrievalHelper.findAdvisorBeans（容器+父容器 Advisor，跳过创建中、缓存、isEligibleAdvisorBean；基础设施只 ROLE_INFRASTRUCTURE）；findEligibleAdvisors=findCandidates→findAdvisorsThatCanApply（ThreadLocal ProxyCreationContext 设 beanName；AopUtils.canApply：ClassFilter→MethodMatcher.TRUE→遍历 userClass+接口方法，任一匹配 true）→extendAdvisors→sortAdvisors（AnnotationAwareOrderComparator；AspectJ 子类用 AspectJPrecedenceComparator+PartialOrder，extendAdvisors 加 ExposeInvocationInterceptor，shouldSkip aspect 自身，清 ShadowMatchUtils 缓存）；advisorsPreFiltered=true 时运行时可跳过早期 ClassFilter；无 Pointcut 的 Advisor 默认适用；IntroductionAdvisor 只看 ClassFilter。 |
| @Aspect 如何变成 Advisor？ | AnnotationAwareAspectJAutoProxyCreator：initBeanFactory 建 ReflectiveAspectJAdvisorFactory/BeanFactoryAspectJAdvisorsBuilder；findCandidateAdvisors=父类+aspectJAdvisorsBuilder.buildAspectJAdvisors；isInfrastructureClass 排除 aspect；isEligibleAspectBean 支持 includePatterns；builder 首次扫描全部 beanName（getType(name,false) 防提前实例化）、isEligibleBean+isAspect；AspectMetadata per-clause：SINGLETON→BeanFactoryAspectInstanceFactory（singleton 缓存 advisors 否则缓存 factory），per-target/per-this 必须非 singleton（否则 IllegalArgumentException）→PrototypeAspectInstanceFactory；ReflectiveAspectJAdvisorFactory.getAdvisors：validate、LazySingletonAspectInstanceFactoryDecorator、getAdvisorMethods（排除 @Pointcut，按 Around→Before→After→AfterReturning→AfterThrowing 再按方法名；declarationOrder=0）、@DeclareParents introduction、per-target SyntheticInstantiationAdvisor；getAdvisor→AspectJExpressionPointcut+InstantiationModelAwarePointcutAdvisorImpl；@Aspect 需容器 Bean/aspectjweaver，只支持方法执行切点。 |
| ProxyFactory 如何选择 JDK/CGLIB？ | ProxyFactory extends ProxyCreatorSupport extends AdvisedSupport；ProxyCreatorSupport.createAopProxy→AopProxyFactory（默认 DefaultAopProxyFactory）；DefaultAopProxyFactory：optimize 为 true、proxyTargetClass 为 true 或无用户接口时 targetClass 必须可确定（否则 AopConfigException("TargetSource cannot determine target class...")）：targetClass 为 null/接口/JDK Proxy/lambda→JdkDynamicAopProxy，否则 ObjenesisCglibAopProxy；不成立→JDK；hasUserSuppliedInterfaces 排除 SpringProxy/IntroductionAdvisor 接口；ProxyProcessorSupport.evaluateProxyInterfaces 过滤回调/内部语言接口，有合理接口加全部，否则 setProxyTargetClass(true)；proxyTargetClass=true 仍对接口/lambda 回退 JDK；optimize 也偏 CGLIB；ProxyFactory.getProxy(TargetSource) 强制 proxyTargetClass=true；ProxyConfig 默认 proxyTargetClass=false、optimize=false、opaque=false、exposeProxy=false、frozen=false；AdvisedSupport.addAdvisors 在 frozen 时抛异常，addAdvice 包装 DefaultPointcutAdvisor；getInterceptors... 按 MethodCacheKey 缓存，adviceChanged 清。 |
| JDK 与 CGLIB 代理如何工作/限制？ | JDK：JdkDynamicAopProxy（InvocationHandler/AopProxy）；Proxy.newProxyInstance(completeProxiedInterfaces)（SpringProxy/Advised/DecoratingProxy）；invoke 处理 equals/hashCode（target 未定义时）/DecoratingProxy/Advised；exposeProxy→AopContext.setCurrentProxy；targetSource.getTarget；chain=advised.getInterceptors...；空链反射 invoke target，否则 ReflectiveMethodInvocation.proceed；返回 target 自身且类型兼容→proxy；原始类型 null→AopInvocationException；finally release/restore；CGLIB：CglibAopProxy（Enhancer 子类；target 是 CGLIB 类取 superclass 补接口；completeProxiedInterfaces；SpringNamingPolicy/ClassLoaderAwareGeneratorStrategy；ProxyCallbackFilter；callbacks DynamicAdvisedInterceptor/Static(Dynamic)Unadvised(Exposed)Interceptor/StaticDispatcher/SerializableNoOp/Equals/HashCodeInterceptor；DynamicAdvisedInterceptor 结构与 JDK invoke 相同；ObjenesisCglibAopProxy 用 Objenesis 绕过构造器实例化；validateClassIfNecessary 告警 final 类/final 方法/private/跨 loader package-private；setInterceptDuringConstruction(false)）；CGLIB 不能 final 类/final/private/static 方法，构造器不拦截；JDK 仅接口方法/按接口注入，CGLIB 子类可按实现类注入；this 自调用都不走代理；AopContext.currentProxy 需 exposeProxy。 |
| 常见坑/排障？ | 切面不生效先查：是否 Spring Bean、是否外部调用（自调用失效）、方法 public 非 final/static/private、JDK 接口 vs 实现类注入、切点表达式、@EnableAspectJAutoProxy 当前 context、aspectjweaver、@Aspect Bean 注册、@Order/多代理；AopConfigException：CGLIB final/不可见类、ProxyFactory 无 target/接口、frozen 后 addAdvisor、AopInvocationException primitive null；BeanNotOfRequiredTypeException JDK 代理按实现类注入；IllegalStateException AopContext 未 exposeProxy；缺 aspectjweaver → NoClassDefFoundError；@Aspect singleton 状态并发；@Around 不 proceed/不返回；@After 最后；@AfterReturning/AfterThrowing 互斥；per-target aspect 不能 singleton；AOP 不拦字段/构造器/自调用/private/final/static；Spring AOP 非 AspectJ LTW；Boot 默认 CGLIB 不代表接口目标不用 JDK；SP4 提前代理/raw vs wrapped；SP7/SP8 事务自调用/传播/顺序。 |

## 八、写在最后

SP5 的主线是：**开启/注册**（@EnableAspectJAutoProxy→AspectJAutoProxyRegistrar→AopConfigUtils 升级 internalAutoProxyCreator，默认 JDK/无合理接口 CGLIB）→**自动代理器**（AbstractAutoProxyCreator 在 postProcessBeforeInstantiation/getEarlyBeanReference/postProcessAfterInitialization 三个 BPP 时点判断 wrapIfNecessary，buildProxy 用 ProxyFactory.copyFrom 复制配置、evaluateProxyInterfaces/shouldProxyTargetClass 决定接口或类代理、buildAdvisors 合并通用与特定 Advisor、ProxyFactory.getProxy 生成代理）→**Advisor 发现与匹配**（AbstractAdvisorAutoProxyCreator.findCandidateAdvisors 从容器/父容器取 Advisor；findAdvisorsThatCanApply 设 ProxyCreationContext 后由 AopUtils.canApply 做 ClassFilter+MethodMatcher 类级预筛；extendAdvisors/sortAdvisors 处理 ExposeInvocationInterceptor 与 AspectJ 偏序；@Aspect 由 AnnotationAwareAspectJAutoProxyCreator+BeanFactoryAspectJAdvisorsBuilder+ReflectiveAspectJAdvisorFactory 转成 InstantiationModelAwarePointcutAdvisorImpl，切点走 AspectJExpressionPointcut 缓存）→**代理实现**（DefaultAopProxyFactory 在 optimize/proxyTargetClass/无用户接口 时按目标类型选 JDK 或 CGLIB；JDK 代理只代理接口并用 InvocationHandler 取拦截器链；CGLIB 用 Enhancer 子类+Objenesis 实例化；两者调用时都经 AdvisedSupport.getInterceptorsAndDynamicInterceptionAdvice 取链，空链反射、非空交给 `ReflectiveMethodInvocation.proceed()`）。

下一篇 SP6 进入 **AOP 拦截器链**：DefaultAdvisorChainFactory 如何对每个方法做切点匹配、DefaultAdvisorAdapterRegistry 如何把 MethodBeforeAdvice/AfterReturningAdvice/ThrowsAdvice/MethodInterceptor 适配成 MethodInterceptor、ReflectiveMethodInvocation.proceed 的递归/索引/拦截器顺序、ExposeInvocationInterceptor/AspectJMethodBeforeAdvice/AspectJAroundAdvice/AspectJAfterAdvice/AspectJAfterReturningAdvice/AspectJAfterThrowingAdvice 的真实执行语义、MethodInvocationProceedingJoinPoint 与 ProceedingJoinPoint、以及动态切点（InterceptorAndDynamicMethodMatcher）与 @Around/异常/返回值的处理细节；再之后 SP7/SP8 会看到 @Transactional 如何用同一套 Advisor/代理与拦截器链实现事务。

> **本文校验**：Spring Framework 6.2.19（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 EnableAspectJAutoProxy、AspectJAutoProxyRegistrar、AopConfigUtils、AbstractAutoProxyCreator、ProxyProcessorSupport、AbstractAdvisorAutoProxyCreator、AspectJAwareAdvisorAutoProxyCreator、InfrastructureAdvisorAutoProxyCreator、AnnotationAwareAspectJAutoProxyCreator、BeanFactoryAspectJAdvisorsBuilder、ReflectiveAspectJAdvisorFactory、AopUtils、ProxyCreationContext、ProxyFactory、ProxyCreatorSupport、AdvisedSupport、DefaultAopProxyFactory、JdkDynamicAopProxy、CglibAopProxy、ObjenesisCglibAopProxy 等；默认值与行为以 6.2.19 源码为准。
