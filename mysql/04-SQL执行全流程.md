# MySQL 源码深挖 ④/12 · 一条 SQL 的执行全流程

**客户端发来一条 `SELECT`，到结果返回，中间要经过连接器、解析器、优化器、执行器，最后才落到 InnoDB。MySQL 8.0 的执行器已经迭代器化：优化器产出"访问路径（AccessPath）"，执行时转成一棵 `RowIterator` 树，然后循环调用 `m_root_iterator->Read()`，一行一行地把结果拉出来。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第四篇（核心篇）。M1 讲页、M2 讲树、M3 讲旁路，这一篇换个视角：**一条 SQL 从连接进来，到 InnoDB 取数返回，整条链路怎么走**。
>
> **源码版本**：MySQL 8.0.40（tag `mysql-8.0.40`），涉及 `sql/sql_connect.cc`、`sql_parse.cc`、`sql_select.cc`、`sql_optimizer.cc`、`sql_union.cc`、`sql_executor.cc`、`sql_insert.cc`、`sql/iterators/`、`sql/handler.cc`、`handler/ha_innodb.cc`、`row/row0sel.cc` 等。

---

## 一、先说人话：一条 SELECT 的旅程

![代码 1](04-SQL执行全流程-figs/code-1.png)

**几个关键点**：

- **连接器**：建连、认证、设置字符集/权限；之后线程阻塞在 `do_command()` 等命令
- **解析器**：把 SQL 文本变成 `LEX` 结构（AST）
- **优化器**：决定用哪个索引、连表顺序、代价评估，最终产出**访问路径**
- **执行器**：按访问路径建迭代器树，逐行 `Read()`
- **存储引擎**：MySQL 通过 `handler` 抽象层访问引擎，InnoDB 再走 `row_search_mvcc`

---

## 二、背景：这条链路上的源码文件

| 阶段 | 文件 | 关键函数/类 |
|---|---|---|
| 连接 | `sql/sql_connect.cc` | `login_connection`、`check_connection` |
| 命令循环 | `sql_parse.cc` | `do_command`、`dispatch_command`、`dispatch_sql_command` |
| 解析 | `sql_parse.cc` | `parse_sql`、`thd->sql_parser()` |
| 分发执行 | `sql_parse.cc` | `mysql_execute_command` → `lex->m_sql_cmd->execute(thd)` |
| DML 预处理/执行 | `sql/sql_select.cc` | `Sql_cmd_dml::prepare/execute/execute_inner` |
| 查询块准备 | `sql_union.cc`、`sql/sql_select.cc` | `Query_expression::prepare`、`Query_block::prepare` |
| 优化 | `sql/sql_optimizer.cc`、`sql_union.cc` | `Query_expression::optimize`、`JOIN::optimize` |
| 访问路径 | `sql/sql_executor.cc` | `JOIN::create_access_paths`、`CreateIteratorFromAccessPath` |
| 执行器 | `sql_union.cc` | `Query_expression::execute`、`ExecuteIteratorQuery` |
| 迭代器 | `sql/iterators/` | `RowIterator`、`NestedLoopIterator`、`IndexScanIterator` |
| 引擎接口 | `sql/handler.cc`、`handler.h` | `ha_index_read_map`、`ha_index_next`、`ha_write_row` |
| InnoDB | `handler/ha_innodb.cc`、`row0sel.cc` | `ha_innobase::index_read`、`general_fetch`、`row_search_mvcc` |

**`Sql_cmd` 是"命令模式"**：SQL 解析后，不同类型的语句对应不同的 `Sql_cmd` 子类（`Sql_cmd_select`、`Sql_cmd_insert_values`、`Sql_cmd_update`、`Sql_cmd_delete`、各类 DDL 命令……），统一由 `lex->m_sql_cmd` 指向，执行时调用 `execute(thd)`。所以"一张 SQL 的执行入口"就统一落在 `execute()` 这个多态调用上。

---

## 三、核心数据结构与各阶段入口

![一条 SQL 的执行全流程](04-SQL执行全流程-figs/fig1-pipeline.png)

### 3.1 连接器：认证之后进入命令循环

![代码 2](04-SQL执行全流程-figs/code-2.png)

**连接模型：一个连接对应一个线程（THD）**。MySQL 经典协议下每个客户端连接由独立线程服务，线程里循环执行 `do_command()`：阻塞读一个命令包 → `dispatch_command()` → 执行 → 回到 `do_command()` 等下一个命令，直到 `COM_QUIT` 或连接断开。所以"连接开销"来自建线程、认证、会话初始化；`thread_cache_size` 缓存空闲线程，`max_connections` 限制并发连接数。

`check_connection` 里会做认证（`acl_authenticate`）、初始化会话变量、检查连接数限制等。连接建立后，线程进入命令循环：

![代码 3](04-SQL执行全流程-figs/code-3.png)

### 3.2 解析与分发：文本 → `LEX` → `Sql_cmd`

![代码 4](04-SQL执行全流程-figs/code-4.png)

![代码 5](04-SQL执行全流程-figs/code-5.png)

- `parse_sql` 里调用 `thd->sql_parser()`（Bison 语法分析，生成 `LEX`）
- **解析只做语法**：表/列是否存在、权限、类型是否匹配等**语义检查**在 prepare 阶段做（`open_tables_for_query`、`FIELD` 解析、`check_privileges`）
- 解析完成后进入 `mysql_execute_command`，根据 `lex->sql_command` 分发
- **SELECT 等 DML** 走统一入口：

![代码 6](04-SQL执行全流程-figs/code-6.png)

### 3.3 预处理：打开表、权限、语义检查

![代码 7](04-SQL执行全流程-figs/code-7.png)

![代码 8](04-SQL执行全流程-figs/code-8.png)

- **`open_tables_for_query`**：打开表、展开视图、拿 MDL
- **`prepare_inner`**（SELECT）：建 `Query_result_send`，调 `Query_block::prepare` / `Query_expression::prepare` 做语义检查（字段解析、条件类型检查）

### 3.4 优化器：产出访问路径

![代码 9](04-SQL执行全流程-figs/code-9.png)

![代码 10](04-SQL执行全流程-figs/code-10.png)

![代码 11](04-SQL执行全流程-figs/code-11.png)

**优化器做的事**：

1. **条件化简**（`optimize_cond`、常量折叠、等值传播）
2. **连接计划**（`make_join_plan`：连表顺序、访问路径、代价，见 M5）
3. **排序/分组/去重规划**（`optimize_distinct_group_order`）
4. **生成访问路径**（`create_access_paths`）
5. **建执行迭代器**（`CreateIteratorFromAccessPath`）

### 3.5 执行器：迭代器树逐行拉取

![代码 12](04-SQL执行全流程-figs/code-12.png)

![代码 13](04-SQL执行全流程-figs/code-13.png)

![代码 14](04-SQL执行全流程-figs/code-14.png)

**`Read()` 的返回值**：`0` 表示拿到一行，`-1` 表示没有更多行，`1` 表示出错。

**嵌套循环**由 `NestedLoopIterator` 组合：

![代码 15](04-SQL执行全流程-figs/code-15.png)

### 3.6 存储引擎接口：`handler` 与 `ha_innobase`

![代码 16](04-SQL执行全流程-figs/code-16.png)

![代码 17](04-SQL执行全流程-figs/code-17.png)

`ha_index_next` → `index_next` 是虚函数，InnoDB 实现为：

![代码 18](04-SQL执行全流程-figs/code-18.png)

![代码 19](04-SQL执行全流程-figs/code-19.png)

`row_search_mvcc`（M2/M8 会细看）就是 InnoDB 的"读一行"：定位 B+ 树游标、判可见性（MVCC）、加锁、把行转换回 MySQL 格式。

### 3.7 写语句：不是所有语句都走优化器

![代码 20](04-SQL执行全流程-figs/code-20.png)

![代码 21](04-SQL执行全流程-figs/code-21.png)

- **INSERT**：`Sql_cmd_insert_values::execute_inner` → `write_record` → `ha_write_row` → `ha_innobase::write_row` → `row_insert_for_mysql`
- **UPDATE / DELETE**：也是 `Sql_cmd_dml` 子类，同样走 `prepare → optimize → execute`
- **DDL / SHOW / SET**：直接 `Sql_cmd::execute`，不经过查询优化器

---

## 四、关键流程走读

### 4.1 一条 SELECT 的完整调用链

![代码 22](04-SQL执行全流程-figs/code-22.png)

**一条 DML 语句在 Server 层的三个大阶段**：

| 阶段 | 入口 | 做什么 | 关键产物 |
|---|---|---|---|
| prepare | `Sql_cmd_dml::prepare` | 打开表、解析字段、权限与语义检查 | `Query_result`、已 prepare 的 `Query_expression` |
| optimize | `unit->optimize` → `JOIN::optimize` | 条件化简、连接顺序、代价评估 | `AccessPath` + 迭代器树 |
| execute | `unit->execute` → `ExecuteIteratorQuery` | 拉行、计算投影、发送结果 | 结果集/协议包 |

**优化器只产出"计划"，不碰数据**；真正把数据一行行拉出来的是执行器里的迭代器。理解了这三个阶段，看 `EXPLAIN`、看优化器追踪、看执行耗时就有"对号入座"的地方了。

### 4.2 执行器怎么"拉"数据

![代码 23](04-SQL执行全流程-figs/code-23.png)

这个过程是**拉模式（pull / Volcano）**：上层迭代器向子迭代器要一行，子迭代器再向引擎要一行。`LIMIT` 可以在上层拿到足够行后直接停止，不需要下层全读完。

比如 `SELECT * FROM t WHERE id = 1 LIMIT 1`：根迭代器只要拿到 1 行就结束循环，`IndexScanIterator` 只调用一次 `ha_index_read_map`；没有 `LIMIT` 时它要一直 `Read()` 到引擎返回 `-1`（读到末尾）。

### 4.3 结果如何返回

![代码 24](04-SQL执行全流程-figs/code-24.png)

1. `start_execution`：准备结果集
2. `send_result_set_metadata`：先发列元数据
3. 循环 `Read()` → `send_data` 发每一行
4. `send_eof`：结束包（含影响行数/警告数）

### 4.4 prepared statement 的复用路径

![代码 25](04-SQL执行全流程-figs/code-25.png)

- prepare 阶段把 SQL 解析成 `LEX`，并预先生成 `AccessPath`；
- 每次 `EXECUTE` 会跳过解析和 prepare，但**打开表、绑定、权限检查、优化/执行仍要做**（表结构变了还可能重新 prepare）；
- 这正是 `prepare`/`execute` 拆分带来的能力：**解析与语义检查只做一次**。

### 4.5 预处理与执行分离

`Sql_cmd_dml::execute` 里：**statement 已经 prepared 就跳过 `prepare`**，只做 `open_tables_for_query`、绑定、权限检查，然后直接 `execute_inner`。这是 prepared statement **复用执行计划**的基础（也是为什么可以预编译）。

---

## 五、设计取舍

### 5.1 迭代器执行器（Volcano）的取舍

| 优点 | 代价 |
|---|---|
| 算子可组合：扫描、索引、嵌套循环、哈希连接、排序都是 `RowIterator` | 每行多次虚函数调用 + 迭代器状态检查，开销比"整段编译执行"大 |
| 流式拉取：`LIMIT` 可以提前停 | 拉模式下有些算子需要物化（排序/分组/哈希连接建表） |
| 与访问路径解耦：优化器选什么路径，执行器就建什么树 | 8.0 之前是 `JOIN::exec` 一整套过程式代码；现在更模块化但调用层次更深 |

### 5.2 为什么有 `handler` 抽象层

- MySQL 支持多引擎（InnoDB/MyISAM/临时表/MEMORY）
- 优化器面向**访问路径**，执行器面向**迭代器/`handler`**，引擎实现 `index_read`/`index_next`/`write_row` 等
- InnoDB 在 `ha_innobase` 里把 handler 调用翻译成 `row_search_mvcc` / `row_insert_for_mysql`
- 所以"MySQL 的 SQL 层"和"InnoDB 的存储层"通过 `handler` 解耦

### 5.3 优化器与执行器的分工

- **优化器**：在"逻辑计划"上做代价决策（索引、连接顺序），产出 `AccessPath`
- **执行器**：不再做代价决策，只按访问路径建迭代器、拉数据
- **代价模型**在优化器里（M5）；**索引失效**的很多问题发生在优化器阶段（M6）

### 5.4 为什么"预处理/执行"要分开

- 打开表、解析字段、权限检查、语义检查是一次性的；执行可以重复（prepared statement、存储过程）
- `prepare` 失败时，`execute` 根本不会进入；错误处理也更清晰
- 表结构变化时，prepared statement 可能需要重新 prepare（`table_share` 版本/`repare`）

### 5.5 为什么 MySQL 8.0 不是"向量化执行"

MySQL 的执行器是**逐行拉取**的迭代器模型：每次 `Read()` 处理一行、调用一个 `handler` 方法。优点是通用（任何算子都能组合、任何引擎都能接），代价是每行都有虚函数/方法调用开销，也**没有批量向量化**（一次处理一批行、用 SIMD 加速）。

> 对比：ClickHouse/DuckDB 这类分析型引擎用列存 + 向量化执行。MySQL 面向 OLTP（点查/短事务），把"单行延迟和通用性"放在"扫描吞吐"前面；分析型负载更适合列存引擎。

---

## 六、生产视角

### 6.1 慢 SQL 在哪一层慢

| 层级 | 观察点 | 常见原因 |
|---|---|---|
| 连接 | `Threads_connected`、连接时间 | 连接风暴、未用连接池、`max_connections` 满 |
| 解析/预处理 | `stage/sql/parsing`、MDL 等待 | 锁表 DDL、元数据锁冲突、超长 SQL |
| 优化 | `optimizer_trace`、`EXPLAIN` | 统计信息过期、索引选错（M5/M6） |
| 执行 | `Handler_read_*`、`EXPLAIN ANALYZE` | 回表太多、扫描行数大、临时表/文件排序 |
| 引擎 | `Innodb_buffer_pool`、行锁等待、`row_search_mvcc` | 缓存命中率低、锁冲突、MVCC 长事务 |

### 6.2 常用工具

![代码 26](04-SQL执行全流程-figs/code-26.png)

`performance_schema` 里可以看 `events_stages_current`（`stage/sql/optimizing`、`stage/sql/executing` 等）和 `events_statements_history`。

慢 SQL 的第一手来源是**慢查询日志**：打开 `slow_query_log`、设置 `long_query_time`，再用 `mysqldumpslow` 或 `pt-query-digest` 汇总；`performance_schema.events_statements_summary_by_digest` 可以按 SQL 指纹看总耗时/次数。

### 6.3 关键参数

| 参数 | 作用 |
|---|---|
| `max_connections` | 最大连接数 |
| `thread_cache_size` | 线程缓存（减少频繁建线程） |
| `join_buffer_size` / `sort_buffer_size` | 连接/排序缓冲（M5 讲连接算法） |
| `optimizer_switch` | 优化器开关（索引条件下推、MRR、哈希连接等） |
| `innodb_buffer_pool_size` | InnoDB 缓冲池（页缓存） |
| `log_output` / `general_log` | 记录 SQL，用于排查 |

### 6.4 先定位"慢在哪一层"

一条 SQL 慢，先看**时间分布**：若是建连慢，看连接器；若是解释/权限慢，看 MDL；若是优化慢（少见但可能），看 `optimizer_trace`；若是执行慢，看 `EXPLAIN ANALYZE` 与实际行数；若引擎层慢，看 Buffer Pool 命中、锁等待、IO。

`SHOW PROFILE` 和 `performance_schema` 的 stage 事件能告诉你时间花在 `optimizing`、`executing` 还是 `Waiting for table metadata lock`。

### 6.5 排查路径

![代码 27](04-SQL执行全流程-figs/code-27.png)

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："一条 SQL 是怎么执行的"

**及格**：
> 客户端连接 → 连接器（认证）→ 解析器（生成 AST）→ 优化器（选索引、执行计划）→ 执行器（调用存储引擎取数）→ 返回结果。

**良好**：
> 1. **连接器**：建连/认证/权限；线程进入 `do_command` 循环
> 2. **解析器**：`parse_sql` → `LEX`（AST）；预处理阶段做表打开、权限、语义检查
> 3. **优化器**：`Query_expression::optimize` → `JOIN::optimize`；条件化简、连表顺序（代价模型）、生成 `AccessPath`
> 4. **执行器**：`ExecuteIteratorQuery` 里 `m_root_iterator->Read()` 拉行；迭代器树由访问路径生成
> 5. **存储引擎**：迭代器调 `handler::ha_*` → `ha_innobase` → `row_search_mvcc`

**优秀**：
> 补充源码：
> - `Sql_cmd_dml::execute_inner`：`unit->optimize(..., create_iterators=true, finalize_access_paths=true)` → `unit->execute(thd)`
> - `Query_expression::optimize` 遍历 `Query_block::optimize` → `JOIN::optimize`；之后 `CreateIteratorFromAccessPath(thd, m_root_access_path, ...)`
> - `ExecuteIteratorQuery`：`m_root_iterator->Init()`，循环 `int error = m_root_iterator->Read()`（0 行/ -1 结束 / 1 错误），`query_result->send_data`
> - `NestedLoopIterator::Read()` 先拉外层 `m_source_outer->Read()`，再 `m_source_inner->Init()` + 内层 `Read()`
> - `IndexScanIterator<false>::Read()` 首次 `ha_index_first`，之后 `ha_index_next`
> - `handler::ha_index_read_map` → `index_read_map` → `ha_innobase::index_read` → `row_search_mvcc`
> - `ha_innobase::index_next` → `general_fetch(buf, ROW_SEL_NEXT, 0)` → `row_search_mvcc`
> - INSERT 不走查询优化器：`Sql_cmd_insert_values::execute_inner` → `write_record` → `ha_write_row` → `row_insert_for_mysql`

### 7.2 追问："MySQL 8.0 执行器有什么变化"

> 8.0 把执行器改成了**迭代器模型**（Volcano）：优化器输出 AccessPath，再 `CreateIteratorFromAccessPath` 生成 `RowIterator` 树；执行入口 `ExecuteIteratorQuery` 用 `Init/Read` 拉行。这样扫描、连接、排序、聚合等算子解耦；5.7 是 `JOIN::exec` 里的一整套过程式循环。

### 7.3 追问："WHERE 条件是在哪一层过滤的"

> 逻辑上在优化器化简并下推；物理上**条件可能出现在多个地方**：能走索引的作为索引范围条件（在 InnoDB 找记录时判断，M6 讲）；`Index Condition Pushdown` 把索引条件下推到 handler/InnoDB；其余在 Server 层迭代器中过滤。`EXPLAIN` 里 `Using index condition` 就是 ICP。

### 7.4 追问："为什么 prepare 也要打开表、看权限"

> 因为 prepare 不是"纯语法检查"：它要解析字段、确定结果集元数据、做权限校验，还要为后续优化准备表统计/索引信息，所以必须 `open_tables_for_query` 并拿到表结构。prepare 的结果（字段解析、结果集格式）会被缓存，`EXECUTE` 时可以直接复用；但表结构变化后缓存失效，需要重新 prepare。

### 7.5 追问："为什么 `SELECT 1` 不访问 InnoDB"

> 没有表、没有访问路径，执行器里只有常量/单行迭代器；不需要调用 `handler`，自然不碰 InnoDB。连接、解析、优化（简化后）仍然会走。

---

## 八、写在最后

记住这条链：

| 阶段 | 入口 | 产出 |
|---|---|---|
| 连接 | `login_connection` / `do_command` | 已认证的会话、命令 |
| 解析 | `parse_sql` → `sql_parser()` | `LEX` |
| 预处理 | `Sql_cmd_dml::prepare` | 打开的表、语义检查、结果集对象 |
| 优化 | `Query_expression::optimize` → `JOIN::optimize` | `AccessPath` + 迭代器树 |
| 执行 | `Query_expression::execute` → `ExecuteIteratorQuery` | 一行行 `send_data` |
| 引擎 | `handler::ha_*` → `ha_innobase` → `row_search_mvcc` | 行数据 |

下一篇：**M5 · 优化器为什么选错索引**——统计信息、cardinality 采样、成本模型、ICP/MRR。

---

*本文源码引用自 MySQL 8.0.40（tag `mysql-8.0.40`）的 `sql/sql_connect.cc`、`sql_parse.cc`、`sql_select.cc`、`sql_optimizer.cc`、`sql_union.cc`、`sql_executor.cc`、`sql_insert.cc`、`sql/iterators/row_iterator.h`、`sql/iterators/composite_iterators.cc`、`sql/iterators/basic_row_iterators.cc`、`sql/handler.cc`、`sql/handler.h`、`storage/innobase/handler/ha_innodb.cc`、`storage/innobase/row/row0sel.cc`。函数名以该版本为准。*
