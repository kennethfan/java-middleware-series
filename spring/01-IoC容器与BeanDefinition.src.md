# Spring 源码深挖 ①/12 · IoC 容器与 BeanDefinition：从 XML/注解到 BeanDefinition，再到 refresh 的容器启动

**Spring Framework 6.2.19 的 IoC 容器可以拆成“定义、注册、合并、实例化边界”四步。** 本文沿着一条从 XML、注解扫描或 @Bean 出发、最终得到可用 Bean 的链路，回答四个问题：① **容器契约**：BeanFactory 只定义 getBean 与查询能力，&amp; 前缀用于取 FactoryBean 本体；ApplicationContext 在 ListableBeanFactory、HierarchicalBeanFactory 之上再组合环境、消息、事件与资源加载，并持有一个 DefaultListableBeanFactory；DefaultListableBeanFactory 用 beanDefinitionMap 与 beanDefinitionNames 保存定义，是“定义注册表”的实现。② **定义模型**：BeanDefinition 是创建 Bean 的元数据，不是 Bean 实例；它记录 class、scope、是否 abstract、是否 lazy、autowire 模式、primary/autowireCandidate、工厂方法与工厂 Bean、构造参数、属性值、init/destroy 方法等。③ **定义来源**：XML 走 XmlBeanDefinitionReader，注解显式注册走 AnnotatedBeanDefinitionReader，包扫描走 ClassPathBeanDefinitionScanner，@Configuration 里的 @Bean 则由 ConfigurationClassPostProcessor 在 refresh 期间二次展开。④ **启动模板**：AbstractApplicationContext.refresh 用固定顺序把“准备容器→执行 BeanFactoryPostProcessor→注册 BeanPostProcessor→预实例化单例→发布刷新事件”串起来；注册成功不等于对象已经创建，真正创建发生在 getBean 或 finishBeanFactoryInitialization 的 preInstantiateSingletons。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 1 篇（核心）：IoC 容器与 BeanDefinition。源码锁定 **Spring Framework 6.2.19**（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；要求 Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理与 PlatformTransactionManager；SP8 事务传播行为；SP9 Spring MVC 请求处理；SP10 Spring Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① BeanDefinition 是元数据，不等于 Bean 实例；默认非懒加载 singleton 到 refresh 最后的 preInstantiateSingletons 才创建；② BeanFactory 是最小 IoC 契约，ApplicationContext 扩展环境/消息/事件/资源并持有内部 BeanFactory；③ XML 生成 GenericBeanDefinition、register(Class) 生成 AnnotatedGenericBeanDefinition、扫描生成 ScannedGenericBeanDefinition、@Bean 生成 ConfigurationClassBeanDefinition（RootBeanDefinition 子类）；④ allowBeanDefinitionOverriding 默认 true（Boolean 为 null 但 isAllow... 返回非 FALSE），Boot 默认关闭；覆盖会 resetBeanDefinition；⑤ @Configuration 默认 proxyBeanMethods=true 是 full，经 CGLIB ConfigurationClassEnhancer 增强；proxyBeanMethods=false/@Component 等 lite 不增强；⑥ 扫描默认按 @Component 元注解识别，Spring 6 用 Jakarta 命名空间；bean name 规则见 AnnotationBeanNameGenerator/@Bean；⑦ refresh 先 invokeBeanFactoryPostProcessors（BDRPP 先于 BFPP）再 registerBeanPostProcessors 最后实例化；失败会 destroyBeans/cancelRefresh。

---

## 一、IoC 容器：BeanFactory、ApplicationContext 与 DefaultListableBeanFactory

![Spring IoC container and BeanDefinition](01-IoC容器与BeanDefinition-figs/fig1-ioc-definition.png)

BeanFactory 是 IoC 的最小契约。它只承诺“按名字取对象”和一组查询方法：getBean(name/type/args)、containsBean、isSingleton、isPrototype、isTypeMatch、getType、getAliases、getBeanProvider，以及 FACTORY_BEAN_PREFIX="&amp;"。这个 &amp; 不是语法糖，而是一个类型区分符：如果 myBean 是一个 FactoryBean，getBean("myBean") 返回工厂生产的产品，getBean("&amp;myBean") 返回工厂对象本身。BeanFactory 同时允许一个父容器：当前容器找不到定义时可委托父 BeanFactory，这解释了为什么“子容器里的同名 Bean 会遮蔽父容器”以及“在子容器查不到时仍可能从父容器拿到”。

ApplicationContext 是 BeanFactory 的“应用级扩展”，它继承 EnvironmentCapable、ListableBeanFactory、HierarchicalBeanFactory、MessageSource、ApplicationEventPublisher、ResourcePatternResolver。因此 Context 除了 getBean，还能解析环境属性与 profile、发布事件、读取统一资源、按类型枚举 Bean，并在 refresh 中管理启动和关闭生命周期。DefaultListableBeanFactory 是内部实现：它继承 AbstractAutowireCapableBeanFactory，实现 ConfigurableListableBeanFactory、BeanDefinitionRegistry、Serializable。Context 的初始化只是“把它包起来”，真正承载定义与单例缓存的是这个 BeanFactory。

容器内部有三层要分清。第一层是**定义表**：beanDefinitionMap（ConcurrentHashMap&lt;String, BeanDefinition&gt;，初始容量 256）与 beanDefinitionNames（保持注册顺序的 ArrayList）；第二层是**合并后的定义缓存**：mergedBeanDefinitions，把父子定义、默认 scope 等合成一个 RootBeanDefinition；第三层是**单例缓存**：来自 DefaultSingletonBeanRegistry 的 singletonObjects、singletonFactories、earlySingletonObjects。定义表与单例缓存的存在，决定了“注册”和“创建”是两个可以分开的时点。Spring 5 之后还出现了 primaryBeanNamesWithType、allBeanNamesByType、singletonBeanNamesByType 这类按类型查询缓存，它们只是加速器，任何一次 resetBeanDefinition、类型变更、冻结配置都要让它们失效。

注册入口是 DefaultListableBeanFactory.registerBeanDefinition。它做四件事：校验定义、判断同名覆盖、写入 map/names、让旧缓存失效。下面这段源码是它最核心的判断——先调用 `AbstractBeanDefinition.validate()`，校验失败直接抛 BeanDefinitionStoreException；随后在 beanDefinitionMap 中查同名定义，不允许覆盖就抛 BeanDefinitionOverrideException，允许覆盖则记日志并 put 替换。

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
        this.beanDefinitionMap.put(beanName, beanDefinition);
    }
    else {
        // ... 新名字：写入 map，并把 beanName 追加到 beanDefinitionNames
        // 若创建已经开始，则要在同步块里复制 names 列表，避免遍历时结构变化
    }

    if (existingDefinition != null || containsSingleton(beanName)) {
        resetBeanDefinition(beanName);
    }
    else if (isConfigurationFrozen()) {
        clearByTypeCache();
    }
}
```

把上面这段代码展开成执行顺序，就是注册一篇必须记住的流程。**第一步，参数与定义校验**：Assert.hasText 保证 beanName 非空，AbstractBeanDefinition.validate() 检查定义本身是否自洽（例如工厂方法相关字段的组合）。**第二步，同名判定**：如果该名字已经有定义，isBeanDefinitionOverridable(beanName) 决定结果。它默认返回 true——字段 allowBeanDefinitionOverriding 初始为 null，判定时是 !Boolean.FALSE.equals(...)，所以“没有显式禁止”就等于“允许覆盖”；只有在调用 setAllowBeanDefinitionOverriding(false) 或 Spring Boot 这类上层框架修改后才会拒绝。拒绝时抛 BeanDefinitionOverrideException，异常带着新旧两个定义，便于定位是谁覆盖了谁。**第三步，写入并维护注册顺序**：新名字写入 map，同时要加入 beanDefinitionNames；如果容器已经进入创建阶段（hasBeanCreationStarted()），直接改 ArrayList 会破坏正在进行的遍历，所以要加锁复制一份新列表再替换引用，这就是 beanDefinitionNames 被声明为 volatile 的原因。**第四步，缓存失效与重置**：只要同名定义存在或该名字已有单例，就调用 resetBeanDefinition。它会清掉 merged 定义缓存、移除 primary 标记、销毁已有 singleton，并递归重置所有以它为父定义的子定义；若只是新注册且容器已冻结，则至少要清掉按类型查询缓存，避免 getBeanNamesForType 返回旧结果。

resetBeanDefinition 解释了“同名 Bean 覆盖后，为什么旧单例不会再被使用”这个高频问题。Spring 不会让旧对象继续留在 singletonObjects 里，而是销毁它、唤醒相关 MergedBeanDefinitionPostProcessor、让合并缓存失效，然后下一次 getBean 才按新定义重新创建。需要注意两个边界：其一，销毁旧单例只对容器管理的对象有效，业务代码自己持有的旧引用不会被“改写成新对象”；其二，若旧单例已被注入到其他 Bean 的字段中，Spring 通常不会自动替换那些引用，仍然可能出现“容器里已是新实例、注入方还是旧实例”的现象。因此生产环境应避免依赖运行期的同名覆盖，把它当作测试或动态插件场景的受控能力。

覆盖开关还有一个“别名视角”：如果新注册的名字其实是某个已有 Bean 的别名，Spring 不能默默覆盖，要按同一个覆盖开关判断——允许时移除这个别名，让新定义占用该名字；不允许时抛 BeanDefinitionStoreException 或 BeanDefinitionOverrideException。BeanDefinitionReaderUtils.registerBeanDefinition 则总是先注册主名，再逐个调用 registerAlias。因此“主名冲突”和“别名冲突”在日志里可能表现为不同异常，排障时先看 BeanDefinitionOverrideException 的 beanName 与现有定义来源。

另外两个容易混淆的入口要单独说明。registerSingleton(beanName, existingObject) 注册的是**已经创建好的手工单例**，它写入 singletonObjects，但不会写入 beanDefinitionMap，因此 containsBeanDefinition 为 false、getBeanDefinition 查不到，getBean 却能拿到；这正是“为什么 getBeanDefinition 找不到但 getBean 能拿到”的原因。registerBeanDefinition 注册的则是**元数据**，即使容器已进入刷新后阶段，定义也不会自动实例化；只有在 preInstantiateSingletons 或后续 getBean 时才创建。preInstantiateSingletons 遍历 beanDefinitionNames 的副本，对 !mbd.isAbstract() &amp;&amp; mbd.isSingleton() 的 Bean 预实例化；6.2 还支持 backgroundInit，在配置了 bootstrap executor 时可异步创建，默认 backgroundInit=false，仍走主线程。最后它会对所有 singleton 查找 SmartInitializingSingleton 并调用 afterSingletonsInstantiated()，这是“所有单例已就绪”的扩展点。

ApplicationContext 与裸 BeanFactory 的差别就落在这些启动动作上。AnnotationConfigApplicationContext 的父类 GenericApplicationContext 持有一个唯一的 DefaultListableBeanFactory；调用 register/scan 只是往这个 registry 写定义，调用 refresh() 才走 AbstractApplicationContext.refresh 的完整模板。若直接用 DefaultListableBeanFactory，就没有 refresh、没有 ApplicationContextAwareProcessor、没有 ApplicationEventPublisher、没有环境与消息源，很多 ApplicationContextAware/EnvironmentAware 回调不会发生，需要自行补齐。这就是业务代码通常面向 ApplicationContext 而非裸 BeanFactory 的工程原因。

下图把“定义如何注册、覆盖与失效”画成状态与判断流。把图 2 与前面四步对照，可以看到每个分支对应哪个方法、失败时容器留下什么状态。

![图 2 · BeanDefinition 注册状态与覆盖/失败边界](01-IoC容器与BeanDefinition-figs/fig2-registry-state.png)

## 二、BeanDefinition：容器持有的元数据模型

BeanDefinition 接口定义“如何创建这个 Bean”的全部信息：getBeanClassName/getBeanClass、getScope/setScope、isSingleton/isPrototype、isAbstract/isLazyInit、getDependsOn、isAutowireCandidate/isPrimary/isFallback、getFactoryBeanName/getFactoryMethodName、getConstructorArgumentValues/getPropertyValues、getInitMethodName/getDestroyMethodName、getRole/getDescription、getResolvableType/getResourceDescription/getOriginatingBeanDefinition、getQualifiers/getSource/getAttributes。其中几个常量要能直接说出来：SCOPE_SINGLETON="singleton"、SCOPE_PROTOTYPE="prototype"；ROLE_APPLICATION=0、ROLE_SUPPORT=1、ROLE_INFRASTRUCTURE=2。ROLE_INFRASTRUCTURE 很重要，内部基础设施 Bean 正因这个角色，在 @Bean 覆盖、排除、诊断时走不同分支。

默认值集中在 AbstractBeanDefinition。scope 默认 SCOPE_DEFAULT（空串，合并或创建时按 singleton 处理），abstractFlag=false、lazyInit=null（可继承，后续默认 false）、autowireMode=AUTOWIRE_NO、autowireCandidate=true、defaultCandidate=true、primary=false、fallback=false、`factoryBeanName/factoryMethodName=null`、constructorArgumentValues/propertyValues=null、initMethodNames/destroyMethodNames=null、enforceInitMethod/enforceDestroyMethod=true、role=ROLE_APPLICATION、nonPublicAccessAllowed=true、lenientConstructorResolution=true、backgroundInit=false、synthetic=false。这些默认值会一路影响后面的解析与实例化：例如 autowireCandidate=true 让 Bean 默认有资格参与 @Autowired 候选，primary=false 让同类型多候选时不会自动被选中，enforceInitMethod=true 让不存在的 init 方法名在启动时直接失败。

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

private boolean autowireCandidate = true;

private boolean defaultCandidate = true;

private boolean primary = false;

private boolean fallback = false;

@Nullable
private String factoryBeanName;

@Nullable
private String factoryMethodName;

@Nullable
private ConstructorArgumentValues constructorArgumentValues;

@Nullable
private MutablePropertyValues propertyValues;

@Nullable
private String[] initMethodNames;

@Nullable
private String[] destroyMethodNames;

private boolean enforceInitMethod = true;

private boolean enforceDestroyMethod = true;

private int role = BeanDefinition.ROLE_APPLICATION;
```

定义模型有多个实现，它们在“何时确定类型、能否改父定义、是否携带注解元数据”上不同。GenericBeanDefinition 是 XML &lt;bean&gt; 的默认实现，保存 parentName，因此可在后处理器阶段动态改父定义；RootBeanDefinition 是运行时合并后的完整视图，也被用于 @Bean 与 supplier 场景，还缓存 targetType、factoryMethodReturnType、isFactoryBean、factoryMethodToIntrospect、stale 等解析结果；ChildBeanDefinition 是旧的显式父子写法，仍兼容但较少使用；AnnotatedGenericBeanDefinition 由 register(Class) 生成，带 AnnotationMetadata；ScannedGenericBeanDefinition 由组件扫描生成，同样带 ASM 读取的注解元数据；ConfigurationClassBeanDefinition 专用于 @Bean 方法，它是 RootBeanDefinition 的子类，额外保存 MethodMetadata 与工厂方法信息。BeanDefinitionHolder 则只是“definition + beanName + aliases”的打包对象，BeanDefinitionReaderUtils.registerBeanDefinition 通过它完成“注册主名 + 注册别名”。

这里有一个贯穿全文的设计取舍：beanClass 是 volatile Object，既可以是 String 类名，也可以是已加载的 Class。XML 解析与组件扫描都倾向于保留字符串或 ASM 元数据，直到真正需要类型判断或实例化时才由 resolveBeanClass 加载类，避免在“只为收集定义”的早期阶段把所有类都初始化一遍——这对带静态初始化、带副作用构造器的类尤其重要，也支撑了 @Conditional 在解析阶段做决定。相反，AnnotatedBeanDefinition 与 RootBeanDefinition 可以直接携带 Class&lt;?&gt;；getBeanClass() 在尚未解析时可能抛 IllegalStateException，而 getBeanClassName() 始终可读。写扩展时不要在定义阶段强行 Class.forName，否则会破坏延迟加载与条件评估。

第二组操作是“克隆、合并、继承”。AbstractBeanDefinition.cloneBeanDefinition() 做深拷贝，复制构造参数、属性值、方法覆盖、qualifier、attributes 等容器，避免一个定义被多个合并视图共享可变状态。overrideFrom(BeanDefinition) 用于子定义覆盖父定义，规则是“子定义显式设置过的字段才覆盖，否则保留父值”，这也是 XML parent 继承、注解 @Bean 与 foo 的合并基础。运行时入口是 AbstractBeanFactory.getMergedLocalBeanDefinition(beanName)：先查 mergedBeanDefinitions，命中且 !stale 直接返回；否则调用 getMergedBeanDefinition。其算法是：如果定义有父，先递归取父的合并结果，再 new RootBeanDefinition(parent) 深拷贝，再 overrideFrom(child)；如果没有父，直接复制子定义。合并后可做两件关键补全：scope 仍为空则补成 "singleton"；内部 Bean 若外层是 prototype 等非 singleton scope，会继承外层 scope。合并结果会被缓存，但 registerBeanDefinition 覆盖、removeBeanDefinition、clearMetadataCache 或 freezeConfiguration 都会使其失效，这是“改了定义却仍拿到旧合并结果”这类问题的排查点。

合并是读取视图，不是创建对象。getMergedLocalBeanDefinition 的产物可以反复使用，但 doCreateBean 对 targetType 等运行时信息会写入这个 RootBeanDefinition，所以 createBean 在“动态解析出 Class、而原定义没有存 Class”时会先复制一份定义再设置 Class，避免污染共享 merged 定义。理解这一层的分层关系，就能回答“为什么同一个定义可以同时有原始定义、合并定义和实例”：

| 层次 | 载体 | 时机 | 可变性 |
|---|---|---|---|
| 原始定义 | BeanDefinition（Generic/Annotated/Scanned 等） | 加载/注册阶段 | 允许被 BFPP/BDRPP 修改 |
| 合并定义 | RootBeanDefinition（缓存在 mergedBeanDefinitions） | getBean/预实例化前 | 缓存，失效后重建 |
| 单例实例 | singletonObjects | createBean 之后 | 由容器生命周期管理 |
| 手工单例 | singletonObjects，不在定义表 | registerSingleton 时 | 不参与定义解析 |

## 三、XML 定义加载：XmlBeanDefinitionReader 与解析委托

XML 路径的入口是 XmlBeanDefinitionReader（AbstractBeanDefinitionReader 的子类）。以 ClassPathXmlApplicationContext 为例，它在 refresh 时创建一个 Reader，设置 ResourceLoader、EntityResolver，再加载配置。Reader 的核心方法 doLoadBeanDefinitions(InputSource, Resource) 只做两件事：先用 DocumentLoader（默认 DefaultDocumentLoader，按 validationMode 做 DTD/XSD 校验）得到 DOM Document，再调用 registerBeanDefinitions(doc, resource) 把它交给 DefaultBeanDefinitionDocumentReader 注册。入口返回值是本次注册的定义数量，日志会打印 “Loaded N bean definitions from resource”。所有解析异常都会被归一化：SAXParseException 转成带行号的 XmlBeanDefinitionStoreException，SAXException/ParserConfigurationException/IOException/Throwable 转成 BeanDefinitionStoreException。这解释了为什么 XML 语法错误的日志通常有 resource 与 line number，而“类找不到”则是 BeanDefinitionStoreException 包着 ClassNotFoundException。

DefaultBeanDefinitionDocumentReader 负责 DOM 遍历与命名空间分派。它维护一个 BeanDefinitionParserDelegate 栈：嵌套 &lt;beans&gt; 会创建子 delegate，default-lazy-init、default-autowire、default-init-method、default-destroy-method 等默认属性在嵌套层级传播；每个 delegate 同时持有当前 parseState（解析栈）与 reader context。parseBeanDefinitions 对每个元素先判断是否为默认命名空间：默认命名空间下的 import、alias、bean、嵌套 beans 由 parseDefaultElement 处理；其它元素（如 &lt;context:component-scan&gt;、&lt;tx:...&gt;）走 delegate.parseCustomElement，交给 NamespaceHandlerResolver 找到命名空间处理器，再由具体的 BeanDefinitionParser 解析。这是 XML 扩展机制的入口，也是为什么 &lt;context:component-scan&gt; 最终会复用注解扫描器的原因。

默认命名空间的四种元素各有固定动作：&lt;import resource="..."&gt; 以当前资源为基准解析相对路径，递归调用 Reader 加载目标 XML；&lt;alias name="from" alias="to"&gt; 调用 registry.registerAlias；&lt;bean&gt; 走 processBeanDefinition；&lt;beans&gt; 递归注册。processBeanDefinition 的最后一步很关键：先通过 `delegate.parseBeanDefinitionElement(ele)` 得到 BeanDefinitionHolder，再执行 decorateBeanDefinitionIfRequired 让自定义命名空间有机会“装饰”定义，然后调用 BeanDefinitionReaderUtils.registerBeanDefinition 注册主名和别名，最后发布 ComponentRegistered 事件。若注册失败，异常会被 readerContext.error 包装并带上元素位置。这里的装饰接口常被忽略：它让 &lt;context:property-placeholder&gt;、&lt;tx:annotation-driven&gt; 之类的自定义元素能在解析后追加属性或代理定义。

BeanDefinitionParserDelegate.parseBeanDefinitionElement 是单个 &lt;bean&gt; 的解析主体。它先读 id 与 name：id 是主名，name 可以用逗号、分号或空白分隔多个别名；如果没有 id 但 name 有值，就把第一个 name 提升为 beanName，其余作为别名；如果两者都空，则由 BeanDefinitionReaderUtils.generateBeanName 生成一个类名相关的名字。checkNameUniqueness 在该 bean 不属于内部嵌套定义时检查名字与别名是否已在当前解析上下文中使用。随后进入真正的属性解析：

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
    }
    // ... 其它解析异常同样通过 error 被收集，最终返回 null
    return null;
}
```

把这段解析拆开看：createBeanDefinition(className, parent) 返回 GenericBeanDefinition（有父定义时保留 parentName，有 ClassLoader 时会先尝试加载 Class，否则保留类名字符串）；parseBeanDefinitionAttributes 处理 scope、abstract、lazy-init、autowire、depends-on、autowire-candidate、primary、init-method、destroy-method、factory-method、factory-bean 等属性；随后按 XML 子元素逐类补全：meta 写 attributes，lookup-method/replaced-method 写方法覆盖，constructor-arg 写 ConstructorArgumentValues，property 写 MutablePropertyValues，qualifier 写 AutowireCandidateQualifier。最后把当前 Resource 与元素来源写入定义，供后续错误信息定位。

一个最小例子可以串起整条链：&lt;bean id="userService" name="userServiceAlias" class="demo.UserService" scope="singleton" autowire="byType" lazy-init="true" init-method="init" destroy-method="close"&gt;&lt;property name="userDao" ref="userDao"/&gt;&lt;/bean&gt;。这个 &lt;bean&gt; 会生成一个 GenericBeanDefinition：主名 userService、别名 userServiceAlias、scope 为 singleton、lazyInit 为 true、autowireMode 为 byType、init/destroy 方法名已写入，propertyValues 中有一个 RuntimeBeanReference("userDao")。注册后它只是定义，userDao 的引用此刻还没有生成实例；真正解析 RuntimeBeanReference 发生在 Bean 创建时的 populateBean。XML 里还有一处容易误解的继承：&lt;beans default-init-method="init"&gt; 会通过 setEnforceInitMethod(false) 降低“找不到 init 方法就报错”的严格度；如果子 bean 自己写了 init-method，则使用自己的值。自定义命名空间（例如 &lt;context:component-scan&gt;）不在默认解析分支里，而由 NamespaceHandler 的解析器——如 ComponentScanBeanDefinitionParser——调用 ClassPathBeanDefinitionScanner，最终仍回到 registerBeanDefinition。

## 四、注解与组件扫描：AnnotatedBeanDefinitionReader 与 ClassPathBeanDefinitionScanner

AnnotationConfigApplicationContext 是注解配置的入口。它只组合两样东西：AnnotatedBeanDefinitionReader（注册显式传入的配置类或组件类）与 ClassPathBeanDefinitionScanner（按包扫描组件）。无参构造只创建这两个对象并准备 DefaultListableBeanFactory，不会自动刷新，调用方必须 register/scan 后再 refresh()；AnnotationConfigApplicationContext(Class...) 与 (String...) 两个常量构造则分别在内部调用 register 与 scan，随后立即 refresh()。若构造时传入一个已有 DefaultListableBeanFactory，Context 会复用它，但扫描器与 Reader 仍基于这个 registry 创建。这一设计让调用者可以在 refresh 前替换环境、BeanNameGenerator、ScopeMetadataResolver、候选解析器等，也解释了为什么“new 了 Context 就立刻 refresh”只发生于带类/包参数的构造。

AnnotatedBeanDefinitionReader 的构造还有一个关键动作：调用 AnnotationConfigUtils.registerAnnotationConfigProcessors(registry)，为注解体系注册一批基础设施 BeanDefinition。它会先确保 DefaultListableBeanFactory 的依赖比较器是 AnnotationAwareOrderComparator、候选解析器是 ContextAnnotationAutowireCandidateResolver，然后按需注册 ConfigurationClassPostProcessor、AutowiredAnnotationBeanPostProcessor、存在 Jakarta Annotations/JSR-250 时的 CommonAnnotationBeanPostProcessor、存在 JPA 时的 PersistenceAnnotationBeanPostProcessor、EventListenerMethodProcessor 与 DefaultEventListenerFactory。这些处理器都有固定 Bean 名（如 org.springframework.context.annotation.internalConfigurationAnnotationProcessor），并且以 ROLE_INFRASTRUCTURE 注册。它们不是用户 Bean，但负责把“注解语义”变成“容器动作”：ConfigurationClassPostProcessor 展开 @Configuration，AutowiredAnnotationBeanPostProcessor 执行注入，CommonAnnotationBeanPostProcessor 处理 @Resource/@PostConstruct/@PreDestroy。这里同时装了依赖解析器，所以后面 @Autowired 才能识别 @Lazy 等注解。

显式注册一个类走 doRegisterBean。它的步骤体现了注解容器“先建元数据、再决定名字、最后注册”的次序：用类创建 AnnotatedGenericBeanDefinition；先运行 ConditionEvaluator.shouldSkip，@Conditional/@Profile 不满足时整个类被跳过，连定义都不注册；把 CANDIDATE_ATTRIBUTE=true 写入属性，供配置类判定使用；保存 instanceSupplier；用 ScopeMetadataResolver 解析 @Scope，写入 scope；用 AnnotationBeanNameGenerator 生成 Bean 名；调用 AnnotationConfigUtils.processCommonDefinitionAnnotations 处理 @Lazy/@Primary/@DependsOn/@Role/@Description；把 register 方法传入的 qualifiers（Primary/Fallback/Lazy 或自定义 qualifier）写进定义；应用 customizer；若 @Scope 声明了 proxyMode，则通过 applyScopedProxyMode 生成作用域代理定义；最后注册主名与别名。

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
```

这段源码里有三个细节决定了后续行为。第一，ConditionEvaluator.shouldSkip 在元数据阶段就执行，条件不满足的类不会留下任何定义，因此“明明有 @Component 却注入不到”可能是条件被跳过，而不是扫描没扫到。第二，processCommonDefinitionAnnotations 只处理通用注解（@Lazy、@Primary、@DependsOn、@Role、@Description），不处理 @Autowired 注入点；注入点要等其他后处理器在创建时发现。第三，applyScopedProxyMode 对非 NO 的代理模式会注册两个定义：真正的目标 Bean 与一个同名的 scoped 代理，并把依赖方指向代理；所以一个 @Scope(value="request", proxyMode=INTERFACES) 的 Bean 在 beanDefinitionNames 里看起来“多出来”一个名字，这是正常设计。

组件扫描由 ClassPathBeanDefinitionScanner 完成，它继承 ClassPathScanningCandidateComponentProvider。doScan(basePackages...) 对每个包执行 findCandidateComponents，然后逐个候选执行同一套加工：解析 @Scope、生成 Bean 名、调用 postProcessBeanDefinition、调用 processCommonDefinitionAnnotations、执行 checkCandidate 检查冲突（若发现已有定义由不同来源、不同类提供，抛 ConflictingBeanDefinitionException）、按需应用 scoped proxy、最后 registerBeanDefinition。findCandidateComponents 优先使用 `META-INF/spring.components` 索引（componentsIndex），没有索引时扫描 classpath；候选必须满足“独立类”（顶层类或 static 嵌套类），再通过 include/exclude filter 判断。

默认 filter 规则是“按 @Component 元注解识别”：registerDefaultFilters 会加入 AnnotationTypeFilter(Component.class)，并在类路径存在时加入 jakarta.annotation.ManagedBean、javax.annotation.ManagedBean、jakarta.inject.Named、javax.inject.Named。因此 @Service、@Repository、@Controller 之所以被扫描，是因为它们自身又被 @Component 元标注；自定义的 @MyComponent 若用 @Component 元标注也同样生效。Spring 6 的 @Component 在 org.springframework.stereotype 包，但 @Service 等仍然保留原来的包名；@ManagedBean/@Named 则属于 Jakarta 命名空间。扫描的“条件”只决定是否成为候选，@Conditional 的最终判断仍要等定义注册时的 ConditionEvaluator 或配置类解析阶段，两者不要混淆。

Bean 名的生成规则在 AnnotationBeanNameGenerator：如果类上的 stereotype 注解有显式 value（或 @Named 的 value），优先使用；否则把短类名的首字母小写——但如果类名前两个字母都大写（如 URLFoo），保持原样；对于内部类还会去掉外部类前缀、处理重复。@Bean 方法则默认用方法名，name/value 有多个值时第一个是主名，其余注册为别名。名字冲突有不同表现：扫描时同名不同类由 scanner 的 checkCandidate 抛 ConflictingBeanDefinitionException；registerBeanDefinition 阶段同名覆盖则受 allowBeanDefinitionOverriding 控制；@Bean 方法名与配置类 Bean 名相同会由 ConfigurationClassBeanDefinitionReader 专门抛 BeanDefinitionStoreException。

一个典型启动例子能体现顺序：new AnnotationConfigApplicationContext(AppConfig.class) 先构造两个工具对象并注册注解处理器，随后 register(AppConfig.class) 只把 AppConfig 作为一个 AnnotatedGenericBeanDefinition 写入定义表，此时它还没有被解析为 full/lite，@Bean 方法也还没变成 BeanDefinition；紧接着构造函数自动调用 refresh()，在 invokeBeanFactoryPostProcessors 中 ConfigurationClassPostProcessor 才解析配置类、扫描其 @ComponentScan、展开 @Bean 方法。如果只调 register 不调 refresh，你会看到定义存在，但 @Bean 仍然不存在、依赖注入也没有发生，这是“注册了配置类但 Bean 没出现”的最常见原因。

## 五、@Configuration 与 @Bean：ConfigurationClassPostProcessor 的二次加工

注解配置不是一次完成的。register/scan 阶段只生成“候选定义”，真正把配置类里的 @Bean 方法、@Import、@ComponentScan 展开，是 refresh 中 invokeBeanFactoryPostProcessors 阶段的工作，执行者 ConfigurationClassPostProcessor 本身也是一个 BeanFactoryPostProcessor。它被 AnnotationConfigUtils 注册为 RootBeanDefinition，并实现 BeanDefinitionRegistryPostProcessor、PriorityOrdered、BeanRegistrationAotProcessor 等接口。尽管 getOrder() 返回 Ordered.LOWEST_PRECEDENCE，它实现了 PriorityOrdered，因此在后处理器排序中仍属于“最先执行”的那一组。

配置类候选判定在 ConfigurationClassUtils.checkConfigurationClassCandidate：若类上有 @Configuration 且 proxyBeanMethods 不为 false，标记 CONFIGURATION_CLASS_ATTRIBUTE="full"；否则只要 `@Configuration(proxyBeanMethods=false)`、CANDIDATE_ATTRIBUTE=true，或者类上有 @Component/@ComponentScan/@Import/@ImportResource/@Bean 等指标之一，就标记为 "lite"。这里的 full/lite 只控制“是否增强方法调用”，与是否包含 @Bean 无关：lite 类一样可以有 @Bean，只是类内方法互调是普通 Java 调用，不会回到容器。6.2 进一步收紧：如果 full 配置类里没有任何实例级 @Bean 方法，ConfigurationClassParser.parse 会把标记降为 lite，因为此时无需 CGLIB 拦截。

ConfigurationClassPostProcessor 的两个核心回调分工明确。postProcessBeanDefinitionRegistry 先检查 registriesPostProcessed/factoriesPostProcessed（用 System.identityHashCode 记录 registry/factory，重复调用会抛 IllegalStateException），再执行 processConfigBeanDefinitions；postProcessBeanFactory 再检查一次，若 BDRPP 钩子没有被调用过则兜底调用一次 processConfigBeanDefinitions，随后执行 enhanceConfigurationClasses 并注册 ImportAwareBeanPostProcessor。因此同一个 registry/factory 上这两个回调都只能走一次；重复注册第二个 ConfigurationClassPostProcessor 对增强本身是幂等的（已实现 EnhancedConfiguration 的类会直接返回），但仍会带来一次额外的处理与日志。

processConfigBeanDefinitions 的核心是一个“解析—注册—再筛查”的循环，直到不再产生新的配置类候选。它先从 registry 中筛出配置类候选并按 @Order 排序，再循环执行：ConfigurationClassParser.parse(candidates) 解析注解元数据，parser.validate() 校验；取出本次解析出的 ConfigurationClass，去掉已解析的；若 ConfigurationClassBeanDefinitionReader 尚未创建则创建它；调用 reader.loadBeanDefinitions(configClasses) 把 @Bean 方法、导入的类、注册器产生的定义真正写入 registry；把本轮配置类记入 alreadyParsed；然后检查 registry.getBeanDefinitionCount() 是否相对初始的快照增长，若增长，就把新增的 BeanDefinition 再筛成配置类候选，进入下一轮。

```java
Set<BeanDefinitionHolder> candidates = new LinkedHashSet<>(configCandidates);
Set<ConfigurationClass> alreadyParsed = CollectionUtils.newHashSet(configCandidates.size());
do {
    parser.parse(candidates);
    parser.validate();

    Set<ConfigurationClass> configClasses = new LinkedHashSet<>(parser.getConfigurationClasses());
    configClasses.removeAll(alreadyParsed);

    if (this.reader == null) {
        this.reader = new ConfigurationClassBeanDefinitionReader(
                registry, this.sourceExtractor, this.resourceLoader, this.environment,
                this.importBeanNameGenerator, parser.getImportRegistry());
    }
    this.reader.loadBeanDefinitions(configClasses);
    alreadyParsed.addAll(configClasses);

    candidates.clear();
    if (registry.getBeanDefinitionCount() > candidateNames.length) {
        String[] newCandidateNames = registry.getBeanDefinitionNames();
        // ... 用新增的 BeanDefinition 再筛配置类候选，填入 candidates 后继续下一轮
    }
} while (!candidates.isEmpty());
```

这个循环的顺序不能颠倒。先 parse 再 loadBeanDefinitions，是因为解析阶段只记录“有哪些配置元素”，真正注册发生在读取阶段；先 load 再检查定义数量，是因为 @Bean、@Import、@ComponentScan 都可能生成新的配置类，必须让它们进入下一轮。@ComponentScan 在 doProcessConfigurationClass 中也会触发扫描并把扫到的类作为候选项加入；@Import 的 ImportSelector、ImportBeanDefinitionRegistrar 与 DeferredImportSelector 则在不同时点执行：前两者在解析当前配置类时调用，DeferredImportSelector 延迟到所有配置类解析完成之后处理（Spring Boot 自动配置就是利用这一延迟排序机制）。这就是为什么 Spring Boot 的自动配置可以在用户配置之后生效，而不会在解析阶段过早被覆盖。

ConfigurationClassParser 对每个候选的处理顺序也有讲究：先处理 @PropertySource（6.2 里通过 PropertySourceRegistry 统一管理），再处理本地与元注解上的 @ComponentScan、@Import、@ImportResource、@Bean 方法、成员类、接口默认方法，并递归父类/接口。@Configuration 上的 @Bean 方法会在这一步被识别为 BeanMethod，但此时还没注册成 BeanDefinition；@ComponentScan 的 include/exclude filter、nameGenerator、scopedProxy 由 ComponentScanAnnotationParser 解释，扫描到的类再经 processConfigurationClass 决定是否继续作为配置类。若某个扫描到的类只是普通组件，它只保留为 bean 定义；若是配置类，则递归解析。这里要避免一个误解：@ComponentScan 不会把 XML 定义与注解定义合并成同一个对象，它只返回一组候选 BeanDefinition。

@Bean 方法真正的“实例化定义”由 ConfigurationClassBeanDefinitionReader.loadBeanDefinitionsForBeanMethod 生成。流程是：先用 ConditionEvaluator.shouldSkip(metadata, REGISTER_BEAN) 判断方法条件，不满足则把方法名记入 skippedBeanMethods 并跳过；条件满足后解析 @Bean 的 name/value，若有多个名字则以第一个为 beanName、其余为别名，否则 beanName 就是方法名；接着调用 isOverriddenByExistingDefinition 处理冲突：同一个配置类里的重载方法、扫描到的同类型定义、角色高于 ROLE_APPLICATION 的基础设施定义有各自规则，若不允许覆盖则抛 BeanDefinitionOverrideException，若 @Bean 方法名恰好等于配置类 Bean 名则抛专门的 BeanDefinitionStoreException；然后创建 ConfigurationClassBeanDefinition，静态方法时把 beanClass 指向配置类、设置 unique factoryMethodName，实例方法时设置 factoryBeanName=配置类Bean名、同样设置 factoryMethodName；设置 autowireMode=AUTOWIRE_CONSTRUCTOR，调用 processCommonDefinitionAnnotations 把 @Lazy/@Primary/@DependsOn 等写进来；读取 @Bean 的 autowireCandidate、defaultCandidate、bootstrap（BACKGROUND 转成 backgroundInit）、initMethod、destroyMethod；读取 @Scope 的 value 与 proxyMode，若非 NO 则通过 ScopedProxyCreator 生成代理定义；最后注册到 registry。

这些规则决定了几个常见现象。@Bean 方法返回的对象和普通 Bean 一样，要经过完整的实例化—属性填充—初始化—销毁注册生命周期，所以它上面的 @Autowired、@PostConstruct、AOP 代理都有效；但 @Bean 方法体本身不是容器回调，方法里 new 出来的辅助对象不受容器管理。@Bean(initMethod="...") 会写入 initMethodNames，在 initializeBean 阶段执行；@Bean(destroyMethod="...") 默认值是 AbstractBeanDefinition.INFER_METHOD，即“推断 close/shutdown”，而不是“没有销毁”。@Bean 返回类型上的 @Scope(proxyMode=...) 会生成代理，这与“Bean 定义上的 @Lazy”不是一回事：前者决定注入到依赖方的是代理，后者决定容器是否延迟创建目标。

full 配置类的增强发生在 postProcessBeanFactory。enhanceConfigurationClasses 遍历 registry 中所有被标记为 full 的 AbstractBeanDefinition，设置 PRESERVE_TARGET_CLASS_ATTRIBUTE=true，调用 ConfigurationClassEnhancer.enhance(configClass, beanClassLoader) 生成 CGLIB 子类并替换 bean class。增强器通过 Enhancer 添加 BeanMethodInterceptor 与 BeanFactoryAwareMethodInterceptor，并实现 EnhancedConfiguration（内部持有 BeanFactory 字段）。拦截意义是：当 full 配置类里的 @Bean 方法 A 调用同一配置类的 @Bean 方法 B 时，BeanMethodInterceptor 会先查容器里是否已有 B 的单例，已有就返回容器实例，没有才执行原方法；因此 a() 内拿到的 B 与容器中的 b 是同一个对象。若增强失败（例如配置类是 final 类、目标方法不能被覆盖等），会抛 BeanDefinitionStoreException("Could not enhance configuration class ... Consider declaring @Configuration(proxyBeanMethods=false) ...")；若类已经实现 EnhancedConfiguration（重复处理器或重复 &lt;context:annotation-config&gt;），则直接返回，日志提示无害。

一个对比例子能说透 full 与 lite：若配置类里有两个 @Bean 方法 a() 与 b()，且 a() 的方法体直接调用 b()，默认的 @Configuration（等价 proxyBeanMethods=true）是 full，a() 内部的 b() 会被 BeanMethodInterceptor 拦截，容器若已有 b 单例就复用它；而写成 @Configuration(proxyBeanMethods = false)，或只标 @Component 的配置类，是 lite，不增强，a() 直接调用 Java 方法 b()，每次 new B()，与容器里的 b 单例不是同一个对象。这就是“lite 配置类内方法互调不能共享单例”的根因，也是 full 配置类要求类/方法不能 final、不能 private 的原因。反过来，如果你希望 @Bean 方法之间保持普通 Java 调用、避免 CGLIB 开销，就应显式使用 proxyBeanMethods=false，并通过参数注入（@Bean A a(B b)）获得容器单例，而不是靠方法互调。

## 六、refresh：容器启动模板与“定义→实例”的边界

前五章讲的是“定义如何产生”，现在看“定义如何被启动流程消费”。下图是端到端主链路：输入是 XML、register、scan 或 @Bean，中间经过 Reader/Scanner/ConfigurationClassPostProcessor 生成或展开定义，再经过 BeanFactoryPostProcessor 与 BeanPostProcessor 注册，最后在 finishBeanFactoryInitialization 中把非懒单例实例化，输出是“可以被 getBean 直接命中的容器”。图中的分叉对应失败、覆盖与跳过条件。

![图 3 · 从 XML/注解/@Bean 到可 getBean 的端到端流程](01-IoC容器与BeanDefinition-figs/fig3-definition-to-bean.png)

AbstractApplicationContext.refresh 是模板方法，6.2 版本在方法外层加了 startupShutdownLock 与 startupShutdownThread，并用 StartupStep 记录启动指标。它的顺序是固定的：prepareRefresh（设置 startupDate、active、日志、验证必要属性）→obtainFreshBeanFactory（子类创建或返回 BeanFactory）→prepareBeanFactory（向 BeanFactory 装配上下文能力）→postProcessBeanFactory（子类扩展）→invokeBeanFactoryPostProcessors（执行所有 BFPP，其中 BDRPP 先执行）→registerBeanPostProcessors（注册后续创建要用的 BPP）→initMessageSource→initApplicationEventMulticaster→onRefresh（子类扩展）→registerListeners→finishBeanFactoryInitialization（冻结配置、预实例化）→finishRefresh（LifecycleProcessor.onRefresh 与 ContextRefreshedEvent）。

```java
public void refresh() throws BeansException, IllegalStateException {
    this.startupShutdownLock.lock();
    try {
        this.startupShutdownThread = Thread.currentThread();
        StartupStep contextRefresh = this.applicationStartup.start("spring.context.refresh");

        prepareRefresh();
        ConfigurableListableBeanFactory beanFactory = obtainFreshBeanFactory();
        prepareBeanFactory(beanFactory);

        try {
            postProcessBeanFactory(beanFactory);
            invokeBeanFactoryPostProcessors(beanFactory);
            registerBeanPostProcessors(beanFactory);

            initMessageSource();
            initApplicationEventMulticaster();
            onRefresh();
            registerListeners();
            finishBeanFactoryInitialization(beanFactory);
            finishRefresh();
        }
        catch (RuntimeException | Error ex) {
            destroyBeans();
            cancelRefresh(ex);
            throw ex;
        }
        // ... 最后发布 ContextRefreshedEvent、结束 StartupStep 并释放锁
    }
    finally {
        this.startupShutdownLock.unlock();
    }
}
```

invokeBeanFactoryPostProcessors 是定义能被注解和 XML 扩展消费的关键。PostProcessorRegistrationDelegate 先把 context 手工 addBeanFactoryPostProcessor 的处理器（“外部处理器”）执行掉，再对 registry 中所有 BeanDefinitionRegistryPostProcessor 按 PriorityOrdered、Ordered、普通三组排序，先调用它们的 postProcessBeanDefinitionRegistry。这一步允许 BDRPP 继续注册新的 BeanDefinition 甚至新的 BDRPP，所以实现上会循环检查新增的 BDRPP，直到不再增长。随后调用这些 BDRPP 的 postProcessBeanFactory，再执行普通 BeanFactoryPostProcessor（同样按 PriorityOrdered→Ordered→普通排序）。ConfigurationClassPostProcessor 之所以必须先于一切普通 BFPP，是因为它要把 @Configuration 展开成 @Bean 定义；如果普通 BFPP 先跑，它可能看不到 @Bean 产出的定义。这个排序不是“约定俗成”，而是框架通过 PriorityOrdered 与分组逻辑硬性保证的。

prepareBeanFactory 是 Context 把自身能力注入内部 BeanFactory 的地方：设置 Bean ClassLoader、StandardBeanExpressionResolver（负责 SpEL #{}）、ResourceEditorRegistrar；添加 ApplicationContextAwareProcessor，由它在 Bean 初始化前回调 EnvironmentAware、EmbeddedValueResolverAware、ResourceLoaderAware、ApplicationEventPublisherAware、MessageSourceAware、ApplicationStartupAware、ApplicationContextAware 等接口；同时用 ignoreDependencyInterface 把这些 Aware 接口标记为“不要按普通类型注入”；把 BeanFactory、ResourceLoader、ApplicationEventPublisher、ApplicationContext 注册为 resolvableDependencies，使它们能被 @Autowired 注入；添加 ApplicationListenerDetector 以发现内部 Bean 中的监听器；若存在 LoadTimeWeaver 则添加对应处理器与临时类加载器；最后把 environment、systemProperties、systemEnvironment、applicationStartup 注册为可注入的默认 Bean。这里要特别区分“Aware 回调由哪个 BPP 处理”：BeanNameAware/BeanClassLoaderAware/BeanFactoryAware 在 initializeBean 的 invokeAwareMethods 里直接处理，其余多数 Aware 依赖 ApplicationContextAwareProcessor。

finishBeanFactoryInitialization 是“定义→实例”的真正边界。它先准备 ConversionService、嵌入值解析器、临时类加载器等（若没有 LoadTimeWeaver 则设置临时类加载器为 null），然后调用 beanFactory.freezeConfiguration()，冻结已注册的 BeanDefinition 名称列表并清理元数据缓存，最后调用 preInstantiateSingletons()。preInstantiateSingletons 遍历 beanDefinitionNames，对每个 !isAbstract &amp;&amp; isSingleton 的 Bean 调 getBean(beanName)（跳过 lazy 由 getBean 内部的 isLazyInit 决定），对 `@Bean(bootstrap=BACKGROUND)` 的 6.2 新路径可能提交到 bootstrap executor；最后触发 SmartInitializingSingleton。freezeConfiguration 之后，定义名列表不再变化，这也是“refresh 之后手工注册定义”需要格外小心的原因：你可以改 map，但依赖列表、类型缓存、已经冻结的名称视图不会自动跟上。

启动失败时的回滚边界也要明确。refresh 的 catch 块只做两件事：destroyBeans() 销毁这次已创建的单例与 DisposableBean，cancelRefresh(ex) 把 active 置 false 并清理缓存、发布 ContextClosedEvent 等；然后重抛。这个回滚**不会**撤销已经生效的 registerBeanDefinition 对 map 的修改，也不会恢复被覆盖的旧定义。因此 refresh 失败的上下文不能复用，只能丢弃并重新构造。同理，close() 走 doClose：发布 ContextClosedEvent、LifecycleProcessor.onClose、销毁 Bean、关闭 BeanFactory、onClose；默认情况下 JVM 退出不会自动调用 close()，需要注册 registerShutdownHook()（Spring Boot 会自动注册），这点在排查“应用退出时连接池没关”时非常关键。

最后用一张阶段表把“注册/扫描—refresh—refresh 后”的时点钉死：

| 时点 | 代码动作 | 定义状态 | 实例状态 |
|---|---|---|---|
| refresh 前 | register/scan、XML Reader 加载 | 原始定义已写入，未展开 @Bean/@Import | 无业务单例 |
| refresh 中（BDRPP） | ConfigurationClassPostProcessor 解析配置 | @Bean 等定义被注册/覆盖 | 仅基础设施定义 |
| refresh 中（BFPP） | 占位符、属性覆盖等处理定义 | 定义可被修改 | 尚未实例化 |
| refresh 中（BPP） | registerBeanPostProcessors | 定义基本稳定 | 注册后处理器，业务 Bean 尚未创建 |
| refresh 中（finish） | 冻结、preInstantiateSingletons | 名称冻结 | 非懒单例被创建 |
| refresh 后 | 手工 registerBeanDefinition | 可写 map，但不会重跑 BFPP | 需要显式 getBean 才会创建 |

在 refresh 前通过 getBeanDefinition 看到的只是原始定义；只有在 refresh 的 BDRPP 阶段之后，@Bean 方法、@Import 的类、@ComponentScan 扫到的组件才展开完毕。refresh 完成后手工注册同名定义不会触发 ConfigurationClassPostProcessor 重新解析，也不会重新执行 BFPP；它只会受覆盖开关约束并可能触发 resetBeanDefinition，业务上通常只应在测试或动态插件场景谨慎使用。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **容器接口/实现**：BeanFactory 提供 getBean(name/requiredType/args)、containsBean、isSingleton、isPrototype、isTypeMatch、getType、getAliases、getBeanProvider，FACTORY_BEAN_PREFIX="&amp;"；ApplicationContext 继承 EnvironmentCapable、ListableBeanFactory、HierarchicalBeanFactory、MessageSource、ApplicationEventPublisher、ResourcePatternResolver，额外提供 getId/getApplicationName/getDisplayName/getStartupDate/getParent/getAutowireCapableBeanFactory；DefaultListableBeanFactory 继承 AbstractAutowireCapableBeanFactory，实现 ConfigurableListableBeanFactory、BeanDefinitionRegistry、Serializable；beanDefinitionMap 是 ConcurrentHashMap(256)，beanDefinitionNames 是 ArrayList(256)，allowBeanDefinitionOverriding 默认 null，isAllowBeanDefinitionOverriding() 返回 true，allowEagerClassLoading=true；preInstantiateSingletons 预实例化非 abstract singleton（含 backgroundInit 的异步路径），最后触发 SmartInitializingSingleton.afterSingletonsInstantiated()。
- **BeanDefinition 默认值**：scope=""（等价 singleton，合并时补 singleton）、abstract=false、lazyInit=null、autowireMode=AUTOWIRE_NO、autowireCandidate=true、defaultCandidate=true、primary=false、fallback=false、backgroundInit=false、dependsOn=null、factoryBeanName=null、factoryMethodName=null、constructorArgumentValues=null、propertyValues=null、initMethodNames/destroyMethodNames=null、enforceInitMethod/enforceDestroyMethod=true、role=ROLE_APPLICATION(0)、nonPublicAccessAllowed=true、lenientConstructorResolution=true、synthetic=false、qualifiers 为空 LinkedHashMap；ROLE_SUPPORT=1、ROLE_INFRASTRUCTURE=2；isSingleton 对空 scope 与 singleton 都返回 true，isPrototype 只认 prototype。
- **注册/合并**：registerBeanDefinition 先 validate()，同名定义受 isBeanDefinitionOverridable 控制；覆盖或已有单例会 resetBeanDefinition，清 merged 缓存、销毁 singleton、移除 primary、通知 MergedBeanDefinitionPostProcessor 并递归重置子定义；beanDefinitionNames 在创建开始后通过同步复制替换；getMergedBeanDefinition 无 parent 时复制为 Root，有 parent 时递归父后 new RootBeanDefinition(pbd) + overrideFrom(bd)，空 scope 补 singleton，内部 Bean 继承外层非 singleton scope；mergedBeanDefinitions 是合并缓存，覆盖/移除/清缓存会让它失效。
- **XML 注册**：XmlBeanDefinitionReader 用 DefaultDocumentLoader 得到 DOM，再经 DefaultBeanDefinitionDocumentReader 注册；parseBeanDefinitions 判断默认命名空间，默认元素为 import/alias/bean/nested beans，其它元素由 NamespaceHandler/BeanDefinitionParser 处理；&lt;bean&gt; 由 BeanDefinitionParserDelegate.parseBeanDefinitionElement 解析为 GenericBeanDefinition，属性涵盖 class/parent/scope/abstract/lazy-init/autowire/depends-on/autowire-candidate/primary/init-method/destroy-method/factory-method/factory-bean，子元素涵盖 property/constructor-arg/qualifier/lookup-method/replaced-method/meta；id 为主名，name 多值变别名，无 id 时取第一个 name；注册先主名后别名；&lt;import&gt; 递归加载，&lt;alias&gt; 调 registerAlias。
- **注解注册**：AnnotationConfigApplicationContext 持有 reader/scanner；无参构造需要手动 register/scan + refresh；(Class...)/(String...) 构造自动完成并刷新；AnnotatedBeanDefinitionReader 构造会注册 ConfigurationClassPostProcessor、AutowiredAnnotationBeanPostProcessor、可选的 CommonAnnotationBeanPostProcessor/PersistenceAnnotationBeanPostProcessor、EventListenerMethodProcessor、DefaultEventListenerFactory；doRegisterBean 的顺序是 AnnotatedGenericBeanDefinition→ConditionEvaluator→CANDIDATE_ATTRIBUTE→supplier→@Scope→beanName→processCommonDefinitionAnnotations→qualifiers/customizers→applyScopedProxyMode→registerBeanDefinition。
- **组件扫描与 Bean 名**：ClassPathBeanDefinitionScanner.doScan 对每个包 findCandidateComponents，再解析 scope、生成 Bean 名、postProcessBeanDefinition、processCommonDefinitionAnnotations、checkCandidate、必要时 applyScopedProxyMode、registerBeanDefinition；默认 include filters 是 @Component 元注解 filter，并在存在时加入 Jakarta/Javax ManagedBean、Named；候选必须 independent（顶层/static 嵌套）；存在 `META-INF/spring.components` 时优先使用索引；AnnotationBeanNameGenerator 优先显式注解值，否则短类名首字母小写，前两个字母都大写则保持原样；@Bean 默认方法名，name/value 多值时第一个为主名；@Component 与 @Named 同时给出名字时 Spring 组件注解优先。
- **@Configuration/@Bean**：ConfigurationClassUtils 将 @Configuration(proxyBeanMethods=true) 判为 full；proxyBeanMethods=false、CANDIDATE_ATTRIBUTE、@Component/@ComponentScan/@Import/@ImportResource/@Bean 判为 lite；ConfigurationClassPostProcessor 是 BDRPP+PriorityOrdered，每个 registry/factory 只处理一次；processConfigBeanDefinitions 循环 parse→validate→load→检查新增候选；ConfigurationClassParser 处理 @PropertySource、@ComponentScan、@Import（配置类/ImportSelector/ImportBeanDefinitionRegistrar/DeferredImportSelector）、@ImportResource、@Bean、成员类、默认方法，6.2 在没有实例 @Bean 方法时把 full 降为 lite；ConfigurationClassBeanDefinitionReader 处理 @Bean 条件、名字/别名、覆盖规则、静态/实例工厂方法、autowireMode=AUTOWIRE_CONSTRUCTOR、autowireCandidate/defaultCandidate/bootstrap/initMethod/destroyMethod、@Scope 代理；@Bean 方法生成 ConfigurationClassBeanDefinition（RootBeanDefinition 子类）；ConfigurationClassEnhancer 用 CGLIB 增强 full 类，BeanMethodInterceptor 拦截方法互调，失败提示改用 proxyBeanMethods=false。
- **refresh**：AbstractApplicationContext.refresh 顺序为 prepareRefresh→obtainFreshBeanFactory→prepareBeanFactory→postProcessBeanFactory→invokeBeanFactoryPostProcessors→registerBeanPostProcessors→initMessageSource→initApplicationEventMulticaster→onRefresh→registerListeners→finishBeanFactoryInitialization→finishRefresh；BDRPP 先于普通 BFPP，BDRPP 内部按 PriorityOrdered→Ordered→其余循环；prepareBeanFactory 注册 ApplicationContextAwareProcessor、忽略 Aware 接口的普通注入、注册 resolvableDependencies、ApplicationListenerDetector、environment beans；finishBeanFactoryInitialization 准备转换服务、冻结配置、preInstantiateSingletons；失败 destroyBeans+cancelRefresh；close 走 doClose（事件、LifecycleProcessor、销毁 Bean、关闭 BeanFactory）。

### 7.2 排障清单

- **BeanDefinition 注册了但 getBean 找不到或抛 NoSuchBeanDefinitionException**：先确认 registerBeanDefinition 的 registry 与 getBean 的 BeanFactory 是同一个，父子容器可能只在父容器有定义；containsBeanDefinition 只查当前定义表，而 getBean 会委托 parent。确认 @Conditional/@Profile 是否在 ConditionEvaluator 阶段跳过了整个类或 @Bean；确认 @Bean 名字是否被 isOverriddenByExistingDefinition 跳过或改名；确认扫描包是否包含该类、类是否为 independent、是否匹配 filter。还要看是不是在 refresh 之后才手工注册定义或添加 BFPP，这类操作不会触发 ConfigurationClassPostProcessor 重新解析。
- **同名覆盖、BeanDefinitionOverrideException 或旧单例残留**：默认 allowBeanDefinitionOverriding=true，Spring Boot 默认关闭；覆盖前要检查 isBeanDefinitionOverridable 的来源与 role，@Bean 方法名与配置类 Bean 名相同会抛专门的冲突异常。覆盖会调用 resetBeanDefinition，清缓存并销毁旧 singleton，但业务代码持有的旧引用不会被替换；若旧对象已被注入其他 Bean，可能出现“容器内外不一致”。Spring 6.2 对同一配置类里的重载 @Bean 方法会标记为非唯一工厂方法，不能靠重载来选择实现。&lt;context:component-scan&gt; 与 @ComponentScan 重复扫描同名类时，先看 checkCandidate/ConflictingBeanDefinitionException。
- **@Configuration/@Bean 不生效、被当普通方法或重复执行**：先确认配置类是否成为候选（checkConfigurationClassCandidate）；用 new 手动创建配置类不会经过容器，@Bean 不会注册。full 模式依赖 CGLIB，类/方法不能是 final/private，增强失败会看到 Could not enhance configuration class；proxyBeanMethods=false 是 lite，方法互调不经过容器，需要单例应改为 full 或通过参数注入。@Bean 方法返回 BeanDefinition/BeanFactoryPostProcessor/BeanPostProcessor 时属于早初始化对象，写法要特别小心（常需 static 方法避免配置类提前实例化）；@Bean(destroyMethod) 默认是推断 close/shutdown，不是显式关闭。若 refresh 后手工调用了 @Bean 方法，拿到的是新对象，不是容器管理的 Bean。
- **refresh 启动/关闭顺序错**：手工 new AnnotationConfigApplicationContext() 后只 register 不 refresh，定义未展开、Bean 未实例化；GenericApplicationContext 的 refresh 只能执行一次，重复调用抛 IllegalStateException；ClassPathXmlApplicationContext 构造默认 refresh=true，传 false 时需手动 refresh。refresh 失败会销毁已创建单例并取消 active，但不会回滚定义表，因此上下文应丢弃；register/scan 后再改 allowBeanDefinitionOverriding、allowCircularReferences、setEnvironment 等必须在 refresh 前；refresh 之后添加 BDRPP/BFPP 不生效；registerBeanDefinition 在冻结之后修改可能破坏类型缓存。close() 是否执行要看是否注册 shutdown hook。
- **XML/命名空间解析异常**：XmlBeanDefinitionStoreException/BeanDefinitionStoreException 先看 line number 与 resource；未知自定义元素通常是缺少对应 NamespaceHandler；&lt;import&gt; 相对路径基于当前资源，找不到会包成 BeanDefinitionStoreException；XML 中 class 找不到在已有 ClassLoader 时会转成 ClassNotFoundException 的包装；parent 找不到会在合并时抛 Could not resolve parent bean definition；scope 拼写错误不会在注册时报，要到创建时抛 No scope registered for scope name；abstract=true 的定义被 getBean 时抛 BeanIsAbstractException。
- **条件、扫描与命名坑**：@Conditional 在配置类解析阶段与 @Bean 注册阶段都会评估，自定义 ConfigurationCondition 要选对 phase；@Profile 由 ConditionEvaluator 读取环境 profiles；@ComponentScan 的 basePackages 相对配置类所在包，filter 顺序是 include 判定在前、exclude 在后；默认不扫描接口与注解类型本身，只扫独立类；@Bean 方法名与配置类名冲突会抛异常；@Bean 返回接口类型时按声明类型匹配，多实现要靠 @Primary/@Qualifier（SP3）。
- **类型、合并与缓存**：getMergedBeanDefinition 的缓存会被覆盖/移除/clearMetadataCache/freezeConfiguration 影响；freezeConfiguration 后 getBeanDefinitionNames 返回冻结视图；RootBeanDefinition 的 targetType/factoryMethodReturnType/factoryMethodToIntrospect 是解析缓存，工厂方法改动后可能表现异常；isSingleton 在合并前后可能因为空 scope 与内部 Bean 继承规则而变化；自定义 Scope 必须注册到 ConfigurableBeanFactory.registerScope，否则创建时报 No scope registered；role 影响 @Bean 覆盖与基础设施判定。
- **与后续篇边界**：BeanDefinition 里的构造参数、属性值、方法覆盖、init/destroy 只是元数据；属性填充、@Autowired、AOP 代理、BPP、循环依赖分别在 SP2–SP6；@Bean 工厂方法的调用与参数注入在 SP2；@Value/占位符的解析由 BFPP（如 PropertySourcesPlaceholderConfigurer）或注入解析阶段完成，别把 @Configuration 解析与 @Value 解析混为一谈。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| BeanFactory 与 ApplicationContext、DefaultListableBeanFactory 的关系？ | BeanFactory 是最小 IoC 契约（getBean/containsBean/isSingleton/isTypeMatch/getType/getAliases/& FactoryBean）；ApplicationContext 继承 ListableBeanFactory/HierarchicalBeanFactory 及 EnvironmentCapable/MessageSource/ApplicationEventPublisher/ResourcePatternResolver，并持有内部 BeanFactory；DefaultListableBeanFactory 继承 AbstractAutowireCapableBeanFactory，实现 ConfigurableListableBeanFactory、BeanDefinitionRegistry、Serializable，是定义注册/查询/合并/预实例化核心；AnnotationConfigApplicationContext 内部创建它，并创建 Reader/Scanner。 |
| BeanDefinition 是什么？有哪些实现与默认值？ | 是 Bean 的元数据而非实例：class/scope/abstract/lazy/autowire/dependsOn/autowireCandidate/defaultCandidate/primary/fallback/factoryBeanName/factoryMethodName/构造参数/属性值/init/destroy/role/description/qualifiers/attributes/resolvableType/source/resource；AbstractBeanDefinition 默认 scope 空（合并成 singleton）、abstract=false、lazyInit=null、autowireMode=AUTOWIRE_NO、autowireCandidate=true、defaultCandidate=true、primary/fallback=false、backgroundInit=false、role=ROLE_APPLICATION、enforceInitMethod/enforceDestroyMethod=true；实现有 GenericBeanDefinition（XML/声明式，parentName 可改）、RootBeanDefinition（合并视图/@Bean/supplier，带类型与工厂方法缓存）、ChildBeanDefinition（旧式父子）、AnnotatedGenericBeanDefinition（register）、ScannedGenericBeanDefinition（scan）、ConfigurationClassBeanDefinition（@Bean，Root+Annotated）；BeanDefinitionHolder 存 definition/name/aliases。 |
| XML 如何变成 BeanDefinition？ | XmlBeanDefinitionReader.doLoadBeanDefinitions→DOM→DefaultBeanDefinitionDocumentReader.registerBeanDefinitions→parseBeanDefinitions 区分默认/自定义命名空间；默认处理 import/alias/bean/nested beans；processBeanDefinition→BeanDefinitionParserDelegate.parseBeanDefinitionElement→BeanDefinitionReaderUtils.createBeanDefinition 生成 GenericBeanDefinition→parseBeanDefinitionAttributes、constructor-arg/property/qualifier/lookup-method/replaced-method/meta→Holder→先主名后 aliases 注册；id/name 规则（无 id 取第一个 name；name 多值变别名；都空则生成）；&lt;import&gt; 递归，&lt;alias&gt; 调 registerAlias。 |
| 注解/扫描/@Bean 如何注册？ | Context 持有 AnnotatedBeanDefinitionReader+ClassPathBeanDefinitionScanner；Reader 构造注册所有注解处理器；doRegisterBean 按“AnnotatedGenericBeanDefinition→ConditionEvaluator→CANDIDATE_ATTRIBUTE→supplier→@Scope→beanName→processCommonDefinitionAnnotations→qualifiers/customizers→ScopedProxyMode→register”执行；Scanner doScan 按“findCandidateComponents（默认 @Component 元注解 + ManagedBean/Named）→scope/beanName/postProcess/processCommon/checkCandidate/proxy/register”执行；AnnotationBeanNameGenerator 优先显式注解值，否则短类名首字母小写；@Bean 默认方法名、name/value 多值，配置类本身也是 Bean。 |
| @Configuration/@Bean 的二次处理？ | ConfigurationClassUtils 判断 full（@Configuration(proxyBeanMethods=true) 默认）或 lite（false/CANDIDATE_ATTRIBUTE/@Component/@ComponentScan/@Import/@ImportResource/@Bean）；ConfigurationClassPostProcessor 是 BDRPP+PriorityOrdered，在 refresh 的 BDRPP 阶段循环解析候选、@PropertySource/@ComponentScan/@Import/@ImportResource/@Bean、成员类/默认方法，6.2 无实例 @Bean 时 full→lite；ConfigurationClassBeanDefinitionReader 将 @Bean 方法变成 ConfigurationClassBeanDefinition，配置条件、名称/别名、覆盖规则、静态/实例工厂、属性、@Scope 与代理；enhanceConfigurationClasses 用 ConfigurationClassEnhancer 的 CGLIB 子类拦截 full 类的 @Bean 方法互调，失败提示 proxyBeanMethods=false；postProcessBeanFactory 还注册 ImportAwareBeanPostProcessor。 |
| refresh 的顺序与定义/实例边界？ | refresh：prepareRefresh→obtainFreshBeanFactory→prepareBeanFactory→postProcessBeanFactory→invokeBeanFactoryPostProcessors→registerBeanPostProcessors→initMessageSource→initApplicationEventMulticaster→onRefresh→registerListeners→finishBeanFactoryInitialization→finishRefresh；BDRPP 先于普通 BFPP，内部按 PriorityOrdered→Ordered→其余循环；registerBeanPostProcessors 在实例化前注册 BPP；finishBeanFactoryInitialization 准备转换服务→冻结配置→preInstantiateSingletons（真正创建非懒单例）；finishRefresh 调 LifecycleProcessor.onRefresh 并发布事件；失败 destroyBeans+cancelRefresh。 |
| 覆盖/合并/常见异常？ | allowBeanDefinitionOverriding 默认 true（Boot 默认 false）；覆盖调用 resetBeanDefinition 清 merged 缓存、destroySingleton、通知 MergedBeanDefinitionPostProcessor、递归重置子定义；合并无 parent 复制 Root，有 parent 递归父后 new RootBeanDefinition(pbd) + overrideFrom(bd)，空 scope 补 singleton，内部 Bean 继承外层非 singleton scope，缓存在 mergedBeanDefinitions；NoSuchBeanDefinitionException 查父容器/条件/是否 refresh 后注册；Could not enhance configuration class 检查 final/private 与 proxyBeanMethods；BeanDefinitionStoreException 来自 XML/定义注册；BeanDefinitionOverrideException 看覆盖开关/role/重载；BeanIsAbstractException 表示尝试实例化 abstract 定义；No scope registered 表示自定义 scope 未注册。别把 refresh 后的手工注册当成会重新执行 BFPP。 |

## 八、写在最后

SP1 的主线是“**定义先于实例**”。BeanFactory 定义 IoC 契约，ApplicationContext 增加容器级能力并持有内部 DefaultListableBeanFactory，DefaultListableBeanFactory 用定义表、合并缓存、单例缓存三层结构管理 Bean 生命周期。XML 用 XmlBeanDefinitionReader→DefaultBeanDefinitionDocumentReader→BeanDefinitionParserDelegate 生成 GenericBeanDefinition；注解用 AnnotatedBeanDefinitionReader/ClassPathBeanDefinitionScanner 生成 AnnotatedGenericBeanDefinition/ScannedGenericBeanDefinition；ConfigurationClassPostProcessor 再通过 ConfigurationClassParser 与 ConfigurationClassBeanDefinitionReader 把 @Bean 变成 ConfigurationClassBeanDefinition，full 配置类最终由 ConfigurationClassEnhancer 增强。`AbstractBeanFactory.getMergedBeanDefinition` 完成父子合并与默认 scope，DefaultListableBeanFactory.registerBeanDefinition 完成校验、覆盖与缓存失效，AbstractApplicationContext.refresh 把“定义加载（BDRPP）→后处理器注册→预实例化”（SP2）串成一条启动模板。读完全篇，应能在看到任意一个 Bean 时，明确说出它此刻处于“只有定义”“已合并”“已实例化”“已销毁注册”四层中的哪一层，以及下一步由哪个方法推进。

下一篇 SP2 从 BeanDefinition 进入**Bean 的完整生命周期**：resolveBeanClass、createBeanInstance（supplier/工厂方法/构造器）、populateBean（属性填充与注入）、initializeBean（Aware/BeanPostProcessor/afterPropertiesSet/init-method）、销毁 DisposableBeanAdapter，重点解释“@Bean 方法到底怎么被调用”“BeanPostProcessor 为什么在实例化前后各跑一次”“destroyMethod 的 inferred 模式如何推断 close/shutdown”，以及 FactoryBean 本体与产品的分离。

> **本文校验**：Spring Framework 6.2.19（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 BeanFactory、ApplicationContext、DefaultListableBeanFactory、AbstractBeanFactory、BeanDefinition、AbstractBeanDefinition、GenericBeanDefinition、RootBeanDefinition、ChildBeanDefinition、AnnotatedGenericBeanDefinition、BeanDefinitionHolder、BeanDefinitionReaderUtils、BeanDefinitionParserDelegate、XmlBeanDefinitionReader、DefaultBeanDefinitionDocumentReader、AnnotationConfigApplicationContext、AnnotatedBeanDefinitionReader、AnnotationConfigUtils、ClassPathBeanDefinitionScanner、ClassPathScanningCandidateComponentProvider、AnnotationBeanNameGenerator、ConfigurationClassPostProcessor、ConfigurationClassParser、ConfigurationClassBeanDefinitionReader、ConfigurationClassEnhancer、ConfigurationClassUtils、AbstractApplicationContext、PostProcessorRegistrationDelegate 等；默认值与细节以 6.2.19 源码为准。
