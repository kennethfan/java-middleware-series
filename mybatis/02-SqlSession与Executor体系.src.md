# MyBatis 源码深挖 ②/6 · SqlSession 与 Executor 体系：DefaultSqlSession、事务与四种 Executor

**先给 MyBatis 3.5.20 的会话/执行器定三个结论：** ① **`SqlSession` 不是线程安全的“连接”，而是“一个事务范围内的门面”**：`SqlSessionFactory.openSession()` 默认用 `configuration.getDefaultExecutorType()`（`ExecutorType.SIMPLE`）、隔离级别 `null`、`autoCommit=false` 调 `openSessionFromDataSource`；该方法从 `Environment` 取 `TransactionFactory`（缺失环境/事务工厂时 `getTransactionFactoryFromEnvironment` 退回 `ManagedTransactionFactory`，但后续仍需 `Environment.getDataSource()`），用 `transactionFactory.newTransaction(dataSource, level, autoCommit)` 建 `Transaction`，再 `configuration.newExecutor(tx, execType)` 建 `Executor`，最后 `new DefaultSqlSession(configuration, executor, autoCommit)`。`DefaultSqlSession` 只保存 `Configuration`、`Executor`、`autoCommit` 和 `dirty` 标记；没有连接/线程绑定，`DefaultSqlSession` 不是线程安全的，手工使用必须在单线程/同一事务内 `openSession`→使用→`commit/rollback`→`close`；Spring 的 `SqlSessionTemplate` 才是线程安全的代理（每次操作从 Spring 事务同步管理器拿/建 session）。② **`Executor` 决定“SQL 怎么执行 + 一级缓存 + 二级缓存入口”**：`Configuration.newExecutor(transaction, executorType)` 根据 `SIMPLE/REUSE/BATCH` 分别 new `SimpleExecutor`/`ReuseExecutor`/`BatchExecutor`；`cacheEnabled=true`（默认）时再包一层 `CachingExecutor`（二级缓存入口）；最后 `interceptorChain.pluginAll(executor)` 包插件（M5）。`ExecutorType.SIMPLE` 每次 `doUpdate/doQuery` 都 `newStatementHandler`→`prepareStatement`→执行→`closeStatement`；`REUSE` 在单个 `SqlSession` 内用 `Map<String,Statement>` 按 SQL 复用 `Statement`（不批量，直到 `doFlushStatements`/`close` 才关闭）；`BATCH` 连续相同 `(MappedStatement,sql)` 的 update 复用 `Statement` 并 `addBatch`，`doUpdate` 返回哨兵 `BATCH_UPDATE_RETURN_VALUE=Integer.MIN_VALUE+1002`，并非真实影响行数；执行查询/游标或 `flushStatements`/`commit` 时才 `executeBatch` 并把真实 `updateCounts` 放进 `BatchResult`。③ **`BaseExecutor` 是模板父类，`DefaultSqlSession` 的每个 SQL 操作都落到它或 `CachingExecutor`**：`query` 构造 `CacheKey`（`ms.id + rowBounds.offset/limit + boundSql.sql + 每个非 OUT 参数值 + environment.id`），`resultHandler==null` 时先查 `PerpetualCache("LocalCache")`，未命中用 `EXECUTION_PLACEHOLDER` 占位再 `doQuery`、回填 `localCache`；`queryStack==0` 且 `ms.isFlushCacheRequired()` 先清缓存；`queryStack==0` 结束时执行 `deferredLoads` 并（`localCacheScope=STATEMENT` 时）清空本地缓存；`update` 先 `clearLocalCache`；`commit(required)` 清本地缓存、`flushStatements()`、按 `required` 调 `transaction.commit()`；`rollback(required)` 清缓存、`flushStatements(true)`（不执行未刷新的 batch）、按 `required` 回滚；`close(forceRollback)` 先 `rollback(forceRollback)` 再关事务并置 closed。`CachingExecutor` 只在 `ms.getCache()!=null && ms.isUseCache() && resultHandler==null` 且无 `CALLABLE` OUT 参数时查/填 `TransactionalCacheManager` 的二级缓存，事务提交/关闭时统一提交或回滚。**`DefaultSqlSession` 的 commit/rollback/close 逻辑**：`isCommitOrRollbackRequired(force) = (!autoCommit && dirty) || force`；`insert/delete` 都走 `update` 并置 `dirty=true`；`commit()` 调 `commit(false)`，只有 `!autoCommit && dirty` 或显式 `force=true` 才把 `required` 传给 executor；`close()` 调 `executor.close(isCommitOrRollbackRequired(false))`，所以 `autoCommit=false` 且执行过写操作却没有 commit/rollback 时，`close` 会以 `forceRollback=true` 回滚；`autoCommit=true` 时写操作由 JDBC 自动提交，`close` 不再强制回滚（除非显式 force）。`openSession(Connection)` 不是从 DataSource 建连接：它读取现有连接的 `getAutoCommit()`（异常时 failover 为 true），用 `transactionFactory.newTransaction(connection)`，不会替调用方改提交模式；`JdbcTransaction(Connection)` 在 close 时仍会 `resetAutoCommit`（把 autoCommit 置回 true，除非 `skipSetAutoCommitOnClose=true`），`ManagedTransaction` 的 commit/rollback 是空操作。**先纠正七个误区**：① “`SqlSession` 是线程安全的/可以全局单例”——`DefaultSqlSession`、`SimpleExecutor`/`ReuseExecutor`/`BatchExecutor`、`JdbcTransaction` 都不是线程安全；线程安全的是 Spring `SqlSessionTemplate`/MyBatis `SqlSessionManager`（ThreadLocal），不是 `DefaultSqlSession`；② “`openSession()` 默认 autoCommit=true 或默认用 REUSE/BATCH”——默认 `configuration.defaultExecutorType=SIMPLE`、`autoCommit=false`；`openSession(true)` 才自动提交，`openSession(ExecutorType.BATCH)` 才用 BATCH；③ “`SIMPLE`/`REUSE`/`BATCH` 只是性能名字，行为一样”——SIMPLE 每语句新建/关闭 Statement；REUSE 按 SQL 复用 Statement 到 session flush/close；BATCH 把连续同 SQL 的写入 addBatch，查询前会先 flush 未执行 batch，`BatchExecutor.doUpdate` 返回 `Integer.MIN_VALUE+1002` 哨兵；④ “`cacheEnabled=true` 只影响一级缓存/`cacheEnabled=false` 会关掉全部缓存”——`cacheEnabled` 决定 `Configuration.newExecutor` 是否包 `CachingExecutor`（二级缓存入口），`SIMPLE/REUSE/BATCH` 下的 `BaseExecutor.localCache` 一级缓存始终存在；⑤ “一级缓存越 session、每次查询都会用、`ResultHandler` 也走缓存”——一级缓存是 `BaseExecutor.localCache`，属于单个 `Executor`/`SqlSession`；`ResultHandler!=null` 时跳过本地缓存；`localCacheScope=STATEMENT` 在每次顶层查询结束清空；`flushCache=true`/update 会清本地缓存；`queryCursor` 不查本地缓存；⑥ “`commit()` 总会提交事务/`close()` 总会自动 commit”——`commit()` 只在 `isCommitOrRollbackRequired(false)` 为真（`!autoCommit && dirty`）时提交；`close()` 对 `autoCommit=false` 且 dirty 的 session 是 **rollback**；`autoCommit=true` 时由 JDBC 自动提交；`force=true` 才强制；⑦ “`CachingExecutor` 就是二级缓存实现，开了就有缓存”——`CachingExecutor` 只是二级缓存入口，只有 statement 配了 `cache` 且 `useCache=true`、`resultHandler==null`、没有 CALLABLE OUT 参数才走二级缓存；`<cache>`/namespace、事务性缓存、提交/回滚语义在 M4 展开；`cacheEnabled=false` 连入口都没有。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MyBatis 子系列 6 篇（核心 5 + 扩展 1），本文第 2 篇（核心）：SqlSession 与 Executor 体系。源码锁定 **MyBatis 3.5.20**（tag `mybatis-3.5.20`，tag 对象 `371741f3cbdb15c17d1c460e973b6d43d3aa837b`，commit `2b294fac36063924d29b79f3400264bcaa0771e0`）。M1 Mapper 代理/注册；M2 SqlSession/Executor；M3 StatementHandler 参数/结果映射（扩展）；M4 一级/二级缓存；M5 插件/拦截器链；M6 动态 SQL。
>
> **先纠正七个误区**：① `DefaultSqlSession` 非线程安全，保存单个 `Executor`/事务，不能全局复用；`SqlSessionTemplate`/`SqlSessionManager` 才线程安全；② 默认 `openSession` 是 `SIMPLE + autoCommit=false`，不是自动提交/REUSE/BATCH；③ SIMPLE/REUSE/BATCH 的真实差异在 Statement 生命周期、批量与查询前 flush，BATCH 的 update 返回哨兵不是真实行数；④ `cacheEnabled` 控制 `CachingExecutor`（二级缓存入口），不控制 `BaseExecutor.localCache` 一级缓存；⑤ 一级缓存只在同一 Executor/SqlSession、无 ResultHandler、非 queryCursor 时命中，`STATEMENT` scope 每顶层查询清空；⑥ `commit()` 需要 `!autoCommit && dirty` 或 force，`close()` 对未提交的 autoCommit=false session 执行 rollback；⑦ `CachingExecutor` 还要 statement `<cache>`、`useCache=true`、无 OUT 参数，M4 才展开二级缓存。**下面逐层读工厂、会话、模板、三种物理执行器、CachingExecutor 和事务。**

---

## 一、从 openSession 到 DefaultSqlSession

`DefaultSqlSessionFactory` 的 `openSession()` 默认走 `openSessionFromDataSource(configuration.getDefaultExecutorType(), null, false)`；`openSession(boolean autoCommit)`、`ExecutorType`、`TransactionIsolationLevel`、`Connection` 都是重载；`openSession()` 不建连接（`JdbcTransaction` 传入 dataSource 是懒打开），只建 `Transaction` 与 `Executor`：

```java
  @Override
  public SqlSession openSession() {
    return openSessionFromDataSource(configuration.getDefaultExecutorType(), null, false);
  }

  @Override
  public SqlSession openSession(boolean autoCommit) {
    return openSessionFromDataSource(configuration.getDefaultExecutorType(), null, autoCommit);
  }

  @Override
  public SqlSession openSession(ExecutorType execType) {
    return openSessionFromDataSource(execType, null, false);
  }

  @Override
  public SqlSession openSession(TransactionIsolationLevel level) {
    return openSessionFromDataSource(configuration.getDefaultExecutorType(), level, false);
  }

  @Override
  public SqlSession openSession(ExecutorType execType, TransactionIsolationLevel level) {
    return openSessionFromDataSource(execType, level, false);
  }

  @Override
  public SqlSession openSession(ExecutorType execType, boolean autoCommit) {
    return openSessionFromDataSource(execType, null, autoCommit);
  }
```

```java
  private SqlSession openSessionFromDataSource(ExecutorType execType, TransactionIsolationLevel level,
      boolean autoCommit) {
    Transaction tx = null;
    try {
      final Environment environment = configuration.getEnvironment();
      final TransactionFactory transactionFactory = getTransactionFactoryFromEnvironment(environment);
      tx = transactionFactory.newTransaction(environment.getDataSource(), level, autoCommit);
      final Executor executor = configuration.newExecutor(tx, execType);
      return createSqlSession(configuration, executor, autoCommit);
    } catch (Exception e) {
      closeTransaction(tx); // may have fetched a connection so lets call close()
      throw ExceptionFactory.wrapException("Error opening session.  Cause: " + e, e);
    } finally {
      ErrorContext.instance().reset();
    }
  }
```

`openSessionFromConnection` 用于外部已持有 `Connection` 的场景：它从连接读取 autoCommit（读失败 failover true），用 `transactionFactory.newTransaction(connection)` 包事务，仍然走 `configuration.newExecutor(tx, execType)`；`getTransactionFactoryFromEnvironment` 在环境或事务工厂为空时回退 `new ManagedTransactionFactory()`（但数据源仍来自 Environment，所以正常配置必须给 Environment）：

```java
  private SqlSession openSessionFromConnection(ExecutorType execType, Connection connection) {
    try {
      boolean autoCommit;
      try {
        autoCommit = connection.getAutoCommit();
      } catch (SQLException e) {
        // Failover to true, as most poor drivers
        // or databases won't support transactions
        autoCommit = true;
      }
      final Environment environment = configuration.getEnvironment();
      final TransactionFactory transactionFactory = getTransactionFactoryFromEnvironment(environment);
      final Transaction tx = transactionFactory.newTransaction(connection);
      final Executor executor = configuration.newExecutor(tx, execType);
      return createSqlSession(configuration, executor, autoCommit);
    } catch (Exception e) {
      throw ExceptionFactory.wrapException("Error opening session.  Cause: " + e, e);
    } finally {
      ErrorContext.instance().reset();
    }
  }

  private TransactionFactory getTransactionFactoryFromEnvironment(Environment environment) {
    if (environment == null || environment.getTransactionFactory() == null) {
      return new ManagedTransactionFactory();
    }
    return environment.getTransactionFactory();
  }
```

`DefaultSqlSession` 构造只保存 `configuration/executor/autoCommit/dirty=false`；`selectOne` 调 `selectList`，列表长度 1 返回唯一元素、>1 抛 `TooManyResultsException("Expected one result (or null) to be returned by selectOne(), but found: N")`、0 返回 null；`selectList` 内部 `configuration.getMappedStatement(statement)`、`dirty |= ms.isDirtySelect()`、`executor.query(ms, wrapCollection(parameter), rowBounds, handler)`，异常统一 `ExceptionFactory.wrapException` 并 finally `ErrorContext.reset()`；`selectCursor` 同样 `dirty |= ms.isDirtySelect()` 并把 `Cursor` 注册到 `cursorList`，`close()` 时统一关闭；`selectMap` 复用 `selectList` 后用 `DefaultMapResultHandler` 按 `@MapKey` 写 Map：

```java
  public DefaultSqlSession(Configuration configuration, Executor executor, boolean autoCommit) {
    this.configuration = configuration;
    this.executor = executor;
    this.dirty = false;
    this.autoCommit = autoCommit;
  }

  public DefaultSqlSession(Configuration configuration, Executor executor) {
    this(configuration, executor, false);
  }

  @Override
  public <T> T selectOne(String statement) {
    return this.selectOne(statement, null);
  }

  @Override
  public <T> T selectOne(String statement, Object parameter) {
    // Popular vote was to return null on 0 results and throw exception on too many.
    List<T> list = this.selectList(statement, parameter);
    if (list.size() == 1) {
      return list.get(0);
    }
    if (list.size() > 1) {
      throw new TooManyResultsException(
          "Expected one result (or null) to be returned by selectOne(), but found: " + list.size());
    } else {
      return null;
    }
  }
```

```java
  public <E> List<E> selectList(String statement, Object parameter, RowBounds rowBounds) {
    return selectList(statement, parameter, rowBounds, Executor.NO_RESULT_HANDLER);
  }

  private <E> List<E> selectList(String statement, Object parameter, RowBounds rowBounds, ResultHandler handler) {
    try {
      MappedStatement ms = configuration.getMappedStatement(statement);
      dirty |= ms.isDirtySelect();
      return executor.query(ms, wrapCollection(parameter), rowBounds, handler);
    } catch (Exception e) {
      throw ExceptionFactory.wrapException("Error querying database.  Cause: " + e, e);
    } finally {
      ErrorContext.instance().reset();
    }
  }
```

`insert` 直接委托 `update(statement,parameter)`，`delete` 同样委托 `update`；`update` 先 `dirty=true`，再 `configuration.getMappedStatement` 和 `executor.update(ms, wrapCollection(parameter))`；`commit(force)`/`rollback(force)` 把 `isCommitOrRollbackRequired(force)` 传给 executor，成功/异常按 `ExceptionFactory.wrapException` 包装；`flushStatements` 委托 executor；`getMapper` 回到 M1 的 `configuration.getMapper(type,this)`；`clearCache` 只清 executor 的本地缓存：

```java
  public int update(String statement, Object parameter) {
    try {
      dirty = true;
      MappedStatement ms = configuration.getMappedStatement(statement);
      return executor.update(ms, wrapCollection(parameter));
    } catch (Exception e) {
      throw ExceptionFactory.wrapException("Error updating database.  Cause: " + e, e);
    } finally {
      ErrorContext.instance().reset();
    }
  }

  @Override
  public int delete(String statement) {
    return update(statement, null);
  }

  @Override
  public int delete(String statement, Object parameter) {
    return update(statement, parameter);
  }

  @Override
  public void commit() {
    commit(false);
  }

  @Override
  public void commit(boolean force) {
    try {
      executor.commit(isCommitOrRollbackRequired(force));
      dirty = false;
    } catch (Exception e) {
      throw ExceptionFactory.wrapException("Error committing transaction.  Cause: " + e, e);
    } finally {
      ErrorContext.instance().reset();
    }
```

```java
  @Override
  public void close() {
    try {
      executor.close(isCommitOrRollbackRequired(false));
      closeCursors();
      dirty = false;
    } finally {
      ErrorContext.instance().reset();
    }
```

`close()` 的关键是 `executor.close(isCommitOrRollbackRequired(false))` + `closeCursors()` + `dirty=false`；`isCommitOrRollbackRequired(force)` 是 `(!autoCommit && dirty) || force`（第 315-317 行），所以 `autoCommit=false` 且执行过 update/delete/insert（或有 `dirtySelect`）的 session 在 `close()` 时会以 `forceRollback=true` 进入 `BaseExecutor.close` 的 `rollback(true)`；`autoCommit=true` 时写操作已由数据库自动提交，只有显式 `commit(true)/rollback(true)` 才会强制事务操作。`wrapCollection` 调用 `ParamNameResolver.wrapToMapIfCollection(object,null)`，把传入的集合/数组包装为 `collection`/`list`/`array` 键（和 M1 单参 Collection 的规则一致），这也是 `@Select` 里 `#{list}`/`#{array}` 能用的原因。

除了 `selectOne/selectList`，`DefaultSqlSession` 还有三条查询入口：`selectMap` 先取 `selectList`，再用 `DefaultMapResultHandler` 按 `mapKey` 把每行写入 `Map`（同一 key 后写覆盖先写，key 属性缺失/为 null 时由 `DefaultMapResultHandler` 处理 `Map` 的 key 规则；`MapperMethod` 的 `@MapKey` 也是走这里）；`select` 是 `void` + `ResultHandler` 的形式，内部仍调用 `selectList(statement,parameter,rowBounds,handler)`，但 `BaseExecutor` 在 `resultHandler!=null` 时跳过本地缓存、直接 `queryFromDatabase`，结果交给 handler 而不是返回 List；`selectCursor` 返回 `Cursor` 并注册到 `cursorList`，`DefaultSqlSession.close()` 关闭游标，`Cursor` 依赖底层 ResultSet/Statement，在 session 关闭后继续遍历会失败，且 `queryCursor` 不经过 `localCache`（`BaseExecutor.queryCursor` 直接 `doQueryCursor`）。`clearCache()` 只调用 `executor.clearLocalCache()`，不会清二级缓存（二级缓存由 `CachingExecutor` 的 `TransactionalCacheManager` 和 `M4` 的 `<cache>` 机制管理）；`getConnection()` 暴露当前 `executor.getTransaction().getConnection()`，若在 session 已 close/executor closed 后调用会抛 `Executor was closed`。`DefaultSqlSession` 还实现了 `StrictMap` 的过时静态内部类（3.5.5 起被 `ParamMap` 取代），读旧代码时会看到它与 `ParamNameResolver` 的历史兼容痕迹。

## 二、Executor 选择：Configuration.newExecutor

`Executor` 接口定义 `update/query(两种重载)/queryCursor/flushStatements/commit/rollback/createCacheKey/isCached/clearLocalCache/deferLoad/getTransaction/close/isClosed/setExecutorWrapper`；`Configuration.newExecutor` 是选择点：`executorType==null` 用 `defaultExecutorType`，`BATCH/REUSE` 分别 new，其他一律 `SimpleExecutor`；`cacheEnabled` 时再 new `CachingExecutor(executor)`；最后 `interceptorChain.pluginAll(executor)`（M5 插件包在 Executor 外面）：

```java
public interface Executor {

  ResultHandler NO_RESULT_HANDLER = null;

  int update(MappedStatement ms, Object parameter) throws SQLException;

  <E> List<E> query(MappedStatement ms, Object parameter, RowBounds rowBounds, ResultHandler resultHandler,
      CacheKey cacheKey, BoundSql boundSql) throws SQLException;

  <E> List<E> query(MappedStatement ms, Object parameter, RowBounds rowBounds, ResultHandler resultHandler)
      throws SQLException;

  <E> Cursor<E> queryCursor(MappedStatement ms, Object parameter, RowBounds rowBounds) throws SQLException;

  List<BatchResult> flushStatements() throws SQLException;

  void commit(boolean required) throws SQLException;

  void rollback(boolean required) throws SQLException;

  CacheKey createCacheKey(MappedStatement ms, Object parameterObject, RowBounds rowBounds, BoundSql boundSql);

  boolean isCached(MappedStatement ms, CacheKey key);

  void clearLocalCache();

  void deferLoad(MappedStatement ms, MetaObject resultObject, String property, CacheKey key, Class<?> targetType);

  Transaction getTransaction();

  void close(boolean forceRollback);

  boolean isClosed();

  void setExecutorWrapper(Executor executor);
```

```java
  public Executor newExecutor(Transaction transaction) {
    return newExecutor(transaction, defaultExecutorType);
  }

  public Executor newExecutor(Transaction transaction, ExecutorType executorType) {
    executorType = executorType == null ? defaultExecutorType : executorType;
    Executor executor;
    if (ExecutorType.BATCH == executorType) {
      executor = new BatchExecutor(this, transaction);
    } else if (ExecutorType.REUSE == executorType) {
      executor = new ReuseExecutor(this, transaction);
    } else {
      executor = new SimpleExecutor(this, transaction);
    }
    if (cacheEnabled) {
      executor = new CachingExecutor(executor);
    }
    return (Executor) interceptorChain.pluginAll(executor);
  }
```

`ExecutorType` 只有 `SIMPLE/REUSE/BATCH`；`Configuration` 默认字段是 `defaultExecutorType=SIMPLE`、`cacheEnabled=true`、`localCacheScope=SESSION`、`defaultStatementTimeout=null`、`lazyLoadingEnabled=false`、`proxyFactory=JavassistProxyFactory`。`newExecutor` 的参数 `transactionType` 来自 `openSessionFromDataSource` 的 `tx`；如果 `cacheEnabled=false`，后续 `BaseExecutor` 的 `localCache` 仍在（一级缓存不受 `cacheEnabled` 控制），只是不包 `CachingExecutor`（二级缓存入口消失）。插件链在 `CachingExecutor` 外，因此 M5 的 `Executor` 插件能拦截 `query/update/commit/rollback` 并决定是否调用 `Plugin.invoke` 的 `proceed`；`MappedStatement` 层由 `M2/M3` 负责，不需要把插件逻辑想进 `BaseExecutor`。

`Configuration` 里与执行器相关的默认值是：`defaultExecutorType=SIMPLE`、`cacheEnabled=true`、`localCacheScope=SESSION`、`defaultStatementTimeout=null`、`lazyLoadingEnabled=false`、`proxyFactory=JavassistProxyFactory`；`newExecutor(transaction)` 只是用 `defaultExecutorType` 转调两参版本，因此 `SqlSessionFactory.openSession()` 和 `openSession(ExecutorType)` 的差别只在显式传入的 `executorType`；`loginTimeout`/`defaultStatementTimeout` 由事务/Statement 创建层使用（M3/M4）。`Executor` 实例是**per-session** 的：`DefaultSqlSessionFactory.openSessionFromDataSource` 每次 `configuration.newExecutor(tx, execType)` 都新建物理 Executor + 可选 `CachingExecutor`，`PerpetualCache("LocalCache")` 也随之新建；`CachingExecutor` 构造时调用 `delegate.setExecutorWrapper(this)`，让 `BaseExecutor` 的 `wrapper` 指向包在外面的 CachingExecutor，`newStatementHandler` 传给 StatementHandler 的 executor 也是这个 wrapper（嵌套查询/延迟加载/二级缓存判断需要它）。插件链 `interceptorChain.pluginAll(executor)` 只包一层代理，代理内部仍调用 `newExecutor` 返回的真实 Executor；如果插件决定不调 `proceed()`，`BaseExecutor` 的本地缓存/提交逻辑就不会执行——这是 M5 插件题里“拦截 Executor 能不能跳过缓存/提交”的根。

## 三、BaseExecutor：模板方法、一级缓存与提交/回滚

![MyBatis SqlSession and Executor chain](02-SqlSession与Executor体系-figs/fig1-session-executor.png)

`BaseExecutor` 构造时建 `localCache=PerpetualCache("LocalCache")`、`localOutputParameterCache=PerpetualCache("LocalOutputParameterCache")`，`deferredLoads` 是 `ConcurrentLinkedQueue`，`queryStack=0`、`closed=false`、`wrapper=this`；`Executor` 接口的公共流程（查询、更新、提交、回滚、关闭）都在模板里，子类只实现 `doUpdate/doQuery/doQueryCursor/doFlushStatements`：

```java
  protected BaseExecutor(Configuration configuration, Transaction transaction) {
    this.transaction = transaction;
    this.deferredLoads = new ConcurrentLinkedQueue<>();
    this.localCache = new PerpetualCache("LocalCache");
    this.localOutputParameterCache = new PerpetualCache("LocalOutputParameterCache");
    this.closed = false;
    this.configuration = configuration;
    this.wrapper = this;
  }
```

```java
  public <E> List<E> query(MappedStatement ms, Object parameter, RowBounds rowBounds, ResultHandler resultHandler)
      throws SQLException {
    BoundSql boundSql = ms.getBoundSql(parameter);
    CacheKey key = createCacheKey(ms, parameter, rowBounds, boundSql);
    return query(ms, parameter, rowBounds, resultHandler, key, boundSql);
  }

  @SuppressWarnings("unchecked")
  @Override
  public <E> List<E> query(MappedStatement ms, Object parameter, RowBounds rowBounds, ResultHandler resultHandler,
      CacheKey key, BoundSql boundSql) throws SQLException {
    ErrorContext.instance().resource(ms.getResource()).activity("executing a query").object(ms.getId());
    if (closed) {
      throw new ExecutorException("Executor was closed.");
    }
    if (queryStack == 0 && ms.isFlushCacheRequired()) {
      clearLocalCache();
    }
    List<E> list;
    try {
      queryStack++;
      list = resultHandler == null ? (List<E>) localCache.getObject(key) : null;
      if (list != null) {
        handleLocallyCachedOutputParameters(ms, key, parameter, boundSql);
      } else {
        list = queryFromDatabase(ms, parameter, rowBounds, resultHandler, key, boundSql);
      }
    } finally {
      queryStack--;
    }
```

```java
    if (queryStack == 0) {
      for (DeferredLoad deferredLoad : deferredLoads) {
        deferredLoad.load();
      }
      // issue #601
      deferredLoads.clear();
      if (configuration.getLocalCacheScope() == LocalCacheScope.STATEMENT) {
        // issue #482
        clearLocalCache();
      }
    }
    return list;
```

查询模板细节：`query(ms,param,rowBounds,resultHandler)` 先生成 `BoundSql` 和 `CacheKey`，再进 `query(...,key,boundSql)`；若 `queryStack==0 && ms.isFlushCacheRequired()` 先 `clearLocalCache`；只有 `resultHandler==null` 才从 `localCache.getObject(key)` 取；命中时 `handleLocallyCachedOutputParameters` 对 `CALLABLE` 语句把缓存的 OUT 参数值回填到当前 parameter；未命中走 `queryFromDatabase`：先 `localCache.putObject(key, EXECUTION_PLACEHOLDER)`，`doQuery` 完成 finally remove，成功后再 `putObject(key,list)`；`queryStack` 归零时执行所有 `deferredLoads`（嵌套结果延迟加载）并清空队列，`localCacheScope==STATEMENT` 时 `clearLocalCache()`；`doQuery` 抛异常时缓存只留占位被移除，不会缓存失败结果。`queryCursor` 不走本地缓存，直接生成 `BoundSql` 并 `doQueryCursor`；`update` 先 `clearLocalCache()` 再 `doUpdate`；`flushStatements()` 调 `doFlushStatements(false)`；`commit()` 清本地缓存、执行 `flushStatements()`、按 `required` 调 `transaction.commit()`；`rollback()` 清本地缓存、`flushStatements(true)`（批量执行器在回滚时不会执行 batch）、按 `required` 回滚：

```java
  public int update(MappedStatement ms, Object parameter) throws SQLException {
    ErrorContext.instance().resource(ms.getResource()).activity("executing an update").object(ms.getId());
    if (closed) {
      throw new ExecutorException("Executor was closed.");
    }
    clearLocalCache();
    return doUpdate(ms, parameter);
  }

  @Override
  public List<BatchResult> flushStatements() throws SQLException {
    return flushStatements(false);
  }

  public List<BatchResult> flushStatements(boolean isRollBack) throws SQLException {
    if (closed) {
      throw new ExecutorException("Executor was closed.");
    }
    return doFlushStatements(isRollBack);
```

```java
  @Override
  public CacheKey createCacheKey(MappedStatement ms, Object parameterObject, RowBounds rowBounds, BoundSql boundSql) {
    if (closed) {
      throw new ExecutorException("Executor was closed.");
    }
    CacheKey cacheKey = new CacheKey();
    cacheKey.update(ms.getId());
    cacheKey.update(rowBounds.getOffset());
    cacheKey.update(rowBounds.getLimit());
    cacheKey.update(boundSql.getSql());
    List<ParameterMapping> parameterMappings = boundSql.getParameterMappings();
    TypeHandlerRegistry typeHandlerRegistry = ms.getConfiguration().getTypeHandlerRegistry();
    // mimic DefaultParameterHandler logic
    MetaObject metaObject = null;
    for (ParameterMapping parameterMapping : parameterMappings) {
      if (parameterMapping.getMode() != ParameterMode.OUT) {
        Object value;
        String propertyName = parameterMapping.getProperty();
        if (boundSql.hasAdditionalParameter(propertyName)) {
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
        cacheKey.update(value);
      }
    }
    if (configuration.getEnvironment() != null) {
      // issue #176
      cacheKey.update(configuration.getEnvironment().getId());
    }
    return cacheKey;
```

```java
  public void commit(boolean required) throws SQLException {
    if (closed) {
      throw new ExecutorException("Cannot commit, transaction is already closed");
    }
    clearLocalCache();
    flushStatements();
    if (required) {
      transaction.commit();
    }
  }

  @Override
  public void rollback(boolean required) throws SQLException {
    if (!closed) {
      try {
        clearLocalCache();
        flushStatements(true);
      } finally {
        if (required) {
          transaction.rollback();
        }
      }
    }
  }
```

```java
  private <E> List<E> queryFromDatabase(MappedStatement ms, Object parameter, RowBounds rowBounds,
      ResultHandler resultHandler, CacheKey key, BoundSql boundSql) throws SQLException {
    List<E> list;
    localCache.putObject(key, EXECUTION_PLACEHOLDER);
    try {
      list = doQuery(ms, parameter, rowBounds, resultHandler, boundSql);
    } finally {
      localCache.removeObject(key);
    }
    localCache.putObject(key, list);
    if (ms.getStatementType() == StatementType.CALLABLE) {
      localOutputParameterCache.putObject(key, parameter);
    }
    return list;
  }
```

`CacheKey` 的组成（`createCacheKey`）：`ms.getId()`、`rowBounds.getOffset()`、`rowBounds.getLimit()`、`boundSql.getSql()`、每个非 OUT `ParameterMapping` 的参数值（优先 `boundSql.hasAdditionalParameter`，否则 parameter 为 null/有 TypeHandler/用 `MetaObject.getValue(property)`，如 `_parameter`、`__frch_...` 等动态键）、`environment.getId()`；因此不同的 Mapper 方法、分页范围、SQL、参数或环境 ID 都不会误命中同一缓存；`CacheKey.equals` 比较 hashcode/checksum/count/updateList，参数对象自身 equals 也影响命中。`deferLoad` 只在 `localCache` 已有非占位对象时立即 load，否则放 `deferredLoads` 等顶层查询结束；`localOutputParameterCache` 只在 CALLABLE 语句保存输出参数对象（`localCache` 只缓存 List 结果）；`close(forceRollback)` 调 `rollback(forceRollback)` 后关闭 transaction，清空 deferredLoads/localCache/localOutputParameterCache，`closed=true`。这也是为什么在同一个 `DefaultSqlSession` 上先 select 再 update 会让之前的查询缓存失效：`update` 模板主动 `clearLocalCache()`，`flushCache=true` 的 statement 查询前也会清。

`CacheKey` 的 `updateList` 是深比较的一部分：`update(object)` 对每个元素累计 `count/checksum/hashcode` 并把对象本身放进 `updateList`，`equals` 先比 hashcode/checksum/count，再逐项 `equals`；因此参数对象若没有稳定 `equals/hashCode`（或动态 SQL 的 `_parameter` 包装对象每次不同）就可能让缓存命中率下降，但不会误命中。`CacheKey.NULL_CACHE_KEY` 是禁止 update 的只读哨兵，供 `NO_CACHE`/不支持缓存的查询使用；`BaseExecutor.createCacheKey` 通过 `typeHandlerRegistry.hasTypeHandler(parameterObject.getClass())` 判断“参数对象本身是值类型”（如 Integer/String），直接 update 整个参数值；否则通过 `MetaObject.getValue(propertyName)` 取 `#{id}`/`#{user.name}`/`${}` 动态生成的 additional parameter；最后加入 `environment.getId()`。`BaseExecutor` 的 `handleLocallyCachedOutputParameters` 仅对 `StatementType.CALLABLE` 生效：如果查询命中 `localCache` 且 `localOutputParameterCache` 保存过执行前的参数对象，就把 OUT 参数值拷回当前参数对象；`queryFromDatabase` 对普通语句只把 `List` 放入 `localCache`，对 CALLABLE 额外把 `parameter` 放入 `localOutputParameterCache`。`deferredLoads` 与 `queryStack` 是延迟加载的配套：`deferLoad` 在 `localCache` 已有非占位值时立刻 load，否则排队；顶层查询（`queryStack` 从 0 到 0）结束后遍历 deferredLoads 并清空，避免嵌套查询递归爆栈；`localCacheScope=STATEMENT` 只在顶层查询结束时清本地缓存，所以一个 `SqlSession` 的多次语句默认 `SESSION` scope 内共享一级缓存，而设 `STATEMENT` 则每条顶层查询后即失效（同一查询内部的嵌套结果/嵌套 select 仍能在 `queryStack>0` 期间共享）。

## 四、三种物理执行器：Simple、Reuse、Batch

`SimpleExecutor` 每次 `doUpdate/doQuery` 都 `configuration.newStatementHandler(this, ms, parameter, ..., boundSql)`，`prepareStatement` 调 `handler.prepare(connection, transaction.getTimeout())` + `handler.parameterize(stmt)`，执行 `handler.update/query`，finally `closeStatement`；`doQueryCursor` 在 `handler.queryCursor` 后 `stmt.closeOnCompletion`（游标耗尽时关闭）；`doFlushStatements` 返回空列表。这是最短生命周期、也是默认 `SIMPLE` 的行为：

```java
  @Override
  public int doUpdate(MappedStatement ms, Object parameter) throws SQLException {
    Statement stmt = null;
    try {
      Configuration configuration = ms.getConfiguration();
      StatementHandler handler = configuration.newStatementHandler(this, ms, parameter, RowBounds.DEFAULT, null, null);
      stmt = prepareStatement(handler, ms.getStatementLog());
      return handler.update(stmt);
    } finally {
      closeStatement(stmt);
    }
  }

  @Override
  public <E> List<E> doQuery(MappedStatement ms, Object parameter, RowBounds rowBounds, ResultHandler resultHandler,
      BoundSql boundSql) throws SQLException {
    Statement stmt = null;
    try {
      Configuration configuration = ms.getConfiguration();
      StatementHandler handler = configuration.newStatementHandler(wrapper, ms, parameter, rowBounds, resultHandler,
          boundSql);
      stmt = prepareStatement(handler, ms.getStatementLog());
      return handler.query(stmt, resultHandler);
    } finally {
      closeStatement(stmt);
    }
  }
```

`ReuseExecutor` 用 `Map<String,Statement> statementMap` 按 `boundSql.getSql()` 缓存 `Statement`；`prepareStatement` 里若 `hasStatementFor(sql)`（Statement 非空且 `getConnection().isClosed()==false`）则直接取旧 Statement、`applyTransactionTimeout(stmt)`，否则新建并 put；每次仍然 `handler.parameterize(stmt)` 重设参数；`doUpdate`/`doQuery`/`doQueryCursor` 都不主动关闭 Statement，直到 `doFlushStatements`（关闭全部、清空并返回空）或 `BaseExecutor.close` 里的 `doFlushStatements(true)`/transaction.close 时才释放；它适合同一 session 内重复执行相同 SQL 的场景，但 `statementMap` 不是线程安全且不会自动感知连接被外部关闭（`hasStatementFor` 只检测当前 Statement 的连接 closed）：

```java
  private Statement prepareStatement(StatementHandler handler, Log statementLog) throws SQLException {
    Statement stmt;
    BoundSql boundSql = handler.getBoundSql();
    String sql = boundSql.getSql();
    if (hasStatementFor(sql)) {
      stmt = getStatement(sql);
      applyTransactionTimeout(stmt);
    } else {
      Connection connection = getConnection(statementLog);
      stmt = handler.prepare(connection, transaction.getTimeout());
      putStatement(sql, stmt);
    }
    handler.parameterize(stmt);
    return stmt;
  }
```

`BatchExecutor` 用 `statementList/batchResultList/currentSql/currentStatement` 维护连续批次：`doUpdate` 若 `sql.equals(currentSql) && ms.equals(currentStatement)` 就取最后一个 Statement、应用 timeout、重新 `handler.parameterize(stmt)`，把本次参数追加到最后一个 `BatchResult.parameterObjects`；否则从连接新建 Statement、`parameterize`、更新 `currentSql/currentStatement`、加入 statementList 与 `batchResultList`；无论是否复用，最后都 `handler.batch(stmt)` 并返回 `BATCH_UPDATE_RETURN_VALUE`（`Integer.MIN_VALUE+1002`）：

```java
  public int doUpdate(MappedStatement ms, Object parameterObject) throws SQLException {
    final Configuration configuration = ms.getConfiguration();
    final StatementHandler handler = configuration.newStatementHandler(this, ms, parameterObject, RowBounds.DEFAULT,
        null, null);
    final BoundSql boundSql = handler.getBoundSql();
    final String sql = boundSql.getSql();
    final Statement stmt;
    if (sql.equals(currentSql) && ms.equals(currentStatement)) {
      int last = statementList.size() - 1;
      stmt = statementList.get(last);
      applyTransactionTimeout(stmt);
      handler.parameterize(stmt);// fix Issues 322
      BatchResult batchResult = batchResultList.get(last);
      batchResult.addParameterObject(parameterObject);
    } else {
      Connection connection = getConnection(ms.getStatementLog());
      stmt = handler.prepare(connection, transaction.getTimeout());
      handler.parameterize(stmt); // fix Issues 322
      currentSql = sql;
      currentStatement = ms;
      statementList.add(stmt);
      batchResultList.add(new BatchResult(ms, sql, parameterObject));
    }
    handler.batch(stmt);
    return BATCH_UPDATE_RETURN_VALUE;
  }
```

`BatchExecutor.doQuery/doQueryCursor` 开头都先 `flushStatements()`（把挂起的 batch 真正执行完，避免查询读到未提交批数据）；`doFlushStatements(isRollback)` 在回滚时直接返回空列表（不执行 batch），正常时逐条 `stmt.executeBatch()`，`BatchResult.setUpdateCounts` 保存驱动返回的真实计数，按 `ms.getKeyGenerator()` 处理主键（`Jdbc3KeyGenerator.processBatch` 或逐个 `processAfter`），关闭每条 Statement；`BatchUpdateException` 会包装成 `BatchExecutorException`（带第 i 条失败/前 i 条已成功的信息）；finally 关闭全部 Statement、`currentSql=null`、清空列表：

```java
  public List<BatchResult> doFlushStatements(boolean isRollback) throws SQLException {
    try {
      List<BatchResult> results = new ArrayList<>();
      if (isRollback) {
        return Collections.emptyList();
      }
      for (int i = 0, n = statementList.size(); i < n; i++) {
        Statement stmt = statementList.get(i);
        applyTransactionTimeout(stmt);
        BatchResult batchResult = batchResultList.get(i);
        try {
          batchResult.setUpdateCounts(stmt.executeBatch());
          MappedStatement ms = batchResult.getMappedStatement();
          List<Object> parameterObjects = batchResult.getParameterObjects();
          KeyGenerator keyGenerator = ms.getKeyGenerator();
          if (Jdbc3KeyGenerator.class.equals(keyGenerator.getClass())) {
            Jdbc3KeyGenerator jdbc3KeyGenerator = (Jdbc3KeyGenerator) keyGenerator;
            jdbc3KeyGenerator.processBatch(ms, stmt, parameterObjects);
          } else if (!NoKeyGenerator.class.equals(keyGenerator.getClass())) { // issue #141
            for (Object parameter : parameterObjects) {
              keyGenerator.processAfter(this, ms, stmt, parameter);
            }
          }
          // Close statement to close cursor #1109
          closeStatement(stmt);
        } catch (BatchUpdateException e) {
```

```java
          StringBuilder message = new StringBuilder();
          message.append(batchResult.getMappedStatement().getId()).append(" (batch index #").append(i + 1).append(")")
              .append(" failed.");
          if (i > 0) {
            message.append(" ").append(i)
                .append(" prior sub executor(s) completed successfully, but will be rolled back.");
          }
          throw new BatchExecutorException(message.toString(), e, results, batchResult);
        }
        results.add(batchResult);
      }
      return results;
    } finally {
      for (Statement stmt : statementList) {
        closeStatement(stmt);
      }
      currentSql = null;
      statementList.clear();
      batchResultList.clear();
    }
```

实践差异：`ExecutorType.BATCH` 下 `sqlSession.insert/update/delete` 的返回值是哨兵 `Integer.MIN_VALUE+1002`，不是影响行数（3.5.20 一行代码也返回该值）；真实计数在 `sqlSession.flushStatements()` 返回的 `List<BatchResult>` 的 `getUpdateCounts()`，或在 `commit()` 内部 `flushStatements()` 后由事务提交；同一 `SqlSession` 内连续批量写应尽量保持相同 SQL/相同 `MappedStatement`（不同语句切换时会新建 statement 批次，但前一个批次仍在 `statementList` 中，直到 flush 才统一 executeBatch）；`REUSE` 的 Statement 复用不带 `addBatch`，每次 execute 都是立即执行；`SIMPLE` 每次 `closeStatement`，不能跨调用复用 PreparedStatement。Batch 模式下如果查询前忘记 flush 或只调用了 update 就 close（`autoCommit=false` 且 dirty），`DefaultSqlSession.close` 的 rollback 会丢弃未 flush 的 batch。

三种执行器的工程取舍：`SimpleExecutor` 每次新建 PreparedStatement，连接/Statement 生命周期最短，适合通用 CRUD，Statement 不能跨调用复用；`ReuseExecutor` 的 `statementMap` 只以 **SQL 字符串** 为 key（不是 `MappedStatement`），同一 session 内不同 statement 只要 SQL 文本相同也会复用同一个 PreparedStatement，每次 `handler.parameterize` 重设参数、`applyTransactionTimeout` 套事物超时；因为 Statement 只在 `doFlushStatements`/`close` 关闭，长 session、大结果集或驱动游标未耗尽时可能占用语句/游标资源，`statementMap` 也不会随连接池回收自动清空（`hasStatementFor` 只检测 connection.isClosed）；`BatchExecutor` 的批次边界是 `sql.equals(currentSql) && ms.equals(currentStatement)`，交替执行 SQL 会切批次但旧批次仍留在 `statementList` 直到 flush；`BatchExecutor.doQuery` 先 `flushStatements()`，所以“先 batch 再查询”会把此前 batch 执行掉，而 `doUpdate` 不立即返回真实计数；`BatchExecutor` 的 `BATCH_UPDATE_RETURN_VALUE` 在 `DefaultSqlSession.update` 原样返回给调用方，MyBatis 3.5.x 的 `insert` 即使只影响 1 行也返回该哨兵，因此业务代码不能在 BATCH 模式用返回值判断成功，必须看 `flushStatements()`/`commit()`；`BatchExecutor.doFlushStatements(true)` 只关闭并清理（回滚），不会 `executeBatch`，所以 `commit` 前的 `flushStatements` 走 `isRollback=false`，`rollback` 走 `isRollback=true`；`BatchUpdateException` 被包装成 `BatchExecutorException` 且记录此前成功的 BatchResult 列表，驱动若已经部分执行，事务回滚由 `BaseExecutor.rollback` 负责（必要时外层 Spring 事务）。

## 五、CachingExecutor：二级缓存入口与事务性缓存

`CachingExecutor` 是 `cacheEnabled=true` 时包在物理 Executor 外的一层，构造时 `delegate.setExecutorWrapper(this)`（`BaseExecutor` 里保存 `wrapper` 用于 `newStatementHandler` 的 handle/ResultSet 延迟加载回调等）；`update` 先 `flushCacheIfRequired(ms)` 再委托；`queryCursor` 同理；`query` 在 `ms.getCache()!=null` 时：先 `flushCacheIfRequired`（`ms.isFlushCacheRequired()` → `tcm.clear(cache)`），再仅当 `ms.isUseCache() && resultHandler==null` 时 `ensureNoOutParams`（CALLABLE 语句存在非 IN 参数直接抛 `ExecutorException("Caching stored procedures with OUT params is not supported...")`），查 `tcm.getObject(cache,key)`，未命中才 `delegate.query(...key,boundSql)` 并 `tcm.putObject(cache,key,list)`；没有 `ms.getCache()`、`useCache=false` 或有 `ResultHandler` 时直接透传 delegate：

```java
  @Override
  public int update(MappedStatement ms, Object parameterObject) throws SQLException {
    flushCacheIfRequired(ms);
    return delegate.update(ms, parameterObject);
  }

  @Override
  public <E> Cursor<E> queryCursor(MappedStatement ms, Object parameter, RowBounds rowBounds) throws SQLException {
    flushCacheIfRequired(ms);
    return delegate.queryCursor(ms, parameter, rowBounds);
  }

  @Override
  public <E> List<E> query(MappedStatement ms, Object parameterObject, RowBounds rowBounds, ResultHandler resultHandler)
      throws SQLException {
    BoundSql boundSql = ms.getBoundSql(parameterObject);
    CacheKey key = createCacheKey(ms, parameterObject, rowBounds, boundSql);
    return query(ms, parameterObject, rowBounds, resultHandler, key, boundSql);
  }

  @Override
  public <E> List<E> query(MappedStatement ms, Object parameterObject, RowBounds rowBounds, ResultHandler resultHandler,
      CacheKey key, BoundSql boundSql) throws SQLException {
    Cache cache = ms.getCache();
    if (cache != null) {
      flushCacheIfRequired(ms);
      if (ms.isUseCache() && resultHandler == null) {
        ensureNoOutParams(ms, boundSql);
        @SuppressWarnings("unchecked")
        List<E> list = (List<E>) tcm.getObject(cache, key);
        if (list == null) {
          list = delegate.query(ms, parameterObject, rowBounds, resultHandler, key, boundSql);
          tcm.putObject(cache, key, list); // issue #578 and #116
        }
        return list;
      }
    }
    return delegate.query(ms, parameterObject, rowBounds, resultHandler, key, boundSql);
  }
```

`CachingExecutor.commit(required)` 先 `delegate.commit(required)` 再 `tcm.commit()`；`rollback(required)` 在 `finally` 中仅当 `required` 才 `tcm.rollback()`；`close(forceRollback)` 先按 `forceRollback` 调 `tcm.rollback/commit`，再 `delegate.close(forceRollback)`；注意 `CachingExecutor.close` 的 tcm 提交/回滚与 `BaseExecutor.close` 的 rollback 顺序：外层 CachingExecutor 先处理二级缓存事务缓冲，再关闭底层 Executor；`commit(required=false)` 时 delegate 可能不提交 JDBC 事务（`BaseExecutor.commit` 只在 required 时 `transaction.commit()`），但 `CachingExecutor` 仍会 `tcm.commit()`（这是二级缓存与一级/事务边界的一个细节，M4 会展开 `TransactionalCache` 的 `clearOnCommit`、entriesToAddOnCommit/entriesToRemoveOnCommit/entriesMissedInCache`）；`ensureNoOutParams` 使存储过程 OUT 参数不能与二级缓存共用；`cacheEnabled=false` 时根本不创建 CachingExecutor，`<cache>` 不生效；`ms.getCache()` 的解析在 M4 的 `CacheBuilder`/`MapperBuilderAssistant.useNewCache` 和 `CacheNamespaceRef`。

```java
  @Override
  public void commit(boolean required) throws SQLException {
    delegate.commit(required);
    tcm.commit();
  }

  @Override
  public void rollback(boolean required) throws SQLException {
    try {
      delegate.rollback(required);
    } finally {
      if (required) {
        tcm.rollback();
      }
    }
  }
```

`TransactionalCacheManager` 是 CachingExecutor 的事务缓冲：它用 `Map<Cache,TransactionalCache>` 存放每个 namespace `Cache` 的 `TransactionalCache`；`getObject` 查 `TransactionalCache`（未命中时 `getObject` 会记录 miss/占位，防止同一事务重复查库），`putObject` 先暂存 `entriesToAddOnCommit`，`clear` 调 `TransactionalCache.clear()`，`commit()` 对所有 `TransactionalCache` 执行 commit（把暂存条目真正写进底层 `Cache`，并删除 `clearOnCommit` 的 namespace），`rollback()` 丢弃暂存条目不写底层 `Cache`。因此 `CachingExecutor.query` 的 `tcm.putObject(cache,key,list)` 并不立即写二级缓存；`CachingExecutor.commit(required)` 即使 `required=false`（如 autoCommit=true 或只读语句）也会 `tcm.commit()`；`rollback(required)` 只有 `required=true` 才 `tcm.rollback()`，`required=false` 时 tcm 的暂存条目会留到后续 close/commit 处理，这是与 `BaseExecutor.rollback(required)` 只看 required 才回滚的连接行为不同的地方（M4 会用 `TransactionalCache` demo 说明）。`CachingExecutor.queryCursor` 只做 `flushCacheIfRequired(ms)` 后直接 `delegate.queryCursor`，游标不读也不写二级缓存；`CachingExecutor.update` 先 `flushCacheIfRequired` 再交给物理执行器，保证 `flushCache=true` 的 update 清掉 namespace 二级缓存缓冲；`CachingExecutor.flushStatements` 直接透传 delegate，二级缓存的 flush 不由它处理；`CachingExecutor.ensureNoOutParams` 对 `CALLABLE` 且存在 `ParameterMode.OUT/INOUT` 映射直接抛 `ExecutorException`，避免缓存存储过程的 OUT 参数（因为 cache key 不包含 out 参数且结果对象并非常规结果集）。

补充 CachingExecutor 的层级顺序：二级缓存命中时 `CachingExecutor.query` 直接 `return list`，不会调用 `delegate.query`，因此既不会查 `BaseExecutor.localCache`，也不会触发 `deferredLoads`/嵌套查询；只有二级缓存未命中或 statement 不满足 `ms.getCache()!=null && ms.isUseCache() && resultHandler==null` 时，才进入物理 Executor 的一级缓存模板。`CachingExecutor` 的 `CacheKey` 通过 `createCacheKey` 委托给下层 `BaseExecutor.createCacheKey`，因此二级缓存和一级缓存对“方法 id/分页/参数/SQL/env id”的 key 语义一致；区别是二级缓存按 `Cache`（namespace）存放、跨 session 生效并在事务 commit 后写入，一级缓存按 Executor 实例存放、session 关闭即消失。`MappedStatement.getCache()` 来自 M4 的 `CacheBuilder`/`MapperBuilderAssistant.useNewCache` 或被 `@CacheNamespaceRef` 引用；`ms.isUseCache()` 来自 `@Options(useCache=...)`/XML `useCache`，`ms.isFlushCacheRequired()` 来自 `flushCache`（查询/更新）；`CachingExecutor.update` 先 `flushCacheIfRequired(ms)` 清 namespace 事务缓冲，再 `delegate.update`；`ensureNoOutParams` 不通过会直接抛异常，而不是跳过二级缓存使用本地缓存。`TransactionalCacheManager` 内部用 `Map<Cache,TransactionalCache>`，`TransactionalCache` 的 `getObject` 未命中会加入 `entriesMissedInCache`（让同一事务的后续查询不再重复尝试底层 Cache，直到 commit 后清理），这正是“同一事务中两次相同查询只访问一次 DB”的关键；`commit/rollback/clear` 的行为在 M4 展开。

## 六、事务、autoCommit 与 session 生命周期

`Transaction` 接口只有 `getConnection/commit/rollback/close/getTimeout`；`JdbcTransaction` 懒打开连接：`openConnection` 从 dataSource 取连接，按 `level` 设隔离级别、按 `autoCommit` 调 `setAutoCommit`；`commit/rollback` 只在 `connection!=null && !connection.getAutoCommit()` 时调用 JDBC；`close` 在 `skipSetAutoCommitOnClose=false` 且连接还处于非自动提交时，先 `resetAutoCommit` 把 autoCommit 设回 true（避免 Sybase 等数据库在关闭连接前遗留事务），再关闭连接；`getTimeout` 返回 null；`JdbcTransactionFactory` 支持 `skipSetAutoCommitOnClose` 属性：

```java
  @Override
  public Connection getConnection() throws SQLException {
    if (connection == null) {
      openConnection();
    }
    return connection;
  }

  @Override
  public void commit() throws SQLException {
    if (connection != null && !connection.getAutoCommit()) {
      if (log.isDebugEnabled()) {
        log.debug("Committing JDBC Connection [" + connection + "]");
      }
      connection.commit();
    }
  }

  @Override
  public void rollback() throws SQLException {
    if (connection != null && !connection.getAutoCommit()) {
      if (log.isDebugEnabled()) {
        log.debug("Rolling back JDBC Connection [" + connection + "]");
      }
      connection.rollback();
    }
  }

  @Override
  public void close() throws SQLException {
    if (connection != null) {
      resetAutoCommit();
      if (log.isDebugEnabled()) {
        log.debug("Closing JDBC Connection [" + connection + "]");
      }
      connection.close();
    }
  }
```

```java
  protected void openConnection() throws SQLException {
    if (log.isDebugEnabled()) {
      log.debug("Opening JDBC Connection");
    }
    connection = dataSource.getConnection();
    if (level != null) {
      connection.setTransactionIsolation(level.getLevel());
    }
    setDesiredAutoCommit(autoCommit);
  }
```

`ManagedTransaction` 用于容器管理事务（Spring/JTA 等）：`commit/rollback` 都为空操作，`close` 只在构造时 `closeConnection=true` 时关闭连接（`ManagedTransactionFactory` 的 `closeConnection` 属性默认 true；`newTransaction(ds,level,autoCommit)` 忽略 autoCommit/level，`newTransaction(connection)` 使用外部连接，`closeConnection` 按工厂设置）。因此 `openSession(Connection)` 用 `JdbcTransactionFactory` 时会在 close 时重置 autoCommit，用 `ManagedTransactionFactory` 时只管关闭（如果 `closeConnection` 为 true）；`openSessionFromDataSource` 的所有 `openSession` 重载默认 `autoCommit=false`（除显式 `openSession(true)`/`openSession(execType,true)`），必须 `commit` 或 `rollback`；`DefaultSqlSession` 不自动提交，`dirty` 标记只反映本 session 是否执行过写/`dirtySelect` 查询，`commit/rollback` 后重置为 false：

```java
  @Override
  public Connection getConnection() throws SQLException {
    if (this.connection == null) {
      openConnection();
    }
    return this.connection;
  }

  @Override
  public void commit() throws SQLException {
    // Does nothing
  }

  @Override
  public void rollback() throws SQLException {
    // Does nothing
  }

  @Override
  public void close() throws SQLException {
    if (this.closeConnection && this.connection != null) {
      if (log.isDebugEnabled()) {
        log.debug("Closing JDBC Connection [" + this.connection + "]");
      }
      this.connection.close();
    }
  }
```

`JdbcTransactionFactory`/`ManagedTransactionFactory` 的 `newTransaction` 都会在 `openSessionFromDataSource` 里被调用；`SqlSessionFactoryBuilder` 解析 `mybatis-config.xml` 的 `<environment transactionManager="JDBC|MANAGED">` 决定 `Environment.transactionFactory`，`DefaultSqlSessionFactory.getTransactionFactoryFromEnvironment` 在 Environment/事务工厂为空时返回 `new ManagedTransactionFactory()`。M2 的 session 生命周期与 Spring 的差别：`DefaultSqlSession` 的 `autoCommit=false + close` 会回滚未提交写；Spring `SqlSessionTemplate` 把 `SqlSession` 交给 Spring 事务同步器/`SqlSessionInterceptor`，由外层 Spring 事务决定 commit/rollback，这也是 Spring 下不能直接拿 `DefaultSqlSession` 套事务的原因。`SqlSessionManager` 是 MyBatis 自带的线程安全包装（ThreadLocal 保存 session），但 `SqlSessionManager` 代理 commit/rollback/close 的行为和 `DefaultSqlSession` 不同，生产更常用 Spring 的 `SqlSessionTemplate`。

事务工厂和 session 生命周期还有几个生产细节：`Environment` 在 `mybatis-config.xml` 的 `<environment>` 里配 `transactionManager`（`JDBC`/`MANAGED`），`JdbcTransactionFactory` 支持 `skipSetAutoCommitOnClose`（默认 false；设 true 后关闭连接时不把 autoCommit 重置为 true，适合连接池/外部管理场景）；`ManagedTransactionFactory` 支持 `closeConnection` 属性（默认 true；为 false 时关闭 session 不关闭外部连接，交由容器管理）。`openSession(Connection)`/`openSession(ExecutorType,Connection)` 使用调用方提供的连接，不读取/设置 `autoCommit=false`（只读 `connection.getAutoCommit()` 异常时按 true），也不改变连接隔离级别；用 `JdbcTransactionFactory` 时 close 仍会按 `skipSetAutoCommitOnClose` 处理连接，所以复用外部连接要用对应的 `ManagedTransactionFactory` 配置或在 Spring 中通过 `SqlSessionTemplate` 管理；`openSession()` 系列的每个重载最终只调用 `openSessionFromDataSource` 或 `openSessionFromConnection`，前者创建 `JdbcTransaction` 懒连接，后者直接包装现有连接。`SqlSession` 自身不实现 `AutoCloseable`？3.5.20 的 `SqlSession` 继承 `Closeable`（`java.io.Closeable`），可以用 try-with-resources；不用时必须 finally `close()`，否则 `JdbcTransaction` 连接和 `ReuseExecutor` 的 Statement、`BatchExecutor` 未 flush 的批次、`Cursor` 都可能泄漏或丢数据。`SqlSessionManager` 用 `ThreadLocal<SqlSession>` 实现线程安全代理，方法和 `SqlSession` 相同；`SqlSessionTemplate` 是 MyBatis-Spring（不在 mybatis-3 仓库）的线程安全代理，内部 `SqlSessionInterceptor` 按 Spring 事务拿/建/关 session；`DefaultSqlSessionFactory` 和 `Configuration` 通常在应用生命周期共享/只读，`SqlSession`/`Executor`/`Transaction` 必须按线程或事务隔离。`DefaultSqlSession` 的 `dirty` 标志在有 `select` 的 `dirtySelect`（3.5.20 的 `MappedStatement.isDirtySelect`）时也会被置真，close 的 `isCommitOrRollbackRequired(false)` 会把“只做了 dirtySelect 查询”的 autoCommit=false session 也 rollback，这是 `@Select(dirtySelect=true)`/XML `dirtySelect` 的副作用，排查“只查了一下为什么 close 回滚”时要想到它。

## 七、默认值、排障与面试速答

### 7.1 默认值速查

- `openSession()`：`defaultExecutorType=SIMPLE`、`level=null`、`autoCommit=false`；`openSession(boolean)`/`openSession(ExecutorType)`/`openSession(TransactionIsolationLevel)`/`openSession(ExecutorType,TransactionIsolationLevel)`/`openSession(ExecutorType,boolean)` 都归到 `openSessionFromDataSource`；`openSession(Connection)`/`openSession(ExecutorType,Connection)` 归到 `openSessionFromConnection`（读取 connection.getAutoCommit，失败按 true）；`DefaultSqlSession` 字段 `configuration/executor/autoCommit/dirty=false`；`isCommitOrRollbackRequired(force)=!autoCommit&&dirty||force`。
- `Configuration` 默认：`defaultExecutorType=SIMPLE`、`cacheEnabled=true`、`localCacheScope=SESSION`、`defaultStatementTimeout=null`、`lazyLoadingEnabled=false`、`proxyFactory=JavassistProxyFactory`；`newExecutor`：BATCH→`BatchExecutor`、REUSE→`ReuseExecutor`、其余→`SimpleExecutor`，`cacheEnabled` 再包 `CachingExecutor`，最后 `pluginAll`。
- `BaseExecutor`：`localCache=PerpetualCache("LocalCache")`、`localOutputParameterCache=PerpetualCache("LocalOutputParameterCache")`、`queryStack`、`deferredLoads`；`query` 只在 `resultHandler==null` 查 `localCache`；`queryFromDatabase` 先 `EXECUTION_PLACEHOLDER` 再移除后 put；`ms.isFlushCacheRequired()` 在查询顶部（`queryStack==0`）清缓存；`update` 先清缓存；`localCacheScope==STATEMENT` 在顶层 query 结束后清缓存；`queryCursor` 不走本地缓存；`createCacheKey` 包含 msId、offset、limit、sql、非 OUT 参数值、environment.id；`commit` 清缓存→`flushStatements`→按 required 提交；`rollback` 清缓存→`flushStatements(true)`→按 required 回滚；`close` rollback→tx.close→置 closed。
- `SimpleExecutor`：每次 update/query 新建 `StatementHandler`/Statement，finally close；`doQueryCursor` `closeOnCompletion`；`doFlushStatements` 空；`ReuseExecutor`：`statementMap<sql,Statement>`，按 sql 复用且 `parameterize` 重设参数，`doFlushStatements` 关闭全部并清空，`doUpdate/doQuery` 不 close；`BatchExecutor`：连续相同 `(sql, ms)` 的 update 复用 statement 并 `handler.batch`，否则新建；`doUpdate` 返回 `BATCH_UPDATE_RETURN_VALUE=Integer.MIN_VALUE+1002`；`doQuery/doQueryCursor` 先 `flushStatements`；`doFlushStatements(true)` 不执行，`false` 逐条 `executeBatch`、`BatchResult.setUpdateCounts`、`Jdbc3KeyGenerator.processBatch`/`keyGenerator.processAfter`、关闭；`BatchUpdateException`→`BatchExecutorException`。
- `CachingExecutor`：`update`/`queryCursor` 先 `flushCacheIfRequired`；`query` 仅 `ms.getCache()!=null && ms.isUseCache() && resultHandler==null` 且无 CALLABLE OUT 参数时用 `TransactionalCacheManager`；`ensureNoOutParams`；`commit` delegate.commit(required)+tcm.commit；`rollback` delegate.rollback(required)+finally if(required) tcm.rollback；`close` 先 tcm.rollback/commit 再 delegate.close。
- 事务：`JdbcTransaction` 懒连接、按 level/autoCommit 打开、commit/rollback 仅 `!autoCommit`、close 重置 autoCommit=true（`skipSetAutoCommitOnClose` 可跳过）；`ManagedTransaction` commit/rollback 空操作、close 按 `closeConnection`（默认 true）；`Environment.transactionFactory`；`Transaction` 接口 `getConnection/commit/rollback/close/getTimeout`；`DefaultSqlSession.close` 关闭 cursor，`autoCommit=false` 未提交会 rollback。

### 7.2 排障清单

- **连接/事务不提交或误回滚**：确认 `openSession()` 默认 `autoCommit=false`，写操作后必须 `commit()`；`commit()` 只在 `!autoCommit && dirty` 或 `force=true` 时提交，只执行 select 且未设置 `dirtySelect` 时 `dirty=false`，`commit()` 不会调 `transaction.commit`（这是正常的，没有写操作）；`close()` 对 `autoCommit=false` 且 dirty 的 session 是 rollback，忘了 commit 会丢数据；`openSession(true)` 由 JDBC autoCommit 自动提交，`commit()`/`rollback()` 不是事务控制；`openSession(Connection)` 不会把 connection 切到 autoCommit=false，若原连接 autoCommit=true 则每次语句都自动提交（JdbcTransaction.commit 也不会提交因为 `getAutoCommit` true）；`ManagedTransaction` 的 commit/rollback 是空操作，事务交给容器，`closeConnection` 默认 true 可能关闭外部连接（设 false 保留）。
- **`TooManyResultsException` / `selectOne` 返回 null**：`DefaultSqlSession.selectOne` 调 `selectList`，>1 抛 `TooManyResultsException("Expected one result (or null) to be returned..."），0 返回 null；接口/`MapperMethod` 再根据 primitive 返回类型抛 `attempted to return null...`；用 `List`/`Optional`/`limit 1` 或确保唯一结果；`selectMap` 不是 `selectOne`。
- **一级缓存不生效/数据脏读**：同一 `SqlSession`/`Executor` 才有一级缓存；每次 `openSession` 新 Executor 新 `PerpetualCache`；`ResultHandler` 查询不走 localCache；`queryCursor` 直接 `doQueryCursor`；`localCacheScope=STATEMENT` 顶层查询结束清空；statement `flushCache=true` 查询前清；任何 `update` 清空本地缓存；`insert/delete` 也走 `update`；`select` 的 `dirtySelect=true` 会把 session 标脏（close 会 rollback，注意 `@Select(dirtySelect=true)` 或 XML `dirtySelect` 的影响）；`CachingExecutor` 的二级缓存与本地缓存是两层，不要用 `cacheEnabled` 判断一级缓存。
- **`SIMPLE/REUSE/BATCH` 选错/返回值异常**：默认 SIMPLE；`REUSE` 复用同 SQL 的 Statement（同一 session 内），session close/flush 前 Statement 不关闭，长时间 session/大结果集可能持有资源；`BATCH` 的 `insert/update/delete` 返回 `Integer.MIN_VALUE+1002` 哨兵不是影响行数，真实行数看 `flushStatements()` 的 `BatchResult.getUpdateCounts()`，或 `commit()` 时内部 flush；`BatchExecutor` 在查询/游标前会自动 `flushStatements()`，但 `doFlushStatements(true)`（回滚）不会执行挂起 batch；连续不同 SQL 会新建批次但仍保留在 statementList，最后一起 executeBatch；`BatchUpdateException` 包成 `BatchExecutorException`，可能前面批次已成功但事务会回滚；不要跨 session/线程共享 `ReuseExecutor` 的 statementMap。
- **插件/二级缓存越界**：`cacheEnabled=true` 才包 `CachingExecutor`，`cacheEnabled=false` 连二级缓存入口都没有；即使开启，也需 statement 有 `<cache>`、`useCache=true`、无 `ResultHandler`、非带 OUT 参数的 CALLABLE；`CachingExecutor` 会阻止带 OUT 参数的存储过程用二级缓存（`Caching stored procedures with OUT params is not supported`）；`tcm` 在 commit/close 时提交、rollback(required=true) 时回滚；`cacheEnabled` 不影响 `BaseExecutor.localCache` 一级缓存；`pluginAll` 在外层，Executor 插件 M5 可改变 `query/update/commit/rollback` 行为。
- **`queryStack`/`deferredLoad`/嵌套查询**：`queryStack` 在 `query` 模板里 ++/finally --；只有归零时执行 `deferredLoads`、按 `localCacheScope=STATEMENT` 清缓存；嵌套结果/嵌套 select 的延迟加载依赖 `deferLoad` 在 `localCache` 有非占位值才立即 load，否则排队；`queryFromDatabase` 的 `EXECUTION_PLACEHOLDER` 防止递归查询同一 key 无限递归（遇到占位会 `queryFromDatabase` 再查？实际本地缓存查的是 `list` 非 null，`EXECUTION_PLACEHOLDER` 是占位对象不是 List；在递归场景可能触发嵌套 query 再查数据库）；`close` 会清空 deferred 队列，关闭游标，事务关闭异常只 warn。
- **线程安全/资源泄漏**：`DefaultSqlSession`、`SqlSessionFactory`（线程安全）、`Configuration`（初始化后只读）、`Executor`、`JdbcTransaction` 的线程安全边界不同：`SqlSessionFactory` 通常单例线程安全，`SqlSession` 必须每线程/请求一个；`DefaultSqlSession` 关闭后 `executor.closed=true`，再用会 `Executor was closed`；`openSession` 不自动关闭，必须 try-with-resources/`finally close`；`SqlSessionTemplate`/`SqlSessionManager` 才做 ThreadLocal/代理；`SqlSessionFactory` 的 `Configuration` 和环境是共享的，不要运行期修改 XML/statement。

### 7.3 面试速答

| 问题 | 答案要点 |
|---|---|
| `openSession` 干了什么？默认参数？ | `DefaultSqlSessionFactory.openSession()` 默认 `configuration.getDefaultExecutorType()`（SIMPLE）、level=null、autoCommit=false；`openSessionFromDataSource` 从 `Environment` 取 `TransactionFactory`（缺失回退 ManagedTransactionFactory）→`newTransaction(dataSource,level,autoCommit)`→`configuration.newExecutor(tx,execType)`→`new DefaultSqlSession(config,executor,autoCommit)`；`openSession(Connection)` 读取连接 autoCommit（异常按 true）并 `newTransaction(connection)`；`openSession` 不打开 JDBC 连接（JdbcTransaction 懒打开）。 |
| `DefaultSqlSession` 的 `commit/rollback/close` 逻辑？ | `isCommitOrRollbackRequired(force)` 为 `(!autoCommit && dirty)` 或 `force`；`update`（insert/delete 委托）先置 `dirty=true`；`selectList/selectCursor` 把 `ms.isDirtySelect()` 并进 dirty；`commit()`→`commit(false)`→executor.commit(required)；`rollback` 同理；`close()`→`executor.close(isCommitOrRollbackRequired(false))`+关闭 cursor+dirty=false；`autoCommit=false` 且 dirty 未提交时 close 触发 executor rollback；`autoCommit=true` 由 JDBC 自动提交，close 不再强制回滚；`Executor.close(force)`→`BaseExecutor.rollback(force)`+`transaction.close`。 |
| `Configuration.newExecutor` 怎么选 executor？ | `executorType==null` 用 `defaultExecutorType`（默认 SIMPLE）；BATCH→`BatchExecutor`，REUSE→`ReuseExecutor`，其他→`SimpleExecutor`；`cacheEnabled=true`（默认）再包 `CachingExecutor`；最后 `interceptorChain.pluginAll(executor)`；`ExecutorType` 只有 SIMPLE/REUSE/BATCH。 |
| 三种执行器差异？BATCH 注意点？ | SIMPLE 每 update/query 新建 Statement 并 finally close，doQueryCursor `closeOnCompletion`；REUSE 用 `statementMap<sql,Statement>` 同 session 复用、每次 parameterize、flush/close 才关闭；BATCH 连续相同 `(sql,ms)` 复用 statement 并 `handler.batch`，`doUpdate` 返回 `Integer.MIN_VALUE+1002` 哨兵，查询/游标前先 `flushStatements`，flush 时 `executeBatch` 收集 `BatchResult.updateCounts`、处理主键、关闭 statement，`BatchUpdateException`→`BatchExecutorException`；回滚 flush(true) 不执行 batch；真实行数看 flushStatements/commit，不要看 update 返回值。 |
| `BaseExecutor` 一级缓存/CacheKey？ | `localCache=PerpetualCache("LocalCache")`，`localOutputParameterCache` 存 CALLABLE OUT 参数；`query` 查 `localCache` 仅在 `resultHandler==null`；key 由 msId、rowBounds offset/limit、sql、每个非 OUT 参数值、environment.id 组成；`queryStack==0` 时 `flushCacheRequired` 清缓存，结束时执行 `deferredLoads` 并按 `localCacheScope=STATEMENT` 清缓存；`queryFromDatabase` 先放 `EXECUTION_PLACEHOLDER` 再替换为结果；`update` 清本地缓存；`queryCursor` 不走本地缓存；`commit/rollback` 清缓存并 flushStatements，按 required 调事务。 |
| `CachingExecutor` 与二级缓存的关系？ | `cacheEnabled=true` 时包在物理 Executor 外；`update/queryCursor` 先 `flushCacheIfRequired`；`query` 仅当 `ms.getCache()!=null && ms.isUseCache() && resultHandler==null` 且无 CALLABLE OUT 参数时，`ensureNoOutParams`→`tcm.getObject`→未命中委托 delegate 再 `tcm.putObject`；`commit` delegate.commit(required)+tcm.commit；`rollback` delegate.rollback(required)+finally if(required) tcm.rollback；`close` 先按 forceRollback tcm.rollback/commit 再 delegate.close；全部二级缓存细节（`<cache>`/TransactionalCache/CacheKey/刷新）在 M4。 |
| 事务实现/autoCommit/Spring 边界？ | `Transaction` 接口 getConnection/commit/rollback/close/getTimeout；`JdbcTransaction` 懒打开、设隔离/autoCommit、commit/rollback 只在 `!autoCommit`、close 把 autoCommit 重置 true（`skipSetAutoCommitOnClose` 可跳过）；`ManagedTransaction` commit/rollback 空操作、close 由 `closeConnection` 控制（默认 true）；`openSession(Connection)` 读取连接 autoCommit 不改变它；`DefaultSqlSession` 默认 autoCommit=false；`SqlSessionManager` ThreadLocal，Spring `SqlSessionTemplate` 线程安全并委托 Spring 事务；`DefaultSqlSession`/底层 Executor 非线程安全，`SqlSessionFactory`/Configuration 通常单例。 |

### 7.4 查错速记与 M2 边界

`SqlSession`/`Executor` 的执行链最终是：`MapperProxy`（M1）→ `DefaultSqlSession`（会话门面，管 reconnect/dirty/autoCommit/cursor）→ `CachingExecutor`（可选二级缓存入口）→ `BaseExecutor` 模板（本地缓存/CacheKey/延迟加载/flush/事务提交回滚）→ `Simple/Reuse/BatchExecutor`（Statement 生命周期与 JDBC 交互）→ `StatementHandler`（M3 的参数绑定与结果映射）→ `Configuration` 的 `Environment`/`TransactionFactory`（JDBC/MANAGED 事务）。所以排查“为什么查了旧数据/为什么没提交/为什么重复建 Statement/为什么一级缓存没命中”要按这个顺序定位：先确认是否同一 SqlSession/Executor（一级缓存），再看 `localCacheScope`/`flushCache`/`ResultHandler`/`queryCursor`，再看 `cacheEnabled` 与 statement `cache/useCache`（二级缓存入口），再看 `autoCommit/dirty` 与 `commit/rollback/close`（事务），最后看物理执行器（SIMPLE/REUSE/BATCH）和 JDBC 连接池/事务管理器（Spring 的 `DataSourceTransactionManager`/`SqlSessionTemplate` 与 M2 的 `DefaultSqlSession` 是不同的会话管理边界）。`DefaultSqlSession` 在 3.5.20 里没有 Spring 的异常翻译/线程绑定，Spring 项目里拿到的是 `SqlSessionTemplate` 的代理，`openSession()` 的 autoCommit=false 语义由 Spring 事务同步决定，不要把 M2 的默认关闭 rollback 逻辑和 Spring 事务混为一谈。

## 八、写在最后

M2 把 M1 的“Mapper 代理如何变成 `SqlSession` 调用”接到真正的执行层：`DefaultSqlSessionFactory.openSession()` 用 `Environment` 的 `TransactionFactory` 创建 `Transaction`，`Configuration.newExecutor` 选 `Simple/Reuse/BatchExecutor`，按 `cacheEnabled` 包 `CachingExecutor`，再经 `InterceptorChain.pluginAll`（M5）；`DefaultSqlSession` 保存 `configuration/executor/autoCommit/dirty`，`selectOne`（>1 抛 TooManyResults）、`selectList`（`wrapCollection`/`ms.isDirtySelect`）、`insert/update/delete`（`dirty=true`）、`commit/rollback`（`isCommitOrRollbackRequired(force)=!autoCommit&&dirty||force`）、`close`（关闭 cursor+executor.close）与 `BaseExecutor` 模板（`LocalCache`、`CacheKey`、`EXECUTION_PLACEHOLDER`、`queryStack`/`deferredLoads`、`STATEMENT` scope、`flushCacheRequired`、`commit/rollback` flushStatements）；物理执行器三种差异（SIMPLE 每语句关闭、REUSE 按 SQL 复用、BATCH 连续同 SQL batch + 哨兵返回值/查询前 flush/真实计数在 BatchResult）；`CachingExecutor` 仅是二级缓存入口（`ms.getCache/useCache/no ResultHandler/no OUT params` + `TransactionalCacheManager`）——真正的 `<cache>`、`TransactionalCache`、`CacheKey`、二级缓存刷新/事务语义在 M4。M2 还明确 M1 到 M3/M4/M5 的边界：M3 是 StatementHandler/ParameterHandler/ResultSetHandler 的参数绑定与结果映射，M4 是两级缓存，M5 是插件拦截链，M6 是动态 SQL 的 SqlSource 解析。

> **本文校验**：MyBatis 3.5.20（tag `mybatis-3.5.20`，tag 对象 `371741f3cbdb15c17d1c460e973b6d43d3aa837b`，commit `2b294fac36063924d29b79f3400264bcaa0771e0`，tag date 2026-12-11 UTC）；代码片段来自 3.5.20 源码节选，依据包括 `DefaultSqlSessionFactory`、`DefaultSqlSession`、`Configuration`、`Executor`、`BaseExecutor`、`SimpleExecutor`、`ReuseExecutor`、`BatchExecutor`、`CachingExecutor`、`Transaction`、`JdbcTransaction`、`JdbcTransactionFactory`、`ManagedTransaction`、`ManagedTransactionFactory`、`PerpetualCache`、`CacheKey`、`TransactionalCacheManager`、`SqlSession`、`ExecutorType` 等；默认值与细节以源码为准。
