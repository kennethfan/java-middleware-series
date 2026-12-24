# Spring 源码深挖 ③/12 · @Autowired 依赖注入：AutowiredAnnotationBeanPostProcessor、resolveDependency 与 @Qualifier/@Lazy

**Spring Framework 6.2.19 的 @Autowired 是“注入元数据发现 + 依赖解析 + 候选筛选”三套机制协作**：① **发现**：`AutowiredAnnotationBeanPostProcessor`（实现 `SmartInstantiationAwareBeanPostProcessor`、`MergedBeanDefinitionPostProcessor`、`PriorityOrdered`、`BeanFactoryAware`，`getOrder()=Ordered.LOWEST_PRECEDENCE-2`）默认处理 `@Autowired`、`@Value` 及 classpath 可用时的 `jakarta.inject.Inject`/`javax.inject.Inject`；`postProcessMergedBeanDefinition` 调 `findInjectionMetadata` 建 `InjectionMetadata`（字段/方法元素，按 beanName/类名缓存）并登记 externally managed config members；`postProcessProperties` 在 `populateBean` 阶段执行 `metadata.inject`；`buildAutowiringMetadata` 扫类及父类：忽略 static 字段/方法、0 参方法，子类优先、字段先于方法、方法可按 ASM 声明序排序；`InjectionMetadata.checkConfigMembers` 避免重复注入；`shouldInject` 对字段恒 true，对方法在显式 `PropertyValues` 含同名属性时跳过（XML property 优先）；字段用 `AutowiredFieldElement`（`DependencyDescriptor(field,required)`→`resolveDependency`，value 非 null 才 `set`）；方法用 `AutowiredMethodElement`（逐参数 `MethodParameter`+`DependencyDescriptor`，任一参数 null 且非 required 且不是 Optional/Nullable 则整个方法不调用，否则 `method.invoke` 并解包异常）；`required` 由 `determineRequiredStatus` 读注解 `required` 属性（`@Value`/`@Inject` 无该属性→true），`@Nullable`/`Optional`/Kotlin nullable 再由 `DependencyDescriptor.isRequired()` 判 false；单候选可缓存 `ShortcutDependencyDescriptor`；`registerDependentBeans` 登记依赖用于销毁顺序。② **构造器注入**：`determineCandidateConstructors` 在 `createBeanInstance` 阶段收集带 `@Autowired/@Value/@Inject` 的构造器（多 required 抛 `Invalid autowire-marked constructor(s)...`；仅 optional 且无默认构造器会记 effectively required；有默认构造器时默认构造器作 fallback；无注解且只有单一有参构造器也被隐式选中；Kotlin 主构造器/唯一 primary 有专门分支；无候选返回 null，结果缓存 `candidateConstructorsCache`）；`ConstructorResolver.autowireConstructor` 在 `constructorArgumentLock` 下缓存 `resolvedConstructorOrFactoryMethod`/`constructorArgumentsResolved`/prepared args；`AutowireUtils.sortConstructors` 后逐个候选 `createArgumentArray`：显式 `constructor-arg` 优先，缺失参数用 `ConstructorDependencyDescriptor`+`resolveAutowiredArgument`；单一构造器/工厂方法 `fallback=true` 时，NoSuchBeanDefinition 对数组/Collection/Map 返回空数组/空集合/空 Map，其余 `UnsatisfiedDependencyException` 尝试下一候选；按 `typeDiffWeight`/`assignabilityWeight` 选最小，无候选抛 `Could not resolve matching constructor on bean class...`，非宽松模式 ambiguous 抛 `Ambiguous constructor matches found...`；`InjectionPoint` 类型参数从 `currentInjectionPoint` 取；`@Bean` 方法参数在 `instantiateUsingFactoryMethod` 走同一 `createArgumentArray`/`resolveAutowiredArgument`。③ **依赖解析**：`DefaultListableBeanFactory.resolveDependency` 先 `initParameterNameDiscovery`；`Optional`→`createOptionalDependency`（缺失返回 `Optional.empty()`）；`ObjectFactory`/`ObjectProvider`→`DependencyObjectProvider`（惰性句柄）；`jakarta.inject.Provider`→`Jsr330Factory`；`descriptor.supportsLazyResolution()` 时 `getLazyResolutionProxyIfNecessary`（`@Lazy`）返回代理；否则 `doResolveDependency`：Step1 `resolveShortcut`；Step2 `getSuggestedValue`（`@Value`：`${}`→`resolveEmbeddedValue`，`#{}`→`evaluateBeanDefinitionString` SpEL，再 `TypeConverter` 转换）；Step3 `usesStandardBeanLookup` 时按依赖名/qualifier suggestedName 匹配 beanName/alias（并校验类型/候选/非 fallback/无 primary 冲突/非 self）→`getBean`；Step4a `resolveMultipleBeans`（Stream/数组/Collection/Set/List/Map）；Step4b `findAutowireCandidates`（空且 required→`raiseNoMatchingBeanFound`，抛 `NoSuchBeanDefinitionException` 或 `BeanNotOfRequiredTypeException`）；Step5 单候选或 `determineAutowireCandidate`（多候选无解→`NoUniqueBeanDefinitionException`）；Step6 Class→`resolveCandidate`→`getBean`（NullBean required 抛 NoSuchBeanDefinition），最终 `ClassUtils.isAssignableValue` 不匹配抛 `BeanNotOfRequiredTypeException`。④ **多值/@Value**：`resolveMultipleBeans`：Stream（ordered 排序）/数组/`Collection`/`Set`/`List`/`Map<String,V>`；数组/List 多元素按 `adaptDependencyComparator`（`AnnotationAwareOrderComparator` 读 `@Order/@Priority/Ordered`，支持 FactoryBean `OrderSourceProvider`）排序；Map key 必须 String、key=beanName；自定义 Collection/Map 接口走 `resolveMultipleBeansFallback`；集合为空且 required 抛 `NoSuchBeanDefinitionException`（需 `required=false`/Optional/可空才可缺省）；`MultiElementDescriptor` 下 `addCandidateEntry` 立即解析候选实例；`@Value` 的 `getSuggestedValue` 查字段/参数（方法级仅 void setter 场景），支持占位符默认值 `${x:default}` 与 SpEL `#{}`，存在 suggestedValue 时直接返回值，不查 bean。⑤ **候选筛选**：`findAutowireCandidates` 先 `beanNamesForTypeIncludingAncestors`（含父工厂，`allowEagerInit=descriptor.isEager()`）+`resolvableDependencies`；首轮排除 self 且 `isAutowireCandidate`；结果空时 `forFallbackMatch()`（数组/集合/Map 额外要求名字匹配或 qualifier）；仍空且非多值放行 self-reference；`addCandidateEntry` 对 `MultiElementDescriptor`/已有 singleton/ordered stream 直接取实例，否则只存 `getType` 的 Class（避免提前实例化）；`determineAutowireCandidate` 顺序：**Primary**（唯一 primary，本地优先父；无 primary 取唯一非 fallback）→**依赖名/别名**→**qualifier suggestedName/别名**→**@Priority/Ordered 最高优先级**（值最小；并列最高抛 `Multiple beans found with the same highest priority...`）→**唯一 defaultCandidate**（6.2.4+）→**resolvableDependencies**→null（调用方 `resolveNotUnique` 抛 `NoUniqueBeanDefinitionException`）。⑥ **Qualifier/Primary/Lazy**：`QualifierAnnotationAutowireCandidateResolver` 默认支持 `@Qualifier`+可用 `jakarta/javax.inject.Qualifier`；`isAutowireCandidate` 先 super 做泛型/类型/autowireCandidate/代理检查，再 `checkQualifiers`：直接 qualifier 按属性值匹配 `AutowireCandidateQualifier`/qualifier 元数据，不匹配试 meta 注解（带 value 的 `@Qualifier` 有 fallback 规则），方法参数还会查 void setter 方法级注解；`checked==TRUE` 接受、`FALSE` 拒绝、null 看 `BeanDefinition.isDefaultCandidate()`（默认 true；`@Bean(defaultCandidate=false)` 使无 qualifier 时不被当默认候选）；`@Qualifier("foo")` 无 qualifier 元数据时可回退匹配 beanName/alias；`isRequired`=`descriptor.isRequired()` 且（无 `@Autowired` 或 `@Autowired.required()`）；`ContextAnnotationAutowireCandidateResolver` 对字段/参数/void setter 上的 `@Lazy` 返回 `ProxyFactory`+`LazyDependencyTargetSource`（接口 JDK/非接口 CGLIB），首次方法调用才 `doResolveDependency`，目标 null 时 Map/List/Set/Collection 返回空 unmodifiable 集合、否则抛 `NoSuchBeanDefinitionException("Optional dependency not present for lazy injection point")`，全 singleton 时缓存 target；`@Lazy` 在 bean 定义/类上是 lazyInit（SP1），不是注入代理；`@Primary`=`BeanDefinition.primary`，`@Fallback`=`fallback`，`@Priority` 由比较器读取；`@Resource` 由 `CommonAnnotationBeanPostProcessor` 处理（name 优先，含字段名/属性名，再按 type），`@Inject` 由 AABPP 支持但无 Spring `required` 属性。**先纠正七个误区**：① 支持字段/构造器/任意方法/参数/`@Bean` 工厂方法参数，List/Set/Map/数组可多值；② 构造器注入在 `createBeanInstance`，字段/方法注入在 `populateBean.postProcessProperties`；③ `required=false` 缺失字段不 set，方法有 null 且非 required/非 Optional 参数时整个方法跳过；④ 候选顺序 Primary→依赖名→Qualifier 名→@Priority→defaultCandidate→resolvable，@Order 只排序不消歧；⑤ 多值集合无候选且 required 会抛 `NoSuchBeanDefinitionException`，Map key 必须 String；⑥ 注入点 `@Lazy` 生成代理，bean 上的 `@Lazy` 才是 lazyInit；⑦ `@Qualifier` 先 qualifier 元数据再名字回退；`@Resource` 按 name 优先、由 CommonAnnotationBeanPostProcessor 处理；`@Inject` 无 required。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 3 篇（核心）：@Autowired 依赖注入。源码锁定 **Spring Framework 6.2.19**（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① 支持字段/构造器/方法/参数/`@Bean` 工厂方法参数，List/Set/Map/数组可多值；② 构造器在 createBeanInstance 阶段，字段/方法在 populateBean 的 postProcessProperties；③ required=false 字段可不设，方法某参 null 且非 Optional/Nullable 会跳过整个方法；④ 候选顺序 Primary→依赖名/别名→Qualifier 名→@Priority→defaultCandidate→resolvable；⑤ required 的多值集合无候选会抛 NoSuchBeanDefinition，Map key 必须 String；⑥ 注入点 @Lazy 生成代理，定义上的 @Lazy 是 lazyInit；⑦ @Qualifier 先 qualifier 元数据再名字回退；@Resource 由 CommonAnnotationBeanPostProcessor 按 name 优先；@Inject 由 AABPP 支持但无 required。

---

## 一、注入入口与元数据：AutowiredAnnotationBeanPostProcessor

![Spring autowired dependency injection](03-Autowired依赖注入-figs/fig1-autowired.png)

`AutowiredAnnotationBeanPostProcessor` 是 SP2 生命周期中 `MergedBeanDefinitionPostProcessor` 与 `InstantiationAwareBeanPostProcessor` 两个角色的交点：它自己不是 `InstantiationAwareBeanPostProcessor` 子接口？它实现 `SmartInstantiationAwareBeanPostProcessor`（继承 `InstantiationAwareBeanPostProcessor`），所以同时进入 `postProcessMergedBeanDefinition`、`determineCandidateConstructors`、`postProcessProperties`；默认注解集合是 `@Autowired`、`@Value`（以及类路径存在时的 `jakarta.inject.Inject`/`javax.inject.Inject`）；`setAutowiredAnnotationType(s)` 可扩展/替换注解类型，`requiredParameterName`/`requiredParameterValue` 可适配自定义注解；缓存包含 `candidateConstructorsCache`（按 Class）、`injectionMetadataCache`（按 beanName/类名）与 `lookupMethodsChecked`；`resetBeanDefinition` 清 lookup/metadata 缓存；`postProcessMergedBeanDefinition` 额外登记 externally managed config members，使同一注入点不被后续重复处理：

```java

	/**
	 * Create a new {@code AutowiredAnnotationBeanPostProcessor} for Spring's
	 * standard {@link Autowired @Autowired} and {@link Value @Value} annotations.
	 * <p>Also supports the common {@link jakarta.inject.Inject @Inject} annotation,
	 * if available, as well as the original {@code javax.inject.Inject} variant.
	 */
	@SuppressWarnings("unchecked")
	public AutowiredAnnotationBeanPostProcessor() {
		this.autowiredAnnotationTypes.add(Autowired.class);
		this.autowiredAnnotationTypes.add(Value.class);

		ClassLoader classLoader = AutowiredAnnotationBeanPostProcessor.class.getClassLoader();
		try {
			this.autowiredAnnotationTypes.add((Class<? extends Annotation>)
					ClassUtils.forName("jakarta.inject.Inject", classLoader));
			logger.trace("'jakarta.inject.Inject' annotation found and supported for autowiring");
		}
		catch (ClassNotFoundException ex) {
			// jakarta.inject API not available - simply skip.
		}

		try {
			this.autowiredAnnotationTypes.add((Class<? extends Annotation>)
					ClassUtils.forName("javax.inject.Inject", classLoader));
			logger.trace("'javax.inject.Inject' annotation found and supported for autowiring");
		}
		catch (ClassNotFoundException ex) {
			// javax.inject API not available - simply skip.
```

```java
	public void postProcessMergedBeanDefinition(RootBeanDefinition beanDefinition, Class<?> beanType, String beanName) {
		// Register externally managed config members on bean definition.
		findInjectionMetadata(beanName, beanType, beanDefinition);

		// Use opportunity to clear caches which are not needed after singleton instantiation.
		// The injectionMetadataCache itself is left intact since it cannot be reliably
		// reconstructed in terms of externally managed config members otherwise.
		if (beanDefinition.isSingleton()) {
			this.candidateConstructorsCache.remove(beanType);
			// With actual lookup overrides, keep it intact along with bean definition.
			if (!beanDefinition.hasMethodOverrides()) {
				this.lookupMethodsChecked.remove(beanName);
			}
		}
	}

	@Override
	public void resetBeanDefinition(String beanName) {
		this.lookupMethodsChecked.remove(beanName);
		this.injectionMetadataCache.remove(beanName);
	}
```

```java
	@Override
	public PropertyValues postProcessProperties(PropertyValues pvs, Object bean, String beanName) {
		InjectionMetadata metadata = findAutowiringMetadata(beanName, bean.getClass(), pvs);
		try {
			metadata.inject(bean, beanName, pvs);
		}
		catch (BeanCreationException ex) {
			throw ex;
		}
		catch (Throwable ex) {
			throw new BeanCreationException(beanName, "Injection of autowired dependencies failed", ex);
		}
		return pvs;
	}
```

`findAutowiringMetadata` 先查 `injectionMetadataCache`，`needsRefresh(metadata,clazz)` 为 true（targetClass 变了）才重建；`buildAutowiringMetadata` 从用户类开始逐层向父类收集：字段只要 `findAutowiredAnnotation` 命中且非 static 就加入 `AutowiredFieldElement`；方法排除 bridge/static/0 参数（record accessor 特判），按 ASM 元数据可能排序后加入 `AutowiredMethodElement`；每个元素带 `required = determineRequiredStatus(ann)`；`InjectionMetadata.checkConfigMembers` 逐个把 `Member` 登记到 `RootBeanDefinition.registerExternallyManagedConfigMember`，避免多个 BPP/重复创建时重复注入；`InjectionMetadata.inject` 只遍历 checkedElements（若没有 checkedElements 则遍历 all），`element.inject(target,beanName,pvs)`；`AutowiredFieldElement` 缓存命中时 `ShortcutDependencyDescriptor` 直接按缓存的 beanName 取；未命中则 `new DependencyDescriptor(field, required)` 设 `containingClass` 后 `beanFactory.resolveDependency(desc,beanName,autowiredBeanNames,typeConverter)`；`value != null` 时 `ReflectionUtils.makeAccessible(field); field.set(bean,value)`；`AutowiredMethodElement` 对每个参数建 `MethodParameter(method,i)`+`DependencyDescriptor(methodParam,required)` 并逐个 resolve，若 `arg==null && !required && !methodParam.isOptional()` 就把整个 `arguments=null` 跳过方法调用，否则全部解析成功后 `method.invoke`，`InvocationTargetException` 解包目标异常；两者成功后都 `registerDependentBeans(beanName,autowiredBeanNames)`；AABPP 的 `postProcessProperties` 捕获非 `BeanCreationException` 的 `Throwable` 包 `BeanCreationException(beanName,"Injection of autowired dependencies failed",ex)`；`lookupMethodsChecked` 供 `checkLookupMethods` 把 `@Lookup` 方法转为 `LookupOverride`（构造/重写注入）。

```java
				if (ann != null) {
					if (Modifier.isStatic(field.getModifiers())) {
						if (logger.isInfoEnabled()) {
							logger.info("Autowired annotation is not supported on static fields: " + field);
						}
						return;
					}
					boolean required = determineRequiredStatus(ann);
					fieldElements.add(new AutowiredFieldElement(field, required));
				}
			});

			final List<InjectionMetadata.InjectedElement> methodElements = new ArrayList<>();
			ReflectionUtils.doWithLocalMethods(targetClass, method -> {
				if (method.isBridge()) {
					return;
				}
				MergedAnnotation<?> ann = findAutowiredAnnotation(method);
				if (ann != null && method.equals(BridgeMethodResolver.getMostSpecificMethod(method, clazz))) {
					if (Modifier.isStatic(method.getModifiers())) {
						if (logger.isInfoEnabled()) {
							logger.info("Autowired annotation is not supported on static methods: " + method);
						}
						return;
					}
					if (method.getParameterCount() == 0) {
						if (method.getDeclaringClass().isRecord()) {
							// Annotations on the compact constructor arguments made available on accessors, ignoring.
							return;
						}
						if (logger.isInfoEnabled()) {
							logger.info("Autowired annotation should only be used on methods with parameters: " +
									method);
						}
					}
					boolean required = determineRequiredStatus(ann);
					PropertyDescriptor pd = BeanUtils.findPropertyForMethod(method, clazz);
					methodElements.add(new AutowiredMethodElement(method, required, pd));
```

```java
		private Object resolveFieldValue(Field field, Object bean, @Nullable String beanName) {
			DependencyDescriptor desc = new DependencyDescriptor(field, this.required);
			desc.setContainingClass(bean.getClass());
			Set<String> autowiredBeanNames = new LinkedHashSet<>(2);
			Assert.state(beanFactory != null, "No BeanFactory available");
			TypeConverter typeConverter = beanFactory.getTypeConverter();
			Object value;
			try {
				value = beanFactory.resolveDependency(desc, beanName, autowiredBeanNames, typeConverter);
			}
			catch (BeansException ex) {
				throw new UnsatisfiedDependencyException(null, beanName, new InjectionPoint(field), ex);
			}
			synchronized (this) {
				if (!this.cached) {
					if (value != null || this.required) {
						Object cachedFieldValue = desc;
						registerDependentBeans(beanName, autowiredBeanNames);
						if (value != null && autowiredBeanNames.size() == 1) {
							String autowiredBeanName = autowiredBeanNames.iterator().next();
							if (beanFactory.containsBean(autowiredBeanName) &&
									beanFactory.isTypeMatch(autowiredBeanName, field.getType())) {
								cachedFieldValue = new ShortcutDependencyDescriptor(desc, autowiredBeanName);
							}
						}
						this.cachedFieldValue = cachedFieldValue;
						this.cached = true;
					}
					else {
						this.cachedFieldValue = null;
						// cached flag remains false
					}
				}
			}
			return value;
		}
	}
```

```java
		@Nullable
		private Object[] resolveMethodArguments(Method method, Object bean, @Nullable String beanName) {
			int argumentCount = method.getParameterCount();
			Object[] arguments = new Object[argumentCount];
			DependencyDescriptor[] descriptors = new DependencyDescriptor[argumentCount];
			Set<String> autowiredBeanNames = CollectionUtils.newLinkedHashSet(argumentCount);
			Assert.state(beanFactory != null, "No BeanFactory available");
			TypeConverter typeConverter = beanFactory.getTypeConverter();
			for (int i = 0; i < arguments.length; i++) {
				MethodParameter methodParam = new MethodParameter(method, i);
				DependencyDescriptor currDesc = new DependencyDescriptor(methodParam, this.required);
				currDesc.setContainingClass(bean.getClass());
				descriptors[i] = currDesc;
				try {
					Object arg = beanFactory.resolveDependency(currDesc, beanName, autowiredBeanNames, typeConverter);
					if (arg == null && !this.required && !methodParam.isOptional()) {
						arguments = null;
						break;
					}
					arguments[i] = arg;
				}
				catch (BeansException ex) {
					throw new UnsatisfiedDependencyException(null, beanName, new InjectionPoint(methodParam), ex);
				}
			}
			synchronized (this) {
				if (!this.cached) {
					if (arguments != null) {
						DependencyDescriptor[] cachedMethodArguments = Arrays.copyOf(descriptors, argumentCount);
						registerDependentBeans(beanName, autowiredBeanNames);
						if (autowiredBeanNames.size() == argumentCount) {
							Iterator<String> it = autowiredBeanNames.iterator();
							Class<?>[] paramTypes = method.getParameterTypes();
							for (int i = 0; i < paramTypes.length; i++) {
								String autowiredBeanName = it.next();
								if (arguments[i] != null && beanFactory.containsBean(autowiredBeanName) &&
										beanFactory.isTypeMatch(autowiredBeanName, paramTypes[i])) {
									cachedMethodArguments[i] = new ShortcutDependencyDescriptor(
```

```java
		if (this.injectedElements.isEmpty()) {
			this.checkedElements = Collections.emptySet();
		}
		else {
			Set<InjectedElement> checkedElements = CollectionUtils.newLinkedHashSet(this.injectedElements.size());
			for (InjectedElement element : this.injectedElements) {
				Member member = element.getMember();
				if (!beanDefinition.isExternallyManagedConfigMember(member)) {
					beanDefinition.registerExternallyManagedConfigMember(member);
					checkedElements.add(element);
				}
			}
			this.checkedElements = checkedElements;
		}
	}

	public void inject(Object target, @Nullable String beanName, @Nullable PropertyValues pvs) throws Throwable {
		Collection<InjectedElement> checkedElements = this.checkedElements;
		Collection<InjectedElement> elementsToIterate =
				(checkedElements != null ? checkedElements : this.injectedElements);
		if (!elementsToIterate.isEmpty()) {
			for (InjectedElement element : elementsToIterate) {
				element.inject(target, beanName, pvs);
			}
		}
	}

```

需要注意：`@Autowired` 的 `required` 只决定“缺失时是否失败/方法与字段行为”；`@Nullable`/`Optional`/Kotlin nullable 在 `DependencyDescriptor.isRequired()` 中再次判 false（`QualifierAnnotationAutowireCandidateResolver.isRequired` 先调用 super 再叠加 `@Autowired.required()`）；字段注入即使 required=false，`resolveFieldValue` 在 value null 时不会调用 setter；方法注入如果方法有多个参数，任何一个 required 参数缺失会抛异常（`UnsatisfiedDependencyException` 带 `InjectionPoint`），任一可选参数为 null 且不是 Optional/Nullable 则跳过整个方法（不会出现“传 null 给基本类型/非空参数调用”）；`@Autowired` 标注 static 字段/方法会被忽略并记日志，不参与注入。

## 二、构造器注入：determineCandidateConstructors 与 ConstructorResolver

构造器注入发生在 SP2 的 `createBeanInstance` 阶段，不走 `populateBean` 的字段/方法注入路径：`AbstractAutowireCapableBeanFactory.createBeanInstance` 调 `determineConstructorsFromBeanPostProcessors(beanClass,beanName)`，依次让 `SmartInstantiationAwareBeanPostProcessor.determineCandidateConstructors` 返回候选；AABPP 的候选规则：扫描所有声明构造器，`findAutowiredAnnotation` 命中（包括用户类代理后的父类构造器）就收集；`required=true` 的构造器只能有一个，多个时抛 `Invalid autowire-marked constructor(s)...`/`Found constructor with 'required' Autowired annotation already...`；有 required 构造器时不再添加默认构造器；只有 optional 注解构造器时无默认构造器会记日志“effectively required”，有默认构造器则默认构造器作为 fallback 加入候选；若没有任何 autowired 注解、但只有一个有参构造器（`rawCandidates.length==1 && parameterCount>0`）则 Spring 4.3+ 隐式选它；Kotlin 主构造器 + 默认构造器/唯一 primary 构造器有专门分支；候选为空返回 null（走无参）；候选数组缓存在 `candidateConstructorsCache`，在 `postProcessMergedBeanDefinition` 对 singleton 时清理（避免配置变化）：

```java
	public Constructor<?>[] determineCandidateConstructors(Class<?> beanClass, final String beanName)
			throws BeanCreationException {

		checkLookupMethods(beanClass, beanName);

		// Quick check on the concurrent map first, with minimal locking.
		Constructor<?>[] candidateConstructors = this.candidateConstructorsCache.get(beanClass);
		if (candidateConstructors == null) {
			// Fully synchronized resolution now...
			synchronized (this.candidateConstructorsCache) {
				candidateConstructors = this.candidateConstructorsCache.get(beanClass);
				if (candidateConstructors == null) {
					Constructor<?>[] rawCandidates;
					try {
						rawCandidates = beanClass.getDeclaredConstructors();
					}
					catch (Throwable ex) {
						throw new BeanCreationException(beanName,
								"Resolution of declared constructors on bean Class [" + beanClass.getName() +
								"] from ClassLoader [" + beanClass.getClassLoader() + "] failed", ex);
					}
					List<Constructor<?>> candidates = new ArrayList<>(rawCandidates.length);
					Constructor<?> requiredConstructor = null;
					Constructor<?> defaultConstructor = null;
					Constructor<?> primaryConstructor = BeanUtils.findPrimaryConstructor(beanClass);
					int nonSyntheticConstructors = 0;
					for (Constructor<?> candidate : rawCandidates) {
						if (!candidate.isSynthetic()) {
							nonSyntheticConstructors++;
						}
						else if (primaryConstructor != null) {
```

```java
							else if (candidates.size() == 1 && logger.isInfoEnabled()) {
								logger.info("Inconsistent constructor declaration on bean with name '" + beanName +
										"': single autowire-marked constructor flagged as optional - " +
										"this constructor is effectively required since there is no " +
										"default constructor to fall back to: " + candidates.get(0));
							}
						}
						candidateConstructors = candidates.toArray(EMPTY_CONSTRUCTOR_ARRAY);
					}
					else if (rawCandidates.length == 1 && rawCandidates[0].getParameterCount() > 0) {
						candidateConstructors = new Constructor<?>[] {rawCandidates[0]};
					}
					else if (nonSyntheticConstructors == 2 && primaryConstructor != null &&
							defaultConstructor != null && !primaryConstructor.equals(defaultConstructor)) {
						candidateConstructors = new Constructor<?>[] {primaryConstructor, defaultConstructor};
					}
					else if (nonSyntheticConstructors == 1 && primaryConstructor != null) {
						candidateConstructors = new Constructor<?>[] {primaryConstructor};
					}
					else {
						candidateConstructors = EMPTY_CONSTRUCTOR_ARRAY;
					}
					this.candidateConstructorsCache.put(beanClass, candidateConstructors);
				}
			}
		}
		return (candidateConstructors.length > 0 ? candidateConstructors : null);
	}

	private void checkLookupMethods(Class<?> beanClass, final String beanName) throws BeanCreationException {
```

`ConstructorResolver.autowireConstructor` 负责真正选择与实例化：先 `BeanWrapperImpl` 并 `initBeanWrapper`；先查 `mbd.constructorArgumentLock` 内的缓存（`resolvedConstructorOrFactoryMethod`、`constructorArgumentsResolved`、`resolvedConstructorArguments`/`preparedConstructorArguments`）；若有 `explicitArgs`（`getBean(name,args...)`）直接用；否则 `resolveConstructorArguments` 处理 XML/`@Bean` 的显式 `constructor-arg`；`chosenCtors` 非空或 `resolvedAutowireMode==AUTOWIRE_CONSTRUCTOR` 时 `autowiring=true`；`AutowireUtils.sortConstructors(candidates)` 后按候选参数数/匹配差异评估；每个候选调用 `createArgumentArray`：显式参数优先，否则进入自动装配分支创建 `ConstructorDependencyDescriptor(methodParam,true)`、`resolveAutowiredArgument`；匹配失败（UnsatisfiedDependencyException）会被收集/忽略并尝试下一个候选（`causes` 用于最终抛出最有用的失败）；选择 `minTypeDiffWeight`/`assignabilityWeight` 最小的构造器，多个候选同权重且 `!mbd.isLenientConstructorResolution()` 时抛 `Ambiguous constructor matches found...`；全部不匹配时抛 `Could not resolve matching constructor on bean class [...]`；最终用 `storeCache(mbd,constructorToUse)` 缓存 `resolvedConstructorOrFactoryMethod`/`constructorArgumentsResolved`/prepared args（`argsHolderToUse`），并 `InstantiationStrategy.instantiate`：

```java
	public BeanWrapper autowireConstructor(String beanName, RootBeanDefinition mbd,
			@Nullable Constructor<?>[] chosenCtors, @Nullable Object[] explicitArgs) {

		BeanWrapperImpl bw = new BeanWrapperImpl();
		this.beanFactory.initBeanWrapper(bw);

		Constructor<?> constructorToUse = null;
		ArgumentsHolder argsHolderToUse = null;
		Object[] argsToUse = null;

		if (explicitArgs != null) {
			argsToUse = explicitArgs;
		}
		else {
			Object[] argsToResolve = null;
			synchronized (mbd.constructorArgumentLock) {
				constructorToUse = (Constructor<?>) mbd.resolvedConstructorOrFactoryMethod;
				if (constructorToUse != null && mbd.constructorArgumentsResolved) {
					// Found a cached constructor...
					argsToUse = mbd.resolvedConstructorArguments;
					if (argsToUse == null) {
						argsToResolve = mbd.preparedConstructorArguments;
					}
				}
			}
			if (argsToResolve != null) {
				argsToUse = resolvePreparedArguments(beanName, mbd, bw, constructorToUse, argsToResolve);
			}
		}

		if (constructorToUse == null || argsToUse == null) {
			// Take specified constructors, if any.
			Constructor<?>[] candidates = chosenCtors;
			if (candidates == null) {
				Class<?> beanClass = mbd.getBeanClass();
				try {
```

```java
					minTypeDiffWeight = typeDiffWeight;
					ambiguousConstructors = null;
				}
				else if (constructorToUse != null && typeDiffWeight == minTypeDiffWeight) {
					if (ambiguousConstructors == null) {
						ambiguousConstructors = new LinkedHashSet<>();
						ambiguousConstructors.add(constructorToUse);
					}
					ambiguousConstructors.add(candidate);
				}
			}

			if (constructorToUse == null) {
				if (causes != null) {
					UnsatisfiedDependencyException ex = causes.removeLast();
					for (Exception cause : causes) {
						this.beanFactory.onSuppressedException(cause);
					}
					throw ex;
				}
				throw new BeanCreationException(mbd.getResourceDescription(), beanName,
						"Could not resolve matching constructor on bean class [" + mbd.getBeanClassName() + "] " +
						"(hint: specify index/type/name arguments for simple parameters to avoid type ambiguities. " +
						"You should also check the consistency of arguments when mixing indexed and named arguments, " +
						"especially in case of bean definition inheritance)");
			}
			else if (ambiguousConstructors != null && !mbd.isLenientConstructorResolution()) {
				throw new BeanCreationException(mbd.getResourceDescription(), beanName,
						"Ambiguous constructor matches found on bean class [" + mbd.getBeanClassName() + "] " +
						"(hint: specify index/type/name arguments for simple parameters to avoid type ambiguities): " +
						ambiguousConstructors);
```

```java
			else {
				MethodParameter methodParam = MethodParameter.forExecutable(executable, paramIndex);
				// No explicit match found: we're either supposed to autowire or
				// have to fail creating an argument array for the given constructor.
				if (!autowiring) {
					throw new UnsatisfiedDependencyException(
							mbd.getResourceDescription(), beanName, new InjectionPoint(methodParam),
							"Ambiguous argument values for parameter of type [" + paramType.getName() +
							"] - did you specify the correct bean references as arguments?");
				}
				try {
					ConstructorDependencyDescriptor desc = new ConstructorDependencyDescriptor(methodParam, true);
					Set<String> autowiredBeanNames = new LinkedHashSet<>(2);
					Object arg = resolveAutowiredArgument(
							desc, paramType, beanName, autowiredBeanNames, converter, fallback);
					if (arg != null) {
						setShortcutIfPossible(desc, paramType, autowiredBeanNames);
					}
					allAutowiredBeanNames.addAll(autowiredBeanNames);
					args.rawArguments[paramIndex] = arg;
					args.arguments[paramIndex] = arg;
					args.preparedArguments[paramIndex] = desc;
					args.resolveNecessary = true;
				}
				catch (BeansException ex) {
					throw new UnsatisfiedDependencyException(
							mbd.getResourceDescription(), beanName, new InjectionPoint(methodParam), ex);
				}
			}
		}

		registerDependentBeans(executable, beanName, allAutowiredBeanNames);

```

```java
	@Nullable
	Object resolveAutowiredArgument(DependencyDescriptor descriptor, Class<?> paramType, String beanName,
			@Nullable Set<String> autowiredBeanNames, TypeConverter typeConverter, boolean fallback) {

		if (InjectionPoint.class.isAssignableFrom(paramType)) {
			InjectionPoint injectionPoint = currentInjectionPoint.get();
			if (injectionPoint == null) {
				throw new IllegalStateException("No current InjectionPoint available for " + descriptor);
			}
			return injectionPoint;
		}

		try {
			return this.beanFactory.resolveDependency(descriptor, beanName, autowiredBeanNames, typeConverter);
		}
		catch (NoUniqueBeanDefinitionException ex) {
			throw ex;
		}
		catch (NoSuchBeanDefinitionException ex) {
			if (fallback) {
				// Single constructor or factory method -> let's return an empty array/collection
				// for example, a vararg or a non-null List/Set/Map parameter.
				if (paramType.isArray()) {
					return Array.newInstance(paramType.componentType(), 0);
				}
				else if (CollectionFactory.isApproximableCollectionType(paramType)) {
					return CollectionFactory.createCollection(paramType, 0);
				}
				else if (CollectionFactory.isApproximableMapType(paramType)) {
					return CollectionFactory.createMap(paramType, 0);
				}
			}
			throw ex;
		}
	}
```

`createArgumentArray` 的核心是“显式值优先、缺失参数才注入”：对每个参数先用 `ConstructorArgumentValues.getArgumentValue(index,paramType,paramName,usedValueHolders)` 找显式值，没有时对非 autowiring/泛型参数回退 `getGenericArgumentValue`；显式值通过 `TypeConverter` 转换（`TypeMismatchException`→`UnsatisfiedDependencyException("Could not convert argument value...")`）；没有显式值且 `autowiring` 为 false（XML 显式 args 与构造器不匹配）抛 `Ambiguous argument values for parameter ... - did you specify the correct bean references...`；autowiring 为 true 时创建 `ConstructorDependencyDescriptor(methodParam,true)` 并 `resolveAutowiredArgument`，成功后 `setShortcutIfPossible` 缓存单候选名称、登记 autowiredBeanNames；`resolveAutowiredArgument` 支持参数类型 `InjectionPoint`（返回 `ConstructorResolver.currentInjectionPoint.get()`，命由外层 `resolveDependency`/`doResolveDependency` 的 ThreadLocal 设置）；`NoUniqueBeanDefinitionException` 原样抛；`NoSuchBeanDefinitionException` 且 `fallback=true`（单一构造器/工厂方法）对数组/Collection/Map 参数返回空数组/空集合/空 Map（这是无匹配依赖时只对单构造器/单工厂方法的“空值兜底”，避免必填注入直接失败），其余抛回；`registerDependentBeans` 记录构造器依赖，供销毁顺序使用；`@Bean` 方法作为工厂方法时 `ConstructorResolver.instantiateUsingFactoryMethod` 使用同一 `createArgumentArray` 解析方法参数，工厂方法参数上的 `@Value`/`@Qualifier`/`@Lazy` 也走 `resolveDependency`（因为那里同样创建 `ConstructorDependencyDescriptor`），所以参数注入对 `@Bean` 方法同样生效，但 `@Autowired` 不要求写在 `@Bean` 参数上——工厂方法参数默认就是 autowiring（`fallback = candidates.length == 1`）。

## 三、resolveDependency 与 doResolveDependency：六步查找

`DefaultListableBeanFactory.resolveDependency` 先做特殊类型分派，不进入通用候选查找：`Optional` → `createOptionalDependency`（内部调用 `doResolveDependency`，无目标返回 `Optional.empty()`；由于 `DependencyDescriptor.isRequired` 对 `Optional` 字段返回 false，缺 bean 不抛异常）；`ObjectFactory`/`ObjectProvider` → `new DependencyObjectProvider(descriptor, requestingBeanName)`（返回 Spring 自己的延迟获取句柄，`getObject/getIfAvailable/getIfUnique/stream/orderedStream` 等方法内部再调 `doResolveDependency`）；`jakarta.inject.Provider` → `Jsr330Factory().createDependencyProvider(...)`；再检查 `descriptor.supportsLazyResolution()`（默认 true）→ `getAutowireCandidateResolver().getLazyResolutionProxyIfNecessary(descriptor,requestingBeanName)`（`@Lazy` 命中返回代理）；否则调用 `doResolveDependency`：

```java
	public Object resolveDependency(DependencyDescriptor descriptor, @Nullable String requestingBeanName,
			@Nullable Set<String> autowiredBeanNames, @Nullable TypeConverter typeConverter) throws BeansException {

		descriptor.initParameterNameDiscovery(getParameterNameDiscoverer());
		if (Optional.class == descriptor.getDependencyType()) {
			return createOptionalDependency(descriptor, requestingBeanName);
		}
		else if (ObjectFactory.class == descriptor.getDependencyType() ||
				ObjectProvider.class == descriptor.getDependencyType()) {
			return new DependencyObjectProvider(descriptor, requestingBeanName);
		}
		else if (jakartaInjectProviderClass == descriptor.getDependencyType()) {
			return new Jsr330Factory().createDependencyProvider(descriptor, requestingBeanName);
		}
		else if (descriptor.supportsLazyResolution()) {
			Object result = getAutowireCandidateResolver().getLazyResolutionProxyIfNecessary(
					descriptor, requestingBeanName);
			if (result != null) {
				return result;
			}
		}
		return doResolveDependency(descriptor, requestingBeanName, autowiredBeanNames, typeConverter);
	}

	@SuppressWarnings("NullAway")  // Dataflow analysis limitation
	@Nullable
```

`doResolveDependency` 的六步必须按顺序理解：Step1 `descriptor.resolveShortcut(this)`（例如 AABPP 缓存的 `ShortcutDependencyDescriptor` 直接 `getBean(shortcut,type)`，跳过类型匹配）；Step2 `getAutowireCandidateResolver().getSuggestedValue(descriptor)`（`@Value` 的值）→若为 String 先 `resolveEmbeddedValue` 解析 `${}`（环境占位符/默认值），再 `evaluateBeanDefinitionString` 求值 SpEL `#{}`（`StandardBeanExpressionResolver`），最后 `converter.convertIfNecessary(value,type,descriptor.getTypeDescriptor())` 转成目标类型；Step3 `descriptor.usesStandardBeanLookup()` 时 `descriptor.getDependencyName()`（字段名/参数名）或 qualifier `getSuggestedName` 匹配 beanName/alias，命中且类型/候选/非 fallback/无 primary 冲突/非 self 就直接 `getBean`；Step4a `resolveMultipleBeans`；Step4b `findAutowireCandidates`；都空时 Step4c `resolveMultipleBeansFallback`，仍空且 required→`raiseNoMatchingBeanFound`（内部再 `checkBeanNotOfRequiredType`，可能抛 `BeanNotOfRequiredTypeException` 以提示代理/类型问题）； Step5 单候选/多候选 `determineAutowireCandidate`（详细见第五节）；Step6 `instanceCandidate` 是 Class 时 `descriptor.resolveCandidate`→`getBean`，`NullBean` 在 required 时抛 `NoSuchBeanDefinitionException`，否则 null；最后 `resolveInstance` 做 `ClassUtils.isAssignableValue` 检查，不匹配抛 `BeanNotOfRequiredTypeException`：

```java

		InjectionPoint previousInjectionPoint = ConstructorResolver.setCurrentInjectionPoint(descriptor);
		try {
			// Step 1: pre-resolved shortcut for single bean match, for example, from @Autowired
			Object shortcut = descriptor.resolveShortcut(this);
			if (shortcut != null) {
				return shortcut;
			}

			Class<?> type = descriptor.getDependencyType();

			// Step 2: pre-defined value or expression, for example, from @Value
			Object value = getAutowireCandidateResolver().getSuggestedValue(descriptor);
			if (value != null) {
				if (value instanceof String strValue) {
					String resolvedValue = resolveEmbeddedValue(strValue);
					BeanDefinition bd = (beanName != null && containsBean(beanName) ?
							getMergedBeanDefinition(beanName) : null);
					value = evaluateBeanDefinitionString(resolvedValue, bd);
				}
				TypeConverter converter = (typeConverter != null ? typeConverter : getTypeConverter());
				try {
					return converter.convertIfNecessary(value, type, descriptor.getTypeDescriptor());
				}
				catch (UnsupportedOperationException ex) {
					// A custom TypeConverter which does not support TypeDescriptor resolution...
					return (descriptor.getField() != null ?
							converter.convertIfNecessary(value, type, descriptor.getField()) :
							converter.convertIfNecessary(value, type, descriptor.getMethodParameter()));
				}
			}

			// Step 3: shortcut for declared dependency name or qualifier-suggested name matching target bean name
			if (descriptor.usesStandardBeanLookup()) {
				String dependencyName = descriptor.getDependencyName();
				if (dependencyName == null || !containsBean(dependencyName)) {
					String suggestedName = getAutowireCandidateResolver().getSuggestedName(descriptor);
					dependencyName = (suggestedName != null && containsBean(suggestedName) ? suggestedName : null);
				}
```

```java
			Object multipleBeans = resolveMultipleBeans(descriptor, beanName, autowiredBeanNames, typeConverter);
			if (multipleBeans != null) {
				return multipleBeans;
			}
			// Step 4b: direct bean matches, possibly direct beans of type Collection / Map
			Map<String, Object> matchingBeans = findAutowireCandidates(beanName, type, descriptor);
			if (matchingBeans.isEmpty()) {
				// Step 4c (fallback): custom Collection / Map declarations for collecting multiple beans
				multipleBeans = resolveMultipleBeansFallback(descriptor, beanName, autowiredBeanNames, typeConverter);
				if (multipleBeans != null) {
					return multipleBeans;
				}
				// Raise exception if nothing found for required injection point
				if (isRequired(descriptor)) {
					raiseNoMatchingBeanFound(type, descriptor.getResolvableType(), descriptor);
				}
				return null;
			}

			String autowiredBeanName;
			Object instanceCandidate;

			// Step 5: determine single candidate
			if (matchingBeans.size() > 1) {
				autowiredBeanName = determineAutowireCandidate(matchingBeans, descriptor);
				if (autowiredBeanName == null) {
					if (isRequired(descriptor) || !indicatesArrayCollectionOrMap(type)) {
						// Raise exception if no clear match found for required injection point
						return descriptor.resolveNotUnique(descriptor.getResolvableType(), matchingBeans);
					}
					else {
						// In case of an optional Collection/Map, silently ignore a non-unique case:
						// possibly it was meant to be an empty collection of multiple regular beans
						// (before 4.3 in particular when we didn't even look for collection beans).
						return null;
					}
				}
				instanceCandidate = matchingBeans.get(autowiredBeanName);
			}
			else {
```

几个语义边界：`usesStandardBeanLookup()` 默认只在 `DependencyDescriptor` 类本身（不是子类，如 `ConstructorDependencyDescriptor`/`LambdaDependencyDescriptor`）返回 true，因此 Step3 的名字快捷查找主要对 `@Autowired` 字段/普通参数（AABPP 使用原始 `DependencyDescriptor`）生效；构造器注入使用 `ConstructorDependencyDescriptor` 不会走该快捷查找，而走 `findAutowireCandidates` 全量筛选；`@Value` Step2 在 Step3 之前，所以有 `@Value` 时不查 bean；`@Lazy` 代理在进入 `doResolveDependency` 前就已经在 `resolveDependency` 返回，因此 `@Lazy` 代理只会在首次调方法时目标解析（解析内部仍走这六步）；`@Autowired` 字段的自动装配名匹配是 Step5 的 `determineAutowireCandidate` 的 Step2（依赖名==beanName/alias），而 `doResolveDependency` 的 Step3 是另一个更早的快捷路径，二者都以依赖名/qualifier 为输入但条件更严格（Step3 还要校验候选、非 fallback、无 primary 冲突）；`ConstructorResolver` 的 `ConstructorDependencyDescriptor` 在构造器场景仍会使用 `findAutowireCandidates`，因此 `@Qualifier`/`@Primary`/`@Priority` 在构造器参数上同样生效。

## 四、多值注入与 @Value：List/Set/Map/数组/Stream

`resolveMultipleBeans`（以及空候选时的 `resolveMultipleBeansFallback`）处理“一个注入点要多个 bean”的形态：`StreamDependencyDescriptor`（`ObjectProvider.stream()` 等流式访问）按 ordered 标志排序；数组取 component type 后用 `findAutowireCandidates(beanName, componentType, new MultiElementDescriptor(descriptor))` 找所有候选，`converter.convertIfNecessary(matchingBeans.values(), resolvedArrayType)` 转成数组，`Object[]` 长度>1 时按 `adaptDependencyComparator(matchingBeans)` 排序（comparator 来自 `dependencyComparator`，在注解配置下是 `AnnotationAwareOrderComparator`，支持 `@Order/@Priority/Ordered`，`FactoryAwareOrderSourceProvider` 还能从 FactoryBean 产品拿顺序）；`Collection`/`Set`/`List` 分支调用 `resolveMultipleBeanCollection`：用 `descriptor.getResolvableType().asCollection().resolveGeneric()` 求元素类型，再用 `MultiElementDescriptor` 找候选并 `convertIfNecessary` 成目标集合/接口，List 元素多于 1 时按 comparator 排序；`Map<String,V>` 分支 `resolveMultipleBeanMap` 要求 key 类型**必须是 String**、value 泛型可解析，找 value 类型候选后 `convertIfNecessary(matchingBeans, Map.class)`，结果 key 是 beanName（注意：不是 @Qualifier 值，而是 bean 名称）；集合/Map 接口的候选为空时 `resolveMultipleBeans` 返回 null，随后 `resolveMultipleBeansFallback` 对自定义 Collection/Map 接口再尝试，都为空则回到 `doResolveDependency` 的 `findAutowireCandidates(requiredType=List/Map)` 路径；若仍无匹配且 required=true → `NoSuchBeanDefinitionException`（需要空集合注入时用 `@Autowired(required=false)`、`Optional` 或自行判断，不能误以为 `List<T>` 一定注入空 List）；`MultiElementDescriptor` 使 `addCandidateEntry` 直接解析每个候选实例（多值场景必须拿到所有实例），不走“只存 Class 延后实例化”优化；`@Qualifier` 会对集合中的每个候选单独过滤（`QualifierAnnotationAutowireCandidateResolver.isAutowireCandidate` 使用 descriptor 的 qualifier 注解），因此 `@Autowired @Qualifier("blue") List<Foo>` 只收集 qualifier 匹配的候选：

```java
	private Object resolveMultipleBeans(DependencyDescriptor descriptor, @Nullable String beanName,
			@Nullable Set<String> autowiredBeanNames, @Nullable TypeConverter typeConverter) {

		Class<?> type = descriptor.getDependencyType();

		if (descriptor instanceof StreamDependencyDescriptor streamDependencyDescriptor) {
			Map<String, Object> matchingBeans = findAutowireCandidates(beanName, type, descriptor);
			if (autowiredBeanNames != null) {
				autowiredBeanNames.addAll(matchingBeans.keySet());
			}
			Stream<Object> stream = matchingBeans.keySet().stream()
					.map(name -> descriptor.resolveCandidate(name, type, this))
					.filter(bean -> !(bean instanceof NullBean));
			if (streamDependencyDescriptor.isOrdered()) {
				stream = stream.sorted(adaptOrderComparator(matchingBeans));
			}
			return stream;
		}
		else if (type.isArray()) {
			Class<?> componentType = type.componentType();
			ResolvableType resolvableType = descriptor.getResolvableType();
			Class<?> resolvedArrayType = resolvableType.resolve(type);
			if (resolvedArrayType != type) {
				componentType = resolvableType.getComponentType().resolve();
			}
			if (componentType == null) {
				return null;
			}
```

```java
			}
			Map<String, Object> matchingBeans = findAutowireCandidates(beanName, componentType,
					new MultiElementDescriptor(descriptor));
			if (matchingBeans.isEmpty()) {
				return null;
			}
			if (autowiredBeanNames != null) {
				autowiredBeanNames.addAll(matchingBeans.keySet());
			}
			TypeConverter converter = (typeConverter != null ? typeConverter : getTypeConverter());
			Object result = converter.convertIfNecessary(matchingBeans.values(), resolvedArrayType);
			if (result instanceof Object[] array && array.length > 1) {
				Comparator<Object> comparator = adaptDependencyComparator(matchingBeans);
				if (comparator != null) {
					Arrays.sort(array, comparator);
				}
			}
			return result;
		}
		else if (Collection.class == type || Set.class == type || List.class == type) {
			return resolveMultipleBeanCollection(descriptor, beanName, autowiredBeanNames, typeConverter);
		}
		else if (Map.class == type) {
			return resolveMultipleBeanMap(descriptor, beanName, autowiredBeanNames, typeConverter);
		}
		return null;
```

`@Value` 是 AABPP 的另一条注解通路：`QualifierAnnotationAutowireCandidateResolver.getSuggestedValue` 用 `AnnotatedElementUtils.getMergedAnnotationAttributes` 在 descriptor 注解中查找 `Value`（字段/参数），若没有则对方法参数查方法上的注解（仅 `void` 返回的 setter 场景才会走 `methodParam.getMethodAnnotations()`）；取出 `value` 后 `doResolveDependency` Step2 处理：字符串先 `resolveEmbeddedValue` 解析 `${...}`（`PropertySourcesPlaceholderConfigurer`/`Environment` 提供的占位符，支持 `${key:default}`；不可解析的占位符可能留在字符串中或抛错取决于配置），再 `evaluateBeanDefinitionString`（`#{}` SpEL，通过 `StandardBeanExpressionResolver`，可访问环境/系统属性/bean 名）并 `TypeConverter` 转成字段/参数类型；`@Value` 与 `@Autowired` 可同时写，但 Step2 一旦有 suggestedValue 就返回，不会走候选 bean 查找；`@Value` 的 `required` 语义：`@Autowired` 不存在时 `isRequired` 只看 `DependencyDescriptor.isRequired()`，若类型是 `Optional`/`@Nullable`/Kotlin nullable 则 false；否则缺失/转换失败会抛异常（如 `IllegalArgumentException` 或 `TypeMismatchException`，经方法/字段注入包 `UnsatisfiedDependencyException`）。`@Value` 不支持直接引用 `@Value` 自身的 bean 名（那是 `@Resource`/Step3 的领域），但 SpEL 内可用 `@beanName` 引用容器 bean（依赖解析仍会受 `@Lazy`/循环影响）；`@Value` 与 `@ConfigurationProperties` 是两套（后者的元数据绑定在 Boot 扩展，SP10 展开）。

## 五、候选筛选与优先级：findAutowireCandidates / determineAutowireCandidate

`findAutowireCandidates(beanName, requiredType, descriptor)` 的第一步是用 `BeanFactoryUtils.beanNamesForTypeIncludingAncestors(this, requiredType, true, descriptor.isEager())` 找“本 factory + 父 factory 中按类型可匹配”的 beanName（`findBeanNamesForTypeIncludingAncestors` 会结合 `getBeanNamesForType`：先看 singleton 实例/`FactoryBean` 产品类型、再查 definitions，`allowEagerInit` 受 `descriptor.isEager()` 影响）；随后遍历 `resolvableDependencies`（`prepareBeanFactory` 注册的 `BeanFactory`/`ResourceLoader`/`ApplicationEventPublisher`/`ApplicationContext` 等），类型兼容的作为候选（`AutowireUtils.resolveAutowiringValue` 处理 `ObjectFactory`/`ObjectProvider` 形式的值）；然后对候选名循环：第一轮 `!isSelfReference(beanName,candidate) && isAutowireCandidate(candidate,descriptor)` 才加入；若结果为空，用 `descriptor.forFallbackMatch()` 做 fallback 匹配（允许 fallback qualifier 行为；对数组/集合/Map 还要求 `matchesBeanName` 或 `hasQualifier`，避免把所有无关 bean 塞进集合）；仍空且非多值时，第二轮允许 self-reference（但 `MultiElementDescriptor` 排除自身）；`addCandidateEntry`：`MultiElementDescriptor` 直接 `descriptor.resolveCandidate` 取实例；已有 singleton 或 ordered `StreamDependencyDescriptor` 也立即取实例；否则只放 `getType(candidateName)` 的 Class，避免提前实例化非 singleton / 尚未选主候选；`isSelfReference` 不仅排除 beanName 自身，还排除以自身为 `factoryBeanName` 的 `@Bean` 方法定义（避免 `@Bean A a(B b)` 自己工厂方法递归）；最后空结果返回空 Map：

```java
	protected Map<String, Object> findAutowireCandidates(
			@Nullable String beanName, Class<?> requiredType, DependencyDescriptor descriptor) {

		String[] candidateNames = BeanFactoryUtils.beanNamesForTypeIncludingAncestors(
				this, requiredType, true, descriptor.isEager());
		Map<String, Object> result = CollectionUtils.newLinkedHashMap(candidateNames.length);
		for (Map.Entry<Class<?>, Object> classObjectEntry : this.resolvableDependencies.entrySet()) {
			Class<?> autowiringType = classObjectEntry.getKey();
			if (autowiringType.isAssignableFrom(requiredType)) {
				Object autowiringValue = classObjectEntry.getValue();
				autowiringValue = AutowireUtils.resolveAutowiringValue(autowiringValue, requiredType);
				if (requiredType.isInstance(autowiringValue)) {
					result.put(ObjectUtils.identityToString(autowiringValue), autowiringValue);
					break;
				}
			}
		}
		for (String candidate : candidateNames) {
			if (!isSelfReference(beanName, candidate) && isAutowireCandidate(candidate, descriptor)) {
				addCandidateEntry(result, candidate, descriptor, requiredType);
			}
		}
		if (result.isEmpty()) {
			boolean multiple = indicatesArrayCollectionOrMap(requiredType);
			// Consider fallback matches if the first pass failed to find anything...
			DependencyDescriptor fallbackDescriptor = descriptor.forFallbackMatch();
			for (String candidate : candidateNames) {
				if (!isSelfReference(beanName, candidate) && isAutowireCandidate(candidate, fallbackDescriptor) &&
						(!multiple || matchesBeanName(candidate, descriptor.getDependencyName()) ||
								getAutowireCandidateResolver().hasQualifier(descriptor))) {
					addCandidateEntry(result, candidate, descriptor, requiredType);
```

```java
				}
			}
			if (result.isEmpty() && !multiple) {
				// Consider self references as a final pass...
				// but in the case of a dependency collection, not the very same bean itself.
				for (String candidate : candidateNames) {
					if (isSelfReference(beanName, candidate) &&
							(!(descriptor instanceof MultiElementDescriptor) || !beanName.equals(candidate)) &&
							isAutowireCandidate(candidate, fallbackDescriptor)) {
						addCandidateEntry(result, candidate, descriptor, requiredType);
					}
				}
			}
		}
		return result;
	}
```

`determineAutowireCandidate(candidates, descriptor)` 是“多候选唯一化”的确定性顺序：Step1 `determinePrimaryCandidate`：先找 `isPrimary(beanName,beanInstance)`（`BeanDefinition.primary`，即 `@Primary`/`primary="true"`）；如果出现两个 primary：一个在本地 factory、一个在父 factory 时**本地优先**，同为本地或同为父则抛 `NoUniqueBeanDefinitionException("more than one 'primary' bean found among candidates...")`；一个都没有 primary 时第二遍找唯一 !`isFallback` 候选（`@Fallback` bean 只有在没有非 fallback 候选时才可作为主候选，但同名/qualifier 直接命中仍可能先命中）；Step2 依赖名（字段名/参数名，`descriptor.getDependencyName()`）匹配 beanName 或 alias（`matchesBeanName`）；Step2b qualifier 建议名（`getSuggestedName`，即 `@Qualifier("x")` 的 value）匹配 beanName/alias；Step3 `determineHighestPriorityCandidate`：对每个候选实例取 `getPriority(beanInstance)`（`OrderComparator` 的 `getPriority`，通常是 `AnnotationAwareOrderComparator` 读 `@Priority`/Ordered/`@Order`），取数值**最小**者为最高优先级；若两个候选同为最高优先级抛 `NoUniqueBeanDefinitionException("Multiple beans found with the same highest priority (...) among candidates: ...")`；Step4 `determineDefaultCandidate`：在剩余候选中找 `AutowireUtils.isDefaultCandidate(this,beanName)`（`BeanDefinition.defaultCandidate`/`@Bean(defaultCandidate=true)`，6.2.4+）唯一的候选，多个 defaultCandidate 返回 null；Step5 直接注册的 `resolvableDependencies` 若值出现在候选中则选它；若全部未定返回 null，由调用方 `descriptor.resolveNotUnique(...)` 抛 `NoUniqueBeanDefinitionException` 或按可选集合语义返回 null：

```java
	protected String determineAutowireCandidate(Map<String, Object> candidates, DependencyDescriptor descriptor) {
		Class<?> requiredType = descriptor.getDependencyType();
		// Step 1: check primary candidate
		String primaryCandidate = determinePrimaryCandidate(candidates, requiredType);
		if (primaryCandidate != null) {
			return primaryCandidate;
		}
		// Step 2a: match bean name against declared dependency name
		String dependencyName = descriptor.getDependencyName();
		if (dependencyName != null) {
			for (String beanName : candidates.keySet()) {
				if (matchesBeanName(beanName, dependencyName)) {
					return beanName;
				}
			}
		}
		// Step 2b: match bean name against qualifier-suggested name
		String suggestedName = getAutowireCandidateResolver().getSuggestedName(descriptor);
		if (suggestedName != null) {
			for (String beanName : candidates.keySet()) {
				if (matchesBeanName(beanName, suggestedName)) {
					return beanName;
				}
			}
		}
		// Step 3: check highest priority candidate
		String priorityCandidate = determineHighestPriorityCandidate(candidates, requiredType);
		if (priorityCandidate != null) {
			return priorityCandidate;
		}
		// Step 4: pick unique default-candidate
		String defaultCandidate = determineDefaultCandidate(candidates);
		if (defaultCandidate != null) {
			return defaultCandidate;
		}
		// Step 5: pick directly registered dependency
		for (Map.Entry<String, Object> entry : candidates.entrySet()) {
			String candidateName = entry.getKey();
```

```java
	protected String determinePrimaryCandidate(Map<String, Object> candidates, Class<?> requiredType) {
		String primaryBeanName = null;
		// First pass: identify unique primary candidate
		for (Map.Entry<String, Object> entry : candidates.entrySet()) {
			String candidateBeanName = entry.getKey();
			Object beanInstance = entry.getValue();
			if (isPrimary(candidateBeanName, beanInstance)) {
				if (primaryBeanName != null) {
					boolean candidateLocal = containsBeanDefinition(candidateBeanName);
					boolean primaryLocal = containsBeanDefinition(primaryBeanName);
					if (candidateLocal == primaryLocal) {
						String message = "more than one 'primary' bean found among candidates: " + candidates.keySet();
						logger.trace(message);
						throw new NoUniqueBeanDefinitionException(requiredType, candidates.size(), message);
					}
					else if (candidateLocal) {
						primaryBeanName = candidateBeanName;
					}
				}
				else {
					primaryBeanName = candidateBeanName;
				}
			}
		}
		// Second pass: identify unique non-fallback candidate
		if (primaryBeanName == null) {
			for (String candidateBeanName : candidates.keySet()) {
				if (!isFallback(candidateBeanName)) {
					if (primaryBeanName != null) {
						return null;
					}
					primaryBeanName = candidateBeanName;
				}
			}
		}
		return primaryBeanName;
	}
```

顺序上要注意：**Primary 优先于名字/Qualifier 名优先于 @Priority 优先于 defaultCandidate**；但 Step3 的 `usesStandardBeanLookup`（字段/参数名匹配）在 `doResolveDependency` 中间可能更早短路（且还要求 `!fallback`、`!hasPrimaryConflict`），因此“字段名与 beanName 相同但另有 @Primary”时，`hasPrimaryConflict` 会阻止快捷名匹配，最终走候选筛选由 @Primary 决定；`@Qualifier` 名称与 beanName 相同时通常直接命中该 bean，即使它不是 defaultCandidate（Qualifier resolver 下 `checked==TRUE` 即可）。`@Fallback` 与 6.2 的 `defaultCandidate` 是两个不同概念：`@Fallback` 标记 bean 在“同一类型有多个普通候选、无 primary”时让非 fallback 优先；`defaultCandidate=false`（6.2.4+）则让 bean 在“无 qualifier 匹配”时不被当成默认候选，但被 `@Qualifier`/名字明确命中时仍可使用；`@Order`/`@Priority` 不会替你选定唯一 bean（只用于排序/最高优先级比较），多候选无 Primary/名字/Qualifier/Priority/defaultCandidate 仍会抛 `NoUniqueBeanDefinitionException`；`resolvableDependencies` 的候选在 Step1~4 之后才兜底，主要对应容器基础对象注入。

## 六、@Qualifier/@Primary/@Priority/@Fallback/@Lazy 与 @Resource 对比

`QualifierAnnotationAutowireCandidateResolver` 的 `isAutowireCandidate(BeanDefinitionHolder bdHolder, DependencyDescriptor descriptor)` 首先调 super（`GenericTypeAwareAutowireCandidateResolver` 检查 `BeanDefinition` 自身 `autowireCandidate`、`FactoryBean` 泛型类型匹配、目标类型与候选类型兼容、代理目标类型等）；然后 `checkQualifiers(bdHolder, descriptor.getAnnotations())`：对每个注解跳过 plain Java 注解，若注解类型是 qualifier（默认 `@Qualifier` + 可用时的 `jakarta.inject.Qualifier`/`javax.inject.Qualifier`）则 `checkQualifier` 按注解属性匹配 beanDefinition 的 qualifier 元数据；若不是直接 qualifier 或直接 qualifier 未匹配，则检查注解的元注解是否含 qualifier（支持自定义 `@MyQualifier` meta-annotation；对 meta 注解，如果 `@Qualifier` 有 value 又未匹配则 fallback 到元注解匹配，否则直接 false）；`checkQualifier` 若 beanDefinition 没有对应 qualifier，则对 `@Qualifier` 的 `value`（String）尝试匹配 beanName/alias（因此 `@Qualifier("foo")` 可命中名为 foo 的 bean，即使它没标注 qualifier）；最终 `checked==TRUE` 接受；`checked==FALSE` 拒绝；`checked==null`（注入点没有 qualifier）时看 `RootBeanDefinition.isDefaultCandidate()`（默认 true；`@Bean(defaultCandidate=false)` 时为 false）。方法参数还会在返回值类型为 void 的 setter 方法上检查方法级注解（`@Qualifier`/`@Lazy` 写在 setter 方法上）；`@Autowired` 字段/参数上的 `@Qualifier` 与 `@Lazy` 都在 `descriptor.getAnnotations()` 中，构造器参数在 `MethodParameter` 注解中：

```java
	public boolean isAutowireCandidate(BeanDefinitionHolder bdHolder, DependencyDescriptor descriptor) {
		if (!super.isAutowireCandidate(bdHolder, descriptor)) {
			return false;
		}
		Boolean checked = checkQualifiers(bdHolder, descriptor.getAnnotations());
		if (checked != Boolean.FALSE) {
			MethodParameter methodParam = descriptor.getMethodParameter();
			if (methodParam != null) {
				Method method = methodParam.getMethod();
				if (method == null || void.class == method.getReturnType()) {
					Boolean methodChecked = checkQualifiers(bdHolder, methodParam.getMethodAnnotations());
					if (methodChecked != null && checked == null) {
						checked = methodChecked;
					}
				}
			}
		}
		return (checked == Boolean.TRUE ||
				(checked == null && ((RootBeanDefinition) bdHolder.getBeanDefinition()).isDefaultCandidate()));
	}

	/**
	 * Match the given qualifier annotations against the candidate bean definition.
	 * @return {@code false} if a qualifier has been found but not matched,
	 * {@code true} if a qualifier has been found and matched,
	 * {@code null} if no qualifier has been found at all
	 */
```

```java
	protected Boolean checkQualifiers(BeanDefinitionHolder bdHolder, Annotation[] annotationsToSearch) {
		boolean qualifierFound = false;
		if (!ObjectUtils.isEmpty(annotationsToSearch)) {
			SimpleTypeConverter typeConverter = new SimpleTypeConverter();
			for (Annotation annotation : annotationsToSearch) {
				Class<? extends Annotation> type = annotation.annotationType();
				if (isPlainJavaAnnotation(type)) {
					continue;
				}
				boolean checkMeta = true;
				boolean fallbackToMeta = false;
				if (isQualifier(type)) {
					qualifierFound = true;
					if (!checkQualifier(bdHolder, annotation, typeConverter)) {
						fallbackToMeta = true;
					}
					else {
						checkMeta = false;
					}
				}
				if (checkMeta) {
					boolean foundMeta = false;
					for (Annotation metaAnn : type.getAnnotations()) {
						Class<? extends Annotation> metaType = metaAnn.annotationType();
						if (isPlainJavaAnnotation(metaType)) {
							continue;
						}
						if (isQualifier(metaType)) {
							qualifierFound = true;
							foundMeta = true;
							// Only accept fallback match if @Qualifier annotation has a value...
							// Otherwise, it is just a marker for a custom qualifier annotation.
							if ((fallbackToMeta && ObjectUtils.isEmpty(AnnotationUtils.getValue(metaAnn))) ||
									!checkQualifier(bdHolder, metaAnn, typeConverter)) {
								return false;
							}
						}
```

```java
	public boolean isRequired(DependencyDescriptor descriptor) {
		if (!super.isRequired(descriptor)) {
			return false;
		}
		Autowired autowired = descriptor.getAnnotation(Autowired.class);
		return (autowired == null || autowired.required());
	}

	/**
	 * Determine whether the given dependency declares a qualifier annotation.
	 * @see #isQualifier(Class)
	 * @see Qualifier
	 */
	@Override
	public boolean hasQualifier(DependencyDescriptor descriptor) {
		for (Annotation annotation : descriptor.getAnnotations()) {
			if (isQualifier(annotation.annotationType())) {
				return true;
			}
		}
		MethodParameter methodParam = descriptor.getMethodParameter();
		if (methodParam != null) {
			Method method = methodParam.getMethod();
			if (method == null || void.class == method.getReturnType()) {
				for (Annotation annotation : methodParam.getMethodAnnotations()) {
					if (isQualifier(annotation.annotationType())) {
						return true;
					}
				}
			}
		}
		return false;
	}
```

```java
	public String getSuggestedName(DependencyDescriptor descriptor) {
		for (Annotation annotation : descriptor.getAnnotations()) {
			if (isQualifier(annotation.annotationType())) {
				Object value = AnnotationUtils.getValue(annotation);
				if (value instanceof String str) {
					return str;
				}
			}
		}
		return null;
	}

	/**
	 * Determine whether the given dependency declares a value annotation.
	 * @see Value
	 */
	@Override
	@Nullable
	public Object getSuggestedValue(DependencyDescriptor descriptor) {
		Object value = findValue(descriptor.getAnnotations());
		if (value == null) {
			MethodParameter methodParam = descriptor.getMethodParameter();
			if (methodParam != null) {
				value = findValue(methodParam.getMethodAnnotations());
			}
		}
		return value;
	}
```

`@Lazy` 与 `@Primary`/`@Priority`/`@Fallback`：`@Primary` 是 `BeanDefinition.primary` 开关，可写在 `@Bean`/`@Component`/XML `primary="true"`，决定同类型多候选的第一优先级；`@Priority`（`jakarta.annotation.Priority`）由 `AnnotationAwareOrderComparator` 读取，数值越小优先级越高，与 `Ordered`/`@Order` 一起用于 `determineHighestPriorityCandidate`（`@Priority` 通常用于选择，`@Order` 对集合排序也生效）；`@Fallback` 是 Spring 6 的 bean 定义标记（`fallback=true`），用于“普通候选存在时不要选我”的兜底 bean；`defaultCandidate=false` 是 6.2.4+ 的 unqualified candidate 控制；`@Lazy`（`org.springframework.context.annotation.Lazy`）在注入点（字段、方法参数、void setter 方法）上由 `ContextAnnotationAutowireCandidateResolver` 识别：`isLazy` 检查参数注解的元注解是否含 `@Lazy`（`AnnotationUtils.getAnnotation(ann, Lazy.class)`）及 `value`；命中后 `getLazyResolutionProxyIfNecessary` → `buildLazyResolutionProxy` 构建 `TargetSource` 为 `LazyDependencyTargetSource(dlbf,descriptor,beanName)` 的 `ProxyFactory`：依赖类型为接口就 `addInterface`（JDK 代理），否则 CGLIB 代理；代理调用方法才 `doResolveDependency`，目标为 null 时 Map/List/Set/Collection 分别返回 `emptyMap/emptyList/emptySet/emptySet`（并根据目标类型包 unmodifiable），否则抛 `NoSuchBeanDefinitionException("Optional dependency not present for lazy injection point")`；若自动装配到的 beanName 都仍是 singleton，会缓存 target；`beanName != null` 时对每个 autowiredBeanName 调 `registerDependentBean`；`@Lazy` 代理适用于字段/方法参数，不替代 `@Autowired`（可 `@Lazy @Autowired`）；构造器参数 `@Lazy` 也可生成代理，从而打破构造器循环依赖中的“提前初始化”问题（SP4）：

```java
	@Override
	@Nullable
	public Object getLazyResolutionProxyIfNecessary(DependencyDescriptor descriptor, @Nullable String beanName) {
		return (isLazy(descriptor) ? buildLazyResolutionProxy(descriptor, beanName) : null);
	}

	@Override
	@Nullable
	public Class<?> getLazyResolutionProxyClass(DependencyDescriptor descriptor, @Nullable String beanName) {
		return (isLazy(descriptor) ? (Class<?>) buildLazyResolutionProxy(descriptor, beanName, true) : null);
	}

	protected boolean isLazy(DependencyDescriptor descriptor) {
		for (Annotation ann : descriptor.getAnnotations()) {
			Lazy lazy = AnnotationUtils.getAnnotation(ann, Lazy.class);
			if (lazy != null && lazy.value()) {
				return true;
			}
		}
		MethodParameter methodParam = descriptor.getMethodParameter();
		if (methodParam != null) {
			Method method = methodParam.getMethod();
			if (method == null || void.class == method.getReturnType()) {
				Lazy lazy = AnnotationUtils.getAnnotation(methodParam.getAnnotatedElement(), Lazy.class);
				if (lazy != null && lazy.value()) {
					return true;
				}
			}
		}
		return false;
	}
```

```java
	protected Object buildLazyResolutionProxy(DependencyDescriptor descriptor, @Nullable String beanName) {
		return buildLazyResolutionProxy(descriptor, beanName, false);
	}

	private Object buildLazyResolutionProxy(
			DependencyDescriptor descriptor, @Nullable String beanName, boolean classOnly) {

		if (!(getBeanFactory() instanceof DefaultListableBeanFactory dlbf)) {
			throw new IllegalStateException("Lazy resolution only supported with DefaultListableBeanFactory");
		}

		TargetSource ts = new LazyDependencyTargetSource(dlbf, descriptor, beanName);

		ProxyFactory pf = new ProxyFactory();
		pf.setTargetSource(ts);
		Class<?> dependencyType = descriptor.getDependencyType();
		if (dependencyType.isInterface()) {
			pf.addInterface(dependencyType);
		}
		ClassLoader classLoader = dlbf.getBeanClassLoader();
		return (classOnly ? pf.getProxyClass(classLoader) : pf.getProxy(classLoader));
	}
```

```java
	 * type declaration in Kotlin.
	 */
	public boolean isRequired() {
		if (!this.required) {
			return false;
		}

		if (this.field != null) {
			return !(this.field.getType() == Optional.class || hasNullableAnnotation() ||
					(KotlinDetector.isKotlinReflectPresent() &&
							KotlinDetector.isKotlinType(this.field.getDeclaringClass()) &&
							KotlinDelegate.isNullable(this.field)));
		}
		else {
			return !obtainMethodParameter().isOptional();
		}
	}

```

最后对比 `@Resource` 与 `@Inject`：`@Resource` 是 Jakarta Annotations（`jakarta.annotation.Resource`），由 `CommonAnnotationBeanPostProcessor` 处理，规则是 `name` 属性优先，没有 name 则用字段名/属性名作为 beanName；若按名找不到或没指定名字，再按类型匹配；支持 `type` 属性；找不到时抛出 `CommonAnnotationBeanPostProcessor` 的 `BeanCreationException` 信息（“Resource not found...”类），`@PostConstruct`/`@PreDestroy` 也由该 BPP 作为 `InitDestroyAnnotationBeanPostProcessor` 处理（SP2 生命周期）；`@Inject`（`jakarta.inject.Inject` 或 `javax.inject.Inject` 若存在）被 AABPP 加入 `autowiredAnnotationTypes`，语义是 JSR-330 构造器/字段/方法注入，required 默认 true 且没有 Spring `required` 属性，qualifier 可用 `jakarta.inject.Named`/自定义 JSR-330 qualifier（`QualifierAnnotationAutowireCandidateResolver` 支持 `jakarta.inject.Qualifier`）；`@Resource`/`@Inject` 与 `@Autowired` 都走 `DefaultListableBeanFactory.resolveDependency`（资源注入走 `CommonAnnotationBeanPostProcessor` 自己的 `ResourceElement`，按 name 匹配后仍调用 `beanFactory.resolveDependency`/`getBean`），但入口元数据处理器、找不到时的报错信息与 name/type 优先级不同；`@Value` 属于 AABPP（Value 注解）而 `@ConfigurationProperties` 属于 Boot 的绑定机制（SP10）。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **AABPP**：默认注解集合 `@Autowired`、`@Value`（可用时加 `jakarta/javax.inject.Inject`）；`requiredParameterName="required"`、`requiredParameterValue=true`；`order=Ordered.LOWEST_PRECEDENCE-2`；实现 `SmartInstantiationAwareBeanPostProcessor`/`MergedBeanDefinitionPostProcessor`/`PriorityOrdered`/`BeanFactoryAware`；`postProcessMergedBeanDefinition` 发现/登记 externally managed config members 并清 singleton 候选缓存；`postProcessProperties` 执行 `metadata.inject`，非 `BeanCreationException` 异常包 `BeanCreationException("Injection of autowired dependencies failed")`；字段/方法扫描忽略 static、方法 0 参、bridge；字段 value 非 null 才 set；方法任一参数 null 且 `!required && !methodParam.isOptional()` 则跳过方法；`@Value`/`@Inject` 无 `required` 属性时默认 required=true；`Optional`/`@Nullable`/Kotlin nullable 使 `descriptor.isRequired()` false；单候选 `ShortcutDependencyDescriptor` 缓存；`registerDependentBeans`。
- **构造器**：`determineCandidateConstructors`：多 required 抛 `Invalid autowire-marked constructor(s)...`；optional+默认构造器时默认构造器作 fallback；无注解单一有参构造器隐式候选；无候选返回 null；缓存 `candidateConstructorsCache`；`autowireConstructor`：`constructorArgumentLock` 缓存 `resolvedConstructorOrFactoryMethod`/`constructorArgumentsResolved`/prepared args；显式参数优先；`createArgumentArray` 显式 `constructor-arg` 优先否则 `ConstructorDependencyDescriptor`+`resolveAutowiredArgument`；`fallback=true`（单一构造器/工厂方法）时 NoSuchBeanDefinition 对数组/Collection/Map 返回空；失败候选变 `UnsatisfiedDependencyException` 并试下一个；`AutowireUtils.sortConstructors`、`typeDiffWeight`/`assignabilityWeight`、`lenientConstructorResolution=true`；全失败抛 `Could not resolve matching constructor on bean class...`；`InjectionPoint` 参数由 `currentInjectionPoint` 提供；`@Bean` 方法参数同用该机制。
- **resolveDependency/doResolveDependency**：`resolveDependency`：`initParameterNameDiscovery`→`Optional`→`createOptionalDependency`；`ObjectFactory`/`ObjectProvider`→`DependencyObjectProvider`；`jakarta.inject.Provider`→`Jsr330Factory`；`supportsLazyResolution()`→`@Lazy` proxy；否则 `doResolveDependency` 六步：`resolveShortcut`→`getSuggestedValue`（`@Value` `${}`/`#{}`/转换）→`usesStandardBeanLookup`（依赖名/qualifier 名匹配）→`resolveMultipleBeans`→`findAutowireCandidates`（空且 required 抛 `NoSuchBeanDefinitionException` 或 `BeanNotOfRequiredTypeException`）→单候选/`determineAutowireCandidate`→Class 候选 `resolveCandidate`/`getBean`（NullBean required 抛）；最终 `ClassUtils.isAssignableValue` 不匹配抛 `BeanNotOfRequiredTypeException`；`usesStandardBeanLookup` 默认仅 `DependencyDescriptor` 类本身 true（`ConstructorDependencyDescriptor` 走全量筛选）；`doResolveDependency` 多候选无解→`NoUniqueBeanDefinitionException`。
- **多值**：`resolveMultipleBeans`：Stream（ordered 排序）/数组/Collection/Set/List/`Map<String,V>`；数组/List 多元素按 `adaptDependencyComparator`（`AnnotationAwareOrderComparator`+FactoryBean order source）排序；Map key 必须 String 且 key=beanName；自定义 Collection/Map 走 fallback；空集合且 required 抛异常（需 `required=false`/Optional/可空）；`MultiElementDescriptor` 直接实例化候选；`@Qualifier` 逐候选过滤；`@Value` 支持 `${key:default}` 和 SpEL `#{}`，与 `@Autowired` 同在时 suggestedValue 先返回。
- **候选/优先级**：`findAutowireCandidates`：`beanNamesForTypeIncludingAncestors`（含父工厂、`allowEagerInit=descriptor.isEager()`）+`resolvableDependencies`；首轮非 self 且 `isAutowireCandidate`；空时 `forFallbackMatch()`（数组/集合/Map 额外要求名字/qualifier）；仍空且非多值允许 self-reference；`addCandidateEntry` 对 MultiElement/singleton/ordered stream 取实例否则只存类型；`determineAutowireCandidate`：Primary（同级多 primary 抛 `more than one 'primary' bean found...`；无 primary 取唯一非 fallback）→依赖名/别名→qualifier suggestedName/别名→`@Priority/Ordered` 最高优先级（值最小；并列最高抛 `Multiple beans found with the same highest priority...`）→唯一 `defaultCandidate`（6.2.4+）→`resolvableDependencies`→null；`@Order` 只排序/优先级，不消歧；`@Fallback` 是候选标记，`defaultCandidate=false` 只关无 qualifier 默认候选资格。
- **Qualifier/Lazy/Resource**：`QualifierAnnotationAutowireCandidateResolver`：qualifier 类型默认 `@Qualifier`+可用 `jakarta/javax.inject.Qualifier`；`isAutowireCandidate` 先 super（泛型/类型/autowireCandidate/代理），再 `checkQualifiers`（直接 qualifier 属性匹配，meta 注解规则，void setter 方法级注解；`@Qualifier("foo")` 无 qualifier 元数据时按 beanName/alias 回退）；true 接受、false 拒绝、null 看 `RootBeanDefinition.isDefaultCandidate()`（默认 true）；`isRequired` 看 `descriptor.isRequired()` 与 `@Autowired.required()`；`getSuggestedName` 取 qualifier 值，`getSuggestedValue` 取 `@Value` 值；`ContextAnnotationAutowireCandidateResolver`：注入点 `@Lazy` → `buildLazyResolutionProxy`（`ProxyFactory`+`LazyDependencyTargetSource`，接口 JDK/非接口 CGLIB，首次方法调用 `doResolveDependency`，null 时 Map/List/Set/Collection 返回空 unmodifiable 集合否则抛 `Optional dependency not present for lazy injection point`，全 singleton 缓存 target）；`@Primary`=`primary`、`@Priority` 比较器读取、`@Fallback`=`fallback`、`@Lazy` 在 bean 上=lazyInit；`@Resource` 由 `CommonAnnotationBeanPostProcessor` 处理（name 属性/字段名优先，再按 type，`@PostConstruct/@PreDestroy` 同 BPP）；`@Inject` 由 AABPP 支持但无 required 属性；`@Value` 由 AABPP 处理；`@ConfigurationProperties` 属 Boot（SP10）。

### 7.2 排障清单

- **NoSuchBeanDefinitionException/UnsatisfiedDependencyException**：先看 `InjectionPoint`/`beanName`；确认 bean 是否注册/被 `@Conditional`/profile 跳过/被覆盖、是否在父子容器可见范围（`findAutowireCandidates` 会查 ancestors）、类型是否与接口/代理/FactoryBean 产品匹配（`BeanNotOfRequiredTypeException`）；构造器注入多构造器未标 `@Autowired` 会走默认无参失败或 `Could not resolve matching constructor...`，多 required 抛 `Invalid autowire-marked constructor(s)...`；`@Autowired List/Map` 无候选且 required 会抛 `NoSuchBeanDefinitionException`，空集合需求用 `@Autowired(required=false)`/Optional/`@Nullable`；`@Value` 失败看占位符未解析、SpEL 异常、类型转换（`TypeMismatchException`/`IllegalArgumentException`）在 BeanCreationException cause 链中。
- **NoUniqueBeanDefinitionException/选错候选**：列出该类型全部候选（注入 `List<T>`/`Map<String,T>` 或 `getBeansOfType`）；按顺序排查：多个 `@Primary`（同级异常 `more than one 'primary' bean found...`，父/本地各一时本地优先）；依赖名/字段名/参数名或 `@Qualifier` value 命中某个 beanName/alias；`@Priority` 并列最高（`Multiple beans found with the same highest priority...`）；多个 `defaultCandidate`（`defaultCandidate=false` 可排除）；`@Order` 不消歧只排序/比较优先级；`@Fallback` 仅在无普通候选时生效；修复用 `@Qualifier("name")`/`@Primary`/精确泛型/避免字段名与 beanName 意外相同（Step3/依赖名优先于优先级）。
- **@Qualifier/泛型/@Lazy**：`@Qualifier` 需标在字段/参数（或 void setter 方法）上，支持自定义 meta-qualifier；属性值需匹配 BeanDefinition qualifier 元数据（不是注解 toString），无 qualifier 元数据时才回退 beanName/alias；泛型由 `ResolvableType` 匹配（`List<User>` 与 `List<Order>` 不同）；`@Lazy` 注入点生成代理，接口→JDK、类→CGLIB（final 类失败），首次调用才解析，缺 bean 在调用时才抛（Map/List/Set/Collection 返回空集合，其他抛 `Optional dependency not present for lazy injection point`）；`@Lazy` 不影响 `Optional`/`ObjectProvider` 的分派顺序；`@Lazy` 在 bean 定义/类上是延迟初始化，不是代理；`@Lazy` 代理与 AOP/@Transactional 代理叠加要注意顺序（SP5/SP7）。
- **构造器/循环依赖/`@Bean` 参数**：构造器注入在 `createBeanInstance`，A↔B 的构造器循环通常无解（SP4；字段/setter 才可能用 early reference）；`@Lazy` 构造器参数可打破；`@Bean` 方法参数自动注入（无需 `@Autowired`），支持 `@Qualifier`/`@Value`/`@Lazy`，但 `@Autowired(required=false)` 不作用于工厂方法参数（`ConstructorDependencyDescriptor` required=true）；`@Bean` 方法多工厂方法/参数不匹配会 `UnsatisfiedDependencyException`/`Could not resolve matching constructor...`；`InjectionPoint` 参数取 `currentInjectionPoint`，不在容器构造/普通调用上下文时抛 `No current InjectionPoint available`。
- **@Autowired 生命周期/自定义细节**：字段/方法注入在 `postProcessProperties`，早于 `@PostConstruct`/`afterPropertiesSet`；字段注入跳过 setter/final/不变式，优先构造器注入；`@Autowired` 静态字段/方法忽略；XML `<property>` 同名时 AABPP 的 `shouldInject` 对方法跳过（字段仍会注入，随后 property 值可能覆盖）；`InjectionMetadata.checkConfigMembers` 避免重复注入；`ShortcutDependencyDescriptor` 缓存单候选名，若定义被覆盖，`resolveCachedArgument` 捕获 `BeansException` 后失效重解析；`@Autowired` 字段与 `@Value`/`@Autowired` 共存时 `@Value` 值先返回；`@Resource` 需 Jakarta Annotations 才有 `CommonAnnotationBeanPostProcessor`，Spring 6 应使用 `jakarta.annotation.Resource`（`javax` 不一定注册）；`@Inject` 没有 Spring `required`。
- **6.2 新特性**：`defaultCandidate`（`BeanDefinition.defaultCandidate`，默认 true；`@Bean(defaultCandidate=false)` 使无 qualifier 依赖不选它，但显式 qualifier/名字仍可命中；`determineDefaultCandidate` 在优先级之后兜底）；`@Fallback`（`BeanDefinition.fallback`，默认 false，普通候选存在时不选 fallback）；`usesStandardBeanLookup`/`supportsLazyResolution` 钩子；`ConstructorDependencyDescriptor` 单一构造器/工厂方法的空数组/空集合/空 Map fallback；`determineHighestPriorityCandidate` 读取 `@Priority`（通过 `AnnotationAwareOrderComparator`）。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| @Autowired 谁处理/发生在哪？ | `AutowiredAnnotationBeanPostProcessor`（`SmartInstantiationAwareBeanPostProcessor`+`MergedBeanDefinitionPostProcessor`+`PriorityOrdered`，order=LOWEST_PRECEDENCE-2，默认 @Autowired/@Value + 可用 @Inject）；`postProcessMergedBeanDefinition` 发现 `InjectionMetadata`（字段/方法，忽略 static，字段先于方法/子类优先）；`postProcessProperties` 执行字段/方法注入；构造器注入在 `createBeanInstance`→`determineCandidateConstructors`→`ConstructorResolver.autowireConstructor`；字段/方法在 `populateBean` 的 `postProcessProperties`，早于 `@PostConstruct`/`afterPropertiesSet`；构造器多 required 报 `Invalid autowire-marked constructor(s)...`，单有参构造器隐式候选，默认构造器作 optional fallback。 |
| 构造器注入如何选/解析参数？ | `autowireConstructor` 用 `constructorArgumentLock` 缓存；候选排序 `AutowireUtils.sortConstructors`；`createArgumentArray`：显式 `constructor-arg` 优先，缺失走 `ConstructorDependencyDescriptor`+`resolveAutowiredArgument`；`fallback=true` 仅单一构造器/工厂方法，缺失 NoSuch 对数组/Collection/Map 给空；失败候选 Unsatisfied 重试；`typeDiffWeight`/`assignabilityWeight` 最小、lenient 默认 true；无匹配抛 `Could not resolve matching constructor on bean class...`；`InjectionPoint` 用 `currentInjectionPoint`；`@Bean` 参数走同一机制（required 恒 true）。 |
| resolveDependency/doResolveDependency 与多值？ | `resolveDependency`：Optional→`createOptionalDependency`；ObjectFactory/ObjectProvider→`DependencyObjectProvider`；jakarta.inject.Provider→Jsr330Factory；supportsLazyResolution→@Lazy proxy；否则 `doResolveDependency`：shortcut→@Value suggestedValue（`${}`+SpEL+转换）→usesStandardBeanLookup（名字/qualifier 匹配）→resolveMultipleBeans（Stream/数组/Collection/Set/List/Map<String,V>，排序 comparator，Map key=beanName，空且 required 抛异常；`MultiElementDescriptor` 取实例）→findAutowireCandidates（ancestors+resolvableDependencies，fallback/self）→单/多候选 `determineAutowireCandidate`→Class resolveCandidate/getBean（NullBean required 抛）；最终类型不匹配 `BeanNotOfRequiredTypeException`；多候选无主 `NoUniqueBeanDefinitionException`。 |
| 优先级/Qualifier/@Lazy/@Resource？ | `determineAutowireCandidate`：Primary（唯一，本地>父；无 primary 唯一非 fallback）→依赖名/alias→qualifier suggestedName/alias→@Priority/Ordered 最高（小值优先、并列最高抛）→唯一 defaultCandidate（6.2.4+）→resolvableDependencies→null；@Order 只排序/比较；Qualifier resolver：泛型/类型/autowireCandidate→checkQualifiers（属性匹配、meta、void setter、@Qualifier value 回退 name/alias；true 接受/false 拒绝/null 看 isDefaultCandidate 默认 true）；@Autowire required + descriptor.isRequired（Optional/@Nullable false）；@Lazy 注入点→ProxyFactory+LazyDependencyTargetSource，接口 JDK/类 CGLIB，首次调用 resolve，null 时集合给空否则抛 `Optional dependency not present...`；@Resource 由 CommonAnnotationBeanPostProcessor（name 优先再 type）；@Inject 由 AABPP 无 required。 |
| 常见异常/坑？ | `UnsatisfiedDependencyException`（InjectionPoint+cause：NoSuch/NoUnique/TypeMismatch）；`NoSuchBeanDefinitionException`（缺 bean/条件跳过/空集合 required/构造参数多工厂不合）；`NoUniqueBeanDefinitionException`（多个 primary/并列最高优先级/多候选无主，消息列候选）；`BeanNotOfRequiredTypeException`（代理/FactoryBean 类型不符）；`Could not resolve matching constructor on bean class...`（构造器参数不匹配/多构造器未标 @Autowired）；`Invalid autowire-marked constructor(s)...`；`@Autowired` 字段 NPE（required=false/Optional 缺失）；字段名与 beanName 同名抢先；@Lazy 缺失首次调用才抛；@Resource 需 `jakarta.annotation.Resource`；@Inject 无 required；静态成员忽略；final 字段应构造器注入。 |
| 6.2 变化/其它？ | 6.2.4+ `defaultCandidate`（默认 true，`@Bean(defaultCandidate=false)` 仅影响无 qualifier 默认候选；`determineDefaultCandidate` 在优先级后）、`@Fallback`（fallback bean 在普通候选存在时不选）、`usesStandardBeanLookup`/`supportsLazyResolution`；`ConstructorDependencyDescriptor` fallback 空数组/集合/Map；`@Value` 支持 `${key:default}` 与 SpEL `#{}`；`@Bean` 工厂参数自动解析；`@Autowired` 与 XML property 冲突时方法跳过、字段先注入再应用 property；`InjectionMetadata.checkConfigMembers` 防重复；`ShortcutDependencyDescriptor` 缓存失效重解析；`@ConfigurationProperties` 属 Boot（SP10）。 |

## 八、写在最后

SP3 的线索可以压缩成一条链：**AABPP 发现注入元数据**（`@Autowired/@Value/@Inject`，`InjectionMetadata` + `AutowiredFieldElement/AutowiredMethodElement`，构造器 `determineCandidateConstructors`）→**构造器/工厂方法注入**（`ConstructorResolver.autowireConstructor/instantiateUsingFactoryMethod`，`createArgumentArray`/`resolveAutowiredArgument`，单构造器/工厂方法空数组回退）→**普通依赖解析**（`DefaultListableBeanFactory.resolveDependency` 对 Optional/ObjectFactory/ObjectProvider/Provider/@Lazy 分派，`doResolveDependency` 的 shortcut→@Value→名字快捷→多值→候选→单/多选→resolve 六步）→**候选过滤与唯一化**（`findAutowireCandidates` 的 ancestors/resolvableDependencies、fallback、self 规则，`determineAutowireCandidate` 的 Primary→name→Qualifier→Priority→defaultCandidate→resolvable；`QualifierAnnotationAutowireCandidateResolver` 的 qualifier/类型/默认候选判定与 `ContextAnnotationAutowireCandidateResolver` 的 @Lazy 代理）→**多值/特殊形态**（List/Set/Map/数组/Stream、`MultiElementDescriptor`、排序、空候选 required 语义、`Optional/ObjectProvider` 惰性句柄）；下一篇 SP4 讨论**循环依赖与三级缓存**：`DefaultSingletonBeanRegistry` 的 `singletonObjects`/`singletonFactories`/`earlySingletonObjects`、`getSingleton(name,true)` 何时生成 early reference、`allowCircularReferences`、`allowRawInjectionDespiteWrapping`、构造器 vs 字段/setter 循环差异、`@Lazy` 如何打断、AOP 早期代理的 `getEarlyBeanReference`，并解释为什么 Spring 不能/不应把循环依赖当作设计目标。

> **本文校验**：Spring Framework 6.2.19（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 `AutowiredAnnotationBeanPostProcessor`、`InjectionMetadata`、`ConstructorResolver`、`DefaultListableBeanFactory`、`DependencyDescriptor`、`QualifierAnnotationAutowireCandidateResolver`、`ContextAnnotationAutowireCandidateResolver`、`AutowireCandidateResolver`、`DefaultListableBeanFactory`、`Autowired`、`Value`、`Qualifier`、`Lazy`、`Primary`、`Fallback`、`ObjectProvider`/`ObjectFactory`、`MethodParameter` 等；默认值与细节以 6.2.19 源码为准。
