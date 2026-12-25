# Spring 源码深挖 ③/12 · @Autowired 依赖注入：AutowiredAnnotationBeanPostProcessor、resolveDependency 与 @Qualifier/@Lazy

**Spring Framework 6.2.19 的 @Autowired 不是“一个注解 + 一次反射”，而是“注入元数据发现、依赖解析、候选筛选”三套机制协作。** ① **发现**：AutowiredAnnotationBeanPostProcessor（AABPP）同时扮演 SmartInstantiationAwareBeanPostProcessor、MergedBeanDefinitionPostProcessor、PriorityOrdered、BeanFactoryAware 四类角色，默认处理 @Autowired、@Value 以及类路径可用的 jakarta.inject.Inject/javax.inject.Inject。postProcessMergedBeanDefinition 扫描字段与方法、构建 InjectionMetadata 并登记 externally managed 成员；postProcessProperties 在 populateBean 阶段执行注入；构造器候选则由 determineCandidateConstructors 在 createBeanInstance 阶段提供。② **解析**：字段与方法注入通过 DependencyDescriptor 调 DefaultListableBeanFactory.resolveDependency，先分派 Optional/ObjectFactory/ObjectProvider/Provider/@Lazy，再进入 doResolveDependency 的六步：shortcut→@Value→依赖名快捷→多值解析→候选查找→唯一化与 getBean。③ **候选**：findAutowireCandidates 负责按类型、祖先容器、resolvableDependencies 收集候选并做 self/fallback 过滤；determineAutowireCandidate 负责最终唯一化，顺序是 Primary→名字/别名→Qualifier→@Priority→defaultCandidate→resolvableDependency。④ **失败**：required 缺失抛 NoSuchBeanDefinitionException 并被包成 UnsatisfiedDependencyException；多候选无法唯一化抛 NoUniqueBeanDefinitionException；类型不匹配抛 BeanNotOfRequiredTypeException；@Lazy 把失败推迟到首次调用；@Resource 与 @Autowired 的入口、名字优先级和报错信息都不同。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 3 篇（核心）：@Autowired 依赖注入。源码锁定 **Spring Framework 6.2.19**（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① 支持字段/构造器/方法/参数/@Bean 工厂方法参数，List/Set/Map/数组可多值；② 构造器在 createBeanInstance 阶段，字段/方法在 populateBean 的 postProcessProperties；③ required=false 字段可不设，方法某参为 null 且不是 Optional/Nullable 会跳过整个方法；④ 候选顺序是 Primary→依赖名/别名→Qualifier 名→@Priority→defaultCandidate→resolvable；⑤ required 的多值集合无候选会抛 NoSuchBeanDefinitionException，Map 的 key 必须是 String；⑥ 注入点上的 @Lazy 生成代理，Bean 定义/类上的 @Lazy 是 lazyInit；⑦ @Qualifier 先匹配 qualifier 元数据再回退名字；@Resource 由 CommonAnnotationBeanPostProcessor 处理且 name 优先；@Inject 由 AABPP 支持但没有 Spring 的 required 属性。

---

## 一、注入入口与元数据：AutowiredAnnotationBeanPostProcessor

![Spring autowired dependency injection](03-Autowired依赖注入-figs/fig1-autowired.png)

AutowiredAnnotationBeanPostProcessor 是 SP2 生命周期中“合并定义后处理”和“属性填充”两个阶段交汇的地方。它实现 SmartInstantiationAwareBeanPostProcessor（因此同时是 InstantiationAwareBeanPostProcessor）、MergedBeanDefinitionPostProcessor、PriorityOrdered、BeanFactoryAware；getOrder() 返回 Ordered.LOWEST_PRECEDENCE - 2。构造器默认把 @Autowired、@Value 加入 autowiredAnnotationTypes，并尝试通过 ClassUtils.forName 加入 jakarta.inject.Inject 与 javax.inject.Inject（类路径不存在就跳过）。它也允许通过 setAutowiredAnnotationType/setAutowiredAnnotationTypes 替换或扩展注解集合，通过 setRequiredParameterName/setRequiredParameterValue 适配自定义注解的 required 属性。candidateConstructorsCache（Class→构造器数组）、injectionMetadataCache（beanName/Class→InjectionMetadata）与 lookupMethodsChecked 是它的三个缓存；resetBeanDefinition 会清后两个缓存中的 beanName 项。

元数据发现分两步。postProcessMergedBeanDefinition(beanDefinition, beanType, beanName) 在 doCreateBean 实例化后、属性填充前被调用：它先 findInjectionMetadata(beanName, beanType, beanDefinition)，然后对单例清掉 candidateConstructorsCache 中的 Class 项、在无方法覆盖时清掉 lookupMethodsChecked，因为单例只会创建一次，这些缓存在创建后不再需要；injectionMetadataCache 则保留，否则 external managed 成员登记无法可靠重建。postProcessProperties(pvs, bean, beanName) 在 populateBean 阶段被调用：它获得 InjectionMetadata 后执行 metadata.inject(bean, beanName, pvs)，把非 BeanCreationException 的异常统一包成 BeanCreationException(beanName, "Injection of autowired dependencies failed", ex)。注意 postProcessProperties 不会返回 null，它原样返回 pvs；真正可能返回 null 的是其它处理器。

findAutowiringMetadata 先查 injectionMetadataCache；如果 needsRefresh(metadata, clazz) 为 true（targetClass 变了，例如经过 CGLIB 代理），就重建。buildAutowiringMetadata 从用户类开始逐层向父类收集：字段若 findAutowiredAnnotation 命中且不是 static，就加入 AutowiredFieldElement；static 字段会被记录日志并忽略；方法排除 bridge 方法、static 方法与 0 参数方法（record 的 accessor 是特判，注解放在 compact constructor 参数上时会落在 accessor 上，因此忽略），其余加入 AutowiredMethodElement，并尝试 BeanUtils.findPropertyForMethod 得到属性描述符（供“XML 属性已在 PropertyValues 中时跳过方法注入”的 shouldInject 判断使用）。每个元素都保存 required = determineRequiredStatus(annotation)。InjectionMetadata.checkConfigMembers(beanDefinition) 会把每个 Member 交给定义登记 registerExternallyManagedConfigMember，只把本次未被登记的元素放入 checkedElements；inject 优先遍历 checkedElements。这层登记保证同一个注入点不会因为多个 BPP 或重复创建被注入两次。

字段注入的完整链路是 AutowiredFieldElement.inject，核心在 resolveFieldValue：构造 DependencyDescriptor(field, required) 并 setContainingClass(bean.getClass())，用 beanFactory.resolveDependency(desc, beanName, autowiredBeanNames, typeConverter) 解析；解析抛出的 BeansException 会被包成带 InjectionPoint(field) 的 UnsatisfiedDependencyException；解析成功后，如果本次解析出的候选名集合只有一个、且该名字在容器中且类型匹配，就把 ShortcutDependencyDescriptor(desc, beanName) 缓存下来，后续同类 Bean 直接按 beanName getBean，跳过完整的类型筛选；如果字段 required=false 且 value 为 null，则不设置字段（缓存状态也不标为 cached），这使字段保持默认值；字段设置前会 ReflectionUtils.makeAccessible，所以 private 字段也能注入。最后 registerDependentBeans(beanName, autowiredBeanNames) 把依赖关系登记给容器，用于销毁顺序与循环依赖检测。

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
                // cached 保持 false，下次仍重新解析
            }
        }
    }
    return value;
}
```

方法注入由 AutowiredMethodElement 处理，差异集中在“多个参数怎么处理”。它先为每个参数构造 MethodParameter(method, i) 与 DependencyDescriptor(methodParam, required)，逐个 resolveDependency；如果某个参数解析结果为 null、方法整体 required=false、且该 MethodParameter 不是 Optional，那么整个方法不调用（arguments = null，直接 break），避免把 null 传给非空参数；如果所有参数都解析成功（允许 Optional 参数为 null），就反射调用方法并把 InvocationTargetException 解包为目标异常；成功后同样缓存每个参数的 ShortcutDependencyDescriptor（构造器注入与方法注入都可能缓存）。required=false 时，方法只要存在任一必需参数缺失就会跳过整个方法，而不是传 null；@Nullable/Optional/Kotlin nullable 会通过 DependencyDescriptor.isRequired() 把该参数判为可选。@Autowired 标注在 static 方法上也会被忽略并记录 info 日志。

required 的语义要分开看。AutowiredAnnotationBeanPostProcessor.determineRequiredStatus(annotation) 读取注解的 required 属性（`@Autowired(required=...)` 可取 false，@Value/@Inject 没有该属性，默认 true）；但最终 DependencyDescriptor.isRequired() 还会检查字段类型是否为 Optional、字段/参数是否带 @Nullable 或 Kotlin 可空类型——任何一项成立都返回 false。QualifierAnnotationAutowireCandidateResolver.isRequired() 又叠加了一层：先调 super.isRequired(descriptor)，再取 descriptor.getAnnotation(Autowired.class)，若存在且 required()==false 则整体 false。因此“@Autowired(required=false) + @Nullable + Optional”是多个层级的叠加，不是某一个方法单独决定。

@Autowired 的字段/方法注入在 postProcessProperties 阶段，早于 @PostConstruct（BPP before）和 afterPropertiesSet，这个时点对“初始化方法里能否读到注入值”至关重要。XML &lt;property&gt; 同名时，AutowiredMethodElement.shouldInject 会因为 PropertyValues 已含该属性而跳过方法注入（XML 属性优先），但字段注入没有这个跳过逻辑，字段会先被注入、随后 applyPropertyValues 再写一次属性值，最终值可能被 XML 覆盖。这个不对称行为排障时要记住。

下图把从“发现注入点”到“拿到值或异常”的链路画成端到端流程，先看全局再看各章节细节。图中标注了两种注入时机——构造器注入在实例化阶段、字段/方法注入在属性填充阶段——以及注入点经过 resolveDependency 与 doResolveDependency 后得到的值、代理或异常。

![图 2 · 一次 @Autowired 注入的端到端流程](03-Autowired依赖注入-figs/fig2-injection-flow.png)

## 二、构造器注入：determineCandidateConstructors 与 ConstructorResolver

构造器注入发生在 SP2 的 createBeanInstance 阶段，在 populateBean 之前。AbstractAutowireCapableBeanFactory.createBeanInstance 调 determineConstructorsFromBeanPostProcessors(beanClass, beanName)，按顺序让每个 SmartInstantiationAwareBeanPostProcessor 决定候选。AABPP 的 determineCandidateConstructors 先 checkLookupMethods（处理 @Lookup 方法的元数据），再查 candidateConstructorsCache；未命中时同步解析，遍历 beanClass.getDeclaredConstructors()：带 @Autowired/@Value/@Inject 的构造器被收集；有 required=true 的构造器时，只能有一个，重复会抛 Invalid autowire-marked constructor(s)... 或 Found constructor with 'required' Autowired annotation already...，并且不再考虑默认构造器；只有 optional 注解构造器时，如果类没有默认构造器，日志会提示“单候选其实是 effectively required”，如果有默认构造器则把默认构造器作为 fallback 候选；若完全没有 autowired 注解且只有一个有参构造器，Spring 4.3 起会把它作为隐式候选（rawCandidates.length == 1 &amp;&amp; parameterCount &gt; 0）；Kotlin 主构造器、默认构造器、非 synthetic 构造器数量等有专门的判定分支；候选为空时返回 null，走无参实例化。

```java
public Constructor<?>[] determineCandidateConstructors(Class<?> beanClass, final String beanName)
        throws BeanCreationException {

    checkLookupMethods(beanClass, beanName);

    Constructor<?>[] candidateConstructors = this.candidateConstructorsCache.get(beanClass);
    if (candidateConstructors == null) {
        synchronized (this.candidateConstructorsCache) {
            candidateConstructors = this.candidateConstructorsCache.get(beanClass);
            if (candidateConstructors == null) {
                Constructor<?>[] rawCandidates = beanClass.getDeclaredConstructors();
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
                        // ... Kotlin 主构造器分支
                    }
                    // ... 解析 required 注解、收集候选、处理重复 required
                }
                // ... 依据 required/optional/唯一有参构造器/Kotlin 主构造器决定最终候选
                this.candidateConstructorsCache.put(beanClass, candidateConstructors);
            }
        }
    }
    return (candidateConstructors.length > 0 ? candidateConstructors : null);
}
```

真正选择并实例化的是 ConstructorResolver.autowireConstructor。它先在 constructorArgumentLock 下查缓存：如果 resolvedConstructorOrFactoryMethod 已有且 constructorArgumentsResolved=true，直接复用 resolvedConstructorArguments 或解析 preparedConstructorArguments；否则若有显式 args（getBean(name, args...)）就直接使用；再否则用 resolveConstructorArguments 处理 XML/@Bean 的显式 constructor-arg；当 chosenCtors 非空或 autowireMode=AUTOWIRE_CONSTRUCTOR 时标记 autowiring=true。候选构造器先用 AutowireUtils.sortConstructors 排序，再逐个尝试 createArgumentArray：对每个参数先找显式值（ConstructorArgumentValues.getArgumentValue，没有时对非 autowiring 泛型参数回退 getGenericArgumentValue），显式值通过 TypeConverter 转换；没有显式值且 autowiring=false 时抛“参数无法确定的 Ambiguous argument values”；autowiring=true 时构造 ConstructorDependencyDescriptor(methodParam, true)，调用 resolveAutowiredArgument，成功后通过 setShortcutIfPossible 记录单候选快捷名；候选匹配失败会收集 UnsatisfiedDependencyException 并尝试下一个，全部失败时取异常的 cause 链抛出，最终可能得到 Could not resolve matching constructor on bean class &#91;...&#93;；多个候选同权重且 lenientConstructorResolution=false 时会抛 Ambiguous constructor matches。选定后把构造器、参数、constructorArgumentsResolved=true 写入 mbd 的缓存，再调用 InstantiationStrategy 实例化。

resolveAutowiredArgument 有两个特殊分支：参数类型是 InjectionPoint 时直接返回当前解析的 InjectionPoint（ConstructorResolver.currentInjectionPoint 由 doResolveDependency 在进入时设置）；NoUniqueBeanDefinitionException 原样抛。NoSuchBeanDefinitionException 且 fallback=true 时，数组参数返回空数组、Collection 类型返回空集合、Map 类型返回空 Map，这叫作“单一构造器/工厂方法的空值兜底”，避免 varargs 或非空 Collection 参数因为容器里没有元素就创建失败；fallback=false 则原样抛。fallback 的取值来自 `candidates.length == 1` 或工厂方法只有一个候选——所以“只有一个构造器时，缺 Collection 依赖会得到空集合”不是 bug，而是设计；多个构造器时则会失败，迫使你明确指定。@Bean 工厂方法参数的解析走同一套 createArgumentArray/resolveAutowiredArgument，因此 @Bean 参数不需要 @Autowired，@Qualifier/@Value/@Lazy 也生效；但工厂方法参数使用 ConstructorDependencyDescriptor，required 恒为 true，@Autowired(required=false) 对它不适用。

构造器注入与字段注入在循环依赖上的能力差异从这条链路就能看出：构造器注入时，实例还没创建，Bean 也不能提前暴露（只有实例化后才 addSingletonFactory），因此 A↔B 的构造器循环通常无解；字段/setter 注入发生在 populateBean，此时实例（或代理）已经在三级缓存里，所以可能靠提前暴露解决。@Lazy 用于构造器参数时，会把依赖解析成代理，把“实例真正创建”推迟到首次调用，从而打断这个循环；这也是 SP3 与 SP4 的衔接点。

## 三、resolveDependency 与 doResolveDependency：六步查找

注入点的入口在 DefaultListableBeanFactory.resolveDependency。它先 descriptor.initParameterNameDiscovery(getParameterNameDiscoverer())，然后按依赖类型做特殊分派：Optional 走 createOptionalDependency（内部还是调 doResolveDependency，无结果返回 `Optional.empty()`，且 DependencyDescriptor.isRequired() 对 Optional 字段返回 false，所以缺 Bean 不抛异常）；ObjectFactory/ObjectProvider 返回 DependencyObjectProvider（一个延迟句柄，getObject/getIfAvailable/getIfUnique/stream/orderedStream 内部再走 doResolveDependency）；jakarta.inject.Provider 通过 Jsr330Factory 创建 Provider；然后检查 descriptor.supportsLazyResolution()（默认 true），调用 getAutowireCandidateResolver().getLazyResolutionProxyIfNecessary(descriptor, requestingBeanName)，@Lazy 命中时直接返回代理；以上都不命中才 doResolveDependency。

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
```

doResolveDependency 的六步必须按顺序理解，因为它们决定“什么时候查名字、什么时候查 @Value、什么时候才做全量候选”。它先 ConstructorResolver.setCurrentInjectionPoint(descriptor) 并保存 previous，保证注入点信息可被 InjectionPoint 参数消费；然后：**Step 1** descriptor.resolveShortcut(this)，如果 AABPP 缓存了 ShortcutDependencyDescriptor，直接按缓存的 beanName 拿目标，跳过类型匹配；**Step 2** getAutowireCandidateResolver().getSuggestedValue(descriptor)，这就是 @Value 的值，若为字符串则先 resolveEmbeddedValue 解析 ${}（包含默认值语法），再 evaluateBeanDefinitionString 求值 SpEL #{}，最后用 TypeConverter.convertIfNecessary 转成字段/参数类型；**Step 3** 若 descriptor.usesStandardBeanLookup()（该开关默认只有原始 DependencyDescriptor 为 true，ConstructorDependencyDescriptor/LambdaDependencyDescriptor 为 false），取 descriptor.getDependencyName()（字段名/参数名）或 qualifier 建议名到 beanName/alias 中匹配，命中一个可用候选就直接按名取；**Step 4a** resolveMultipleBeans 处理 Stream/数组/Collection/Map 这类多值依赖；**Step 4b** findAutowireCandidates(beanName, type, descriptor) 查普通候选；若为空，**Step 4c** resolveMultipleBeansFallback（自定义 Collection/Map 接口的收集兜底）；仍为空且 isRequired(descriptor) 则 raiseNoMatchingBeanFound（内部可能根据类型抛出 BeanNotOfRequiredTypeException，用于提示代理或 FactoryBean 产品类型不符），否则返回 null；**Step 5** 候选多于一个时 determineAutowireCandidate，单候选直接用，determineAutowireCandidate 返回 null 时：若 required，或依赖不是数组/集合/Map，就 descriptor.resolveNotUnique（通常抛 NoUniqueBeanDefinitionException）；只有可选的多值依赖才静默返回 null；**Step 6** 候选值若是 Class（没有提前实例化），调 descriptor.resolveCandidate → getBean，若是 NullBean 且 required 则抛 NoSuchBeanDefinitionException，否则最后用 ClassUtils.isAssignableValue 做类型核对，不匹配抛 BeanNotOfRequiredTypeException。

```java
InjectionPoint previousInjectionPoint = ConstructorResolver.setCurrentInjectionPoint(descriptor);
try {
    // Step 1: shortcut for a pre-resolved single bean
    Object shortcut = descriptor.resolveShortcut(this);
    if (shortcut != null) {
        return shortcut;
    }

    Class<?> type = descriptor.getDependencyType();

    // Step 2: @Value 的占位符/SpEL/类型转换
    Object value = getAutowireCandidateResolver().getSuggestedValue(descriptor);
    if (value != null) {
        if (value instanceof String strValue) {
            String resolvedValue = resolveEmbeddedValue(strValue);
            BeanDefinition bd = (beanName != null && containsBean(beanName) ?
                    getMergedBeanDefinition(beanName) : null);
            value = evaluateBeanDefinitionString(resolvedValue, bd);
        }
        TypeConverter converter = (typeConverter != null ? typeConverter : getTypeConverter());
        return converter.convertIfNecessary(value, type, descriptor.getTypeDescriptor());
    }

    // Step 3: 依赖名/qualifier 名与 beanName 的快捷匹配
    if (descriptor.usesStandardBeanLookup()) {
        String dependencyName = descriptor.getDependencyName();
        if (dependencyName == null || !containsBean(dependencyName)) {
            String suggestedName = getAutowireCandidateResolver().getSuggestedName(descriptor);
            dependencyName = (suggestedName != null && containsBean(suggestedName) ? suggestedName : null);
        }
        // ... 命中且候选合法时 return getBean(dependencyName)
    }

    // Step 4a: 多值依赖
    Object multipleBeans = resolveMultipleBeans(descriptor, beanName, autowiredBeanNames, typeConverter);
    if (multipleBeans != null) {
        return multipleBeans;
    }

    // Step 4b: 普通候选
    Map<String, Object> matchingBeans = findAutowireCandidates(beanName, type, descriptor);
    if (matchingBeans.isEmpty()) {
        // Step 4c: 自定义 Collection/Map 的 fallback 收集
        multipleBeans = resolveMultipleBeansFallback(descriptor, beanName, autowiredBeanNames, typeConverter);
        if (multipleBeans != null) {
            return multipleBeans;
        }
        if (isRequired(descriptor)) {
            raiseNoMatchingBeanFound(type, descriptor.getResolvableType(), descriptor);
        }
        return null;
    }

    // Step 5: 单候选或多候选唯一化
    String autowiredBeanName;
    Object instanceCandidate;
    if (matchingBeans.size() > 1) {
        autowiredBeanName = determineAutowireCandidate(matchingBeans, descriptor);
        if (autowiredBeanName == null) {
            if (isRequired(descriptor) || !indicatesArrayCollectionOrMap(type)) {
                return descriptor.resolveNotUnique(descriptor.getResolvableType(), matchingBeans);
            }
            else {
                return null;
            }
        }
        instanceCandidate = matchingBeans.get(autowiredBeanName);
    }
    else {
        Map.Entry<String, Object> entry = matchingBeans.entrySet().iterator().next();
        autowiredBeanName = entry.getKey();
        instanceCandidate = entry.getValue();
    }

    // Step 6: resolve and validate the single result
    if (autowiredBeanNames != null) {
        autowiredBeanNames.add(autowiredBeanName);
    }
    if (instanceCandidate instanceof Class) {
        instanceCandidate = descriptor.resolveCandidate(autowiredBeanName, type, this);
    }
    return resolveInstance(instanceCandidate, descriptor, type, autowiredBeanName);
}
finally {
    ConstructorResolver.setCurrentInjectionPoint(previousInjectionPoint);
}
```

这里有五个容易误解的语义边界。第一，usesStandardBeanLookup() 默认只在 DependencyDescriptor 基类上为 true，ConstructorDependencyDescriptor/LambdaDependencyDescriptor 不走 Step 3；这意味着构造器参数与 @Bean 工厂参数不会因为“参数名恰好等于 beanName”而跳过全量候选筛选，它们仍走 findAutowireCandidates。第二，@Value 的 Step 2 在名字匹配之前，所以同一个注入点既有 @Value 又有 @Qualifier 时，@Value 先返回，不再查 Bean。第三，@Lazy 在进入 doResolveDependency 之前就已经被 resolveDependency 包装成代理；代理的方法调用最终才会触发这六步，所以缺 Bean 的异常要到首次使用代理时才出现。第四，Step 3 的名字快捷查找并不是“字段名命中就无条件返回”：它还要检查候选是否满足类型/qualifier、是否有 primary 冲突等约束，条件是 descriptor.getDependencyName() 对应的 bean 不是 fallback、且没有其他 primary 冲突。第五，Step 6 的 resolveCandidate 对 Class 候选最终调用 getBean，因此依赖解析与 Bean 创建仍是两个分层：候选查找时可能只存 Class，真正实例化发生在 getBean。

InjectionPoint 支持是另一个常被忽略的注入形态：构造器或 @Bean 方法参数可以声明 InjectionPoint，ConstructorResolver.setCurrentInjectionPoint 把当前依赖解析的 descriptor 放入 ThreadLocal，resolveAutowiredArgument 检测到参数类型是 InjectionPoint 就返回它。这个能力常用于写通用工厂方法，根据“是谁在注入我”决定创建什么对象；不在容器构造/注入上下文里直接调用时会抛 No current InjectionPoint available。

## 四、多值注入与 @Value：List/Set/Map/数组/Stream

resolveMultipleBeans 处理“一个注入点要多个 Bean”的所有形态。StreamDependencyDescriptor（由 ObjectProvider.stream() 等产生）按 ordered 标志决定是否排序，先 findAutowireCandidates，再把每个名字 resolveCandidate 解析成实例，过滤 NullBean 后返回 Stream；数组分支取组件类型（优先从 ResolvableType 解析泛型组件类型），用 findAutowireCandidates(beanName, componentType, new MultiElementDescriptor(descriptor)) 找所有候选，converter.convertIfNecessary(matchingBeans.values(), resolvedArrayType) 转成数组，数组长度大于 1 且 comparator 非空时用 adaptDependencyComparator 排序；Collection/Set/List 走 resolveMultipleBeanCollection，通过 ResolvableType.asCollection().resolveGeneric() 找元素类型，同样用 MultiElementDescriptor 找候选并转换，List 多于一个元素时排序；Map 走 resolveMultipleBeanMap，要求 key 类型是 String（否则抛 IllegalStateException），值类型从泛型解析，结果 key 是 **beanName** 而非 qualifier 值，value 是候选实例，最后按 comparator 排序。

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
}
```

多值注入有五个需要记住的规则。**排序**：数组/List 多条时使用 dependencyComparator（注解配置下为 AnnotationAwareOrderComparator，读 Ordered/@Order/@Priority；对 FactoryBean 产品还会通过 FactoryAwareOrderSourceProvider 取工厂顺序）排序，Map 不保证按排序后的值输出顺序，但 LinkedHashMap 会保留候选收集顺序。**空集合**：resolveMultipleBeans 在无候选时返回 null，随后 doResolveDependency 回到 `findAutowireCandidates(requiredType=List/Map)`；若仍无匹配且 required=true，会抛 NoSuchBeanDefinitionException，所以注入 List&lt;T&gt; 并期望“没有就空集合”是错的，需用 @Autowired(required=false)、Optional&lt;List&lt;T&gt;&gt;、@Nullable 或 ObjectProvider。**Map key**：必须 String，否则非法；按 @Qualifier 过滤时 @Qualifier("blue") List&lt;Foo&gt; 只收集 qualifier 匹配的 bean，而不是用 qualifier 作为 Map key。**MultiElementDescriptor**：它会改变候选的实例化策略，addCandidateEntry 直接解析候选实例（因为多值需要全部对象），而不像普通注入那样只存 Class；同时它会排除 self 引用（把当前 bean 自己排除在集合之外），避免自己收集自己。**空集合兜底**：只有单一构造器/单一工厂方法的参数在 NoSuchBeanDefinitionException 时才会得到空数组/空集合/空 Map（上一章的 fallback 规则），普通字段注入 List&lt;T&gt; 不享受这个兜底。

@Value 是 AABPP 的另一条通路，与 Bean 查找并存。QualifierAnnotationAutowireCandidateResolver.getSuggestedValue(descriptor) 用 AnnotatedElementUtils.getMergedAnnotationAttributes 在 descriptor 的注解中找 Value；如果字段/参数上没有，再对方法参数查看方法上的注解（只对返回 void 的 setter 生效）。拿到字符串后，doResolveDependency 的 Step 2 先 resolveEmbeddedValue 解析 ${key}/${key:default}（由 PropertySourcesPlaceholderConfigurer 或 environment 提供，未解析的占位符是否保留/抛错取决于配置），再 evaluateBeanDefinitionString 用 StandardBeanExpressionResolver 求值 #{} SpEL（可访问环境、系统属性与 @beanName 引用），最后用 TypeConverter 转成目标类型。@Value 与 @Autowired 可以写在同一个字段上，但两步的顺序决定了 @Value 先返回，不再走 Bean 候选；@Value 的缺失/转换失败会以 TypeMismatchException/IllegalArgumentException 等形式出现在 UnsatisfiedDependencyException 的 cause 链里。@Value 使用的 SpEL 里引用另一个 Bean（如 #{@myService.value}）仍然会受容器依赖解析的约束，因此可能受循环依赖与 @Lazy 影响；它与 @ConfigurationProperties 是两套机制，后者属于 Spring Boot 的属性绑定（SP10）。

## 五、候选筛选与优先级：findAutowireCandidates / determineAutowireCandidate

findAutowireCandidates(beanName, requiredType, descriptor) 的第一步是确定候选名集合：BeanFactoryUtils.beanNamesForTypeIncludingAncestors(this, requiredType, true, descriptor.isEager()) 会把当前 factory 与祖先 factory 中类型匹配的 bean 都找出来。它既看已创建单例的实际类型，也看定义与 FactoryBean 的产品类型；descriptor.isEager() 决定是否允许提前初始化 FactoryBean 来判定类型。随后遍历 resolvableDependencies（SP1 的 prepareBeanFactory 注册的 BeanFactory、ResourceLoader、ApplicationEventPublisher、ApplicationContext 等），把类型兼容的可解析依赖作为候选，并用 AutowireUtils.resolveAutowiringValue 处理 ObjectFactory/ObjectProvider 包装的值。接下来是三轮过滤：第一轮只收“不是 self 引用且 isAutowireCandidate(candidate, descriptor) 为 true”的候选；如果结果为空，用 descriptor.forFallbackMatch() 做 fallback 匹配（对数组/集合/Map 还额外要求 matchesBeanName 或 hasQualifier，避免把不相关的 Bean 都塞进集合）；仍为空且依赖不是多值时，第三轮才允许 self-reference（但 MultiElementDescriptor 会排除当前 bean 自身）。最后 addCandidateEntry 决定候选值是实例还是 Class：MultiElementDescriptor、已存在的 singleton、ordered Stream 会直接取实例；否则只放 getType(candidateName) 的 Class，等真正选中后再 getBean，避免为了“选一个”提前实例化所有候选。

determineAutowireCandidate(candidates, descriptor) 是“多候选唯一化”的确定性顺序，从上到下依次是：**Step 1 Primary**：determinePrimaryCandidate 找 isPrimary(beanName, beanInstance) 的候选；如果出现两个 Primary，比较它们是否在当前 factory 有定义：本地优先于父容器，同为本地或同为父容器则抛 NoUniqueBeanDefinitionException("more than one 'primary' bean found among candidates...")；没有 Primary 时，再找唯一一个不是 fallback 的候选，作为第二遍结果（@Fallback 只有在没有普通候选时才可被选中）。**Step 2 依赖名**：descriptor.getDependencyName()（字段名或参数名）与候选 beanName/alias 匹配（matchesBeanName）。**Step 2b Qualifier 建议名**：getSuggestedName(descriptor) 即 @Qualifier("x") 的 value，与 beanName/alias 匹配。**Step 3 @Priority**：determineHighestPriorityCandidate 用 AnnotationAwareOrderComparator.getPriority(beanInstance) 取每个候选的优先级，数值越小优先级越高；若两个候选并列最高则抛 NoUniqueBeanDefinitionException("Multiple beans found with the same highest priority...")。**Step 4 defaultCandidate**：在剩余候选中找唯一的 AutowireUtils.isDefaultCandidate(this, beanName)；多个 defaultCandidate 返回 null（6.2.4+ 的 defaultCandidate 默认 true，`@Bean(defaultCandidate=false)` 可显式排除）。**Step 5 resolvableDependencies**：若某候选正是直接注册的可解析依赖，选它。全都无法唯一化时返回 null，由调用方决定是抛 NoUniqueBeanDefinitionException 还是按可选集合返回 null。

```java
protected String determineAutowireCandidate(Map<String, Object> candidates, DependencyDescriptor descriptor) {
    Class<?> requiredType = descriptor.getDependencyType();

    String primaryCandidate = determinePrimaryCandidate(candidates, requiredType);
    if (primaryCandidate != null) {
        return primaryCandidate;
    }

    String dependencyName = descriptor.getDependencyName();
    if (dependencyName != null) {
        for (String beanName : candidates.keySet()) {
            if (matchesBeanName(beanName, dependencyName)) {
                return beanName;
            }
        }
    }

    String suggestedName = getAutowireCandidateResolver().getSuggestedName(descriptor);
    if (suggestedName != null) {
        for (String beanName : candidates.keySet()) {
            if (matchesBeanName(beanName, suggestedName)) {
                return beanName;
            }
        }
    }

    String priorityCandidate = determineHighestPriorityCandidate(candidates, requiredType);
    if (priorityCandidate != null) {
        return priorityCandidate;
    }

    String defaultCandidate = determineDefaultCandidate(candidates);
    if (defaultCandidate != null) {
        return defaultCandidate;
    }

    for (Map.Entry<String, Object> entry : candidates.entrySet()) {
        String candidateName = entry.getKey();
        Object beanInstance = entry.getValue();
        if (beanInstance != null && this.resolvableDependencies.containsValue(beanInstance)) {
            return candidateName;
        }
    }
    return null;
}
```

上面这段源码把顺序写成了一条“早退链”：Primary 命中就返回，否则依次尝试依赖名、Qualifier 建议名、最高优先级、唯一 defaultCandidate，最后才检查候选对象是否正好是 resolvableDependencies 中直接注册的实例。把 Step 3 的名字快捷查找与这里的 Step 2/2b 区分开：doResolveDependency 的 Step 3 是一个更早的“按依赖名/qualifier 名直接命中 Bean”的快捷路径，但它只在原始 DependencyDescriptor 上启用、并要满足候选约束；determineAutowireCandidate 的 Step 2/2b 是在“候选已经收集齐”之后的消歧，构造器注入/@Bean 参数也能走到这里。因此，构造器参数名通常不能自动消歧（ConstructorDependencyDescriptor 的 dependencyName 可能为空，且 usesStandardBeanLookup 为 false），需要 @Qualifier/@Primary 或类型精确化。

候选人彻底无法唯一化的场景，也不能指望 @Order 来“选出唯一”：@Order/Ordered 参与的是排序与 @Priority 比较，但多个候选如果 AnnotationAwareOrderComparator 为它们给出相同顺序，仍会抛 NoUniqueBeanDefinitionException；@Fallback 只是在“有普通候选时把 fallback 候选降为末选”，如果同一层级有多个非 fallback 候选，依然要消歧；@Primary 是唯一的“不是同层级并列”的强制选定手段。6.2 的 defaultCandidate 则是“没有任何 qualifier 时是否把该 Bean 当作默认候选”的开关，它在优先级比较之后兜底，不等同于 @Primary；@Bean(defaultCandidate=false) 的 Bean 在被 @Qualifier/名字明确命中时仍可注入。

下图补充“多候选如何唯一化”的决策顺序与多值/失败边界。它与图 2 的主流程互补：图 2 回答“一次注入怎么走”，图 3 回答“候选多于一个时按什么规则决定、什么情况下失败”。

![图 3 · 注入候选唯一化、优先级与失败边界](03-Autowired依赖注入-figs/fig3-candidate-decision.png)

## 六、@Qualifier/@Primary/@Priority/@Fallback/@Lazy 与 @Resource 对比

QualifierAnnotationAutowireCandidateResolver 负责让 @Qualifier 参与候选判定。isAutowireCandidate(bdHolder, descriptor) 先调用父类 GenericTypeAwareAutowireCandidateResolver 的逻辑：检查 BeanDefinition 自身 autowireCandidate 开关、FactoryBean 的泛型类型匹配、目标类型与候选类型、代理目标类型等；再 checkQualifiers(bdHolder, descriptor.getAnnotations()) 对注解逐个处理：跳过普通 Java 注解；若注解类型本身是 qualifier（默认 @Qualifier，类路径可用时还有 jakarta.inject.Qualifier/javax.inject.Qualifier），就 checkQualifier 按注解属性匹配 BeanDefinition 的 AutowireCandidateQualifier 元数据，匹配失败时保留“回退到 meta 注解”的机会；若注解类型不是 qualifier，或其直接匹配失败，则检查它的元注解是否带 qualifier，从而支持自定义 @MyQualifier 元注解；对 void setter 方法，还会检查方法级注解。最终 checked=TRUE 接受，FALSE 拒绝；若没有任何 qualifier（checked=null），则看 `RootBeanDefinition.isDefaultCandidate()`（默认 true），所以 defaultCandidate=false 的 Bean 在没有 qualifier 的普通注入点不会被选，但在 @Qualifier 明确命中时仍可用。

checkQualifier 的名字回退是实现“@Qualifier("userDao") 即使 Bean 没标 qualifier 也能命中”的原因。它先匹配 BeanDefinition 上的 qualifier 元数据；若没有或属性不匹配，而 @Qualifier 带有 String value，就尝试用它去匹配 beanName/alias。@Qualifier 匹配成功时 checked=TRUE，直接选；失败时 checked=FALSE，直接拒绝该候选；@Qualifier 写在方法参数上时，descriptor.getAnnotations() 包含参数注解；写在 setter 方法上时，仅当方法返回 void 才会通过 methodParam.getMethodAnnotations() 被检查。含义是：@Qualifier 不只是“标签”，它与类型、泛型、name/alias 一起参与候选过滤，所以它既能“收窄候选”，也能在多个同类型 Bean 中直接指定名字。

@Lazy 在注入点上的行为由 ContextAnnotationAutowireCandidateResolver 完成。resolveDependency 在调用 doResolveDependency 之前检查 supportsLazyResolution()，然后用 getLazyResolutionProxyIfNecessary 判断 isLazy(descriptor)：遍历 descriptor 注解，找元注解带 @Lazy 且 value()==true 的注解，并检查 void setter 的方法级注解；命中则 buildLazyResolutionProxy 创建代理。代理用 ProxyFactory + LazyDependencyTargetSource：依赖类型是接口就用 JDK 代理，否则用 CGLIB；首次调用代理方法时才进入 doResolveDependency 解析目标；如果目标不存在，Map/List/Set/Collection 返回空集合（适当包成 unmodifiable），其它类型抛 NoSuchBeanDefinitionException("Optional dependency not present for lazy injection point")；如果解析出的 beanName 都是 singleton，会缓存目标；beanName != null 时对每个 autowiredBeanName 调 registerDependentBean。@Lazy 写在字段/参数/void setter 上是注入点代理，写在 Bean 类或 @Bean 方法上是延迟初始化（lazyInit=true），两者的语义完全不同。

@Primary 与 @Priority、@Fallback、defaultCandidate 的区别可以用“选择顺序”来记：@Primary 是定义上的强标记，进入 determinePrimaryCandidate，多个同层级 Primary 会直接抛异常；@Priority（jakarta.annotation.Priority）由 AnnotationAwareOrderComparator 读取，进入 determineHighestPriorityCandidate，数值越小优先级越高，并列最高也抛异常；@Fallback 是 6.x 的 fallback 标记，它不提高优先级，只是“有普通候选时别选我”，用于让最后一个兜底实现存在；defaultCandidate=false 是 6.2.4+ 的“未被 qualifier 命中时不做默认候选”开关。@Order/Ordered 还会影响多值注入的排序，但用于单值消歧时如果排序值相同仍无法唯一化，不能把它与 @Primary 混为一谈。

@Resource 是 Jakarta Annotations 的注解，由 CommonAnnotationBeanPostProcessor 处理，入口与 @Autowired 不同：它按 name 属性优先（没有 name 则用字段名/属性名），按名找到就注入；按名找不到再按类型匹配，支持 type 属性；找不到时抛 CommonAnnotationBeanPostProcessor 自己的异常信息。@PostConstruct/@PreDestroy 也由这个处理器（继承自 InitDestroyAnnotationBeanPostProcessor）处理。@Inject（jakarta.inject.Inject/javax.inject.Inject）由 AABPP 加入注解集合，语义是 JSR-330 的构造器/字段/方法注入，默认 required=true，但没有 Spring 的 required 属性；它可使用 jakarta.inject.Named/JSR-330 qualifier，AABPP 的候选解析仍复用同一套 resolveDependency。三者都可以走 resolveDependency，差异在入口、名字/类型优先级与报错信息。

| 注解/机制 | 处理器 | 解析顺序与要点 | 缺失时 |
|---|---|---|---|
| @Autowired | AABPP | 类型→候选唯一化；可配 required、@Qualifier、@Lazy、@Primary 等 | required=true 抛 UnsatisfiedDependencyException（含 NoSuchBeanDefinitionException cause） |
| @Value | AABPP + QualifierResolver | Step 2 先求值：${}/SpEL/类型转换，不再查 Bean | 占位符或转换失败抛异常，required 判断同注入点 |
| @Resource | CommonAnnotationBeanPostProcessor | name 优先，再 type；可指定 name/type | 抛 CommonAnnotationBeanPostProcessor 的注入异常 |
| @Inject | AABPP | JSR-330 语义，支持 JSR-330 qualifier，无 Spring required | required 等同 true，缺失抛异常 |
| @Lazy | ContextAnnotationAutowireCandidateResolver | 注入点：生成代理，首次调用才解析；Bean 上：延迟初始化 | 目标缺失在首次调用时抛（集合类型给空集合） |
| @Qualifier | QualifierAnnotationAutowireCandidateResolver | 先 qualifier 元数据，失败回退 beanName/alias；支持元注解 | 没有匹配候选时按候选规则抛异常 |

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **AABPP**：默认注解集合是 @Autowired、@Value（可用时加 jakarta/javax.inject.Inject）；requiredParameterName="required"、requiredParameterValue=true；getOrder()=Ordered.LOWEST_PRECEDENCE-2；实现 SmartInstantiationAwareBeanPostProcessor、MergedBeanDefinitionPostProcessor、PriorityOrdered、BeanFactoryAware；postProcessMergedBeanDefinition 发现/登记 externally managed 成员并清理单例创建后不再需要的缓存；postProcessProperties 执行 metadata.inject，非 BeanCreationException 包 BeanCreationException("Injection of autowired dependencies failed")；字段/方法扫描忽略 static 与 0 参方法；字段要求 value != null 才 set，方法任一参数 null 且 !required &amp;&amp; !methodParam.isOptional() 则跳过整个方法；@Value/@Inject 没有 required 属性时默认 true；Optional/@Nullable/Kotlin nullable 使 DependencyDescriptor.isRequired() 为 false；单候选会缓存 ShortcutDependencyDescriptor；成功后 registerDependentBeans。
- **构造器**：determineCandidateConstructors 多 required 抛 Invalid autowire-marked constructor(s)...；有默认构造器时它可作为 optional 候选的 fallback；没有任何 autowired 注解但只有一个有参构造器时隐式选中；无候选返回 null；结果缓存在 candidateConstructorsCache；autowireConstructor 用 constructorArgumentLock 缓存 resolvedConstructorOrFactoryMethod/constructorArgumentsResolved/参数缓存；显式参数优先；createArgumentArray 对缺失参数构造 ConstructorDependencyDescriptor(methodParam,true) 并 resolveAutowiredArgument；fallback=true（单一构造器/工厂方法）时 NoSuchBeanDefinitionException 对数组/Collection/Map 返回空值；失败候选收集为 UnsatisfiedDependencyException 后试下一个；lenientConstructorResolution 默认 true；全失败抛 Could not resolve matching constructor...；InjectionPoint 参数由 currentInjectionPoint 提供；@Bean 参数走同一机制，required 恒 true。
- **resolveDependency/doResolveDependency**：resolveDependency：initParameterNameDiscovery→Optional→ObjectFactory/ObjectProvider→jakarta.inject.Provider→supportsLazyResolution（@Lazy 代理）→doResolveDependency。六步是 shortcut→@Value（${} 与 SpEL、类型转换）→usesStandardBeanLookup（原始 DependencyDescriptor 才走）→resolveMultipleBeans→findAutowireCandidates（空则多值 fallback，仍空且 required 抛）→单候选或 determineAutowireCandidate→Class 候选 resolveCandidate/getBean（NullBean 且 required 时抛），最后类型校验；usesStandardBeanLookup 默认只在 DependencyDescriptor 基类为 true；多候选无解且 required 或非多值容器抛 NoUniqueBeanDefinitionException。
- **多值**：resolveMultipleBeans 支持 Stream（ordered 排序）、数组、Collection/Set/List、Map&lt;String,V&gt;；数组/List 多元素按 adaptDependencyComparator（AnnotationAwareOrderComparator，支持 FactoryBean 顺序源）排序；Map key 必须 String，key 是 beanName，不是 qualifier；MultiElementDescriptor 直接解析实例并排除 self；空候选集合在普通注入点 required 时抛 NoSuchBeanDefinitionException，需 required=false/Optional/Nullable/ObjectProvider；单构造器/工厂方法有空数组/空集合/空 Map 兜底。
- **候选/优先级**：findAutowireCandidates：beanNamesForTypeIncludingAncestors（含祖先、allowEagerInit=descriptor.isEager()）+ resolvableDependencies；首轮非 self + isAutowireCandidate；空时 forFallbackMatch（多值还要求名字/qualifier）；仍空且非多值允许 self；addCandidateEntry 对 MultiElement/singleton/ordered Stream 取实例，否则存 Class。determineAutowireCandidate 顺序：Primary（同层多 primary 抛；无 primary 时取唯一非 fallback）→依赖名/别名→Qualifier suggestedName/别名→@Priority（最小；并列抛）→唯一 defaultCandidate→resolvableDependencies→null；@Order 不负责单值消歧；@Fallback 只在无普通候选时生效。
- **Qualifier/Lazy/Resource**：QualifierAnnotationAutowireCandidateResolver 的 isAutowireCandidate 先父类（类型/泛型/autowireCandidate/FactoryBean/代理），再 checkQualifiers（直接 qualifier 属性、元注解、void setter 方法级；@Qualifier("foo") 无 qualifier 元数据时回退 beanName/alias）；true 接受、false 拒绝、null 看 isDefaultCandidate()（默认 true）；isRequired 叠加 @Autowired.required 与 descriptor.isRequired；getSuggestedName 取 qualifier 值，getSuggestedValue 取 @Value；ContextAnnotationAutowireCandidateResolver 的注入点 @Lazy→ProxyFactory+LazyDependencyTargetSource，接口 JDK/非接口 CGLIB，首次调用才解析，缺失时集合给空集合否则抛，singleton 目标会缓存；@Primary=primary、@Priority 由比较器读、@Fallback=fallback、@Lazy 在 Bean 上=lazyInit；@Resource 是 name 优先再 type；@Inject 由 AABPP 支持但没有 required 属性。
- **6.2 特性**：defaultCandidate（默认 true，@Bean(defaultCandidate=false) 影响无 qualifier 的默认候选；determineDefaultCandidate 在优先级后）；@Fallback（默认 false，普通候选存在时不选）；usesStandardBeanLookup/supportsLazyResolution 钩子；ConstructorDependencyDescriptor 的单一构造器/工厂方法空数组/集合/Map fallback；determineHighestPriorityCandidate 读取 @Priority。

### 7.2 排障清单

- **NoSuchBeanDefinitionException/UnsatisfiedDependencyException**：先看 InjectionPoint 与 beanName；确认 Bean 是否注册、是否被 @Conditional/@Profile 跳过、是否被覆盖、是否在父子容器可见范围（findAutowireCandidates 会查祖先）；确认类型与接口/代理/FactoryBean 产品是否匹配（不匹配可能是 BeanNotOfRequiredTypeException）。构造器注入多个构造器且未标 @Autowired 会有 Could not resolve matching constructor...，多个 required 构造器抛 Invalid autowire-marked constructor(s)...；@Autowired List/Map 无候选且 required 会抛异常，需 required=false/Optional/Nullable；@Value 失败看占位符、SpEL 与类型转换在 cause 链中的位置。
- **NoUniqueBeanDefinitionException/选错候选**：列出该类型的全部候选（注入 List&lt;T&gt;/Map&lt;String,T&gt; 或 getBeansOfType），按顺序排查：多个 @Primary（同级异常里包含 “more than one 'primary' bean found”，父子各一有本地优先）；字段名/参数名/@Qualifier value 是否意外命中某个 beanName/alias；@Priority 是否并列最高；是否有多个 defaultCandidate（defaultCandidate=false 排除）；@Order 不能替你选唯一 Bean；@Fallback 只在没有普通候选时生效；@Qualifier 需匹配 qualifier 元数据或名字，自定义 qualifier 要确认元注解被识别。
- **@Qualifier/泛型/@Lazy**：@Qualifier 可标在字段/参数或返回 void 的 setter 上，支持自定义元注解；属性值先匹配 qualifier 元数据，无匹配才回退 beanName/alias；泛型由 ResolvableType 匹配，List&lt;User&gt; 与 List&lt;Order&gt; 不同；@Lazy 注入点生成代理，接口→JDK、类→CGLIB（final 类会失败），首次调用才解析，缺 Bean 时代理调用才抛，Map/List/Set/Collection 给空集合；@Lazy 不影响 Optional/ObjectProvider 的分派顺序；@Lazy 写在 Bean 类或 @Bean 方法上是 lazyInit，不是代理；@Lazy 代理与 AOP/@Transactional 代理叠加要注意顺序。
- **构造器/循环依赖/@Bean 参数**：构造器注入在 createBeanInstance，A↔B 的构造器循环通常无解（SP4）；字段/setter 注入可能靠提前引用解决；@Lazy 构造器参数可打断循环；@Bean 方法参数自动注入，支持 @Qualifier/@Value/@Lazy，但不接受 @Autowired(required=false)（ConstructorDependencyDescriptor required 恒 true）；@Bean 多工厂方法/参数不匹配会报 UnsatisfiedDependencyException/Could not resolve matching constructor...；InjectionPoint 参数在非容器注入上下文取不到会抛 No current InjectionPoint available。
- **@Autowired 生命周期与自定义**：字段/方法注入在 postProcessProperties，早于 @PostConstruct/afterPropertiesSet；字段注入跳过 setter/final/不变式，优先构造器注入；静态字段/方法忽略；XML &lt;property&gt; 同名时方法注入会跳过（XML 属性优先），但字段仍可能先被注入、后被 property 覆盖；InjectionMetadata.checkConfigMembers 防重复注入；ShortcutDependencyDescriptor 缓存的 beanName 若失效，解析会抛 BeansException 并触发重建/重新解析；@Autowired 字段与 @Value 共存时 @Value 先返回；@Resource 需要 Jakarta Annotations（Spring 6 用 jakarta.annotation.Resource）；@Inject 没有 Spring 的 required 属性；AutowiredAnnotationBeanPostProcessor 自身在早期注册，不要让它依赖业务 Bean。
- **6.2 变化**：defaultCandidate（6.2.4+）与 @Fallback 是新增的候选治理手段；usesStandardBeanLookup/supportsLazyResolution 是扩展钩子；ConstructorDependencyDescriptor 对单一构造器/工厂方法的空集合兜底；@Value 的 ${key:default} 与 SpEL #{}；@Bean 工厂参数自动解析；@Autowired 与 XML property 冲突时方法跳过、字段后写；@ConfigurationProperties 属于 Boot（SP10），不是 AABPP 处理。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| @Autowired 谁处理/发生在哪？ | AutowiredAnnotationBeanPostProcessor（SmartInstantiationAwareBeanPostProcessor+MergedBeanDefinitionPostProcessor+PriorityOrdered，order=LOWEST_PRECEDENCE-2，默认 @Autowired/@Value + 可用 @Inject）；postProcessMergedBeanDefinition 发现 InjectionMetadata（字段/方法，忽略 static，字段先于方法/子类优先）；postProcessProperties 执行字段/方法注入；构造器注入在 createBeanInstance→determineCandidateConstructors→ConstructorResolver.autowireConstructor；字段/方法在 populateBean 的 postProcessProperties，早于 @PostConstruct/afterPropertiesSet；构造器多 required 报 Invalid autowire-marked constructor(s)...，单有参构造器隐式候选，默认构造器可作 optional fallback。 |
| 构造器注入如何选/解析参数？ | autowireConstructor 在 constructorArgumentLock 下缓存决策；候选排序用 AutowireUtils.sortConstructors；createArgumentArray 显式 constructor-arg 优先，缺失构造 ConstructorDependencyDescriptor+resolveAutowiredArgument；fallback=true（单一构造器/工厂方法）时 NoSuchBeanDefinitionException 对数组/Collection/Map 给空；失败候选 Unsatisfied 后试下一个；typeDiffWeight/assignabilityWeight 最小、lenient 默认 true；全失败抛 Could not resolve matching constructor...；InjectionPoint 用 currentInjectionPoint；@Bean 参数走同一机制（required 恒 true）。 |
| resolveDependency/doResolveDependency 与多值？ | resolveDependency：Optional→createOptionalDependency；ObjectFactory/ObjectProvider→DependencyObjectProvider；jakarta.inject.Provider→Jsr330Factory；supportsLazyResolution→@Lazy 代理；否则 doResolveDependency：shortcut→@Value ${}/SpEL/转换→usesStandardBeanLookup 名字/qualifier 快捷→resolveMultipleBeans（Stream/数组/Collection/Set/List/Map<String,V>，排序、Map key=beanName、空且 required 抛异常；MultiElementDescriptor 取实例）→findAutowireCandidates（祖先+resolvableDependencies，fallback/self）→单/多候选 determineAutowireCandidate→Class 候选 resolveCandidate/getBean（NullBean 且 required 抛）；最终类型不匹配 BeanNotOfRequiredTypeException；多候选无主 NoUniqueBeanDefinitionException。 |
| 优先级/Qualifier/@Lazy/@Resource？ | determineAutowireCandidate：Primary（唯一，本地>父；无 primary 取唯一非 fallback）→依赖名/alias→qualifier suggestedName/alias→@Priority/Ordered 最高（小值优先、并列最高抛）→唯一 defaultCandidate（6.2.4+）→resolvableDependencies→null；@Order 只排序/比较优先级；Qualifier resolver：泛型/类型/autowireCandidate→checkQualifiers（属性匹配、元注解、void setter、@Qualifier value 回退 name/alias；true 接受/false 拒绝/null 看 defaultCandidate 默认 true）；@Autowired required 与 descriptor.isRequired 叠加（Optional/Nullable 为 false）；@Lazy 注入点→ProxyFactory+LazyDependencyTargetSource，接口 JDK/类 CGLIB，首次调用解析，缺失集合给空否则抛；@Resource 由 CommonAnnotationBeanPostProcessor（name 优先再 type）；@Inject 由 AABPP 支持但无 required。 |
| 常见异常/坑？ | UnsatisfiedDependencyException（出现 InjectionPoint 与 cause：NoSuch/NoUnique/TypeMismatch）；NoSuchBeanDefinitionException（缺 Bean/条件跳过/空集合 required/构造参数多工厂不合）；NoUniqueBeanDefinitionException（多个 primary/并列最高优先级/多候选无主，消息列候选）；BeanNotOfRequiredTypeException（代理/FactoryBean 类型不符）；Could not resolve matching constructor on bean class...（构造参数不匹配/多构造器未标 @Autowired）；Invalid autowire-marked constructor(s)...；@Autowired 字段 NPE（required=false 或 Optional 缺失但直接使用）；字段名与 beanName 同名抢先；@Lazy 缺 Bean 首次调用才抛；@Resource 需 jakarta.annotation.Resource；@Inject 无 required；静态成员被忽略；final 字段应构造器注入。 |
| 6.2 变化/其它？ | 6.2.4+ defaultCandidate（默认 true，`@Bean(defaultCandidate=false)` 仅影响无 qualifier 的默认候选；determineDefaultCandidate 在优先级之后）、@Fallback（fallback Bean 在普通候选存在时不选）、usesStandardBeanLookup/supportsLazyResolution 钩子；ConstructorDependencyDescriptor 的 fallback 空数组/集合/Map；@Value 的 ${key:default} 与 SpEL；@Bean 工厂参数自动解析；@Autowired 与 XML property 冲突时方法跳过、字段后再写；InjectionMetadata.checkConfigMembers 防重复；ShortcutDependencyDescriptor 缓存失效重建；@ConfigurationProperties 属 Boot（SP10）。 |

## 八、写在最后

SP3 的线索可以压缩成一条链：**AABPP 发现注入元数据**（@Autowired/@Value/@Inject，InjectionMetadata + AutowiredFieldElement/AutowiredMethodElement，构造器则由 determineCandidateConstructors 提供候选）→**构造器/工厂方法注入**（`ConstructorResolver.autowireConstructor/instantiateUsingFactoryMethod`，createArgumentArray/resolveAutowiredArgument，单构造器/工厂方法空集合回退）→**普通依赖解析**（resolveDependency 对 Optional/ObjectFactory/ObjectProvider/Provider/@Lazy 分派，doResolveDependency 的 shortcut→@Value→名字快捷→多值→候选→唯一化→resolve 六步）→**候选过滤与唯一化**（findAutowireCandidates 的祖先/resolvableDependencies/fallback/self 规则，determineAutowireCandidate 的 Primary→名字→Qualifier→Priority→defaultCandidate→resolvableDependencies，QualifierAnnotationAutowireCandidateResolver 的 qualifier/类型/默认候选判定与 ContextAnnotationAutowireCandidateResolver 的 @Lazy 代理）→**多值与特殊形态**（List/Set/Map/数组/Stream、MultiElementDescriptor、排序、空候选 required 语义、Optional/ObjectProvider 惰性句柄）。

下一篇 SP4 讨论 **循环依赖与三级缓存**：DefaultSingletonBeanRegistry 的 singletonObjects/singletonFactories/earlySingletonObjects、getSingleton(name, true) 何时生成早期引用、allowCircularReferences、allowRawInjectionDespiteWrapping、构造器与字段/setter 循环依赖的差异、@Lazy 如何打断循环、AOP 早期代理的 getEarlyBeanReference，并解释为什么 Spring 不能/不应把循环依赖当作设计目标。

> **本文校验**：Spring Framework 6.2.19（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 AutowiredAnnotationBeanPostProcessor、InjectionMetadata、ConstructorResolver、DefaultListableBeanFactory、DependencyDescriptor、QualifierAnnotationAutowireCandidateResolver、ContextAnnotationAutowireCandidateResolver、AutowiredAnnotationBeanPostProcessor、Autowired、Value、Qualifier、Lazy、Primary、Fallback、ObjectProvider/ObjectFactory、MethodParameter 等；默认值与细节以 6.2.19 源码为准。
