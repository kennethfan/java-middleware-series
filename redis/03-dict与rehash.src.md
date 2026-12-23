# Redis 源码深挖 ③/12 · dict 与 rehash：Redis 的哈希表为什么不会卡顿

**一个存了 1000 万条数据的哈希表，扩容需要重建整个索引。如果你写过 Java 的 HashMap，就知道那一刻会发生什么：所有请求卡住，直到迁移完成。而 Redis 不会——它把一个"暂停"拆成了几百万个"眨眼"。**

> **系列说明**
>
> 「Redis 源码深挖」第 3 篇（共 12 篇，核心篇）。前两篇讲了事件循环和字符串，本篇进入 Redis 用得最广的数据结构：**哈希表**。它支撑着整个 keyspace、过期字典、命令表、集群槽位映射。
>
> **源码版本**：Redis 7.2.0（tag `2962227`），涉及 `src/dict.h`、`src/dict.c`。

---

## 一、先说人话：HashMap 扩容为什么会卡

先用 Java 打个类比，因为大部分人对 `HashMap` 更熟。

`HashMap` 的扩容（resize）要干三件事：

1. 分配一个两倍大的新数组
2. **把旧数组里的每一个元素重新计算位置，搬过去**
3. 释放旧数组

第 2 步是 O(N)。当 N 是 1000 万时，这一刻的停顿可能是**秒级**。

单线程的 Redis 如果也这么干，意味着：

> 在迁移的这几秒里，**所有客户端全部阻塞**，命令堆积，超时告警。

对于一个要求 P99 延迟毫秒级的中间件，这是不可接受的。

这就是 Redis 必须解决的问题：**哈希表要能扩容，但主线程不能停。**

---

## 二、背景：哈希表在 Redis 里有多重要

`dict` 不只是一个"用来存数据的容器"，它是 Redis 的骨架：

| 用途 | 说明 |
|---|---|
| **keyspace** | 每个数据库一个 dict，key → redisObject |
| **过期字典** | expires dict，记录 key 的过期时间 |
| **Hash 类型** | `HSET` 存超过阈值后，从 listpack 转成 dict |
| **命令表** | `server.commands`，上一篇讲过的命令查找 |
| **Cluster 槽位** | slot → 节点映射 |

也就是说，**dict 的任何一次卡顿，都会放大到整个服务。**

而 dict 又必须频繁扩容：持续写入的业务，dict 会不断增长。

---

## 三、核心数据结构：两张表，一个游标

### 3.1 dict 的整体结构

```c
// src/dict.h
struct dict {
    dictType *type;

    dictEntry **ht_table[2];   /* 两张哈希表 */
    unsigned long ht_used[2];  /* 各自的元素数量 */

    long rehashidx;            /* 不在 rehash 时为 -1 */
    int16_t pauserehash;       /* >0 表示暂停 rehash */
    signed char ht_size_exp[2];/* 表大小 = 1<<exp */

    void *metadata[];
};
```

**关键就三样**：

1. **`ht_table[2]`** —— 两张表，不是一张
2. **`rehashidx`** —— 迁移进度游标
3. **`ht_used[2]`** —— 两张表各自的元素数

平时只使用 `ht_table[0]`，`ht_table[1]` 是空指针。

一旦开始扩容：**新表放在 `ht_table[1]`，旧表留在 `ht_table[0]`，两张表长期共存，边服务边迁移。**

### 3.2 为什么是两张表

这一个设计决定了整个方案：

| 状态 | ht_table[0] | ht_table[1] | rehashidx |
|---|---|---|---|
| 未扩容 | 主表 | NULL | -1 |
| 扩容中 | 旧表（只读不增） | 新表（接收新写入） | 0..size-1，表示迁移到哪个桶 |
| 扩容完成 | 原 ht_table[1] | NULL | -1 |

**迁移期间，两张表同时有效**：查找要查两张，删除要查两张，新增只写新表。

![dict 的双表与渐进式 rehash](03-dict与rehash-figs/fig1-rehash.png)

这就是"不停机"的全部秘密——没有什么魔法，只是**让数据暂时有两个家**。

### 3.3 dictEntry：链表节点

```c
// 链地址法：同一个桶的冲突元素串成链表
// dictEntry 在 7.2 中改为不透明结构，通过函数访问
struct dictEntry {
    void *key;
    union {
        void *val;
        uint64_t u64;
        int64_t s64;
        double d;
    } v;
    struct dictEntry *next;   /* 下一个冲突元素 */
};
```

注意 `v` 是一个 union——**值可以直接存 64 位整数或浮点数，不必额外分配内存**。这和上一篇 robj 用指针存整数是同一个思路：**能塞进指针就别再 malloc**。

---

## 四、关键流程：一次插入触发的完整 rehash

现在跟着一条 `SET k v` 走完扩容流程。

### 4.1 第一步：判断要不要扩容

每次插入前，都会调用 `_dictExpandIfNeeded`：

```c
// src/dict.c
static int _dictExpandIfNeeded(dict *d)
{
    /* 正在 rehash 就不重复触发 */
    if (dictIsRehashing(d)) return DICT_OK;

    /* 空表，先扩到初始大小 */
    if (DICTHT_SIZE(d->ht_size_exp[0]) == 0)
        return dictExpand(d, DICT_HT_INITIAL_SIZE);

    if (!dictTypeExpandAllowed(d))
        return DICT_OK;

    /* 触发条件 */
    if ((dict_can_resize == DICT_RESIZE_ENABLE &&
         d->ht_used[0] >= DICTHT_SIZE(d->ht_size_exp[0])) ||
        (dict_can_resize != DICT_RESIZE_FORBID &&
         d->ht_used[0] / DICTHT_SIZE(d->ht_size_exp[0]) > dict_force_resize_ratio))
    {
        return dictExpand(d, d->ht_used[0] + 1);
    }
    return DICT_OK;
}
```

两个条件，满足其一就扩容：

| 条件 | 含义 | 什么时候发生 |
|---|---|---|
| `used >= size` | **负载因子 ≥ 1** | 正常扩容（每个桶平均已有一个元素） |
| `used / size > 5` | **负载因子 > 5** | 强制扩容（`dict_force_resize_ratio = 5`） |

第二个条件值得注意：如果当前**不能扩容**（比如正在 fork 做持久化，见 R5），但冲突已经很严重（平均每个桶超过 5 个元素），仍然要强制扩容——因为查找已经严重退化了。

### 4.2 第二步：分配新表，但不搬数据

```c
// src/dict.c（dictExpand 简化）
int _dictExpand(dict *d, unsigned long size, int *rehash) {
    ...
    /* 新表大小取 2 的幂 */
    signed char new_ht_size_exp = _dictNextExp(size);

    /* 分配新表，什么都不搬 */
    dictEntry **new_ht_table;
    unsigned long new_ht_used;
    ...
    /* 如果已经在 rehash，只是换成更大的新表 */
    if (dictIsRehashing(d)) {
        d->ht_size_exp[1] = new_ht_size_exp;
        d->ht_used[1] = new_ht_used;
        d->ht_table[1] = new_ht_table;
        ...
        return DICT_OK;
    }

    /* 首次扩容：把旧表挪到 [0]，新表放到 [1] */
    d->ht_size_exp[1] = new_ht_size_exp;
    d->ht_used[1] = new_ht_used;
    d->ht_table[1] = new_ht_table;
    d->rehashidx = 0;          /* 从这里开始迁移 */
    ...
}
```

**注意 `d->rehashidx = 0` 这一行。**

它不是"马上迁移"，只是把游标放在起点。**此刻两张表并存，但一个元素都还没搬。**

这是整个方案的核心：**扩容的开销被拆成"分配新表"（O(1) 级别，虽然 memset 是 O(size)）和"迁移元素"（分散到后续每次操作）。**

### 4.3 第三步：每次操作捎带迁移一点

真正的迁移发生在 `dictRehash`：

```c
// src/dict.c
int dictRehash(dict *d, int n) {
    int empty_visits = n*10;
    unsigned long s0 = DICTHT_SIZE(d->ht_size_exp[0]);
    unsigned long s1 = DICTHT_SIZE(d->ht_size_exp[1]);
    ...

    while(n-- && d->ht_used[0] != 0) {
        dictEntry *de, *nextde;

        /* 跳过空桶，但最多跳过 n*10 个，避免长时间空转 */
        while(d->ht_table[0][d->rehashidx] == NULL) {
            d->rehashidx++;
            if (--empty_visits == 0) return 1;
        }
        de = d->ht_table[0][d->rehashidx];

        /* 把这个桶里的所有元素搬到新表 */
        while(de) {
            uint64_t h;
            nextde = dictGetNext(de);
            void *key = dictGetKey(de);

            if (d->ht_size_exp[1] > d->ht_size_exp[0]) {
                /* 扩容：重新计算哈希 */
                h = dictHashKey(d, key) & DICTHT_SIZE_MASK(d->ht_size_exp[1]);
            } else {
                /* 缩容：表大小是 2 的幂，直接掩码即可 */
                h = d->rehashidx & DICTHT_SIZE_MASK(d->ht_size_exp[1]);
            }
            .../* 挂到新表 */
        }
        d->rehashidx++;
    }
    ...
}
```

几个精妙之处：

**① `empty_visits = n*10` 的防呆**

如果连续遇到大量空桶，`while` 会一直自增 `rehashidx` 而不干活。加上这个上限，**保证单次调用不会耗时过久**。

**② 参数 `n` 是"要迁移几个桶"**

`n` 通常很小（一次操作只迁 1 个桶），这就是"渐进"的含义。

**③ 缩容时不需要重新哈希**

扩容时表大小变了，哈希值的掩码变了，要重算。但缩容时，因为大小都是 2 的幂，**大表的索引直接掩码就能得到小表索引**，不用重算哈希——这是一个很好的优化。

### 4.4 第四步：查找要查两张表

迁移期间，一个 key 可能在旧表也可能在新表，所以查找必须遍历两张：

```c
// src/dict.c
dictEntry *dictFind(dict *d, const void *key)
{
    dictEntry *he;
    uint64_t h, idx, table;

    if (dictSize(d) == 0) return NULL;
    if (dictIsRehashing(d)) _dictRehashStep(d);   /* 顺便迁移一步 */

    h = dictHashKey(d, key);
    for (table = 0; table <= 1; table++) {
        idx = h & DICTHT_SIZE_MASK(d->ht_size_exp[table]);
        he = d->ht_table[table][idx];
        while(he) {
            void *he_key = dictGetKey(he);
            if (key == he_key || dictCompareKeys(d, key, he_key))
                return he;
            he = dictGetNext(he);
        }
        if (!dictIsRehashing(d)) return NULL;   /* 没在 rehash，不用查第二张 */
    }
    return NULL;
}
```

关键的两行：

- `if (dictIsRehashing(d)) _dictRehashStep(d);` —— **每次查找都顺手迁移一步**
- `if (!dictIsRehashing(d)) return NULL;` —— 不在 rehash 时只查第一张表，避免无谓开销

**这就是"摊销"的落地方式：不是定时任务去搬，而是把搬砖的活摊派给每一次正常操作。**

### 4.5 第五步：什么时候结束

当 `ht_used[0]` 归零（旧表搬空），rehash 完成：

- 把 `ht_table[1]` 提升为 `ht_table[0]`
- `ht_table[1]` 置空
- `rehashidx = -1`

之后又回到"单表"状态。

---

## 五、设计取舍：用复杂度换平滑

### 5.1 换来了什么

| 指标 | 一次性 rehash | 渐进式 rehash |
|---|---|---|
| 最大停顿 | **O(N)**，可能秒级 | **O(1)**，微秒级 |
| 总耗时 | 相同 | 相同（甚至略多，因为要查两张表） |
| 实现复杂度 | 低 | **高**（每个操作都要考虑双表） |

**核心是"把延迟从一次巨大的尖峰，摊平成无数个小尖峰"。** 总工作量没有减少，但用户感知的延迟完全不同。

### 5.2 牺牲了什么

**① 每个操作都变慢了一点**

迁移期间，查找要可能查两张表，删除要判断在哪张表。这是持续的、轻微的性能损耗。

**② 内存峰值翻倍**

迁移期间同时存在两张表。如果原表是 1GB，峰值可能到 1.5GB（新表是旧表的两倍，但旧表在缩小）。

**③ 代码复杂度陡增**

每个操作（find/add/delete/iterate）都要处理双表逻辑。`dictFind` 那个 `for (table = 0; table <= 1; table++)` 循环就是这个代价的具象化。

### 5.3 什么时候会"暂停"rehash

`pauserehash` 字段就是干这个的。某些场景下必须暂停：

```c
// 典型场景：正在 fork 做 RDB/AOF 持久化
// 因为 fork 依赖 COW，大量内存写入会放大页复制开销
```

这也是为什么 Redis 有个全局开关 `dict_can_resize`，取值三档：

| 取值 | 含义 |
|---|---|
| `DICT_RESIZE_ENABLE` | 正常扩容 |
| `DICT_RESIZE_AVOID` | 尽量避免（负载因子 < 5 时不扩） |
| `DICT_RESIZE_FORBID` | 禁止扩容 |

服务端在执行 `fork()` 期间会把它设为 `DICT_RESIZE_AVOID`，**避免在持久化时新增大量内存分配**。

### 5.4 缩容：不是一直涨

当元素被大量删除后，表会浪费大量桶空间。Redis 会在服务端的定期任务里检查：

```c
// server.c：cron 中调用
// 如果 used / size < 10%，就缩容
```

和扩容一样，缩容也是渐进式的，走同一套 `rehashidx` 机制。

---

## 六、生产视角：dict 相关的四个真实问题

### 6.1 big key 的 Hash 结构

`HSET` 存的数据，在元素少时用 **listpack**（紧凑数组），超过阈值才转 dict：

```conf
# redis.conf
hash-max-listpack-entries 128
hash-max-listpack-value 64
```

超过 128 个字段，或单个字段值超过 64 字节，就转成 dict。**转成 dict 后内存占用会显著上升**（每个 entry 有指针开销）。

### 6.2 rehash 期间的内存峰值

扩容时新表是旧表的两倍。如果你监控到内存突然翻倍又回落，很可能就是 dict 在扩容。

```bash
INFO memory
# used_memory_peak 与 used_memory 的差值可以反映
```

**规划容量时，要按"扩容峰值"而不是"稳态大小"来算。**

### 6.3 大量 key 过期导致的抖动

过期字典本身也是 dict。当大量 key 同时过期，`activeExpireCycle` 会集中删除，如果期间触发了 rehash 缩容，会有额外的 CPU 开销。

### 6.4 用 SCAN 而不是 KEYS

`KEYS` 会遍历整张表（O(N)），在 rehash 期间还要遍历两张表，**阻塞时间翻倍**。

`SCAN` 用的是**反向二进制迭代**算法，**即使在 rehash 期间也能保证不遗漏、不重复**——这也是为什么 SCAN 的游标是个"看起来很奇怪"的大整数。

---

### 6.5 负载因子怎么算，为什么要盯它

扩容只看一个比值：

```
负载因子 = ht_used[0] / DICTHT_SIZE(ht_size_exp[0])
        = 元素数 / 桶数量
```

它直接决定链表的平均长度，也就决定了查找的退化程度：

| 负载因子 | 平均链长 | 实际表现 |
|---|---|---|
| 0.5 | 0.5 | 桶大量空闲，内存浪费 |
| 1.0 | 1.0 | Redis 的扩容触发点 |
| 3.0 | 3.0 | 查找开始明显变慢 |
| > 5.0 | > 5 | 强制扩容阈值，再涨就不可接受 |

**为什么上限定在 5 而不是 2？** 因为强制扩容是"兜底"手段——正常情况下应该在 1.0 就扩了。只有不能扩容（比如 fork 期间）才会让负载因子涨到 5 以上，此时宁可承担扩容代价，也不能让查找继续退化。

### 6.6 一个大 Hash 的完整生命周期

把前文的机制串起来，看 `HSET user:1000 field1 v1 ...` 在数据增长时经历了什么：

| 阶段 | 底层结构 | 触发条件 | 内存特征 |
|---|---|---|---|
| 刚创建 | listpack | 字段数 ≤ 128 且每个值 ≤ 64 字节 | 极紧凑，无指针开销 |
| 第一次转型 | dict（小表） | 超过 `hash-max-listpack-entries` 或单个值超长 | 每个 entry 有指针，内存跳涨 |
| 持续增长 | dict 扩容 | 负载因子 ≥ 1 | 分配两倍表，渐进迁移 |
| 大量删除 | dict 缩容 | 负载因子 < 0.1（定期任务触发） | 表缩回，释放内存 |

**这就是为什么"大 Hash 很危险"**：一次字段数超限，就会从 listpack 转成 dict，内存可能翻几倍；之后每次扩容又有一次峰值。运维时看到某个 key 的内存突然跳变，多半就是这个转型。

---

## 七、横向对比与面试映射

### 7.1 Redis dict vs Java HashMap vs ConcurrentHashMap

| 维度 | Redis dict | Java HashMap | ConcurrentHashMap |
|---|---|---|---|
| 扩容方式 | **渐进式**，分多次 | 一次性 rehash | 一次性 rehash（分桶迁移） |
| 扩容停顿 | O(1) 每次操作 | O(N) 一次 | 较长 |
| 并发安全 | 单线程，不需要 | 不安全 | 分段/CAS |
| 冲突处理 | 链地址法 | 链表 + 红黑树（8 个转） | 链表 + 红黑树 |

Java 8 的 `HashMap` 也做了一点优化：**红黑树化**（链表超过 8 个转红黑树），解决极端冲突下的查找退化。Redis 没有做这个，因为它的 dict 在正常负载下冲突不会那么严重，而且**单线程下更在乎代码简洁**。

### 7.2 面试怎么答："Redis 的 dict 扩容会阻塞吗"

**及格**：
> 不会。Redis 用的是渐进式 rehash，扩容时分多次迁移，每次操作只迁移一小部分。

**良好**：
> Redis 的 dict 有两张表 `ht_table[0]` 和 `ht_table[1]`，扩容时新表放在 [1]，用 `rehashidx` 记录迁移进度。每次增删改查操作都会顺带迁移一步，把 O(N) 的开销摊到多次操作上。

**优秀**：
> 完整机制是这样的：
>
> 1. **触发条件**：负载因子 ≥ 1 时扩容，> 5 时强制扩容（`dict_force_resize_ratio = 5`）
> 2. **渐进方式**：`dictRehash(d, n)` 每次迁移 n 个桶，`_dictRehashStep` 在每次操作时调用
> 3. **查找兜底**：`dictFind` 要遍历两张表，未在 rehash 时只查第一张
> 4. **防呆设计**：`empty_visits = n*10` 限制单次空转，避免遇到大量空桶时卡住
> 5. **暂停机制**：`pauserehash` 字段，以及全局 `dict_can_resize` 三档开关，fork 持久化期间会降级为 `DICT_RESIZE_AVOID`
>
> 代价是迁移期间内存峰值可能翻倍，且每个操作都略慢——但**总工作量不变，只是把延迟尖峰摊平了**。

### 7.2.1 一个反问：为什么不学 Java 用红黑树

Java 8 的 `HashMap` 在链表长度超过 8 时会转成红黑树，把最坏查找从 O(N) 降到 O(logN)。Redis **没有**做这件事，原因有三：

**① Redis 的负载因子守得很严**

Java 的默认负载因子是 0.75，但也允许用户调高；Redis 则一过 1.0 就扩容，超过 5 强制扩容。**在这么严格的扩容策略下，链表几乎不会变长**，红黑树的收益自然就小。

**② 红黑树的内存开销不可忽视**

每个红黑树节点要额外存颜色、左右指针、父指针。Redis 的 dictEntry 已经尽量精简（`union` 存值），**为了一个很少发生的最坏情况引入大量额外字段，不划算**。

**③ 单线程下最坏情况不会"雪崩"**

Java 的 `HashMap` 在多线程下如果链表过长，多个线程同时遍历会严重拖慢整个应用。Redis 是单线程，**即使某次查找退化，影响的也只是这一次请求**，且扩容策略会很快把负载因子拉回来。

这三点共同说明一个原则：**优化要针对真实分布，而不是理论最坏情况。** Redis 选择了"把正常情况做到极致"，而不是"给最坏情况打补丁"。

### 7.3 追问："那扩容时内存会翻倍吗"

> 会。新表大小至少是旧表的两倍，迁移期间两张表并存。所以容量规划要按峰值算。
>
> 但有个补偿：旧表在迁移过程中逐渐变空，实际峰值通常达不到严格的 2 倍。

---

## 八、写在最后

回到最初的问题：**Redis 的哈希表为什么不会卡顿？**

答案不是"它更快"，而是**"它把卡顿切碎了"**。

一次性 rehash 是**一个 500 毫秒的尖峰**；渐进式 rehash 是**五十万个 1 微秒的抖动**。对于延迟敏感的系统，这完全是两种体验。

而这个设计的成本，全在"让数据结构在很长一段时间内处于中间状态"——**两张表并存、每个操作都要考虑双表、内存峰值翻倍**。

这是一种典型的**用结构复杂度换运行时的平滑性**。它不聪明，甚至有点笨拙（谁愿意让哈希表长期处于半迁移状态？），但它**极其有效**。

下一篇：**R5 · RDB 持久化——fork、COW 与快照的真相**。你会看到 Redis 如何用操作系统的写时复制，绕开"fork 会复制整个进程内存"这个看似致命的问题。

---

*本文源码引用自 Redis 7.2.0（tag `2962227`）的 `src/dict.h`、`src/dict.c`。函数名以该版本为准。*
