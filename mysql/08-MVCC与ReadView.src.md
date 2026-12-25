# MySQL 源码深挖 ⑧/12 · MVCC：ReadView 与 undo 链的可见性算法

**同一行数据，事务 A 读到 v=1，事务 B 读到 v=2，谁也没等谁——这就是 MVCC。它不靠加锁，而是靠三样东西：记录里的 DB_TRX_ID、DB_ROLL_PTR，一串 undo 旧版本，和一个 ReadView（读视图）。判断某个版本可见不可见，全看 ReadView::changes_visible() 那几行。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第八篇（扩展篇）。M7 讲了 undo 日志，这一篇讲 **MVCC 怎么用 undo 链 + ReadView 实现无锁的一致性读**，以及 **RC 与 RR 的差异根源**。
>
> **源码版本**：MySQL 8.0.40（tag mysql-8.0.40），涉及 storage/innobase/include/read0types.h、read0read.h、read/read0read.cc、include/lock0lock.h、lock/lock0lock.cc、row/row0sel.cc、row/row0vers.cc、trx/trx0trx.cc、trx/trx0purge.cc、handler/ha_innodb.cc 等。
>
> **注意**：总纲的源码锚点 read0read.ic 在 8.0.40 中不存在，实际是 read0types.h（ReadView 类定义与内联 changes_visible）+ read/read0read.cc（ReadView::prepare、MVCC 管理），本文以真实文件为准。

---

## 一、先说人话：三个问题

1. **为什么一致性读不用加锁？** 读的是"这个事务的那个快照"，旧版本从 undo 链里找出来，不阻塞写，也不用等写提交。
2. **怎么判断某个版本可不可见？** 看修改这条记录的 `DB_TRX_ID` 是否在 ReadView 的"活跃事务集合"里，以及它和两个水位线的关系。
3. **RC 和 RR 的差别到底在哪？** 不在可见性算法，而在 **ReadView 什么时候创建、什么时候关闭**。

把这三个问题串成一句话：**MVCC 把"读"变成了"按快照挑版本"**。写事务改的是最新版本，并在 undo 里留下旧版本；读事务拿到一个 ReadView（也就是"拍照时刻的活跃事务名单"），先从最新版本开始判断"这个版本我能看吗"，不能看就沿 undo 链往回找。所以同一个时刻，不同事务的 ReadView 不同，看到的数据也不同；同一个事务里两次读，ReadView 是否复用决定了"不可重复读"还是"可重复读"。

再强调两个边界：第一，**MVCC 解决的是"读不阻塞写、写不阻塞读"**，写写冲突仍由锁（记录锁/间隙锁）解决；第二，**MVCC 的"一致性"是语句级/事务级快照的一致性**，不是跨事务的全局一致性——RC 与 RR 的差别正是快照复用范围不同。把 MVCC 当成"无需锁"或"全局一致"都会把后面的结论带偏。

还要强调一个边界：**MVCC 只服务于一致性读（快照读）**。SELECT ... FOR UPDATE、SELECT ... LOCK IN SHARE MODE 以及 UPDATE/DELETE 的读取是"当前读"，读最新版本并加锁；它们不走"沿 undo 链找旧版本"的路径，而是另一套加锁/当前读逻辑（M9/M10 展开）。把这两条路径混在一起谈，是很多 MVCC 面试答偏的起点。

---

## 二、背景：隐藏列与 undo 版本链

InnoDB 聚簇索引的每条记录有两个隐藏列（M1 提过）：

- **DB_TRX_ID**（6 字节）：最后修改这条记录的事务 ID；
- **DB_ROLL_PTR**（7 字节）：指向 undo log 中"上一个版本"的指针。

更新一条记录时：

1. 把旧版本写进 **update undo**（M7）；
2. 新版本里 DB_TRX_ID = 当前事务 ID，DB_ROLL_PTR 指向旧版本；
3. 旧版本也有自己的 DB_TRX_ID + DB_ROLL_PTR → 串成一条 **undo 版本链**。

版本链的形态是：当前记录（最新事务，`trx_id = 300`）→ 旧版本（trx_id = 200）→ 更旧版本（trx_id = 100）；每个节点都带自己的 DB_TRX_ID 和 DB_ROLL_PTR，roll_ptr 就是指向下一个旧版本的指针。

**一致性读就是：从最新版本出发，沿 DB_ROLL_PTR 往回找，找到第一个"对本 ReadView 可见"的版本。**

**注意：记录本身不决定"谁能看见"，判断权在 ReadView。** 同一时刻不同事务的 ReadView 不同（m_ids、水位线不同），所以看到不同版本；同一个 ReadView 在多个读之间保持一致（RR），这就是"一致性读视图"的含义。

这条链不是"每个事务一条独立的链"，而是"每个被修改的记录，其各个历史版本通过 roll_ptr 串起来"。一条记录被多个事务连续修改，就会形成 300 → 200 → 100 的链；读事务从链头（最新）开始走，直到遇到自己可见的版本。理解这一点，就能明白为什么"长事务 + 高频更新"会放大读旧版本的成本：链越长，回溯越多；也明白为什么 undo 不能随便 purge——链上的某个旧版本可能还被某个 ReadView 需要。

---

## 三、核心数据结构：ReadView

![MVCC：ReadView 与 undo 链](08-MVCC与ReadView-figs/fig1-mvcc.png)

### 3.1 五个字段

```c
// storage/innobase/include/read0types.h（节选）
  /** The read should not see any transaction with trx id >= this
  value. In other words, this is the "high water mark". */
  trx_id_t m_low_limit_id;

  /** The read should see all trx ids which are strictly
  smaller (<) than this value.  In other words, this is the
  low water mark". */
  trx_id_t m_up_limit_id;

  /** trx id of creating transaction, set to TRX_ID_MAX for free
  views. */
  trx_id_t m_creator_trx_id;

  /** Set of RW transactions that was active when this snapshot
  was taken */
  ids_t m_ids;

  /** The view does not need to see the undo logs for transactions
  whose transaction number is strictly smaller (<) than this value:
  they can be removed in purge if not needed by other views */
  trx_id_t m_low_limit_no;
```

| 字段 | 含义 |
|---|---|
| m_ids | 创建 ReadView 时，**仍活跃的读写事务 ID 集合**（有序数组） |
| m_up_limit_id | 低水位 = m_ids 中最小的事务 ID（没有活跃事务时 = m_low_limit_id）；**< 它的事务都可见** |
| m_low_limit_id | 高水位 = 下一个事务 ID（创建视图时）；**>= 它的事务都不可见** |
| m_creator_trx_id | 创建这个视图的事务自己——**自己改的当然可见** |
| m_low_limit_no | purge 用：小于此事务号的 undo 若无人需要可回收 |

要特别注意**高水位与低水位的命名方向**：m_up_limit_id 是"低水位"（数值较小），小于它的都是已经提交的"老事务"；m_low_limit_id 是"高水位"（数值较大），大于等于它的是视图创建后新开始的事务。初学者最容易把这两个名字按字面理解反——记住"up_limit 是可见范围的上界？不，是活跃事务的下界；low_limit 是视图的上界"。

### 3.2 changes_visible：可见性算法

```c
// read0types.h
  /** Check whether the changes by id are visible. */
  [[nodiscard]] bool changes_visible(trx_id_t id,
                                     const table_name_t &name) const {
    ut_ad(id > 0);

    if (id < m_up_limit_id || id == m_creator_trx_id) {
      return (true);
    }

    check_trx_id_sanity(id, name);

    if (id >= m_low_limit_id) {
      return (false);

    } else if (m_ids.empty()) {
      return (true);
    }

    const ids_t::value_type *p = m_ids.data();

    return (!std::binary_search(p, p + m_ids.size(), id));
  }
```

**逐步翻译**：

1. **id &lt; m_up_limit_id**：比所有活跃事务都早 → 已提交，**可见**；
2. **id == m_creator_trx_id**：自己改的 → **可见**；
3. **id &gt;= m_low_limit_id**：比视图创建时的"下一个事务"还新 → **不可见**（它在我之后才开始）；
4. **m_ids 为空**：没有活跃事务 → **可见**；
5. **否则**：在活跃事务 ID 集合里二分查找——在集合里 → **不可见**；不在 → 已提交 → **可见**。

> 注意"不可见"只是对**这个 ReadView** 而言；版本可能对别人、对后来的事务可见。

changes_visible 先断言 id &gt; 0，再调用 check_trx_id_sanity 做健壮性检查，之后才进入水位线比较；这些检查保证损坏的记录头不会悄悄通过可见性判断。算法本身只有几行，但它有三个隐含前提：**m_ids 必须是创建瞬间的活跃事务快照**（否则判断会漂移）、**事务 ID 必须单调**（否则水位线的"小于/大于"没有意义）、**活跃集合必须有序**（否则二分不成立）。这三条前提由 ReadView::prepare 保证，见下一节。

### 3.3 ReadView 怎么创建

```c
// storage/innobase/read/read0read.cc（ReadView::prepare 节选）
void ReadView::prepare(trx_id_t id) {
  ut_ad(trx_sys_mutex_own());

  m_creator_trx_id = id;

  m_low_limit_no = trx_get_serialisation_min_trx_no();

  m_low_limit_id = trx_sys_get_next_trx_id_or_no();

  ut_a(m_low_limit_no <= m_low_limit_id);

  if (!trx_sys->rw_trx_ids.empty()) {
    copy_trx_ids(trx_sys->rw_trx_ids);
  } else {
    m_ids.clear();
  }

  /* The first active transaction has the smallest id. */
  m_up_limit_id = !m_ids.empty() ? m_ids.front() : m_low_limit_id;

  ut_a(m_up_limit_id <= m_low_limit_id);

  ut_d(m_view_low_limit_no = m_low_limit_no);
  m_closed = false;
}
```

**创建视图时**（持 trx_sys-&gt;mutex）：

- 从 trx_sys-&gt;rw_trx_ids 复制当前活跃事务 ID 到 m_ids（copy_trx_ids，有序）；没有活跃事务则 `m_ids.clear()`；
- m_low_limit_id 取"下一个事务号"（trx_sys_get_next_trx_id_or_no()）；
- m_up_limit_id 取活跃事务里最小的 ID（m_ids.front()），空则等于 m_low_limit_id；
- m_low_limit_no 取 trx_get_serialisation_min_trx_no()，给 purge 用；
- 视图加入 m_views 链表（purge 要扫描最老视图）；m_closed = false。

MVCC::view_open 的逻辑是：如果传进来的 view 非空，先从 m_views 移除，准备重开；否则从 m_free 取一个空视图；然后 view-&gt;prepare(trx-&gt;id) 并 UT_LIST_ADD_FIRST(m_views, view)。所有操作持 trx_sys-&gt;mutex——因为要复制 rw_trx_ids 并维护视图链表，必须在全局事务系统锁下做快照。

### 3.4 ReadView 的关闭与复用

MVCC::view_close(view, own_mutex) 有两种路径：

- own_mutex == false：只把 m_closed 置 true，返回一个带标记的指针，不真正从链表移除；
- own_mutex == true：view-&gt;close()、从 m_views 移除、加入 m_free 链表，下次可以被复用。

**关闭的视图从 m_views 移到 m_free，可以被复用**；视图本身也会被 purge 用来计算"哪些 undo 还不能删"。复用视图减少了频繁分配/释放的开销，但**复用前必须重新 prepare**——否则 m_ids 和水位线还是旧快照，判断就会错。

---

## 四、关键流程

### 4.1 一致性读的开始：拿到 ReadView

trx_assign_read_view(trx) 的逻辑：

- 只读模式（srv_read_only_mode）直接返回 nullptr；
- 否则如果 !MVCC::is_view_active(trx-&gt;read_view)，就 trx_sys-&gt;mvcc-&gt;view_open(trx-&gt;read_view, trx)；
- 返回 trx-&gt;read_view。

**什么时候调用它**？看 row_search_mvcc 的入口判断：

```c
// row/row0sel.cc（row_search_mvcc 节选）
  if (!prebuilt->sql_stat_start) {
    /* No need to set an intention lock or assign a read view */
    ...
  } else if (prebuilt->select_lock_type == LOCK_NONE) {
    /* This is a consistent read */
    /* Assign a read view for the query */

    if (!srv_read_only_mode) {
      trx_assign_read_view(trx);
    }

    prebuilt->sql_stat_start = false;
  } else {
    ...
  }
```

**关键条件**：select_lock_type == LOCK_NONE——**只有不加锁的 SELECT（快照读）才走这个分支**；SELECT ... FOR UPDATE / LOCK IN SHARE MODE 走 else（当前读 + 加锁，M9/M10 讲）。

**sql_stat_start 是"语句开始"的标志**：Server 层在语句开始时把它置为 true（`ha_innodb.cc` 的 start_stmt / 加锁分支），所以一条语句的第一次一致读会调用 trx_assign_read_view；之后 sql_stat_start 被置为 false。RR 下视图已存在就复用，RC 下视图在上一条语句结束时关闭，于是这里会**新建**。

这解释了"同一事务里第一次 SELECT 和第二次 SELECT 为什么行为不同"：不是 SELECT 本身不同，而是**sql_stat_start 与 trx-&gt;read_view 的状态不同**。第一次读会初始化视图，后续读在同一个视图上继续；如果中途语句结束触发视图关闭（RC）或事务结束触发关闭，下一次读就会拿到新视图。

### 4.2 读聚簇索引：可见性判断 + undo 链回溯

读聚簇索引时：

1. row_get_rec_trx_id(rec, index, offsets) 读当前记录的 DB_TRX_ID；
2. lock_clust_rec_cons_read_sees(rec, index, offsets, view) 调 view-&gt;changes_visible(trx_id, table-&gt;name)；
3. **可见** → 直接用当前记录；
4. **不可见** → row_sel_build_prev_vers_for_mysql → row_vers_build_for_consistent_read 回溯。

```c
// row/row0vers.cc（row_vers_build_for_consistent_read 节选）
  version = rec;

  for (;;) {
    ...
    bool purge_sees =
        trx_undo_prev_version_build(rec, mtr, version, index, *offsets, heap,
                                    &prev_version, nullptr, vrow, 0, lob_undo);
    ...
    if (prev_version == nullptr) {
      /* It was a freshly inserted version */
      *old_vers = nullptr;
      ...
      break;
    }

    *offsets = rec_get_offsets(prev_version, index, *offsets, ULINT_UNDEFINED,
                               UT_LOCATION_HERE, offset_heap);
    ...
    trx_id = row_get_rec_trx_id(prev_version, index, *offsets);

    if (view->changes_visible(trx_id, index->table->name)) {
      ...
```

**完整流程**：

1. row_get_rec_trx_id 读当前记录的 DB_TRX_ID；
2. lock_clust_rec_cons_read_sees → view-&gt;changes_visible(trx_id)；
3. **可见** → 直接用当前记录；
4. **不可见** → row_sel_build_prev_vers_for_mysql → row_vers_build_for_consistent_read；
5. 循环：trx_undo_prev_version_build 用 DB_ROLL_PTR 从 undo 里还原上一个版本；
6. 再次判断 changes_visible(prev_trx_id)；直到找到可见版本并复制出来（或到头 → old_vers = nullptr，该行在快照里不存在）。

下图把这条"取视图 → 判可见 → 沿 undo 链回溯"的路径画成端到端流程：

![一致性读的版本回溯流程](08-MVCC与ReadView-figs/fig2-consistent-read.png)

**走到 undo 链尽头仍不可见**（prev_version == nullptr）说明这条记录是"快照之后才插入的"，对当前 ReadView 来说该行压根不存在——返回 old_vers = nullptr，row_search_mvcc 会跳过这条记录。

反过来，如果找到了可见版本，row_vers_build_for_consistent_read 会把该版本复制到堆内存并返回（上面代码里的 rec_copy(buf, prev_version, &#42;offsets)），后续用这个 old_vers 作为"读到的行"。注意这里复制的是"版本记录"，不是"整页"；读取过程中仍然要拿页 latch/读 page，但**不需要等写事务提交**——这是无锁读的关键。

### 4.3 二级索引：只能"粗判"，不行就回表

```c
// lock0lock.cc
bool lock_sec_rec_cons_read_sees(
    const rec_t *rec, const dict_index_t *index, const ReadView *view) {
  ...
  trx_id_t max_trx_id = page_get_max_trx_id(page_align(rec));
  ...
  return (view->sees(max_trx_id));
}
```

- **二级索引页只记录了 PAGE_MAX_TRX_ID**（M1 的 Page Header），不是每条记录的精确 DB_TRX_ID；
- lock_sec_rec_cons_read_sees 只是用页级的 max trx id 粗判：view-&gt;sees(max_trx_id)（即 max_trx_id &lt; m_up_limit_id）；
- 粗判"不一定可见"时，**回表**到聚簇索引去判断/构建旧版本（row_sel_get_clust_rec 等，M2 的回表在 MVCC 下的用法）；
- 若走的是旧版本或二级索引记录被 delete-mark，还要校验二级索引记录与聚簇记录是否对应（row_sel_sec_rec_is_for_clust_rec）——避免"快照里不存在的行被二级索引带出来"。

**为什么二级索引不做精确的逐条 DB_TRX_ID 判断？** 因为二级索引的叶子记录是"索引列 + 主键"，没有为每一行额外存一份完整事务信息；页级 PAGE_MAX_TRX_ID 只能给出"这一页最大被哪个事务改过"的上界。这个信息足够做"一页都可见"的快速判断：如果 max_trx_id &lt; m_up_limit_id，说明这一页的修改都发生在视图创建之前且已提交，整页可见；否则就不能确认，必须回表用聚簇记录的 DB_TRX_ID 精判。用"可能多一次回表"换"二级索引不存逐行 trx_id"的空间。

### 4.4 RC 与 RR 的差别：ReadView 的生命周期

**RC（读已提交）**：每条语句结束时关闭视图，下一条语句重新创建。

在 ha_innobase::store_lock 里，如果当前不是普通锁模式、且事务没有使用中的 MySQL 表，会重新映射隔离级别；当隔离级别 &lt;= TRX_ISO_READ_COMMITTED 且视图活跃时，调用 view_close，让"每条一致性读自己设置快照"：

```c
// ha_innodb.cc（ha_innobase::store_lock 节选）
  if (lock_type != TL_IGNORE && trx->n_mysql_tables_in_use == 0) {
    trx->isolation_level =
        innobase_trx_map_isolation_level(thd_get_trx_isolation(thd));

    if (trx->isolation_level <= TRX_ISO_READ_COMMITTED &&
        MVCC::is_view_active(trx->read_view)) {
      /* At low transaction isolation levels we let
      each consistent read set its own snapshot */
      mutex_enter(&trx_sys->mutex);

      trx_sys->mvcc->view_close(trx->read_view, true);

      mutex_exit(&trx_sys->mutex);
    }
  }
```

ha_innobase::external_lock 的解锁分支也有类似逻辑：语句结束、trx-&gt;n_mysql_tables_in_use == 0 时，对 isolation_level &lt;= TRX_ISO_READ_COMMITTED 的事务关闭视图。**两处配合起来，保证 RC 下语句之间不共享旧快照**。

**RR（可重复读，默认）**：整个事务复用同一个 ReadView。

- 第一次一致性读时 trx_assign_read_view 创建视图；
- 后续一致性读：MVCC::is_view_active(trx-&gt;read_view) 为 true，直接复用；
- 事务提交/回滚时关闭（trx0trx.cc 的 view_close）；
- 因此 RR 下"同一事务里两次读同一行"结果一致；RC 下每条语句都是新快照，能看到别的事务新提交的数据。

> **注意**：默认隔离级别是 REPEATABLE READ（sys_vars.cc 中 transaction_isolation 的默认值），不是 RC。

下图把可见性判断的四个分支和 RC/RR 的 ReadView 生命周期放在一起，便于对照"算法相同、时机不同"：

![可见性判定与 ReadView 生命周期](08-MVCC与ReadView-figs/fig3-visibility-lifecycle.png)

### 4.5 purge 与 low_limit_no

purge 线程初始化时：

- new (&amp;purge_sys-&gt;view) ReadView()；
- trx_sys-&gt;mvcc-&gt;clone_oldest_view(&amp;purge_sys-&gt;view) 复制**最老的 ReadView**；
- purge_sys-&gt;view_active = true。

trx_purge_truncate_history 里用视图的 low_limit_no() 限制回收：

- 若 limit-&gt;trx_no &gt;= view-&gt;low_limit_no()，把 limit-&gt;trx_no 压到 view-&gt;low_limit_no()（并把 undo_no 置 0、undo_rseg_space 置 SPACE_UNKNOWN）；
- **purge 最多推进到这个事务号**；
- **长事务不关 ReadView → 最老视图一直在 → purge 不能回收旧版本 → undo 膨胀**（M7 的坑）。

low_limit_no 的语义是"这张视图还需要的事务号下限"：比它更小的事务产生的 undo，如果没有任何视图需要，就可以回收；但只要有视图的 low_limit_no 还停在某个值，purge 就不能越过它。所以"最老视图"是 undo 回收的瓶颈。

---

## 五、设计取舍

### 5.1 无锁读 vs 当前读

- **快照读**（普通 SELECT）：MVCC 无锁读，读写不互斥；代价是要保留 undo 旧版本 + purge；
- **当前读**（SELECT ... FOR UPDATE、LOCK IN SHARE MODE、DML）：读最新版本并加锁，保证"读到就能改"；代价是阻塞/锁等待；
- 取舍：MVCC 让读多写少的 OLTP 并发更好，但**写多/更新热点**会产生长 undo 链，读旧版本要沿链回溯。

### 5.2 RC vs RR

| | RC | RR（默认） |
|---|---|---|
| ReadView | 每条语句新建、语句末关闭 | 事务内复用一个 |
| 读一致性 | 语句内一致；语句间可能不同 | 事务内一致（可重复读） |
| 并发 | 更少看到旧版本，undo 链短 | 视图保持久，旧版本可能多 |
| 幻读 | 需要其他机制 | InnoDB 用 next-key lock 防幻读（M10） |
| 适用 | 高并发、短事务 | 需要可重复读的业务 |

**为什么 MySQL 默认选 RR**：MySQL 的默认隔离级别长期是 RR（`transaction_isolation=REPEATABLE-READ`）。历史上 statement-based binlog 要求主从执行顺序/可见性一致，RR 更稳；如今 ROW 格式下 RC 也很常见（很多互联网公司改为 RC 以降低间隙锁争用、减少 undo 链长度）。**RC 不是"更弱"，是语义不同**：允许不可重复读，换来更少锁和更短版本链。

### 5.3 二级索引的"粗判"取舍

- 二级索引页只存 PAGE_MAX_TRX_ID，省空间、判断快；
- 但页级 max 只能"粗判"：可能把可见的判成不确定 → 回表用聚簇记录精判；
- 取舍：用"多一次回表"换"二级索引不存每行 trx_id"的空间。

### 5.4 m_ids 用有序数组 + 二分

- m_ids 是**有序数组**（创建时从 rw_trx_ids 复制）；
- changes_visible 用 std::binary_search 判断活跃事务；
- 取舍：创建视图要复制/排序活跃事务列表（大事务多时成本高），但每次可见性判断 O(log n)；活跃事务越多，m_ids 越长，准备快照的成本和内存占用也越高。

### 5.5 undo 链长度

- 频繁更新的热点行 → undo 链长 → 旧版本重建走更多步；
- 长事务 + 高频更新 → 链长 + purge 不动 → 内存/IO 压力；
- 取舍：MVCC 用空间（旧版本）换无锁读，空间回收靠 purge 及时跟上。

---

## 六、生产视角

### 6.1 关键参数

| 参数 | 默认 | 作用 |
|---|---|---|
| transaction_isolation | REPEATABLE-READ | 默认隔离级别（RC 改配置/会话） |
| innodb_max_purge_lag | 0（不限） | purge 队列过长时限速 DML（大于 0 才生效） |
| innodb_max_purge_lag_delay | 0 | 限速的最大延迟（微秒） |
| innodb_undo_log_truncate | ON | undo 表空间可截断（M7） |

### 6.2 看长事务与版本链

- 查长事务：SELECT trx_id, trx_started, trx_state, trx_mysql_thread_id FROM information_schema.innodb_trx ORDER BY trx_started，trx_started 越早越危险；
- SHOW ENGINE INNODB STATUS\G 的 TRANSACTIONS 段：History list length（undo 版本链长度）、活跃事务、正在执行的长查询（trx_query）；
- **History list length** 持续增长：说明 purge 跟不上（旧版本积压）——找最老的事务；
- **SHOW ENGINE INNODB STATUS 的 TRANSACTIONS 段**能看到活跃事务、锁等待；
- `information_schema.innodb_trx` 的 trx_started 用来找"赖着不走"的事务。

### 6.3 常见坑

| 坑 | 说明 |
|---|---|
| RR 下读不到别的事务刚提交的数据 | 这是快照读的语义，不是 bug；需要当前读/换 RC |
| 以为 SELECT ... FOR UPDATE 也走 MVCC 快照读 | 它是当前读（加锁） |
| 长事务导致 undo 膨胀、purge lag | 最老 ReadView 不释放，旧版本不能回收 |
| RC 下"同一事务两次读结果不同" | 每条语句新快照，正常 |
| 高频更新的热点行变慢 | undo 链太长，重建旧版本贵 |
| 二级索引查询要多回表 | 页级 max trx id 粗判 + 聚簇索引精判的代价 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："MVCC 是什么、怎么实现的"

**及格**：
> MVCC 是多版本并发控制：通过 undo log 保存旧版本，用 ReadView 判断版本是否可见，实现读写不互斥。

**良好**：
> 1. 聚簇索引记录有 DB_TRX_ID、DB_ROLL_PTR，指向 undo 链
> 2. ReadView 有四个关键值：m_ids（活跃事务集合）、m_up_limit_id（低水位）、m_low_limit_id（高水位）、m_creator_trx_id
> 3. 可见性：事务 ID 小于低水位或等于自己 → 可见；大于等于高水位 → 不可见；否则在 m_ids 中二分，在集合里 → 不可见，不在 → 可见
> 4. 不可见就沿 undo 链找上一个版本，直到可见
> 5. 二级索引用 PAGE_MAX_TRX_ID 粗判，不确定就回表
> 6. RC 每条语句新建 ReadView；RR 整个事务复用一个

**优秀**：
> 补充源码：
> - read0types.h：ReadView::changes_visible：id &lt; m_up_limit_id &#124;&#124; id == m_creator_trx_id → true；id &gt;= m_low_limit_id → false；m_ids.empty() → true；否则 !binary_search(m_ids, id)
> - ReadView::prepare：m_low_limit_no = trx_get_serialisation_min_trx_no()；m_low_limit_id = trx_sys_get_next_trx_id_or_no()；m_ids = trx_sys-&gt;rw_trx_ids；`m_up_limit_id = m_ids.front()`（空则等于高水位）
> - MVCC::view_open：view-&gt;prepare(trx-&gt;id) 并加入 m_views
> - trx_assign_read_view：视图不活跃才 view_open，否则复用
> - row_search_mvcc：select_lock_type == LOCK_NONE 才做一致性读；调 lock_clust_rec_cons_read_sees → 不可见时 row_sel_build_prev_vers_for_mysql → row_vers_build_for_consistent_read 循环 trx_undo_prev_version_build
> - lock_sec_rec_cons_read_sees：page_get_max_trx_id + view-&gt;sees(max_trx_id)
> - RC：ha_innobase::external_lock 解锁分支、store_lock 中 isolation_level &lt;= TRX_ISO_READ_COMMITTED 时 view_close
> - purge：clone_oldest_view(&amp;purge_sys-&gt;view)，limit-&gt;trx_no 不超过 view-&gt;low_limit_no()

### 7.2 追问："RC 和 RR 的区别"

> 可见性算法完全相同，区别在 ReadView 的生命周期：RC 每条语句开始创建、语句结束关闭（ha_innobase::external_lock/store_lock 里 view_close），所以每条语句看到最新的已提交快照；RR 在事务第一次一致性读时创建，整个事务复用，所以可重复读。InnoDB 默认隔离级别是 RR。

### 7.3 追问："为什么 RR 能避免幻读"

> 快照读下，RR 事务用同一个 ReadView，后续插入的记录 DB_TRX_ID &gt;= m_low_limit_id，不可见；当前读（加锁读）下，InnoDB 用 next-key lock（记录锁 + 间隙锁）阻止其他事务在区间内插入——M10 细讲。

### 7.4 追问："为什么二级索引可见性判断要回表"

> 二级索引页只有 PAGE_MAX_TRX_ID（页级最大事务 ID），没有每行的 DB_TRX_ID，无法精确定位某条二级记录是哪个事务改的；lock_sec_rec_cons_read_sees 只用它粗判，不确定就回表到聚簇索引，用聚簇记录的 DB_TRX_ID + undo 链精确判断（row_sel_get_clust_rec）。

### 7.5 追问："为什么 MySQL 默认是 RR，不是 RC"

> 历史与兼容性：MySQL 长期默认 RR，statement-based binlog 下对主从一致性更友好；InnoDB 也针对 RR 的幻读实现了 next-key lock。Oracle/PostgreSQL 默认 RC（PostgreSQL 的 RR 叫 REPEATABLE READ，其实是快照隔离）。互联网业务把它改成 RC 通常是为了减少 gap lock 争用、缩短 undo 链；但要注意 RC 下同一事务多次读可能看到新提交的数据。

### 7.6 追问："长事务为什么会导致 undo 膨胀"

> 长事务的 ReadView 一直在 m_views 里，low_limit_no 不能推进，purge 就不能删掉它可能需要的旧版本；update undo 不断堆积，History list length 增长。解决办法是监控长事务、拆分事务、避免在事务里做耗时操作。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 记录隐藏列 | DB_TRX_ID（6B）+ DB_ROLL_PTR（7B） |
| ReadView 四值 | m_ids、m_up_limit_id、m_low_limit_id、m_creator_trx_id（+ m_low_limit_no 给 purge） |
| 可见性 | 小于低水位或自己 → 可见；>= 高水位 → 不可见；否则二分 m_ids |
| 不可见时 | trx_undo_prev_version_build 沿 undo 链回溯，直到 changes_visible |
| RC vs RR | ReadView 每语句 vs 每事务；默认 RR |
| 二级索引 | PAGE_MAX_TRX_ID 粗判 → 回表精判 |
| purge | clone_oldest_view；low_limit_no 卡住回收；长事务 → undo 膨胀 |

下一篇：**M9 · 锁体系：共享锁、排他锁与意向锁**——lock0lock.ic，锁模式、锁粒度、加锁时机。

---

*本文源码引用自 MySQL 8.0.40（tag mysql-8.0.40）的 read0types.h、read0read.h、`read/read0read.cc`、lock/lock0lock.cc、row/row0sel.cc、row/row0vers.cc、trx/trx0trx.cc、trx/trx0purge.cc、handler/ha_innodb.cc。函数名以该版本为准。*
