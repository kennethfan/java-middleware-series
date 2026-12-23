# MySQL 源码深挖 ⑩/12 · next-key lock：为什么 RR 能解决幻读

**幻读不是"读到了别人改的值"，而是"同一事务两次查，结果集里多了一行或少了一行"。MVCC 的快照读能挡住"读旧值"，但挡不住当前读时的"新插入"——于是 InnoDB 在 RR 下把行锁升级成 next-key lock：锁记录 + 锁记录前面的间隙。插入时再拿插入意向锁和间隙锁比较，冲突就等。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第十篇（核心篇）。M8 讲了 MVCC 的快照读，M9 讲了锁模式与兼容矩阵，这一篇讲 **next-key lock 如何挡住幻读**：三种精确模式、加锁规则的源码、插入意向锁、唯一键检查与死锁。
>
> **源码版本**：MySQL 8.0.40（tag `mysql-8.0.40`），涉及 `storage/innobase/include/lock0lock.h`、`lock0priv.h`、`lock0types.h`、`trx0trx.h`、`lock/lock0lock.cc`、`row/row0sel.cc`、`row/row0ins.cc`、`btr/btr0cur.cc`、`handler/ha_innodb.cc` 等。
>
> **注意**：总纲的源码锚点 `lock0lock.ic` 在 8.0.40 中主要是小工具；next-key 的精确模式在 `lock0lock.h`，加锁决策在 `row0sel.cc`，插入意向锁在 `lock0lock.cc`，本文以真实文件为准。

---

## 一、先说人话：三种精确模式

| 模式 | 值 | 含义 |
|---|---|---|
| **`LOCK_ORDINARY`** | 0 | **next-key lock** = 记录锁 + 记录前面的间隙锁（默认） |
| **`LOCK_GAP`** | 512 | **间隙锁**：只锁记录前面的间隙，不锁记录本身 |
| **`LOCK_REC_NOT_GAP`** | 1024 | **记录锁**：只锁记录，不锁间隙 |
| `LOCK_INSERT_INTENTION` | 2048 | **插入意向锁**：插入时放在间隙上的等待锁 |

**RR 下默认用 `LOCK_ORDINARY`**（next-key lock）；当查询能唯一确定一行（唯一索引等值且非删除标记）时退化成 `LOCK_REC_NOT_GAP`；等值查询向右扫描、最后一个不满足条件的记录只加 `LOCK_GAP`。

**RC 下不锁间隙**：`trx->skip_gap_locks()` 为 true，精确模式一律 `LOCK_REC_NOT_GAP`。

---

## 二、背景：幻读从哪来

- **快照读**（普通 `SELECT`）：MVCC 用 ReadView 保证同一事务读到的版本一致，新插入的行 `DB_TRX_ID >= m_low_limit_id` 不可见（M8）——**不会幻读**
- **当前读**（`SELECT ... FOR UPDATE`、`UPDATE`、`DELETE`）：读最新版本并加锁；如果只锁"存在的记录"，别的事务在**间隙里插入新行**，下一次当前读就会多出一行——**幻读**

**例子**：

```
事务 A（RR）：SELECT * FROM t WHERE id > 10 FOR UPDATE;   -- 只有 id=20
事务 B：INSERT INTO t VALUES (15);                         -- 插在间隙 (10,20)
事务 A：SELECT * FROM t WHERE id > 10 FOR UPDATE;          -- 多出 id=15 → 幻读
```

**InnoDB 的解法**：RR 下给 `id=20` 加 next-key lock，锁住 `(10, 20]` 这个范围；事务 B 插入 15 时要拿**插入意向锁**，它和间隙锁冲突 → 事务 B 等待。

---

## 三、核心数据结构：精确模式与间隙

![next-key lock 与幻读](10-next-key-lock-figs/fig1-nextkey.png)

### 3.1 三种精确模式的定义

```c
// storage/innobase/include/lock0lock.h
/** Precise modes */
/** this flag denotes an ordinary next-key lock in contrast to LOCK_GAP or
 LOCK_REC_NOT_GAP */
constexpr uint32_t LOCK_ORDINARY = 0;
/** when this bit is set, it means that the lock holds only on the gap before
  the record; for instance, an x-lock on the gap does not give permission to
  modify the record on which the bit is set; locks of this type are created
  when records are removed from the index chain of records */
constexpr uint32_t LOCK_GAP = 512;
/** this bit means that the lock is only on the index record and does NOT
   block inserts to the gap before the index record; this is used in the case
   when we retrieve a record with a unique key, and is also used in locking
   plain SELECTs (not part of UPDATE or DELETE) when the user has set the READ
   COMMITTED isolation level */
constexpr uint32_t LOCK_REC_NOT_GAP = 1024;
/** this bit is set when we place a waiting gap type record lock request in
   order to let an insert of an index record to wait until there are no
   conflicting locks by other transactions on the gap; note that this flag
   remains set when the waiting lock is granted, or if the lock is inherited to
   a neighboring record */
constexpr uint32_t LOCK_INSERT_INTENTION = 2048;
```

**`type_mode` 里这几位决定"锁到哪"**（M9 讲过布局）：

- `LOCK_ORDINARY`（0）：next-key lock
- `LOCK_GAP`（512）：只锁间隙
- `LOCK_REC_NOT_GAP`（1024）：只锁记录
- `LOCK_INSERT_INTENTION`（2048）：插入意向锁

### 3.2 隔离级别决定要不要锁间隙

```c
// storage/innobase/include/trx0trx.h（trx_t 节选）
  bool releases_gap_locks_at_prepare() const {
    return isolation_level <= READ_COMMITTED;
  }

  bool skip_gap_locks() const {
    switch (isolation_level) {
      case READ_UNCOMMITTED:
      case READ_COMMITTED:
        return (true);
      case REPEATABLE_READ:
      case SERIALIZABLE:
        return (false);
    }
    ut_d(ut_error);
    ut_o(return (false));
  }

  bool allow_semi_consistent() const { return (skip_gap_locks()); }
  /** Checks if this transaction releases locks on non matching records due to
  low isolation level.
  @return true iff in this transaction's isolation level locks on records which
  do not match the WHERE clause are released */
  bool releases_non_matching_rows() const { return skip_gap_locks(); }
```

- **RC / READ_UNCOMMITTED**：`skip_gap_locks() == true` → 不锁间隙，且半一致性读可用
- **RR / SERIALIZABLE**：`skip_gap_locks() == false` → 锁间隙（next-key）
- `allow_semi_consistent()`、`releases_non_matching_rows()` 都直接返回 `skip_gap_locks()`

### 3.3 间隙锁的兼容性（回顾 M9）

- **间隙锁之间互相兼容**（都是 `LOCK_GAP` 时不冲突）
- **间隙锁与插入意向锁冲突**：`has_to_wait` 里，普通 gap 锁不等待任何锁，但 `LOCK_INSERT_INTENTION` 需要等 gap 锁
- 记录锁（`LOCK_REC_NOT_GAP`）不等待 gap 锁；gap 锁不等待 `LOCK_REC_NOT_GAP`
- 所以"锁住间隙"才能挡住插入，而不是靠记录锁

---

## 四、关键流程：RR 下的加锁决策

### 4.1 什么时候锁间隙

```c
// row/row0sel.cc（row_search_mvcc 节选）
  if (prebuilt->table->skip_gap_locks() ||
      (trx->skip_gap_locks() && prebuilt->select_lock_type != LOCK_NONE &&
       trx->mysql_thd != nullptr && thd_is_query_block(trx->mysql_thd))) {
    /* It is a plain locking SELECT and the isolation
    level is low: do not lock gaps */
    set_also_gap_locks = false;
  }
```

- 默认 `set_also_gap_locks = true`（RR）
- RC 下的普通加锁读会把它置为 `false` → 后续的 gap 锁分支全部跳过
- 临时表/DD 表有 `table->skip_gap_locks()`，也不锁间隙

### 4.2 唯一索引等值查询：退化为记录锁

```c
// row/row0sel.cc（row_search_mvcc 节选）
  if (match_mode == ROW_SEL_EXACT && dict_index_is_unique(index) &&
      dtuple_get_n_fields(search_tuple) == dict_index_get_n_unique(index) &&
      (index->is_clustered() || !dtuple_contains_null(search_tuple))) {
    /* Note above that a UNIQUE secondary index can contain many
    rows with the same key value if one of the columns is the SQL
    null. A clustered index under MySQL can never contain null
    columns because we demand that all the columns in primary key
    are non-null. */

    unique_search = true;
    ...
```

```c
// row/row0sel.cc（row_compare_row_to_range 节选）
  if (!set_also_gap_locks || trx->skip_gap_locks() ||
      (unique_search && !rec_get_deleted_flag(rec, comp)) ||
      dict_index_is_spatial(index) ||
      (index == clust_index && mode == PAGE_CUR_GE && direction == 0 &&
       dtuple_get_n_fields_cmp(search_tuple) ==
           dict_index_get_n_unique(index) &&
       0 == cmp_dtuple_rec(search_tuple, rec, index, offsets))) {
    row_to_range_relation.gap_can_intersect_range = false;
    return (row_to_range_relation);
  }
```

**`unique_search` 的四个条件**：

1. `match_mode == ROW_SEL_EXACT`（等值精确匹配）
2. 索引是唯一索引（`dict_index_is_unique`）
3. 搜索元组的字段数 = 索引唯一键字段数（`dict_index_get_n_unique`）
4. 聚簇索引，或二级索引的搜索值不含 NULL（唯一二级索引允许 NULL 重复）

满足时：`gap_can_intersect_range = false` → 加锁类型变成 **`LOCK_REC_NOT_GAP`**（只锁记录）。

> 注意注释里的坑：**唯一二级索引如果包含 NULL，可以有多个 NULL 行**，所以带 NULL 的等值查询不能退化成记录锁。

### 4.3 等值查询向右遍历：最后不满足的记录加间隙锁

```c
// row/row0sel.cc（row_search_mvcc 的 match_mode == ROW_SEL_EXACT 分支）
  if (match_mode == ROW_SEL_EXACT) {
    /* Test if the index record matches completely to search_tuple
    in prebuilt: if not, then we return with DB_RECORD_NOT_FOUND */

    if (0 != cmp_dtuple_rec(search_tuple, rec, index, offsets)) {
      if (set_also_gap_locks && !trx->skip_gap_locks() &&
          prebuilt->select_lock_type != LOCK_NONE &&
          !dict_index_is_spatial(index)) {
        err = sel_set_rec_lock(pcur, rec, index, offsets, prebuilt->select_mode,
                               prebuilt->select_lock_type, LOCK_GAP, thr, &mtr);
        ...
      }
      ...
      err = DB_RECORD_NOT_FOUND;
      goto normal_return;
    }
```

- 等值查询沿索引扫描到第一个"不满足条件"的记录时，给它加 **`LOCK_GAP`**（锁它前面的间隙），而不是 `LOCK_ORDINARY`
- 这就是经典规则"等值查询向右遍历，最后一个值不满足条件时，next-key lock 退化为间隙锁"
- 如果这个不满足条件的记录是 supremum（页尾），gap 锁加在 supremum 上

### 4.4 正常匹配的记录：next-key lock

```c
// row/row0sel.cc（row_search_mvcc 节选）
    if (set_also_gap_locks && !trx->skip_gap_locks() &&
        prebuilt->select_lock_type != LOCK_NONE &&
        !dict_index_is_spatial(index)) {
      /* Try to place a lock on the index record */

      offsets = rec_get_offsets(rec, index, offsets, ULINT_UNDEFINED,
                                UT_LOCATION_HERE, &heap);
      err = sel_set_rec_lock(pcur, rec, index, offsets, prebuilt->select_mode,
                             prebuilt->select_lock_type, LOCK_ORDINARY, thr,
                             &mtr);
```

**正常匹配到的记录加 `LOCK_ORDINARY`（next-key）**；之后再根据 `row_compare_row_to_range` 的判定决定是否退化成 `LOCK_REC_NOT_GAP` 或 `LOCK_GAP`：

```c
// row/row0sel.cc（row_search_mvcc 节选）
  if (prebuilt->select_lock_type != LOCK_NONE) {
    auto row_to_range_relation = row_compare_row_to_range(
        set_also_gap_locks, trx, unique_search, index, clust_index, rec, comp,
        mode, direction, search_tuple, offsets, moves_up, prebuilt);

    ulint lock_type;
    if (row_to_range_relation.row_can_be_in_range) {
      if (row_to_range_relation.gap_can_intersect_range) {
        lock_type = LOCK_ORDINARY;
      } else {
        lock_type = LOCK_REC_NOT_GAP;
      }
    } else {
      if (row_to_range_relation.gap_can_intersect_range) {
        lock_type = LOCK_GAP;
      } else {
        err = DB_RECORD_NOT_FOUND;
        goto normal_return;
      }
    }
    ...
    err = sel_set_rec_lock(
        pcur, rec, index, offsets,
        use_semi_consistent ? SELECT_SKIP_LOCKED : prebuilt->select_mode,
        prebuilt->select_lock_type, lock_type, thr, &mtr);
```

**决策表**：

| `row_can_be_in_range` | `gap_can_intersect_range` | 加锁类型 |
|---|---|---|
| true | true | `LOCK_ORDINARY`（next-key） |
| true | false | `LOCK_REC_NOT_GAP`（记录锁） |
| false | true | `LOCK_GAP`（间隙锁） |
| false | false | 记录不在范围，跳过 |

**反向扫描（`ORDER BY ... DESC`）**：会在下一条记录上加 `LOCK_GAP`，防止幻读：

```c
// row/row0sel.cc（row_search_mvcc 节选）
    if (!moves_up && !page_rec_is_supremum(rec) && set_also_gap_locks &&
        !trx->skip_gap_locks() && prebuilt->select_lock_type != LOCK_NONE &&
        !dict_index_is_spatial(index)) {
      /* Try to place a gap lock on the next index record
      to prevent phantoms in ORDER BY ... DESC queries */
      const rec_t *next_rec = page_rec_get_next_const(rec);
      ...
      err = sel_set_rec_lock(pcur, next_rec, index, offsets,
                             prebuilt->select_mode, prebuilt->select_lock_type,
                             LOCK_GAP, thr, &mtr);
```

### 4.5 插入意向锁：挡住幻读的那把锁

```c
// lock/lock0lock.cc（lock_rec_insert_check_and_lock 节选）
dberr_t lock_rec_insert_check_and_lock(
    ulint flags, const rec_t *rec, buf_block_t *block, dict_index_t *index,
    que_thr_t *thr, mtr_t *mtr, bool *inherit) {
  ...
  const rec_t *next_rec = page_rec_get_next_const(rec);
  ulint heap_no = page_rec_get_heap_no(next_rec);
  {
    locksys::Shard_latch_guard guard{UT_LOCATION_HERE, block->get_page_id()};
    ...
    if (!lock_rec_has_any(lock_sys->rec_hash, block->get_page_id(), heap_no)) {
      *inherit = false;
    } else {
      *inherit = true;

      /* If another transaction has an explicit lock request which locks
      the gap, waiting or granted, on the successor, the insert has to wait.
      ...
      */
      const ulint type_mode = LOCK_X | LOCK_GAP | LOCK_INSERT_INTENTION;

      const auto conflicting =
          lock_rec_other_has_conflicting(type_mode, block, heap_no, trx);
      ...
      if (conflicting.wait_for != nullptr) {
        RecLock rec_lock(thr, index, block, heap_no, type_mode);

        trx_mutex_enter(trx);

        err = rec_lock.add_to_waitq(conflicting.wait_for);

        trx_mutex_exit(trx);
      }
    }
  } /* Shard_latch_guard */
```

**插入的流程**：

1. 插入位置在 `rec` 之后、`next_rec` 之前 → 间隙属于 `next_rec` 的"前面的间隙"
2. 如果 `next_rec` 上**没有任何锁** → 不用插意向锁（`*inherit = false`），直接插
3. 有锁 → 用 `LOCK_X | LOCK_GAP | LOCK_INSERT_INTENTION` 检查冲突（`lock_rec_other_has_conflicting`）
4. 与 `next_rec` 上的 gap 锁冲突 → **入等待队列**（`RecLock::add_to_waitq`）
5. 等待满足后插入；新记录继承后继记录的 gap 锁（`inherit`）

**关键**：插入意向锁**只和 gap 锁冲突**（以及和记录锁的 gap 部分）；它不和记录锁本身冲突（因为插入的是间隙，不是那条记录）。所以：

- 事务 A 的 next-key lock 锁了 `(10, 20]` → 事务 B 插 15 时，15 的"后继记录"是 20，20 上有 A 的 gap 锁 → B 等
- 事务 A 只锁了记录 20（`LOCK_REC_NOT_GAP`）→ 20 上只有记录锁，没有 gap 锁 → B 可以插 15

### 4.6 唯一键重复检查：S 锁 + next-key

插入唯一二级索引时，要先检查重复；这个检查也加锁：

```c
// row/row0ins.cc（row_ins_scan_sec_index_for_duplicate 节选）
    } else {
      if (skip_gap_locks) {
        /* Skip GAP lock on supremum */
        if (is_supremum) {
          continue;
        }
        /* Skip gap lock on next record. */
        if (is_next) {
          goto end_scan;
        }
        lock_type = LOCK_REC_NOT_GAP;
      } else if (is_supremum) {
        /* We use next key lock to possibly combine the locks in bitmap.
        Equivalent to LOCK_GAP. */
        lock_type = LOCK_ORDINARY;
      } else if (is_next) {
        /* Only gap lock is required on next record. */
        lock_type = LOCK_GAP;
      } else {
        /* Next key lock for all equal keys. */
        lock_type = LOCK_ORDINARY;
      }
      ...
      err = row_ins_set_rec_lock(LOCK_S, lock_type, block, rec, index, offsets,
                                 thr);
    }
```

**RR 下**：

- 相等键的记录 → `LOCK_ORDINARY`（next-key）
- 第一个不等的后继记录（`is_next`）→ `LOCK_GAP`
- supremum → `LOCK_ORDINARY`（等价于 gap 锁，可与位图合并）

**RC 下**（`skip_gap_locks`）：跳过 supremum、跳过 next 的 gap 锁，相等记录只加 `LOCK_REC_NOT_GAP`。

**为什么要加锁**：两个事务同时插入相同的唯一键，如果都不加锁，可能都检查到"没有重复"然后都插入 → 唯一性被破坏。加 S 锁让后到的事务等待。

### 4.7 经典加锁规则与源码对照

| 规则 | 源码依据 |
|---|---|
| 加锁基本单位是 next-key lock | `LOCK_ORDINARY` 是默认；`row_compare_row_to_range` 默认 `gap_can_intersect_range = true` |
| 查找过程中访问到的记录才加锁 | `row_search_mvcc` 对扫描到的记录调 `sel_set_rec_lock` |
| 唯一索引等值查询，next-key 退化为记录锁 | `unique_search` + `gap_can_intersect_range = false` → `LOCK_REC_NOT_GAP` |
| 等值查询向右遍历，最后一个不满足的值加间隙锁 | `match_mode == ROW_SEL_EXACT` 不匹配时加 `LOCK_GAP` |
| 唯一索引范围查询会访问到不满足条件的第一个值 | 范围扫描在第一个不满足条件的记录上加 `LOCK_GAP`（或 `LOCK_ORDINARY` 后跳过） |
| RC 下不加间隙锁 | `skip_gap_locks()` → `set_also_gap_locks = false` |

### 4.8 死锁：next-key lock 的代价

**经典死锁**：

```
事务 A：DELETE FROM t WHERE id = 5;   -- 拿到 id=5 的 next-key lock（(?, 5]）
事务 B：DELETE FROM t WHERE id = 6;   -- 拿到 id=6 的 next-key lock（(5, 6]）
事务 A：INSERT INTO t VALUES (6);     -- 需要 (5,6] 的插入意向锁 → 等 B
事务 B：INSERT INTO t VALUES (5);     -- 需要 (?,5] 的插入意向锁 → 等 A
```

**死锁原因**：next-key lock 覆盖的范围互相重叠 + 插入意向锁等待。`innodb_lock_wait_timeout` 或死锁检测会回滚一个事务（M9 讲过检测流程）。

**避免方式**：

- 用 RC（不加 gap 锁）
- 减少范围加锁（`=` 查询、唯一索引）
- 让事务按固定顺序访问（减少交叉等待）
- 缩短事务

---

## 五、设计取舍

### 5.1 next-key lock vs 记录锁

| | next-key（`LOCK_ORDINARY`） | 记录锁（`LOCK_REC_NOT_GAP`） |
|---|---|---|
| 防幻读 | 能（锁间隙） | 不能 |
| 并发 | 低（间隙锁互相阻塞插入） | 高 |
| 适用 | RR / SERIALIZABLE 的当前读 | RC、唯一等值查 |

**取舍**：RR 用并发换"可重复读"的语义保证；RC 用"可能不可重复读"换并发。

### 5.2 为什么 RC 不锁间隙

- RC 的语义允许"同一事务两次读结果不同" → 不需要防幻读
- 不锁间隙 → 插入不被 gap 锁阻塞 → 并发更高、死锁更少
- 代价：加锁读的结果可能随语句变化；主从复制需要 ROW 格式保证一致

### 5.3 插入意向锁为什么存在

- 如果插入不加锁，B 在 A 的 gap 锁范围内插入就不会等待 → 幻读
- 如果插入直接拿普通 X 锁，又会和 gap 锁、记录锁混在一起，无法区分"插入"和"改行"
- 插入意向锁（`LOCK_INSERT_INTENTION`）是专门的"我要在这个间隙插入"的声明，**只和 gap 锁冲突**，比普通 X 锁轻

### 5.4 唯一索引等值优化

- 唯一索引等值查询最多命中一行 → 没必要锁间隙
- 但**含 NULL 的唯一二级索引可以有多行 NULL** → 不能优化
- `unique_search` 的 4 个条件就是把这个"可以安全优化"的情况精确圈出来

### 5.5 间隙锁的代价

- gap 锁之间互相兼容（不冲突），但**和插入意向锁冲突**
- 大量间隙锁 → 插入被阻塞 → 死锁概率上升（经典删除+插入死锁）
- 所以 RC 下 `skip_gap_locks` 被大量互联网业务采用

---

## 六、生产视角

### 6.1 看锁模式

```sql
SELECT ENGINE_TRANSACTION_ID, OBJECT_NAME, INDEX_NAME, LOCK_TYPE, LOCK_MODE,
       LOCK_DATA
FROM performance_schema.data_locks
WHERE OBJECT_NAME = 't';
```

`LOCK_MODE` 的常见值：

| `LOCK_MODE` | 含义 |
|---|---|
| `S` / `X` | next-key lock（RR 默认） |
| `S,REC_NOT_GAP` / `X,REC_NOT_GAP` | 记录锁（唯一等值、RC） |
| `S,GAP` / `X,GAP` | 间隙锁 |
| `X,INSERT_INTENTION` | 插入意向锁 |

```sql
-- 谁等谁
SELECT * FROM performance_schema.data_lock_waits;
-- 最近一次死锁
SHOW ENGINE INNODB STATUS\G   -- LATEST DETECTED DEADLOCK
```

### 6.2 参数与开关

| 参数 | 默认 | 作用 |
|---|---|---|
| `transaction_isolation` | REPEATABLE-READ | 决定是否锁间隙（`skip_gap_locks`） |
| `innodb_lock_wait_timeout` | 50 | 等锁超时（M9） |
| `innodb_deadlock_detect` | ON | 死锁检测（M9） |
| `innodb_print_all_deadlocks` | OFF | 把每次死锁写入错误日志 |
| `innodb_rollback_on_timeout` | OFF | 超时回滚整个事务还是当前语句 |

> 8.0 已移除 `innodb_locks_unsafe_for_binlog`（曾用于关闭 gap lock），现在用隔离级别控制。

### 6.3 常见坑

| 坑 | 说明 |
|---|---|
| RC 下以为能防幻读 | RC 不锁间隙，当前读可能看到新插入的行 |
| 唯一索引等值也以为锁了间隙 | 非 NULL 唯一等值只加 `REC_NOT_GAP` |
| 唯一二级索引带 NULL 以为能优化 | 含 NULL 时不会退化成记录锁 |
| 范围更新/删除锁住大片间隙 | 阻塞插入、容易死锁；考虑分批/索引范围 |
| 死锁日志只看到最后一条 | 开 `innodb_print_all_deadlocks` |
| 以为 next-key 锁一定锁 supremum | supremum 上是 `LOCK_GAP` 或 `LOCK_ORDINARY`，取决于路径 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："next-key lock 是什么，怎么解决幻读"

**及格**：
> next-key lock 是记录锁 + 间隙锁，锁住记录和它前面的间隙，防止别的事务在间隙里插入，从而避免幻读。

**良好**：
> 1. 三种精确模式：`LOCK_ORDINARY`（next-key，默认）、`LOCK_GAP`（间隙锁）、`LOCK_REC_NOT_GAP`（记录锁）
> 2. RR 下默认加 next-key；唯一索引等值查询退化成记录锁；等值查询向右遍历时最后一个不满足条件的记录加间隙锁
> 3. 插入时加插入意向锁（`LOCK_X | LOCK_GAP | LOCK_INSERT_INTENTION`），它和间隙锁冲突 → 插入等待
> 4. RC 下 `skip_gap_locks()` 为 true，不锁间隙，不防幻读
> 5. 间隙锁之间互相兼容，但会阻塞插入，可能引起死锁

**优秀**：
> 补充源码：
> - `lock0lock.h`：`LOCK_ORDINARY=0`、`LOCK_GAP=512`、`LOCK_REC_NOT_GAP=1024`、`LOCK_INSERT_INTENTION=2048`
> - `trx0trx.h`：`skip_gap_locks()` 对 READ_UNCOMMITTED/READ_COMMITTED 返回 true，对 RR/SERIALIZABLE 返回 false
> - `row_search_mvcc`：`set_also_gap_locks = false` 当 `trx->skip_gap_locks()` 且是普通加锁读
> - `unique_search`：`match_mode == ROW_SEL_EXACT && dict_index_is_unique(index) && dtuple_get_n_fields(search_tuple) == dict_index_get_n_unique(index) && (index->is_clustered() || !dtuple_contains_null(search_tuple))`
> - `row_compare_row_to_range`：`unique_search && !rec_get_deleted_flag(rec, comp)` → `gap_can_intersect_range = false` → `LOCK_REC_NOT_GAP`
> - `match_mode == ROW_SEL_EXACT` 且不匹配 → `sel_set_rec_lock(..., LOCK_GAP, ...)`
> - `row_to_range_relation` 决策：`row_can_be_in_range && gap_can_intersect_range → LOCK_ORDINARY`；`row_can_be_in_range && !gap → LOCK_REC_NOT_GAP`；`!row && gap → LOCK_GAP`
> - `lock_rec_insert_check_and_lock`：`type_mode = LOCK_X | LOCK_GAP | LOCK_INSERT_INTENTION`；`lock_rec_other_has_conflicting` 冲突 → `add_to_waitq`
> - `row_ins_scan_sec_index_for_duplicate`：RR 下相等键 `LOCK_ORDINARY`、`is_next` 时 `LOCK_GAP`、supremum `LOCK_ORDINARY`；RC 下 `LOCK_REC_NOT_GAP`

### 7.2 追问："为什么唯一索引等值查询只加记录锁"

> 唯一索引等值最多命中一行，不存在"间隙里再多一行也满足条件"的情况，所以不需要锁间隙。源码里 `unique_search` 满足时 `row_compare_row_to_range` 直接返回 `gap_can_intersect_range = false` → `LOCK_REC_NOT_GAP`。但唯一二级索引含 NULL 时可能有多行 NULL，所以不满足 `!dtuple_contains_null` 时不会优化。

### 7.3 追问："间隙锁之间会冲突吗"

> 不会。`lock_compatibility_matrix` 里 S/X 与 S/X 都冲突，但 `has_to_wait` 有特殊规则：gap 锁（不带 `LOCK_INSERT_INTENTION`）不等待任何锁；记录锁不等待 gap 锁；gap 锁不等待 `LOCK_REC_NOT_GAP`。真正和 gap 锁冲突的是**插入意向锁**。所以两个事务可以同时持有同一个间隙的 gap 锁，但都无法插入。

### 7.4 追问："插入意向锁是什么，什么时候用"

> 插入时在"后继记录"上放的 `LOCK_X | LOCK_GAP | LOCK_INSERT_INTENTION`。它表示"我要在这个间隙插入"；如果后继记录上有其他事务的 gap 锁，就等待（`add_to_waitq`）。它不和记录锁本身冲突——只和 gap 锁冲突。新记录插入后还会继承后继记录的 gap 锁（`inherit`）。

### 7.5 追问："RR 和 RC 的加锁差异"

> RR（默认）：`skip_gap_locks()` 为 false，普通加锁读/更新/删除用 next-key lock，防幻读；RC：`skip_gap_locks()` 为 true，`set_also_gap_locks = false`，只加记录锁（`LOCK_REC_NOT_GAP`），不锁间隙，允许幻读但并发更高、死锁更少。RC 下还有半一致性读（`allow_semi_consistent()`）。

### 7.6 追问："next-key lock 会造成死锁吗"

> 会。经典场景：两个事务各删除一条记录拿到 next-key lock，再互相插入对方锁住的间隙，插入意向锁互相等待。解决：改 RC、缩小加锁范围（唯一索引等值）、固定访问顺序、缩短事务、开启死锁检测（默认开）。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 三种精确模式 | `LOCK_ORDINARY=0`（next-key）、`LOCK_GAP=512`、`LOCK_REC_NOT_GAP=1024` |
| 插入意向锁 | `LOCK_INSERT_INTENTION=2048`，`LOCK_X \| LOCK_GAP \| LOCK_INSERT_INTENTION` |
| RR vs RC | `skip_gap_locks()`：RR=false（锁间隙）、RC=true（不锁） |
| 唯一等值 | `unique_search` 4 条件 → `LOCK_REC_NOT_GAP`；含 NULL 不优化 |
| 等值不匹配 | `match_mode == ROW_SEL_EXACT` 且不匹配 → `LOCK_GAP` |
| 正常匹配 | `LOCK_ORDINARY`；再按 `row_to_range_relation` 决定是否退化 |
| 插入等待 | `lock_rec_insert_check_and_lock` → `lock_rec_other_has_conflicting` → `add_to_waitq` |

**一句话：MVCC 管快照读不幻读，next-key lock 管当前读不幻读；RC 不锁间隙，RR 锁间隙。**

下一篇：**M11 · 主从复制与读写分离**（扩展篇）——binlog 格式、复制线程、半同步、延迟原因。

---

*本文源码引用自 MySQL 8.0.40（tag `mysql-8.0.40`）的 `lock0lock.h`、`lock0priv.h`、`lock0types.h`、`trx0trx.h`、`lock/lock0lock.cc`、`row/row0sel.cc`、`row/row0ins.cc`、`btr/btr0cur.cc`、`handler/ha_innodb.cc`。函数名以该版本为准。*
