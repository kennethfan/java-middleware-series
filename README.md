# Java 常用中间件源码深挖系列 · 构建说明

本目录存放系列文章及其配图。总纲见 [00-系列总纲.md](./00-系列总纲.md)，全系列索引入口见 [00-索引.html](./00-索引.html)（每个子系列只挂索引页）。

**GitHub 仓库**：<https://github.com/kennethfan/java-middleware-series> ｜ **GitHub Pages**：<https://kennethfan.github.io/java-middleware-series/>（入口 `index.html` 跳转到全局索引；根目录含 `.nojekyll` 以静态方式托管）。

---

## 目录结构

```
java-middleware-series/
├── 00-系列总纲.md
└── redis/
    ├── 01-单线程模型.md            # 成品（代码块已转图片引用）
    ├── 01-单线程模型.src.md        # 源稿（保留代码块，用于重建截图）
    ├── 01-单线程模型.html          # 公众号适配成品
    ├── 01-单线程模型-figs/         # ← 本篇独立目录
    │   ├── code-1..N.png           # 代码截图
    │   ├── fig1-xxx.png            # 内容配图
    │   ├── web/*.jpg               # 压缩版（HTML 引用）
    │   └── r1-cover-*.png          # 封面 1880×800 + 1080×460
    ├── build_r1_html.py            # Markdown → HTML
    └── gen_r1_cover.py             # 封面生成
```

**每篇文章使用自己独立的 `<篇目>-figs/` 目录**，互不干扰。

---

## 双文件约定（重要）

每篇有两个 Markdown：

| 文件 | 内容 | 用途 |
|---|---|---|
| `<篇目>.src.md` | **保留代码块原文** | 唯一可信源，用于重建一切产物 |
| `<篇目>.md` | 代码块已替换为 `![代码 N](...)` | 对外发布、构建 HTML |

**为什么需要两个？**

代码截图必须从「含代码块的原文」生成。一旦成品里的代码块被替换成图片引用，就无法再从成品重建截图——只能改 `.src.md`，再重新走一遍流程。

> 历史教训：曾直接在成品上补写新章节并重跑截图，脚本只抽到新增的 1 个代码块，又从 `code-1.png` 开始编号，**覆盖了原有的第一张图**，导致正文配图错位。

---

## 一键重建代码截图

```bash
cd java-middleware-series/redis
python3 build_redis_code.py 02-SDS与编码转换
```

脚本流程（幂等，每次全量重生成）：

1. 从 `<篇目>.src.md` 抽取代码块（缺失时回退到 `.md`）
2. **先清空本篇 `figs/code-*.png`** —— 杜绝新旧批次混编
3. Pygments（Monokai）渲染 → 临时 HTML（放在 `/tmp`，避开中文路径问题）
4. `jet-hub-shots.js` 截图 → `code-1..N.png`（2x）
5. 校验张数、编号连续性、单图尺寸，异常直接退出

输出示例：

```
[1/5] 源稿 02-SDS与编码转换.src.md，代码块 21 个
[3/5] 已清理旧截图 21 张
[4/5] 截图完成：21 张
[5/5] 校验通过：21 张，编号 1..21
```

---

## 内容配图（手机端规范）

除**代码截图**和**封面图**外，所有内容配图 / 知识地图都必须按微信公众号手机端可读性设计：

- **逻辑画布宽 560px，竖排单栏**（避免三栏并排），手机正文宽约 343–390px 时正文仍约 12–13px
- 正文 18–20px、小节标题 21px、主标题 25–30px；行距 27px 左右
- Chrome 以 **2x** 渲染（1120px 宽），再缩到 **1080px 宽**；同时输出 PNG 与 `web/*.jpg`
- 模板：`mobile_fig.py`（`header` / `section` / `card` / `step` / `rows_card` / `knowledge_map` / `footer_box` / `render`）
- 代码截图保持原宽幅、不放大、不折行；封面图保持 1080×460 原样
- **2026-12-22 已全部重做**：Redis 16 张、Kafka 11 张、RocketMQ 10 张、MySQL 13 张（含 4 个索引页）、ES 2 张，共 52 张内容图均为 560px 竖排单栏；旧版 1080 逻辑宽内容图已无残留

---

## 写作 → 发布 完整流程

```bash
# 1. 写正文（含代码块），保存为 <篇目>.src.md

# 2. 生成代码截图
python3 build_redis_code.py <篇目>

# 3. 把代码块替换为图片引用，产出 <篇目>.md
python3 -c "
import re
from pathlib import Path
s = Path('<篇目>.src.md').read_text(encoding='utf-8')
n = 0
def repl(m):
    global n; n += 1
    return f'![代码 {n}](<篇目>-figs/code-{n}.png)'
Path('<篇目>.md').write_text(re.sub(r'\`\`\`\w*\n.*?\`\`\`', repl, s, flags=re.S), encoding='utf-8')
"

# 4. 生成内容配图（SVG → PNG → web JPG）
#    注意：SVG 写到拼音/ASCII 临时路径再用 Chrome 渲染，中文路径会导致 ERR_FILE_NOT_FOUND

# 5. 构建 HTML
python3 build_rN_html.py

# 6. 生成封面
python3 gen_rN_cover.py
```

---

## Redis 子系列进度

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| 索引 | `redis/00-索引.html` | 1179 | ✅ |
| 导读 | `redis/00-导读.html` | 1964 | ✅ |
| ① 单线程模型 | `redis/01-单线程模型.html` | 4021 | ✅ 核心 |
| ② SDS 与编码 | `redis/02-SDS与编码转换.html` | 3470 | ✅ 核心 |
| ③ dict 与 rehash | `redis/03-dict与rehash.html` | 3303 | ✅ 核心 |
| ④ RDB 持久化 | `redis/05-RDB持久化.html` | 3325 | ✅ 核心 |
| ⑤ Cluster 集群 | `redis/11-Cluster集群.html` | 3226 | ✅ 核心 |
| R4 跳表与压缩列表 | `redis/04-跳表与压缩列表.html` | 3714 | ✅ 扩展 |
| R6 AOF 持久化 | `redis/06-AOF持久化.html` | 2843 | ✅ 扩展 |
| R7 过期删除与内存淘汰 | `redis/07-过期删除与内存淘汰.html` | 3382 | ✅ 扩展 |
| R8 事务、Lua 与 Pipeline | `redis/08-事务Lua与Pipeline.html` | 2739 | ✅ 扩展 |
| R9 主从复制 | `redis/09-主从复制.html` | 2839 | ✅ 扩展 |
| R10 哨兵 Sentinel | `redis/10-哨兵Sentinel.html` | 2751 | ✅ 扩展 |
| R12 Stream 与缓存 | `redis/12-Stream与缓存.html` | 3020 | ✅ 扩展 |

**Redis 子系列 12 篇全部完成**（核心篇 5 + 扩展篇 7，含导读共 13 个文件），合计约 4.1 万中文字。

---

## Kafka 子系列进度

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| 索引 | `kafka/00-索引.html` | 1002 | ✅ |
| K1 日志而不是队列 | `kafka/01-日志而不是队列.html` | 2969 | ✅ 核心 |
| K2 稀疏索引与零拷贝 | `kafka/02-稀疏索引与零拷贝.html` | 2752 | ✅ 扩展 |
| K3 Producer.send 的完整旅程 | `kafka/03-Producer.send的完整旅程.html` | 2708 | ✅ 核心 |
| K4 幂等与事务生产者 | `kafka/04-幂等与事务生产者.html` | 2880 | ✅ 扩展 |
| K5 消费者组与 rebalance | `kafka/05-消费者组与rebalance.html` | 2711 | ✅ 核心 |
| K6 位移提交与消费语义 | `kafka/06-位移提交与消费语义.html` | 2788 | ✅ 扩展 |
| K7 ISR、HW 与 Leader Epoch | `kafka/07-ISR与副本一致性.html` | 2678 | ✅ 核心 |
| K8 Controller 与元数据管理 | `kafka/08-Controller与元数据管理.html` | 2722 | ✅ 扩展 |
| K9 消费积压排查 | `kafka/09-消费积压排查.html` | 2739 | ✅ 核心 |
| K10 调优与监控 | `kafka/10-调优与监控.html` | 2653 | ✅ 扩展 |

**Kafka 子系列 10 篇全部完成**（核心篇 5 + 扩展篇 5，含索引共 11 个文件），合计约 2.8 万中文字。源码版本 Apache Kafka 3.7.0。

---

## RocketMQ 子系列进度

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| 索引 | `rocketmq/00-索引.html` | 1069 | ✅ |
| RQ1 队列模型 | `rocketmq/01-队列模型.html` | 2710 | ✅ 核心 |
| RQ2 CommitLog 与 ConsumeQueue | `rocketmq/02-CommitLog与ConsumeQueue.html` | 2695 | ✅ 核心 |
| RQ3 生产者发送与路由 | `rocketmq/03-生产者发送与路由.html` | 2521 | ✅ 扩展 |
| RQ4 Push 消费与长轮询 | `rocketmq/04-Push消费与长轮询.html` | 2442 | ✅ 扩展 |
| RQ5 顺序与重试死信 | `rocketmq/05-顺序与重试死信.html` | 3042 | ✅ 扩展 |
| RQ6 事务消息 | `rocketmq/06-事务消息.html` | 2802 | ✅ 核心 |
| RQ7 延迟消息与定时 | `rocketmq/07-延迟消息与定时.html` | 2669 | ✅ 扩展 |
| RQ8 NameServer 与高可用 | `rocketmq/08-NameServer与高可用.html` | 2776 | ✅ 核心 |
| RQ9 Kafka vs RocketMQ | `rocketmq/09-Kafka与RocketMQ对比.html` | 2722 | ✅ 核心 |

**RocketMQ 子系列 9 篇全部完成**（核心篇 5 + 扩展篇 4，含索引共 10 个文件），合计约 2.4 万中文字。源码版本 Apache RocketMQ 5.2.0。

> 构建脚本：`cd rocketmq && python3 build_rocketmq_code.py <篇目>`；封面用橙色强调色（`gen_rq1_cover.py`）。
> 注意：总纲里 RQ1 的源码锚点 `TopicMessageQueue` 在 5.2.0 中不存在，实际用 `MessageQueue`、`TopicConfig`、`QueueData`、`TopicPublishInfo`。

---

## MySQL 子系列进度

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| 索引 | `mysql/00-索引.html` | 1105 | ✅ |
| M1 InnoDB 页结构 | `mysql/01-InnoDB页结构.html` | 2948 | ✅ 核心 |
| M2 B+ 树与聚簇索引 | `mysql/02-B+树与聚簇索引.html` | 2867 | ✅ 核心 |
| M3 change buffer 与 AHI | `mysql/03-changebuffer与AHI.html` | 2722 | ✅ 扩展 |
| M4 一条 SQL 的执行全流程 | `mysql/04-SQL执行全流程.html` | 2772 | ✅ 核心 |
| M5 优化器为什么选错索引 | `mysql/05-优化器为什么选错索引.html` | 2917 | ✅ 扩展 |
| M6 索引失效十种场景 | `mysql/06-索引失效十种场景.html` | 3605 | ✅ 扩展 |
| M7 三种日志各管什么 | `mysql/07-三种日志各管什么.html` | 2823 | ✅ 核心 |
| M8 MVCC 与 ReadView | `mysql/08-MVCC与ReadView.html` | 2840 | ✅ 扩展 |
| M9 锁体系 | `mysql/09-锁体系.html` | 2809 | ✅ 扩展 |
| M10 next-key lock | `mysql/10-next-key-lock.html` | 2895 | ✅ 核心 |
| M11 主从复制与读写分离 | `mysql/11-主从复制与读写分离.html` | 3278 | ✅ 扩展 |
| M12 MGR 与分库分表 | `mysql/12-MGR与分库分表.html` | 4130 | ✅ 扩展 |

**MySQL 子系列 12 篇全部完成**（核心篇 5 + 扩展篇 7，含索引共 13 个文件），合计约 3.7 万中文字。源码版本 MySQL 8.0.40。

> 构建脚本：`cd mysql && python3 build_mysql_code.py <篇目>`；封面用青色强调色（`gen_m1_cover.py`）；源码用 `https://cdn.jsdelivr.net/gh/mysql/mysql-server@mysql-8.0.40/<path>` 拉取。
> 注意：`rem/rec.h` 在 `storage/innobase/rem/` 而不是 `include/` 下；记录头常量用它，页头常量在 `page0types.h`。

---

## Elasticsearch 子系列进度

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| 索引 | `elasticsearch/00-索引.html` | 1006 | ✅ |
| E1 倒排索引 | `elasticsearch/01-倒排索引.html` | 2767 | ✅ 核心 |
| E2 分词器与 FST 词典 | `elasticsearch/02-分词器与FST词典.html` | 2726 | ✅ 扩展 |
| E3 Postings 与 doc values | `elasticsearch/03-Postings与docvalues.html` | 2626 | ✅ 扩展 |
| E4 segment 不可变与 merge 策略 | `elasticsearch/04-segment不可变与merge策略.html` | 3292 | ✅ 核心 |
| E5 refresh、flush 与 translog | `elasticsearch/05-refresh-flush与translog.html` | 3195 | ✅ 核心 |
| E6 query-then-fetch 与 BM25 | `elasticsearch/06-query-then-fetch与BM25.html` | 3457 | ✅ 核心 |
| E7 聚合分析的内存代价 | `elasticsearch/07-聚合分析内存代价.html` | 2967 | ✅ 扩展 |
| E8 分片路由与副本一致性 | `elasticsearch/08-分片路由与副本一致性.html` | 3563 | ✅ 扩展 |
| E9 集群选主与脑裂防护 | `elasticsearch/09-集群选主与脑裂防护.html` | 3475 | ✅ 扩展 |
| E10 深度分页、mapping 爆炸与调优 | `elasticsearch/10-深分页-mapping爆炸与调优.html` | 3789 | ✅ 核心 |

**Elasticsearch 子系列：10/10 完成（核心 5/5、扩展 5/5，含索引共 11 个文件）**。源码版本 Elasticsearch 8.15.0 + Lucene 9.11.1。

> 构建脚本：`cd elasticsearch && python3 build_es_code.py <篇目>`；封面用琥珀强调色（`gen_e1_cover.py`）；源码用 jsDelivr commit SHA 拉取：ES `@1a77947f34deddb41af25e6f0ddb8e830159c179`，Lucene `@0c087dfdd10e0f6f3f6faecc6af4415e671a9e69`（Lucene tag 带斜杠，jsDelivr 需用 commit SHA）。
> 注意：总纲 E1 锚点 `InvertedIndex.java` 在 Lucene 9.11.1 不存在，实际用 `TermsEnum` / `PostingsEnum` / `Lucene99PostingsFormat` / `Lucene99PostingsWriter` / `FreqProxTermsWriter` / `FST`；`IndexWriter`、`TieredMergePolicy` 等都在 Lucene 仓库，不在 ES 仓库。
> 内容配图：ES 全部 10 篇 + 索引页均已按手机端规范制作（`mobile_fig.py`，560px 逻辑宽竖排单栏）；旧系列（Redis/Kafka/RocketMQ/MySQL）也已全部重做（2026-12-22）。
> 系列索引：`elasticsearch/00-索引.html`（10 篇总览 + 知识地图 + 源码对照 + 关键数字速查）；构建用 `build_es_index_html.py`、`gen_es_index_figs.py`、`gen_es_index_cover.py`。

---

## ZooKeeper 子系列进度

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| 索引 | `zookeeper/00-索引.html` | 1291 | ✅ |
| Z1 注册中心与 CAP | `zookeeper/01-注册中心与CAP.html` | 3500 | ✅ 核心 |
| Z2 ZNode 与节点类型 | `zookeeper/02-ZNode与节点类型.html` | 3287 | ✅ 核心 |
| Z3 Watcher 机制 | `zookeeper/03-Watcher机制与惊群.html` | 3508 | ✅ 扩展 |
| Z4 Zab 协议 | `zookeeper/04-Zab协议与崩溃恢复.html` | 3822 | ✅ 核心 |
| Z5 Leader 选举 | `zookeeper/05-Leader选举-FastLeaderElection.html` | 3520 | ✅ 核心 |
| Z6 分布式锁与选主 | `zookeeper/06-分布式锁与选主.html` | 3594 | ✅ 核心 |
| Z7 ZK 运维 | `zookeeper/07-ZK运维-脑裂容量连接数.html` | 3962 | ✅ 扩展 |

**ZooKeeper 子系列：7/7 完成（核心 5/5、扩展 2/2，含索引共 8 个文件）**。源码版本 ZooKeeper 3.9.7（tag `release-3.9.7`，commit `0cc8919035e246f6a6e3ebb4ef1df15c4243bce7`）。

> 构建脚本：`cd zookeeper && python3 build_zk_code.py <篇目>`（支持 java/bash/properties，复用 `../jet-hub-shots.js`）；HTML 用 `build_z1_html.py`（绿色强调色 `#1f7a4d`），封面用 `gen_z1_cover.py`。
> 源码拉取：jsDelivr `gh/apache/zookeeper@0cc8919035e246f6a6e3ebb4ef1df15c4243bce7/<path>`；注意 ZK 3.9.7 的 `ZooKeeperServer.DEFAULT_TICK_TIME=3000`（不是 2000），`initLimit`/`syncLimit` 无默认、必填；`QuorumPeerConfig` 的 `peerType` 默认 `PARTICIPANT`。
> 内容配图：`gen_z1_figs.py`（绿色强调色 `#1f7a4d`），手机端 560px 竖排单栏；源码 `QuorumMaj`、`SessionTrackerImpl`、`DataTree`、`ZooKeeper.sync`、`ClientCnxn` 等已核对。
> 新增 Z2：`DataTree.java`/`DataNode.java`/`PrepRequestProcessor.java`/`FinalRequestProcessor.java`/`EphemeralType.java`/`ContainerManager.java`/`ZooKeeper.java`/`CreateMode.java` 已核对；Z2 规格：3287 中文字、18 张代码图 + 1 张内容图、8 章。
> 新增 Z3：`WatchManager.java`/`WatcherMode.java`/`DataTree.java`/`ServerWatcher.java`/`ServerCnxn.java`/`NIOServerCnxn.java`/`ClientCnxn.java`/`ZKWatchManager.java`/`ZKClientConfig.java`/`ZooKeeper.java`/`Watcher.java`/`AddWatchMode.java` 已核对；Z3 规格：3508 中文字、18 张代码图 + 1 张内容图、8 章。注意 3.9.7 通知带 zxid、发送前有 READ ACL 校验。
> 新增 Z4：`Leader.java`/`LearnerHandler.java`/`Learner.java`/`Follower.java`/`FollowerZooKeeperServer.java`/`LeaderZooKeeperServer.java`/`ProposalRequestProcessor.java`/`SendAckRequestProcessor.java`/`FollowerRequestProcessor.java`/`SyncedLearnerTracker.java`/`CommitProcessor.java`/`SyncRequestProcessor.java`/`ZooKeeperServer.java`/`ZKDatabase.java`/`FileTxnSnapLog.java`/`ZxidUtils.java`/`QuorumPeer.java`/`QuorumPeerConfig.java`/`zookeeper.jute` 已核对；Z4 规格：3822 中文字、20 张代码图 + 1 张内容图、8 章。要点：ZXID=epoch<<32|counter、先 fsync 再 ACK、overhang 与 DIFF/TRUNC/SNAP、`NEWLEADER`/`UPTODATE` 屏障。
> 新增 Z5：`FastLeaderElection.java`/`QuorumCnxManager.java`/`QuorumPeer.java`/`QuorumPeerConfig.java`/`Vote.java`/`QuorumMaj.java`/`SyncedLearnerTracker.java`/`Election.java` 已核对；Z5 规格：3520 中文字、17 张代码图 + 1 张内容图、8 章。重要修正：3.9.7 已无 `LeaderElection.java`，`electionAlg` 只支持 3；`finalizeWait=200ms`、`notTimeout` 200ms→60s；`(peerEpoch, zxid, sid)` 比较；`QuorumCnxManager` sid 大者连小者。
> 新增 Z6：`zookeeper-recipes-lock` 的 `WriteLock.java`/`ZNodeName.java`/`ProtocolSupport.java`/`LockListener.java`、`zookeeper-recipes-election` 的 `LeaderElectionSupport.java`/`LeaderOffer.java`/`LeaderElectionAware.java` 已核对；Z6 规格：3594 中文字、17 张代码图 + 1 张内容图、8 章。要点：3.9.7 lock recipe 仅有 `WriteLock`（无 ReadLock）；EPHEMERAL_SEQUENTIAL + 排序 + 前驱 exists + 一次性 watch；`exists` 返回 null 时 `WriteLock` 无 watch 返回 false；LeaderElectionSupport `n_` 前缀与 `FAILED` 状态；生产用 Curator + fencing。
> 新增 Z7：`QuorumPeerConfig.java`/`ZooKeeperServer.java`/`ServerCnxnFactory.java`/`NIOServerCnxnFactory.java`/`SyncRequestProcessor.java`/`FileTxnLog.java`/`FilePadding.java`/`PurgeTxnLog.java`/`FourLetterCommands.java`/`AdminServerFactory.java`/`JettyAdminServer.java`/`JvmPauseMonitor.java`/`BinaryInputArchive.java`/`Request.java`/`ServerCnxn.java` 与 `zookeeperAdmin.md` 已核对；Z7 规格：3962 中文字、16 张代码图 + 1 张内容图、8 章。要点：`forceSync=yes`；`maxClientCnxns=60`/IP、`maxCnxns=0` 不限；`globalOutstandingLimit=1000`；3.9.7 `multiRead.maxOps=1000`/`maxResponseBytes=64MB`；`jute.maxbuffer=0xfffff` 只能 `-D` 且两端一致；`snapCount=100000`、`snapSizeLimitInKb=4GB`、`preAllocSize=64MB`、`autopurge` 默认关/保留 3；4lw 默认仅 `srvr`(+`isro`)；AdminServer 默认 0.0.0.0:8080 需 `admin.enableServer=false`；`jvm.pause.monitor` 默认 false；`zoo.cfg` 未识别键→`zookeeper.<key>`。
> 顺带修正 Z4：`zookeeper.maxBatchSize` 默认值应为 1000（原表误写 0）；Z4/Z5 表格中代码内 `\|` 改为不含竖线的表述，避免 HTML 表格被竖线拆列，两个 HTML 已重建。
> 系列索引：`zookeeper/00-索引.html`（7 篇总览 + 手机版知识地图 + 源码对照 + 关键数字/易错点速查）；构建用 `build_zk_index_html.py`、`gen_zk_index_figs.py`、`gen_zk_index_cover.py`，配图 `zookeeper/00-索引-figs/fig1-map.png`（web JPG）。

---

## HBase 子系列进度

> 插入位置：ZooKeeper 之后、Nacos 之前（总纲 子系列七）。

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| H1 三层骨架 | `hbase/01-三层骨架.html` | 4619 | ✅ 核心 |
| H2 写入路径 | `hbase/02-写入路径WAL与MemStore.html` | 4297 | ✅ 核心 |
| H3 读取路径 | `hbase/03-读取路径与BlockCache.html` | 4381 | ✅ 核心 |
| H4 合并与分裂 | `hbase/04-Compaction与Region分裂.html` | 5567 | ✅ 核心 |
| H5 高可用恢复 | `hbase/05-高可用与WAL恢复.html` | 5330 | ✅ 核心 |
| H6 MVCC 并发 | `hbase/06-MVCC与并发读写.html` | 5675 | ✅ 扩展 |
| H7 RowKey 与索引 | `hbase/07-RowKey设计与二级索引.html` | 6241 | ✅ 扩展 |
| H8 运维与调优 | `hbase/08-HBase运维与调优.html` | 4683 | ✅ 扩展 |
| 索引 | `hbase/00-索引.html` | 2326 | ✅ |

**HBase 子系列：8/8（核心 5/5、扩展 3/3），系列索引已完成**。源码版本 Apache HBase **2.6.7**（tag `rel/2.6.7`，commit `a1fad67ad9df4e81335b0524efbc7743fd6be811`）。

> 源码拉取：jsDelivr `gh/apache/hbase@a1fad67ad9df4e81335b0524efbc7743fd6be811/<path>` 或 `@rel/2.6.7/<path>`（已验证 `HRegion.java`、`HRegionServer.java`、`HMaster.java`、`HStore.java`、`DefaultMemStore.java`、`WAL.java`、`WALSplitter.java`、`CompactSplit.java`、`ProcedureExecutor.java`、`ServerCrashProcedure.java`、`AssignmentManager.java`、`BucketCache.java` 等可访问）。WAL 接口在 `org/apache/hadoop/hbase/wal/WAL.java`（不在 `regionserver/wal`）；`AssignmentManager` 在 `master/assignment/`；`BucketCache` 在 `io/hfile/bucket/`。
> 构建脚本：`cd hbase && python3 build_hbase_code.py <篇目>`（java/bash/properties）；HTML 用 `build_h1_html.py`～`build_h8_html.py`，封面用 `gen_h1_cover.py`～`gen_h8_cover.py`（橙色 `#c2410c`）；内容配图用 `gen_h1_figs.py`～`gen_h8_figs.py`（复用 `../mobile_fig.py`，560px 竖排单栏）。
> 新增 H1：`HMaster.java`/`ActiveMasterManager.java`/`ServerManager.java`/`RegionServerTracker.java`/`HRegionServer.java`/`HRegion.java`/`HStore.java`/`RegionInfo.java`/`ZNodePaths.java`/`ZKWatcher.java`/`ZKConnectionRegistry.java` 与 `hbase-default.xml` 已核对；H1 规格：4619 中文字、23 张代码图 + 1 张内容图、8 章。
> H1 要点：`HMaster extends HRegionServer`；RS 先 RPC `regionServerStartup` 拿 `ServerName`，再创建 `/hbase/rs/<sn>` 临时节点；Master 用 `/hbase/master` 临时节点选主（备主 `/hbase/backup-masters/<sn>`）；RS 节点消失 → `RegionServerTracker` → `ServerManager.expireServer` → `submitServerCrash`（SCP）；客户端默认 `ZKConnectionRegistry` 经 `/hbase/meta-region-server*` 找 meta 后直连 RS；默认 `hbase.rootdir` 为 `${hbase.tmp.dir}/hbase`、`hbase.cluster.distributed=false`、`zookeeper.session.timeout=90000`（ZK 端 `maxSessionTimeout` 可钳制）；2.6 的 `MasterRegion` 存 Region/Manager 状态，ZK 仍负责选举/RS 名单/meta 引导。
> 新增 H2：`HRegion.java`/`HStore.java`/`RSRpcServices.java`/`MemStoreFlusher.java`/`DefaultStoreFlusher.java`/`DefaultMemStore.java`/`AbstractMemStore.java`/`WAL.java`/`WALFactory.java`/`WALEdit.java`/`WALKeyImpl.java`/`AbstractFSWAL.java`/`FSHLog.java`/`FSWALEntry.java`/`Durability.java` 已核对；H2 规格：4297 中文字、26 张代码图 + 1 张内容图、8 章。
> H2 要点：`HRegion.doMiniBatchMutate` 6 步（行锁→prepare→WALEdit→append+sync→MemStore→mvcc complete）；`WAL.appendData` 只分配 sequenceId + 入队、不同步，`HRegion.sync` 按 durability 分流；默认 `hbase.wal.hsync=false` → `SYNC_WAL`（hflush）；`hbase.wal.provider=default` → `AsyncFSWALProvider`（不支持回退 `FSHLogProvider`），meta 走独立 meta WAL；MemStore active/snapshot 双缓冲；触发线 128MB / 4× 阻塞 / RS 全局 40% 堆；flush 顺序 `START_FLUSH`（prepare 后 sync）→ 临时 HFile → commit → `COMMIT_FLUSH`（sync=true），失败写 `ABORT_FLUSH` 并 `DroppedSnapshotException` abort RS；WAL sync 超时默认 5 分钟。
> 新增 H3：`HRegion.java`/`RegionScannerImpl.java`/`HStore.java`/`StoreScanner.java`/`StoreFileScanner.java`/`StoreFileReader.java`/`KeyValueHeap.java`/`RSRpcServices.java`/`HFileReaderImpl.java`/`HFileBlockIndex.java`/`CacheConfig.java`/`LruBlockCache.java`/`CombinedBlockCache.java`/`HFileBlock.java`/`BloomFilterFactory.java` 已核对；H3 规格：4381 中文字、19 张代码图 + 1 张内容图、8 章。
> H3 要点：`Get` 也是 `new Scan(get)`，与 Scan 共用 `RegionScannerImpl`/`StoreScanner`/`KeyValueHeap`；`HStore.getScanners` 合并命中 key range 的 HFile、MemStore active/snapshot；`StoreScanner.selectScannersFrom` 先按 TTL/key range/Bloom 过滤 HFile，默认 Bloom 为 `ROW` 且仅点查 `Get` 生效（`ROWPREFIX_FIXED_LENGTH` 例外）；`StoreFileScanner` 跳过 seqId > readPt；HFile 用多级 block index 定位 data block，`BlockCacheKey` 查 block cache，默认 L1 `LruBlockCache` 0.4 堆（policy=LRU，priority 25/50/25），`BucketCache` 默认关、开启后 `CombinedBlockCache` 的 meta 放 L1、data 放 L2；index/Bloom 默认尽量缓存；大 Scan 设 `cacheBlocks=false`；`hbase.table.max.rowsize=1GB`、server/client scanner 结果上限 100MB/2MB、scanner lease 默认 60s。
> 新增 H4：`HStore.java`/`CompactSplit.java`/`SplitRequest.java`/`HRegion.java`/`HRegionServer.java`/`CompactionConfiguration.java`/`RatioBasedCompactionPolicy.java`/`ExploringCompactionPolicy.java`/`SortedCompactionPolicy.java`/`DefaultStoreEngine.java`/`Compactor.java`/`RegionSplitPolicy.java`/`SteppingSplitPolicy.java`/`HRegionFileSystem.java`/`SplitTableRegionProcedure.java`/`MergeTableRegionsProcedure.java` 已核对；H4 规格：5567 中文字、19 张代码图 + 1 张内容图、8 章。
> H4 要点：默认 compaction 策略是 `ExploringCompactionPolicy`（`DefaultStoreEngine`）；min 3/max 10/ratio 1.2/offpeak 5.0/min.size 128MB/major 7 天±50%/throttle 2.5GB；`Compactor.getScanType` 仅在 `request.isAllFiles()` 时用 `COMPACT_DROP_DELETES`，否则 `RETAIN`（major 目标不等于一定清 deletes）；compact 顺序：`.tmp` 写新 HFile → commit/replace → WAL compaction marker → 删旧；默认 split 策略 `SteppingSplitPolicy`：当前 RS 同表 1 个 Region 时阈值 `2×flush=256MB`，否则 `hbase.hregion.max.filesize=10GB`（jitter 0.25≈±12.5%），`overallfiles=false` 按最大 Store，`regionSplitLimit=1000`；Split 由 `SplitRequest` 发 `READY_TO_SPLIT`，Master `SplitTableRegionProcedure` 关父→子目录 Reference→maxSeqId→Meta→开子；Merge 由 `MergeTableRegionsProcedure` 检查同表/相邻或重叠/在线/默认副本/merge switch/快照/merge qualifier→关闭→`Reference.createTopReference`→Meta→开 merged；两者不复制 HFile，引用靠后续 Compaction 实体化/清理；Normalizer 表级默认关、`merge.enabled=true`、阈值 ≥3 Region/≥3 天/≥1MB/≤100。
> 新增 H5：`HMaster.java`/`ServerManager.java`/`SplitWALManager.java`/`ServerCrashProcedure.java`/`SplitWALProcedure.java`/`SplitWALRemoteProcedure.java`/`RegionProcedureStore.java`/`MasterRegion.java`/`MasterRegionFactory.java`/`ProcedureExecutor.java`/`Procedure.java`/`WALSplitter.java`/`WALSplitUtil.java`/`HRegion.java`/`SplitLogWorker.java`/`SplitWALCallable.java`/`AssignmentManager.java`/`RegionStateStore.java` 已核对；H5 规格：5330 中文字、17 张代码图 + 1 张内容图、8 章。
> H5 要点：2.6.7 active Master 的 ProcedureStore 是 `RegionProcedureStore`（`MasterRegion` 的 `master:store`/`MasterData`，`proc:d` 列存 Procedure protobuf，删除先写空值、`cleanup()` 再删以保留 max procId），旧 `MasterProcWALs`/`WALProcedureStore` 目录由 `tryMigrate` 自动迁移；新主打开 MasterRegion 时死主 WAL 目录被标 `-dead`、`recoverFileLease` 后 rename 到 `recovered.wals` 并回放，随后 `RegionProcedureStore.load` → `ProcedureTree.build` → `ProcedureExecutor.init/loadProcedures` 恢复状态、锁与 rollback 栈，worker 稍后由 `startProcedureExecutor/startWorkers` 启动；默认 `hbase.master.procedure.threads=max(cpu/4,16)`、`hbase.procedure.abort.on.corruption=false`、`hbase.master.scp.retain.assignment=false`；RS 崩溃：`/hbase/rs` 消失 → `ServerManager.expireServer` → `submitServerCrash`（splitWal=true）→ `ServerCrashProcedure`：带 meta 先 `SPLIT_META_LOGS`/`ASSIGN_META`，普通分支 `GET_REGIONS → markRegionsAsCrashed → SPLIT_LOGS → DELETE_SPLIT_WALS_DIR → ASSIGN → CLAIM_REPLICATION_QUEUES → FINISH`，非 meta 在 `waitMetaLoaded` 处 yield；默认 `hbase.split.wal.zk.coordinated=false`（ZK 版 deprecated），`SplitWALManager` 为每个 WAL 建 `SplitWALProcedure`（worker=在线RS×`hbase.regionserver.wal.max.splitters`，默认 2/RS），`ACQUIRE → DISPATCH → RELEASE`，派到活 RS 的 `SplitWALRemoteProcedure` → `SplitWALCallable` → `SplitLogWorker.splitLog` → `WALSplitter`；`WALSplitter` 跳过 replication marker/已删 Region/`lastFlushedSequenceId >= entry.seqId`/不需要的 meta marker，默认 `hbase.wal.split.to.hfile=false` 写 `<regionDir>/recovered.edits/<19位seqId>`（`WALSplitUtil`）；`HRegion.initializeRegionInternals` → `replayRecoveredEditsIfAny` 只重放 `key.seqId > store maxSeqId`、`restoreEdit` 写 MemStore、按 flush 阈值 flush、完成后删/归档 recovered edits、`mvcc.advanceTo(maxSeqId)`。
> 新增 H6：`MultiVersionConcurrencyControl.java`/`HRegion.java`/`RegionScannerImpl.java`/`StoreScanner.java`/`StoreFileScanner.java`/`SegmentScanner.java`/`DefaultMemStore.java`/`AbstractMemStore.java`/`MutableSegment.java`/`ImmutableSegment.java`/`Segment.java`/`HStore.java`/`Compactor.java`/`ReadPointCalculationLock.java`/`WALUtil.java`/`Query.java`/`IsolationLevel.java` 已核对；H6 规格：5675 中文字、20 张代码图 + 1 张内容图、8 章。
> H6 要点：每个 Region 一个 `MultiVersionConcurrencyControl`（`writePoint`/`readPoint`/`writeQueue`/`WriteEntry`）；写 `begin()` 递增 `writePoint` 入队，WAL `FSWALEntry.stampRegionSequenceId` 把 writeNumber 盖章为 Cell seqId；`complete` 只按队列连续前缀推进 readPoint（队头未完成会阻塞后面写可见，`completeAndWait` 等 `waitForRead`，每 10ms 检查、每 100 次打 `STUCK for`），成功路径 `completeAndWait`、marker/异常 `complete`（`HRegion.doMiniBatchMutate` finally、`WALUtil.doFullMarkerAppendTransaction`）；`advanceTo` 仅在无在途写（readPoint==writePoint）时可用于 replay/flush/recovery；读侧 `RegionScannerImpl` 构造时固定 readPt（显式 mvccReadPoint>0 / nonce / `region.getReadPoint(isolation)`；默认 `READ_COMMITTED`，`READ_UNCOMMITTED` 返回 `Long.MAX_VALUE` 绕过过滤），并注册进 `scannerReadPoints`；底层 `StoreFileScanner.skipKVsNewerThanReadpoint`、`SegmentScanner.updateCurrent` 跳过 `seqId > readPt`；`DefaultMemStore.getScanners` 合并 active+snapshot；`HRegion.getSmallestReadPoint=min(mvcc.readPoint, 所有开放 scanner readPt)`，供 `HStore.upsert`/`MutableSegment.upsert`（maxVersions=1 delta 只删 `Put` 且 seqId<=readpoint、至少留一版）与 `Compactor`（smallestReadPoint + minSeqIdToKeep/cleanSeqId）保护长扫描读版本；flush 的 `getNextSequenceId` 走 `mvcc.begin+completeAndWait`，marker 走 `WALKeyImpl(mvcc)`→append/sync→`complete`，`StoreScanner.reopenAfterFlush` 重开 scanners 仍用同一 readPt，replay flush 才 `mvcc.advanceTo(flushSeq)`；`hbase.region.readpoints.read.write.lock.enable` 默认 false（单锁），`hbase.client.scanner.caching` 默认 2147483647、`max.result.size` 2MB、`timeout.period` 60000。
> 新增 H7：`HConstants.java`/`Mutation.java`/`MutableRegionInfo.java`/`HRegion.java`/`HRegionLocator.java`/`RegionLocator.java`/`HBaseAdmin.java`/`HMaster.java`/`ModifyRegionUtils.java`/`CreateTableProcedure.java`/`Scan.java`/`ClientUtil.java`/`PrefixFilter.java`/`RSRpcServices.java`/`RegionObserver.java`/`RegionCoprocessor.java`/`CoprocessorHost.java`/`RegionCoprocessorHost.java`/`Bytes.java` 已核对；H7 规格：6241 中文字、21 张代码图 + 1 张内容图、8 章。
> H7 要点：RowKey 是 `byte[]`，`HConstants.MAX_ROW_LENGTH=Short.MAX_VALUE=32767`；`Mutation.checkRow` 拒绝 null/空/超长；RowKey 按无符号字节序（`Bytes.compareTo`/`CellComparatorImpl`），Region 区间 start 含/end 不含（`MutableRegionInfo.containsRange/containsRow`、`HRegion.rowIsInRange`）；`HRegionLocator.getRegionLocation` 走 `connection.locateRegion`，`RegionLocator.getStartEndKeys` 导出边界；预分区 `Admin.createTable(desc, byte[][] splitKeys)` → `HBaseAdmin.createTableAsync` 校验排序/空/重复 → `RequestConverter` → `HMaster.createTable` → `ModifyRegionUtils.createRegionInfos`（N 个 splitKey → N+1 个 RegionInfo，首 start null/末 end null）→ `CreateTableProcedure`，`waitForAllRegionsOnline` 等 `(N+1)*regionReplication`；Range 重载要求 numRegions≥3，`Bytes.split(start,end,numRegions-3)`；预分区不改变单调 RowKey 尾部热点；前缀 Scan 用 `Scan.setStartStopRowForPrefixScan`（`setRowPrefixFilter` 2.5 起 deprecated），stop 由 `ClientUtil.calculateTheClosestNextRowKeyForPrefix` 按无符号 +1 处理 0xFF；`PrefixFilter` 是 Filter 层；HBase 2.6.7 核心无原生二级索引；索引表非唯一 key 建议 `salt+indexValue+mainRowKey`、唯一索引需 CAS/判重，查询先扫索引再 BatchGet 主表；CP SPI：`RegionCoprocessor.getRegionObserver()` 返回 `RegionObserver`（2.6.7 为 default 接口，不再依赖 BaseRegionObserver 基类）；`RegionCoprocessorHost` 加载 `hbase.coprocessor.region.classes`/`hbase.coprocessor.user.region.classes`/表级 CP，默认 `hbase.coprocessor.enabled=true`/`user.enabled=true`/`abortonerror=true`；写 hook 在 `HRegion.callPreMutateCPHook`（prePut/preDelete 可 bypass，早于 WAL/MemStore），`preBatchMutate` 在 row lock 后、`postBatchMutate` 在 `completeMiniBatchOperations` 完成 MVCC 前；`RSRpcServices.scan` 调 `preScannerOpen`/`postScannerOpen`；bulk load 不走 prePut，只有 `preBulkLoadHFile`/`postBulkLoadHFile` 等文件级 hook；主表与索引表无跨表事务，需幂等/对账/重建，`isTableAvailable(tableName, splitKeys)` 2.0 起 deprecated。
> 新增 H8：`HRegionServer.java`/`HeapMemoryManager.java`/`MemStoreFlusher.java`/`HRegion.java`/`HStore.java`/`BlockCacheFactory.java`/`LruBlockCache.java`/`BucketCache.java`/`hbase-default.xml` 已核对；H8 规格：4683 中文字、17 张代码图 + 1 张内容图、8 章。
> H8 要点：内存预算 `global.memstore.size=0.4`、`hfile.block.cache.size=0.4`、`hfile.block.cache.policy=LRU`，`HRegionServer` 构造先 `MemorySizeUtil.validateRegionServerHeapMemoryAllocation` 再创建 BlockCache/`HeapMemoryManager`；`HeapMemoryManager` 的 min/max range 默认等于当前比例时 `tuningEnabled=false`，默认 tuner `DefaultHeapMemoryTuner`/周期 60000ms，`tune()` 调 `blockCache.setMaxSize` 与 `memStoreFlusher.setGlobalMemStoreLimit` 且校验 `memstore+cache+minFreeHeap<=1`；`HRegion` 默认 `optionalcacheflushinterval=3600000ms`、`flush.per.changes=30000000`、`memstore.flush.size=128MB`、`block.multiplier=4`；`MemStoreFlusher` 默认 `flusher.count=2`、`blockingStoreFiles=16`、`blockingWaitTime=90000`（meta 豁免延迟 Flush），`reclaimMemStoreMemory` 高于全局高水位时在 `blockSignal` 上阻塞写并唤醒 Flush；BlockCacheFactory 2.6.7 L1 支持 LRU/IndexOnlyLRU/TinyLFU/AdaptiveLRU（默认 LRU），BucketCache 默认关（需 ioengine+size，size<=0 抛 IllegalStateException），HBase 2.0+ 仅 combined（combinedcache.enabled=false 仅告警）；Lru 默认 25/50/25、min .95/accept .99/hard 1.2；Compaction 吞吐目标 50–100MB/s、blockingStoreFiles 16、major 7d±50%、SteppingSplitPolicy/max.filesize 10GB（H4）；RPC `handler.count=30`、callqueue factor .1/read+scan ratio 0、`rpc.timeout=60000`、`operation.timeout=1200000`、`retries=15/pause=100`、`scanner.caching=2147483647`、`max.result.size=2MB`、`timeout.period=60000`、`zookeeper.session.timeout=90000`；HBase 子系列 8 篇（核心 5/5、扩展 3/3）全部完成。
> 系列索引：`hbase/00-索引.html`（8 篇总览 + 手机版知识地图 + 源码对照 + 关键数字/易错点速查）；构建用 `build_hbase_index_html.py`、`gen_hbase_index_figs.py`、`gen_hbase_index_cover.py`，配图 `hbase/00-索引-figs/fig1-map.png`（web JPG），封面 `hindex-cover-1798005935-1080.png`；HBase 子系列 8/8（核心 5/5、扩展 3/3）全部完成。

> 构建脚本：`cd kafka && python3 build_kafka_code.py <篇目>`（支持 java/scala/properties/bash 代码块）；HTML/封面脚本为 `build_k1_html.py`、`gen_k1_cover.py`，每篇复制一份改路径即可。

---

## Nacos 子系列进度

> 总纲子系列八（N1–N8，核心 5 + 扩展 3）。源码版本 Alibaba Nacos **2.5.5**（tag `2.5.5`，commit `e3c8420a30f59286cb282856320f58785bb87591`）；按总纲锚点锁在 2.x（2.x 最新为 2.5.5；3.x 最新 3.3.1 暂不采用）。

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| N1 三层模型 | `nacos/01-三层模型.html` | 4573 | ✅ 核心 |
| N2 注册与发现 | `nacos/02-注册与发现.html` | 4818 | ✅ 核心 |
| N3 健康检查 | `nacos/03-健康检查.html` | 4969 | ✅ 扩展 |
| N4 Distro | `nacos/04-Distro最终一致.html` | 5620 | ✅ 核心 |
| N5 Raft | `nacos/05-Raft与CP.html` | 5691 | ✅ 核心 |
| N6 配置管理 | `nacos/06-配置管理与动态监听.html` | 5152 | ✅ 扩展 |
| N7 命名空间/分组/灰度 | `nacos/07-命名空间分组与灰度.html` | 6283 | ✅ 扩展 |
| N8 容量/延迟/迁移 | `nacos/08-容量延迟与迁移.html` | 5340 | ✅ 核心 |
| 索引 | `nacos/00-索引.html` | 2363 | ✅ |

**Nacos 子系列：8/8（核心 5/5、扩展 3/3），系列索引已完成**。源码版本 Alibaba Nacos **2.5.5**（tag `2.5.5`，commit `e3c8420a30f59286cb282856320f58785bb87591`）。

> 源码拉取：jsDelivr `https://cdn.jsdelivr.net/gh/alibaba/nacos@2.5.5/<path>`（`api`、`naming` 模块）；N1 涉及 `api/.../naming/pojo/{Service,Instance,ServiceInfo}.java`、`api/.../common/Constants.java`、`api/.../naming/utils/NamingUtils.java`、`api/.../naming/PreservedMetadataKeys.java`、`naming/.../core/v2/pojo/{Service,InstancePublishInfo,BatchInstancePublishInfo,HealthCheckInstancePublishInfo}.java`、`naming/.../core/v2/metadata/{InstanceMetadata,ServiceMetadata,ClusterMetadata}.java`、`naming/.../utils/InstanceUtil.java`、`naming/.../pojo/instance/InstanceIdGeneratorManager.java`。
> 构建脚本：`cd nacos && python3 build_nacos_code.py 01-三层模型`（java/bash/properties）；HTML 用 `build_n1_html.py`（Nacos 蓝 `#2563eb`，表格加 `table-layout:fixed + overflow-wrap:anywhere` 兼容四列长代码）；封面用 `gen_n1_cover.py`；内容配图用 `gen_n1_figs.py`（复用 `../mobile_fig.py`，560px 竖排单栏）。
> 新增 N1：Nacos 2.5.5 领域模型已验证；N1 规格：4573 中文字、20 张代码图 + 1 张内容图、8 章。
> N1 要点：客户端 `Service` 只有 name/groupName/protectThreshold(0.0)/appName/metadata，无 namespace/实例列表/集群集合；客户端 `Instance` 默认 `weight=1.0/healthy=true/enabled=true/ephemeral=true`，`instanceId` 可空、`clusterName`/`serviceName`/`metadata`；`ServiceInfo` 是客户端快照：`hosts`、`clusters`、`cacheMillis=1000L`、`lastRefTime`、`checksum`、`allIPs=false`、`reachProtectionThreshold=false`，`validate()` 只看 `allIPs` 或存在 `healthy && weight>0` 的 host（不看 enabled），`getKey()` 为 `group@@name@@clusters`（无 namespace 字段）；服务端 `Service` 唯一键 `namespace+group+name`（`equals/hashCode` 忽略 ephemeral/revision），默认 `ephemeral=true`；`InstancePublishInfo` 有 ip/port/healthy/cluster/extendDatum（`metadataId=genMetadataId(ip,port,cluster)`，`equals` 不含 cluster）；`InstanceMetadata` 持 weight=1.0/enabled=true/extendData；`ServiceMetadata` 持 ephemeral=true/protectThreshold=0.0/selector=NoneSelector/extendData/clusters；`ClusterMetadata` 默认 healthyCheckPort=80/Tcp/useInstancePortForCheck=true/extendData；`HealthCheckInstancePublishInfo` 为 v1.x 兼容子类、`BatchInstancePublishInfo` 为多实例发布列表；`InstanceUtil.parseToApiInstance` 把 extendDatum 三保留键映射到 instanceId/enabled/weight、其余进 metadata，ephemeral 取 Service；`setInstanceIdIfEmpty` 调 `InstanceIdGeneratorManager`（metadata `preserved.instance.id.generator` 默认 simple，可 snowflake）；默认 `public`/`DEFAULT_GROUP`/`DEFAULT`、`SERVICE_INFO_SPLITER` 的值为 `"@@"`、心跳 interval 5s/timeout 15s/ip delete 30s；`PreservedMetadataKeys` 含 register.source/心跳/IP 删除/ID 生成器键。
> 新增 N2：`NacosNamingService.java`/`NamingClientProxyDelegate.java`/`NamingGrpcClientProxy.java`/`ServiceInfoHolder.java`/`ServiceInfoUpdateService.java`/`InstancesChangeNotifier.java`/`NamingPushRequestHandler.java`/`InstanceRequestHandler.java`/`SubscribeServiceRequestHandler.java`/`InstanceOperatorClientImpl.java`/`EphemeralClientOperationServiceImpl.java`/`ClientServiceIndexesManager.java`/`NamingSubscriberServiceV2Impl.java`/`PushExecutorRpcImpl.java`/`InstanceRequest.java`/`PushConfig.java`/`SwitchDomain.java` 等已核对；N2 规格：4818 中文字、21 张代码图 + 1 张内容图、8 章。
> N2 要点：`NacosNamingService.init` 建 `InstancesChangeEvent` 发布器（容量 16384）、`InstancesChangeNotifier`、`ServiceInfoHolder`、`NamingClientProxyDelegate`；`NamingClientProxyDelegate` 同时持有 HTTP/gRPC proxy 与 `ServiceInfoUpdateService`，单实例注册/注销按 `getExecuteClientProxy`（ephemeral 或服务端支持 `SERVER_SUPPORT_PERSISTENT_INSTANCE_BY_GRPC` → gRPC，否则 HTTP），批量/查询/订阅固定 gRPC；`NamingProxy` 在 2.5.5 已不存在。注册：`NacosNamingService.registerInstance` 校验后 `NamingGrpcClientProxy.registerService`（ephemeral 先 `redoService.cacheInstanceForRedo` 再发 `InstanceRequest`；persistent 用 `PersistentInstanceRequest`，否则 HTTP 回退）→ `InstanceRequestHandler`（`Service.newService(..., true)`、`setInstanceIdIfEmpty`、REGISTER/DE_REGISTER）→ `EphemeralClientOperationServiceImpl`（校验 service ephemeral 与 client、`InstancePublishInfo` 挂 Client、`ClientRegisterServiceEvent`/`InstanceMetadataEvent`）；HTTP/OpenAPI 的 `InstanceOperatorClientImpl` 用 `IpPortBasedClient.getClientId(toInetAddr, ephemeral)`。发现：`getServiceInfoBySubscribe`（subscribe=true 用 `ServiceInfoHolder` 缓存，`tryToSubscribe` 缺失/未订阅时 gRPC subscribe，再 selector 过滤 cluster；subscribe=false 直接 `queryInstancesOfService`）；`NamingClientProxyDelegate.subscribe` 排 `scheduleUpdateIfAbsent`、查 key、调 `grpcClientProxy.subscribe`；`NamingGrpcClientProxy.doSubscribe` 发 `SubscribeServiceRequest(..., true)`；`SubscribeServiceRequestHandler` 生成 `Subscriber`，`ServiceUtil.selectInstancesWithHealthyProtection(..., healthyOnly=false, enableOnly=true, ...)` 生成初始 `ServiceInfo`，`EphemeralClientOperationServiceImpl.subscribeService` 发布 `ClientSubscribeServiceEvent`；`selectInstances` 客户端过滤 healthy/enabled/weight>0。推送：`ClientServiceIndexesManager` 维护 publisherIndexes/subscriberIndexes，publisher 变化→`ServiceChangedEvent`，首次订阅→`ServiceSubscribedEvent`；`NamingSubscriberServiceV2Impl`→`PushDelayTask`（`PushConstants.DEFAULT_PUSH_TASK_DELAY=500ms`、timeout 5000ms、retry 1000ms）→`PushDelayTaskExecuteEngine`（`switchDomain.pushEnabled`）→`PushExecutorRpcImpl` 经 `RpcPushService` 推 `NotifySubscriberRequest`；客户端 `NamingPushRequestHandler`→`ServiceInfoHolder.processServiceInfo`（key=`getKeyWithoutClusters`/group@@name；空 hosts 或 pushEmptyProtection 且 validate 失败忽略；diff 才发 `InstancesChangeEvent` 并写 DiskCache）→`InstancesChangeNotifier`→`EventListener`（客户端 selector 过滤 cluster）；`ServiceInfoUpdateService` 的 asyncQuerySubscribeService 默认 false，开启后 `DEFAULT_DELAY=1000ms`、`DEFAULT_UPDATE_CACHE_TIME_MULTIPLE=6`；默认 `pushEmptyProtection=false`/`loadCacheAtStart=false`、`SwitchDomain.defaultPushCacheMillis=10s`/`defaultCacheMillis=3s`/`clientBeatInterval=5s`；`InstancesChangeEvent` 发布器容量 16384。
> 新增 N3：`ConnectionBasedClient.java`/`ConnectionBasedClientManager.java`/`ClientBeatCheckTaskV2.java`/`InstanceBeatCheckTask.java`/`UnhealthyInstanceChecker.java`/`ExpiredInstanceChecker.java`/`ClientBeatProcessorV2.java`/`ClientBeatUpdateTask.java`/`HealthCheckTaskV2.java`/`PersistentHealthStatusSynchronizer.java`/`HealthCheckProcessorV2Delegate.java`/`TcpHealthCheckProcessor.java`/`HealthCheckCommonV2.java`/`HealthCheckReactor.java`/`ServiceUtil.java`/`SwitchDomain.java`/`GlobalConfig.java`/`ClientConstants.java`/`Constants.java` 等已核对；N3 规格：4969 中文字、22 张代码图 + 1 张内容图、8 章。
> N3 要点：**三类实例三条链**——① 2.x gRPC 临时实例绑定 `ConnectionBasedClient`（`connectionId`/`isNative`/`lastRenewTime`），`isExpire` 仅非 native 且 `now-lastRenewTime > ClientConfig.clientExpiredTime`（默认 3min），`ConnectionBasedClientManager.ExpiredClientCleaner` 每 5s 扫描清理，native 断连立即 `clientDisconnected`（`release` + `ClientReleaseEvent`/`ClientDisconnectEvent`）；Distro `verifyClient` 对非 native 副本续期（N4）；② HTTP/1.x `IpPortBasedClient` 走 `ClientBeatCheckTaskV2`（`HealthCheckReactor.scheduleCheck` 首调/周期 5000ms）→ `InstanceBeatCheckTaskInterceptorChain`（`enableClientBeat`/responsible 等拦截，未拦截才 `passIntercept`）→ `UnhealthyInstanceChecker`（默认 `DEFAULT_HEART_BEAT_TIMEOUT=15s`→`healthy=false`，发 `ServiceChangedEvent`/`ClientChangedEvent`/`HealthStateChangeTraceEvent(false,"client_beat")`）→ `ExpiredInstanceChecker`（`DEFAULT_IP_DELETE_TIMEOUT=30s` 且 `GlobalConfig.expireInstance=true` 时删实例，发 `ClientDeregisterServiceEvent`/`InstanceMetadataEvent`/`DeregisterInstanceTraceEvent(HEARTBEAT_EXPIRE)`）；超时优先 `InstanceMetadata.extendData` → `InstancePublishInfo.extendDatum` → 常量；`ClientBeatProcessorV2` 收 beat 刷新 `lastHeartBeatTime`，把 unhealthy 恢复 true 并发事件；`ClientBeatUpdateTask` 可全量刷新该 client 下所有实例 `lastHeartBeatTime`；③ persistent 走 `HealthCheckTaskV2` → `ServiceMetadata.clusters` 取 `ClusterMetadata`（默认 `Tcp`、`healthyCheckPort=80`、`useInstancePortForCheck=true`）→ `HealthCheckProcessorV2Delegate`（TCP/HTTP/MySQL/NONE，默认/未知回退 NONE）→ `TcpHealthCheckProcessor`（`CONNECT_TIMEOUT_MS=500`、`tryStartCheck` 防重入、独立 selector/queue）→ `HealthCheckCommonV2.checkOk/checkFail` 连续 `checkTimes=3`（`SwitchDomain` 默认 3）才经 `PersistentHealthStatusSynchronizer`（`InstanceUtil.parseToApiInstance` + setHealthy → `PersistentClientOperationServiceImpl.updateInstance`，CP/N5），仅 `DistroMapper.responsible` 节点执行；`checkFailNow` 可跳过计数；`healthCheckEnabled=true`、`autoChangeHealthCheckEnabled=true`、`lightBeatEnabled=true`、`sendBeatOnly=false`、`healthCheckWhiteList=[]`、`defaultCacheMillis=3s`、`defaultPushCacheMillis=10s`、`distroServerExpiredMillis=10s`、`GlobalConfig` 空服务清理/过期 60s、元数据清理 5s/过期 60s；保护：`ServiceUtil.selectInstancesWithHealthyProtection` 先 `doSelectInstances` 再 selector 过滤/重算健康数，`protectThreshold`（默认 0.0F，<0 归零）满足 `healthy/total <= threshold` 时 `Loggers.SRV_LOG.warn("protect threshold reached...")`、`reachProtectionThreshold=true`、不健康实例 `deepCopy` 后 `setHealthy(true)` 返回（只改本次副本，不写存储；N2 的初始订阅/推送都走它）；`ServiceMetadata.protectThreshold` 默认 `0.0F`。
> 新增 N4：`DistroConstants.java`/`DistroConfig.java`/`DistroProtocol.java`/`DistroMapper.java`/`DistroClientDataProcessor.java`/`DistroClientTransportAgent.java`/`DistroDelayTask.java`/`DistroDelayTaskProcessor.java`/`DistroDelayTaskExecuteEngine.java`/`AbstractDistroExecuteTask.java`/`DistroSyncChangeTask.java`/`DistroSyncDeleteTask.java`/`DistroVerifyTimedTask.java`/`DistroVerifyExecuteTask.java`/`DistroLoadDataTask.java`/`DistroDataRequestHandler.java`/`DistroFilter.java`/`ConnectionBasedClientManager.java`/`EphemeralIpPortClientManager.java`/`ClientManagerDelegate.java`/`AbstractClient.java`/`ClientSyncData.java`/`DistroRecord.java`/`NacosDelayTaskExecuteEngine.java` 等已核对；N4 规格：5620 中文字、23 张代码图 + 1 张内容图、8 章。
> N4 要点：Distro 只同步负责节点的 ephemeral `Client` 发布数据（`ClientSyncData`：发布实例 + `REVISION` + 批量实例；**无 subscribers；persistent 不走 Distro，走 N5 Raft**）；`DistroClientDataProcessor` 订阅 `ClientChangedEvent`/`ClientDisconnectEvent`/`ClientVerifyFailedEvent`，`isInvalidClient` = null/非 ephemeral/非 `isResponsibleClient`；`ConnectionBasedClient` 负责=`isNative`，`IpPortBasedClient` 负责=`DistroMapper.responsible(responsibleId)`（`healthyList` 仅 UP/SUSPICIOUS 排序，`distroHash=Math.abs(hash%MAX)`）；`DistroProtocol.sync` 对 `allMembersWithoutSelf` 每个目标建带 target 的 `DistroKey`/`DistroDelayTask`（默认 syncDelay 1000ms），`DistroDelayTask.merge` 保留最新动作，`NacosDelayTaskExecuteEngine` 100ms 扫描，`DistroDelayTaskProcessor` DELETE→SyncDelete/CHANGE|ADD→SyncChange，`DistroSyncChangeTask` 执行时 `getDistroData` 取最新并异步 `ClusterRpcClientProxy`；失败 `handleFailedTask`→`DistroClientTaskFailedHandler` 延迟 syncRetry 3000ms；对端 `DistroDataRequestHandler`（VERIFY/SNAPSHOT/ADD/CHANGE/DELETE/QUERY）→`DistroProtocol.onReceive`/`onVerify`；`processData(ADD/CHANGE)`→`syncClientConnected`+`upgradeClient`（批量+普通实例，发布 `ClientRegisterServiceEvent`/`ClientDeregisterServiceEvent`/`InstanceMetadataEvent`，setRevision；副本事件被 isInvalidClient 过滤防回环），DELETE→`clientDisconnected`；verify 每 5000ms（timeout 3000ms），`getVerifyData` 发负责 ephemeral 的 `DistroClientVerifyInfo(clientId, revision)`；`ConnectionBasedClient.verifyClient` 匹配续 `lastRenewTime`，`EphemeralIpPortClientManager.verifyClient` 匹配调度 `ClientBeatUpdateTask`（刷新心跳/lastUpdatedTime），response FAIL→`ClientVerifyFailedEvent`→`syncToVerifyFailedServer` ADD delay=0，异常/超时不发事件；启动 `DistroLoadDataTask` 等 peer/storage，逐个远端 `getDatumSnapshot`（ephemeral 且非 ConnectionBasedClient）→`processSnapshot`→`finishInitial`，失败 30000ms 重试；`DistroFilter` 仅 `@CanDistro` HTTP 代理（2s 超时、peer UA 400），2.x 数据复制经内部 RPC；`SwitchDomain.distroEnabled=true`/`distroServerExpiredMillis=10s`、`ClientConfig.clientExpiredTime=3min`、IpPort cleaner 30s/10s/3min。
> 新增 N5：`RaftSysConstants.java`/`RaftOptionsBuilder.java`/`RaftExecutor.java`/`ProtocolManager.java`/`JRaftProtocol.java`/`JRaftServer.java`/`NacosStateMachine.java`/`PersistentInstanceRequestHandler.java`/`PersistentClientOperationServiceImpl.java`/`PersistentIpPortClientManager.java`/`NamingMetadataOperateService.java`/`ServiceMetadataProcessor.java`/`InstanceMetadataProcessor.java`/`ServiceMetadataSnapshotOperation.java`/`InstanceMetadataSnapshotOperation.java`/`AbstractMetadataSnapshotOperation.java`/`ConfigOperationService.java`/`ConfigChangeClusterSyncRequestHandler.java`/`ConfigClusterRpcClientProxy.java` 等已核对；N5 规格：5691 中文字、20 张代码图 + 1 张内容图、8 章。
> N5 要点：CP/AP 按入口静态分流（非运行期自动切换）：ephemeral→Distro（N4）；persistent→`PersistentInstanceRequestHandler`（`Service.newService(..., false)`，clientId=`IpPortBasedClient.getClientId(toInetAddr, false)`）→`PersistentClientOperationServiceImpl`；元数据→`NamingMetadataOperateService`；配置默认 DB+notify/dump（N6）。`ProtocolManager.getCpProtocol` 延迟初始化 `JRaftProtocol`，CP 成员=`ip:(port-1000)`（8848→7848）；`JRaftProtocol` 调 `JRaftServer.init/start`、`addRequestProcessors→createMultiRaftGroup`；`JRaftServer` 每 processor.group() 一套 `RaftGroupService`/日志/状态机/快照（`data/protocol/raft/<group>`），Naming 三组=`naming_persistent_service_v2`/`naming_service_metadata`/`naming_instance_metadata`；`write` 等 10s、`getData` 等 5s、RPC 超时 5000ms、选举 5000ms、快照 1800s、apply batch 32、sync=true、ReadOnlySafe。写路径：`JRaftServer.commit` leader 直接 `applyOperation`，follower `invokeToLeader`（`cliClientService` 转 leader）；`NacosStateMachine.onApply` 对 WriteRequest 调 `processor.onApply`（follower 忽略 ReadRequest；异常 `setErrorAndRollback`）；`PersistentClientOperationServiceImpl.onApply` 处理 ADD/CHANGE/DELETE（CHANGE 仅在 `instanceAndServiceExist` 时更新）；`onInstanceRegister/Deregister` 写 `PersistentIpPortClientManager` + `ClientRegisterServiceEvent`/`ClientDeregisterServiceEvent`/`InstanceMetadataEvent`；`PersistentIpPortClientManager.isResponsibleClient` 恒 true（“持久实例依赖 Raft，任意节点可处理请求”）、`verifyClient`/`syncClientConnected` 抛 UnsupportedOperationException，Distro 过滤 non-ephemeral；快照 `persistent_instance.zip`（`ClientSyncData` map + CRC64）、服务/实例元数据 `service_metadata.zip`/`instance_metadata.zip`（CRC64）、`onSnapshotSave/Load` + Raft 日志回放；`PersistentHealthStatusSynchronizer` 经 `updateInstance` CP CHANGE 更新健康状态。元数据：`NamingMetadataOperateService` 写 `MetadataOperation` 到 `naming_service_metadata`/`naming_instance_metadata`；`ServiceMetadataProcessor` ADD 合并 clusters、CHANGE 保留 ephemeral/clusters 仅更新 protectThreshold/selector/extendData、DELETE 清 metadata/singleton/storage；`InstanceMetadataProcessor` 更新/删除并 `ServiceChangedEvent(service,true)`；`onRequest` 返回 null（持久实例 `onRequest` 抛 UnsupportedOperationException）→业务读本地 applied 状态，CP ReadIndex 未被这两类业务使用。配置边界：`ConfigOperationService` 写 DB→`ConfigChangePublisher.notifyConfigChange(ConfigDataChangeEvent)`；`ConfigClusterRpcClientProxy.syncConfigChange` 发 `ConfigChangeClusterSyncRequest`；对端 `ConfigChangeClusterSyncRequestHandler`（普通 RequestHandler，非 RequestProcessor4CP）→`dumpService.dump`，N6 展开。
> 新增 N6：`ConfigController.java`/`ConfigOperationService.java`/`ConfigChangePublisher.java`/`ConfigDataChangeEvent.java`/`ConfigPublishRequestHandler.java`/`ConfigQueryRequestHandler.java`/`ConfigChangeBatchListenRequestHandler.java`/`ConfigChangeListenContext.java`/`ConfigConnectionEventListener.java`/`RpcConfigChangeNotifier.java`/`ConfigChangeClusterSyncRequestHandler.java`/`ConfigClusterRpcClientProxy.java`/`AsyncNotifyService.java`/`DumpService.java`/`ExternalDumpService.java`/`EmbeddedDumpService.java`/`DumpProcessor.java`/`DumpConfigHandler.java`/`DumpChangeConfigWorker.java`/`ConfigCacheService.java`/`LongPollingService.java`/`ConfigServletInner.java`/`ConfigBatchListenRequest.java`/`ConfigChangeBatchListenResponse.java`/`ConfigQueryResponse.java`/`EmbeddedConfigDumpApplyHook.java`/`DistributedDatabaseOperateImpl.java`/`PersistenceConstant.java`/`DatasourceConfiguration.java`/`PropertyUtil.java` 等已核对；N6 规格：5152 中文字、20 张代码图 + 1 张内容图、8 章。
> N6 要点：发布入口 HTTP `ConfigController`（`/v1/cs/configs`：校验/加密/tenant→`ConfigForm`/`ConfigRequestInfo`）与 gRPC `ConfigPublishRequestHandler`；`ConfigOperationService.publishConfig` 写 DB（CAS/insertOrUpdate/addConfigInfo；betaIps/tag 走灰度，N7），成功 `ConfigChangePublisher.notifyConfigChange(ConfigDataChangeEvent)`（embedded 且非 standalone 直接 return）；外置 DB 默认集群：本节点 `DumpService` 订阅事件→`DumpRequest`→`DumpProcessor` 重读 DB→`ConfigDumpEvent`→`DumpConfigHandler`→`ConfigCacheService`（groupKey 写锁；时间戳旧忽略；md5 变才写盘+JVM+`LocalDataChangeEvent`；md5 同时间戳新只更新时间；磁盘满/配额 FATAL `EnvUtil.systemExit`）；`AsyncNotifyService` 同订阅向其它成员发 `ConfigChangeClusterSyncRequest`（回调1000ms；不健康/失败按 `500+failCount²×1000ms` 重试，MAX_COUNT=6 后约 49.5s 稳定继续），对端 `ConfigChangeClusterSyncRequestHandler` 直接 `dumpService.dump`；兜底启动清缓存全量+每6h、`DumpChangeConfigWorker` 默认30s/分页100/`dumpChangeOn=true` 扫历史删除+`findChangeConfig`；gRPC 监听 `ConfigChangeBatchListenRequestHandler` 注册 `ConfigChangeListenContext(groupKey↔connectionId/connectionId↔groupKey+md5)`，`isUptodate` 不匹配即返回变更项；`RpcConfigChangeNotifier` 订阅 `LocalDataChangeEvent` 推 `ConfigChangeNotifyRequest`（仅 dataId/group/tenant，不含内容），`RpcPushService.pushWithCallback` 3000ms 超时、失败 `tryTimes×2s`、超 maxPushRetryTimes 注销连接；HTTP 兼容 `ConfigController.listener`（POST `/listener`，`Listening-Configs`）→`ConfigServletInner.doPollingConfig`→`LongPollingService`（`Long-Pulling-Timeout` 触发挂起，立即 compareMd5；noHangup 直返；timeout=max(10000ms, 请求头-500ms)；`DataChangeTask` 返回变更 groupKey；超时 200 空体；限流 503；StatTask 10s）；`ConfigQueryRequestHandler` 经 `ConfigQueryChainService` 返回 content/md5/type/encryptedDataKey/lastModified、灰度 beta/tag、`CONFIG_NOT_FOUND/CONFIG_QUERY_CONFLICT`；嵌入式集群（显式开启 embeddedStorage，standalone Derby 默认不走集群 Raft）`DistributedDatabaseOperateImpl` 为 `RequestProcessor4CP` group=`nacos_config`，SQL 走 CPProtocol，onApply 后 `EmbeddedApplyHook`→`EmbeddedConfigDumpApplyHook` 发 `ConfigDumpEvent`，`EmbeddedDumpService` 等 `nacos_config` leader 且仅 leader 全量/周期 dump；Apollo 对比为公开架构（Release/ReleaseMessage/Portal/Admin/Config Service/长轮询）与 Nacos 一体化 Server/直接发布模型差异。
> 新增 N7：`NamespaceUtil.java`/`NamespaceOperationService.java`/`Namespace.java`/`NamespaceTypeEnum.java`/`NamespaceController.java`/`GroupKey2.java`/`NamingUtils.java`/`GrayRule.java`/`AbstractGrayRule.java`/`BetaGrayRule.java`/`TagGrayRule.java`/`GrayRuleManager.java`/`ConfigGrayPersistInfo.java`/`ConfigCacheGray.java`/`CacheItem.java`/`ConfigOperationService.java`/`ConfigCacheService.java`/`ConfigQueryChainService.java`/`DefaultConfigQueryHandlerChainBuilder.java`/`ConfigChainEntryHandler.java`/`ConfigContentTypeHandler.java`/`GrayRuleMatchHandler.java`/`SpecialTagNotFoundHandler.java`/`FormalHandler.java`/`DefaultChainRequestExtractor.java`/`AuthConfigs.java`/`AuthConfig.java`/`AuthFilter.java`/`AbstractProtocolAuthService.java`/`AuthPluginService.java`/`AuthPluginManager.java`/`NacosAuthPluginService.java`/`NacosAuthManager.java`/`AuthConstants.java`/`NacosRoleServiceImpl.java`/`RoleInfo.java`/`PermissionInfo.java`/`NacosUser.java`/`DefaultAuthenticationManager.java`/`ActionTypes.java`/`ConfigHttpResourceParser.java`/`NamingHttpResourceParser.java` 等已核对；N7 规格：6283 中文字、20 张代码图 + 1 张内容图、8 章。
> N7 要点：Namespace：`NamespaceUtil` 将 blank/`public`/`null` 归一 `namespaceDefaultId`（默认 `""`，控制台 showName public；源码注释只供配置模块；命名默认 namespace `public`，N1）；`NamespaceOperationService` 从 `tenant_info` 读默认 global public（quota 200/source nacos）与自定义 CUSTOM（quota 200）；`NamespaceController`（`/v1/console/namespaces`）创建空 id 生成 UUID，否则 `^[\w-]+`≤128 且 name 不含 `@#$%^&*`；写操作 `@Secured(resource="console/namespaces", action=WRITE)`；removeNamespace 只 `removeTenantInfoAtomic` 不级联清配置/服务/权限。Group：配置 `GroupKey2.getKey` URLEncode dataId+`+`+group(+`+`tenant)；命名 `NamingUtils.getGroupedName`=`group@@service`、`getServiceName/getGroupName` 拆回、默认 `DEFAULT_GROUP`。灰度：2.5.5 内置 `GrayRule` 仅 `BetaGrayRule`（beta/1.0.0/MAX，betaIps CSV，match ClientIp）与 `TagGrayRule`（tag/1.0.0/MAX-1，Vipserver-Tag 精确），**无内置百分比/标签表达式，可 SPI 扩展**；`GrayRuleManager` 按 `type_version` 加载并 JSON `ConfigGrayPersistInfo`；`ConfigOperationService.publishConfig` betaIps 优先、tag 次之，`publishConfigGray` 校验规则/版本数后写 gray 表并发 `ConfigDataChangeEvent(..., grayName)`；`ConfigCacheService.dumpGray` md5/规则/时间戳分支、`removeGray`；`CacheItem.sortConfigGray` priority 降序+grayName 字典序；查询链 `Entry→ContentType→GrayRuleMatch→SpecialTagNotFound→Formal`，`DefaultChainRequestExtractor` 组 appLabels（ClientIp、tag 参数/Vipserver-Tag 头或 request.tag/meta labels），`GrayRuleMatchHandler` 命中读灰盘 `CONFIG_FOUND_GRAY`，带 tag 无命中 `SPECIAL_TAG_CONFIG_NOT_FOUND`，无 tag 到 `FormalHandler`；`ConfigCacheService.getContentMd5(groupKey, ip, tag, labels)` 同标签匹配灰/正式 md5 供监听 `isUptodate`/`compareMd5`。权限：`nacos.core.auth.enabled` 默认 false；`AuthConfigs` system.type/server.identity.key/value 默认空（集群+开启校验）、`enable.userAgentAuthWhite=false`、`caching.enabled=true`；`AuthFilter` `/*` order 6 仅拦 `@Secured` 方法，`checkServerIdentity`→`AuthPluginService` SPI（`AuthPluginManager` 按 system.type，默认 `NacosAuthPluginService`：Authorization/accessToken/username/password→NacosUser；`authenticationManager.authenticate(token)`）→`validateAuthority`→`DefaultAuthenticationManager.authorize`→`NacosRoleServiceImpl.hasPermission`；`ROLE_ADMIN` 全局管理员，`console/` 资源仅全局管理员，`NacosRoleServiceImpl` reload 初始5s/每15s，`joinResource` 构建 `namespaceId:group:type/name`（缺省 `*`，public 跳过）并按 `*`→`.*` 正则+action(r/w) 匹配；token 默认 expire 18000s、secret 默认空需配；Apollo 对比：Release/灰度规则/审批/Portal 权限 vs Nacos beta/tag+SPI/RBAC/自带 Server。
> 说明：代码截图宽度上限自 N3 由 1140 调至 1180，N6 再调至 1200（避免 128 字符源码行被裁切，N7 最大126 字符也适用；仍不折行、不放大源码；N1–N5 已有图不受影响）。

> 新增 N8：`MemberUtil.java`/`Constants.java`/`DatasourceConfiguration.java`/`RaftSysConstants.java`/`DistroConstants.java`/`DistroRecord.java`/`ConfigExecutor.java`/`DumpService.java`/`LongPollingService.java`/`ConfigCacheService.java`/`DistroVerifyTimedTask.java`/`DistroVerifyExecuteTask.java`/`NacosDelayTaskExecuteEngine.java`/`BaseGrpcServer.java`/`GrpcSdkServer.java`/`ConfigController.java` 等已核对；N8 规格：5340 中文字、8 张代码图 + 1 张内容图、8 章。
> N8 要点：端口 8848/9848/9849/7848（`MemberUtil`/`Constants`；Raft `port-1000`、SDK gRPC `+1000`、cluster gRPC `+1001`）；Distro verify 每 5s 对负责 ephemeral client 向每个其它节点发 verify，QPS≈负责 client×(N-1)/5s；sync 1s/重试 3s/引擎 100ms；Raft 3 naming 组（+embedded `nacos_config`）、写等多数派 10s、RPC 5s、快照 1800s、线程 8/4/4、无多数派失败；配置全量 dump 启动/6h、增量 30s/页 100、长轮询单线程/`allSubs`/503、缓存盘满 FATAL 退出；迁移 ZK/Eureka/Apollo 映射与差异、双注册+双订阅/双发、影子读+按服务灰度切流、回滚/清理；容量/集群规模为源码默认值上的工程建议，需压测。
> N8 说明：ConfigExecutor 声明行最长 139 字符，超过既有 1200 截图宽度上限，因此 N8 未放该图（线程数 timer8/asyncNotify100/capacityManagement1/longPolling1 已在正文与默认值表引用源码）；N8 共 8 张代码截图，最大宽 1126。
> 系列索引：`nacos/00-索引.html`（8 篇总览 + 手机版知识地图 + 主题分组/阅读路径 + 源码对照 + 关键数字/易错点）；构建用 `build_nacos_index_html.py`、`gen_nacos_index_figs.py`、`gen_nacos_index_cover.py`，配图 `nacos/00-索引-figs/fig1-map.png`（web JPG），封面 `nindex-cover-1798031514-1080.png`；Nacos 子系列 8/8（核心 5/5、扩展 3/3）全部完成。

## Apollo 子系列进度

> 总纲子系列九（A1–A7，核心 5 + 扩展 2）。源码锁定 **Apollo 服务端 2.5.3**（tag `v2.5.3`，commit `6ca3882a39b865b62415158eeac990629f61beb8`）+ **apollo-java 客户端 2.5.0**（服务端 2.5.3 根 `pom.xml` 的 `apollo-java.version=2.5.0`，tag `v2.5.0`，commit `04176ca6ad2a114ea9da0ef64a7535ae2f27a93d`）；2.x 客户端已拆到 `apolloconfig/apollo-java`。

| 篇 | 文件 | 字数 | 状态 |
|---|---|---|---|
| A1 配置模型 | `apollo/01-配置模型与发布快照.html` | 5880 | ✅ 核心 |
| A2 配置推送 | `apollo/02-配置推送与长轮询.html` | 6506 | ✅ 核心 |
| A3 客户端缓存 | `apollo/03-客户端缓存与容灾.html` | 6309 | ✅ 核心 |
| A4 灰度与回滚 | `apollo/04-灰度发布与回滚.html` | 6678 | ✅ 核心 |
| A5 权限审计/OpenAPI | `apollo/05-权限审计与开放平台.html` | 6132 | ✅ 扩展 |
| A6 高可用与多机房 | `apollo/06-高可用与多机房部署.html` | 6715 | ✅ 扩展 |
| A7 Apollo vs Nacos | `apollo/07-Apollo-vs-Nacos.html` | 4937 | ✅ 核心 |

**Apollo 子系列：7/7（核心 5/5、扩展 2/2），系列索引已完成**（`apollo/00-索引.html`）。

> 源码拉取：服务端 `git clone --filter=blob:none --no-checkout --depth 1 --branch v2.5.3 https://github.com/apolloconfig/apollo.git`，或 jsDelivr `https://cdn.jsdelivr.net/gh/apolloconfig/apollo@v2.5.3/<path>`；客户端 `apolloconfig/apollo-java@v2.5.0`。A1 核对：`AppNamespace` 在 `apollo-common/.../entity`，`Cluster/Namespace/Item/Commit/Release/ReleaseHistory/GrayReleaseRule` 与 `AdminService/AppNamespaceService/ItemService/NamespaceService/ReleaseService` 在 `apollo-biz`，`AbstractConfigService/ConfigController` 在 `apollo-configservice`；`ConfigConsts/ConfigFileFormat` 在 apollo-java `apollo-core`，`RemoteConfigRepository/DefaultConfig` 在 apollo-java `apollo-client`（A3 用）。
> 构建脚本：`cd apollo && python3 build_apollo_code.py 01-配置模型与发布快照`；HTML 用 `build_a1_html.py`（Apollo 橙 `#c2410c`）；封面用 `gen_a1_cover.py`（`a1-cover-1798032834-1080.png`）；内容配图用 `gen_a1_figs.py`（复用 `../mobile_fig.py`，560px 竖排单栏）。
> 新增 A1：`apollo-common/entity/AppNamespace`、`apollo-biz/entity/{Cluster,Namespace,Item,Commit,Release,ReleaseHistory,GrayReleaseRule}`、`apollo-biz/service/{AdminService,AppNamespaceService,ItemService,NamespaceService,ReleaseService}`、`apollo-configservice/service/config/AbstractConfigService`、`apollo-configservice/controller/ConfigController`、`apollo-common/utils/UniqueKeyGenerator`、`apollo-biz/config/BizConfig`、Portal `AppNamespaceService`/`PortalConfig`、apollo-java `ConfigConsts`/`ConfigFileFormat`/`Config`/`DefaultConfig`/`Env` 等已核对；A1 规格：5880 中文字、21 张代码图 + 1 张内容图、8 章、HTML 169.7KB。
> A1 要点：Apollo 2.5.3 模型不是可变 key-value，而是 **AppNamespace（模板：format/isPublic）→ Cluster（默认 default，ParentClusterId=0 父 / >0 分支）→ Namespace（appId+cluster+namespace，无 format/public 字段）→ Item 草稿 → Commit 变更日志 → Release 不可变快照（configurations JSON+releaseKey+IsAbandoned）→ ReleaseHistory**；`AdminService.createNewApp` 建 `application/properties`、`default` 集群并 `instanceOfAppNamespaces`；`createNamespaceForAppNamespaceInAllCluster` 按父集群扇出 Namespace；Portal 公共 AppNamespace 加 `orgId.` 前缀、非 properties 名带格式后缀、公共名全局唯一；`ConfigConsts` 默认 `application`/`default`、分隔符 `+`；`ItemService` key 默认 128/value 20000、type 0..3、空 key 注释行发布跳过；`ReleaseService.publish` `checkLock`（同人非紧急发布拒绝）→读有序 Items→子分支合并父最新 Release+子 Items 或主发布，必要时自动合并到子分支；`createRelease` 写 `configurations=GSON.toJson`、`releaseKey=时间戳-hash`、解锁审计；`rollback` 至少 2 活跃 Release 置 `IsAbandoned=true`+`ReleaseHistory`，`rollbackTo` 废弃区间且校验同 namespace；`AbstractConfigService.loadConfig` 指定 Cluster→dataCenter→default，`findRelease` 灰度规则优先于最新活跃 Release；`ConfigController` 去 `.properties` 后缀/normalize，公共 namespace 追加 owner Release，多个 Release 用 `+` 拼 releaseKey、相等 304，合并 `reverse` 后 `putAll`（本应用覆盖公共）；`Env` 不在实体字段、Portal 默认暴露 `FAT/UAT/PRO`、每环境独立服务/DB；A2 接着写 `ReleaseMessage` 扫描+长轮询。
> 新增 A2：`ReleaseMessage`/`ReleaseMessageKeyGenerator`/`ReleaseMessageRepository`/`ReleaseMessageListener`/`Topics`/`ReleaseMessageScanner`/`DatabaseMessageSender`/`MessageSender`/`ReleaseMessageService`/`BizConfig`、`ReleaseMessageServiceWithCache`/`ConfigServiceWithCache`/`DefaultConfigService`/`ConfigServiceAutoConfiguration`/`NotificationControllerV2`/`DeferredResultWrapper`/`WatchKeysUtil`/`ConfigController`、Admin `ReleaseController`/`NamespaceBranchController`、`NamespaceService`、apollo-java `RemoteConfigLongPollService`/`RemoteConfigRepository`/`ConfigUtil`、官方 `docs/zh/design/apollo-design.md` 等已核对；A2 规格：6506 中文字、21 张代码图 + 1 张内容图、8 章、HTML 191.0KB。
> A2 要点：配置推送 = 数据库 outbox + 各 Config 节点自扫 + HTTP 长轮询，不是 WebSocket/SSE。发布/回滚/灰度/删除在 Admin 事务内 `messageSender.sendMessage(ReleaseMessageKeyGenerator.generate(appId,cluster,namespace), "apollo-release")` 写 `ReleaseMessage`（自增 `Id`=notificationId；分支发布用父 cluster 的 key；`Message=appId+cluster+namespace`）；`DatabaseMessageSender` 同事务 save + `toClean` 容量 100，后台按同 message 删旧 Id（批 100）。每个 Config 节点 `ReleaseMessageScanner` 每 `apollo.message-scan.interval` 默认 1000ms（min 100ms）跑 `findFirst500ByIdGreaterThanOrderByIdAsc` 循环，启动 `maxIdScanned=当前最大 Id`（不回放旧消息），Id 空洞记 `missingReleaseMessages` 最多追 10 轮 `findAllById`，逐条按 channel `apollo-release` 调监听器（`ReleaseMessageServiceWithCache`/`GrayReleaseRulesHolder`/ConfigService/`ConfigFileController`/`NotificationControllerV2`/V1）。`ReleaseMessageServiceWithCache` 启动全量、1s 增量直到 scanner 接管，维护 key→最新消息；`ConfigServiceWithCache` 仅在 `config-service.cache.enabled=true` 时启用（默认 false，默认 `DefaultConfigService` 每次查 DB、handleMessage 空实现），Guava 60min access，消息失效+预热，客户端 `messages` 可强制失效。`NotificationControllerV2` `GET /notifications/v2`：`DeferredResult` 超时 `long.polling.timeout` 默认 60s（1..90s）返回 304；`WatchKeysUtil` watch key=指定 cluster（非 default）+dataCenter+default+公共 owner appId；先注册 `deferredResults[watchKey]` 再查 `ReleaseMessageServiceWithCache` 最新消息 Id，再 `entityManagerUtil.closeEntityManager()`；`latestId>clientSideId` 返回 `ApolloConfigNotification(namespace,latestId)` + messages；`handleMessage` 按 message 内容查等待者，>100（`apollo.release-message.notification.batch`）异步单线程、每 100 个 sleep 100ms（batch.interval）。客户端 `RemoteConfigLongPollService` 每 appId 一条循环（长轮询 QPS 2、初始延迟 2s、读超时 90s、失败指数退避 1..120s，304 有 50% 换 Config 节点），`notifications` 列表批量 namespace；200 后更新本地 ids/messages 并回调 `RemoteConfigRepository.onLongPollNotified` → `trySync` GET `/configs/{appId}/{cluster}/{namespace}?releaseKey&messages`（配置拉取 QPS2、失败 1→8s；5min 周期刷新兜底）；304 保持、200 更新/可选增量；notificationId=ReleaseMessage.Id，releaseKey=Release 快照版本，messages=watchKey→消息 Id；网关 idle timeout 需 >60s（建议 ≥90s）。
> 新增 A3：apollo-java `ConfigService`/`Config`、`DefaultConfigManager`/`ConfigManager`、`ConfigFactory`/`ConfigFactoryManager`/`DefaultConfigFactory`/`DefaultConfigFactoryManager`、`ConfigRegistry`/`DefaultConfigRegistry`、`ConfigUtil`、`LocalFileConfigRepository`、`RemoteConfigRepository`、`AbstractConfigRepository`/`ConfigRepository`、`DefaultConfig`、`AbstractConfig`、`PropertiesCompatibleFileConfigRepository`、`ConfigSourceType`、`ApolloClientSystemConsts` 等已核对；A3 规格：6309 中文字、21 张代码图 + 1 张内容图、8 章、HTML 216.9KB。
> A3 要点：读链 = `ConfigService.getConfig`（`getAppConfig`=`application`）→ `DefaultConfigManager`（`Table<appId,namespace,Config>`+每 key 锁+`ConfigFile` 缓存）→ `DefaultConfigFactoryManager`（ConfigRegistry→工厂缓存→namespace 绑定工厂→默认）→ `DefaultConfigFactory`（YAML/YML 走 `PropertiesCompatibleFileConfigRepository`；其余 `createConfigRepository`）→ `DefaultConfig`。仓库链：`apollo.cache.file.enable` 默认 true → `LocalFileConfigRepository(RemoteConfigRepository)`；`Env.LOCAL` 仅本地无远端（日志 "Won't pull configs from remote server"）；K8s 缓存默认 false；关文件缓存仅 Remote。缓存目录：`apollo.cache-dir`（系统属性→env `APOLLO_CACHE_DIR`→server→app.properties→废弃 `apollo.cacheDir`）/<appId>，否则 `/opt/data/<appId>`（Windows `C:\opt\data\<appId>`），再 `/config-cache`；创建/可写失败退 classpath `/config-cache`；文件名 `<appId>+<cluster>+<namespace>.properties`（生效 cluster：`-Dapollo.cluster`→dataCenter→default）。启动：`DefaultConfig` 先读 classpath `META-INF/config/{appId}+{namespace}.properties`（当前 appId 且缺则 `{namespace}.properties`）进 `m_resourceProperties`；`initialize`→`LocalFileConfigRepository.sync`（继承 initialize→sync）：先 `trySyncFromUpstream`→`RemoteConfigRepository.getConfig`（首次 `/configs`；读 5s、QPS2、重试后失败抛错）成功 `updateFileProperties(props,REMOTE)` 写盘；失败读本地 cache 置 LOCAL；盘无/坏→SourceType NONE 抛 `Load config from local config failed!`，被 `DefaultConfig.initialize` catch 只记日志，"finally"仍注册监听。读优先级：`System.getProperty` → 仓库快照 → `System.getenv` → classpath → defaultValue；系统属性最高、Apollo 覆盖 env。运行期：Remote 周期 5min/长轮询失败用 `AbstractConfigRepository.trySync` catch 保留旧 `m_configCache`，**不切盘不清空、SourceType 仍 REMOTE**；恢复 200 新对象→LocalFile 值不同则写盘+REMOTE→DefaultConfig 按 getProperty 生效 old/new 二次核对，实际变化才 fire `ConfigChange`；304 旧引用不触发；404 运行中不清空，首次 404 触发本地降级；cache 文件 Properties 明文、`FileOutputStream`+`store` 无原子写/校验，persist 失败只 warn；SourceType：REMOTE/LOCAL/CONFIGMAP/NONE。
> 新增 A4：`NamespaceBranchService`、`GrayReleaseRule`、`GrayReleaseRuleItemDTO`、`GrayReleaseRuleItemTransformer`、`GrayReleaseRuleCache`、`GrayReleaseRulesHolder`、`NamespaceBranchStatus`、`ReleaseOperation`/`ReleaseOperationContext`、`ReleaseService`、Admin/Portal `NamespaceBranchController`、`NamespaceBranchService`、`ClusterService`、`NamespaceService`、`AbstractConfigService`、`BizConfig` 等已核对；A4 规格：6678 中文字、25 张代码图 + 1 张内容图、8 章、HTML 205.8KB。
> A4 要点：灰度模型=父 Namespace + 子分支 Cluster/Namespace + `GrayReleaseRule` + 分支 Release/合并/回滚；`createBranch` 父 Cluster `ParentClusterId=0`、已有分支拒绝；子 Cluster `Name=UniqueKeyGenerator.generate(appId,parentClusterName,namespace)`、`ParentClusterId=父 id`，子 Namespace 同 namespace、空 Items，不复制 Item/Release；规则=父坐标 `rules`（Set JSON：`clientAppId/clientIpList/clientLabelList`；`ALL_IP/ALL_Label="*"`；匹配 `appId 相等 && (IP 命中或 * || Label 命中或 *)`，无百分比）、`releaseId`（子分支 Release Id；0 被忽略）、`branchStatus`（DELETED=0/ACTIVE=1/MERGED=2）；`GrayReleaseRulesHolder` 按 `configAppId+cluster+namespace` TreeMultimap(ruleId) 缓存，启动全量+消息即时按坐标重载+`apollo.gray-release-rule-scan.interval` 默认 60s 全表重扫，`ACTIVE` 且匹配返回 releaseId，非 ACTIVE 约 2 轮扫描淘汰；`AbstractConfigService.findRelease` 命中活跃子 Release 则返回，否则回退主干最新活跃。规则 PUT（Admin `NamespaceBranchController`）回填 URL 坐标、`branchStatus=ACTIVE`、发父坐标消息；`NamespaceBranchService.updateBranchGrayRules` 设 `releaseId=分支最新活跃 Release Id`、插新删旧、记 `APPLY_GRAY_RULES(3)`（rules/oldRules）。分支发布 `publishBranchNamespace`：父最新活跃 Release config + 子 Items（子覆盖）− `grayDelKeys`；`branchRelease` 写子 Release、`updateRulesReleaseId` 更新规则 `releaseId`、父坐标记 `GRAY_RELEASE(2)`（baseReleaseId/branchReleaseKeys/rules）。主发布 `masterRelease(0)` 后 `mergeFromMasterAndPublishBranch` 按分支 `branchReleaseKeys`（无则 diff 旧主干）算新主干+分支改动，不同才 `branchRelease(5)`。分支合并 Portal `merge`：`checkBranch`、主干 `itemModifiedCnt>0` 拒绝、ItemsComparator 后 `deleteItems` 清空（不传播分支删除）、Admin `updateAndPublish`→`mergeBranchChangeSetsAndRelease` 更新主干 Items+`masterRelease(4)`，默认 `deleteBranch=true` 删分支；`deleteBranch` 校验子 Cluster 归属（GHSA-hv72）并置规则 `[]`+DELETED/MERGED、记 `ABANDON_GRAY_RELEASE(7)`/`GRAY_RELEASE_DELETED_AFTER_MERGE(8)`、软删子 Cluster/Namespace，父存在时保留子 Release；主干 `rollback/rollbackTo` 调 `rollbackChildNamespace` 重算并不同才 `branchRelease(6, MATER_ROLLBACK_MERGE_TO_GRAY)`；`checkSameNamespace` 限制回滚目标；分支合并 `deleteBranch=false` 保留分支且此路径不自动同步主干变更。
> 新增 A5：`PermissionType`、`RoleUtils`、`Permission`/`Role`/`RolePermission`/`UserRole`/`ConsumerRole`、`AbstractPermissionValidator`、`UserPermissionValidator`、`UnifiedPermissionValidator`、`DefaultRolePermissionService`、`DefaultRoleInitializationService`、`SystemRoleManagerService`、`PortalConfig`、`ConsumerPermissionValidator`、`ConsumerRolePermissionService`、`ConsumerAuthenticationFilter`、`AuthFilterConfiguration`、`PortalUserSessionFilter`、`UserTypeResolverFilter`、`ConsumerService`、`ConsumerController`、`ConsumerAuditUtil`、`AuditService`/`Audit`、`ApolloAuditProperties`、`ApolloAuditLog`（注解/实体）、`ApolloAuditSpanAspect`、`ApolloAuditLogService`、`ApolloAuditController`、`ApolloAuditLogQueryApiPortalPreAuthorizer`、`ApolloAuditHttpInterceptor`、`AccessKey`/`AccessKeyMode`/`AccessKeyService`/`AccessKeyUtil`、`ClientAuthenticationFilter`、`Signature` 等已核对；A5 规格：6132 中文字、24 张代码图 + 1 张内容图、8 章、HTML 255.8KB。
> A5 要点：权限=`Permission(PermissionType,TargetId)` + `Role(RoleName)` + `RolePermission` + `UserRole`（Portal 用户）/`ConsumerRole`（OpenAPI 消费者）；`PermissionType` 共 9 个（系统 `CreateApplication`/`ManageAppMaster`；应用 `CreateNamespace`/`CreateCluster`/`AssignRole`；Namespace `ModifyNamespace`/`ReleaseNamespace`；Cluster `ModifyNamespacesInCluster`/`ReleaseNamespacesInCluster`）；`RoleUtils` 角色名 `RoleType+appId+namespace(+env)` 或 `RoleType+appId+env+cluster`；TargetId：Namespace `appId+namespace`（env 无关）或 `appId+namespace+env`（单环境），Cluster `appId+env+cluster`，应用/系统为 `appId`/`SystemRole`。修改/发布 Namespace 是三候选权限（env 无关 namespace、当前 env namespace、当前 env+cluster 级）任一命中；`UnifiedPermissionValidator` 按 `UserTypeResolverFilter` 写入的 `UserIdentityContextHolder.authType` 在 `UserPermissionValidator`（`UserRole`）与 `ConsumerPermissionValidator`（`ConsumerRole`）间路由。`superAdmin` 是 Portal 配置 `superAdmin` 逗号列表（`PortalConfig.superAdmins()` 代码 fallback 空；PortalDB SQL 种子 `apollo`，不是 Role 行，生产必须改），`DefaultRolePermissionService.hasAnyPermission` 对 superAdmin 直接 true；无缓存每次查 `findUserPermissions`。开关默认：`role.create-application.enabled=false`（不限制，true 需 `CreateApplication`+`SystemRole`）、`role.manage-app-master.enabled=false`（不限制，true 需 `AssignRole`+`ManageAppMaster`+`appId`，superAdmin 放行）、`admin.createPrivateNamespace.switch=true`（应用管理员有 `CreateNamespace` 可建私有 AppNamespace；公共始终需 `CreateNamespace`）、`configView.memberOnly.envs` 代码 fallback 空、PortalDB SQL 种子 `pro`（命中 env 时非 appAdmin 且无修改/发布权限者看不到配置值，public namespace 例外）；`initAppRoles` 建 `Master+appId`（`CreateCluster`/`CreateNamespace`/`AssignRole`）、`ManageAppMaster` 权限/角色并给 owner 赋 `Master+appId` 及 `application` namespace 的 modify/release 角色；Namespace/Cluster 创建按 `portalSupportedEnvs` 初始化 modify/release 及 cluster 角色；删除 App/Namespace/Cluster 级联软删 Permission/Role/RolePermission/UserRole/ConsumerRole。OpenAPI：`ConsumerToken` 由 sha256(appId、yyyyMMddHHmmss、`consumer.token.salt` 代码 fallback `apollo-portal`、PortalDB SQL 种子 `someSalt` 以竖线拼接) 生成，校验 `findTopByTokenAndExpiresAfter(token,new Date())`；默认 `expires=2099-01-01`、`rateLimit=0` 不限；`Authorization` 直接放原始 token（非 Bearer）；`PortalUserSessionFilter`（-99）先识别 Portal 会话并打 `PORTAL_USER_AUTHENTICATED`，`ConsumerAuthenticationFilter`（-98）见到即跳过 token，`UserTypeResolverFilter`（-97）设 authType=USER，未登录走 ConsumerToken，无效/过期 401，rateLimit>0 用 Guava per-token RateLimiter 预热 1s 超限 429；Consumer 写调用 `ConsumerAuditUtil` 异步非 GET 记 `ConsumerAudit`（队列 10000、单线程每 5s 批 100、满则丢）；`ConsumerPermissionValidator` 在 `hasModify/ReleaseNamespacePermission` 中若 `hasCreateNamespacePermission(appId)` 为 true 直接放行（可改/发该 app 全部 namespace），`hasCreateApplicationPermission` 查 `CreateApplication+SystemRole`，`isSuperAdmin` false、不能建 AppNamespace/ManageAppMaster，`hasPermissions` 走 `ConsumerRolePermissionService`；Consumer/角色/Token 仅 superAdmin 在 Portal 管理，`allowCreateApplication` 即授 CreateApplication 角色，`createApp(assignAppRoleToSelf)` 可自绑 App Master 角色；OpenAPI 写接口有 `@PreAuthorize`（rollback 方法内再校验），很多读 GET 无 per-app 权限注解。审计三套：旧 `Audit`（`AuditService.audit` 记 EntityName/Id/Op INSERT/UPDATE/DELETE，随业务写操作/灰度分支/AccessKey 等落库）；新 `apollo-audit` 的 `ApolloAuditProperties.enabled` 代码默认 false，但 Portal 标准包 `application.properties` 显式设 `apollo.audit.log.enabled=true`（标准 Portal 默认开启；最终 false 才走 NoOp API、默认 preauthorizer 恒 true 但无数据），开启后 `@ApolloAuditLog(type,name,description)`+`ApolloAuditSpanAspect` 建 trace/span，`AuditLog` 记 TraceId/SpanId/ParentSpanId/FollowsFromSpanId/Operator/OpType/OpName/Description，`@ApolloAuditLogDataInfluence` 及 Table/TableField 注解写 `AuditLogDataInfluence`（SpanId/实体/字段/old/new），`ApolloAuditHttpInterceptor` 向 ClientHttpRequest 注入 trace；`ApolloAuditController` 查询接口均需 `@apolloAuditLogQueryApiPreAuthorizer`，Portal 开启后仅 superAdmin；OpenAPI `ConsumerAudit` 仅非 GET、异步有损。AccessKey（Config Service 客户端，不是 OpenAPI）：`AccessKey(AppId,Secret,Mode,IsEnabled)`，Portal 仅 `isAppAdmin` 管理，每 appId 上限 5，Secret 为 UUID 去横线 32hex，删除前必须先禁用；`Mode FILTER=0` 强制签名、`OBSERVER=1` 仅在无 FILTER 密钥时预检观察；`ClientAuthenticationFilter` 从 `/configs/*`、`/configfiles/*`、`/notifications/v2`、`/notifications/v2/*` 取 appId，`Timestamp` 毫秒与 `now` 差默认 60s（`apollo.access-key.auth-time-diff-tolerance`），`Authorization: Apollo {appId}:{HMAC-SHA1(timestamp+"\n"+path?query, secret)}`，校验失败 401 RequestTimeTooSkewed/Unauthorized；缓存扫描 1s/重建 60s；2.5.3 的 `AccessKeyUtil` 按 MVC 同规则规范化 `/configfiles/` 路径（剥矩阵参数、整体解码、拒绝 `%2F`/`%5C` 与点段，GHSA-v8jm），非法返回 400 InvalidAppId。
> 新增 A6：`PortalConfig`、`DatabasePortalMetaServerProvider`、`DefaultPortalMetaServerProvider`、`PortalMetaDomainService`、`AdminServiceAddressLocator`、`RetryableRestTemplate`、`ApolloEurekaClientConfig`、`ConfigServerEurekaServerConfigure`、`ServiceController`、`DefaultDiscoveryService`、`ConfigServiceHealthIndicator`、`ConfigServiceLocator`、`RandomConfigServiceLoadBalancerClient`、`RemoteConfigLongPollService`、`BizConfig`、`AdminServiceAuthenticationFilter`、`AdminServiceAutoConfiguration`、`SpringSessionConfig`、`application.yml`（configservice/portal）、`application-nacos-discovery.properties`、`apolloportaldb.sql`、`apolloconfigdb.sql`、官方 `deployment-architecture.md`/`distributed-deployment-guide.md`/`portal-how-to-enable-session-store.md` 等已核对；A6 规格：6715 中文字、24 张代码图 + 1 张内容图、8 章、HTML 165.6KB。
> A6 要点：部署=Config Service（8080，兼 Meta Server + 内嵌 Eureka + Config）+ Admin Service（8090，Portal 写入口）+ Portal（8070，UI+OpenAPI）；依赖：Config→ConfigDB、Admin→ConfigDB、Portal→PortalDB + Meta/Admin；每环境独立 ConfigDB/Config/Admin，PortalDB 共享；客户端只访问 Meta/Config，不访问 Admin。Config Service 的 `apollo-configservice/application.yml` 写 `fetch-registry:false`/`register-with-eureka:false`，但 `ApolloEurekaClientConfig` 在 `ApplicationReadyEvent` 发现 `!fetchRegistry` 后改为 true 并 `RefreshScope.refresh("eurekaClient")`，因此会向 `eureka.service.url`（ConfigDB `ServerConfig`，每环境列本环境全部 Config 的 `/eureka/`，SQL 种子 `http://localhost:8080/eureka/`）注册；Admin 直接注册；内嵌 Eureka `apollo.eureka.server.enabled=true` 默认开、`eureka.server.enable-self-preservation=false`、healthcheck `/health`、peer 60s、Basic Auth `apollo.eureka.server.security.enabled=false` 默认关；`ServiceController` 提供 `/services/config`、`/services/admin`（`/services/meta` 废弃空列表），默认 `DefaultDiscoveryService` 用 EurekaClient 按 `apollo-configservice`/`apollo-adminservice` 查实例转 ServiceDTO，忽略 `appId/ip`、无内建机房路由；`ServiceController` 在 Config Service JVM 内，不是独立 Meta 服务。Profile 切 `nacos-discovery`/`consul-discovery`/`zookeeper-discovery`/`kubernetes`/`database-discovery`/`custom-defined-discovery` 时关闭内嵌 Eureka（如 Nacos profile 设 `apollo.eureka.server.enabled=false`/`eureka.client.enabled=false`/`spring.cloud.discovery.enabled=false`、`nacos.discovery.register.enabled=true` 并注册服务名）；需重打包/激活 profile，非 Eureka 模式 `HomePageController` 在 `/` 列出服务。Portal Meta 地址优先级：PortalDB `apollo.portal.meta.servers` JSON > `DefaultPortalMetaServerProvider`（System Property `<env>_meta` > OS `<ENV>_META` > `apollo-env.properties` `<env>.meta`）> 缺省 `http://apollo.meta`；多地址随机打乱 ping `<address>/services/config` 选第一个可用，每 60s 重选，全失败回退第一个；`apollo.portal.envs` SQL 种子 `dev`、代码 fallback `FAT,UAT,PRO`，修改重启生效，新增环境要独立 ConfigDB/Config/Admin + Meta + 客户端 meta。Portal 的 Admin 地址刷新：`AdminServiceAddressLocator` 遍历全部 env，多地址 `getServiceList` 随机序，每环境重试 3 次，全成功按 `refresh.admin.server.address.task.normal.interval.second`（默认 300s/5min），任一失败按 `refresh.admin.server.address.task.offline.interval.second`（默认 10s）；`RetryableRestTemplate` 逐个 Admin 尝试，GET 在 SocketTimeout/ConnectTimeout/HttpHostConnect 均重试，POST/PUT/DELETE 仅连接类失败重试（不做读超时重试，防重复写），全部失败抛 ServiceException；`admin-service.access.tokens` 在 PortalDB 配 JSON `env→token`，通过 `Authorization` 原样发送。Portal 会话默认 `spring.session.store-type: jdbc`（`initialize-schema: never`，PortalDB SQL 含 `SPRING_SESSION`/`SPRING_SESSION_ATTRIBUTES`；`SpringSessionConfig` 分别给 JDBC/Redis 注册 Security Jackson JSON serializer）；可切 Redis；`none`/内存会话才需 LB sticky；cookie `SameSite=Lax`；Portal 上传 200MB、compression/relative-redirects；PortalDB SQL 种子：`apollo.portal.envs=dev`、`superAdmin=apollo`、`consumer.token.salt=someSalt`、`admin.createPrivateNamespace.switch=true`、`configView.memberOnly.envs=pro`、`apollo.portal.meta.servers={}`（代码 fallback 分别为 FAT/UAT/PRO、空、apollo-portal、true、空、{}）；`AdminServiceAuthenticationFilter` 挂 `/apollo/audit/*`、`/apps/*`、`/appnamespaces/*`、`/instances/*`、`/items/*`、`/items-search/*`、`/namespaces/*`、`/releases/*`、`/server/*`，`admin-service.access.control.enabled` 代码默认 false，开启后 `checkAccessToken` 在 `admin-service.access.tokens` 为空时 return true（fail-open），token 为空 false，列表变更按整串缓存刷新；`/health`/`/info` 不在过滤 URL，仍靠网络隔离；`ConfigServiceHealthIndicator`/`AdminServiceHealthIndicator` 每次 `health()` 执行 `appService.findAll(PageRequest.of(0,1))` 探 DB，DB 异常使 `/health` DOWN；`BizConfig`：`long.polling.timeout` 默认 60s 限制 1..90s，`config-service.cache.enabled=false`、cache.stats=false、key.ignore-case=false 默认，`config-service.incremental.change.enabled=false` 默认。客户端：`ConfigServiceLocator` 优先 `apollo.config-service`/`APOLLO_CONFIG_SERVICE`/`server.properties` 直连（不再 Meta 刷新），否则调 `<meta>/services/config?appId=&ip=`，默认 `discoveryQPS=1`、`refreshInterval=5min`、discovery connect/read timeout 1s、Meta 请求最多重试 2 次、onErrorRetry 1s；空列表时异步更新并快速抛 ApolloConfigException；`RandomConfigServiceLoadBalancerClient` 随机选实例；`RemoteConfigLongPollService` 每 appId 线程，读超时 90s，初始延迟 2s，304 时 50% 概率清空 `lastServiceDto` 下轮重新随机，异常也清空 `lastServiceDto` 并 `m_longPollFailSchedulePolicyInSecond` 退避重试；`ConfigUtil` 默认 `loadConfigQPS=2`、`longPollQPS=2`、connect 1s/read 5s、longPollingInitialDelay 2s；配置读取失败/重启回退本地文件（A3）。双机房：官方 2.5.3 `deployment-architecture.md` 3.6 仅给出同城双机房（共享同一 ConfigDB/PortalDB，两机房各一套 Portal/Config/Admin，DB HA 自选，Portal→本地 Admin、Admin→本地 Config）；4.1 携程生产：Portal 在生成环境机房管理 FAT/UAT/PRO，各环境独立 ConfigDB；Apollo 无跨 ConfigDB 复制、冲突解决、机房感知路由或多主；异地隔离应独立环境/独立 PortalDB/ConfigDB + 外部发布/同步，客户端指向本地 Meta；ConfigDB 复制延迟/多主写会导致 ReleaseMessage/扫描/推送问题；双机房共享 DB 下 Eureka 注册表可能返回跨机房实例，需评估本地 Meta/LB 或外部发现。发布一致性：Portal→Admin→ConfigDB 写 Release+ReleaseMessage，各 Config Service 每 1s 扫描并本地通知，无实例间广播；Portal 写超时不重试（GET 会重试），Admin 失败影响管理写，Config Service 挂靠 A3 本地缓存，Portal 挂不影响客户端；DB 故障/复制延迟/多主写会放大问题。长轮询容量：每 appId 客户端长轮询连接（DeferredResult），服务端 timeout 60s（≤90s）、客户端读 90s，LB read/idle 需 >60s；health 探针查 DB；多实例成倍增加 DB 扫描与 Meta 查询；`config-service.cache.enabled=true` 为每实例本地缓存、增内存、失效仍靠 ReleaseMessage。生产安全：不要暴露 Config/Admin/Eureka/Meta `/services/*`/`/health` 公网；Admin 访问控制开启需同时配 Admin 与 Portal token；Eureka Basic Auth 可选；改 PortalDB SQL 种子 `superAdmin=apollo`、`consumer.token.salt=someSalt`、示例组织/默认用户；Portal 标准包 `application.properties` 显式开 `apollo.audit.log.enabled=true`（A5 已修正：框架默认 false，Portal 包默认 true）。
> 新增 A7：Apollo（`Release`、`ReleaseMessageScanner`、`NotificationControllerV2`、`RemoteConfigRepository`、`GrayReleaseRuleItemDTO`、`ConsumerPermissionValidator`、`ApolloEurekaClientConfig`）与 Nacos 2.5.5（`ConfigInfo`、`ConfigOperationService`、`DumpProcessor`、`ConfigCacheService`、`ConfigChangeBatchListenRequestHandler`、`RpcConfigChangeNotifier`、`BetaGrayRule`、`TagGrayRule`、`NacosRoleServiceImpl`、`AuthConfigs`、`DistroProtocol`、`JRaftProtocol`）已核对；A7 规格：4937 中文字、19 张代码图 + 1 张内容图、8 章、HTML 96.6KB。Apollo 系列共 7 篇、43157 中文字（约 4.32 万）、155 张代码截图 + 7 张内容配图 + 7 张封面 + 系列索引（`apollo/00-索引.md/html/src.md`、`00-索引-figs/fig1-map.png`、`aindex-cover-1798040084-1080.png`）。
> A7 要点：Apollo=不可变 `Release` 快照 + `ReleaseMessage` 表（每 Config Service 1s 扫）+ HTTP 长轮询（`NotificationControllerV2` 先注册 DeferredResult 再查最新消息、60s/上限 90s、`closeEntityManager`）+ 客户端 `/configs`（releaseKey/304/可选 incremental）+ `LocalFileConfigRepository` 磁盘/classpath 兜底；Nacos 2.5.5=配置模型 `Namespace(tenant)+Group+dataId`（`ConfigInfo` 继承 `ConfigInfoBase` dataId/group/content/md5，另有 tenant/appName/type）；发布 `ConfigOperationService.publishConfig` 先 Beta（betaIps）再 Tag（tag），正式走 CAS/insertOrUpdate，成功 `ConfigChangePublisher.notifyConfigChange(ConfigDataChangeEvent)`；默认外置 DB：每节点 `DumpService`→`DumpProcessor`（gray 或 formal 读 DB）→`ConfigCacheService.dumpWithMd5/dumpGray` 写本地磁盘 `ConfigDiskServiceFactory` + JVM `CacheItem`（时间戳/md5 校验；盘满/配额 FATAL `systemExit`；全量 6h/启动，增量 30s）；gRPC 订阅 `ConfigChangeBatchListenRequestHandler` 注册 `ConfigChangeListenContext` 并用 `ConfigCacheService.isUptodate` 立即回变更，`RpcConfigChangeNotifier` 监听 `LocalDataChangeEvent` 对连接推 `ConfigChangeNotifyRequest`（重试、超限断连）；HTTP 长轮询 `LongPollingService` 兼容/回退；2.5.5 配置/命名主路径为 gRPC 长连接（9848/9849），UDP 是 1.x 命名旧机制，非"长轮询 vs UDP"；灰度：Apollo `GrayReleaseRuleItemDTO.matches`=appId 忽略大小写相等且(IP 含客户端或 `*` 或 Label 含客户端或 `*`)+父子分支/合并回滚 op0..8，Nacos 内置仅 `BetaGrayRule`（`ClientIp` 精确，priority MAX）与 `TagGrayRule`（`Vipserver-Tag` 精确，MAX-1），**两者都无内置百分比**；权限：Apollo 9 PermissionType 多级 target+UserRole/ConsumerRole+superAdmin 配置+OpenAPI ConsumerToken+三套审计，Nacos `AuthFilter/@Secured`+`AuthPluginService SPI`+`NacosRoleServiceImpl.hasPermission`（`ROLE_ADMIN` 全局、非全局 `console/` 直接 false、资源通配/动作匹配；`nacos.core.auth.enabled` 默认 false，开启后集群校验 auth system type/identity key/value）；HA/一致性：Apollo 内嵌 Eureka/Meta（Config 启动自注册）+每环境 ConfigDB/PortalDB JDBC Session+同城双机房共享 DB、无跨 DC 复制；Nacos 临时实例 Distro（sync N-1、1s/5s/3s）、持久实例/元数据 JRaft（3 naming groups、10s 写等）、配置默认外置 DB+节点 dump/通知（仅显式 embeddedStorage 有 `nacos_config` Raft、EmbeddedDumpService 仅 leader dump）；选型：Apollo 强在 Release 快照/灰度分支合并回滚/多级 RBAC/审计/OpenAPI 治理，Nacos 强在注册+配置一体/gRPC/轻量集群/AuthPlugin；迁移需模型映射（env/cluster/namespace/item→namespace/group/dataId）、灰度重建（Beta/Tag+外部流程）、权限/审计/OpenAPI 重建、双发/双订阅切流与回滚。
---

## 已知坑位

| 坑 | 现象 | 解法 |
|---|---|---|
| **截图覆盖** | 补写章节后重跑，`code-1.png` 被新内容替换 | 用 `build_redis_code.py`，它先清空再全量生成 |
| **中文路径渲染** | Chrome 打开中文名 SVG 报 `ERR_FILE_NOT_FOUND` | SVG 先复制到 `/tmp/xxx.svg` 再渲染 |
| **封面中文方块** | Menlo 字体把中文渲染成 □□ | 中文用 `PingFang`/`STHeiti`，代码用 Menlo，分段测量宽度拼接 |
| **副标题反引号** | 副标题里的 `` `code` `` 显示成字面量 | 构建脚本对 subtitle 也要走 `inline()` |
| **图片 base64 膨胀** | HTML 涨到 1.6MB，编辑器卡顿 | 图片一律用相对路径文件引用，配图压缩为 1080px JPG |

---

## 规范速查

- 每篇 8 章：开篇钩子 → 背景 → 数据结构 → 流程走读 → 设计取舍 → 生产视角 → 横向对比/面试 → 写在最后
- 篇幅 3500–7000 中文字
- 配图 3–5 张 + 代码全部转图
- HTML 中 base64 必须为 0、`<pre>` 必须为 0
- 敏感词（如特定厂商名）需脱敏，用「VMP 防护」等中性表述
