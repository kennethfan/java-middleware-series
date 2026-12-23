# Redis 源码深挖 ⑪/12 · 哨兵 Sentinel——主观/客观下线与自动转移

**主从复制只解决了"数据有一份备份"，没有解决"主库挂了谁来接手"。哨兵就是干这个的：它是一个独立进程，默认端口 26379，不存数据，只做监控、判定、选举和执行切换。但它怎么保证不误判、不发生脑裂？**

> **系列说明**
>
> 「Redis 源码深挖」第 11 篇（扩展篇第 6 篇）。前一篇讲了主从复制（R9），本篇讲它的搭档：**哨兵 Sentinel**——负责发现主库故障并自动完成切换。
>
> **源码版本**：Redis 7.2.0（tag `2962227`），涉及 `src/sentinel.c`。

---

## 一、先说人话：哨兵到底做什么

主从复制是"异步复制"：主库挂了，从库不会自动上位。你需要有人**盯着主库、发现它挂了、然后选一个从库提升为主库**——这就是哨兵。

哨兵有四项职责：

| 职责 | 说明 |
|---|---|
| **监控** | 每秒 PING 主库、从库和其他哨兵 |
| **通知** | 通过 Pub/Sub 发 `+sdown`、`+odown`、`+switch-master` 等事件 |
| **自动故障转移** | ODOWN 后选举 Leader，选从库、提升、重配其他从库 |
| **配置提供者** | 客户端问哨兵"新主是谁"，因为主库地址变了 |

**哨兵不存业务数据，也不在数据路径上**——它只是"看门人 + 调度员"。

### 为什么需要多个哨兵

如果只有一个哨兵：

- 它自己网络抖了一下，就会误判主库挂了，触发一次没必要的切换
- 它自己挂了，就没人监控了

所以哨兵是**分布式部署**的：至少 3 个，通常放在不同机器、不同可用区。

---

## 二、背景：两层判定 + 多数派选举

### 2.1 主观下线（SDOWN）和客观下线（ODOWN）

单个哨兵的判断是**主观**的：它自己的网络有问题，也可能看到主库没响应。所以 Redis 设计了两个状态：

| 状态 | 含义 | 谁决定 |
|---|---|---|
| **SDOWN**（主观下线） | "**我**认为这个主库挂了" | 单个哨兵 |
| **ODOWN**（客观下线） | "**足够多**的哨兵都认为它挂了" | 达到 quorum 的哨兵们 |

`quorum` 在 `sentinel monitor <name> <host> <port> <quorum>` 里配置。比如 3 个哨兵、quorum=2：至少 2 个哨兵认为主库挂了，才会进入 ODOWN。

### 2.2 为什么还要选举 Leader

ODOWN 只是"确认主库确实挂了"。但如果 3 个哨兵同时都发现主库 ODOWN，**它们可能同时开始故障转移**——都去提升不同的从库，集群就乱了。

所以还需要一步：**从多个哨兵中选出一个 Leader**，由它来执行故障转移。选举用 `epoch`（递增的任期号）和多数票保证同一时间只有一个 Leader。

### 2.3 关键默认参数

```c
// src/sentinel.c
#define SENTINEL_PING_PERIOD 1000
static mstime_t sentinel_ask_period = 1000;
static mstime_t sentinel_default_down_after = 30000;        /* 主观下线判定的超时 */
static mstime_t sentinel_default_failover_timeout = 60*3*1000; /* 故障转移超时 */
#define SENTINEL_DEFAULT_PARALLEL_SYNCS 1                     /* 并行重配从库数 */
#define SENTINEL_MAX_DESYNC 1000                               /* 重启随机抖动 */
#define REDIS_SENTINEL_PORT 26379
```

---

## 三、核心数据结构

![哨兵的判定与故障转移](10-哨兵Sentinel-figs/fig1-sentinel.png)

### 3.1 实例状态：sentinelRedisInstance

哨兵把每个被监控的实例（主库、从库、其他哨兵）都表示为一个 `sentinelRedisInstance`：

```c
// src/sentinel.c（sentinelRedisInstance 相关字段，简化）
typedef struct sentinelRedisInstance {
    int flags;                  /* 实例类型 + 状态标志 */
    char *name;                 /* 实例名（主库名） */
    char *runid;                /* 运行 ID */
    sentinelAddr *addr;         /* 地址 */
    int quorum;                 /* 主库才有：判定 ODOWN 需要的哨兵数 */

    /* 故障转移相关 */
    int failover_state;         /* SENTINEL_FAILOVER_STATE_* */
    uint64_t failover_epoch;    /* 当前故障转移的 epoch */
    mstime_t failover_start_time;
    mstime_t failover_timeout;
    int parallel_syncs;
    sentinelRedisInstance *promoted_slave;
    char *leader;
    uint64_t leader_epoch;

    /* 关系 */
    dict *slaves;               /* 该主库的从库 */
    dict *sentinels;            /* 监控该主库的其他哨兵 */
    ...
} sentinelRedisInstance;

#define SRI_S_DOWN (1<<3)        /* 主观下线 */
#define SRI_O_DOWN (1<<4)        /* 客观下线 */
#define SRI_MASTER_DOWN (1<<5)   /* 其他哨兵认为主库挂了 */
```

**`SRI_S_DOWN` 和 `SRI_O_DOWN` 是分开的**——这就是两层判定的直接体现。

### 3.2 故障转移的六个状态

```c
// src/sentinel.c
#define SENTINEL_FAILOVER_STATE_NONE 0
#define SENTINEL_FAILOVER_STATE_WAIT_START 1       /* 等选举，确认自己是不是 leader */
#define SENTINEL_FAILOVER_STATE_SELECT_SLAVE 2     /* 选一个从库 */
#define SENTINEL_FAILOVER_STATE_SEND_SLAVEOF_NOONE 3 /* 让从库变成主库 */
#define SENTINEL_FAILOVER_STATE_WAIT_PROMOTION 4   /* 等角色切换完成 */
#define SENTINEL_FAILOVER_STATE_RECONF_SLAVES 5    /* 让其他从库指向新主 */
#define SENTINEL_FAILOVER_STATE_UPDATE_CONFIG 6    /* 更新配置并广播 */
```

### 3.3 故障转移的超时说明

`failover_timeout` 在源码里有两个用途：

- **`sentinelStartFailoverIfNeeded`**：距上次失败 < `failover_timeout*2` 时不重试
- **`sentinelFailoverDetectEnd`**：故障转移超过 `failover_timeout` 强制结束（记 `+failover-end-for-timeout`）

---

### 3.4 哨兵如何互相发现：`__sentinel__:hello`

哨兵不需要手动配置"其他哨兵是谁"——它们通过 Pub/Sub 自动发现：

```c
// src/sentinel.c（sentinelSendHello，简化）
snprintf(payload, sizeof(payload),
    "%s,%d,%s,%llu,"           /* 本哨兵：ip, port, runid, current_epoch */
    "%s,%s,%d,%llu",           /* 主库：name, ip, port, config_epoch */
    announce_ip, announce_port, sentinel.myid,
    (unsigned long long) sentinel.current_epoch,
    master->name, announceSentinelAddr(master_addr), master_addr->port,
    (unsigned long long) master->config_epoch);

redisAsyncCommand(ri->link->cc, sentinelPublishReplyCallback, ri,
    "%s %s %s", sentinelInstanceMapCommand(ri, "PUBLISH"),
    SENTINEL_HELLO_CHANNEL, payload);
```

**每个哨兵每 2 秒**（`sentinel_publish_period = 2000`）向每个被监控主库的 `__sentinel__:hello` 频道发一条消息。其他哨兵订阅了这个频道，收到后就知道"又有一个哨兵在监控同一个主库"，自动加入 `master->sentinels` 字典。

**消息里带着 `config_epoch`**——这用于冲突解决：如果两个哨兵对"当前主库是谁"有不同看法，epoch 大的胜出。

---

## 四、关键流程

### 4.1 主观下线：sentinelCheckSubjectivelyDown

```c
// src/sentinel.c（简化）
void sentinelCheckSubjectivelyDown(sentinelRedisInstance *ri) {
    mstime_t elapsed = 0;
    if (ri->link->act_ping_time)
        elapsed = mstime() - ri->link->act_ping_time;
    else if (ri->link->disconnected)
        elapsed = mstime() - ri->link->last_avail_time;

    /* 条件 1：超过 down_after_period 没响应
     * 条件 2：它自报是主库，但持续报告自己是从库超过 down_after + 2*info_period
     * 条件 3：检测到重启（SRI_MASTER_REBOOT） */
    if (elapsed > ri->down_after_period ||
        (ri->flags & SRI_MASTER && ri->role_reported == SRI_SLAVE &&
         mstime() - ri->role_reported_time > (ri->down_after_period + sentinel_info_period*2)) ||
        (ri->flags & SRI_MASTER_REBOOT &&
         mstime() - ri->master_reboot_since_time > ri->master_reboot_down_after_period))
    {
        if ((ri->flags & SRI_S_DOWN) == 0) {
            sentinelEvent(LL_WARNING, "+sdown", ri, "%@");
            ri->s_down_since_time = mstime();
            ri->flags |= SRI_S_DOWN;
        }
    } else {
        if (ri->flags & SRI_S_DOWN) {
            sentinelEvent(LL_WARNING, "-sdown", ri, "%@");
            ri->flags &= ~(SRI_S_DOWN | SRI_SCRIPT_KILL_SENT);
        }
    }
}
```

**不仅仅是"超时"这么简单**，还有两种特殊情况：

1. **主库自己降级报告为从库**：持续 `down_after_period + 2*info_period` 后也判定 SDOWN
2. **主库重启检测**：`SRI_MASTER_REBOOT`（主库运行 ID 变了），等待 `master_reboot_down_after_period` 后判定

### 4.2 客观下线：sentinelCheckObjectivelyDown

SDOWN 之后，哨兵会去问其他哨兵："你也觉得它挂了吗？"回答用 `SENTINEL is-master-down-by-addr`，收到的回答设置了对方的 `SRI_MASTER_DOWN` 标志。然后统计：

```c
// src/sentinel.c
void sentinelCheckObjectivelyDown(sentinelRedisInstance *master) {
    unsigned int quorum = 0, odown = 0;

    if (master->flags & SRI_S_DOWN) {
        quorum = 1;   /* 自己先数一个 */
        /* 统计其他哨兵里有多少个认为主库下线 */
        di = dictGetIterator(master->sentinels);
        while ((de = dictNext(di)) != NULL) {
            sentinelRedisInstance *ri = dictGetVal(de);
            if (ri->flags & SRI_MASTER_DOWN) quorum++;
        }
        dictReleaseIterator(di);
        if (quorum >= master->quorum) odown = 1;
    }

    if (odown) {
        if ((master->flags & SRI_O_DOWN) == 0) {
            sentinelEvent(LL_WARNING, "+odown", master, "%@ #quorum %d/%d",
                quorum, master->quorum);
            master->flags |= SRI_O_DOWN;
            master->o_down_since_time = mstime();
        }
    } else {
        if (master->flags & SRI_O_DOWN) {
            sentinelEvent(LL_WARNING, "-odown", master, "%@");
            master->flags &= ~SRI_O_DOWN;
        }
    }
}
```

**注意**：只有自己先 SDOWN，才会去数别的哨兵。所以 `quorum` 是**包括自己**的。

投票询问的细节：

```c
// src/sentinel.c
void sentinelAskMasterStateToOtherSentinels(sentinelRedisInstance *master, int flags) {
    ...
    /* 如果对方上次回复太旧（超过 ask_period*5），清掉它的 MASTER_DOWN 标志 */
    if (elapsed > sentinel_ask_period*5) {
        ri->flags &= ~SRI_MASTER_DOWN;
        sdsfree(ri->leader);
        ri->leader = NULL;
    }
    if ((master->flags & SRI_S_DOWN) == 0) continue;
    ...
    redisAsyncCommand(ri->link->cc, sentinelReceiveIsMasterDownReply, ri,
        "%s is-master-down-by-addr %s %s %llu %s",
        sentinelInstanceMapCommand(ri,"SENTINEL"),
        announceSentinelAddr(master->addr), port,
        sentinel.current_epoch,
        (master->failover_state > SENTINEL_FAILOVER_STATE_NONE) ?
        sentinel.myid : "*");
}
```

最后一个参数很关键：**故障转移还没开始时传 `*`（只问状态），开始后传自己的 runid（顺便参选）**。

### 4.3 触发故障转移：sentinelStartFailoverIfNeeded

ODOWN 之后，哨兵检查是否真的可以开始切换：

```c
// src/sentinel.c
int sentinelStartFailoverIfNeeded(sentinelRedisInstance *master) {
    /* 必须先 ODOWN */
    if (!(master->flags & SRI_O_DOWN)) return 0;
    /* 已经在故障转移中 */
    if (master->flags & SRI_FAILOVER_IN_PROGRESS) return 0;
    /* 上次尝试太近（不超过 failover_timeout*2） */
    if (mstime() - master->failover_start_time < master->failover_timeout*2) {
        return 0;
    }
    sentinelStartFailover(master);
    return 1;
}
```

`sentinelStartFailover` 会：

```c
// src/sentinel.c
void sentinelStartFailover(sentinelRedisInstance *master) {
    master->failover_state = SENTINEL_FAILOVER_STATE_WAIT_START;
    master->flags |= SRI_FAILOVER_IN_PROGRESS;
    master->failover_epoch = ++sentinel.current_epoch;
    sentinelEvent(LL_WARNING, "+new-epoch", master, "%llu", ...);
    sentinelEvent(LL_WARNING, "+try-failover", master, "%@");
    master->failover_start_time = mstime() + rand()%SENTINEL_MAX_DESYNC;
}
```

**`rand()%SENTINEL_MAX_DESYNC`** 是防冲突的随机抖动——防止多个哨兵在同一毫秒同时发起。

### 4.4 领导者选举：sentinelGetLeader

```c
// src/sentinel.c（简化）
/* 当选需要同时满足：
 * 1) 投票者中的绝对多数（50% + 1）
 * 2) 至少 master->quorum 票 */
voters_quorum = voters/2+1;
if (winner && (max_votes < voters_quorum || max_votes < master->quorum))
    winner = NULL;
```

投票权按 epoch 管理：

```c
// src/sentinel.c
char *sentinelVoteLeader(sentinelRedisInstance *master, uint64_t req_epoch,
                         char *req_runid, uint64_t *leader_epoch) {
    if (req_epoch > sentinel.current_epoch) {
        sentinel.current_epoch = req_epoch;
        sentinelFlushConfig();
        sentinelEvent(LL_WARNING, "+new-epoch", master, "%llu", ...);
    }

    if (master->leader_epoch < req_epoch && sentinel.current_epoch <= req_epoch) {
        master->leader = sdsnew(req_runid);
        master->leader_epoch = sentinel.current_epoch;
        sentinelFlushConfig();
        sentinelEvent(LL_WARNING, "+vote-for-leader", master, "%s %llu", ...);
    }
    return master->leader ? sdsnew(master->leader) : NULL;
}
```

**每个 epoch 只投一票**——epoch 单调递增保证不会投两次。

### 4.5 故障转移状态机

```c
// src/sentinel.c
void sentinelFailoverStateMachine(sentinelRedisInstance *ri) {
    if (!(ri->flags & SRI_FAILOVER_IN_PROGRESS)) return;

    switch (ri->failover_state) {
        case SENTINEL_FAILOVER_STATE_WAIT_START:
            sentinelFailoverWaitStart(ri); break;
        case SENTINEL_FAILOVER_STATE_SELECT_SLAVE:
            sentinelFailoverSelectSlave(ri); break;
        case SENTINEL_FAILOVER_STATE_SEND_SLAVEOF_NOONE:
            sentinelFailoverSendSlaveOfNoOne(ri); break;
        case SENTINEL_FAILOVER_STATE_WAIT_PROMOTION:
            sentinelFailoverWaitPromotion(ri); break;
        case SENTINEL_FAILOVER_STATE_RECONF_SLAVES:
            sentinelFailoverReconfNextSlave(ri); break;
    }
}
```

每个状态做什么：

| 状态 | 动作 |
|---|---|
| **WAIT_START** | 调 `sentinelGetLeader` 确认自己是不是 Leader（不是就等，超时放弃） |
| **SELECT_SLAVE** | 选一个从库（`sentinelSelectSlave`） |
| **SEND_SLAVEOF_NOONE** | 给选中的从库发 `SLAVEOF NO ONE`，让它变成主库 |
| **WAIT_PROMOTION** | 等从库的 INFO 报告 `role:master` |
| **RECONF_SLAVES** | 给其他从库发 `SLAVEOF <新主>`，且受 `parallel_syncs` 限制并行数 |
| **UPDATE_CONFIG** | 更新哨兵配置，发 `+switch-master` 事件 |

#### 4.5.1 怎么选从库：compareSlavesForPromotion

```c
// src/sentinel.c
int compareSlavesForPromotion(const void *a, const void *b) {
    /* 1) 优先级：slave_priority 小的优先 */
    if ((*sa)->slave_priority != (*sb)->slave_priority)
        return (*sa)->slave_priority - (*sb)->slave_priority;

    /* 2) 复制偏移量：大的优先（数据更新） */
    if ((*sa)->slave_repl_offset > (*sb)->slave_repl_offset) return -1;
    else if ((*sa)->slave_repl_offset < (*sb)->slave_repl_offset) return 1;

    /* 3) runid 字典序：小的优先 */
    return strcasecmp(sa_runid, sb_runid);
}
```

排序之前还要过滤掉不合格的候选：

```c
// src/sentinel.c（sentinelSelectSlave 的过滤条件）
if (slave->flags & (SRI_S_DOWN|SRI_O_DOWN)) continue;       /* 自己也不健康 */
if (slave->link->disconnected) continue;                      /* 断连 */
if (mstime() - slave->link->last_avail_time > sentinel_ping_period*5) continue;
if (slave->slave_priority == 0) continue;                     /* 优先级 0 = 永不提升 */
if (mstime() - slave->info_refresh > info_validity_time) continue; /* 信息过旧 */
if (slave->master_link_down_time > max_master_down_time) continue; /* 复制落后太多 */
```

### 4.6 最终切换：+switch-master 与配置更新

```c
// src/sentinel.c
void sentinelFailoverSwitchToPromotedSlave(sentinelRedisInstance *master) {
    sentinelRedisInstance *ref = master->promoted_slave ?
                                 master->promoted_slave : master;

    sentinelEvent(LL_WARNING, "+switch-master", master, "%s %s %d %s %d",
        master->name, announceSentinelAddr(master->addr), master->addr->port,
        announceSentinelAddr(ref->addr), ref->addr->port);

    sentinelResetMasterAndChangeAddress(master, ref->addr->hostname, ref->addr->port);
}
```

**客户端怎么知道新主地址？** 两个途径：

1. 订阅哨兵的 `+switch-master` 频道
2. 定期向哨兵发 `SENTINEL get-master-addr-by-name <name>` 查询

---

## 五、设计取舍

### 5.1 为什么要两层判定

| 做法 | 风险 |
|---|---|
| 只看 SDOWN 就切换 | 单个哨兵网络抖动 → 误切换 → 两个主库（脑裂） |
| 只有 ODOWN（quorum） | 降低误判，但多个哨兵可能同时想切 |
| ODOWN + Leader 选举 | **既防误判，又防并发切换** |

**"主观 + 客观 + 多数派选举"是分布式共识在工程上的简化版本**——不需要 Paxos/Raft 那么重，但在"主库挂了"这种一次性决策场景下够用。

### 5.2 quorum 和选举多数票的区别

这是容易混的地方：

- **quorum**：判定 ODOWN 的门槛。3 个哨兵、quorum=2，只要有 2 个认为挂了就 ODOWN
- **选举多数票**：Leader 当选的条件，需要**绝对多数（voters/2 + 1）且 ≥ quorum**

假设 5 个哨兵、quorum=2：
- 2 个哨兵 SDOWN 就 ODOWN（quorum 门槛低）
- 但要让其中一个当 Leader，必须拿到 3 票（5/2+1）——所以哪怕 quorum 设低了，选举仍然需要多数

### 5.3 默认值为什么是 30 秒、180 秒

| 参数 | 默认 | 理由 |
|---|---|---|
| `down-after-milliseconds` | 30000（30s） | 太短会把网络抖动当故障；太长发现故障慢 |
| `failover-timeout` | 180000（180s） | 覆盖整个故障转移过程（选举 + 选从库 + 提升 + 重配） |
| `parallel-syncs` | 1 | 并行让所有从库同步新主会瞬间压垮新主 |

### 5.4 TILT 模式：时间跳变时的保护

如果系统时钟突然大幅跳跃（比如 NTP 校时），哨兵的计时会错乱。Redis 有个 `sentinel.tilt` 标志：

- 检测到时间倒退等异常时进入 TILT 模式
- TILT 期间**暂停执行槽**（不触发故障转移），持续 `SENTINEL_PING_PERIOD*30`（30 秒）
- 避免因时间异常导致误判

### 5.5 代价：哨兵本身也是单线程的

哨兵进程是单线程事件循环（和 Redis 一样），所有 PING / 选举 / 状态机都在一个线程里跑。**所以哨兵不能部署太多**（一般 3~5 个），而且不能和主库在同一台机器上。

---

## 六、生产视角

### 6.1 部署要求

- **至少 3 个哨兵，奇数个**，放在不同机器/可用区
- 不要和 Redis 主从放在同一台机器（否则机器挂了哨兵也挂了）
- 建议 3 个哨兵 + 3 个 Redis 节点（1 主 2 从）

### 6.2 常用命令

```bash
# 查看所有被监控的主库
SENTINEL masters

# 查看某个主库的从库
SENTINEL slaves mymaster

# 查看某个主库的其他哨兵
SENTINEL sentinels mymaster

# 查询当前主库地址
SENTINEL get-master-addr-by-name mymaster

# 手动触发故障转移
SENTINEL failover mymaster
```

### 6.3 常见问题排查

**① 客户端连不上新主**

客户端只缓存了旧主地址，没订阅 `+switch-master`。需要客户端支持哨兵协议，或者用支持哨兵的客户端（如 Lettuce、Jedis）。

**② 误切换 / 脑裂**

- 检查 `down-after-milliseconds` 是否太小
- 检查 `min-replicas-to-write` 是否配置（防止旧主在分区时继续写）
- 检查哨兵数量是否 ≥ 3，是否跨机器

**③ 哨兵不切换**

- 看日志里有没有 `+sdown` / `+odown`
- 如果能 SDOWN 但没 ODOWN，检查 quorum 和哨兵之间的网络（PING 端口 26379 是否通）

### 6.4 配置示例

```conf
# sentinel.conf
port 26379
sentinel monitor mymaster 127.0.0.1 6379 2
sentinel down-after-milliseconds mymaster 30000
sentinel failover-timeout mymaster 180000
sentinel parallel-syncs mymaster 1
```

---

### 6.5 CKQUORUM：上线前检查能不能选主

部署完哨兵后，可以用 `SENTINEL CKQUORUM <master-name>` 检查当前配置是否满足故障转移条件：

```c
// src/sentinel.c
int sentinelIsQuorumReachable(sentinelRedisInstance *master, int *usableptr) {
    int usable = 1;                              /* 先数自己 */
    int voters = dictSize(master->sentinels)+1;  /* 已知哨兵 + 自己 */
    ...
    /* 其他健康哨兵也计入 usable */
    if (usable < (int)master->quorum) result |= SENTINEL_ISQR_NOQUORUM;
    if (usable < voters/2+1) result |= SENTINEL_ISQR_NOAUTH;
    ...
}
```

它检查两个条件：

- **usable ≥ quorum**：有足够哨兵判定下线（否则 `NOQUORUM`）
- **usable ≥ voters/2+1**：有足够哨兵参与选举并形成多数（否则 `NOAUTH`）

如果返回错误，说明故障转移**不可能成功**——比如 3 个哨兵挂了 2 个，即使剩下的那个发现了 ODOWN，也凑不齐选举多数票。

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："哨兵如何判断主库下线"

**及格**：
> 哨兵每秒 PING 主库，超过 down-after-milliseconds（默认 30 秒）没响应就认为主库主观下线（SDOWN）。当多个哨兵都认为它下线，达到 quorum 就客观下线（ODOWN）。

**良好**：
> 分两层：
>
> 1. **主观下线**：单个哨兵发现主库无响应超过 `down_after_period`，或者主库自报从库身份持续超时，就标记 SRI_S_DOWN
> 2. **客观下线**：SDOWN 后哨兵向其他哨兵发 `SENTINEL is-master-down-by-addr`，收到肯定回复就标记 SRI_MASTER_DOWN，统计数量（含自己）达到 quorum 就标记 SRI_O_DOWN
>
> ODOWN 后才启动故障转移，并且要通过 Leader 选举。

**优秀**：
> 补充几个源码细节：
>
> - 主观下线的判断不只是超时，还有"主库报告自己是从库超过 down_after + 2*info_period"和"主库重启（runid 变化）"两种情况
> - 其他哨兵的报告有有效期：超过 `ask_period*5` 会清掉 SRI_MASTER_DOWN
> - 客观下线要求自己先 SDOWN，否则不统计（quorum 数值含自己）
> - ODOWN 后还要通过 `sentinelGetLeader` 确认自己当选：需要绝对多数（voters/2+1）且 ≥ quorum，每个 epoch 只能投一票
> - 有 `SENTINEL_MAX_DESYNC` 随机抖动，防止多个哨兵同时触发

### 7.2 追问："quorum 和选举的多数票有什么区别"

> **quorum** 是判定 ODOWN 的门槛，可以设得比多数小（比如 5 个哨兵 quorum=2）。
>
> **选举多数票**是 Leader 当选的条件，必须是投票者的绝对多数（voters/2+1）并且不少于 quorum。
>
> 所以 quorum 低只是让"确认下线"更快，但真正执行故障转移时，仍然需要拿到多数票，避免多个哨兵同时切换。

### 7.3 追问："哨兵和 Cluster 是什么关系"

> 两者解决不同的问题：**哨兵**负责**主从复制架构下**的自动故障转移，客户端通过哨兵拿主地址；**Cluster** 是**数据分片 + 原生高可用**，客户端按槽位路由，不需要哨兵。哨兵是"主从 + 外部调度"，Cluster 是"分片 + 内置调度"。

---

## 八、写在最后

哨兵最核心的设计，是"**主观 + 客观 + 选举**"这三步：

1. 单个哨兵看到异常 → 主观下线（可能误判）
2. 多个哨兵确认 → 客观下线（过滤单点问题）
3. 选出唯一 Leader → 避免并发切换（防脑裂）

每一步都在用**额外的确认成本，换取更低的误判率**。这也是分布式系统里最常见的思路：**宁可慢一点确认，也不要错误地行动。**

而它的局限性也很清楚：哨兵**不参与数据路径**，客户端必须支持哨兵协议；而且哨兵本身是单线程的，规模不能太大——这也是为什么后来 Redis 推出了 Cluster。

下一篇是 **R12 · Stream 与缓存三兄弟——从机制到实战**，也是 Redis 子系列的最后一篇定稿（剩余扩展篇）。

---

*本文源码引用自 Redis 7.2.0（tag `2962227`）的 `src/sentinel.c`。函数名以该版本为准。*
