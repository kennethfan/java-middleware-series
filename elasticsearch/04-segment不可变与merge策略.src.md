# Elasticsearch 源码深挖 ④/10 · segment 不可变与 merge 策略

**segment 一旦 flush 就不可变：删文档不是删数据，而是在 liveDocs 里标一下；更新 = 删旧文档 + 写新文档；新写入只产生新 segment。不可变换来无锁并发读、稳定的文件缓存和简单的崩溃恢复；代价是删除延迟回收、写放大，还要靠后台 merge 把一堆小段合成大段。TieredMergePolicy 决定"合哪几段"，ConcurrentMergeScheduler 决定"谁来合、合不过来就 stall 写入"。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第四篇（核心篇）。E1–E3 讲了倒排、词典、postings 与 doc values；这一篇讲**这些结构所在的单位——segment**：为什么写完就不改、删除更新怎么落到 liveDocs、后台 merge 如何选段与执行，以及 ES 的 _forcemerge。
>
> **源码版本**：Elasticsearch **8.15.0**（tag v8.15.0，commit 1a77947f34deddb41af25e6f0ddb8e830159c179）+ Lucene **9.11.1**（tag releases/lucene/9.11.1，commit 0c087dfdd10e0f6f3f6faecc6af4415e671a9e69）。涉及 index/SegmentCommitInfo.java、SegmentReader.java、SegmentInfos.java、SegmentMerger.java、IndexWriter.java、IndexWriterConfig.java、MergePolicy.java、MergeTrigger.java、TieredMergePolicy.java、ConcurrentMergeScheduler.java、LogByteSizeMergePolicy.java、org/elasticsearch/index/MergePolicyConfig.java、MergeSchedulerConfig.java、index/shard/IndexShard.java、action/admin/indices/forcemerge/TransportForceMergeAction.java 等。
>
> **注意**：本文以 Lucene 9.11.1 与 ES 8.15.0 的真实类名为准；ES 的 MergePolicyConfig 在 8.15 中已区分 **TieredMergePolicy（默认）** 与 **time-based 索引的 LogByteSizeMergePolicy**，这是比总纲"只有 TieredMergePolicy"更完整的事实。

---

## 一、先说人话：一句话理解 segment 不可变

写入、删除、更新、查询、合并五条路径各自碰什么，先串起来：

1. **写入**：文档先进内存缓冲，缓冲满或 flush 时写成一个新的小 segment（写完即不可变）；
2. **删除**：不在原段里擦数据，只写 liveDocs 位图（`.liv`）标记"这个槽位已删"；
3. **更新**：旧文档标删除 + 新文档写一条新的，二者都在各自的段里；
4. **查询**：每个 segment 只把 liveDocs 为 1 的文档当作可见，被删文档永远不参与打分/聚合；
5. **merge**：后台把多个小 segment 重写成大 segment，只复制存活文档，从而回收删除、减少段数。

**不可变换来的四件事**：

1. **读无锁**：segment 写完后没人改，查询可以并发读、甚至 mmap 只读；不需要读写锁
2. **缓存稳定**：segment 文件不变 → page cache / OS 缓存 / Lucene 缓存可以放心复用
3. **恢复简单**：崩溃只需重放未落盘的缓冲；已落盘的段永远自洽
4. **文档号稳定**：segment 内 docID 不变，postings、doc values、排序键都以 docID 为锚

**代价**：删除不立刻释放空间、更新是一次删除加一次写入、段多了查询要遍历更多段 → merge 是必然的。换句话说，**不可变并不是"不用删除"，而是把删除和碎片整理的代价推迟到后台 merge**；只要写入持续发生，merge 就永远不会"做完"，它是索引生命周期里的常态后台工作。

---

## 二、背景：ES 的分片就是一个 Lucene index

- 一个 ES 分片（shard）= 一个 Lucene index = segments_N 记录的一组 segment
- 每次 refresh 把内存缓冲 flush 成新 segment 并打开新 reader（E5 细节）；搜索看到的是"某个时刻的段集合"快照
- 一个 segment 是一组文件：`.tim/.tip`（词典）、.doc/.pos/.pay（postings）、.dvd/.dvm（doc values）、.fdt/.fdx（stored fields）、.liv（liveDocs）等
- ES 的 mapping、refresh、flush、translog 都建立在"segment 不可变 + 定期生成新段 + 后台 merge"这个模型上

**为什么不让 segment 原地改**：如果支持原地删改，就要维护读写锁、让文档号在删除后重新编号，所有按 docID 编码的 postings/doc values/norms 都得跟着改；崩溃时还要处理"改了一半"的文件。现在的模型里，磁盘上的旧段永远自洽，新的可见性只由一个原子切换的 segments_N 决定——提交成功前，新段对读者不可见；提交后，旧段的删除只是引用计数归零后的文件清理。复杂度的重心从"每次修改的正确性"转移到"后台合并策略的吞吐与公平性"。

---

## 三、核心数据结构与入口

![segment 不可变与 merge 策略](04-segment不可变与merge策略-figs/fig1-merge.png)

### 3.1 SegmentCommitInfo：删除与元数据

```java
// lucene/core/src/java/org/apache/lucene/index/SegmentCommitInfo.java（节选）
public class SegmentCommitInfo {
  public final SegmentInfo info;
  private int delCount;          // 硬删除数
  private int softDelCount;      // 软删除（保留物理文档，如快照/CCR）
  private long delGen;           // liveDocs 文件代号，-1 表示尚无删除
  private long fieldInfosGen;    // 字段元数据更新代号
  private long docValuesGen;     // doc values 更新代号
  private volatile long sizeInBytes = -1;
}
```

- **delCount**：硬删除数；**softDelCount**：软删除（SoftDeletes，保留给快照/CCR，查询仍可按规则可见）
- **delGen**：liveDocs 文件（.liv）的代号；每次新增删除就递增，写入新的 .liv 文件。所以删除不是改旧文件，而是"生成下一代删除位图"
- **fieldInfosGen / docValuesGen**：字段元数据 / doc values 更新文件代号（doc values update 见 E3 5.5）；只有发生对应类型的更新时才递增
- **sizeInBytes** 懒计算：merge 策略按段大小选段，但不在每次写入时同步维护，避免热路径上的统计开销
- **一致性约束**：delCount 必须与当前 delGen 对应的 .liv 文件一致；读取端按 SegmentCommitInfo 里的代号找文件，而不是按目录里"最新的 .liv"猜，否则并发合并时可能读到另一代的位图

### 3.2 SegmentReader 与 liveDocs：删除只是位图

```java
// lucene/core/src/java/org/apache/lucene/index/SegmentReader.java（构造函数节选）
if (si.hasDeletions()) {
  // NOTE: the bitvector is stored using the regular directory, not cfs
  hardLiveDocs =
      liveDocs = codec.liveDocsFormat().readLiveDocs(directory(), si, IOContext.READONCE);
} else {
  assert si.getDelCount() == 0;
  hardLiveDocs = liveDocs = null;
}
numDocs = si.info.maxDoc() - si.getDelCount();
```

- **maxDoc()** 是段内文档槽位数；**numDocs()** 减去 delCount；**getLiveDocs()** 返回 Bits（每 doc 一位），查询/过滤/打分时跳过 0
- 没有删除时 liveDocs = null，查询没有额外开销；有删除时每读一个 doc 是一次位图测试
- 段本身不重写：**删一个 doc 只改 .liv 位图**，空间要等 merge 才回收；被删文档的 postings/doc values 仍占磁盘
- **读取代价**：位图测试很便宜，但"被删文档仍参与遍历"意味着删除率高的段会浪费解码和遍历，这也是 deletesPctAllowed 触发 merge 的原因
- **边界**：numDocs 可能为 0（文档全删但段还在），此时段仍占文件、仍可能被搜索打开，只是没有任何可见文档；maxDoc 永远不变，docID 也永远不变

### 3.3 IndexWriterConfig：什么时候产生新段

| 默认值 | 含义 |
|---|---|
| `DEFAULT_RAM_BUFFER_SIZE_MB = 16.0` | 单 DWPT 内存缓冲上限，按字节触发 flush |
| DEFAULT_MAX_BUFFERED_DOCS = -1 | 禁用条数阈值，flush 由内存字节数驱动 |
| DEFAULT_MAX_BUFFERED_DELETE_TERMS = -1 | 禁用删除词项条数阈值 |
| DEFAULT_RAM_PER_THREAD_HARD_LIMIT_MB = 1945 | 单线程硬上限，防止一个 DWPT 吃爆 |
| DEFAULT_USE_COMPOUND_FILE_SYSTEM = true | 小段默认打成一个 .cfs + .cfe |
| DEFAULT_MAX_FULL_FLUSH_MERGE_WAIT_MILLIS = 500 | full flush 时最多等 merge 500ms |

- **按 RAM flush**：maxBufferedDocs = -1（禁用条数阈值）时由 ramBufferSizeMB = 16MB 触发 DWPT flush
- **compound file 默认开**：小段多个文件合并为一个 .cfs/.cfe，减少文件句柄；超过阈值的大段不用 CFS（见 5.5）
- maxFullFlushMergeWaitMillis = 500：full flush（commit/getReader）时最多等 merge 500ms，不无限阻塞；等到就顺手做了，等不到留到后台
- **flush 的边界**：一个 DWPT flush 产生一个或多个新段（段内按域切分/排序时可能拆段），这些新段在 flush 完成前对外不可见；flush 失败时该 DWPT 的缓冲不会被静默丢弃，而是走异常/回滚路径

### 3.4 TieredMergePolicy：按大小分层选段

```java
// lucene/core/src/java/org/apache/lucene/index/TieredMergePolicy.java（默认值节选）
private int maxMergeAtOnce = 10;
private long maxMergedSegmentBytes = 5 * 1024 * 1024 * 1024L;
private long floorSegmentBytes = 2 * 1024 * 1024L;
private double segsPerTier = 10.0;
private double forceMergeDeletesPctAllowed = 10.0;
private double deletesPctAllowed = 20.0;
```

| 参数 | 默认 | 含义 |
|---|---|---|
| maxMergeAtOnce | 10 | 一次正常 merge 最多合几段 |
| maxMergedSegmentMB | 5120（5GB） | 合并后单段上限；超过不再参与正常 merge |
| floorSegmentMB | 2 | 小于 2MB 的段按 2MB 计（floor），避免过度偏爱小段 |
| segmentsPerTier | 10 | 每层最多几段（层数由大小划分） |
| deletesPctAllowed | 20 | 删除占比超过 20% 触发回收合并 |
| forceMergeDeletesPctAllowed | 10 | forceMergeDeletes 时删除占比达到 10% 才合 |
| noCFSRatio | 0.1 | 合并后段 ≥ 索引 10% 则不用 compound file |
| 实际 mergeFactor | min(maxMergeAtOnce, segsPerTier) | 一次 merge 的段数 |

- **floorSegmentBytes 为什么存在**：如果不设下限，几十个几 KB 的小段会被算得极小，策略可能永远只顾着合小段而忽略中等段；floor 把小于 2MB 的段统一按 2MB 计，使分层更稳定
- **maxMergedSegmentBytes 为什么封顶**：无上限会让大段越合越大，单次 merge 的 IO 时长和失败重试成本失控；封顶后超大段稳定下来，查询靠 reader 复用而不是不断重写
- **noCFSRatio** 与"段是否占索引 10% 以上"挂钩，不是固定大小；大段用 CFS 会把"按字段读文件"变成"在大文件里 seek"，失去文件级裁剪的好处

### 3.5 MergePolicy 与 MergeTrigger

| 方法 | 触发场景 | 目标 |
|---|---|---|
| findMerges(trigger, ...) | 自然合并（flush、commit、getReader、merge 完成、关闭等） | 按层把段数压回 segmentsPerTier |
| findFullFlushMerges(trigger, ...) | commit / getReader 的全量 flush | 只合小段，避免一次大 flush 触发灾难性合并 |
| findForcedMerges(segmentInfos, maxSegmentCount, ...) | forceMerge(maxNumSegments) | 把段数合到不超过 maxNumSegments |
| findForcedDeletesMerges(segmentInfos, ...) | forceMergeDeletes() | 只回收删除占比达标的段 |

- MergeTrigger 取值：SEGMENT_FLUSH、FULL_FLUSH、EXPLICIT、MERGE_FINISHED、CLOSING、COMMIT、GET_READER、ADD_INDEXES
- MergeSpecification 是一次决策产出的多个 OneMerge；每个 OneMerge 是"选中的段 + 合并后的新段"，策略只负责"选哪些段"，不负责执行
- **失败边界**：策略返回空 spec 表示"当前不需要合并"，不是错误；forceMerge 返回的 spec 也可能小于请求目标（例如段已经超过 maxMergedSegmentBytes），此时不会无限循环，而是停在可达的段数

### 3.6 ES 侧：MergePolicyConfig 与 MergeSchedulerConfig

ES 的 MergePolicyConfig 默认值与 Lucene 一致（index.merge.policy.&#42; 可动态调）：DEFAULT_EXPUNGE_DELETES_ALLOWED=10、DEFAULT_FLOOR_SEGMENT=2MB、DEFAULT_MAX_MERGE_AT_ONCE=10、DEFAULT_MAX_MERGED_SEGMENT=5GB、DEFAULT_SEGMENTS_PER_TIER=10、DEFAULT_DELETES_PCT_ALLOWED=20；另外定义 DEFAULT_MAX_TIME_BASED_MERGED_SEGMENT=100GB 与 DEFAULT_MERGE_FACTOR=32 供时间序列索引用。

- ES 默认策略 = **TieredMergePolicy**，参数与 Lucene 默认一致
- **时间序列索引**（time-based）默认走 **LogByteSizeMergePolicy**（只合并相邻段，merge_factor=32，max_merged_segment=100GB）：让段的 @timestamp 区间尽量不重叠，范围查询可整段跳过
- index.merge.policy.type：UNSET（按索引类型自动选）/ TIERED / TIME_BASED
- MergeSchedulerConfig：index.merge.scheduler.max_thread_count 默认 max(1, min(4, CPU/2))，max_merge_count 默认 max_thread_count + 5，auto_throttle 默认 true

---

## 四、关键流程

![一次写入、删除与后台 merge：段从产生到回收的完整路径](04-segment不可变与merge策略-figs/fig2-merge-flow.png)

### 4.1 不可变下的删除与更新

1. deleteDocuments(term) 先把删除条件写进 BufferedUpdates（按段记录删除位），不是立刻改磁盘；
2. 该段下一次 flush/merge 时写新的 .liv（delGen+1），并更新 SegmentCommitInfo.delCount；SegmentReader 打开段时按 delGen 读 liveDocs；
3. updateDocument(term, doc) 语义上等于 deleteDocuments(term) + addDocument(doc)：旧文档逻辑删除，新文档写进新 segment；
4. 删除在查询时生效（liveDocs=0 的 doc 被跳过），但磁盘空间要等 merge 才回收。

- **删除不是立刻清数据**：postings/doc values/stored fields 还在磁盘；只多了一个 .liv 文件 + 位图检查
- **更新 = 删 + 加**：所以"更新一个字段"在 Lucene 层是一次完整重写（新段写入全部字段）；ES 的 _update 也遵循这一点（除非用 doc values update 局部更新数值字段）
- **soft deletes**：softDelCount 用于保留文档（如 CCR/snapshot），查询默认视为删除但保留物理数据；硬删除占比影响 merge 回收时机
- **merge 时真正删**：merge 读各段时跳过 liveDocs=0 的文档，只把存活文档写进新段 → 删除空间在 merge 后回收
- **失败边界**：如果 update 的 delete 和 add 不在同一个原子提交里（异常/进程崩溃），可能留下"旧文档已删、新文档未写"的中间态；ES 通过按版本/条件删除与 translog（E5）把这类风险收敛，但 Lucene 本身只保证"段内一致 + 提交点原子"

### 4.2 是一次 merge 怎么被触发

IndexWriter.maybeMerge(mergePolicy, trigger, maxNumSegments) 先调用 updatePendingMerges 让策略产出 spec，有 spec 才 executeMerge 交给 scheduler 执行。updatePendingMerges 的分支：

- 若 maxNumSegments != UNBOUNDED_MAX_MERGE_SEGMENTS：走 `mergePolicy.findForcedMerges(...)`
- 否则看 trigger：COMMIT / GET_READER 走 findFullFlushMerges(...)；SEGMENT_FLUSH、MERGE_FINISHED、CLOSING、EXPLICIT 等默认走 findMerges(...)

触发点：
- **flush**（SEGMENT_FLUSH）：DWPT 落成段后尝试合并
- **commit() / getReader()**（COMMIT / GET_READER）：全量 flush 后做 full-flush merge（只合小段），并最多等 500ms
- **merge 完成**（MERGE_FINISHED）：级联合并（合并出的段可能又要合）
- **forceMerge / forceMergeDeletes**（EXPLICIT）：强制按 maxNumSegments / 删除占比来合
- **close()**（CLOSING）：关闭前尽量收尾

### 4.3 TieredMergePolicy 怎么选段

findMerges 的主循环先算"这个索引最多允许保留几段"：

```java
// TieredMergePolicy.findMerges（allowedSegCount 节选）
final int mergeFactor = (int) Math.min(maxMergeAtOnce, segsPerTier);
long levelSize = Math.max(minSegmentBytes, floorSegmentBytes);
long bytesLeft = totIndexBytes;
double allowedSegCount = 0;
while (true) {
  final double segCountLevel = bytesLeft / (double) levelSize;
  if (segCountLevel < segsPerTier || levelSize == maxMergedSegmentBytes) {
    allowedSegCount += Math.ceil(segCountLevel);
    break;
  }
  allowedSegCount += segsPerTier;
  bytesLeft -= segsPerTier * levelSize;
  levelSize = Math.min(maxMergedSegmentBytes, levelSize * mergeFactor);
}
allowedSegCount = Math.max(allowedSegCount, segsPerTier);
```

**这段循环在算什么**：把索引总字节数按"层"切开，第一层容纳 segsPerTier 个 floorSegment 大小的段，第二层容纳 segsPerTier 个 floorSegment × mergeFactor 大小的段，以此类推，直到剩下的字节数不够填满一层为止。把所有层的"允许段数"加起来，就是 allowedSegCount（向下取整前用 ceil）。它表达的是：**段越小，允许的数量越多；段越大，越不该碎成一堆**。allowedSegCount 至少为 segsPerTier，避免索引极小时算出 0。

**排除与早退**：已参与 merge 的段、超过 maxMergedSegmentBytes（或 > 一半上限且删除不多）的大段会被排除；段数 ≤ allowedSegCount 且总删除数 ≤ 允许删除数时直接返回空 spec，不合并。

**候选**：从每个起点向后取最多 mergeFactor 段（总大小不超过 maxMergedSegmentBytes），形成一次 merge 的候选集；候选还要过两道判断：

```java
// TieredMergePolicy.score（评分公式节选）
// skew 衡量"这次合并有多不均衡"：越小越好
skew = floorSize(segmentsSizes.get(candidate.get(0)).sizeInBytes)
    / totAfterMergeBytesFloored;
double mergeScore = skew;
mergeScore *= Math.pow((double) totAfterMergeBytes, 0.05);
final double nonDelRatio = ((double) totAfterMergeBytes) / totBeforeMergeBytes;
mergeScore *= Math.pow(nonDelRatio, 2);
```

**三个关键点**：

1. **1.5 倍规则**：自然合并的候选，若合并后大小 &lt; maxCandidateSegmentSize.sizeInBytes &#42; 1.5 且最大候选段的删除占比 &lt; deletesPctAllowed，则跳过——否则合并结果没有明显大于最大输入段，"新段 + 原段"的大小几乎没变，反复合并同一大段会退化成 O(N²) 写放大。回收大量删除时可以豁免
2. **skew**：候选里最大段 / 合并后总大小；越接近 1 说明合并很偏斜（一堆小段陪一个大段），分数差；理想情况是候选段大小接近，合并后大小显著增长
3. **删除优先**：nonDelRatio^2（合并后/合并前的非删除字节比）让"能回收删除"的合并得分更低；删除少时偏向小合并。注意 nonDelRatio &lt;= 1，平方后越小越优先

**循环**：一次 findMerges 可以产出多个 OneMerge，每选出一个就从可选段里移除，再在剩余段上重复，直到没有满足条件的候选或达到数量上限。**失败边界**：所有段都超过 maxMergedSegmentBytes 或删除占比未达标时返回空；策略不会强行合并大段。

![TieredMergePolicy 选段的判定路径与跳过分支](04-segment不可变与merge策略-figs/fig3-tiered-select.png)

### 4.4 ConcurrentMergeScheduler：谁来合、合不过来怎么办

```java
// lucene/core/src/java/org/apache/lucene/index/ConcurrentMergeScheduler.java（节选）
public synchronized void setDefaultMaxMergesAndThreads(boolean spins) {
  if (spins) {
    maxThreadCount = 1;
    maxMergeCount = 6;
  } else {
    int coreCount = Runtime.getRuntime().availableProcessors();
    maxThreadCount = Math.max(1, Math.min(4, coreCount / 2));
    maxMergeCount = maxThreadCount + 5;
  }
}
// merge 循环：stall 检查 → getNextMerge() → 起 MergeThread
// maybeStall：mergeThreadCount() >= maxMergeCount 时 doStall()，每 250ms 检查一次
```

- **并发上限**：maxThreadCount 是真正并行跑 merge 的线程数（默认 max(1, min(4, CPU/2))）；maxMergeCount = maxThreadCount + 5 是"已创建 merge 线程"上限，超出的线程会暂停
- **自动限速**：autoIOThrottle 默认开，Lucene 按写入速率估算 IO 配额（targetMBPerSec），避免 merge 抢光磁盘
- **反压（stall）**：待处理 merge ≥ maxMergeCount 时，触发 merge 的写入线程在 doStall() 每 250ms 等一次；这是 Lucene 保护自己不被小段洪水淹死的机制。**代价**：写入延迟会上升甚至出现"写入被 merge 卡住"的毛刺；调大 max_thread_count 能缓解写入阻塞，但会让 merge 更凶地抢 IO
- **ES 侧**：index.merge.scheduler.max_thread_count 默认同样是 max(1, min(4, CPU/2))；max_merge_count = max_thread_count + 5；auto_throttle = true

### 4.5 SegmentMerger：合并到底重写什么

```java
// lucene/core/src/java/org/apache/lucene/index/SegmentMerger.java（merge 节选）
MergeState merge() throws IOException {
  if (!shouldMerge()) {
    throw new IllegalStateException("Merge would result in 0 document segment");
  }
  mergeFieldInfos();
  int numMerged = mergeWithLogging(this::mergeFields, "stored fields");
  if (mergeState.mergeFieldInfos.hasNorms()) {
    mergeWithLogging(this::mergeNorms, ..., "norms", numMerged);
  }
  mergeWithLogging(this::mergeTerms, ..., "postings", numMerged);
  if (mergeState.mergeFieldInfos.hasDocValues()) {
    mergeWithLogging(this::mergeDocValues, ..., "doc values", numMerged);
  }
  if (mergeState.mergeFieldInfos.hasPointValues()) {
    mergeWithLogging(this::mergePoints, ..., "points", numMerged);
  }
  return mergeState;
}
```

- merge 是**全量重写**：stored fields、norms、postings、doc values、points、vectors 都要按"存活文档"重新编号、重新编码
- 顺序上先合并 fieldInfos（确定新段的字段集合），再依次写各类数据；每类都通过 mergeWithLogging 记录耗时，便于定位"是 postings 还是 doc values 拖慢了合并"
- **docID 重映射**：旧段文档号是各段独立的，合并进新段时按"旧段顺序 + 段内 liveDocs"重新分配连续的 docID；postings 里的 docID 差值、doc values 的 ordinals、stored fields 的偏移全部按新 docID 重写
- 新 segment 生成后，IndexWriter 写新的 segments_N commit 点（旧段文件在无 reader 引用后删除）
- **失败边界**：merge 中途失败不会产生"半个段"被搜索看到——segments_N 尚未切换，新段文件最多成为孤儿文件，由后续的清理逻辑回收；但失败的 merge 会消耗 IO 并可能触发重试
- 所以 merge 的代价 = 段大小的 IO + CPU（重新压缩）；大段合并一次可能几 GB~几十 GB 读写

### 4.6 ES 的 _forcemerge：什么时候合到 1 段

```java
// server/src/main/java/org/elasticsearch/index/shard/IndexShard.java（节选）
public void forceMerge(ForceMergeRequest forceMerge) throws IOException {
  IndexShardState state = this.state;
  if (state != IndexShardState.STARTED) {
    throw new IllegalIndexShardStateException(shardId, state, ...);
  }
  Engine engine = getEngine();
  engine.forceMerge(forceMerge.flush(), forceMerge.maxNumSegments(),
                    forceMerge.onlyExpungeDeletes(), forceMerge.forceMergeUUID());
}
```

ForceMergeRequest.Defaults：MAX_NUM_SEGMENTS = -1、ONLY_EXPUNGE_DELETES = false、FLUSH = true。

- _forcemerge?max_num_segments=1 → findForcedMerges → 段数合到 1（或接近 1，受 maxMergedSegment 与合并策略约束）
- only_expunge_deletes=true → findForcedDeletesMerges，只回收删除（forceMergeDeletesPctAllowed=10%），不追求段数
- 两个参数互斥：ForceMergeRequest 校验会拒绝同时设置 max_num_segments 和 only_expunge_deletes，因为一个要求控制段数、一个只要求回收删除，语义冲突
- ES 的 TransportForceMergeAction 对每个分片在 FORCE_MERGE 线程池执行 indexShard.forceMerge(request)；该请求不返回逐分片结果，只统计成功/失败分片
- **只读/冷索引才合到 1 段**：活跃写入的索引强制合并后马上又产生小段，且大 merge 会抢 IO；不要定时对所有索引 _forcemerge
- **状态边界**：分片不在 STARTED 状态时直接抛 IllegalIndexShardStateException；合并期间若节点重启，合并结果要么完整提交要么不存在

---

## 五、设计取舍

### 5.1 不可变 vs 可变

| | 不可变 segment | 可变索引 |
|---|---|---|
| 并发读 | 无锁、可随意并发 | 读写锁/版本控制 |
| 缓存 | 文件不变，缓存稳定 | 修改后缓存失效 |
| 恢复 | 已落盘段永远自洽 | 需要处理半写文件 |
| 删除 | 延迟回收（liveDocs + merge） | 立即删 |
| 更新 | 删 + 重写（写放大） | 原地改 |

### 5.2 merge 的收益与代价

- **收益**：减少段数（查询更快）、回收删除（空间）、提升压缩率与缓存命中、避免文件句柄耗尽
- **代价**：**写放大**（数据被重写多次）、**IO/CPU 争抢**（merge 与 flush/查询竞争磁盘）、**page cache 抖动**（大段读写挤掉热数据）
- Lucene 的应对：CSM 限制并发线程数、autoIOThrottle 自动限速、maybeStall 反压写入、maxMergedSegmentBytes 封顶单段、1.5 倍规则 防止反复重写

### 5.3 TieredMergePolicy vs LogByteSizeMergePolicy

- **Tiered**（默认）：按字节大小分 tier；可合并不相邻的段；segmentsPerTier 控制层内段数；适合通用场景
- **LogByteSize**（ES time-based 索引）：只合并相邻段；merge_factor 控制每层段数；让时间序列段的 @timestamp 区间尽量不重叠 → 范围查询可跳过整段
- 代价：非相邻合并更灵活但可能打乱时间局部性；时间序列只合相邻会略微牺牲删除回收效率

### 5.4 forceMerge 的适用场景

- **适用**：只读/归档索引（合到 1 段后查询快、段数少）、大量删除后的空间回收（only_expunge_deletes）
- **不适用**：活跃写入索引（马上又碎）、磁盘高速写入的索引（重写抢 IO）、大索引（合并到 1 段需要极大磁盘余量，且合并期间几乎不可用）
- 成本估算：合到 1 段约等于**重写整个索引**；磁盘需 ≥ 当前大小 × ~2（新段 + 旧段并存）；建议在低峰、可暂停写入、有副本保护时做
- **预案**：先在一个副本节点/一个分片验证耗时与磁盘余量，再滚动执行；合并期间监控 `merge.current` 与查询延迟，必要时暂停

### 5.5 compound file（CFS）

- 把小段的多个文件打成一个 .cfs + .cfe，减少文件句柄与目录操作；默认开启
- noCFSRatio=0.1：合并后段占索引 ≥ 10% 时不用 CFS（大段用 CFS 反而增加访问开销）
- ES 1GB 以上段不用 CFS（index.compound_format 默认 1GB 阈值）；看段文件数时别以为段数=文件数
- **代价**：CFS 里单个文件不能被单独 mmap/裁剪，读某字段也要打开整个 .cfs；所以大段不打包

---

## 六、生产视角

### 6.1 看段和删除

常用接口：GET /my_index/_cat/segments?v、GET /my_index/_segments、GET /my_index/_stats。

- _cat/segments：每个 segment 所属 shard、docs.count、docs.deleted、size
- _segments：num_committed_segments、num_search_segments、每段 committed/search、size_in_bytes
- _stats：segments.count、docs.deleted、merge.total、merge.total_time_in_millis、merge.current
- 读法：docs.deleted 高但 size 不降，说明删除还没被 merge 回收；search 段数明显多于 committed 段数，说明有未合并的新段/正在合入的段

### 6.2 强制合并

- 命令形态：`POST /cold_index/_forcemerge?max_num_segments=1`（只读/冷索引合到 1 段）；POST /my_index/_forcemerge?only_expunge_deletes=true（只回收删除，不追求段数）
- _forcemerge 很重、会阻塞写入的 flush 与 merge，是**手动/策略（ILM）操作**，不是日常配置
- 不要同时设 max_num_segments 和 only_expunge_deletes（互斥，ForceMergeRequest 校验会报错）
- 合并时监控磁盘余量、merge.current、merge.total、查询延迟；有副本时先在一个节点/分片观察

### 6.3 参数与观察

| 参数 | 默认 | 作用 |
|---|---|---|
| index.merge.policy.expunge_deletes_allowed | 10% | forcemerge deletes 的删除占比阈值 |
| index.merge.policy.floor_segment | 2MB | 小于它的段按 2MB 计 |
| index.merge.policy.max_merge_at_once | 10 | 一次合并段数 |
| index.merge.policy.max_merged_segment | 5GB | 单段上限（时间序列为 100GB） |
| index.merge.policy.segments_per_tier | 10 | 每层段数 |
| index.merge.policy.deletes_pct_allowed | 20% | 删除占比触发回收 |
| index.merge.scheduler.max_thread_count | max(1,min(4,CPU/2)) | 真正并行 merge 线程数 |
| index.merge.scheduler.max_merge_count | max_thread+5 | 创建 merge 线程上限（反压用） |
| index.merge.scheduler.auto_throttle | true | 自动 IO 限速 |
| index.compound_format | 1GB | 超过即不用 CFS |

### 6.4 常见坑

| 坑 | 说明 |
|---|---|
| 频繁 _forcemerge 活跃索引 | 合完又碎、写放大、抢 IO；只对只读/冷索引做 |
| 删除多、段数少但磁盘不降 | liveDocs 只标删除，空间要 merge 回收；看 docs.deleted，等 merge 或 only_expunge_deletes |
| 大索引 _forcemerge 到 1 段 | 需要 2 倍磁盘；合并期间 IO 打满，查询/写入受影响 |
| 段数太多 | 查询要开更多 reader、文件句柄多；调小 segments_per_tier/max_merge_at_once 可更积极合并，但 IO 更高 |
| 时间序列索引用错策略 | time-based 索引应走只合相邻段的 LogByteSizeMergePolicy（ES 默认按索引类型自动选） |
| 以为更新是原地修改 | Lucene 更新 = 删 + 写；只有局部 doc values update 可绕过整段重写（有限场景） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："为什么 segment 不可变？有什么好处和代价"

**及格**：
> Lucene 的 segment 写完就不能改；删除用 liveDocs 标记，更新是删旧加新；后台 merge 合并小段、回收删除。

**良好**：
> 1. 不可变换来无锁并发读、缓存稳定、崩溃恢复简单、docID 稳定
> 2. 删除只写 .liv 位图 + 更新 SegmentCommitInfo.delCount；更新 = delete + add；被删数据在 merge 时才物理回收
> 3. 每次 flush/commit 生成新段；段多了查询慢、文件句柄多，靠 merge 合并
> 4. merge 触发点：flush、commit、getReader、merge 完成、close、forceMerge
> 5. 代价：写放大、删除延迟回收、merge 抢 IO/CPU，需要限速与反压

**优秀**：
> 补充源码：
> - SegmentCommitInfo：delCount、softDelCount、delGen、fieldInfosGen、docValuesGen、sizeInBytes
> - SegmentReader：有删除时 readLiveDocs 得 Bits；numDocs = maxDoc - delCount；getLiveDocs() 返回 liveDocs，无删除时返回 null
> - IndexWriter.maybeMerge → updatePendingMerges → findMerges / findFullFlushMerges / findForcedMerges；executeMerge → mergeScheduler.merge
> - TieredMergePolicy：默认 maxMergeAtOnce=10、maxMergedSegmentBytes=5GB、floorSegmentBytes=2MB、segsPerTier=10、deletesPctAllowed=20、forceMergeDeletesPctAllowed=10；mergeFactor=min(maxMergeAtOnce, segsPerTier)；allowedSegCount 按层算；1.5 倍规则；score = skew × totBytes^0.05 × nonDelRatio^2
> - ConcurrentMergeScheduler：`maxThreadCount=max(1,min(4,CPU/2))`、maxMergeCount=maxThreadCount+5；maybeStall 每 250ms 等；autoIOThrottle
> - SegmentMerger.merge：fields、norms、terms、doc values、points、vectors 全量重写
> - ES：MergePolicyConfig 默认与 Lucene 一致（time-based 用 LogByteSizeMergePolicy，merge_factor=32，max_merged_segment=100GB）；MergeSchedulerConfig 同上；_forcemerge → TransportForceMergeAction → IndexShard.forceMerge → engine.forceMerge(flush, maxNumSegments, onlyExpungeDeletes, uuid)；默认 max_num_segments=-1、only_expunge_deletes=false、flush=true

### 7.2 追问："删除和更新在底层怎么实现"

> 删除：写 liveDocs 位图（新的 .liv 文件，delGen 递增），SegmentCommitInfo.delCount 增加；查询时过滤 liveDocs=0。更新：先按条件删旧文档（标记删除）+ 写新文档（新 segment）；旧文档空间在 merge 时不再写入新段而回收。因此频繁更新的字段/索引写放大明显。

### 7.3 追问："TieredMergePolicy 怎么选要合并的段"

> 先统计每个段的字节数、删除数；排除正在合并的段和过大的段；按 floorSegment × mergeFactor 逐层算"允许保留的段数"；如果段数或删除数超标，生成候选（最多 mergeFactor 段、总大小不超 maxMergedSegment），跳过"合并结果没比最大段大 1.5 倍"的候选，最后按 skew × size^0.05 × nonDelRatio^2 打分选最低；循环可产出多个 merge。

### 7.4 追问："ConcurrentMergeScheduler 怎么防止 merge 拖垮写入"

> 并发 merge 线程默认是 max(1, min(4, CPU/2))，创建上限 +5；autoIOThrottle 按写入速率估算 IO 限额；当待处理 merge 达到 maxMergeCount 时 maybeStall() 会让写入线程每 250ms 停一下（反压），防止无限产生小段。

### 7.5 追问："ES 的 time-based 索引为什么不用 TieredMergePolicy"

> 时间序列数据按时间写入；LogByteSizeMergePolicy 只合并相邻段，能让合并后的段保持时间区间不重叠，范围查询可以整个段跳过；index.merge.policy.type 默认 UNSET 时 ES 对 time-based 索引用它，merge_factor=32、max_merged_segment=100GB。普通索引用 TieredMergePolicy。

### 7.6 追问："_forcemerge 能解决什么、什么时候不该用"

> 它能合并到指定段数或按删除占比回收删除；适合只读/冷索引、ILM 归档策略、大量删除后回收空间。但对活跃写入索引会立刻产生新段、对磁盘/查询造成长时间压力，且合并到 1 段需要约 2 倍磁盘空间；不要在高峰期对热索引做。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 不可变 | 写完后不改；删除 = liveDocs 位图 + delCount；更新 = 删 + 写 |
| 段信息 | SegmentCommitInfo：delCount / softDelCount / delGen / docValuesGen / sizeInBytes |
| 读取 | SegmentReader.getLiveDocs()；numDocs = maxDoc - delCount |
| 触发 | flush / commit / getReader / merge 完成 / close / forceMerge |
| Tiered 默认 | 10 / 5GB / 2MB / 10 tiers / 20% deletes；mergeFactor=min(10,10) |
| 选段 | allowedSegCount 分层；1.5 倍规则；score = skew × size^0.05 × nonDelRatio² |
| 调度 | CMS：maxThreadCount=max(1,min(4,CPU/2))，maxMergeCount=+5，stall 反压，auto throttle |
| ES | 同样默认 + time-based 用 LogByteSize（merge_factor 32、max 100GB）；_forcemerge → IndexShard.forceMerge |
| 强合并 | 只给只读/冷索引；max_num_segments 与 only_expunge_deletes 互斥；需 ~2 倍磁盘 |

下一篇：**E5 · 写入流程：refresh、flush 与 translog**——NRT 到底"近"在哪、写入拒绝怎么来的。

---

*本文源码引用自 Elasticsearch 8.15.0（tag v8.15.0）与 Lucene 9.11.1（tag releases/lucene/9.11.1）的 `SegmentCommitInfo.java`、SegmentReader.java、SegmentInfos.java、SegmentMerger.java、IndexWriter.java、IndexWriterConfig.java、MergePolicy.java、MergeTrigger.java、TieredMergePolicy.java、ConcurrentMergeScheduler.java、MergePolicyConfig.java、MergeSchedulerConfig.java、IndexShard.java、TransportForceMergeAction.java、ForceMergeRequest.java。函数名以该版本为准。*
