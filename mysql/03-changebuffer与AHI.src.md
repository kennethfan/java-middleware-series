# MySQL 源码深挖 ③/12 · change buffer 与自适应哈希索引

**InnoDB 有两个"旁路"：写二级索引时，如果目标页不在 Buffer Pool，不急着把页读进来，而是先把修改记到 change buffer（写旁路）；高频查询时，不再从根到叶地比较，而是用一层哈希直接定位记录（读旁路，AHI）。一个省随机 IO，一个省树搜索——但它们都有明确的适用边界。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第三篇（扩展篇）。M1 讲页、M2 讲 B+ 树，这一篇讲**两个性能旁路**：change buffer（二级索引写优化）与 AHI（自适应哈希索引）。
>
> **源码版本**：MySQL 8.0.40（tag mysql-8.0.40），涉及 storage/innobase/include/ibuf0ibuf.h、ibuf0ibuf.ic、ibuf0ibuf.cc、btr0cur.cc、btr0sea.h、btr0sea.cc、btr0types.h、handler/ha_innodb.cc 等。

---

## 一、先说人话：两个"旁路"

| | change buffer | AHI（自适应哈希索引） |
|---|---|---|
| 类型 | **写优化** | **读优化** |
| 问题 | 二级索引写入是随机的，目标页不在内存时要读页 | 每次查询都要从根页逐层比较到叶子 |
| 做法 | 修改先存进一棵 ibuf B-tree，等页读入时再 merge | 为高频访问的页建哈希表：索引键前缀 → 记录 |
| 位置 | 系统表空间（space 0）的 B-tree + ibuf bitmap | Buffer Pool 内的哈希分区 |
| 默认 | `innodb_change_buffering=all` | innodb_adaptive_hash_index=ON |

**一句话**：change buffer 把"写一个不在内存的页"变成"写一条缓冲记录"；AHI 把"查 B+ 树"变成"查哈希"。

这句话背后有两个不同的交换：change buffer 是用**延迟应用**换掉一次随机读，代价是将来读页时要 merge、且缓冲本身占内存；AHI 是用**内存哈希**换掉树下降与页内多次比较，代价是哈希表内存与写路径上的维护。它们都不改变数据最终落在 B+ 树页里的事实——change buffer 记录的是"待应用的页修改"，AHI 缓存的是"已经存在的记录指针"，不是另一份索引数据。

补充一句结构：**AHI 的统计信息挂在索引上（index-&gt;search_info）**，而哈希表本身是全局的、按 btr_ahi_parts 分成 8 个分区（每分区一把 latch）；哈希项建在**页**上（block-&gt;ahi），记录该页哪些前缀被哈希、哈希表指针等。因此同一个索引的 AHI 不是一份全局索引，而是"每个入池的页各自有一份哈希缓存"，页被换出，哈希项也随之消失。

---

## 二、背景：为什么二级索引写入需要 buffer

- **聚簇索引插入**：主键有序 → 新记录总在最右叶子，页大概率在内存（或至少是顺序读）；
- **二级索引插入**：索引列顺序和插入顺序无关 → 目标叶子页可能不在 Buffer Pool，需要**随机读**一个页；
- **唯一二级索引**：插入前必须确认唯一性 → 必须读页检查，**不能缓冲**；
- **非唯一二级索引**：可以先记到 change buffer，等页真正被读入时再 merge。

源码注释把这套动机说得很清楚：当要往一个**非唯一二级索引**的叶子页插入记录、而该页不在 Buffer Pool 时，先把记录插入 change buffer 的 B-tree（按 `(space_id, page_no)` 索引）；等该页最终被读入 Buffer Pool，再到 change buffer 里查这个页的修改并在读完成后应用，这一步叫 **insert buffer merge**。

**注意**：8.0 里 change buffer 不只 buffer insert，还 buffer **delete-mark 和 purge**（delete）。这是 5.5 之后的变化。它的意义在于：删除标记和 purge 同样可能落到不在内存的二级索引页，能缓冲就能把随机读延后。

所以它的收益前提是：**目标页确实不在 Buffer Pool，且是非唯一二级索引**（修改可以延后应用）。如果页本来就在内存里，直接改页即可，绕道 change buffer 反而多了一层写入/后续 merge。这也是为什么 change buffer 对"小表、热数据全在内存"的负载收益有限：页几乎总在池里，旁路根本不会被触发。

另外要区分两个概念：**change buffer 优化的是一次写路径的随机读**，它不减少 redo log 写入，也不替代日志持久性；被缓冲的修改仍要通过 redo 保证崩溃后可恢复。merge 只是把"内存里的修改"搬到页上，不是"把修改变成日志"。

---

## 三、核心数据结构

![change buffer 与 AHI](03-changebuffer与AHI-figs/fig1-ibuf-ahi.png)

### 3.1 操作类型与配置

```c
// storage/innobase/include/ibuf0ibuf.h
/* Possible operations buffered in the insert/whatever buffer.
See ibuf_insert(). DO NOT CHANGE THE VALUES OF THESE, THEY ARE STORED ON DISK. */
typedef enum {
  IBUF_OP_INSERT = 0,
  IBUF_OP_DELETE_MARK = 1,
  IBUF_OP_DELETE = 2,
  /* Number of different operation types. */
  IBUF_OP_COUNT = 3
} ibuf_op_t;
```

> 枚举值**存到磁盘**里（不能改）——change buffer 本身是持久化的 B-tree，所以枚举编码属于磁盘格式的一部分。

ibuf_use_t 把操作组合成可配置的开关：IBUF_USE_NONE（不缓冲）、IBUF_USE_INSERT（insert）、IBUF_USE_DELETE_MARK（delete）、IBUF_USE_INSERT_DELETE_MARK（insert+delete）、IBUF_USE_DELETE（delete+purge）、IBUF_USE_ALL（insert+delete+purge）。配置项 innodb_change_buffering 的六个取值 none / inserts / deletes / changes / purges / all 就是映射到这些组合上，默认 **all**。

ibuf0ibuf.h 里的常量 `CHANGE_BUFFER_DEFAULT_SIZE = 25` 表示默认上限是 Buffer Pool 的 25%；innodb_change_buffer_max_size 可调，范围 0–50。注意"上限 50"是配置范围，不是推荐值：调大能攒更多随机写，但压缩了热页可用的 Buffer Pool，且 merge 时的读放大更集中。这个比例是"缓冲的修改占页数比例"而不是"永久占用内存的硬上限"，实际使用量随写入负载浮动，超出阈值就触发收缩。

### 3.2 ibuf B-tree 与 bitmap

- change buffer 是**系统表空间（space 0）里的一棵 B-tree**（ibuf-&gt;index，类型 DICT_IBUF），创建时名为 innodb_change_buffer。它有自己的 space 和页，和用户表的索引树平级但不属于某张业务表；
- 默认上限 = **Buffer Pool 的 25%**（CHANGE_BUFFER_DEFAULT_SIZE）；实际大小按页数换算后与 max_size 比较；可配 innodb_change_buffer_max_size，范围 0–50；
- **ibuf bitmap**：每页 2 bit，记录"这页大概还有多少空闲空间"。每 bit 组合表示一个空闲档位，计算时用 page_size / IBUF_PAGE_SIZE_PER_FREE_SPACE 换算，IBUF_PAGE_SIZE_PER_FREE_SPACE = 32，也就是每个档位代表页大小的 1/32 空闲；merge 时先看这张"余量地图"，确保要合并的记录放得下；
- **2 bit 能表示 0..3 四档**：bits=3 按 4 档算，即至少 1/8 页空闲；0 表示基本没空间。这样 merge 前不用逐页深查，先靠 bitmap 选页；merge 后 bitmap 也要随之更新。

为什么需要 bitmap？change buffer 里攒着很多页的修改，merge 时要决定"先合并哪些页、哪些页还能放"。如果每次都读页确认空间，就失去了批量合并的意义；bitmap 是每页空间的一条粗略但便宜的"目录"。

### 3.3 AHI 的元数据

```c
// storage/innobase/include/btr0sea.h
struct btr_search_t {
  /** Number of blocks in this index tree that have search index built ... */
  std::atomic<size_t> ref_count;
  /** when this exceeds BTR_SEARCH_HASH_ANALYSIS, the hash analysis starts; this
  is reset if no success noticed. */
  std::atomic<uint64_t> hash_analysis;
  /** true if the last search would have succeeded, or did succeed, using the
  hash index ... */
  bool last_hash_succ;
  /** number of consecutive searches which would have succeeded, or did succeed,
  using the hash index; the range is 0 .. BTR_SEARCH_BUILD_LIMIT + 5. */
  std::atomic<uint64_t> n_hash_potential;
  std::atomic<btr_search_prefix_info_t> prefix_info;
  ...
};
```

- 每个索引一份 btr_search_t（index-&gt;search_info），它记录"这个索引值不值得建哈希"的判断状态，而不是哈希数据本身；
- **hash_analysis**：累计到 17 之后开始"哈希分析"；如果一直没有成功，会重置（注释中的 reset if no success noticed）；
- **n_hash_potential**：连续"用哈希可能成功"的次数，达到 **100** 才考虑建哈希；范围上限 BTR_SEARCH_BUILD_LIMIT + 5；
- **last_hash_succ**：上一次查找是否（或本来会）通过哈希成功，是自适应调参的反馈信号；
- **prefix_info**（btr_search_prefix_info_t）记录哈希前缀的 n_fields、n_bytes：AHI 的哈希键是"索引前缀"而不是整行。这也是 AHI 只对"能命中前缀的等值查询"有效的原因；
- ref_count 表示该索引当前有多少个页建了 search index，用于维护/清理时的计数。

常量：BTR_SEARCH_HASH_ANALYSIS = 17（17 轮后开始分析）、BTR_SEARCH_BUILD_LIMIT = 100（连续 100 次"可能命中"才考虑建哈希）、BTR_SEARCH_PAGE_BUILD_LIMIT = 16（页级门槛的分母）、全局开关 btr_search_enabled 默认 true、btr_ahi_parts = 8。

---

## 四、关键流程

### 4.1 写路径：什么时候能走 change buffer

先看 end-to-end 的写路径：写入二级索引前，btr_cur_search_to_nth_level 会根据操作类型决定"取页时要不要容忍页不在内存"。如果目标叶子页不在 Buffer Pool，就进入 change buffer 判断；判断通过则把修改写进 ibuf B-tree，否则退回正常读页路径。

![二级索引写入的 change buffer 旁路流程](03-changebuffer与AHI-figs/fig2-write-path.png)

```c
// ibuf0ibuf.ic
static inline bool ibuf_should_try(
    dict_index_t *index, ulint ignore_sec_unique) {
  return (innodb_change_buffering != IBUF_USE_NONE && ibuf->max_size != 0 &&
          index->space != dict_sys_t::s_dict_space_id &&
          !index->is_clustered() && !dict_index_is_spatial(index) &&
          !dict_index_has_desc(index) &&
          index->table->quiesce == QUIESCE_NONE &&
          (ignore_sec_unique || !dict_index_is_unique(index)) &&
          srv_force_recovery < SRV_FORCE_NO_IBUF_MERGE);
}
```

会缓冲的条件（**全部满足**）：

- innodb_change_buffering != none，且 change buffer 容量 > 0（ibuf-&gt;max_size != 0）；
- **不是聚簇索引**（!is_clustered()）、不是空间索引、**没有降序索引**（!has_desc）；另外不能是数据字典所在空间（index-&gt;space != s_dict_space_id）；
- 索引所在表不在 quiesce 状态（table-&gt;quiesce == QUIESCE_NONE）；
- **非唯一二级索引**（除非是 delete/purge 这类 ignore_sec_unique=true 的操作）；
- srv_force_recovery &lt; SRV_FORCE_NO_IBUF_MERGE（恢复级别 4 以上禁用，避免恢复过程中再引入未 merge 的修改）。

写路径上的取页逻辑也有一个关键细节：btr_cur_search_to_nth_level 用 Page_fetch::IF_IN_POOL（对于 insert）或 IF_IN_POOL_OR_WATCH（对于 delete）去试——**不触发读盘**；只有页已在 Buffer Pool 才直接改。若不在，则进入 ibuf_insert 把操作记下来。删除路径的 IF_IN_POOL_OR_WATCH 是为了在页不在池时仍能观察/处理，但总原则不变：能不读盘就不读盘。

**为什么唯一二级索引不能 buffer？** 唯一性检查必须在插入前确认"没有重复键"——这要求读到目标页上的记录；change buffer 只是"先记下来、以后再应用"，无法在此刻给出唯一性结论。所以插入路径对唯一二级索引直接读页校验，只有 delete-mark / purge 这类不需要唯一性检查的操作允许缓冲（ignore_sec_unique=true）。

### 4.2 merge：页被读入时应用，以及容量阈值

change buffer 不可能无限增长，也不可能永远不合并。它的出口有三个：

1. **页读入 Buffer Pool 时**：ibuf_merge_or_delete_for_page 在页读入后应用该页的缓冲操作，并从 ibuf 中删除对应条目；
2. **后台收缩**：ibuf_contract 挑页合并，`IBUF_MERGE_AREA = 8` 表示一次最多读入 8 个页来合并，避免一次 merge 占用过多 IO；
3. **崩溃恢复**：把 change buffer 中尚未应用的修改合并回页（这些修改本身也受 redo 保护）。

```c
// ibuf0ibuf.cc
/** If the combined size of the ibuf trees exceeds ibuf->max_size by
this many pages, we start to contract it in connection to inserts,
using non-synchronous contract */
const ulint IBUF_CONTRACT_ON_INSERT_NON_SYNC = 0;
/** ... synchronous contract */
const ulint IBUF_CONTRACT_ON_INSERT_SYNC = 5;
/** ... synchronous contract, but do not insert */
const ulint IBUF_CONTRACT_DO_NOT_INSERT = 10;
```

```c
// ibuf0ibuf.cc（ibuf_insert 节选）
  if (ibuf->size >= ibuf->max_size + IBUF_CONTRACT_DO_NOT_INSERT) {
    /* Insert buffer is now too big, contract it but do not try to insert */
    ibuf_contract(true);
    return (DB_STRONG_FAIL);
  }
```

容量判断的顺序是：

- 超 max_size + 0：**非同步收缩**，插入照常；
- 超 max_size + 5：**同步收缩**（插入路径上等 merge 完成一部分）；
- 超 max_size + 10：同步收缩，且**本次不再插入**（DB_STRONG_FAIL），把压力交还给调用方——这通常表现为写变慢，而不是数据丢失。

**持久化**：change buffer 的条目本身是 redo/undo 的一部分（redo 保证崩溃恢复后可以重放/重做 merge，M7 讲日志）。**change buffer 不是日志**：它是一棵真实存在的 B-tree，里面存的是"待应用的页修改记录"（space_id、page_no、操作类型、索引记录），属于**数据修改的暂存**；redo/undo 是日志，负责持久性与回滚（M7 讲）。两者都会在崩溃恢复中被处理，但一个存"要应用到页上的操作"，一个存"物理/逻辑的变更记录"。

把 merge 的时机放在一起看，会发现 change buffer 的成本不是"消失"而是"被推迟"：写路径省下的随机读，会在页真正被访问时以 merge 的形式补回来；如果一直不被访问，后台收缩也会按 bitmap 选页把它清掉，避免缓冲无限膨胀。因此它的收益取决于"写多、读少、且随机 IO 贵"这个组合；对读多写少的表，被缓冲的修改很快就要 merge，旁路只剩额外的一棵 B-tree 维护成本。另一个容易忽视的边界是：change buffer 位于系统表空间（space 0），所以它的写入也受系统表空间 IO 与容量影响，并不是"免费的内存缓存"。

### 4.3 AHI：从查树到查哈希

```c
// btr0sea.cc（btr_search_guess_on_hash 节选）
bool btr_search_guess_on_hash(const dtuple_t *tuple, ulint mode,
                              ulint latch_mode, btr_cur_t *cursor,
                              ulint has_search_latch, mtr_t *mtr) {
  if (!btr_search_enabled) {
    return false;
  }
  ...
  const auto hash_value =
      dtuple_hash(tuple, prefix_info.n_fields, prefix_info.n_bytes,
                  btr_hash_seed_for_record(index));
  ...
  rec = (rec_t *)ha_search_and_get_data(btr_get_search_table(index), hash_value);
  ...
  buf_block_t *block = buf_block_from_ahi(rec);
  ...
  btr_cur_position(index, (rec_t *)rec, block, cursor);
  /* Check the validity of the guess within the page */
  ...
}
```

**命中过程**：

1. 计算哈希：dtuple_hash(tuple, n_fields, n_bytes, seed)（元组的前缀字段，n_fields/n_bytes 来自 prefix_info）；
2. ha_search_and_get_data 在 AHI 哈希表里查 → 得到**记录指针**；
3. 从记录反推所在页 buf_block_from_ahi(rec)；
4. btr_cur_position 定位游标；
5. **btr_search_check_guess 校验**（哈希只是"猜测"，必须回到页内比较确认；校验失败就回退到正常 B+ 树查找）。

哈希是**按页**建、按索引统计共用的：一个索引有 btr_search_t（n_hash_potential、hash_analysis 等），但每一页的哈希项挂在 block-&gt;ahi 上；页不在 Buffer Pool 了，对应哈希项也就没了。所以 AHI 不是一个"全局二级索引"，而是 Buffer Pool 内、按页组织的热查询缓存。

**AHI 不省锁，只省比较**：btr_search_guess_on_hash 里先拿 AHI 的 S-latch，再用 buf_page_get_known_nowait 拿页的 latch；哈希定位后仍要 btr_search_check_guess 在页内验证。它省掉的是从根页到叶子逐层二分/比较的 CPU，不是并发控制本身。

### 4.4 什么时候建哈希、什么时候失效

![AHI 的建立、命中与失效状态](03-changebuffer与AHI-figs/fig3-ahi-lifecycle.png)

建索引的判断在 btr_search_update_block_hash_info 里：

- n_hash_potential &gt;= BTR_SEARCH_BUILD_LIMIT（100），说明连续多次查询"用哈希可能成功"；
- 页上 n_hash_helps &gt; page_get_n_recs(block-&gt;frame) / BTR_SEARCH_PAGE_BUILD_LIMIT（记录数 / 16），说明该页的查询收益足够覆盖建哈希的成本；
- 两个条件满足后，调用 btr_search_build_page_hash_index(cursor-&gt;index, block, false) 对该页记录建哈希。

**AHI 的维护**：页被修改（插入/删除/分裂/重组）时，对应哈希项要被删掉/重建——所以 AHI 是"读多写少"查询的加速器，写多时维护成本会反噬。另外，如果一个索引长期没有命中，hash_analysis 会重置，避免持续为无收益的索引做统计；last_hash_succ 与 n_hash_potential 也用于这种自适应收敛。

---

## 五、设计取舍

### 5.1 change buffer 的收益与代价

| 收益 | 代价 |
|---|---|
| 二级索引随机写 → 顺序写 change buffer，少一次随机读 | 读该页时要 merge（读放大）；后台 merge 消耗 IO/CPU |
| 大写入吞吐提升明显 | 占 Buffer Pool（默认 25%）；innodb_change_buffer_max_size 0–50 |
| 崩溃后仍可恢复（持久化 + redo） | 只对**非唯一二级索引**有效；**唯一二级索引写入必须读页校验** |
| 支持 insert/delete-mark/purge | 恢复时间可能变长；innodb_force_recovery&gt;=4 禁用 |

### 5.2 AHI 的收益与代价

| 收益 | 代价 |
|---|---|
| 等值查询直接定位记录，省掉树下降与多次比较 | 占内存（哈希表）；写路径要维护（删/重建） |
| 热点小表、点查多时收益大 | 范围扫描、全表扫描无益 |
| 默认开启，无需业务改 SQL | 高并发下哈希分区 latch 竞争；`innodb_adaptive_hash_index_parts=8` 只读 |
| 命中率可观察（hash searches/s） | 哈希只是猜测，命中后还要页内校验 |

### 5.3 什么时候收益大

- **change buffer**：写多读少、**非唯一二级索引多**、随机 IO 慢（HDD/云盘）；页很大、写入分散；
- **AHI**：OLTP 点查（主键/唯一键等值查）为主、热数据能放进内存、并发冲突不严重；
- **两者都不适合**：唯一二级索引写入居多的负载（change buffer 帮不上）；纯范围扫描/分析型负载（AHI 帮不上）。

**change buffer 也不是越大越好**：默认占 Buffer Pool 的 25%，上限 50%（innodb_change_buffer_max_size）。调大能把随机写进一步"攒起来"，但页读入时的 merge 会更集中、Buffer Pool 可用于热页的空间更少。一个直观的权衡是：如果 Buffer Pool 本身已经被热数据填满，扩大 change buffer 实际上是在用热页命中率换写缓冲空间。

---

## 六、生产视角

### 6.1 看监控

SHOW ENGINE INNODB STATUS\G 的 INSERT BUFFER AND ADAPTIVE HASH INDEX 段落里，可以重点看这些字段：

- **Ibuf**：size（当前条目/页数占用）、free list len、segments、merges（累计合并次数）——size 接近 max_size 时，说明 change buffer 经常被打满，merge 压力在上升；merges 增长快说明写缓冲正在被频繁消费；
- **Hash table size / node heap**：AHI 哈希表与节点堆的内存占用；节点堆大意味着哈希项多，要留意内存；
- **Hash searches/s / Non-hash searches/s**：哈希命中与未命中（回退树查找）的速率，用来判断 AHI 是否真的有效。

配置项也一并确认：

- innodb_change_buffering：默认 all；业务若明确不做缓冲可设 none；
- innodb_change_buffer_max_size：默认 25，范围 0–50；
- innodb_adaptive_hash_index：默认 ON，可动态关；
- innodb_adaptive_hash_index_parts：默认 8，**只读**，启动参数。

### 6.2 调优建议

| 场景 | 建议 |
|---|---|
| 写多、非唯一二级索引多、磁盘随机 IO 慢 | 保持/加大 innodb_change_buffer_max_size（0–50，默认 25） |
| SSD/内存充足、随机 IO 不再是瓶颈 | 可减小 change buffer 或设 innodb_change_buffering=none（减少 merge 开销） |
| 有大量唯一二级索引写入 | change buffer 收益有限（必须读页校验唯一性） |
| OLTP 点查为主、AHI 命中率高 | 保持 innodb_adaptive_hash_index=ON |
| 高并发、`Hash searches/s` 低或 latch 竞争明显 | 关闭 AHI 评估（动态可关）；观察 Hash searches/s 与 Non-hash searches/s 的比例 |
| 大范围扫描、分析型查询为主 | AHI 无益，可关 |

### 6.3 常见坑

| 坑 | 说明 |
|---|---|
| 以为唯一索引写入也能 buffer | 不能：唯一性检查必须读页（ibuf_should_try 要求非唯一） |
| 以为 change buffer 越大越好 | 占 Buffer Pool；merge 有读放大；默认 25%，上限 50% |
| 以为 AHI 是"哈希索引"可以替代 B+ 树 | 它只是 B+ 树查找的**缓存**，不改变索引结构、不支持范围查询 |
| 改了 innodb_adaptive_hash_index_parts 不生效 | 该参数是**只读**的（PLUGIN_VAR_READONLY） |
| 崩溃恢复变慢 | change buffer 需要 merge 回页（持久化在系统表空间） |
| 把 change buffer 当 redo log | 一个是待应用的页修改暂存，一个是持久化日志；作用、生命周期都不同 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："change buffer 是什么"

**及格**：
> 二级索引写入时，如果目标页不在 Buffer Pool，先把修改记到 change buffer，等页读入时再合并，减少随机 IO。

**良好**：
> 1. change buffer 是系统表空间里的一棵 B-tree（DICT_IBUF），默认上限是 Buffer Pool 的 25%
> 2. 只用于**非聚簇、非唯一**的二级索引（唯一索引必须读页校验唯一性）
> 3. merge 时机：页读入 Buffer Pool、后台收缩、崩溃恢复
> 4. 默认 innodb_change_buffering=all，支持 insert / delete-mark / purge
> 5. 它减少随机读，但增加 merge 读放大与 Buffer Pool 占用

**优秀**：
> 补充源码：
> - ibuf_should_try 条件：innodb_change_buffering != NONE、ibuf-&gt;max_size != 0、!is_clustered()、!spatial、!has_desc、quiesce == NONE、ignore_sec_unique &#124;&#124; !is_unique、srv_force_recovery &lt; SRV_FORCE_NO_IBUF_MERGE
> - 写路径先用 Page_fetch::IF_IN_POOL（不读盘）；不在内存才 ibuf_insert
> - 容量阈值：`IBUF_CONTRACT_ON_INSERT_NON_SYNC=0`、SYNC=5、DO_NOT_INSERT=10（超 max_size+10 直接 DB_STRONG_FAIL）
> - ibuf bitmap：每页 2 bit、IBUF_PAGE_SIZE_PER_FREE_SPACE=32，保证 merge 时页内有空间
> - merge：ibuf_merge_or_delete_for_page（页读入时）、ibuf_contract（后台）、IBUF_MERGE_AREA=8

### 7.2 面试怎么答："AHI 是什么、什么时候触发"

**及格**：
> 自适应哈希索引：InnoDB 对频繁访问的索引页在内存里建哈希，加快等值查询。

**良好**：
> 1. 每个索引一个 btr_search_t，记录 hash_analysis、n_hash_potential、前缀字段
> 2. hash_analysis &gt; 17 开始分析；n_hash_potential &gt;= 100 且页命中次数够多才建哈希
> 3. 命中流程：算哈希 → 哈希表取记录 → 定位页 → 回页校验
> 4. 默认开启（innodb_adaptive_hash_index=ON），分区数默认 8（只读）
> 5. 范围扫描没用；高并发时可关闭

**优秀**：
> 补充源码：
> - BTR_SEARCH_HASH_ANALYSIS=17、BTR_SEARCH_BUILD_LIMIT=100、BTR_SEARCH_PAGE_BUILD_LIMIT=16
> - btr_search_guess_on_hash：dtuple_hash(tuple, prefix_info.n_fields, prefix_info.n_bytes, btr_hash_seed_for_record(index)) → ha_search_and_get_data → buf_block_from_ahi → btr_cur_position → btr_search_check_guess
> - 触发建索引：n_hash_potential &gt;= 100 &amp;&amp; n_hash_helps &gt; page_get_n_recs/16
> - btr_ahi_parts = 8（MYSQL_SYSVAR_ULONG(adaptive_hash_index_parts, ..., PLUGIN_VAR_READONLY, ..., 8, 1, 512)）
> - 页被修改/分裂时，对应哈希项要删除/重建（btr_search_update_hash_on_move 等）

### 7.3 追问："change buffer 和 redo log 有什么区别"

> change buffer 是**数据页修改的延迟暂存**：目标二级索引页不在 Buffer Pool 时，把"插入/删除标记/清理"记到系统表空间的 ibuf B-tree，等页读入再 merge。redo log 是**日志**：所有页修改（包括 change buffer 自身的修改）都要先写 redo，保证崩溃后能恢复。change buffer 减少随机 IO、提升写吞吐；redo log 保证持久性——它们解决的是不同问题。

### 7.4 追问："两个都关掉会怎样"

> 关 change buffer：二级索引随机写直接读页，随机 IO 增加、写入吞吐下降；但 merge 开销消失。
> 关 AHI：每次查询都走 B+ 树，点查 CPU 略增；但省内存、省写维护。
> 一般来说：**磁盘随机 IO 是瓶颈**时保留 change buffer；**OLTP 点查多**时保留 AHI；**纯分析/范围扫描**或 AHI 争用严重时关 AHI。

---

## 八、写在最后

| 项 | 值 |
|---|---|
| change buffer 上限 | Buffer Pool 的 **25%**（CHANGE_BUFFER_DEFAULT_SIZE=25），可配 0–50 |
| change buffer 支持的操作 | insert / delete-mark / purge（IBUF_OP_INSERT=0、DELETE_MARK=1、DELETE=2） |
| change buffer 对象 | 系统表空间（space 0）里的 B-tree，类型 DICT_IBUF |
| change buffer 容量阈值 | 超 max+0 非同步收缩、+5 同步收缩、+10 拒绝插入 |
| ibuf bitmap | 每页 2 bit；IBUF_PAGE_SIZE_PER_FREE_SPACE=32 |
| AHI 触发 | hash_analysis &gt; 17 开始分析；n_hash_potential &gt;= 100 建哈希 |
| AHI 分区 | btr_ahi_parts=8（只读，1–512） |
| 默认配置 | innodb_change_buffering=all、innodb_adaptive_hash_index=ON |

下一篇：**M4 · 一条 SQL 的执行全流程**——连接器、解析器、优化器、执行器到存储引擎。

---

*本文源码引用自 MySQL 8.0.40（tag mysql-8.0.40）的 ibuf0ibuf.h、ibuf0ibuf.ic、ibuf0ibuf.cc、ibuf0types.h、btr0cur.cc、btr0sea.h、btr0sea.cc、btr0types.h、`handler/ha_innodb.cc`。函数名以该版本为准。*
