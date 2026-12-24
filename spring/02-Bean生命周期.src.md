# Spring 源码深挖 ②/12 · Bean 的完整生命周期：从 createBean 到 initializeBean，再到 DisposableBeanAdapter

**Spring Framework 6.2.19 的 Bean 生命周期是“合并定义→实例化→属性填充→初始化→销毁注册”五段，每一段都有可插拔的 BeanPostProcessor / BeanDefinition 元数据**：① **入口**：`AbstractBeanFactory.doGetBean` 先 `transformedBeanName`（去 `&`、解别名）→ 查 singleton 一级缓存 `getSingleton(beanName)`，命中且无 `args` 时直接 `getObjectForBeanInstance`；未命中则查 parent BeanFactory，`markBeanAsCreated`，`getMergedLocalBeanDefinition` 取合并后的 `RootBeanDefinition`，处理 `dependsOn`（递归 `getBean(dep)` 并 `registerDependentBean`，检测循环 depends-on 抛 `BeanCreationException`），按 scope 分派：singleton → `getSingleton(beanName, () -> createBean(beanName, mbd, args))`（`DefaultSingletonBeanRegistry.getSingleton(beanName,ObjectFactory)` 在 `singletonLock` 下双检、`beforeSingletonCreation`/`afterSingletonCreation`、`singletonFactory.getObject()`、`addSingleton`；创建抛 `BeansException` 时 `destroySingleton(beanName)` 清掉可能的提前暴露）；prototype → `beforePrototypeCreation`→`createBean`→`afterPrototypeCreation`（检测当前线程 `prototypesCurrentlyInCreation`，循环原型抛 `BeanCurrentlyInCreationException`）；自定义 scope → `scope.get(beanName, ObjectFactory)`（scope 不存在抛 `No Scope registered for scope name`）；最后 `getObjectForBeanInstance` 处理 FactoryBean（见第六节）。② **`AbstractAutowireCapableBeanFactory.createBean` → `doCreateBean`**：`createBean` 先 `resolveBeanClass`，若合并定义尚无 Class 则克隆 `RootBeanDefinition` 设 Class 并 `prepareMethodOverrides`（避免污染共享 merged 定义）；`resolveBeforeInstantiation` 遍历 `InstantiationAwareBeanPostProcessor.postProcessBeforeInstantiation(beanClass,beanName)`，非 null 直接作为 bean 返回（**短路整个 doCreateBean，不再实例化/填充/Aware/初始化/注册销毁，只对结果执行 `applyBeanPostProcessorsAfterInitialization`**）；否则 `doCreateBean`：`createBeanInstance`（`args==null` 且定义有 `instanceSupplier` → `obtainFromSupplier`（null 变 `NullBean`）；`factoryMethodName!=null` → `instantiateUsingFactoryMethod`（XML factory-method/`@Bean` 方法，`ConstructorResolver` 选静态或实例工厂方法及参数）；否则 `determineConstructorsFromBeanPostProcessors`（`SmartInstantiationAwareBeanPostProcessor.determineCandidateConstructors`） + 缓存 `resolvedConstructorOrFactoryMethod`/`constructorArgumentsResolved`，候选构造器非空、`autowireMode==AUTOWIRE_CONSTRUCTOR`、有 constructorArgumentValues 或 `args` 非空 → `autowireConstructor`；`mbd.getPreferredConstructors()` → autowire 推荐构造器；否则 `instantiateBean`；`instantiateBean` 调 `getInstantiationStrategy().instantiate(mbd,beanName,this)` 再用 `BeanWrapperImpl` 包起来并 `initBeanWrapper`；非 public 类受 `mbd.isNonPublicAccessAllowed()` 约束）；`applyMergedBeanDefinitionPostProcessors`（`MergedBeanDefinitionPostProcessor.postProcessMergedBeanDefinition`，如 `@Autowired`/`@PostConstruct` 元数据缓存）；**提前暴露**：仅当 `mbd.isSingleton() && allowCircularReferences && isSingletonCurrentlyInCreation(beanName)` 时 `addSingletonFactory(beanName, () -> getEarlyBeanReference(beanName,mbd,bean))`（`SmartInstantiationAwareBeanPostProcessor.getEarlyBeanReference`，SP4 展开）；`populateBean`；`initializeBean`；若曾提前暴露，从 `getSingleton(beanName,false)` 取 `earlySingletonReference`，当 `exposedObject==bean` 用 early 引用，若已被包装（如 AOP）且仍有依赖 bean 注入了 raw 版本且 `!allowRawInjectionDespiteWrapping`，抛 `BeanCurrentlyInCreationException` 提示“Bean ... has been injected into other beans ... in its raw version ... but has eventually been wrapped...”；最后 `registerDisposableBeanIfNecessary`。③ **`populateBean`**：`bw==null` 且定义有 propertyValues → `BeanCreationException("Cannot apply property values to null instance")`；`bw` 是 record 且有 propertyValues → `Cannot apply property values to a record`，无 propertyValues 则跳过；非 synthetic 且有 `InstantiationAwareBeanPostProcessor` 时先 `postProcessAfterInstantiation(bean,beanName)`（返回 false 立即 return，跳过属性填充与后续 IABPP）；`mbd.getPropertyValues()` 起头；`resolvedAutowireMode` 为 BY_NAME/BY_TYPE 时 `autowireByName`/`autowireByType` 解析依赖加入 `MutablePropertyValues`（XML/`@Bean` 的 autowire 模式）；`postProcessProperties(pvs, bean, beanName)` 逐个 IABPP 改写 `PropertyValues`（`@Autowired`/`@Value` 由 `AutowiredAnnotationBeanPostProcessor`、`@Resource` 由 `CommonAnnotationBeanPostProcessor`，返回 null 立即 return 跳过 apply）；`dependencyCheck` 非 NONE 时 `checkDependencies`；最后 `applyPropertyValues`（`BeanDefinitionValueResolver` 深拷贝原值、解析 `ref`/内部 bean/类型转换，`BeanWrapper` 写入属性）。④ **`initializeBean`**：先 `invokeAwareMethods`（只处理 `BeanNameAware`→`setBeanName`、`BeanClassLoaderAware`→`setBeanClassLoader`、`BeanFactoryAware`→`setBeanFactory(this)`；其它 Aware 由 `ApplicationContextAwareProcessor` 等 BPP 在 before 阶段处理）；`mbd==null || !mbd.isSynthetic()` 时 `applyBeanPostProcessorsBeforeInitialization`（按注册顺序遍历；任一 BPP 返回 null 立即返回**上一个非 null 结果**，后续 BPP 不再执行；`@PostConstruct` 在此阶段由 `CommonAnnotationBeanPostProcessor` 调用）；`invokeInitMethods`（`InitializingBean.afterPropertiesSet`——除非 `mbd.hasAnyExternallyManagedInitMethod("afterPropertiesSet")`；再逐个 `mbd.getInitMethodNames()`，跳过空串、与 afterPropertiesSet 同名或 externallyManaged 的方法，`invokeCustomInitMethod` 反射调用，找不到且 `enforceInitMethod=true` 抛 `BeanDefinitionValidationException("Could not find an init method named '...' on bean with name '...'")`，否则静默；反射 `InvocationTargetException` 解包目标异常）；再 `applyBeanPostProcessorsAfterInitialization`（AOP 自动代理创建在此返回代理，Spring 2.0 起也作用于 FactoryBean 产品）；异常包 `BeanCreationException`。⑤ **销毁**：`registerDisposableBeanIfNecessary` 仅对 `!mbd.isPrototype()` 且 `requiresDestruction(bean,mbd)`（`DisposableBean`、`DisposableBeanAdapter.inferDestroyMethodsIfNecessary` 非 null，或存在适用于该 bean 的 `DestructionAwareBeanPostProcessor`）生效；singleton → `registerDisposableBean(beanName, new DisposableBeanAdapter(bean,beanName,mbd,destructionAware))`；自定义 scope → `scope.registerDestructionCallback(...)`；prototype 不注册（调用方负责调用 `destroyBean`）。`DisposableBeanAdapter.destroy()` 顺序：`DestructionAwareBeanPostProcessor.postProcessBeforeDestruction`（`@PreDestroy` 由 `CommonAnnotationBeanPostProcessor` 在此执行）→ `DisposableBean.destroy()`（若 `!hasAnyExternallyManagedDestroyMethod("destroy")`）→ `AutoCloseable.close()` 或自定义 destroy 方法（多个 `destroyMethodNames`/`destroyMethods`）；`inferDestroyMethodsIfNecessary`：`@Bean` 的 `destroyMethod` 默认 `AbstractBeanDefinition.INFER_METHOD="(inferred)"`（XML 也可写），当 `destroyMethod` 为 INFER 或为 null 且 bean 是 `AutoCloseable`/`ExecutorService` 时，若 bean 未实现 `DisposableBean`：`ExecutorService` 优先 `shutdown`（如果 `close()` 不是 ExecutorService 默认实现则用 `close`），`AutoCloseable` → `close`，否则找 public 无参 `close` 再找 `shutdown`；结果缓存 `mbd.resolvedDestroyMethodName`（空串表示未找到）；`destroyMethod=""` 关闭推断；显式 `close`/`shutdown` 走 `determineDestroyMethod`；方法可无参或单个 boolean 参数（传 true），返回 `Future` 会 `get()` 等待，返回 reactive 类型（若 classpath 有 reactive-streams）走 `ReactiveDestroyMethodHandler.await`；销毁中的异常只记 warn 不向上抛（销毁继续）；`DefaultSingletonBeanRegistry.destroySingletons` 设置 `singletonsCurrentlyInDestruction`，对 `disposableBeans` 快照**逆序**（后注册先销毁）逐个 `destroySingleton`，最后清 contained/dependent 依赖表与 singleton 缓存。**先纠正七个误区**：① “Bean 的构造器/属性注入/初始化/销毁顺序可以随便插”——固定为 `postProcessBeforeInstantiation`（可短路）→构造器/工厂方法/supplier 实例化→`MergedBeanDefinitionPostProcessor`→（必要时进 earlySingletonObjects/factories）→`populateBean`（`postProcessAfterInstantiation`、XML autowire、`postProcessProperties`、applyPropertyValues）→`invokeAwareMethods`→`BPP.postProcessBeforeInitialization`（含 @PostConstruct）→`InitializingBean.afterPropertiesSet`→自定义 initMethod→`BPP.postProcessAfterInitialization`（AOP 代理）→`registerDisposableBeanIfNecessary`；② “`postProcessBeforeInstantiation` 返回代理后还会走后续流程”——直接短路 `createBean` 返回，不实例化/不填充/不调 Aware/init/不注册销毁，只再调 `postProcessAfterInitialization`；③ “`BeanPostProcessor` 只是小事，返回 null 无影响”——before/after 任一 BPP 返回 null 会停止当前阶段并返回前一个结果，后续 BPP 不执行；BPP 在 `initializeBean`/销毁时的顺序与 `BeanFactoryPostProcessor` 修改定义的阶段不同；④ “`@Bean` 方法只是反射 new，返回对象不走容器生命周期”——`@Bean` 方法作为 factoryMethod 由 `createBeanInstance` 的 `instantiateUsingFactoryMethod` 调用（full 配置类还经 CGLIB `BeanMethodInterceptor` 取容器 singleton），返回对象仍进入 `populateBean`/`initializeBean`/BPP/销毁注册；但 `@Bean` 的 initMethod/destroyMethod 属性映射到定义，默认 destroyMethod 是 `(inferred)`；⑤ “销毁只调用 `DisposableBean.destroy`；destroy 异常会中断启动/关闭”——`DisposableBeanAdapter` 先 `DestructionAwareBeanPostProcessor`（@PreDestroy），再 `DisposableBean.destroy`，再 `AutoCloseable.close` 或自定义 destroy；`@Bean` 默认还会推断 `close`/`shutdown`；销毁方法异常只 warn 不抛出，多个方法继续；`destroyMethod=""` 可关闭推断；⑥ “prototype 也会被销毁/FactoryBean 和普通 bean 一样只后置处理一次”——prototype 不注册 DisposableBeanAdapter，容器不自动销毁（需调用 `destroyBean` 或自行清理）；FactoryBean 实例本身走完整生命周期，产品在 `getObjectFromFactoryBean` 里对 `factoryBeanObjectCache` 缓存（singleton 且 `isSingleton()`），并再走 `postProcessObjectFromFactoryBean`→`applyBeanPostProcessorsAfterInitialization`（AOP 代理产品），`&name` 才返回 FactoryBean 本体；⑦ “循环依赖靠的是 `@Lazy`/early reference 一定生效；`@PostConstruct`/`InitializingBean`/initMethod 顺序无区别”——提前暴露只在 singleton+`allowCircularReferences`+当前线程创建中触发，且 AOP 包装后与早期 raw 引用不一致会抛 `BeanCurrentlyInCreationException`（SP4 展开）；`@PostConstruct` 属于 BPP before（先于 afterPropertiesSet），`InitializingBean.afterPropertiesSet` 先于自定义 `initMethod`，BPP after 最后执行并可能替换为代理。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 2 篇（核心）：Bean 的完整生命周期。源码锁定 **Spring Framework 6.2.19**（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① 固定顺序：beforeInstantiation（可短路）→实例化→Merged BPP→early exposure→populate→Aware→BPP before（@PostConstruct）→afterPropertiesSet→initMethod→BPP after（AOP）→销毁注册；② beforeInstantiation 返回非 null 会短路 doCreateBean，只再做 afterInitialization；③ BPP 返回 null 停止当前 before/after 链；④ @Bean 返回对象也走完整生命周期，默认 destroyMethod 为 inferred；⑤ 销毁先 DestructionAware BPP（@PreDestroy）→DisposableBean→AutoCloseable/自定义 destroy，异常只 warn；⑥ prototype 不注册自动销毁，FactoryBean 产品会再经过 afterInitialization；⑦ early reference 受 allowCircularReferences/创建中判断/AOP 包装一致性约束；@PostConstruct 在 BPP before，afterPropertiesSet 在自定义 initMethod 之前。

---

## 一、入口：doGetBean → createBean → doCreateBean

![Spring bean lifecycle from createBean to destroy](02-Bean生命周期-figs/fig1-lifecycle.png)

`AbstractBeanFactory.doGetBean` 先处理缓存/父工厂/依赖/scope：一级缓存命中直接返回（FactoryBean 需再 dereference），未命中时检查 prototype 当前创建循环、查 parent、`markBeanAsCreated`、取 merged 定义、先初始化 `dependsOn`；singleton 创建委托 `getSingleton(beanName, ObjectFactory)`，其中 `createBean` 被包在 lambda 里，异常时 `destroySingleton(beanName)` 清除可能的提前暴露缓存；prototype 每次 `createBean` 并维护 `prototypesCurrentlyInCreation`（同一线程重入抛 `BeanCurrentlyInCreationException`）；自定义 scope 走 `Scope.get(beanName,ObjectFactory)`：

```java
	protected <T> T doGetBean(
			String name, @Nullable Class<T> requiredType, @Nullable Object[] args, boolean typeCheckOnly)
			throws BeansException {

		String beanName = transformedBeanName(name);
		Object beanInstance;

		// Eagerly check singleton cache for manually registered singletons.
		Object sharedInstance = getSingleton(beanName);
		if (sharedInstance != null && args == null) {
			if (logger.isTraceEnabled()) {
				if (isSingletonCurrentlyInCreation(beanName)) {
					logger.trace("Returning eagerly cached instance of singleton bean '" + beanName +
							"' that is not fully initialized yet - a consequence of a circular reference");
				}
				else {
					logger.trace("Returning cached instance of singleton bean '" + beanName + "'");
				}
			}
			beanInstance = getObjectForBeanInstance(sharedInstance, name, beanName, null);
		}

```

```java
				RootBeanDefinition mbd = getMergedLocalBeanDefinition(beanName);
				checkMergedBeanDefinition(mbd, beanName, args);

				// Guarantee initialization of beans that the current bean depends on.
				String[] dependsOn = mbd.getDependsOn();
				if (dependsOn != null) {
					for (String dep : dependsOn) {
						if (isDependent(beanName, dep)) {
							throw new BeanCreationException(mbd.getResourceDescription(), beanName,
									"Circular depends-on relationship between '" + beanName + "' and '" + dep + "'");
						}
						registerDependentBean(dep, beanName);
						try {
							getBean(dep);
						}
						catch (NoSuchBeanDefinitionException ex) {
							throw new BeanCreationException(mbd.getResourceDescription(), beanName,
									"'" + beanName + "' depends on missing bean '" + dep + "'", ex);
						}
						catch (BeanCreationException ex) {
							if (requiredType != null) {
								// Wrap exception with current bean metadata but only if specifically
								// requested (indicated by required type), not for depends-on cascades.
								throw new BeanCreationException(mbd.getResourceDescription(), beanName,
										"Failed to initialize dependency '" + ex.getBeanName() + "' of " +
												requiredType.getSimpleName() + " bean '" + beanName + "': " +
												ex.getMessage(), ex);
							}
							throw ex;
						}
					}
```

```java
				// Create bean instance.
				if (mbd.isSingleton()) {
					sharedInstance = getSingleton(beanName, () -> {
						try {
							return createBean(beanName, mbd, args);
						}
						catch (BeansException ex) {
							// Explicitly remove instance from singleton cache: It might have been put there
							// eagerly by the creation process, to allow for circular reference resolution.
							// Also remove any beans that received a temporary reference to the bean.
							destroySingleton(beanName);
							throw ex;
						}
					});
					beanInstance = getObjectForBeanInstance(sharedInstance, name, beanName, mbd);
				}
```

`AbstractAutowireCapableBeanFactory.createBean` 是单例/原型创建的统一入口：先解析 `BeanClass`（动态解析时复制定义避免污染 merged），再给 `InstantiationAwareBeanPostProcessor.postProcessBeforeInstantiation` 一次返回代理/替身的机会；返回非 null 时只调用 `applyBeanPostProcessorsAfterInitialization` 后直接返回（跳过 doCreateBean 的所有步骤和销毁注册）；否则进入 `doCreateBean`，后者还包含一个 `factoryBeanInstanceCache` 的移除（FactoryBean 实例缓存/构造器解析相关），随后调用 `createBeanInstance`、`applyMergedBeanDefinitionPostProcessors`、条件性 `addSingletonFactory` 提前暴露、`populateBean`、`initializeBean`、early reference 比对、`registerDisposableBeanIfNecessary`：

```java
	protected Object createBean(String beanName, RootBeanDefinition mbd, @Nullable Object[] args)
			throws BeanCreationException {

		if (logger.isTraceEnabled()) {
			logger.trace("Creating instance of bean '" + beanName + "'");
		}
		RootBeanDefinition mbdToUse = mbd;

		// Make sure bean class is actually resolved at this point, and
		// clone the bean definition in case of a dynamically resolved Class
		// which cannot be stored in the shared merged bean definition.
		Class<?> resolvedClass = resolveBeanClass(mbd, beanName);
		if (resolvedClass != null && !mbd.hasBeanClass() && mbd.getBeanClassName() != null) {
			mbdToUse = new RootBeanDefinition(mbd);
			mbdToUse.setBeanClass(resolvedClass);
			try {
				mbdToUse.prepareMethodOverrides();
			}
			catch (BeanDefinitionValidationException ex) {
				throw new BeanDefinitionStoreException(mbdToUse.getResourceDescription(),
						beanName, "Validation of method overrides failed", ex);
			}
		}

		try {
			// Give BeanPostProcessors a chance to return a proxy instead of the target bean instance.
			Object bean = resolveBeforeInstantiation(beanName, mbdToUse);
			if (bean != null) {
				return bean;
			}
		}
		catch (Throwable ex) {
			throw new BeanCreationException(mbdToUse.getResourceDescription(), beanName,
					"BeanPostProcessor before instantiation of bean failed", ex);
		}

		try {
			Object beanInstance = doCreateBean(beanName, mbdToUse, args);
			if (logger.isTraceEnabled()) {
				logger.trace("Finished creating instance of bean '" + beanName + "'");
```

```java
	protected Object doCreateBean(String beanName, RootBeanDefinition mbd, @Nullable Object[] args)
			throws BeanCreationException {

		// Instantiate the bean.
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

		// Allow post-processors to modify the merged bean definition.
		synchronized (mbd.postProcessingLock) {
			if (!mbd.postProcessed) {
				try {
					applyMergedBeanDefinitionPostProcessors(mbd, beanType, beanName);
				}
				catch (Throwable ex) {
					throw new BeanCreationException(mbd.getResourceDescription(), beanName,
							"Post-processing of merged bean definition failed", ex);
				}
				mbd.markAsPostProcessed();
			}
		}

		// Eagerly cache singletons to be able to resolve circular references
		// even when triggered by lifecycle interfaces like BeanFactoryAware.
		boolean earlySingletonExposure = (mbd.isSingleton() && this.allowCircularReferences &&
				isSingletonCurrentlyInCreation(beanName));
		if (earlySingletonExposure) {
			if (logger.isTraceEnabled()) {
				logger.trace("Eagerly caching bean '" + beanName +
						"' to allow for resolving potential circular references");
			}
			addSingletonFactory(beanName, () -> getEarlyBeanReference(beanName, mbd, bean));
```

```java
		// Initialize the bean instance.
		Object exposedObject = bean;
		try {
			populateBean(beanName, mbd, instanceWrapper);
			exposedObject = initializeBean(beanName, exposedObject, mbd);
		}
		catch (Throwable ex) {
			if (ex instanceof BeanCreationException bce && beanName.equals(bce.getBeanName())) {
				throw bce;
			}
			throw new BeanCreationException(mbd.getResourceDescription(), beanName, ex.getMessage(), ex);
		}

		if (earlySingletonExposure) {
			Object earlySingletonReference = getSingleton(beanName, false);
			if (earlySingletonReference != null) {
```

```java
								"wrapped. This means that said other beans do not use the final version of the " +
								"bean. This is often the result of over-eager type matching - consider using " +
								"'getBeanNamesForType' with the 'allowEagerInit' flag turned off, for example.");
					}
				}
			}
		}

		// Register bean as disposable.
		try {
			registerDisposableBeanIfNecessary(beanName, bean, mbd);
		}
		catch (BeanDefinitionValidationException ex) {
```

这里的 exception 包装也很重要：`doCreateBean` 中 `populateBean`/`initializeBean` 抛 `Throwable` 时若已是 `BeanCreationException` 且 beanName 匹配则直接重抛，否则包成 `BeanCreationException(resource,beanName,message,cause)`；`registerDisposableBeanIfNecessary` 抛 `BeanDefinitionValidationException` 包成 `BeanCreationException("Invalid destruction signature")`；`createBean` 对 `resolveBeforeInstantiation` 的失败统一 `BeanCreationException("BeanPostProcessor before instantiation of bean failed")`。`refresh` 阶段 `preInstantiateSingletons` 的每个非懒 singleton 最终都走这条链；`SmartInitializingSingleton` 在所有 singleton 创建后再回调（SP1 已提到）。

把顺序放到一条具体调用链上：`AnnotationConfigApplicationContext.refresh()` 的 `finishBeanFactoryInitialization` 调 `preInstantiateSingletons`，对每个非懒 singleton 调 `getBean(beanName)`；`doGetBean` 先看 singleton 缓存（由三级缓存/对象工厂协同，SP4），未命中才 `getMergedLocalBeanDefinition` 并创建；如果创建失败，异常会带上 beanName/resourceDescription，`getSingleton` 的 lambda 内 `destroySingleton(beanName)` 清掉提前暴露的引用，避免把半成品留在缓存里。`dependsOn` 的初始化早于当前 bean 的实例化，且 `registerDependentBean(dep, beanName)` 影响销毁顺序（依赖方先销毁）；`parentBeanFactory` 的委托只针对当前 factory 没有该定义时（`getBean` 从子容器找不到再去父容器），所以“子容器同 bean 名覆盖/父容器投递”问题先看 `containsBeanDefinition` 与 parent 方向。`prototype` 每次 `getBean` 都走创建，`beforePrototypeCreation` 只在当前线程做重入检查，不跨线程共享“创建中”标记（不同于 singleton 的 `singletonsCurrentlyInCreation` Set）；自定义 `Scope` 的 `get` 负责创建/缓存，容器只在创建完成后 `getObjectForBeanInstance`。

## 二、实例化：supplier、factory-method、构造器与 BeanWrapper

`createBeanInstance` 的选择顺序：`args==null` 且 `mbd.getInstanceSupplier()` 非 null → `obtainFromSupplier`（supplier 返回 null 替换为 `NullBean`，包装为 `BeanWrapperImpl`）；`mbd.getFactoryMethodName() != null` → `instantiateUsingFactoryMethod`（`ConstructorResolver.instantiateUsingFactoryMethod` 解析静态/实例工厂方法、选择参数，`@Bean` 方法就属于这一类；实例工厂先解析 `factoryBeanName` 并从容器取工厂 bean，静态工厂用配置类 Class）；`args==null` 时先看 `mbd.resolvedConstructorOrFactoryMethod` 缓存，已解析则按 `constructorArgumentsResolved` 走 `autowireConstructor` 或 `instantiateBean`；否则 `determineConstructorsFromBeanPostProcessors`（`SmartInstantiationAwareBeanPostProcessor.determineCandidateConstructors`，如 `@Autowired` 构造器候选由 AutowiredAnnotationBeanPostProcessor 提供）并判断是否需要 `autowireConstructor`（候选构造器非空、`AUTOWIRE_CONSTRUCTOR`、constructorArgumentValues、显式 args 任一成立）；无候选但有 `preferredConstructors`（如 Kotlin 主构造器）也走 autowire；否则 `instantiateBean`：

```java
	protected BeanWrapper createBeanInstance(String beanName, RootBeanDefinition mbd, @Nullable Object[] args) {
		// Make sure bean class is actually resolved at this point.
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

		// Shortcut when re-creating the same bean...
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

```

```java
		// Candidate constructors for autowiring?
		Constructor<?>[] ctors = determineConstructorsFromBeanPostProcessors(beanClass, beanName);
		if (ctors != null || mbd.getResolvedAutowireMode() == AUTOWIRE_CONSTRUCTOR ||
				mbd.hasConstructorArgumentValues() || !ObjectUtils.isEmpty(args)) {
			return autowireConstructor(beanName, mbd, ctors, args);
		}

		// Preferred constructors for default construction?
		ctors = mbd.getPreferredConstructors();
		if (ctors != null) {
			return autowireConstructor(beanName, mbd, ctors, null);
		}

		// No special handling: simply use no-arg constructor.
		return instantiateBean(beanName, mbd);
	}
```

`instantiateBean` 只负责“反射/字节码创建实例并包成 BeanWrapper”：`getInstantiationStrategy().instantiate(mbd,beanName,this)`（默认 `CglibSubclassingInstantiationStrategy`，普通 bean 走父类 `SimpleInstantiationStrategy` 反射构造器，有 lookup-method/replace-method 需要 CGLIB 子类时生成增强子类），`new BeanWrapperImpl(beanInstance)` 后 `initBeanWrapper(bw)`（注册 conversion service、property editor）；`BeanCreationException` 包装构造器异常（`BeanInstantiationException` 等）。注意到 6.2 的构造器解析细节：`mbd.resolvedConstructorOrFactoryMethod` 缓存的是“上次选中的构造器/工厂方法”，`constructorArgumentsResolved` 区分是否需要每次 autowire；`mbd.isNonPublicAccessAllowed()` 决定能否用非 public 构造器；`isLenientConstructorResolution()` 允许宽松类型匹配（默认 true）；`abstract` 定义在 `checkMergedBeanDefinition` 即抛 `BeanIsAbstractException`（创建前检查），而 `record` 没有默认构造器，需要参数化构造器（autowire 或 supplier/工厂方法）：

```java
	protected BeanWrapper instantiateBean(String beanName, RootBeanDefinition mbd) {
		try {
			Object beanInstance = getInstantiationStrategy().instantiate(mbd, beanName, this);
			BeanWrapper bw = new BeanWrapperImpl(beanInstance);
			initBeanWrapper(bw);
			return bw;
		}
		catch (Throwable ex) {
			throw new BeanCreationException(mbd.getResourceDescription(), beanName, ex.getMessage(), ex);
		}
	}
```

以 `@Configuration class AppConfig { @Bean UserService userService(UserDao dao) { return new UserService(dao); } }` 为例：`@Bean` 定义 `factoryBeanName=appConfig`、`factoryMethodName=userService`；创建 `userService` 时 `createBeanInstance` 走 `instantiateUsingFactoryMethod`，`ConstructorResolver` 先从容器取 `appConfig`（full 模式下配置类也是容器 bean，并已被 CGLIB 增强），反射调用 `userService(dao)` 并解析方法参数（`dao` 由依赖解析注入，SP3 展开）；若 `@Bean` 方法是 static，则不需要 `appConfig` 实例（`factoryBeanName` 为空、`beanClass` 指向配置类）；若 `@Bean` 方法带参数、返回 `BeanDefinition` 等特殊对象，生命周期与提前实例化/覆盖规则由 `@Configuration` 解析与 `ConstructorResolver` 的工厂方法选择共同决定。构造器/工厂方法返回后同样包成 BeanWrapper 并继续 `populateBean`（`@Bean` 返回对象上的 `@Autowired` 字段也会在 populate 阶段注入）、`initializeBean`（`@PostConstruct`/initMethod、BPP、AOP）和销毁注册，所以“`@Bean` 返回对象不经过容器生命周期”是错的；不过 `@Bean` 方法体本身不会被 `BeanPostProcessor` 包裹（BPP 处理的是返回的对象），方法内 `new` 出来的辅助对象当然也不受容器管理。

## 三、属性填充：populateBean 的三次后置处理与依赖解析

`populateBean` 在实例化之后、初始化之前执行：`bw==null` 且定义有属性值直接抛 `Cannot apply property values to null instance`，`bw` 是 record 且有属性值抛 `Cannot apply property values to a record`（record 跳过属性填充）；非 synthetic 的 bean 依次调用 `InstantiationAwareBeanPostProcessor.postProcessAfterInstantiation`（Spring 6.2 的 `@Autowired` 字段/方法注入通常不在这里做，而在后面的 `postProcessProperties`；返回 false 可跳过全部属性填充）；XML/BeanDefinition 的 `autowire="byName"`/`"byType"` 在这里通过 `autowireByName`/`autowireByType` 解析其它 bean 并登记依赖；随后 `postProcessProperties` 链（返回 null 则立刻 return，相当于跳过 apply；AutowiredAnnotationBeanPostProcessor 解析 `@Autowired/@Value`，CommonAnnotationBeanPostProcessor 解析 `@Resource`）；`dependencyCheck` 非 NONE 时检查未满足的 property；最后 `applyPropertyValues` 由 `BeanDefinitionValueResolver` 深拷贝并解析 `ref`/内部 bean/spEL/类型转换，再 `bw.setPropertyValues(mpvs, true)` 写入：

```java
	protected void populateBean(String beanName, RootBeanDefinition mbd, @Nullable BeanWrapper bw) {
		if (bw == null) {
			if (mbd.hasPropertyValues()) {
				throw new BeanCreationException(
						mbd.getResourceDescription(), beanName, "Cannot apply property values to null instance");
			}
			else {
				// Skip property population phase for null instance.
				return;
			}
		}

		if (bw.getWrappedClass().isRecord()) {
			if (mbd.hasPropertyValues()) {
				throw new BeanCreationException(
						mbd.getResourceDescription(), beanName, "Cannot apply property values to a record");
			}
			else {
				// Skip property population phase for records since they are immutable.
				return;
			}
		}

		// Give any InstantiationAwareBeanPostProcessors the opportunity to modify the
		// state of the bean before properties are set. This can be used, for example,
		// to support styles of field injection.
		if (!mbd.isSynthetic() && hasInstantiationAwareBeanPostProcessors()) {
			for (InstantiationAwareBeanPostProcessor bp : getBeanPostProcessorCache().instantiationAware) {
				if (!bp.postProcessAfterInstantiation(bw.getWrappedInstance(), beanName)) {
					return;
				}
			}
		}
```

```java
		if (resolvedAutowireMode == AUTOWIRE_BY_NAME || resolvedAutowireMode == AUTOWIRE_BY_TYPE) {
			MutablePropertyValues newPvs = new MutablePropertyValues(pvs);
			// Add property values based on autowire by name if applicable.
			if (resolvedAutowireMode == AUTOWIRE_BY_NAME) {
				autowireByName(beanName, mbd, bw, newPvs);
			}
			// Add property values based on autowire by type if applicable.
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

		boolean needsDepCheck = (mbd.getDependencyCheck() != AbstractBeanDefinition.DEPENDENCY_CHECK_NONE);
		if (needsDepCheck) {
			PropertyDescriptor[] filteredPds = filterPropertyDescriptorsForDependencyCheck(bw, mbd.allowCaching);
			checkDependencies(beanName, mbd, filteredPds, pvs);
		}

		if (pvs != null) {
			applyPropertyValues(beanName, mbd, bw, pvs);
		}
	}
```

需要区分三类“注入”的来源：① XML `<property name="userDao" ref="userDao"/>`/`<property value="..."/>` 或 `@Bean` 返回值/`BeanDefinition.propertyValues` 是定义阶段属性；② XML `autowire="byName|byType"` 是 `populateBean` 内部的传统自动装配（`autowireByName` 只补不存在的写属性，`autowireByType` 用 `DependencyDescriptor` 走 `resolveDependency`，会登记 `registerDependentBean` 供销毁顺序）；③ `@Autowired/@Value/@Resource` 是 `InstantiationAwareBeanPostProcessor.postProcessProperties` 在属性填充阶段注入（SP3 详细展开，构造器注入则发生在实例化阶段）；`BeanDefinitionValueResolver.resolveReference` 对 `RuntimeBeanReference` 调用 `getBean`（涉及 early reference/循环依赖，SP4），`resolveInnerBean` 创建内部 bean 定义并递归 `createBean`，内部 bean 的销毁随外层/`DependsOn` 关系管理；`applyPropertyValues` 若 `MutablePropertyValues.isConverted()` 会直接 `setPropertyValues` 跳过重复转换（`put`/`add` 时转换后的缓存优化）。`populateBean` 的异常（如 setter 不可写、类型转换失败、依赖缺失）都会以 `BeanCreationException` 暴露，并保留 property 路径。

一个 XML 属性填充示例：`<bean id="userService" class="demo.UserService"><property name="userDao" ref="userDao"/><property name="timeout" value="3000"/></bean>` 经 `populateBean`：`mbd.getPropertyValues()` 包含 `userDao`（RuntimeBeanReference）与 `timeout`（字符串 "3000"）；若没有 `InstantiationAwareBeanPostProcessor.postProcessProperties` 改写 pvs，`applyPropertyValues` 的 `BeanDefinitionValueResolver` 把 `ref` 解析为 `getBean("userDao")`、把 `"3000"` 通过 `BeanWrapper`/ConversionService 转为 int 后写入 setter；`autowire="byType"` 则对未显式配置的非简单属性调用 `autowireByType`（每个属性一个 `DependencyDescriptor`），若类型有多个候选会受 primary/autowireCandidate/qualifier 规则影响（SP3）；`@Autowired` 字段/方法注入在 `postProcessProperties` 中由 `AutowiredAnnotationBeanPostProcessor` 找到注入点并用 `beanFactory.resolveDependency` 取值，再通过 `BeanWrapper`/反射写入；如果一个 IABPP 的 `postProcessProperties` 返回 null（比如它自己完成了所有注入并希望跳过后续），`populateBean` 立即 return，既不调用后续 IABPP 也不 `applyPropertyValues`——自定义后处理器要谨慎返回 null。`


## 四、初始化：Aware、BPP before、afterPropertiesSet、initMethod、BPP after

`initializeBean` 是“属性填充后、bean 可用前”的完整阶段：`invokeAwareMethods` 只处理三个最基础的 Aware（BeanNameAware、BeanClassLoaderAware、BeanFactoryAware）；`ApplicationContextAware`/`EnvironmentAware`/`ResourceLoaderAware`/`ApplicationEventPublisherAware`/`MessageSourceAware`/`ApplicationStartupAware` 由 `ApplicationContextAwareProcessor` 这个 BeanPostProcessor 在 before 阶段调用（SP1 的 `prepareBeanFactory` 注册）；`EmbeddedValueResolverAware` 也由它处理；此外 `BeanPostProcessor` 自身、`ImportAware`、`@PostConstruct` 等通过各自的 BPP 处理；顺序是：Aware 回调 → `postProcessBeforeInitialization`（遍历所有 BPP，任一返回 null 停止并返回前一个结果）→ `invokeInitMethods`（先 `InitializingBean.afterPropertiesSet`，再自定义 init 方法）→ `postProcessAfterInitialization`（遍历 BPP，AOP 自动代理在此发生，返回的可能是包装后的代理）：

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
```

```java
	private void invokeAwareMethods(String beanName, Object bean) {
		if (bean instanceof Aware) {
			if (bean instanceof BeanNameAware beanNameAware) {
				beanNameAware.setBeanName(beanName);
			}
			if (bean instanceof BeanClassLoaderAware beanClassLoaderAware) {
				ClassLoader bcl = getBeanClassLoader();
				if (bcl != null) {
					beanClassLoaderAware.setBeanClassLoader(bcl);
				}
			}
			if (bean instanceof BeanFactoryAware beanFactoryAware) {
				beanFactoryAware.setBeanFactory(AbstractAutowireCapableBeanFactory.this);
			}
		}
	}

	/**
	 * Give a bean a chance to initialize itself after all its properties are set,
	 * and a chance to know about its owning bean factory (this object).
```

```java
	protected void invokeInitMethods(String beanName, Object bean, @Nullable RootBeanDefinition mbd)
			throws Throwable {

		boolean isInitializingBean = (bean instanceof InitializingBean);
		if (isInitializingBean && (mbd == null || !mbd.hasAnyExternallyManagedInitMethod("afterPropertiesSet"))) {
			if (logger.isTraceEnabled()) {
				logger.trace("Invoking afterPropertiesSet() on bean with name '" + beanName + "'");
			}
			((InitializingBean) bean).afterPropertiesSet();
		}

		if (mbd != null && bean.getClass() != NullBean.class) {
			String[] initMethodNames = mbd.getInitMethodNames();
			if (initMethodNames != null) {
				for (String initMethodName : initMethodNames) {
					if (StringUtils.hasLength(initMethodName) &&
							!(isInitializingBean && "afterPropertiesSet".equals(initMethodName)) &&
							!mbd.hasAnyExternallyManagedInitMethod(initMethodName)) {
						invokeCustomInitMethod(beanName, bean, mbd, initMethodName);
					}
				}
			}
		}
	}

	/**
	 * Invoke the specified custom init method on the given bean.
	 * <p>Called by {@link #invokeInitMethods(String, Object, RootBeanDefinition)}.
```

```java
	public Object applyBeanPostProcessorsBeforeInitialization(Object existingBean, String beanName)
			throws BeansException {

		Object result = existingBean;
		for (BeanPostProcessor processor : getBeanPostProcessors()) {
			Object current = processor.postProcessBeforeInitialization(result, beanName);
			if (current == null) {
				return result;
			}
			result = current;
		}
		return result;
	}

	@Deprecated(since = "6.1")
	@Override
	public Object applyBeanPostProcessorsAfterInitialization(Object existingBean, String beanName)
			throws BeansException {

		Object result = existingBean;
		for (BeanPostProcessor processor : getBeanPostProcessors()) {
			Object current = processor.postProcessAfterInitialization(result, beanName);
			if (current == null) {
				return result;
			}
			result = current;
		}
		return result;
	}
```

`invokeInitMethods` 的 6.2 新细节：`InitializingBean.afterPropertiesSet` 如果已被外部管理（`mbd.hasAnyExternallyManagedInitMethod("afterPropertiesSet")`，例如 `@PostConstruct`/`InitDestroyAnnotationBeanPostProcessor` 已申报同名外部管理）就跳过，避免重复执行；`initMethodNames` 是数组（6.2 支持多 init 方法），每个方法跳过空串、与 afterPropertiesSet 同名、外部已管理的项；`invokeCustomInitMethod` 找不到目标方法时，`enforceInitMethod=true` 抛 `BeanDefinitionValidationException("Could not find an init method named '...' on bean with name '...'")`，`false`（如 XML default-init-method 继承场景）静默忽略；找到后若 `mbd.isNonPublicAccessAllowed()` 允许非 public 方法，否则只能 public；`ReflectionUtils.makeAccessible` 后 invoke，捕获 `InvocationTargetException` 时解包 `ex.getTargetException()` 抛回，所以在 `initializeBean` 外看到的是业务 init 方法抛出的原始异常（包一层 `BeanCreationException`）；`invokeCustomInitMethod` 目前只支持无参方法（源码 `BeanUtils.findMethod(descriptor.declaringClass(), methodName)` 无参查找）。

这里的 `BeanPostProcessor` 是 SP2 的核心扩展点：`BeanPostProcessor` 默认方法返回 bean 自身；实现可以返回包装对象（AOP 代理、Mockito 代理等），也可以返回 null 短路后续 BPP；`InstantiationAwareBeanPostProcessor` 在实例化前后/属性填充前后提供 `postProcessBeforeInstantiation`、`postProcessAfterInstantiation`、`postProcessProperties`；`SmartInstantiationAwareBeanPostProcessor` 增加 `determineCandidateConstructors`/`getEarlyBeanReference`/`predictBeanType`；`MergedBeanDefinitionPostProcessor.postProcessMergedBeanDefinition` 在实例化后、属性填充前修改定义/缓存注入点；`DestructionAwareBeanPostProcessor.postProcessBeforeDestruction` 在销毁前回调，且 `requiresDestruction` 可仅因它而注册销毁适配器：

```java
	@Nullable
	default Object postProcessBeforeInitialization(Object bean, String beanName) throws BeansException {
		return bean;
	}

	/**
	 * Apply this {@code BeanPostProcessor} to the given new bean instance <i>after</i> any bean
	 * initialization callbacks (like InitializingBean's {@code afterPropertiesSet}
	 * or a custom init-method). The bean will already be populated with property values.
	 * The returned bean instance may be a wrapper around the original.
	 * <p>In case of a FactoryBean, this callback will be invoked for both the FactoryBean
	 * instance and the objects created by the FactoryBean (as of Spring 2.0). The
	 * post-processor can decide whether to apply to either the FactoryBean or created
	 * objects or both through corresponding {@code bean instanceof FactoryBean} checks.
	 * <p>This callback will also be invoked after a short-circuiting triggered by a
	 * {@link InstantiationAwareBeanPostProcessor#postProcessBeforeInstantiation} method,
	 * in contrast to all other {@code BeanPostProcessor} callbacks.
	 * <p>The default implementation returns the given {@code bean} as-is.
	 * @param bean the new bean instance
	 * @param beanName the name of the bean
	 * @return the bean instance to use, either the original or a wrapped one;
	 * if {@code null}, no subsequent BeanPostProcessors will be invoked
	 * @throws org.springframework.beans.BeansException in case of errors
	 * @see org.springframework.beans.factory.InitializingBean#afterPropertiesSet
	 * @see org.springframework.beans.factory.FactoryBean
	 */
	@Nullable
	default Object postProcessAfterInitialization(Object bean, String beanName) throws BeansException {
		return bean;
	}

}
```

初始化阶段的经典顺序题（6.2 + Jakarta）：`class Demo implements BeanNameAware, BeanFactoryAware, InitializingBean, DisposableBean { @PostConstruct void post(){} @PreDestroy void pre(){} public void afterPropertiesSet(){} }`，XML/`@Bean(initMethod="customInit")` 配自定义 init 方法时：`BeanNameAware.setBeanName`→`BeanFactoryAware.setBeanFactory`（`invokeAwareMethods`）→`ApplicationContextAwareProcessor` 处理 ApplicationContext 相关 Aware（若实现）→`CommonAnnotationBeanPostProcessor.postProcessBeforeInitialization` 调 `@PostConstruct`→`InitializingBean.afterPropertiesSet`→自定义 `customInit`→`applyBeanPostProcessorsAfterInitialization`（AOP 代理）→（关闭时）`CommonAnnotationBeanPostProcessor.postProcessBeforeDestruction` 调 `@PreDestroy`→`DisposableBean.destroy`（若未外部管理）→`AutoCloseable.close`/自定义 destroy；注意 `@PostConstruct` 依赖 `CommonAnnotationBeanPostProcessor`，Spring 6 只识别 `jakarta.annotation.PostConstruct/PreDestroy`，未引 Jakarta Annotations 或只写 `javax` 注解时不会执行；`initMethod`/`destroyMethod` 不识别注解，它是定义属性；`@Bean(initMethod="...")` 的 init 方法必须在目标 bean 上 public（默认 `nonPublicAccessAllowed` 虽允许非 public，但 `invokeCustomInitMethod` 的 `MethodDescriptor`/`ClassUtils.getPubliclyAccessibleMethodIfPossible` 对非 public 可能要求可访问性；实际遇到找不到先核对方法名和参数）；`InitializingBean` 与 `initMethod` 同时存在是两个独立回调，`@PostConstruct` 在 BPP before 阶段，早于它们。

## 五、销毁：DisposableBeanAdapter、推断 close/shutdown 与销毁顺序

`doCreateBean` 末尾 `registerDisposableBeanIfNecessary(beanName, bean, mbd)` 只在 `!mbd.isPrototype()` 且 `requiresDestruction(bean, mbd)` 时注册：`requiresDestruction` = bean 非 `NullBean` 且（`DisposableBeanAdapter.hasDestroyMethod(bean,mbd)`（bean 是 DisposableBean 或 `inferDestroyMethodsIfNecessary` 非 null）或存在适用于该 bean 的 `DestructionAwareBeanPostProcessor`）；singleton 调 `registerDisposableBean(beanName, new DisposableBeanAdapter(bean,beanName,mbd,destructionAware))`（存进 `DefaultSingletonBeanRegistry.disposableBeans` LinkedHashMap）；自定义 scope 调 `scope.registerDestructionCallback(...)`；prototype 不注册（容器关闭不会销毁 prototype，但 `ConfigurableBeanFactory.destroyBean(beanName, bean)`/`destroyScopedBean` 可手动销毁；业务中 prototype 持有资源时要自行释放）：

```java
	protected void registerDisposableBeanIfNecessary(String beanName, Object bean, RootBeanDefinition mbd) {
		if (!mbd.isPrototype() && requiresDestruction(bean, mbd)) {
			if (mbd.isSingleton()) {
				// Register a DisposableBean implementation that performs all destruction
				// work for the given bean: DestructionAwareBeanPostProcessors,
				// DisposableBean interface, custom destroy method.
				registerDisposableBean(beanName, new DisposableBeanAdapter(
						bean, beanName, mbd, getBeanPostProcessorCache().destructionAware));
			}
			else {
				// A bean with a custom scope...
				Scope scope = this.scopes.get(mbd.getScope());
				if (scope == null) {
					throw new IllegalStateException("No Scope registered for scope name '" + mbd.getScope() + "'");
				}
				scope.registerDestructionCallback(beanName, new DisposableBeanAdapter(
						bean, beanName, mbd, getBeanPostProcessorCache().destructionAware));
```

```java
	 * @see #invokeCustomInitMethod
	 */
	protected void invokeInitMethods(String beanName, Object bean, @Nullable RootBeanDefinition mbd)
			throws Throwable {

		boolean isInitializingBean = (bean instanceof InitializingBean);
		if (isInitializingBean && (mbd == null || !mbd.hasAnyExternallyManagedInitMethod("afterPropertiesSet"))) {
			if (logger.isTraceEnabled()) {
				logger.trace("Invoking afterPropertiesSet() on bean with name '" + beanName + "'");
			}
			((InitializingBean) bean).afterPropertiesSet();
		}
```

`DisposableBeanAdapter` 构造器：`invokeDisposableBean = bean instanceof DisposableBean && !mbd.hasAnyExternallyManagedDestroyMethod("destroy")`；`inferDestroyMethodsIfNecessary(beanClass, mbd)` 得到 `destroyMethodNames`（显式列表或推断）；若列表非空且不是与 DisposableBean 重复/已被外部管理的 `destroy` 且不触发 AutoCloseable 分支，则把方法解析为 `destroyMethods`：每个方法必须无参或单 boolean 参数，多于一个参数/非 boolean 单参抛 `BeanDefinitionValidationException`，找不到且 `enforceDestroyMethod=true` 抛 `BeanDefinitionValidationException("Could not find a destroy method named '...' on bean with name '...'")`；`invokeAutoCloseable = bean instanceof AutoCloseable && "close".equals(destroyMethodNames[0])` 则销毁时直接调 `AutoCloseable.close()`，否则逐个自定义方法；构造器最后 `filterPostProcessors` 过滤适用的 `DestructionAwareBeanPostProcessor`：

```java
	public DisposableBeanAdapter(Object bean, String beanName, RootBeanDefinition beanDefinition,
			List<DestructionAwareBeanPostProcessor> postProcessors) {

		Assert.notNull(bean, "Disposable bean must not be null");
		this.bean = bean;
		this.beanName = beanName;
		this.nonPublicAccessAllowed = beanDefinition.isNonPublicAccessAllowed();
		this.invokeDisposableBean = (bean instanceof DisposableBean &&
				!beanDefinition.hasAnyExternallyManagedDestroyMethod(DESTROY_METHOD_NAME));

		String[] destroyMethodNames = inferDestroyMethodsIfNecessary(bean.getClass(), beanDefinition);
		if (!ObjectUtils.isEmpty(destroyMethodNames) &&
				!(this.invokeDisposableBean && DESTROY_METHOD_NAME.equals(destroyMethodNames[0])) &&
				!beanDefinition.hasAnyExternallyManagedDestroyMethod(destroyMethodNames[0])) {

			this.invokeAutoCloseable =
					(bean instanceof AutoCloseable && CLOSE_METHOD_NAME.equals(destroyMethodNames[0]));
			if (!this.invokeAutoCloseable) {
				this.destroyMethodNames = destroyMethodNames;
				List<Method> destroyMethods = new ArrayList<>(destroyMethodNames.length);
				for (String destroyMethodName : destroyMethodNames) {
					Method destroyMethod = determineDestroyMethod(destroyMethodName);
					if (destroyMethod == null) {
						if (beanDefinition.isEnforceDestroyMethod()) {
							throw new BeanDefinitionValidationException("Could not find a destroy method named '" +
									destroyMethodName + "' on bean with name '" + beanName + "'");
						}
					}
					else {
						if (destroyMethod.getParameterCount() > 0) {
							Class<?>[] paramTypes = destroyMethod.getParameterTypes();
							if (paramTypes.length > 1) {
								throw new BeanDefinitionValidationException("Method '" + destroyMethodName + "' of bean '" +
										beanName + "' has more than one parameter - not supported as destroy method");
							}
```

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
				// Only perform destroy method inference in case of the bean
				// not explicitly implementing the DisposableBean interface
				destroyMethodName = null;
				if (!(DisposableBean.class.isAssignableFrom(target))) {
					if (executorService) {
						destroyMethodName = SHUTDOWN_METHOD_NAME;
						try {
							// On JDK 19+, avoid the ExecutorService-level AutoCloseable default implementation
							// which awaits task termination for 1 day, even for delayed tasks such as cron jobs.
							// Custom close() implementations in ExecutorService subclasses are still accepted.
							if (target.getMethod(CLOSE_METHOD_NAME).getDeclaringClass() != ExecutorService.class) {
								destroyMethodName = CLOSE_METHOD_NAME;
```

```java
							}
						}
						catch (NoSuchMethodException ex) {
							// Ignore - stick with shutdown()
						}
					}
					else if (autoCloseable) {
						destroyMethodName = CLOSE_METHOD_NAME;
					}
					else {
						try {
							destroyMethodName = target.getMethod(CLOSE_METHOD_NAME).getName();
						}
						catch (NoSuchMethodException ex) {
							try {
								destroyMethodName = target.getMethod(SHUTDOWN_METHOD_NAME).getName();
							}
							catch (NoSuchMethodException ex2) {
```

推断规则（6.2.19）：`@Bean` 的 `destroyMethod` 默认是 `AbstractBeanDefinition.INFER_METHOD`（`"(inferred)"`），XML `<bean destroy-method="(inferred)">` 等价；当 `destroyMethodName` 是 INFER，或为 null 且 bean 是 `AutoCloseable`/`ExecutorService` 时执行推断，但若 bean 已经实现 `DisposableBean` 则**不推断**（`DisposableBean.destroy` 已经够用）；推断优先级：`ExecutorService` → 优先 `shutdown`（若 `close()` 不是 `ExecutorService` 自带的默认实现则改用 `close`，避免 JDK19+ `AutoCloseable.close` 等任务一天的问题）；`AutoCloseable` → `close`；否则尝试 `getMethod("close")`，再 `getMethod("shutdown")`，都没有则 `resolvedDestroyMethodName=""`；`destroyMethod=""` 禁用推断；显式 `@Bean(destroyMethod="close")` 或 XML `destroy-method` 直接走 `determineDestroyMethod`（先查 bean 类，再查接口，找不到按 `enforceDestroyMethod` 抛错/忽略）；`@Bean(initMethod="")` 默认空串，不调用自定义 init 方法，`@Bean(initMethod="init")` 对应 `initMethodNames`。

`DisposableBeanAdapter.destroy()`：先对每个适用的 `DestructionAwareBeanPostProcessor` 调 `postProcessBeforeDestruction(bean,beanName)`（`@PreDestroy` 由 `CommonAnnotationBeanPostProcessor` 在这里执行；此阶段异常会向上抛？源码未 catch，销毁调用方会收到）；然后 `invokeDisposableBean` 时调 `DisposableBean.destroy()`（catch `Throwable` 只 warn，继续）；`invokeAutoCloseable` 时调 `AutoCloseable.close()`（catch warn）；否则若有 `destroyMethods` 逐个 `invokeCustomDestroyMethod`（方法可无参或传 `Boolean.TRUE` 的 boolean 参数；返回 `Future` 则 `get()` 等完成；返回 reactive 类型则 reactive-streams 在 classpath 时 `ReactiveDestroyMethodHandler.await` 等待；`InvocationTargetException`/`ExecutionException` 取 cause 记录 warn，其它 Throwable 记录 warn）；销毁多个方法时即使一个失败也会继续后续方法（日志 warn）；`DefaultSingletonBeanRegistry.destroySingletons` 先把 `singletonsCurrentlyInDestruction=true`，快照 `disposableBeans.keySet()` **倒序**遍历 `destroySingleton`（后注册先销毁，保证依赖方先于被依赖方销毁；`destroySingleton` 会先销毁依赖它的 bean 再销毁自身），然后清空 contained/dependent 依赖表和单例缓存：

```java
	public void destroy() {
		if (!CollectionUtils.isEmpty(this.beanPostProcessors)) {
			for (DestructionAwareBeanPostProcessor processor : this.beanPostProcessors) {
				processor.postProcessBeforeDestruction(this.bean, this.beanName);
			}
		}

		if (this.invokeDisposableBean) {
			if (logger.isTraceEnabled()) {
				logger.trace("Invoking destroy() on bean with name '" + this.beanName + "'");
			}
			try {
				((DisposableBean) this.bean).destroy();
			}
			catch (Throwable ex) {
				if (logger.isWarnEnabled()) {
					String msg = "Invocation of destroy method failed on bean with name '" + this.beanName + "'";
					if (logger.isDebugEnabled()) {
						// Log at warn level like below but add the exception stacktrace only with debug level
						logger.warn(msg, ex);
					}
					else {
						logger.warn(msg + ": " + ex);
					}
				}
			}
		}

		if (this.invokeAutoCloseable) {
			if (logger.isTraceEnabled()) {
				logger.trace("Invoking close() on bean with name '" + this.beanName + "'");
```

```java
			}
			try {
				((AutoCloseable) this.bean).close();
			}
			catch (Throwable ex) {
				if (logger.isWarnEnabled()) {
					String msg = "Invocation of close method failed on bean with name '" + this.beanName + "'";
					if (logger.isDebugEnabled()) {
						// Log at warn level like below but add the exception stacktrace only with debug level
						logger.warn(msg, ex);
					}
					else {
						logger.warn(msg + ": " + ex);
					}
				}
			}
		}
		else if (this.destroyMethods != null) {
			for (Method destroyMethod : this.destroyMethods) {
				invokeCustomDestroyMethod(destroyMethod);
			}
		}
		else if (this.destroyMethodNames != null) {
			for (String destroyMethodName : this.destroyMethodNames) {
				Method destroyMethod = determineDestroyMethod(destroyMethodName);
				if (destroyMethod != null) {
					destroyMethod = ClassUtils.getPubliclyAccessibleMethodIfPossible(destroyMethod, this.bean.getClass());
					invokeCustomDestroyMethod(destroyMethod);
				}
			}
```

```java

	/** Creation-time registry of singleton factories: bean name to ObjectFactory. */
	private final Map<String, ObjectFactory<?>> singletonFactories = new ConcurrentHashMap<>(16);

	/** Custom callbacks for singleton creation/registration. */
	private final Map<String, Consumer<Object>> singletonCallbacks = new ConcurrentHashMap<>(16);

	/** Cache of early singleton objects: bean name to bean instance. */
	private final Map<String, Object> earlySingletonObjects = new ConcurrentHashMap<>(16);

	/** Set of registered singletons, containing the bean names in registration order. */
	private final Set<String> registeredSingletons = Collections.synchronizedSet(new LinkedHashSet<>(256));

	/** Names of beans that are currently in creation. */
	private final Set<String> singletonsCurrentlyInCreation = ConcurrentHashMap.newKeySet(16);

	/** Names of beans currently excluded from in creation checks. */
	private final Set<String> inCreationCheckExclusions = ConcurrentHashMap.newKeySet(16);

	/** Specific lock for lenient creation tracking. */
	private final Lock lenientCreationLock = new ReentrantLock();

	/** Specific lock condition for lenient creation tracking. */
	private final Condition lenientCreationFinished = this.lenientCreationLock.newCondition();

	/** Names of beans that are currently in lenient creation. */
	private final Set<String> singletonsInLenientCreation = new HashSet<>();

	/** Map from one creation thread waiting on a lenient creation thread. */
	private final Map<Thread, Thread> lenientWaitingThreads = new HashMap<>();

	/** Map from bean name to actual creation thread for currently created beans. */
	private final Map<String, Thread> currentCreationThreads = new ConcurrentHashMap<>();
```

```java
	public void destroySingletons() {
		if (logger.isTraceEnabled()) {
			logger.trace("Destroying singletons in " + this);
		}
		this.singletonsCurrentlyInDestruction = true;

		String[] disposableBeanNames;
		synchronized (this.disposableBeans) {
			disposableBeanNames = StringUtils.toStringArray(this.disposableBeans.keySet());
		}
		for (int i = disposableBeanNames.length - 1; i >= 0; i--) {
			destroySingleton(disposableBeanNames[i]);
		}

		this.containedBeanMap.clear();
		this.dependentBeanMap.clear();
		this.dependenciesForBeanMap.clear();

		this.singletonLock.lock();
		try {
			clearSingletonCache();
		}
		finally {
			this.singletonLock.unlock();
		}
	}

```

需要记住的销毁边界：`DefaultSingletonBeanRegistry` 维护 `singletonObjects`（成品）/`singletonFactories`（ObjectFactory 工厂，三级缓存之一）/`earlySingletonObjects`（提前暴露的原始/早期引用）/`registeredSingletons`（注册顺序）/`disposableBeans`（销毁适配器）/`dependentBeanMap`（依赖关系，用于销毁顺序与循环依赖检测）；`destroySingletons` 只在 context 关闭/refresh 失败时触发（SP1 的 `destroyBeans`），而 `destroyBean` 用于手动销毁 prototype/外部对象；`@PreDestroy` 并不是 `DisposableBean` 接口的一部分，而是在 DestructionAwareBeanPostProcessor 中执行，且对于 prototype，容器不会自动调用 `@PreDestroy`（除非手动 `destroyBean`），`@Bean(destroyMethod)` 的默认推断只针对由容器管理的 bean（singleton 或 custom scope 注册了 destruction callback）。

销毁顺序与资源和依赖的对应关系：`DefaultSingletonBeanRegistry` 的 `disposableBeans` 是 LinkedHashMap，`destroySingletons` 逆序遍历其 key 快照（后注册先销毁）；`registerDependentBean(dep, beanName)` 记录“beanName 依赖 dep”，`destroySingleton` 会先递归销毁依赖它的 bean（依赖方先于被依赖方），所以常见现象是 Controller/Service 先销毁、DataSource/连接池最后销毁；容器关闭（`context.close()`）或刷新失败 `destroyBeans()` 触发 `destroySingletons`，而 `JVM shutdown` 需要 `ConfigurableApplicationContext.registerShutdownHook()`（Spring Boot 默认注册）或自行 `close`。对 `ExecutorService` 类型的 bean，`@Bean` 默认推断 destroy 为 `shutdown`（6.2 避免 JDK19+ 的 `AutoCloseable.close()` 默认实现等任务一天；若子类覆盖 close 才用 close）；`CompletableFuture`/自定义 `close` 返回 `Future` 时 `DisposableBeanAdapter` 会等待完成，reactive 返回（如 `Publisher`/`Mono`）有 reactive-streams 时等待；销毁方法可带单个 boolean 参数（传 `true` 表示强制），不能有更多参数；`prototype`/`request`/`session` 等非 singleton 的销毁要由 `destroyBean`/`Scope` 回调处理，`@PreDestroy` 对 prototype 容器不自动调用（手动 `destroyBean(beanName, bean)` 才会走 `DisposableBeanAdapter`）。`@Bean(destroyMethod="")` 明确关闭推断和自定义销毁，用于不想让容器调用 close/shutdown 的 bean。

## 六、FactoryBean、短路与 BPP 的边界

`AbstractBeanFactory.getObjectForBeanInstance`：若 `name` 以 `&` 开头（`BeanFactoryUtils.isFactoryDereference`），实例是 `NullBean` 直接返回，不是 `FactoryBean` 抛 `BeanIsNotAFactoryException("Bean named 'x' is expected to be of type 'FactoryBean' but was actually of type ...")`，是则返回 FactoryBean 本体并标记 `mbd.isFactoryBean=true`；若名字不带 `&` 且实例不是 FactoryBean，直接返回实例；若是 FactoryBean，先用 `factoryBeanObjectCache` 查缓存（`mbd==null` 时），未命中则 `getObjectFromFactoryBean(factoryBean, beanName, !synthetic)`；`FactoryBeanRegistrySupport.getObjectFromFactoryBean` 对 singleton（`factory.isSingleton() && containsSingleton(beanName)`）在 `singletonLock` 与 `synchronized(factory)` 下双检 `factoryBeanObjectCache`，`doGetObjectFromFactoryBean` 调 `factory.getObject()`（抛 `FactoryBeanNotInitializedException` 等会包 `BeanCreationException`），需要后处理时 `postProcessObjectFromFactoryBean`（AbstractAutowireCapableBeanFactory 覆写为 `applyBeanPostProcessorsAfterInitialization`，所以产品也会被 AOP 代理、被 BPP 包装）；`FactoryBean` 的 `getObjectType`/`isSingleton`/`OBJECT_TYPE_ATTRIBUTE="factoryBeanObjectType"` 用于类型匹配、提前判断是否 singleton 产品，`FactoryBean` 实例本身走正常的 createBean/initializeBean/销毁注册（`invokeDisposableBean` 只针对 FactoryBean 自身，产品由 FactoryBean 负责释放）：

```java
	protected Object getObjectForBeanInstance(
			Object beanInstance, String name, String beanName, @Nullable RootBeanDefinition mbd) {

		// Don't let calling code try to dereference the factory if the bean isn't a factory.
		if (BeanFactoryUtils.isFactoryDereference(name)) {
			if (beanInstance instanceof NullBean) {
				return beanInstance;
			}
			if (!(beanInstance instanceof FactoryBean)) {
				throw new BeanIsNotAFactoryException(beanName, beanInstance.getClass());
			}
			if (mbd != null) {
				mbd.isFactoryBean = true;
			}
			return beanInstance;
		}

		// Now we have the bean instance, which may be a normal bean or a FactoryBean.
		// If it's a FactoryBean, we use it to create a bean instance, unless the
		// caller actually wants a reference to the factory.
		if (!(beanInstance instanceof FactoryBean<?> factoryBean)) {
			return beanInstance;
		}

		Object object = null;
		if (mbd != null) {
```

```java
		else {
			object = getCachedObjectForFactoryBean(beanName);
		}
		if (object == null) {
			// Return bean instance from factory.
			// Caches object obtained from FactoryBean if it is a singleton.
			if (mbd == null && containsBeanDefinition(beanName)) {
				mbd = getMergedLocalBeanDefinition(beanName);
			}
			boolean synthetic = (mbd != null && mbd.isSynthetic());
			object = getObjectFromFactoryBean(factoryBean, beanName, !synthetic);
		}
		return object;
	}

	/**
```

```java
	protected Object getObjectFromFactoryBean(FactoryBean<?> factory, String beanName, boolean shouldPostProcess) {
		if (factory.isSingleton() && containsSingleton(beanName)) {
			Boolean lockFlag = isCurrentThreadAllowedToHoldSingletonLock();
			boolean locked;
			if (lockFlag == null) {
				this.singletonLock.lock();
				locked = true;
			}
			else {
				locked = (lockFlag && this.singletonLock.tryLock());
			}
			try {
				// Defensively synchronize against non-thread-safe FactoryBean.getObject() implementations,
				// potentially to be called from a background thread while the main thread currently calls
				// the same getObject() method within the singleton lock.
				synchronized (factory) {
					Object object = this.factoryBeanObjectCache.get(beanName);
					if (object == null) {
						object = doGetObjectFromFactoryBean(factory, beanName);
						// Only post-process and store if not put there already during getObject() call above
						// (for example, because of circular reference processing triggered by custom getBean calls)
						Object alreadyThere = this.factoryBeanObjectCache.get(beanName);
						if (alreadyThere != null) {
							object = alreadyThere;
						}
						else {
							if (shouldPostProcess) {
								if (locked) {
									if (isSingletonCurrentlyInCreation(beanName)) {
										// Temporarily return non-post-processed object, not storing it yet
										return object;
									}
									beforeSingletonCreation(beanName);
								}
								try {
									object = postProcessObjectFromFactoryBean(object, beanName);
								}
								catch (Throwable ex) {
									throw new BeanCreationException(beanName,
											"Post-processing of FactoryBean's singleton object failed", ex);
```

`InstantiationAwareBeanPostProcessor.postProcessBeforeInstantiation` 短路后的对象不进入 `doCreateBean`：没有 `createBeanInstance`（因此不经过构造器/工厂方法）、没有 `populateBean`（不注入属性）、没有 Aware/afterPropertiesSet/initMethod，也没有 `registerDisposableBeanIfNecessary`（不会进入销毁注册）；但 `createBean` 仍会对其调用 `applyBeanPostProcessorsAfterInitialization`（与 `postProcessBeforeInitialization` 只在 `initializeBean` 中不同），且 `BeanPostProcessor` javadoc 明确说明该回调在短路触发后也会执行。另一个常见误解是 `BeanPostProcessor` 只在 context 中按 `@Order` 排序：按 Spring 6.2 `BeanPostProcessor` javadoc，ApplicationContext 自动检测的 BPP 按 `PriorityOrdered`/`Ordered` 排序，而**程序化 `beanFactory.addBeanPostProcessor` 注册的按注册顺序应用，忽略 `PriorityOrdered`/`Ordered`，`@Order` 注解对 BPP 不生效**（用 `PriorityOrdered`/`Ordered` 接口而非 `@Order`）；BPP 的 `postProcessBeforeInitialization`/`afterInitialization` 返回 null 会终止对应链，`postProcessProperties` 返回 null 会跳过属性应用，`postProcessAfterInstantiation` 返回 false 会跳过填充——这些都是“后处理器像开关一样控制生命周期”的关键；异常从 BPP 抛出会包 `BeanCreationException` 并沿 `doCreateBean` 传播，`postProcessBeforeInstantiation` 的异常包 `BeanCreationException("BeanPostProcessor before instantiation of bean failed")`。

FactoryBean 的典型用法（MyBatis `SqlSessionFactoryBean`、`MapperFactoryBean` 与此同构）：`FactoryBean` 是一个由容器创建、初始化的 bean（本身可注入属性、走 BPP、在关闭时被销毁），但调用方 `getBean("sqlSessionFactory")` 拿到的通常是 `getObject()` 返回的产品；若产品是 singleton（`isSingleton()` 默认 true），`FactoryBeanRegistrySupport` 会把 `getObject()` 结果缓存在 `factoryBeanObjectCache`，后续不重复调用 `getObject()`；`getBean("&sqlSessionFactory")` 拿 FactoryBean 本体用于特殊访问/清理；产品也会经过 `postProcessObjectFromFactoryBean`，而 AbstractAutowireCapableBeanFactory 默认实现是 `applyBeanPostProcessorsAfterInitialization`，所以产品同样可以被 AOP 代理（`@Bean` 返回 FactoryBean 时尤其要注意代理层级）；如果 FactoryBean 的 `getObject()` 返回 null，容器用 `NullBean` 表示还是直接 null？`getObject` 返回值会原样交给调用者/缓存，`NullBean` 主要用于 supplier 返回 null 的 bean 实例占位，不等同于 FactoryBean 产品语义；排查“注入 FactoryBean 却拿到产品/或需要 FactoryBean 本体”时先检查 bean 名是否以 `&` 开头。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **@Bean/定义默认**：`@Bean(initMethod="")`、`@Bean(destroyMethod=AbstractBeanDefinition.INFER_METHOD)`（`"(inferred)"`）、`autowireCandidate=true`、`defaultCandidate=true`、`bootstrap=Bean.Bootstrap.DEFAULT`（BACKGROUND 才 `backgroundInit=true`）；`AbstractBeanDefinition` 默认 `enforceInitMethod=true`/`enforceDestroyMethod=true`、`nonPublicAccessAllowed=true`、`lenientConstructorResolution=true`、`synthetic=false`；`initMethodNames/destroyMethodNames` 默认 null（6.2 数组化）；`INFER_METHOD="(inferred)"` 也用于 XML `<bean destroy-method="(inferred)">` 与 `<beans default-destroy-method>`。
- **入口/缓存**：`doGetBean`：`transformedBeanName`（去 `&`、解别名）→`getSingleton(beanName)` 命中且 args==null 返回→prototype 重入检查→parent 委托→`markBeanAsCreated`→`getMergedLocalBeanDefinition`→`dependsOn`（循环检测 + registerDependentBean）→singleton `getSingleton(beanName,ObjectFactory)`/prototype before/afterPrototypeCreation/自定义 scope `scope.get`；`DefaultSingletonBeanRegistry`：`singletonObjects`/`singletonFactories`/`earlySingletonObjects`/`registeredSingletons`/`singletonsCurrentlyInCreation`/`inCreationCheckExclusions`/`disposableBeans` LinkedHashMap/`dependentBeanMap`/`containedBeanMap`；`getSingleton(beanName,ObjectFactory)` 在 `singletonLock` 下双检、`beforeSingletonCreation`/`afterSingletonCreation`、factory.getObject、`addSingleton`，异常 `destroySingleton`；6.2 `singletonLock` 支持 tryLock/lenient creation（主线程创建时避免无谓阻塞，SP4 展开）；`destroySingletons` 逆序遍历 disposableBeans，`singletonsCurrentlyInDestruction=true`、清依赖表与缓存。
- **createBean/doCreateBean**：`createBean`：`resolveBeanClass`→若 `resolvedClass != null && !mbd.hasBeanClass()` 克隆 `RootBeanDefinition` 设 Class + `prepareMethodOverrides`→`resolveBeforeInstantiation`（`postProcessBeforeInstantiation` 返回非 null → `applyBeanPostProcessorsAfterInitialization` 后返回，异常包 `BeanCreationException("BeanPostProcessor before instantiation of bean failed")`）→`doCreateBean`；`doCreateBean`：`createBeanInstance`→`applyMergedBeanDefinitionPostProcessors`（每个 `MergedBeanDefinitionPostProcessor.postProcessMergedBeanDefinition`，`mbd.postProcessed` 标记）→earlySingletonExposure（`mbd.isSingleton() && allowCircularReferences && isSingletonCurrentlyInCreation(beanName)` → `addSingletonFactory(beanName, () -> getEarlyBeanReference(beanName,mbd,bean))`）→`populateBean`→`initializeBean`→early reference 比对（`exposedObject==bean` 用 earlyReference；否则若 `!allowRawInjectionDespiteWrapping && hasDependentBean` 且有实际 dependent bean → `BeanCurrentlyInCreationException`）→`registerDisposableBeanIfNecessary`。
- **实例化**：`createBeanInstance`：supplier（args==null 且 instanceSupplier 非空→`obtainFromSupplier`，null→NullBean）→factoryMethod（`mbd.getFactoryMethodName()!=null`→`instantiateUsingFactoryMethod`）→缓存 `resolvedConstructorOrFactoryMethod`/`constructorArgumentsResolved`→`determineConstructorsFromBeanPostProcessors` + autowire 条件（ctors 非空/autowireMode CONSTRUCTOR/constructorArgumentValues/args 非空）→`preferredConstructors`→`instantiateBean`；`instantiateBean`=`getInstantiationStrategy().instantiate(mbd,beanName,this)`+`BeanWrapperImpl`+`initBeanWrapper`；默认策略 `CglibSubclassingInstantiationStrategy`（普通 bean 走 `SimpleInstantiationStrategy` 反射构造器，method lookup/replace 需要时 CGLIB 子类）；`BeanClass` 非 public 且 `!nonPublicAccessAllowed` 抛 `BeanCreationException`；`abstract` 定义在 `checkMergedBeanDefinition` 抛 `BeanIsAbstractException`；record 需参数化构造器/supplier/工厂方法。
- **populateBean**：null/record 检查；`postProcessAfterInstantiation`（非 synthetic 且存在 IABPP）返回 false 立即 return；BY_NAME/BY_TYPE autowire；`postProcessProperties` 返回 null 立即 return；`dependencyCheck`；`applyPropertyValues`（BeanDefinitionValueResolver 解析 ref/inner bean/SpEL/转换）；`@Autowired`/`@Value`/`@Resource` 在 `postProcessProperties` 注入（SP3）；构造器注入在 createBeanInstance 的 autowireConstructor（SP3）；`BeanDefinitionValueResolver` 处理 `RuntimeBeanReference`/`InnerBeanDefinition`/`ManagedList/Map/Set`/`ManagedArray`。
- **initializeBean**：`invokeAwareMethods`（仅 BeanNameAware/BeanClassLoaderAware/BeanFactoryAware）→`applyBeanPostProcessorsBeforeInitialization`（非 synthetic；BPP 序号顺序；返回 null 停止并保留上一个结果；@PostConstruct 在此）→`invokeInitMethods`（InitializingBean.afterPropertiesSet（外部管理声明则跳过）→`initMethodNames` 逐个（跳过空、与 afterPropertiesSet 同名、externallyManaged）→`invokeCustomInitMethod` 找不到时 enforce=true 抛 `BeanDefinitionValidationException("Could not find an init method named '...'...")`，false 忽略；`InvocationTargetException` 解包）→`applyBeanPostProcessorsAfterInitialization`（AOP 代理等，返回 null 停止保留上一个）；`mbd.isSynthetic()` 跳过 before/after；`BeanPostProcessor` 默认方法返回 bean；`InstantiationAwareBeanPostProcessor` 的 3 个方法；`SmartInstantiationAwareBeanPostProcessor` 的 determineCandidateConstructors/getEarlyBeanReference/predictBeanType；`MergedBeanDefinitionPostProcessor`；`DestructionAwareBeanPostProcessor`。
- **销毁**：`registerDisposableBeanIfNecessary` only `!prototype && requiresDestruction`；`requiresDestruction`=非 NullBean 且（DisposableBean 或 inferDestroyMethodsIfNecessary 非 null 或 有适用 DestructionAwareBPP）；singleton→`registerDisposableBean(beanName, DisposableBeanAdapter)`；custom scope→`scope.registerDestructionCallback`；prototype 不注册；`DisposableBeanAdapter` 构造：`invokeDisposableBean = bean instanceof DisposableBean && !hasAnyExternallyManagedDestroyMethod("destroy")`；`inferDestroyMethodsIfNecessary`：`destroyMethodNames.length>1` 直接返回数组；`destroyMethodName=mbd.getDestroyMethodName()`，若为 INFER 或（null 且 AutoCloseable/ExecutorService）且未实现 DisposableBean：ExecutorService 优先 `shutdown`（若 close 不是 ExecutorService 默认实现则 `close`），AutoCloseable→`close`，否则 `close` 再 `shutdown`，缓存 `resolvedDestroyMethodName`（空串=无）；显式 `destroyMethod=""` 关闭推断；`destroy()` 顺序：DestructionAwareBPP.postProcessBeforeDestruction（@PreDestroy，异常向上）→DisposableBean.destroy（异常 warn）→AutoCloseable.close（异常 warn）或 destroyMethods（每方法可无参或单 boolean=true；返回 Future→get 等待；返回 reactive→若 classpath 有 reactive-streams 则 ReactiveDestroyMethodHandler.await；异常 warn 继续）；`destroyMethod` 方法查找类→接口，`enforceDestroyMethod=true` 找不到抛 `BeanDefinitionValidationException("Could not find a destroy method named '...' on bean with name '...'")`，参数多于 1 或单参非 boolean 也抛错；`destroySingletons` 逆序；`destroyBean` 手动销毁 prototype/外部 bean。
- **FactoryBean**：`getObjectForBeanInstance`：`&` 开头且非 FactoryBean→`BeanIsNotAFactoryException`；`&` 且 FactoryBean→返回 FactoryBean 本体；不带 `&` 且非 FactoryBean→本体；否则 `getObjectFromFactoryBean(factoryBean,beanName,!synthetic)`；`FactoryBeanRegistrySupport`：singleton+containsSingleton → singletonLock 且 synchronized(factory) 双检 `factoryBeanObjectCache`，`doGetObjectFromFactoryBean`→`factory.getObject()`，`shouldPostProcess` 时 `postProcessObjectFromFactoryBean`（AbstractAutowireCapableBeanFactory 实现为 `applyBeanPostProcessorsAfterInitialization`，产品也被 AOP/BPP 包装），缓存产品；`&` 绕过产品后处理；`FactoryBean` 实例本身正常走创建/初始化/销毁注册；`FactoryBean` 默认 `isSingleton()=true`；`FactoryBeanNotInitializedException` 等包 `BeanCreationException`。
- **顺序总表**：`postProcessBeforeInstantiation`（IABPP，可短路）→`createBeanInstance`（supplier/factory method/autowireConstructor/instantiateBean）→`MergedBeanDefinitionPostProcessor.postProcessMergedBeanDefinition`→earlySingletonExposure/addSingletonFactory（条件）→`populateBean`（postProcessAfterInstantiation→autowireByName/Type→postProcessProperties→applyPropertyValues）→`invokeAwareMethods`（BeanName/BeanClassLoader/BeanFactory Aware）→`postProcessBeforeInitialization`（含 ApplicationContextAwareProcessor、@PostConstruct）→`InitializingBean.afterPropertiesSet`→自定义 `initMethodNames`→`postProcessAfterInitialization`（AOP 代理）→early reference 比对→`registerDisposableBeanIfNecessary`→（关闭/失败时）`destroySingletons` 逆序→DestructionAwareBPP（@PreDestroy）→DisposableBean.destroy→AutoCloseable/custom destroy。

### 7.2 排障清单

- **BeanCreationException 定位**：先看 `beanName`/`resourceDescription` 与 cause 链（`getMostSpecificCause`）；构造器/工厂方法失败→`BeanInstantiationException`/`ConstructorResolver` 参数解析；`UnsatisfiedDependencyException` 来自 `populateBean` 的 autowireByType 或 `@Autowired` postProcessProperties（SP3）；`BeanCurrentlyInCreationException` 可能是 prototype 重入/循环依赖，或 AOP 包装后仍有早期 raw 注入（dependent bean 列表在异常里，SP4）；`BeanDefinitionStoreException("Invalid destruction signature")` 来自销毁方法校验；`BeanDefinitionValidationException("Could not find an init method named ...")` 是 init 方法拼写错误且 enforce=true（`@Bean(initMethod=...)` 或 XML init-method）；`Could not find a destroy method named ...` 同理；`Cannot apply property values to null instance` 是 supplier 返回 null/NullBean 但有 propertyValues；`Cannot apply property values to a record` 是 record 配了 property 注入（record 只有构造器注入）；`BeanIsNotAFactoryException` 是对非 FactoryBean 用 `&`。
- **初始化方法不执行/顺序不对/初始化方法跑两次**：确认 `@PostConstruct` 依赖 `CommonAnnotationBeanPostProcessor` 注册（AnnotationConfigUtils 在 Jakarta/JSR-250 存在时自动注册；`Spring 6` 用 `jakarta.annotation.PostConstruct`，`javax.annotation.PostConstruct` 不生效）；`InitializingBean.afterPropertiesSet` 需要实现接口，且 if `hasAnyExternallyManagedInitMethod("afterPropertiesSet")` 会跳过（@PostConstruct/外部管理登记导致）；`@Bean(initMethod="...")` 不适用于 static 工厂方法返回对象的非 public 方法 unless `nonPublicAccessAllowed=true`（默认 true）但方法必须是 no-arg；`initMethodNames` 是 6.2 数组，`@Bean` 只设单个 initMethod；自定义 `BeanPostProcessor` 在 before 阶段返回 null 会提前结束链导致 @PostConstruct/ApplicationContextAwareProcessor 之后的后处理器不执行（注意 BPP 顺序）；`ApplicationContextAware` 等回调由 `ApplicationContextAwareProcessor`（BPP before）处理，不在 `invokeAwareMethods`；`@PostConstruct` 早于 `afterPropertiesSet` 和 initMethod；`BeanPostProcessor` 自己不要依赖被它后处理的 bean 来避免过早初始化（BPP 在 refresh 的 registerBeanPostProcessors 阶段被实例化，早于普通业务 bean）。
- **销毁方法不执行/被调用两次/吞异常**：prototype 不自动销毁（只在 singleton/custom scope 注册，custom scope 依赖 `registerDestructionCallback` 实现）；`@Bean` 默认 `destroyMethod="(inferred)"`，bean 实现 `DisposableBean` 会跳过推断；`destroyMethod=""` 禁用推断；无 `DisposableBean`/无 close/shutdown/无显式 destroyMethod → 不注册（requiresDestruction=false）；推断只找 public 无参 `close` 再 `shutdown`（对 `ExecutorService` 优先 shutdown，6.2 避开 JDK19 AutoCloseable.close 默认等一天）；`@PreDestroy` 也需要 Jakarta 注解+CommonAnnotationBeanPostProcessor（非 `javax`）；销毁方法如果是 `private` 或静态/有参（非 boolean）可能找不到/报错（`Could not find...` 或参数校验）；`DisposableBean.destroy` 与显式 `destroyMethod="destroy"` 只调用一次（Adapter 构造检测 `invokeDisposableBean && "destroy".equals(names[0])`；`hasAnyExternallyManagedDestroyMethod` 也会阻止）；销毁异常默认只 warn 不抛出（别期待 context.close 抛业务异常，除非 DestructionAwareBeanPostProcessor.postProcessBeforeDestruction 异常）；销毁顺序按 `disposableBeans` 逆序注册（依赖方先销毁），`destroySingletons` 中 `destruction` 失败仍继续；JVM shutdown hook 不自动触发 Spring context.close（需要 `context.registerShutdownHook()` 或 Boot 注册）。
- **FactoryBean 产品与本体混淆**：`getBean("x")` 返回产品（FactoryBean 默认 singleton 时缓存），`getBean("&x")` 返回 FactoryBean 本体；非 FactoryBean 用 `&` 抛 `BeanIsNotAFactoryException`；`FactoryBean.isSingleton()` 默认 true；产品也会被 `postProcessAfterInitialization` 后处理（AOP 代理），但产品不是独立 bean definition、不单独注册销毁（FactoryBean 自己负责产品资源释放）；`FactoryBean.getObject()` 抛 `FactoryBeanNotInitializedException`（如尚未注入属性）会被包 `BeanCreationException`；`factoryBeanObjectCache` 在 `mbd.isSynthetic()` 时不后处理产品；自定义 `FactoryBean` 的 `getObjectType()` 返回 null 会导致提前类型匹配无法判断（除非 `OBJECT_TYPE_ATTRIBUTE` 或泛型）；`&` 与 `FactoryBean` 本体销毁由容器管理，但产品若被 AOP 代理包装，销毁仍回调 FactoryBean 自身而不是产品代理；`getBeanNamesForType` 可能实例化 FactoryBean 以确定类型（`allowEagerInit`）。
- **BPP 顺序/短路/循环**：BPP 在 `registerBeanPostProcessors` 阶段实例化（SP1），普通 BPP 应避免依赖业务 bean；`PriorityOrdered`/`Ordered` 只对 ApplicationContext 自动检测的 BPP 生效；程序化 `beanFactory.addBeanPostProcessor` 按注册顺序、忽略排序接口；`@Order` 对 BPP 不生效（javadoc）；`postProcessBeforeInitialization`/`AfterInitialization` 返回 null 终止链并返回上一个非 null 对象（不是 null）；`postProcessAfterInstantiation` 返回 false 跳过 populate（和后续 IABPP）；`postProcessProperties` 返回 null 跳过 applyPropertyValues；`postProcessBeforeInstantiation` 非 null 短路（不注册销毁/不走 Aware/init）；BPP 抛出异常会包 BeanCreationException；`MergedBeanDefinitionPostProcessor` 在实例化后、populate 前执行；`DestructionAwareBeanPostProcessor` 可让本来无 destroy 的 bean 也注册销毁适配器（`requiresDestruction` 的第二个条件）。
- **`@Bean` 方法/配置类与生命周期**：`@Bean` 方法通过 `factoryMethodName` 走 `instantiateUsingFactoryMethod`，实例方法要求配置类 bean 已存在（`factoryBeanName`；full 配置类经 `ConfigurationClassBeanPostProcessor`/CGLIB `BeanMethodInterceptor` 拦截方法互调）；`@Bean` 方法抛异常包 `BeanCreationException("Factory method '...' threw exception")`（`ConstructorResolver`）；static `@Bean` 也用 factory method；`@Bean(initMethod=..., destroyMethod=...)` 属性被 `ConfigurationClassBeanDefinitionReader` 写入 `BeanDefinition`；默认 `destroyMethod=(inferred)`；`bootstrap=BACKGROUND`（6.2）会在 `preInstantiateSingletons` 用 bootstrap executor 异步实例化，普通测试里如果未配置 bootstrap executor 回退主线程（SP1）；`@Bean` 返回 `null` → `NullBean`/`NullBean` 注入行为（`getBean` 返回 null? Spring 内部 NullBean 可避免 NoSuchBean）；`@Configuration` full 配置类增强失败提示 `proxyBeanMethods=false`；类无默认构造时需 `@Autowired` 构造器/工厂方法（SP3/SP1）。
- **6.2 变化/与 5.x 差异**：`initMethodNames`/`destroyMethodNames` 数组（不再是单 String 字段的接口语义，但 `BeanDefinition.getInitMethodName()` 仍保留取首个）；`DisposableBeanAdapter` 支持 `Future` 返回等待、reactive-streams `ReactiveDestroyMethodHandler.await`；`@Bean` 新增 `bootstrap`（BACKGROUND 异步，默认 DEFAULT）、`autowireCandidate`/`defaultCandidate` 默认 true；`AbstractBeanDefinition` 有 `backgroundInit`、`defaultCandidate`、`fallback`、`instanceSupplier`、`nonPublicAccessAllowed`、`lenientConstructorResolution`；`DefaultListableBeanFactory.preInstantiateSingletons` 的 `backgroundInit` 路径；`singletonLock` 有 lenient creation/线程归属处理（避免创建期无谓阻塞）；`@PostConstruct` 只支持 `jakarta.annotation.PostConstruct`（Spring 6 迁移 Jakarta，`javax` 不生效）；`FactoryBean` 对象类型属性 `factoryBeanObjectType`；别用 Spring 5 的 `javax`/XML 行为假设 6.2。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| Bean 的完整生命周期顺序？ | `doGetBean`（缓存/合并定义/scope/依赖）→`createBean`（resolveBeanClass、`postProcessBeforeInstantiation` 可短路）→`doCreateBean`：`createBeanInstance`（supplier/工厂方法/autowireConstructor/instantiateBean）→`MergedBeanDefinitionPostProcessor`→earlySingletonExposure（条件）→`populateBean`（`postProcessAfterInstantiation`→autowire→`postProcessProperties`→`applyPropertyValues`）→`initializeBean`（Aware→BPP before（@PostConstruct）→afterPropertiesSet→initMethod→BPP after（AOP））→early ref 检查→`registerDisposableBeanIfNecessary`；销毁：DestructionAwareBPP（@PreDestroy）→DisposableBean.destroy→AutoCloseable/自定义 destroy；prototype 不自动销毁。 |
| 实例化有哪几种方式？ | supplier（`instanceSupplier`，args==null）→`instantiateUsingFactoryMethod`（`@Bean`/XML factory-method，静态/实例）→缓存的 `resolvedConstructorOrFactoryMethod`→`determineConstructorsFromBeanPostProcessors`（`@Autowired` 构造器候选）+autowireConstructor（候选/autowireMode=CONSTRUCTOR/constructorArgumentValues/args/preferredConstructors）→`instantiateBean`（`getInstantiationStrategy().instantiate` + BeanWrapper）；CGLIB 子类策略用于 lookup/replace method；构造器缓存锁 `constructorArgumentLock`；`BeanClass` 非 public 需 `nonPublicAccessAllowed`；`abstract` 定义抛 `BeanIsAbstractException`。 |
| populateBean 做了什么/三种注入区别？ | 非 synthetic 的 `InstantiationAwareBeanPostProcessor.postProcessAfterInstantiation`（false 跳过）；XML autowire byName/byType（autowireByName/ByType，登记 dependent）；`postProcessProperties`（@Autowired/@Value 由 AutowiredAnnotationBeanPostProcessor、@Resource 由 CommonAnnotationBeanPostProcessor，返回 null 跳过）；dependencyCheck；`applyPropertyValues`（BeanDefinitionValueResolver 解析 ref/inner bean/转换后 BeanWrapper 写入）；构造器注入在实例化阶段，@Autowired 字段/方法注入在 populate 的 postProcessProperties，XML property 在 applyPropertyValues。 |
| initializeBean 的 Aware/BPP/init 顺序？ | `invokeAwareMethods` 只处理 BeanNameAware/BeanClassLoaderAware/BeanFactoryAware；其他 Aware 由 ApplicationContextAwareProcessor（BPP before）等处理；`applyBeanPostProcessorsBeforeInitialization`（遍历 BPP，返回 null 停止并保留前一个结果；@PostConstruct 在此）；`invokeInitMethods`：InitializingBean.afterPropertiesSet（externallyManaged 跳过）→initMethodNames（跳过空/重复/externallyManaged，找不到且 enforce=true 抛 `Could not find an init method...`，InvocationTargetException 解包）→`applyBeanPostProcessorsAfterInitialization`（AOP 自动代理在此，返回 null 停止）；synthetic 跳过 BPP；`BeanPostProcessor`/`InstantiationAwareBeanPostProcessor`/`SmartInstantiationAwareBeanPostProcessor`/`MergedBeanDefinitionPostProcessor`/`DestructionAwareBeanPostProcessor` 分工；程序化 BPP 按注册顺序，@Order 对 BPP 不生效。 |
| 销毁如何做/推断规则/顺序/异常？ | `registerDisposableBeanIfNecessary` 仅 !prototype && requiresDestruction（DisposableBean/推断 destroy/DestructionAwareBPP）；singleton→`registerDisposableBean(new DisposableBeanAdapter)`；自定义 scope→`scope.registerDestructionCallback`；prototype 不注册（`destroyBean` 手动）；`DisposableBeanAdapter.destroy`：DestructionAwareBPP（@PreDestroy）→DisposableBean.destroy（外部管理则跳过）→AutoCloseable.close（若推断 close）或 destroyMethods（多个；0 参或单 boolean=true；Future.get；reactive await）；异常只 warn 继续；推断：`@Bean` 默认 `destroyMethod="(inferred)"`，DisposableBean 跳过推断，ExecutorService→shutdown（close 非 ExecutorService 默认实现则 close），AutoCloseable→close，否则 public close 再 shutdown；`destroyMethod=""` 关推断；`destroySingletons` 逆序 disposableBeans 并清依赖/缓存。 |
| FactoryBean 与短路/BPP 边界？ | `getBean("x")` 返回 FactoryBean 产品，`&x` 返回 FactoryBean 本体；`getObjectForBeanInstance` 处理 `&`/非 FactoryBean→`BeanIsNotAFactoryException`；`getObjectFromFactoryBean` 在 singletonLock+synchronized(factory) 双检 `factoryBeanObjectCache`，`getObject()` 后（非 synthetic）`postProcessObjectFromFactoryBean`→`applyBeanPostProcessorsAfterInitialization`（产品也 AOP 代理）；FactoryBean 本身走正常创建/初始化/销毁注册；`postProcessBeforeInstantiation` 返回非 null 短路 doCreateBean，不 populate/Aware/init/销毁注册，仅再 `postProcessAfterInitialization`；BPP before/after 返回 null 终止链返回上一个结果；`postProcessAfterInstantiation=false` 跳过 populate；`postProcessProperties=null` 跳过 apply。 |
| 常见异常/坑/6.2 变化？ | `Could not find an init/destroy method...`=方法名错/enforce=true（@Bean initMethod/destroyMethod/XML）；`Cannot apply property values to null instance/record`=NullBean 或 record 配属性；`BeanCurrentlyInCreationException`=prototype 重入/循环依赖/AOP 包装后 raw 注入；`BeanIsNotAFactoryException`=对普通 bean 用 &；`BeanCreationException("BeanPostProcessor before instantiation of bean failed")`=beforeInstantiation BPP 异常；`Invalid destruction signature`=销毁方法校验失败；prototype 不自动销毁；@PostConstruct 使用 `jakarta.annotation`（Spring 6），CommonAnnotationBeanPostProcessor 必需；@Bean 默认 destroyMethod inferred，DisposableBean 跳过推断；6.2 `initMethodNames`/`destroyMethodNames` 数组、@Bean(bootstrap=BACKGROUND) backgroundInit、`DisposableBeanAdapter` 支持 Future/reactive 异步销毁、defaultCandidate/fallback；BPP @Order 不生效，程序化注册按顺序。 |

## 八、写在最后

SP2 把 SP1 的“注册”推进到“创建与销毁”：`AbstractBeanFactory.doGetBean` 负责缓存/parent/scope/dependsOn/FactoryBean 入口；`AbstractAutowireCapableBeanFactory.createBean` 用 `postProcessBeforeInstantiation` 提供短路代理入口，`doCreateBean` 用 `createBeanInstance`（supplier/工厂方法/构造器）→`MergedBeanDefinitionPostProcessor`→条件性 earlySingletonExposure→`populateBean`（postProcessAfterInstantiation/XML autowire/postProcessProperties/applyPropertyValues）→`initializeBean`（Aware→BPP before→afterPropertiesSet→initMethod→BPP after）→early ref 检查→`registerDisposableBeanIfNecessary` 串起 Bean 生命周期；销毁由 `DisposableBeanAdapter` 统一 `DestructionAwareBeanPostProcessor`（@PreDestroy）/`DisposableBean`/`AutoCloseable`/推断或显式 destroy 方法，singleton 从 `disposableBeans` 逆序销毁，prototype 需自行清理；`FactoryBean` 产品与本体通过 `&`/`getObjectFromFactoryBean` 分离，产品再经 afterInitialization BPP；`BeanPostProcessor` 的 null/false 返回值就是短路开关，构造器/属性注入/循环依赖/代理时机都是这条生命周期的插槽。下一篇 SP3 进入 **@Autowired 依赖注入**：`AutowiredAnnotationBeanPostProcessor` 如何收集 `@Autowired/@Value` 注入点、`DefaultListableBeanFactory.resolveDependency`/`doResolveDependency`、`DependencyDescriptor`/`QualifierAnnotationAutowireCandidateResolver` 与 `@Primary/@Priority/@Qualifier` 的选择、`ObjectProvider`/`Optional`/数组/集合/Map 的依赖解析，解释“构造器注入、字段注入、方法注入分别在生命周期的哪一步发生”。

> **本文校验**：Spring Framework 6.2.19（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 `AbstractBeanFactory`、`AbstractAutowireCapableBeanFactory`、`DisposableBeanAdapter`、`DefaultSingletonBeanRegistry`、`FactoryBeanRegistrySupport`、`SimpleInstantiationStrategy`、`InitializingBean`、`DisposableBean`、`FactoryBean`、`BeanPostProcessor`、`InstantiationAwareBeanPostProcessor`、`DestructionAwareBeanPostProcessor`、`MergedBeanDefinitionPostProcessor`、`SmartInstantiationAwareBeanPostProcessor`、`BeanNameAware`、`BeanClassLoaderAware`、`BeanFactoryAware`、`AutowiredAnnotationBeanPostProcessor`、`Bean`、`ApplicationContextAwareProcessor` 等；默认值与细节以 6.2.19 源码为准。
