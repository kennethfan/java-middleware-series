# Spring 源码深挖 ②/12 · Bean 的完整生命周期：从 createBean 到 initializeBean，再到 DisposableBeanAdapter

**Spring Framework 6.2.19 的 Bean 生命周期可以记成一条固定主干，但每个节点都有可插拔的 BeanPostProcessor 与 BeanDefinition 元数据。** 主干是：合并定义→实例化→属性填充→初始化→销毁注册。入口 doGetBean 先查单例缓存，未命中再取合并定义、初始化 dependsOn，按 scope 分派；createBean 先给 InstantiationAwareBeanPostProcessor.postProcessBeforeInstantiation 一次短路机会，返回非 null 时只再执行 postProcessAfterInitialization；否则 doCreateBean 依次做 createBeanInstance、applyMergedBeanDefinitionPostProcessors、条件性提前暴露、populateBean、initializeBean，最后 registerDisposableBeanIfNecessary。整条链上有四个“开关”必须记住：postProcessBeforeInstantiation 非 null 会跳过整个 doCreateBean；postProcessAfterInstantiation 返回 false 会跳过属性填充；postProcessProperties 返回 null 会跳过属性应用；BPP 的 before/after 返回 null 会终止对应链并保留上一个结果。销毁时顺序是 DestructionAwareBeanPostProcessor（@PreDestroy）→DisposableBean.destroy→AutoCloseable.close 或自定义 destroy 方法；@Bean 的 destroyMethod 默认不是“没有”，而是推断 close/shutdown；prototype 默认不注册自动销毁。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 2 篇（核心）：Bean 的完整生命周期。源码锁定 **Spring Framework 6.2.19**（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① 固定顺序是 beforeInstantiation（可短路）→实例化→Merged BPP→提前暴露→populate→Aware→BPP before（@PostConstruct）→afterPropertiesSet→initMethod→BPP after（AOP）→销毁注册；② beforeInstantiation 返回非 null 会短路 doCreateBean，但还会执行 afterInitialization；③ BPP 返回 null 会停止当前 before/after 链；④ @Bean 返回对象也走完整生命周期，默认 destroyMethod 为 inferred；⑤ 销毁先 DestructionAwareBeanPostProcessor（@PreDestroy）→DisposableBean→AutoCloseable/自定义 destroy，方法异常只记 warn 并继续；⑥ prototype 不注册自动销毁，FactoryBean 产品还会经过 afterInitialization；⑦ 提前引用受 allowCircularReferences、创建中判断与 AOP 包装一致性约束；@PostConstruct 在 BPP before 阶段，早于 afterPropertiesSet 和自定义 initMethod。

---

## 一、入口：doGetBean → createBean → doCreateBean

![Spring bean lifecycle from createBean to destroy](02-Bean生命周期-figs/fig1-lifecycle.png)

AbstractBeanFactory.doGetBean 是“按名字要一个 Bean”的总入口，它先把名字规范化，再沿四层查找：transformedBeanName 去掉 FactoryBean 的 &amp; 前缀并解析别名；查一级单例缓存 getSingleton(beanName)，命中且没有显式构造参数时直接 getObjectForBeanInstance 返回（若是 FactoryBean，这一步会决定返回产品或本体）；未命中则检查当前线程是否正在创建原型 Bean、是否需要委托父 BeanFactory、用 markBeanAsCreated 标记“已进入创建”，再用 getMergedLocalBeanDefinition 取合并定义；接着处理 dependsOn——先检测循环依赖（isDependent 成立则抛带 Circular depends-on relationship 的 BeanCreationException），再 registerDependentBean(dep, beanName) 记录依赖关系，最后递归 getBean(dep)；依赖初始化完成后才按 scope 分派。

```java
String beanName = transformedBeanName(name);
Object beanInstance;

// 1. 先查一级缓存；命中且没有显式 args 时直接返回
Object sharedInstance = getSingleton(beanName);
if (sharedInstance != null && args == null) {
    beanInstance = getObjectForBeanInstance(sharedInstance, name, beanName, null);
}
else {
    // 2. 原型重入检查 → 父容器委托 → markBeanAsCreated → 合并定义
    // 3. dependsOn：循环检测 → registerDependentBean → getBean(dep)
    // 4. 按 scope 创建
    if (mbd.isSingleton()) {
        sharedInstance = getSingleton(beanName, () -> {
            try {
                return createBean(beanName, mbd, args);
            }
            catch (BeansException ex) {
                // 创建失败时清掉可能提前暴露的引用，避免半成品留在缓存里
                destroySingleton(beanName);
                throw ex;
            }
        });
        beanInstance = getObjectForBeanInstance(sharedInstance, name, beanName, mbd);
    }
    // prototype → createBean；自定义 scope → scope.get(beanName, ObjectFactory)
}
return beanInstance;
```

按 scope 分派时有三条独立路径。单例调用 getSingleton(beanName, ObjectFactory)，这个方法在 singletonLock 下做双检，创建前 beforeSingletonCreation 把 beanName 加入 singletonsCurrentlyInCreation，创建后 afterSingletonCreation 移除并 addSingleton；如果工厂抛出 BeanCreationException，doGetBean 的 lambda 内会 destroySingleton(beanName)，清掉三级缓存里可能存在的半成品。原型每次 getBean 都会调用 createBean，并用 beforePrototypeCreation/afterPrototypeCreation 在当前线程记录创建中状态，同一线程递归创建同一个 prototype 会抛 BeanCurrentlyInCreationException。自定义 scope（如 request/session）则调用 `scope.get(beanName, ObjectFactory)`，由 Scope 实现决定创建与缓存策略；如果 scope 未注册，会在这里抛 No Scope registered for scope name。最后三条路径都会经过 getObjectForBeanInstance，这是 FactoryBean 产品与本体分化的位置。

AbstractAutowireCapableBeanFactory.createBean 是单例/原型创建的统一入口。它先 resolveBeanClass，如果合并定义里还没有 Class，就复制一份 RootBeanDefinition 并设置解析出的 Class，同时调用 prepareMethodOverrides 校验 lookup-method/replace-method，避免把动态解析的 Class 写回共享 merged 定义；随后执行 resolveBeforeInstantiation(beanName, mbdToUse)，让所有 InstantiationAwareBeanPostProcessor 有机会在实例化前返回代理或替身；返回非 null 时直接 return，不再进入 doCreateBean，但仍会执行 applyBeanPostProcessorsAfterInitialization；返回 null 时才进入 doCreateBean。创建中的任何 Throwable 最终都会被包成 BeanCreationException，并在异常里带上 resourceDescription 与 beanName，这是定位“是哪个 Bean 的哪个阶段失败”的第一手信息。

doCreateBean 是生命周期主干。它的顺序是：从 factoryBeanInstanceCache 取已解析的实例包装（没有则 createBeanInstance）；把实例的 Class 记录为 resolvedTargetType；在 mbd.postProcessingLock 保护下调用所有 MergedBeanDefinitionPostProcessor.postProcessMergedBeanDefinition（例如 AutowiredAnnotationBeanPostProcessor 在这里发现注入点并登记 externally managed 成员，CommonAnnotationBeanPostProcessor 在这里缓存 @PostConstruct 方法）；判断是否提前暴露单例——条件是“是单例 + 允许循环引用 + 当前正在创建该 Bean”，满足则 addSingletonFactory(beanName, () -&gt; getEarlyBeanReference(...))，把“如何得到早期引用”的工厂放入三级缓存；然后 populateBean 填属性，initializeBean 做 Aware 与初始化；之后如果发生过提前暴露，要拿当前 singletonObjects/early cache 中的早期引用做一致性核对，防止“别人注入了早期原始对象，我最后却返回了一个代理”这种不一致；最后 registerDisposableBeanIfNecessary 注册销毁。

```java
BeanWrapper instanceWrapper = null;
if (mbd.isSingleton()) {
    instanceWrapper = this.factoryBeanInstanceCache.remove(beanName);
}
if (instanceWrapper == null) {
    instanceWrapper = createBeanInstance(beanName, mbd, args);
}
Object bean = instanceWrapper.getWrappedInstance();
Class<?> beanType = instanceWrapper.getWrappedClass();
if (beanType != NullBean.class) {
    mbd.resolvedTargetType = beanType;
}

synchronized (mbd.postProcessingLock) {
    if (!mbd.postProcessed) {
        applyMergedBeanDefinitionPostProcessors(mbd, beanType, beanName);
        mbd.markAsPostProcessed();
    }
}

boolean earlySingletonExposure = (mbd.isSingleton() && this.allowCircularReferences &&
        isSingletonCurrentlyInCreation(beanName));
if (earlySingletonExposure) {
    addSingletonFactory(beanName, () -> getEarlyBeanReference(beanName, mbd, bean));
}

Object exposedObject = bean;
try {
    populateBean(beanName, mbd, instanceWrapper);
    exposedObject = initializeBean(beanName, exposedObject, mbd);
}
catch (Throwable ex) {
    if (ex instanceof BeanCreationException bce && beanName.equals(bce.getBeanName())) {
        throw bce;
    }
    else {
        throw new BeanCreationException(mbd.getResourceDescription(), beanName, ex.getMessage(), ex);
    }
}

if (earlySingletonExposure) {
    Object earlySingletonReference = getSingleton(beanName, false);
    // ... 若 exposedObject == bean 则返回 earlyReference；否则核对是否有依赖方拿到旧引用
}

registerDisposableBeanIfNecessary(beanName, bean, mbd);
return exposedObject;
```

这段顺序里有两个不能改的先后关系。第一，applyMergedBeanDefinitionPostProcessors 必须在实例化之后、属性填充之前：注解注入需要拿到 Class 来发现字段/方法，但注入本身要等属性填充；@PostConstruct 的元数据也要在初始化前缓存。第二，addSingletonFactory 必须在 populateBean 之前：循环依赖发生在属性填充阶段，如果提前暴露晚于属性填充就已经太迟；而提前暴露出去的是 ObjectFactory 而不是实例本身，实际取早期引用时才调用 getEarlyBeanReference，给 AOP 与代理一致性留出余地。SP4 会把三级缓存与 getEarlyBeanReference 展开，这里只需记住：它只对单例、只对正在创建、且受 allowCircularReferences 控制；原型没有提前暴露，因此原型循环依赖无法用同一机制解决。

doCreateBean 的异常包装也有细节：populateBean/initializeBean 抛出的 Throwable，如果是 BeanCreationException 且 beanName 匹配，直接重抛；否则统一包成 BeanCreationException(resource, beanName, message, cause)；registerDisposableBeanIfNecessary 因销毁签名不合法抛 BeanDefinitionValidationException 时，会变成 BeanCreationException("Invalid destruction signature"...)；createBean 对 resolveBeforeInstantiation 的失败统一包装成 BeanCreationException("BeanPostProcessor before instantiation of bean failed")。这些包装层级会决定你在日志顶层看到的 message 与 cause 链，排障时要顺着 cause 往下看。

把生命周期放回启动流程：AbstractApplicationContext.refresh 的 finishBeanFactoryInitialization 会 freezeConfiguration 后调 preInstantiateSingletons，对每个非懒 singleton 调 getBean(beanName)，于是每个 Bean 都从上面的 doGetBean 进入；如果创建失败，当前 Bean 的提前暴露引用会被 destroySingleton 清掉，已经创建成功的其他单例会在 refresh 失败的 destroyBeans 中整体销毁。SmartInitializingSingleton.afterSingletonsInstantiated 要等所有单例都创建完毕才触发，因此它适合做“等所有依赖都就绪”的收尾逻辑。dependsOn 还会影响销毁顺序：registerDependentBean(dep, beanName) 记录“beanName 依赖 dep”，销毁时依赖方先销毁，被依赖方后销毁。

在进入下一章前，可以用下图把整条链路串起来：输入是“容器里已有定义”，输出是“初始化完成、可 getBean 的单例”。图中的分支分别是“beforeInstantiation 短路”“属性填充短路”“初始化链短路”和“原型/单例的销毁注册差异”，后文会逐一解释。

![图 2 · Bean 从 getBean 到销毁注册的端到端生命周期](02-Bean生命周期-figs/fig2-lifecycle-flow.png)

## 二、实例化：supplier、factory-method、构造器与 BeanWrapper

createBeanInstance 的选择顺序决定了“对象由谁、用什么方式 new 出来”。它先 resolveBeanClass，如果类不是 public 且 nonPublicAccessAllowed=false 就抛异常；接着按以下优先级选择：若 args == null 且定义带有 instanceSupplier，走 obtainFromSupplier，supplier 返回 null 时用 NullBean 占位；否则若定义有 factoryMethodName，走 instantiateUsingFactoryMethod，这正是 XML factory-method 与 @Bean 方法的路径，ConstructorResolver 会区分静态工厂方法与实例工厂方法：静态方法直接反射配置类 Class 调用，实例方法先解析 factoryBeanName 指向的工厂 Bean，再从容器取工厂对象；若 args == null 且 mbd.resolvedConstructorOrFactoryMethod 已缓存，则按 constructorArgumentsResolved 直接复用上次的“构造器/工厂方法 + 参数”决策，跳过再次筛选；否则调用 determineConstructorsFromBeanPostProcessors（@Autowired 构造器候选就是这里来的），如果候选非空、或 autowireMode 是 AUTOWIRE_CONSTRUCTOR、或定义有构造参数、或调用方传了 args，就走 autowireConstructor；若定义了 preferred constructors（如 Kotlin 主构造器），也走 autowireConstructor；最后才用无参构造器的 instantiateBean。

```java
protected BeanWrapper createBeanInstance(String beanName, RootBeanDefinition mbd, @Nullable Object[] args) {
    Class<?> beanClass = resolveBeanClass(mbd, beanName);
    if (beanClass != null && !Modifier.isPublic(beanClass.getModifiers()) && !mbd.isNonPublicAccessAllowed()) {
        throw new BeanCreationException(mbd.getResourceDescription(), beanName,
                "Bean class isn't public, and non-public access not allowed: " + beanClass.getName());
    }

    if (args == null) {
        Supplier<?> instanceSupplier = mbd.getInstanceSupplier();
        if (instanceSupplier != null) {
            return obtainFromSupplier(instanceSupplier, beanName, mbd);
        }
    }

    if (mbd.getFactoryMethodName() != null) {
        return instantiateUsingFactoryMethod(beanName, mbd, args);
    }

    boolean resolved = false;
    boolean autowireNecessary = false;
    if (args == null) {
        synchronized (mbd.constructorArgumentLock) {
            if (mbd.resolvedConstructorOrFactoryMethod != null) {
                resolved = true;
                autowireNecessary = mbd.constructorArgumentsResolved;
            }
        }
    }
    if (resolved) {
        if (autowireNecessary) {
            return autowireConstructor(beanName, mbd, null, null);
        }
        else {
            return instantiateBean(beanName, mbd);
        }
    }

    Constructor<?>[] ctors = determineConstructorsFromBeanPostProcessors(beanClass, beanName);
    if (ctors != null || mbd.getResolvedAutowireMode() == AUTOWIRE_CONSTRUCTOR ||
            mbd.hasConstructorArgumentValues() || !ObjectUtils.isEmpty(args)) {
        return autowireConstructor(beanName, mbd, ctors, args);
    }

    ctors = mbd.getPreferredConstructors();
    if (ctors != null) {
        return autowireConstructor(beanName, mbd, ctors, null);
    }
    return instantiateBean(beanName, mbd);
}
```

instantiateBean 本身很短：调用 getInstantiationStrategy().instantiate(mbd, beanName, this) 得到实例，再包成 BeanWrapperImpl 并 initBeanWrapper（注册 ConversionService 与 PropertyEditor）。默认策略是 CglibSubclassingInstantiationStrategy，普通 Bean 走父类 SimpleInstantiationStrategy 的反射构造器，只有存在 lookup-method/replace-method 或需要 CGLIB 增强的场景才生成子类。这里要了解三个边界：abstract 定义在 checkMergedBeanDefinition（创建前）就会抛 BeanIsAbstractException，不会走到反射；record 没有默认构造器，必须有参数化构造器或 supplier/工厂方法；构造器解析对 nonPublicAccessAllowed（默认 true）与 lenientConstructorResolution（默认 true）敏感，后者允许在多个近似匹配中按参数差异权重选一个，否则可能抛 Ambiguous constructor matches。

以 @Configuration class AppConfig { @Bean UserService userService(UserDao dao) { return new UserService(dao); } } 为例，创建 userService 时定义里的 factoryBeanName=appConfig、factoryMethodName=userService，createBeanInstance 会走 instantiateUsingFactoryMethod。ConstructorResolver 先从容器取 appConfig（full 模式下它是被 CGLIB 增强的配置类 Bean），再反射调用 userService(dao)；参数 dao 在 ConstructorResolver 的参数解析里通过 resolveAutowiredArgument 解析，最终注入工厂方法参数。若 @Bean 是 static 方法，factoryBeanName 为空、beanClass 指向配置类，不需要配置类实例；若工厂方法带 `@Qualifier/@Lazy/@Value`，它们都在参数解析阶段生效（SP3 展开）。工厂方法返回的对象随后仍会进入 populateBean、initializeBean 与销毁注册，所以“@Bean 返回的对象不经过容器生命周期”是错的；不经过容器的是 @Bean 方法体里 new 出来的辅助对象。

构造器解析还会缓存“上次选中的构造器/工厂方法”。mbd.resolvedConstructorOrFactoryMethod 与 constructorArgumentsResolved 在 constructorArgumentLock 下读写：对于每次 getBean 传入不同 args、或合并定义发生变化（如动态 Class 复制）的情况，缓存不能被误用。Spring 6.2 中 6.2 版本的构造器解析仍保留 preparedConstructorArguments 与 resolvedConstructorArguments 两种缓存形态，前者保存尚未解析的 DependencyDescriptor，后者保存已解析参数；对于原型 Bean，每次创建会重新跑参数解析。这个缓存机制解释了为什么原型 Bean 的构造器参数注入不会因为“上次注入过”而跳过重新解析。

## 三、属性填充：populateBean 的三次后置处理与依赖解析

populateBean 发生在实例化之后、初始化之前。它先做空值保护：如果 bw == null，定义有 propertyValues 就抛 Cannot apply property values to null instance，没有就跳过（NullBean 的常见路径）；如果实例是 record，有 propertyValues 就抛 Cannot apply property values to a record，没有也跳过核心属性填充——record 只有构造器注入，没有 setter。之后的步骤有固定顺序：非 synthetic 的 Bean 先执行 InstantiationAwareBeanPostProcessor.postProcessAfterInstantiation，任一返回 false 就立刻 return，跳过整个属性填充；再按 AUTOWIRE_BY_NAME/AUTOWIRE_BY_TYPE 做传统自动装配（autowireByName 只补没有显式值的读写属性，autowireByType 为每个属性构造 DependencyDescriptor 并调用依赖解析，同时登记依赖关系）；随后执行 postProcessProperties 链，当前一个处理器返回的 PropertyValues 非 null 就传给下一个，任一返回 null 则立即 return，跳过剩余的 postProcessProperties 与 applyPropertyValues；需要 dependencyCheck 时检查未满足属性；最后 applyPropertyValues 通过 BeanDefinitionValueResolver 解析 ref、内部 Bean、集合、SpEL 与类型转换，再调用 BeanWrapper.setPropertyValues 写入。

```java
protected void populateBean(String beanName, RootBeanDefinition mbd, @Nullable BeanWrapper bw) {
    if (bw == null) {
        if (mbd.hasPropertyValues()) {
            throw new BeanCreationException(mbd.getResourceDescription(), beanName,
                    "Cannot apply property values to null instance");
        }
        else {
            return;
        }
    }

    if (bw.getWrappedClass().isRecord()) {
        if (mbd.hasPropertyValues()) {
            throw new BeanCreationException(mbd.getResourceDescription(), beanName,
                    "Cannot apply property values to a record");
        }
        else {
            return;
        }
    }

    if (!mbd.isSynthetic() && hasInstantiationAwareBeanPostProcessors()) {
        for (InstantiationAwareBeanPostProcessor bp : getBeanPostProcessorCache().instantiationAware) {
            if (!bp.postProcessAfterInstantiation(bw.getWrappedInstance(), beanName)) {
                return;
            }
        }
    }

    PropertyValues pvs = (mbd.hasPropertyValues() ? mbd.getPropertyValues() : null);
    int resolvedAutowireMode = mbd.getResolvedAutowireMode();
    if (resolvedAutowireMode == AUTOWIRE_BY_NAME || resolvedAutowireMode == AUTOWIRE_BY_TYPE) {
        MutablePropertyValues newPvs = new MutablePropertyValues(pvs);
        if (resolvedAutowireMode == AUTOWIRE_BY_NAME) {
            autowireByName(beanName, mbd, bw, newPvs);
        }
        if (resolvedAutowireMode == AUTOWIRE_BY_TYPE) {
            autowireByType(beanName, mbd, bw, newPvs);
        }
        pvs = newPvs;
    }

    if (hasInstantiationAwareBeanPostProcessors()) {
        if (pvs == null) {
            pvs = mbd.getPropertyValues();
        }
        for (InstantiationAwareBeanPostProcessor bp : getBeanPostProcessorCache().instantiationAware) {
            PropertyValues pvsToUse = bp.postProcessProperties(pvs, bw.getWrappedInstance(), beanName);
            if (pvsToUse == null) {
                return;
            }
            pvs = pvsToUse;
        }
    }

    // ... dependencyCheck 省略：needsDepCheck 时 checkDependencies(...)
    if (pvs != null) {
        applyPropertyValues(beanName, mbd, bw, pvs);
    }
}
```

这里要区分三类“注入”的来源和发生时机。第一类是 XML &lt;property&gt;/@Bean 返回值写入的定义属性：它们先进入 MutablePropertyValues，到 applyPropertyValues 才解析。第二类是 XML autowire="byName&#124;byType"：它们在 populateBean 内部通过 autowireByName/autowireByType 解析，比 @Autowired 早，但仍早于 applyPropertyValues 对显式属性的写入；两者可能互相影响，显式属性值优先于按名/按类型补入的值。第三类是 @Autowired/@Value/@Resource：AutowiredAnnotationBeanPostProcessor 与 CommonAnnotationBeanPostProcessor 的 postProcessProperties 在 applyPropertyValues 之前执行，直接把值写入字段或调用方法；@Autowired 构造器注入则在更早的 createBeanInstance 阶段完成。一个 Bean 可以同时有构造器注入（不可变依赖）与字段注入（可选依赖），理解这个分层才能解释“为什么字段注入发生在 @PostConstruct 之前”。

applyPropertyValues 的顺序细节也值得知道。BeanDefinitionValueResolver 对 RuntimeBeanReference 调 getBean 解析目标（可能触发 early reference，属于循环依赖路径，SP4 展开）；对 InnerBeanDefinition 创建一个内部 Bean 定义并递归 createBean，内部 Bean 不进入定义表、不单独暴露为可 getBean 的名称，但它的销毁与依赖关系会随外层或 dependsOn 管理；对 ManagedList/ManagedMap/ManagedSet/ManagedArray 递归解析每个元素；对字符串则通过 TypeConverter 做类型转换。`MutablePropertyValues.isConverted()` 为 true 时会跳过重复转换再写入，这是一种性能优化。任何 setter 不存在、属性只读、类型转换失败都会以 BeanCreationException 暴露，并保留 property 路径与目标类型。

一个 XML 属性填充例子：&lt;bean id="userService" class="demo.UserService"&gt;&lt;property name="userDao" ref="userDao"/&gt;&lt;property name="timeout" value="3000"/&gt;&lt;/bean&gt; 在 populateBean 中拿到 userDao（RuntimeBeanReference）与 timeout（字符串），applyPropertyValues 解析 ref 得到 getBean("userDao")，把 "3000" 通过 BeanWrapper/ConversionService 转成 int 后调用 setter。autowire="byType" 的实现会对每个未显式配置的非简单属性构造 DependencyDescriptor，如果同一类型有多个候选，会受 primary、autowireCandidate、@Qualifier 规则影响（SP3）。如果某个 InstantiationAwareBeanPostProcessor.postProcessProperties 返回 null，populateBean 会直接 return，不会执行后续处理器，也不会 applyPropertyValues——自定义注入处理器要特别小心这个返回值语义。

## 四、初始化：Aware、BPP before、afterPropertiesSet、initMethod、BPP after

initializeBean 是“属性填充后、Bean 可用前”的收口阶段。它先 invokeAwareMethods 处理三个最基础的 Aware：BeanNameAware、BeanClassLoaderAware、BeanFactoryAware；其余 ApplicationContextAware、EnvironmentAware、ResourceLoaderAware、ApplicationEventPublisherAware、MessageSourceAware、ApplicationStartupAware、EmbeddedValueResolverAware 由 ApplicationContextAwareProcessor 这个 BPP 在 before 阶段处理（SP1 的 prepareBeanFactory 已经注册了它）。然后，如果 Bean 不是 synthetic，执行 applyBeanPostProcessorsBeforeInitialization：按注册顺序遍历 BPP，每个 postProcessBeforeInitialization 返回当前对象，若返回 null 就终止链并返回上一个非 null 结果；CommonAnnotationBeanPostProcessor 在这一步调用 @PostConstruct。接着 invokeInitMethods：若 Bean 实现 InitializingBean 且 afterPropertiesSet 没有被外部管理，就调用它；然后遍历 mbd.getInitMethodNames()，跳过空值、跳过与 afterPropertiesSet 同名的方法、跳过已被外部管理的方法，调用自定义 init 方法。最后，如果非 synthetic，执行 applyBeanPostProcessorsAfterInitialization，AOP 自动代理通常在这里生成代理，返回的可能是包装后的对象；某次返回 null 同样会终止并保留上一个结果。

```java
protected Object initializeBean(String beanName, Object bean, @Nullable RootBeanDefinition mbd) {
    invokeAwareMethods(beanName, bean);

    Object wrappedBean = bean;
    if (mbd == null || !mbd.isSynthetic()) {
        wrappedBean = applyBeanPostProcessorsBeforeInitialization(wrappedBean, beanName);
    }

    try {
        invokeInitMethods(beanName, wrappedBean, mbd);
    }
    catch (Throwable ex) {
        throw new BeanCreationException(
                (mbd != null ? mbd.getResourceDescription() : null), beanName, ex.getMessage(), ex);
    }
    if (mbd == null || !mbd.isSynthetic()) {
        wrappedBean = applyBeanPostProcessorsAfterInitialization(wrappedBean, beanName);
    }
    return wrappedBean;
}
```

invokeInitMethods 里有 6.2 的重要细节：initMethodNames 是数组，源起 @Bean(initMethod) 与 XML init-method 的合并；mbd.hasAnyExternallyManagedInitMethod("afterPropertiesSet") 用于避免同一个初始化动作被 @PostConstruct 与 InitializingBean 执行两次——@PostConstruct 的处理器会在 postProcessMergedBeanDefinition 阶段把对应方法登记为外部管理，invokeInitMethods 看到同名方法时跳过；自定义 init 方法找不到时，若 enforceInitMethod 为 true 抛 BeanDefinitionValidationException("Could not find an init method named '...' on bean with name '...'")，为 false（例如 XML default-init-method 继承场景）则静默忽略；方法调用捕获 InvocationTargetException 时解包出业务异常，再被 initializeBean 包成 BeanCreationException；当前实现只支持无参 init 方法。nonPublicAccessAllowed 默认 true，允许调用非 public 方法，但方法名与签名必须匹配。

一个完整的初始化顺序例子：class Demo implements BeanNameAware, BeanFactoryAware, InitializingBean, DisposableBean { @PostConstruct void post(){} @PreDestroy void pre(){} public void afterPropertiesSet(){} }，同时用 XML init-method="customInit" 或 @Bean(initMethod="customInit") 指定自定义初始化，实际顺序是：BeanNameAware.setBeanName→BeanFactoryAware.setBeanFactory（invokeAwareMethods）→ApplicationContextAwareProcessor 处理其它 Aware（若有）→CommonAnnotationBeanPostProcessor.postProcessBeforeInitialization 调 @PostConstruct→InitializingBean.afterPropertiesSet→customInit→applyBeanPostProcessorsAfterInitialization（AOP 代理）→运行期使用→关闭时 CommonAnnotationBeanPostProcessor.postProcessBeforeDestruction 调 @PreDestroy→DisposableBean.destroy（未被外部管理时）→AutoCloseable.close 或自定义 destroy 方法。这里有两个常见误解：@PostConstruct 依赖 CommonAnnotationBeanPostProcessor，Spring 6 只识别 `jakarta.annotation.PostConstruct/PreDestroy`，不引 Jakarta Annotations 或仍用 javax 注解不会执行；init-method/destroy-method 是定义属性，不依赖注解，但方法必须无参且名字精确匹配。

BeanPostProcessor 是这条链上最关键的扩展点，理解它的接口谱系很重要。BeanPostProcessor 的默认 before/after 都返回 Bean 自身，实现可以返回包装对象，也可以返回 null 短路。InstantiationAwareBeanPostProcessor 多了三个时机：postProcessBeforeInstantiation（实例化前返回代理即可短路整个 doCreateBean）、postProcessAfterInstantiation（属性填充前返回 false 可跳过填充）、postProcessProperties（返回 null 跳过属性应用）。SmartInstantiationAwareBeanPostProcessor 增加 determineCandidateConstructors、getEarlyBeanReference、predictBeanType，构造器注入候选与提前引用都靠它。MergedBeanDefinitionPostProcessor.postProcessMergedBeanDefinition 在实例化后、属性填充前修改定义或缓存注入点。DestructionAwareBeanPostProcessor.postProcessBeforeDestruction 在销毁前执行，而且 requiresDestruction 判断时它会作为一个独立条件：即使 Bean 没有 DisposableBean、没有推断出 destroy 方法，只要有适用的 DestructionAware BPP，也会注册销毁适配器。这些接口的返回值就是生命周期的开关，写自定义 BPP 时最先要想清楚的是“返回 null/false 会阻断哪条链”。

程序化注册与自动检测的 BPP 还有排序差异：由 ApplicationContext 自动检测到的 BPP 会按 PriorityOrdered、Ordered 排序；直接 beanFactory.addBeanPostProcessor 添加的按注册顺序应用，不走排序接口；@Order 注解对 BPP 不生效，要排序必须实现 PriorityOrdered/Ordered。这解释了为什么有时“加了 @Order 却没有按预期顺序执行”，以及为什么 registerBeanPostProcessors 阶段和 addBeanPostProcessor 阶段的顺序规则不同。

## 五、销毁：DisposableBeanAdapter、推断 close/shutdown 与销毁顺序

doCreateBean 末尾的 registerDisposableBeanIfNecessary 只在“不是 prototype 且 requiresDestruction 为 true”时注册。“需要销毁”的条件有三类：Bean 是 DisposableBean；或 inferDestroyMethodsIfNecessary 返回了 destroy 方法；或存在适用于该 Bean 的 DestructionAwareBeanPostProcessor。单例注册为 DisposableBeanAdapter 并放入 DefaultSingletonBeanRegistry.disposableBeans（LinkedHashMap，保留注册顺序）；自定义 scope 调 scope.registerDestructionCallback；prototype 不注册，容器关闭时不会自动销毁。如果 prototype 持有连接、线程池等资源，必须在业务代码里手动 destroyBean 或自己管理；@PreDestroy 对 prototype 也不会自动触发（除非手动销毁）。

销毁适配器的推断逻辑是 6.2 里容易被忽略但很实用的一段。@Bean 的 destroyMethod 默认值不是空，而是 AbstractBeanDefinition.INFER_METHOD（字符串 "(inferred)"）；XML destroy-method="(inferred)" 等价。推断条件是：destroyMethod 为 INFER，或者为 null 且 Bean 是 AutoCloseable/ExecutorService；但若 Bean 实现了 DisposableBean，则不做推断（DisposableBean.destroy 已经够用）。推断优先级是：ExecutorService 优先 shutdown；但若该类的 close() 不是 ExecutorService 自带的默认实现（即子类自己实现了 close），改用 close，以避免 JDK 19+ 的 AutoCloseable.close() 默认实现无限等待任务终止的问题；AutoCloseable 直接 close；否则先找 public 无参 close，再找 shutdown；都找不到就记为空串（无销毁方法）。destroyMethod="" 显式禁用推断。

```java
static String[] inferDestroyMethodsIfNecessary(Class<?> target, RootBeanDefinition beanDefinition) {
    String[] destroyMethodNames = beanDefinition.getDestroyMethodNames();
    if (destroyMethodNames != null && destroyMethodNames.length > 1) {
        return destroyMethodNames;
    }

    String destroyMethodName = beanDefinition.resolvedDestroyMethodName;
    if (destroyMethodName == null) {
        destroyMethodName = beanDefinition.getDestroyMethodName();
        boolean autoCloseable = AutoCloseable.class.isAssignableFrom(target);
        boolean executorService = ExecutorService.class.isAssignableFrom(target);
        if (AbstractBeanDefinition.INFER_METHOD.equals(destroyMethodName) ||
                (destroyMethodName == null && (autoCloseable || executorService))) {
            destroyMethodName = null;
            if (!(DisposableBean.class.isAssignableFrom(target))) {
                if (executorService) {
                    destroyMethodName = SHUTDOWN_METHOD_NAME;
                    try {
                        if (target.getMethod(CLOSE_METHOD_NAME).getDeclaringClass() != ExecutorService.class) {
                            destroyMethodName = CLOSE_METHOD_NAME;
                        }
                    }
                    catch (NoSuchMethodException ex) {
                        // 保持 shutdown()
                    }
                }
                else if (autoCloseable) {
                    destroyMethodName = CLOSE_METHOD_NAME;
                }
                else {
                    // 先查 public close()，再查 public shutdown()
                }
            }
        }
    }
    return (destroyMethodName != null ? new String[] {destroyMethodName} : null);
}
```

销毁方法本身的解析在 DisposableBeanAdapter 构造器里完成：构造时先决定 invokeDisposableBean（Bean 实现 DisposableBean 且 destroy 没有被外部管理），再得到 destroyMethodNames；如果名字与 DisposableBean.destroy 重复、或已被外部管理，则不重复调用；若 Bean 是 AutoCloseable 且第一个 destroy 方法名是 close，则设置 invokeAutoCloseable，销毁时直接调 close()；否则逐个 determineDestroyMethod 查找方法，要求无参或只有一个 boolean 参数（传 true），参数多于一个或单参不是 boolean 会抛 BeanDefinitionValidationException；找不到时按 enforceDestroyMethod 抛异常或忽略。`@Bean(initMethod=...)` 与 @Bean(destroyMethod=...) 的属性由 SP1 的 ConfigurationClassBeanDefinitionReader 写入定义，不是运行时注解扫描来的。

销毁执行顺序是：DestructionAwareBeanPostProcessor.postProcessBeforeDestruction（@PreDestroy 在这里）→DisposableBean.destroy→AutoCloseable.close（若 invokeAutoCloseable）或逐个自定义销毁方法。postProcessBeforeDestruction 抛出的异常会向上抛；DisposableBean.destroy、AutoCloseable.close、自定义 destroy 方法抛出的异常会被 catch 并只记 warn（日志级别是 warn，debug 时带堆栈），然后继续执行后续销毁方法。自定义销毁方法若返回 Future，会 get() 等待完成；若返回 reactive 类型且 classpath 有 reactive-streams，会通过 ReactiveDestroyMethodHandler.await 等待；异常解包 InvocationTargetException/ExecutionException 后记录。这个“失败继续”的策略保证一个 Bean 的清理异常不会阻止其他 Bean 释放资源，但也意味着业务不应依赖销毁异常向上传播。

销毁顺序由 DefaultSingletonBeanRegistry 控制。disposableBeans 是 LinkedHashMap，destroySingletons 先把 singletonsCurrentlyInDestruction 置 true，再取 key 快照并**倒序**遍历调用 destroySingleton；destroySingleton 会先递归销毁依赖它的 Bean（dependentBeanMap 中记录的依赖方），再销毁自身。因此后注册的单例先销毁，依赖方先于被依赖方销毁；常见现象是 Controller/Service 先销毁，DataSource/连接池最后销毁。destroySingletons 还会清空 containedBeanMap、dependentBeanMap、dependenciesForBeanMap 与单例缓存。容器关闭（context.close()）或 refresh 失败（destroyBeans）触发 destroySingletons；JVM 退出默认不会自动调用 close，需要 context.registerShutdownHook()，Spring Boot 默认会注册。destroyBean(beanName, bean)、destroyScopedBean 这类方法用于手动销毁 prototype 或自定义 scope 中的对象。

这里必须区分三个容易混淆的对象：singletonObjects 存最终成品单例；singletonFactories 存 ObjectFactory（三级缓存，SP4 展开）；earlySingletonObjects 存已提前暴露的早期引用；而 disposableBeans 存的是销毁适配器，只在需要销毁时存在。@PreDestroy 不属于 DisposableBean 接口，它由 DestructionAwareBeanPostProcessor 调用；@Bean(destroyMethod) 的默认推断只针对容器管理的 singleton 或注册了 destruction callback 的自定义 scope。FactoryBean 的销毁由工厂 Bean 自己负责，产品不是独立 Bean，不会被注册成单独的销毁对象。

## 六、FactoryBean、短路与 BPP 的边界

AbstractBeanFactory.getObjectForBeanInstance 处理 FactoryBean 的本体/产品分流。若调用方名字以 &amp; 开头（BeanFactoryUtils.isFactoryDereference）：实例是 NullBean 直接返回；不是 FactoryBean 就抛 BeanIsNotAFactoryException；是 FactoryBean 则标记 `mbd.isFactoryBean=true` 并返回工厂对象本体。若名字不带 &amp; 且实例不是 FactoryBean，直接返回实例；若是 FactoryBean，先尝试从 factoryBeanObjectCache 取产品，未命中则 getObjectFromFactoryBean(factoryBean, beanName, !synthetic)。后者对 singleton 产品（factory.isSingleton() &amp;&amp; containsSingleton(beanName)）在 singletonLock 并 synchronized(factory) 下双检缓存，调用 factory.getObject()；如果需要后处理，会调用 postProcessObjectFromFactoryBean，AbstractAutowireCapableBeanFactory 默认实现是 applyBeanPostProcessorsAfterInitialization。也就是说 FactoryBean 的产品同样会被 AOP 代理/BPP 包装，但产品不是独立定义、没有自己的销毁注册；FactoryBean 实例本身正常走创建、初始化与销毁注册，产品的生命周期由工厂负责。

FactoryBean 的典型用法如 MyBatis 的 SqlSessionFactoryBean、MapperFactoryBean：容器创建并初始化工厂对象，getBean("sqlSessionFactory") 拿到的是 getObject() 返回的产品，getBean("&amp;sqlSessionFactory") 拿到工厂本体。FactoryBean 默认 isSingleton() 为 true，产品缓存要避免重复构造；若工厂的 getObject() 里抛 FactoryBeanNotInitializedException，会被包成 BeanCreationException；若 getObjectType() 返回 null，提前类型匹配可能无法完成（除非提供 OBJECT_TYPE_ATTRIBUTE 或泛型信息）；FactoryBean 本身可以是 prototype，此时产品是否缓存取决于 isSingleton() 与缓存条件。需要特别注意的是，@Bean 方法返回一个 FactoryBean 时，按名字取到的是产品，要拿本体必须加 &amp;；而 @Bean 方法返回普通对象时，该对象走正常生命周期，不涉及 &amp;。

InstantiationAwareBeanPostProcessor.postProcessBeforeInstantiation 的短路行为是另一处边界。它返回非 null 时，createBean 直接把该对象当作最终 Bean 返回：不会再 createBeanInstance，所以不经过构造器/工厂方法；不会 populateBean，所以不注入属性；不会执行 Aware、afterPropertiesSet、initMethod；不会 registerDisposableBeanIfNecessary，所以也不会进入销毁注册。但 createBean 会对其执行 applyBeanPostProcessorsAfterInitialization（这一点与正常路径先在 initializeBean 里 before、after 都跑不同）；BPP 的 javadoc 也明确说明该单独回调会在短路时执行。这通常用于 AOP 生成代理、Mockito Mock、特殊作用域的替身等“根本不需要真实实例”的场景；代价是短路对象无法依赖 @PostConstruct 或 DisposableBean，资源释放要由短路提供者自己负责。postProcessBeforeInstantiation 抛出异常会被包成 BeanCreationException("BeanPostProcessor before instantiation of bean failed")。

BeanPostProcessor 的三个“null/false”语义在排障时最常被混淆，单独列出：

| 回调 | 返回语义 | 结果 |
|---|---|---|
| postProcessBeforeInstantiation | 非 null | 短路整个 doCreateBean，只再跑 afterInitialization |
| postProcessAfterInstantiation | false | 跳过本次 Bean 的全部属性填充 |
| postProcessProperties | null | 立即结束本次属性填充，后续处理器与 applyPropertyValues 都不执行 |
| postProcessBeforeInitialization | null | 停止 before 链，返回上一个非 null 结果 |
| postProcessAfterInitialization | null | 停止 after 链，返回上一个非 null 结果 |

下图把“状态推进”与“短路/失败边界”放在一起。左边的状态是单例从创建中到已初始化的流转，右边的决策点是各 BPP 回调的返回值与异常出口，二者共同解释了“为什么一个 Bean 看似被创建了却没有走完整生命周期”。

![图 3 · Bean 生命周期状态变迁、短路与销毁边界](02-Bean生命周期-figs/fig3-lifecycle-boundary.png)

异常与回滚还有几条边界。doCreateBean 中 populateBean/initializeBean 抛出的异常最终都会变成 BeanCreationException，getSingleton(beanName, ObjectFactory) 的 lambda 捕获 BeansException 后 destroySingleton 清掉半成品；但如果是 Error 或其他非 BeansException，不会进入这个 catch（虽然 doCreateBean 会包装，但 lambda 的 catch 只覆盖 BeansException）。原型创建失败不会进入销毁注册，因为没有注册过；但原型提前暴露的 prototypesCurrentlyInCreation 会在 afterPrototypeCreation 中清理。@Bean 方法的工厂方法失败会由 ConstructorResolver 包成 BeanCreationException("Factory method '...' threw exception")；配置类增强失败是 BeanDefinitionStoreException（在 SP1 阶段）；@PostConstruct 失败则包在 initializeBean 的 BeanCreationException 里。定位时先看异常的最内层 cause，再看 beanName 指向的是目标 Bean 还是工厂 Bean。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **@Bean/定义默认**：@Bean(initMethod="") 默认不设 init 方法，@Bean(destroyMethod=AbstractBeanDefinition.INFER_METHOD)（字符串 "(inferred)"），autowireCandidate=true、defaultCandidate=true、bootstrap=Bean.Bootstrap.DEFAULT（只有 BACKGROUND 才 backgroundInit=true）；AbstractBeanDefinition 默认 enforceInitMethod=true、enforceDestroyMethod=true、nonPublicAccessAllowed=true、lenientConstructorResolution=true、synthetic=false；initMethodNames/destroyMethodNames 默认 null（6.2 数组化，但 getInitMethodName() 仍保留取首个的兼容语义）；INFER_METHOD 也用于 XML &lt;beans default-destroy-method&gt;。
- **入口/缓存**：doGetBean：transformedBeanName（去 &amp;、解别名）→getSingleton(beanName) 命中且 args==null 返回→原型重入检查→parent 委托→markBeanAsCreated→getMergedLocalBeanDefinition→dependsOn（循环检测 + registerDependentBean）→singleton getSingleton(beanName,ObjectFactory)/prototype before/after/自定义 scope scope.get；DefaultSingletonBeanRegistry：singletonObjects、singletonFactories、earlySingletonObjects、registeredSingletons、singletonsCurrentlyInCreation、inCreationCheckExclusions、disposableBeans（LinkedHashMap）、dependentBeanMap、containedBeanMap；getSingleton(beanName,ObjectFactory) 在 singletonLock 下双检，创建前后 before/afterSingletonCreation，工厂失败则清理半成品；destroySingletons 先置销毁标志，倒序遍历 disposableBeans，清依赖表与缓存。6.2 的 singletonLock 有更细的线程归属/lenient creation 逻辑（SP4 展开）。
- **createBean/doCreateBean**：createBean：resolveBeanClass→若 resolvedClass != null &amp;&amp; !mbd.hasBeanClass() 克隆 RootBeanDefinition 设 Class + prepareMethodOverrides→resolveBeforeInstantiation（postProcessBeforeInstantiation 非 null 则只 applyBeanPostProcessorsAfterInitialization 后返回，异常包 BeanCreationException("BeanPostProcessor before instantiation of bean failed")）→doCreateBean；doCreateBean：createBeanInstance→applyMergedBeanDefinitionPostProcessors（看 mbd.postProcessed，加锁）→earlySingletonExposure = mbd.isSingleton() &amp;&amp; allowCircularReferences &amp;&amp; isSingletonCurrentlyInCreation(beanName)→populateBean→initializeBean→early reference 核对→registerDisposableBeanIfNecessary。
- **实例化**：createBeanInstance：supplier（args==null 且非空）→factoryMethod（instantiateUsingFactoryMethod）→缓存的 resolvedConstructorOrFactoryMethod/constructorArgumentsResolved→determineConstructorsFromBeanPostProcessors 且（候选非空/autowireMode CONSTRUCTOR/constructorArgumentValues/args）→autowireConstructor；preferredConstructors 也走 autowire；否则 instantiateBean（InstantiationStrategy.instantiate + BeanWrapperImpl + initBeanWrapper）。默认 CglibSubclassingInstantiationStrategy，普通 Bean 反射构造器，lookup-method/replace-method 才 CGLIB 子类；public 限制由 nonPublicAccessAllowed 控制；abstract 定义在 checkMergedBeanDefinition 抛 BeanIsAbstractException；record 需参数化构造器/supplier/工厂方法。
- **populateBean**：null/record 保护；postProcessAfterInstantiation（非 synthetic 且存在 IABPP）false 立即 return；AUTOWIRE_BY_NAME/BY_TYPE 补属性；postProcessProperties 返回 null 立即 return；dependencyCheck；applyPropertyValues（BeanDefinitionValueResolver 解析 ref/inner bean/SpEL/类型转换）；@Autowired/@Value/@Resource 在 postProcessProperties 注入（SP3），构造器注入在实例化阶段（SP3）。
- **initializeBean**：invokeAwareMethods（BeanNameAware/BeanClassLoaderAware/BeanFactoryAware）→applyBeanPostProcessorsBeforeInitialization（非 synthetic，返回 null 停止并保留上一个；@PostConstruct 在此）→invokeInitMethods（afterPropertiesSet 若未外部管理→initMethodNames 逐个，跳过空/同 afterPropertiesSet/外部管理；找不到且 enforce=true 抛 Could not find an init method named...；InvocationTargetException 解包）→applyBeanPostProcessorsAfterInitialization（AOP 等，返回 null 停止）；mbd.isSynthetic() 跳过 before/after；nonPublicAccessAllowed 默认允许非 public。
- **销毁**：只有在 !prototype &amp;&amp; requiresDestruction 时注册；requiresDestruction = Bean 非 NullBean 且（DisposableBean 或 inferDestroyMethodsIfNecessary 非 null 或有适用的 DestructionAware BPP）；singleton→registerDisposableBean(DisposableBeanAdapter)，自定义 scope→scope.registerDestructionCallback，prototype 不注册。DisposableBeanAdapter：invokeDisposableBean = bean instanceof DisposableBean &amp;&amp; !hasAnyExternallyManagedDestroyMethod("destroy")；销毁顺序 DestructionAwareBPP（@PreDestroy，异常向上）→DisposableBean.destroy（异常 warn）→AutoCloseable.close 或 destroyMethods（每方法无参或单 boolean=true；返回 Future 会 get；reactive 有 reactive-streams 时 await；异常 warn 继续）；销毁方法找不到且 enforce=true 抛 Could not find a destroy method named ...，参数多于 1 或单参非 boolean 也抛 BeanDefinitionValidationException。
- **推断**：@Bean 默认 destroyMethod="(inferred)"；DisposableBean 跳过推断；ExecutorService→shutdown（若 close() 不是 ExecutorService 自带默认实现则用 close），AutoCloseable→close，否则 public close 再 public shutdown，都没有则空；destroyMethod="" 禁用推断。
- **FactoryBean**：getObjectForBeanInstance 处理 &amp;（非 FactoryBean 抛 BeanIsNotAFactoryException）、非 FactoryBean 直接返回、FactoryBean 取产品（singleton 产品在锁下双检 factoryBeanObjectCache，getObject() 后 postProcessObjectFromFactoryBean，默认 applyBeanPostProcessorsAfterInitialization）；FactoryBean 本身正常走创建、初始化、销毁注册；产品不是独立定义；FactoryBean 默认 isSingleton()=true。
- **顺序总表**：postProcessBeforeInstantiation（可短路）→createBeanInstance→MergedBeanDefinitionPostProcessor→earlySingletonExposure（条件）→populateBean（afterInstantiation→autowire→properties→apply）→initializeBean（Aware→before→afterPropertiesSet→initMethod→after）→early reference 核对→registerDisposableBeanIfNecessary→销毁时倒序 destroySingletons→DestructionAwareBPP→DisposableBean→AutoCloseable/自定义。

### 7.2 排障清单

- **BeanCreationException 定位**：先看 beanName、resourceDescription 与 cause 链；构造器/工厂方法失败是 BeanInstantiationException 或 ConstructorResolver 参数解析；UnsatisfiedDependencyException 来自 populateBean 的 autowire 或 @Autowired（SP3）；BeanCurrentlyInCreationException 可能是 prototype 重入、循环依赖、或 AOP 包装后仍有早期 raw 注入（SP4）；BeanDefinitionStoreException("Invalid destruction signature") 是销毁方法校验；Could not find an init/destroy method named ... 是方法名拼错或 enforce=true；Cannot apply property values to null instance/record 是 NullBean 配属性或 record 配 setter；BeanIsNotAFactoryException 是对非 FactoryBean 使用 &amp;。
- **初始化不执行/顺序不对/执行两次**：@PostConstruct 需要 CommonAnnotationBeanPostProcessor，Spring 6 用 jakarta.annotation，javax 注解不生效；InitializingBean.afterPropertiesSet 若被声明为外部管理（如同名 @PostConstruct/配置）会被跳过；@Bean(initMethod) 与 XML init-method 只认无参方法，找不到时 enforceInitMethod=true 会报错；@PostConstruct 早于 afterPropertiesSet 与自定义 init；ApplicationContextAware 等不在 invokeAwareMethods，而在 ApplicationContextAwareProcessor 的 before 阶段；若自定义 BPP 在 before 里返回 null，会提前终止链导致后续初始化不执行；BPP 自身在 refresh 的 registerBeanPostProcessors 阶段实例化，所以不要在 BPP 里依赖普通业务 Bean。
- **销毁不执行/执行两次/异常吞掉**：prototype 不自动销毁；@Bean 默认推断 destroy，但实现 DisposableBean 时跳过推断；destroyMethod="" 才禁用；推断只找 public 无参 close/shutdown；@PreDestroy 也需要 Jakarta 注解与 CommonAnnotationBeanPostProcessor；DisposableBean.destroy 与显式 destroyMethod="destroy" 不会重复执行；销毁异常默认只 warn；@PreDestroy 的 DestructionAware BPP 异常会向上；销毁顺序由 disposableBeans 逆序与 dependentBeanMap 决定；JVM 退出不会自动 close（需要 shutdown hook）。
- **FactoryBean 混淆**：getBean("x") 取产品，getBean("&amp;x") 取本体；非 FactoryBean 用 &amp; 抛 BeanIsNotAFactoryException；产品缓存由 FactoryBean.isSingleton() 与容器单例状态决定；产品也会被 afterInitialization 后处理（AOP 代理）；产品不单独注册销毁，由 FactoryBean 负责释放；getObjectType() 返回 null 会影响类型匹配；getBeanNamesForType 可能实例化 FactoryBean 以确定类型（allowEagerInit）。
- **BPP 顺序/短路/循环**：自动检测的 BPP 按 PriorityOrdered/Ordered 排序；程序化 addBeanPostProcessor 按注册顺序且忽略排序；@Order 不作用于 BPP；before/after 返回 null 终止当前链并返回上一个结果；postProcessAfterInstantiation=false 跳过属性；postProcessProperties=null 跳过属性应用；postProcessBeforeInstantiation 非 null 短路且不注册销毁；MergedBeanDefinitionPostProcessor 在实例化后、属性填充前；DestructionAwareBeanPostProcessor 会让没有销毁方法的 Bean 也注册销毁适配器。
- **@Bean/配置类与生命周期**：@Bean 方法经 factoryMethodName 走 instantiateUsingFactoryMethod；实例方法需配置类 Bean（full 由 ConfigurationClassEnhancer 增强，lite 普通调用），static 方法不需要；@Bean 方法抛异常包 BeanCreationException("Factory method '...' threw exception")；@Bean(initMethod/destroyMethod) 在 ConfigurationClassBeanDefinitionReader 写入定义；bootstrap=BACKGROUND 在 preInstantiateSingletons 可异步实例化；@Bean 返回 null 的情况要关注 NullBean 与注入语义；@Configuration 增强失败提示 proxyBeanMethods=false。
- **6.2 变化**：initMethodNames/destroyMethodNames 数组化（接口仍保留单值读取兼容）；DisposableBeanAdapter 支持 Future/reactive 销毁等待；@Bean 新增 bootstrap、autowireCandidate、defaultCandidate；AbstractBeanDefinition 新增 backgroundInit、defaultCandidate、fallback、instanceSupplier；singletonLock 引入更细的创建线程/lenient creation 处理（SP4）；启动指标用 StartupStep；@PostConstruct 只识别 Jakarta 注解；FactoryBean 产品类型属性 factoryBeanObjectType；别用 Spring 5 的 javax 或 XML 行为做假设。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| Bean 的完整生命周期顺序？ | doGetBean（缓存/合并定义/scope/依赖）→createBean（resolveBeanClass、postProcessBeforeInstantiation 可短路）→doCreateBean：createBeanInstance（supplier/工厂方法/autowireConstructor/instantiateBean）→MergedBeanDefinitionPostProcessor→提前暴露（条件）→populateBean（postProcessAfterInstantiation→autowire→postProcessProperties→applyPropertyValues）→initializeBean（Aware→BPP before→afterPropertiesSet→initMethod→BPP after）→early ref 核对→registerDisposableBeanIfNecessary；销毁：DestructionAwareBPP（@PreDestroy）→DisposableBean→AutoCloseable/自定义；prototype 不自动销毁。 |
| 实例化有哪几种方式？ | supplier（args==null 且 instanceSupplier 非空）→instantiateUsingFactoryMethod（@Bean/XML factory-method，静态/实例）→缓存的 resolvedConstructorOrFactoryMethod→determineConstructorsFromBeanPostProcessors + autowire 条件（候选/autowireMode=CONSTRUCTOR/constructorArgumentValues/args/preferredConstructors）→instantiateBean（InstantiationStrategy + BeanWrapper）；CGLIB 策略用于 lookup/replace method；构造器缓存锁 constructorArgumentLock；非 public 需 nonPublicAccessAllowed；abstract 定义抛 BeanIsAbstractException。 |
| populateBean 做了什么/三类注入区别？ | 非 synthetic 的 postProcessAfterInstantiation 返回 false 就跳过；XML autowire byName/byType 按属性补依赖并登记 dependent；postProcessProperties（@Autowired/@Value 由 AABPP，@Resource 由 CommonAnnotationBPP，返回 null 跳过）；dependencyCheck；applyPropertyValues（BeanDefinitionValueResolver 解析 ref/inner bean/转换后 BeanWrapper 写入）；构造器注入在实例化阶段，字段/方法注入在 postProcessProperties，XML property 在 applyPropertyValues。 |
| initializeBean 的 Aware/BPP/init 顺序？ | invokeAwareMethods 只处理 BeanNameAware/BeanClassLoaderAware/BeanFactoryAware；其它 Aware 由 ApplicationContextAwareProcessor（BPP before）等处理；before 链返回 null 停止并保留前一个结果（@PostConstruct 在此）；invokeInitMethods 先 afterPropertiesSet（外部管理则跳过）再 initMethodNames（跳过空/同名/外部管理，找不到且 enforce=true 抛 Could not find an init method...，InvocationTargetException 解包）；after 链执行 AOP 代理，返回 null 停止；synthetic 跳过 before/after；BPP 有 5 类接口分工；程序化注册的 BPP 不排序，@Order 无效。 |
| 销毁如何做/推断规则/顺序/异常？ | registerDisposableBeanIfNecessary 只在 !prototype &amp;&amp; requiresDestruction 时注册；singleton→DisposableBeanAdapter；自定义 scope→registerDestructionCallback；prototype 不注册（手动 destroyBean）；destroy()：DestructionAwareBPP（@PreDestroy）→DisposableBean.destroy（外部管理跳过）→AutoCloseable.close 或 destroyMethods（0 参或单 boolean=true；Future.get；reactive await），异常只 warn 继续；推断：默认 (inferred)，DisposableBean 跳过，ExecutorService→shutdown（子类自实现 close 则 close），AutoCloseable→close，否则 public close 再 shutdown；destroyMethod="" 关闭推断；destroySingletons 逆序并清依赖/缓存。 |
| FactoryBean 与短路/BPP 边界？ | getBean("x") 取产品，&amp;x 取本体；getObjectForBeanInstance 处理 &amp;/非 FactoryBean（BeanIsNotAFactoryException）；getObjectFromFactoryBean 在锁下双检 factoryBeanObjectCache，getObject() 后（非 synthetic）postProcessObjectFromFactoryBean→applyBeanPostProcessorsAfterInitialization，产品也被 AOP 包装；FactoryBean 本身走正常创建/初始化/销毁注册；postProcessBeforeInstantiation 非 null 短路 doCreateBean，不 populate/Aware/init/销毁注册，仅再 afterInitialization；before/after 返回 null 停止链并保留上一个结果；afterInstantiation=false 跳过 populate；properties=null 跳过 apply。 |
| 常见异常/坑/6.2 变化？ | Could not find an init/destroy method...=方法名错/enforce=true；Cannot apply property values to null instance/record=NullBean 或 record 配 setter；BeanCurrentlyInCreationException=prototype 重入/循环依赖/早期 raw 注入；BeanIsNotAFactoryException=对普通 bean 用 &amp;；BeanCreationException("BeanPostProcessor before instantiation of bean failed")=beforeInstantiation BPP 异常；Invalid destruction signature=销毁方法校验；prototype 不自动销毁；@PostConstruct 用 jakarta.annotation；@Bean 默认 destroyMethod inferred；6.2 数组化 init/destroy、`@Bean(bootstrap=BACKGROUND)`、Future/reactive 销毁等待、defaultCandidate/fallback；BPP 的 @Order 不生效。 |

## 八、写在最后

SP2 把 SP1 的“定义注册”推进到“对象创建与销毁”。AbstractBeanFactory.doGetBean 负责缓存、父容器、scope 与 dependsOn 的入口决策；AbstractAutowireCapableBeanFactory.createBean 用 postProcessBeforeInstantiation 提供短路代理入口；doCreateBean 用 createBeanInstance（supplier/工厂方法/构造器）→MergedBeanDefinitionPostProcessor→条件性提前暴露→populateBean（afterInstantiation/XML autowire/postProcessProperties/applyPropertyValues）→initializeBean（Aware→BPP before→afterPropertiesSet→initMethod→BPP after）→early ref 核对→registerDisposableBeanIfNecessary 串起完整生命周期；销毁由 DisposableBeanAdapter 统一处理 DestructionAwareBeanPostProcessor（@PreDestroy）、DisposableBean、AutoCloseable 与推断/显式 destroy 方法，单例按 disposableBeans 逆序销毁，prototype 需自行清理；FactoryBean 产品与本体通过 &amp; 与 getObjectFromFactoryBean 分离，产品仍会经过 afterInitialization 的 BPP。

下一篇 SP3 进入 **@Autowired 依赖注入**：AutowiredAnnotationBeanPostProcessor 如何收集 `@Autowired/@Value` 注入点、DefaultListableBeanFactory.resolveDependency/doResolveDependency 的六步查找、DependencyDescriptor 与 QualifierAnnotationAutowireCandidateResolver 的候选筛选、@Primary/@Priority/@Qualifier/@Fallback/@Lazy 的选择顺序、ObjectProvider/Optional/数组/集合/Map 的依赖解析，并解释“构造器注入、字段注入、方法注入分别落在生命周期的哪一步”。

> **本文校验**：Spring Framework 6.2.19（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 AbstractBeanFactory、AbstractAutowireCapableBeanFactory、DisposableBeanAdapter、DefaultSingletonBeanRegistry、FactoryBeanRegistrySupport、SimpleInstantiationStrategy、InitializingBean、DisposableBean、FactoryBean、BeanPostProcessor、InstantiationAwareBeanPostProcessor、DestructionAwareBeanPostProcessor、MergedBeanDefinitionPostProcessor、SmartInstantiationAwareBeanPostProcessor、BeanNameAware、BeanClassLoaderAware、BeanFactoryAware、AutowiredAnnotationBeanPostProcessor、Bean、ApplicationContextAwareProcessor 等；默认值与细节以 6.2.19 源码为准。
