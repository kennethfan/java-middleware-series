# Spring 源码深挖 ⑥/12 · AOP 拦截器链：DefaultAdvisorChainFactory、ReflectiveMethodInvocation 与 AspectJ Advice 语义

**Spring Framework 6.2.19 的 AOP 调用链是“每次调用取一条 List<Object> 链，再让 ReflectiveMethodInvocation 用索引递归走完”。** ① **取链**：JDK 代理 JdkDynamicAopProxy.invoke 或 CGLIB 代理 DynamicAdvisedInterceptor.intercept 先调 advised.getInterceptorsAndDynamicInterceptionAdvice(method, targetClass)；AdvisedSupport 按 MethodCacheKey 缓存结果（没有方法级 Advisor 时退化为共享的 cachedInterceptors），adviceChanged/copyFrom/setTargetSource 会使缓存失效；未命中时交给 DefaultAdvisorChainFactory.INSTANCE。② **建链**：DefaultAdvisorChainFactory 按 config.getAdvisors() 顺序遍历：PointcutAdvisor 先过 preFiltered/ClassFilter，再过 MethodMatcher（实现 IntroductionAwareMethodMatcher 时带 hasIntroductions）；匹配后经 GlobalAdvisorAdapterRegistry 转成 MethodInterceptor；若 MethodMatcher.isRuntime() 为 true，每个 interceptor 再包成 InterceptorAndDynamicMethodMatcher，留到调用时用实参再匹配；IntroductionAdvisor 只看 ClassFilter，无 Pointcut 的 Advisor 直接适配入链。③ **执行**：空链由代理入口直接 AopUtils.invokeJoinpointUsingReflection，不创建 MethodInvocation；非空链创建 ReflectiveMethodInvocation(proxy,target,method,args,targetClass,chain)，currentInterceptorIndex 从 -1 开始，proceed() 在索引到达 size-1 时调 invokeJoinpoint()，否则 ++index 取出 interceptor；动态元素在调用前用当前 arguments 匹配，不匹配则递归跳过；匹配则 interceptor.invoke(this)。④ **适配**：DefaultAdvisorAdapterRegistry 默认注册 MethodBeforeAdviceAdapter、AfterReturningAdviceAdapter、ThrowsAdviceAdapter；MethodInterceptor 自身直接入链，无适配器匹配抛 UnknownAdviceTypeException。⑤ **语义边界**：@After 在 finally 中执行；@AfterReturning 只在正常返回时执行且不能改返回值；@AfterThrowing/ThrowsAdvice 处理后必须重抛；只有 @Around/MethodInterceptor 能吞异常、改返回值或多次 proceed()；@Around 的 proceed() 通过 invocableClone() 使用独立索引与参数数组；ExposeInvocationInterceptor 的 ThreadLocal 是 AspectJ JoinPoint 绑定的前提，优先级高于它的 advice 会抢在它之前执行并导致 currentJoinPoint() 失败。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 6 篇（扩展）：AOP 拦截器链。源码锁定 **Spring Framework 6.2.19**（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① 链按切点构建，动态切点在运行时按实参再匹配；空链直接反射目标；② 适配器把 MethodBefore/AfterReturning/ThrowsAdvice 转成 MethodInterceptor，MethodInterceptor 直接入链；顺序由 Advisor 排序决定；③ @After 在 finally；@AfterReturning 仅正常返回且按 returning 类型过滤；@AfterThrowing 按 throwing 匹配且必须重抛；只有 @Around 可吞异常/改返回值/多次 proceed；④ pjp.proceed() 是 invocableClone().proceed()，有独立 index 与参数数组；⑤ getThis() 是代理、getTarget() 是 raw target；⑥ ExposeInvocationInterceptor 由 AspectJ advisor 触发加入，order=HIGHEST_PRECEDENCE+1，更高优先级的 advice 会抢在它前面导致 currentJoinPoint 失败；⑦ ThrowsAdvice/@AfterThrowing 都重抛异常，不能吞；ThrowsAdvice 构造时校验 handler。

---

## 一、从代理调用到拦截器链：DefaultAdvisorChainFactory

![Spring AOP interceptor chain](06-AOP拦截器链-figs/fig1-chain.png)

代理入口（SP5 的 JdkDynamicAopProxy.invoke 或 CglibAopProxy.DynamicAdvisedInterceptor.intercept）取得 List&lt;Object&gt; chain = advised.getInterceptorsAndDynamicInterceptionAdvice(method, targetClass)。AdvisedSupport 用 MethodCacheKey（方法级 Advisor 时）或共享的 cachedInterceptors（没有方法级 Advisor 时）缓存链；未命中才调用 DefaultAdvisorChainFactory.INSTANCE。DefaultAdvisorChainFactory 按 `Advised.getAdvisors()` 顺序遍历、做 ClassFilter/MethodMatcher 判定、将 Advisor 经 GlobalAdvisorAdapterRegistry 转成 MethodInterceptor 列表；PointcutAdvisor 的 mm.isRuntime() 为 true 时，每个 interceptor 包成 InterceptorAndDynamicMethodMatcher（record）延后运行时匹配；IntroductionAdvisor 与没有 Pointcut 的普通 Advisor 各有分支。空链由代理直接反射目标，不经过 ReflectiveMethodInvocation。

```java
@Override
public List<Object> getInterceptorsAndDynamicInterceptionAdvice(
        Advised config, Method method, @Nullable Class<?> targetClass) {

    // This is somewhat tricky... We have to process introductions first,
    // but we need to preserve order in the ultimate list.
    AdvisorAdapterRegistry registry = GlobalAdvisorAdapterRegistry.getInstance();
    Advisor[] advisors = config.getAdvisors();
    List<Object> interceptorList = new ArrayList<>(advisors.length);
    Class<?> actualClass = (targetClass != null ? targetClass : method.getDeclaringClass());
    Boolean hasIntroductions = null;

    for (Advisor advisor : advisors) {
        if (advisor instanceof PointcutAdvisor pointcutAdvisor) {
            // Add it conditionally.
            if (config.isPreFiltered() || pointcutAdvisor.getPointcut().getClassFilter().matches(actualClass)) {
                MethodMatcher mm = pointcutAdvisor.getPointcut().getMethodMatcher();
                boolean match;
                if (mm instanceof IntroductionAwareMethodMatcher iamm) {
                    if (hasIntroductions == null) {
                        hasIntroductions = hasMatchingIntroductions(advisors, actualClass);
                    }
                    match = iamm.matches(method, actualClass, hasIntroductions);
                }
                else {
                    match = mm.matches(method, actualClass);
                }
                if (match) {
                    MethodInterceptor[] interceptors = registry.getInterceptors(advisor);
                    if (mm.isRuntime()) {
                        // Creating a new object instance in the getInterceptors() method
                        // isn't a problem as we normally cache created chains.
                        for (MethodInterceptor interceptor : interceptors) {
                            interceptorList.add(new InterceptorAndDynamicMethodMatcher(interceptor, mm));
                        }
                    }
                    else {
                        interceptorList.addAll(Arrays.asList(interceptors));
                    }
                }
            }
        }
        else if (advisor instanceof IntroductionAdvisor ia) {
            if (config.isPreFiltered() || ia.getClassFilter().matches(actualClass)) {
                Interceptor[] interceptors = registry.getInterceptors(advisor);
                interceptorList.addAll(Arrays.asList(interceptors));
            }
        }
        else {
            Interceptor[] interceptors = registry.getInterceptors(advisor);
            interceptorList.addAll(Arrays.asList(interceptors));
        }
    }

    return interceptorList;
}
```

链的元素只有两种：MethodInterceptor（静态匹配或直接 Advice）与 InterceptorAndDynamicMethodMatcher（动态 MethodMatcher）。DefaultAdvisorChainFactory 只负责构建，缓存由 AdvisedSupport 负责；config.isPreFiltered() 为 true 时跳过 ClassFilter（AbstractAdvisorAutoProxyCreator 已经按类筛过）；MethodMatcher.TRUE 在静态阶段直接匹配并放行，不标记为 runtime；只有 mm.isRuntime() 为 true 的切点才会让每个 interceptor 延迟到调用时再判断。最终链空/非空的区别决定代理入口是否创建 MethodInvocation：空链直接反射，非空链进入递归执行。动态元素在 6.2 是 record，提供 interceptor() 与 matcher() 两个访问器，值对象不可变，可以安全地放进链缓存。

```java
import org.springframework.aop.MethodMatcher;

/**
 * Internal framework record, combining a {@link MethodInterceptor} instance
 * with a {@link MethodMatcher} for use as an element in the advisor chain.
 */
record InterceptorAndDynamicMethodMatcher(MethodInterceptor interceptor, MethodMatcher matcher) {
}
```

链缓存的粒度是“每个代理配置 + 每个方法”：MethodCacheKey 由方法与目标类信息构成，AdvisedSupport 的 methodCache 只在该代理存在方法级 Advisor 时启用；没有方法级 Advisor 时共用 cachedInterceptors。这带来两种内存/性能形态：Advisor 全是静态类级切点时，不同方法共用同一条链，缓存小；有方法级或动态切点时，每个方法各自缓存，链构建成本被摊到多次调用上。adviceChanged 在增删 advice/advisor 或切换 TargetSource 时清缓存，避免继续使用旧链；因此运行期修改代理配置后，下一次调用会重建链，而不是继续命中旧链。还要注意 DefaultAdvisorChainFactory 自身并不缓存，它每次被调用都会新建 ArrayList，缓存完全由 AdvisedSupport 负责；如果你直接调用该工厂而不经过 AdvisedSupport，就会失去这层缓存。

这里有两个容易被忽略的语义。第一，链的构建只做“类/静态方法级”判断：MethodMatcher.matches(method, actualClass) 不带实参，所以带 args(...)、this(...)、target(...) 等依赖实参的切点在静态阶段只能判断“可能匹配”，必须通过 isRuntime() 包成动态元素，等到 proceed() 时再用 arguments 判断。第二，hasIntroductions 是惰性计算的：只有遇到 IntroductionAwareMethodMatcher 时，才遍历当前 advisors 调用 hasMatchingIntroductions，避免每次构建链都为没有 introduction 的普通切点重复计算。IntroductionAdvisor 在链构建阶段就按 ClassFilter 决定，因为它只引入接口、不针对方法；无 Pointcut 的 Advisor（如编程式 DefaultPointcutAdvisor 的默认 Pointcut.TRUE）按“匹配所有方法”直接适配入链。

为什么链的元素类型是 List&lt;Object&gt; 而不是直接的 List&lt;MethodInterceptor&gt;？因为动态切点必须在拿到“本次实参”后才能决定是否执行，但链又要在方法级缓存，不能为每次调用重新构造。InterceptorAndDynamicMethodMatcher 这个 record 把“拦截器”和“匹配器”绑定在一起，作为占位元素进入缓存链；ReflectiveMethodInvocation.proceed() 走到它时，才用当前 arguments 与 targetClass 调 matcher.matches(method, targetClass, arguments)，匹配成功就执行 interceptor，失败就递归 proceed() 跳到下一个元素。这样既保留了链缓存带来的性能，又支持 args(...)、this(...) 等依赖实参的切点；代价是每次调用多一次匹配，所以精细动态切点只应在确实需要时使用。若链里全部是静态匹配，则每个元素都是 MethodInterceptor，proceed() 直接调用，没有额外判断。

下图是“一次代理调用从入口到返回”的端到端流程。输入是“代理对象 + Method + 实参”，输出是“返回值或异常”；图中把空链短路、动态匹配、递归索引、@Around 的 proceed() 和异常路径放在同一条线上，后面各章分别展开。

![图 2 · 一次代理方法调用的端到端链路](06-AOP拦截器链-figs/fig2-chain-flow.png)

## 二、Advice 到 MethodInterceptor：DefaultAdvisorAdapterRegistry

DefaultAdvisorAdapterRegistry 默认注册三个适配器：MethodBeforeAdviceAdapter（MethodBeforeAdvice → MethodBeforeAdviceInterceptor）、AfterReturningAdviceAdapter（AfterReturningAdvice → AfterReturningAdviceInterceptor）、ThrowsAdviceAdapter（ThrowsAdvice → ThrowsAdviceInterceptor）。getInterceptors(advisor) 先看 advice 是否 MethodInterceptor，是就直接加入；再遍历 adapter 的 supportsAdvice/getInterceptor；MethodInterceptor 不需要适配器；无任何适配器匹配时抛 `UnknownAdviceTypeException(advisor.getAdvice())`。wrap(Object) 用于编程式 Advice：Advisor 原样返回，Advice 包成 DefaultPointcutAdvisor 或经 adapter 识别，否则 UnknownAdviceTypeException(adviceObject)。GlobalAdvisorAdapterRegistry 是 DefaultAdvisorAdapterRegistry 的静态单例；AdvisedSupport/DefaultAdvisorChainFactory 默认用它，也可以通过 setAdvisorAdapterRegistry 替换（GlobalAdvisorAdapterRegistry.reset 仅包内可见）。

```java
@Override
public MethodInterceptor[] getInterceptors(Advisor advisor) throws UnknownAdviceTypeException {
    List<MethodInterceptor> interceptors = new ArrayList<>(3);
    Advice advice = advisor.getAdvice();
    if (advice instanceof MethodInterceptor methodInterceptor) {
        interceptors.add(methodInterceptor);
    }
    for (AdvisorAdapter adapter : this.adapters) {
        if (adapter.supportsAdvice(advice)) {
            interceptors.add(adapter.getInterceptor(advisor));
        }
    }
    if (interceptors.isEmpty()) {
        throw new UnknownAdviceTypeException(advisor.getAdvice());
    }
    return interceptors.toArray(new MethodInterceptor[0]);
}
```

三个基础适配器的拦截器都很短，但语义差别很大：MethodBeforeAdviceInterceptor 在 mi.proceed() 之前调 before；AfterReturningAdviceInterceptor 在 proceed() 正常返回后调 afterReturning；ThrowsAdviceInterceptor 捕获 Throwable 后按异常类层次找到 afterThrowing handler 调用并始终重抛原异常。ThrowsAdvice 的 handler 可以 1 参数（ThrowableSubclass）或 4 参数（Method,Object&#91;&#93;,Object,ThrowableSubclass），构造时校验签名、同一异常类只能有一个 handler、至少有一个 handler，否则抛 AopConfigException；getExceptionHandler 从异常实际类型向父类逐级查找，直到 Throwable，所以 afterThrowing(Exception) 能接住其子类异常。handler 自己抛出的异常会覆盖原异常，handler 无法抑制原异常（invoke 末尾无条件 throw ex）。

适配器注册表本身是 AOP 的一个扩展点：AdvisorAdapterRegistry 可以替换，GlobalAdvisorAdapterRegistry 只是全局默认单例；ProxyFactory/AbstractAutoProxyCreator 都有 setAdvisorAdapterRegistry，自定义 Advice 只要提供 AdvisorAdapter（supportsAdvice + getInterceptor）就能被识别。MethodInterceptor 之所以“不需要适配器”，是因为它本身就是 AOP Alliance 的拦截器契约，ReflectiveMethodInvocation.proceed() 直接调用 invoke(this) 即可；而 MethodBeforeAdvice、AfterReturningAdvice、ThrowsAdvice 是更老的、参数与调用模型不同的接口，必须由适配器包成 MethodInterceptor 才能进入同一条链。这解释了为什么一个 Advice 同时实现 MethodInterceptor 与其他 Advice 接口时，它在链中可能以“直接 interceptor”或“适配后的 interceptor”两种形态出现，具体取决于 getInterceptors 的判定顺序。
AfterReturningAdviceInterceptor 若 afterReturning 抛异常，原返回值被异常取代；MethodBeforeAdviceInterceptor 的 before 抛异常则不进入目标方法；ThrowsAdvice 只负责“观察/记录后重抛”，不能像 @Around 那样吞掉异常。这些短拦截器正是 Spring 自己 TransactionInterceptor、缓存拦截器、重试拦截器的同类：它们都是 MethodInterceptor，在链中按顺序嵌套，谁先进入、谁后退出由 SP5 的 Advisor 排序决定。DefaultAdvisorAdapterRegistry 只处理“老式 Advice 接口”到 MethodInterceptor 的桥接；@Aspect 的五类 advice 在 SP5 已转换为 MethodInterceptor/Advice，最终仍走这里或直接入链。

## 三、ReflectiveMethodInvocation：递归索引与动态切点

ReflectiveMethodInvocation 实现 ProxyMethodInvocation（MethodInvocation 的扩展）与 Cloneable，字段有 proxy、target、method（构造时用 BridgeMethodResolver.findBridgedMethod 解析泛型桥接方法）、arguments（构造时用 AopProxyUtils.adaptArgumentsIfNecessary 适配 Kotlin 协程等参数）、targetClass、interceptorsAndDynamicMethodMatchers、currentInterceptorIndex=-1、懒初始化的 userAttributes。proceed() 的递归索引规则是：currentInterceptorIndex == size-1 时调用 invokeJoinpoint()（默认 AopUtils.invokeJoinpointUsingReflection(target, method, arguments)）；否则 ++currentInterceptorIndex 取元素；动态元素用当前 arguments/targetClass 做匹配，匹配失败递归 proceed() 跳过；匹配成功调 interceptor.invoke(this)；普通元素直接 invoke(this)。

```java
@Override
@Nullable
public Object proceed() throws Throwable {
    // We start with an index of -1 and increment early.
    if (this.currentInterceptorIndex == this.interceptorsAndDynamicMethodMatchers.size() - 1) {
        return invokeJoinpoint();
    }

    Object interceptorOrInterceptionAdvice =
            this.interceptorsAndDynamicMethodMatchers.get(++this.currentInterceptorIndex);
    if (interceptorOrInterceptionAdvice instanceof InterceptorAndDynamicMethodMatcher dm) {
        // Evaluate dynamic method matcher here: static part will already have
        // been evaluated and found to match.
        Class<?> targetClass = (this.targetClass != null ? this.targetClass : this.method.getDeclaringClass());
        if (dm.matcher().matches(this.method, targetClass, this.arguments)) {
            return dm.interceptor().invoke(this);
        }
        else {
            // Dynamic matching failed.
            // Skip this interceptor and invoke the next in the chain.
            return proceed();
        }
    }
    else {
        // It's an interceptor, so we just invoke it: The pointcut will have
        // been evaluated statically before this object was constructed.
        return ((MethodInterceptor) interceptorOrInterceptionAdvice).invoke(this);
    }
}
```

索引的“-1 起步”是理解递归顺序的关键：链长度为 N 时，第一次 proceed() 把索引从 -1 加到 0，调用第 0 个 interceptor；它的 invoke 又调 this.proceed()，把索引加到 1，调用第 1 个……直到第 N-1 个 interceptor 调用 proceed() 时，索引已等于 size-1，于是调用 invokeJoinpoint() 执行目标方法。返回时沿调用栈反向弹出：最后一个 interceptor 的后置逻辑先执行，最外层的前置逻辑最后收尾。这个结构没有循环，靠“每个 interceptor 负责再调 proceed()”递归推进；如果某个 interceptor 不调用 proceed()，链就在那里停止（@Around 吞掉目标方法的原理）。如果它多次调用 proceed()，需要用 invocableClone() 复制独立索引，否则同一个 currentInterceptorIndex 会被重复推进，导致 IndexOutOfBoundsException 或目标执行异常。

ReflectiveMethodInvocation 还提供 setArguments(Object...)/getArguments、setUserAttribute/getUserAttribute（Map&lt;String,Object&gt; 懒初始化）、invocableClone()/invocableClone(Object...)（浅拷贝：共享 userAttributes 与 chain，复制参数数组，独立 currentInterceptorIndex）；ProxyMethodInvocation 接口暴露 getProxy()、getThis()（target）、getStaticPart/getMethod、invocableClone；`MethodInvocationProceedingJoinPoint.proceed()` 每次都是 methodInvocation.invocableClone().proceed()，因此 @Around 中可以多次 proceed()（目标会被执行多次）；proceed(Object&#91;&#93; args) 会先 setArguments(args) 再 invocableClone(args).proceed()，修改后的参数对后续 advice 与 target 生效（注意是完整参数数组，不是单个参数）。构造器里的 BridgeMethodResolver.findBridgedMethod 是为了让泛型接口的桥接方法最终落到真实方法上，否则切点匹配与 advice 参数绑定都可能出错。

ExposeInvocationInterceptor 是 AspectJ 语义与普通 AOP 的桥梁：它把当前 MethodInvocation 放进 NamedThreadLocal，供 AspectJExpressionPointcut.matches(method,targetClass,args...) 与 AbstractAspectJAdvice.currentJoinPoint() 读取；getOrder() 返回 PriorityOrdered.HIGHEST_PRECEDENCE + 1，AspectJProxyUtils.makeAdvisorChainAspectJCapableIfNecessary 在有 AspectJ advisor 时会把它插到 advisor 列表第 0 位。invoke 保存旧值、设置新值、调用 mi.proceed()、finally 中恢复旧值；currentInvocation() 在 ThreadLocal 为空时抛带提示的 IllegalStateException，提示 “ExposeInvocationInterceptor 必须在链前部、且同一线程”。由于它是 NamedThreadLocal（非 InheritableThreadLocal），异步线程/线程池不会继承它；在 @Async 或自建线程里访问 JoinPoint/AopContext 会失败或拿到错误上下文。

```java
private static final ThreadLocal<MethodInvocation> invocation =
        new NamedThreadLocal<>("Current AOP method invocation");

public static MethodInvocation currentInvocation() throws IllegalStateException {
    MethodInvocation mi = invocation.get();
    if (mi == null) {
        throw new IllegalStateException(
                "No MethodInvocation found: Check that an AOP invocation is in progress and that the " +
                "ExposeInvocationInterceptor is upfront in the interceptor chain. Specifically, note that " +
                "advices with order HIGHEST_PRECEDENCE will execute before ExposeInvocationInterceptor! " +
                "In addition, ExposeInvocationInterceptor and ExposeInvocationInterceptor.currentInvocation() " +
                "must be invoked from the same thread.");
    }
    return mi;
}

@Override
@Nullable
public Object invoke(MethodInvocation mi) throws Throwable {
    MethodInvocation oldInvocation = invocation.get();
    invocation.set(mi);
    try {
        return mi.proceed();
    }
    finally {
        invocation.set(oldInvocation);
    }
}

@Override
public int getOrder() {
    return PriorityOrdered.HIGHEST_PRECEDENCE + 1;
}
```

AspectJExpressionPointcut.matches(method, targetClass, args...) 在运行时用 ExposeInvocationInterceptor.currentInvocation() 找到当前 ProxyMethodInvocation，以 curr.getThis()（raw target）作为 AspectJ target、pmi.getProxy() 作为 AspectJ this，计算 JoinPointMatch；匹配成功时 bindParameters(pmi, jpm) 把 JoinPointMatch 以切点表达式为 key 写入 pmi.setUserAttribute(expression, jpm)；AbstractAspectJAdvice.getJoinPointMatch(pmi) 用同一 key 读取，避免多个切点表达式互相覆盖。AspectJExpressionPointcut.isRuntime() 返回 obtainPointcutExpression().mayNeedDynamicTest()，所以含 args(...)/this(...)/target(...) 等运行时依赖的表达式会在建链时包成动态元素，直到 proceed() 才按实参判断。currentJoinPoint() 依赖 ExposeInvocationInterceptor，而 JoinPoint 对象本身缓存在当前 ProxyMethodInvocation 的 userAttribute 中（key=JoinPoint.class.getName()），同一调用链内的 @Before/@After 拿到同一个 JoinPoint。

## 四、AspectJ 五类 Advice 与参数绑定

AspectJ advisor 中的 advice 是 AbstractAspectJAdvice 的子类，其 invokeAdviceMethod 最终通过 argBinding(JoinPoint, JoinPointMatch, returnValue, ex) 组装参数并反射调用 aspect 的 advice 方法；calculateArgumentBindings 允许首参绑定 JoinPoint/ProceedingJoinPoint/JoinPoint.StaticPart（ProceedingJoinPoint 只允许 around），其余参数按切点参数名、returning、throwing 的名字绑定；参数名由 ParameterNameDiscoverer 或显式 argNames 得到，拿不到就抛 IllegalStateException(...requires ... arguments to be bound by name...)。五类 advice 对应实现分别是：AspectJMethodBeforeAdvice 实现 MethodBeforeAdvice；AspectJAfterAdvice、AspectJAroundAdvice、AspectJAfterThrowingAdvice 实现 MethodInterceptor；AspectJAfterReturningAdvice 实现 AfterReturningAdvice。最终由适配器或直接入链。

`AspectJMethodBeforeAdvice.before` 调 invokeAdviceMethod(getJoinPointMatch(), null, null)，在目标前执行，抛异常会阻止目标；AspectJAfterAdvice.invoke 用 try { return mi.proceed(); } finally { invokeAdviceMethod(...); }，无论目标正常/异常/被后续 advice 拦截都会执行，@After 自身抛出的异常可能覆盖原异常；AspectJAroundAdvice.invoke 要求 mi 是 ProxyMethodInvocation，用 lazyGetProceedingJoinPoint(pmi) 创建 MethodInvocationProceedingJoinPoint 传给 advice，返回值就是 advice 方法的返回值，proceed() 控制目标/剩余链，可以捕获异常不重抛、可以改返回值、可以多次 proceed；AspectJAfterReturningAdvice 只在正常返回时调用，按 returning 的声明类型与泛型检查（shouldInvokeOnReturnValueOf），不能改返回值；AspectJAfterThrowingAdvice 捕获 Throwable，按 throwing 的声明类型判断（shouldInvokeOnThrowing），调用后始终 throw ex。@After 的 finally 语义使它晚于 @AfterReturning/@AfterThrowing 执行，而 SP5 的 advice 方法排序又让 @After 在 advice 列表里排在 AfterReturning/AfterThrowing 之前；二者不矛盾：排序决定“链中的位置”，finally 决定“何时真正执行”。

AspectJAfterReturningAdvice.matchesReturnValue 对返回值为 null 的情况有 AspectJ 兼容规则：若 advice 参数类型是 Object 且目标方法返回 void，仍调用；否则按 ClassUtils.isAssignable(type, method.getReturnType()) 判断。returning 声明为原始类型/不兼容类型时可能过滤掉 advice。AspectJAfterThrowingAdvice.shouldInvokeOnThrowing 用 getDiscoveredThrowingType().isAssignableFrom(ex.getClass()) 过滤，因此 throwing(Throwable) 能接住所有异常，throwing(IOException) 只接 IOException 及其子类；无论是否匹配都重抛。AbstractAspectJAdvice.invokeAdviceMethodWithGivenArgs 在 advice 方法 0 参时传 null，InvocationTargetException 解包为业务异常，参数不匹配抛 AopInvocationException("Mismatch on arguments to advice method...")。

MethodInvocationProceedingJoinPoint 同时实现 ProceedingJoinPoint 与 JoinPoint.StaticPart：proceed() 用 invocableClone().proceed()，proceed(Object&#91;&#93; args) 先校验参数个数再 setArguments/invocableClone(args)；getThis() 返回 proxy，getTarget() 返回 raw target；getArgs() 返回克隆数组，getSignature() 包装 MethodSignature，getKind() 返回 "method-execution"。这个对象只在当前调用线程有效，JoinPoint 的 userAttribute 属于当前 invocation，不应把它缓存在单例/静态字段里跨线程使用。@Aspect 的 @Around 方法第一个参数必须是 ProceedingJoinPoint（返回类型可以是 Object 或具体类型，但需要与目标兼容）；@Before/@After/@AfterReturning/@AfterThrowing 的第一个参数可以是 JoinPoint 或 JoinPoint.StaticPart，也可以完全没有 JoinPoint 参数、只用切点绑定参数。@AfterReturning 不能修改返回值（返回 void）；@AfterThrowing/ThrowsAdvice 不能吞异常；要吞/改返回值/重试只能用 @Around，或者写一个直接实现 MethodInterceptor 的拦截器。

```java
@Override
@Nullable
public Object proceed() throws Throwable {
    return this.methodInvocation.invocableClone().proceed();
}

@Override
@Nullable
public Object proceed(Object[] arguments) throws Throwable {
    Assert.notNull(arguments, "Argument array passed to proceed cannot be null");
    if (arguments.length != this.methodInvocation.getArguments().length) {
        throw new IllegalArgumentException("Expecting " +
                this.methodInvocation.getArguments().length + " arguments to proceed, " +
                "but was passed " + arguments.length + " arguments");
    }
    this.methodInvocation.setArguments(arguments);
    return this.methodInvocation.invocableClone(arguments).proceed();
}

@Override
public Object getThis() {
    return this.methodInvocation.getProxy();
}

@Override
@Nullable
public Object getTarget() {
    return this.methodInvocation.getThis();
}
```

下图把五类 advice 的执行时机、返回值/异常出口和参数绑定边界放在一起。它与图 2 的端到端链互补：图 2 回答“链怎么走”，这张图回答“每一类 advice 在进入/正常/异常三种路径上做什么、哪些能做、哪些只能观察”。

![图 3 · 五类 Advice 的执行时机与返回值/异常边界](06-AOP拦截器链-figs/fig3-advice-boundary.png)

## 五、AOP 调用链的完整流程与顺序

按时间顺序，一次代理调用（6.2）是：① 代理入口（JDK invoke 或 CGLIB intercept）处理 equals/hashCode/DecoratingProxy/Advised、exposeProxy、targetSource.getTarget()；② advised.getInterceptorsAndDynamicInterceptionAdvice(method, targetClass)：命中 AdvisedSupport.methodCache 直接返回，否则 DefaultAdvisorChainFactory 按 advisor 顺序筛选并适配；③ 空链 → AopUtils.invokeJoinpointUsingReflection；非空链 → new ReflectiveMethodInvocation(proxy, target, method, args, targetClass, chain).proceed()；④ `ReflectiveMethodInvocation.proceed()` 从 currentInterceptorIndex=-1 开始依次调用 interceptor；动态元素在调用前用当前实参匹配；⑤ 每个 interceptor 调 mi.proceed() 进入下一层，最末端 invokeJoinpoint() 反射调用 target；⑥ 异常沿调用栈反向传播，@AfterThrowing/ThrowsAdvice 在对应层捕获处理后重抛，@After 在 finally 执行；⑦ 返回值沿栈反向返回，@Around 可以在返回前替换结果；⑧ 代理入口做返回类型校验（原始类型返回 null 抛 AopInvocationException；目标返回自身时替换为 proxy），并释放 TargetSource、恢复 AopContext。

调用顺序由 Advisor 排序决定（SP5 的 @Order/AspectJPrecedenceComparator）：进入时按列表正序，退出时按相反顺序；同一 aspect 内 advice 方法排序是 Around→Before→After→AfterReturning→AfterThrowing（再按方法名，declarationOrder 固定 0），但 @After 在 finally 中真正执行得更晚；跨 aspect 用 @Order/Ordered/AspectJPrecedenceComparator。@Around 调用 proceed() 才继续链，不调用则目标方法不会执行；捕获异常后不重抛可以吞掉目标异常；捕获后重抛或抛新异常则继续向上传播；多次 proceed() 会让后续链与目标执行多次。@AfterReturning 只在正常返回时执行，并按 returning 类型/泛型过滤，不能修改返回值；@AfterThrowing 只匹配 throwing 类型，且必然重抛；ThrowsAdvice 按异常继承链匹配 handler，必然重抛；MethodBeforeAdvice 异常会阻止目标；AfterReturningAdvice 异常会取代返回值；@After 异常会覆盖原异常。这些语义决定了事务、重试、缓存、日志等切面的实现方式——SP7/SP8 的 TransactionInterceptor 正是一个 MethodInterceptor，会以同样方式嵌套进这条链。

用一个小例子把顺序串起来：假设 Advisor 列表按排序结果是 &#91;LoggingAround, TxAround, SecurityBefore&#93;，目标方法 save()。进入时 Logging 的 @Around 先执行，调 proceed() 到 Tx，Tx 开启事务后调 proceed() 到 Security，Security 的 before 成功后再调 proceed() 到目标 save()；save() 正常返回时，Security 的 @Before 已经结束，Tx 收到返回值后提交事务并返回，Logging 最后收到返回值、可以改写或记录。若 save() 抛异常，顺序反转：先经过 Security（没有异常处理）、Tx（根据 @Transactional 规则决定回滚并结合 @AfterThrowing/TransactionInterceptor 的异常逻辑）、Logging 的 @Around 捕获后可以选择吞掉或重抛。这里每一层都必须在自己的 invoke 里调用 proceed()，否则后续层不会执行；@After 在 finally 中执行，因此即使内层抛异常，它的清理逻辑也会执行，但它无法阻止异常继续传播。
DefaultAdvisorChainFactory 的链会按 Advised 配置实例缓存；adviceChanged（增删 Advisor/Advice、setTargetSource 等）会清缓存，所以运行期变化 Advisors 后下一次调用会重建链。动态匹配结果不缓存，每次调用按实参判断；静态匹配结果随链缓存。JDK 与 CGLIB 在 6.2 都使用 ReflectiveMethodInvocation（旧的 CglibMethodInvocation 已不存在）；CGLIB 在 frozen + 静态 TargetSource 时由 ProxyCallbackFilter 选择固定链/直调回调，但正常 advised 方法仍走 AdvisedSupport 链。由于 ExposeInvocationInterceptor 使用 NamedThreadLocal，异步线程/线程池不会继承它，AopContext 与 JoinPoint 的线程边界问题在事务/异步场景尤其常见。

## 六、默认值速查与执行顺序

### 6.1 默认值速查

- **链构建**：DefaultAdvisorChainFactory.INSTANCE；`AdvisedSupport.advisorChainFactory=DefaultAdvisorChainFactory.INSTANCE`；getInterceptorsAndDynamicInterceptionAdvice 有方法级 Advisor 时用 methodCache（MethodCacheKey），否则共享 cachedInterceptors；adviceChanged/copyFrom/setTargetSource 清缓存；DefaultAdvisorChainFactory 每次重建 ArrayList，顺序按 config.getAdvisors()；PointcutAdvisor：config.isPreFiltered() &#124;&#124; classFilter.matches(actualClass) → mm.matches(method, actualClass)（IntroductionAwareMethodMatcher 先算 hasIntroductions）→ mm.isRuntime() 包 InterceptorAndDynamicMethodMatcher，否则直接 MethodInterceptor；IntroductionAdvisor 仅 ClassFilter，无 Pointcut 的 Advisor 直接加入；InterceptorAndDynamicMethodMatcher 6.2 是 record（interceptor()/matcher()）；空链由代理直接反射，不创建 MethodInvocation。
- **适配器**：GlobalAdvisorAdapterRegistry.getInstance() 单例 DefaultAdvisorAdapterRegistry；默认 adapters：MethodBeforeAdviceAdapter→MethodBeforeAdviceInterceptor、AfterReturningAdviceAdapter→AfterReturningAdviceInterceptor、ThrowsAdviceAdapter→ThrowsAdviceInterceptor；getInterceptors(advisor) 先 MethodInterceptor 直接加入，再遍历 adapters；无适配器→UnknownAdviceTypeException(advice)；wrap(Object) 对 Advisor 原样返回、对 Advice 包装 DefaultPointcutAdvisor 或经 adapter 识别，否则 UnknownAdviceTypeException(adviceObject)；ThrowsAdviceInterceptor 构造校验 handler（1 参 Throwable 或 4 参 Method,Object[],Object,ThrowableSubclass；同异常类唯一；至少一个；否则 AopConfigException）；getExceptionHandler 从异常类逐级 superclass 到 Throwable；invoke 捕获 Throwable，命中调用 handler，最后始终 throw ex；MethodBeforeAdviceInterceptor 先 before 后 proceed；AfterReturningAdviceInterceptor 先 proceed 后 afterReturning 再返回；handler/before/after 抛异常会影响原流程。
- **ReflectiveMethodInvocation**：implements ProxyMethodInvocation, Cloneable；字段 proxy/target/method（BridgeMethodResolver.findBridgedMethod）/arguments（AopProxyUtils.adaptArgumentsIfNecessary）/targetClass/chain/userAttributes/currentInterceptorIndex=-1；proceed()：index==size-1→invokeJoinpoint()（AopUtils.invokeJoinpointUsingReflection）；否则 ++index 取元素；动态元素调 matcher.matches(method, targetClass, arguments)，true 调 interceptor、false 递归 proceed；普通 MethodInterceptor.invoke(this)；invokeJoinpoint() 可覆盖；invocableClone()/invocableClone(args) 浅拷贝共享 userAttributes/chain、独立 index 与参数数组；setArguments 改后续参数；setUserAttribute/getUserAttribute（HashMap 懒初始化）；getProxy=proxy、getThis=target、getMethod/getArguments/getStaticPart；MethodInvocationProceedingJoinPoint.proceed() 用 invocableClone().proceed()；proceed(Object&#91;&#93;) 校验长度、setArguments、clone(args) proceed。
- **ExposeInvocationInterceptor**：实现 MethodInterceptor、PriorityOrdered；ADVISOR=DefaultPointcutAdvisor(INSTANCE)；ThreadLocal 是 NamedThreadLocal&lt;MethodInvocation&gt;("Current AOP method invocation")；invoke 保存旧值→set(mi)→mi.proceed()→finally restore；currentInvocation() 空时抛 IllegalStateException（提示 ExposeInvocationInterceptor 必须在链前部且同线程）；getOrder()=PriorityOrdered.HIGHEST_PRECEDENCE+1；AspectJProxyUtils.makeAdvisorChainAspectJCapableIfNecessary 当 advisors 非空且含 AspectJ advisor（InstantiationModelAwarePointcutAdvisor/AbstractAspectJAdvice/AspectJExpressionPointcut）且无 ExposeInvocationInterceptor.ADVISOR 时 add(0, ADVISOR)；普通 Advisors/无 AspectJ advice 不添加；用户 advice 若 @Order 高于 HIGHEST_PRECEDENCE+1 可能先于 Expose 执行导致 currentJoinPoint 失败。
- **AspectJ**：AbstractAspectJAdvice.currentJoinPoint() 依赖 ExposeInvocationInterceptor.currentInvocation()（取 pmi.getUserAttribute(JoinPoint.class.getName())，没有则 new MethodInvocationProceedingJoinPoint 并缓存）；getJoinPointMatch()/getJoinPointMatch(pmi) 按切点表达式 key 取 JoinPointMatch；calculateArgumentBindings：首参 JoinPoint/ProceedingJoinPoint/JoinPoint.StaticPart，其余按名字绑定切点参数/returning/throwing，参数名缺失抛 IllegalStateException；argBinding：填充 joinPoint/staticPart、JoinPointMatch parameterBindings、returning、throwing，未全部绑定抛 IllegalStateException；invokeAdviceMethod/invokeAdviceMethodWithGivenArgs：0 参传 null，反射调用，InvocationTargetException 解包，IllegalArgumentException→AopInvocationException("Mismatch on arguments to advice method...")；currentJoinPoint 无 Expose 抛 IllegalStateException；AspectJExpressionPointcut.isRuntime()=mayNeedDynamicTest()；matches(method,targetClass,args...) 用当前 invocation 绑定 this(proxy)/target(raw)，ShadowMatch.matchesJoinPoint，匹配后 bindParameters 把 JoinPointMatch 以 expression 为 key 写 pmi userAttribute；AspectJMethodBeforeAdvice before 调 invokeAdviceMethod；AspectJAfterAdvice finally；AspectJAroundAdvice 要求 ProxyMethodInvocation，lazyGetProceedingJoinPoint 传 pjp，返回 advice 结果；AspectJAfterReturningAdvice 仅正常返回且 shouldInvokeOnReturnValueOf 按 returning 类型/泛型过滤；AspectJAfterThrowingAdvice catch Throwable、shouldInvokeOnThrowing 按 throwing 类型过滤、始终重抛；MethodInvocationProceedingJoinPoint：proceed()/proceed(args)，getThis=proxy、getTarget=raw target、getArgs=clone、getSignature=MethodSignature、getKind="method-execution"。
- **顺序/语义**：advisor 排序（SP5）决定链顺序；进入正序、退出逆序；same aspect advice 方法排序 Around→Before→After→AfterReturning→AfterThrowing（再方法名、declarationOrder=0），但 @After 在 finally 中最后执行；@Before 抛异常阻止目标；@After 必执行；@AfterReturning 仅正常返回且不能改返回（void）；@AfterThrowing 仅匹配异常且必重抛；ThrowsAdvice 匹配 handler 且必重抛；只有 @Around/MethodInterceptor 可吞异常、改返回值、多次 proceed；ExposeInvocationInterceptor 用于 AspectJ JoinPoint 绑定；JDK/CGLIB 在 6.2 都走 ReflectiveMethodInvocation；CglibAopProxy 在 frozen+static target 下有固定链优化但语义一致。
- **并发/线程**：ExposeInvocationInterceptor/AopContext 都是 NamedThreadLocal（非 InheritableThreadLocal）；异步线程/线程池里访问 currentProxy/currentInvocation 会失败或拿到错误上下文，需要手动传参或重新走代理；ReflectiveMethodInvocation 每次调用新建，不跨线程共享；MethodInvocationProceedingJoinPoint/JoinPoint 只在当前调用线程有效；@Around 多次 proceed() 会在同一线程重入目标；用户属性 Map 在同一 invocation 的 clone 间共享，适合绑定 JoinPointMatch/JoinPoint，不要放线程私有可变业务状态。

## 七、排障与面试速答

### 7.1 排障清单

- **Advice 不生效/执行顺序不对**：回到 SP5 检查代理、切点、自调用、final/private/public 接口；链层面确认 Advisor 是否被 DefaultAdvisorChainFactory 过滤（ClassFilter 不匹配、静态 MethodMatcher 不匹配、切点表达式不匹配方法名/参数/注解）；确认 advice 顺序由 @Order/AspectJPrecedenceComparator 决定，不是 add 顺序；@After 总是最后（finally）执行，@AfterReturning 只在正常返回，@AfterThrowing 只在异常；@Around 忘记 proceed() 导致目标没执行；@Before 异常导致目标被跳；@AfterReturning 返回类型/泛型不匹配导致 advice 不调用；@After 异常覆盖原异常；@Order 太高导致 AspectJ advice 在 ExposeInvocationInterceptor 之前执行（@Order(Ordered.HIGHEST_PRECEDENCE) 等）→ JoinPoint/JoinPointMatch 抛 IllegalStateException("No MethodInvocation found...")，降低优先级到 HIGHEST_PRECEDENCE+2 之后。
- **AopInvocationException/IllegalStateException/AopConfigException**：AopInvocationException: Mismatch on arguments to advice method → 切点绑定参数名/顺序不匹配（argNames、-parameters、args(x)、returning/throwing 名称）、@Around 第一参数不是 ProceedingJoinPoint、@Before 等第一参数不是 JoinPoint/JoinPoint.StaticPart；IllegalStateException: No MethodInvocation found... → ExposeInvocationInterceptor 未加入/优先级不够/不在同一线程（异步）；MethodInvocation is not a Spring ProxyMethodInvocation → 非 Spring AOP 的普通 MethodInvocation 调 AspectJAroundAdvice/currentJoinPoint；IllegalStateException: Required to bind N arguments but only bound M → 参数名解析失败/绑定名错误/returning/throwing 未声明；AopConfigException: Invalid afterThrowing signature/Only one afterThrowing.../At least one handler... → ThrowsAdvice 方法签名/重复/空实现；UnknownAdviceTypeException → 自定义 Advice 既不是 MethodInterceptor 也无 adapter（实现 adapter 或直接实现 MethodInterceptor）；AopInvocationException: Null return value from advice does not match primitive return type → @Around/advice 返回 null 但目标基本类型；ClassCastException → @Around 返回类型与目标不兼容；IllegalArgumentException: Expecting N arguments to proceed, but was passed M → pjp.proceed(Object&#91;&#93;) 参数个数不符。
- **动态切点/链缓存/性能**：args(...)/this(...)/target(...)/@target/@args 等运行时切点使 mm.isRuntime() true，链中放 InterceptorAndDynamicMethodMatcher，每次调用对实参做匹配，匹配失败跳过该 interceptor（后续照常）；静态 execution/@annotation 可缓存链结果；AdvisedSupport.getInterceptorsAndDynamicInterceptionAdvice 按 MethodCacheKey 缓存，修改 advisor 后 adviceChanged 清；DefaultAdvisorChainFactory 自身不缓存；动态切点不要滥用（每调用额外匹配开销）；@Around 多次 proceed/递归调用会让目标执行多次（注意幂等）；pjp.proceed(args) 修改 args 会影响后续 advice/target；MethodInvocationProceedingJoinPoint.getThis() 是 proxy、getTarget() 是 raw target；@Around 中调用 pjp.getTarget() 后直接反射调用会绕过剩余 advice（谨慎）；JoinPoint 只作参数传递，不要缓存在单例/静态字段跨线程使用；ExposeInvocationInterceptor ThreadLocal 在异常/异步边界可能丢失；ThrowsAdvice handler 匹配按异常类继承链，不是最近声明顺序；多个相同异常 handler 配置非法。
- **AspectJ 绑定坑**：@Around 方法签名必须 Object around(ProceedingJoinPoint pjp)（返回类型可具体，但需与目标兼容）或加切点绑定参数；@Before/@After/@AfterReturning/@AfterThrowing 的 JoinPoint 参数必须放首位，且一个 advice 最多一个 JoinPoint/ProceedingJoinPoint（JoinPoint.StaticPart 同理）；returning 参数类型必须能接收返回值（Object 最安全），throwing 参数类型必须能接收异常（Throwable 最安全），名字要与通知注解属性一致；切点参数 args(user)/@annotation(a) 的名字需与 advice 参数名一致（需参数名发现/-parameters 或显式 argNames）；无 JoinPoint 参数也能用切点绑定参数；@AfterReturning 不能改返回值（返回 void）；@AfterThrowing/ThrowsAdvice 不能吞异常；@After 的 finally 语义；@Around 里 ProceedingJoinPoint.proceed() 与 MethodInvocation.proceed() 不是同一个对象的索引状态（前者 clone）；ProceedingJoinPoint.proceed(Object&#91;&#93;) 参数必须是完整参数数组，不是单个参数；JoinPoint.getSignature() 返回 MethodSignature，getKind() 为 method-execution；getThis/getTarget 不要混淆（getThis 是 proxy、getTarget 是 raw target）；@Aspect 类本身被排除自动代理（SP5），aspect 的依赖/生命周期与普通 bean 相同。
- **6.2 细节/兼容**：InterceptorAndDynamicMethodMatcher 是 record（interceptor()/matcher()）；DefaultAdvisorChainFactory 仍可替换（AdvisedSupport.setAdvisorChainFactory）；ExposeInvocationInterceptor 仍是 PriorityOrdered.HIGHEST_PRECEDENCE+1；DefaultAdvisorAdapterRegistry 默认 3 个 adapters；ThrowsAdviceInterceptor 是老机制，相比 @AfterThrowing 没有编译期 AspectJ 语义但兼容旧代码；@Around 返回 void 对应目标 void 需 return null（Java 语法）；Kotlin suspend/协程方法由 AopProxyUtils.adaptArgumentsIfNecessary 适配；BridgeMethodResolver.findBridgedMethod 处理泛型桥接方法；CglibAopProxy 静态/frozen 优化与 FixedStaticChainInterceptors/StaticDispatcher 不创建 ReflectiveMethodInvocation 但语义等价。
- **与 SP7/SP8 的衔接**：Spring 事务的 BeanFactoryTransactionAttributeSourceAdvisor 是 PointcutAdvisor，TransactionInterceptor 是 MethodInterceptor，在链中与 AspectJ advice 共用排序/动态切点/嵌套/异常传播语义；@Transactional 自调用（SP5）与 ExposeInvocationInterceptor/AopContext 的线程边界同样适用；AOP 拦截器链不改变 SP4 的三级缓存/提前代理；@Async/@Scheduled 在线程池执行时 AopContext/ExposeInvocationInterceptor 的 ThreadLocal 不传递；@Cacheable/@Retryable 等也是 MethodInterceptor/Advisor，遵循相同规则。

### 7.2 面试速答

| 问题 | 答案要点 |
|---|---|
| 拦截器链怎么构建/缓存？ | 代理入口取 advised.getInterceptorsAndDynamicInterceptionAdvice(method,targetClass)；AdvisedSupport 按 MethodCacheKey/cachedInterceptors 缓存，adviceChanged 清；未命中由 DefaultAdvisorChainFactory.INSTANCE 遍历 config.getAdvisors()：PointcutAdvisor 过 ClassFilter（preFiltered 可跳过）→`MethodMatcher.matches(method,actualClass)`（IntroductionAwareMethodMatcher 带 hasIntroductions）→registry.getInterceptors(advisor)；mm.isRuntime() 的每个 interceptor 包 InterceptorAndDynamicMethodMatcher（record），否则直接 MethodInterceptor；IntroductionAdvisor 按 ClassFilter、普通 Advisor 无条件；空链由代理直接反射目标，不创建 MethodInvocation；DefaultAdvisorChainFactory 自身不缓存（由 AdvisedSupport 缓存）。 |
| Advice 怎么变成 MethodInterceptor？ | GlobalAdvisorAdapterRegistry.getInstance()→DefaultAdvisorAdapterRegistry 默认注册 MethodBeforeAdviceAdapter/AfterReturningAdviceAdapter/ThrowsAdviceAdapter；getInterceptors 先 MethodInterceptor 直接加入，再遍历 adapters supportsAdvice→getInterceptor，无匹配抛 UnknownAdviceTypeException；wrap 把 Advice 包 DefaultPointcutAdvisor；三个拦截器：MethodBefore 先 before 再 proceed；AfterReturning 先 proceed 后 afterReturning 再返回；ThrowsAdvice invoke 捕获 Throwable→按异常类继承链找 afterThrowing handler（1 参/4 参，构造时校验唯一/至少一个，否则 AopConfigException）→调用 handler→始终重抛原异常；handler 自身异常会替换原异常；自定义 Adapter 可 registerAdvisorAdapter/setAdvisorAdapterRegistry。 |
| ReflectiveMethodInvocation 怎么执行/支持动态切点？ | 字段 proxy/target/method(BridgeMethodResolver)/arguments(adapt)/targetClass/chain/userAttributes/currentInterceptorIndex=-1；proceed：index==size-1→invokeJoinpoint（AopUtils.invokeJoinpointUsingReflection），否则 ++index 取元素；InterceptorAndDynamicMethodMatcher 用本次 arguments/targetClass 调 matcher.matches(method,targetClass,arguments)，false 递归 proceed 跳过，true 调 interceptor.invoke(this)；普通 MethodInterceptor 直接 invoke；invocableClone() 浅拷贝共享 chain/userAttributes、独立 index 与参数数组；setArguments 改后续参数；setUserAttribute/getUserAttribute HashMap；getThis=target、getProxy=proxy；MethodInvocationProceedingJoinPoint.proceed() 用 invocableClone().proceed()，proceed(Object&#91;&#93;) 校验长度/setArguments/clone(args)，所以 @Around 可多次 proceed/改 args；JDK/CGLIB 6.2 都走 ReflectiveMethodInvocation；CGLIB frozen+static 有固定链/直调回调优化。 |
| AspectJ 五类 advice 的语义？ | @Before→AspectJMethodBeforeAdvice(MethodBeforeAdvice)→before 调 invokeAdviceMethod，异常阻止目标；@After→AspectJAfterAdvice(MethodInterceptor) try/finally 必执行；@Around→AspectJAroundAdvice 要求 ProxyMethodInvocation，lazyGetProceedingJoinPoint→MethodInvocationProceedingJoinPoint 传 advice，返回 advice 结果，可 proceed 0/1/多次、改 args、吞/换异常；@AfterReturning→AspectJAfterReturningAdvice 仅正常返回、returning 类型/泛型过滤（shouldInvokeOnReturnValueOf）、不能改返回值；@AfterThrowing→AspectJAfterThrowingAdvice catch Throwable、throwing 类型过滤、调用后必 throw ex；ThrowsAdvice 同样必重抛；AbstractAspectJAdvice.argBinding/calculateArgumentBindings 绑定 JoinPoint/ProceedingJoinPoint/JoinPoint.StaticPart、切点参数名、returning/throwing；JoinPointMatch 由 AspectJExpressionPointcut.matches(method,class,args...) 计算并以表达式为 key 存 pmi userAttribute；currentJoinPoint() 依赖 ExposeInvocationInterceptor.currentInvocation()（缓存 JoinPoint 在 userAttribute）；invokeAdviceMethodWithGivenArgs 0 参传 null、InvocationTargetException 解包、IllegalArgumentException→AopInvocationException。 |
| ExposeInvocationInterceptor/ProceedingJoinPoint/顺序？ | AspectJAwareAdvisorAutoProxyCreator.extendAdvisors 调 AspectJProxyUtils.makeAdvisorChainAspectJCapableIfNecessary，有 AspectJ advisor 时 advisors.add(0, ExposeInvocationInterceptor.ADVISOR)；ExposeInvocationInterceptor NamedThreadLocal 保存当前 MethodInvocation，invoke set→proceed→finally restore，getOrder=HighestPrecedence+1，currentInvocation 空抛 ISE（提示在链前部/同线程）；更高优先级 advice 会抢在 Expose 前导致 currentJoinPoint 失败；AbstractAspectJAdvice.currentJoinPoint() 从 ExposeInvocationInterceptor 取 invocation，把 MethodInvocationProceedingJoinPoint 缓存在 pmi userAttribute；MethodInvocationProceedingJoinPoint.proceed() 调 invocableClone().proceed()，getThis=proxy、getTarget=raw target、getArgs=clone、getSignature=MethodSignature、getKind=method-execution；@Around 多次 proceed 目标执行多次；advisor 排序（@Order/AspectJPrecedenceComparator）决定链顺序，进入正序、退出逆序；同 aspect @After 在 finally 最后执行；只有 @Around/MethodInterceptor 能吞异常/改返回值；@AfterThrowing/ThrowsAdvice 必重抛。 |
| 常见异常/坑？ | UnknownAdviceTypeException（自定义 Advice 无 adapter）；AopInvocationException: Mismatch on arguments to advice method（参数名/顺序/首参不对）；AopInvocationException: Null return value...primitive（Around 返回 null 对基本类型）；IllegalStateException: No MethodInvocation found...（Expose 未加/顺序/线程不同）；MethodInvocation is not a Spring ProxyMethodInvocation；Required to bind N arguments but only bound M（参数名/returning/throwing 绑定错误）；AopConfigException（ThrowsAdvice 签名/重复/空/至少一个 handler）；IllegalArgumentException: Expecting N arguments to proceed...（proceed(args) 参数个数错）；ClassCastException（@Around 返回类型不兼容）；@Around 不 proceed 目标不执行、多次 proceed 多次执行；@After 异常覆盖原异常；@AfterReturning/@AfterThrowing 不匹配类型不调用；ThrowsAdvice/@AfterThrowing 不能吞异常；JoinPoint 缓存/跨线程无效；异步线程 ThreadLocal 丢失；SP5 的自调用/final/private/static/接口代理限制仍适用。 |
| 6.2/性能/默认？ | InterceptorAndDynamicMethodMatcher 是 record（interceptor()/matcher()）；DefaultAdvisorChainFactory.INSTANCE；AdvisedSupport 缓存链，adviceChanged 清；preFiltered=true 跳过 ClassFilter；DefaultAdvisorAdapterRegistry 3 adapters；ExposeInvocationInterceptor order Highest+1；ThrowsAdviceInterceptor 老机制、构造校验；ReflectiveMethodInvocation 内部实现、可覆盖 invokeJoinpoint；CGLIB frozen+static 固定链优化；AopProxyUtils.adaptArgumentsIfNecessary Kotlin 适配；BridgeMethodResolver.findBridgedMethod 桥接方法；@Around 多 proceed 注意幂等/性能；动态切点每次调用匹配、静态可缓存；ExposeInvocationInterceptor/AopContext NamedThreadLocal 不跨线程；SP7 的 TransactionInterceptor 是 MethodInterceptor，将在同一链中实现事务。 |

## 八、写在最后

SP6 把 AOP 从“代理对象”推进到“链式调用”：DefaultAdvisorChainFactory 按 Advised 配置和当前方法构建 List&lt;Object&gt;（静态 interceptor 与动态 InterceptorAndDynamicMethodMatcher），AdvisedSupport 负责方法级/共享缓存；DefaultAdvisorAdapterRegistry 用 3 个 adapter 把 MethodBeforeAdvice/AfterReturningAdvice/ThrowsAdvice 转成 MethodInterceptor，MethodInterceptor 自身直接入链；ReflectiveMethodInvocation 用 currentInterceptorIndex 递归 proceed() 驱动链，动态切点在运行时用实参匹配，invocableClone() 支持 @Around 多次 proceed，userAttributes 承载 JoinPointMatch/JoinPoint 等绑定；ExposeInvocationInterceptor 通过 ThreadLocal 暴露当前 invocation（由 AspectJProxyUtils 在 AspectJ advisor 场景插入 advisor 列表头，order=Highest+1，但高优先级 advice 会抢在它前面），AspectJMethodBeforeAdvice/AspectJAfterAdvice/AspectJAroundAdvice/AspectJAfterReturningAdvice/AspectJAfterThrowingAdvice 分别实现 @Before/@After/@Around/@AfterReturning/@AfterThrowing 的真实语义，`AbstractAspectJAdvice.argBinding` 完成 JoinPoint/切点参数/returning/throwing 绑定，MethodInvocationProceedingJoinPoint 暴露 proceed()/getThis()（proxy）/getTarget()（raw）等；@After 必执行、@AfterReturning 仅正常返回且过滤 returning 类型、@AfterThrowing/ThrowsAdvice 必重抛、只有 @Around/MethodInterceptor 可吞异常/改返回值；JDK/CGLIB 在 6.2 共用 ReflectiveMethodInvocation，CGLIB 有 fixed chain 优化但语义一致；异步线程与 NamedThreadLocal 的边界、顺序/参数绑定/缓存失效和动态切点开销是最常见坑。

下一篇 SP7 进入 **事务管理**：@EnableTransactionManagement/AutoProxyRegistrar 注册的 InfrastructureAdvisorAutoProxyCreator、TransactionAttributeSourceAdvisor、TransactionInterceptor 如何在同一条 AOP 链上开启事务、PlatformTransactionManager/TransactionStatus/TransactionSynchronization、@Transactional 属性解析与事务同步、以及 SP8 的事务传播行为/挂起/回滚规则——SP5/SP6 的代理、排序、拦截器链与异常传播是理解事务实现的直接基础。

> **本文校验**：Spring Framework 6.2.19（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 DefaultAdvisorChainFactory、DefaultAdvisorAdapterRegistry、GlobalAdvisorAdapterRegistry、MethodBeforeAdviceInterceptor、AfterReturningAdviceInterceptor、ThrowsAdviceInterceptor、InterceptorAndDynamicMethodMatcher、ReflectiveMethodInvocation、ProxyMethodInvocation、ExposeInvocationInterceptor、AspectJExpressionPointcut、AbstractAspectJAdvice、AspectJMethodBeforeAdvice、AspectJAfterAdvice、AspectJAroundAdvice、AspectJAfterReturningAdvice、AspectJAfterThrowingAdvice、MethodInvocationProceedingJoinPoint、AspectJProxyUtils、AspectJAwareAdvisorAutoProxyCreator、CglibAopProxy、AdvisedSupport 等；默认值与行为以 6.2.19 源码为准。
