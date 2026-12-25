# MyBatis 源码深挖 ①/6 · Mapper 接口为什么能调用 SQL：MapperProxy、MapperRegistry 与 MapperMethod

**先把 MyBatis 3.5.20 的结论摆在前面：** ① **Mapper 接口背后没有实现类，也没有生成 Mapper 实现的字节码**。SqlSession.getMapper(type) 进 Configuration.getMapper → MapperRegistry.getMapper，在 knownMappers（Class→MapperProxyFactory）里找到 MapperProxyFactory，由 newInstance(sqlSession) 创建 MapperProxy，再用 JDK 动态代理 Proxy.newProxyInstance(interface.getClassLoader(), new Class&#91;&#93;{interface}, mapperProxy) 返回代理对象；MapperProxy 实现 InvocationHandler（并 Serializable），持有当前 SqlSession、mapperInterface 和工厂共享的 ConcurrentHashMap&lt;Method,MapperMethodInvoker&gt; methodCache。② **注册（把接口纳入 knownMappers）与绑定（把方法绑定到 MappedStatement）是两件事**：MapperRegistry.addMapper 先检查 type.isInterface()、去重（Type ... is already known to the MapperRegistry），knownMappers.put(type,new MapperProxyFactory&lt;&gt;(type)) **先于** MapperAnnotationBuilder.parse()，解析失败会 remove 回滚；MapperAnnotationBuilder.parse 先 loadXmlResource()（自动找同名 FooMapper.xml，用 resourceLoaded("namespace:"+type) 防重复），再 parseCache/parseCacheRef，遍历 type.getMethods()（跳过 bridge 与 default 方法），对带 @Select/@SelectProvider 且没有 @ResultMap 的方法先 parseResultMap，再把 @Insert/@Update/@Delete/@Select/@&#42;Provider 用 parseStatement 变成 MappedStatement（statement id 是 **type.getName()+"."+method.getName()**），最后 parsePendingMethods(false) 解析延迟依赖；XML 侧 XMLMapperBuilder.parse 解析完后 bindMapperForNamespace，若 namespace 对应类存在且未注册则 configuration.addMapper(boundType) 并打 namespace: 资源标记，双向避免重复加载。③ **调用时按方法类型分流**：MapperProxy.invoke 对 Object.class 声明的方法（toString/hashCode/equals 等）直接 method.invoke(this,args)；普通接口方法 cachedInvoker(method) 首次构造 MapperMethod 并包成 PlainMethodInvoker（之后缓存，工厂级共享），通过 MapperMethod.execute(sqlSession,args) 执行；**Java 8+ 的接口 default 方法**不是 SQL 方法，MapperProxy 用 MethodHandle/MethodHandles.Lookup 调用（Java 9+ privateLookupIn，Java 8 反射 Lookup(Class,int)）；MapperProxy 还会用 ExceptionUtil.unwrapThrowable 剥掉动态代理的包装异常。④ **MapperMethod 是方法描述器，不执行 SQL**：SqlCommand 解析 statementId=mapperInterface.getName()+"."+methodName，查 Configuration.hasStatement/getMappedStatement；找不到时若方法无 @Flush 抛 BindingException("Invalid bound statement (not found): ...")，若 mapperInterface != method.getDeclaringClass() 就递归父接口继续找；MethodSignature 用 TypeParameterResolver.resolveReturnType 得到真实返回类型，计算出 returnsMany（集合/数组）、returnsMap（@MapKey）、returnsCursor（Cursor）、returnsOptional（Optional）、returnsVoid，并定位最多一个 RowBounds/ResultHandler 特殊参数，使用 ParamNameResolver 把 args 转 SQL 参数；execute 按 command.getType() 分派：INSERT/UPDATE/DELETE 取 rowCount 后由 rowCountResult 转成 void/int/long/boolean 或抛 BindingException；SELECT 根据签名走 ResultHandler（void+ResultHandler）、selectList（many）、selectMap（@MapKey）、selectCursor（Cursor）、selectOne（其他，含 Optional 包装）；FLUSH 调 sqlSession.flushStatements()；最后统一检查“返回类型是 primitive 但 result 为 null 就抛 Mapper method ... attempted to return null from a method with a primitive return type”。⑤ **参数名与参数 Map 是另一个高频坑**：ParamNameResolver 构造时跳过 RowBounds/ResultHandler 特殊参数；每个参数优先取 @Param.value()；没有 @Param 且 useActualParamName=true（Configuration 默认 true）时用编译期带 -parameters 的真实参数名（Java 8+ 反射 Parameter.getName()），否则用参数序号 "0"/"1"/...；如果**没有 @Param 且只有一个非特殊参数**，getNamedParams 直接把该参数原样返回（不再包 Map；若它是 Collection/数组，会用 wrapToMapIfCollection 包装成 ParamMap，提供 collection/list/array 以及真实参数名键）；多参数或有 @Param 时返回 ParamMap，同时写入 param1/param2/...（不覆盖用户 @Param 名）；ParamMap.get 对不存在的 key 直接抛 BindingException("Parameter 'x' not found. Available parameters are ...")，所以 #{name} 写错时是明确异常而不是 null。⑥ **注解与 XML 是同一张 MappedStatement 表的两个入口**：MapperAnnotationBuilder.parseStatement 通过 assistant.addMappedStatement(mappedStatementId,...) 写入 Configuration.mappedStatements（StrictMap，重复 key 直接 IllegalArgumentException("... already contains key ...")）；@Mapper 本身只是标记注解（主要供 MyBatis-Spring 扫描），核心 Configuration.addMapper 只要求是接口，并不检查 @Mapper；Configuration.addMappers(packageName) 用 ResolverUtil 扫描包内实现 superType（默认 Object.class）的类，再逐个 addMapper；MapperFactoryBean、MapperScannerConfigurer、@MapperScan 都在 mybatis-spring（不在 mybatis-3 仓库），它们最终仍然通过 SqlSessionTemplate.getMapper(...) → Configuration.getMapper 进入本仓库的 MapperRegistry。**先纠正七个误区**：① “Mapper 一定有实现类/由 MyBatis 生成实现类字节码”——没有，JDK 动态代理 MapperProxy；② “加 @Mapper 就会注册到核心 MapperRegistry”——不会，@Mapper 是 Spring 侧扫描标记；核心要 Configuration.addMapper/addMappers 或 XML namespace 绑定，否则 getMapper 时报 Type ... is not known to the MapperRegistry；③ “Mapper 方法可以重载（同名不同参数）”——statement id 不带参数类型，两条同名方法会写同一个 mapperInterface.methodName，第二个 MappedStatement 触发 StrictMap 重复 key 异常（且 MapperMethod 也无法区分），Mapper 方法名必须唯一；④ “XML 的 #{a} 参数名可以随便写/多参数不用 @Param”——多参数默认只有 param1/param2（若 useActualParamName 且编译带 -parameters 才有真实参数名），推荐用 @Param；ParamMap.get 对未知 key 直接抛 BindingException；单参且无 @Param 时参数对象原样传递，不能写 #{id} 去取一个基本类型或简单对象里的不存在属性；⑤ “接口 default 方法也会被解析成 SQL”——MapperAnnotationBuilder.canHaveStatement 排除 default 和 bridge 方法；MapperProxy 用 MethodHandle 调用 default 方法，业务逻辑仍可调用抽象 Mapper 方法；⑥ “MapperMethod 只是转发，返回值不处理”——它做了 selectOne/selectList/selectMap/selectCursor/ResultHandler/Optional、rowCount→int/long/boolean/void、数组/集合转换、primitive null 检查和 @Flush；⑦ “Mapper 代理可以静态缓存跨 SqlSession/线程使用”——MapperProxy 持有创建时的那个 SqlSession，DefaultSqlSession 非线程安全；MapperProxyFactory.methodCache 可以跨代理共享（存的是方法元数据），但代理对象本身绑定单次 session，应在请求/事务内获取（Spring 用 SqlSessionTemplate 的线程绑定）。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MyBatis 子系列 6 篇（核心 5 + 扩展 1），本文第 1 篇（核心）：Mapper 接口为什么能调用 SQL。源码锁定 **MyBatis 3.5.20**（tag mybatis-3.5.20，tag 对象 371741f3cbdb15c17d1c460e973b6d43d3aa837b，peeled commit 2b294fac36063924d29b79f3400264bcaa0771e0，tag date 2026-12-11 UTC）。M1 Mapper 代理/注册；M2 SqlSession/Executor；M3 StatementHandler 参数/结果映射（扩展）；M4 一级/二级缓存；M5 插件/拦截器链；M6 动态 SQL。
>
> **先纠正七个误区**：① Mapper 接口无实现类，靠 JDK Proxy + MapperProxy；② @Mapper 不是 MyBatis 核心注册入口，核心是 Configuration.addMapper/addMappers 或 XML namespace 绑定，否则 getMapper 报 Type ... is not known to the MapperRegistry；③ Mapper 方法不能重载，statement id=接口全名.方法名 不含参数类型，同名会触发 MappedStatement/StrictMap 重复 key；④ 多参数不写 @Param 默认只有 param1/param2（除非真实参数名可用）；ParamMap 查不到 key 直接抛 BindingException；单参无 @Param 原样传递；⑤ default 方法不解析为 SQL 语句，MapperProxy 用 MethodHandle 调用；⑥ MapperMethod.execute 处理 SELECT 的 many/map/cursor/optional/ResultHandler、DML 的 rowCount 转换、primitive null 检查与 @Flush；⑦ MapperProxy 绑定单个 SqlSession（非线程安全），工厂 methodCache 是方法元数据缓存可共享，代理本身不可跨 session/线程复用；MapperFactoryBean/@MapperScan 属于 mybatis-spring，不是本仓库。

---

## 一、无实现类的秘密：从 getMapper 到 JDK Proxy

DefaultSqlSession.getMapper 只是 configuration.getMapper(type,this)，Configuration 再委托 MapperRegistry.getMapper；MapperRegistry 的 knownMappers 始终保存 Class→MapperProxyFactory。未知类型抛 BindingException("Type ... is not known to the MapperRegistry.")；已知则 factory.newInstance(sqlSession) 创建代理。

MapperProxyFactory 保存 mapperInterface 与方法缓存 methodCache（ConcurrentHashMap&lt;Method,MapperMethodInvoker&gt;），newInstance 调用 Proxy.newProxyInstance(mapperInterface.getClassLoader(), new Class&#91;&#93;{mapperInterface}, mapperProxy)。注意 MapperProxyFactory 本身是配置期注册的工厂，MapperProxy 才是每次 getMapper 生成的代理 handler，它持有本次的 SqlSession。

需要强调 JDK 动态代理的边界：Proxy.newProxyInstance 只能代理**接口**，不能代理类/private 方法/static 方法；MapperProxyFactory 用 mapperInterface.getClassLoader() 加载代理类，桥接/默认方法/Object 方法由 MapperProxy 分别处理；代理类本身由 JDK 在运行时生成，但生成的是**代理类**，不是业务 Mapper 的实现类，也不含 SQL 逻辑。MapperProxy 实现 Serializable 只说明 handler 可被 Java 序列化，不代表代理对象能跨 SqlSession 或跨线程使用；MapperProxyFactory.methodCache 在工厂实例中共享，存的是 Method→MapperMethodInvoker（SQL 元数据），不是查询结果；不同 SqlSession 通过同一个工厂创建不同 MapperProxy，因此“方法解析只做一次、执行每次带当前 session”是 3.5.20 的结构。MapperProxy.invoke 捕获 Throwable 后用 ExceptionUtil.unwrapThrowable，把 InvocationTargetException/UndeclaredThrowableException 等动态代理包装剥掉，让调用方看到 MyBatis/BindingException 的真实异常；cachedInvoker 使用 MapUtil.computeIfAbsent，并发首次调用时只有一个线程构造 MapperMethod（构造失败会从 map 中移除后重试），工厂级缓存让同一 Mapper 的多个 session 共享解析结果。

因此“Mapper 接口能执行 SQL”不是继承/实现关系，而是 JDK 动态代理把接口方法调用转给 MapperProxy.invoke，再经 MapperMethod.execute 调 SqlSession；代理对象不保存 SQL，也不缓存查询结果（缓存 M4 讲），只缓存方法描述器。

从启动链路看，SqlSessionFactoryBuilder 解析 `mybatis-config.xml` 的 XMLConfigBuilder 构建 Configuration；&lt;mappers&gt; 的 &lt;mapper resource/class/url&gt; 把 XML 交给 XMLMapperBuilder 或把接口交给 Configuration.addMapper，&lt;package&gt; 调用 Configuration.addMappers；MapperRegistry 是 Configuration 的字段（构造时 new MapperRegistry(this)），每个 Configuration 都有独立的 knownMappers 与 MapperProxyFactory 方法缓存；openSession() 返回的 DefaultSqlSession 复用同一个 Configuration，getMapper 时才创建本次 MapperProxy；因此 Mapper XML/接口重新注册后必须重建 SqlSessionFactory（Configuration 的 knownMappers/mappedStatements 不会自动热更新）。SqlSessionFactory 还持有 Environment、事务工厂、插件链（M5）等，M2 会展开；M1 只需记住：接口代理的“无实现类”来自 JDK Proxy，而代理行为所需的“SQL 元数据”来自 Configuration 中已解析的 MappedStatement。

## 二、注册：MapperRegistry、MapperAnnotationBuilder 与 XML

MapperRegistry.addMapper 只接受接口：重复注册抛 Type ... is already known to the MapperRegistry.；它先把 MapperProxyFactory 放进 knownMappers，再 new MapperAnnotationBuilder(config,type).parse()，因为注解解析期间可能遇到 XML、@ResultMap、@One/@Many 等需要回查 mapper；解析失败在 finally 中 knownMappers.remove(type)，避免“注册了一半”的半成品进入注册表：

```java
  public <T> void addMapper(Class<T> type) {
    if (type.isInterface()) {
      if (hasMapper(type)) {
        throw new BindingException("Type " + type + " is already known to the MapperRegistry.");
      }
      boolean loadCompleted = false;
      try {
        knownMappers.put(type, new MapperProxyFactory<>(type));
        // It's important that the type is added before the parser is run
        // otherwise the binding may automatically be attempted by the
        // mapper parser. If the type is already known, it won't try.
        MapperAnnotationBuilder parser = new MapperAnnotationBuilder(config, type);
        parser.parse();
        loadCompleted = true;
      } finally {
        if (!loadCompleted) {
          knownMappers.remove(type);
        }
      }
    }
  }
```

MapperRegistry.addMappers(packageName) 用 ResolverUtil 扫描包下 IsA(superType) 的类（默认 Object.class），再逐个 addMapper（非接口会被忽略）；Configuration.addMappers/addMapper/getMapper/hasMapper 都是委托。

MapperAnnotationBuilder.parse 的流程是：若 type.toString() 尚未作为资源加载，则 loadXmlResource()；标记资源已加载；设置当前 namespace；parseCache/parseCacheRef 处理 @CacheNamespace 等；遍历 type.getMethods()，跳过 isBridge() 和 isDefault()，对带 @Select/@SelectProvider 且没有 @ResultMap 的方法先 parseResultMap，再 parseStatement；IncompleteElementException 会加入 incompleteMethods，最后 parsePendingMethods(false) 处理依赖（例如引用了后解析的 resultMap）。

loadXmlResource 查找 type.getName().replace('.','/')+".xml"（先 type.getResourceAsStream，再 Resources.getResourceAsStream，找不到不算错）；若 XML 此前已经通过 XMLMapperBuilder.bindMapperForNamespace 标记过 namespace: 资源，就跳过，防止 XML 和注解重复解析；canHaveStatement 明确排除 bridge/default 方法。

parseStatement 根据方法上的 @Insert/@Update/@Delete/@Select 或 Provider 注解创建 SqlSource，读取 @Options（useGeneratedKeys/keyProperty/keyColumn/fetchSize/timeout/statementType/resultSetType/flushCache/useCache/resultSets）、@SelectKey、@ResultMap，最终用 assistant.addMappedStatement(mappedStatementId, ...) 写进 Configuration；mappedStatementId = type.getName() + "." + method.getName()，不含参数类型、不含重载签名。

XML 侧 XMLMapperBuilder.parse 解析完 configurationElement 后调用 bindMapperForNamespace：用 namespace 反射加载类，若存在且 !configuration.hasMapper(boundType)，先 addLoadedResource("namespace:"+namespace)（与 MapperAnnotationBuilder.loadXmlResource 的检查配合），再 configuration.addMapper(boundType)；namespace 不是 Java 类（如纯 XML 的 resultMap 片段）时忽略。

注册还有几个易忽略的细节：MapperRegistry.knownMappers 是 ConcurrentHashMap，addMapper 用 hasMapper 检查重复；若 MapperAnnotationBuilder.parse 遇到暂时缺失的 resultMap/@One/@Many/@CacheNamespaceRef 等，会捕获 IncompleteElementException 放进 incompleteMethods，并在 parse() 末尾 parsePendingMethods(false) 重试，仍未解决要等后续 Configuration.parsePendingMethods(true)（例如另一个 XML 先加载后）；MapperAnnotationBuilder.parse 用 configuration.isResourceLoaded(type.toString()) 防止同一接口被 XML 和注解重复解析，loadXmlResource 用 namespace: 标记与 XML 侧配合；MapperBuilderAssistant.addMappedStatement 写入的 Configuration.mappedStatements 是 StrictMap，重复 id 会直接抛 IllegalArgumentException("mappedStatements already contains key ...")，因此同名/重载/注解与 XML 重复定义都会在这里暴露；MapperRegistry.addMappers(packageName,superType) 的 ResolverUtil.IsA(superType) 默认匹配 Object.class，它会跳过非接口（addMapper 判断 type.isInterface()），所以包扫描只对接口生效。@Mapper 注解不是核心解析依据：即使接口没有 @Mapper，只要 Configuration.addMapper/addMappers 或 XML namespace 绑定执行过，就能 getMapper；反之只加 @Mapper 但未被扫描/call addMapper，核心仍会报 Type ... is not known to the MapperRegistry（Spring 侧扫描器负责把 @Mapper 接口注册为 MapperFactoryBean）。

因此注解和 XML 可以混合：XML 先加载会绑定接口并阻止同名 XML 再被接口加载；接口先加载会 loadXmlResource 读 XML，XML 解析完看到接口已注册就不再重复 addMapper。@Mapper 注解不在这条核心链路中；它通常由 MyBatis-Spring 的 MapperScannerConfigurer/@MapperScan 读取，核心只要求接口已注册。

&lt;mappers&gt; 的加载顺序还会影响 incomplete 元素：如果接口先注册但 XML 引用的 resultMap/cache-ref 尚未解析，MapperAnnotationBuilder 会把 MethodResolver/IncompleteElementException 放到 incompleteMethods，XMLMapperBuilder.parse 末尾会 parsePendingResultMaps/CacheRefs/Statements，等后续 mapper 或 XML 解析完成再 resolve；同包同名 XML 的自动加载只发生在 MapperAnnotationBuilder.loadXmlResource，XML 放在其他目录时需在 mybatis-config.xml 的 &lt;mappers&gt; 显式写 &lt;mapper resource="..."/&gt; 或用 &lt;package&gt; 扫描；MapperRegistry.addMappers(packageName) 的 ResolverUtil 通过 classpath VFS 找类，资源路径也会受类加载器影响（Spring Boot fat-jar/自定义 ClassLoader 下要注意资源可读性）。

把 §二 的注册与解析压成一条顺序线，便于按“顺序 + 失败点”回看源码而不是逐行读代码：

1. `Configuration.addMapper/addMappers` → MapperRegistry.addMapper：先 type.isInterface()，再 hasMapper 判重（重复抛 already known），然后 knownMappers.put(type, new MapperProxyFactory&lt;&gt;(type))。
2. MapperAnnotationBuilder.parse：接口资源未加载时先 loadXmlResource()（同名 XML，配合 namespace: 标记防重）；打 type.toString() 已加载标记、设 namespace、parseCache/parseCacheRef、遍历方法（跳过 bridge/default）、parseStatement 写 MappedStatement；IncompleteElementException 放入 incompleteMethods，末尾 parsePendingMethods(false) 重试。
3. XML 侧反向绑定：XMLMapperBuilder.parse 完成后 bindMapperForNamespace，namespace 可加载为类且 !hasMapper 时先打 namespace: 标记再 addMapper，所以“先加载 XML 还是先加载接口”都会收敛到同一份注册表。
4. 失败回退的边界：解析抛异常时 addMapper 的 finally 会因 loadCompleted=false 执行 knownMappers.remove(type)，注册表条目回到未注册；但此前已写入 Configuration.mappedStatements 的 MappedStatement 不会随 factory 一起移除，重复 statementId 还会让 StrictMap.put 直接抛错。因此半成品配置只能通过重建 Configuration/SqlSessionFactory 清理，不能指望重新 addMapper 同一个接口。
5. 一个结论：注解、XML、包扫描、XML namespace 绑定是四个入口，最终都落到 Configuration.mappedStatements；@Mapper 与 Spring 扫描器只负责把接口交给 MapperRegistry，不改变这条顺序。

## 三、调用：MapperProxy 的 invoke 与方法缓存

![MyBatis mapper proxy execution chain](01-Mapper接口为什么能调用SQL-figs/fig1-proxy-chain.png)

MapperProxy.invoke：先判断 `method.getDeclaringClass()==Object.class`，是则直接在 MapperProxy 上反射执行（toString/hashCode/equals 等不当作 SQL）；否则 cachedInvoker(method).invoke(proxy,method,args,sqlSession)；异常经 ExceptionUtil.unwrapThrowable 去掉 JDK 代理/InvocationTargetException 的外壳。cachedInvoker 用 MapUtil.computeIfAbsent 在工厂共享的 methodCache 中缓存；非 default 方法构造 MapperMethod 包成 PlainMethodInvoker，default 方法用 MethodHandles 生成 DefaultMethodInvoker（Java 9+ privateLookupIn，Java 8 反射构造 MethodHandles.Lookup(Class,int)）：

```java
  @Override
  public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
    try {
      if (Object.class.equals(method.getDeclaringClass())) {
        return method.invoke(this, args);
      }
      return cachedInvoker(method).invoke(proxy, method, args, sqlSession);
    } catch (Throwable t) {
      throw ExceptionUtil.unwrapThrowable(t);
    }
  }

  private MapperMethodInvoker cachedInvoker(Method method) throws Throwable {
    try {
      return MapUtil.computeIfAbsent(methodCache, method, m -> {
        if (!m.isDefault()) {
          return new PlainMethodInvoker(new MapperMethod(mapperInterface, method, sqlSession.getConfiguration()));
        }
        try {
          if (privateLookupInMethod == null) {
            return new DefaultMethodInvoker(getMethodHandleJava8(method));
          }
          return new DefaultMethodInvoker(getMethodHandleJava9(method));
        } catch (IllegalAccessException | InstantiationException | InvocationTargetException
            | NoSuchMethodException e) {
          throw new RuntimeException(e);
        }
      });
```

PlainMethodInvoker.invoke 只做 mapperMethod.execute(sqlSession,args)；DefaultMethodInvoker 用 methodHandle.bindTo(proxy).invokeWithArguments(args)。注意：MapperMethod 在 methodCache 中按 Method 缓存，而 MapperProxy 按 SqlSession 创建，所以方法元数据（SqlCommand/MethodSignature/ParamNameResolver）跨 session 共享，但真正执行时用当前代理持有的 sqlSession；MapperProxy 实现了 Serializable，不代表它可以在 session 关闭后继续使用（SqlSession 本身生命周期/线程安全由 M2 展开）。

还要区分“接口 default 方法”和“抽象 Mapper 方法”：MapperAnnotationBuilder.canHaveStatement 明确跳过 method.isDefault() 与 method.isBridge()，因此 default 方法不会产生 MappedStatement，也不会走 SqlCommand 的 statement 查找；它由 MapperProxy 的 DefaultMethodInvoker 通过 MethodHandle.bindTo(proxy).invokeWithArguments(args) 执行，Java 9+ 走 MethodHandles.privateLookupIn(declaringClass, MethodHandles.lookup()).findSpecial(...)，Java 8 走反射构造 MethodHandles.Lookup(declaringClass, ALLOWED_MODES).unreflectSpecial(...)，这样 default 方法内部的 this.abstractMethod(...) 仍会被动态代理转发到 PlainMethodInvoker 执行 SQL。Object 方法（toString/hashCode/equals 等）由 MapperProxy 自己反射执行，不会触发 SQL/参数解析；因此 Mapper 代理的 equals 比较的是 handler 自身，不是目标实现。若接口里出现 bridge 方法（泛型桥接），它也不会被解析为 statement，但通常由编译器生成，不应作为业务方法调用。MapperProxy 的 methodCache 是工厂级共享的，构建 MapperMethod 时用到 sqlSession.getConfiguration()，所以同一 Configuration 下多个 session 共享解析结果；如果运行期修改了 Mapper 注解/重新绑定 statement，缓存的方法描述器不会自动刷新（MapperMethod 的 SqlCommand 在构造时就已解析 statement id/type），这是动态重载/热部署场景需要重新创建 SqlSessionFactory/MapperRegistry 的原因。

图 2 把 §一～§三 串成一次完整的调用，读图时抓住三个分叉和两道边界：

1. **先注册、后代理**：getMapper 只确认接口在 knownMappers 中并创建代理；方法描述器在工厂级 methodCache 中共享，所以“接口能调用 SQL”是启动期（注册接口 + 解析出 MappedStatement）+ 运行期（JDK 代理把调用转给 MapperMethod）两部分拼起来的，缺一不可。
2. **invoke 的分派顺序不能反**：先判 Object.class 声明的方法，再在 cachedInvoker 里按 m.isDefault() 分流，最后才是普通 SQL 方法。Object 方法由 MapperProxy 反射到自身，default 方法走 MethodHandle，两者都不查 MappedStatement；如果顺序颠倒，equals/toString 这类调用就会误入 MapperMethod 构造。
3. **缓存了“描述”，没有缓存“结果”**：methodCache 存的是 Method→MapperMethodInvoker；SqlCommand 在构造 MapperMethod 时就把 statementId 解析成 MappedStatement，查不到且没有 @Flush 会立即抛 Invalid bound statement，该异常不会写入缓存。但 Configuration.mappedStatements 本身也不会热更新，修正 XML/注解后仍要重建 SqlSessionFactory。
4. **execute 只做翻译和适配**：MapperMethod.execute 把方法调用翻译成 SqlSession 的 selectOne/selectList/selectMap/selectCursor/insert/update/delete/flushStatements，再对返回值做包装；连接、Statement、参数绑定、结果映射全部在后面的 Executor/StatementHandler（M2/M3）。
5. **失败发生在哪一层**：Type ... is not known 在 getMapper 查表时；Invalid bound statement 在 MapperMethod 构造时；attempted to return null from primitive、has an unsupported return type 在 execute 的返回值适配时；它们都不是数据库抛出的 SQLException。

![一次 Mapper 调用的端到端流程](01-Mapper接口为什么能调用SQL-figs/fig2-mapper-flow.png)

## 四、MapperMethod：SqlCommand、MethodSignature 与 execute

MapperMethod 构造时创建 SqlCommand 和 MethodSignature。SqlCommand 先拼 mapperInterface.getName()+"."+methodName 查 MappedStatement；缺失且没有 @Flush 抛 Invalid bound statement (not found)；@Flush 方法允许没有 statement，直接走 FLUSH。若 mapper 继承父接口且当前接口无该 statement，resolveMappedStatement 会递归 mapperInterface.getInterfaces()（只沿 declaringClass.isAssignableFrom(superInterface) 的父接口找），所以父接口 namespace 的语句可以被继承：

```java
  public static class SqlCommand {

    private final String name;
    private final SqlCommandType type;

    public SqlCommand(Configuration configuration, Class<?> mapperInterface, Method method) {
      final String methodName = method.getName();
      final Class<?> declaringClass = method.getDeclaringClass();
      MappedStatement ms = resolveMappedStatement(mapperInterface, methodName, declaringClass, configuration);
      if (ms == null) {
        if (method.getAnnotation(Flush.class) == null) {
          throw new BindingException(
              "Invalid bound statement (not found): " + mapperInterface.getName() + "." + methodName);
        }
        name = null;
        type = SqlCommandType.FLUSH;
      } else {
        name = ms.getId();
        type = ms.getSqlCommandType();
        if (type == SqlCommandType.UNKNOWN) {
          throw new BindingException("Unknown execution method for: " + name);
        }
      }
    }
```

MethodSignature 用 TypeParameterResolver.resolveReturnType(method,mapperInterface) 解析泛型返回类型（例如 List&lt;User&gt; 的 rawType 是 List），再计算 returnsVoid/returnsMany/returnsMap/returnsCursor/returnsOptional；@MapKey 只在返回 Map 时读取；RowBounds/ResultHandler 参数通过 getUniqueParamIndex 定位，**同一方法最多各有一个**，多个会抛 BindingException("... cannot have multiple RowBounds/ResultHandler parameters")；ParamNameResolver 在此构造。

execute 分派：INSERT/UPDATE/DELETE 统一把参数转 SQL 参数后调 sqlSession.insert/update/delete，得到 int rowCount 后 rowCountResult：void→null、int/Integer→rowCount、long/Long→long、boolean/Boolean→rowCount>0，其它返回类型抛 has an unsupported return type；SELECT 根据签名走：void 且有 ResultHandler → sqlSession.select(...)；returnsMany → selectList 后按声明返回类型转数组/集合；returnsMap → selectMap（要求 @MapKey）；returnsCursor → selectCursor；其它 → selectOne，如果返回 Optional 且结果 null 或类型不匹配就 Optional.ofNullable(result)；FLUSH → sqlSession.flushStatements()；最后若 result==null 且返回类型 primitive 且非 void，抛 attempted to return null from a method with a primitive return type：

```java
  public Object execute(SqlSession sqlSession, Object[] args) {
    Object result;
    switch (command.getType()) {
      case INSERT: {
        Object param = method.convertArgsToSqlCommandParam(args);
        result = rowCountResult(sqlSession.insert(command.getName(), param));
        break;
      }
      case UPDATE: {
        Object param = method.convertArgsToSqlCommandParam(args);
        result = rowCountResult(sqlSession.update(command.getName(), param));
        break;
      }
      case DELETE: {
        Object param = method.convertArgsToSqlCommandParam(args);
        result = rowCountResult(sqlSession.delete(command.getName(), param));
        break;
      }
      case SELECT:
        if (method.returnsVoid() && method.hasResultHandler()) {
          executeWithResultHandler(sqlSession, args);
          result = null;
        } else if (method.returnsMany()) {
          result = executeForMany(sqlSession, args);
        } else if (method.returnsMap()) {
          result = executeForMap(sqlSession, args);
        } else if (method.returnsCursor()) {
          result = executeForCursor(sqlSession, args);
        } else {
          Object param = method.convertArgsToSqlCommandParam(args);
          result = sqlSession.selectOne(command.getName(), param);
          if (method.returnsOptional() && (result == null || !method.getReturnType().equals(result.getClass()))) {
            result = Optional.ofNullable(result);
          }
        }
```

executeForMany 对 selectList 的 List 再按声明返回类型转换：数组用 `Array.newInstance/Array.set`（含 primitive 数组），非数组但声明是集合时用 ObjectFactory.create(returnType) + MetaObject.addAll 构造声明集合（例如返回 Set/自定义集合）；返回 List 则直接返回。

SELECT 的其它分支也值得展开：returnsMany 判定来自 configuration.getObjectFactory().isCollection(returnType) 或 returnType.isArray()，selectList 返回 List 后若方法声明 Set/自定义集合/数组则进行转换；returnsMap 只有在声明返回 Map 且方法有 @MapKey("xxx") 时成立，selectMap 用该属性值做 key；returnsCursor 用 SqlSession.selectCursor，游标需调用方关闭；returnsOptional 对 selectOne 结果做 Optional.ofNullable，若结果类型与泛型不匹配则包一层 Optional（由 MyBatis 处理）；RowBounds 从参数中提取后传给 selectList/selectMap/selectCursor/select，ResultHandler 只在 void + ResultHandler 分支使用，并且需要 SQL 的 resultMap/resultType（否则 executeWithResultHandler 抛 needs either a @ResultMap annotation, a @ResultType annotation, or a resultType attribute）。selectOne 若查出多行，DefaultSqlSession.selectOne 会抛 TooManyResultsException（M2 展开），不是 MapperMethod 自行判断；selectOne 返回 null 而接口声明 primitive 时由 execute 末尾的 primitive null 检查转 BindingException。INSERT/UPDATE/DELETE 的 rowCountResult 只支持 void/int/Integer/long/Long/boolean/Boolean，其它返回类型（包括 String）抛 has an unsupported return type；FLUSH 命令来自 @Flush 方法且没有 MappedStatement，SqlCommand 明确允许 ms==null 仅当有 @Flush，否则报 Invalid bound statement。

ParamMap 是 HashMap&lt;String,V&gt; 子类，覆写 get：key 不存在时抛 BindingException("Parameter 'x' not found. Available parameters are &#91;...&#93;")，这是 SQL 里写错参数名时的直接报错来源。

边界要分清：MapperMethod 不打开连接、不创建 PreparedStatement、不执行 JDBC、不处理 SQL 参数绑定和结果集映射；它只把接口方法翻译成 SqlSession 的 API（selectOne/selectList/selectMap/selectCursor/insert/update/delete/flushStatements）并做返回类型适配。真正的 SQL 执行在 DefaultSqlSession → Executor → StatementHandler（M2/M3），一级/二级缓存在 Executor 装饰链（M4），插件拦截点（Executor/StatementHandler/ParameterHandler/ResultSetHandler）在 M5，动态 SQL 在 SqlSource 解析（M6）。因此 Invalid bound statement (not found) 是 MapperMethod 构造 SqlCommand 时在 Configuration 里查不到 statement 的“映射期”错误，不是 JDBC 执行期错误；Parameter 'x' not found 是 ParamMap/ParamNameResolver 的参数期错误，也不是数据库报错；attempted to return null from primitive 是 MapperMethod.execute 的返回适配错误。

图 3 把“注册状态机”和“参数数据结构”放在一起看，可以分清哪些东西在启动期定型、哪些在调用期才产生：

| 观察点 | 源码事实 | 含义 |
|---|---|---|
| 注册中回滚 | addMapper 在 parse 前先 put 工厂，finally 中未完成则 remove | 注册是带回滚的状态迁移；解析抛异常时注册表回到未注册，不留下“有工厂、没 statement”的半成品 |
| 注册完成标志 | MapperAnnotationBuilder.parse 把语句写入 mappedStatements（StrictMap） | 只有 statement 已写入，getMapper 创建出来的代理才有可执行的 SQL；同一 Configuration 重复注册同一接口直接抛 already known，不能靠重复注册刷新映射 |
| 三件套定型 | SqlCommand、MethodSignature、ParamNameResolver 都在 MapperMethod 构造时创建 | 运行期只读这些结构：SqlCommand 定 statementId 与 SQL 类型，MethodSignature 定返回形状与特殊参数下标，ParamNameResolver 定参数名表 |
| 参数产物分三路 | 无普通参数→null；单参无 @Param 且不是集合/数组→参数本身；单参集合/数组→ParamMap(collection/list/array + 真实名)；多参或带 @Param→ParamMap(名字 + param1..N) | #{} 里写的 key 必须落在这一套产物里，否则 ParamMap.get 抛 Parameter 'x' not found |
| 失败边界 | Invalid bound、Parameter not found、primitive null、already contains key、not known to registry | 分属映射期、参数期、返回适配期和注册期，都不是 JDBC 执行期异常；排障时先按阶段定位，不要一上来查数据库 |

因此图 3 的读法是：上半部分看“接口如何从不可用变成可 getMapper”，下半部分看“一次调用会用到的三个对象与两类 ParamMap 产物”；图 2 则是把这些对象在运行期串起来的控制流。两张图合起来，才覆盖 Mapper 代理从启动到执行的完整生命周期。

![注册状态机与参数数据结构](01-Mapper接口为什么能调用SQL-figs/fig3-registry-state.png)

## 五、参数：ParamNameResolver 与 ParamMap

ParamNameResolver 构造时遍历方法参数注解：跳过 RowBounds/ResultHandler 特殊参数；`@Param.value()` 优先，且记录 hasParamAnnotation=true；没有 @Param 时若 Configuration.useActualParamName（默认 true）就取实际参数名（依赖编译时 -parameters；否则 Java 反射给的是 arg0/arg1 之类），还取不到就用当前计数 "0"/"1"...；最终得到 SortedMap&lt;Integer,String&gt;（按参数下标）：

```java
  public ParamNameResolver(Configuration config, Method method) {
    this.useActualParamName = config.isUseActualParamName();
    final Class<?>[] paramTypes = method.getParameterTypes();
    final Annotation[][] paramAnnotations = method.getParameterAnnotations();
    final SortedMap<Integer, String> map = new TreeMap<>();
    int paramCount = paramAnnotations.length;
    // get names from @Param annotations
    for (int paramIndex = 0; paramIndex < paramCount; paramIndex++) {
      if (isSpecialParameter(paramTypes[paramIndex])) {
        // skip special parameters
        continue;
      }
      String name = null;
      for (Annotation annotation : paramAnnotations[paramIndex]) {
        if (annotation instanceof Param) {
          hasParamAnnotation = true;
          name = ((Param) annotation).value();
          break;
        }
      }
      if (name == null) {
        // @Param was not specified.
        if (useActualParamName) {
          name = getActualParamName(method, paramIndex);
        }
        if (name == null) {
          // use the parameter index as the name ("0", "1", ...)
          // gcode issue #71
          name = String.valueOf(map.size());
        }
      }
      map.put(paramIndex, name);
    }
    names = Collections.unmodifiableSortedMap(map);
  }
```

getNamedParams(args) 的规则非常关键：args==null 或没有普通参数返回 null；**没有 @Param 且只有一个参数**时直接返回 args&#91;firstKey&#93;（参数对象本身，不包 Map）；如果它是 Collection/数组，wrapToMapIfCollection 会包装成 ParamMap，提供 "collection"/"list" 或 "array" 键，并在 useActualParamName 且真实名可用时额外提供真实参数名键；**多参数或有 @Param** 时新建 ParamMap，写入 @Param/实际名/序号名，并额外写入 param1/param2/...，但不会覆盖已由 @Param 占用的名字：

```java
  public Object getNamedParams(Object[] args) {
    final int paramCount = names.size();
    if (args == null || paramCount == 0) {
      return null;
    }
    if (!hasParamAnnotation && paramCount == 1) {
      Object value = args[names.firstKey()];
      return wrapToMapIfCollection(value, useActualParamName ? names.get(names.firstKey()) : null);
    } else {
      final Map<String, Object> param = new ParamMap<>();
      int i = 0;
      for (Map.Entry<Integer, String> entry : names.entrySet()) {
        param.put(entry.getValue(), args[entry.getKey()]);
        // add generic param names (param1, param2, ...)
        final String genericParamName = i < 10 ? GENERIC_NAME_CACHE[i] : GENERIC_NAME_PREFIX + (i + 1);
        // ensure not to overwrite parameter named with @Param
        if (!names.containsValue(genericParamName)) {
          param.put(genericParamName, args[entry.getKey()]);
        }
        i++;
      }
      return param;
    }
  }
```

参数的完整例子：User selectById(long id)（无 @Param、单参）在 ParamNameResolver 里只有下标 "0"（若 useActualParamName=true 且编译带 -parameters 则有真实名 id），getNamedParams 直接返回 Long 值本身；XML 写 #{id} 时，MyBatis 的 DefaultParameterHandler 会按参数对象（Long）取不到 id 属性而报错，正确写法是 #{_parameter} 或（推荐）给方法加 @Param("id") 后用 #{id}；User selectById(@Param("id") long id) 的 names={0:"id"}，有 @Param，返回 ParamMap{id,param1}。List&lt;User&gt; selectByIds(List&lt;Long&gt; ids) 无 @Param 且单参 Collection，getNamedParams 调 wrapToMapIfCollection 返回 ParamMap{collection,list,ids?}（真实名可用时才有 ids）；XML 用 #{list} 或 #{collection}。User select(@Param("id") long id, @Param("name") String name) 返回 ParamMap{id,name,param1,param2}；若 @Param 名与 param1 冲突（比如参数就叫 param1），if (!names.containsValue(genericParamName)) 会避免覆盖用户指定的名字。RowBounds/ResultHandler 被 isSpecialParameter 跳过，不会出现在 names/ParamMap 中，它们由 MethodSignature 的 rowBoundsIndex/resultHandlerIndex 单独提取。Provider 注解场景通过 ParamNameResolver.getNames() 把命名参数交给 @SelectProvider 方法（ProviderContext/ProviderSqlSource 使用），这也是 getNames 存在的原因。

实践：User find(@Param("id") long id, @Param("name") String name) 的 XML 用 #{id}/#{name}，也可用 #{param1}/#{param2}；List&lt;User&gt; find(List&lt;Long&gt; ids) 单参时可写 #{list}（包装后键是 list，也支持 #{collection} 和真实参数名）；int count(Long id) 单参原样传递时，#{id} 会按参数对象的属性解析失败（除非是对象属性或 MyBatis 支持的单值表达式），多参数/@Param 场景不要省略 @Param；useActualParamName 默认 true，但编译没有 -parameters 时真实名不可靠，生产推荐显式 @Param。

## 六、注解、XML 与 MyBatis-Spring 的分界

MapperAnnotationBuilder 注解侧：@Select/@Insert/@Update/@Delete 直接 sqlSource，@SelectProvider/@InsertProvider/... 通过 Provider 类/方法动态生成；@Options 控制 keyGenerator、timeout、statementType、resultSetType、flushCache/useCache 等；@SelectKey 用于 insert/update 主键；@ResultMap 引用 XML 的 resultMap；@ResultType/@ConstructorArgs 等；@Flush 是特殊方法标记（没有对应 statement 也可以走 FLUSH）。XML 侧 XMLMapperBuilder 解析 &lt;mapper namespace="..."&gt;、cache/cache-ref、parameterMap、resultMap、sql、select/insert/update/delete，并把 namespace 绑定到接口；注解和 XML 的 statement 最终都进 Configuration.mappedStatements（StrictMap），所以同一个 namespace.methodName 只能有一个来源，重复会在 StrictMap.put 抛 IllegalArgumentException("mappedStatements already contains key ...")。

Spring 集成补充：MapperFactoryBean、MapperScannerConfigurer、@MapperScan 都在 **mybatis-spring**（不是 mybatis-3 源码树）；MapperFactoryBean 的 checkDaoConfig 会把 mapperInterface 注册到 SqlSessionTemplate 的 Configuration（addMapper），getObject() 返回 `sqlSessionTemplate.getMapper(mapperInterface)`；@MapperScan/MapperScannerConfigurer 扫描包内接口并注册 MapperFactoryBean，@Mapper 通常作为扫描过滤标记。最终执行的仍是本仓库的 MapperRegistry.getMapper → MapperProxyFactory.newInstance → MapperProxy；Spring 的 SqlSessionTemplate 负责线程绑定/事务会话，所以“Mapper 代理只能在单次 session 用”在 Spring 里由模板每次 getMapper 提供与当前线程绑定的代理来实现。

注解/XML 的选择实践：简单 CRUD 用 @Select/@Insert/@Update/@Delete 可省 XML，但复杂 resultMap、动态 SQL（&lt;if&gt;/&lt;foreach&gt;/&lt;choose&gt;，M6）、&lt;sql&gt; 片段复用、&lt;cache&gt; 配置更适合 XML；@SelectProvider 可在 Java 方法里拼 SQL（注意 Provider 字符串拼装的注入/白名单风险）；@Options 的 flushCache/useCache 会写入 MappedStatement 的缓存标志，直接影响 M4 的一级/二级缓存行为；@SelectKey 与 useGeneratedKeys 是两条主键回填路径（Jdbc3KeyGenerator vs SelectKey）；@ResultMap 让注解方法复用 XML 的 resultMap，@ResultType 让 ResultHandler 无需 resultMap。XMLMapperBuilder.parse 完成后会 parsePendingResultMaps/CacheRefs/Statements，与注解侧的 parsePendingMethods 一起处理前向引用；同一 namespace 下 XML 和注解重复定义同一 statement id 会在 StrictMap.put 爆 already contains key，这也是“XML 和注解混用”最常见的启动失败。Spring 侧 MapperScannerConfigurer/@MapperScan 默认用 ClassPathMapperScanner 扫描接口并注册 MapperFactoryBean，MapperFactoryBean 把接口加入 SqlSessionTemplate 的配置并返回 getMapper 代理；它不改变 MyBatis 核心的代理模型，只是提供线程绑定/事务化的 SqlSession 和 Spring 的生命周期注入。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- Configuration.useActualParamName 默认 **true**；参数名需要编译期 -parameters（否则反射可能得到 arg0/arg1）；无 @Param 且单参数时 ParamNameResolver.getNamedParams 原样返回该参数对象，Collection/数组单参会包装 ParamMap（collection/list/array + 真实参数名）；多参数/有 @Param 时 ParamMap + param1/param2/...；ParamMap.get 未知 key 抛 BindingException。
- MapperRegistry.addMapper 只接受接口，重复注册抛 already known to the MapperRegistry；knownMappers 先 put 后 parse，解析失败 remove；addMappers(packageName) 用 ResolverUtil 扫描 IsA(superType)，默认 Object.class；Configuration.getMapper 委托 MapperRegistry.getMapper；未知类型 Type ... is not known to the MapperRegistry。
- MapperProxy.invoke：Object 方法直接反射到 MapperProxy 自身；普通方法 MapperMethod.execute；default 方法用 MethodHandles（Java 9+ privateLookupIn；Java 8 反射 Lookup 构造器）；异常统一 ExceptionUtil.unwrapThrowable；MapperProxyFactory.methodCache 是 ConcurrentHashMap 共享方法缓存。
- MapperMethod：SqlCommand 的 statement id=mapperInterface.getName()+"."+methodName，缺失且无 @Flush 抛 Invalid bound statement (not found)，父接口递归查找；MethodSignature 解析泛型返回类型，识别 Collection/数组→many、@MapKey+Map→map、Cursor、Optional、void，最多一个 RowBounds/ResultHandler；execute 的 SELECT 分支：void+ResultHandler、many、map、cursor、selectOne；DML rowCountResult：void/int/Integer/long/Long/boolean/Boolean 其它类型抛 unsupported；FLUSH 调 flushStatements；primitive 返回 null 抛 attempted to return null...。
- MapperAnnotationBuilder.parse 跳过 bridge/default 方法；先 loadXmlResource（同名 .xml，namespace: 标记防重）；parseStatement 创建 MappedStatement（id=type.getName()+"."+methodName，无参数类型）；XMLMapperBuilder.bindMapperForNamespace 若 namespace 类存在且未注册就 addMapper；StrictMap 重复 key 抛 IllegalArgumentException；@Mapper 不属于核心注册；MapperFactoryBean/@MapperScan 在 mybatis-spring，走 SqlSessionTemplate.getMapper。

版本/资料核对：3.5.20 的 MapperProxy 仍使用 JDK 动态代理（不是字节码生成 Mapper 实现），MapperProxyFactory 把 methodCache 放到工厂级、MapperProxy 只保存单次 SqlSession；MapperProxy 的 default 方法支持区分 Java 8/9+ 的 MethodHandles 获取方式；ParamNameResolver 的 useActualParamName=true 默认、单参/多参/集合的包装规律在 3.5.x 稳定（wrapToMapIfCollection 3.5.5 起）；MapperMethod 的 SqlCommand/MethodSignature 是**内部类**，源码树里没有单独的 SqlCommand.java/MethodSignature.java，读源码时直接看 MapperMethod.java；@Mapper、MapperFactoryBean、MapperScannerConfigurer/@MapperScan 属于 MyBatis-Spring 的集成职责，不在 mybatis-3 仓库，本文只在边界上点到。

### 7.2 排障清单

- **Invalid bound statement (not found): X.Y**：接口已进 knownMappers，但 Configuration 里没有 X.Y 的 MappedStatement。检查：XML namespace 是否等于接口全名、XML 是否被加载（同名 .xml 在 classpath，或 MyBatis 配置的 mapperLocations 已扫到）、方法名是否一致、注解/XML 是否被重复/覆盖、父接口 namespace 是否匹配；注意 statement id **不含参数类型**，重载方法会撞同一个 id；若 mapper 接口没注册，错误会发生在 getMapper 阶段的 Type ... is not known to the MapperRegistry，与这条不同。
- **Type ... is not known to the MapperRegistry**：Configuration.addMapper/addMappers 没执行、包扫描没覆盖、XML namespace 未绑定到接口、Spring 侧扫描配置/@MapperScan 不生效；@Mapper 只是标记，核心不会自动注册；XMLMapperBuilder.bindMapperForNamespace 只在 XML 解析且 namespace 可加载为类时 addMapper。
- **Parameter 'x' not found. Available parameters are &#91;...&#93;**：#{x} 与 ParamNameResolver 产出的键不一致；多参数需要 @Param（或对应真实参数名/param1/param2）；单参且无 @Param 时参数对象原样传递，Collection/数组要 #{list}/#{collection}/#{array}（以及真实参数名）；ParamMap.get 不会静默 null；检查 useActualParamName 与编译 -parameters。
- **attempted to return null from a method with a primitive return type**：Mapper 方法声明 int/long/boolean/... 基本类型，但 selectOne 查询无结果返回 null；改包装类型（Integer/Long/Boolean）、用 Optional、或确保 SQL 一定能返回行；insert/update/delete 的 rowCount 是 int，不会 null。
- **Mapper method ... attempted to return null... / has an unsupported return type / cannot have multiple RowBounds/ResultHandler**：DML 方法返回类型只支持 void/int/Integer/long/Long/boolean/Boolean，其它类型（如 String）会在 rowCountResult 抛 unsupported；RowBounds、ResultHandler 每个方法最多各一个；returnsMap 需要 @MapKey；ResultHandler 要求 void 且 SQL 有 resultMap/resultType（否则 needs either a @ResultMap...）。
- **Mapper 方法重载/同名**：statement id 只由接口全名+方法名组成，不含参数类型；两个同名方法会写同一个 mappedStatementId，StrictMap.put 抛 already contains key（或在 MapperMethod 构造/调用时映射错乱）；Mapper 接口方法名必须唯一。
- **default 方法与 bridge 方法**：canHaveStatement 排除 default 和 bridge；default 方法不会生成 statement，但 MapperProxy 用 MethodHandle 允许它执行 Java 逻辑（内部可调抽象方法）；Java 8/9 的 MethodHandle 获取差异（MethodHandles.Lookup 私有构造器 vs privateLookupIn）由 MapperProxy 兼容；不要在 default 方法里直接依赖 this 的 statement 扫描。
- **MapperProxy/SqlSession 生命周期**：MapperProxy 持有单个 SqlSession；DefaultSqlSession 非线程安全，代理不能跨线程/跨 session 静态缓存；MapperProxyFactory.methodCache 共享的是方法元数据，不代表代理可重入；Spring 用 SqlSessionTemplate 每次 getMapper 获取线程绑定 session 的代理，手工使用时用 `try(SqlSession session = factory.openSession())` 并在同一 session/事务内取 Mapper。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| Mapper 接口没有实现类，为什么能执行 SQL？ | SqlSession.getMapper → Configuration.getMapper → MapperRegistry.getMapper：按接口从 knownMappers 找 MapperProxyFactory，newInstance(sqlSession) 创建 MapperProxy，Proxy.newProxyInstance(loader,{interface},mapperProxy) 返回 JDK 动态代理；MapperProxy.invoke 对 Object 方法直接反射、default 方法用 MethodHandle、普通方法 cachedInvoker → PlainMethodInvoker → MapperMethod.execute(sqlSession,args)；不是生成实现类字节码。 |
| Mapper 接口如何注册？注解和 XML 怎么合流？ | Configuration.addMapper → MapperRegistry.addMapper：仅接受接口，重复抛 already known；knownMappers.put(factory) 先于 MapperAnnotationBuilder.parse，失败回滚；parse 先 loadXmlResource（同名 .xml，namespace: 标记防重）、再遍历非 bridge/default 方法把 @Select/... 等变成 MappedStatement；XML XMLMapperBuilder 解析后 bindMapperForNamespace，namespace 类存在且未注册则 addMapper；@Mapper 是 Spring 扫描标记，核心不检查；addMappers(packageName) 用 ResolverUtil 扫描 IsA(superType)。 |
| MapperMethod 如何把接口方法变成 SQL 调用？statement id 怎么算？ | SqlCommand 用 mapperInterface.getName()+"."+methodName 查 MappedStatement，缺失且无 @Flush 抛 Invalid bound statement (not found)；当前接口找不到时递归父接口（declaringClass.isAssignableFrom(superInterface)）；MethodSignature 解析泛型返回类型，识别 Collection/数组→many、@MapKey+Map→map、Cursor、Optional、void，并定位最多一个 RowBounds/ResultHandler；ParamNameResolver 生成参数；execute 按 SqlCommandType 分派 SELECT/INSERT/UPDATE/DELETE/FLUSH，SELECT 再按签名 selectOne/selectList/selectMap/selectCursor/ResultHandler，DML rowCount 转 void/int/long/boolean，primitive 返回 null 抛错。 |
| 多参数/单参数/@Param 的命名规则？ | ParamNameResolver 跳过 RowBounds/ResultHandler；优先 @Param，否则 useActualParamName 默认 true 取真实参数名（需 -parameters），再否则用下标；单参且无 @Param 原样返回（Collection/数组会包装 ParamMap，提供 collection/list/array + 真实名）；多参/有 @Param 返回 ParamMap，含 param1/param2/... 不覆盖 @Param；ParamMap.get 不存在 key 直接 BindingException("Parameter 'x' not found...")。 |
| default 方法、Object 方法与异常？ | Object 声明的 toString/hashCode/equals 等在 MapperProxy 自身上反射执行；default 方法不被 MapperAnnotationBuilder 解析（canHaveStatement 排除 default/bridge），MapperProxy 用 MethodHandles（Java9+ privateLookupIn/Java8 Lookup 构造器）调用；异常统一 ExceptionUtil.unwrapThrowable 剥离动态代理包装；MapperProxyFactory.methodCache 共享方法描述器，但 MapperProxy 绑定单个 SqlSession，SqlSession 非线程安全。 |
| 与 Spring 的 MapperFactoryBean/@MapperScan 关系？ | MapperFactoryBean、MapperScannerConfigurer、@MapperScan 在 mybatis-spring（非 mybatis-3）；MapperFactoryBean 把接口注册到 SqlSessionTemplate 的 Configuration（addMapper），getObject() 调 sqlSessionTemplate.getMapper(interface)；@MapperScan/扫描器负责发现接口并注册 FactoryBean；@Mapper 常作为扫描标记；最终仍进入本仓库 MapperRegistry/MapperProxy，Spring 只提供线程绑定/事务化的 SqlSessionTemplate。 |
| 常见报错与坑？ | Invalid bound statement=statement id 不存在/XML namespace 或加载问题/重载同 id 冲突；Type ... is not known=接口未 addMapper/扫描未覆盖；Parameter 'x' not found=参数名与 @Param/ParamNameResolver 产物不匹配（多参无 @Param、单参集合应 collection/list/array）；attempted to return null from primitive=selectOne 返回 null 但方法 primitive；has unsupported return type=DML 返回非 void/int/long/boolean；cannot have multiple RowBounds/ResultHandler=特殊参数重复；already contains key=MappedStatement 重复（同名/注解 XML 重复）；Mapper 代理不要跨 session/线程复用。 |

## 八、写在最后

M1 回答的是“为什么没有实现类也能调用 SQL”：Configuration/MapperRegistry 用 knownMappers 保存接口→MapperProxyFactory，MapperProxyFactory 用 JDK Proxy 生成 MapperProxy，`MapperProxy.invoke` 把普通方法交给 MapperMethod.execute（SqlCommand 定位 MappedStatement、MethodSignature 解析返回类型、ParamNameResolver 生成参数），再委托 SqlSession 执行；注解与 XML 两条入口最终都写入 Configuration.mappedStatements，MapperAnnotationBuilder.parse 负责接口+XML 自动绑定、XMLMapperBuilder.bindMapperForNamespace 负责反向把 namespace 绑定到接口；@Mapper/MapperFactoryBean/@MapperScan 是 Spring 集成层的扫描与工厂，最终仍落到核心 MapperRegistry。这一层的关键边界是：statement id 只有 接口全名.方法名（无参数类型）、Mapper 方法不能重载、default/bridge 方法不解析 SQL、多参数/单参数/@Param 命名规则不同、MapperProxy 绑定单 SqlSession（非线程安全）、MapperProxyFactory.methodCache 只缓存方法元数据。下一篇 M2 进入 SqlSession 与 Executor 体系：DefaultSqlSession 怎么选 Executor、Simple/Reuse/Batch/Reuse 的差异、openSession 与事务/缓存/插件链的关系。

> **本文校验**：MyBatis 3.5.20（tag mybatis-3.5.20，tag 对象 371741f3cbdb15c17d1c460e973b6d43d3aa837b，commit 2b294fac36063924d29b79f3400264bcaa0771e0，tag date 2026-12-11 UTC）；代码片段来自 3.5.20 源码节选，依据包括 DefaultSqlSession、Configuration、MapperRegistry、MapperProxyFactory、MapperProxy、MapperMethod、MapperAnnotationBuilder、MapperBuilderAssistant、XMLMapperBuilder、ParamNameResolver、MethodSignature/SqlCommand 等；默认值与细节以源码为准。
