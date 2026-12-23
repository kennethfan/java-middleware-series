# Redis 源码深挖 ⑨/12 · 事务、Lua 与 Pipeline——原子性的三个层次

**"批量执行"听起来是一回事，但 Redis 里这三种机制提供的保证完全不同：Pipeline 根本没有原子性，MULTI/EXEC 保证了隔离却不保证回滚，Lua 脚本既能保证隔离又能写条件逻辑——但它会阻塞整个主线程。搞不清这三者的边界，线上就会踩坑。**

> **系列说明**
>
> 「Redis 源码深挖」第 9 篇（扩展篇第 4 篇）。前一篇讲了过期与淘汰，本篇讲命令执行层面的三个机制：**事务、Lua 脚本、Pipeline**。
>
> **源码版本**：Redis 7.2.0（tag `2962227`），涉及 `src/multi.c`、`src/script.c`、`src/eval.c`、`src/server.h`、`src/config.c`。

---

## 一、先说人话：三种机制，三种保证

先列出结论：

| 机制 | 原子性 | 隔离性 | 条件逻辑 | 失败是否回滚 |
|---|---|---|---|---|
| **Pipeline** | 无 | 无 | 无 | — |
| **MULTI/EXEC** | 打包执行 | 执行期间不被插入 | 不能在中间跑逻辑 | 运行时错误不回滚 |
| **Lua 脚本** | 整体执行 | 执行期间不被插入 | 可以 if/while/循环 | 出错不回滚 |

这三种都常被叫做"批量执行"，但**它们解决的问题不一样**：

- **Pipeline**：减少网络往返（RTT）。你在客户端一次性发 100 条命令，只等一次响应。
- **MULTI/EXEC**：把几条命令当成一个"组"执行，中间不被其他客户端的命令打断。
- **Lua**：在服务端执行一段逻辑——能读、能判断、能写，且整个过程对其它客户端是原子的。

---

## 二、为什么"原子性"在 Redis 里这么容易

关键在于 Redis 的命令执行是单线程的。

事件循环处理一个客户端请求时，**从解析命令到执行完成，不会切去处理别的连接**。所以只要命令执行过程中不让出事件循环，就天然获得了原子性——不需要锁，不需要 MVCC。

反过来，这也是代价：**任何在服务器端执行时间过长的东西，都会阻塞所有客户端**。这就是为什么 Lua 脚本要限制执行时间，也是为什么 `SCRIPT KILL` 是个重要的应急命令。

### 2.1 三种机制和事件循环的关系

```
事件循环（单线程）
 ├─ 普通命令：读命令 → 执行 → 回复，中间不切换
 ├─ Pipeline：多条命令依次经过同一个循环（中间可能插入其他客户端命令）
 ├─ MULTI/EXEC：排队阶段正常接收；EXEC 时一次性执行整批命令
 └─ Lua：EVAL 调用期间整个脚本跑完才回到事件循环
```

---

## 三、核心数据结构

![Pipeline、MULTI/EXEC 与 Lua 的原子性对比](08-事务Lua与Pipeline-figs/fig1-atomicity.png)

### 3.1 客户端上的事务状态

每个客户端都有一个 `client` 结构，里面带着事务相关的标志：

```c
// src/server.h（client 结构相关字段，简化）
typedef struct client {
    ...
    multiState mstate;          /* MULTI/EXEC 状态 */
    list *watched_keys;         /* 该客户端 WATCH 的 key */
    ...
} client;

/* 事务相关的客户端标志位 */
#define CLIENT_MULTI         (1<<3)
#define CLIENT_DIRTY_CAS     (1<<5)   /* watched key 被修改，EXEC 将失败 */
#define CLIENT_DIRTY_EXEC    (1<<12)  /* 入队阶段出错，EXEC 将失败 */
#define CLIENT_DENY_BLOCKING (1ULL<<41) /* 执行期间禁止阻塞命令 */
```

`multiState` 里存着排队的命令：

```c
// src/server.h
typedef struct multiState {
    multiCmd *commands;     /* 排队的命令数组 */
    int count;              /* 已排队的命令数 */
    int cmd_flags;          /* 所有排队命令的 flags OR 在一起 */
    int cmd_inv_flags;      /* 把 ~flags OR 在一起，快速判断"是否全都有某 flag" */
    size_t argv_len_sums;   /* 所有参数占用的内存 */
    int alloc_count;        /* 分配的容量 */
} multiState;
```

### 3.2 WATCH 的数据结构

WATCH 的核心是"一个 key 被修改时，能通知所有看着它的客户端"：

- **每个 DB** 有一个 `watched_keys` 字典：`key → 客户端列表`
- **每个客户端** 有一个 `watched_keys` 列表：记录它看了哪些 key

```c
// src/multi.c
typedef struct watchedKey {
    listNode node;
    robj *key;
    redisDb *db;
    client *client;
    unsigned expired:1; /* key 在 WATCH 时是否已经过期 */
} watchedKey;
```

当任何 key 被修改，`touchWatchedKey()` 找出所有 watching 的客户端，给它们打上 `CLIENT_DIRTY_CAS`——**下一个 EXEC 就会失败**。

### 3.3 Lua 脚本的缓存

Lua 脚本的缓存是一个**字典**：`sha1 → 编译后的 Lua 函数`。脚本首次 EVAL 时编译，之后可以用 EVALSHA 直接调用。

```c
// src/server.h（Lua 脚本缓存相关，简化）
/* 脚本函数名格式：f_<sha1前40字符> */
/* lctx.lua_scripts 字典保存所有已缓存的脚本 */
```

---

## 四、关键流程

### 4.1 MULTI 与命令排队

`MULTI` 只是设置一个标志位：

```c
// src/multi.c
void multiCommand(client *c) {
    if (c->flags & CLIENT_MULTI) {
        addReplyError(c,"MULTI calls can not be nested");
        return;
    }
    c->flags |= CLIENT_MULTI;
    addReply(c,shared.ok);
}
```

之后的命令在 `processCommand` 里检测到 `CLIENT_MULTI`，不会立刻执行，而是调用 `queueMultiCommand()` 放进队列：

```c
// src/multi.c
void queueMultiCommand(client *c, uint64_t cmd_flags) {
    multiCmd *mc;

    /* 事务已被标记为失败，不再排队 */
    if (c->flags & (CLIENT_DIRTY_CAS|CLIENT_DIRTY_EXEC))
        return;
    ...
    mc = c->mstate.commands+c->mstate.count;
    mc->cmd = c->cmd;
    mc->argc = c->argc;
    mc->argv = c->argv;
    mc->argv_len = c->argv_len;
    c->mstate.count++;

    /* 重置客户端参数（已拷贝到 mstate） */
    c->argv = NULL;
    c->argc = 0;
}
```

**注意 `queueMultiCommand` 在入口就检查 `DIRTY_CAS|DIRTY_EXEC`**：如果事务已经注定失败，后面的命令就不再排队了，省内存。

排队阶段如果命令本身有错（不存在的命令、参数个数不对），`flagTransaction` 会给客户端打上 `CLIENT_DIRTY_EXEC`：

```c
// src/multi.c
void flagTransaction(client *c) {
    if (c->flags & CLIENT_MULTI)
        c->flags |= CLIENT_DIRTY_EXEC;
}
```

### 4.2 EXEC：执行与失败处理

```c
// src/multi.c
void execCommand(client *c) {
    if (!(c->flags & CLIENT_MULTI)) {
        addReplyError(c,"EXEC without MULTI");
        return;
    }

    /* WATCH 的 key 过期也算被修改 */
    if (isWatchedKeyExpired(c)) {
        c->flags |= (CLIENT_DIRTY_CAS);
    }

    /* 两种失败：入队时有错 / WATCH 的 key 被改 */
    if (c->flags & (CLIENT_DIRTY_CAS | CLIENT_DIRTY_EXEC)) {
        if (c->flags & CLIENT_DIRTY_EXEC) {
            addReplyErrorObject(c, shared.execaborterr);   /* EXECABORT */
        } else {
            addReply(c, shared.nullarray[c->resp]);        /* nil */
        }
        discardTransaction(c);
        return;
    }

    /* 执行期间禁止阻塞命令 */
    c->flags |= CLIENT_DENY_BLOCKING;

    unwatchAllKeys(c);
    server.in_exec = 1;
    addReplyArrayLen(c,c->mstate.count);
    for (j = 0; j < c->mstate.count; j++) {
        c->argc = c->mstate.commands[j].argc;
        c->argv = c->mstate.commands[j].argv;
        c->cmd = c->mstate.commands[j].cmd;
        ...
        call(c,CMD_CALL_FULL);
    }
    discardTransaction(c);
    server.in_exec = 0;
}
```

三个关键点：

**① 两种失败，返回不同**

- 入队阶段出错 → `EXECABORT` 错误，整个事务不执行
- WATCH 的 key 被改 → 返回 `nil`（不是错误，是一种"事务被放弃"的正常语义）

**② 执行期禁止阻塞命令**

`CLIENT_DENY_BLOCKING` 确保 `BLPOP` 之类的命令在事务内不能阻塞（否则会卡住整个服务）。

**③ 逐条 `call()`，没有回滚**

循环里每条命令单独执行。如果第 3 条报错（比如 `INCR` 一个字符串），第 4 条照样执行。**Redis 事务没有回滚**。

### 4.3 WATCH：CAS 的乐观锁

WATCH 是实现类似"比较并交换"（CAS）的乐观锁：

```c
// src/multi.c
void touchWatchedKey(redisDb *db, robj *key) {
    list *clients;
    ...
    if (dictSize(db->watched_keys) == 0) return;
    clients = dictFetchValue(db->watched_keys, key);
    if (!clients) return;

    /* 标记所有 watching 的客户端为 DIRTY_CAS */
    listRewind(clients,&li);
    while((ln = listNext(&li))) {
        watchedKey *wk = redis_member2struct(watchedKey, node, ln);
        client *c = wk->client;
        ...
        c->flags |= CLIENT_DIRTY_CAS;
        unwatchAllKeys(c);
    }
}
```

**`unwatchAllKeys(c)` 在标记后立刻清掉 watching 列表**——因为该客户端的事务已经注定失败，没必要继续监听。

WATCH 本身不能在 MULTI 里面：

```c
// src/multi.c
void watchCommand(client *c) {
    if (c->flags & CLIENT_MULTI) {
        addReplyError(c,"WATCH inside MULTI is not allowed");
        return;
    }
    ...
}
```

### 4.4 Lua 脚本：EVAL 的执行路径

```c
// src/eval.c
void evalGenericCommand(client *c, int evalsha) {
    lua_State *lua = lctx.lua;
    char funcname[43];
    long long numkeys;

    /* 读取 numkeys（哪些参数是 key） */
    ...
    /* 函数名 = f_ + sha1 的前 40 个字符 */
    evalCalcFunctionName(evalsha, c->argv[1]->ptr, funcname);

    /* 查缓存：脚本是否已经编译过 */
    lua_getfield(lua, LUA_REGISTRYINDEX, funcname);
    if (lua_isnil(lua,-1)) {
        if (evalsha) {
            addReplyErrorObject(c, shared.noscripterr);   /* NOSCRIPT */
            return;
        }
        if (luaCreateFunction(c,c->argv[1]) == NULL) return;
        lua_getfield(lua, LUA_REGISTRYINDEX, funcname);
    }

    /* 准备执行上下文 */
    scriptRunCtx rctx;
    if (scriptPrepareForRun(&rctx, lctx.lua_client, c, ...) != C_OK) {
        lua_pop(lua,2);
        return;
    }
    luaCallFunction(&rctx, lua, c->argv+3, numkeys, ...);
    scriptResetRun(&rctx);
}
```

脚本里的 `redis.call()` 最终走 `scriptCall()`：

```c
// src/script.c
void scriptCall(scriptRunCtx *run_ctx, sds *err) {
    client *c = run_ctx->c;

    struct redisCommand *cmd = lookupCommand(c->argv, c->argc);
    if (scriptVerifyCommandArity(cmd, c->argc, err) != C_OK) goto error;

    /* 命令是否被禁止在脚本中调用 */
    if (!server.script_disable_deny_script && (cmd->flags & CMD_NOSCRIPT)) {
        *err = sdsnew("This Redis command is not allowed from script");
        goto error;
    }
    if (scriptVerifyWriteCommandAllow(run_ctx, err) != C_OK) goto error;
    if (scriptVerifyOOM(run_ctx, err) != C_OK) goto error;

    /* 如果是写命令，标记脚本已经"写脏" */
    if (cmd->flags & CMD_WRITE) {
        run_ctx->flags |= SCRIPT_WRITE_DIRTY;
    }
    call(c, call_flags);
}
```

**脚本执行期间的原子性**来自单线程：`evalGenericCommand` 里 `luaCallFunction` 一直跑到脚本结束或超时，期间不会回到事件循环，所以**没有其他客户端的命令能插进来**。

### 4.4.1 脚本里出错：`call` 中止，`pcall` 捕获

Lua 里调用 Redis 命令有两种方式，出错时的行为完全不同：

```c
// src/script_lua.c
/* redis.call() */
static int luaRedisCallCommand(lua_State *lua) {
    return luaRedisGenericCommand(lua,1);   /* raise_error = 1 */
}

/* redis.pcall() */
static int luaRedisPCallCommand(lua_State *lua) {
    return luaRedisGenericCommand(lua,0);   /* 不抛 Lua 错误，返回错误表 */
}
```

- **`redis.call()`**：命令出错时直接抛出 Lua 错误，**脚本中止**，前面已经执行的写不会回滚
- **`redis.pcall()`**：命令出错时返回一个 `{err = "..."}` 的表，脚本可以继续执行、自行处理

这同样印证了"Redis 没有事务回滚"——即使在 Lua 里，写了一半出错也不会撤销。需要保证多步写的完整性时，只能靠提前校验参数（比如先 `GET` 判断类型），不要依赖"出错自动回滚"。

### 4.5 脚本超时：BUSY 与 SCRIPT KILL

如果脚本跑了太久，主线程被卡住，Redis 会开始回复 `BUSY` 错误给其他客户端。这时有两个选择：

| 命令 | 什么时候能用 |
|---|---|
| `SCRIPT KILL` | 脚本**没有执行过写命令**时 |
| `SHUTDOWN NOSAVE` | 脚本已经写过数据时——只能硬杀（丢数据） |

```c
// src/script.c
void scriptKill(client *c, int is_eval) {
    if (!curr_run_ctx) {
        addReplyError(c, "-NOTBUSY No scripts in execution right now.");
        return;
    }
    if (curr_run_ctx->flags & SCRIPT_WRITE_DIRTY) {
        addReplyError(c,
            "-UNKILLABLE Sorry the script already executed write "
            "commands against the dataset. You can either wait the "
            "script termination or kill the server in a hard way "
            "using the SHUTDOWN NOSAVE command.");
        return;
    }
    curr_run_ctx->flags |= SCRIPT_KILLED;
    addReply(c, shared.ok);
}
```

这个限制的原因很直接：**脚本已经写了部分数据，杀掉它就会留下不一致的中间状态**——和事务"不支持回滚"是同一个逻辑。

超时阈值配置：

```c
// src/config.c
createLongLongConfig("busy-reply-threshold", "lua-time-limit", MODIFIABLE_CONFIG,
    0, LONG_MAX, server.busy_reply_threshold, 5000, INTEGER_CONFIG, NULL, NULL),
```

**默认 5000ms**——超过这个时间还没跑完，Redis 会给其他客户端回复 BUSY。

### 4.6 Pipeline 不是服务端机制

Pipeline 是**客户端行为**：客户端把多条命令一次性写入 socket（一次性 `send`），服务端按正常流程逐条读取、逐条执行、逐条回复，客户端再一次性读回所有响应。

- 服务端**没有任何"Pipeline 模式"**
- 本质上就是普通命令，只是网络往返次数从 N 次变成 1 次
- 所以 **Pipeline 里的命令之间可以插入其他客户端的命令**——没有原子性

用代码看更清楚：MULTI/EXEC 的命令本身也可以放进 Pipeline 一起发送——**这两者是正交的**，经常组合使用。

---

## 五、设计取舍

### 5.1 为什么事务不支持回滚

这是 Redis 事务最常被吐槽的点。官方的解释是：

1. **回滚需要 undo log**：每条命令执行前要记录旧值，内存和 CPU 开销大
2. **运行时错误通常是程序 bug**：比如对字符串执行 `INCR`，这种错误应该在开发阶段就暴露，而不是靠"回滚"来兼容
3. **Redis 的定位**：它更鼓励用 Lua 脚本做"读-改-写"的原子操作，而不是依赖事务的语义

### 5.2 MULTI/EXEC vs Lua

| 维度 | MULTI/EXEC | Lua |
|---|---|---|
| 原子性 | 执行不被打断 | 执行不被打断 |
| 条件逻辑 | 不能在中间判断 | 可以写 if/循环 |
| 返回中间结果 | 数组返回每条结果 | 只能 return 一个值 |
| 阻塞风险 | 低（每条命令都很短） | **高**（脚本不可中断） |
| 调试 | 容易 | 脚本缓存、EVALSHA 需注意 NOSCRIPT |

**如果只是"几条命令连续执行"，用 MULTI；如果"根据前一步的结果决定下一步写什么"，用 Lua。**

### 5.3 Lua 的代价：阻塞主线程

脚本执行期间整个 Redis 服务是停的。所以：

- **不要在脚本里写死循环**——除了 `SCRIPT KILL`，没有别的办法中断（且已写过数据时还杀不掉）
- **脚本要短**：把复杂逻辑拆成多个小脚本
- 监控应用端超时，别让脚本成为"雪崩触发点"

### 5.4 Pipeline 的代价：错误处理复杂

Pipeline 只保证"批量发送"，不保证"批量成功"。某条命令报错时，后面几条仍会正常执行，客户端需要自己解析每条响应。

---

## 六、生产视角

### 6.1 MULTI 里能 WATCH 吗

不能。`watchCommand` 直接返回错误 `"WATCH inside MULTI is not allowed"`。正确顺序是：**先 WATCH，再 MULTI，再排队，最后 EXEC**。

### 6.2 EVAL 还是 EVALSHA

- `EVAL script numkeys key...`：每次发送完整脚本，服务端用缓存（按 sha1 查找）
- `EVALSHA sha1 numkeys key...`：只发 40 位 sha1，省带宽
- 若返回 `NOSCRIPT`：说明脚本不在缓存里（比如重启了、`SCRIPT FLUSH` 了），客户端可以回退用 EVAL 重新加载

### 6.3 Cluster 下的 Lua

在 Redis Cluster 中，脚本涉及的所有 key **必须在同一个槽**（否则报 CROSSSLOT）。7.0+ 提供了 `SCRIPT_FLAG_ALLOW_CROSS_SLOT`，但这是给特定场景的避讳手段，默认还是要求同槽。

### 6.5 脚本的复制：默认是 effects replication

Redis 5.0 之前脚本是"把整段脚本发给从库重放"，后来改为**复制脚本实际执行的写命令**（effects replication）。7.x 里默认就是这个模式，旧的 `redis.replicate_commands()` 已经废弃：

```c
// src/eval.c
/* redis.replicate_commands()
 * DEPRECATED: Now do nothing and always return true. */
int luaRedisReplicateCommandsCommand(lua_State *lua) {
    lua_pushboolean(lua,1);
    return 1;
}
```

为什么改？脚本里可能调用了 `TIME`、`RANDOMKEY` 这类**非确定性命令**，如果让从库重放脚本，可能得到不同结果。改成复制效果（实际执行的 `SET`/`LPUSH` 等写命令）后，主从数据天然一致。

脚本内还可以用 `redis.set_repl()` 控制复制范围：

```lua
-- REPL_NONE / REPL_AOF / REPL_REPLICA / REPL_ALL
redis.set_repl(redis.REPL_NONE)   -- 关闭本脚本写命令的复制
```

底层实现是 `scriptSetRepl()` 修改 `run_ctx->repl_flags`，只允许 `PROPAGATE_AOF | PROPAGATE_REPL` 两种标志。

### 6.4 看慢日志定位慢脚本

```bash
SLOWLOG GET 10
# 如果看到 EVAL 或 EVALSHA 很慢，说明脚本有问题
```

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："Redis 事务是原子性的吗"

**及格**：
> Redis 事务用 MULTI/EXEC 包裹，执行时不会被其他命令打断，所以是原子的。但是不支持回滚。

**良好**：
> 分情况说：MULTI/EXEC 保证"执行期间不被插入"，所以隔离性有了。但有两种失败：入队阶段语法错误 → EXECABORT，整个事务不执行；执行阶段运行时错误（如对字符串 INCR）→ 那条报错，其他继续。**没有回滚**。
>
> 另外，事务内禁止阻塞命令（`CLIENT_DENY_BLOCKING`），并且 WATCH 的 key 被修改会导致 EXEC 返回 nil。

**优秀**：
> 补充源码细节：
>
> - `MULTI` 只是设 `CLIENT_MULTI` 标志，命令进入 `mstate` 队列
> - 入队错误会置 `CLIENT_DIRTY_EXEC`；WATCH 的 key 被修改会置 `CLIENT_DIRTY_CAS`（`touchWatchedKey`）
> - EXEC 检查这两个标志：DIRTY_EXEC 返回 EXECABORT，DIRTY_CAS 返回 nil
> - 执行循环逐条 `call()`，期间 `server.in_exec = 1`，`CLIENT_DENY_BLOCKING` 禁止阻塞
> - 如果要条件逻辑，用 Lua 而不是 MULTI/EXEC

### 7.2 追问："Pipeline 和 MULTI/EXEC 有什么区别"

> Pipeline 是客户端把多条命令合并发送，减少 RTT；服务端不保证执行期间不被其他客户端插入，所以**没有原子性**。
>
> MULTI/EXEC 是服务端机制：命令先排队，EXEC 时连续执行，期间不被插入，**有隔离性但无回滚**。
>
> 两者可以组合用：在 Pipeline 里发一个完整的事务。

---

## 八、写在最后

事务、Lua、Pipeline，三种"批量"其实是三个不同维度的东西：

- **Pipeline**：网络层优化（省 RTT）
- **MULTI/EXEC**：执行层隔离（不被打断）
- **Lua**：逻辑层原子（服务端脚本）

它们的共同前提是 Redis 的**单线程执行模型**——原子性不是通过锁实现的，而是通过"不让别人插队"实现的。这个前提也带来了共同的代价：**任何长时间占用主线程的操作，都会成为全局的瓶颈**。

下一篇：**R9 · 主从复制——PSYNC 如何做到断点续传**。你会看到主从同步如何从"全量重新同步"演进到"断线后增量续传"。

---

*本文源码引用自 Redis 7.2.0（tag `2962227`）的 `src/multi.c`、`src/script.c`、`src/eval.c`、`src/server.h`、`src/config.c`。函数名以该版本为准。*
