# Redis 源码深挖 ②/12 · SDS、robj 与编码转换：一个字符串的四种活法

**在 Redis 里执行 `SET k 12345`，存进内存的东西和你想象的不一样——它不是一段文字，而是一个"伪装成指针的整数"。字符串是 Redis 最基础的类型，也是最能体现省内存设计的类型。**

![redisObject 与四种编码](02-SDS与编码转换-figs/fig1-encodings.png)

> **系列说明**
>
> 「Redis 源码深挖」第 2 篇（共 12 篇，核心篇）。上一篇讲了 Redis 的单线程与事件循环，本篇进入数据结构的第一个底层：字符串。
>
> **源码版本**：Redis 7.2.0（tag `2962227`）。涉及 `src/sds.h`、`src/sds.c`、`src/object.c`、`src/t_string.c`、`src/server.h`。

---

## 一、先说人话：为什么不用 C 的字符串

C 语言里的字符串就是 `char *`，以 `\0` 结尾。理论上 Redis 直接用就行，为什么还要自己造一个 SDS（Simple Dynamic String）？

因为 C 字符串有四个致命问题，而 Redis 全都要面对：

| 问题 | C 字符串 | 后果 |
|---|---|---|
| **获取长度要遍历** | `strlen()` 是 O(N) | Redis 频繁需要长度，每次都扫一遍不可接受 |
| **不能存二进制** | `\0` 被当作结束符 | 图片、序列化数据里含 `\0`，直接截断 |
| **缓冲区溢出** | `strcat` 不检查容量 | 每次拼接都可能越界 |
| **每次修改都重分配** | 没有冗余空间 | `APPEND` 一千次 = 一千次 malloc |

SDS 就是针对这四点设计的。而且它做得比"够用"更细——**为了省几个字节，把头部结构拆成了五种**。

---

## 二、背景：内存是 Redis 最贵的资源

Redis 是内存数据库。一台 32GB 的机器，能装多少数据，直接决定了成本。

官方做过大量内存优化，而字符串是最值得优化的对象：

- Redis 的 key **全部**是字符串
- 五种数据类型里，最常用的 string 本身就是字符串
- list/set/zset/hash 的元素，最终也可能以字符串形式存在

所以字符串省 1 字节，全库就可能省几个 GB。

理解这一点，才能理解后面那些"看起来很奇怪"的设计：

- 为什么 SDS 有五种头部？
- 为什么短字符串要把它和对象"焊"在一起？
- 为什么纯数字不存字符串，而是存成整数？

**每一个奇怪的设计，背后都是内存账本。**

---

## 三、核心数据结构：SDS 的五种头

### 3.1 先看最标准的 sdshdr8

```c
// src/sds.h
struct __attribute__ ((__packed__)) sdshdr8 {
    uint8_t len;        /* 已用长度 */
    uint8_t alloc;      /* 分配的总容量（不含头和结尾 \0） */
    unsigned char flags;/* 低 3 位存类型，高 5 位未使用 */
    char buf[];         /* 柔性数组，真正的数据 */
};
```

三个关键点：

1. **`len` 字段**：`O(1)` 拿到长度，解决 C 字符串第一个问题
2. **`alloc` 字段**：记录了总容量，拼接时先比较 `len + addlen` 和 `alloc`，不用每次都 realloc
3. **`buf[]` 是柔性数组**：数据紧跟在头后面，一次 malloc 同时分配头和内容

而 `\0` 结尾仍然保留——**这样 SDS 可以直接传给 C 的 `printf`、`strcmp` 等函数**，兼容性免费。

### 3.2 五种头：为了省那几个字节

```c
// src/sds.h
#define SDS_TYPE_5  0   /* 5 位存长度，最长 31，无 len/alloc 字段 */
#define SDS_TYPE_8  1   /* uint8_t len/alloc，最长 255 */
#define SDS_TYPE_16 2   /* uint16_t，最长 65535 */
#define SDS_TYPE_32 3   /* uint32_t，最长 4GB */
#define SDS_TYPE_64 4   /* uint64_t，最长 2^64 */
#define SDS_TYPE_MASK 7
```

对比一下头部大小（64 位系统）：

| 类型 | 头部大小 | 容量上限 | 用在哪 |
|---|---|---|---|
| sdshdr5 | **1 字节** | 31 | 极短的、不再修改的 key |
| sdshdr8 | 3 字节 | 255 | 绝大多数短字符串 |
| sdshdr16 | 5 字节 | 65535 | 中等长度 |
| sdshdr32 | 9 字节 | 4GB | 长文本、大 value |
| sdshdr64 | 17 字节 | 极大 | 罕见 |

**如果统一用 sdshdr64，每个字符串要多花 16 字节。** 假设一个业务有 1000 万个 key，光头部就浪费 160MB。

对于长度只有几个字符的 key（比如 `user:1:name`），1 字节的 sdshdr5 比 17 字节的 sdshdr64 省了 94%。

### 3.3 sdshdr5 的特殊之处

`sdshdr5` 没有 `len` 和 `alloc` 字段——它的长度直接塞进 `flags` 的高 5 位：

```c
// src/sds.h
#define SDS_TYPE_5_LEN(f) ((f)>>SDS_TYPE_BITS)
```

代价是：**它无法记录空闲空间，所以不适合追加操作**。一旦需要 `APPEND`，就得升级成更大类型。

Redis 的策略很实际：**sdshdr5 只用于创建后基本不再修改的短 key**。

### 3.4 扩容策略：翻倍 + 阈值

当 `APPEND` 空间不够时，走 `_sdsMakeRoomFor`：

```c
// src/sds.c
sds _sdsMakeRoomFor(sds s, size_t addlen, int greedy) {
    size_t avail = sdsavail(s);
    size_t len, newlen, reqlen;
    char type, oldtype = s[-1] & SDS_TYPE_MASK;

    /* 空间够就直接返回，不折腾 */
    if (avail >= addlen) return s;

    len = sdslen(s);
    reqlen = newlen = (len+addlen);

    if (greedy == 1) {
        if (newlen < SDS_MAX_PREALLOC)   /* SDS_MAX_PREALLOC = 1MB */
            newlen *= 2;                  /* 小于 1MB，直接翻倍 */
        else
            newlen += SDS_MAX_PREALLOC;   /* 超过 1MB，每次加 1MB */
    }

    type = sdsReqType(newlen);

    /* 追加场景绝不用 type 5，因为它记不住空闲空间 */
    if (type == SDS_TYPE_5) type = SDS_TYPE_8;
    ...
}
```

这是典型的**倍增扩容**：小字符串翻倍，大字符串线性增长（每次 +1MB）。

为什么大字符串不翻倍？假如一个 100MB 的 value 翻倍成 200MB，瞬间多占 100MB 内存，可能直接触发 OOM。**线性增长把单次分配的风险控制住了。**

注意：扩容后如果类型变了（比如 sdshdr8 → sdshdr16），**不能 realloc**，因为头部大小变了，必须 malloc 新内存再 memcpy。这就是源码里那个 `if (oldtype==type)` 分支的原因。

---

## 四、关键流程：一个字符串如何"变形"

SDS 只是底层存储。上层还有一个 `redisObject` 包装，它决定了"用什么方式存"。

### 4.1 redisObject 结构

```c
// src/server.h（简化）
typedef struct redisObject {
    unsigned type:4;        /* 数据类型：string/list/hash/set/zset */
    unsigned encoding:4;    /* 编码方式：决定底层怎么存 */
    unsigned lru:LRU_BITS;  /* LRU 时间或 LFU 计数 */
    int refcount;           /* 引用计数 */
    void *ptr;              /* 指向真正的数据 */
} robj;
```

**`type` 和 `encoding` 是分开的**——这是理解 Redis 内存优化的钥匙。

- `type` 是"你看到的"：这是个字符串
- `encoding` 是"实际存的"：它可能是 SDS、整数值、甚至压缩编码

### 4.2 字符串的三种编码

```c
// 三种编码
OBJ_ENCODING_INT      /* 整数值，存在 ptr 里 */
OBJ_ENCODING_EMBSTR   /* robj 和 SDS 在同一块内存 */
OBJ_ENCODING_RAW      /* robj 和 SDS 分开分配 */
```

### 4.3 编码一：INT —— 整数伪装成指针

先看最极端的优化。当你执行 `SET k 12345`：

```c
// src/object.c
robj *createStringObjectFromLongLongWithOptions(long long value, int flag) {
    robj *o;

    if (value >= 0 && value < OBJ_SHARED_INTEGERS && flag == LL2STROBJ_AUTO) {
        o = shared.integers[value];      /* 共享整数对象，直接复用 */
    } else {
        if ((value >= LONG_MIN && value <= LONG_MAX) && flag != LL2STROBJ_NO_INT_ENC) {
            o = createObject(OBJ_STRING, NULL);
            o->encoding = OBJ_ENCODING_INT;
            o->ptr = (void*)((long)value);   /* 值直接塞进指针！ */
        } else {
            ...
        }
    }
    return o;
}
```

注意这一行：

```c
o->ptr = (void*)((long)value);
```

**`ptr` 本来用来存地址，这里直接存了数值本身。** 因为 `ptr` 是 8 字节，一个 `long long` 也是 8 字节——正好装得下。

这意味着 `SET k 12345` 的存储开销：

- 一个 `robj`：16 字节（4+4+4+4 加上指针）
- **0 字节的 SDS**（因为根本没创建）

对比存成普通字符串（`robj` + `sdshdr8` + 5 字节内容），省了一大截。

### 4.4 编码二：共享整数 0–9999

```c
// src/server.h
#define OBJ_SHARED_INTEGERS 10000
```

Redis 启动时会预先创建 0 到 9999 共一万个 `robj`，存在 `shared.integers[]` 数组里。

当你要存 `123`，直接 `shared.integers[123]` 拿来用，**引用计数 +1，零分配**。

```c
if (value >= 0 && value < OBJ_SHARED_INTEGERS && flag == LL2STROBJ_AUTO) {
    o = shared.integers[value];
}
```

这一万个对象的成本是固定的（10000 × 16 字节 ≈ 160KB），但只要你存了超过一万个这样的值，就赚回来了。

**这也解释了为什么 `SET k 9999` 和 `SET k 10000` 的内存占用不同**——后者超出了共享范围，要单独分配。

### 4.5 编码三：EMBSTR —— 把对象和字符串焊在一起

长度 ≤ 44 的非数字字符串，用 EMBSTR：

```c
// src/object.c
#define OBJ_ENCODING_EMBSTR_SIZE_LIMIT 44

robj *createStringObject(const char *ptr, size_t len) {
    if (len <= OBJ_ENCODING_EMBSTR_SIZE_LIMIT)
        return createEmbeddedStringObject(ptr,len);
    else
        return createRawStringObject(ptr,len);
}
```

`createEmbeddedStringObject` 的关键是：**一次 malloc，同时分配 robj 和 sdshdr，数据紧挨着放**。

对比 RAW（两次 malloc）：

| 编码 | 内存分配次数 | robj 与数据的关系 |
|---|---|---|
| EMBSTR | **1 次** | 连续内存，同一 cache line 附近 |
| RAW | 2 次 | 两块分离的内存 |

好处有两个：

1. **省一次 malloc 的开销**（malloc 本身有元数据开销）
2. **对 CPU 缓存友好**——读 robj 时数据很可能已经在 cache 里了

**为什么是 44 字节？** 因为一次 malloc 分配 64 字节最划算（jemalloc 的 size class）。rjobj 16 字节 + sdshdr8 头 3 字节 + `\0` 1 字节 = 20 字节，剩 44 字节给内容。

这个数字是**根据分配器特性反推出来的**，不是拍脑袋。

### 4.6 编码四：RAW —— 大字符串

超过 44 字节，走 RAW：robj 和 SDS 分别 malloc。

```c
robj *createRawStringObject(const char *ptr, size_t len) {
    return createObject(OBJ_STRING,sdsnewlen(ptr,len));
}
```

### 4.7 运行时转换：tryObjectEncoding

上面说的是**创建时**的编码。但字符串还会在**执行命令时**被再次编码——这是最容易被忽略的一环。

```c
// src/object.c
robj *tryObjectEncodingEx(robj *o, int try_trim) {
    long value;
    sds s = o->ptr;
    size_t len;

    /* 只处理字符串 */
    serverAssertWithInfo(NULL,o,o->type == OBJ_STRING);

    /* 只有 RAW / EMBSTR 才需要处理，已经是 INT 的直接返回 */
    if (!sdsEncodedObject(o)) return o;

    /* 共享对象不能编码，它可能被用在奇怪的地方 */
    if (o->refcount > 1) return o;

    /* 第一步：能不能转成整数？ */
    len = sdslen(s);
    if (len <= 20 && string2l(s,len,&value)) {
        if ((server.maxmemory == 0 ||
            !(server.maxmemory_policy & MAXMEMORY_FLAG_NO_SHARED_INTEGERS)) &&
            value >= 0 && value < OBJ_SHARED_INTEGERS)
        {
            decrRefCount(o);
            return shared.integers[value];      /* 用小整数共享对象 */
        } else {
            if (o->encoding == OBJ_ENCODING_RAW) {
                sdsfree(o->ptr);
                o->encoding = OBJ_ENCODING_INT;
                o->ptr = (void*) value;         /* 原地转成整数编码 */
                return o;
            } else if (o->encoding == OBJ_ENCODING_EMBSTR) {
                decrRefCount(o);
                return createStringObjectFromLongLongForValue(value);
            }
        }
    }

    /* 第二步：短字符串尝试转 EMBSTR */
    if (len <= OBJ_ENCODING_EMBSTR_SIZE_LIMIT) {
        robj *emb;
        if (o->encoding == OBJ_ENCODING_EMBSTR) return o;
        emb = createEmbeddedStringObject(s,sdslen(s));
        decrRefCount(o);
        return emb;
    }

    /* 第三步：都失败了，至少把多余的分配空间裁掉 */
    if (try_trim)
        trimStringObjectIfNeeded(o, 0);

    return o;
}
```

三个判断的顺序很重要：

1. **先试整数**（`len <= 20` 且能解析）——最省
2. **再试 EMBSTR**（`len <= 44`）——次省
3. **都不行就 trim**——至少别浪费

`len <= 20` 这个门槛也有讲究：`long long` 最大 20 位数字（含符号），超过 20 字符**不可能是合法整数**，直接跳过解析，省一次字符串转换的开销。

### 4.8 一个细节：为什么有 maxmemory 时不共享整数

```c
if ((server.maxmemory == 0 ||
    !(server.maxmemory_policy & MAXMEMORY_FLAG_NO_SHARED_INTEGERS)) && ...)
```

因为**共享对象的 `robj` 只有一份，但 LRU/LFU 字段也只有一份**。

如果 1000 个 key 都指向 `shared.integers[123]`，那么 `robj` 里那个 `lru` 字段只能记录"最后一次访问"，无法区分是哪个 key。这会让 LRU 淘汰算法失灵。

所以当启用 LRU/LFU 淘汰策略时，Redis 会关闭整数共享——**用一点内存换淘汰算法的正确性**。

---

## 五、设计取舍：省内存的代价

### 5.1 五种头带来的复杂度

每次操作 SDS，都要先读 `flags` 判断类型，再分发到对应分支：

```c
// src/sds.h
static inline size_t sdslen(const sds s) {
    unsigned char flags = s[-1];
    switch(flags&SDS_TYPE_MASK) {
        case SDS_TYPE_5: return SDS_TYPE_5_LEN(flags);
        case SDS_TYPE_8: return SDS_HDR(8,s)->len;
        case SDS_TYPE_16: return SDS_HDR(16,s)->len;
        ...
    }
}
```

`sdshdr5` 甚至没有独立的 `len` 字段，需要从 `flags` 位移取出。

**这是用代码复杂度换内存**。如果只有一种头，这段代码会简单得多。

### 5.2 编码转换不是"免费升级"

`tryObjectEncoding` 在每次写命令时都会跑。虽然判断很快（几次整数比较），但：

- 大字符串每次都要走完三个判断
- 转换本身要 malloc/free

所以 Redis 很克制：**只对"可能被读很多次的值"做编码**。key 通常只做轻量编码，因为 key 很少被反复读取。

### 5.3 编码可能"降级"

`APPEND k 1` 会强制把 `k` 从 INT 或 EMBSTR 转成 RAW：

```bash
SET k 123          # INT 编码，极省
APPEND k "456"     # 变成 RAW，因为结果不再是合法整数
```

**一次 APPEND 就可能让内存占用翻几倍。** 这是很多人不知道的坑。

同理，`GETRANGE`、`SETBIT` 这类读操作在特定情况下也会导致编码变化。

### 5.4 怎么查看当前的编码

```bash
SET k 12345
OBJECT ENCODING k
# "int"

SET k1 "hello world"
OBJECT ENCODING k1
# "embstr"

SET k2 "a string longer than forty-four characters......"
OBJECT ENCODING k2
# "raw"

SET k3 10000
OBJECT ENCODING k3
# "int"，但不再是共享对象
```

`OBJECT ENCODING` 是排查内存问题的第一命令。

---

## 六、生产视角：四个真实问题

### 6.1 大字符串是内存炸弹

一个 10MB 的 string value，在 Redis 里实际占用可能是：

- RAW 编码：10MB + 头部
- **如果用了 APPEND 增长**：可能翻倍到 20MB（倍增策略）

建议单个 value 控制在 **10KB 以内**。超过就考虑：

- 拆成多个 key（`big:1`、`big:2`…）
- 用 hash 分字段存
- 压缩后再存（但要注意 CPU 开销）

### 6.2 数字字符串不一定是 INT

```bash
SET k 12345          # int 编码 ✓
SET k "12345"        # 也是 int 编码 ✓（Redis 会尝试解析）
SET k 12345abc       # embstr 或 raw ✗
SET k 00012345       # 前导零，无法解析成整数 → embstr
```

**前导零、空格、小数点都会让它无法走 INT 编码。**

### 6.3 共享整数的坑

```bash
SET k1 100
SET k2 100
# 两个 key 指向同一个 shared.integers[100]
# 但 OBJECT REFCOUNT 会显示 2+
```

共享整数是**只读**的。任何修改操作（`APPEND`、`SETRANGE`）都会触发**写时复制**——先复制一份，再改。

### 6.4 内存碎片与 mem_allocator

SDS 的倍增扩容、EMBSTR 的 44 字节魔数，都强依赖 jemalloc 的 size class。

```bash
INFO memory
# mem_fragmentation_ratio: 1.2  ← 正常
# mem_fragmentation_ratio: 1.8  ← 碎片严重，考虑重启或 ACTIVE DEFRAG
```

如果换用 libc malloc，这些调优会退化——**官方推荐 jemalloc 不是没有原因的**。

---

## 七、横向对比与面试映射

### 7.1 Redis SDS vs Go strings vs Java String

| 维度 | Redis SDS | Go string | Java String |
|---|---|---|---|
| 长度获取 | O(1)（len 字段） | O(1)（len 字段） | O(1)（length 字段） |
| 可变性 | 可变（append 原地扩展） | 不可变 | 不可变 |
| 二进制安全 | ✅ | ✅ | ✅ |
| 小字符串优化 | EMBSTR（44B） | SSO（编译器级） | compact strings（JDK9+，Latin-1） |
| 数字特化 | INT 编码 + 共享整数 | 无 | 无 |

三者的一个共同点：**都不再是 C 那种 `\0` 结尾的裸字符串**。长度字段几乎是所有现代实现的标配。

### 7.2 面试怎么答："Redis 字符串底层是什么"

**及格**：
> Redis 字符串底层是 SDS，不是 C 字符串。SDS 有 len 和 alloc 字段，能 O(1) 取长度、支持二进制安全、避免缓冲区溢出。

**良好**：
> SDS 有五种头部（sdshdr5/8/16/32/64），按字符串长度自动选择，节省头部开销。还有预分配策略：小于 1MB 时翻倍，大于 1MB 时每次加 1MB。

**优秀**：
> 完整的存储链是 `robj` + `SDS`。robj 里有 `encoding` 字段，字符串有三种编码：
> - **INT**：数字直接存进 ptr 指针，零 SDS 分配
> - **EMBSTR**：robj 和 SDS 一次 malloc，44 字节以内，对 cache 友好
> - **RAW**：两次 malloc，大字符串
>
> 还有共享整数优化：0-9999 预创建，复用对象。但启用 LRU/LFU 时会关闭共享，因为共享对象无法记录每个 key 的访问时间。

### 7.3 追问："APPEND 会有什么影响"

> 取决于当前编码：
> - INT 编码的字符串被 APPEND 后，结果不再是合法整数，**会降级成 RAW**
> - RAW 字符串扩容时，小于 1MB 翻倍，大于 1MB 每次加 1MB
>
> 所以对同一个 key 反复 APPEND，内存占用会膨胀。生产上应该用 `SET` 一次性写入，而不是累加。

---

### 6.5 一组仓库层面能直接验证的容量账

把前面的机制折算成"存 100 万个 key，每个 key 是短字符串"，三种方案的实际差异大致如下：

| 存储方式 | 单个 key 开销 | 100 万 key 合计 | 备注 |
|---|---|---|---|
| INT 编码（值在 0~9999） | ≈ 16 字节 robj，且与他人共享 | 几乎为 0 增量 | 共享对象只有一份 |
| INT 编码（值超出共享范围） | ≈ 16 字节 robj | ≈ 15 MB | 无 SDS，无内容分配 |
| EMBSTR（≤ 44 字节） | ≈ 16 + 3 + 内容 + 1 字节 | ≈ 25–60 MB | 一次 malloc |
| RAW（> 44 字节） | ≈ 16 + 8 头 + 内容 | ≈ 90 MB 起 | 两次 malloc，有元数据开销 |

这张表是估算，不是 benchmark——但量级关系是可靠的：**同样的业务数据，仅仅因为值是不是纯数字、是不是超过 44 字节，内存占用能差 3 倍以上。**

### 6.6 一个容易被忽略的连锁反应：编码影响淘汰行为

启用 LRU/LFU 淘汰策略时 Redis 会关闭整数共享。这带来一个反直觉的结论：

**同一份数据，在"不设 maxmemory"和"设了 maxmemory 用 allkeys-lru"两种配置下，内存占用可能差一截。**

原因：不设 maxmemory 时大量小整数复用共享对象，内存极少；设了 maxmemory + LRU 后，每个 key 都要独立 robj 才能记录自己的访问时间，共享失效。

---

## 附：编码速查表

### A.1 编码判定顺序

| 顺序 | 条件 | 结果编码 |
|---|---|---|
| 1 | 能解析为整数，且 0 ≤ v < 10000，未启用 LRU/LFU | 共享整数 |
| 2 | 能解析为整数，其他情况 | INT（值存进 `ptr`） |
| 3 | 长度 ≤ 44 | EMBSTR（一次 malloc） |
| 4 | 其他 | RAW（两次 malloc） |

### A.2 常见误判场景

| 你输入的值 | 你以为的编码 | 实际编码 | 原因 |
|---|---|---|---|
| `12345` | EMBSTR | INT | 纯数字自动转整数 |
| `0123` | INT | EMBSTR | 前导零不是合法整数表示 |
| `+123` | INT | EMBSTR | `+` 号不被接受 |
| `123` 后 `APPEND "4"` | INT | RAW | 结果不再能当作整数 |
| 45 字节字符串 | EMBSTR | RAW | 超过 44 字节阈值 |

### A.3 排查命令

```bash
# 查看某个 key 的编码
OBJECT ENCODING mykey

# 查看引用计数（共享整数会 > 1）
OBJECT REFCOUNT mykey

# 扫描内存分布，按编码类型统计
redis-cli --memkeys

# 找出最大的 key
redis-cli --bigkeys

# 看整体内存与碎片
INFO memory
```

其中 `OBJECT ENCODING` 是最值得记住的一条——它能在三秒内告诉你"这个 key 到底占了多少钱"。

---

## 八、写在最后

一个字符串，Redis 给了它四种活法：

- **INT**：我其实是数字，指针就是我的值
- **共享整数**：我和一万个兄弟共用一具躯壳
- **EMBSTR**：我和对象焊在一起，省一次 malloc
- **RAW**：我很长，只能用常规方式

这四种活法的背后，是同一个问题：**内存是 Redis 最贵的资源，每一字节都要省**。

而省的方式非常"务实"——不是发明新算法，而是**吃透分配器的行为**（jemalloc 的 64 字节 size class 推出 44 的魔数），**吃透 CPU 缓存**（EMBSTR 让对象和数据挨着放），**吃透业务模式**（数字占大头，所以特化整数）。

这种"从硬件特性和使用分布倒推设计"的思路，比任何花哨的算法都更有工程价值。

下一篇：**R3 · dict 与 rehash——Redis 的哈希表为什么不会卡顿**。你会看到 Redis 如何处理"扩容时不能停"这个经典难题，以及 10 亿 key 的 dict 是怎么做到扩容期间依然 O(1) 响应的。

---

*本文源码引用自 Redis 7.2.0（tag `2962227`）的 `src/sds.h`、`src/sds.c`、`src/object.c`、`src/server.h`。函数名以该版本为准。*
