# Redis 源码深挖 ⑦/12 · AOF 持久化：三种写回策略与 rewrite

**RDB 是"定时拍照"，AOF 是"全程录像"。拍照会把两次闪光之间发生的事全部丢掉，录像不会。但"录"也有代价——每条命令都要写磁盘，文件越录越大，怎么在安全、性能和磁盘空间之间找到平衡？**

> **系列说明**
>
> 「Redis 源码深挖」第 7 篇（扩展篇第 2 篇）。前一篇讲了 RDB，本篇讲另一半：**AOF（Append Only File）**。两者共同构成 Redis 的持久化体系。
>
> **源码版本**：Redis 7.2.0（tag `2962227`），涉及 `src/aof.c`、`src/config.c`、`src/server.h`、`src/server.c`。

---

## 一、先说人话：为什么 RDB 不够

假设你的业务每秒 1000 次写入，RDB 配置的是"每 60 秒至少 10000 次修改就快照"。

那么在两次快照之间的 60 秒内，如果机器突然断电，**这 60 秒里的 6 万次写入全部丢失**。

对缓存来说，这或许能接受（数据可以从数据库重建）；但对"账本"类业务，丢 1 分钟的数据可能是事故。

**AOF 的思路完全不同：不截图，记流水账。**

每执行一条写命令（`SET`、`LPUSH`、`HSET`……），就把这条命令的文本追加到文件末尾。重启时，**把整个文件从头到尾重放一遍**，数据就恢复回来了。

这个思路很朴素，但有三个问题必须回答：

1. **什么时候写文件？** 每条命令都写太慢，攒着写又可能丢数据
2. **什么时候刷到磁盘？** 写了 ≠ 落盘（操作系统还有页缓存）
3. **文件越录越大怎么办？** 10 亿条 `INCR` 记录，重放要多久

这三个问题，就是本篇的主角：**写回策略、fsync 策略、Rewrite。**

---

## 二、背景：`appendfsync` 三个选项

AOF 的"写"分两层：先 `write()` 把数据交给操作系统页缓存，再 `fsync()` 把缓存刷到磁盘。**只有 fsync 完成，数据才算真正落盘。**

Redis 提供三种策略：

```c
// src/server.h
#define AOF_FSYNC_NO 0
#define AOF_FSYNC_ALWAYS 1
#define AOF_FSYNC_EVERYSEC 2
```

```conf
# redis.conf
appendfsync everysec   # 默认值
```

| 策略 | 行为 | 宕机最多丢多少 | 性能影响 |
|---|---|---|---|
| `no` | 只 write，fsync 交给操作系统 | 可能几十秒（由 OS 决定） | 几乎无影响 |
| `everysec` | 每秒在后台线程 fsync 一次 | 约 1 秒 | 小 |
| `always` | 每条命令执行完都 fsync | 最多丢最后一条（甚至不丢） | 大 |

```c
// src/config.c（默认值）
createEnumConfig("appendfsync", NULL, MODIFIABLE_CONFIG,
    aof_fsync_enum, server.aof_fsync, AOF_FSYNC_EVERYSEC, NULL, updateAppendFsync),
```

**默认是 `everysec`**。这个折中选择很典型：

- `always` 太慢：每次写都等磁盘，QPS 会被磁盘 IOPS 卡死
- `no` 太危险：fsync 时机完全不可控，宕机可能丢几十秒数据
- `everysec` 最多丢 1 秒的写入，**用"每秒一次的异步 fsync"把延迟隐藏到后台**

另外，`appendonly` 默认是 **no**——也就是说默认不开 AOF，需要显式配置：

```c
// src/config.c
createBoolConfig("appendonly", NULL, MODIFIABLE_CONFIG | DENY_LOADING_CONFIG,
    server.aof_enabled, 0, NULL, updateAppendonly),
```

---

## 三、核心数据结构：缓冲区 + 多部分文件

![AOF 的三种写回策略与多部分结构](06-AOF持久化-figs/fig1-aof.png)

### 3.1 写命令先进缓冲区

命令执行完不会直接写盘，而是先追加到内存缓冲区：

```c
// src/server.h（AOF 相关状态，简化）
sds aof_buf;            /* 待写入 AOF 的缓冲区 */
int aof_fd;             /* 当前 INCR 文件的 fd */
int aof_state;          /* AOF_OFF / AOF_ON / AOF_WAIT_REWRITE */
```

```c
// src/server.h
#define AOF_OFF 0
#define AOF_ON 1
#define AOF_WAIT_REWRITE 2
```

`aof_buf` 是一个 sds 字符串，里面按 RESP 协议格式堆着最近执行的所有写命令。真正写到磁盘发生在事后的事件循环里（见第四章）。

### 3.2 7.0 的多部分 AOF

Redis 7.0 做了一次大改：**AOF 不再是单个 `appendonly.aof` 文件，而是一个目录 + 一个 manifest（清单）文件**。

```
appendonlydir/
├── appendonly.aof.manifest        ← 清单，记录有哪些文件
├── appendonly.aof.1.base.rdb      ← BASE：某次 rewrite 的基准快照
├── appendonly.aof.2.incr.aof      ← INCR：增量命令
└── appendonly.aof.3.incr.aof      ← INCR：增量命令
```

清单文件是纯文本，每行描述一个文件：

```
# AOF manifest 示例（aof.c 注释里的格式）
file appendonly.aof.2.base.rdb seq 2 type b
file appendonly.aof.1.incr.aof seq 1 type h
file appendonly.aof.2.incr.aof seq 2 type h
file appendonly.aof.3.incr.aof seq 3 type h
file appendonly.aof.4.incr.aof seq 4 type i
file appendonly.aof.5.incr.aof seq 5 type i
```

三类文件各有分工：

```c
// src/server.h
typedef enum {
    AOF_FILE_TYPE_BASE  = 'b', /* BASE file */
    AOF_FILE_TYPE_HIST  = 'h', /* HISTORY file */
    AOF_FILE_TYPE_INCR  = 'i', /* INCR file */
} aof_file_type;
```

| 类型 | 含义 | 生命周期 |
|---|---|---|
| **BASE** | 最近一次 rewrite 的基准（RDB 或 AOF 格式） | 至多一个，排在最前 |
| **INCR** | rewrite 之后的所有增量命令 | 可以多个，按 seq 排序 |
| **HISTORY** | 上一次 rewrite 留下的旧 BASE/INCR | 确认成功后自动清理 |

**为什么拆成多个文件？** 旧版单文件模式下，rewrite 期间父进程的新写入要缓存在内存里的 `aof_rewrite_buf` 中——数据量大时可能吃掉几 GB 内存。拆成多文件后，**fork 之前先打开一个新的 INCR 文件**，父进程的新写入直接落到新文件里，完全不需要内存缓冲（见 4.2）。

代价是：恢复时要按 manifest 顺序加载，逻辑比单文件复杂；另外磁盘上会出现多个文件，运维需要看 manifest 而不是单看一个 .aof。

---

## 四、关键流程：从命令到磁盘

### 4.1 一次写命令的落盘路径

大致流程：

1. 命令执行（如 `SET k v`）成功后，`feedAppendOnlyFile()` 把该命令按 RESP 格式追加到 `server.aof_buf`
2. 主循环进入下一次 `epoll_wait` 前，调用 `beforeSleep()` → `flushAppendOnlyFile(0)`
3. `flushAppendOnlyFile` 把 `aof_buf` 写入 AOF 文件，并按策略决定是否 fsync

### 4.2 flushAppendOnlyFile：三种策略的实现

```c
// src/aof.c（关键分支）
void flushAppendOnlyFile(int force) {
    ...
    /* 缓冲区为空时，everysec/always 仍可能需要对上一轮数据补 fsync */
    if (sdslen(server.aof_buf) == 0) {
        if (server.aof_fsync == AOF_FSYNC_EVERYSEC && ...) goto try_fsync;
        else if (server.aof_fsync == AOF_FSYNC_ALWAYS && ...) goto try_fsync;
        else return;
    }

    /* everysec：若上一次后台 fsync 还没完成，最多推迟 2 秒再写 */
    if (server.aof_fsync == AOF_FSYNC_EVERYSEC && !force) {
        if (sync_in_progress) {
            if (server.aof_flush_postponed_start == 0) {
                server.aof_flush_postponed_start = server.unixtime;
                return;
            } else if (server.unixtime - server.aof_flush_postponed_start < 2) {
                return;   /* 等 fsync 完成，最多等 2 秒 */
            }
            server.aof_delayed_fsync++;
        }
    }

    /* 写入文件（不是 fsync） */
    nwritten = aofWrite(server.aof_fd, server.aof_buf, sdslen(server.aof_buf));
    ...
try_fsync:
    /* no-appendfsync-on-rewrite：rewrite 子进程在跑时不 fsync，避免磁盘争抢 */
    if (server.aof_no_fsync_on_rewrite && hasActiveChildProcess())
        return;

    if (server.aof_fsync == AOF_FSYNC_ALWAYS) {
        /* 每条命令都刷盘；失败直接退出（契约：已回复的写必须已落盘） */
        if (redis_fsync(server.aof_fd) == -1) { ... exit(1); }
    } else if (server.aof_fsync == AOF_FSYNC_EVERYSEC &&
               server.unixtime > server.aof_last_fsync) {
        if (!sync_in_progress) {
            aof_background_fsync(server.aof_fd);   /* 丢给 bio 线程 */
        }
        server.aof_last_fsync = server.unixtime;
    }
}
```

三个值得注意的细节：

**① everysec 的 fsync 是后台线程做的**

`aof_background_fsync()` 把 fsync 任务丢给 `bio.c` 的后台线程（`BIO_AOF_FSYNC`），**主线程不阻塞**。这是 everysec 性能好的根本原因。

**② fsync 卡住时，最多推迟 2 秒**

如果后台 fsync 还在进行，新数据先攒在缓冲区，最多等 2 秒。超过 2 秒就强制写盘并记一次 `aof_delayed_fsync`——**宁可冒一点风险，也不能让缓冲区无限涨**。

**③ always 失败直接退出**

`always` 模式下 write 或 fsync 失败会 `exit(1)`。因为已经回复客户端"写成功"了，数据却没落盘——继续跑下去就是欺骗用户，干脆停掉。

### 4.3 Rewrite：文件越录越大怎么办

AOF 文件会一直膨胀：100 万次 `INCR counter` 就是 100 万条记录，但实际状态只是"counter=1000000"。

Rewrite 的做法是：**fork 一个子进程，把当前内存数据"压缩"成一个新的基准文件**。

```c
// src/server.c（自动 rewrite 触发条件）
if (server.aof_state == AOF_ON &&
    !hasActiveChildProcess() &&
    server.aof_rewrite_perc &&
    server.aof_current_size > server.aof_rewrite_min_size)
{
    long long base = server.aof_rewrite_base_size ?
        server.aof_rewrite_base_size : 1;
    long long growth = (server.aof_current_size*100/base) - 100;
    if (growth >= server.aof_rewrite_perc && !aofRewriteLimited()) {
        serverLog(LL_NOTICE,"Starting automatic rewriting of AOF on %lld%% growth",growth);
        rewriteAppendOnlyFileBackground();
    }
}
```

两个默认阈值：

```c
// src/config.c
createIntConfig("auto-aof-rewrite-percentage", NULL, MODIFIABLE_CONFIG,
    ..., server.aof_rewrite_perc, 100, ...);
createOffTConfig("auto-aof-rewrite-min-size", NULL, MODIFIABLE_CONFIG,
    ..., server.aof_rewrite_min_size, 64*1024*1024, ...);
```

**文件相对上次 rewrite 后增长超过 100%（翻倍），且总大小超过 64MB，就自动触发 rewrite。**

Rewrite 的后台实现：

```c
// src/aof.c
int rewriteAppendOnlyFileBackground(void) {
    pid_t childpid;

    if (hasActiveChildProcess()) return C_ERR;

    /* 先打开一个新的 INCR 文件，父进程后续写入直接进新文件 */
    flushAppendOnlyFile(1);
    if (openNewIncrAofForAppend() != C_OK) {
        server.aof_lastbgrewrite_status = C_ERR;
        return C_ERR;
    }
    server.stat_aof_rewrites++;
    if ((childpid = redisFork(CHILD_TYPE_AOF)) == 0) {
        char tmpfile[256];
        /* 子进程：把当前内存数据写成临时 BASE 文件 */
        redisSetProcTitle("redis-aof-rewrite");
        snprintf(tmpfile,256,"temp-rewriteaof-bg-%d.aof", (int) getpid());
        if (rewriteAppendOnlyFile(tmpfile) == C_OK) {
            sendChildCowInfo(CHILD_INFO_TYPE_AOF_COW_SIZE, "AOF rewrite");
            exitFromChild(0);
        } else {
            exitFromChild(1);
        }
    } else {
        /* 父进程：立即返回，继续服务 */
        server.aof_rewrite_scheduled = 0;
        server.aof_rewrite_time_start = time(NULL);
        return C_OK;
    }
}
```

**fork 之前先 `openNewIncrAofForAppend()`** 是 7.x 多部分 AOF 的关键：子进程写 BASE 的同时，父进程的新命令进入新的 INCR 文件。两者互不干扰，**不需要旧版 `aof_rewrite_buf` 的内存缓冲**。

子进程写完临时文件后，父进程在 `backgroundRewriteDoneHandler` 里完成收尾：把临时文件改名为正式 BASE、更新 manifest、把旧的 BASE/INCR 标为 HISTORY 并清理。

### 4.3.1 rewrite 失败会退避，不会疯狂重试

如果 rewrite 连续失败，Redis 不会一直傻重试，而是指数退避：

```c
// src/aof.c
#define AOF_REWRITE_LIMITE_THRESHOLD    3
#define AOF_REWRITE_LIMITE_MAX_MINUTES  60 /* 1 hour */

int aofRewriteLimited(void) {
    ...
    if (server.stat_aofrw_consecutive_failures < AOF_REWRITE_LIMITE_THRESHOLD) {
        next_delay_minutes = 0;
        next_rewrite_time = 0;
        return 0;
    }
    ...
    next_delay_minutes = (next_delay_minutes == 0) ? 1 : (next_delay_minutes * 2);
    if (next_delay_minutes > AOF_REWRITE_LIMITE_MAX_MINUTES)
        next_delay_minutes = AOF_REWRITE_LIMITE_MAX_MINUTES;
    next_rewrite_time = server.unixtime + next_delay_minutes * 60;
    return 1;
}
```

**连续失败 3 次后触发限制**，延迟时间从 1 分钟开始翻倍：1、2、4、8、16……最长 60 分钟。期间手动执行 `BGREWRITEAOF` 仍然可以绕过限制立即尝试。

这个退避很必要：磁盘满时若每个 cron 周期都尝试 rewrite，只会反复失败、刷爆日志。

### 4.4 混合持久化：`aof-use-rdb-preamble`

AOF 的 BASE 文件默认用 **RDB 格式**，而不是 AOF 命令格式：

```c
// src/config.c
createBoolConfig("aof-use-rdb-preamble", NULL, MODIFIABLE_CONFIG,
    server.aof_use_rdb_preamble, 1, NULL, NULL),
```

```c
// src/aof.c（rewrite 写 BASE 时）
if (server.aof_use_rdb_preamble) {
    int error;
    if (rdbSaveRio(SLAVE_REQ_NONE,&aof,&error,RDBFLAGS_AOF_PREAMBLE,NULL) == C_ERR) {
        errno = error;
        goto werr;
    }
}
```

为什么这么设计？RDB 格式**加载快、体积小**，AOF 命令格式**可读但恢复慢**。混合持久化取两者之长：

- BASE 文件用 RDB（加载快、省空间）
- 后面的 INCR 文件用 AOF 命令（只追加、实时）

重启时先加载 BASE（快），再回放 INCR（少）。这也是 Redis 官方推荐的组合。

---

## 五、设计取舍

### 5.1 三种 fsync 策略的比较

| 策略 | 数据安全 | 性能 | 适用场景 |
|---|---|---|---|
| `always` | 最好 | 差（每次写都等磁盘） | 几乎不推荐，除非数据绝对不能丢且 QPS 低 |
| `everysec` | 最多丢 1 秒 | 好 | **默认，绝大多数场景** |
| `no` | 最差（取决于 OS） | 最好 | 能接受丢较多数据的缓存类 |

**`everysec` 的精髓是"把 fsync 放到后台线程"**：主线程只负责 write() 到页缓存，真正的磁盘刷写由 bio 线程异步完成。这样主线程的延迟几乎不受磁盘 IO 影响。

### 5.2 Rewrite 的代价

和 RDB 的 fork 一样，rewrite 也要 fork 子进程，**同样有 COW 开销**（写入多时内存峰值翻倍）。

另外：

- **子进程写 BASE 期间的 IO 压力**：磁盘带宽被占，可能影响主线程的 `aof_buf` 写入
- **rewrite 期间的 fsync 策略**：`no-appendfsync-on-rewrite yes` 时，rewrite 期间不 fsync，避免磁盘争抢，但可能丢更多数据

### 5.3 为什么默认不开 AOF

`appendonly` 默认是 `no`，原因：

1. **开启 AOF 有性能代价**（虽然 everysec 影响很小，但仍有 write + fsync 开销）
2. **大多数场景 RDB + 混合持久化已经够用**
3. **Redis 把自己定位为"缓存"**，可以接受数据丢失

**但在生产环境，如果你不能接受数据丢失，就应该打开 AOF，并配合 `appendfsync everysec`。**

---

## 六、生产视角：四个真实问题

### 6.1 开启 AOF 的正确姿势

```bash
# 运行时开启（会触发一次 rewrite）
CONFIG SET appendonly yes

# 配置文件（持久生效）
appendonly yes
appendfsync everysec
```

**注意**：运行时 `CONFIG SET appendonly yes` 会**立即触发一次 rewrite**，要预留磁盘空间和 CPU 余量。源码里走的是 `startAppendOnly()`，把状态先切到 `AOF_WAIT_REWRITE`：

```c
// src/aof.c（startAppendOnly 关键逻辑）
server.aof_state = AOF_WAIT_REWRITE;
if (hasActiveChildProcess() && server.child_type != CHILD_TYPE_AOF) {
    /* 已有其他后台子进程（如 RDB），排队稍后执行 */
    server.aof_rewrite_scheduled = 1;
} else {
    if (rewriteAppendOnlyFileBackground() == C_ERR) {
        server.aof_state = AOF_OFF;
        return C_ERR;
    }
}
```

`AOF_WAIT_REWRITE` 状态下，新写入会先累积到**临时 INCR 文件**（`getTempIncrAofName()`），等 rewrite 完成后转正为正式 INCR。这保证了从"开启 AOF"那一刻起的数据不会丢。

### 6.2 关键监控指标

```bash
INFO persistence
# aof_enabled: 1
# aof_current_size: 123456789
# aof_base_size: 50000000
# aof_rewrite_in_progress: 0
# aof_delayed_fsync: 0
# aof_last_bgrewrite_status: ok
```

| 指标 | 关注点 |
|---|---|
| `aof_delayed_fsync` | 大于 0 说明磁盘慢，fsync 阻塞了写盘 |
| `aof_last_bgrewrite_status` | 非 ok 说明上次 rewrite 失败 |
| `aof_current_size` / `aof_base_size` | 比值超过 2（增长 100%）会触发自动 rewrite |
| 混合持久化 base | `.rdb` 结尾表示启用了 RDB preamble |

### 6.3 AOF 文件损坏的修复

```bash
# 检查 AOF 文件完整性
redis-check-aof appendonlydir/appendonly.aof.manifest

# 修复（截断损坏的尾部）
redis-check-aof --fix appendonlydir/appendonly.aof.manifest
```

AOF 最怕的是写到一半宕机——文件尾部可能有半条命令。默认的加载策略是如果尾部不完整就报错拒绝启动（可以用 `aof-load-truncated yes` 容忍截断，但会丢尾部数据）。

### 6.4 磁盘 IO 与 rewrite 的冲突

如果磁盘 IO 紧张，`no-appendfsync-on-rewrite yes` 能避免 rewrite 期间的 fsync 争抢，代价是 rewrite 期间数据可能丢得更多。

**建议**：生产环境用 SSD，并监控 `aof_delayed_fsync` 和延迟指标。如果 `aof_delayed_fsync` 持续增长，说明磁盘扛不住了。

---

## 七、横向对比与面试映射

### 7.1 RDB vs AOF vs 混合

| 维度 | RDB | AOF | 混合（推荐） |
|---|---|---|---|
| 数据格式 | 快照 | 命令日志 | BASE 用 RDB + INCR 用 AOF |
| 文件大小 | 小 | 大 | 中 |
| 恢复速度 | 快 | 慢 | 快（BASE 快 + 少量 INC） |
| 数据安全 | 可能丢几分钟 | 默认最多丢 1 秒 | 最多丢 1 秒 |
| 对性能影响 | fork + COW | write + fsync | 两者都有 |

### 7.2 面试怎么答："AOF 的三种写回策略有什么区别"

**及格**：
> `always` 每条命令都 fsync，最安全最慢；`everysec` 每秒 fsync 一次；`no` 交给操作系统决定。默认是 `everysec`。

**良好**：
> `everysec` 的 fsync 是在后台 bio 线程执行的，主线程不阻塞。如果后台 fsync 还没完成，主线程会最多推迟 2 秒写盘（`aof_flush_postponed_start`），超过就强制写盘。`always` 模式下 write/fsync 失败会直接退出进程，因为契约是已回复的写必须落盘。

**优秀**：
> 在 7.2 的源码里看：
>
> - 命令先追加到 `server.aof_buf`，主循环的 `beforeSleep` 调用 `flushAppendOnlyFile`
> - `everysec` 在 `server.unixtime > server.aof_last_fsync` 时才触发 `aof_background_fsync()`，fsync 走 bio 线程
> - `always` 模式下 `redis_fsync()` 失败会 `exit(1)`——不能接受"回复了成功却没落盘"
> - `no` 模式只 write 不 fsync，由内核决定刷盘时机
> - 另外 AOF 默认关闭（`appendonly no`），需要显式开启；混合持久化 `aof-use-rdb-preamble` 默认开启
>
> 本质上 `everysec` 是"性能与安全"的平衡点：最多丢 1 秒数据，但主线程基本无感。

### 7.3 追问："Rewrite 为什么不用内存缓冲了"

> Redis 7.0 之前是单文件 AOF，rewrite 时 fork 子进程写临时文件，父进程的新命令要攒在内存缓冲区 `aof_rewrite_buf` 里，等子进程写完再追加进去——数据量大时很占内存。
>
> 7.0 改成多部分 AOF 后，fork 之前先创建一个新的 INCR 文件，父进程的新写入直接落到新文件里，**不再需要内存缓冲**。子进程写 BASE，父进程写新 INCR，最后更新 manifest 就行。

---

## 八、写在最后

AOF 和 RDB 是两种完全不同的持久化哲学：

- **RDB** 是"定期拍快照"——简单、紧凑、快，但会丢数据
- **AOF** 是"全程记账"——安全、可追溯，但慢、文件大

Redis 最终的选择是**两者都用**：RDB 做 BASE（快照），AOF 做 INCR（增量），`aof-use-rdb-preamble` 把它们混在一起。

这就像数据库的**全量备份 + 增量备份**，是持久化领域最成熟的做法。而 Redis 的特别之处在于它把这件事做得足够轻量：fork + COW 不阻塞主线程，everysec 的 fsync 丢给后台线程。

下一篇：**R7 · 过期删除与内存淘汰——两套策略，两套代码**。你会看到 Redis 如何做到"过期了就删"和"内存不够了也删"，这两种删除背后是两套完全不同的逻辑。

---

*本文源码引用自 Redis 7.2.0（tag `2962227`）的 `src/aof.c`、`src/config.c`、`src/server.h`、`src/server.c`。函数名以该版本为准。*
