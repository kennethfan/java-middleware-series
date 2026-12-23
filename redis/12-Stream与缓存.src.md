# Redis 源码深挖 ⑫/12 · Stream 与缓存三兄弟——从机制到实战

**Redis 5.0 引入的 Stream，常被称为"Redis 版的 Kafka"：有消费组、有消息 ID、有确认机制。但它和 Kafka 的区别在哪？另外，缓存穿透、击穿、雪崩这三个老生常谈的问题，从源码机制看又是什么样子？这是 Redis 子系列的最后一篇，把机制和实战串起来。**

> **系列说明**
>
> 「Redis 源码深挖」第 12 篇（最终篇）。前 11 篇分别讲了事件循环、SDS、dict、跳表、RDB、AOF、过期淘汰、事务、复制、哨兵、Cluster，本篇讲 Stream 与缓存实战。
>
> **源码版本**：Redis 7.2.0（tag `2962227`），涉及 `src/t_stream.c`、`src/stream.h`、`src/config.c`。

---

## 一、先说人话：Stream 为什么存在

在 Stream 之前，用 Redis 做消息队列一般有三种选择：

| 方案 | 问题 |
|---|---|
| **List + LPUSH/BRPOP** | 没有消费组、没有确认机制、一个消息只能被一个消费者消费 |
| **Pub/Sub** | 不持久化，消费者离线就丢消息 |
| **ZSet 模拟** | 能做延迟队列，但实现复杂、没有原生 ACK |

Stream 要解决的是：**"有持久化、有消费组、有确认机制、能阻塞读取"的消息队列**。

### 1.1 Stream 的核心概念

```
XADD mystream * field1 value1 field2 value2
      │
      ▼
  消息 ID：1700000000000-0    （毫秒时间戳-序号）
      │
      ▼
  消费组 mygroup（XGROUP CREATE）
      │
      ▼
  消费者 consumer1（XREADGROUP）
      │
      ▼
  PEL（Pending Entries List）：已投递未确认的消息
      │
      ▼
  XACK 确认 → 从 PEL 移除
```

核心是三个东西：

- **消息 ID**：`<毫秒时间戳>-<序号>`，全局单调递增
- **消费组**：多个消费者共享一个组，每条消息只投递给组内一个消费者
- **PEL（Pending Entries List）**：已投递但未 ACK 的消息，用于重试和故障转移

---

## 二、背景：Stream 的数据结构

![Stream 的结构与消费组](12-Stream与缓存-figs/fig1-stream.png)

### 2.1 消息 ID：128 位

```c
// src/stream.h
typedef struct streamID {
    uint64_t ms;        /* Unix 时间毫秒 */
    uint64_t seq;       /* 序号 */
} streamID;
```

**ID 是 128 位的**（两个 `uint64_t`），这决定了它在上限上足够用——毫秒时间戳在 21 世纪不会溢出，序号在同一个毫秒内递增。

生成 ID 的逻辑：

```c
// src/t_stream.c
void streamNextID(streamID *last_id, streamID *new_id) {
    uint64_t ms = commandTimeSnapshot();
    if (ms > last_id->ms) {
        new_id->ms = ms;
        new_id->seq = 0;
    } else {
        *new_id = *last_id;
        streamIncrID(new_id);
    }
}
```

**两种情况下生成 ID**：

1. 当前时间更大 → 用当前时间，序号归 0
2. 时间没变或倒退 → 用最后一条的 ID，序号 +1

第二种情况是为了保证**ID 严格单调递增**——即使系统时钟跳变，也不会出现"新消息 ID 比旧消息小"。

### 2.2 存储结构：rax + listpack

```c
// src/stream.h
typedef struct stream {
    rax *rax;               /* 基数树：存消息 */
    uint64_t length;        /* 当前消息数 */
    streamID last_id;       /* 最后一条消息的 ID */
    streamID first_id;      /* 第一条非删除消息的 ID */
    streamID max_deleted_entry_id;
    uint64_t entries_added; /* 历史累计添加数 */
    rax *cgroups;           /* 消费组字典：组名 → streamCG */
} stream;
```

**rax（基数树）的 key 是消息 ID 的前 64 位**，value 是一个 listpack（里面存着若干条消息）。

- 每个 listpack 节点有 **master entry**（存储字段名等公共信息）
- 每条消息只存 ID 的 delta（相对于 master entry）和字段值
- 这种压缩让每条消息的开销远小于一个独立对象

节点大小由两个配置控制：

```c
// src/config.c
createLongLongConfig("stream-node-max-entries", NULL, MODIFIABLE_CONFIG, 0, LLONG_MAX,
    server.stream_node_max_entries, 100, INTEGER_CONFIG, NULL, NULL),

createSizeTConfig("stream-node-max-bytes", NULL, MODIFIABLE_CONFIG, 0, LONG_MAX,
    server.stream_node_max_bytes, 4096, MEMORY_CONFIG, NULL, NULL),
```

**默认：一个 listpack 最多 100 条消息，或 4096 字节**，超过就新建一个节点。

### 2.3 消费组与 PEL

```c
// src/stream.h
typedef struct streamCG {
    streamID last_id;       /* 消费组已投递的最后 ID */
    long long entries_read;
    rax *pel;               /* Pending Entries List */
    rax *consumers;         /* 消费者字典 */
} streamCG;

typedef struct streamConsumer {
    mstime_t seen_time;
    mstime_t active_time;
    sds name;
    rax *pel;               /* 该消费者自己的 PEL（与组 PEL 共享 NACK） */
} streamConsumer;

typedef struct streamNACK {
    mstime_t delivery_time;     /* 最近投递时间 */
    uint64_t delivery_count;    /* 投递次数 */
    streamConsumer *consumer;   /* 当前持有者 */
} streamNACK;
```

**PEL 有两层**：组的 PEL 记录所有未确认消息；每个消费者还有一个自己的 PEL，指向组 PEL 里的同一个 `streamNACK`。

**为什么这样设计？** 一个消息被投递给 consumer1 后，它的 `streamNACK->consumer` 指向 consumer1。如果需要重新分配给 consumer2（`XCLAIM`），直接改 `consumer` 指针就行——**不用复制数据**。

---

## 三、XADD：写入一条消息

```c
// src/t_stream.c（streamAppendItem 关键部分）
int streamAppendItem(stream *s, robj **argv, int64_t numfields,
                     streamID *added_id, streamID *use_id, int seq_given) {
    streamID id;
    if (use_id) {
        /* 用户指定的 ID（* 或具体值） */
        ...
    } else {
        streamNextID(&s->last_id, &id);
    }

    /* 必须严格大于 last_id */
    if (streamCompareID(&id, &s->last_id) <= 0) {
        errno = EDOM;
        return C_ERR;
    }

    /* 找末尾节点，判断是否要新建 listpack */
    raxSeek(&ri, "$", NULL, 0);
    ...
    if (new_node) { /* 字节数或条目数超限 → 新建 listpack */ }

    /* 追加到 listpack */
    ...
    s->length++;
    s->last_id = id;
    return C_OK;
}
```

**每次 XADD 都要做 `raxSeek` 到末尾**，然后判断要不要新建节点。如果节点满了（`stream_node_max_entries` 或 `stream_node_max_bytes`），就新建一个 listpack 挂到 rax 上。

**为什么用 rax（基数树）而不是 dict？**

因为 Stream 需要范围查询（`XRANGE` 按 ID 范围取消息）。基数树是有序的，按 key 范围遍历很快；dict 无序，做不到。

---

## 四、消费组：投递、确认与认领

### 4.1 XREADGROUP：投递并记录 PEL

消费组创建后，消费者用 `XREADGROUP GROUP mygroup consumer1 STREAMS mystream >` 读取新消息（`>` 表示"从组最后投递的位置之后读"）：

1. 遍历消息，返回给消费者
2. 对每条消息在组 PEL 和消费者 PEL 里**创建 `streamNACK`**
3. 推进 `streamCG->last_id`

**这一步是关键**：消息投递出去但还没确认，就会被 PEL 记录。如果消费者崩了，消息还在 PEL 里，可以被其他消费者 `XCLAIM` 接手。

### 4.2 XACK：确认处理完成

```c
// src/t_stream.c（xackCommand 简化）
void xackCommand(client *c) {
    ...
    /* 在 PEL 中查找这些 ID 并删除 */
    for (j = 2; j < c->argc; j++) {
        streamID id;
        if (streamParseStrictIDOrReply(c, c->argv[j], &id, 0, NULL) != C_OK) return;
        void *ref = raxFind(cg->pel, (unsigned char*)&id, sizeof(id));
        if (ref != NULL) {
            raxRemove(cg->pel, (unsigned char*)&id, sizeof(id), NULL);
            streamFreeNACK(ref);
            acknowledged++;
        }
    }
    addReplyLongLong(c, acknowledged);
}
```

`XACK` 只做一件事：**从 PEL 移除**。它不回滚、不删除消息本身（消息还在 Stream 里，直到被 `XTRIM` 或 `XDEL` 删掉）。

### 4.3 XPENDING 与 XCLAIM：处理未确认消息

- `XPENDING mygroup`：查看 PEL 里有哪些消息、投递给谁、投递了几次
- `XCLAIM`：把 PEL 里某条消息**重新分配给另一个消费者**，同时 `delivery_count++`
- `XAUTOCLAIM`：自动认领**空闲超过指定时间**的 PEL 消息

```c
// src/t_stream.c（XCLAIM 涉及 streamNACK 的更新）
typedef struct streamNACK {
    mstime_t delivery_time;     /* 更新为当前时间 */
    uint64_t delivery_count;    /* 递增 */
    streamConsumer *consumer;   /* 改为新消费者 */
} streamNACK;
```

**这就是 Stream 的"至少一次"语义**：消息被投递后进入 PEL，只有显式 XACK 才移除。消费者没 ACK 就挂了，消息会被重新投递 → 可能重复消费。

### 4.4 阻塞读与裁剪

`XREAD BLOCK 5000 STREAMS mystream $` 让消费者等待新消息最多 5 秒；有消息时立即返回，否则超时返回 nil。

```c
// XTRIM / XADD MAXLEN 的近似裁剪
XADD mystream MAXLEN ~ 1000 * field value
```

**`~`** 表示近似裁剪——只在节点边界裁剪，不会为了精确到 1000 条而切分 listpack。这换来了 O(1) 级别的裁剪效率，代价是实际长度可能略大于 1000。

---

## 五、缓存三兄弟：从机制看问题

前面讲完了 Stream（消息队列），现在回到 Redis 最核心的场景：**缓存**。

缓存穿透、击穿、雪崩是三个经典问题，名字像但成因完全不同：

| 问题 | 现象 | 成因 | 解决方案 |
|---|---|---|---|
| **穿透** | 查询不存在的数据，每次都打到 DB | 缓存里没有，DB 也没有 | 布隆过滤器 / 空值缓存 |
| **击穿** | 热点 key 过期瞬间，大量请求打到 DB | 单个热点 key 失效 | 互斥锁重建 / 逻辑过期 |
| **雪崩** | 大量 key 同时过期，DB 被压垮 | 过期时间集中 | 随机 TTL / 多级缓存 / 熔断 |

### 5.1 穿透：布隆过滤器与空值缓存

**成因**：查一个"永远不存在"的 key（比如爬虫遍历 `user:9999999`），缓存没有 → 查库没有 → 不写缓存 → 下次继续查库。

**两种解法**：

**① 空值缓存**：查库没有也写一个空值（带短 TTL，如 60 秒）。缺点是要多占内存，且大量不同的不存在 key 会占满缓存。

**② 布隆过滤器**：在缓存前加一层布隆过滤器，先判断"这个 key 可能存在吗"。不存在直接返回，不查库。**误判率**（可能把不存在的说成存在）存在，但不会漏判。

注意：Redis 7.2 **没有内置布隆过滤器**，需要用 RedisBloom 模块（`BF.ADD` / `BF.EXISTS`）。

### 5.2 击穿：互斥锁与逻辑过期

**成因**：一个热点 key（比如首页 Banner 数据）刚好过期，此时几千个并发请求同时发现缓存没了，一起查库。

**两种解法**：

**① 互斥锁重建**：只让一个请求去查库重建，其他请求等（或者返回旧值）。用 `SET lock:key 1 NX EX 10` 实现。

**② 逻辑过期**：缓存里存 `{data, expireAt}`，不设真实 TTL。读到过期数据时返回旧值，同时异步重建。**牺牲一点一致性，换完全无阻塞**。

### 5.3 雪崩：随机 TTL 与多级缓存

**成因**：批量预热缓存时用了相同的 TTL，导致同一时刻大量 key 同时过期。DB 瞬间被打垮。

**解法**：

- **随机 TTL**：`EX 3600 + random(0, 600)`，把过期时间打散
- **多级缓存**：本地缓存（Caffeine）+ Redis，Redis 挂了还有本地
- **熔断限流**：DB 压力过大时直接返回降级数据

### 5.4 和 Redis 源码机制的关系

这三个问题都直接依赖 R7 讲的过期机制：

- 穿透的"空值缓存"依赖 `EXPIRE` 的过期删除（`activeExpireCycle` 回收）
- 击穿的"逻辑过期"不使用 Redis 的真实 TTL，所以绕开了 `expireIfNeeded` 的自动删除
- 雪崩的"大量 key 同时过期"会触发 `activeExpireCycle` 的集中清理（默认 slow 25% CPU + fast 1000µs）

**理解过期删除机制，才能正确设计缓存的 TTL 策略。**

---

## 六、设计取舍

### 6.1 Stream  vs  List  vs  Pub/Sub

| 维度 | List | Pub/Sub | Stream |
|---|---|---|---|
| 持久化 | 有 | 无（在线才收到） | 有 |
| 消费组 | 无 | 无 | 有 |
| 确认/重试 | 无 | 无 | 有 PEL |
| 阻塞读 | 有 | 有 | 有 |
| 范围查询 | 无 | 无 | 有（XRANGE） |
| 内存占用 | 低 | 低 | 中（listpack 压缩） |

**Stream 是"轻量级消息队列"**，适合：
- 进程内/小规模的消息传递
- 需要消费组和 ACK 的场景
- 不想引入 Kafka/RabbitMQ 的轻量服务

**不适合**：
- 海量消息（持久化在内存里，容量有限）
- 需要长时间保留历史消息（内存成本高）
- 需要跨机房、强持久化保证的核心业务

### 6.2 rax + listpack 的取舍

rax 提供有序遍历（支持范围查询），listpack 提供紧凑存储。代价是：

- **写入不是纯追加**：每次 XADD 要 `raxSeek` 到末尾，判断是否需要新建节点
- **删除是标记 tombstone**：`XDEL` 不立即释放 listpack 空间，只标记删除；直到 `XTRIM` 或整个节点为空才回收

### 6.3 消费组 PEL 的内存风险

PEL 里每条未确认消息都是一条 `streamNACK`（`delivery_time` + `delivery_count` + 指针）。**如果消费者一直不 ACK，PEL 会无限增长**——内存泄漏的典型场景。

**监控**：`XINFO GROUPS` 里的 `pending` 字段（PEL 大小）。发现持续增长要及时排查消费者。

### 6.4 近似裁剪的取舍

`XADD MAXLEN ~ 1000` 用 `~` 近似裁剪：只在节点边界裁剪，不会为了精确到 1000 条而切分 listpack。

- **精确裁剪**：每次 XADD 都可能触发 listpack 切分，代价高
- **近似裁剪**：边界裁剪，代价低，但长度可能略超 1000

**对于"保留最近 N 条"的场景，近似裁剪完全够用**——差几十条消息不影响业务。

---

## 七、生产视角

### 7.1 Stream 监控

```bash
# 消息总数
XLEN mystream

# 流的详细信息（含首尾消息 ID、节点数）
XINFO STREAM mystream

# 消费组信息
XINFO GROUPS mystream
# name: mygroup
# consumers: 2
# pending: 3          ← 未确认消息数，持续增长要警惕
```

### 7.2 消费组堆积排查

- 看 `XINFO GROUPS` 的 `pending`：PEL 是否堆积
- 看 `XINFO CONSUMERS mystream mygroup`：每个消费者的 `pending` 和 `idle`
- 如果某个消费者 `idle` 很长但 `pending` 很多 → 它可能挂了，需要 `XAUTOCLAIM` 接管

### 7.3 缓存三兄弟的监控建议

| 问题 | 监控信号 |
|---|---|
| 穿透 | 缓存命中率低 + DB QPS 高，且 key 分布重复 |
| 击穿 | 某个 key 过期瞬间 DB QPS 尖刺 |
| 雪崩 | DB QPS 整体飙升 + Redis 大量 `expired_keys` |

### 7.4 缓存最佳实践（简单版）

```text
1. 所有缓存都设 TTL（哪怕很长），避免内存无限增长
2. TTL 加随机数（防雪崩）
3. 热 key 用逻辑过期或互斥锁重建（防击穿）
4. 空值缓存设短 TTL（防穿透）
5. 用布隆过滤器拦截不存在的 key（防穿透，需要 RedisBloom 模块）
6. 监控 expired_keys / evicted_keys / 命中率
```

---

## 八、横向对比与面试映射

### 8.1 面试怎么答："Redis Stream 是什么，和 List 有什么区别"

**及格**：
> Stream 是 Redis 5.0 引入的消息队列数据结构，支持消费组和消息确认。List 只能当简单的队列用，没有消费组和 ACK。

**良好**：
> Stream 的核心是消息 ID（`<ms>-<seq>` 128 位）、rax + listpack 存储、消费组和 PEL。相比 List：
>
> - **消费组**：多条消费组可以独立消费同一份流
> - **ACK 机制**：消息被投递后进入 PEL，只有 XACK 才标记完成，未 ACK 可以 XCLAIM 重试
> - **范围查询**：XRANGE 按 ID 范围取消息，List 做不到
> - **阻塞读**：XREAD BLOCK 支持的场景 List 也有，但 Stream 能按 ID 精确定位

**优秀**：
> 补充源码层面：
>
> - 消息 ID 是 128 位（ms + seq），`streamNextID` 保证严格单调递增——即使时钟倒退也用 last_id+1
> - 存储是 rax（基数树）+ listpack 节点，每个节点有 master entry 做字段压缩，默认每节点 100 条或 4096 字节
> - 消费组 PEL 是两层：组 PEL + 消费者 PEL，共享同一个 `streamNACK`，XCLAIM 时只改 consumer 指针
> - `XADD MAXLEN ~` 近似裁剪只在节点边界删，不会切分 listpack

### 8.2 面试怎么答："缓存穿透、击穿、雪崩的区别"

**及格**：
> 穿透是查不存在的数据；击穿是热点 key 过期；雪崩是大量 key 同时过期。

**良好**：
> - **穿透**：缓存和 DB 都没有，每次请求都打到 DB。解法：布隆过滤器、空值缓存
> - **击穿**：单个热点 key 过期瞬间大量请求打到 DB。解法：互斥锁重建、逻辑过期
> - **雪崩**：大量 key 同时过期，DB 被压垮。解法：随机 TTL、多级缓存、熔断
>
> 核心区别：穿透是"数据本来就不存在"，击穿是"单个热点失效"，雪崩是"批量失效"。

### 8.3 追问："Stream 能替代 Kafka 吗"

> 不能。Stream 有几个硬伤：
> 1. **数据在内存里**：容量受内存限制，Kafka 是顺序写磁盘，能存 TB 级
> 2. **没有真正的事务/Exactly-once**：虽然消费组有 ACK，但消息确认语义是"至少一次"
> 3. **集群模式下受槽位限制**：Stream 的 key 在 Cluster 里必须同槽
> 4. **没有跨机房复制**：Kafka 有成熟的 MirrorMaker 等方案
>
> Stream 的定位是"**轻量级、低延迟、内存级**"的消息队列，适合不需要海量存储的场景。

---

## 九、写在最后：Redis 子系列完结

到这里，Redis 子系列 12 篇全部完成：

| 篇 | 主题 |
|---|---|
| 导读 | 五篇核心的主线与读法 |
| ① | 单线程模型 |
| ② | SDS 与编码转换 |
| ③ | dict 与 rehash |
| ④ | 跳表、压缩列表与 quicklist |
| ⑤ | RDB 持久化 |
| ⑥ | AOF 持久化 |
| ⑦ | 过期删除与内存淘汰 |
| ⑧ | 事务、Lua 与 Pipeline |
| ⑨ | 主从复制 |
| ⑩ | 哨兵 Sentinel |
| ⑪ | 集群 Cluster |
| ⑫ | Stream 与缓存三兄弟 |

回顾整个系列，Redis 的设计有一条清晰的主线：**在单线程的前提下，用最朴素的机制解决最实际的约束**。

- 单线程快？因为 I/O 多路复用 + 数据结构 O(1)
- 扩容不卡？因为渐进式 rehash
- 快照不停机？因为 fork + COW
- 过期不阻塞？因为惰性 + 主动 + 时间上限
- 主从能续传？因为 replid + offset + backlog
- 故障能切换？因为主观/客观 + 多数派选举

**每一个"优雅"，背后都是一个具体约束下的务实选择，而不是什么魔法。** 这也是读源码最大的收获：看清每个设计背后的"为什么"。

---

*本文源码引用自 Redis 7.2.0（tag `2962227`）的 `src/t_stream.c`、`src/stream.h`、`src/config.c`、`src/server.h`。函数名以该版本为准。*
