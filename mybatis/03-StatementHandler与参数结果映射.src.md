# MyBatis 源码深挖 ③/6 · StatementHandler 与参数/结果映射：Routing、ParameterHandler、TypeHandler 与 ResultSetHandler

**MyBatis 3.5.20 的参数/结果映射可以拆成四段：** ① **Statement 三层装配**：`Configuration.newStatementHandler(executor, ms, parameter, rowBounds, resultHandler, boundSql)` 先 `new RoutingStatementHandler(...)`，再 `interceptorChain.pluginAll(statementHandler)`；`RoutingStatementHandler` 按 `ms.getStatementType()`（`MappedStatement.Builder` 默认 **PREPARED**）分派：`STATEMENT → SimpleStatementHandler`、`PREPARED → PreparedStatementHandler`、`CALLABLE → CallableStatementHandler`，默认/未知抛 `ExecutorException("Unknown statement type: ...")`；`BaseStatementHandler` 构造时（若未传 boundSql）先 `generateKeys`（`KeyGenerator.processBefore`）再 `ms.getBoundSql(parameter)`，同步创建 `configuration.newParameterHandler(ms, parameter, boundSql)`（`@Lang` 的 `LanguageDriver.createParameterHandler` + `pluginAll`）和 `configuration.newResultSetHandler(...)`（默认 `DefaultResultSetHandler` + `pluginAll`）；`prepare(connection, transactionTimeout)` 依次 `instantiateStatement`、`setStatementTimeout`（`ms.timeout` 优先，其次 `configuration.defaultStatementTimeout`，并 `StatementUtil.applyTransactionTimeout(stmt, queryTimeout, transactionTimeout)`）、`setFetchSize`（`ms.fetchSize` 优先其次 `configuration.defaultFetchSize`），异常关闭 Statement；`SimpleStatementHandler.parameterize` 为空（`Statement` 无占位符），`Prepared`/`Callable` 才调 `parameterHandler.setParameters`；`batch` 分别 `statement.addBatch(sql)`/`ps.addBatch()`/`cs.addBatch()`；`query` 统一 `execute`+`ResultSetHandler.handleResultSets`，`queryCursor` 用 `handleCursorResultSets`；`update` 统一取 `getUpdateCount`+`KeyGenerator.processAfter`，其中 `Simple` 依据 `Jdbc3KeyGenerator` 用 `execute(sql, RETURN_GENERATED_KEYS)`，`Prepared` 在 `instantiateStatement` 时已经按 `keyGenerator`/`keyColumns` 选择 `prepareStatement(sql, RETURN_GENERATED_KEYS|keyColumns)`，`Callable` 用 `prepareCall(sql[,ResultSetType])`。② **参数绑定**：`BoundSql` 持有最终 SQL、有序 `parameterMappings`、`parameterObject`、`additionalParameters`（动态 SQL 的 `<foreach>`/`<bind>`/`__frch_...` 放进 `additionalParameters` 的 `MetaObject`）；`DefaultParameterHandler.setParameters` 遍历 `parameterMappings`：跳过 `mode=OUT`；取值顺序是 `boundSql.hasAdditionalParameter(property)` → `parameterObject==null` 取 null → `typeHandlerRegistry.hasTypeHandler(parameterObject.getClass())` 取参数对象本身 → `configuration.newMetaObject(parameterObject).getValue(property)`；`ParameterMapping` 的 `typeHandler` 由 Builder 按 javaType/jdbcType 解析，`jdbcType` 为空且 value 为 null 时用 `configuration.getJdbcTypeForNull()`（默认 `JdbcType.OTHER`）；最后 `typeHandler.setParameter(ps, i+1, value, jdbcType)`，`TypeException|SQLException` 包成 `TypeException("Could not set parameters for mapping: ...")`。`CallableStatementHandler` 在绑参数前先 `registerOutputParameters(cs)`：`OUT/INOUT` 的 `jdbcType` 必须显式（否则 `The JDBC Type must be specified for output parameter`），`NUMERIC/DECIMAL` 可带 `numericScale`，`jdbcTypeName` 可用；执行后 `ResultSetHandler.handleOutputParameters(cs)` 用 `typeHandler.getResult(cs, i+1)` 回写参数对象，`ResultSet` 类型输出走 `handleRefCursorOutputParameter` 读取 ref cursor。③ **结果集映射**：`DefaultResultSetHandler.handleResultSets` 以 `MappedStatement.getResultMaps()` 为单位遍历结果集（JDBC `getMoreResults`/`getUpdateCount` 兼容），没有 `ResultHandler` 时每结果集用 `DefaultResultHandler` 收集后放入 `multipleResults`，最后 `collapseSingleResultList`：只有一个结果集直接返回其 `List`，多个返回 `List<Object>` 的列表；`handleCursorResultSets` 要求**恰好 1 个 ResultMap**（否则 `Cursor results cannot be mapped to multiple resultMaps`），返回 `DefaultCursor`；`handleOutputParameters` 处理 `OUT/INOUT`（包括 `ResultSet` 类型的 ref cursor）；`handleResultSet` 若有父 `ResultMapping`（嵌套结果集/`resultSets`）走 `linkToParents`，否则 `DefaultResultHandler`/调用方 `ResultHandler` 处理；`finally` 关闭 ResultSet。`handleRowValues` 按 `resultMap.hasNestedResultMaps()` 分普通与嵌套路径；`RowBounds` 在 `safeRowBoundsEnabled=true` 且嵌套结果映射时会拒绝（默认 `safeRowBoundsEnabled=false`），`safeResultHandlerEnabled=true`（默认）+嵌套结果+自定义 `ResultHandler` 且 `resultOrdered=false` 会抛 `cannot be safely used with a custom ResultHandler`。普通路径 `skipRows`（非 forward-only 用 `rs.absolute(offset)`，forward-only 顺序 `next` 跳过）+ `shouldProcessMoreRows`（`context` 未 stop 且 resultCount<limit）+ `resolveDiscriminatedResultMap` + `getRowValue` + `storeObject`；嵌套路径用 `createRowKey`/`nestedResultObjects`/`ancestorObjects` 把同一父/子行的多行 JOIN 拼接去重，`resultOrdered=true` 时在父行变化时提前发射上一行，`columnPrefix`/`notNullColumns` 控制空关联；`getRowValue` 先 `createResultObject`，若结果类型自身有 TypeHandler 就直接从第一列读（primitive/基本类型结果集），否则创建对象、自动映射（`shouldApplyAutomaticMappings`：ResultMap.autoMapping 优先；嵌套路径仅 `autoMappingBehavior=FULL` 才做，普通路径 `NONE` 以外都做；默认 `PARTIAL`）、属性映射（`applyPropertyMappings`，mapped 列大小写不敏感/组合键/嵌套查询/嵌套结果）、嵌套映射（`applyNestedResultMappings`，按 columnPrefix/CacheKey 合并、循环引用 ancestorObjects）、最后 `foundValues || returnInstanceForEmptyRow` 决定返回对象还是 null；`createResultObject` 依次：结果类型有 TypeHandler→`createPrimitiveResultObject`；`constructorMappings` 非空→`createParameterizedResultObject`；接口/有默认构造器→`objectFactory.create`；否则若允许自动映射→按构造器签名自动匹配（`@AutomapConstructor`、单构造器或 `argNameBasedConstructorAutoMapping=true`），无法创建抛 `Do not know how to create an instance of ...`；`DefaultResultSetHandler` 还处理 `@ResultMap` 的判别器（`resolveDiscriminatedResultMap`：按 discriminator 列值查 `Discriminator.getMapIdFor(value)` 循环替 ResultMap，带 pastDiscriminators 防环）、嵌套查询（`nestedQueryId`：`executor.isCached`→`executor.deferLoad` 延迟加载；否则 `ResultLoader`，`ResultMapping.isLazy()`（默认取 `configuration.lazyLoadingEnabled=false`）时挂 `ResultLoaderMap` 返回 `DEFERRED`，eager 时立即 `loadResult()`）、多个结果集（`resultSets`/`nextResultMaps`/`pendingRelations`）。`ResultSetWrapper` 在构造时读取 `ResultSetMetaData`：列名按 `useColumnLabel=true`（默认）取 `getColumnLabel` 否则 `getColumnName`，同时缓存 `JdbcType.forCode(columnType)` 和 `columnClassName`；`getTypeHandler(propertyType,columnName)` 先按属性类型+列 JDBC 类型找 registry，未命中或返回 `UnknownTypeHandler` 时按列的 javaType/JDBC 类型兜底，最后 `ObjectTypeHandler`；mapped/unmapped 列集合按 `ResultMap+columnPrefix` 缓存。**先纠正七个误区**：① “`StatementHandler` 只有一个实现/直接 new”——实际 `RoutingStatementHandler` 按 `StatementType` 分派 `Simple/Prepared/Callable`（默认 PREPARED），未知抛 `Unknown statement type`；`Simple` 没有参数绑定且 `parameterize` 空，`Callable` 要先 `registerOutParameter`；② “`#{}` 只是字符串替换/SQL 里直接拼接参数”——最终 `BoundSql` 的 `sql` 已把 `#{}` 换成 `?`，`DefaultParameterHandler` 按 `ParameterMapping` 顺序 `setParameter(i+1)`；`${}` 才是文本替换（M6）；`parameterObject` 是简单类型（有 TypeHandler）时直接当参数值，否则走 `MetaObject` 属性；③ “`OUT` 参数和输入参数一样 set 到 PreparedStatement”——`DefaultParameterHandler` 跳过 `mode=OUT`，`CallableStatementHandler` 必须先 `registerOutputParameters`（OUT/INOUT 必须有 `jdbcType`，`numericScale`/`jdbcTypeName` 可选），执行后 `handleOutputParameters` 回写；④ “结果集映射只按列名反射 setter，没配 resultMap 就报错”——`autoMappingBehavior` 默认 `PARTIAL`，普通结果映射会自动映射未在 resultMap 显式配置的列（`AutoMappingBehavior.NONE` 才关；嵌套结果/association 的自动映射要 `FULL`）；`mapUnderscoreToCamelCase` 默认 false，列名 `user_name` 不会自动变 `userName`；`autoMappingUnknownColumnBehavior` 默认 NONE（不警告不失败），WARNING/FAILING 才日志/抛异常；⑤ “`ResultHandler` 与返回 List 一样/游标能映射多结果集”——`ResultHandler` 走逐行回调，`DefaultResultSetHandler.handleResultSets` 在无 handler 时用默认 handler 收集并按结果集数折叠（单结果集返回 List，多结果集返回 List<Object> 的列表）；`handleCursorResultSets` 要求只能 1 个 ResultMap，否则抛异常；⑥ “嵌套 association/collection 一定用 JOIN 或一定懒加载”——`nestedResultMapId` 是 JOIN 结果映射（`applyNestedResultMappings` 靠 `nestedResultObjects`/`ancestorObjects` 合并去重，受 `resultOrdered`/`columnPrefix`/`notNullColumns` 影响）；`nestedQueryId` 是额外查询（`ResultLoader`），`lazyLoadingEnabled` 默认 false（`ResultMapping.lazy` 默认取它，可被 `fetchType`/`fetchType="lazy|eager"` 覆盖），`aggressiveLazyLoading` 默认 false；⑦ “类型处理器只看 Java 类型/空参数随便传”——`ResultSetWrapper.getTypeHandler` 按属性类型→列 JDBC 类型→列 javaType→JDBC 类型→`ObjectTypeHandler` 逐级回退；`ParameterMapping` 的 `typeHandler` 在 Builder 里按 javaType/jdbcType 解析，`null` 值且未指定 jdbcType 时用 `jdbcTypeForNull`（默认 OTHER）调用 `setNull`，避免驱动不接受无类型 null；`UnknownTypeHandler`/`ObjectTypeHandler` 只是兜底。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MyBatis 子系列 6 篇（核心 5 + 扩展 1），本文第 3 篇（扩展）：StatementHandler 与参数/结果映射。源码锁定 **MyBatis 3.5.20**（tag `mybatis-3.5.20`，tag 对象 `371741f3cbdb15c17d1c460e973b6d43d3aa837b`，commit `2b294fac36063924d29b79f3400264bcaa0771e0`）。M1 Mapper 代理；M2 SqlSession/Executor；M3 StatementHandler/参数/结果映射（扩展）；M4 一级/二级缓存；M5 插件/拦截器链；M6 动态 SQL。
>
> **先纠正七个误区**：① `StatementHandler` 是 `RoutingStatementHandler` 分派到 Simple/Prepared/Callable（默认 PREPARED），不是单一实现；② `#{}` 是 `?`+`ParameterMapping`+`DefaultParameterHandler.setParameter`，不是文本替换；③ `OUT` 跳过 `setParameters`，Callable 先 `registerOutParameter`（必须有 `jdbcType`），执行后 `handleOutputParameters`；④ 默认 `autoMappingBehavior=PARTIAL`，嵌套结果要 FULL 才自动映射；`mapUnderscoreToCamelCase=false`；未知列行为默认 NONE；⑤ `ResultHandler` 不走默认 List 收集、游标只能 1 个 ResultMap；⑥ `nestedResultMapId` 是 JOIN 映射（resultOrdered/columnPrefix/ancestorObjects），`nestedQueryId` 是额外查询（`lazyLoadingEnabled=false` 默认 eager）；⑦ `ResultSetWrapper.getTypeHandler` 多级回退（属性类型→JDBC 类型→列 javaType→ObjectTypeHandler），null 参数 jdbcType 缺省用 `jdbcTypeForNull=OTHER`。

---

## 一、StatementHandler：Routing、准备与超时/fetchSize

`Configuration.newStatementHandler` 先 `new RoutingStatementHandler` 再 `pluginAll`；同级工厂 `newParameterHandler` 按 statement 的 `LanguageDriver` 创建后用 `pluginAll`，`newResultSetHandler` 默认 `DefaultResultSetHandler` 后 `pluginAll`。这三个 `pluginAll` 就是 M5 的四个拦截点中的三个（Executor、StatementHandler、ParameterHandler、ResultSetHandler）：

```java
  public MetaObject newMetaObject(Object object) {
    return MetaObject.forObject(object, objectFactory, objectWrapperFactory, reflectorFactory);
  }

  public ParameterHandler newParameterHandler(MappedStatement mappedStatement, Object parameterObject,
      BoundSql boundSql) {
    ParameterHandler parameterHandler = mappedStatement.getLang().createParameterHandler(mappedStatement,
        parameterObject, boundSql);
    return (ParameterHandler) interceptorChain.pluginAll(parameterHandler);
  }

  public ResultSetHandler newResultSetHandler(Executor executor, MappedStatement mappedStatement, RowBounds rowBounds,
      ParameterHandler parameterHandler, ResultHandler resultHandler, BoundSql boundSql) {
    ResultSetHandler resultSetHandler = new DefaultResultSetHandler(executor, mappedStatement, parameterHandler,
        resultHandler, boundSql, rowBounds);
    return (ResultSetHandler) interceptorChain.pluginAll(resultSetHandler);
  }

  public StatementHandler newStatementHandler(Executor executor, MappedStatement mappedStatement,
      Object parameterObject, RowBounds rowBounds, ResultHandler resultHandler, BoundSql boundSql) {
    StatementHandler statementHandler = new RoutingStatementHandler(executor, mappedStatement, parameterObject,
        rowBounds, resultHandler, boundSql);
    return (StatementHandler) interceptorChain.pluginAll(statementHandler);
```

```java
public interface StatementHandler {

  Statement prepare(Connection connection, Integer transactionTimeout) throws SQLException;

  void parameterize(Statement statement) throws SQLException;

  void batch(Statement statement) throws SQLException;

  int update(Statement statement) throws SQLException;

  <E> List<E> query(Statement statement, ResultHandler resultHandler) throws SQLException;

  <E> Cursor<E> queryCursor(Statement statement) throws SQLException;

  BoundSql getBoundSql();

  ParameterHandler getParameterHandler();
```

`BaseStatementHandler` 构造函数负责：保存 configuration/executor/ms/rowBounds；`boundSql==null` 时先 `generateKeys(parameterObject)`（`mappedStatement.getKeyGenerator().processBefore(executor,ms,null,parameter)`，并 store/recall ErrorContext）再 `ms.getBoundSql(parameterObject)`；`boundSql` 确定后创建 `parameterHandler` 与 `resultSetHandler`（后者拿到 executor、ms、rowBounds、parameterHandler、resultHandler、boundSql）；`prepare` 依次 `instantiateStatement`、`setStatementTimeout`、`setFetchSize`，任何异常先关 Statement 再抛（`ExecutorException("Error preparing statement...")`）；`setStatementTimeout` 优先 `ms.timeout`，其次 `configuration.defaultStatementTimeout`，然后 `StatementUtil.applyTransactionTimeout(stmt, queryTimeout, transactionTimeout)`；`setFetchSize` 优先 `ms.fetchSize`，其次 `configuration.defaultFetchSize`；`generateKeys` 只在 boundSql 尚未生成时执行：

```java
  protected BaseStatementHandler(Executor executor, MappedStatement mappedStatement, Object parameterObject,
      RowBounds rowBounds, ResultHandler resultHandler, BoundSql boundSql) {
    this.configuration = mappedStatement.getConfiguration();
    this.executor = executor;
    this.mappedStatement = mappedStatement;
    this.rowBounds = rowBounds;

    this.typeHandlerRegistry = configuration.getTypeHandlerRegistry();
    this.objectFactory = configuration.getObjectFactory();

    if (boundSql == null) { // issue #435, get the key before calculating the statement
      generateKeys(parameterObject);
      boundSql = mappedStatement.getBoundSql(parameterObject);
    }

    this.boundSql = boundSql;

    this.parameterHandler = configuration.newParameterHandler(mappedStatement, parameterObject, boundSql);
    this.resultSetHandler = configuration.newResultSetHandler(executor, mappedStatement, rowBounds, parameterHandler,
        resultHandler, boundSql);
  }
```

```java
  @Override
  public Statement prepare(Connection connection, Integer transactionTimeout) throws SQLException {
    ErrorContext.instance().sql(boundSql.getSql());
    Statement statement = null;
    try {
      statement = instantiateStatement(connection);
      setStatementTimeout(statement, transactionTimeout);
      setFetchSize(statement);
      return statement;
    } catch (SQLException e) {
      closeStatement(statement);
      throw e;
    } catch (Exception e) {
      closeStatement(statement);
      throw new ExecutorException("Error preparing statement.  Cause: " + e, e);
    }
  }
```

```java
  protected void setStatementTimeout(Statement stmt, Integer transactionTimeout) throws SQLException {
    Integer queryTimeout = null;
    if (mappedStatement.getTimeout() != null) {
      queryTimeout = mappedStatement.getTimeout();
    } else if (configuration.getDefaultStatementTimeout() != null) {
      queryTimeout = configuration.getDefaultStatementTimeout();
    }
    if (queryTimeout != null) {
      stmt.setQueryTimeout(queryTimeout);
    }
    StatementUtil.applyTransactionTimeout(stmt, queryTimeout, transactionTimeout);
  }

  protected void setFetchSize(Statement stmt) throws SQLException {
    Integer fetchSize = mappedStatement.getFetchSize();
    if (fetchSize != null) {
      stmt.setFetchSize(fetchSize);
      return;
    }
    Integer defaultFetchSize = configuration.getDefaultFetchSize();
    if (defaultFetchSize != null) {
      stmt.setFetchSize(defaultFetchSize);
    }
  }
```

`RoutingStatementHandler` 持有 `StatementHandler delegate`，构造时按 `MappedStatement.getStatementType()` 分派：`STATEMENT/SIMPLE → SimpleStatementHandler`、`PREPARED → PreparedStatementHandler`、`CALLABLE → CallableStatementHandler`，默认（含 `StatementType` 未知）抛 `ExecutorException("Unknown statement type: ...")`；其余方法全部透传 delegate。`MappedStatement.Builder` 默认 `statementType=StatementType.PREPARED`，XML `statementType`/`@Options(statementType=...)` 可改为 STATEMENT/CALLABLE：

```java
  public RoutingStatementHandler(Executor executor, MappedStatement ms, Object parameter, RowBounds rowBounds,
      ResultHandler resultHandler, BoundSql boundSql) {

    switch (ms.getStatementType()) {
      case STATEMENT:
        delegate = new SimpleStatementHandler(executor, ms, parameter, rowBounds, resultHandler, boundSql);
        break;
      case PREPARED:
        delegate = new PreparedStatementHandler(executor, ms, parameter, rowBounds, resultHandler, boundSql);
        break;
      case CALLABLE:
        delegate = new CallableStatementHandler(executor, ms, parameter, rowBounds, resultHandler, boundSql);
        break;
      default:
        throw new ExecutorException("Unknown statement type: " + ms.getStatementType());
    }

  }
```

再看生命周期中的几个易忽略点：`newStatementHandler` 的 `boundSql` 参数在 `SimpleExecutor/PreparedStatementHandler` 的 `doUpdate` 路径为 null（M2 中 `SimpleExecutor.doUpdate`、`PreparedStatementHandler.doUpdate` 都传 null），所以 `BaseStatementHandler` 会先 `generateKeys` 再 `ms.getBoundSql`；而在 `doQuery` 路径中 Executor 已生成 `BoundSql` 并传入，`BaseStatementHandler` 直接用，此时 `generateKeys` 不会执行（KeyGenerator 的 before 钩子只在 boundSql 为空时走）。`generateKeys` 调用 `mappedStatement.getKeyGenerator().processBefore(executor,ms,null,parameter)`，`SelectKeyGenerator` 的 before/after 由注解 `@SelectKey(before=...)`/XML `selectKey` 决定，`Jdbc3KeyGenerator` 的 processBefore 是空实现、主键在 execute 后由 `processAfter` 处理；`BaseStatementHandler.prepare` 结束后 Statement 还没 parameterize，`parameterize` 由 Executor 在 prepare 后单独调用（SimpleExecutor/ReuseExecutor 的 `prepareStatement` 统一 `handler.prepare(...)`→`handler.parameterize(stmt)`）。`setStatementTimeout` 在没有 ms.timeout/defaultStatementTimeout 时不调用 `Statement.setQueryTimeout`，但 `StatementUtil.applyTransactionTimeout(stmt, queryTimeout, transactionTimeout)` 仍会按事务超时（可能来自 Spring/Managed 事务）兜底；`setFetchSize` 同理只在非 null 时 set。工厂层的 `pluginAll` 对 `ParameterHandler`/`ResultSetHandler` 也生效，因此 M5 的插件可拦截 `setParameters`/`handleResultSets`；排错时如果自定义插件替换了 `BaseStatementHandler` 的子类行为，先确认 `Configuration.newStatementHandler` 的代理链。



## 二、Simple、Prepared、Callable：SQL 执行与存储过程

`SimpleStatementHandler` 面向 `Statement`（没有 `?` 占位符）：`parameterize` 空实现（不调 ParameterHandler）；`update` 按 `KeyGenerator` 分支：`Jdbc3KeyGenerator` 用 `statement.execute(sql, Statement.RETURN_GENERATED_KEYS)`，`SelectKeyGenerator`/其它用 `execute(sql)`，再取 `getUpdateCount()`，若 keyGenerator 是 `Jdbc3KeyGenerator`/`SelectKeyGenerator` 调 `processAfter`；`batch` 是 `statement.addBatch(sql)`；`query`/`queryCursor` 都是 `statement.execute(sql)` 后交 `resultSetHandler.handleResultSets`/`handleCursorResultSets`；`instantiateStatement` 按 `ResultSetType.DEFAULT` 决定 `createStatement()` 或 `createStatement(resultSetType.getValue(), CONCUR_READ_ONLY)`：

```java
  @Override
  public int update(Statement statement) throws SQLException {
    String sql = boundSql.getSql();
    Object parameterObject = boundSql.getParameterObject();
    KeyGenerator keyGenerator = mappedStatement.getKeyGenerator();
    int rows;
    if (keyGenerator instanceof Jdbc3KeyGenerator) {
      statement.execute(sql, Statement.RETURN_GENERATED_KEYS);
      rows = statement.getUpdateCount();
      keyGenerator.processAfter(executor, mappedStatement, statement, parameterObject);
    } else if (keyGenerator instanceof SelectKeyGenerator) {
      statement.execute(sql);
      rows = statement.getUpdateCount();
      keyGenerator.processAfter(executor, mappedStatement, statement, parameterObject);
    } else {
      statement.execute(sql);
      rows = statement.getUpdateCount();
    }
    return rows;
  }
```

```java
  @Override
  public <E> List<E> query(Statement statement, ResultHandler resultHandler) throws SQLException {
    String sql = boundSql.getSql();
    statement.execute(sql);
    return resultSetHandler.handleResultSets(statement);
  }

  @Override
  public <E> Cursor<E> queryCursor(Statement statement) throws SQLException {
    String sql = boundSql.getSql();
    statement.execute(sql);
    return resultSetHandler.handleCursorResultSets(statement);
  }
```

`PreparedStatementHandler` 面向 `PreparedStatement`：`instantiateStatement` 若 `KeyGenerator instanceof Jdbc3KeyGenerator` 则 `prepareStatement(sql, RETURN_GENERATED_KEYS)` 或 `prepareStatement(sql, keyColumns)`（`keyColumns` 来自 `@Options(keyColumn=...)`/XML）；否则按 `ResultSetType.DEFAULT` 选 `prepareStatement(sql)` 或带 `resultSetType` 的只读版本；`parameterize` 调 `parameterHandler.setParameters(ps)`；`update` 用 `ps.execute()` + `getUpdateCount()` + `keyGenerator.processAfter`；`query`/`queryCursor` 用 `ps.execute()` 再交 `ResultSetHandler`；`batch` 是 `ps.addBatch()`。注意 `PreparedStatementHandler` 不自己设置参数值（全交给 `DefaultParameterHandler`），因此 `#{...}` 的 `jdbcType`/`typeHandler` 决定 JDBC 绑定的精确行为：

```java
  @Override
  public int update(Statement statement) throws SQLException {
    PreparedStatement ps = (PreparedStatement) statement;
    ps.execute();
    int rows = ps.getUpdateCount();
    Object parameterObject = boundSql.getParameterObject();
    KeyGenerator keyGenerator = mappedStatement.getKeyGenerator();
    keyGenerator.processAfter(executor, mappedStatement, ps, parameterObject);
    return rows;
  }

  @Override
  public void batch(Statement statement) throws SQLException {
    PreparedStatement ps = (PreparedStatement) statement;
    ps.addBatch();
  }

  @Override
  public <E> List<E> query(Statement statement, ResultHandler resultHandler) throws SQLException {
    PreparedStatement ps = (PreparedStatement) statement;
    ps.execute();
    return resultSetHandler.handleResultSets(ps);
  }

  @Override
  public <E> Cursor<E> queryCursor(Statement statement) throws SQLException {
    PreparedStatement ps = (PreparedStatement) statement;
    ps.execute();
    return resultSetHandler.handleCursorResultSets(ps);
  }
```

```java
  @Override
  protected Statement instantiateStatement(Connection connection) throws SQLException {
    String sql = boundSql.getSql();
    if (mappedStatement.getKeyGenerator() instanceof Jdbc3KeyGenerator) {
      String[] keyColumnNames = mappedStatement.getKeyColumns();
      if (keyColumnNames == null) {
        return connection.prepareStatement(sql, Statement.RETURN_GENERATED_KEYS);
      } else {
        return connection.prepareStatement(sql, keyColumnNames);
      }
    }
    if (mappedStatement.getResultSetType() == ResultSetType.DEFAULT) {
      return connection.prepareStatement(sql);
    } else {
      return connection.prepareStatement(sql, mappedStatement.getResultSetType().getValue(),
          ResultSet.CONCUR_READ_ONLY);
    }
  }

  @Override
  public void parameterize(Statement statement) throws SQLException {
    parameterHandler.setParameters((PreparedStatement) statement);
  }
```

`CallableStatementHandler` 面向存储过程：`instantiateStatement` 用 `connection.prepareCall(sql)` 或带 `ResultSetType` 版本；`parameterize` 先 `registerOutputParameters(cs)` 注册 OUT/INOUT 输出参数（`jdbcType` 必须显式，否则 `ExecutorException("The JDBC Type must be specified for output parameter...")`；`Numeric`/`Decimal` 用 `numericScale` 重载，否则 `jdbcTypeName` 可用 `registerOutParameter(i+1, TYPE_CODE[, typeName])`），再 `parameterHandler.setParameters(cs)` 绑输入参数（DefaultParameterHandler 自动跳过 OUT 项）；`update/query/queryCursor` 在 `cs.execute()` 后都要 `resultSetHandler.handleOutputParameters(cs)` 把 OUT 参数写回 parameterObject（query 先 handleResultSets 再 handleOutputParameters；update 相反先取更新计数/KeyGenerator 再 handleOutputParameters）：

```java
  @Override
  public int update(Statement statement) throws SQLException {
    CallableStatement cs = (CallableStatement) statement;
    cs.execute();
    int rows = cs.getUpdateCount();
    Object parameterObject = boundSql.getParameterObject();
    KeyGenerator keyGenerator = mappedStatement.getKeyGenerator();
    keyGenerator.processAfter(executor, mappedStatement, cs, parameterObject);
    resultSetHandler.handleOutputParameters(cs);
    return rows;
  }
```

```java
  @Override
  public void batch(Statement statement) throws SQLException {
    CallableStatement cs = (CallableStatement) statement;
    cs.addBatch();
  }

  @Override
  public <E> List<E> query(Statement statement, ResultHandler resultHandler) throws SQLException {
    CallableStatement cs = (CallableStatement) statement;
    cs.execute();
    List<E> resultList = resultSetHandler.handleResultSets(cs);
    resultSetHandler.handleOutputParameters(cs);
    return resultList;
  }

  @Override
  public <E> Cursor<E> queryCursor(Statement statement) throws SQLException {
    CallableStatement cs = (CallableStatement) statement;
    cs.execute();
    Cursor<E> resultList = resultSetHandler.handleCursorResultSets(cs);
    resultSetHandler.handleOutputParameters(cs);
    return resultList;
  }

```

```java
  @Override
  public void parameterize(Statement statement) throws SQLException {
    registerOutputParameters((CallableStatement) statement);
    parameterHandler.setParameters((CallableStatement) statement);
  }

  private void registerOutputParameters(CallableStatement cs) throws SQLException {
    List<ParameterMapping> parameterMappings = boundSql.getParameterMappings();
    for (int i = 0, n = parameterMappings.size(); i < n; i++) {
      ParameterMapping parameterMapping = parameterMappings.get(i);
      if (parameterMapping.getMode() == ParameterMode.OUT || parameterMapping.getMode() == ParameterMode.INOUT) {
        if (null == parameterMapping.getJdbcType()) {
          throw new ExecutorException(
              "The JDBC Type must be specified for output parameter.  Parameter: " + parameterMapping.getProperty());
        }
        if (parameterMapping.getNumericScale() != null && (parameterMapping.getJdbcType() == JdbcType.NUMERIC
            || parameterMapping.getJdbcType() == JdbcType.DECIMAL)) {
          cs.registerOutParameter(i + 1, parameterMapping.getJdbcType().TYPE_CODE, parameterMapping.getNumericScale());
        } else {
          if (parameterMapping.getJdbcTypeName() == null) {
            cs.registerOutParameter(i + 1, parameterMapping.getJdbcType().TYPE_CODE);
          } else {
            cs.registerOutParameter(i + 1, parameterMapping.getJdbcType().TYPE_CODE,
                parameterMapping.getJdbcTypeName());
          }
        }
      }
    }
  }
```

三类 StatementHandler 的 `batch` 分别调用不同 JDBC API，但都由 `BatchExecutor` 同 SQL/ms 连续复用并 `handler.batch(stmt)`（M2）；`Simple` 的 `parameterize` 为空也意味着 `#{...}` 不能用于 STATEMENT 类型（传参应使用 PREPARED/CALLABLE）。

Statement 类型与 KeyGenerator 的实践：默认 `PREPARED` 适合几乎所有 `?` 参数化 SQL；`STATEMENT` 只适用于无参/`${}` 已拼接好的 SQL（`SimpleStatementHandler.parameterize` 为空，`#{...}` 生成的 `?` 不会被绑定）；`CALLABLE` 用于 `{call ...}`，`OUT/INOUT` 必须在 `ParameterMapping` 中有 mode/jdbcType，ref cursor 的 `resultMapId` 要指向接收结果集的 ResultMap。`statementType` 可由 XML `statementType="PREPARED|STATEMENT|CALLABLE"` 或注解 `@Options(statementType=...)` 指定，`@Options` 同时可设 `fetchSize/timeout/useCache/useGeneratedKeys/keyProperty/keyColumn/resultSetType`；`MappedStatement` 的 `timeout`/`fetchSize` 经 BaseStatementHandler 落到 JDBC Statement，`StatementUtil.applyTransactionTimeout` 会取 `min(statement queryTimeout, transaction timeout)` 类的约束（3.5.20 实际实现以 StatementUtil 源码为准，JdbcTransaction 的 getTimeout 返回 null，Spring 事务可通过自定义 Transaction/事务同步提供）。主键回填有两种：`Jdbc3KeyGenerator`（`useGeneratedKeys=true`，JDBC `RETURN_GENERATED_KEYS`/keyColumns，Prepared 在 prepare 时传 flag，Simple 在 execute 时传 flag，processAfter 读取 generatedKeys）与 `SelectKeyGenerator`（执行 `<selectKey>`，按 before/after 时机 processBefore/processAfter），批量插入时 `BatchExecutor.doFlushStatements` 用 `Jdbc3KeyGenerator.processBatch` 或在 `executeBatch` 后逐个 `processAfter`；错误配置（如 Simple 模式写 `#{id}`、Callable OUT 缺 jdbcType、Prepared 用 `Jdbc3KeyGenerator` 但驱动不支持 generatedKeys）通常在 `instantiateStatement`/`setParameters`/`processAfter` 暴露，M3 要结合 M2 的 Executor 路径看。



## 三、参数：BoundSql、ParameterMapping、DefaultParameterHandler

`BoundSql` 是动态 SQL 解析的最终产物：`sql`（已把 `#{}` 变成 `?`、`${}` 替换）/有序 `parameterMappings`/`parameterObject`/`additionalParameters`（`MetaObject` 包装的 Map）；`hasAdditionalParameter(name)` 用 `PropertyTokenizer` 取根名判断，`setAdditionalParameter` 通过 `metaParameters.setValue` 写入，供 `<foreach>` 的 `__frch_item_0`、`<bind>` 等动态追加参数使用；`getAdditionalParameter` 用同一个 MetaObject 读取：

```java
public class BoundSql {

  private final String sql;
  private final List<ParameterMapping> parameterMappings;
  private final Object parameterObject;
  private final Map<String, Object> additionalParameters;
  private final MetaObject metaParameters;

  public BoundSql(Configuration configuration, String sql, List<ParameterMapping> parameterMappings,
      Object parameterObject) {
    this.sql = sql;
    this.parameterMappings = parameterMappings;
    this.parameterObject = parameterObject;
    this.additionalParameters = new HashMap<>();
    this.metaParameters = configuration.newMetaObject(additionalParameters);
  }

```

`ParameterMapping` 的字段：`property`、`mode`（IN/OUT/INOUT）、`javaType`（默认 Object.class）、`jdbcType`、`numericScale`、`typeHandler`、`resultMapId`、`jdbcTypeName`、`expression`；Builder `validate` 校验 mode/javaType/typeHandler/jdbcType 组合，`resolveTypeHandler()` 在未显式给 typeHandler 时按 javaType/jdbcType 从 `TypeHandlerRegistry` 解析；`resultMapId` 只用于 `javaType=ResultSet` 的 ref cursor OUT 参数；`jdbcTypeName` 与 `numericScale` 只对 Callable OUT 注册生效：

```java
  private Configuration configuration;

  private String property;
  private ParameterMode mode;
  private Class<?> javaType = Object.class;
  private JdbcType jdbcType;
  private Integer numericScale;
  private TypeHandler<?> typeHandler;
  private String resultMapId;
  private String jdbcTypeName;
  private String expression;

  private ParameterMapping() {
```

`DefaultParameterHandler.setParameters(ps)` 是参数绑定核心：遍历 `boundSql.getParameterMappings()`，若 `mode==OUT` 跳过；取值优先级：`boundSql.hasAdditionalParameter(propertyName)`（动态 SQL 附加值）→ `parameterObject==null` 取 null → `typeHandlerRegistry.hasTypeHandler(parameterObject.getClass())` 直接把 parameterObject 当值（单简单参数/简单类型）→ 否则 `configuration.newMetaObject(parameterObject).getValue(propertyName)`（支持嵌套 `user.name`、索引、Map）；typeHandler/jdbcType 来自 `ParameterMapping`，value==null 且 jdbcType==null 时用 `configuration.getJdbcTypeForNull()`（默认 JdbcType.OTHER）；调用 `typeHandler.setParameter(ps, i+1, value, jdbcType)`，`TypeException|SQLException` 包为 `TypeException("Could not set parameters for mapping: ...")`：

```java
  public void setParameters(PreparedStatement ps) {
    ErrorContext.instance().activity("setting parameters").object(mappedStatement.getParameterMap().getId());
    List<ParameterMapping> parameterMappings = boundSql.getParameterMappings();
    if (parameterMappings != null) {
      MetaObject metaObject = null;
      for (int i = 0; i < parameterMappings.size(); i++) {
        ParameterMapping parameterMapping = parameterMappings.get(i);
        if (parameterMapping.getMode() != ParameterMode.OUT) {
          Object value;
          String propertyName = parameterMapping.getProperty();
          if (boundSql.hasAdditionalParameter(propertyName)) { // issue #448 ask first for additional params
            value = boundSql.getAdditionalParameter(propertyName);
          } else if (parameterObject == null) {
            value = null;
          } else if (typeHandlerRegistry.hasTypeHandler(parameterObject.getClass())) {
            value = parameterObject;
          } else {
            if (metaObject == null) {
              metaObject = configuration.newMetaObject(parameterObject);
            }
            value = metaObject.getValue(propertyName);
          }
          TypeHandler typeHandler = parameterMapping.getTypeHandler();
          JdbcType jdbcType = parameterMapping.getJdbcType();
          if (value == null && jdbcType == null) {
            jdbcType = configuration.getJdbcTypeForNull();
          }
          try {
            typeHandler.setParameter(ps, i + 1, value, jdbcType);
          } catch (TypeException | SQLException e) {
            throw new TypeException("Could not set parameters for mapping: " + parameterMapping + ". Cause: " + e, e);
          }
        }
      }
    }
  }
```

注意参数索引是 `i+1`（包含 OUT 参数占位），所以 Callable 的 OUT 注册与输入绑定必须按 `parameterMappings` 的完整顺序；`MetaObject.setValue` 与 `getValue` 使用 `Reflector`/属性名（`#{user.name}` 走嵌套 MetaObject 的 `user` 分支，`#{_parameter}` 在无属性名或额外参数时取整个参数）；`JdbcType` 未配置且值为 null 时的 `OTHER`/null set 行为是不同驱动兼容性的关键，生产建议 `jdbcType` 显式或依赖 `jdbcTypeForNull` 配置。

参数绑定实例：`select * from user where id=#{id} and name=#{name}` 在 `DefaultParameterHandler` 中按 `b.sql` 的 parameterMappings 逐项 set；`#{user.name}` 会 `MetaObject.getValue("user.name")` 走 `Reflector`/`PropertyTokenizer`；`#{_parameter}` 在只有单参数对象时是根 MetaObject 的别名（MyBatis MetaObject 的 `_parameter` 约定）；动态 SQL `<foreach collection="ids" item="id">#{id}</foreach>` 的 `#{id}` 实际来自 `BoundSql.additionalParameters` 的根名 `__frch_id_0`、`__frch_id_1`...，`DefaultParameterHandler` 先查 `hasAdditionalParameter` 才会是循环值，`<bind name="x" value="...">` 同理；`ParamMap` 缺 key（M1）会在 `MetaObject.getValue`/`DefaultParameterHandler` 前先报 `Parameter 'x' not found`；`#{p,jdbcType=VARCHAR}` 显式给 null 提供 JDBC 类型，默认 `jdbcTypeForNull=OTHER` 对 Oracle 等严格要求类型的数据库常需要显式 jdbcType 或 TypeHandler；`#{p,typeHandler=com.x.MyHandler}` 优先用指定 handler，否则 `ParameterMapping.Builder.resolveTypeHandler` 按 javaType/jdbcType 查 registry；`mode=OUT` 的参数在 `DefaultParameterHandler` 中完全跳过（不 set），但 `i` 仍按 mappings 下标计数，Callable 的 `cs.registerOutParameter(i+1,...)` 也是同一套下标，因此 ParameterMapping 的顺序必须与 SQL 的 `?`/输出参数顺序严格一致。`ParameterMapping.Builder.validate/resolveTypeHandler` 还会处理 javaType 默认 Object、jdbcType/jdbcTypeName/numericScale/resultMapId 的组合合法性；手工构造 `ParameterMapping`（如插件）时 typeHandler 为空可能导致 `DefaultParameterHandler` NPE，需要按 Builder 流程或显式给 javaType。



## 四、TypeHandler 与 ResultSetWrapper：列元数据到 Java 类型

`ResultSetWrapper` 在构造时调用一次 `ResultSetMetaData`，缓存 `columnNames`（`configuration.isUseColumnLabel() ? getColumnLabel(i) : getColumnName(i)`，默认 `useColumnLabel=true`，MySQL 别名/重复列名场景决定是否能按别名映射）、`jdbcTypes`（`JdbcType.forCode(metaData.getColumnType(i))`）和 `classNames`（`metaData.getColumnClassName(i)`）；`getTypeHandler(propertyType,columnName)` 先按 `(propertyType,columnJdbcType)` 查 `TypeHandlerRegistry` 并缓存到 `typeHandlerMap[columnName][propertyType]`；若没找到或拿到 `UnknownTypeHandler`，用列的 `javaType`/`jdbcType` 组合回退，仍未命中退 `ObjectTypeHandler`；`getMappedColumnNames/getUnmappedColumnNames` 按 `resultMap.id + ":" + columnPrefix` 缓存，供显式映射跳过与自动映射只处理未映射列：

```java
  public TypeHandler<?> getTypeHandler(Class<?> propertyType, String columnName) {
    TypeHandler<?> handler = null;
    Map<Class<?>, TypeHandler<?>> columnHandlers = typeHandlerMap.get(columnName);
    if (columnHandlers == null) {
      columnHandlers = new HashMap<>();
      typeHandlerMap.put(columnName, columnHandlers);
    } else {
      handler = columnHandlers.get(propertyType);
    }
    if (handler == null) {
      JdbcType jdbcType = getJdbcType(columnName);
      handler = typeHandlerRegistry.getTypeHandler(propertyType, jdbcType);
      // Replicate logic of UnknownTypeHandler#resolveTypeHandler
      // See issue #59 comment 10
      if (handler == null || handler instanceof UnknownTypeHandler) {
        final int index = columnNames.indexOf(columnName);
        final Class<?> javaType = resolveClass(classNames.get(index));
        if (javaType != null && jdbcType != null) {
          handler = typeHandlerRegistry.getTypeHandler(javaType, jdbcType);
        } else if (javaType != null) {
          handler = typeHandlerRegistry.getTypeHandler(javaType);
        } else if (jdbcType != null) {
          handler = typeHandlerRegistry.getTypeHandler(jdbcType);
        }
      }
      if (handler == null || handler instanceof UnknownTypeHandler) {
        handler = new ObjectTypeHandler();
      }
      columnHandlers.put(propertyType, handler);
    }
```

`TypeHandlerRegistry` 涵盖基础类型/String/日期/时间/枚举/字节数组/JSON 等处理器（`EnumTypeHandler`、`EnumOrdinalTypeHandler`、`DateTypeHandler`、`InstantTypeHandler` 等），支持 `jdbcType` 组合；查询结果的 `ResultMapping.typeHandler` 与参数 `ParameterMapping.typeHandler` 都在解析映射时确定，`DefaultParameterHandler` 直接用 `ParameterMapping.getTypeHandler()` 调 `setParameter`，`ResultSetWrapper` 则在自动映射/列 JDBC 类型缺省时动态解析。`UnknownTypeHandler` 的作用是运行时按实际对象/列类型再找 handler；解析不到会落到 `ObjectTypeHandler`（字符串化/对象返回），理解这个回退链能解释“为什么列能取到字符串但找不到自定义转换”。

`TypeHandlerRegistry` 在 `Configuration` 构造时注册内置 handlers（boolean/byte/short/int/long/float/double/BigDecimal/BigInteger/String/Reader/InputStream/byte[]/Date/Time/Timestamp/Instant/LocalDate/LocalTime/LocalDateTime/OffsetDateTime/ZonedDateTime/Enum/EnumOrdinal/Object 等，具体以 3.5.20 构造代码为准），并支持按 `javaType`、`jdbcType` 或两者组合注册；枚举默认 `EnumTypeHandler`（按 name），`EnumOrdinalTypeHandler` 按 ordinal；`@MappedTypes/@MappedJdbcTypes` 的自定义 TypeHandler 可被 `register` 或配置扫描注册；`UnknownTypeHandler` 在参数/结果解析时按实际对象/列再委托 `typeHandlerRegistry.getTypeHandler(...)`，没有匹配则用 `ObjectTypeHandler`（把列读为 String/Object）；`ResultSetWrapper` 的 `typeHandlerMap[column][propertyType]` 和 `mappedColumnNamesMap` 都按 `columnName`/`resultMap.id:columnPrefix` 缓存，多个嵌套 resultMap 若 columnPrefix 相同但含义不同会共享自动映射缓存（`resultMap.id` 不同则隔离），列别名重复时 `useColumnLabel=true`（默认）取第一个匹配的 JDBC 类型/类名，所以 JOIN 查询里同名列必须用 `columnPrefix` 或显式 `<result column>` 区分。`ObjectFactory` 默认可创建无参对象，无法创建时（无默认构造且无 constructor 映射）才会在 `createResultObject` 报错；`ResultLoader`/懒加载代理使用 `configuration.proxyFactory`（默认 Javassist），原生镜像/特殊 JVM 环境需注意代理工厂配置。



## 五、ResultSetHandler：多结果集、ResultHandler 与游标

`ResultSetHandler` 接口只有 `handleResultSets(Statement)`、`handleCursorResultSets(Statement)`、`handleOutputParameters(CallableStatement)`；`DefaultResultSetHandler` 构造保存 executor/configuration/mappedStatement/parameterHandler/boundSql/rowBounds/resultHandler；`handleResultSets` 用 `getFirstResultSet(stmt)`（JDBC 驱动可能先返回 update count，需要 `getMoreResults` 游走，直到拿到结果集或用完）、`validateResultMapsCount`（有结果集但 `resultMaps` 为空 → `A query was run and no Result Maps were found...`）、按索引逐一 `handleResultSet`、`getNextResultSet` 兼容多结果集驱动、最后 `collapseSingleResultList`：`multipleResults.size()==1` 返回唯一 List，否则返回多个 List 的列表；`getLastResultSet`/多结果集关闭在 handleResultSet 的 finally 中关闭每个 ResultSet；多个结果集的 `resultSets`（`<resultMap>`/`resultSets` 属性）通过 `nextResultMaps`/`pendingRelations` 与嵌套结果集关联：

```java
  public List<Object> handleResultSets(Statement stmt) throws SQLException {
    ErrorContext.instance().activity("handling results").object(mappedStatement.getId());

    final List<Object> multipleResults = new ArrayList<>();

    int resultSetCount = 0;
    ResultSetWrapper rsw = getFirstResultSet(stmt);

    List<ResultMap> resultMaps = mappedStatement.getResultMaps();
    int resultMapCount = resultMaps.size();
    validateResultMapsCount(rsw, resultMapCount);
    while (rsw != null && resultMapCount > resultSetCount) {
      ResultMap resultMap = resultMaps.get(resultSetCount);
      handleResultSet(rsw, resultMap, multipleResults, null);
      rsw = getNextResultSet(stmt);
      cleanUpAfterHandlingResultSet();
      resultSetCount++;
    }

    String[] resultSets = mappedStatement.getResultSets();
    if (resultSets != null) {
      while (rsw != null && resultSetCount < resultSets.length) {
        ResultMapping parentMapping = nextResultMaps.get(resultSets[resultSetCount]);
        if (parentMapping != null) {
          String nestedResultMapId = parentMapping.getNestedResultMapId();
          ResultMap resultMap = configuration.getResultMap(nestedResultMapId);
          handleResultSet(rsw, resultMap, null, parentMapping);
        }
        rsw = getNextResultSet(stmt);
        cleanUpAfterHandlingResultSet();
        resultSetCount++;
      }
    }

    return collapseSingleResultList(multipleResults);
  }
```

```java
  @Override
  public <E> Cursor<E> handleCursorResultSets(Statement stmt) throws SQLException {
    ErrorContext.instance().activity("handling cursor results").object(mappedStatement.getId());

    ResultSetWrapper rsw = getFirstResultSet(stmt);

    List<ResultMap> resultMaps = mappedStatement.getResultMaps();

    int resultMapCount = resultMaps.size();
    validateResultMapsCount(rsw, resultMapCount);
    if (resultMapCount != 1) {
      throw new ExecutorException("Cursor results cannot be mapped to multiple resultMaps");
    }

    ResultMap resultMap = resultMaps.get(0);
    return new DefaultCursor<>(this, resultMap, rsw, rowBounds);
  }
```

`handleCursorResultSets`：取第一个 ResultSet、校验 `resultMaps` 数量，**必须恰好 1 个**，否则抛 `ExecutorException("Cursor results cannot be mapped to multiple resultMaps")`，然后返回 `new DefaultCursor<>(this, resultMap, rsw, rowBounds)`；`DefaultCursor` 在迭代时调用 handleRowValues 抽取行，调用方负责 close（M2 的 `DefaultSqlSession.selectCursor` 会登记到 `cursorList`，close 时关闭）。`handleOutputParameters`：遍历 `OUT/INOUT`，若 `javaType==ResultSet.class` 且 `cs.getObject(i+1)` 是 ref cursor 就 `handleRefCursorOutputParameter`（取 `ResultMapping.resultMapId` 对应 ResultMap，构造 ResultSetWrapper 处理行，无 resultHandler 用 `DefaultResultHandler` 收集后 `metaParam.setValue(property,list)`，finally 关闭 ResultSet），否则用 `parameterMapping.getTypeHandler().getResult(cs,i+1)` 写回 `MetaObject`：

```java
  public void handleOutputParameters(CallableStatement cs) throws SQLException {
    final Object parameterObject = parameterHandler.getParameterObject();
    final MetaObject metaParam = configuration.newMetaObject(parameterObject);
    final List<ParameterMapping> parameterMappings = boundSql.getParameterMappings();
    for (int i = 0; i < parameterMappings.size(); i++) {
      final ParameterMapping parameterMapping = parameterMappings.get(i);
      if (parameterMapping.getMode() == ParameterMode.OUT || parameterMapping.getMode() == ParameterMode.INOUT) {
        if (ResultSet.class.equals(parameterMapping.getJavaType())) {
          handleRefCursorOutputParameter((ResultSet) cs.getObject(i + 1), parameterMapping, metaParam);
        } else {
          final TypeHandler<?> typeHandler = parameterMapping.getTypeHandler();
          metaParam.setValue(parameterMapping.getProperty(), typeHandler.getResult(cs, i + 1));
        }
      }
    }
  }
```

`handleResultSet`：若有 `parentMapping`（嵌套结果集/多结果集），`handleRowValues(rsw,resultMap,null,RowBounds.DEFAULT,parentMapping)` 不走默认 handler；否则 `resultHandler==null` 构造 `DefaultResultHandler`，处理完把 `getResultList()` 加入 `multipleResults`；有调用方 `ResultHandler` 就直接交给它；无论哪种都在 finally `closeResultSet(rsw.getResultSet())`。`handleRowValues` 先判断 `resultMap.hasNestedResultMaps()`：嵌套结果走 `ensureNoRowBounds`（`configuration.safeRowBoundsEnabled` 且 rowBounds 非默认会抛 `...nested result mappings cannot be safely constrained by RowBounds...`；默认 `safeRowBoundsEnabled=false`）、`checkResultHandler`（`safeResultHandlerEnabled=true` 默认且存在自定义 ResultHandler、`mappedStatement.resultOrdered=false` 时抛 `...cannot be safely used with a custom ResultHandler...`），然后 `handleRowValuesForNestedResultMap`；否则 `handleRowValuesForSimpleResultMap`：

```java
  private void handleResultSet(ResultSetWrapper rsw, ResultMap resultMap, List<Object> multipleResults,
      ResultMapping parentMapping) throws SQLException {
    try {
      if (parentMapping != null) {
        handleRowValues(rsw, resultMap, null, RowBounds.DEFAULT, parentMapping);
      } else if (resultHandler == null) {
        DefaultResultHandler defaultResultHandler = new DefaultResultHandler(objectFactory);
        handleRowValues(rsw, resultMap, defaultResultHandler, rowBounds, null);
        multipleResults.add(defaultResultHandler.getResultList());
      } else {
        handleRowValues(rsw, resultMap, resultHandler, rowBounds, null);
      }
    } finally {
      // issue #228 (close resultsets)
      closeResultSet(rsw.getResultSet());
    }
```

补充结果集协议的细节：`ResultSetHandler` 接口是 M5 拦截点之一（`Configuration.newResultSetHandler` 中 `pluginAll`），默认实现 `DefaultResultSetHandler` 通过 `DefaultResultContext`/`DefaultResultHandler` 把每行转成对象；`DefaultResultHandler` 内部 `List<Object> list`，`handleResult(context)` 在 `DefaultResultContext.nextResultObject` 后被调用；`DefaultResultSetHandler.handleResultSets` 的 `multipleResults` 只有当 `mappedStatement.getResultMaps()` 多于 1 或 `resultSets` 有后续结果集时才会是“列表的列表”，正常单结果集 `collapseSingleResultList` 返回单 List；`getFirstResultSet` 会跳过驱动先返回的 update count，所以存储过程/改造语句若先返回 updateCount 再返回 ResultSet，仍能拿到结果集；`getNextResultSet` 用 `stmt.getMoreResults()/getUpdateCount()` 并容错坏驱动，遇到其中的异常直接忽略返回 null；`handleOutputParameters` 在 Callable 的 update/query/queryCursor 各自路径调用，ref cursor 以 `ResultSet` 类型的 OUT 参数 + `resultMapId` 标记，其内部复用 `handleRowValues`，所以 ref cursor 也参与嵌套/自动映射规则；`DefaultCursor` 的 `next()`/`iterator()` 按需读取，必须在 `SqlSession.close()` 前耗尽或关闭，游标结果不能多个 ResultMap 同时映射。



## 六、行映射：自动映射、构造器、嵌套结果与延迟加载

普通路径 `handleRowValuesForSimpleResultMap`：`skipRows(resultSet, rowBounds)`（非 `TYPE_FORWARD_ONLY` 可以 `rs.absolute(offset)`；forward-only 逐个 `next()` 跳过 offset 行）；循环条件 `shouldProcessMoreRows(resultContext,rowBounds)`（`!context.isStopped() && context.getResultCount() < rowBounds.getLimit()`）且 `resultSet.next()`；`resolveDiscriminatedResultMap` 决定本次结果映射（discriminator）；`getRowValue(rsw, discriminatedResultMap, null)`；`storeObject`：有 parentMapping→`linkToParents`，否则 `resultContext.nextResultObject(rowValue)`→`resultHandler.handleResult(resultContext)`；默认 `DefaultResultHandler` 在 handler 内收集结果列表；`DefaultResultContext` 记录 resultCount/stop：

```java
  private void handleRowValuesForSimpleResultMap(ResultSetWrapper rsw, ResultMap resultMap,
      ResultHandler<?> resultHandler, RowBounds rowBounds, ResultMapping parentMapping) throws SQLException {
    DefaultResultContext<Object> resultContext = new DefaultResultContext<>();
    ResultSet resultSet = rsw.getResultSet();
    skipRows(resultSet, rowBounds);
    while (shouldProcessMoreRows(resultContext, rowBounds) && !resultSet.isClosed() && resultSet.next()) {
      ResultMap discriminatedResultMap = resolveDiscriminatedResultMap(resultSet, resultMap, null);
      Object rowValue = getRowValue(rsw, discriminatedResultMap, null);
      storeObject(resultHandler, resultContext, rowValue, parentMapping, resultSet);
    }
  }

  private void storeObject(ResultHandler<?> resultHandler, DefaultResultContext<Object> resultContext, Object rowValue,
      ResultMapping parentMapping, ResultSet rs) throws SQLException {
    if (parentMapping != null) {
      linkToParents(rs, parentMapping, rowValue);
    } else {
      callResultHandler(resultHandler, resultContext, rowValue);
    }
  }

  @SuppressWarnings("unchecked" /* because ResultHandler<?> is always ResultHandler<Object> */)
  private void callResultHandler(ResultHandler<?> resultHandler, DefaultResultContext<Object> resultContext,
      Object rowValue) {
    resultContext.nextResultObject(rowValue);
    ((ResultHandler<Object>) resultHandler).handleResult(resultContext);
  }

  private boolean shouldProcessMoreRows(ResultContext<?> context, RowBounds rowBounds) {
    return !context.isStopped() && context.getResultCount() < rowBounds.getLimit();
  }
```

`getRowValue`（普通）先 `ResultLoaderMap lazyLoader=new ResultLoaderMap()`；`createResultObject(rsw,resultMap,lazyLoader,columnPrefix)`；若结果对象为 null 或结果类型自身有 TypeHandler（primitive/基本类型结果），直接返回；否则 `MetaObject`，`foundValues=useConstructorMappings`，若 `shouldApplyAutomaticMappings(resultMap,false)` 调 `applyAutomaticMappings`，再 `applyPropertyMappings`，若存在 lazyLoader 也算 foundValues；最后 `foundValues || configuration.isReturnInstanceForEmptyRow()` 才返回对象，否则返回 null（空行映射成 null 而不是空对象，除非 `returnInstanceForEmptyRow=true`）：

```java
  private Object getRowValue(ResultSetWrapper rsw, ResultMap resultMap, String columnPrefix) throws SQLException {
    final ResultLoaderMap lazyLoader = new ResultLoaderMap();
    Object rowValue = createResultObject(rsw, resultMap, lazyLoader, columnPrefix);
    if (rowValue != null && !hasTypeHandlerForResultObject(rsw, resultMap.getType())) {
      final MetaObject metaObject = configuration.newMetaObject(rowValue);
      boolean foundValues = this.useConstructorMappings;
      if (shouldApplyAutomaticMappings(resultMap, false)) {
        foundValues = applyAutomaticMappings(rsw, resultMap, metaObject, columnPrefix) || foundValues;
      }
      foundValues = applyPropertyMappings(rsw, resultMap, metaObject, lazyLoader, columnPrefix) || foundValues;
      foundValues = lazyLoader.size() > 0 || foundValues;
      rowValue = foundValues || configuration.isReturnInstanceForEmptyRow() ? rowValue : null;
    }
    return rowValue;
  }
```

自动映射开关：`shouldApplyAutomaticMappings` 先看 `resultMap.getAutoMapping()`（`autoMapping="true/false"` 显式覆盖）；没有覆盖时，嵌套结果映射（`isNested=true`）仅 `AutoMappingBehavior.FULL` 执行，普通结果映射 `AutoMappingBehavior.NONE` 以外（PARTIAL/FULL）执行；默认 `AutoMappingBehavior.PARTIAL`（只对无嵌套结果的映射自动映射）。自动映射的具体匹配在 `createAutomaticMappings`：从 `ResultSetWrapper.getUnmappedColumnNames(resultMap,columnPrefix)` 取未在 resultMap 显式映射的列；若列有 columnPrefix，去掉前缀后 `metaObject.findProperty(columnName, configuration.isMapUnderscoreToCamelCase())`（默认 `mapUnderscoreToCamelCase=false`；开启后 `user_name`/`USER_NAME` 可匹配 `userName`，基于 `Reflector` 属性名）；属性不存在、无 setter、或 `resultMap.getMappedProperties().contains(property)` 时跳过；列类型无 handler 或未知时调用 `configuration.getAutoMappingUnknownColumnBehavior().doAction(ms,columnName,property,propertyType)`（默认 NONE，WARNING 打 warn，FAILING 抛 `SqlSessionException`）；否则生成 `UnMappedColumnAutoMapping(column,property,typeHandler,primitive)` 并按 `resultMap.id+":"+prefix` 缓存；`applyAutomaticMappings` 逐列 `typeHandler.getResult(rs,column)`，非 null 置值，`callSettersOnNulls=true` 且非 primitive 时 null 也 set，否则跳过：

```java
  private boolean shouldApplyAutomaticMappings(ResultMap resultMap, boolean isNested) {
    if (resultMap.getAutoMapping() != null) {
      return resultMap.getAutoMapping();
    }
    if (isNested) {
      return AutoMappingBehavior.FULL == configuration.getAutoMappingBehavior();
    } else {
      return AutoMappingBehavior.NONE != configuration.getAutoMappingBehavior();
    }
  }
```

```java
  private boolean applyPropertyMappings(ResultSetWrapper rsw, ResultMap resultMap, MetaObject metaObject,
      ResultLoaderMap lazyLoader, String columnPrefix) throws SQLException {
    final Set<String> mappedColumnNames = rsw.getMappedColumnNames(resultMap, columnPrefix);
    boolean foundValues = false;
    final List<ResultMapping> propertyMappings = resultMap.getPropertyResultMappings();
    for (ResultMapping propertyMapping : propertyMappings) {
      String column = prependPrefix(propertyMapping.getColumn(), columnPrefix);
      if (propertyMapping.getNestedResultMapId() != null) {
        // the user added a column attribute to a nested result map, ignore it
        column = null;
      }
      if (propertyMapping.isCompositeResult()
          || column != null && mappedColumnNames.contains(column.toUpperCase(Locale.ENGLISH))
          || propertyMapping.getResultSet() != null) {
        Object value = getPropertyMappingValue(rsw.getResultSet(), metaObject, propertyMapping, lazyLoader,
            columnPrefix);
        // issue #541 make property optional
        final String property = propertyMapping.getProperty();
        if (property == null) {
          continue;
        }
        if (value == DEFERRED) {
          foundValues = true;
          continue;
        }
        if (value != null) {
          foundValues = true;
        }
        if (value != null
            || configuration.isCallSettersOnNulls() && !metaObject.getSetterType(property).isPrimitive()) {
          // gcode issue #377, call setter on nulls (value is not 'found')
          metaObject.setValue(property, value);
        }
      }
    }
    return foundValues;
  }
```

```java
      for (String columnName : unmappedColumnNames) {
        String propertyName = columnName;
        if (columnPrefix != null && !columnPrefix.isEmpty()) {
          // When columnPrefix is specified,
          // ignore columns without the prefix.
          if (!columnName.toUpperCase(Locale.ENGLISH).startsWith(columnPrefix)) {
            continue;
          }
          propertyName = columnName.substring(columnPrefix.length());
        }
        final String property = metaObject.findProperty(propertyName, configuration.isMapUnderscoreToCamelCase());
        if (property != null && metaObject.hasSetter(property)) {
          if (resultMap.getMappedProperties().contains(property)) {
            continue;
          }
          final Class<?> propertyType = metaObject.getSetterType(property);
          if (typeHandlerRegistry.hasTypeHandler(propertyType, rsw.getJdbcType(columnName))) {
            final TypeHandler<?> typeHandler = rsw.getTypeHandler(propertyType, columnName);
            autoMapping
                .add(new UnMappedColumnAutoMapping(columnName, property, typeHandler, propertyType.isPrimitive()));
          } else {
            configuration.getAutoMappingUnknownColumnBehavior().doAction(mappedStatement, columnName, property,
                propertyType);
          }
        } else {
          configuration.getAutoMappingUnknownColumnBehavior().doAction(mappedStatement, columnName,
              property != null ? property : propertyName, null);
        }
      }
      autoMappingsCache.put(mapKey, autoMapping);
    }
    return autoMapping;
```

```java
  private boolean applyAutomaticMappings(ResultSetWrapper rsw, ResultMap resultMap, MetaObject metaObject,
      String columnPrefix) throws SQLException {
    List<UnMappedColumnAutoMapping> autoMapping = createAutomaticMappings(rsw, resultMap, metaObject, columnPrefix);
    boolean foundValues = false;
    if (!autoMapping.isEmpty()) {
      for (UnMappedColumnAutoMapping mapping : autoMapping) {
        final Object value = mapping.typeHandler.getResult(rsw.getResultSet(), mapping.column);
        if (value != null) {
          foundValues = true;
        }
        if (value != null || configuration.isCallSettersOnNulls() && !mapping.primitive) {
          // gcode issue #377, call setter on nulls (value is not 'found')
          metaObject.setValue(mapping.property, value);
        }
      }
    }
    return foundValues;
  }
```

`applyPropertyMappings`（显式 `<result property column>`/`@Result`）只处理 `resultMap.getPropertyResultMappings()`：列的 columnPrefix 拼接后必须在 `rsw.getMappedColumnNames(resultMap,columnPrefix)` 中（大小写不敏感，`mappedColumnNames` 是 `ResultSetWrapper` 缓存的列集合）；`compositeResult`、`resultSet` 映射等特殊条件也可处理；`getPropertyMappingValue`：`nestedQueryId` 非空→嵌套查询（`getNestedQueryMappingValue`）；`resultSet` 非空→`addPendingChildRelation` 返回 DEFERRED（后面结果集再关联）；否则 `typeHandler.getResult(rs, column)`；`value==DEFERRED` 记 foundValues 继续；非 null 才 `metaObject.setValue`（或 `callSettersOnNulls=true` 且 setter 非 primitive），finally 中异常包装 `ExecutorException`：属性没有对应列时**不会**报错（除非列不存在/类型转换失败），并且 `mappedColumns` 让自动映射不再处理同一属性（`resultMap.getMappedProperties().contains(property)`）：

`createResultObject` 的选择顺序：`hasTypeHandlerForResultObject(rsw,resultType)`（结果类型本身注册了 TypeHandler，如 `String`/`Integer`/`BigDecimal`）→ `createPrimitiveResultObject`：若 `resultMappings` 非空取第一个映射的 column（加 prefix），否则取结果集第一列，用 `rsw.getTypeHandler(resultType,column).getResult(rs,column)`；否则 `resultMap` 的 `constructorMappings` 非空→`createParameterizedResultObject`（按构造器参数依次取嵌套查询/嵌套结果/TypeHandler 值，调用 `objectFactory.create(resultType, constructorArgTypes, constructorArgs)`，全 null 且未 found 返回 null）；否则 `resultType.isInterface() || metaType.hasDefaultConstructor()`→`objectFactory.create(resultType)`；否则若允许自动映射→`createByConstructorSignature`（单构造器；多个时找 `@AutomapConstructor`，只能一个；或 `argNameBasedConstructorAutoMapping=true` 时按参数名匹配列），无法匹配抛 `ExecutorException("Do not know how to create an instance of ...")`；最后若 `!shouldApplyAutomaticMappings(resultMap,false)` 也会失败：

```java
  private Object createResultObject(ResultSetWrapper rsw, ResultMap resultMap, List<Class<?>> constructorArgTypes,
      List<Object> constructorArgs, String columnPrefix) throws SQLException {
    final Class<?> resultType = resultMap.getType();
    final MetaClass metaType = MetaClass.forClass(resultType, reflectorFactory);
    final List<ResultMapping> constructorMappings = resultMap.getConstructorResultMappings();
    if (hasTypeHandlerForResultObject(rsw, resultType)) {
      return createPrimitiveResultObject(rsw, resultMap, columnPrefix);
    }
    if (!constructorMappings.isEmpty()) {
      return createParameterizedResultObject(rsw, resultType, constructorMappings, constructorArgTypes, constructorArgs,
          columnPrefix);
    } else if (resultType.isInterface() || metaType.hasDefaultConstructor()) {
      return objectFactory.create(resultType);
    } else if (shouldApplyAutomaticMappings(resultMap, false)) {
      return createByConstructorSignature(rsw, resultMap, columnPrefix, resultType, constructorArgTypes,
          constructorArgs);
    }
    throw new ExecutorException("Do not know how to create an instance of " + resultType);
  }
```

嵌套结果路径 `handleRowValuesForNestedResultMap`：每行先 `resolveDiscriminatedResultMap`（discriminator 列值 → 目标 ResultMap，`Discriminator.getMapIdFor(String.valueOf(value))`，`pastDiscriminators` 防循环）；`createRowKey(resultMap,rsw,columnPrefix)` 由 ResultMap 的 id 列/参数生成合并 CacheKey；`nestedResultObjects.get(rowKey)` 找同一父行已创建的 partialObject（跨多行 JOIN 复用），`getRowValue(rsw,resultMap,rowKey,columnPrefix,partialObject)` 合并子属性；`resultOrdered=true` 时遇到新的 partialObject（父行变化）先清空 nestedResultObjects 并发射上一 rowValue，避免把所有行攒在内存；`resultOrdered=false` 时只有 `partialObject==null`（新父行）才 `storeObject` 发射行；循环结束后剩余 rowValue 设置 previousRowValue 或按 ordered 发射。`applyNestedResultMappings` 对 `nestedResultMapId != null` 的映射（非 resultSet）：计算 `columnPrefix`、`getNestedResultMap`（discriminator 可能递归）、`ancestorObjects.get(nestedResultMapId)` 若已在祖先中（循环引用）且当前是新对象就 `linkObjects` 直接连回并 continue；否则 `createRowKey` + `combineKeys(rowKey,parentRowKey)` 查 `nestedResultObjects`，按 `notNullColumns` 判断是否有值，`getRowValue` 递归填充子对象，`linkObjects(metaObject,resultMapping,rowValue)` 挂到父对象（对 Collection 会初始化/添加），`anyNotNullColumnHasValue` 防全 null 关联；这样一对多 JOIN 不会重复创建父对象，且支持嵌套多层/循环引用：

```java
  private void handleRowValuesForNestedResultMap(ResultSetWrapper rsw, ResultMap resultMap,
      ResultHandler<?> resultHandler, RowBounds rowBounds, ResultMapping parentMapping) throws SQLException {
    final DefaultResultContext<Object> resultContext = new DefaultResultContext<>();
    ResultSet resultSet = rsw.getResultSet();
    skipRows(resultSet, rowBounds);
    Object rowValue = previousRowValue;
    while (shouldProcessMoreRows(resultContext, rowBounds) && !resultSet.isClosed() && resultSet.next()) {
      final ResultMap discriminatedResultMap = resolveDiscriminatedResultMap(resultSet, resultMap, null);
      final CacheKey rowKey = createRowKey(discriminatedResultMap, rsw, null);
      Object partialObject = nestedResultObjects.get(rowKey);
      // issue #577 && #542
      if (mappedStatement.isResultOrdered()) {
        if (partialObject == null && rowValue != null) {
          nestedResultObjects.clear();
          storeObject(resultHandler, resultContext, rowValue, parentMapping, resultSet);
        }
        rowValue = getRowValue(rsw, discriminatedResultMap, rowKey, null, partialObject);
      } else {
        rowValue = getRowValue(rsw, discriminatedResultMap, rowKey, null, partialObject);
        if (partialObject == null) {
          storeObject(resultHandler, resultContext, rowValue, parentMapping, resultSet);
        }
      }
    }
    if (rowValue != null && mappedStatement.isResultOrdered() && shouldProcessMoreRows(resultContext, rowBounds)) {
      storeObject(resultHandler, resultContext, rowValue, parentMapping, resultSet);
      previousRowValue = null;
    } else if (rowValue != null) {
      previousRowValue = rowValue;
    }
  }
```

```java
  private boolean applyNestedResultMappings(ResultSetWrapper rsw, ResultMap resultMap, MetaObject metaObject,
      String parentPrefix, CacheKey parentRowKey, boolean newObject) {
    boolean foundValues = false;
    for (ResultMapping resultMapping : resultMap.getPropertyResultMappings()) {
      final String nestedResultMapId = resultMapping.getNestedResultMapId();
      if (nestedResultMapId != null && resultMapping.getResultSet() == null) {
        try {
          final String columnPrefix = getColumnPrefix(parentPrefix, resultMapping);
          final ResultMap nestedResultMap = getNestedResultMap(rsw.getResultSet(), nestedResultMapId, columnPrefix);
          if (resultMapping.getColumnPrefix() == null) {
            // try to fill circular reference only when columnPrefix
            // is not specified for the nested result map (issue #215)
            Object ancestorObject = ancestorObjects.get(nestedResultMapId);
            if (ancestorObject != null) {
              if (newObject) {
                linkObjects(metaObject, resultMapping, ancestorObject); // issue #385
              }
              continue;
            }
          }
          final CacheKey rowKey = createRowKey(nestedResultMap, rsw, columnPrefix);
          final CacheKey combinedKey = combineKeys(rowKey, parentRowKey);
          Object rowValue = nestedResultObjects.get(combinedKey);
          boolean knownValue = rowValue != null;
          instantiateCollectionPropertyIfAppropriate(resultMapping, metaObject); // mandatory
          if (anyNotNullColumnHasValue(resultMapping, columnPrefix, rsw)) {
            rowValue = getRowValue(rsw, nestedResultMap, combinedKey, columnPrefix, rowValue);
            if (rowValue != null && !knownValue) {
```

嵌套查询（`nestedQueryId`）走另一条路：`getNestedQueryMappingValue` 从当前 ResultSet 构造 nestedQuery 的 parameter（`prepareParameterForNestedQuery`，支持 composite key/columnPrefix），算 `executor.createCacheKey`；若 `executor.isCached(nestedQuery,key)` 为 true，用 `executor.deferLoad` 把加载挂到 M2 的 `BaseExecutor.deferredLoads`（等顶层查询结束后再 load），本行先返回 DEFERRED；否则 `new ResultLoader(...)` 算出 `resultLoader`，若 `propertyMapping.isLazy()`（ResultMapping.lazy 默认取 `configuration.isLazyLoadingEnabled()`，默认 false；XML `fetchType="lazy|eager"` 可覆盖）则 `lazyLoader.addLoader(property,metaResultObject,resultLoader)` 返回 DEFERRED，否则立即 `resultLoader.loadResult()`；`ResultLoaderMap` 配合代理工厂（`JavassistProxyFactory`）做懒加载，`aggressiveLazyLoading=false` 时只触发对应属性加载，`lazyLoadTriggerMethods` 默认 `equals/clone/hashCode/toString` 会触发全部；M2 的 `localCacheScope`/`deferLoad` 与这里联动。M3 的边界到 SQL 执行/resultset 映射为止，二级缓存 `<cache>`/TransactionalCache 在 M4，插件拦截这四个点（Executor/StatementHandler/ParameterHandler/ResultSetHandler）在 M5，`<if>/<foreach>/<bind>` 生成 BoundSql/AdditionalParameters 在 M6。

最后梳理自动映射与显式映射的覆盖顺序和缓存影响：`getRowValue` 先 automatic mappings 再 `applyPropertyMappings`，显式映射的列会进入 `ResultSetWrapper.getMappedColumnNames`，自动映射的 `getUnmappedColumnNames` 会排除这些列，`createAutomaticMappings` 还用 `resultMap.getMappedProperties().contains(property)` 避免同属性被自动映射覆盖，所以“显式 result 某个属性 + 同名列自动映射”不会重复设置；但显式映射的 column 拼写错误/列不存在时，`applyPropertyMappings` 会因 `mappedColumnNames.contains` 不成立而跳过，不会回退自动映射（`mappedProperties` 仍含该属性），结果就是该属性一直为 null——排查“resultMap 配了为什么字段还是空”优先检查列名与 `useColumnLabel`/别名、大小写、`columnPrefix` 和结果集是否真的返回该列；自动映射找不到属性/类型时由 `autoMappingUnknownColumnBehavior` 决定是否提示，默认 NONE 会静默跳过，适合快速定位时临时改成 WARNING/FAILING；`ResultSetWrapper` 的 autoMappingsCache 按 `resultMap.id:columnPrefix` 缓存，`constructorAutoMappingColumns` 在构造器自动映射后从 unmapped 列移除对应列，避免再次自动映射；嵌套结果用 `nestedResultObjects`/`previousRowValue` 合并，`resultOrdered=true` 时依赖 SQL 按父键排序并在父行切换时发射，`resultOrdered=false` 则同一父行的多行结果要保持 `nestedResultObjects` 直到结束，内存与 SQL 排序要配套；嵌套查询懒加载 `lazyLoadingEnabled=false` 默认 eager、`fetchType="lazy"`/`ResultMapping.lazy` 或全局开启才挂 `ResultLoaderMap`，`ResultLoader.loadResult` 会在需要时用 executor 再查一次（nestedQueryId 的语句/MappedStatement 必须存在，否则 `getMappedStatement(nestedQueryId)` 抛 `Mapped Statements collection does not contain value` 类错误）；`ResultMap` 的 discriminator 用列值查 `Discriminator.getMapIdFor` 并替换 ResultMap，映射 id 不存在则停止（不抛错），循环用 `pastDiscriminators` 防死循环；自定义 TypeHandler/ResultHandler/插件都可能在 M3 的映射链上截断默认逻辑，排错时先确认 `DefaultResultSetHandler`/`DefaultParameterHandler` 是否被 M5 插件替换。



![MyBatis statement handler and result mapping](03-StatementHandler与参数结果映射-figs/fig1-mapping.png)

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- **Statement**：`MappedStatement.Builder` 默认 `statementType=PREPARED`；`RoutingStatementHandler` 分派 `STATEMENT→Simple`、`PREPARED→Prepared`、`CALLABLE→Callable`，未知抛 `Unknown statement type`；`BaseStatementHandler.prepare`：`instantiateStatement`→`setStatementTimeout`（`ms.timeout` 优先 `configuration.defaultStatementTimeout`，再 `StatementUtil.applyTransactionTimeout`）→`setFetchSize`（`ms.fetchSize` 优先 `configuration.defaultFetchSize`），异常 close；`generateKeys` 只在 `boundSql==null` 时先 `KeyGenerator.processBefore`；`Simple` 无 parameterize，`Prepared`/`Callable` 走 `DefaultParameterHandler`；`Prepared` 的 `Jdbc3KeyGenerator` 用 `RETURN_GENERATED_KEYS`/`keyColumns`，`SelectKeyGenerator` 依赖 `processAfter`；`Callable` 的 `registerOutParameter` 必须有 `jdbcType`，`NUMERIC/DECIMAL` 可 `numericScale`，可 `jdbcTypeName`；`Callable.query/queryCursor/update` 都 `handleOutputParameters`（query 先 result 后 output，update 先 updateCount 后 output）。
- **Parameter**：`BoundSql`=sql（已替换 `#{}`→`?`）+parameterMappings+parameterObject+additionalParameters MetaObject；`DefaultParameterHandler` 跳过 OUT；值顺序 `additionalParameters`→null→简单类型直接 parameterObject→`MetaObject.getValue(property)`；typeHandler/jdbcType 来自 `ParameterMapping`，null 且 jdbcType 空→`configuration.jdbcTypeForNull`（默认 `JdbcType.OTHER`）；`typeHandler.setParameter(ps,i+1,value,jdbcType)`；`TypeException|SQLException`→`TypeException("Could not set parameters for mapping...")`；`ParameterMapping` 字段 property/mode/javaType(默认 Object.class)/jdbcType/numericScale/typeHandler/resultMapId/jdbcTypeName/expression；`ParameterMapping.Builder.resolveTypeHandler` 按 javaType/jdbcType。
- **结果默认值**：`Configuration` 默认 `useColumnLabel=true`、`mapUnderscoreToCamelCase=false`、`callSettersOnNulls=false`、`returnInstanceForEmptyRow=false`、`autoMappingBehavior=PARTIAL`、`autoMappingUnknownColumnBehavior=NONE`、`jdbcTypeForNull=OTHER`、`safeRowBoundsEnabled=false`、`safeResultHandlerEnabled=true`、`argNameBasedConstructorAutoMapping=false`、`useGeneratedKeys=false`、`lazyLoadingEnabled=false`、`aggressiveLazyLoading=false`、`lazyLoadTriggerMethods={equals,clone,hashCode,toString}`、`defaultFetchSize=null`、`defaultStatementTimeout=null`、`defaultResultSetType=null/DEFAULT`；`DefaultResultSetHandler.handleResultSets` 单结果集折叠为单一 List，多结果集返回 List 的列表；`handleCursorResultSets` 必须恰好 1 个 ResultMap；`handleResultSet` finally 关闭 ResultSet；`handleRowValues`：嵌套结果+`safeRowBoundsEnabled=true` 非默认 RowBounds 抛错，嵌套结果+`safeResultHandlerEnabled=true`+自定义 ResultHandler+`resultOrdered=false` 抛错。
- **结果映射**：`ResultSetWrapper` 构造读 metaData 缓存 columnNames（useColumnLabel）/jdbcTypes/classNames；`getTypeHandler` 属性类型+列 JDBC→列 javaType+JDBC→ObjectTypeHandler；`getMappedColumnNames/getUnmappedColumnNames` 按 resultMap+prefix 缓存；`getRowValue` 创建对象→自动映射（`resultMap.autoMapping` 优先；嵌套仅 FULL，普通非 NONE）→显式 property mapping→`foundValues||returnInstanceForEmptyRow`；`applyAutomaticMappings` 跳过 resultMap 显式 mapped 属性，`findProperty(column,mapUnderscoreToCamelCase)`；`autoMappingUnknownColumnBehavior` 默认 NONE；`applyPropertyMappings` 只处理显式映射列（mappedColumnNames 大小写不敏感），composite/resultSet/nestedQuery 特殊；`createResultObject`：typeHandler→constructorMappings→接口/无参构造→自动构造器（单构造器/@AutomapConstructor/argNameBased 或失败）；`resolveDiscriminatedResultMap` 用 discriminator 列→getMapIdFor(value) 循环并防环；嵌套结果 `resultOrdered`/rowKey/nestedResultObjects/ancestorObjects/columnPrefix/notNullColumns；嵌套查询 `nestedQueryId`：缓存命中用 `deferLoad`，否则 `ResultLoader`，lazy 默认 false（`ResultMapping.lazy` 取 `lazyLoadingEnabled`），eager 立即 load，`ResultLoaderMap` 挂起，触发方法受 `lazyLoadTriggerMethods` 影响；`parameterHandler`/`resultSetHandler`/`statementHandler` 都在 Configuration 工厂里 `pluginAll`（M5）。

### 7.2 排障清单

- **参数错误/TypeException**：`Could not set parameters for mapping: ...` 是 `DefaultParameterHandler` 包住 `TypeException|SQLException`；先看 `ParameterMapping` 的 property/mode/javaType/jdbcType/typeHandler；`#{name}` 在 `BoundSql.parameterMappings` 找不到对应 getter/Map key 会由 MetaObject 抛 `ReflectionException`（M1 的 `ParamMap` 缺 key 会先报 `Parameter 'x' not found`）；null 值未设 jdbcType 时用 `jdbcTypeForNull=OTHER`，某些驱动需要显式 `jdbcType=...`（如 `#{name,jdbcType=VARCHAR}`）；自定义 `typeHandler` 在 ParameterMapping.Builder 解析/`typeHandler` 属性覆盖，`UnknownTypeHandler` 只按运行时类型再找；`SimpleStatementHandler` 是 Statement（`parameterize` 空），无法绑 `#{...}`，需 `statementType=PREPARED`；`OUT` 参数不能在 input 参数里绑（DefaultParameterHandler 跳过），Callable 的 OUT/INOUT 必须显式 jdbcType，否则 `registerOutputParameters` 抛 `The JDBC Type must be specified for output parameter`。
- **结果列映射不上/自动映射不生效**：默认 `mapUnderscoreToCamelCase=false`，`user_name` 不会自动映射 `userName`，改列别名或设 `mapUnderscoreToCamelCase=true`；`useColumnLabel=true` 默认按 `getColumnLabel`，驱动/别名不匹配时看 `useColumnLabel`；`autoMappingBehavior=PARTIAL` 只对无嵌套结果映射自动映射，association/collection/嵌套结果自动映射要 `FULL`；`resultMap.autoMapping="false"` 显式关闭；`autoMappingUnknownColumnBehavior` 默认 NONE，WARNING 需把 `org.apache.ibatis.session.AutoMappingUnknownColumnBehavior` 日志级别设 WARN，FAILING 直接 `SqlSessionException`；`callSettersOnNulls=false` 时 null 不调 setter，`returnInstanceForEmptyRow=false` 时空行返回 null；显式 `<result>` 列必须在结果集列中（大小写不敏感），typo/列不存在会被跳过或映射 null（若 `null` 值且 setter 非 primitive 默认不设）；`ResultSetWrapper.getTypeHandler` 找不到属性类型 handler 会回退列 JDBC/javaType/ObjectTypeHandler，返回字符串/对象不奇怪。
- **ResultHandler/RowBounds/嵌套结果异常**：`nested result mappings cannot be safely constrained by RowBounds...`→`safeRowBoundsEnabled=true`（默认 false）且对嵌套结果用了非默认 RowBounds，关 safe 或改用分页；`cannot be safely used with a custom ResultHandler...`→`safeResultHandlerEnabled=true`（默认 true）且嵌套结果+自定义 ResultHandler+`resultOrdered=false`，设 `resultOrdered=true` 或关 safe；`nested result mappings` 排序相关若结果集不按父行有序会导致父行被重复/漏合并，设 `resultOrdered=true` 时可边读边发上一行，注意内存/性能；`A query was run and no Result Maps were found...`→statement 没有 resultType/resultMap 且查询确实返回结果集，补 `resultMap/resultType`；`Cursor results cannot be mapped to multiple resultMaps`→游标查询只能 1 个 ResultMap；`Do not know how to create an instance of ...`→结果类型无默认构造且 constructorMappings/自动构造器不匹配，补 `<constructor>`/`@ConstructorArgs`/`@AutomapConstructor` 或 `argNameBasedConstructorAutoMapping`；`TooManyResultsException` 属于 `DefaultSqlSession.selectOne`（M1/M2），不是 ResultSetHandler 映射错。
- **存储过程/OUT/ref cursor**：Callable 语句 `OUT/INOUT` 需要在 `parameterMappings` 中显式 `mode=OUT/INOUT`、`jdbcType`、`javaType`，`ResultSet` 输出还要 `resultMapId`；`handleOutputParameters` 按 `i+1` 从 CallableStatement 取值写回 parameterObject，参数对象若为 null 或属性不可写会失败；ref cursor 处理内部用 `ResultSetWrapper` 读行并 finally close；存储过程返回结果集时 `handleResultSets` 与 `handleOutputParameters` 都要正确；不要把 `OUT` 参数当成输入参数，也不要在 Prepared 模式里写 `mode=OUT`（没有 registerOutParameter）。
- **延迟加载/嵌套查询**：`nestedQueryId` 是额外 SQL，不是 JOIN；`lazyLoadingEnabled` 默认 false（eager），XML `fetchType="lazy"`/`ResultMapping.lazy` 才懒加载（或配置打开 `lazyLoadingEnabled`）；懒加载代理需要 `proxyFactory`（默认 Javassist）、`lazyLoadTriggerMethods`（默认 equals/clone/hashCode/toString）触发；`aggressiveLazyLoading=false` 只加载当前属性，true 会加载全部；`executor.isCached` 命中时用 `deferLoad` 等顶层查询结束后从一级缓存读，避免 N+1 或延迟加载断层；`nestedQuery` 参数由当前行列 `columnPrefix`/composite key 构造，列前缀写错会查不到；`resultOrdered=true` 在嵌套结果 JOIN 中减少内存但要求 SQL 按父键排序；循环引用靠 `ancestorObjects` + `ResultLoaderMap`/代理处理。
- **TypeHandler/自定义转换**：`#{p,typeHandler=xxx}`/`@Param`/ResultMapping `typeHandler` 显式覆盖；`javaType`/`jdbcType` 组合影响 `TypeHandlerRegistry.getTypeHandler` 选型；枚举默认 `EnumTypeHandler`（name），要 ordinal 用 `EnumOrdinalTypeHandler`；日期/JSR310 类型在 3.5.20 有 `Instant/LocalDate/LocalTime/LocalDateTime/OffsetDateTime/ZonedDateTime` TypeHandler；注册自定义 TypeHandler 后要确认它覆盖的 `(javaType,jdbcType)` 优先级；`UnknownTypeHandler` 的兜底不要当作业务 handler，需给 `ParameterMapping`/`ResultMapping` 明确类型；`ResultSetWrapper` 缓存按 columnName/resultMap+prefix，结果集列标签重复时按 JSql 别名区分。
- **Statement 类型/KeyGenerator**：`statementType` 默认 PREPARED；`Simple` 无参数、走 `execute(sql)`，适合无参 SQL/DDL；`Prepared` 负责参数和 `PreparedStatement` 批量；`Callable` 负责存储过程和 OUT；`Jdbc3KeyGenerator` 与 `SelectKeyGenerator` 的 `processAfter` 时机不同（Simple 分支/Prepared 分支/Callable 分支），批量主键由 M2 `BatchExecutor.doFlushStatements` 的 `processBatch/processAfter` 处理；XML/注解 `useGeneratedKeys/keyProperty/keyColumn` 要对应；`@Options(fetchSize/timeout/statementType/resultSetType)` 会进 MappedStatement，`defaultStatementTimeout/defaultFetchSize/defaultResultSetType` 是全局兜底；`StatementUtil.applyTransactionTimeout` 同时受事务超时影响。
- **缓存/插件/动态 SQL 边界**：`ResultHandler` 查询绕过 M2 一级缓存（M2）；`queryCursor` 不走本地缓存、`handleCursorResultSets` 只支持单 ResultMap；`autoMapping` 改成 `FULL` 才嵌套自动映射；参数/结果 TypeHandler 与动态 SQL（M6）的 `additionalParameters`/`BoundSql` 强绑定；四个拦截点（Executor/StatementHandler/ParameterHandler/ResultSetHandler）在 Configuration 工厂 `pluginAll`，M5 的插件在 `prepare/parameterize/update/query/getResult` 上包一层，排错时注意代理后的 handler 可能改变 `StatementHandler`/`ResultSetHandler` 行为。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| StatementHandler 体系与默认值？ | `Configuration.newStatementHandler` 创建 `RoutingStatementHandler` 后 `pluginAll`；`RoutingStatementHandler` 按 `MappedStatement.statementType`（Builder 默认 PREPARED）分派 Simple（STATEMENT，无参数、`Statement.addBatch(sql)`、`execute(sql)`）、Prepared（PREPARED，`prepareStatement`/`setParameters`/`addBatch()`）、Callable（CALLABLE，`prepareCall`、先 `registerOutParameter` 再 `setParameters`、执行后 `handleOutputParameters`），未知抛 `Unknown statement type`；`BaseStatementHandler` 构造生成 Key（boundSql 为空时）/boundSql/ParameterHandler/ResultSetHandler，`prepare` 设 queryTimeout（ms.timeout→defaultStatementTimeout→StatementUtil.applyTransactionTimeout）、fetchSize（ms.fetchSize→defaultFetchSize），异常关闭 Statement。 |
| `#{}` 参数如何绑定？空值/OUT？ | `BoundSql` 含最终 sql（`?`）、ParameterMappings、parameterObject、additionalParameters（foreach/bind）；`DefaultParameterHandler` 跳过 OUT；取值 additional→null→有 TypeHandler 的 parameterObject→MetaObject.getValue(property)；`ParameterMapping` 的 typeHandler/jdbcType 解析，null 且 jdbcType 空用 `configuration.jdbcTypeForNull`（默认 OTHER）；调用 `typeHandler.setParameter(ps,i+1,value,jdbcType)`；TypeException/SQLException 包 `Could not set parameters for mapping`；Callable OUT/INOUT 必须有 jdbcType，`registerOutParameter`（numericScale/jdbcTypeName 可选），结果由 `handleOutputParameters` 按 i+1 取回并写回参数对象。 |
| 自动映射/显式映射/构造器？ | 默认 `autoMappingBehavior=PARTIAL`（无嵌套结果的映射自动映射；嵌套关联要 FULL；NONE 关闭），`resultMap.autoMapping` 可逐 map 覆盖；`mapUnderscoreToCamelCase=false`，`useColumnLabel=true`；`ResultSetWrapper` 缓存列名/JDBC类型/javaType，`getUnmappedColumnNames` 取未显式映射列，`findProperty` + setter/typeHandler 匹配；`autoMappingUnknownColumnBehavior=NONE`（WARNING/FAILING 可选）；显式 `propertyMappings` 只处理 mappedColumns（大小写不敏感），composite/resultSet/nestedQuery 特殊；`createResultObject`：有结果类型 TypeHandler→primitive 结果；constructorMappings→构造器；接口/默认构造→ObjectFactory.create；否则自动构造器（单构造/`@AutomapConstructor`/`argNameBasedConstructorAutoMapping`）或抛 `Do not know how to create an instance`。 |
| ResultSetHandler 结果集/游标/ResultHandler？ | `handleResultSets` 用 ResultMaps 数量逐个处理结果集，无 ResultHandler 用 DefaultResultHandler 收集，`collapseSingleResultList`（单结果集 List、多结果集 List of List），每 ResultSet finally 关闭；`handleCursorResultSets` 必须恰好 1 个 ResultMap，否则抛 `Cursor results cannot be mapped to multiple resultMaps`，返回 DefaultCursor；`handleResultSet` 有 parentMapping 走嵌套结果集 linkToParents，否则默认/自定义 handler；`handleRowValues` 嵌套结果 vs 普通，安全开关 `safeRowBoundsEnabled=false`、`safeResultHandlerEnabled=true`；`handleOutputParameters` 处理 OUT/INOUT（含 ref cursor ResultMap）；`ResultHandler` 逐行回调、`RowBounds` 用 skipRows/limit。 |
| 嵌套结果/嵌套查询/延迟加载/鉴别器？ | `nestedResultMapId`：JOIN 结果映射，`handleRowValuesForNestedResultMap` 用 rowKey/`nestedResultObjects`/`ancestorObjects` 合并父子行，`resultOrdered` 控制父行变化时清缓存/提前发射，`columnPrefix`/`notNullColumns` 控制空关联，循环引用 `linkObjects`；`nestedQueryId`：额外查询，`isCached`→`deferLoad`（M2 deferredLoads），否则 `ResultLoader`，`ResultMapping.isLazy()` 默认取 `lazyLoadingEnabled=false`（XML fetchType 可覆盖），lazy 时 `ResultLoaderMap` 返回 DEFERRED，eager 立即 loadResult；`aggressiveLazyLoading=false`，`lazyLoadTriggerMethods=equals/clone/hashCode/toString`，`proxyFactory=JavassistProxyFactory`；`resolveDiscriminatedResultMap` 按 discriminator 列值 `getMapIdFor` 循环切换 ResultMap 带防环。 |
| 常见异常与边界？ | `Do not know how to create an instance of`=无默认构造且无 constructor mapping/自动构造器不匹配；`Unknown statement type`=statementType 非法；`The JDBC Type must be specified for output parameter`=Callable OUT 缺 jdbcType；`Could not set parameters for mapping`=参数 property/TypeHandler/jdbcType 绑定失败；`Cursor results cannot be mapped to multiple resultMaps`=游标多 ResultMap；`...cannot be safely constrained by RowBounds`/`...custom ResultHandler`=safeRowBounds/safeResultHandler 检查；`A query was run and no Result Maps were found`=查询有结果集但无 resultMap/resultType；`Unknown column ...`=autoMappingUnknownColumnBehavior FAILING；`TypeException`=类型转换/未设值；`TooManyResultsException` 来自 selectOne（M2）；`lazyLoading` 不生效看 `lazyLoadingEnabled`/fetchType/触发方法/代理工厂/嵌套查询条件；`N+1` 用 join nestedResultMap 或批量预取。 |

## 八、写在最后

M3 的骨架是“**SQL 执行适配（StatementHandler）+ 参数绑定（ParameterHandler/TypeHandler）+ 结果集映射（ResultSetHandler/ResultSetWrapper）**”：`Configuration` 工厂把 `StatementHandler`/`ParameterHandler`/`ResultSetHandler` 都经 `pluginAll`（M5），`BaseStatementHandler` 统一处理 key 生成、BoundSql、queryTimeout/fetchSize 与异常关闭，`RoutingStatementHandler` 按默认 PREPARED 分派 Simple/Prepared/Callable（Simple 无参数、Prepared 走 `setParameters` 和 `addBatch`、Callable 先注册 OUT 参数并回写）；参数侧 `BoundSql`（sql/parameterMappings/parameterObject/additionalParameters）+ `ParameterMapping` + `DefaultParameterHandler`（OUT 跳过、additional 优先、简单类型直取、MetaObject 属性、null jdbcType 用 OTHER、TypeException）与 `TypeHandlerRegistry` 组合；结果侧 `DefaultResultSetHandler` 的 `handleResultSets`/`handleCursorResultSets`（单 ResultMap）/`handleOutputParameters`（OUT/ref cursor）/`handleResultSet`（结果集关闭、parentMapping），行映射区分普通与嵌套（rowKey/nestedResultObjects/ancestorObjects/resultOrdered/columnPrefix/notNullColumns），自动映射（PARTIAL/FULL/NONE、UnknownColumnBehavior、mapUnderscoreToCamelCase、useColumnLabel、callSettersOnNulls、returnInstanceForEmptyRow）、显式 property mapping（mappedColumns/composite/nestedQuery/resultSet）、构造器（constructorMappings/`@AutomapConstructor`/argNameBasedConstructorAutoMapping）、嵌套查询（deferredLoad/ResultLoader/lazyLoadingEnabled/ResultLoaderMap）与 discriminator；`ResultSetWrapper` 的列元数据缓存与 TypeHandler 多级回退贯穿自动/显式/嵌套映射。参数默认值、null 处理、类型回退与异常文案是排障主要抓手；M4 将把 M2 的 `CachingExecutor`/BaseExecutor localCache 与 `<cache>/TransactionalCache` 完整接上，M5 展开四个拦截点的插件包装，M6 把 `<if>/<foreach>/<bind>` 如何生成这里的 BoundSql/additionalParameters 讲透。

> **本文校验**：MyBatis 3.5.20（tag `mybatis-3.5.20`，tag 对象 `371741f3cbdb15c17d1c460e973b6d43d3aa837b`，commit `2b294fac36063924d29b79f3400264bcaa0771e0`，tag date 2026-12-11 UTC）；代码片段来自 3.5.20 源码节选，依据包括 `Configuration`、`StatementHandler`、`BaseStatementHandler`、`RoutingStatementHandler`、`SimpleStatementHandler`、`PreparedStatementHandler`、`CallableStatementHandler`、`DefaultParameterHandler`、`ParameterMapping`、`BoundSql`、`ResultSetWrapper`、`ResultSetHandler`、`DefaultResultSetHandler`、`ResultMap`、`ResultMapping`、`TypeHandlerRegistry`、`TypeHandler`、`UnknownTypeHandler`、`JdbcType`、`AutoMappingBehavior`、`AutoMappingUnknownColumnBehavior`、`MappedStatement` 等；默认值与细节以源码为准。
