# Spring 源码深挖 ①/12 · IoC 容器与 BeanDefinition：从 XML/注解到 BeanDefinition，再到 refresh 的容器启动

**Spring Framework 6.2.19 的 IoC 容器可以拆成“定义、注册、合并、实例化边界”四步**：① **容器接口**：`BeanFactory` 只定义 `getBean/containsBean/isSingleton/isPrototype/isTypeMatch/getType/getAliases/getBeanProvider` 和 `&` 前缀（`FACTORY_BEAN_PREFIX="&"` 取 FactoryBean 本体）；`ApplicationContext` 在 `ListableBeanFactory`/`HierarchicalBeanFactory` 基础上再继承 `EnvironmentCapable`、`MessageSource`、`ApplicationEventPublisher`、`ResourcePatternResolver`，所以 ApplicationContext = BeanFactory 能力 + 环境/消息/事件/资源；`DefaultListableBeanFactory` 继承 `AbstractAutowireCapableBeanFactory`，实现 `ConfigurableListableBeanFactory`、`BeanDefinitionRegistry`、`Serializable`，是容器注册与查询 BeanDefinition 的核心实现。**BeanDefinition 是元数据，不是 Bean 实例**：`DefaultListableBeanFactory` 的 `beanDefinitionMap`（`ConcurrentHashMap<String,BeanDefinition>`）与 `beanDefinitionNames`（`ArrayList<String>`）保存定义；`registerBeanDefinition` 负责校验、覆盖判定、放入 map/names 并处理 alias/primary 标记，真正创建对象发生在 `preInstantiateSingletons` 或 `getBean`（SP2 的 Bean 生命周期）。② **BeanDefinition 模型**：`BeanDefinition` 接口声明 `SCOPE_SINGLETON/PROTOTYPE`、`ROLE_APPLICATION/SUPPORT/INFRASTRUCTURE`，以及 `getBeanClassName/getBeanClass`、`getScope/setScope`、`isSingleton/isPrototype`、`isAbstract/isLazyInit`、`getDependsOn`、`isAutowireCandidate`、`isPrimary/isFallback`、`getFactoryBeanName/getFactoryMethodName`、`getConstructorArgumentValues/getPropertyValues`、`getInitMethodName/getDestroyMethodName`、`getRole/getDescription`、`getResolvableType/getResourceDescription/getOriginatingBeanDefinition`、`getQualifiers/getSource/getAttributes` 等；`AbstractBeanDefinition` 默认值：`scope=""`（空串等价默认 singleton，合并时补成 `"singleton"`）、`abstract=false`、`lazyInit` 为 `null`（可继承默认）、`autowireMode=AUTOWIRE_NO`、`autowireCandidate=true`、`defaultCandidate=true`、`primary=false`、`fallback=false`、`factoryBeanName/factoryMethodName=null`、`initMethodNames/destroyMethodNames=null`、`role=ROLE_APPLICATION`、`nonPublicAccessAllowed=true`、`lenientConstructorResolution=true`、`backgroundInit=false`（6.2 的 `@Bean(bootstrap=BACKGROUND)`）、`synthetic=false` 等；实现类：`GenericBeanDefinition`（XML/声明式，`parentName` 可动态改）、`RootBeanDefinition`（运行时合并后的统一视图，也用于 `@Bean`/supplier 等程序化定义，额外缓存 `targetType/factoryMethodReturnType/isFactoryBean/stale`）、`ChildBeanDefinition`（旧式预留 parent）、`AnnotatedGenericBeanDefinition`（`register(Class)`）、`ScannedGenericBeanDefinition`（组件扫描）、`ConfigurationClassBeanDefinition`（`@Bean` 方法，`RootBeanDefinition + AnnotatedBeanDefinition`）。③ **合并**：`AbstractBeanFactory.getMergedBeanDefinition(beanName, bd, containingBd)` 在没有 parent 时复制为 `RootBeanDefinition`（`RootBeanDefinition.cloneBeanDefinition()` 或 `new RootBeanDefinition(bd)`），有 parent 时先递归取父的合并定义，再 `new RootBeanDefinition(pbd)` + `overrideFrom(bd)`（子覆盖父）；scope 为空补 `singleton`；内部 bean 若外层非 singleton，强制继承外层 scope；把 `RootBeanDefinition` 缓存到 `mergedBeanDefinitions`（`containingBd==null` 且 metadata caching 允许时），`registerBeanDefinition` 覆盖已有定义会 `resetBeanDefinition` 清 merged 缓存、销毁 singleton、递归重置以它为 parent 的定义并通知 `MergedBeanDefinitionPostProcessor`；`BeanDefinition` 的 `isSingleton()` 为 scope 是 `singleton` 或空串，`isPrototype()` 仅 scope=`prototype`。④ **注册路径**：XML：`XmlBeanDefinitionReader.doLoadBeanDefinitions` 用 `DocumentLoader` 读 DOM，`DefaultBeanDefinitionDocumentReader.doRegisterBeanDefinitions/parseBeanDefinitions` 区分默认命名空间（import/alias/bean/nested beans）与自定义命名空间；`processBeanDefinition` 调 `BeanDefinitionParserDelegate.parseBeanDefinitionElement`（id/name/aliases、class/parent/scope/abstract/lazy-init/autowire/depends-on/autowire-candidate/primary/init-method/destroy-method/factory-method/factory-bean，以及 constructor-arg/property/qualifier/lookup-method/replaced-method/meta）→`BeanDefinitionReaderUtils.createBeanDefinition` 建 **GenericBeanDefinition** → `parseBeanDefinitionElement` 内部再 `parseBeanDefinitionAttributes`、`parseConstructorArgElements`、`parsePropertyElements`、`parseQualifierElements` → `BeanDefinitionReaderUtils.registerBeanDefinition`（`registry.registerBeanDefinition` + alias）；注解：`AnnotationConfigApplicationContext` 持 `AnnotatedBeanDefinitionReader` 与 `ClassPathBeanDefinitionScanner`，无参构造仅创建它们（并注册注解处理器），`register(Class...)` 或 `scan(...)` 后需 `refresh()`；`AnnotatedBeanDefinitionReader.doRegisterBean` 建 `AnnotatedGenericBeanDefinition`、判 `ConditionEvaluator`、设 `CANDIDATE_ATTRIBUTE=true`、解析 `@Scope`、生成 bean name、`processCommonDefinitionAnnotations`、处理 `@Primary/@Fallback/@Lazy/@Qualifier` 与 customizer、`applyScopedProxyMode`、`registerBeanDefinition`；`AnnotationConfigUtils.registerAnnotationConfigProcessors` 在 Reader 构造时注册 `ConfigurationClassPostProcessor`、`AutowiredAnnotationBeanPostProcessor`、有 Jakarta/JSR-250 时 `CommonAnnotationBeanPostProcessor`、有 JPA 时 `PersistenceAnnotationBeanPostProcessor`、`EventListenerMethodProcessor`、`DefaultEventListenerFactory`（按类路径存在性）；组件扫描：`ClassPathBeanDefinitionScanner.doScan` 调 `findCandidateComponents`（默认 include filter 是 `@Component` 的 `AnnotationTypeFilter`，因 `@Service/@Repository/@Controller` 元标注 `@Component` 也命中；还支持 `@ManagedBean`/`@Named`），逐个解析 scope、生成 bean name（`AnnotationBeanNameGenerator` 优先注解显式 value，否则短类名首字母小写；`@Bean` 默认方法名）、`postProcessBeanDefinition`、`processCommonDefinitionAnnotations`、`applyScopedProxyMode`、注册；`@Bean`/`@Configuration` 由 `ConfigurationClassPostProcessor`（实现 `BeanDefinitionRegistryPostProcessor`、`PriorityOrdered`，`getOrder()` 返回 `Ordered.LOWEST_PRECEDENCE` 但因为在 PriorityOrdered 组中先于普通 BFPP 执行）处理：`postProcessBeanDefinitionRegistry` 只允许一次、`processConfigBeanDefinitions` 收集候选→`ConfigurationClassParser.parse` 解析 `@ComponentScan/@Import/@ImportResource/@PropertySource/@Bean` 等→`ConfigurationClassBeanDefinitionReader` 为每个 `@Bean` 方法注册 `ConfigurationClassBeanDefinition`（实例方法 `factoryBeanName`=配置类 bean name、`factoryMethodName`=方法名；静态方法只设 factory method、bean class 为配置类；`autowireMode=AUTOWIRE_CONSTRUCTOR`，处理 `@Bean` 的 name/autowireCandidate/defaultCandidate/bootstrap/initMethod/destroyMethod、`@Scope` proxyMode 等）；`postProcessBeanFactory` 调 `enhanceConfigurationClasses`：对 `full` 配置类用 `ConfigurationClassEnhancer.enhance` 生成 CGLIB 子类（`@Configuration(proxyBeanMethods=true)` 默认 full；`proxyBeanMethods=false`、仅 `@Component` 等是 lite，不增强），并注册 `ImportAwareBeanPostProcessor`。⑤ **refresh 启动模板**：`AbstractApplicationContext.refresh`（6.2 有 `startupShutdownLock`/`StartupStep`）顺序是 `prepareRefresh`→`obtainFreshBeanFactory`（子类创建 `DefaultListableBeanFactory` 并加载定义；XML 上下文由 `AbstractXmlApplicationContext.loadBeanDefinitions` 用 `XmlBeanDefinitionReader` 加载）→`prepareBeanFactory`（bean classloader、SpEL resolver、`ApplicationContextAwareProcessor`、ignored dependency interfaces、resolvable dependencies（BeanFactory/ResourceLoader/ApplicationEventPublisher/ApplicationContext）、Environment/SystemProperties/SystemEnvironment beans；`ApplicationListenerDetector` 等）→`postProcessBeanFactory`→`invokeBeanFactoryPostProcessors`（`PostProcessorRegistrationDelegate` 先所有 `BeanDefinitionRegistryPostProcessor` 的 `postProcessBeanDefinitionRegistry`，按 PriorityOrdered/Ordered/其余分组并排序、其余可迭代到稳定；然后这些处理器的 `postProcessBeanFactory`，再普通 `BeanFactoryPostProcessor`，同样按优先级）→`registerBeanPostProcessors`→`initMessageSource`→`initApplicationEventMulticaster`→`onRefresh`→`registerListeners`→`finishBeanFactoryInitialization`（准备 bootstrap/ConversionService、嵌入值解析器、freezeConfiguration、`preInstantiateSingletons`）→`finishRefresh`（LifecycleProcessor.onRefresh + 发布 `ContextRefreshedEvent`）；异常会 `destroyBeans` + `cancelRefresh` 并重抛。**先纠正七个误区**：① “BeanDefinition 就是 Bean 实例/注册了就会 new”——定义只是元数据，非懒单例到 `finishBeanFactoryInitialization.preInstantiateSingletons` 才创建，其它在 `getBean` 时创建；`getBean` 会合并定义并委托 `createBean`（SP2）；② “Spring 容器就是 ApplicationContext/BeanFactory 是同一个东西”——BeanFactory 是最小 IoC 契约，ApplicationContext 是其扩展（环境/消息/事件/资源）并持有内部 BeanFactory；`AnnotationConfigApplicationContext` 的 `getBeanFactory()` 返回 `DefaultListableBeanFactory`，`DefaultListableBeanFactory` 才是 `BeanDefinitionRegistry` 实现；③ “XML 的 `<bean>` 和注解 `@Bean` 注册的东西一样、定义类型一样”——XML 创建 `GenericBeanDefinition`（通过 `BeanDefinitionReaderUtils.createBeanDefinition`）；`register(Class)` 是 `AnnotatedGenericBeanDefinition`，扫描是 `ScannedGenericBeanDefinition`，`@Bean` 是 `ConfigurationClassBeanDefinition`（`RootBeanDefinition` 子类）并带 `factoryBeanName/factoryMethodName`；④ “注册同名 Bean 一定报错/一定覆盖”——`DefaultListableBeanFactory.allowBeanDefinitionOverriding` 默认是 `null` 但 `isAllowBeanDefinitionOverriding()` 返回 `!Boolean.FALSE.equals(...)` 即 **true**，默认允许覆盖；显式 `setAllowBeanDefinitionOverriding(false)` 才抛 `BeanDefinitionOverrideException`；Spring Boot 默认设置为 false；覆盖会 `resetBeanDefinition` 清 merged/singleton 并递归重置子定义；⑤ “`@Configuration(proxyBeanMethods=true)` 只是可读性/不写 `@Bean` 方法也不会被增强”——默认 `proxyBeanMethods=true` 是 **full** 配置类，会经 `ConfigurationClassEnhancer` CGLIB 增强，`@Bean` 方法间调用走容器（`BeanMethodInterceptor`）；`proxyBeanMethods=false` 或 `@Component` 等 lite 配置类不增强，直接调用会按普通方法执行；6.2 的 `ConfigurationClassParser.parse` 还会在没有非静态 `@Bean` 方法时把 full 降为 lite；⑥ “`@Component` 扫描只看 `@Component` 本身/bean 名总是类名”——默认 `AnnotationTypeFilter(Component.class)` 通过元注解识别 `@Service/@Repository/@Controller` 等，Spring 6 用 Jakarta 命名空间；`AnnotationBeanNameGenerator` 优先显式 value，否则短类名首字母小写（`URLFoo` 保持），`@Bean` 默认方法名，`@Bean(name/value)` 可多名字（第一个 bean name，其余 alias）；反射/ASM 元数据来自 `MetadataReader`，类可先不加载；显式 `register` 的类通过 `CANDIDATE_ATTRIBUTE` 标记为候选；⑦ “refresh 只是把 Bean 创建出来，BeanFactoryPostProcessor 和 BeanPostProcessor 一样晚/随便顺序”——`refresh` 是模板：先 `prepareBeanFactory`，再 `invokeBeanFactoryPostProcessors`（BDRPP 先于 BFPP，PriorityOrdered 先于 Ordered/其余；`ConfigurationClassPostProcessor` 在此时才把 `@Configuration`/`@Bean` 的定义补齐），再 `registerBeanPostProcessors`，最后才 `finishBeanFactoryInitialization` 实例化；`BeanPostProcessor` 在实例化前后才工作（SP2）；`BeanDefinition` 层面的修改应放在 `BeanFactoryPostProcessor`，实例化层面的增强应放在 `BeanPostProcessor`；`refresh` 失败会销毁已创建 singleton 并取消激活，不能把它当无状态方法。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 1 篇（核心）：IoC 容器与 BeanDefinition。源码锁定 **Spring Framework 6.2.19**（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；要求 Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理与 PlatformTransactionManager；SP8 事务传播行为；SP9 Spring MVC 请求处理；SP10 Spring Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① BeanDefinition 是元数据，不等于 Bean 实例；默认非懒加载 singleton 到 refresh 最后的 `preInstantiateSingletons` 才创建；② `BeanFactory` 是最小 IoC 契约，`ApplicationContext` 扩展环境/消息/事件/资源并持有内部 BeanFactory；③ XML 生成 `GenericBeanDefinition`、`register(Class)` 生成 `AnnotatedGenericBeanDefinition`、扫描生成 `ScannedGenericBeanDefinition`、`@Bean` 生成 `ConfigurationClassBeanDefinition`（RootBeanDefinition 子类）；④ `allowBeanDefinitionOverriding` 默认 true（`Boolean` 为 null 但 `isAllow...` 返回非 FALSE），Boot 默认关闭；覆盖会 `resetBeanDefinition`；⑤ `@Configuration` 默认 `proxyBeanMethods=true` 是 full，经 CGLIB `ConfigurationClassEnhancer` 增强；`proxyBeanMethods=false`/`@Component` 等 lite 不增强；⑥ 扫描默认按 `@Component` 元注解识别，Spring 6 用 Jakarta 命名空间；bean name 规则见 `AnnotationBeanNameGenerator`/`@Bean`；⑦ `refresh` 先 `invokeBeanFactoryPostProcessors`（BDRPP 先于 BFPP）再 `registerBeanPostProcessors` 最后实例化；失败会 destroyBeans/cancelRefresh。

---

## 一、IoC 容器：BeanFactory、ApplicationContext 与 DefaultListableBeanFactory

![Spring IoC container and BeanDefinition](01-IoC容器与BeanDefinition-figs/fig1-ioc-definition.png)

`BeanFactory` 的核心是 `getBean` 与查询契约，`FACTORY_BEAN_PREFIX="&"` 用于取 FactoryBean 本体；`ApplicationContext` 把 BeanFactory 的 Listable/Hierarchical 能力与 `EnvironmentCapable`、`MessageSource`、`ApplicationEventPublisher`、`ResourcePatternResolver` 组合起来，因此 ApplicationContext 生命周期比裸 BeanFactory 多了环境、消息、事件、资源解析；`DefaultListableBeanFactory` 是 `BeanDefinitionRegistry` 的实现，维护 `beanDefinitionMap`/`beanDefinitionNames` 与 singleton 缓存（继承自 `DefaultSingletonBeanRegistry`），并负责注册、查询、合并入口、按类型查找与预实例化：

```java
public interface BeanFactory {

	/**
	 * Used to dereference a {@link FactoryBean} instance and distinguish it from
	 * beans <i>created</i> by the FactoryBean. For example, if the bean named
	 * {@code myJndiObject} is a FactoryBean, getting {@code &myJndiObject}
	 * will return the factory, not the instance returned by the factory.
	 * @see #FACTORY_BEAN_PREFIX_CHAR
	 */
	String FACTORY_BEAN_PREFIX = "&";

	/**
	 * Character variant of {@link #FACTORY_BEAN_PREFIX}.
	 * @since 6.2.6
	 */
	char FACTORY_BEAN_PREFIX_CHAR = '&';


	/**
	 * Return an instance, which may be shared or independent, of the specified bean.
	 * <p>This method allows a Spring BeanFactory to be used as a replacement for the
	 * Singleton or Prototype design pattern. Callers may retain references to
	 * returned objects in the case of Singleton beans.
	 * <p>Translates aliases back to the corresponding canonical bean name.
	 * <p>Will ask the parent factory if the bean cannot be found in this factory instance.
	 * @param name the name of the bean to retrieve
	 * @return an instance of the bean.
	 * Note that the return value will never be {@code null} but possibly a stub for
	 * {@code null} returned from a factory method, to be checked via {@code equals(null)}.
	 * Consider using {@link #getBeanProvider(Class)} for resolving optional dependencies.
	 * @throws NoSuchBeanDefinitionException if there is no bean with the specified name
	 * @throws BeansException if the bean could not be obtained
	 */
	Object getBean(String name) throws BeansException;

	/**
```

```java
public interface ApplicationContext extends EnvironmentCapable, ListableBeanFactory, HierarchicalBeanFactory,
		MessageSource, ApplicationEventPublisher, ResourcePatternResolver {

	/**
	 * Return the unique id of this application context.
	 * @return the unique id of the context, or {@code null} if none
	 */
	@Nullable
	String getId();

	/**
	 * Return a name for the deployed application that this context belongs to.
	 * @return a name for the deployed application, or the empty String by default
	 */
	String getApplicationName();

	/**
	 * Return a friendly name for this context.
	 * @return a display name for this context (never {@code null})
	 */
	String getDisplayName();

	/**
```

```java
	@Nullable
	private Boolean allowBeanDefinitionOverriding;

	/** Whether to allow eager class loading even for lazy-init beans. */
	private boolean allowEagerClassLoading = true;

	@Nullable
	private Executor bootstrapExecutor;

	/** Optional OrderComparator for dependency Lists and arrays. */
	@Nullable
	private Comparator<Object> dependencyComparator;

	/** Resolver to use for checking if a bean definition is an autowire candidate. */
	private AutowireCandidateResolver autowireCandidateResolver = SimpleAutowireCandidateResolver.INSTANCE;

	/** Map from dependency type to corresponding autowired value. */
	private final Map<Class<?>, Object> resolvableDependencies = new ConcurrentHashMap<>(16);

	/** Map of bean definition objects, keyed by bean name. */
	private final Map<String, BeanDefinition> beanDefinitionMap = new ConcurrentHashMap<>(256);

	/** Map from bean name to merged BeanDefinitionHolder. */
	private final Map<String, BeanDefinitionHolder> mergedBeanDefinitionHolders = new ConcurrentHashMap<>(256);

	/** Map of bean definition names with a primary marker plus corresponding type. */
	private final Map<String, Class<?>> primaryBeanNamesWithType = new ConcurrentHashMap<>(16);

	/** Map of singleton and non-singleton bean names, keyed by dependency type. */
	private final Map<Class<?>, String[]> allBeanNamesByType = new ConcurrentHashMap<>(64);

	/** Map of singleton-only bean names, keyed by dependency type. */
	private final Map<Class<?>, String[]> singletonBeanNamesByType = new ConcurrentHashMap<>(64);

	/** List of bean definition names, in registration order. */
	private volatile List<String> beanDefinitionNames = new ArrayList<>(256);

	/** List of names of manually registered singletons, in registration order. */
	private volatile Set<String> manualSingletonNames = new LinkedHashSet<>(16);

	/** Cached array of bean definition names in case of frozen configuration. */
```

`registerBeanDefinition` 是定义注册的关键：先 `Assert.hasText/notNull`，`AbstractBeanDefinition.validate()` 失败抛 `BeanDefinitionStoreException`；已有同名定义时看 `isBeanDefinitionOverridable`（默认 true，除非显式 `setAllowBeanDefinitionOverriding(false)`），不允许抛 `BeanDefinitionOverrideException`，允许则 log 并 `put` 覆盖；新定义若与已有 alias 同名，按 `isBeanDefinitionOverridable` 决定移除 alias 还是抛异常；启动期（`hasBeanCreationStarted()==false`）直接 `beanDefinitionNames.add`，已开始创建时用同步块复制 names 列表避免迭代不稳定；新注册或覆盖/已有 singleton 时会 `resetBeanDefinition`（清 merged 缓存、`destroySingleton`、移除 primary 标记、通知 `MergedBeanDefinitionPostProcessor`、递归重置所有以它为 parent 的定义）；`primary` 还记录在 `primaryBeanNamesWithType`。这解释了“同名 bean 覆盖后为什么旧 singleton 不会继续被用”：

```java
	public void registerBeanDefinition(String beanName, BeanDefinition beanDefinition)
			throws BeanDefinitionStoreException {

		Assert.hasText(beanName, "Bean name must not be empty");
		Assert.notNull(beanDefinition, "BeanDefinition must not be null");

		if (beanDefinition instanceof AbstractBeanDefinition abd) {
			try {
				abd.validate();
			}
			catch (BeanDefinitionValidationException ex) {
				throw new BeanDefinitionStoreException(beanDefinition.getResourceDescription(), beanName,
						"Validation of bean definition failed", ex);
			}
		}

		BeanDefinition existingDefinition = this.beanDefinitionMap.get(beanName);
		if (existingDefinition != null) {
			if (!isBeanDefinitionOverridable(beanName)) {
				throw new BeanDefinitionOverrideException(beanName, beanDefinition, existingDefinition);
			}
			else {
				logBeanDefinitionOverriding(beanName, beanDefinition, existingDefinition);
			}
```

```java
			this.beanDefinitionMap.put(beanName, beanDefinition);
		}
		else {
			if (isAlias(beanName)) {
				String aliasedName = canonicalName(beanName);
				if (!isBeanDefinitionOverridable(aliasedName)) {
					if (containsBeanDefinition(aliasedName)) {  // alias for existing bean definition
						throw new BeanDefinitionOverrideException(
								beanName, beanDefinition, getBeanDefinition(aliasedName));
					}
					else {  // alias pointing to non-existing bean definition
						throw new BeanDefinitionStoreException(beanDefinition.getResourceDescription(), beanName,
								"Cannot register bean definition for bean '" + beanName +
								"' since there is already an alias for bean '" + aliasedName + "' bound.");
					}
				}
				else {
					if (logger.isInfoEnabled()) {
						logger.info("Removing alias '" + beanName + "' for bean '" + aliasedName +
```

`getBeanDefinition` 只查 map、找不到抛 `NoSuchBeanDefinitionException`；`getBeanDefinitionNames` 在 `freezeConfiguration` 后返回 `frozenBeanDefinitionNames` 的克隆，`containsBeanDefinition` 仅 map containsKey；`preInstantiateSingletons` 遍历 `beanDefinitionNames` 副本，对 `!mbd.isAbstract() && mbd.isSingleton()` 的 bean 预实例化（6.2 支持 `backgroundInit` 用 bootstrap executor 异步执行，主流仍主线程并 `futures.join`），最后对所有 singleton 检查 `SmartInitializingSingleton.afterSingletonsInstantiated()`——这就是“注册”和“实例化”的分界线。

把 ApplicationContext 与 BeanFactory 的差别落到启动动作上：`AnnotationConfigApplicationContext` 的父类 `GenericApplicationContext` 持有唯一的 `DefaultListableBeanFactory`，`register/scan` 只是往这个 registry 写定义，`refresh()` 才走 `AbstractApplicationContext.refresh` 的完整模板；`BeanFactory` 接口本身没有 refresh、没有 Environment/MessageSource/事件发布，也没有 `ApplicationContextAwareProcessor` 等上下文回调，若直接用 `DefaultListableBeanFactory` 构造 bean，需要自行准备这些能力（这也是为什么 Spring 应用通常用 ApplicationContext 而不是裸 BeanFactory）。`DefaultListableBeanFactory` 的 `registerBeanDefinition` 在已有单例时 `resetBeanDefinition`，`destroySingleton` 走 `DisposableBean`/destroy-method 清理（SP2 展开）；`registerSingleton` 注册的手工单例不进入 `beanDefinitionMap`，`containsBeanDefinition` 看不到但 `getBean` 可见，这是排障时“为什么 getBeanDefinition 找不到却 getBean 能拿到”的一个原因。`@Bean` 的 `backgroundInit`（6.2 的 `Bean.Bootstrap.BACKGROUND`）由 `preInstantiateSingletons` 在 bootstrap executor 上异步实例化，默认 `backgroundInit=false`，普通 bean 仍是主线程初始化。

## 二、BeanDefinition：容器持有的元数据模型

`BeanDefinition` 接口的常量和元数据面覆盖了“如何创建这个 bean”的全部信息：scope、abstract、lazy、dependsOn、autowireCandidate/defaultCandidate、primary/fallback、factoryBeanName/factoryMethodName、构造参数、属性值、init/destroy 方法、role/description、qualifiers、resolvableType、source/resource、attributes、originatingBeanDefinition；`getBeanClassName/getBeanClass` 允许以字符串或 Class 保存（`AbstractBeanDefinition.beanClass` 是 volatile Object，可由 `resolveBeanClass` 延迟解析），`isSingleton` 为空 scope 或 singleton，`isPrototype` 只认 prototype：

```java
	 * <p>Note that extended bean factories might support further scopes.
	 * @see #setScope
	 * @see ConfigurableBeanFactory#SCOPE_SINGLETON
	 */
	String SCOPE_SINGLETON = ConfigurableBeanFactory.SCOPE_SINGLETON;

	/**
	 * Scope identifier for the standard prototype scope: {@value}.
	 * <p>Note that extended bean factories might support further scopes.
	 * @see #setScope
	 * @see ConfigurableBeanFactory#SCOPE_PROTOTYPE
	 */
	String SCOPE_PROTOTYPE = ConfigurableBeanFactory.SCOPE_PROTOTYPE;


	/**
	 * Role hint indicating that a {@code BeanDefinition} is a major part
	 * of the application. Typically corresponds to a user-defined bean.
	 */
	int ROLE_APPLICATION = 0;

	/**
	 * Role hint indicating that a {@code BeanDefinition} is a supporting
	 * part of some larger configuration, typically an outer
	 * {@link org.springframework.beans.factory.parsing.ComponentDefinition}.
	 * {@code SUPPORT} beans are considered important enough to be aware
	 * of when looking more closely at a particular
	 * {@link org.springframework.beans.factory.parsing.ComponentDefinition},
	 * but not when looking at the overall configuration of an application.
	 */
	int ROLE_SUPPORT = 1;

	/**
	 * Role hint indicating that a {@code BeanDefinition} is providing an
	 * entirely background role and has no relevance to the end-user. This hint is
	 * used when registering beans that are completely part of the internal workings
	 * of a {@link org.springframework.beans.factory.parsing.ComponentDefinition}.
	 */
	int ROLE_INFRASTRUCTURE = 2;


```

`AbstractBeanDefinition` 是各种定义类的公共基类：6.2.19 新增/已有 `backgroundInit`、`defaultCandidate`、`fallback`、`qualifiers`、`instanceSupplier`、`initMethodNames/destroyMethodNames` 数组、`enforceInitMethod/enforceDestroyMethod` 等；`isSingleton()`/`isPrototype()` 的实现依赖 `scope`；`cloneBeanDefinition()`、`overrideFrom(BeanDefinition)` 用于合并/继承；`validate()` 由 `registerBeanDefinition`/合并时校验：

```java
	@Nullable
	private volatile Object beanClass;

	@Nullable
	private String scope = SCOPE_DEFAULT;

	private boolean abstractFlag = false;

	private boolean backgroundInit = false;

	@Nullable
	private Boolean lazyInit;

	private int autowireMode = AUTOWIRE_NO;

	private int dependencyCheck = DEPENDENCY_CHECK_NONE;

	@Nullable
	private String[] dependsOn;

	private boolean autowireCandidate = true;

	private boolean defaultCandidate = true;

	private boolean primary = false;

	private boolean fallback = false;

	private final Map<String, AutowireCandidateQualifier> qualifiers = new LinkedHashMap<>();

	@Nullable
	private Supplier<?> instanceSupplier;

	private boolean nonPublicAccessAllowed = true;

	private boolean lenientConstructorResolution = true;

	@Nullable
```

```java
	private String factoryBeanName;

	@Nullable
	private String factoryMethodName;

	@Nullable
	private ConstructorArgumentValues constructorArgumentValues;

	@Nullable
	private MutablePropertyValues propertyValues;

	private MethodOverrides methodOverrides = new MethodOverrides();

	@Nullable
	private String[] initMethodNames;

	@Nullable
	private String[] destroyMethodNames;

	private boolean enforceInitMethod = true;

	private boolean enforceDestroyMethod = true;

	private boolean synthetic = false;

	private int role = BeanDefinition.ROLE_APPLICATION;

	@Nullable
	private String description;

```

定义类型的选择：XML 的 `<bean>` 由 `BeanDefinitionReaderUtils.createBeanDefinition` 创建 `GenericBeanDefinition`（它保存 `parentName`，可在后处理器阶段动态改父）；`register(Class)` 创建 `AnnotatedGenericBeanDefinition`（含 `AnnotationMetadata`，可 ASM 元数据）；扫描创建 `ScannedGenericBeanDefinition`；`@Bean` 方法创建 `ConfigurationClassBeanDefinition`（内部 `RootBeanDefinition` 子类，带 `factoryMethodMetadata`）；`RootBeanDefinition` 运行时作为合并定义（`getMergedBeanDefinition` 返回），还缓存 `targetType/factoryMethodReturnType/isFactoryBean/factoryMethodToIntrospect/stale` 等解析结果；`BeanDefinitionHolder` 绑定 definition+beanName+aliases，`BeanDefinitionReaderUtils.registerBeanDefinition` 先注册主名再注册 aliases；`@Bean`，XML 的 parent/child 合并不是创建子类，而是 `AbstractBeanFactory.getMergedBeanDefinition` 深拷贝父定义后 `overrideFrom` 子定义：

```java
	public BeanDefinitionHolder parseBeanDefinitionElement(Element ele) {
		return parseBeanDefinitionElement(ele, null);
	}

	/**
	 * Parses the supplied {@code <bean>} element. May return {@code null}
	 * if there were errors during parse. Errors are reported to the
	 * {@link org.springframework.beans.factory.parsing.ProblemReporter}.
	 */
	@Nullable
	@SuppressWarnings("NullAway")
	public BeanDefinitionHolder parseBeanDefinitionElement(Element ele, @Nullable BeanDefinition containingBean) {
		String id = ele.getAttribute(ID_ATTRIBUTE);
		String nameAttr = ele.getAttribute(NAME_ATTRIBUTE);

		List<String> aliases = new ArrayList<>();
		if (StringUtils.hasLength(nameAttr)) {
			String[] nameArr = StringUtils.tokenizeToStringArray(nameAttr, MULTI_VALUE_ATTRIBUTE_DELIMITERS);
			aliases.addAll(Arrays.asList(nameArr));
		}

		String beanName = id;
		if (!StringUtils.hasText(beanName) && !aliases.isEmpty()) {
			beanName = aliases.remove(0);
			if (logger.isTraceEnabled()) {
				logger.trace("No XML 'id' specified - using '" + beanName +
						"' as bean name and " + aliases + " as aliases");
			}
		}

		if (containingBean == null) {
			checkNameUniqueness(beanName, aliases, ele);
		}

		AbstractBeanDefinition beanDefinition = parseBeanDefinitionElement(ele, beanName, containingBean);
		if (beanDefinition != null) {
			if (!StringUtils.hasText(beanName)) {
				try {
					if (containingBean != null) {
```

```java
	protected RootBeanDefinition getMergedLocalBeanDefinition(String beanName) throws BeansException {
		// Quick check on the concurrent map first, with minimal locking.
		RootBeanDefinition mbd = this.mergedBeanDefinitions.get(beanName);
		if (mbd != null && !mbd.stale) {
			return mbd;
		}
		return getMergedBeanDefinition(beanName, getBeanDefinition(beanName));
	}

	/**
	 * Return a RootBeanDefinition for the given top-level bean, by merging with
	 * the parent if the given bean's definition is a child bean definition.
	 * @param beanName the name of the bean definition
```

```java
						String parentBeanName = transformedBeanName(bd.getParentName());
						if (!beanName.equals(parentBeanName)) {
							pbd = getMergedBeanDefinition(parentBeanName);
						}
						else {
							if (getParentBeanFactory() instanceof ConfigurableBeanFactory parent) {
								pbd = parent.getMergedBeanDefinition(parentBeanName);
							}
							else {
								throw new NoSuchBeanDefinitionException(parentBeanName,
										"Parent name '" + parentBeanName + "' is equal to bean name '" + beanName +
												"': cannot be resolved without a ConfigurableBeanFactory parent");
							}
						}
					}
					catch (NoSuchBeanDefinitionException ex) {
						throw new BeanDefinitionStoreException(bd.getResourceDescription(), beanName,
								"Could not resolve parent bean definition '" + bd.getParentName() + "'", ex);
					}
					// Deep copy with overridden values.
					mbd = new RootBeanDefinition(pbd);
					mbd.overrideFrom(bd);
				}

				// Set default singleton scope, if not configured before.
				if (!StringUtils.hasLength(mbd.getScope())) {
					mbd.setScope(SCOPE_SINGLETON);
```

合并的缓存与失效：`mergedBeanDefinitions` 是 `ConcurrentHashMap<String,RootBeanDefinition>`；`RootBeanDefinition.stale` 为 true 时重算；`registerBeanDefinition` 覆盖、`removeBeanDefinition`、`clearMetadataCache`/`freezeConfiguration` 会影响 merged/metadata 缓存；子定义 scope 为空且父/合并后也会补 singleton；`isCacheBeanMetadata` 和 `isBeanEligibleForMetadataCaching`（factory 冻结或已被创建）决定是否缓存 merged。`getBean` 时 `doGetBean` 先查 singleton 缓存（`getSingleton`），再处理 parent BeanFactory 委托、`markBeanAsCreated`、`getMergedLocalBeanDefinition`、`dependsOn` 与 `getSingleton(beanName,ObjectFactory)` 创建单例（prototype 每次创建、自定义 scope 从 `Scope` 取）——这些是 SP2/SP4 的生命周期与循环依赖细节，SP1 只需明确：**注册只写定义，合并发生在读取/创建时，实例化发生在 getBean/preInstantiateSingletons**。

`BeanDefinition` 的“字符串还是 Class”设计是一条重要取舍：XML 解析不会强制加载 `class`（保留 `beanClassName` 字符串，等到 `resolveBeanClass` 或需要类型判断/实例化时再加载），`AnnotatedBeanDefinition`/`RootBeanDefinition` 则可直接携带 `Class<?>`/Metadata，`getBeanClass()` 在未解析时抛 `IllegalStateException` 而 `getBeanClassName()` 一直可用；这决定了 `@Configuration` 类的增强、`@Conditional` 的元数据判断和 `@Component` 扫描可以尽量用 ASM 元数据避免过早初始化类。`AbstractBeanDefinition` 的 `cloneBeanDefinition` 深拷贝 `constructorArgumentValues/propertyValues/methodOverrides/qualifiers/attributes` 等；`overrideFrom` 用于子定义覆盖父定义（仅非空值覆盖，字段级规则见源码），所以 XML 的 `parent` 继承 property/constructor args 再被本 bean 覆盖，运行时再通过 `getMergedBeanDefinition` 得到 `RootBeanDefinition`——**定义时是树/模板，运行时是合并后的扁平视图**，两者不要混；`@Bean` 方法创建的 `ConfigurationClassBeanDefinition` 带 `MethodMetadata`，与普通 `RootBeanDefinition` 的 factory method 元数据（`factoryBeanName/factoryMethodName/resolvedFactoryMethod`）共同支撑 SP2 的实例化。

## 三、XML 定义加载：XmlBeanDefinitionReader 与解析委托

XML 配置入口是 `XmlBeanDefinitionReader`（`AbstractBeanDefinitionReader` 子类）：`loadBeanDefinitions(Resource)` 处理编码并最终 `doLoadBeanDefinitions(InputSource,Resource)`：用 `DocumentLoader`（默认 `DefaultDocumentLoader`，按 `validationMode` 校验）得到 DOM `Document`，`registerBeanDefinitions(doc,resource)` 创建 `DefaultBeanDefinitionDocumentReader` 并 `registerBeanDefinitions(doc,readerContext)`，最后返回注册数量；异常按 `SAXParseException/SAXException/ParserConfigurationException/IOException/Throwable` 包成 `XmlBeanDefinitionStoreException` 或 `BeanDefinitionStoreException`。`ClassPathXmlApplicationContext` 的 `AbstractXmlApplicationContext.loadBeanDefinitions(DefaultListableBeanFactory)` 创建 Reader 并设置 ResourceLoader/EntityResolver、`loadBeanDefinitions(reader)` 完成加载；`ClassPathXmlApplicationContext` 构造会在 `refresh` 时走这条路径（`new ClassPathXmlApplicationContext(...)` 默认 `refresh=true`）：

```java
	 * @see #registerBeanDefinitions
	 */
	protected int doLoadBeanDefinitions(InputSource inputSource, Resource resource)
			throws BeanDefinitionStoreException {

		try {
			Document doc = doLoadDocument(inputSource, resource);
			int count = registerBeanDefinitions(doc, resource);
			if (logger.isDebugEnabled()) {
				logger.debug("Loaded " + count + " bean definitions from " + resource);
			}
			return count;
		}
		catch (BeanDefinitionStoreException ex) {
			throw ex;
		}
		catch (SAXParseException ex) {
			throw new XmlBeanDefinitionStoreException(resource.getDescription(),
					"Line " + ex.getLineNumber() + " in XML document from " + resource + " is invalid", ex);
		}
		catch (SAXException ex) {
			throw new XmlBeanDefinitionStoreException(resource.getDescription(),
					"XML document from " + resource + " is invalid", ex);
		}
		catch (ParserConfigurationException ex) {
			throw new BeanDefinitionStoreException(resource.getDescription(),
					"Parser configuration exception parsing XML from " + resource, ex);
		}
		catch (IOException ex) {
			throw new BeanDefinitionStoreException(resource.getDescription(),
					"IOException parsing XML document from " + resource, ex);
		}
		catch (Throwable ex) {
			throw new BeanDefinitionStoreException(resource.getDescription(),
					"Unexpected exception parsing XML document from " + resource, ex);
		}
	}

```

`DefaultBeanDefinitionDocumentReader.doRegisterBeanDefinitions` 维护 `delegate` 树（嵌套 `<beans>` 通过 parent delegate 与 `initDefaults` 传播 default-* 属性）；`parseBeanDefinitions` 对根/子元素判断默认命名空间：默认命名空间的 `import/alias/bean/nested beans` 由 `parseDefaultElement` 处理，其它元素（如 `<context:component-scan>`、`<tx:...>`）走 `delegate.parseCustomElement`，由 `NamespaceHandlerResolver`/`BeanDefinitionParser` 扩展；`processBeanDefinition` 拿 `BeanDefinitionHolder`，做 `decorateBeanDefinitionIfRequired`（自定义命名空间/装饰器），再 `BeanDefinitionReaderUtils.registerBeanDefinition` 并发布 `ComponentRegistered` 事件。`<import resource>` 相对路径基于当前资源解析并递归 load；`<alias>` 通过 `registry.registerAlias`；`<bean>` 解析委托 `BeanDefinitionParserDelegate`：

```java
	protected void parseBeanDefinitions(Element root, BeanDefinitionParserDelegate delegate) {
		if (delegate.isDefaultNamespace(root)) {
			NodeList nl = root.getChildNodes();
			for (int i = 0; i < nl.getLength(); i++) {
				Node node = nl.item(i);
				if (node instanceof Element ele) {
					if (delegate.isDefaultNamespace(ele)) {
						parseDefaultElement(ele, delegate);
					}
					else {
						delegate.parseCustomElement(ele);
					}
				}
			}
		}
		else {
			delegate.parseCustomElement(root);
		}
	}

	private void parseDefaultElement(Element ele, BeanDefinitionParserDelegate delegate) {
		if (delegate.nodeNameEquals(ele, IMPORT_ELEMENT)) {
			importBeanDefinitionResource(ele);
		}
		else if (delegate.nodeNameEquals(ele, ALIAS_ELEMENT)) {
			processAliasRegistration(ele);
		}
		else if (delegate.nodeNameEquals(ele, BEAN_ELEMENT)) {
			processBeanDefinition(ele, delegate);
		}
		else if (delegate.nodeNameEquals(ele, NESTED_BEANS_ELEMENT)) {
			// recurse
			doRegisterBeanDefinitions(ele);
		}
	}
```

```java
	 */
	protected void processBeanDefinition(Element ele, BeanDefinitionParserDelegate delegate) {
		BeanDefinitionHolder bdHolder = delegate.parseBeanDefinitionElement(ele);
		if (bdHolder != null) {
			bdHolder = delegate.decorateBeanDefinitionIfRequired(ele, bdHolder);
			try {
				// Register the final decorated instance.
				BeanDefinitionReaderUtils.registerBeanDefinition(bdHolder, getReaderContext().getRegistry());
			}
			catch (BeanDefinitionStoreException ex) {
				getReaderContext().error("Failed to register bean definition with name '" +
						bdHolder.getBeanName() + "'", ele, ex);
			}
			// Send registration event.
			getReaderContext().fireComponentRegistered(new BeanComponentDefinition(bdHolder));
		}
	}


	/**
	 * Allow the XML to be extensible by processing any custom element types first,
	 * before we start to process the bean definitions. This method is a natural
```

`BeanDefinitionParserDelegate` 的 `parseBeanDefinitionElement(ele, containingBean)`：先读 `id`/`name`（`name` 用多值分隔符切出 aliases；无 id 时取第一个 name 作 beanName），`checkNameUniqueness`；再调带 beanName 的重载创建 `BeanDefinitionHolder`；重载里 className/parent 为空时可由 `BeanDefinitionReaderUtils.createBeanDefinition` 建 `GenericBeanDefinition`（带 parentName；有 classLoader 时尝试加载 Class、否则存 beanClassName），`parseBeanDefinitionAttributes` 处理 scope/abstract/lazy-init/autowire/depends-on/autowire-candidate/primary/init-method/destroy-method/factory-method/factory-bean，`parseMetaElements`/`parseLookupOverrideSubElements`/`parseReplacedMethodSubElements`/`parseConstructorArgElements`/`parsePropertyElements`/`parseQualifierElements` 补充元数据，最后设 `resource`/`source`：

```java
	public AbstractBeanDefinition parseBeanDefinitionElement(
			Element ele, String beanName, @Nullable BeanDefinition containingBean) {

		this.parseState.push(new BeanEntry(beanName));

		String className = null;
		if (ele.hasAttribute(CLASS_ATTRIBUTE)) {
			className = ele.getAttribute(CLASS_ATTRIBUTE).trim();
		}
		String parent = null;
		if (ele.hasAttribute(PARENT_ATTRIBUTE)) {
			parent = ele.getAttribute(PARENT_ATTRIBUTE);
		}

		try {
			AbstractBeanDefinition bd = createBeanDefinition(className, parent);

			parseBeanDefinitionAttributes(ele, beanName, containingBean, bd);
			bd.setDescription(DomUtils.getChildElementValueByTagName(ele, DESCRIPTION_ELEMENT));

			parseMetaElements(ele, bd);
			parseLookupOverrideSubElements(ele, bd.getMethodOverrides());
			parseReplacedMethodSubElements(ele, bd.getMethodOverrides());

			parseConstructorArgElements(ele, bd);
			parsePropertyElements(ele, bd);
			parseQualifierElements(ele, bd);

			bd.setResource(this.readerContext.getResource());
			bd.setSource(extractSource(ele));

			return bd;
		}
		catch (ClassNotFoundException ex) {
			error("Bean class [" + className + "] not found", ele, ex);
```

`BeanDefinitionReaderUtils.registerBeanDefinition(definitionHolder, registry)` 先 `registry.registerBeanDefinition(beanName, definition)`，再逐个 `registerAlias(beanName, alias)`；XML 中 `<bean id="a" name="b,c">` 的 b/c 成为别名；`createBeanDefinition` 返回 `GenericBeanDefinition`：

一个最小 XML 例子：`<bean id="userService" name="userServiceAlias" class="demo.UserService" scope="singleton" autowire="byType" lazy-init="true" init-method="init" destroy-method="close"><property name="userDao" ref="userDao"/></bean>` → `BeanDefinitionParserDelegate` 读 id/name（aliases 含 userServiceAlias）、class、scope、autowire、lazy-init、init/destroy；`parsePropertyElements` 把 `<property>` 变成 `MutablePropertyValues`；`BeanDefinitionReaderUtils.createBeanDefinition` 建的 `GenericBeanDefinition` 此时 `beanClass` 已尝试加载（有 ClassLoader），`scope`、`lazyInit`、`autowireMode`、`initMethodName`、`destroyMethodName` 写入定义；`registerBeanDefinition` 把 `userService` 放入 map/names 并调用 `registerAlias` 注册 `userServiceAlias`；`<context:component-scan>` 等自定义命名空间不在 `parseDefaultElement`，而是 `parseCustomElement` 交给 NamespaceHandler（如 ContextNamespaceHandler 注册的 ComponentScanBeanDefinitionParser）通过 `ClassPathBeanDefinitionScanner` 扫包并注册定义；XML `default-init-method`/`default-destroy-method`/`default-lazy-init`/`default-autowire`/`default-autowire-candidates` 在嵌套 `<beans>` 的 delegate defaults 中继承，`init-method` 缺省值来自 defaults 时 `setEnforceInitMethod(false)`，这是 XML 默认值传播的细节。

## 四、注解与组件扫描：AnnotatedBeanDefinitionReader 与 ClassPathBeanDefinitionScanner

`AnnotationConfigApplicationContext` 有两个核心依赖：`AnnotatedBeanDefinitionReader`（register 显式传入的 `@Configuration`/component 类）与 `ClassPathBeanDefinitionScanner`（scan 包）；它的无参构造只创建这两个对象并准备 refresh，`AnnotationConfigApplicationContext(Class...)`、`AnnotationConfigApplicationContext(String...)` 分别 register/scan 后自动 `refresh()`；`AnnotationConfigApplicationContext` 继承 `GenericApplicationContext`，内部 `DefaultListableBeanFactory` 在父构造创建：

```java
	private final AnnotatedBeanDefinitionReader reader;

	private final ClassPathBeanDefinitionScanner scanner;


	/**
	 * Create a new AnnotationConfigApplicationContext that needs to be populated
	 * through {@link #register} calls and then manually {@linkplain #refresh refreshed}.
	 */
	public AnnotationConfigApplicationContext() {
		StartupStep createAnnotatedBeanDefReader = getApplicationStartup().start("spring.context.annotated-bean-reader.create");
		this.reader = new AnnotatedBeanDefinitionReader(this);
		createAnnotatedBeanDefReader.end();
		this.scanner = new ClassPathBeanDefinitionScanner(this);
	}

	/**
	 * Create a new AnnotationConfigApplicationContext with the given DefaultListableBeanFactory.
	 * @param beanFactory the DefaultListableBeanFactory instance to use for this context
	 */
	public AnnotationConfigApplicationContext(DefaultListableBeanFactory beanFactory) {
		super(beanFactory);
		this.reader = new AnnotatedBeanDefinitionReader(this);
		this.scanner = new ClassPathBeanDefinitionScanner(this);
	}

	/**
	 * Create a new AnnotationConfigApplicationContext, deriving bean definitions
	 * from the given component classes and automatically refreshing the context.
	 * @param componentClasses one or more component classes &mdash; for example,
```

```java
	 * {@link Configuration @Configuration} classes
	 */
	public AnnotationConfigApplicationContext(Class<?>... componentClasses) {
		this();
		register(componentClasses);
		refresh();
	}

	/**
	 * Create a new AnnotationConfigApplicationContext, scanning for components
	 * in the given packages, registering bean definitions for those components,
	 * and automatically refreshing the context.
	 * @param basePackages the packages to scan for component classes
	 */
	public AnnotationConfigApplicationContext(String... basePackages) {
		this();
		scan(basePackages);
		refresh();
	}
```

`AnnotatedBeanDefinitionReader` 构造时调 `AnnotationConfigUtils.registerAnnotationConfigProcessors(registry)`：针对 `DefaultListableBeanFactory` 设置 `AnnotationAwareOrderComparator` 与 `ContextAnnotationAutowireCandidateResolver`，然后按需注册 `ConfigurationClassPostProcessor`（RootBeanDefinition）、`AutowiredAnnotationBeanPostProcessor`、存在 Jakarta Annotations/JSR-250 时的 `CommonAnnotationBeanPostProcessor`、存在 JPA 时的 `PersistenceAnnotationBeanPostProcessor`、`EventListenerMethodProcessor` 与 `DefaultEventListenerFactory`（bean 名常量如 `org.springframework.context.annotation.internalConfigurationAnnotationProcessor`）；`doRegisterBean` 的步骤是：`AnnotatedGenericBeanDefinition`→`ConditionEvaluator.shouldSkip`（`@Conditional`/`@Profile` 等条件跳过）→设置 `CANDIDATE_ATTRIBUTE=true`→`instanceSupplier`→`ScopeMetadataResolver` 解析 `@Scope`→`AnnotationBeanNameGenerator.generateBeanName`（显式注解值/默认短类名）→`AnnotationConfigUtils.processCommonDefinitionAnnotations`（`@Lazy/@Primary/@DependsOn/@Role/@Description` 等）→qualifiers（`@Primary`→primary、`@Fallback`→fallback、`@Lazy`→lazy、其他→`AutowireCandidateQualifier` 或 customizer）→`applyScopedProxyMode`→`registerBeanDefinition`：

```java
	private <T> void doRegisterBean(Class<T> beanClass, @Nullable String name,
			@Nullable Class<? extends Annotation>[] qualifiers, @Nullable Supplier<T> supplier,
			@Nullable BeanDefinitionCustomizer[] customizers) {

		AnnotatedGenericBeanDefinition abd = new AnnotatedGenericBeanDefinition(beanClass);
		if (this.conditionEvaluator.shouldSkip(abd.getMetadata())) {
			return;
		}

		abd.setAttribute(ConfigurationClassUtils.CANDIDATE_ATTRIBUTE, Boolean.TRUE);
		abd.setInstanceSupplier(supplier);
		ScopeMetadata scopeMetadata = this.scopeMetadataResolver.resolveScopeMetadata(abd);
		abd.setScope(scopeMetadata.getScopeName());
		String beanName = (name != null ? name : this.beanNameGenerator.generateBeanName(abd, this.registry));

		AnnotationConfigUtils.processCommonDefinitionAnnotations(abd);
		if (qualifiers != null) {
			for (Class<? extends Annotation> qualifier : qualifiers) {
				if (Primary.class == qualifier) {
					abd.setPrimary(true);
				}
				else if (Fallback.class == qualifier) {
```

```java
					abd.setFallback(true);
				}
				else if (Lazy.class == qualifier) {
					abd.setLazyInit(true);
				}
				else {
					abd.addQualifier(new AutowireCandidateQualifier(qualifier));
				}
			}
		}
		if (customizers != null) {
			for (BeanDefinitionCustomizer customizer : customizers) {
				customizer.customize(abd);
			}
		}

		BeanDefinitionHolder definitionHolder = new BeanDefinitionHolder(abd, beanName);
		definitionHolder = AnnotationConfigUtils.applyScopedProxyMode(scopeMetadata, definitionHolder, this.registry);
		BeanDefinitionReaderUtils.registerBeanDefinition(definitionHolder, this.registry);
	}


	/**
```

```java
			if (!(beanFactory.getAutowireCandidateResolver() instanceof ContextAnnotationAutowireCandidateResolver)) {
				beanFactory.setAutowireCandidateResolver(new ContextAnnotationAutowireCandidateResolver());
			}
		}

		Set<BeanDefinitionHolder> beanDefs = CollectionUtils.newLinkedHashSet(6);

		if (!registry.containsBeanDefinition(CONFIGURATION_ANNOTATION_PROCESSOR_BEAN_NAME)) {
			RootBeanDefinition def = new RootBeanDefinition(ConfigurationClassPostProcessor.class);
			def.setSource(source);
			beanDefs.add(registerPostProcessor(registry, def, CONFIGURATION_ANNOTATION_PROCESSOR_BEAN_NAME));
		}

		if (!registry.containsBeanDefinition(AUTOWIRED_ANNOTATION_PROCESSOR_BEAN_NAME)) {
			RootBeanDefinition def = new RootBeanDefinition(AutowiredAnnotationBeanPostProcessor.class);
			def.setSource(source);
			beanDefs.add(registerPostProcessor(registry, def, AUTOWIRED_ANNOTATION_PROCESSOR_BEAN_NAME));
		}

		// Check for Jakarta Annotations support, and if present add the CommonAnnotationBeanPostProcessor.
		if ((jakartaAnnotationsPresent || jsr250Present) &&
				!registry.containsBeanDefinition(COMMON_ANNOTATION_PROCESSOR_BEAN_NAME)) {
			RootBeanDefinition def = new RootBeanDefinition(CommonAnnotationBeanPostProcessor.class);
			def.setSource(source);
			beanDefs.add(registerPostProcessor(registry, def, COMMON_ANNOTATION_PROCESSOR_BEAN_NAME));
		}

		// Check for JPA support, and if present add the PersistenceAnnotationBeanPostProcessor.
		if (jpaPresent && !registry.containsBeanDefinition(PERSISTENCE_ANNOTATION_PROCESSOR_BEAN_NAME)) {
			RootBeanDefinition def = new RootBeanDefinition();
			try {
				def.setBeanClass(ClassUtils.forName(PERSISTENCE_ANNOTATION_PROCESSOR_CLASS_NAME,
						AnnotationConfigUtils.class.getClassLoader()));
			}
			catch (ClassNotFoundException ex) {
				throw new IllegalStateException(
						"Cannot load optional framework class: " + PERSISTENCE_ANNOTATION_PROCESSOR_CLASS_NAME, ex);
			}
			def.setSource(source);
```

组件扫描：`ClassPathBeanDefinitionScanner` 继承 `ClassPathScanningCandidateComponentProvider`；`doScan` 对每个 basePackage `findCandidateComponents`，对每个候选 resolve scope、生成 beanName、`postProcessBeanDefinition`、`processCommonDefinitionAnnotations`、`checkCandidate`、必要时 `applyScopedProxyMode`，最后 `registerBeanDefinition`；`findCandidateComponents` 优先 `componentsIndex`（`META-INF/spring.components` 索引）否则扫描 classpath，`isCandidateComponent(MetadataReader)` 要求独立（top-level/static nested）且匹配 include filters 且不被 exclude filters 排除；默认 include filters 是 `AnnotationTypeFilter(Component.class)`、可选的 `jakarta.annotation.ManagedBean`/`javax.annotation.ManagedBean`/`jakarta.inject.Named`/`javax.inject.Named`，因此 `@Service/@Repository/@Controller` 都因元标注 `@Component` 被识别；`AnnotationBeanNameGenerator` 先从注解（`@Component` 及其 stereotype 的 `value`，以及 `javax/jakarta.inject.Named`）取显式名字，否则 `buildDefaultBeanName`：短类名首字母小写，若前两个字母都大写（如 `URLFoo`）保持原样；`Integer` 之类的短类名冲突由 scanner 的 `checkCandidate`/registry 规则暴露：

```java
	protected Set<BeanDefinitionHolder> doScan(String... basePackages) {
		Assert.notEmpty(basePackages, "At least one base package must be specified");
		Set<BeanDefinitionHolder> beanDefinitions = new LinkedHashSet<>();
		for (String basePackage : basePackages) {
			Set<BeanDefinition> candidates = findCandidateComponents(basePackage);
			for (BeanDefinition candidate : candidates) {
				ScopeMetadata scopeMetadata = this.scopeMetadataResolver.resolveScopeMetadata(candidate);
				candidate.setScope(scopeMetadata.getScopeName());
				String beanName = this.beanNameGenerator.generateBeanName(candidate, this.registry);
				if (candidate instanceof AbstractBeanDefinition abstractBeanDefinition) {
					postProcessBeanDefinition(abstractBeanDefinition, beanName);
				}
				if (candidate instanceof AnnotatedBeanDefinition annotatedBeanDefinition) {
					AnnotationConfigUtils.processCommonDefinitionAnnotations(annotatedBeanDefinition);
				}
				if (checkCandidate(beanName, candidate)) {
					BeanDefinitionHolder definitionHolder = new BeanDefinitionHolder(candidate, beanName);
					definitionHolder =
							AnnotationConfigUtils.applyScopedProxyMode(scopeMetadata, definitionHolder, this.registry);
					beanDefinitions.add(definitionHolder);
					registerBeanDefinition(definitionHolder, this.registry);
				}
			}
		}
		return beanDefinitions;
	}
```

```java
	protected void registerDefaultFilters() {
		this.includeFilters.add(new AnnotationTypeFilter(Component.class));
		ClassLoader cl = ClassPathScanningCandidateComponentProvider.class.getClassLoader();
		try {
			this.includeFilters.add(new AnnotationTypeFilter(
					((Class<? extends Annotation>) ClassUtils.forName("jakarta.annotation.ManagedBean", cl)), false));
			logger.trace("JSR-250 'jakarta.annotation.ManagedBean' found and supported for component scanning");
		}
		catch (ClassNotFoundException ex) {
			// JSR-250 1.1 API (as included in Jakarta EE) not available - simply skip.
		}
		try {
			this.includeFilters.add(new AnnotationTypeFilter(
					((Class<? extends Annotation>) ClassUtils.forName("javax.annotation.ManagedBean", cl)), false));
			logger.trace("JSR-250 'javax.annotation.ManagedBean' found and supported for component scanning");
		}
		catch (ClassNotFoundException ex) {
			// JSR-250 1.1 API not available - simply skip.
		}
		try {
			this.includeFilters.add(new AnnotationTypeFilter(
					((Class<? extends Annotation>) ClassUtils.forName("jakarta.inject.Named", cl)), false));
			logger.trace("JSR-330 'jakarta.inject.Named' annotation found and supported for component scanning");
		}
		catch (ClassNotFoundException ex) {
```

```java

	@Override
	public String generateBeanName(BeanDefinition definition, BeanDefinitionRegistry registry) {
		if (definition instanceof AnnotatedBeanDefinition annotatedBeanDefinition) {
			String beanName = determineBeanNameFromAnnotation(annotatedBeanDefinition);
			if (StringUtils.hasText(beanName)) {
				// Explicit bean name found.
				return beanName;
			}
		}
		// Fallback: generate a unique default bean name.
		return buildDefaultBeanName(definition, registry);
	}

	/**
	 * Derive a bean name from one of the annotations on the class.
	 * @param annotatedDef the annotation-aware bean definition
	 * @return the bean name, or {@code null} if none is found
```

注解配置的典型路径：`new AnnotationConfigApplicationContext(AppConfig.class)` 构造里 `new AnnotatedBeanDefinitionReader(this)` 先注册 `ConfigurationClassPostProcessor`/`AutowiredAnnotationBeanPostProcessor` 等，然后 `register(AppConfig.class)` 把 `AppConfig` 作为 `AnnotatedGenericBeanDefinition` 注册（显式 `@Configuration` 类也记录 `CANDIDATE_ATTRIBUTE`），紧接着 `refresh()` 在 `invokeBeanFactoryPostProcessors` 触发 `ConfigurationClassPostProcessor`；如果使用 `new AnnotationConfigApplicationContext("com.demo")`，构造改走 `scan`，`ClassPathBeanDefinitionScanner` 按 `@Component` 默认 filter 找到组件后用 `ScannedGenericBeanDefinition` 注册；如果既有 `@Configuration` 类又扫描到组件，配置类本身也会由扫描/显式 register 注成 bean。`ClassPathScanningCandidateComponentProvider` 的 include filter 顺序和 `isCandidateComponent` 的 independent 判断会影响嵌套内部类/非静态类是否被扫描；`@ComponentScan` 的属性（basePackages/useDefaultFilters/includeFilters/excludeFilters/nameGenerator/scopedProxy/lazyInit）由 `ComponentScanAnnotationParser` 解释，不能把 XML 与注解的扫描规则简单等同（例如 XML `<context:component-scan base-package=...>` 也默认使用 AnnotationBeanNameGenerator/AnnotationScopeMetadataResolver，但 BeanDefinition 类型、条件评估和注册入口不同）。

## 五、@Configuration 与 @Bean：ConfigurationClassPostProcessor 的二次加工

`ConfigurationClassUtils.checkConfigurationClassCandidate` 在 `refresh` 的 BDRPP 阶段判断哪些定义是配置类候选：若类有 `@Configuration` 且 `proxyBeanMethods` 不为 false → 标记 `CONFIGURATION_CLASS_ATTRIBUTE="full"`；否则若有 `@Configuration`（`proxyBeanMethods=false`）、`CANDIDATE_ATTRIBUTE=true`、或被 `@Component/@ComponentScan/@Import/@ImportResource`、`@Bean` 方法等指标命中 → 标记 `lite`；`@Configuration` 默认 `proxyBeanMethods=true`；`@Bean` 在 lite 模式下也可以存在（只是没有 CGLIB 代理，方法间直接调用不会从容器取单例）：

```java
							className, ex);
				}
				return false;
			}
		}

		Map<String, Object> config = metadata.getAnnotationAttributes(Configuration.class.getName());
		if (config != null && !Boolean.FALSE.equals(config.get("proxyBeanMethods"))) {
			beanDef.setAttribute(CONFIGURATION_CLASS_ATTRIBUTE, CONFIGURATION_CLASS_FULL);
		}
		else if (config != null || Boolean.TRUE.equals(beanDef.getAttribute(CANDIDATE_ATTRIBUTE)) ||
				isConfigurationCandidate(metadata)) {
			beanDef.setAttribute(CONFIGURATION_CLASS_ATTRIBUTE, CONFIGURATION_CLASS_LITE);
```

`ConfigurationClassPostProcessor` 实现 `BeanDefinitionRegistryPostProcessor`、`PriorityOrdered`（`getOrder()` 返回 `Ordered.LOWEST_PRECEDENCE`，但 PriorityOrdered 让它先于 Ordered/普通 BFPP），它自身由 `AnnotationConfigUtils` 注册；`postProcessBeanDefinitionRegistry` 用 `System.identityHashCode(registry)` 防重复执行，然后 `processConfigBeanDefinitions`；`postProcessBeanFactory` 再次防重复，若 BDRPP 钩子未跑则兜底 `processConfigBeanDefinitions`，再 `enhanceConfigurationClasses` 与注册 `ImportAwareBeanPostProcessor`：

```java
	@Override
	public void postProcessBeanDefinitionRegistry(BeanDefinitionRegistry registry) {
		int registryId = System.identityHashCode(registry);
		if (this.registriesPostProcessed.contains(registryId)) {
			throw new IllegalStateException(
					"postProcessBeanDefinitionRegistry already called on this post-processor against " + registry);
		}
		if (this.factoriesPostProcessed.contains(registryId)) {
			throw new IllegalStateException(
					"postProcessBeanFactory already called on this post-processor against " + registry);
		}
		this.registriesPostProcessed.add(registryId);

		processConfigBeanDefinitions(registry);
	}

	/**
	 * Prepare the Configuration classes for servicing bean requests at runtime
	 * by replacing them with CGLIB-enhanced subclasses.
	 */
	@Override
```

```java
	public void postProcessBeanFactory(ConfigurableListableBeanFactory beanFactory) {
		int factoryId = System.identityHashCode(beanFactory);
		if (this.factoriesPostProcessed.contains(factoryId)) {
			throw new IllegalStateException(
					"postProcessBeanFactory already called on this post-processor against " + beanFactory);
		}
		this.factoriesPostProcessed.add(factoryId);
		if (!this.registriesPostProcessed.contains(factoryId)) {
			// BeanDefinitionRegistryPostProcessor hook apparently not supported...
			// Simply call processConfigurationClasses lazily at this point then.
			processConfigBeanDefinitions((BeanDefinitionRegistry) beanFactory);
		}

		enhanceConfigurationClasses(beanFactory);
		beanFactory.addBeanPostProcessor(new ImportAwareBeanPostProcessor(beanFactory));
	}

	@Override
	@Nullable
	public BeanRegistrationAotContribution processAheadOfTime(RegisteredBean registeredBean) {
		Object configClassAttr = registeredBean.getMergedBeanDefinition()
				.getAttribute(ConfigurationClassUtils.CONFIGURATION_CLASS_ATTRIBUTE);
		if (ConfigurationClassUtils.CONFIGURATION_CLASS_FULL.equals(configClassAttr)) {
			return BeanRegistrationAotContribution.withCustomCodeFragments(codeFragments ->
					new ConfigurationClassProxyBeanRegistrationCodeFragments(codeFragments, registeredBean));
		}
		return null;
	}

	@Override
```

`processConfigBeanDefinitions` 收集当前 registry 中满足 `checkConfigurationClassCandidate` 的 holder，按 `ConfigurationClassUtils.getOrder` 排序；建 `ConfigurationClassParser` 与 `ConfigurationClassBeanDefinitionReader`，循环 `parser.parse(candidates)`→`parser.validate()`→`getConfigurationClasses` 去掉 `alreadyParsed`→`reader.loadBeanDefinitions(configClasses)`；若 `registry.getBeanDefinitionCount()` 增长，把新增的定义再筛一轮配置类候选（支持 `@Import`/`@Bean`/`BeanDefinitionRegistryPostProcessor` 产生的新配置类），直到没有新候选；登记 `ImportRegistry` singleton、保存 `propertySourceDescriptors`、清理 metadata cache：

```java
		if (this.environment == null) {
			this.environment = new StandardEnvironment();
		}

		// Parse each @Configuration class
		ConfigurationClassParser parser = new ConfigurationClassParser(
				this.metadataReaderFactory, this.problemReporter, this.environment,
				this.resourceLoader, this.componentScanBeanNameGenerator, registry);

		Set<BeanDefinitionHolder> candidates = new LinkedHashSet<>(configCandidates);
		Set<ConfigurationClass> alreadyParsed = CollectionUtils.newHashSet(configCandidates.size());
		do {
			StartupStep processConfig = this.applicationStartup.start("spring.context.config-classes.parse");
			parser.parse(candidates);
			parser.validate();

			Set<ConfigurationClass> configClasses = new LinkedHashSet<>(parser.getConfigurationClasses());
			configClasses.removeAll(alreadyParsed);

			// Read the model and create bean definitions based on its content
			if (this.reader == null) {
				this.reader = new ConfigurationClassBeanDefinitionReader(
						registry, this.sourceExtractor, this.resourceLoader, this.environment,
						this.importBeanNameGenerator, parser.getImportRegistry());
			}
			this.reader.loadBeanDefinitions(configClasses);
			alreadyParsed.addAll(configClasses);
			processConfig.tag("classCount", () -> String.valueOf(configClasses.size())).end();

			candidates.clear();
			if (registry.getBeanDefinitionCount() > candidateNames.length) {
				String[] newCandidateNames = registry.getBeanDefinitionNames();
				Set<String> oldCandidateNames = Set.of(candidateNames);
				Set<String> alreadyParsedClasses = CollectionUtils.newHashSet(alreadyParsed.size());
				for (ConfigurationClass configurationClass : alreadyParsed) {
					alreadyParsedClasses.add(configurationClass.getMetadata().getClassName());
				}
				for (String candidateName : newCandidateNames) {
```

`ConfigurationClassParser.parse` 对每个候选（`AnnotatedBeanDefinition` 取 metadata、`AbstractBeanDefinition` 有 class 取 class、否则 class name）创建 `ConfigurationClass` 并调用 `processConfigurationClass`：先处理 `@PropertySource`（PropertySourceRegistry，6.2 新路径）、本地/元 `@ComponentScan`（ComponentScanAnnotationParser 扫描并注册）、`@Import`（普通配置类/ImportSelector/ImportBeanDefinitionRegistrar/DeferredImportSelector）、`@ImportResource`、`@Bean` 方法、成员类、接口 default 方法等；若配置类没有非静态 `@Bean` 方法，6.2 把 full 降为 lite：

```java
	public void parse(Set<BeanDefinitionHolder> configCandidates) {
		for (BeanDefinitionHolder holder : configCandidates) {
			BeanDefinition bd = holder.getBeanDefinition();
			try {
				ConfigurationClass configClass;
				if (bd instanceof AnnotatedBeanDefinition annotatedBeanDef) {
					configClass = parse(annotatedBeanDef, holder.getBeanName());
				}
				else if (bd instanceof AbstractBeanDefinition abstractBeanDef && abstractBeanDef.hasBeanClass()) {
					configClass = parse(abstractBeanDef.getBeanClass(), holder.getBeanName());
				}
				else {
					configClass = parse(bd.getBeanClassName(), holder.getBeanName());
				}

				// Downgrade to lite (no enhancement) in case of no instance-level @Bean methods.
				if (!configClass.getMetadata().isAbstract() && !configClass.hasNonStaticBeanMethods() &&
						ConfigurationClassUtils.CONFIGURATION_CLASS_FULL.equals(
								bd.getAttribute(ConfigurationClassUtils.CONFIGURATION_CLASS_ATTRIBUTE))) {
					bd.setAttribute(ConfigurationClassUtils.CONFIGURATION_CLASS_ATTRIBUTE,
							ConfigurationClassUtils.CONFIGURATION_CLASS_LITE);
				}
			}
			catch (BeanDefinitionStoreException ex) {
				throw ex;
			}
			catch (Throwable ex) {
				throw new BeanDefinitionStoreException(
						"Failed to parse configuration class [" + bd.getBeanClassName() + "]", ex);
			}
		}

		this.deferredImportSelectorHandler.process();
	}

	private ConfigurationClass parse(AnnotatedBeanDefinition beanDef, String beanName) {
		ConfigurationClass configClass = new ConfigurationClass(
```

`ConfigurationClassBeanDefinitionReader.loadBeanDefinitionsForBeanMethod` 为每个 `@Bean` 方法：条件不满足则跳过；`@Bean(name/value)` 多个名字时第一个作 beanName、其余 `registerAlias`，否则 beanName=方法名；与已有定义冲突时走 `isOverriddenByExistingDefinition`（同 configuration class 重载方法特殊处理；scanned 同类型定义可被替换；role>APPLICATION 的框架定义可覆盖；否则在禁止 overriding 时抛 `BeanDefinitionOverrideException`）；创建 `ConfigurationClassBeanDefinition`（RootBeanDefinition+Annotated）；静态方法时设 beanClass 为配置类、`uniqueFactoryMethodName`；实例方法时 `factoryBeanName=configClass.beanName`、`uniqueFactoryMethodName`；记录 resolvedFactoryMethod；`autowireMode=AUTOWIRE_CONSTRUCTOR`、`processCommonDefinitionAnnotations`；读 `autowireCandidate`、`defaultCandidate`、`bootstrap=BACKGROUND`→`backgroundInit`、`initMethod`、`destroyMethod`；读 `@Scope` 的 `value` 与 `proxyMode`，非 NO 时通过 `ScopedProxyCreator` 生成 scoped proxy 定义；最后注册：

```java
	private void loadBeanDefinitionsForBeanMethod(BeanMethod beanMethod) {
		ConfigurationClass configClass = beanMethod.getConfigurationClass();
		MethodMetadata metadata = beanMethod.getMetadata();
		String methodName = metadata.getMethodName();

		// Do we need to mark the bean as skipped by its condition?
		if (this.conditionEvaluator.shouldSkip(metadata, ConfigurationPhase.REGISTER_BEAN)) {
			configClass.skippedBeanMethods.add(methodName);
			return;
		}
		if (configClass.skippedBeanMethods.contains(methodName)) {
			return;
		}

		AnnotationAttributes bean = AnnotationConfigUtils.attributesFor(metadata, Bean.class);
		Assert.state(bean != null, "No @Bean annotation attributes");

		// Consider name and any aliases.
		String[] explicitNames = bean.getStringArray("name");
		String beanName;
		if (explicitNames.length > 0) {
			beanName = explicitNames[0];
			// Register aliases even when overridden below.
			for (int i = 1; i < explicitNames.length; i++) {
				this.registry.registerAlias(beanName, explicitNames[i]);
```

```java
			}
		}
		else {
			// Default bean name derived from method name.
			beanName = methodName;
		}

		// Has this effectively been overridden before (for example, via XML)?
		if (isOverriddenByExistingDefinition(beanMethod, beanName)) {
			if (beanName.equals(beanMethod.getConfigurationClass().getBeanName())) {
				throw new BeanDefinitionStoreException(beanMethod.getConfigurationClass().getResource().getDescription(),
						beanName, "Bean name derived from @Bean method '" + beanMethod.getMetadata().getMethodName() +
						"' clashes with bean name for containing configuration class; please make those names unique!");
			}
			return;
		}

		ConfigurationClassBeanDefinition beanDef = new ConfigurationClassBeanDefinition(configClass, metadata, beanName);
		beanDef.setSource(this.sourceExtractor.extractSource(metadata, configClass.getResource()));

		if (metadata.isStatic()) {
```

```java
		beanDef.setAutowireMode(AbstractBeanDefinition.AUTOWIRE_CONSTRUCTOR);
		AnnotationConfigUtils.processCommonDefinitionAnnotations(beanDef, metadata);

		boolean autowireCandidate = bean.getBoolean("autowireCandidate");
		if (!autowireCandidate) {
			beanDef.setAutowireCandidate(false);
		}

		boolean defaultCandidate = bean.getBoolean("defaultCandidate");
		if (!defaultCandidate) {
			beanDef.setDefaultCandidate(false);
		}

		Bean.Bootstrap instantiation = bean.getEnum("bootstrap");
		if (instantiation == Bean.Bootstrap.BACKGROUND) {
			beanDef.setBackgroundInit(true);
		}

		String initMethodName = bean.getString("initMethod");
		if (StringUtils.hasText(initMethodName)) {
			beanDef.setInitMethodName(initMethodName);
		}

		String destroyMethodName = bean.getString("destroyMethod");
		beanDef.setDestroyMethodName(destroyMethodName);

		// Consider scoping
		ScopedProxyMode proxyMode = ScopedProxyMode.NO;
		AnnotationAttributes attributes = AnnotationConfigUtils.attributesFor(metadata, Scope.class);
		if (attributes != null) {
			beanDef.setScope(attributes.getString("value"));
			proxyMode = attributes.getEnum("proxyMode");
```

`enhanceConfigurationClasses` 遍历 configBeanDefs（full 配置类的 `AbstractBeanDefinition`），设置 `AutoProxyUtils.PRESERVE_TARGET_CLASS_ATTRIBUTE=true`，用 `ConfigurationClassEnhancer.enhance(configClass,beanClassLoader)` 生成 CGLIB 子类并替换 bean class；`ConfigurationClassEnhancer` 通过 `Enhancer` + `BeanMethodInterceptor`/`BeanFactoryAwareMethodInterceptor`/`EnhancedConfiguration`（`BeanFactory` 字段）实现 `@Bean` 方法调用拦截：full 配置类内部调用另一个 `@Bean` 方法时，先查容器 singleton 再创建，而不是每次 new；若增强失败（final 类/方法等）抛 `BeanDefinitionStoreException("Could not enhance configuration class ... Consider declaring @Configuration(proxyBeanMethods=false)...")`；`enhance` 对已 `EnhancedConfiguration` 的类直接返回（重复 CPP/重复 <context:annotation-config> 无害提示），类加载器不一致时按 `SmartClassLoader`/包可见性回退：

```java
	public Class<?> enhance(Class<?> configClass, @Nullable ClassLoader classLoader) {
		if (EnhancedConfiguration.class.isAssignableFrom(configClass)) {
			if (logger.isDebugEnabled()) {
				logger.debug(String.format("Ignoring request to enhance %s as it has " +
						"already been enhanced. This usually indicates that more than one " +
						"ConfigurationClassPostProcessor has been registered (for example, via " +
						"<context:annotation-config>). This is harmless, but you may " +
						"want check your configuration and remove one CCPP if possible",
						configClass.getName()));
			}
			return configClass;
		}

		try {
			// Use original ClassLoader if config class not locally loaded in overriding class loader
			boolean classLoaderMismatch = (classLoader != null && classLoader != configClass.getClassLoader());
			if (classLoaderMismatch && classLoader instanceof SmartClassLoader smartClassLoader) {
				classLoader = smartClassLoader.getOriginalClassLoader();
				classLoaderMismatch = (classLoader != configClass.getClassLoader());
			}
			// Use original ClassLoader if config class relies on package visibility
			if (classLoaderMismatch && reliesOnPackageVisibility(configClass)) {
				classLoader = configClass.getClassLoader();
				classLoaderMismatch = false;
			}
			Enhancer enhancer = newEnhancer(configClass, classLoader);
			Class<?> enhancedClass = createClass(enhancer, classLoaderMismatch);
			if (logger.isTraceEnabled()) {
				logger.trace(String.format("Successfully enhanced %s; enhanced class name is: %s",
						configClass.getName(), enhancedClass.getName()));
			}
			return enhancedClass;
		}
		catch (CodeGenerationException ex) {
			throw new BeanDefinitionStoreException("Could not enhance configuration class [" + configClass.getName() +
					"]. Consider declaring @Configuration(proxyBeanMethods=false) without inter-bean references " +
					"between @Bean methods on the configuration class, avoiding the need for CGLIB enhancement.", ex);
		}
	}
```

full/lite 的实际差异可用两段配置说明：`@Configuration class AppConfig { @Bean public A a() { return new A(b()); } @Bean public B b() { return new B(); } }` 默认是 full，`ConfigurationClassEnhancer` 生成 CGLIB 子类，`AppConfig.a()` 内调用 `b()` 会被 `BeanMethodInterceptor` 拦截并从容器获取 `B`（若容器还没有则创建），保证 `a` 内拿到的 `B` 与容器里的 `b` singleton 是同一对象；若写成 `@Configuration(proxyBeanMethods = false)` 或把配置类只标 `@Component`（lite），`a()` 直接调 `b()` 是普通 Java 调用，每次 new 一个 `B`，容器里的 `b` bean 是另一个实例，这正是“lite 模式不能靠方法互调共享 singleton”的原因。`@Bean` 方法返回 `BeanDefinition`/`BeanFactoryPostProcessor`/`BeanPostProcessor` 时要注意早初始化/配置类增强；6.2 的 `ConfigurationClassParser` 对没有实例 `@Bean` 方法的 full 类会降级为 lite，并在 `ConfigurationClassPostProcessor` 里对 non-static `@Bean` 返回 `BeanDefinitionRegistryPostProcessor` 的情况给出提示（需要改为 static/`proxyBeanMethods=false`）；`@Import` 的 `ImportSelector`/`DeferredImportSelector`/`ImportBeanDefinitionRegistrar` 会在解析阶段把外部配置或注册器引入，`DeferredImportSelector` 延迟到所有配置类解析后处理（触发排序/自动配置场景，SP10 Boot 自动配置会用到）；`@ComponentScan` 在 `doProcessConfigurationClass` 中可以递归发现新的配置类并回到 `processConfigBeanDefinitions` 的循环，直到没有新的候选。

## 六、refresh：容器启动模板与“定义→实例”的边界

`AbstractApplicationContext.refresh` 是模板方法（6.2 增加 `startupShutdownLock`、`startupShutdownThread` 和 `StartupStep` 指标）：`prepareRefresh`→`obtainFreshBeanFactory`→`prepareBeanFactory`→`postProcessBeanFactory`→`invokeBeanFactoryPostProcessors`→`registerBeanPostProcessors`→`initMessageSource`→`initApplicationEventMulticaster`→`onRefresh`→`registerListeners`→`finishBeanFactoryInitialization`→`finishRefresh`；其中 `invokeBeanFactoryPostProcessors` 是定义能被 `@Configuration`/`@Bean`/`<context:...>` 等扩展的关键：`PostProcessorRegistrationDelegate` 先把 context 手工 `addBeanFactoryPostProcessor` 的处理器执行，再对 registry 中所有 `BeanDefinitionRegistryPostProcessor` 按 PriorityOrdered/Ordered/其余分组排序，先 `postProcessBeanDefinitionRegistry`（可以继续注册新的 BDRPP，所以"其余"用迭代直到稳定），然后 `postProcessBeanFactory`；随后普通 `BeanFactoryPostProcessor` 同样按 PriorityOrdered/Ordered/其余执行；`registerBeanPostProcessors` 只注册后续 `getBean` 时要用的 BeanPostProcessor（排序），不在这里实例化业务 bean；`finishBeanFactoryInitialization` 在设置转换服务/嵌入值解析器后调用 `freezeConfiguration`（冻结定义名、清 metadata cache）并 `preInstantiateSingletons` 实例化非懒单例；最后 `finishRefresh` 触发 LifecycleProcessor.onRefresh 与 `ContextRefreshedEvent`：

```java
	public void refresh() throws BeansException, IllegalStateException {
		this.startupShutdownLock.lock();
		try {
			this.startupShutdownThread = Thread.currentThread();

			StartupStep contextRefresh = this.applicationStartup.start("spring.context.refresh");

			// Prepare this context for refreshing.
			prepareRefresh();

			// Tell the subclass to refresh the internal bean factory.
			ConfigurableListableBeanFactory beanFactory = obtainFreshBeanFactory();

			// Prepare the bean factory for use in this context.
			prepareBeanFactory(beanFactory);

			try {
				// Allows post-processing of the bean factory in context subclasses.
				postProcessBeanFactory(beanFactory);

				StartupStep beanPostProcess = this.applicationStartup.start("spring.context.beans.post-process");
				// Invoke factory processors registered as beans in the context.
				invokeBeanFactoryPostProcessors(beanFactory);
				// Register bean processors that intercept bean creation.
				registerBeanPostProcessors(beanFactory);
				beanPostProcess.end();

```

```java
				// Initialize message source for this context.
				initMessageSource();

				// Initialize event multicaster for this context.
				initApplicationEventMulticaster();

				// Initialize other special beans in specific context subclasses.
				onRefresh();

				// Check for listener beans and register them.
				registerListeners();

				// Instantiate all remaining (non-lazy-init) singletons.
				finishBeanFactoryInitialization(beanFactory);

				// Last step: publish corresponding event.
				finishRefresh();
			}

			catch (RuntimeException | Error ex) {
				if (logger.isWarnEnabled()) {
```

`prepareBeanFactory` 是上下文把自身能力注入内部 BeanFactory 的地方：设置 bean classloader、`StandardBeanExpressionResolver`（SpEL `#{}`）、`ResourceEditorRegistrar`；加 `ApplicationContextAwareProcessor`（处理 `ApplicationContextAware`、`EnvironmentAware`、`EmbeddedValueResolverAware`、`ResourceLoaderAware`、`ApplicationEventPublisherAware`、`MessageSourceAware`、`ApplicationStartupAware` 等回调）并 `ignoreDependencyInterface` 避免这些接口被当普通依赖注入；注册可解析依赖 `BeanFactory→beanFactory`、`ResourceLoader/ApplicationEventPublisher/ApplicationContext→this`；加 `ApplicationListenerDetector`；如存在 LoadTimeWeaver 则准备临时 classloader；注册默认环境 bean（`environment`、`systemProperties`、`systemEnvironment`、`applicationStartup`）供 `@Value`/`getBean` 使用：

```java
	protected void prepareBeanFactory(ConfigurableListableBeanFactory beanFactory) {
		// Tell the internal bean factory to use the context's class loader etc.
		beanFactory.setBeanClassLoader(getClassLoader());
		beanFactory.setBeanExpressionResolver(new StandardBeanExpressionResolver(beanFactory.getBeanClassLoader()));
		beanFactory.addPropertyEditorRegistrar(new ResourceEditorRegistrar(this, getEnvironment()));

		// Configure the bean factory with context callbacks.
		beanFactory.addBeanPostProcessor(new ApplicationContextAwareProcessor(this));
		beanFactory.ignoreDependencyInterface(EnvironmentAware.class);
		beanFactory.ignoreDependencyInterface(EmbeddedValueResolverAware.class);
		beanFactory.ignoreDependencyInterface(ResourceLoaderAware.class);
		beanFactory.ignoreDependencyInterface(ApplicationEventPublisherAware.class);
		beanFactory.ignoreDependencyInterface(MessageSourceAware.class);
		beanFactory.ignoreDependencyInterface(ApplicationContextAware.class);
		beanFactory.ignoreDependencyInterface(ApplicationStartupAware.class);

		// BeanFactory interface not registered as resolvable type in a plain factory.
		// MessageSource registered (and found for autowiring) as a bean.
		beanFactory.registerResolvableDependency(BeanFactory.class, beanFactory);
		beanFactory.registerResolvableDependency(ResourceLoader.class, this);
		beanFactory.registerResolvableDependency(ApplicationEventPublisher.class, this);
		beanFactory.registerResolvableDependency(ApplicationContext.class, this);

		// Register early post-processor for detecting inner beans as ApplicationListeners.
		beanFactory.addBeanPostProcessor(new ApplicationListenerDetector(this));

		// Detect a LoadTimeWeaver and prepare for weaving, if found.
		if (!NativeDetector.inNativeImage() && beanFactory.containsBean(LOAD_TIME_WEAVER_BEAN_NAME)) {
			beanFactory.addBeanPostProcessor(new LoadTimeWeaverAwareProcessor(beanFactory));
			// Set a temporary ClassLoader for type matching.
			beanFactory.setTempClassLoader(new ContextTypeMatchClassLoader(beanFactory.getBeanClassLoader()));
```

`finishBeanFactoryInitialization` 的末尾是 `beanFactory.setTempClassLoader(null)`、`freezeConfiguration()`、`preInstantiateSingletons()`；6.2 中 `preInstantiateSingletons` 还对 `backgroundInit` 的 bean 使用 bootstrap executor，主流仍逐个 `preInstantiateSingleton`；`refresh` 的 `catch (RuntimeException | Error)` 调用 `destroyBeans()` + `cancelRefresh(ex)` 并重抛，说明“启动失败会销毁已经创建的单例”；`close()` 走 `doClose`/`destroyBeans`/`closeBeanFactory`/`onClose`；`register`/`scan` 与 `refresh` 分离的意义：可以手工配置 `Environment`、`BeanNameGenerator`、`ScopeMetadataResolver`、`allowBeanDefinitionOverriding`、`allowCircularReferences` 等之后再 refresh（SP4 会用到 `allowCircularReferences`）。

实际排障中最容易混淆的是“refresh 前/中/后三个阶段”：`register/scan` 发生在 refresh 前，`ConfigurationClassPostProcessor`/其他 BDRPP 发生在 `invokeBeanFactoryPostProcessors`（refresh 中），普通 `BeanFactoryPostProcessor` 也在这一阶段但排在 BDRPP 之后，`BeanPostProcessor` 注册在 `registerBeanPostProcessors`，而业务 bean 的实例化在 `finishBeanFactoryInitialization`（仍属于 refresh 中，且在 post-processor 注册之后）。因此在 `register` 之后、`refresh` 之前通过 `beanFactory.getBeanDefinition` 看到的只是原始定义（尚未经过 `@Configuration`/`@Bean` 展开）；在 `refresh` 完成后手工注册同名 BeanDefinition 不会触发 `ConfigurationClassPostProcessor` 重新解析，也不会重新执行一遍 BFPP，通常只在测试或动态配置中谨慎使用。`refresh` 失败时的回滚只清理本次已创建 singleton/资源并取消 active（`destroyBeans/cancelRefresh`），不会恢复被覆盖的 BeanDefinition，也不会撤销 `registerBeanDefinition` 对 map 的修改——所以启动失败后的上下文不可复用，需要重新创建；`close()` 走 `doClose`（发布 ContextClosedEvent、LifecycleProcessor.onClose、destroyBeans、closeBeanFactory、onClose）与 `AbstractApplicationContext` 的上下文状态机，SP11 事件机制会展开 `publishEvent`。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **容器接口/实现**：`BeanFactory`：`getBean(name/requiredType/args)`、`containsBean`、`isSingleton`、`isPrototype`、`isTypeMatch`、`getType`、`getAliases`、`getBeanProvider`，`FACTORY_BEAN_PREFIX="&"`；`ApplicationContext extends EnvironmentCapable,ListableBeanFactory,HierarchicalBeanFactory,MessageSource,ApplicationEventPublisher,ResourcePatternResolver`，额外提供 `getId/getApplicationName/getDisplayName/getStartupDate/getParent/getAutowireCapableBeanFactory`；`DefaultListableBeanFactory extends AbstractAutowireCapableBeanFactory implements ConfigurableListableBeanFactory,BeanDefinitionRegistry,Serializable`；`beanDefinitionMap=ConcurrentHashMap(256)`、`beanDefinitionNames=ArrayList(256)`、`frozenBeanDefinitionNames`、`allowBeanDefinitionOverriding` 为 `Boolean` 默认 null、`isAllowBeanDefinitionOverriding()= !Boolean.FALSE.equals(...)` 即 true；`allowEagerClassLoading=true`、`autowireCandidateResolver=SimpleAutowireCandidateResolver.INSTANCE`（AnnotationConfigUtils 会换成 ContextAnnotationAutowireCandidateResolver）；`preInstantiateSingletons` 对非 abstract 的 singleton（含 `backgroundInit` 的异步路径）预实例化，最后调用 `SmartInitializingSingleton.afterSingletonsInstantiated()`。
- **BeanDefinition 默认值**：`scope=""`（等价 singleton，合并时补 singleton）、`abstract=false`、`lazyInit=null`（合并/创建时按默认 false 处理；配置注解/XML 可设）、`autowireMode=AUTOWIRE_NO`、`autowireCandidate=true`、`defaultCandidate=true`、`primary=false`、`fallback=false`、`backgroundInit=false`、`dependsOn=null`、`factoryBeanName=null`、`factoryMethodName=null`、`constructorArgumentValues=null`/`propertyValues=null`、`initMethodNames=null`/`destroyMethodNames=null`、`enforceInitMethod=true`/`enforceDestroyMethod=true`、`role=ROLE_APPLICATION(0)`、`nonPublicAccessAllowed=true`、`lenientConstructorResolution=true`、`synthetic=false`、`qualifiers` 空 `LinkedHashMap`；`ROLE_SUPPORT=1`、`ROLE_INFRASTRUCTURE=2`；`isSingleton` 判断 scope 是 singleton 或空串，`isPrototype` 仅 prototype；`BeanFactory` 的 `&` 是 FactoryBean 本体前缀；`BeanDefinitionHolder` 保存 definition+beanName+aliases；`BeanDefinitionReaderUtils` 注册主名+aliases。
- **合并/注册**：无 parent：`RootBeanDefinition.cloneBeanDefinition()` 或 `new RootBeanDefinition(bd)`；有 parent：递归父 merged + `new RootBeanDefinition(pbd)` + `overrideFrom(bd)`；空 scope 补 singleton；内部 bean 外层非 singleton 时继承外层 scope；`mergedBeanDefinitions` 为 ConcurrentHashMap；`registerBeanDefinition` 校验 `AbstractBeanDefinition.validate()`；覆盖允许时既存定义 put 替换、必要时 `resetBeanDefinition`（清 merged、destroySingleton、通知 MergedBeanDefinitionPostProcessor、递归 parent 子定义）；`beanDefinitionNames` 在启动阶段直接 add、创建开始后复制列表同步；`primaryBeanNamesWithType` 标记 primary；`freezeConfiguration` 清 metadata cache 并冻结 names/不允许再注册配置变更（`postProcessBeanFactory` 后不应再改定义）。
- **XML 注册**：`XmlBeanDefinitionReader` 默认 `autoDetectDocumentValidations`/`validationMode`；`doLoadBeanDefinitions`：`doLoadDocument`→`registerBeanDefinitions(Document,Resource)`→`DefaultBeanDefinitionDocumentReader.registerBeanDefinitions`；`parseBeanDefinitions` 判断默认命名空间：import/alias/bean/nested beans，否则 `parseCustomElement`；`parseBeanDefinitionElement` 创建 `GenericBeanDefinition`（`BeanDefinitionReaderUtils.createBeanDefinition`）；`id/name`（name 可多值变 aliases，无 id 取第一个 name；无 name 用 generatedBeanName；保留 class name alias 以兼容）；XML 属性：class/parent/scope/abstract/lazy-init/autowire/depends-on/autowire-candidate/primary/init-method/destroy-method/factory-method/factory-bean；子元素 property/constructor-arg/qualifier/lookup-method/replaced-method/meta；XML 默认 bean 是 singleton（scope 不写即空→默认）；`registerBeanDefinition` 先定义后 aliases；`<import>` 递归；`<alias>` 调 registerAlias。
- **注解注册**：`AnnotationConfigApplicationContext` 有 `reader`/`scanner`；无参构造后需 `register`/`scan` + `refresh`；`(Class...)`/`(String...)` 构造自动 register/scan + refresh；`setEnvironment` 同时传给 reader/scanner；`setBeanNameGenerator` 同时传给 reader/scanner 并注册单例 `AnnotationConfigUtils.CONFIGURATION_BEAN_NAME_GENERATOR`；`AnnotatedBeanDefinitionReader` 构造注册 `ConfigurationClassPostProcessor`、`AutowiredAnnotationBeanPostProcessor`、可选 `CommonAnnotationBeanPostProcessor`/`PersistenceAnnotationBeanPostProcessor`、`EventListenerMethodProcessor`、`DefaultEventListenerFactory`；`doRegisterBean` 流程：AnnotatedGenericBeanDefinition→ConditionEvaluator→CANDIDATE_ATTRIBUTE→supplier→ScopeMetadata→beanName→processCommonDefinitionAnnotations→qualifiers/customizers→applyScopedProxyMode→registerBeanDefinition。
- **组件扫描/bean 名**：`ClassPathBeanDefinitionScanner.doScan`：`findCandidateComponents`→scope、beanName、postProcessBeanDefinition、processCommonDefinitionAnnotations、checkCandidate、applyScopedProxyMode、registerBeanDefinition；`ClassPathScanningCandidateComponentProvider` 默认 filters：`AnnotationTypeFilter(Component.class)` + 存在时 Jakarta/Javax `ManagedBean`、`Named`（include），exclude 默认无；候选要求 independent（top-level/static nested）；`componentsIndex`（`META-INF/spring.components`）存在且 filters 支持时用索引；bean name 默认 `AnnotationBeanNameGenerator`：显式注解 value 优先，否则短类名首字母小写，前两位大写保持（`URLFoo`）；`@Bean` 默认方法名，`@Bean(name/value)` 第一个为主名其余 alias；`@Configuration` 类本身也被注册为 bean（扫描/register 的配置类），`@Bean` 实例方法的 `factoryBeanName` 指向它。
- **@Configuration/@Bean**：`ConfigurationClassUtils`：`@Configuration(proxyBeanMethods=true)` → full；`proxyBeanMethods=false`、`CANDIDATE_ATTRIBUTE`、`@Component/@ComponentScan/@Import/@ImportResource/@Bean` → lite；`ConfigurationClassPostProcessor`（BDRPP、PriorityOrdered、getOrder=LOWEST_PRECEDENCE）在 `postProcessBeanDefinitionRegistry`/`postProcessBeanFactory` 每 registry/factory 只能一次；`processConfigBeanDefinitions` 收集候选、按 order 排序、循环 parse→validate→load→检查新增候选，直到稳定；`ConfigurationClassParser` 处理 `@PropertySource`、`@ComponentScan`、`@Import`（Configuration/ImportSelector/ImportBeanDefinitionRegistrar/DeferredImportSelector）、`@ImportResource`、`@Bean`、成员类、默认方法；6.2 无实例 `@Bean` 方法时 full→lite（`hasNonStaticBeanMethods`）；`ConfigurationClassBeanDefinitionReader`：`@Bean` 条件不满足跳过；名字 name[0] 或方法名；重载冲突/覆盖规则（同配置类重载→setNonUnique；scanned 同类型可替换；role>APPLICATION 可覆盖；禁止覆盖时 `BeanDefinitionOverrideException`；与配置类 bean name 冲突抛 `BeanDefinitionStoreException`）；静态 @Bean：beanClass=配置类 + uniqueFactoryMethodName；实例 @Bean：factoryBeanName=配置类 beanName + uniqueFactoryMethodName；`autowireMode=AUTOWIRE_CONSTRUCTOR`；@Bean 属性 autowireCandidate/defaultCandidate/bootstrap(BACKGROUND→backgroundInit)/initMethod/destroyMethod；@Scope 的 value/proxyMode（非 NO→ScopedProxyCreator）；`@Bean` 方法标记 `ConfigurationClassBeanDefinition`（RootBeanDefinition 子类）；注册前 `isOverriddenByExistingDefinition`。
- **增强/refresh**：`ConfigurationClassEnhancer.enhance`：已 `EnhancedConfiguration` → 直接返回（重复 CPP/context:annotation-config 无害）；`Enhancer`（CGLIB）生成子类，`BeanMethodInterceptor` 拦截 full 配置类内 `@Bean` 方法调用（容器内已有则返回容器 bean，否则 proceed），`BeanFactoryAwareMethodInterceptor` 注入 BeanFactory；增强失败抛 `BeanDefinitionStoreException` 提示 `proxyBeanMethods=false`；`enhanceConfigurationClasses` 设 `PRESERVE_TARGET_CLASS_ATTRIBUTE=true` 并替换 beanClass；`ImportAwareBeanPostProcessor` 后续处理 ImportAware；`AbstractApplicationContext.refresh` 步骤/顺序/异常 `destroyBeans`+`cancelRefresh`；`prepareBeanFactory` 注册 `ApplicationContextAwareProcessor`、ignoreDependencyInterface、resolvable dependency、`ApplicationListenerDetector`、environment beans；`PostProcessorRegistrationDelegate`：BDRPP 先 PriorityOrdered→Ordered→其余循环，再 BFPP PriorityOrdered→Ordered→其余；`finishBeanFactoryInitialization`：准备 bootstrap/ConversionService/embedded value resolver，freezeConfiguration，preInstantiateSingletons；`refresh` 异常 `destroyBeans`/`cancelRefresh`；`close` doClose/destroyBeans/closeBeanFactory/onClose。

### 7.2 排障清单

- **BeanDefinition 明明注册了但 getBean 找不到/报 NoSuchBeanDefinitionException**：确认 `registerBeanDefinition` 所在 registry 与 `getBean` 的 BeanFactory 是同一个（ApplicationContext 内部 DefaultListableBeanFactory，parent/child 层次可能不同）；`containsBeanDefinition` 只看当前 factory；`getBean` 会查 parentBeanFactory（`doGetBean` 先 singleton，再 parent 委托）；`@Configuration`/`@Bean` 的二次注册发生在 `invokeBeanFactoryPostProcessors`，若手工在 refresh 之后才 registerBeanDefinition 或才加 `BeanFactoryPostProcessor` 不会自动重跑；`@Conditional`/`@Profile`/`ConditionEvaluator.shouldSkip` 可能让整个 `@Bean`/配置类被跳过；`@Bean` beanName 冲突被 `isOverriddenByExistingDefinition` 跳过/抛异常；`scan` 未包含 BasePackage 或类不独立、没有匹配 include filter。
- **同名覆盖/BeanDefinitionOverrideException/旧单例残留**：默认 `allowBeanDefinitionOverriding=true`，Spring Boot 默认 false；`BeanDefinitionOverrideException` 看同名定义来源/role/是否 scanned 同类型/是否同配置类重载；`@Bean` 方法名与配置类 bean name 相同会专门抛 `BeanDefinitionStoreException("Bean name derived from @Bean method ... clashes ...")`；覆盖会 `resetBeanDefinition` 清 merged 缓存、destroy singleton、重置子定义，但若在创建过程中或手动持有旧对象引用，旧实例可能已被业务持有；Spring 6.2 `@Bean` 重载同名会标记 nonUniqueFactoryMethodName，不再支持通过重载选方法；XML `<bean>` 同 id 重复注册覆盖行为同 registry；`<context:component-scan>`/`@ComponentScan` 重复扫描同名类要查 `checkCandidate`/`ConflictingBeanDefinitionException`（不同类同 bean name）。
- **@Configuration/@Bean 不生效/被当成普通方法/重复执行**：`@Configuration` 类必须是候选（`checkConfigurationClassCandidate`），若是普通 new 出来的对象直接用 `@Bean` 方法不会被容器管理；full 模式需要 CGLIB（类/方法不能 final、不可 private 等），失败看 `Could not enhance configuration class`；`proxyBeanMethods=false` 是 lite，配置类中方法互调不会经容器，若需要单例语义应注入或改为 full；`@Bean` 方法若返回 `BeanDefinition`/`BeanFactoryPostProcessor`/`BeanPostProcessor` 等要遵循生命周期（BFPP 会被提前实例化/方法应 static 以避免配置类日志/提前实例化，6.2 有相关校验）；`@Bean` 的 `destroyMethod` 默认推断 `close/shutdown`（`AbstractBeanDefinition.INFER_METHOD="(inferred)"` 机制见 SP2）；`@Bean` 静态方法/实例方法 factoryBeanName 语义不同，实际 `factory-method` 解析由 `ConstructorResolver` 完成（SP2）。
- **refresh 启动/关闭顺序错**：手工 new `AnnotationConfigApplicationContext()` 后只 register 不 refresh → 定义未加工（ConfigurationClassPostProcessor 未跑）、bean 未实例化；`GenericApplicationContext` refresh 只能一次，两次抛 `IllegalStateException`（“refresh already called”/BeanFactory 已 set）；`ClassPathXmlApplicationContext` 构造默认 refresh=true，若传入 false 需要手动 refresh；`refresh` 失败会 destroyBeans/cancelRefresh，不可继续使用；`register`/`scan` 后再改 `allowBeanDefinitionOverriding`/`allowCircularReferences`/`setEnvironment` 必须在 refresh 前；在 `refresh` 之后添加 BDRPP/BFPP 不生效；`registerBeanDefinition` 在 `freezeConfiguration` 之后修改/注册可能受限或破坏元数据缓存；`@Configuration` 与 XML 同时定义同名 bean 时后者是否覆盖取决于覆盖开关和注册顺序。
- **XML/命名空间解析异常**：`XmlBeanDefinitionStoreException`/`BeanDefinitionStoreException` 看 line number/resource；`BeanDefinitionParserDelegate` 未知自定义元素需要对应 `NamespaceHandler`；`<import>` 相对路径按当前资源 URL 解析、找不到资源报 `FileNotFoundException`/IOException 包成 BeanDefinitionStoreException；XML 中 `class` 不存在在 classLoader 已设时会 `ClassNotFoundException` 包 `BeanDefinitionStoreException`，`parent` 找不到在合并时抛 `BeanDefinitionStoreException("Could not resolve parent bean definition ...")`；`<bean>` 缺 class 且有 parent 时合法（父定义继承），两者都无则报 `BeanDefinitionStoreException`（`beanDefinition` 为 null 由 parser error 报出）；`scope` 拼写错误不会立即报错，要到创建时 `No scope registered for scope name`；`abstract=true` 的定义不能被实例化（`BeanIsAbstractException`）；XML `autowire="..."`/`default-*` 属性传播受嵌套 `<beans>` 的 delegate defaults 影响。
- **条件/扫描/bean 名坑**：`@Conditional` 在配置类解析（PARSE_CONFIGURATION）和注册 @Bean（REGISTER_BEAN）阶段都会评估，实现 `ConfigurationCondition` 要注意 phase；`@Profile` 通过 `ConditionEvaluator` 走环境 profiles；`@ComponentScan` 的 `basePackages` 是相对配置类包，`includeFilters/excludeFilters` 顺序是 `exclude` 先?（`ClassPathScanningCandidateComponentProvider.isCandidateComponent` 先 include 后 exclude；custom filters）；`@ComponentScan` 默认不扫描 `@ComponentScan` 所在类本身之外的接口/注解类，只扫独立类；`@Component` 的显式 `value` 与 `@Named` 冲突时 Spring 组件注解优先（注释；AnnotationBeanNameGenerator `getExplicitBeanName` 顺序）；`@Bean` 方法名与配置类名冲突/同名 `@Bean` 不同方法需要 name 指定或覆盖策略；`@Bean` 返回类型为接口时按声明返回类型做类型匹配/`@Primary/@Priority`（SP3）。
- **类型/合并/缓存**：`getMergedBeanDefinition` 的 merged 缓存会被覆盖/重置；`freezeConfiguration` 后 `getBeanDefinitionNames` 返回 frozen 副本；`@Bean`/`RootBeanDefinition` 的 targetType/factoryMethodReturnType 缓存与 factory method 解析失败有关（`factoryMethodToIntrospect`）；`BeanDefinition.isSingleton` 的空 scope 在未合并时是 true，但 prototype parent 子定义合并后可能改变；自定义 `Scope` 要注册到 `ConfigurableBeanFactory.registerScope`，否则创建时报 `No scope registered`；`BeanDefinition` 的 `role` 影响 `@Bean` 覆盖/基础设施 bean 识别（ROLE_INFRASTRUCTURE 的内部 bean 不会被普通覆盖保护）；`@Role`/`@Description` 等注解在 `processCommonDefinitionAnnotations` 里映射到定义字段。
- **与后续篇的边界**：`BeanDefinition` 的 `constructorArgumentValues/propertyValues/methodOverrides/init/destroy` 只是元数据；属性填充、`@Autowired`、AOP 代理、`BeanPostProcessor`、循环依赖分别是 SP2–SP6；`@Bean` 方法的 factory method 调用/参数注入/返回值处理是 SP2；`@Value`/占位符解析由 `BeanFactoryPostProcessor`（如 `PropertySourcesPlaceholderConfigurer`/`ConfigurationProperties`）在定义阶段或实例化阶段完成，别把 `@Configuration` 解析和 `@Value` 解析混为一谈。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| BeanFactory 与 ApplicationContext、DefaultListableBeanFactory 的关系？ | `BeanFactory` 最小 IoC 契约（getBean/containsBean/isSingleton/isTypeMatch/getType/getAliases/& FactoryBean）；`ApplicationContext` 继承 `ListableBeanFactory`/`HierarchicalBeanFactory` + EnvironmentCapable/MessageSource/ApplicationEventPublisher/ResourcePatternResolver，并持有内部 BeanFactory；`DefaultListableBeanFactory` 继承 `AbstractAutowireCapableBeanFactory`，实现 `ConfigurableListableBeanFactory`、`BeanDefinitionRegistry`、`Serializable`，是定义注册/查询/合并/预实例化的核心；`AnnotationConfigApplicationContext` 内部 new `DefaultListableBeanFactory` 并 new `AnnotatedBeanDefinitionReader`/`ClassPathBeanDefinitionScanner`。 |
| BeanDefinition 是什么？有哪些实现/默认值？ | 是 bean 的元数据（不是实例）：class/scope/abstract/lazy/autowire/dependsOn/autowireCandidate/defaultCandidate/primary/fallback/factoryBeanName/factoryMethodName/constructor args/property values/init/destroy/role/description/qualifiers/attributes/resolvableType/source/resource；`BeanDefinition` 的 scope 常量、ROLE 常量；`AbstractBeanDefinition` 默认 `scope=""`（合并成 singleton）、`abstract=false`、`lazyInit=null`、`autowireMode=AUTOWIRE_NO`、`autowireCandidate=true`、`defaultCandidate=true`、`primary=false`、`fallback=false`、`backgroundInit=false`、`role=ROLE_APPLICATION`、`enforceInitMethod/DestroyMethod=true`；`GenericBeanDefinition`（XML/声明式，parentName 可改）、`RootBeanDefinition`（合并视图/`@Bean`/supplier，带 targetType/factoryMethodReturnType 缓存）、`ChildBeanDefinition`（旧式 parent）、`AnnotatedGenericBeanDefinition`（register）、`ScannedGenericBeanDefinition`（scan）、`ConfigurationClassBeanDefinition`（@Bean 方法，Root+Annotated）；`BeanDefinitionHolder` 存 definition/name/aliases；`BeanDefinitionReaderUtils.registerBeanDefinition` 注册主名+aliases。 |
| XML 如何变成 BeanDefinition？ | `XmlBeanDefinitionReader.doLoadBeanDefinitions`→DOM→`DefaultBeanDefinitionDocumentReader.doRegisterBeanDefinitions`→`parseBeanDefinitions` 区分默认/自定义命名空间；默认命名空间 `import/alias/bean/nested beans`；`processBeanDefinition`→`BeanDefinitionParserDelegate.parseBeanDefinitionElement`→`BeanDefinitionReaderUtils.createBeanDefinition`（`GenericBeanDefinition`，class/classLoader/parentName）→`parseBeanDefinitionAttributes`（scope/abstract/lazy-init/autowire/depends-on/autowire-candidate/primary/init-method/destroy-method/factory-method/factory-bean）→constructor-arg/property/qualifier/lookup-method/replaced-method/meta→`BeanDefinitionHolder`→`registerBeanDefinition`（先主名再 aliases）；`id/name` 规则（无 id 取名字段第一个；name 多值作 aliases；无名字自动生成）；`<import>` 递归、`<alias>` 调 `registerAlias`。 |
| 注解/扫描/@Bean 如何注册？ | `AnnotationConfigApplicationContext` 持`AnnotatedBeanDefinitionReader`+`ClassPathBeanDefinitionScanner`；`AnnotatedBeanDefinitionReader` 构造调 `AnnotationConfigUtils.registerAnnotationConfigProcessors`（ConfigurationClassPostProcessor/AutowiredAnnotationBeanPostProcessor/CommonAnnotationBeanPostProcessor/JPA/EventListener 等）；`doRegisterBean`：AnnotatedGenericBeanDefinition→ConditionEvaluator→CANDIDATE_ATTRIBUTE→supplier→@Scope→beanName→processCommonDefinitionAnnotations→qualifiers/customizers→ScopedProxyMode→register；`ClassPathBeanDefinitionScanner.doScan`：findCandidateComponents（默认 @Component 元注解 filter+ManagedBean/Named）→scope/beanName/postProcess/processCommon/checkCandidate/proxy/register；`AnnotationBeanNameGenerator` 显式注解值优先，否则短类名首字母小写（前两位大写保持）；`@Bean` 默认方法名、`name/value` 多值，`@Configuration` 类本身也是 bean。 |
| @Configuration/@Bean 的二次处理？ | `ConfigurationClassUtils` 判断 full（`@Configuration(proxyBeanMethods=true)` 默认）或 lite（`proxyBeanMethods=false`/CANDIDATE_ATTRIBUTE/@Component/@ComponentScan/@Import/@ImportResource/@Bean）；`ConfigurationClassPostProcessor`（BDRPP+PriorityOrdered，getOrder=LOWEST_PRECEDENCE）在 refresh 的 BDRPP 阶段 `processConfigBeanDefinitions`：收集候选→`ConfigurationClassParser.parse`（@PropertySource、@ComponentScan、@Import/Selector/Registrar/DeferredImportSelector、@ImportResource、@Bean、成员类/默认方法，6.2 无实例 @Bean 时 full→lite）→`ConfigurationClassBeanDefinitionReader`（@Bean 条件、name/alias、覆盖规则、static/instance factoryBeanName/factoryMethodName、autowireMode=CONSTRUCTOR、@Bean 属性/init/destroy、@Scope/proxyMode、注册 ConfigurationClassBeanDefinition）；`postProcessBeanFactory`→`enhanceConfigurationClasses` 用 `ConfigurationClassEnhancer` CGLIB 生成子类（BeanMethodInterceptor 拦截 full 配置类内 @Bean 方法调用，取容器 singleton；失败提示 proxyBeanMethods=false）并加 ImportAwareBeanPostProcessor；重复处理抛 IllegalStateException。 |
| refresh 的顺序/定义与实例边界？ | `AbstractApplicationContext.refresh`：prepareRefresh→obtainFreshBeanFactory→prepareBeanFactory→postProcessBeanFactory→invokeBeanFactoryPostProcessors→registerBeanPostProcessors→initMessageSource→initApplicationEventMulticaster→onRefresh→registerListeners→finishBeanFactoryInitialization→finishRefresh；`PostProcessorRegistrationDelegate`：BDRPP 先 PriorityOrdered、Ordered、其余循环（postProcessBeanDefinitionRegistry），再这些 BDRPP 的 postProcessBeanFactory，再普通 BFPP 按 PriorityOrdered/Ordered/其余；`ConfigurationClassPostProcessor` 属 PriorityOrdered，所以在普通 BFPP 前补齐 @Configuration/@Bean 定义；`registerBeanPostProcessors` 在实例化前注册 BeanPostProcessor；`finishBeanFactoryInitialization` 准备转换/解析器→freezeConfiguration→preInstantiateSingletons（非懒 singleton 的真正创建）；`finishRefresh` LifecycleProcessor.onRefresh + ContextRefreshedEvent；异常 destroyBeans+cancelRefresh；BeanDefinition 只读/元数据阶段 vs BeanPostProcessor 实例阶段别混淆。 |
| allow overriding/合并/常见异常？ | `DefaultListableBeanFactory.allowBeanDefinitionOverriding` 默认 true（Boolean null 但 `isAllowBeanDefinitionOverriding` 返回 !FALSE）；显式 false 才 `BeanDefinitionOverrideException`；Spring Boot 默认 false；覆盖调用 `resetBeanDefinition` 清 merged 缓存、destroySingleton、通知 MergedBeanDefinitionPostProcessor、递归重置 parent 子定义；`getMergedBeanDefinition` 无 parent 复制 Root、有 parent 递归父后 `new RootBeanDefinition(pbd)`+`overrideFrom(bd)`，空 scope 补 singleton，内部 bean 非 singleton 继承外层 scope，缓存 mergedBeanDefinitions；`NoSuchBeanDefinitionException` 查父工厂/条件/是否 refresh 后注册；`Could not enhance configuration class` 看 @Configuration full/lite（proxyBeanMethods=false）；`BeanDefinitionStoreException` XML/生成定义失败；`BeanDefinitionOverrideException` 覆盖开关/role/重载；`BeanIsAbstractException` abstract 定义被实例化；`No scope registered` 自定义 scope 未注册；`@Conditional/@Profile` 跳过；别把 `refresh` 后的手工注册当作会重新调用 BFPP。 |

## 八、写在最后

SP1 的主线是“**定义先于实例**”：`BeanFactory` 定义 IoC 契约，`ApplicationContext` 增加容器级能力并持有内部 `DefaultListableBeanFactory`；`BeanDefinition` 承载创建元数据，XML 用 `XmlBeanDefinitionReader`→`DefaultBeanDefinitionDocumentReader`→`BeanDefinitionParserDelegate` 生成 `GenericBeanDefinition`，注解用 `AnnotatedBeanDefinitionReader`/`ClassPathBeanDefinitionScanner` 生成 `AnnotatedGeneric/ScannedGenericBeanDefinition`，`ConfigurationClassPostProcessor` 再用 `ConfigurationClassParser`/`ConfigurationClassBeanDefinitionReader` 把 `@Bean` 变成 `ConfigurationClassBeanDefinition`（RootBeanDefinition），full 配置类经 `ConfigurationClassEnhancer` CGLIB 增强；`AbstractBeanFactory.getMergedBeanDefinition` 完成 parent/child 合并与默认 scope，`DefaultListableBeanFactory.registerBeanDefinition` 完成校验/覆盖/缓存失效，`allowBeanDefinitionOverriding` 默认 true；`AbstractApplicationContext.refresh` 用模板顺序把“定义加载（BDRPP）→后处理器注册→预实例化（SP2）”串起来，`finishBeanFactoryInitialization` 才是非懒单例创建边界。下一篇 SP2 从 `BeanDefinition` 进入**Bean 的完整生命周期**：`resolveBeanClass`、`createBeanInstance`（构造器/工厂方法）、属性填充 `populateBean`、`initializeBean`（Aware/`BeanPostProcessor`/init-method）、销毁 `DisposableBean`/destroy-method，解释“@Bean 方法到底怎么被调用、BeanPostProcessor 为什么在实例化前后各跑一次、destroyMethod 的 inferred 模式如何推断 close/shutdown”。

> **本文校验**：Spring Framework 6.2.19（tag `v6.2.19`，commit `6214eae8bd02c2ed7ab382bb8d16a9cc6de49522`；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 `BeanFactory`、`ApplicationContext`、`DefaultListableBeanFactory`、`AbstractBeanFactory`、`BeanDefinition`、`AbstractBeanDefinition`、`GenericBeanDefinition`、`RootBeanDefinition`、`ChildBeanDefinition`、`AnnotatedGenericBeanDefinition`、`BeanDefinitionHolder`、`BeanDefinitionReaderUtils`、`BeanDefinitionParserDelegate`、`XmlBeanDefinitionReader`、`DefaultBeanDefinitionDocumentReader`、`AnnotationConfigApplicationContext`、`AnnotatedBeanDefinitionReader`、`AnnotationConfigUtils`、`ClassPathBeanDefinitionScanner`、`ClassPathScanningCandidateComponentProvider`、`AnnotationBeanNameGenerator`、`ConfigurationClassPostProcessor`、`ConfigurationClassParser`、`ConfigurationClassBeanDefinitionReader`、`ConfigurationClassEnhancer`、`ConfigurationClassUtils`、`AbstractApplicationContext`、`PostProcessorRegistrationDelegate` 等；默认值与细节以 6.2.19 源码为准。
