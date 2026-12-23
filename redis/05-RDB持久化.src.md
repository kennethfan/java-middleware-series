# Redis 源码深挖 ④/12 · RDB 持久化：fork、COW 与快照的真相

**把 20GB 内存的数据写成磁盘快照，期间还要继续对外服务、不能停。最直觉的做法是"复制一份再慢慢写"，但 20GB 的复制本身就是一次长暂停。Redis 的解法是——不复制，只 fork。**

> **系列说明**
>
> 「Redis 源码深挖」第 4 篇（共 12 篇，核心篇）。前一篇讲了 dict 的渐进式 rehash，结尾提到 `fork` 期间要暂停扩容。本篇就来讲这个 `fork`——RDB 持久化。
>
> **源码版本**：Redis 7.2.0（tag `2962227`），涉及 `src/rdb.c`、`src/rdb.h`。

---

## 一、先说人话：一个看似无解的需求

Redis 要做快照，面临一个矛盾：

- **快照必须是"某一瞬间"的完整状态**，否则存下来的数据自相矛盾（比如 A 已经扣款，B 还没到账）
- **服务不能停**，不能为了拍快照把写请求拦住

于是有个很自然的想法：**先把整个内存复制一份，让副本慢慢写盘，主进程继续服务。**

问题在于复制的代价：

| 数据量 | memcpy 耗时（约 10GB/s） | 影响 |
|---|---|---|
| 1GB | ~100ms | 可接受 |
| 10GB | ~1s | 明显卡顿 |
| 50GB | ~5s | **灾难级中断** |

对于一个要求毫秒级响应的中间件，**任何一次全量复制都是不可接受的。**

Redis 的答案是：不复制。

它调用了操作系统的一个能力——`fork()`。而它依赖的底层原理，是**写时复制（Copy-On-Write）**。

---

## 二、背景：fork 到底做了什么

### 2.1 fork 不复制内存，只复制页表

很多人有个误解，以为 `fork()` 会把父进程的内存完整复制一份。实际上在 Linux 上并非如此：

`fork()` 创建的子进程，**一开始和父进程共享全部物理内存页**，内核只是把页表复制了一份（页表比数据小得多），并把两边内存页都标记为**只读**。

所以：

| 数据量 | 页表大小（约 64 位系统每页 4KB） | fork 耗时 |
|---|---|---|
| 1GB | ~2MB | 亚毫秒级 |
| 50GB | ~100MB | 仍在毫秒级 |

**fork 本身的成本与数据量关系不大**，主要在页表复制。这就绕开了 memcpy 的线性开销。

### 2.2 读时共享，写时复制

标记为只读之后，一旦有进程要写某个页：

1. 触发缺页中断（page fault）
2. 内核复制这个页，给写的一方一份私有副本
3. 双方的页表分别指向各自的物理页

**只有被写过的页才会真正复制。** 没被修改的页，父子进程永远共享。

这就是 Copy-On-Write 的全部含义。

### 2.3 对 Redis 意味着什么

Redis 做快照时：

1. 父进程 fork 出子进程
2. 子进程**看到的是 fork 那一刻的完整数据视图**（因为共享页，且它不会去改）
3. 子进程慢慢遍历、序列化、写盘
4. 父进程继续处理请求

**问题在于第 4 步**：父进程每处理一个写请求，就可能触发一次页复制。父进程写得越猛，COW 复制的页就越多，内存占用也就越高。

这就是 RDB 的核心代价，也是本文后面要重点讨论的东西。

---

## 三、核心流程：一次 BGSAVE 的完整路径

### 3.1 入口：rdbSaveBackground

```c
// src/rdb.c
int rdbSaveBackground(int req, char *filename, rdbSaveInfo *rsi, int rdbflags) {
    pid_t childpid;

    if (hasActiveChildProcess()) return C_ERR;
    server.stat_rdb_saves++;

    server.dirty_before_bgsave = server.dirty;
    server.lastbgsave_try = time(NULL);

    if ((childpid = redisFork(CHILD_TYPE_RDB)) == 0) {
        int retval;

        /* 子进程：执行真正的保存 */
        redisSetProcTitle("redis-rdb-bgsave");
        redisSetCpuAffinity(server.bgsave_cpulist);
        retval = rdbSave(req, filename,rsi,rdbflags);
        if (retval == C_OK) {
            sendChildCowInfo(CHILD_INFO_TYPE_RDB_COW_SIZE, "RDB");
        }
        exitFromChild((retval == C_OK) ? 0 : 1);
    } else {
        /* 父进程：立即返回，继续服务 */
        if (childpid == -1) {
            server.lastbgsave_status = C_ERR;
            serverLog(LL_WARNING,"Can't save in background: fork: %s",
                strerror(errno));
            return C_ERR;
        }
        serverLog(LL_NOTICE,"Background saving started by pid %ld",(long) childpid);
        server.rdb_save_time_start = time(NULL);
        server.rdb_child_type = RDB_CHILD_TYPE_DISK;
        return C_OK;
    }
}
```

三个关键点：

**① `hasActiveChildProcess()` 的前置检查**

同一时刻只允许一个后台子进程。因为多个 fork 会导致 COW 开销叠加，内存可能失控。

**② 父进程几乎立刻返回**

`fork` 之后父进程只做了几件事：记录时间、设置状态、写日志。**然后立刻回到事件循环继续处理请求**。真正的耗时工作全在子进程。

**③ `sendChildCowInfo`**

子进程结束时会报告自己的 COW 内存增量。这个数字会出现在 `INFO` 的 `rdb_last_cow_size` 里——**这是排查内存问题最重要的指标之一**，后面生产视角会讲。

### 3.2 子进程：rdbSave

```c
// src/rdb.c（简化）
int rdbSaveRio(int req, rio *rdb, int *error, int rdbflags, rdbSaveInfo *rsi) {
    char magic[10];
    uint64_t cksum;
    long key_counter = 0;
    int j;

    if (server.rdb_checksum)
        rdb->update_cksum = rioGenericUpdateChecksum;

    /* 魔数：REDIS0011 */
    snprintf(magic,sizeof(magic),"REDIS%04d",RDB_VERSION);
    if (rdbWriteRaw(rdb,magic,9) == -1) goto werr;

    /* 辅助字段：版本、时间戳、redis-ver、used-mem 等 */
    if (rdbSaveInfoAuxFields(rdb,rdbflags,rsi) == -1) goto werr;

    /* 遍历所有数据库 */
    for (j = 0; j < server.dbnum; j++) {
        if (rdbSaveDb(rdb, j, rdbflags, &key_counter) == -1) goto werr;
    }

    /* EOF 标记 */
    if (rdbSaveType(rdb,RDB_OPCODE_EOF) == -1) goto werr;

    /* CRC64 校验和 */
    cksum = rdb->cksum;
    memrev64ifbe(&cksum);
    if (rioWrite(rdb,&cksum,8) == 0) goto werr;
    return C_OK;
}
```

RDB 文件结构非常清晰：

```
+---------------------------+
| "REDIS0011" (9 字节魔数)   |
+---------------------------+
| AUX 字段（版本/时间/内存）  |
+---------------------------+
| SELECTDB 0                |
|   若干 key-value 对        |
| SELECTDB 1                |
|   若干 key-value 对        |
+---------------------------+
| EOF (0xFF)                |
+---------------------------+
| CRC64 校验和 (8 字节)      |
+---------------------------+
```

`RDB_VERSION 11` 是 7.2 的格式版本，写在魔数里——**这是 Redis 保证向后兼容的方式**：低版本无法读取高版本文件，会明确报错而不是解析出错误数据。

### 3.3 每个 key 怎么存：三层优化

序列化单个字符串时，Redis 会依次尝试三种方式（`rdbSaveRawString`）：

```c
ssize_t rdbSaveRawString(rio *rdb, unsigned char *s, size_t len) {
    int enclen;
    ssize_t n, nwritten = 0;

    /* ① 先试整数编码：11 字节以内 */
    if (len <= 11) {
        unsigned char buf[5];
        if ((enclen = rdbTryIntegerEncoding((char*)s,len,buf)) > 0) {
            if (rdbWriteRaw(rdb,buf,enclen) == -1) return -1;
            return enclen;
        }
    }

    /* ② 再试 LZF 压缩：20 字节以上才值得 */
    if (server.rdb_compression && len > 20) {
        n = rdbSaveLzfStringObject(rdb,s,len);
        if (n == -1) return -1;
        if (n > 0) return n;
        /* 返回 0 表示压不动，走原始存储 */
    }

    /* ③ 原样存储 */
    ...
}
```

**为什么要设这两个阈值？**

**11 字节**：`long long` 最大是 20 位数字，但 RDB 的整数编码只支持 INT8/16/32 三种（最大 5 字节前缀 + 数据），所以限制在 11 字节。超过就走其他编码。

**20 字节**：源码注释写得很直白——"under 20 bytes it is unable to compress even aaaaaaaaaaaaaaaaaa"。太短的字符串，LZF 的压缩元数据开销就抵消了收益。

这两种优化都直接扣回内存：**一个存着 `12345` 的 key，在 RDB 里可能只占几个字节**。

### 3.4 四种 RDB 字符串编码

```c
// src/rdb.h
#define RDB_ENC_INT8 0        /* 8 bit signed integer */
#define RDB_ENC_INT16 1       /* 16 bit signed integer */
#define RDB_ENC_INT32 2       /* 32 bit signed integer */
#define RDB_ENC_LZF 3         /* string compressed with FASTLZ */
```

对应四种存储方式：整数编码（3 种位宽）+ LZF 压缩 + 原始存储。**加载时根据编码标志反序列化**，这部分在 `rdbLoadObject` 里。

---

## 四、关键问题：COW 到底有多贵

这是全文最需要理解清楚的一节。

### 4.1 COW 的成本取决于写入量，不是数据总量

这是最反直觉的一点：

| 场景 | 数据量 | 子进程期间父进程写入量 | 实际 COW 内存 |
|---|---|---|---|
| 读多写少 | 20GB | 10MB | **约 10MB** |
| 持续高写入 | 20GB | 5GB | **约 5GB** |
| 极端写入 | 20GB | 20GB（全改） | **最多 20GB** |

**COW 复制的页数，等于父进程在子进程运行期间被修改过的页数。** 和数据总量无关，和写入量正相关。

![fork 与写时复制](05-RDB持久化-figs/fig1-fork-cow.png)

如果父进程在这段时间里没写任何数据，COW 开销接近 0——这是 Redis 为什么敢用 fork 的根本原因。

### 4.2 页粒度放大了开销

COW 的复制单位是**内存页（通常 4KB）**，不是单个 key。

举个例子：

- 一个 100 字节的小 key，被修改一次
- 但它所在的 4KB 页会被**整页复制**

**所以修改 1 字节和修改 4KB，COW 开销是一样的。** 如果你的 key 很小且分散在不同页，修改 1000 个 key 可能导致 4MB 的 COW 复制（1000 页）。

反过来，如果多个 key 挤在同一页里，修改它们只触发一次复制。

### 4.3 jemalloc 的影响

Redis 默认用 jemalloc，它按 size class 分配（8B/16B/32B/...直到几 MB）。

大对象（如一个 1MB 的 string）会占据多个连续页，**修改它的任何一部分都可能触发多个页的复制**。

这也解释了为什么 Redis 建议单个 value 不要太大——**不仅是内存浪费，还会放大 COW 开销**。

### 4.4 一个实际估算

假设：
- 数据 10GB
- BGSAVE 耗时 5 秒
- 期间写入 QPS 2000，每次写入平均触发 1 页复制

那么 COW 增量约为：
```
2000 × 5 × 4KB = 40MB
```

看起来不多。但如果写入是**随机的、分散在不同的页**，且每页只改一点——那实际复制量就是 40MB 的页，而不是"40MB 的数据"。**页粒度会让实际开销显著高于数据量。**

反过来，如果写入集中（比如都写同一批大 key），COW 可能反而更省，因为重复修改同一页只复制一次。

---

## 五、设计取舍

### 5.1 换来了什么

| 指标 | 全量复制方案 | fork + COW |
|---|---|---|
| 快照时的停顿 | 与数据量线性相关（秒级） | 亚毫秒级 |
| 内存峰值 | 至少 2 倍 | 1 倍 + COW 增量 |
| 实现复杂度 | 需要多线程或双缓冲 | 依赖操作系统 |

**核心收益是"停顿与数据量解耦"。** 无论 1GB 还是 100GB，fork 的停顿都差不多。

### 5.2 牺牲了什么

**① 内存可能翻倍**

上面算过，极端写入场景下 COW 增量可能接近数据总量。这是 RDB 最常被诟病的点。

**② 子进程占用 CPU 和 IO**

子进程遍历全量数据、压缩、写盘，这些都要消耗资源，虽然不阻塞主线程，但会影响整体吞吐。

**③ fork 本身在小内存机器上也不便宜**

虽然页表复制比数据复制快得多，但 100GB 数据仍需要复制约 200MB 页表，在内存紧张的机器上可能触发 swap。

### 5.3 为什么不用多线程替代 fork

一个自然的疑问：为什么不用多线程去遍历数据，而是 fork？

因为**多线程无法获得"某一瞬间的一致视图"**。

如果用线程，主线程在持续修改数据，工作线程遍历时可能读到半新半旧的状态。要保证一致，就得加锁——**这又回到了"阻塞主线程"的原点**。

fork 的巧妙之处在于：**子进程天然拥有一份冻结的视图，不需要任何锁。** 这是操作系统免费送的原子性。

---

## 六、生产视角：四个真实问题

### 6.1 关注 rdb_last_cow_size

```bash
INFO persistence
# rdb_last_cow_size: 123456789
# rdb_last_bgsave_status: ok
# rdb_last_bgsave_time_sec: 5
```

`rdb_last_cow_size` 就是上一次 BGSAVE 期间 COW 增加的字节数。

**判断标准**：

- 远小于 used_memory：健康
- 接近或超过 used_memory：写入太猛，考虑调整策略

### 6.2 内存规划要按峰值算

如果你的数据是 10GB，且写入活跃，**准备 15GB 甚至 20GB** 才安全。因为 BGSAVE 期间的 COW 增量会叠加在原有数据上。

这也是很多线上事故的根因：平时内存 60%，一次 BGSAVE 就 OOM 了。

### 6.3 控制 BGSAVE 频率

```conf
# 自动触发条件：900 秒内至少 1 次修改 / 300 秒内 10 次 / 60 秒内 10000 次
save 900 1
save 300 10
save 60 10000

# 关闭自动 RDB（只用 AOF 或手动触发）
# save ""
```

如果写入非常频繁，可以**降低 BGSAVE 频率**，用 AOF 兜底。

### 6.4 fork 失败的处理

```bash
INFO stats
# latest_fork_usec: 1234    ← fork 耗时（微秒）
```

如果这个值很大（比如超过 100ms），说明页表复制耗时过长，可能是内存过大或系统开启了 THP（透明大页）。

**THP 会显著放大 COW 开销**——因为大页（2MB）比普通页（4KB）复制成本高得多。生产环境通常建议关闭 THP：

```bash
echo never > /sys/kernel/mm/transparent_hugepage/enabled
```

---

## 六点五、RDB 的适用场景

不是所有场景都适合 RDB。

| 场景 | 是否适合 | 理由 |
|---|---|---|
| 冷备、灾备 | ✅ 很适合 | 快照体积小、恢复快 |
| 主从全量同步 | ✅ 必须 | 复制依赖 RDB |
| 数据可容忍丢失 | ✅ 适合 | RDB 是间隔快照，可能丢最后一次 |
| 要求数据零丢失 | ❌ 不适合 | 需要 AOF |
| 内存紧张且写密集 | ⚠️ 谨慎 | COW 可能撑爆内存 |

**RDB + AOF 混合持久化**（Redis 4.0+）是更常见的选择：AOF 保证数据安全，RDB 加快重启速度。这部分留到 R6 展开。

---

### 6.5 加载：启动时的另一半故事

写快照只是 RDB 的一半，另一半是**启动时加载**。这里有几个容易踩的点：

**① 加载是阻塞的**

Redis 启动时会读取 RDB 文件并重建整个数据集。**这段时间服务不可用**——10GB 数据可能需要几十秒到几分钟。

这也是"RDB 恢复快"说法的准确含义：**快是相对 AOF 而言**，不是真的瞬间可用。

**② 加载时不做渐进式处理**

和 rehash 不同，RDB 加载是一次性的。为了加速，Redis 在加载完成后会按 `RDB_OPCODE_RESIZEDB` 里的提示，**直接把哈希表扩到合适大小**，避免加载后立刻触发大量 rehash。

这就是 RDB 文件里那个 `RESIZEDB` 操作码的用途——**用磁盘换启动时间**。

**③ 文件损坏默认拒绝启动**

如果 CRC64 校验失败，Redis 默认拒绝启动。这在生产上可能导致"数据文件损坏 → 起不来 → 无法恢复"的连锁事故。

可以考虑的应对：

```conf
# 关闭校验（不推荐，会掩盖数据损坏）
rdbchecksum no
```

更稳妥的做法是**保留多份备份 + 定期 `BGSAVE` 后校验**，而不是关掉校验。

**④ 临时文件机制**

`rdbSave` 不是直接写目标文件，而是先写 `temp-<pid>.rdb`，成功后原子 `rename`。

**这保证了：即使写盘中途崩溃，原 RDB 文件仍然完整。** 代价是需要双倍磁盘空间（新旧文件并存的一瞬间）。

---

## 七、横向对比与面试映射

### 7.1 RDB vs AOF

| 维度 | RDB | AOF |
|---|---|---|
| 存储内容 | 数据快照 | 写命令日志 |
| 文件体积 | 小（压缩后） | 大 |
| 恢复速度 | **快** | 慢 |
| 数据安全性 | 可能丢一段时间 | 可配置到每秒/每条 |
| 对主线程影响 | fork + COW | fork（rewrite 时）+ 写盘 |

### 7.2 面试怎么答："RDB 为什么 fork 不会阻塞"

**及格**：
> fork 会创建一个子进程，子进程负责写盘，主进程继续服务，所以不阻塞。

**良好**：
> fork 时操作系统用写时复制（COW），父子进程共享内存页。只有内存被修改时才真正复制，所以 fork 本身很快，不随数据量线性增长。

**优秀**：
> 分三层说：
>
> 1. **fork 很快**：复制的是页表而非数据，100GB 数据的页表也就百 MB 级，耗时可控制在毫秒级。
> 2. **COW 成本取决于写入量**：子进程运行期间，父进程每修改一页就复制一页。所以读多写少的场景几乎零开销。
> 3. **代价是内存峰值**：写密集时 COW 增量可能接近数据总量，要按峰值规划内存。用 `rdb_last_cow_size` 监控，关闭 THP 避免大页放大复制成本。
>
> 另外要注意：同一时刻只能有一个后台子进程（`hasActiveChildProcess` 检查），多个 fork 会导致 COW 叠加。

---

## 八、写在最后

RDB 的设计精髓，不在于它自己写了多少代码，而在于**它把问题交给了操作系统**。

"如何在不阻塞的情况下拿到一致的内存快照"——这在应用层几乎无解（需要锁或者双缓冲）。但操作系统早就提供了一个工具：`fork()` + `COW`。

Redis 只是意识到：**我需要的不是"复制数据"，而是"一个不会被修改的视图"**，而这恰好是 `fork` 免费提供的。

代价是内存峰值和 COW 开销，但这两种代价都是**有界的、可预测的**：与写入量成正比，而不是与数据总量成正比。

这也给了一个通用的设计启示：**遇到"需要一致快照"的问题，先想想操作系统有没有现成的原语。** 有时候最优雅的解法，是让别人替你做。

下一篇：**R11 · Cluster 集群——16384 个槽与 gossip 协议**（Redis 核心篇最后一篇）。你会看到 Redis 如何用去中心化的方式协调几十个节点，以及为什么是 16384 这个"奇怪"的数字。

---

*本文源码引用自 Redis 7.2.0（tag `2962227`）的 `src/rdb.c`、`src/rdb.h`。函数名以该版本为准。*
