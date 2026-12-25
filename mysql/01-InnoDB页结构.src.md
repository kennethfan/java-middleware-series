# MySQL 源码深挖 ①/12 · InnoDB 的一页长什么样

**InnoDB 的一次磁盘 IO 不是"读一行"，而是"读一页"——默认 16KB。B+ 树索引的叶子节点、行记录、页目录、空闲空间、校验和，全都塞进这一页里。看懂这一页，后面索引、MVCC、锁、事务的很多问题都能对上号。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 MySQL 子系列第一篇（核心篇）。从这一篇开始进入 InnoDB 内部，主线是**存储结构 → 索引 → SQL 执行 → 事务与锁 → 高可用**。
>
> **源码版本**：MySQL 8.0.40（tag mysql-8.0.40），涉及 storage/innobase/include/univ.i、fil0types.h、fil0fil.h、fsp0types.h、page0types.h、page0page.h、page0page.ic、rem/rec.h、rem0rec.ic 等。

---

## 一、先说人话：InnoDB 以"页"为单位

InnoDB 的存储单位是 **page（页）**，默认 16KB。理解这个前提，后面的很多设计就不再神秘：为什么主键要短、为什么顺序插入快、为什么一页能放多少行会决定 B+ 树高度，答案都落在"一页"这个容器上。

- **索引**是一棵 B+ 树，树的**节点就是页**：叶子页存行记录，非叶子页存"键 + 子页号"
- **读写磁盘**按页进行：一页读进 Buffer Pool，一页写回磁盘；即使只查一行，也要把所在的整页读进来
- **锁、事务、MVCC** 的很多实现都依赖页内结构：记录头里的事务信息、页目录、删除标记、事务 ID 都与页绑定（后面章节会反复回到这里）
- 页还是 **Buffer Pool 的缓存单位**：命中缓存就是拿到一个页的内存镜像，未命中才发生一次物理页读

```c
// storage/innobase/include/univ.i
constexpr uint32_t UNIV_PAGE_SIZE_SHIFT_MIN = 12;  // 4KB
constexpr uint32_t UNIV_PAGE_SIZE_SHIFT_MAX = 16;  // 64KB
constexpr uint32_t UNIV_PAGE_SIZE_SHIFT_DEF = 14;  // 16KB（默认）
constexpr uint32_t UNIV_PAGE_SIZE_DEF = 1 << UNIV_PAGE_SIZE_SHIFT_DEF;
```

页大小在**初始化实例时**确定（`innodb_page_size`），可配 4K / 8K / 16K / 32K / 64K，默认 16K。注意这里的约束：它不是会话级或表级参数，实例创建后页大小就固定了，后续表空间里的页都按这个大小组织。所以评估"要不要改页大小"必须在建库前做，不能像改 Buffer Pool 那样在线调整。页越大，单页能容纳的记录和指针越多，树可能越矮；但每次 IO 搬运的字节也更多，空闲空间和碎片也更难利用。16K 是 InnoDB 在树高、单次 IO 大小和空间利用率之间的默认折中。

---

## 二、背景：一张页在磁盘上的"身份"

每个文件页都有 38 字节的 File Header，记录页号、上一页、下一页、LSN、页类型、空间 ID 等。它回答三个问题：**这是第几页、它属于谁、它在什么东西的链上**。页号与页大小配合，就能算出这页在文件里的物理偏移；LSN 记录这页最后一次修改的日志序号；页类型则决定后续数据区怎么解释。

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

**页类型**决定这张页是干什么的。常见取值里，`FIL_PAGE_INDEX = 17855` 是 B+ 树索引页——M1 讨论的主角；FIL_PAGE_UNDO_LOG = 2 存 undo 日志；FIL_PAGE_TYPE_SYS = 6、FIL_PAGE_TYPE_TRX_SYS = 7 是系统与事务系统页；FIL_PAGE_TYPE_FSP_HDR = 8、FIL_PAGE_TYPE_XDES = 9 管理表空间和区；FIL_PAGE_TYPE_BLOB = 10 用来存放溢出页；FIL_PAGE_IBUF_FREE_LIST = 4 与 change buffer 有关；FIL_PAGE_SDI = 17853 存数据字典的序列化信息；FIL_PAGE_RTREE = 17854 是空间索引的 R-tree 页。页头里看到类型编号，就知道该用哪套解析逻辑，而不是把一页二进制当成同一种东西。

FIL_PAGE_PREV / FIL_PAGE_NEXT 把同一层级的 B+ 树页连成双向链表。这个设计对后面的能力很关键：**叶子节点可以顺序扫描、范围查询不用回到根节点**——定位到起点叶子页后，沿着 NEXT 一页页往后走即可，反向扫描则走 PREV（M2 会用到）。但内部页虽然也有这两个字段，搜索主链路仍然是"从根往下比较"，不依赖页间链表。

另外，一个表空间的前几页有特殊用途（FSP_HDR、IBUF_BITMAP、INODE、XDES 等）；FIL_PAGE_OFFSET 既是页号，也是"空间内第几页"。一个容易忽略的点是：FIL_PAGE_DATA = 38 只是数据区的统一入口，真正的页头、记录和目录都在数据区里各自按偏移布局，不能把 38 当成记录起点。

---

## 三、核心数据结构：从 0 到 16383 走一遍

![InnoDB 的 16KB 页](01-InnoDB页结构-figs/fig1-page.png)

一张 16KB 的索引页，逻辑上分成 7 段，从前往后依次是：File Header（38B）、Page Header（56B）、Infimum 与 Supremum（两个哨兵记录）、User Records（按 key 有序的用户记录）、Free Space（空闲空间）、Page Directory（页尾的稀疏目录）、File Trailer（最后 8B）。数据区从偏移 94 开始，因为 `PAGE_HEADER = 38`，Page Header 之后还有两个 FSEG 头（各 10B）才到页面数据区；PAGE_DATA = 38 + 36 + 2&#42;10 = 94。这个偏移关系是后面理解"记录头在 rec 之前"的基础。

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

**几个关键字段**，每一个都对应一类行为：

- **PAGE_LEVEL**：0 = 叶子页；>0 = 非叶子页。**B+ 树高度就是根页的 PAGE_LEVEL + 1**。定位一条记录时会反复读这个字段：没到 0 就继续取子页号往下走。
- **PAGE_HEAP_TOP**：空闲空间的起点；记录就是往这里"堆"上去的。插入时从这里划一块空间，堆顶向后移动。
- **PAGE_N_HEAP**：堆中记录数；**最高位（bit 15）是新格式（COMPACT）标记**，低 15 位才是数量。所以读这个字段不能直接当记录数用，要先屏蔽高位。
- **PAGE_N_RECS**：用户记录数（不含 infimum/supremum）。删除记录时这个数要变化，但被删记录的物理空间不一定马上回收。
- **PAGE_FREE / PAGE_GARBAGE**：已删除记录链表的头和占用的字节数。删除只是把记录挂进 free 链，空间回收要等后续复用或页重组，这解释了为什么"删了很多行，表文件反而没缩小"。
- **PAGE_DIRECTION / PAGE_N_DIRECTION**：记录插入是自增还是随机，连续同方向插入次数会累计；页分裂时用得到，也是观察"随机写导致分裂"的线索。
- **PAGE_MAX_TRX_ID**：二级索引和 insert buffer 树用（MVCC 判断可见性时可能用到）。
- **PAGE_LAST_INSERT**：最后插入的记录，和上面的插入方向一起，帮助判断插入热点是否集中在一侧。
- **PAGE_INDEX_ID**：这页属于哪个索引（对应 dict_index_t），页是 B+ 树节点，必须能回答"我属于哪棵树"。

### 3.2 Infimum 与 Supremum

infimum 和 supremum 是页内两条"虚拟记录"（REC_STATUS_INFIMUM = 2、REC_STATUS_SUPREMUM = 3）。它们不是用户数据，但占着记录头和数据位置：infimum 的数据是 "infimum\0"，记录头里 n_owned = 1；supremum 的 n_owned 最多 8、最少 4。它们的 heap_no 分别是 0 和 1（PAGE_HEAP_NO_INFIMUM=0、PAGE_HEAP_NO_SUPREMUM=1），用户记录从 2 开始（PAGE_HEAP_NO_USER_LOW=2）。

**infimum 是页内最小记录**，supremum 是最大记录；用户记录都插在它们之间。**目的是让所有页的"记录链表"都有头有尾**：不用处理 null 指针，插入/删除时的链表操作统一。如果一页只有用户记录，插入最前面或最后面时就要写特殊分支处理空链、头指针更新；有了两个哨兵，所有记录的操作都变成"在两条已知记录之间改指针"。supremum 站在链尾，二分目录后组内线性扫描也有终点，不会越界。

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

**rec 指针指向记录数据的起点，记录头在它前面的 5 个字节里**。从 rec 向前看，依次是：info_bits（4 位）、n_owned（4 位）、heap_no（13 位）加 status（3 位）、next_record（16 位）。读字段的代码不是写死结构体，而是按负偏移从 rec 往前取：REC_NEXT = 2 表示在 rec - 2 读 2 字节，REC_NEW_HEAP_NO = 4 表示在 rec - 4 读，后面的位域再通过掩码和移位拆开。所以"记录头 5 字节"不是从记录开头往后数的，而是记录开头之前的那 5 个字节。

- **info_bits**：min_rec、deleted、version、instant 四个标记。deleted 是逻辑删除；min_rec 标记 B+ 树非叶子页的"最小记录"；version、instant 与行版本和瞬间加列相关。
- **n_owned**：这个记录"拥有"多少条连续记录（Page Directory 用）。只有每个组的最后一条记录需要填写，其他记录为 0；组的大小就被编码在这条记录的 4 位里。
- **heap_no**：记录在堆中的编号（按**插入顺序**分配，不是 key 顺序）。13 位位域意味着页内堆号有上限。
- **status**：普通记录 / 节点指针 / infimum / supremum。非叶子页记录是 REC_STATUS_NODE_PTR，其尾部存子页号；叶子页记录是 REC_STATUS_ORDINARY。
- **next_record**：下一条记录相对该记录数据起点的偏移（2 字节）。页内链表按 **key 顺序**排列，因此它就是"页内有序链表"的指针。

> 注意：**记录在页内的物理顺序是按 key 的（next 链），但 heap_no 是插入顺序**。这不是矛盾，而是因为插入会移动记录，但 heap_no 不变。堆号用于稳定地引用一条记录（例如 MVCC、锁、回滚），而 next 链只表达当前的 key 次序；记录在页内搬动时，只需要改 next 指针和目录里的偏移，heap_no 不受影响。

### 3.4 Page Directory：稀疏的"目录"

```c
// storage/innobase/include/page0page.h
constexpr uint32_t PAGE_DIR = FIL_PAGE_DATA_END;      // 8（从页尾倒数）
constexpr uint32_t PAGE_DIR_SLOT_SIZE = 2;            // 每个 slot 2 字节
constexpr uint32_t PAGE_DIR_SLOT_MAX_N_OWNED = 8;     // 一个 slot 最多管 8 条
constexpr uint32_t PAGE_DIR_SLOT_MIN_N_OWNED = 4;     // 最少管 4 条
```

Page Directory 是页尾的**稀疏目录**：

- 它在页的**尾部**，从后往前长：每个 slot 2 字节，存一个记录的页内偏移，PAGE_DIR = 8 表示最后 8 字节是 File Trailer，目录从倒数第 8 字节之前开始；
- slot 指向组内**最后一条记录**；该记录的 n_owned 表示这组有多少条。因此目录本身不需要存"组大小"，组大小读 4 位位域就知道；
- 一组记录数量在 **4 到 8** 之间（PAGE_DIR_SLOT_MIN_N_OWNED / MAX_N_OWNED），除了一开始初始化时的特殊说明；
- **查找过程**：先对 slot 二分（page_cur_search_with_match），找到组后再沿 next_record 链线性找。二分比较的是"组尾记录的 key"；
- **增删记录时**会维护 n_owned，组太大或太小时调用 page_dir_split_slot / page_dir_balance_slot 拆组或平衡。这也是插入路径上的第二个"容量判断"，排在页空间判断之外。

### 3.5 Free Space 与 File Trailer

- **Free Space**：PAGE_HEAP_TOP 到 Page Directory 之间；插入记录时从这里分配。随着插入推进，PAGE_HEAP_TOP 向页尾移动；删除时不会立刻回退，空出来的记录进入 PAGE_FREE 链。
- **Page Directory**：UNIV_PAGE_SIZE - PAGE_DIR - n&#42;2 到页尾 8 字节之前，也就是从页尾向前生长。目录变大和空闲空间变小是同一件事的两个方向。
- **File Trailer（8 字节）**：最后 4 字节存 checksum，后 4 字节与 FIL_PAGE_LSN 的后 4 字节一致（FIL_PAGE_END_LSN_OLD_CHKSUM）。它的用途是**检测半页写（torn page）**：页的 16KB 写入磁盘不是原子的，如果写到一半断电，页头页尾的校验信息会对不上，恢复时就能发现这页不可信。

这里要区分两层保护：**checksum 检测"写坏了"**，doublewrite buffer 负责在覆盖原页前先写一份副本，二者不是同一件事。innodb_checksum_algorithm 控制 checksum 算法；但不管算法怎么选，页头与页尾的校验信息都必须能互相印证，否则半页写检测就失效。

---

## 四、关键流程

### 4.1 按主键查一条记录

先看整体流程：给定主键与根页号，沿着 B+ 树逐层下降，直到 `PAGE_LEVEL = 0` 的叶子页，再在页内定位到记录。下图把"树下降"和"页内查找"串成一条链路，并标出两个分支：非叶子页要继续取子页号，叶子页才返回整行。

![按主键定位一条记录的端到端流程](01-InnoDB页结构-figs/fig2-lookup-flow.png)

1. **从根页开始**（根页号记录在建表时创建的 dict_index_t 里），对页内做**二分**：二分 Page Directory 的 slot，每个 slot 指向组内最后一条记录，比较 key 后把范围缩到一组；
2. 组内沿 next_record 链线性比较 key（一组最多 8 条），找到"命中记录"或"夹住 key 的两条相邻记录"；
3. 如果当前页是非叶子页（PAGE_LEVEL &gt; 0，记录类型为 REC_STATUS_NODE_PTR），取出记录尾部的**子页号**，把子页读进 Buffer Pool（或命中缓存），进入下一层回到第 1 步；
4. 到了叶子页（PAGE_LEVEL = 0），leaf 记录就是用户记录或索引记录，拿到完整行（具体拿到什么取决于聚簇还是二级索引，M2 展开）；
5. **失败/边界**：若 key 小于页内最小 key 或大于最大 key，搜索会落在 infimum/supremum 一侧，此时返回"未命中"或交由上层判断插入位置；若目标子页不在 Buffer Pool，则先发生一次页读 IO——这正是"查一行可能读多页"的原因。

**页内查找是"稀疏目录 + 短链表"**：目录二分把范围缩到 4-8 条，再线性比较——这就是"为什么不用每行一个 slot"的答案（空间换时间的折中）。一次查找路径的页内成本可以看成 log2(目录 slot 数) + 最多 8 次比较，而不是 O(页内行数)。树高决定跨页次数，目录决定页内比较次数，二者相乘就是一次查找的比较量级；B+ 树矮且目录稀疏，正是为了把这两部分都压在很小的常数上。

### 4.2 插入一条记录

插入比查询多一步"写"：先找到目标叶子页，再在页内分配空间、挂链、维护目录；如果目标页放不下，就触发分裂。下图把页内状态变化、目录约束和分裂回退放在一张图里。

![插入记录时的页内状态与分裂决策](01-InnoDB页结构-figs/fig3-insert-split.png)

具体顺序如下：

- **定位**：从根向下找到目标叶子页，得到插入位置的游标（前驱记录）。这一步和查询一样走目录二分加组内线性，只是比较模式偏向"小于等于"以便定位插入点。
- **分配空间**：用 PAGE_HEAP_TOP 处的空闲空间写入新记录。记录由 **5 字节记录头 + 变长字段长度列表 + NULL 位图 + 记录数据**组成，变长字段长度列表按列顺序的逆序存放，NULL 位图只存可为 NULL 的列；写入后 PAGE_HEAP_TOP 向前推进，PAGE_N_RECS 增加。
- **挂链**：把新记录挂进 next_record 链（按 key 顺序），修改前驱的 next 指针指向新记录、新记录的 next 指向原后继。因为链表是有序的，这一步不改变其他记录的 key 次序。
- **维护目录**：更新新记录与前驱的 n_owned（若新记录落在某组内，组大小加一）；如果某个组超过 8 条，调用 page_dir_split_slot 拆成两组；如果删除导致组太小，则用 page_dir_balance_slot 合并或平衡。目录调整不移动数据，只改 slot 与 n_owned。
- **空间不足**：触发页分裂（btr_page_split_and_insert）。把页分成两半、按 key 分配记录，把中间键（节点指针）提升到父页；父页也满则继续向上分裂。如果分裂的是根页，则由 btr_root_raise_and_insert 创建新的根，**B+ 树高度 +1**。分裂会带来一次或多次页分配与父页修改，这就是随机插入写放大的来源。
- **记录删除**：不是立刻抹掉，而是在记录头打上 REC_INFO_DELETED_FLAG，必要时挂到 PAGE_FREE 链、PAGE_GARBAGE 累加；真正的物理回收要等页内复用或页重组。所以"删了数据但表文件不缩小"是页复用策略的结果，不是删除没生效。

### 4.3 一条记录的物理形态

COMPACT 行格式的记录，从 rec 向前看，其物理布局依次是：**5 字节记录头 → 变长字段长度列表（倒序）→ NULL 位图 → 记录数据（主键 + 事务 ID + 回滚指针 + 各列）**。顺序不能随意调换：记录头必须紧贴在数据起点之前，才能用负偏移从 rec 直接读出 next、heap_no 等字段；变长字段长度列表和 NULL 位图放在数据之前，解析时先读元信息、再按长度切出各列。

- **变长字段长度列表**：按列顺序的逆序存放，每列长度可能占 1 或 2 字节，取决于字段最大长度和实际长度；
- **NULL 位图**：只存可为 NULL 的列，按逆序；不为 NULL 的可空列也要在位图里占位，所以"可空列多"会增加每行开销；
- **系统列**：DB_TRX_ID（6 字节，最后修改该行的事务 ID）、DB_ROLL_PTR（7 字节，指向 undo log 的回滚指针）；没有显式主键时还可能有 DB_ROW_ID。有显式主键的表不会额外生成 DB_ROW_ID；
- 主键值也在记录里（**聚簇索引**叶子记录本身包含全行）；**二级索引的叶子记录**里存的是"索引列 + 主键值"（M2 讲回表）。

这些是 M2（B+ 树与聚簇索引）、M8（MVCC）的基础。特别要记住：记录头中的 deleted 标记与 DB_TRX_ID、undo 指针一起决定了 MVCC 的可见性判断，而 heap_no/next_record 决定了这条记录在页里的位置，两者不是一回事。

### 4.4 一页大约能放多少行

以最简的"bigint 主键"聚簇索引为例，粗算一下（只是估算，实际受行格式、变长字段、填充率影响）：

- 每条记录大约：**主键 8B + DB_TRX_ID 6B + DB_ROLL_PTR 7B + 记录头 5B** ≈ 26B（不含其他列），再加目录、页头、对齐和空闲空间；
- 一页 16KB，扣掉 File Header、Page Header、记录头、目录、预留空间，可用于记录的约 15KB 左右；
- 若每行只有主键，能放 **几百行**；若每行 1KB，则只能放 **十几行**。

**页能放多少行，决定了 B+ 树的"扇出"和高度**：非叶子页每条是"主键 + 4B 子页号 + 记录头"，16KB 页大约能放 900~1000 个指针；这也是 3 层 B+ 树能撑千万级数据的原因（M2 细算）。粗算时不要忽略"内部页记录更短、扇出更大"这一点：叶子页决定一次范围扫描要读多少页，内部页决定树有多高，二者的容量要分开估。

---

## 五、设计取舍

### 5.1 为什么是 16KB 页

| 选项 | 影响 |
|---|---|
| 页面太小（4K） | B+ 树更高、**树高增加 → 查询 IO 多**；页数多，页头/目录的开销占比更高 |
| 页面太大（64K） | 每次 IO 更大、Buffer Pool 碎片/浪费更多；写放大更高，半页写风险也更大 |
| **16K（默认）** | 兼顾树高与 IO 大小，InnoDB 的默认最优折中 |

innodb_page_size 只在**初始化时**生效，不能在线修改。页大小还影响行大小上限与 BLOB 溢出阈值；同一个实例里不能混用不同页大小的表和索引页。因此"大页省树高"和"小页省 IO"的权衡要结合业务：OLTP 点查多、内存有限时，16K 往往是更均衡的选择。

### 5.2 为什么有 infimum / supremum

**页内记录用单向链表串联**（next_record），链表需要头尾：头 = infimum，尾 = supremum。好处：

- 删除记录不用动"头指针"（有 infimum 顶着）；
- 所有记录都插在两条虚拟记录之间，代码不用处理空页的特殊情况；
- 二分目录后，组内线性扫描不会越界（supremum 是终点哨兵）。

换句话说，哨兵把"空链表、插最前、插最后"这些边界情况统一成同一种链表操作，减少了页内维护代码的分支，也让"页内永远至少能定位到一条参照记录"成为不变量。

### 5.3 为什么 Page Directory 是稀疏的

如果每行一个 slot：目录大小 = 2 字节 × 行数，页空间被目录吃掉。以 16KB 页、每行 26B 粗算，一页几百行就需要几百个 slot，目录本身要占掉可观的字节；而且每插入/删除一行都要插入/删除一个 slot，目录维护成本上升。InnoDB 用 **4-8 条一组**：目录只占约 1/4 到 1/8 的 slot 数，二分后组内最多再走 8 条——**查找性能几乎不变，空间省很多**。这就是"稀疏"的含义：牺牲一点页内线性比较，换取目录空间和维护成本的下降。

### 5.4 为什么有 File Trailer

页的 16KB 写入磁盘不是原子的。checksum 放在页头（`FIL_PAGE_SPACE_OR_CHKSUM`）和页尾（FIL_PAGE_END_LSN_OLD_CHKSUM），如果写入中途断电，两个 checksum 会对不上；InnoDB 支持 innodb_checksum_algorithm 检测这种"半页写"。这是 **doublewrite buffer 之外的第二道保险**：doublewrite 解决"写到一半的页被覆盖"的恢复问题，trailer 解决"这页是否完整可信"的检测问题，两者职责不同、可以互相配合。

### 5.5 Compact vs Redundant

- **COMPACT（新格式）**：记录头 5 字节；变长字段长度列表 + NULL 位图嵌在记录里；
- **REDUNDANT（老格式）**：记录头 6 字节；用特殊字段编码长度，没有 NULL 位图优化；
- 8.0 默认行格式是 DYNAMIC（属于 COMPACT 家族）——**页内结构一致，区别在记录编码和溢出策略**。

页内结构相同意味着：页目录、哨兵、next 链、页头字段这些机制不因行格式改变；变的只是记录内部把变长列和 NULL 怎么编码、长字段在页内还是溢出页。M1 讨论的是"容器"，行格式讨论的是"容器里怎么摆一行"。

### 5.6 为什么 heap_no 不按 key 排序

heap_no 是**插入顺序**分配的编号（从 2 开始，0/1 是 infimum/supremum），而 next_record 链是**按 key 的物理顺序**。原因是：

- 插入时只是在 PAGE_HEAP_TOP 处追加记录，heap_no 直接取"当前堆顶 + 1"，不用重排；
- 维护有序的是链表指针（next_record），插入一条记录只需改前驱的 next；
- **heap_no 稳定不变**：记录被删除（标 deleted）、页内移动，都不会改它；MVCC/事务/锁需要稳定的记录标识。

**所以一个页内，物理地址顺序（heap_no）和 key 顺序（next 链）是两套序列**——M8 讲 MVCC 时，删除标记与 purge 会用到这一区别。理解这一点也能解释：为什么"页内记录有序"不等于"记录按 key 连续存放"，以及为什么目录 slot 要同时依赖 next 链和 n_owned 才能定位组。

---

## 六、生产视角

### 6.1 看表的数据页

- 看表统计：SHOW TABLE STATUS LIKE 'orders' 里的 Data_length（数据大小）与 Data_free（空闲/碎片空间）
- 看页大小：SHOW VARIABLES LIKE 'innodb_page_size'，确认当前实例是不是默认的 16KB
- 看表空间模式：SHOW VARIABLES LIKE 'innodb_file_per_table'，判断是每表独立 .ibd 还是放在系统表空间

- **Data_free** 大：说明有大量空闲/碎片页（删除后未回收）；OPTIMIZE TABLE 或 `ALTER TABLE ... ENGINE=InnoDB` 会重建表。重建的意义是重新组织页、回收空间，但会持锁/重建文件，生产要安排窗口；
- **innodb_file_per_table=ON**（默认）：每张表一个 .ibd 文件；页号在文件内。关掉它则表放在系统表空间，文件级运维粒度更粗。

**页级观察**（生产慎用）：第三方工具 innodb_space 可以 -p &lt;page_no&gt; 展示页结构、-T &lt;table&gt; -L 展示页列表；innochecksum 校验页 checksum。这些工具直接读页，不经过 SQL 层，适合离线诊断，不要在高峰期对热表大范围扫描。

### 6.2 页大小与性能

| 参数 | 建议 |
|---|---|
| innodb_page_size | 默认 16KB；除非有特殊需求（如超宽表、SSD 4K 对齐），一般不改。它只能在初始化实例时定 |
| innodb_buffer_pool_size | 页是缓冲单位，Buffer Pool 要能放下热数据页。页大小不变时，池越大能缓存的页越多 |
| innodb_fill_factor | B+ 树页预留空间（避免频繁分裂），默认 100（不预留）。调低会给更新/插入留空间，但会增大存储 |

### 6.3 大字段与行溢出

InnoDB 规定**一行数据不能超过页大小的一半左右**（更准确地说，单行大小要能放进一个页）。超长的 VARCHAR/TEXT/BLOB 会被**存到 off-page 的溢出页**（FIL_PAGE_TYPE_BLOB），行内只留 **20 字节的指针**。

- 页大小越大，单行能放的就越多（16K 页 vs 8K 页）；
- 行格式 DYNAMIC（8.0 默认）对长变长字段只存指针；COMPACT 会尝试页内存储；REDUNDANT 更老；
- **页内结构不变，变的只是"长字段怎么存"**——所以 M1 只需要记住：页是一切的容器。

### 6.4 常见坑

| 现象 | 页层面原因 |
|---|---|
| 一行数据太大，报 65535 / 8126 限制 | 行不能超过页的一半多一点；**TEXT/BLOB 会溢出到 off-page**（FIL_PAGE_TYPE_BLOB） |
| 主键很长导致二级索引膨胀 | 二级索引叶子存主键值（M2 讲）；主键要短 |
| 随机插入导致大量页分裂 | PAGE_DIRECTION / PAGE_N_DIRECTION 抖动，页放不下时 btr_page_split_and_insert |
| 删了大量数据，表文件不缩小 | 页仍在，只是记录标了 REC_INFO_DELETED_FLAG（可复用），需重建才回收 |
| 崩溃后校验失败 | File Trailer checksum vs 页头 checksum 不一致 → torn page（doublewrite 修复） |
| 一页记录数比预期少 | 目录、页头、哨兵、空闲空间都占页内字节；长行也会让页内行数骤减 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："InnoDB 的一页里有什么"

**及格**：
> 一页 16KB，包含文件头、页头、infimum/supremum、用户记录、空闲空间、页目录和文件尾。

**良好**：
> 1. **File Header（38B）**：页号、上一页/下一页（同一层 B+ 树页的双向链表）、LSN、页类型、空间 ID
> 2. **Page Header（56B，偏移 38）**：PAGE_N_RECS、PAGE_HEAP_TOP、PAGE_LEVEL、PAGE_INDEX_ID、PAGE_DIRECTION 等
> 3. **Infimum/Supremum**：页内两条虚拟记录（REC_STATUS_INFIMUM/SUPREMUM），让记录链有头有尾
> 4. **User Records**：按 key 顺序的 next_record 单链表；记录头 COMPACT 格式 5 字节（info bits、n_owned、heap_no/status、next）
> 5. **Free Space**：PAGE_HEAP_TOP 到 Page Directory
> 6. **Page Directory**：页尾稀疏目录（每 slot 2B，每组 4-8 条记录，n_owned 记录组大小）
> 7. **File Trailer（8B）**：checksum + LSN 低 32 位，检测半页写

**优秀**：
> 补充源码细节：
> - UNIV_PAGE_SIZE_DEF = 1 &lt;&lt; 14 = 16384；页大小可 4K~64K（`UNIV_PAGE_SIZE_SHIFT_MIN/MAX=12/16`）
> - PAGE_DATA = PAGE_HEADER + 36 + 2&#42;FSEG_HEADER_SIZE = 94；PAGE_NEW_INFIMUM = PAGE_DATA + 5；PAGE_NEW_SUPREMUM = PAGE_DATA + 2&#42;5 + 8
> - 记录头偏移以 rec 为原点向前减：rec_get_bit_field_1 是 rec - offs，REC_NEXT 是 rec - 2
> - heap_no 按插入顺序，next_record 按 key 顺序——两者不是一回事
> - FIL_PAGE_INDEX=17855；FIL_PAGE_PREV/NEXT 是 B+ 树同层双向链表；页类型见 FIL_PAGE_TYPE_&#42;
> - 页分裂 btr_page_split_and_insert；目录 slot 分裂 page_dir_split_slot

### 7.2 追问："为什么页目录不学 B+ 树，每行一个 slot"

> 太占空间：16KB 页里如果每行一个 slot，目录会吃掉大量页空间（每行多 2B，且顺序扫描/二分成本也上升）。InnoDB 用 4-8 条一组的稀疏目录，二分 + 组内线性，拿很小的空间换到接近二分的查找。稀疏目录的维护点是 n_owned 与拆组/平衡，而不是每行一个独立槽位。

### 7.3 追问："B+ 树有多高？"

> 页是节点，非叶子页存"键 + 子页号"，叶子页存行。**B+ 树高度 ≈ 根页 PAGE_LEVEL + 1**。粗算：16KB 页、bigint 主键 8B、节点指针 4B + 记录头，非叶子页约能放 ~1000 项；叶子页假设一行 1KB 能放十几行 → 3 层可存约 1000×1000×16 ≈ 1600 万行（具体取决于行大小和页填充率）。这也是"主键要短"的原因。注意这是数量级估算，不能当精确容量承诺。

### 7.4 追问："页分裂是什么"

> 插入时目标页放不下，btr_page_split_and_insert 把页拆成两半（按 key 分配），中间键提升到父页；父页满则继续向上分裂；根页分裂使树高 +1。随机插入（UUID 主键）会更容易触发分裂 → 写放大。分裂不是"把一页复制成两页"这么简单，还要维护父页指针、子页的 PREV/NEXT 链表和索引目录，所以一次分裂的代价远高于一次页内插入。

---

## 八、写在最后

InnoDB 的一页 = **页头 + 两条哨兵记录 + 按 key 排好的记录链 + 稀疏目录 + 尾部校验**。

记住几个数：

| 数字 | 含义 |
|---|---|
| 16384 | 默认页大小 16KB（UNIV_PAGE_SIZE_DEF） |
| 38 / 56 / 94 | File Header 38 → Page Header 56 → 数据区起点 94 |
| 5 | COMPACT 记录头 5 字节（REDUNDANT 6 字节） |
| 4–8 | Page Directory 一个 slot 管理的记录数范围 |
| 8 | File Trailer 8 字节（checksum + LSN 低 32 位） |
| 17855 | FIL_PAGE_INDEX 索引页类型 |
| 0 / 2 / 3 | PAGE_LEVEL 叶子 / REC_STATUS_INFIMUM / REC_STATUS_SUPREMUM |

下一篇：**M2 · B+ 树索引与聚簇索引**——从页到树：聚簇索引、二级索引、回表、最左前缀。

---

*本文源码引用自 MySQL 8.0.40（tag mysql-8.0.40）的 univ.i、fil0types.h、fil0fil.h、fsp0types.h、page0types.h、page0page.h、page0page.ic、`rem/rec.h`、rem0rec.ic。函数名以该版本为准。*
