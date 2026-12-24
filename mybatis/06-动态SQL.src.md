# MyBatis 源码深挖 ⑥/6 · 动态 SQL：SqlSource、XMLScriptBuilder、ForEachSqlNode、Trim 与 SqlSourceBuilder

**MyBatis 3.5.20 的动态 SQL 不是“把字符串拼好再发 JDBC”，而是四段流水线**：① **`MappedStatement` 持有 `SqlSource`**（`SQLSource` 由 `LanguageDriver.createSqlSource` 在解析 mapper 时生成）；`XMLLanguageDriver` 对 XML `<select>` 的 `XNode` 用 `XMLScriptBuilder.parseScriptNode()`：`parseDynamicTags` 把文本和子节点拼成 `MixedSqlNode`，`isDynamic` 时返回 `DynamicSqlSource`，否则 `RawSqlSource`；对注解字符串（带 `<script>` 时按 XML 解析；否则先 `PropertyParser.parse(script, configuration.getVariables())` 做配置变量 `${}` 替换，再 `new TextSqlNode(script).isDynamic()`）：含动态 `${}` 用 `DynamicSqlSource`，否则用 `RawSqlSource`。`SqlNode` 的 `apply(DynamicContext)` 返回 boolean，`MixedSqlNode` 忽略返回值并按顺序执行所有子节点；`IfSqlNode` 用 OGNL `evaluateBoolean(test,bindings)`，true 时执行内容并返回 true，false 返回 false（`ChooseSqlNode` 正是利用这个返回值找第一个 true 的 `when`，否则执行 `otherwise`/default；`otherwise` 超过一个抛 `BuilderException("Too many default (otherwise) elements in choose statement.")`）。② **`DynamicSqlSource.getBoundSql(parameterObject)` 的核心是五步**：建 `DynamicContext(configuration,parameterObject)`（`bindings` 里预置 `_parameter` 与 `_databaseId`；`sqlBuilder` 是 `StringJoiner(" ")`；parameterObject 非 Map 时包 `MetaObject`，若该类有 TypeHandler 还允许无 getter 时回退原对象）；`rootSqlNode.apply(context)` 产出最终 SQL（`<if>/<choose>/<foreach>/<trim>/<where>/<set>/<bind>` 和 `${}` 都在这里展开）；`SqlSourceBuilder.parse(context.getSql(), parameterType, context.getBindings())` 把 `#{...}` 解析成 `?` 与 `ParameterMapping`，返回 `StaticSqlSource`；`StaticSqlSource.getBoundSql(parameterObject)` 生成 `BoundSql`；最后 `context.getBindings().forEach(boundSql::setAdditionalParameter)` 把动态上下文的所有绑定（`_parameter`、`_databaseId`、`<bind>` 变量、`<foreach>` 的 `__frch_...`、以及残留的 item/index 等）放进 `BoundSql.additionalParameters`——M3 的 `DefaultParameterHandler` 会**优先**从 `additionalParameters` 取值（`hasAdditionalParameter`→`getAdditionalParameter`），因此 `${}` 不产生 `ParameterMapping`，而 `#{__frch_item_0}` 靠 additional 参数取值。③ **`RawSqlSource` 在构造时就把 SQL 解析成 `StaticSqlSource`**：它先把 `rootSqlNode.apply(new DynamicContext(configuration,null))` 得到的静态 SQL 缓存下来（只构造时一次），再 `SqlSourceBuilder.parse(sql, parameterType, new HashMap<>())` 得到参数映射；之后每次 `getBoundSql(parameterObject)` 直接 `sqlSource.getBoundSql`，不再做 `SqlNode.apply`/`SqlSourceBuilder.parse`；代价是 `RawSqlSource` 不能含会随参数变化的动态标签/`${}`（含则走 `DynamicSqlSource`），但参数绑定仍会每次根据 parameterObject 生成 `BoundSql`（`MappedStatement.getBoundSql` 在 3.5.20 也不缓存 BoundSql，只在参数映射为空时回退 `parameterMap` 的映射）。④ **各节点行为**：`TextSqlNode` 用 `GenericTokenParser("${","}",handler)` 扫描文本，`BindingTokenParser` 在 `_parameter` 为简单类型时把 `"value"` 绑定为参数，再 `OgnlCache.getValue(content, bindings)`，null 替换为 `""`（issue #274），可选 `injectionFilter` 正则校验（XML 构造的 `TextSqlNode` 默认无过滤器）；`StaticTextSqlNode` 仅 `appendSql`；`ForEachSqlNode` 用 `ExpressionEvaluator.evaluateIterable(collectionExpression,bindings, nullable)`，支持 `Iterable`、对象数组/基本类型数组（用 `Array.get` 避免基本类型数组 `Arrays.asList` 问题）、`Map`（迭代 `entrySet()`，item=value、index=key），其他抛 `BuilderException("... was not iterable.")`；null 集合且 `nullable=false`（`nullable` 属性默认 `configuration.isNullableOnForEach()`，默认 false）抛 `BuilderException("The expression '...' evaluated to a null value.")`，null 且 nullable=true 或集合为空时直接返回 true（**不输出 open/close**）；每轮用 `PrefixedContext` 惰性加逗号分隔符（只有该轮实际输出非空白 SQL 时才加），`FilteredDynamicContext.appendSql` 用 `GenericTokenParser` 把 `#{item...}`/`#{index...}` 改写为 `#{__frch_item_<i>...}`/`#{__frch_index_<i>...}`，并把 item/index 和对应 `__frch_` 绑定放 `context.bindings`，循环结束删除 item/index（`__frch_` 保留，随 bindings 进入 BoundSql additionalParameters）；`Map.Entry` 时 index=key、item=value；`<foreach>` 的 `open/close` 用原始 context 写入，空集合不输出。`TrimSqlNode` 用 `FilteredDynamicContext` 缓冲内容，结束后 `applyAll()`：trim 后若非空，按大写前缀/后缀覆盖表（`prefixesToOverride`/`suffixesToOverride`，XML 用 `|` 分隔并 `StringTokenizer` 转大写）删除命中项，再插入 `prefix`/`suffix`；`WhereSqlNode` 就是 prefix `WHERE` + 覆盖 `"AND ","OR ","AND\n","OR\n","AND\r","OR\r","AND\t","OR\t"`；`SetSqlNode` 是 prefix `SET` + 前后逗号覆盖（去掉尾逗号，再补 SET）；`VarDeclSqlNode`（`<bind name value>`）执行 `OgnlCache.getValue(expression,bindings)` 后 `context.bind(name,value)`。⑤ **`SqlSourceBuilder` 把 `#{...}` 变成 `?`**：`ParameterMappingTokenHandler.handleToken` 添加 `ParameterMapping` 并返回 `?`；`buildParameterMapping` 用 `ParameterExpression` 解析 `property` 和 `javaType/jdbcType/mode/numericScale/resultMap/typeHandler/jdbcTypeName`（旧式 `#{name:VARCHAR}` 也支持；`expression` 参数在 `SqlSourceBuilder` 里明确抛 `BuilderException("Expression based parameters are not supported yet")`；非法属性抛 `An invalid property ...`）；propertyType 依次看 `additionalParameters` 里 property 类型（`MetaObject.hasGetter/getGetterType`）、`parameterType` 自身有 TypeHandler、`jdbcType=CURSOR`→`ResultSet`、property 为空或 parameterType 是 Map→`Object.class`、否则 `MetaClass.getGetterType(property)`（无 getter→Object.class）；Builder 用该类型构造 `ParameterMapping`，再解析显式 javaType、jdbcType、mode、numericScale、resultMap、typeHandler、jdbcTypeName；`configuration.shrinkWhitespacesInSql=true` 时先折叠空白。⑥ **OGNL**：`ExpressionEvaluator.evaluateBoolean` 把 Boolean 原样返回、Number 用 `BigDecimal.compareTo(0)` 判非零、其他非 null 即 true；`evaluateIterable` 处理 null（nullable 决定抛错或 null）、Iterable、数组、Map entrySet、否则抛错；`OgnlCache.getValue` 用 `Ognl.createDefaultContext(root,MEMBER_ACCESS,CLASS_RESOLVER,null)` + `Ognl.getValue(parseExpression(expression),context,root)`，`expressionCache` 是静态 `ConcurrentHashMap`（按表达式字符串缓存解析后的 `Ognl` 节点），任何 `OgnlException` 包成 `BuilderException("Error evaluating expression '...'. Cause: ...")`；`DynamicContext.ContextMap.get` 先查本轮 bindings，再 `MetaObject.getValue(key)`，简单类型参数（`existsTypeHandler`）无对应 getter 时回退原 parameterObject；`_parameter`/`_databaseId` 两个特殊 key 可由 OGNL 访问；`ProviderSqlSource`（`@SelectProvider` 等）在每次 `getBoundSql` 时新建 provider 实例（非 static 方法）并调用 provider 方法拿 SQL，再交 `languageDriver.createSqlSource` 解析（默认 `provideSql`/`ProviderMethodResolver`，方法重载会抛 `BuilderException`），所以 provider 返回 SQL 的动态解析开销也在每条语句执行时发生。**先纠正七个误区**：① “`#{}` 与 `${}` 只是语法差异，都是拼 SQL”——`#{}` 经 `SqlSourceBuilder` 变成 `?` 并生成 `ParameterMapping`，由 `PreparedStatement` 绑定（M3）；`${}` 由 `TextSqlNode` 用 OGNL 直接替换进 SQL 文本，**不生成参数映射、不做预编译绑定**，用户输入进入 `${}` 有 SQL 注入风险；② “所有 SQL 都每次重新解析”——无动态标签且无 `${}` 是 `RawSqlSource`，构造时解析一次（`RawSqlSource` 的 `getBoundSql` 复用 `StaticSqlSource` 的 SQL/ParameterMappings）；有 `<if>/<foreach>/<bind>/<where>` 等元素或 `${}` 才是 `DynamicSqlSource`，每次 `getBoundSql` 都要 `apply`+`SqlSourceBuilder.parse`；`XMLScriptBuilder` 中**任何元素节点**都会把 `isDynamic=true`（即使仅 `<bind>`），文本节点则看 `TextSqlNode.isDynamic()`（是否含未转义 `${`）；③ “`<foreach>` 的 `#{item}` 会从原参数集合里取”——`ForEachSqlNode` 每轮把 item/index 绑定进 `DynamicContext`，并生成 `__frch_<item>_<uniqueNumber>` 绑定；`FilteredDynamicContext` 把 `#{item}` 改写为 `#{__frch_item_<n>}`，最后 bindings 复制到 `BoundSql.additionalParameters`，M3 的 `DefaultParameterHandler` 先查 additional 再查 parameterObject；④ “`<where>` 只是加上 WHERE/`<set>` 只是加上 SET”——它们都是 `TrimSqlNode` 子类：先缓冲子节点 SQL再去除开头的 AND/OR（Where）或末尾逗号（Set），**内容为空时不会输出 WHERE/SET**；`<trim>` 的自定义前缀/后缀覆盖也只在整个缓冲区 trim 后匹配一次（不处理每行）；⑤ “`<if test>` 只能是 boolean 表达式/任意集合都能 foreach”——`evaluateBoolean` 对 Boolean、Number（非零 true）、其他非 null 为 true；`evaluateIterable` 仅接受 Iterable/数组/Map（Map 迭代 entrySet，index=key、item=value），其他类型抛 `not iterable`；null 集合默认抛 `BuilderException`，`nullable=true` 才返回 null 且不输出 open/close；空集合不输出 open/close；⑥ “`<bind>` 只是局部变量、不会进参数绑定”——`VarDeclSqlNode` 把 OGNL 结果 `bind` 进 DynamicContext，最终随 bindings 进入 `BoundSql.additionalParameters`，所以 `#{name}` 可直接取 bind 值；但 `<bind>` 必须在引用前、且会覆盖同名 parameter/additional 键；⑦ “动态 SQL 与缓存无关/`_parameter` 可用任意键”——动态 SQL 的最终 SQL 决定 M4 的 `CacheKey`（`boundSql.getSql()` 部分），不同 `<if>`/`<foreach>` 分支会得到不同 key；`_parameter`/`_databaseId`/`__frch_*` 都在 `additionalParameters`，且 `DefaultParameterHandler` 优先 additional，**不要**在业务参数里随意用这些前缀/键名；`<bind>`/`<foreach>` 生成的 `ParameterMapping` 的 typeHandler/jdbcType 仍按 M3 的规则解析，不能把动态 SQL 当成完全独立于参数映射的字符串层。

把这条流水线放到一个例子里：`<select id="find" resultType="User">select * from user<where><if test="name != null">and name=#{name}</if><if test="(ids != null and ids.size() > 0)">and id in <foreach collection="ids" item="id" open="(" separator="," close=")">#{id}</foreach></if></where></select>`，参数 `name=null, ids=[1,2]` 时：`XMLScriptBuilder` 因 `<where>`/`<if>`/`<foreach>` 生成 `DynamicSqlSource`；`DynamicContext` 初始 `_parameter` 为 ParamMap/参数对象，`<if>` 第一个 false 返回 false 不写 SQL，第二个 true 写 `and id in `；`<foreach>` 生成 `(#{__frch_id_0}, #{__frch_id_1})` 并在 bindings 存 `__frch_id_0=1`、`__frch_id_1=2`；`<where>` 缓冲后去掉开头 `and `、加 `WHERE `；`SqlSourceBuilder` 把两个 `#{}` 转为 `?` 并生成两条 `ParameterMapping(property=__frch_id_0/1)`；最终 `BoundSql` 的 `additionalParameters` 带 `__frch_id_0/1`（还带 `_parameter`/`_databaseId`），`DefaultParameterHandler` 对每个 `?` 先查 additional；同一 SQL 换成 `ids=[]` 则 foreach 直接 return、`<where>` 空内容不加 WHERE，最终 SQL 可能整段不同，M4 的 CacheKey 自然不同。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MyBatis 子系列 6 篇（核心 5 + 扩展 1），本文第 6 篇（核心）：动态 SQL。源码锁定 **MyBatis 3.5.20**（tag `mybatis-3.5.20`，tag 对象 `371741f3cbdb15c17d1c460e973b6d43d3aa837b`，commit `2b294fac36063924d29b79f3400264bcaa0771e0`）。M1 Mapper 代理；M2 SqlSession/Executor；M3 StatementHandler/参数/结果映射（扩展）；M4 一级/二级缓存；M5 插件/拦截器链；M6 动态 SQL（MyBatis 子系列完结）。
>
> **先纠正七个误区**：① `#{}` 是 `?`+`ParameterMapping`+PreparedStatement 绑定（M3），`${}` 是 OGNL 文本替换、无参数映射、可注入；② 无动态标签/`${}` 用 `RawSqlSource`（构造时解析一次），动态标签/`${}` 用 `DynamicSqlSource`（每次 `getBoundSql` 重新 apply+parse）；③ `<foreach>` 的 item/index 通过 `__frch_<item>_<n>` 绑定 + additionalParameters 取值，每轮自动生成，不是直接从集合取；④ `<where>`/`<set>` 是 `TrimSqlNode` 子类，内容为空不输出，分别去开头 AND/OR、去尾逗号；⑤ `<if test>` 的 Number 非零为 true、其他非 null true；foreach 支持 Iterable/数组/Map，null 默认抛错、`nullable=true` 才静默；⑥ `<bind>` 绑定进入 additionalParameters 并被 `DefaultParameterHandler` 优先读取；⑦ 动态 SQL 影响 M4 CacheKey，且 `_parameter/_databaseId/__frch_` 与 additional 的优先规则会覆盖参数，动态 SQL 不能绕过参数映射/cache/result 映射。

---

## 一、SqlSource：Dynamic、Raw、Static 与 XML/注解入口

![MyBatis dynamic SQL source pipeline](06-动态SQL-figs/fig1-dynamic-sql.png)

`SqlSource` 只有一个方法 `BoundSql getBoundSql(Object parameterObject)`；`DynamicSqlSource` 每次动态展开并解析 `#{}`，`RawSqlSource` 构造时把 `rootSqlNode` 静态求值并预解析 `#{}`，两者最终都转成 `StaticSqlSource`（持有 sql、parameterMappings、configuration）；`XMLLanguageDriver` 的 `createSqlSource` 决定走 `XMLScriptBuilder`（XNode/XML 脚本）还是 `TextSqlNode` 判定（注解字符串），注解字符串先 `PropertyParser.parse` 把已知配置变量 `${}` 替换为配置值，再判断是否还有动态 `${`（`TextSqlNode.isDynamic()`）——注意这一步让注解里 `${}` 可能是**配置属性**（配置变量有同名 key 时）而不是运行时参数，容易混淆：

```java
/**
 * Represents the content of a mapped statement read from an XML file or an annotation. It creates the SQL that will be
 * passed to the database out of the input parameter received from the user.
 *
 * @author Clinton Begin
 */
public interface SqlSource {

  BoundSql getBoundSql(Object parameterObject);

}
```

```java
  @Override
  public BoundSql getBoundSql(Object parameterObject) {
    DynamicContext context = new DynamicContext(configuration, parameterObject);
    rootSqlNode.apply(context);
    SqlSourceBuilder sqlSourceParser = new SqlSourceBuilder(configuration);
    Class<?> parameterType = parameterObject == null ? Object.class : parameterObject.getClass();
    SqlSource sqlSource = sqlSourceParser.parse(context.getSql(), parameterType, context.getBindings());
    BoundSql boundSql = sqlSource.getBoundSql(parameterObject);
    context.getBindings().forEach(boundSql::setAdditionalParameter);
    return boundSql;
  }
```

```java
  public RawSqlSource(Configuration configuration, SqlNode rootSqlNode, Class<?> parameterType) {
    this(configuration, getSql(configuration, rootSqlNode), parameterType);
  }

  public RawSqlSource(Configuration configuration, String sql, Class<?> parameterType) {
    SqlSourceBuilder sqlSourceParser = new SqlSourceBuilder(configuration);
    Class<?> clazz = parameterType == null ? Object.class : parameterType;
    sqlSource = sqlSourceParser.parse(sql, clazz, new HashMap<>());
  }

  private static String getSql(Configuration configuration, SqlNode rootSqlNode) {
    DynamicContext context = new DynamicContext(configuration, null);
    rootSqlNode.apply(context);
    return context.getSql();
  }

  @Override
  public BoundSql getBoundSql(Object parameterObject) {
    return sqlSource.getBoundSql(parameterObject);
  }
```

```java
  @Override
  public SqlSource createSqlSource(Configuration configuration, String script, Class<?> parameterType) {
    // issue #3
    if (script.startsWith("<script>")) {
      XPathParser parser = new XPathParser(script, false, configuration.getVariables(), new XMLMapperEntityResolver());
      return createSqlSource(configuration, parser.evalNode("/script"), parameterType);
    }
    // issue #127
    script = PropertyParser.parse(script, configuration.getVariables());
    TextSqlNode textSqlNode = new TextSqlNode(script);
    if (textSqlNode.isDynamic()) {
      return new DynamicSqlSource(configuration, textSqlNode);
    } else {
      return new RawSqlSource(configuration, script, parameterType);
    }
  }
```

`RawSqlSource` 的 `getSql` 使用 `new DynamicContext(configuration, null)` 执行 `rootSqlNode.apply` 后 `context.getSql()`：因为是非动态路径，`rootSqlNode` 通常是 `MixedSqlNode` + `StaticTextSqlNode`，`getSql` 只做一次 trim；构造器随后用 `SqlSourceBuilder.parse(sql,parameterType,new HashMap<>())` 得到 `StaticSqlSource`，所以 `<select id="x">select * from user where id=#{id}</select>`（没有任何动态标签/`${}`）会在 mapper 解析期生成 `RawSqlSource`，每次执行只构造 BoundSql 并绑定参数，不再做 SQL 文本解析。`${}`/动态标签一出现（哪怕只是 `<bind>` 或 `<if test="false">`）就由 `DynamicSqlSource` 承担，每次 `getBoundSql` 都新建 `DynamicContext`、`apply`、`SqlSourceBuilder.parse`，最后把 bindings 复制进 `BoundSql.additionalParameters`。注解 `<script>` 路径由 `XMLLanguageDriver` 调 `XMLScriptBuilder`（`createSqlSource(XNode)`），普通字符串路径用 `PropertyParser`+`TextSqlNode`；`ProviderSqlSource`（`@SelectProvider`/`@UpdateProvider` 等）在每次 `getBoundSql` 时调用 provider 方法生成 SQL，再由默认 `languageDriver` 解析成 `SqlSource`，provider 方法默认名 `provideSql` 或由 `ProviderMethodResolver` 解析，返回 `CharSequence`，重载/找不到方法会抛 `BuilderException`。

再看 `RawSqlSource` 和 `StaticSqlSource`：`RawSqlSource` 的 `sqlSource` 字段实际是构造时 `SqlSourceBuilder.parse` 返回的 `StaticSqlSource`；`getBoundSql(parameterObject)` 一行委托给它，`StaticSqlSource.getBoundSql` 只是 `new BoundSql(configuration, sql, parameterMappings, parameterObject)`——SQL 字符串与参数映射列表在启动时固定，`parameterObject` 与 `additionalParameters` 每次重建；`ParameterMapping` 里的 `javaType/jdbcType/typeHandler` 也在启动时解析好。`DynamicSqlSource` 的 `context.getBindings()` 包括 `_parameter`/`_databaseId`、XML `<bind>` 变量、foreach 生成的 `__frch_*`（以及未 remove 干净的 item/index 等），通过 `forEach(boundSql::setAdditionalParameter)` 复制到 BoundSql；`BoundSql` 的 `additionalParameters` 是以 `MetaObject` 包装的 Map。`SqlSourceBuilder` 用 `GenericTokenParser("#{","}",handler)`，所以 `${}` 不会被它转换（那是 TextSqlNode 的事）；`${}` 与 `#{}` 混写时通常是 `${}` 先展开成文本、再对结果做 `#{}` 的 parse——例如 `${prefix}name=#{name}`，TextSqlNode 先把 `${prefix}` 替换成静态文本（用户输入会被直接拼进 SQL），然后 SqlSourceBuilder 再把 `#{name}` 变 `?`；`${}` 的值若包含 `#{...}` 文本不会二次解析成参数，这是一个易误用的边界。

## 二、XMLScriptBuilder：文本与节点树

`XMLScriptBuilder` 在构造时注册 `NodeHandler`：`trim/where/set/foreach/if/choose/when/otherwise/bind`；`parseScriptNode` 用 `parseDynamicTags(context)` 得到 `MixedSqlNode`，`isDynamic` 为 true 返回 `DynamicSqlSource`，否则 `RawSqlSource`；`parseDynamicTags` 遍历 XML 子节点：CDATA/TEXT 节点新建 `TextSqlNode(data)`，若 `isDynamic()`（扫描到未转义 `${`）就加入并置 `isDynamic=true`，否则包 `StaticTextSqlNode`；ELEMENT 节点按标签名找 handler，未知标签抛 `BuilderException("Unknown element <...> in SQL statement.")`，任何元素节点都会置 `isDynamic=true`（`<bind>` 也算动态）；`<choose>` 的 `ChooseHandler` 把 `when`（复用 `IfHandler` 生成 `IfSqlNode`）与 `otherwise`（`OtherwiseHandler` 生成 `MixedSqlNode`）分开，最后只允许 0/1 个 `otherwise`，超过一个抛 `BuilderException("Too many default (otherwise) elements in choose statement.")`；`<foreach>` handler 读取 `collection/nullable/item/index/open/close/separator`，`<bind>` 读取 `name/value`，`<if>/<when>` 读取 `test`：

```java
  public SqlSource parseScriptNode() {
    MixedSqlNode rootSqlNode = parseDynamicTags(context);
    SqlSource sqlSource;
    if (isDynamic) {
      sqlSource = new DynamicSqlSource(configuration, rootSqlNode);
    } else {
      sqlSource = new RawSqlSource(configuration, rootSqlNode, parameterType);
    }
    return sqlSource;
  }

  protected MixedSqlNode parseDynamicTags(XNode node) {
    List<SqlNode> contents = new ArrayList<>();
    NodeList children = node.getNode().getChildNodes();
    for (int i = 0; i < children.getLength(); i++) {
      XNode child = node.newXNode(children.item(i));
      if (child.getNode().getNodeType() == Node.CDATA_SECTION_NODE || child.getNode().getNodeType() == Node.TEXT_NODE) {
        String data = child.getStringBody("");
        TextSqlNode textSqlNode = new TextSqlNode(data);
        if (textSqlNode.isDynamic()) {
          contents.add(textSqlNode);
          isDynamic = true;
        } else {
          contents.add(new StaticTextSqlNode(data));
        }
      } else if (child.getNode().getNodeType() == Node.ELEMENT_NODE) { // issue #628
        String nodeName = child.getNode().getNodeName();
        NodeHandler handler = nodeHandlerMap.get(nodeName);
        if (handler == null) {
          throw new BuilderException("Unknown element <" + nodeName + "> in SQL statement.");
        }
        handler.handleNode(child, contents);
        isDynamic = true;
      }
    }
    return new MixedSqlNode(contents);
  }
```

```java
  private class ForEachHandler implements NodeHandler {
    public ForEachHandler() {
      // Prevent Synthetic Access
    }

    @Override
    public void handleNode(XNode nodeToHandle, List<SqlNode> targetContents) {
      MixedSqlNode mixedSqlNode = parseDynamicTags(nodeToHandle);
      String collection = nodeToHandle.getStringAttribute("collection");
      Boolean nullable = nodeToHandle.getBooleanAttribute("nullable");
      String item = nodeToHandle.getStringAttribute("item");
      String index = nodeToHandle.getStringAttribute("index");
      String open = nodeToHandle.getStringAttribute("open");
      String close = nodeToHandle.getStringAttribute("close");
      String separator = nodeToHandle.getStringAttribute("separator");
      ForEachSqlNode forEachSqlNode = new ForEachSqlNode(configuration, mixedSqlNode, collection, nullable, index, item,
          open, close, separator);
      targetContents.add(forEachSqlNode);
    }
  }

  private class IfHandler implements NodeHandler {
    public IfHandler() {
      // Prevent Synthetic Access
    }

    @Override
    public void handleNode(XNode nodeToHandle, List<SqlNode> targetContents) {
      MixedSqlNode mixedSqlNode = parseDynamicTags(nodeToHandle);
      String test = nodeToHandle.getStringAttribute("test");
      IfSqlNode ifSqlNode = new IfSqlNode(mixedSqlNode, test);
      targetContents.add(ifSqlNode);
    }
  }
```

`TextSqlNode.isDynamic()` 用 `GenericTokenParser("${","}",DynamicCheckerTokenParser)` 检查；`apply` 用 `BindingTokenParser`：当 `bindings.get("_parameter")` 非 null 且是 `SimpleTypeRegistry.isSimpleType` 时，额外把 `"value"` 绑定为参数（`${value}`/`#{value}` 对单简单参数）；`OgnlCache.getValue(content, bindings)` 求值，null → `""`；`injectionFilter` 存在时校验并抛 `ScriptingException("Invalid input. Please conform to regex...")`（`TextSqlNode(String)` 构造的过滤为 null，XML 路径默认没有过滤器，**不要以为 3.5.20 默认阻止 `${}` 注入**）。`IfSqlNode.apply` 用 `ExpressionEvaluator.evaluateBoolean(test,bindings)`，true 执行 contents 并返回 true，false 返回 false；`ChooseSqlNode` 依次 `apply` 每个 `IfSqlNode`，第一个返回 true 即返回，全部 false 时若有 `defaultSqlNode`（otherwise）执行并返回 true，否则 false；`MixedSqlNode` 无条件执行所有子节点并总是返回 true：

```java
  public boolean isDynamic() {
    DynamicCheckerTokenParser checker = new DynamicCheckerTokenParser();
    GenericTokenParser parser = createParser(checker);
    parser.parse(text);
    return checker.isDynamic();
  }

  @Override
  public boolean apply(DynamicContext context) {
    GenericTokenParser parser = createParser(new BindingTokenParser(context, injectionFilter));
    context.appendSql(parser.parse(text));
    return true;
  }

  private GenericTokenParser createParser(TokenHandler handler) {
    return new GenericTokenParser("${", "}", handler);
  }
```

```java
  @Override
  public boolean apply(DynamicContext context) {
    if (evaluator.evaluateBoolean(test, context.getBindings())) {
      contents.apply(context);
      return true;
    }
    return false;
  }
```

```java
  @Override
  public boolean apply(DynamicContext context) {
    for (SqlNode sqlNode : ifSqlNodes) {
      if (sqlNode.apply(context)) {
        return true;
      }
    }
    if (defaultSqlNode != null) {
      defaultSqlNode.apply(context);
      return true;
    }
    return false;
  }
```

XML 文本节点的空白与拼接：`XMLScriptBuilder.parseDynamicTags` 对每个 TEXT/CDATA 节点调用 `child.getStringBody("")`，再生成 `StaticTextSqlNode`/`TextSqlNode`；`DynamicContext.appendSql` 用 `StringJoiner(" ")`，所以相邻文本/节点之间会补一个空格，最后 `getSql().trim()` 去掉首尾空白；`MixedSqlNode.apply` 递归执行 `contents.forEach(node -> node.apply(context))` 并忽略返回值，`TrimSqlNode` 的缓冲/`ForEachSqlNode` 的 PrefixedContext 又各自处理内部空白，最终 SQL 通常能保持可读，但条件片段之间的空格/逗号（尤其 `<foreach>` separator、`<set>` 后缀逗号）仍要自己控制；XML 中的 `&lt;`/`&gt;`/`&amp;` 在 XML 解析后变为 `< > &`，`<if test="a &gt; 0 and b != null">` 是常见写法，`<` 直接写会被 XML 解析器当标签起始；CDATA 可包住含 `<` 的片段，但 CDATA 仍是文本节点，若包含 `${}` 仍会被 `TextSqlNode` 当动态文本（除非转义）；`<select>` 里如果只有纯文本和 `#{}` 没有元素节点，`isDynamic` 为 false，生成 `RawSqlSource`，否则整个 statement 走 `DynamicSqlSource`（哪怕某个 `<if test="false">` 实际不输出任何 SQL）。

## 三、ForEachSqlNode：集合、索引、分隔符与 `__frch_`

`ForEachSqlNode` 的字段：`collectionExpression`、`nullable`（`@since 3.5.9`；XML `nullable` 属性缺省时 `apply` 用 `Optional.ofNullable(nullable).orElseGet(configuration::isNullableOnForEach)`，`Configuration.nullableOnForEach` 默认 false）、`index`、`item`、`open`、`close`、`separator`、`contents`、`configuration`；`ITEM_PREFIX="__frch_"`。`apply`：`evaluateIterable(collectionExpression,bindings,nullable)`；null 或空迭代器直接返回 true（不输出 open/close/separator；null 且 nullable=false 在 `evaluateIterable` 内抛 `BuilderException`）；先 `applyOpen(context)`；每轮构造 `PrefixedContext(context, first || separator==null ? "" : separator)`，取 `uniqueNumber=context.getUniqueNumber()`（递增计数器），`o instanceof Map.Entry` 时 index=entry.key、item=entry.value，否则 index=i、item=o；`applyIndex` 绑定 index 和 `__frch_<index>_<n>`，`applyItem` 绑定 item 和 `__frch_<item>_<n>`；子节点 `contents.apply(new FilteredDynamicContext(...))`；`first` 更新为 `!prefixedContext.isPrefixApplied()`（该轮没有输出 SQL 则仍视为第一轮，后续内容才放分隔符）；恢复 context、i++；结束后 `applyClose`，从 bindings 移除 item/index（`__frch_` 保留）；`item`/`index` 属性为空时只绑定存在的名字，`Map.Entry` 的 index 不是数字而是 key：

```java
  @Override
  public boolean apply(DynamicContext context) {
    Map<String, Object> bindings = context.getBindings();
    final Iterable<?> iterable = evaluator.evaluateIterable(collectionExpression, bindings,
        Optional.ofNullable(nullable).orElseGet(configuration::isNullableOnForEach));
    if (iterable == null || !iterable.iterator().hasNext()) {
      return true;
    }
    boolean first = true;
    applyOpen(context);
    int i = 0;
    for (Object o : iterable) {
      DynamicContext oldContext = context;
      if (first || separator == null) {
        context = new PrefixedContext(context, "");
      } else {
        context = new PrefixedContext(context, separator);
      }
      int uniqueNumber = context.getUniqueNumber();
      // Issue #709
      if (o instanceof Map.Entry) {
        @SuppressWarnings("unchecked")
        Map.Entry<Object, Object> mapEntry = (Map.Entry<Object, Object>) o;
        applyIndex(context, mapEntry.getKey(), uniqueNumber);
        applyItem(context, mapEntry.getValue(), uniqueNumber);
      } else {
        applyIndex(context, i, uniqueNumber);
        applyItem(context, o, uniqueNumber);
      }
```

```java
      contents.apply(new FilteredDynamicContext(configuration, context, index, item, uniqueNumber));
      if (first) {
        first = !((PrefixedContext) context).isPrefixApplied();
      }
      context = oldContext;
      i++;
    }
    applyClose(context);
    context.getBindings().remove(item);
    context.getBindings().remove(index);
    return true;
  }
```

```java
  private void applyIndex(DynamicContext context, Object o, int i) {
    if (index != null) {
      context.bind(index, o);
      context.bind(itemizeItem(index, i), o);
    }
  }

  private void applyItem(DynamicContext context, Object o, int i) {
    if (item != null) {
      context.bind(item, o);
      context.bind(itemizeItem(item, i), o);
    }
  }

  private void applyOpen(DynamicContext context) {
    if (open != null) {
      context.appendSql(open);
    }
  }

  private void applyClose(DynamicContext context) {
    if (close != null) {
      context.appendSql(close);
    }
  }

  private static String itemizeItem(String item, int i) {
    return ITEM_PREFIX + item + "_" + i;
  }
```

`FilteredDynamicContext.appendSql` 用 `GenericTokenParser("#{","}",handler)` 处理每个 token：先尝试 `content.replaceFirst("^\\s*" + item + "(?![^.,:\\s])", itemizeItem(item,index))`，即 token 开头（允许前导空白）的 item 后若为 `.`、`,`、`:`、空白或结尾，就替换成 `__frch_item_n`（所以 `#{item.id,jdbcType=BIGINT}` 会变成 `#{__frch_item_0.id,jdbcType=BIGINT}`）；若 item 未替换，再尝试用 index 做同样替换（`__frch_index_n`）；最后把改写后的 `#{...}` 交给 `delegate.appendSql`；`delegate` 是当前轮 `PrefixedContext`，其 `appendSql` 在第一次收到非空白 SQL 时追加 separator 并置 `prefixApplied=true`；`bindings/bind/uniqueNumber` 都委托回上一层/基础 context，所以嵌套 `<foreach>` 的 `__frch_` 和 `<bind>` 仍进入同一个 bindings。`ForEachSqlNode` 本身不生成 SQL 集合，最终 `DynamicSqlSource` 把 bindings 全量写入 `BoundSql.additionalParameters`（含 `_parameter`、`_databaseId`、`__frch_*`、`<bind>` 变量），M3 的 `DefaultParameterHandler` 先查 `hasAdditionalParameter` 再取参数对象：

```java
    @Override
    public Map<String, Object> getBindings() {
      return delegate.getBindings();
    }

    @Override
    public void bind(String name, Object value) {
      delegate.bind(name, value);
    }

    @Override
    public String getSql() {
      return delegate.getSql();
    }

    @Override
    public void appendSql(String sql) {
      GenericTokenParser parser = new GenericTokenParser("#{", "}", content -> {
        String newContent = content.replaceFirst("^\\s*" + item + "(?![^.,:\\s])", itemizeItem(item, index));
        if (itemIndex != null && newContent.equals(content)) {
          newContent = content.replaceFirst("^\\s*" + itemIndex + "(?![^.,:\\s])", itemizeItem(itemIndex, index));
        }
        return "#{" + newContent + "}";
      });

      delegate.appendSql(parser.parse(sql));
    }

    @Override
    public int getUniqueNumber() {
      return delegate.getUniqueNumber();
    }

  }
```

```java
    @Override
    public Map<String, Object> getBindings() {
      return delegate.getBindings();
    }

    @Override
    public void bind(String name, Object value) {
      delegate.bind(name, value);
    }

    @Override
    public void appendSql(String sql) {
      if (!prefixApplied && sql != null && sql.trim().length() > 0) {
        delegate.appendSql(prefix);
        prefixApplied = true;
      }
      delegate.appendSql(sql);
    }

    @Override
    public String getSql() {
      return delegate.getSql();
    }

    @Override
    public int getUniqueNumber() {
      return delegate.getUniqueNumber();
    }
```

`<foreach>` 的 SQL 示例与边界：`<foreach collection="ids" item="id" index="idx" open="(" separator="," close=")">#{id}</foreach>` 对 `[10,20]` 产出 `(?, ?)`，映射 property 为 `__frch_id_0`、`__frch_id_1`（open/close 写在 SQL 文本里，不是绑定值）；若同时写 `#{idx}` 会产出 `#{__frch_idx_0}`（索引从 0 开始的整数）；`ids` 为 `java.util.Map` 时遍历 entrySet，`item` 是 value、`index` 是 key；`ids` 为数组（含 `int[]` 基本数组）由 `evaluateIterable` 用 `Array.get` 包装成 List，迭代结果；`<foreach>` 内 `<if>` 为空时该轮不输出 SQL，`PrefixedContext` 保证不会留下多余 separator；`<foreach>` 嵌套 `<foreach>` 时内层用外层 item 构造集合表达式（例如 `item.subIds`），内层 `__frch_` 后缀继续用 `getUniqueNumber` 递增，外层/内层 item/index 在 bindings 中并存，内层结束后 remove 内层 item/index，外层还在；`<foreach>` 的 item/index 变量在循环结束后被 `remove`，循环外再写 `#{id}` 会回落到原始参数对象（可能为 null 或 Parameter 'id' not found），所以不要依赖循环变量在块外继续可用；`collection` 表达式若引用了不存在的属性，`OgnlCache.getValue` 通常返回 null（随后按 `nullable` 规则抛错/跳过），`@Param("ids")` 后用 `ids`、单个集合参数且未命名时 MyBatis 会包成 `collection`/`list`/`array`（M1）等 key，要按 M1 的 `ParamNameResolver` 规则写。

## 四、TrimSqlNode、WhereSqlNode、SetSqlNode 与 VarDeclSqlNode

`TrimSqlNode.apply` 创建 `FilteredDynamicContext`，子节点写入其 `sqlBuffer`（不直接写 delegate）；子节点执行完后 `applyAll()`：先 `trim()`，若非空则 `applyPrefix`、`applySuffix`，最后 `delegate.appendSql(buffer)`；`prefixesToOverride/suffixesToOverride` 在构造时由 `parseOverrides` 用 `StringTokenizer(...,"|")` 切分并转大写；`applyPrefix` 对**整个已 trim SQL 的大写**做 `startsWith`，命中第一个 override 就 `sql.delete(0,toRemove.trim().length())`，再在开头插 `prefix + " "`；`applySuffix` 对整串 `endsWith` 或 `endsWith(toRemove.trim())` 命中就删尾部，再追加 `" " + suffix`；prefix/suffix 只应用一次；`FilteredDynamicContext.getBindings/bind/getUniqueNumber` 委托 delegate、`getSql` 也委托但 `appendSql` 缓冲——嵌套 `<foreach>`/`<bind>` 仍能共享 bindings/唯一号：

```java
    public void applyAll() {
      sqlBuffer = new StringBuilder(sqlBuffer.toString().trim());
      String trimmedUppercaseSql = sqlBuffer.toString().toUpperCase(Locale.ENGLISH);
      if (trimmedUppercaseSql.length() > 0) {
        applyPrefix(sqlBuffer, trimmedUppercaseSql);
        applySuffix(sqlBuffer, trimmedUppercaseSql);
      }
      delegate.appendSql(sqlBuffer.toString());
    }

    @Override
    public Map<String, Object> getBindings() {
      return delegate.getBindings();
    }

    @Override
    public void bind(String name, Object value) {
      delegate.bind(name, value);
    }

    @Override
    public int getUniqueNumber() {
      return delegate.getUniqueNumber();
    }

    @Override
    public void appendSql(String sql) {
      sqlBuffer.append(sql);
    }

```

```java
    private void applyPrefix(StringBuilder sql, String trimmedUppercaseSql) {
      if (prefixApplied) {
        return;
      }
      prefixApplied = true;
      if (prefixesToOverride != null) {
        prefixesToOverride.stream().filter(trimmedUppercaseSql::startsWith).findFirst()
            .ifPresent(toRemove -> sql.delete(0, toRemove.trim().length()));
      }
      if (prefix != null) {
        sql.insert(0, " ").insert(0, prefix);
      }
    }

    private void applySuffix(StringBuilder sql, String trimmedUppercaseSql) {
      if (suffixApplied) {
        return;
      }
      suffixApplied = true;
      if (suffixesToOverride != null) {
        suffixesToOverride.stream()
            .filter(toRemove -> trimmedUppercaseSql.endsWith(toRemove) || trimmedUppercaseSql.endsWith(toRemove.trim()))
            .findFirst().ifPresent(toRemove -> {
              int start = sql.length() - toRemove.trim().length();
              int end = sql.length();
              sql.delete(start, end);
            });
      }
      if (suffix != null) {
        sql.append(" ").append(suffix);
      }
    }
```

`WhereSqlNode extends TrimSqlNode`，构造 `super(...,"WHERE", prefixList, null, null)`，`prefixList` 为 `AND `、`OR `、`AND\n`、`OR\n`、`AND\r`、`OR\r`、`AND\t`、`OR\t`；`SetSqlNode` 构造 `super(...,"SET", COMMA, null, COMMA)`（前缀覆盖逗号、后缀覆盖逗号；空内容同样不输出）；`VarDeclSqlNode`（`<bind name="x" value="..."/>`）执行 `OgnlCache.getValue(expression, context.getBindings())` 后 `context.bind(name,value)`，绑定值随 DynamicContext bindings 进入 BoundSql additionalParameters；因此 `<bind name="pattern" value="'%' + name + '%'"/>` 后 `#{pattern}` 在 `DefaultParameterHandler` 的 additional 分支直接取到值，且 `<bind>` 必须在引用之前；`<bind>` 可引用 `_parameter`、`_databaseId`、之前 bind/`__frch_`（但不能引用后面才绑定或 foreach 中尚未生成的变量）；`<where>`/`<set>` 与 `<trim>` 的“空内容不输出”行为是动态 SQL 少写 `WHERE 1=1`/避免尾逗号的关键，但 `<where>` 只去掉**开头**的 AND/OR，条件里写在中间/括号里的逻辑仍需自己保证合法；`<trim prefix="WHERE" prefixOverrides="AND |OR ">` 可自定义覆盖（`|` 分隔），`suffixOverrides` 用于去尾逗号等。

`<where>`/`<set>`/`<trim>` 的典型写法：`<update>update user<set><if test="name != null">name=#{name},</if><if test="age != null">age=#{age},</if></set> where id=#{id}</update>`，两个 `<if>` 都 write 时缓冲为 ` name=?, age=?, `，`<set>` 去尾逗号后加 `SET `，得到 `update user SET name=?, age=? where id=?`；只有一个 `<if>` 为 true 也正确去掉其尾逗号；两个都为 false 时 `<set>` 输出空，SQL 变成 `update user where id=?`（不合法），这类“全空 SET”需要在业务层校验或另写 SQL，动态 SQL 本身不能保证语义合法。`<where>` 同理：所有条件都 false 时只输出 `select ... from user`，不加 WHERE；第一个 `<if>` 为 true 且写 `and name=?` 时 `<where>` 去掉 `and ` 并加 `WHERE `；如果写 `where 1=1` 再加 `<if>` 写 `and ...`，`<where>` 的 prefixOverrides 不匹配 `1=1`（它只去掉开头的 AND/OR，不处理 WHERE 关键字），这时不要同时套 `<where>`，应直接写 `WHERE 1=1` 或调整成 `<where>` 内不带 `1=1`。`<trim prefix="(" suffix=")" suffixOverrides=",">` 适合 `insert into t(...) values <trim prefix="(" suffix=")" suffixOverrides=",)">...` 这类值列表；`<bind name="likeName" value="'%' + name + '%'"/>` 后用 `name like #{likeName}`，注意 XML 属性引号嵌套（`value="'%' + name + '%'"` 外层双引号、内层单引号），`<bind>` 的 OGNL 求值失败会抛 `BuilderException`。

## 五、DynamicContext、ContextMap 与 OGNL

`DynamicContext` 构造：`parameterObject != null && !(parameterObject instanceof Map)` 时建 `MetaObject` 并检查 `configuration.getTypeHandlerRegistry().hasTypeHandler(parameterObject.getClass())`，得到 `ContextMap(metaObject, existsTypeHandler)`；parameterObject 为 Map 或 null 时 `ContextMap(null,false)`；随后 `bindings.put("_parameter", parameterObject)`、`bindings.put("_databaseId", configuration.getDatabaseId())`。`bind` 直接 put；`appendSql` 用 `StringJoiner(" ")` 添加；`getSql()` 返回 `toString().trim()`；`getUniqueNumber()` 返回当前 `uniqueNumber++`（供 foreach 生成 `__frch_` 后缀，保证每个 `<foreach>` 迭代/嵌套唯一）；`ContextMap` 继承 `HashMap`，`get(key)` 先 `super.containsKey` 再取值，否则 `parameterMetaObject==null` 返回 null；`fallbackParameterObject`（简单类型且有 TypeHandler）且 `!metaObject.hasGetter(key)` 时返回 `parameterMetaObject.getOriginalObject()`，否则 `metaObject.getValue(key)`（`get` 不修改 map，issue #61）；还注册 `OgnlRuntime.setPropertyAccessor(ContextMap.class,new ContextAccessor())`，`ContextAccessor.getProperty` 先 `map.get(name)`/containsKey，若没有且 `_parameter` 是 Map 则从参数 Map 取；`_parameter` 是原始参数对象（简单类型时 TextSqlNode 还绑定 `value`）；`_databaseId` 来自 `configuration.getDatabaseId()`，支持 `databaseId` 多数据库 SQL：

```java
  public static final String PARAMETER_OBJECT_KEY = "_parameter";
  public static final String DATABASE_ID_KEY = "_databaseId";

  static {
    OgnlRuntime.setPropertyAccessor(ContextMap.class, new ContextAccessor());
  }

  private final ContextMap bindings;
  private final StringJoiner sqlBuilder = new StringJoiner(" ");
  private int uniqueNumber;

  public DynamicContext(Configuration configuration, Object parameterObject) {
    if (parameterObject != null && !(parameterObject instanceof Map)) {
      MetaObject metaObject = configuration.newMetaObject(parameterObject);
      boolean existsTypeHandler = configuration.getTypeHandlerRegistry().hasTypeHandler(parameterObject.getClass());
      bindings = new ContextMap(metaObject, existsTypeHandler);
    } else {
      bindings = new ContextMap(null, false);
    }
    bindings.put(PARAMETER_OBJECT_KEY, parameterObject);
    bindings.put(DATABASE_ID_KEY, configuration.getDatabaseId());
  }
```

```java
  public void bind(String name, Object value) {
    bindings.put(name, value);
  }

  public void appendSql(String sql) {
    sqlBuilder.add(sql);
  }

  public String getSql() {
    return sqlBuilder.toString().trim();
  }

  public int getUniqueNumber() {
    return uniqueNumber++;
  }
```

```java
  static class ContextMap extends HashMap<String, Object> {
    private static final long serialVersionUID = 2977601501966151582L;
    private final MetaObject parameterMetaObject;
    private final boolean fallbackParameterObject;

    public ContextMap(MetaObject parameterMetaObject, boolean fallbackParameterObject) {
      this.parameterMetaObject = parameterMetaObject;
      this.fallbackParameterObject = fallbackParameterObject;
    }

    @Override
    public Object get(Object key) {
      String strKey = (String) key;
      if (super.containsKey(strKey)) {
        return super.get(strKey);
      }

      if (parameterMetaObject == null) {
        return null;
      }

      if (fallbackParameterObject && !parameterMetaObject.hasGetter(strKey)) {
        return parameterMetaObject.getOriginalObject();
      }
      // issue #61 do not modify the context when reading
      return parameterMetaObject.getValue(strKey);
    }
  }
```

`ExpressionEvaluator.INSTANCE` 是静态单例；`evaluateBoolean`：Boolean 返回其值，Number 用 `new BigDecimal(String.valueOf(value)).compareTo(BigDecimal.ZERO) != 0`，其他 `value != null`；`evaluateIterable`：`OgnlCache.getValue(expression,parameterObject)` 为 null 时 nullable=true 返回 null、否则抛 `BuilderException("The expression '...' evaluated to a null value.")`；Iterable 直接返回；`value.getClass().isArray()` 用 `Array.getLength`/`Array.get` 逐项加入 `ArrayList`（支持 `int[]` 等基本数组）；`value instanceof Map` 返回 `entrySet()`；否则抛 `BuilderException("Error evaluating expression '...'. Return value (...) was not iterable.")`。`OgnlCache.getValue` 每次创建 `OgnlContext`（共享 `OgnlMemberAccess`/`OgnlClassResolver`），`parseExpression` 从静态 `ConcurrentHashMap` 取或用 `Ognl.parseExpression` 并 put（按表达式字符串缓存 AST，不按参数），`Ognl.getValue` 求值；`OgnlException` 包 `BuilderException("Error evaluating expression '...'. Cause: ...")`：

```java
  public boolean evaluateBoolean(String expression, Object parameterObject) {
    Object value = OgnlCache.getValue(expression, parameterObject);
    if (value instanceof Boolean) {
      return (Boolean) value;
    }
    if (value instanceof Number) {
      return new BigDecimal(String.valueOf(value)).compareTo(BigDecimal.ZERO) != 0;
    }
    return value != null;
  }
```

```java
  public Iterable<?> evaluateIterable(String expression, Object parameterObject, boolean nullable) {
    Object value = OgnlCache.getValue(expression, parameterObject);
    if (value == null) {
      if (nullable) {
        return null;
      }
      throw new BuilderException("The expression '" + expression + "' evaluated to a null value.");
    }
    if (value instanceof Iterable) {
      return (Iterable<?>) value;
    }
    if (value.getClass().isArray()) {
      // the array may be primitive, so Arrays.asList() may throw
      // a ClassCastException (issue 209). Do the work manually
      // Curse primitives! :) (JGB)
      int size = Array.getLength(value);
      List<Object> answer = new ArrayList<>();
      for (int i = 0; i < size; i++) {
        Object o = Array.get(value, i);
        answer.add(o);
      }
      return answer;
    }
    if (value instanceof Map) {
      return ((Map) value).entrySet();
    }
    throw new BuilderException(
        "Error evaluating expression '" + expression + "'.  Return value (" + value + ") was not iterable.");
  }
```

```java
  public static Object getValue(String expression, Object root) {
    try {
      OgnlContext context = Ognl.createDefaultContext(root, MEMBER_ACCESS, CLASS_RESOLVER, null);
      return Ognl.getValue(parseExpression(expression), context, root);
    } catch (OgnlException e) {
      throw new BuilderException("Error evaluating expression '" + expression + "'. Cause: " + e, e);
    }
  }

  private static Object parseExpression(String expression) throws OgnlException {
    Object node = expressionCache.get(expression);
    if (node == null) {
      node = Ognl.parseExpression(expression);
      expressionCache.put(expression, node);
    }
    return node;
  }
```

OGNL 与参数的访问路径：`<if test="user != null and user.name != null">` 通过 `ContextMap`/`MetaObject` 逐级取 getter；`Map` 参数 `map.name` 走 `ContextAccessor`/Map 取值；`list != null and list.size() > 0` 调用集合方法（受 `OgnlMemberAccess` 控制）；`_parameter` 可显式引用整个参数对象，`_databaseId == 'mysql'` 可做多数据库 SQL 分支（`Configuration.getDatabaseId()` 在配置了 `databaseIdProvider` 时设置）；`test` 里的数字/字符串单引号、`and`/`or`/`!` 是 OGNL 语法，不是 Java 表达式；`${}` 的内容也是 OGNL 表达式，所以 `${user.name}` 可取值但 `${orderBy}` 直接拼进 SQL 必须白名单；`#{name}` 不走 OGNL（参数名由 `SqlSourceBuilder`/`ParameterExpression` 解析），`#{__frch_item_0}` 的 `_0` 后缀由 `ForEachSqlNode` 生成，不要手写；`OgnlCache` 的表达式缓存是静态的，`<if test>` 文本只解析一次 AST，跨 statement/Configuration 复用（按表达式字符串），正常业务不需要清理；`DefaultParameterHandler` 在 M3 的 additional 优先规则也意味着 `<bind name="_parameter" ...>`/同名参数能覆盖特殊 key，但会带来不可预期的取参结果，业务应避开保留名。

## 六、SqlSourceBuilder：`#{...}` 解析、ParameterExpression 与参数映射

`SqlSourceBuilder.parse(originalSql,parameterType,additionalParameters)`：创建 `ParameterMappingTokenHandler`（持有 configuration、parameterType、`MetaObject(additionalParameters)`），`GenericTokenParser("#{","}",handler)` 解析；`handler.handleToken` 把 `buildParameterMapping(content)` 加入 parameterMappings 并返回 `?`；`configuration.shrinkWhitespacesInSql=true` 时先 `removeExtraWhitespaces(originalSql)`；最终返回 `new StaticSqlSource(configuration,sql,handler.getParameterMappings())`。`buildParameterMapping` 先 `parseParameterMapping`→`new ParameterExpression(content)` 得 map；property 取值后按序决定 propertyType：`metaParameters.hasGetter(property)`（additionalParameters，比如 `<foreach>` 的 `__frch_item_0` 或 `<bind>` 的值，用 `getGetterType`）→`typeHandlerRegistry.hasTypeHandler(parameterType)`→参数类型本身→`jdbcType="CURSOR"` 时 `ResultSet.class`→property 为 null 或 `Map.isAssignableFrom(parameterType)` 时 `Object.class`→`MetaClass.forClass(parameterType).hasGetter(property)` 时 getter 类型、否则 `Object.class`；构造 `ParameterMapping.Builder(configuration,property,propertyType)`，遍历解析出的属性：`javaType`→`resolveClass`+builder.javaType；`jdbcType`→`resolveJdbcType`；`mode`→`resolveParameterMode`；`numericScale`→Integer；`resultMap`→`resultMapId`；`typeHandler` 暂存 alias，最后 `resolveTypeHandler(javaType,alias)`；`jdbcTypeName`→builder.jdbcTypeName；`property` 忽略；`expression` 直接抛 `BuilderException("Expression based parameters are not supported yet")`；未知属性抛 `BuilderException("An invalid property '...' was found in mapping #{...}. Valid properties are " + PARAMETER_PROPERTIES)`；`PARAMETER_PROPERTIES` 为 `javaType,jdbcType,mode,numericScale,resultMap,typeHandler,jdbcTypeName`（property 是内容本体）。`ParameterExpression` 支持 `#{property}`、`#{property:JDBCTYPE}` 旧语法、`#{property,jarType=...,jdbcType=...,mode=OUT,...}`、`#{(expression)}`（解析成 expression，但 SqlSourceBuilder 拒绝）；它的 `parse` 跳过前导空白、按 `(` 分支或 `property` 分支（property 截止 `,`/`:`）、`skipWS`、逐项 `option(name=value)` 递归、`trimmedStr` 去掉首尾 <=0x20 的空白：

```java
  public SqlSource parse(String originalSql, Class<?> parameterType, Map<String, Object> additionalParameters) {
    ParameterMappingTokenHandler handler = new ParameterMappingTokenHandler(configuration, parameterType,
        additionalParameters);
    GenericTokenParser parser = new GenericTokenParser("#{", "}", handler);
    String sql;
    if (configuration.isShrinkWhitespacesInSql()) {
      sql = parser.parse(removeExtraWhitespaces(originalSql));
    } else {
      sql = parser.parse(originalSql);
    }
    return new StaticSqlSource(configuration, sql, handler.getParameterMappings());
  }
```

```java
    @Override
    public String handleToken(String content) {
      parameterMappings.add(buildParameterMapping(content));
      return "?";
    }

    private ParameterMapping buildParameterMapping(String content) {
      Map<String, String> propertiesMap = parseParameterMapping(content);
      String property = propertiesMap.get("property");
      Class<?> propertyType;
      if (metaParameters.hasGetter(property)) { // issue #448 get type from additional params
        propertyType = metaParameters.getGetterType(property);
      } else if (typeHandlerRegistry.hasTypeHandler(parameterType)) {
        propertyType = parameterType;
      } else if (JdbcType.CURSOR.name().equals(propertiesMap.get("jdbcType"))) {
        propertyType = ResultSet.class;
      } else if (property == null || Map.class.isAssignableFrom(parameterType)) {
        propertyType = Object.class;
      } else {
        MetaClass metaClass = MetaClass.forClass(parameterType, configuration.getReflectorFactory());
        if (metaClass.hasGetter(property)) {
          propertyType = metaClass.getGetterType(property);
        } else {
          propertyType = Object.class;
        }
      }
      ParameterMapping.Builder builder = new ParameterMapping.Builder(configuration, property, propertyType);
```

```java
      for (Map.Entry<String, String> entry : propertiesMap.entrySet()) {
        String name = entry.getKey();
        String value = entry.getValue();
        if ("javaType".equals(name)) {
          javaType = resolveClass(value);
          builder.javaType(javaType);
        } else if ("jdbcType".equals(name)) {
          builder.jdbcType(resolveJdbcType(value));
        } else if ("mode".equals(name)) {
          builder.mode(resolveParameterMode(value));
        } else if ("numericScale".equals(name)) {
          builder.numericScale(Integer.valueOf(value));
        } else if ("resultMap".equals(name)) {
          builder.resultMapId(value);
        } else if ("typeHandler".equals(name)) {
          typeHandlerAlias = value;
        } else if ("jdbcTypeName".equals(name)) {
          builder.jdbcTypeName(value);
        } else if ("property".equals(name)) {
          // Do Nothing
        } else if ("expression".equals(name)) {
          throw new BuilderException("Expression based parameters are not supported yet");
        } else {
          throw new BuilderException("An invalid property '" + name + "' was found in mapping #{" + content
              + "}.  Valid properties are " + PARAMETER_PROPERTIES);
        }
      }
      if (typeHandlerAlias != null) {
        builder.typeHandler(resolveTypeHandler(javaType, typeHandlerAlias));
      }
      return builder.build();
    }
```

`SqlSourceBuilder` 还处理 `GenericTokenParser` 的转义：`\#{`/`\}` 可阻止 token 识别并去掉反斜杠（`GenericTokenParser` 的 open/close 前有 `\\` 时按字面量保留）；`PropertyParser` 只在注解/XML 变量替换路径使用（配置 `${}` 变量，支持 `enable-default-value` 与分隔符配置），与运行时 `TextSqlNode` 的 `${}` OGNL 是两套：注解字符串先配置变量替换、未替换的 `${}` 再留给 TextSqlNode（如果动态）；XML 里的 `${}` 文本由 `TextSqlNode` 在运行时用 OGNL 求值。

`#{...}` 的解析结果举例：`#{id}` 在 Mapper 参数类型 `User` 下找到 `getId()` 的 getter 类型（如 `Long`），ParameterMapping 的 property=`id`、javaType=Long（Builder 默认按 getter 类型/显式 javaType）、jdbcType 可能为 null，绑定失败/为 null 时 M3 用 `jdbcTypeForNull=OTHER`；`#{name,jdbcType=VARCHAR}` 显式指定 jdbcType；`#{item.id,jdbcType=BIGINT}` 在 `<foreach>` 中先被改写为 `#{__frch_item_0.id,jdbcType=BIGINT}`，`SqlSourceBuilder` 从 additionalParameters 的 `__frch_item_0` 对象推断 getter 类型或走 MetaClass；`#{id,mode=OUT,jdbcType=INTEGER}` 走 M3 的 Callable OUT 处理（`DefaultParameterHandler` 跳过 OUT，CallableStatementHandler 先 registerOutParameter）；`#{cursor,mode=OUT,jdbcType=CURSOR,resultMap=userMap}` 推断为 `ResultSet.class` 并用于 ref cursor；`#{name,typeHandler=com.x.UpperTypeHandler}` 用 alias 在 Mapper/配置里注册的 TypeHandler；`#{name,javaType=java.lang.String}` 显式覆盖 javaType；`#{ (name) }` 的 expression 语法会被 `SqlSourceBuilder` 直接拒绝（`Expression based parameters are not supported yet`），不要尝试在 `#{}` 里做函数/运算；`#{name:VARCHAR}` 是旧式 colon jdbcType 写法，与 `jdbcType=VARCHAR` 等价但更易和 `:` 冲突；`#{name,jdbcType=VARCHAR,foo=bar}` 未知属性会抛 `An invalid property 'foo' ... Valid properties are ...`；`${}` 不经过 SqlSourceBuilder，不会生成 ParameterMapping，也不受这些属性语法保护。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **SqlSource/LanguageDriver**：`SqlSource.getBoundSql(Object)`；`MappedStatement` 的 `sqlSource` 来自 `LanguageDriver.createSqlSource`；`XMLLanguageDriver` XNode→`XMLScriptBuilder.parseScriptNode`；String：以 `<script>` 开头→按 XML 解析；否则 `PropertyParser.parse(script,configuration.getVariables())`→`TextSqlNode.isDynamic()`：含 `${}`→`DynamicSqlSource`，否则 `RawSqlSource`；`XMLScriptBuilder` 中任意元素节点使 `isDynamic=true`，文本节点只有 `TextSqlNode.isDynamic()`（未转义 `${`）才置 true；无动态时 `RawSqlSource` 构造期 `DynamicContext(configuration,null)`+`apply`+`SqlSourceBuilder.parse` 一次，`getBoundSql` 直接复用 `StaticSqlSource`；`DynamicSqlSource.getBoundSql` 每次新建 DynamicContext→`apply`→`SqlSourceBuilder.parse(context.getSql(),parameterType,context.getBindings())`→`StaticSqlSource.getBoundSql(parameterObject)`→`context.getBindings().forEach(boundSql::setAdditionalParameter)`；`MappedStatement.getBoundSql` 在 3.5.20 不缓存 BoundSql（每次调 sqlSource），且当 parameterMappings 为空时用 `parameterMap.getParameterMappings()` 重建 BoundSql；`ProviderSqlSource` 每次 `getBoundSql` 调 provider（非 static 方法每次新实例）再用 languageDriver 解析 SQL（`provideSql` 默认名/`ProviderMethodResolver`/重载报错）。
- **Xml 节点**：`XMLScriptBuilder` 处理 `trim/where/set/foreach/if/choose/when/otherwise/bind`；`<choose>` 只能有 0/1 个 `otherwise`，否则 `Too many default (otherwise) elements in choose statement.`；`<if>` 返回 test 结果 true/false；`<choose>` 顺序找第一个 true 的 when，否则 otherwise，否则 false；`MixedSqlNode` 总是返回 true；unknown element 抛 `BuilderException("Unknown element <...> in SQL statement.")`；`TextSqlNode`：`${}`→OGNL；`_parameter` 为简单类型时额外绑定 `"value"`；null 值替换为 `""`；XML 默认 `injectionFilter=null`（可注入，需自行校验/白名单）；`GenericTokenParser` 支持 `\` 转义 `${`/`}`；`StaticTextSqlNode` 直接 append。
- **foreach**：`string` 属性 `collection/nullable/item/index/open/close/separator`；`nullable` 默认 `configuration.isNullableOnForEach()`（默认 false）；null 且 nullable=false→`BuilderException("The expression '...' evaluated to a null value.")`；null 且 nullable=true 或空集合→直接 return true，不输出 open/close；非空：open→`PrefixedContext`（first 或 separator=null 前缀空，否则 separator；只有输出非空白时才追加）→每轮 uniqueNumber→bind index/item 和 `__frch_<name>_<n>`（Map.Entry 时 index=key、item=value，否则 index=数字、item=元素）→`FilteredDynamicContext` 把 `#{item...}`/`#{index...}` 改写为 `#{__frch_item_n...}`/`#{__frch_index_n...}`→close→移除 item/index（`__frch_` 保留）→bindings 全量进 BoundSql.additionalParameters；`ExpressionEvaluator.evaluateIterable`：null（nullable 处理）/Iterable/数组（Array.get）/Map entrySet，否则 `BuilderException("... was not iterable.")`。
- **trim/where/set/bind**：`TrimSqlNode.apply` 缓冲全部子 SQL 后 `applyAll`：trim→若空则什么都不加→prefix 覆盖匹配（大写化 startsWith，命中删除 override 后插入 `prefix + " "`）→suffix 覆盖（endsWith 或 endsWith(trim) 删除后追加 `" " + suffix`）；`prefix/suffix` 各只应用一次；XML `<trim prefix prefixOverrides suffix suffixOverrides>`，`prefixOverrides` 用 `|` 分隔；`WhereSqlNode` prefix=`WHERE`，overrides=`AND `、`OR `、`AND\n`、`OR\n`、`AND\r`、`OR\r`、`AND\t`、`OR\t`；`SetSqlNode` prefix=`SET`、prefixOverrides=`","`、suffixOverrides=`","`、suffix=null；`<bind name value>`→`OgnlCache.getValue(value,bindings)`→`context.bind(name,value)`，进 additionalParameters，后面 `#{name}` 从 additional 取（M3 优先）；绑定时机按文档顺序，不能引用后面才 bind/foreach 的变量；`<bind>` 本身也是动态节点。
- **DynamicContext/OGNL**：`bindings`=`ContextMap`（HashMap 子类）；构造时放 `_parameter`、`_databaseId`；`get` 先 bindings，再 parameter MetaObject（`ContextMap` 有 TypeHandler 且无 getter 时回退原对象），不修改上下文（issue #61）；`ContextAccessor` 支持 `_parameter` 为 Map 的键回落；`appendSql` 用 `StringJoiner(" ")`；`getSql().trim()`；`getUniqueNumber` 递增；`ExpressionEvaluator.evaluateBoolean`：Boolean 原值、Number 非零（BigDecimal 比较）、否则非 null=true；`evaluateIterable`：null（nullable false 抛错/true 返回 null）、Iterable、数组、Map entrySet、否则抛错；`OgnlCache.expressionCache` 是 `ConcurrentHashMap<String,Object>`（按表达式缓存 Ognl 解析 AST），`Ognl.createDefaultContext(root,MEMBER_ACCESS,CLASS_RESOLVER,null)`，`OgnlException`→`BuilderException("Error evaluating expression '...'. Cause: ...")`；`_parameter`/`_databaseId`/`__frch_*` 会进 additionalParameters，M3 `DefaultParameterHandler` 先查 additional（若同名则覆盖参数对象）。
- **SqlSourceBuilder**：`parse(originalSql,parameterType,additionalParameters)` 用 `GenericTokenParser("#{","}",handler)` 把每个 `#{...}`→`?`，`ParameterMappingTokenHandler` 保存 parameterMappings；`configuration.isShrinkWhitespacesInSql()` 时先 `removeExtraWhitespaces`；`ParameterExpression` 解析 `#{property}`、`#{property:VARCHAR}`、`#{property,jdbcType=...,mode=...,numericScale=...,resultMap=...,typeHandler=...,jdbcTypeName=...,javaType=...}`；可识别属性由 `PARAMETER_PROPERTIES = javaType,jdbcType,mode,numericScale,resultMap,typeHandler,jdbcTypeName` 限制（property 是本体，expression 被明确拒绝：`Expression based parameters are not supported yet`）；未知属性/语法错误在 `SqlSourceBuilder` 抛 `BuilderException`；propertyType 顺序：additional 的 property 类型→parameterType 自身 TypeHandler→CURSOR→ResultSet→property 为空或 parameterType 为 Map→Object→parameterType 的 getter 类型→Object；`ParameterMapping.Builder` 解析 javaType/jdbcType/mode/numericScale/resultMap/typeHandler/jdbcTypeName；`typeHandler` alias 最后 `resolveTypeHandler`；`ParameterExpression` extends HashMap，支持 `()` expression 语法但 SqlSourceBuilder 拒绝；`GenericTokenParser` 支持反斜杠转义；`PropertyParser` 只用于配置变量 `${}`（支持默认值开关/分隔符），不要与运行时 `TextSqlNode` `${}` 混淆。

### 7.2 排障清单

- **条件没生效/标签被当文本/未知标签**：`<if test>` 表达式写在 OGNL 中，字符串用 `'`/`"` 转义注意 XML 属性引号；`test="name != null and name != ''"`（XML 里 `&` 不要写裸 `&&`，用 `and` 或转义 `&amp;&amp;`）；参数名在 Map/ParamMap/Bean 的 getter 上取（M1 `ParamNameResolver`），`@Param` 名或编译参数名（`useActualParamName`）不存在会 OGNL 返回 null/取不到；`choose` 只能有最多一个 `otherwise`，`when` 按顺序取第一个 true；未知标签 `Unknown element <...> in SQL statement.` 说明 XML 里有拼写错误或不支持的自定义标签（3.5.20 只有 nine 种内置）；TextSqlNode 动态判断依赖未转义 `${`，写 `\${` 可避免动态解析；`${}` 作为配置属性在注解字符串先被 `PropertyParser` 替换，找不到配置变量才保留给运行时，因此同名配置会“抢走”运行时变量。
- **foreach 的 null/空集合/分隔符/参数取不到**：`The expression '...' evaluated to a null value.` = null 集合且 `nullable` 未开（`nullable="true"` 或全局 `nullableOnForEach=true`）；空集合不抛错也不输出 `open/close`（需要输出 `()` 时用 `<if>` 或 SQL 侧处理）；任意非 Iterable/数组/Map 报 `... was not iterable.`；`Map` 的 item 是 value、index 是 key；`collection` 表达式在 bindings/parameter 上求值，`@Param("ids")` 后写 `collection="ids"`；`#{id}` 被改写为 `#{__frch_id_0}`，`AdditionalParameters` 必须有对应 key；`<foreach>` 的 item/index 不可与外部 `#{}` 同名混用（循环结束后 item/index 被 remove，外部再用会取不到）；`<foreach>` 嵌套时每层 uniqueNumber 保证 `__frch_...` 唯一；`separator` 只在非空白轮输出之间加，空 `<if>` 不会留下逗号；`nullable` 是 `@since 3.5.9`，旧版本 `ForEachSqlNode` 无此参数。
- **where/set/trim 拼接错误**：`<where>` 只去掉开头一项 `AND `/`OR `（以及换行/制表形式），且仅当子内容非空时加 `WHERE`；如果第一个条件是括号/注释/自定义，前面仍可能残留 AND；`<set>` 只去掉末尾 `,`（后缀覆盖）并在非空时加 `SET `，条件里多个字段需确保分隔；`trim` 的 `prefixOverrides` 用 `|` 分隔（不是空格列表），大小写不敏感（转大写），一次只删除一个匹配 override；内容为空时不加 prefix/suffix（不输出 WHERE/SET）；`<where>`/`<set>` 对整段执行一次，不逐行处理，复杂 SQL 用 `<trim>` 或明确 `<if>` 控制。
- **`${}` 注入/类型/缓存问题**：`${}` 是 OGNL 值直接拼进 SQL，绝不能接用户输入（表名/列名/order by 必须白名单）；`#{}` 生成 `ParameterMapping`，null 且未指定 jdbcType 用 M3 `jdbcTypeForNull=OTHER`；`#{}` 内使用 `(expression)` 会在 `SqlSourceBuilder` 报 `Expression based parameters are not supported yet`；`${}` 生成 SQL 文本，不产生 ParameterMapping，若在 `${}` 中写了 `#{}` 不会二次绑定；`#{__frch_*}`/`#{bind 变量}` 从 additional 取，若自己写同名参数会被 additional 覆盖；动态 SQL 最终 SQL 进 M4 `CacheKey`，同一 statement 不同条件分支/不同 foreach 数量会 miss，且 `RawSqlSource` 的 `#{}` 映射在启动时固定，运行时参数变化不会重新解析 SQL/映射；`MappedStatement.getBoundSql` 每次调用，3.5.20 无 BoundSql 缓存。
- **性能/OGNL/Provider**：`DynamicSqlSource` 每次 getBoundSql 都执行 `apply`+`SqlSourceBuilder.parse`，SQL 文本大/循环多时解析成本上升，能用 `<if>` 少用 `${}`/少用大 `<foreach>` 做业务拼接；`OgnlCache` 静态缓存表达式 AST（按表达式文本），不要运行期用请求数据拼 test 表达式（污染缓存/性能/安全）；OGNL 表达式异常报 `BuilderException("Error evaluating expression '...'...")`，会直接中断 SQL 生成；`expressionCache` 无界（正常 mapper 表达式有限；动态生成表达式会持续增长）；`ProviderSqlSource` 每次 `getBoundSql` 重新调 provider、重新解析 SQL（非 static provider 方法还会每次 `getDeclaredConstructor().newInstance()`），provider 方法参数组合找不到/重载抛 `BuilderException`；`ProviderMethodResolver` 返回值按 `ProviderContext` 选择；`RawSqlSource` 也仍每次生成 BoundSql（只是 SQL/ParameterMappings 复用）。
- **OGNL 访问与 `_parameter`**：参数为 Map 时直接按 key 取；参数为 Bean 时 `firstName`/`name` 通过 `MetaObject`/Reflector getter；单参数简单类型有 TypeHandler 时 `ContextMap` 无 getter 回退原对象，`${value}` 由 TextSqlNode 绑定 `value`；`_parameter` 指整个参数，`_databaseId` 是 `configuration.getDatabaseId()`；`_parameter`、`_databaseId`、`__frch_*`、bind 名同在 bindings，后绑定会覆盖同名项（`context.bind` 是 HashMap.put）；`ContextObject`/`ContextMap` 的 `ContextAccessor` 只对 Map 类型的 `_parameter` 回退键值，Bean 走 MetaObject 分支；`OgnlCache` 可访问公共 getter/字段（`OgnlMemberAccess` 控制），不要用 OGNL 调任意静态方法做危险操作（SQL 注入/信息泄露风险）。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| 动态 SQL 的核心组件/SqlSource 种类？ | `SqlSource.getBoundSql(parameterObject)`；`DynamicSqlSource`（每次 `DynamicContext`→`SqlNode.apply`→`SqlSourceBuilder.parse`→`StaticSqlSource.getBoundSql`→bindings 写入 `additionalParameters`）、`RawSqlSource`（构造时 `apply`+`parse` 一次成 `StaticSqlSource`，之后复用 SQL/ParameterMappings）、`StaticSqlSource`（仅持 sql/mappings/config，生成 BoundSql）、`ProviderSqlSource`（每次调 provider 方法生成 SQL 再 languageDriver 解析）；`XMLLanguageDriver`：XNode→`XMLScriptBuilder`，注解字符串先 `PropertyParser` 配置变量替换，再 `TextSqlNode.isDynamic()` 决定动态/静态；`MappedStatement.getBoundSql` 3.5.20 不缓存 BoundSql。 |
| XMLScriptBuilder/SqlNode 树如何处理？ | `XMLScriptBuilder` 注册节点 handler：trim/where/set/foreach/if/choose/when/otherwise/bind；文本节点 `TextSqlNode`（含 `${}` 才动态）或 `StaticTextSqlNode`；任意元素节点 `isDynamic=true`；`MixedSqlNode` 顺序 apply 始终 true；`IfSqlNode` OGNL evaluateBoolean，true 执行返回 true/false 返回 false；`ChooseSqlNode` 用 IfSqlNode 返回值找第一个 true 的 when，否则 otherwise（最多 1 个，否则抛 `Too many default...`）；unknown element 抛 `Unknown element`；`SqlNode.apply(DynamicContext)` 返回 boolean；`DynamicSqlSource` 最后把 context bindings copy 到 BoundSql.additionalParameters。 |
| `<foreach>` 的绑定/改写/空集合？ | `ForEachSqlNode` 用 `evaluateIterable`（null nullable=false 抛 `The expression ... evaluated to a null value.`；nullable=true/空集合直接 return true 不输出 open/close；Iterable/数组`Array.get`/Map entrySet，否则 `not iterable`）；每轮 `PrefixedContext` 惰性加 separator；`uniqueNumber`；`applyIndex/applyItem` bind `index/item` 与 `__frch_<name>_<n>`（Map.Entry：index=key/item=value）；`FilteredDynamicContext` 用 `GenericTokenParser` 把 `#{item...}`/`#{index...}` 改为 `#{__frch_item_n...}`/`#{__frch_index_n...}`；结束后 remove item/index，`__frch_*` 留在 bindings→`BoundSql.additionalParameters`；`DefaultParameterHandler` 先查 additional（M3），所以 `#{id}` 实际取 `__frch_id_0`。 |
| trim/where/set/bind 与 `${}`/`#{}` 区别？ | `TrimSqlNode` 先缓冲子 SQL，trim 非空才 `applyPrefix`/`applySuffix`（override 大小写不敏感 startsWith/endsWith，删除一个后加 prefix/suffix，仅一次）；`WhereSqlNode` prefix WHERE + overrides AND/OR（含换行/制表）；`SetSqlNode` prefix SET + 前后逗号；空内容不输出；`<bind>` VarDeclSqlNode 用 OgnlCache 求值并 `context.bind`，进 additionalParameters，后续 `#{}` 可取；`#{}`→`SqlSourceBuilder` 解析成 `?`+ParameterMapping+PreparedStatement 绑定（M3），安全；`${}`→TextSqlNode 用 OGNL 直接替换 SQL 文本、不生成映射、有注入风险（XML 默认无 injectionFilter，需白名单）；`#{}` 的 `(expression)` 在 SqlSourceBuilder 被拒绝，`${}` 中的 `#{}` 不会二次绑定。 |
| DynamicContext/OGNL 与 performance？ | DynamicContext：`ContextMap`（HashMap）+ `_parameter`/`_databaseId`，`ContextMap.get` 先 bindings 再 MetaObject（有 TypeHandler 的简单参数无 getter 时回退原对象，不修改 map）；`StringJoiner(" ")` 拼 SQL，`getSql().trim()`，`getUniqueNumber()` 给 foreach；`ContextAccessor` 支持 `_parameter` 为 Map；`ExpressionEvaluator.evaluateBoolean` Boolean/Number(非零)/非 null；`evaluateIterable` Iterable/array/Map/nullable；`OgnlCache` 静态 ConcurrentHashMap 缓存 Ognl AST，`OgnlException`→BuilderException；`DynamicSqlSource` 每次重新 apply+parse vs `RawSqlSource` 构造期一次；`SqlSourceBuilder` 解析 `#{}` 的 PropertyMapping、propertyType（additional→TypeHandler→CURSOR→Map→getter→Object）、javaType/jdbcType/mode/numericScale/resultMap/typeHandler/jdbcTypeName、shrinkWhitespacesInSql、ParameterExpression 语法与 invalid property/expression 异常；避免运行期拼 OGNL 表达式/用户拼接 `${}`。 |
| 常见异常/坑？ | `Unknown element <...> in SQL statement.`=未知标签；`Too many default (otherwise) elements in choose statement.`=多个 otherwise；`The expression '...' evaluated to a null value.`=foreach null 且未 nullable；`Error evaluating expression '...'. Cause: ...`=OGNL 表达式/属性错；`... was not iterable.`=foreach 对象不是 Iterable/数组/Map；`Expression based parameters are not supported yet`=`#{(...)}`；`An invalid property '...' was found in mapping #{...}`=未知 `#{}` 属性；`Could not find method on ...` 属 M5 插件签名异常；`BindingException`/`Parameter 'x' not found` 属 M1 参数解析；`SqlSourceBuilder` `#{}` 解析异常在构建期（Raw）或每次 getBoundSql（Dynamic）；`MappedStatement.getBoundSql` 每次调用，Raw 复用 SQL/映射但仍 new BoundSql；OGNL 缓存 `expressionCache` 静态无界；`${}` 无预编译绑定是注入源；`_parameter/_databaseId/__frch_*` 与 additional 优先覆盖需避免业务重名；XML `<if>` 中 `&&` 需转义或写 `and`。 |

## 八、写在最后：MyBatis 子系列收官

M6 的流水线可以记成：**`LanguageDriver` → `SqlSource`（Raw 预解析 / Dynamic 每次展开 / Provider 每次调 provider）→ `XmlScriptBuilder` 的 `SqlNode` 树（Mixed/StaticText/Text/If/Choose/ForEach/Trim/Where/Set/VarDecl）→ `DynamicContext`（bindings/OGNL/uniqueNumber）→ `SqlSourceBuilder`（`#{...}`→`?`+`ParameterMapping`）→ `StaticSqlSource`/`BoundSql`（additionalParameters 携带 `_parameter`、`_databaseId`、`<bind>`、`__frch_*`）**。几个贯穿整个 MyBatis 系列的连接点：M3 的 `DefaultParameterHandler` 先查 `BoundSql.additionalParameters`（`<foreach>/<bind>` 实际取值的来源），M4 的 `CacheKey` 使用动态展开后的 `boundSql.getSql()` 与参数（不同条件分支/不同 foreach 数量导致不同 key），M5 的插件可以在 `Executor/StatementHandler/ParameterHandler/ResultSetHandler` 四个拦截点看到/改写 `BoundSql`/参数，M1 的 Mapper 代理/M2 的 Executor、M6 的动态 SQL 共同构成了“接口调用→会话/执行器→SqlSource 生成 SQL→参数绑定→结果映射→缓存/事务/插件”的完整链路。写完 M6，MyBatis 3.5.20 子系列 6 篇（核心 5 + 扩展 1）到这里全部完成，接下来回到总系列的主线：**Spring 12 篇（核心 5 + 扩展 7）**，从 Spring Framework 源码开始。

> **本文校验**：MyBatis 3.5.20（tag `mybatis-3.5.20`，tag 对象 `371741f3cbdb15c17d1c460e973b6d43d3aa837b`，commit `2b294fac36063924d29b79f3400264bcaa0771e0`，tag date 2026-12-11 UTC）；代码片段来自 3.5.20 源码节选，依据包括 `SqlSource`、`DynamicSqlSource`、`RawSqlSource`、`StaticSqlSource`、`XMLLanguageDriver`、`XMLScriptBuilder`、`SqlNode`、`MixedSqlNode`、`TextSqlNode`、`StaticTextSqlNode`、`IfSqlNode`、`ChooseSqlNode`、`ForEachSqlNode`、`TrimSqlNode`、`WhereSqlNode`、`SetSqlNode`、`VarDeclSqlNode`、`DynamicContext`、`OgnlCache`、`ExpressionEvaluator`、`SqlSourceBuilder`、`ParameterExpression`、`ProviderSqlSource`、`GenericTokenParser`、`PropertyParser`、`BoundSql`、`DefaultParameterHandler`、`MappedStatement` 等；默认值与细节以源码为准。
