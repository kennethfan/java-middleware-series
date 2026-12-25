# MySQL 源码深挖 ④/12 · 一条 SQL 的执行全流程

**客户端发来一条 SELECT，到结果返回，中间要经过连接器、解析器、优化器、执行器，最后才落到 InnoDB。MySQL 8.0 的执行器已经迭代器化：优化器产出"访问路径（AccessPath）"，执行时转成一棵 RowIterator 树，然后循环调用 m_root_iterator-&gt;Read()，一行一行地把结果拉出来。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第四篇（核心篇）。M1 讲页、M2 讲树、M3 讲旁路，这一篇换个视角：**一条 SQL 从连接进来，到 InnoDB 取数返回，整条链路怎么走**。
>
> **源码版本**：MySQL 8.0.40（tag mysql-8.0.40），涉及 sql/sql_connect.cc、sql_parse.cc、sql_select.cc、sql_optimizer.cc、sql_union.cc、sql_executor.cc、sql_insert.cc、sql/iterators/、sql/handler.cc、handler/ha_innodb.cc、row/row0sel.cc 等。

---

## 一、先说人话：一条 SELECT 的旅程

把整条链路压成一张图，就是下面这条流水线：连接器负责"这个客户端是谁、能干什么"，解析器负责"这条 SQL 长什么样"，优化器负责"怎么执行最划算"，执行器负责"真正把行拉出来"，存储引擎负责"从页里找到那一行"。

| 阶段 | 典型动作 | 关键产物 |
|---|---|---|
| 连接器 | 建连、认证、权限与会话初始化 | 已认证的 THD、进入命令循环 |
| 解析器 | 把 SQL 文本解析成语法树 LEX | LEX（AST） |
| 预处理 | 打开表、字段解析、语义检查、权限检查 | 已 prepare 的语句与结果集对象 |
| 优化器 | 条件化简、选索引、连表顺序、代价估算 | AccessPath 与迭代器树 |
| 执行器 | `Init/Read` 拉行、投影、发送结果 | 逐行结果集 |
| 存储引擎 | 通过 handler 调 InnoDB | 行数据（TABLE::record&#91;0&#93;） |

**几个关键点**：

- **连接器**：建连、认证、设置字符集/权限；之后线程阻塞在 do_command() 等命令。连接阶段的开销是线程、认证与会话初始化，不是解析 SQL；
- **解析器**：把 SQL 文本变成 LEX 结构（AST）。语法解析只回答"语法对不对"，表/列是否存在、类型是否匹配属于 prepare 阶段的语义检查；
- **优化器**：决定用哪个索引、连表顺序、代价评估，最终产出**访问路径**。它产出的是"计划"，不直接读数据；
- **执行器**：按访问路径建迭代器树，逐行 Read()。8.0 的执行器把扫描、连接、排序、聚合都抽象成 RowIterator；
- **存储引擎**：MySQL 通过 handler 抽象层访问引擎，InnoDB 再走 row_search_mvcc。这层抽象让同一套 SQL 执行器可以跑在 InnoDB、MyISAM、MEMORY 等不同引擎上。

这条链路里最值得先记住的分界是：**优化器与执行器的分工**。优化器做"代价决策"并输出计划；执行器不做代价决策，只按计划拉数据。理解了这条分界，看 EXPLAIN（计划）和 EXPLAIN ANALYZE（实际执行）时才知道各自在看什么。

---

## 二、背景：这条链路上的源码文件

| 阶段 | 文件 | 关键函数/类 |
|---|---|---|
| 连接 | `sql/sql_connect.cc` | login_connection、check_connection |
| 命令循环 | sql_parse.cc | do_command、dispatch_command、dispatch_sql_command |
| 解析 | sql_parse.cc | parse_sql、thd-&gt;sql_parser() |
| 分发执行 | sql_parse.cc | mysql_execute_command → lex-&gt;m_sql_cmd-&gt;execute(thd) |
| DML 预处理/执行 | sql/sql_select.cc | Sql_cmd_dml::prepare/execute/execute_inner |
| 查询块准备 | sql_union.cc、sql/sql_select.cc | Query_expression::prepare、Query_block::prepare |
| 优化 | sql/sql_optimizer.cc、sql_union.cc | Query_expression::optimize、JOIN::optimize |
| 访问路径 | sql/sql_executor.cc | JOIN::create_access_paths、CreateIteratorFromAccessPath |
| 执行器 | sql_union.cc | Query_expression::execute、ExecuteIteratorQuery |
| 迭代器 | sql/iterators/ | RowIterator、NestedLoopIterator、IndexScanIterator |
| 引擎接口 | sql/handler.cc、handler.h | ha_index_read_map、ha_index_next、ha_write_row |
| InnoDB | handler/ha_innodb.cc、row0sel.cc | ha_innobase::index_read、general_fetch、row_search_mvcc |

**Sql_cmd 是"命令模式"**：SQL 解析后，不同类型的语句对应不同的 Sql_cmd 子类（Sql_cmd_select、Sql_cmd_insert_values、Sql_cmd_update、Sql_cmd_delete、各类 DDL 命令……），统一由 lex-&gt;m_sql_cmd 指向，执行时调用 execute(thd)。所以"一张 SQL 的执行入口"就统一落在 execute() 这个多态调用上。

这个设计有两个直接好处：第一，解析器不需要知道每种语句的执行细节，只要产出一个 Sql_cmd；第二，**预处理与执行可以拆成不同方法**（prepare / execute），为 prepared statement 复用执行计划留下空间。对于 DML 来说，Sql_cmd_dml 这一层把"打开表 → 准备 → 优化 → 执行"串成模板方法；对于 SHOW、SET 这类语句，则直接执行，不经过查询优化器。

---

## 三、核心数据结构与各阶段入口

![一条 SQL 的执行全流程](04-SQL执行全流程-figs/fig1-pipeline.png)

### 3.1 连接器：认证之后进入命令循环

**连接模型：一个连接对应一个线程（THD）**。MySQL 经典协议下每个客户端连接由独立线程服务，线程里循环执行 do_command()：阻塞读一个命令包 → dispatch_command() → 执行 → 回到 do_command() 等下一个命令，直到 COM_QUIT 或连接断开。所以"连接开销"来自建线程、认证、会话初始化；thread_cache_size 缓存空闲线程，max_connections 限制并发连接数。

check_connection 里会做认证（acl_authenticate）、初始化会话变量、检查连接数限制等。连接建立后，线程进入命令循环。这里有两个容易被忽略的点：

- **连接是有状态的**：会话变量、当前库、临时表、prepared statement 都挂在 THD 上，所以连接池里的连接被复用，不只是"复用 socket"，还会带着会话上下文；
- **命令是串行处理的**：一个连接同一时刻只处理一个命令，do_command 循环把"读命令包"和"执行"串起来。长查询会一直占着这个连接线程，直到结束或客户端断开。

### 3.2 解析与分发：文本 → LEX → Sql_cmd

parse_sql 里调用 thd-&gt;sql_parser()（Bison 语法分析，生成 LEX）。**解析只做语法**：表/列是否存在、权限、类型是否匹配等**语义检查**在 prepare 阶段做（open_tables_for_query、字段解析、check_privileges）。解析完成后进入 mysql_execute_command，根据 lex-&gt;sql_command 分发；**SELECT 等 DML** 走统一入口：断言 lex-&gt;m_sql_cmd != nullptr，然后调用 lex-&gt;m_sql_cmd-&gt;execute(thd)。分发的本质是按语句类型选择一个 Sql_cmd 子类，再交给它自己的执行模板。

这也解释了一个常见疑问：为什么"解析很快"但"prepare 可能很慢"？解析只是把文本变成语法结构，不需要访问表；prepare 要打开表、读元数据、拿 MDL、检查字段，它触发的是一次次数据字典与表定义访问。

### 3.3 预处理：打开表、权限、语义检查

```c
// sql/sql_select.cc
bool Sql_cmd_dml::prepare(THD *thd) {
  ...
  if (open_tables_for_query(
          thd, lex->query_tables,
          needs_explicit_preparation() ? MYSQL_OPEN_FORCE_SHARED_MDL : 0)) {
    ...
  }
  ...
  if (prepare_inner(thd)) goto err;
  ...
  set_prepared();
  return false;
}
```

Sql_cmd_dml::prepare 做两件大事：

- **open_tables_for_query**：打开表、展开视图、拿 MDL（元数据锁）。这一步是权限与语义检查的前提——不拿到表定义，就不知道列是否存在、类型是什么；
- **prepare_inner**（SELECT）：建 Query_result_send，调 Query_block::prepare / Query_expression::prepare 做语义检查（字段解析、条件类型检查），并确定结果集的字段元数据；
- 成功后 set_prepared() 打标记，后续执行可以跳过 prepare。

Sql_cmd_dml::execute 里会判断 is_prepared()：已 prepared 就跳过 prepare，只做 cleanup、open_tables_for_query、check_privileges，然后进入 execute_inner；未 prepared 则先 prepare。这说明**"已 prepare"不等于"可以无脑执行"**：执行前仍要重新打开表、检查权限（表结构可能变了、权限可能被回收）。

### 3.4 优化器：产出访问路径

```c
// sql_union.cc（Query_expression::optimize 节选）
for (Query_block *query_block = first_query_block(); query_block != nullptr;
     query_block = query_block->next_query_block()) {
  ...
  if (query_block->optimize(thd, finalize_access_paths)) return true;
  ...
}
...
if (create_iterators && IteratorsAreNeeded(thd, m_root_access_path)) {
  m_root_iterator = CreateIteratorFromAccessPath(
      thd, m_root_access_path, join, /*eligible_for_batch_mode=*/true);
  ...
}
```

Sql_cmd_dml::execute_inner 调用 unit-&gt;optimize(thd, ..., create_iterators=true, finalize_access_paths=true)，然后 unit-&gt;execute(thd)。Query_expression::optimize 遍历每个 Query_block 做优化，最后按需把 m_root_access_path 转成 m_root_iterator。

JOIN::optimize 内部的主要步骤（M5 会展开代价模型）：

1. **条件化简**（optimize_cond、常量折叠、等值传播）；
2. **连接计划**（make_join_plan：连表顺序、访问路径、代价，见 M5）；
3. **排序/分组/去重规划**（optimize_distinct_group_order）；
4. **生成访问路径**（create_access_paths）；
5. **建执行迭代器**（CreateIteratorFromAccessPath）。

注意这里的顺序：**先化简条件，再选连接顺序与访问路径，最后才根据访问路径建迭代器**。如果顺序反过来，优化器就得在"执行器已经建好"的结构上改计划，既难回退也难复用。AccessPath 是优化器与执行器之间的契约：优化器只描述"用什么方式取哪些行"，执行器据此组装迭代器；CreateIteratorFromAccessPath 就是把这个描述翻译成 RowIterator 树。

### 3.5 执行器：迭代器树逐行拉取

```c
// sql/iterators/row_iterator.h
class RowIterator {
 public:
  virtual bool Init() = 0;
  virtual int Read() = 0;   // 0=有一行，-1=结束，1=错误
  ...
};
```

**`Read()` 的返回值**：0 表示拿到一行，-1 表示没有更多行，1 表示出错。这个约定贯穿整棵迭代器树：上层 Read() 向子迭代器要一行，子迭代器再向更下层要，直到某个叶子迭代器向存储引擎要行。

```c
// sql_union.cc（ExecuteIteratorQuery 节选）
if (m_root_iterator->Init()) {
  return true;
}
...
for (;;) {
  int error = m_root_iterator->Read();

  if (error > 0 || thd->is_error())  // Fatal error
    return true;
  else if (error < 0)
    break;
  ...
  ++*send_records_ptr;

  if (query_result->send_data(thd, *fields)) {
    return true;
  }
  ...
}
...
return query_result->send_eof(thd);
```

ExecuteIteratorQuery 的骨架就是：Init() 初始化整棵树 → 发结果集元数据 → 循环 Read() → 每拿到一行 send_data → 读到 -1 后 send_eof。**错误处理有两条线**：Read() 返回大于 0，或者 thd-&gt;is_error() 已经置位，都会让查询终止；返回小于 0 才走正常结束分支。

**嵌套循环**由 NestedLoopIterator 组合：它维护一个状态机，外层读完一行后把内层 Init()，再反复读内层；内层读完再回到外层取下一行。NestedLoopIterator::Read() 里有两个关键状态：NEEDS_OUTER_ROW（需要取外层新行）、READING_FIRST_INNER_ROW（内层刚初始化，准备读第一行）；外层 Read() 返回 -1 时整个循环结束，返回 1 时错误向上冒泡。这也是"连接查询为什么像嵌套 for 循环"在代码里的样子。

### 3.6 存储引擎接口：handler 与 ha_innobase

MySQL 的 SQL 层通过 handler 抽象访问存储引擎。执行器里的 IndexScanIterator&lt;false&gt;::Read() 在首次读时调 table()-&gt;file-&gt;ha_index_first(m_record)，之后调 ha_index_next(m_record)；handler::ha_index_read_map 则包装 index_read_map（虚函数），加上 performance_schema 的 IO 等待统计，再交给具体引擎实现。

ha_index_next → index_next 是虚函数，InnoDB 实现为：

```c
// handler/ha_innodb.cc（general_fetch 节选）
if (!intrinsic) {
  ret = row_search_mvcc(buf, PAGE_CUR_UNSUPP, m_prebuilt, match_mode,
                        direction);
} else {
  ret = row_search_no_mvcc(buf, PAGE_CUR_UNSUPP, m_prebuilt, match_mode,
                           direction);
}
```

ha_innobase::index_next(uchar &#42;buf) 即 general_fetch(buf, ROW_SEL_NEXT, 0)；general_fetch 根据 intrinsic 决定走 row_search_mvcc 还是 row_search_no_mvcc，把 buf 填成一行。row_search_mvcc（M2/M8 会细看）就是 InnoDB 的"读一行"：定位 B+ 树游标、判可见性（MVCC）、加锁、把行转换回 MySQL 格式。

**general_fetch 的参数**也透露了复用方式：ROW_SEL_NEXT 表示"取下一条"，match_mode 描述查询的匹配方式，direction 描述扫描方向。InnoDB 不需要 Server 层每次重新说"我要什么"，而是拿着已经准备好的 m_prebuilt（预构建的查询上下文）反复取下一行——这是"拉模式"能高效复用查询状态的原因。

### 3.7 写语句：不是所有语句都走优化器

- **INSERT**：Sql_cmd_insert_values::execute_inner → write_record → ha_write_row → ha_innobase::write_row → row_insert_for_mysql；
- **UPDATE / DELETE**：也是 Sql_cmd_dml 子类，同样走 prepare → optimize → execute，因为它们要读出现有行、判断条件、再修改；
- **DDL / SHOW / SET**：直接 Sql_cmd::execute，不经过查询优化器；
- **SELECT 1**：没有表、没有访问路径，执行器里只有常量/单行迭代器，不调用 handler，自然不碰 InnoDB。

**为什么 INSERT 不走查询优化器？** 因为它没有"从多个候选访问路径里选一个"的问题：插入位置由主键/索引决定，唯一性检查由存储引擎完成，不需要代价模型。它走的是另一条模板方法：execute_inner 直接调 write_record，失败时根据错误处理（比如唯一键冲突转发）决定下一步。把 INSERT 和 SELECT 分开，是为了避免为"没有选择空间"的语句付出优化器成本。

---

## 四、关键流程走读

### 4.1 一条 SELECT 的完整调用链

下图把 Server 层的三个大阶段（prepare、optimize、execute）与执行器的拉取循环放在一起，并标出 prepared statement 的跳过分支和 LIMIT 提前停止的分支。

![SELECT 的三阶段与迭代器拉取循环](04-SQL执行全流程-figs/fig2-three-stage-loop.png)

一次完整的 SELECT 走法是：

1. 客户端发送 COM_QUERY → do_command() → dispatch_command() → dispatch_sql_command()；
2. parse_sql() → thd-&gt;sql_parser() 生成 LEX；
3. mysql_execute_command() 按语句类型分发 → lex-&gt;m_sql_cmd-&gt;execute(thd)；
4. Sql_cmd_dml::execute()：未 prepared 先 prepare()（open_tables_for_query / prepare_inner），已 prepared 则跳过；然后 lock_tables()、execute_inner()；
5. execute_inner()：unit-&gt;optimize(...)（Query_block::optimize → JOIN::optimize → optimize_cond / make_join_plan / create_access_paths）→ CreateIteratorFromAccessPath() → unit-&gt;execute()；
6. unit-&gt;execute() → ExecuteIteratorQuery()：m_root_iterator-&gt;Init()，循环 m_root_iterator-&gt;Read()，每行 query_result-&gt;send_data()，最后 send_eof()。

**一条 DML 语句在 Server 层的三个大阶段**：

| 阶段 | 入口 | 做什么 | 关键产物 |
|---|---|---|---|
| prepare | Sql_cmd_dml::prepare | 打开表、解析字段、权限与语义检查 | Query_result、已 prepare 的 Query_expression |
| optimize | unit-&gt;optimize → JOIN::optimize | 条件化简、连接顺序、代价评估 | AccessPath + 迭代器树 |
| execute | unit-&gt;execute → ExecuteIteratorQuery | 拉行、计算投影、发送结果 | 结果集/协议包 |

**优化器只产出"计划"，不碰数据**；真正把数据一行行拉出来的是执行器里的迭代器。理解了这三个阶段，看 EXPLAIN、看优化器追踪、看执行耗时就有"对号入座"的地方了。

### 4.2 执行器怎么"拉"数据

具体到一次单表索引扫描，调用链的返回顺序是：row_search_mvcc(buf, ...) 在 InnoDB 里读出并返回一行，填入 TABLE::record&#91;0&#93;；IndexScanIterator::Read() 收到 handler 返回的 0，向上返回 0；NestedLoopIterator::Read() 把内层这一行继续往上返回；m_root_iterator-&gt;Read() 返回 0 后，query_result-&gt;send_data(thd, &#42;fields) 计算投影并发送协议包。任何一层读到 -1，就表示这一路已经取完；读到 1 或发现 thd-&gt;is_error()，就把错误向上返回。

这个过程是**拉模式（pull / Volcano）**：上层迭代器向子迭代器要一行，子迭代器再向引擎要一行。LIMIT 可以在上层拿到足够行后直接停止，不需要下层全读完。比如 SELECT &#42; FROM t WHERE id = 1 LIMIT 1：根迭代器只要拿到 1 行就结束循环，IndexScanIterator 只调用一次 ha_index_read_map；没有 LIMIT 时它要一直 Read() 到引擎返回 -1（读到末尾）。这个差别就是"同样的查询加不加 LIMIT，引擎扫描量完全不同"的代码依据。

下图把迭代器树的层级、每一层的状态变化，以及错误/结束信号的传递画出来。

![RowIterator 树的拉取状态与边界](04-SQL执行全流程-figs/fig3-iterator-state.png)

### 4.3 结果如何返回

ExecuteIteratorQuery 里按顺序做这些事：

1. query_result-&gt;start_execution(thd)：准备结果集；
2. query_result-&gt;send_result_set_metadata(thd, &#42;fields, Protocol::SEND_NUM_ROWS &#124; Protocol::SEND_EOF)：先发列元数据；
3. 循环 m_root_iterator-&gt;Read()，每拿到一行 query_result-&gt;send_data(thd, &#42;fields) 发一行；
4. query_result-&gt;send_eof(thd)：结束包（含影响行数/警告数）；
5. 每行处理过程中还增加 send_records_ptr 计数，用于判断是否达到 LIMIT/结果集上限。

**为什么要先发元数据再发数据？** 客户端需要知道列名、类型、长度才能解析后续的行；元数据只发一次，行可以流式发很多次。这也是"大结果集为什么能一边查一边发"的基础：执行器不是先把所有行攒进内存再返回，而是边 Read() 边 send_data。当然，排序、分组、哈希连接等算子内部会物化数据，那是算子层面的取舍，不是整个结果集必须攒齐。

### 4.4 prepared statement 的复用路径

第一次：PREPARE → 解析 → prepare（打开表、语义检查）→ 保存计划；
执行：EXECUTE → 跳过 prepare（`is_prepared() == true`）→ open_tables_for_query / 绑定 / check_privileges → execute_inner（optimize + execute）。

- prepare 阶段把 SQL 解析成 LEX，并预先生成 AccessPath；
- 每次 EXECUTE 会跳过解析和 prepare，但**打开表、绑定、权限检查、优化/执行仍要做**（表结构变了还可能重新 prepare）；
- 这正是 prepare/execute 拆分带来的能力：**解析与语义检查只做一次**。

需要强调的是"优化/执行仍要做"：prepared statement 复用的是解析与 prepare 的成果，不是把结果缓存下来；数据变了、参数变了、统计信息变了，执行路径仍可能不同。prepare 失败时，execute 根本不会进入，错误处理也更清晰。

### 4.5 预处理与执行分离

Sql_cmd_dml::execute 里：**statement 已经 prepared 就跳过 prepare**，只做 open_tables_for_query、绑定、权限检查，然后直接 execute_inner。这是 prepared statement **复用执行计划**的基础（也是为什么可以预编译）。

但"复用"有边界：表定义发生变化（DDL、ALTER TABLE）时，已 prepare 的语句可能失效，需要重新 prepare；连接断开后，prepared statement 属于会话，不能跨连接复用。所以它省的是"同一会话内、表结构未变"的重复解析与语义检查成本，不是跨会话的全局缓存。

---

## 五、设计取舍

### 5.1 迭代器执行器（Volcano）的取舍

| 优点 | 代价 |
|---|---|
| 算子可组合：扫描、索引、嵌套循环、哈希连接、排序都是 RowIterator | 每行多次虚函数调用 + 迭代器状态检查，开销比"整段编译执行"大 |
| 流式拉取：LIMIT 可以提前停 | 拉模式下有些算子需要物化（排序/分组/哈希连接建表） |
| 与访问路径解耦：优化器选什么路径，执行器就建什么树 | 8.0 之前是 JOIN::exec 一整套过程式代码；现在更模块化但调用层次更深 |

### 5.2 为什么有 handler 抽象层

- MySQL 支持多引擎（InnoDB/MyISAM/临时表/MEMORY）；
- 优化器面向**访问路径**，执行器面向**迭代器/handler**，引擎实现 index_read/index_next/write_row 等；
- InnoDB 在 ha_innobase 里把 handler 调用翻译成 row_search_mvcc / row_insert_for_mysql；
- 所以"MySQL 的 SQL 层"和"InnoDB 的存储层"通过 handler 解耦。

这层解耦的代价是要把"取一行"翻译成 handler 调用：多一次虚函数分派、需要把 Server 层的 uchar &#42;buf 与 InnoDB 的行格式互转。收益是 SQL 层的优化器、执行器不需要知道页、B+ 树、MVCC 细节。

### 5.3 优化器与执行器的分工

- **优化器**：在"逻辑计划"上做代价决策（索引、连接顺序），产出 AccessPath；
- **执行器**：不再做代价决策，只按访问路径建迭代器、拉数据；
- **代价模型**在优化器里（M5）；**索引失效**的很多问题发生在优化器阶段（M6）。

### 5.4 为什么"预处理/执行"要分开

- 打开表、解析字段、权限检查、语义检查是一次性的；执行可以重复（prepared statement、存储过程）；
- prepare 失败时，execute 根本不会进入；错误处理也更清晰；
- 表结构变化时，prepared statement 可能需要重新 prepare（表定义版本变化会触发重新准备）。

### 5.5 为什么 MySQL 8.0 不是"向量化执行"

MySQL 的执行器是**逐行拉取**的迭代器模型：每次 `Read()` 处理一行、调用一个 handler 方法。优点是通用（任何算子都能组合、任何引擎都能接），代价是每行都有虚函数/方法调用开销，也**没有批量向量化**（一次处理一批行、用 SIMD 加速）。

> 对比：ClickHouse/DuckDB 这类分析型引擎用列存 + 向量化执行。MySQL 面向 OLTP（点查/短事务），把"单行延迟和通用性"放在"扫描吞吐"前面；分析型负载更适合列存引擎。

---

## 六、生产视角

### 6.1 慢 SQL 在哪一层慢

| 层级 | 观察点 | 常见原因 |
|---|---|---|
| 连接 | Threads_connected、连接时间 | 连接风暴、未用连接池、max_connections 满 |
| 解析/预处理 | stage/sql/parsing、MDL 等待 | 锁表 DDL、元数据锁冲突、超长 SQL |
| 优化 | optimizer_trace、EXPLAIN | 统计信息过期、索引选错（M5/M6） |
| 执行 | Handler_read_&#42;、EXPLAIN ANALYZE | 回表太多、扫描行数大、临时表/文件排序 |
| 引擎 | Innodb_buffer_pool、行锁等待、row_search_mvcc | 缓存命中率低、锁冲突、MVCC 长事务 |

### 6.2 常用工具

- EXPLAIN SELECT ...：执行计划（type/key/rows/Extra）；
- `EXPLAIN FORMAT=TREE SELECT ...`：树形计划，直观看算子层级；
- EXPLAIN ANALYZE SELECT ...：实际执行 + 每步耗时（8.0.18+）；
- SET optimizer_trace='enabled=on' 后执行 SQL，再查 information_schema.OPTIMIZER_TRACE：看优化器为什么做这个选择；
- SHOW PROFILE FOR QUERY 1：各阶段耗时（老工具，仍可用于粗看）；
- performance_schema 里可以看 events_stages_current（stage/sql/optimizing、stage/sql/executing 等）和 events_statements_history。

慢 SQL 的第一手来源是**慢查询日志**：打开 slow_query_log、设置 long_query_time，再用 mysqldumpslow 或 pt-query-digest 汇总；performance_schema.events_statements_summary_by_digest 可以按 SQL 指纹看总耗时/次数。

### 6.3 关键参数

| 参数 | 作用 |
|---|---|
| max_connections | 最大连接数 |
| thread_cache_size | 线程缓存（减少频繁建线程） |
| join_buffer_size / sort_buffer_size | 连接/排序缓冲（M5 讲连接算法） |
| optimizer_switch | 优化器开关（索引条件下推、MRR、哈希连接等） |
| innodb_buffer_pool_size | InnoDB 缓冲池（页缓存） |
| log_output / general_log | 记录 SQL，用于排查 |

### 6.4 先定位"慢在哪一层"

一条 SQL 慢，先看**时间分布**：若是建连慢，看连接器；若是解释/权限慢，看 MDL；若是优化慢（少见但可能），看 optimizer_trace；若是执行慢，看 EXPLAIN ANALYZE 与实际行数；若引擎层慢，看 Buffer Pool 命中、锁等待、IO。

SHOW PROFILE 和 performance_schema 的 stage 事件能告诉你时间花在 optimizing、executing 还是 Waiting for table metadata lock。

### 6.5 排查路径

排查时按"先计划、再执行、后资源"的顺序逐项排除：

1. **看 EXPLAIN**：走没走索引？type=ALL？rows 大不大？
2. **看 EXPLAIN ANALYZE**：实际行数与预估行数差多少？哪一步最慢？
3. **看 Handler_read_***：实际扫描行数/回表数，判断是不是读得太多；
4. **看锁等待 / MDL**：是被阻塞了，还是本身执行慢？
5. **看优化器追踪**：为什么选了这个索引 / 连接顺序？

这条排查路径的顺序有讲究：先确认"计划对不对"（EXPLAIN），再确认"实际执行是否符合计划"（ANALYZE），再看"行数从哪来"（Handler 计数），最后才是"是不是被锁住了"或"优化器为什么选错"。如果一上来就查锁，可能把一个明显的"全表扫描"问题误判成并发问题。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："一条 SQL 是怎么执行的"

**及格**：
> 客户端连接 → 连接器（认证）→ 解析器（生成 AST）→ 优化器（选索引、执行计划）→ 执行器（调用存储引擎取数）→ 返回结果。

**良好**：
> 1. **连接器**：建连/认证/权限；线程进入 do_command 循环
> 2. **解析器**：parse_sql → LEX（AST）；预处理阶段做表打开、权限、语义检查
> 3. **优化器**：Query_expression::optimize → JOIN::optimize；条件化简、连表顺序（代价模型）、生成 AccessPath
> 4. **执行器**：ExecuteIteratorQuery 里 m_root_iterator-&gt;Read() 拉行；迭代器树由访问路径生成
> 5. **存储引擎**：迭代器调 handler::ha_&#42; → ha_innobase → row_search_mvcc

**优秀**：
> 补充源码：
> - Sql_cmd_dml::execute_inner：unit-&gt;optimize(..., create_iterators=true, finalize_access_paths=true) → unit-&gt;execute(thd)
> - Query_expression::optimize 遍历 Query_block::optimize → JOIN::optimize；之后 CreateIteratorFromAccessPath(thd, m_root_access_path, ...)
> - ExecuteIteratorQuery：m_root_iterator-&gt;Init()，循环 int error = m_root_iterator-&gt;Read()（0 行/ -1 结束 / 1 错误），query_result-&gt;send_data
> - NestedLoopIterator::Read() 先拉外层 m_source_outer-&gt;Read()，再 m_source_inner-&gt;Init() + 内层 Read()
> - IndexScanIterator&lt;false&gt;::Read() 首次 ha_index_first，之后 ha_index_next
> - handler::ha_index_read_map → index_read_map → ha_innobase::index_read → row_search_mvcc
> - ha_innobase::index_next → general_fetch(buf, ROW_SEL_NEXT, 0) → row_search_mvcc
> - INSERT 不走查询优化器：Sql_cmd_insert_values::execute_inner → write_record → ha_write_row → row_insert_for_mysql

### 7.2 追问："MySQL 8.0 执行器有什么变化"

> 8.0 把执行器改成了**迭代器模型**（Volcano）：优化器输出 AccessPath，再 CreateIteratorFromAccessPath 生成 RowIterator 树；执行入口 ExecuteIteratorQuery 用 `Init/Read` 拉行。这样扫描、连接、排序、聚合等算子解耦；5.7 是 JOIN::exec 里的一整套过程式循环。

### 7.3 追问："WHERE 条件是在哪一层过滤的"

> 逻辑上在优化器化简并下推；物理上**条件可能出现在多个地方**：能走索引的作为索引范围条件（在 InnoDB 找记录时判断，M6 讲）；Index Condition Pushdown 把索引条件下推到 handler/InnoDB；其余在 Server 层迭代器中过滤。EXPLAIN 里 Using index condition 就是 ICP。

### 7.4 追问："为什么 prepare 也要打开表、看权限"

> 因为 prepare 不是"纯语法检查"：它要解析字段、确定结果集元数据、做权限校验，还要为后续优化准备表统计/索引信息，所以必须 open_tables_for_query 并拿到表结构。prepare 的结果（字段解析、结果集格式）会被缓存，EXECUTE 时可以直接复用；但表结构变化后缓存失效，需要重新 prepare。

### 7.5 追问："为什么 SELECT 1 不访问 InnoDB"

> 没有表、没有访问路径，执行器里只有常量/单行迭代器；不需要调用 handler，自然不碰 InnoDB。连接、解析、优化（简化后）仍然会走。

### 7.6 追问："拉模式为什么适合 OLTP，不适合大扫描"

> 拉模式每行调用一次 Read()，算子组合灵活、LIMIT 能提前停止，适合点查和短事务；但每行都有虚函数/状态检查开销，且没有批量向量化，大范围扫描的吞吐不如列存向量化引擎。这不是"实现不够好"，而是 MySQL 把单行延迟与通用性放在优先位置的设计取舍。

---

## 八、写在最后

记住这条链：

| 阶段 | 入口 | 产出 |
|---|---|---|
| 连接 | login_connection / do_command | 已认证的会话、命令 |
| 解析 | parse_sql → sql_parser() | LEX |
| 预处理 | Sql_cmd_dml::prepare | 打开的表、语义检查、结果集对象 |
| 优化 | Query_expression::optimize → JOIN::optimize | AccessPath + 迭代器树 |
| 执行 | Query_expression::execute → ExecuteIteratorQuery | 一行行 send_data |
| 引擎 | handler::ha_&#42; → ha_innobase → row_search_mvcc | 行数据 |

下一篇：**M5 · 优化器为什么选错索引**——统计信息、cardinality 采样、成本模型、ICP/MRR。

---

*本文源码引用自 MySQL 8.0.40（tag mysql-8.0.40）的 `sql/sql_connect.cc`、sql_parse.cc、sql_select.cc、sql_optimizer.cc、sql_union.cc、sql_executor.cc、sql_insert.cc、sql/iterators/row_iterator.h、sql/iterators/composite_iterators.cc、sql/iterators/basic_row_iterators.cc、sql/handler.cc、sql/handler.h、storage/innobase/handler/ha_innodb.cc、storage/innobase/row/row0sel.cc。函数名以该版本为准。*
