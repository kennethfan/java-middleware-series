# MySQL 源码深挖 ①/12 · InnoDB 的一页长什么样

**InnoDB 的一次磁盘 IO 不是"读一行"，而是"读一页"——默认 16KB。B+ 树索引的叶子节点、行记录、页目录、空闲空间、校验和，全都塞进这一页里。看懂这一页，后面索引、MVCC、锁、事务的很多问题都能对上号。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第一篇（核心篇）。从这一篇开始进入 InnoDB 内部，主线是**存储结构 → 索引 → SQL 执行 → 事务与锁 → 高可用**。
>
> **源码版本**：MySQL 8.0.40（tag `mysql-8.0.40`），涉及 `storage/innobase/include/univ.i`、`fil0types.h`、`fil0fil.h`、`fsp0types.h`、`page0types.h`、`page0page.h`、`page0page.ic`、`rem/rec.h`、`rem0rec.ic` 等。

---

## 一、先说人话：InnoDB 以"页"为单位

InnoDB 的存储单位是 **page（页）**，默认 16KB：

- **索引**是一棵 B+ 树，树的**节点就是页**：叶子页存行记录，非叶子页存"键 + 子页号"
- **读写磁盘**按页进行：一页读进 Buffer Pool，一页写回磁盘
- **锁、事务、MVCC** 的很多实现都依赖页内结构（下一章开始会反复回到这里）

```c
// storage/innobase/include/univ.i
constexpr uint32_t UNIV_PAGE_SIZE_SHIFT_MIN = 12;  // 4KB
constexpr uint32_t UNIV_PAGE_SIZE_SHIFT_MAX = 16;  // 64KB
constexpr uint32_t UNIV_PAGE_SIZE_SHIFT_DEF = 14;  // 16KB（默认）
constexpr uint32_t UNIV_PAGE_SIZE_DEF = 1 << UNIV_PAGE_SIZE_SHIFT_DEF;
```

页大小在**初始化实例时**确定（`innodb_page_size`），可配 4K / 8K / 16K / 32K / 64K；默认 16K。

---

## 二、背景：一张页在磁盘上的"身份"

每个文件页都有 38 字节的 File Header，记录页号、上一页、下一页、LSN、页类型、空间 ID 等：

```c
// storage/innobase/include/fil0types.h
constexpr uint32_t FIL_PAGE_SPACE_OR_CHKSUM = 0;              // 4B 校验和
constexpr uint32_t FIL_PAGE_OFFSET = 4;                       // 4B 页号
constexpr uint32_t FIL_PAGE_PREV = 8;                         // 4B 上一页
constexpr uint32_t FIL_PAGE_NEXT = 12;                        // 4B 下一页
constexpr uint32_t FIL_PAGE_LSN = 16;                         // 8B 最新修改 LSN
constexpr uint32_t FIL_PAGE_TYPE = 24;                        // 2B 页类型
constexpr uint32_t FIL_PAGE_FILE_FLUSH_LSN = 26;              // 8B
constexpr uint32_t FIL_PAGE_ARCH_LOG_NO_OR_SPACE_ID = 34;     // 4B 空间 ID
constexpr uint32_t FIL_PAGE_DATA = 38;                        // 数据区起点
/** size of the page trailer */
constexpr uint32_t FIL_PAGE_END_LSN_OLD_CHKSUM = 8;           // 页尾 8B
```

**页类型**决定这张页是干什么的：

```c
// storage/innobase/include/fil0fil.h（节选）
constexpr page_type_t FIL_PAGE_INDEX = 17855;       // B+ 树索引页
constexpr page_type_t FIL_PAGE_RTREE = 17854;       // R-tree
constexpr page_type_t FIL_PAGE_SDI = 17853;         // SDI（数据字典序列化）
constexpr page_type_t FIL_PAGE_UNDO_LOG = 2;        // undo log 页
constexpr page_type_t FIL_PAGE_INODE = 3;           // inode 页
constexpr page_type_t FIL_PAGE_IBUF_FREE_LIST = 4;  // change buffer
constexpr page_type_t FIL_PAGE_TYPE_SYS = 6;        // 系统页
constexpr page_type_t FIL_PAGE_TYPE_TRX_SYS = 7;    // 事务系统页
constexpr page_type_t FIL_PAGE_TYPE_FSP_HDR = 8;    // 表空间头页
constexpr page_type_t FIL_PAGE_TYPE_XDES = 9;       // 扩展描述符页
constexpr page_type_t FIL_PAGE_TYPE_BLOB = 10;      // 溢出页（BLOB）
constexpr page_type_t FIL_PAGE_TYPE_ALLOCATED = 0;  // 尚未使用
```

**`FIL_PAGE_PREV` / `FIL_PAGE_NEXT` 把同一层级的 B+ 树页连成双向链表**——这就是叶子节点可以顺序扫描、范围查询不用回到根节点的原因（M2 会用到）。

另外，一个表空间的前几页有特殊用途（`FSP_HDR`、`IBUF_BITMAP`、`INODE`、`XDES` 等）；`FIL_PAGE_OFFSET` 既是页号，也是"空间内第几页"。

---

## 三、核心数据结构：从 0 到 16383 走一遍

![InnoDB 的 16KB 页](01-InnoDB页结构-figs/fig1-page.png)

一张 16KB 的索引页，逻辑上分成 7 段：

```
0                     38        94      99                   ...          16376-8  16384
┌─────────────────────┬─────────┬───────┬─────────────────────────┬───────────┬───────┐
│ File Header (38B)   │ Page    │ Infi- │  User Records（按 key 有序） │ Free Space │ Page  │
│                     │ Header  │ mum   │                         │            │ Dir   │
│                     │ (56B)   │ +Sup  │                         │            │       │
├─────────────────────┴─────────┴───────┴─────────────────────────┴───────────┴───────┤
│ 最后 8 字节：File Trailer（checksum + LSN 低 32 位）                                   │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### 3.1 Page Header（56 字节，偏移 38）

```c
// storage/innobase/include/page0types.h
constexpr uint32_t PAGE_HEADER = FSEG_PAGE_DATA;      // = FIL_PAGE_DATA = 38
constexpr uint32_t PAGE_N_DIR_SLOTS = 0;              // 2B Page Directory 的 slot 数
constexpr uint32_t PAGE_HEAP_TOP = 2;                 // 2B 空闲空间起点
constexpr uint32_t PAGE_N_HEAP = 4;                   // 2B 堆中记录数（含 infimum/supremum）
constexpr uint32_t PAGE_FREE = 6;                     // 2B 已删除记录链表的头
constexpr uint32_t PAGE_GARBAGE = 8;                  // 2B 已删除记录占用的字节
constexpr uint32_t PAGE_LAST_INSERT = 10;             // 2B 最后插入的记录
constexpr uint32_t PAGE_DIRECTION = 12;               // 2B 插入方向（LEFT/RIGHT/...）
constexpr uint32_t PAGE_N_DIRECTION = 14;             // 2B 连续同方向插入次数
constexpr uint32_t PAGE_N_RECS = 16;                  // 2B 用户记录数
constexpr uint32_t PAGE_MAX_TRX_ID = 18;              // 8B 修改本页的最大事务 ID
constexpr uint32_t PAGE_LEVEL = 26;                   // 2B 在 B+ 树中的层级（0 为叶子）
constexpr uint32_t PAGE_INDEX_ID = 28;                // 8B 索引 ID
constexpr uint32_t PAGE_BTR_SEG_LEAF = 36;            // 10B 叶子段头
constexpr uint32_t PAGE_BTR_SEG_TOP = 36 + FSEG_HEADER_SIZE; // 10B 非叶子段头
constexpr uint32_t PAGE_DATA = PAGE_HEADER + 36 + 2 * FSEG_HEADER_SIZE; // 94
```

**几个关键字段**：

- **`PAGE_LEVEL`**：0 = 叶子页；>0 = 非叶子页。**B+ 树高度就是根页的 `PAGE_LEVEL + 1`**
- **`PAGE_HEAP_TOP`**：空闲空间的起点；记录就是往这里"堆"上去的
- **`PAGE_N_HEAP`**：堆中记录数；**最高位（bit 15）是新格式（COMPACT）标记**，低 15 位才是数量
- **`PAGE_N_RECS`**：用户记录数（不含 infimum/supremum）
- **`PAGE_DIRECTION` / `PAGE_N_DIRECTION`**：记录插入是自增还是随机，分裂时用得到
- **`PAGE_MAX_TRX_ID`**：二级索引和 insert buffer 树用（MVCC 判断可见性时可能用到）
- **`PAGE_INDEX_ID`**：这页属于哪个索引（对应 `dict_index_t`）

`PAGE_DATA = PAGE_HEADER + 36 + 2 * FSEG_HEADER_SIZE = 38 + 36 + 20 = 94`——数据区从 94 开始。

### 3.2 Infimum 与 Supremum

```c
// page0types.h
#define PAGE_NEW_INFIMUM (PAGE_DATA + REC_N_NEW_EXTRA_BYTES)
#define PAGE_NEW_SUPREMUM (PAGE_DATA + 2 * REC_N_NEW_EXTRA_BYTES + 8)

// page0page.h（infimum 的 5 字节记录头 + "infimum\0" 数据）
static const byte infimum_extra[] = {
    0x01,          /* info_bits=0, n_owned=1 */
    0x00, 0x02     /* heap_no=0, status=2 */
    /* ?, ?     */ /* next=(first user rec, or supremum) */
};
static const byte infimum_data[] = {
    0x69, 0x6e, 0x66, 0x69, 0x6d, 0x75, 0x6d, 0x00 /* "infimum\0" */
};
```

- **infimum** 和 **supremum** 是页内两条"虚拟记录"（`REC_STATUS_INFIMUM = 2`、`REC_STATUS_SUPREMUM = 3`）
- **infimum 是页内最小记录**，supremum 是最大记录；用户记录都插在它们之间
- **目的是让所有页的"记录链表"都有头有尾**：不用处理 null 指针，插入/删除时的链表操作统一
- **infimum 的 `n_owned = 1`**（它自己）；supremum 的 n_owned 最多 8、最少 4
- 它们的 `heap_no` 是 0 和 1（`PAGE_HEAP_NO_INFIMUM=0`、`PAGE_HEAP_NO_SUPREMUM=1`），用户记录从 2 开始（`PAGE_HEAP_NO_USER_LOW=2`）

### 3.3 记录头：COMPACT 格式的 5 个字节

```c
// storage/innobase/rem/rec.h（节选）
constexpr uint32_t REC_NEXT = 2;              // 2 字节：下一条记录的偏移
constexpr uint32_t REC_NEW_STATUS = 3;        // 3 位：记录类型
constexpr uint32_t REC_NEW_HEAP_NO = 4;       // 13 位：堆号（含状态位）
constexpr uint32_t REC_NEW_N_OWNED = 5;       // 4 位：拥有的记录数
constexpr uint32_t REC_NEW_INFO_BITS = 5;     // 4 位：info bits

constexpr uint32_t REC_INFO_MIN_REC_FLAG = 0x10UL;   // 最小记录标记
constexpr uint32_t REC_INFO_DELETED_FLAG = 0x20UL;   // 已删除标记
constexpr uint32_t REC_INFO_VERSION_FLAG = 0x40UL;   // 行版本
constexpr uint32_t REC_INFO_INSTANT_FLAG = 0x80UL;   // INSTANT ADD COLUMN

constexpr uint32_t REC_N_OLD_EXTRA_BYTES = 6;        // 老格式（REDUNDANT）
constexpr int32_t REC_N_NEW_EXTRA_BYTES = 5;         // 新格式（COMPACT）
constexpr uint32_t REC_STATUS_ORDINARY = 0;
constexpr uint32_t REC_STATUS_NODE_PTR = 1;
constexpr uint32_t REC_STATUS_INFIMUM = 2;
constexpr uint32_t REC_STATUS_SUPREMUM = 3;
```

```c
// rem0rec.ic
static inline ulint rec_get_next_offs(const rec_t *rec, ulint comp) {
  field_value = mach_read_from_2(rec - REC_NEXT);
  ...
}

// storage/innobase/rem/rec.h
static inline ulint rec_get_bit_field_1(
    const rec_t *rec, ulint offs, ulint mask, ulint shift) {
  return ((mach_read_from_1(rec - offs) & mask) >> shift);
}
```

**`rec` 指针指向记录数据的起点，记录头在它前面的 5 个字节里**：

```
rec-5                rec-4        rec-3              rec-2        rec-1
┌─────────────┬──────────────┴───────────┬───────────────────┐
│ info bits   │ n_owned │  heap_no (13位) + status(3位)  │ next_record (16位) │
│ (4位)       │ (4位)   │                               │                    │
└─────────────┴──────────────────────────────────────────┘
```

- **`info_bits`**：`min_rec`、`deleted`、`version`、`instant` 四个标记
- **`n_owned`**：这个记录"拥有"多少条连续记录（Page Directory 用）
- **`heap_no`**：记录在堆中的编号（按**插入顺序**分配，不是 key 顺序）
- **`status`**：普通记录 / 节点指针 / infimum / supremum
- **`next_record`**：下一条记录相对页起点的偏移（2 字节；页内链表按 **key 顺序**排列）

> 注意：**记录在页内的物理顺序是按 key 的（next 链），但 `heap_no` 是插入顺序**。这不是矛盾，而是因为插入会移动记录，但 heap_no 不变。

### 3.4 Page Directory：稀疏的"目录"

```c
// page0page.h
constexpr uint32_t PAGE_DIR = FIL_PAGE_DATA_END;      // 8（从页尾倒数）
constexpr uint32_t PAGE_DIR_SLOT_SIZE = 2;            // 每个 slot 2 字节
constexpr uint32_t PAGE_DIR_SLOT_MAX_N_OWNED = 8;     // 一个 slot 最多管 8 条
constexpr uint32_t PAGE_DIR_SLOT_MIN_N_OWNED = 4;     // 最少管 4 条
```
```c
// page0page.h / page0page.ic
#define page_dir_get_nth_slot(page, n) \
  ((page) + (UNIV_PAGE_SIZE - PAGE_DIR - (n + 1) * PAGE_DIR_SLOT_SIZE))

static inline const rec_t *page_dir_slot_get_rec(const page_dir_slot_t *slot) {
  return (page_align(slot) + mach_read_from_2(slot));
}

static inline ulint page_dir_slot_get_n_owned(const page_dir_slot_t *slot) {
  const rec_t *rec = page_dir_slot_get_rec(slot);
  if (page_rec_is_comp(slot)) {
    return (rec_get_n_owned_new(rec));
  } else {
    return (rec_get_n_owned_old(rec));
  }
}
```

**Page Directory 是"稀疏目录"**：

- 它在页的**尾部**，从后往前长：每个 slot 2 字节，存一个记录的页内偏移
- slot 指向组内**最后一条记录**；该记录的 `n_owned` 表示这组有多少条
- 一组记录数量在 **4 到 8** 之间（`PAGE_DIR_SLOT_MIN_N_OWNED` / `MAX_N_OWNED`）
- **查找过程**：先对 slot 二分（`page_cur_search_with_match`），找到组后再沿 `next_record` 链线性找
- **增删记录时**会维护 `n_owned`，必要时 `page_dir_split_slot` / `page_dir_balance_slot`

### 3.5 Free Space 与 File Trailer

- **Free Space**：`PAGE_HEAP_TOP` 到 Page Directory 之间；插入记录时从这里分配
- **Page Directory**：`UNIV_PAGE_SIZE - PAGE_DIR - n*2` 到页尾 8 字节之前
- **File Trailer（8 字节）**：最后 4 字节存 checksum，后 4 字节与 `FIL_PAGE_LSN` 的后 4 字节一致（`FIL_PAGE_END_LSN_OLD_CHKSUM`）——用于**检测半页写（torn page）**

```c
// fil0types.h
constexpr uint32_t FIL_PAGE_END_LSN_OLD_CHKSUM = 8;
constexpr uint32_t FIL_PAGE_DATA_END = 8;
```

---

## 四、关键流程

### 4.1 按主键查一条记录

1. **从根页开始**（根页号在数据字典里），对页内做**二分**：
   - 二分 Page Directory 的 slot → 确定在哪个"组"
   - 组内沿 `next_record` 链线性比较 key → 命中，或找到"下一个记录"的槽
2. 如果当前页是非叶子页（`REC_STATUS_NODE_PTR`），取出记录尾部的**子页号**，递归到下一层
3. 到了叶子页（`PAGE_LEVEL=0`），拿到完整行记录

**页内查找是"稀疏目录 + 短链表"**：目录二分把范围缩到 4-8 条，再线性比较——这就是"为什么不用每行一个 slot"的答案（空间换时间的折中）。

### 4.2 插入一条记录

- 从根向下找到目标叶子页
- 用 `PAGE_HEAP_TOP` 处的空闲空间写入新记录（**记录头 5 字节 + 变长字段长度列表 + null 位图 + 数据**）
- 把新记录挂进 `next_record` 链（按 key 顺序，修改前驱的 next 指针）
- 更新 `PAGE_N_RECS`、`PAGE_HEAP_TOP`、`n_owned`，必要时分裂/平衡目录 slot
- **页空间不足时触发页分裂**（`btr_page_split_and_insert`）：把页分成两半、提升中间键到父页，可能一路向上递归；根页分裂会让 B+ 树高度 +1

### 4.3 一条记录的物理形态

COMPACT 行格式的记录，从 `rec` 向前看：

```
[5B 记录头] [变长字段长度列表（倒序）] [NULL 位图] [记录数据：主键 + 事务ID + 回滚指针 + 各列]
```

- **变长字段长度列表**：按列顺序的逆序存放
- **NULL 位图**：只存可为 NULL 的列，按逆序
- **系统列**：`DB_TRX_ID`（6 字节）、`DB_ROLL_PTR`（7 字节，指向 undo log），有主键时还可能没有 `DB_ROW_ID`
- 主键值也在记录里；**二级索引的叶子记录**里存的是"索引列 + 主键值"（M2 讲回表）

这些是 M2（B+ 树与聚簇索引）、M8（MVCC）的基础。

### 4.4 一页大约能放多少行

以最简的"bigint 主键"聚簇索引为例，粗算一下（只是估算，实际受行格式、变长字段、填充率影响）：

- 每条记录大约：**主键 8B + DB_TRX_ID 6B + DB_ROLL_PTR 7B + 记录头 5B** ≈ 26B（不含其他列）
- 一页 16KB，扣掉 File Header/Page Header/目录/预留，约可用 15KB 左右
- 若每行只有主键，能放 **几百行**；若每行 1KB，则只能放 **十几行**

**页能放多少行，决定了 B+ 树的"扇出"和高度**：非叶子页每条是"主键 + 4B 子页号 + 记录头"，16KB 页大约能放 900~1000 个指针；这也是 3 层 B+ 树能撑千万级数据的原因（M2 细算）。

---

## 五、设计取舍

### 5.1 为什么是 16KB 页

| 选项 | 影响 |
|---|---|
| 页面太小（4K） | B+ 树更高、**树高增加 → 查询 IO 多**；页数多 |
| 页面太大（64K） | 每次 IO 更大、Buffer Pool 碎片/浪费更多；写放大 |
| **16K（默认）** | 兼顾树高与 IO 大小，InnoDB 的默认最优折中 |

`innodb_page_size` 只在**初始化时**生效，不能在线修改。页大小还影响行大小上限与 BLOB 溢出阈值。

### 5.2 为什么有 infimum / supremum

**页内记录用单向链表串联**（`next_record`），链表需要头尾：头 = infimum，尾 = supremum。好处：

- 删除记录不用动"头指针"（有 infimum 顶着）
- 所有记录都插在两条虚拟记录之间，代码不用处理空页的特殊情况
- 二分目录后，组内线性扫描不会越界（supremum 是终点哨兵）

### 5.3 为什么 Page Directory 是稀疏的

如果每行一个 slot：目录大小 = 2 字节 × 行数，页空间被目录吃掉。InnoDB 用 **4-8 条一组**：目录只占约 1/4 到 1/8 的 slot 数，二分后组内最多再走 8 条——**查找性能几乎不变，空间省很多**。

### 5.4 为什么有 File Trailer

页的 16KB 写入磁盘不是原子的。checksum 放在页头（`FIL_PAGE_SPACE_OR_CHKSUM`）和页尾（`FIL_PAGE_END_LSN_OLD_CHKSUM`），如果写入中途断电，两个 checksum 会对不上；InnoDB 支持 `innodb_checksum_algorithm` 检测这种"半页写"。**这是 doublewrite buffer 之外的第二道保险**。

### 5.5 Compact vs Redundant

- **COMPACT（新格式）**：记录头 5 字节；变长字段长度列表 + NULL 位图嵌在记录里
- **REDUNDANT（老格式）**：记录头 6 字节；用特殊字段编码长度，没有 NULL 位图优化
- 8.0 默认行格式是 `DYNAMIC`（属于 COMPACT 家族）——**页内结构一致，区别在记录编码和溢出策略**

### 5.6 为什么 heap_no 不按 key 排序

`heap_no` 是**插入顺序**分配的编号（从 2 开始，0/1 是 infimum/supremum），而 `next_record` 链是**按 key 的物理顺序**。原因是：

- 插入时只是在 `PAGE_HEAP_TOP` 处追加记录，`heap_no` 直接取"当前堆顶 + 1"，不用重排
- 维护有序的是链表指针（`next_record`），插入一条记录只需改前驱的 next
- **`heap_no` 稳定不变**：记录被删除（标 `deleted`）、页内移动，都不会改它；MVCC/事务/锁需要稳定的记录标识

**所以一个页内，物理地址顺序（heap_no）和 key 顺序（next 链）是两套序列**——M8 讲 MVCC 时，删除标记与 purge 会用到这一区别。

---

## 六、生产视角

### 6.1 看表的数据页

```sql
SHOW TABLE STATUS LIKE 'orders';          -- Data_length / Data_free（碎片）
SHOW VARIABLES LIKE 'innodb_page_size';   -- 16KB
SHOW VARIABLES LIKE 'innodb_file_per_table';
```

- **`Data_free`** 大：说明有大量空闲/碎片页（删除后未回收）；`OPTIMIZE TABLE` 或 `ALTER TABLE ... ENGINE=InnoDB` 会重建表
- **`innodb_file_per_table=ON`**（默认）：每张表一个 `.ibd` 文件；页号在文件内

**页级观察**（生产慎用）：第三方工具 `innodb_space` 可以 `-p <page_no>` 展示页结构、`-T <table> -L` 展示页列表；`innochecksum` 校验页 checksum。

### 6.2 页大小与性能

| 参数 | 建议 |
|---|---|
| `innodb_page_size` | 默认 16KB；除非有特殊需求（如超宽表、SSD 4K 对齐），一般不改 |
| `innodb_buffer_pool_size` | 页是缓冲单位，Buffer Pool 要能放下热数据页 |
| `innodb_fill_factor` | B+ 树页预留空间（避免频繁分裂），默认 100（不预留） |

### 6.3.1 大字段与行溢出

InnoDB 规定**一行数据不能超过页大小的一半左右**（更准确地说，单行大小要能放进一个页）。超长的 `VARCHAR/TEXT/BLOB` 会被**存到 off-page 的溢出页**（`FIL_PAGE_TYPE_BLOB`），行内只留 **20 字节的指针**。

- 页大小越大，单行能放的就越多（16K 页 vs 8K 页）
- 行格式 `DYNAMIC`（8.0 默认）对长变长字段只存指针；`COMPACT` 会尝试页内存储；`REDUNDANT` 更老

**页内结构不变，变的只是"长字段怎么存"**——所以 M1 只需要记住：页是一切的容器。

### 6.3 常见坑

| 现象 | 页层面原因 |
|---|---|
| 一行数据太大，报 65535 / 8126 限制 | 行不能超过页的一半多一点；**TEXT/BLOB 会溢出到 off-page**（`FIL_PAGE_TYPE_BLOB`） |
| 主键很长导致二级索引膨胀 | 二级索引叶子存主键值（M2 讲）；主键要短 |
| 随机插入导致大量页分裂 | `PAGE_DIRECTION` / `PAGE_N_DIRECTION` 抖动，页放不下时 `btr_page_split_and_insert` |
| 删了大量数据，表文件不缩小 | 页仍在，只是记录标了 `REC_INFO_DELETED_FLAG`（可复用），需重建才回收 |
| 崩溃后校验失败 | File Trailer checksum vs 页头 checksum 不一致 → torn page（doublewrite 修复） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："InnoDB 的一页里有什么"

**及格**：
> 一页 16KB，包含文件头、页头、infimum/supremum、用户记录、空闲空间、页目录和文件尾。

**良好**：
> 1. **File Header（38B）**：页号、上一页/下一页（同一层 B+ 树页的双向链表）、LSN、页类型、空间 ID
> 2. **Page Header（56B，偏移 38）**：`PAGE_N_RECS`、`PAGE_HEAP_TOP`、`PAGE_LEVEL`、`PAGE_INDEX_ID`、`PAGE_DIRECTION` 等
> 3. **Infimum/Supremum**：页内两条虚拟记录（`REC_STATUS_INFIMUM/SUPREMUM`），让记录链有头有尾
> 4. **User Records**：按 key 顺序的 `next_record` 单链表；记录头 COMPACT 格式 5 字节（info bits、n_owned、heap_no/status、next）
> 5. **Free Space**：`PAGE_HEAP_TOP` 到 Page Directory
> 6. **Page Directory**：页尾稀疏目录（每 slot 2B，每组 4-8 条记录，`n_owned` 记录组大小）
> 7. **File Trailer（8B）**：checksum + LSN 低 32 位，检测半页写

**优秀**：
> 补充源码细节：
> - `UNIV_PAGE_SIZE_DEF = 1 << 14 = 16384`；页大小可 4K~64K（`UNIV_PAGE_SIZE_SHIFT_MIN/MAX=12/16`）
> - `PAGE_DATA = PAGE_HEADER + 36 + 2*FSEG_HEADER_SIZE = 94`；`PAGE_NEW_INFIMUM = PAGE_DATA + 5`；`PAGE_NEW_SUPREMUM = PAGE_DATA + 2*5 + 8`
> - 记录头偏移以 rec 为原点向前减：`rec_get_bit_field_1` 是 `rec - offs`，`REC_NEXT` 是 `rec - 2`
> - `heap_no` 按插入顺序，`next_record` 按 key 顺序——两者不是一回事
> - `FIL_PAGE_INDEX=17855`；`FIL_PAGE_PREV/NEXT` 是 B+ 树同层双向链表；页类型见 `FIL_PAGE_TYPE_*`
> - 页分裂 `btr_page_split_and_insert`；目录 slot 分裂 `page_dir_split_slot`

### 7.2 追问："为什么页目录不学 B+ 树，每行一个 slot"

> 太占空间：16KB 页里如果每行一个 slot，目录会吃掉大量页空间（每行多 2B，且顺序扫描/二分成本也上升）。InnoDB 用 4-8 条一组的稀疏目录，二分 + 组内线性，拿很小的空间换到接近二分的查找。

### 7.3 追问："B+ 树有多高？"

> 页是节点，非叶子页存"键 + 子页号"，叶子页存行。**B+ 树高度 ≈ 根页 `PAGE_LEVEL + 1`**。粗算：16KB 页、bigint 主键 8B、节点指针 4B + 记录头，非叶子页约能放 ~1000 项；叶子页假设一行 1KB 能放十几行 → 3 层可存约 1000×1000×16 ≈ 1600 万行（具体取决于行大小和页填充率）。这也是"主键要短"的原因。

### 7.4 追问："页分裂是什么"

> 插入时目标页放不下，`btr_page_split_and_insert` 把页拆成两半（按 key 分配），中间键提升到父页；父页满则继续向上分裂；根页分裂使树高 +1。随机插入（UUID 主键）会更容易触发分裂 → 写放大。

---

## 八、写在最后

InnoDB 的一页 = **页头 + 两条哨兵记录 + 按 key 排好的记录链 + 稀疏目录 + 尾部校验**。

记住几个数：

| 数字 | 含义 |
|---|---|
| `16384` | 默认页大小 16KB（`UNIV_PAGE_SIZE_DEF`） |
| `38 / 56 / 94` | File Header 38 → Page Header 56 → 数据区起点 94 |
| `5` | COMPACT 记录头 5 字节（REDUNDANT 6 字节） |
| `4–8` | Page Directory 一个 slot 管理的记录数范围 |
| `8` | File Trailer 8 字节（checksum + LSN 低 32 位） |
| `17855` | `FIL_PAGE_INDEX` 索引页类型 |
| `0 / 2 / 3` | `PAGE_LEVEL` 叶子 / `REC_STATUS_INFIMUM` / `REC_STATUS_SUPREMUM` |

下一篇：**M2 · B+ 树索引与聚簇索引**——从页到树：聚簇索引、二级索引、回表、最左前缀。

---

*本文源码引用自 MySQL 8.0.40（tag `mysql-8.0.40`）的 `univ.i`、`fil0types.h`、`fil0fil.h`、`fsp0types.h`、`page0types.h`、`page0page.h`、`page0page.ic`、`rem/rec.h`、`rem0rec.ic`。函数名以该版本为准。*
