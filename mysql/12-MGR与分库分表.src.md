# MySQL 源码深挖 ⑫/12 · MGR 与分库分表

**主从复制是"一个主库说了算"，MGR 是"多数派说了算"：每个事务在提交前广播给组、经过认证（certification）判断有没有写冲突，再由多数派确认后提交；成员挂了就换视图、选新主。但 MGR 解决的是单组高可用，不是分片——分库分表要把数据拆开，靠的是中间件/代理、分片键和跨库事务方案。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第十二篇（扩展篇，最后一篇）。M11 讲了主从复制，这一篇讲**基于共识的组复制（MGR）**：pipeline、认证、视图与选主、一致性级别；再讲**分库分表**的设计与取舍。
>
> **源码版本**：MySQL 8.0.40（tag `mysql-8.0.40`），涉及 `plugin/group_replication/src/plugin.cc`、`observer_trans.cc`、`pipeline_factory.cc`、`certifier.h`、`certifier.cc`、`consistency_manager.cc`、`gcs_event_handlers.cc`、`recovery.cc`、`plugin_handlers/primary_election_invocation_handler.cc`、`sql/sys_vars.cc` 等。
>
> **注意**：MGR 在 8.0.40 中是**插件**（`group_replication`），代码在 `plugin/group_replication/` 下；共识层是 GCS/XCom（`libmysqlgcs`）。分库分表不是 MySQL 内置功能，本篇第 4.5 节及之后是架构设计视角。

---

## 一、先说人话：MGR 是什么、不是什么

| | MGR | 主从复制 | 分库分表 |
|---|---|---|---|
| 解决什么 | **高可用 + 多数派提交** | 读写分离/备份 | **水平扩展/分片** |
| 谁做决定 | 组内多数派（XCom/Paxos 变体） | 主库 | 中间件/代理/应用 |
| 事务提交 | 认证 + 组内传播 + 多数派 | 主库本地提交 | 单分片内事务；跨分片要额外方案 |
| 冲突检测 | **writeset 认证** | 无 | 无（跨分片靠业务/2PC） |
| 成员规模 | 单主模式建议 ≤ 9 节点 | 一主多从 | 任意分片数 |

**MGR 不是分片中间件**：一组内每个成员都存**全量数据**；要分片，还是得按分片键拆多组/多库。

---

## 二、背景：从主从到组复制

- **异步主从**：主库提交后不等从库；主库挂了可能丢已提交事务；切换要人工/外部工具
- **半同步**：主库等至少一个从库 ACK（M11），但 ACK 只代表 binlog 到了从库 IO；主库挂了时从库可能还没回放
- **MGR**：事务提交前在组内做**认证**（冲突检测）并广播，组内多数派确认后才提交；成员故障、分区由 GCS/XCom 处理，组长/主节点通过视图变更与选主自动完成
- **定位**：不是"强一致的分布式数据库"，而是在"单组、全量副本"前提下提供高可用与提交一致性；跨分片扩展仍要靠中间件

**MGR 的关键约束**：

- 只支持 **ROW** 格式 binlog，且 `binlog_format=ROW`、`log_replica_updates` 等需要配置
- 需要 **GTID**（`gtid_mode=ON`、`enforce_gtid_consistency=ON`）
- 至少要 3 个成员才有容错（多数派 = 2）
- 多主模式（`single_primary_mode=OFF`）要求事务在所有成员上无冲突（`enforce_update_everywhere_checks` 默认 `false` 可关，但风险自担）
- DDL / 大事务有限制（`group_replication_transaction_size_limit` 等）

---

## 三、核心数据结构与入口

![MGR 与分库分表](12-MGR与分库分表-figs/fig1-mgr.png)

### 3.1 插件、GCS 与 XCom

| 组件 | 作用 |
|---|---|
| `group_replication` 插件（`plugin.cc`） | 事务钩子、成员管理、恢复、选主、系统变量 |
| GCS（`libmysqlgcs`） | 组通信抽象：视图（view）、成员、消息 |
| XCom（`libmysqlgcs/src/bindings/xcom`） | 共识实现（Paxos 变体）；选 leader、广播、多数派确认 |
| `Observer` / hooks | 事务提交、视图变更、恢复等生命周期钩子 |

**事务 pipeline**（`pipeline_factory.cc`）：应用的事务事件要经过三个 handler：

```c
// plugin/group_replication/src/pipeline_factory.cc（get_pipeline_configuration 节选）
    case STANDARD_GROUP_REPLICATION_PIPELINE:
      (*pipeline_conf) = new Handler_id[3];
      (*pipeline_conf)[0] = CATALOGING_HANDLER;
      (*pipeline_conf)[1] = CERTIFICATION_HANDLER;
      (*pipeline_conf)[2] = SQL_THREAD_APPLICATION_HANDLER;
      return 3;
```

1. **CATALOGING_HANDLER**（`Event_cataloger`）：事件分类
2. **CERTIFICATION_HANDLER**（`Certification_handler`）：认证、冲突检测
3. **SQL_THREAD_APPLICATION_HANDLER**（`Applier_handler`）：交给 SQL 线程/worker 回放

### 3.2 `Certifier`：认证与 write set

```c
// plugin/group_replication/include/certifier.h
class Certifier : public Certifier_interface {
 public:
  typedef std::map<const char *, Gtid_set_ref *> Certification_info;
  ...
  rpl_gno certify(Gtid_set *snapshot_version,
                  std::list<const char *> *write_set, bool generate_group_id,
                  const char *member_uuid, Gtid_log_event *gle,
                  bool local_transaction);
  ...
};
```

- **`Certification_info`**：`write_set` 项 → 该事务的 `Gtid_set_ref`（snapshot version）
- **`certify`** 返回：`>0` 认证通过、`0` 认证失败（冲突，要回滚）、`<0` 错误

### 3.3 一致性级别

```c
// sql/sys_vars.cc（group_replication_consistency）
static const char *group_replication_consistency_names[] = {
    "EVENTUAL", "BEFORE_ON_PRIMARY_FAILOVER", "BEFORE",
    "AFTER",    "BEFORE_AND_AFTER",           NullS};

static Sys_var_enum Sys_group_replication_consistency(
    "group_replication_consistency",
    ...
    DEFAULT(GROUP_REPLICATION_CONSISTENCY_EVENTUAL), ...);
```

| 级别 | 语义 |
|---|---|
| `EVENTUAL`（默认） | 不等待；最终一致 |
| `BEFORE_ON_PRIMARY_FAILOVER` | 从节点被提升为主节点时，先等它应用完旧主已提交的事务，避免新主读到旧数据 |
| `BEFORE` | 事务开始前等前面所有已认证事务在其他成员上应用完 |
| `AFTER` | 事务提交等它在所有成员上应用完（读己之写一致） |
| `BEFORE_AND_AFTER` | 两者都要 |

**默认 `EVENTUAL`**：MGR 的默认更强的是"提交一致/不丢已提交"，读一致性仍取决于一致性级别。

### 3.4 关键默认值（`plugin.cc` / `plugin_variables.h`）

| 变量 | 默认 | 含义 |
|---|---|---|
| `group_replication_group_name` | 无默认（必须设） | 组 UUID |
| `group_replication_single_primary_mode` | **true** | 单主模式 |
| `group_replication_paxos_single_leader` | **0（关闭）** | 单主模式下是否用单一共识 leader |
| `group_replication_member_expel_timeout` | **5 秒** | 怀疑成员失败后多久驱逐 |
| `group_replication_member_weight` | **50** | 选主权重（0–100） |
| `group_replication_flow_control_mode` | **QUOTA** | 流控模式 |
| `group_replication_flow_control_certifier_threshold` | **25000** | 认证队列积压阈值 |
| `group_replication_flow_control_applier_threshold` | **25000** | 回放队列积压阈值 |
| `group_replication_consistency` | **EVENTUAL** | 事务一致性级别 |
| `group_replication_message_cache_size` | 1GB | XCom 消息缓存 |
| `group_replication_autorejoin` | 视版本 | 被驱逐后自动重加 |

---

## 四、关键流程

### 4.1 事务提交：before_commit 钩子

```c
// plugin/group_replication/src/observer_trans.cc（group_replication_trans_before_commit 节选）
  /*
    Check if member needs to throttle its transactions to avoid
    cause starvation on the group.
  */
  applier_module->get_flow_control_module()->do_wait();

  // Broadcast the Transaction Message
  send_error = gcs_module->send_transaction_message(*transaction_msg);

  /* Release memory as soon as possible. */
  delete transaction_msg;
  transaction_msg = nullptr;

  if (send_error == GCS_MESSAGE_TOO_BIG) {
    ...
    error = pre_wait_error;
    goto err;
  } else if (send_error == GCS_NOK) {
    ...
    error = pre_wait_error;
    goto err;
  }

  shared_plugin_stop_lock->release_read_lock();

  if (transactions_latch->waitTicket(param->thread_id)) {
    ...
    error = post_wait_error;
    goto err;
  }
```

**提交前的动作**：

1. `group_replication_trans_before_commit` 检查插件在运行、成员状态 ONLINE
2. 把事务的 **write set**（`Transaction_write_set`）和 **binlog 事务内容** 序列化成 `Transaction_message`（或带一致性保证的版本）
3. `transactions_latch->registerTicket(thread_id)`：登记这个事务在等待认证结果
4. **流控** `flow_control_module->do_wait()`：组内积压超过阈值时先等待
5. `gcs_module->send_transaction_message`：把事务广播给组；GCS/XCom 在组内达成**多数派**才算发出
6. `waitTicket`：等**认证**结果回来；认证失败（冲突）→ `error` 非 0 → 事务回滚
7. 认证通过 → 返回 0，事务继续 InnoDB 提交

**所以 MGR 是"认证在提交前、提交由本地完成、但事务必须先组内传播"**；不是"所有成员都提交成功才返回"（除非配了 `AFTER` 一致性级别）。

### 4.2 认证（Certifier）：冲突检测

```c
// plugin/group_replication/src/certifier.cc（Certifier::certify 节选）
  if (conflict_detection_enable) {
    for (std::list<const char *>::iterator it = write_set->begin();
         it != write_set->end(); ++it) {
      Gtid_set *certified_write_set_snapshot_version =
          get_certified_write_set_snapshot_version(*it);

      /*
        If the previous certified transaction snapshot version is not
        a subset of the incoming transaction snapshot version, the current
        transaction was executed on top of outdated data, so it will be
        negatively certified. Otherwise, this transaction is marked
        certified and goes into applier.
      */
      if (certified_write_set_snapshot_version != nullptr &&
          !certified_write_set_snapshot_version->is_subset(snapshot_version))
        goto end;
    }
  }
```

```c
// certifier.cc（certify 的 GTID 生成节选）
  if (generate_group_id) {
    if (snapshot_version->ensure_sidno(get_group_sidno()) != RETURN_STATUS_OK) {
      ...
      goto end;
    }

    result = get_group_next_available_gtid(member_uuid);
    if (result < 0) goto end;

    snapshot_version->_add_gtid(get_group_sidno(), result);
    last_conflict_free_transaction.set(group_gtid_sid_map_group_sidno, result);
    ...
```

```c
// certifier.cc（Certifier::add_item 节选）
bool Certifier::add_item(const char *item, Gtid_set_ref *snapshot_version,
                         int64 *item_previous_sequence_number) {
  ...
  Certification_info::iterator it = certification_info.find(key);
  snapshot_version->link();

  if (it == certification_info.end()) {
    ...
  } else {
    *item_previous_sequence_number =
        it->second->get_parallel_applier_sequence_number();
    ...
    it->second = snapshot_version;
    error = false;
  }
  ...
```

**认证逻辑**：

- 每个事务带 **write set**（修改了哪些行的标识）和 **snapshot_version**（它能看到的事务集合）
- 对 write set 的每一项，查 `certification_info` 里上一次改它的已认证事务：
  - 如果上次事务的 snapshot 不是当前 snapshot 的子集 → **冲突**（双主/多主下两个事务并发改同一行）→ 返回 0（负认证）
  - 否则通过，生成组 GTID（`get_group_next_available_gtid`），把 write set 项更新为当前 snapshot（`add_item`）
- **单主模式下默认关闭冲突检测？**：单主模式下所有写都经过主节点，正常没有并发冲突；但主切/多主时由 `conflict_detection_enable` 控制（`gcs_event_handlers.cc` 里视图变更会按组成员配置启用）
- 认证通过的事务放进 applier 队列，从库（或主库）异步应用

**为什么 MGR 能保证"不丢已提交"**：事务在提交前先经组内多数派确认并认证；只要多数派活着，已认证的事务就不会丢。但**本地应用**可能滞后（`EVENTUAL`），所以读一致性要靠一致性级别。

### 4.3 视图（View）与主节点选举

```c
// plugin/group_replication/src/gcs_event_handlers.cc（on_view_changed 节选）
void Plugin_gcs_events_handler::on_view_changed(
    const Gcs_view &new_view, const Exchanged_data &exchanged_data) const {
  bool is_leaving = is_member_on_vector(new_view.get_leaving_members(),
                                        local_member_info->get_gcs_member_id());

  bool is_primary =
      (local_member_info->in_primary_mode() &&
       local_member_info->get_role() == Group_member_info::MEMBER_ROLE_PRIMARY);

  bool is_joining = is_member_on_vector(new_view.get_joined_members(),
                                        local_member_info->get_gcs_member_id());

  bool skip_election = false;
  enum_primary_election_mode election_mode = DEAD_OLD_PRIMARY;
  std::string suggested_primary("");
  ...
  if (update_group_info_manager(new_view, exchanged_data, is_joining,
                                is_leaving) &&
      is_joining) {
    ...
  }
  ...
  if (local_member_info->in_primary_mode() &&
      group_member_mgr->is_conflict_detection_enabled()) {
    Certifier_interface *certifier =
        this->applier_module->get_certification_handler()->get_certifier();
    certifier->enable_conflict_detection();
  }

  View_change_pipeline_action *vc_action =
      new View_change_pipeline_action(is_leaving);
  applier_module->handle_pipeline_action(vc_action);
  delete vc_action;
  ...
```

- 成员加入/离开/被驱逐 → GCS 产生**新视图**（view id 递增），`on_view_changed` 处理
- 更新成员信息、必要时启用冲突检测、把 `View_change_pipeline_action` 推进 pipeline
- **主节点选举**（单主模式）：

```c
// plugin/group_replication/src/plugin_handlers/primary_election_invocation_handler.cc（节选）
int Primary_election_handler::request_group_primary_election(
    std::string primary_uuid, enum_primary_election_mode mode) {
  Single_primary_message single_primary_message(primary_uuid, mode);
  if (send_message(&single_primary_message)) return 1;
  return 0;
}
```

- 选主消息 `Single_primary_message` 在组内广播、执行 `execute_primary_election`；可用 `group_replication_set_as_primary()` 手动切主（8.0.26+ 支持）
- 权重 `group_replication_member_weight` 影响选主；`group_replication_paxos_single_leader=OFF`（8.0.40 默认）表示不启用"单一共识 leader"优化
- **恢复**：新加入/重新加入的成员走 `Recovery_module::start_recovery` → `recovery_thread_handle`：

```c
// plugin/group_replication/src/recovery.cc（recovery_thread_handle 节选）
  /* Step 0 */
  ...
  recovery_state_transfer.initialize_group_info();
  ...
  /* Step 1 */
  // wait for the appliers suspension
  error =
      applier_module->wait_for_applier_complete_suspension(&recovery_aborted);
  ...
```

- 恢复用 **group_replication_recovery 通道** 从 donor 拉取数据/日志；8.0.17+ 也可用 **Clone** 插件做物理快照（`remote_clone_handler`，`group_replication_clone_threshold` 控制）
- 恢复完成后，成员状态从 RECOVERING 变 ONLINE，后续由组内事务流继续追平

### 4.4 一致性级别怎么实现

```c
// plugin/group_replication/src/consistency_manager.cc（before_transaction_begin 节选）
  if (GROUP_REPLICATION_CONSISTENCY_BEFORE == consistency_level ||
      GROUP_REPLICATION_CONSISTENCY_BEFORE_AND_AFTER == consistency_level) {
    error = transaction_begin_sync_before_execution(thread_id,
                                                    consistency_level, timeout);
    if (error) {
      return error;
    }
  }

  error = transaction_begin_sync_prepared_transactions(thread_id, timeout);
  if (error) return error;

  if (m_primary_election_active) {
    if (consistency_level ==
            GROUP_REPLICATION_CONSISTENCY_BEFORE_ON_PRIMARY_FAILOVER ||
        consistency_level == GROUP_REPLICATION_CONSISTENCY_AFTER) {
      return m_hold_transactions.wait_until_primary_failover_complete(timeout);
    }
  }
```

- **BEFORE**：事务开始前等前面已认证事务在组内应用完（`transaction_begin_sync_before_execution` / `transaction_begin_sync_prepared_transactions`）
- **AFTER**：认证后注册到 `Transaction_consistency_manager`（`after_certification`），等**所有成员**回放/提交完（`after_applier_prepare` / `after_commit` 里更新状态）
- **代价**：`AFTER` 让每次提交等全部成员应用 → 延迟高、吞吐降；`BEFORE` 也有等待成本

### 4.5 从 MGR 到分库分表：分片设计与取舍

**MGR 只解决"一组全量副本"的高可用；数据量/写压力超过单组时要分片。**

**分片方式**：

| 方式 | 说明 | 适用 |
|---|---|---|
| 垂直分库 | 按业务域拆库（订单/用户/商品） | 业务边界清晰 |
| 垂直分表 | 冷热列拆分、大字段单独表 | 单表列多 |
| 水平分表/分库 | 按分片键 hash/range 拆成多张表/多库 | 单表数据量大、写入高 |

**分片键选择**：

- 查询频率高、分布均匀、**尽量不跨分片**（不能既是 A 的查询条件又是 B 的）
- 避免热点（时间戳、自增主键按 hash 可能导致新数据集中）
- 常见：用户 ID、租户 ID、订单号（注意路由后能做到"按用户查全部订单"）
- **不能变更**或变更成本极高 → 选稳定的业务主键

**路由**：

- **客户端 SDK**（如 ShardingSphere-JDBC）：应用内置分片算法，性能好、对应用代码有侵入
- **代理层**（ShardingSphere-Proxy、Vitess 等）：应用连代理，协议兼容 MySQL；多一跳，运维简单、语言无关
- 路由 = 分片键提取 → 计算目标分片 → 改写 SQL（表名/库名）→ 合并结果

**跨分片问题与方案**：

| 问题 | 方案 | 代价 |
|---|---|---|
| 跨分页/排序/聚合 | 各分片查 top N → 归并；深分页用游标/覆盖索引 | 内存/CPU；深分页差 |
| 跨分片 JOIN | 广播表、冗余字段、绑定表、应用层拼装、ES | 数据冗余/一致性 |
| 跨分片事务 | 2PC/XA、TCC、Saga、本地消息表/最终一致 | 要么性能差、要么需业务补偿 |
| 全局唯一 ID | 雪花算法、号段模式、UUID（不推荐做主键） | 时钟回拨/依赖发号器 |
| 扩容/再分片 | 双写、binlog 增量同步、一致性校验、灰度切流 | 迁移复杂 |
| 分片键变更 | 新老双写迁移、重建 | 最贵 |

**组合**：分库分表 + 读写分离 + 高可用（MGR/主从）可以叠加；分片后每个分片组仍可用 MGR 保证高可用，路由层把 SQL 路由到分片组的主节点，读走从节点。

---

## 五、设计取舍

### 5.1 MGR vs 主从 vs 半同步

| | 主从异步 | 半同步 | MGR |
|---|---|---|---|
| 提交等待 | 不等 | 等从库 ACK | 组内多数派认证 |
| 数据丢失 | 可能丢 | 至少一个从库有 binlog | 多数派确认的已提交事务不丢 |
| 自动切主 | 需外部 | 需外部 | 组内选主（单主模式） |
| 写冲突检测 | 无 | 无 | writeset 认证 |
| 延迟/吞吐 | 好 | 中 | 较差 |
| 复杂度 | 低 | 中 | 高（GTID/ROW/网络/成员数） |

### 5.2 单主 vs 多主

- **单主（默认）**：只有主节点可写，冲突少、简单；主节点故障自动选主（或手动 `set_as_primary`）
- **多主**：所有节点可写，需要 writeset 冲突检测（负认证会回滚事务）；适合写冲突极少的场景（如按分片/租户写不同数据）；`enforce_update_everywhere_checks` 默认 `false`，但开启更安全
- 多主易产生认证失败/死锁，故障诊断更复杂；选型时优先单主

### 5.3 一致性级别

- `EVENTUAL`（默认）：性能好、最终一致
- `BEFORE`/`AFTER`/`BEFORE_AND_AFTER`：读己之写/全局读一致；代价是延迟
- 只有在业务确实需要（如读己之写、切主不读旧值）时才对特定事务设高一致性级别

### 5.4 为什么默认关闭 `paxos_single_leader`

- 单主模式下所有写都经过主节点，理论上只需要一个"共识 leader"即可优化 Paxos
- 8.0.40 中该变量默认 **0（OFF）**，开启后减少多数派通信，但行为/兼容性需要评估；是否开启看版本与业务
- 注意：8.0.27 引入，属于优化开关，不是默认行为

### 5.5 分库分表的取舍

- **分片**解决单库容量/写入瓶颈，但引入跨库事务、跨分片查询、全局 ID、扩容迁移的复杂度
- **优先**：先优化 SQL/索引/读写分离/归档/缓存；确实到单机极限再分片
- **分片键**是核心设计：定错要迁移；查询模式决定分片键
- **中间件 vs SDK**：SDK 性能好但侵入；代理运维简单但多一跳、需处理连接/事务兼容

---

## 六、生产视角

### 6.1 MGR 状态与监控

```sql
SELECT * FROM performance_schema.replication_group_members;
-- MEMBER_STATE: ONLINE / RECOVERING / OFFLINE / ERROR

SELECT * FROM performance_schema.replication_group_member_stats;
-- COUNT_TRANSACTIONS_IN_QUEUE / APPLIED / CONFLICTS_DETECTED ...
```

```sql
-- 视图/通信信息
SELECT * FROM performance_schema.replication_group_communication_information\G
-- 成员动作/配置版本
SELECT * FROM performance_schema.replication_group_member_actions;
SELECT * FROM performance_schema.replication_group_configuration_version;
```

```sql
-- 主节点选举/切主
SELECT group_replication_set_as_primary('uuid');   -- 8.0.26+
-- 成员被驱逐原因看错误日志：ER_GRP_RPL_MEMBER_...
```

### 6.2 MGR 常见问题

| 问题 | 原因/处理 |
|---|---|
| 成员一直 RECOVERING | donor 不可用、复制过滤、clone 失败、网络不通；看 recovery 通道错误 |
| 成员被驱逐/分区 | 网络抖动、`member_expel_timeout`（默认 5s）太短、GC/CPU 停顿；排查日志/网络 |
| 认证失败（多主） | 两个节点并发改同一行；负认证回滚事务；改单主或调整写分布 |
| 流控触发、延迟上升 | `flow_control_certifier_threshold`/`applier_threshold` 25000；积压导致限流 |
| 成员数 > 9 | 单主建议 ≤ 9；更多节点多数派成本高、性能下降 |
| 主节点故障后短暂不可写 | 视图变更 + 选主需要时间；客户端要重试 |

### 6.3 分库分表运维

| 项 | 说明 |
|---|---|
| 分片键 | 设计前定好；避免跨分片查询/事务 |
| 全局 ID | 雪花/号段；不能依赖分片自增 |
| 跨分片事务 | 尽量单分片事务；跨分片用 TCC/Saga/XXA 并接受最终一致 |
| 跨分页 | 避免 `LIMIT offset` 深分页；用游标/覆盖索引/ES |
| 扩容 | 双写 + binlog 同步 + 校验 + 灰度 |
| 监控 | 分片数据分布（倾斜）、慢 SQL、连接数、路由失败、跨库事务比例 |
| 与高可用叠加 | 每个分片组可做主从/MGR；读走从库；写走主库 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："MGR 是什么，和主从有什么区别"

**及格**：
> MGR 是 MySQL 组复制：组内多数派确认事务，成员故障自动选主，不像主从那样依赖外部切换。

**良好**：
> 1. 基于 GCS/XCom（Paxos 变体）实现组通信与多数派；事务提交前广播并认证
> 2. 认证：事务携带 write set，与已认证事务比较，发现冲突则负认证回滚；单主模式下基本无写冲突
> 3. 单主/多主（`single_primary_mode` 默认 true）；主节点故障自动选举（`member_weight` 影响权重）
> 4. 视图变更：成员加入/离开/被驱逐产生新 view；新成员通过 recovery 通道/clone 追数据
> 5. 一致性级别 `group_replication_consistency` 默认 EVENTUAL；可选 BEFORE/AFTER/BEFORE_AND_AFTER
> 6. 要求 ROW binlog、GTID、至少 3 节点；性能比异步主从差

**优秀**：
> 补充源码：
> - `pipeline_factory.cc`：`STANDARD_GROUP_REPLICATION_PIPELINE` = `CATALOGING_HANDLER` → `CERTIFICATION_HANDLER` → `SQL_THREAD_APPLICATION_HANDLER`
> - `observer_trans.cc`：`group_replication_trans_before_commit` 里生成 `Transaction_message`，`transactions_latch->registerTicket`，流控 `do_wait`，`gcs_module->send_transaction_message`，`waitTicket` 等认证；认证失败回滚
> - `certifier.cc`：`Certifier::certify` 遍历 write_set，`get_certified_write_set_snapshot_version`，若已认证 snapshot 不是当前 `snapshot_version` 的子集 → 冲突；通过后 `get_group_next_available_gtid` + `add_item`
> - `gcs_event_handlers.cc`：`on_view_changed` 处理加入/离开/驱逐，`View_change_pipeline_action`，按成员配置启用 `conflict_detection`
> - `primary_election_invocation_handler.cc`：`request_group_primary_election` / `execute_primary_election`；`single_primary_message`
> - `recovery.cc`：`Recovery_module::start_recovery` → `recovery_thread_handle`：等 applier suspension → state transfer / clone
> - 默认值：`single_primary_mode=true`、`paxos_single_leader=0`、`member_expel_timeout=5`、`member_weight=50`、`flow_control_mode=QUOTA`、阈值 25000、`consistency=EVENTUAL`

### 7.2 追问："MGR 怎么保证不丢数据"

> 事务提交前要在组内传播并得到认证、组内多数派确认（XCom 共识）后，才继续本地提交；多数派存活时已认证事务不会丢。注意这不等同于"所有从节点都有最新数据"：应用是异步的，读一致性由 `group_replication_consistency` 控制（默认 EVENTUAL）。

### 7.3 追问："一致性级别有哪些，代价是什么"

> `EVENTUAL`（默认）、`BEFORE_ON_PRIMARY_FAILOVER`、`BEFORE`、`AFTER`、`BEFORE_AND_AFTER`。`BEFORE` 在事务开始前等前面已认证事务在成员上应用完；`AFTER` 在提交后等本事务在所有成员上应用完；两者都配则都要等。代价是延迟上升、吞吐下降，按需对关键事务设置。

### 7.4 追问："MGR 能分库分表吗"

> 不能。MGR 组内每个成员是全量副本，解决的是单组高可用与提交一致性；分片要靠分库分表中间件/代理（客户端 SDK 或代理层），按分片键把数据拆到多个库/表，每个分片组内部可以再用主从/MGR 做高可用。分片后要处理跨分片事务、跨分页、跨 JOIN、全局 ID、扩容迁移。

### 7.5 追问："分库分表怎么选分片键"

> 看查询模式：尽量让高频查询带上分片键、分布均匀、避免热点和跨分片；常用用户 ID/租户 ID/订单号等稳定业务键。分片键一旦上线很难改，要提前考虑扩容（一致性哈希/范围+预分片）和跨分片事务/分页/关联的代价。

### 7.6 追问："分库分表后跨库事务怎么办"

> 尽量让事务落在单个分片；跨分片可用 2PC/XA（强一致、性能差）、TCC/Saga（最终一致、要写补偿）、本地消息表/事务消息（最终一致、需幂等）。没有银弹，选型看一致性要求和性能预算。

---

## 八、写在最后：MySQL 子系列完结

MySQL 12 篇到这里全部完成：

| 篇 | 主题 | 一句话 |
|---|---|---|
| M1 核心 | InnoDB 的一页长什么样 | 页 = 38B 文件头 + 56B 页头 + 记录 + 目录 + 8B 尾 |
| M2 核心 | B+ 树与聚簇索引 | 聚簇叶子存整行；二级叶子存索引列 + 主键；回表 |
| M3 扩展 | change buffer 与 AHI | 写旁路 + 读旁路：一个攒修改，一个缓存哈希 |
| M4 核心 | 一条 SQL 的执行全流程 | 连接 → 解析 → prepare → optimize → 迭代器执行 → handler |
| M5 扩展 | 优化器为什么选错索引 | 统计是抽样的，成本是估算的：20 页采样、1.0/0.25 常量 |
| M6 扩展 | 索引失效十种场景 | 条件树生成不了区间（硬）vs 能生成但成本高（软） |
| M7 核心 | 三种日志各管什么 | redo 持久、undo 回滚+MVCC、binlog 复制；2PC 对齐 |
| M8 扩展 | MVCC 与 ReadView | m_ids + 水位线 + undo 链；RC/RR 差在 ReadView 生命周期 |
| M9 扩展 | 锁体系 | 5 种模式、兼容矩阵、表锁 IS/IX、行锁 S/X、隐式锁 |
| M10 核心 | next-key lock | RR 锁间隙防幻读；唯一等值退化；插入意向锁等 gap 锁 |
| M11 扩展 | 主从复制与读写分离 | dump → IO → SQL/worker；半同步等 ACK；MTS + GTID |
| M12 扩展 | MGR 与分库分表 | 多数派 + 认证 + 视图；分片靠中间件，不靠 MGR |

**MySQL 的主线一句话**：

> 页是单位，树是索引，日志是持久与回滚，MVCC 和锁是一致性，复制与 MGR 是高可用——分库分表是架构层的事。

到这里，**Java 常用中间件源码深挖** 已完成四个子系列 + 索引：

- **Redis**：12 篇 + 索引
- **Kafka**：10 篇 + 索引
- **RocketMQ**：9 篇 + 索引
- **MySQL**：12 篇（索引待补）

下一个子系列：**Elasticsearch（10 篇）**——倒排索引、写入、查询、聚合、分布式与实战。

---

*本文源码引用自 MySQL 8.0.40（tag `mysql-8.0.40`）的 `plugin/group_replication/src/plugin.cc`、`observer_trans.cc`、`pipeline_factory.cc`、`certifier.cc`、`certifier.h`、`consistency_manager.cc`、`gcs_event_handlers.cc`、`recovery.cc`、`plugin_handlers/primary_election_invocation_handler.cc`、`sql/sys_vars.cc` 等。函数名以该版本为准。*
