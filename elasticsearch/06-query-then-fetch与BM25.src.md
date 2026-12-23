# Elasticsearch 源码深挖 ⑥/10 · query-then-fetch：两阶段查询与 BM25 打分

**ES 的搜索是两段式：query 阶段每个分片只返回 top N 的 docID + score（以及聚合结果），协调节点归并出全局 top N；fetch 阶段再按 docID 去取 `_source`、stored fields、`docvalue_fields`。打分默认 BM25：idf 看词项有多稀有，tf 饱和 + 文档长度归一，k1=1.2、b=0.75；分片上的 df 是本地统计，要全局统计就换 `DFS_QUERY_THEN_FETCH`。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第六篇（核心篇）。E1–E3 讲了倒排、词典、postings 与 doc values；E4–E5 讲了段与写入；这一篇讲**搜索**：一次 `_search` 怎么在分片间"先比分数、再取内容"，以及 `_score` 到底怎么算。
>
> **源码版本**：Elasticsearch **8.15.0**（tag `v8.15.0`，commit `1a77947f34deddb41af25e6f0ddb8e830159c179`）+ Lucene **9.11.1**（tag `releases/lucene/9.11.1`，commit `0c087dfdd10e0f6f3f6faecc6af4415e671a9e69`）。涉及 `search/query/QueryPhase.java`、`search/fetch/FetchPhase.java`、`search/fetch/subphase/FetchSourcePhase.java`、`search/SearchService.java`、`action/search/AbstractSearchAsyncAction.java`、`action/search/SearchPhaseController.java`、`search/query/QuerySearchResult.java`、`search/fetch/FetchSearchResult.java`、`lucene/search/IndexSearcher.java`、`TopScoreDocCollector.java`、`BulkScorer.java`、`similarities/BM25Similarity.java`、`LeafSimScorer.java` 等。
>
> **注意**：ES 的 `QueryPhase` / `FetchPhase` 是分片内执行器；集群级编排在 `AbstractSearchAsyncAction`（各 `SearchQueryThenFetchAsyncAction` 子类）与 `SearchPhaseController`。

---

## 一、先说人话：query 比分数，fetch 取内容

| 阶段 | 谁做 | 输入 | 输出 | 是否取 `_source` |
|---|---|---|---|---|
| **query** | 每个分片 | query + from + size + sort | 本地 top N 的 `ScoreDoc`（docID、score、shardIndex）+ 聚合 | ❌ |
| **reduce** | 协调节点 | 各分片的 top N | 全局 top N、总命中数、聚合结果、每个分片要 fetch 的 docID | ❌ |
| **fetch** | 有命中 docID 的分片 | docID 列表 + 上下文 | `SearchHit`（`_id`、`_source`、`fields`、`sort`、highlight...） | ✅ |
| **最终归并** | 协调节点 | 各分片的 `SearchHit` | 按全局顺序拼好的 `hits` | — |

**分片内一次 query 的路径**：

```
QueryPhase.addCollectorsAndSearch
  → searcher.search(query, collectorManager)
    → rewrite(query)
    → createWeight(query, scoreMode)
    → 每个 leaf：weight.bulkScorer(ctx).score(leafCollector, liveDocs)
      → TopScoreDocCollector 收集 Top N
  → QuerySearchResult.topDocs
```

**分片内一次 fetch 的路径**：

```
FetchPhase.execute(context, docIdsToLoad)
  → StoredFieldsSpec（要哪些 stored fields）
  → FetchPhaseDocsIterator 按段遍历 docID
    → prepareHitContext：读 _source / stored fields / id
    → FetchSubPhaseProcessor：FetchSourcePhase、DocValues、ScriptFields、Highlight...
  → SearchHits → FetchSearchResult
```

---

## 二、背景：为什么分两段

- **网络/磁盘成本**：如果 query 阶段每个分片都把命中文档的 `_source` 发回协调节点，命中多时协调节点和网络会被撑爆；实际只需要全局 top `from+size` 条
- **打分只需要 docID + score**：Lucene 的 `TopDocs` 里是 `ScoreDoc(doc, score, shardIndex)`，足够排序/归并；内容等归并后再取
- **协调节点能裁剪**：`SearchPhaseController` 归并后知道每个分片哪几个 docID 入围（`fillDocIdsToLoad`），只向这些分片发 fetch；没入围的分片可以释放 search context（`releaseIrrelevantSearchContext`）
- **分片并行**：query 阶段发往所有分片并行；fetch 阶段只发往有 docID 的分片，可并行
- **单分片优化**：`SearchService.executeQueryPhase` 在 `request.numberOfShards() == 1` 且无 rank 需求时，直接把 query 和 fetch 在分片内一次做完（`executeFetchPhase` 紧接），省一轮网络
- **代价**：两轮网络、分片上下文（search context）要保活、fetch 阶段无法提前终止（但 fetch 的 doc 数量已经被 `from+size` 限制）

---

## 三、核心数据结构与入口

![query-then-fetch：两阶段查询与 BM25 打分](06-query-then-fetch与BM25-figs/fig1-query-fetch.png)

### 3.1 阶段编排：SearchPhase 与 SearchPhaseController

```java
// server/src/main/java/org/elasticsearch/action/search/SearchPhase.java（节选）
public abstract class SearchPhase implements SearchPhaseContext {
    protected final String name;
    public SearchPhase(String name) { this.name = Objects.requireNonNull(name); }
    public String getName() { return name; }
    public void start() {
        try { run(); } catch (IOException e) { throw new UncheckedIOException(e); }
    }
    public abstract void run() throws IOException;
    ...
}
```

```java
// server/src/main/java/org/elasticsearch/action/search/AbstractSearchAsyncAction.java（executeNextPhase 节选）
    public final void executeNextPhase(SearchPhase currentPhase, SearchPhase nextPhase) {
        ShardOperationFailedException[] shardSearchFailures = buildShardFailures();
        ...
            Boolean allowPartialResults = request.allowPartialSearchResults();
            if (allowPartialResults == false && successfulOps.get() != getNumShards()) {
                ...
            }
            ...
            executePhase(nextPhase);
        }
    }
```

- `AbstractSearchAsyncAction` 是所有异步搜索的基类：把分片请求发出去、收集 `SearchPhaseResult`、处理失败重试、根据 `allow_partial_search_results` 决定部分分片失败时是否返回部分结果
- 两个核心子类是 **query 阶段**与**fetch 阶段**的 action；query 完成后 `executeNextPhase` 进入 fetch
- `SearchPhaseController` 负责**协调节点归并**：合并各分片 top docs、reduce 聚合、计算 `from/size` 截断，并确定 fetch 的 docID

### 3.2 QuerySearchResult 与 FetchSearchResult

```java
// server/src/main/java/org/elasticsearch/search/query/QuerySearchResult.java（节选）
    private TopDocsAndMaxScore topDocsAndMaxScore;
    private TotalHits totalHits;
    private float maxScore = Float.NaN;
    ...
    public TopDocsAndMaxScore consumeTopDocs() {
        TopDocsAndMaxScore topDocsAndMaxScore = this.topDocsAndMaxScore;
        if (topDocsAndMaxScore == null) throw new IllegalStateException("topDocs already consumed");
        this.topDocsAndMaxScore = null;
        return topDocsAndMaxScore;
    }
    public void topDocs(TopDocsAndMaxScore topDocs, DocValueFormat[] sortValueFormats) {
        setTopDocs(topDocs);
        ...
        this.sortValueFormats = sortValueFormats;
    }
```

```java
// server/src/main/java/org/elasticsearch/search/fetch/FetchSearchResult.java（节选）
public final class FetchSearchResult extends SearchPhaseResult {
    private SearchHits hits;
    ...
    public void shardResult(SearchHits hits, ProfileResult profileResult) {
        ...
        this.hits = hits;
        hits.mustIncRef();
        ...
    }
    public SearchHits hits() { ... return hits; }
    public FetchSearchResult initCounter() { counter = 0; return this; }
}
```

- **QuerySearchResult**：分片的本地 top docs（`TopDocsAndMaxScore`）+ 总命中数 + max score + 聚合 + 建议/分析器结果
- **FetchSearchResult**：分片的 `SearchHits`（每条的 `_id`、`_source`、`fields`、`sort`、`matched_queries` 等）+ profile
- 两者都继承 `SearchPhaseResult`，在协调节点按 `shardIndex` 存在 `AtomicArray` 里

### 3.3 Lucene 查询执行：IndexSearcher、Weight、BulkScorer

```java
// lucene/core/src/java/org/apache/lucene/search/IndexSearcher.java（search 节选）
  public <C extends Collector, T> T search(Query query, CollectorManager<C, T> collectorManager)
      throws IOException {
    final C firstCollector = collectorManager.newCollector();
    query = rewrite(query, firstCollector.scoreMode().needsScores());
    final Weight weight = createWeight(query, firstCollector.scoreMode(), 1);
    return search(weight, collectorManager, firstCollector);
  }
```

```java
// IndexSearcher.java（按 leaf 搜索节选）
  protected void search(List<LeafReaderContext> leaves, Weight weight, Collector collector)
      throws IOException {
    collector.setWeight(weight);
    for (LeafReaderContext ctx : leaves) { // search each subreader
      final LeafCollector leafCollector;
      try {
        leafCollector = collector.getLeafCollector(ctx);
      } catch (CollectionTerminatedException e) {
        continue;
      }
      BulkScorer scorer = weight.bulkScorer(ctx);
      if (scorer != null) {
        ...
        try {
          scorer.score(leafCollector, ctx.reader().getLiveDocs());
        } catch (CollectionTerminatedException e) {
          ...
        }
      }
    }
  }
```

- **`rewrite`**：把 query 改写成更高效的形态（如 `BooleanQuery` 去掉空子句、term 查词的 `TermQuery`）
- **`createWeight(query, scoreMode, boost)`**：把 Query 变成可执行的 `Weight`（持有 `TermStatistics`/`CollectionStatistics` 等）
- **每个 leaf（segment）**：`Weight.bulkScorer(ctx)` 返回批量 scorer；**`scorer.score(leafCollector, liveDocs)`** 逐段推进 docID、打分并交给 `Collector`
- **`CollectorManager`**：Lucene 9.x 的并行搜索 API；`IndexSearcher` 把 leaf 切 slices 分给 taskExecutor，收集器最后 `reduce`（ES 用它做段级并发）

### 3.4 TopScoreDocCollector 与 ScoreDoc

```java
// lucene/core/src/java/org/apache/lucene/search/ScoreDoc.java（节选）
public class ScoreDoc implements Accountable {
  /** The score of this document for the query. */
  public float score;
  /** Hits within each index segment. */
  public int doc;
  /** Hits within each shard. */
  public int shardIndex = -1;
  ...
}
```

```java
// lucene/core/src/java/org/apache/lucene/search/TopScoreDocCollector.java（节选）
  protected void updateMinCompetitiveScore(Scorable scorer) throws IOException {
    if (hitsThresholdChecker.isThresholdReached()
        && pqTop != null
        && pqTop.score != Float.NEGATIVE_INFINITY) { // -Infinity is the score of sentinels
      // since we tie-break on doc id and collect in doc id order, we can require
      // the next float
      float localMinScore = Math.nextUp(pqTop.score);
      if (localMinScore > minCompetitiveScore) {
        scorer.setMinCompetitiveScore(localMinScore);
        totalHitsRelation = TotalHits.Relation.GREATER_THAN_OR_EQUAL_TO;
        minCompetitiveScore = localMinScore;
        ...
      }
    }
  }
```

- **`ScoreDoc`**：Lucene 单段内的 `doc`（段内 docID）+ `score`；协调节点归并时给它打上 `shardIndex`，从而知道"这条来自哪个分片、分片里的哪个 doc"
- **`FieldDoc`**（继承 `ScoreDoc`）：排序字段的值 `Object[] fields`，按字段排序时用
- **TopScoreDocCollector**：用堆维护 top N；`minCompetitiveScore` 让 scorer 可以跳过不可能进 top N 的文档（WAND / BlockMax WAND）
- **`TotalHits.Relation`**：`EQUAL_TO`（精确）或 `GREATER_THAN_OR_EQUAL_TO`（因为提前终止只数到阈值）；ES 的 `track_total_hits` 控制是否需要精确总数
- 超过 `hitsThreshold` 后设置 `minCompetitiveScore` 可大幅剪枝（`updateGlobalMinCompetitiveScore` 还合并跨 leaf 的竞争分数）

### 3.5 BM25Similarity：打分公式落在源码里

```java
// lucene/core/src/java/org/apache/lucene/search/similarities/BM25Similarity.java（默认值与 idf 节选）
  public BM25Similarity() {
    this(1.2f, 0.75f, true);   // k1 = 1.2, b = 0.75, discountOverlaps = true
  }
  ...
  /** Implemented as <code>log(1 + (docCount - docFreq + 0.5)/(docFreq + 0.5))</code>. */
  protected float idf(long docFreq, long docCount) {
    return (float) Math.log(1 + (docCount - docFreq + 0.5D) / (docFreq + 0.5D));
  }

  /** The default implementation computes the average as <code>sumTotalTermFreq / docCount</code> */
  protected float avgFieldLength(CollectionStatistics collectionStats) {
    return (float) (collectionStats.sumTotalTermFreq() / (double) collectionStats.docCount());
  }
```

```java
// BM25Similarity.java（scorer 与 BM25Scorer.score 节选）
    float[] cache = new float[256];
    for (int i = 0; i < cache.length; i++) {
      cache[i] = 1f / (k1 * ((1 - b) + b * LENGTH_TABLE[i] / avgdl));
    }
    return new BM25Scorer(boost, k1, b, idf, avgdl, cache);
  ...
    @Override
    public float score(float freq, long encodedNorm) {
      float normInverse = cache[((byte) encodedNorm) & 0xFF];
      return weight - weight / (1f + freq * normInverse);
    }
```

```java
// lucene/core/src/java/org/apache/lucene/search/LeafSimScorer.java（score 节选）
  public LeafSimScorer(SimScorer scorer, LeafReader reader, String field, boolean needsScores)
      throws IOException {
    this.scorer = Objects.requireNonNull(scorer);
    norms = needsScores ? reader.getNormValues(field) : null;
  }
  ...
  public float score(int doc, float freq) throws IOException {
    return scorer.score(freq, getNormValue(doc));
  }
```

**BM25 公式**（与源码逐项对应）：

```
score = boost × idf × tf
idf   = ln(1 + (N - n + 0.5) / (n + 0.5))
tf    = freq / (freq + k1 × (1 - b + b × dl / avgdl))
```

- `N = docCount`（字段有值的文档数），`n = docFreq`（包含该词的文档数）；`df` 越小 idf 越大
- `freq` 来自 postings（`PostingsEnum.freq()`，E1）；`dl` 来自 **norms**（`LeafSimScorer.getNormValue` 读 `Norms` doc values）；`avgdl = sumTotalTermFreq / docCount`
- **norms 编码**：Lucene 把文档长度压成 **1 字节**（`LENGTH_TABLE[256]` 近似值）；所以 `explain` 里 `dl` 在编码值 > 39 时标为 `approximate`；`norms: false` 的字段没有长度归一
- `score()` 用 `weight - weight/(1 + freq*normInverse)` 代替 `weight * (1 - 1/(1 + freq*normInverse))` 来保证 float 单调性并省一次运算
- **`k1`** 控制词频饱和速度（越大，高频词加分越多）；**`b`** 控制长度归一强度（0 = 不归一，1 = 完全归一）；`discountOverlaps=true` 会忽略同位置重叠 token（如 `synonym_graph`）的长度

### 3.6 ES 侧 QueryPhase / FetchPhase / FetchSourcePhase

```java
// server/src/main/java/org/elasticsearch/search/query/QueryPhase.java（executeQuery 节选）
    static void executeQuery(SearchContext searchContext) throws QueryPhaseExecutionException {
        ...
        AggregationPhase.preProcess(searchContext);
        addCollectorsAndSearch(searchContext);
        RescorePhase.execute(searchContext);
        SuggestPhase.execute(searchContext);
        ...
    }

    static void addCollectorsAndSearch(SearchContext searchContext) throws QueryPhaseExecutionException {
        final ContextIndexSearcher searcher = searchContext.searcher();
        final IndexReader reader = searcher.getIndexReader();
        QuerySearchResult queryResult = searchContext.queryResult();
        ...
        Query query = searchContext.rewrittenQuery();
        ...
        CollectorManager<Collector, QueryPhaseResult> collectorManager =
            QueryPhaseCollectorManager.createQueryPhaseCollectorManager(
                postFilterWeight,
                searchContext.aggregations() == null ? null : searchContext.aggregations().getAggsCollectorManager(),
                searchContext,
                hasFilterCollector
            );
        ...
        QueryPhaseResult queryPhaseResult = searcher.search(query, collectorManager);
        ...
        queryResult.topDocs(queryPhaseResult.topDocsAndMaxScore(), queryPhaseResult.sortValueFormats());
```

- **`addCollectorsAndSearch`** 把 ES 的 top hits、聚合、post-filter 合成一个 `CollectorManager`：**一次遍历同时算 top docs 和聚合**
- `RescorePhase`（二次打分）在 query 之后执行，只对 top 窗口重排
- `SuggestPhase` 处理 completion/phrase/term suggest
- profiling 结果写入 `queryResult`

```java
// server/src/main/java/org/elasticsearch/search/fetch/FetchPhase.java（execute/buildSearchHits 节选）
    public void execute(SearchContext context, int[] docIdsToLoad, RankDocShardInfo rankDocs) {
        ...
        if (docIdsToLoad == null || docIdsToLoad.length == 0) {
            context.fetchResult().shardResult(SearchHits.empty(context.queryResult().getTotalHits(), ...), null);
            return;
        }
        ...
        hits = buildSearchHits(context, docIdsToLoad, profiler, rankDocs);
        ...
    }

    private SearchHits buildSearchHits(SearchContext context, int[] docIdsToLoad, Profiler profiler, RankDocShardInfo rankDocs) {
        FetchContext fetchContext = new FetchContext(context);
        SourceLoader sourceLoader = context.newSourceLoader();
        ...
        List<FetchSubPhaseProcessor> processors = getProcessors(context.shardTarget(), fetchContext, profiler);
        StoredFieldsSpec storedFieldsSpec = StoredFieldsSpec.build(processors, FetchSubPhaseProcessor::storedFieldsSpec);
        storedFieldsSpec = storedFieldsSpec.merge(new StoredFieldsSpec(false, false, sourceLoader.requiredStoredFields()));
        ...
        StoredFieldLoader storedFieldLoader = profiler.storedFields(StoredFieldLoader.fromSpec(storedFieldsSpec));
        IdLoader idLoader = context.newIdLoader();
        ...
        SearchHit[] hits = docsIterator.iterate(context.shardTarget(), context.searcher().getIndexReader(), docIdsToLoad);
        ...
        return new SearchHits(hits, totalHits, context.getMaxScore());
    }
```

```java
// server/src/main/java/org/elasticsearch/search/fetch/subphase/FetchSourcePhase.java（process 节选）
        return new FetchSubPhaseProcessor() {
            ...
            @Override
            public StoredFieldsSpec storedFieldsSpec() {
                return StoredFieldsSpec.NEEDS_SOURCE;
            }
            @Override
            public void process(HitContext hitContext) {
                ...
                hitExecute(fetchSourceContext, hitContext);
            }
            private void hitExecute(FetchSourceContext fetchSourceContext, HitContext hitContext) {
                ...
                Source source = hitContext.source();
                if (nestedHit == false && fetchSourceContext.hasFilter() == false) {
                    hitContext.hit().sourceRef(source.internalSourceRef());
                    fastPath++;
                    return;
                }
                ...
                source = source.filter(sourceFilter);
                hitContext.hit().sourceRef(source.internalSourceRef());
            }
        };
```

- **FetchPhase** 是"装配 `SearchHit`"：`StoredFieldsSpec` 先汇总所有子阶段需要的 stored fields（`_source`、id、nested、highlight 等），统一用 `StoredFieldLoader` 批量读取
- **FetchSourcePhase** 负责 `_source`：无过滤走 fast path，直接引用 source；有 `_source.includes/excludes` 才做过滤；嵌套文档（nested）按 nested identity 截取
- 其他子阶段：`DocValueFieldsPhase`（E3）、`ScriptFieldsPhase`、`HighlightPhase`、`InnerHitsPhase`、`TermVectorsPhase` 等
- **`SearchHit`** 包含 `_id`、`_score`、`_source`、`fields`、`sort`、`matched_queries`、`shard`；`SearchHits` 包含 `hits[]`、`totalHits`、`maxScore`

### 3.7 协调节点归并：SearchPhaseController

```java
// server/src/main/java/org/elasticsearch/action/search/SearchPhaseController.java（merge 节选）
    public static SearchResponseSections merge(
        boolean ignoreFrom,
        ReducedQueryPhase reducedQueryPhase,
        AtomicArray<? extends SearchPhaseResult> fetchResultsArray
    ) {
        ...
        ScoreDoc[] sortedDocs = reducedQueryPhase.sortedTopDocs.scoreDocs;
        var fetchResults = fetchResultsArray.asList();
        final SearchHits hits = getHits(reducedQueryPhase, ignoreFrom, fetchResultsArray);
        ...
        return reducedQueryPhase.buildResponse(hits, fetchResults);
    }
```

```java
// SearchPhaseController.java（fillDocIdsToLoad 节选）
    public static List<Integer>[] fillDocIdsToLoad(int numShards, ScoreDoc[] shardDocs) {
        List<Integer>[] docIdsToLoad = (List<Integer>[]) new ArrayList<?>[numShards];
        for (ScoreDoc shardDoc : shardDocs) {
            List<Integer> shardDocIdsToLoad = docIdsToLoad[shardDoc.shardIndex];
            if (shardDocIdsToLoad == null) {
                shardDocIdsToLoad = docIdsToLoad[shardDoc.shardIndex] = new ArrayList<>();
            }
            shardDocIdsToLoad.add(shardDoc.doc);
        }
        return docIdsToLoad;
    }
```

- **`reducedQueryPhase`**：合并各分片 `TopDocs`（`TopDocs.merge`，对 score 排序或按 `FieldDoc` 字段排序）、归约聚合（`reduceAggs`）、suggest、profile；产出 `ReducedQueryPhase`（`sortedTopDocs`、`totalHits`、`maxScore`、`from`、`size`）
- **`fillDocIdsToLoad`**：把全局 top N 的 `ScoreDoc` 按 `shardIndex` 分组，每组只保留入围的 `doc`（分片内 docID）——这就是 fetch 请求的 docID 列表
- **`merge`/`getHits`**：fetch 回来后，按 `sortedDocs` 的顺序从每个 `FetchSearchResult.hits()[counter++]` 取出 `SearchHit`，补上 `shard`、`sort`、`score`，形成最终命中数组

### 3.8 排序优化与 search_after

```java
// server/src/main/java/org/elasticsearch/search/query/QueryPhase.java（scroll 早停节选）
                } else {
                    final ScoreDoc after = scrollContext.lastEmittedDoc;
                    if (canEarlyTerminate(reader, searchContext.sort())) {
                        // since the search sort is a prefix of the index sort, we can directly
                        // skip to the desired doc
                        ...
                    }
                }
```

- 当**请求排序是索引排序（`index.sort.*`）的前缀**时，`canEarlyTerminate` 为真：可以用 `search_after` 直接定位到上一页最后一条，跳过已看过的段/文档，而不必每页重新算 top N
- 普通 `from/size` 仍需每个分片取 `from+size` 条再由协调节点截断（E10 深分页问题）
- **排序字段**：按 `_score` 排序默认按分数降序（ties 按 shardIndex/doc）；按字段排序返回 `FieldDoc`，需要 `_doc`/doc values；`sort` 可同时带 `_score` 做次级排序

---

## 四、关键流程

### 4.1 一条 `_search` 的完整时序

```
客户端 → 协调节点（TransportSearchAction → 具体 SearchQueryThenFetchAsyncAction）
  ① 解析请求、确定索引/分片/路由（可按 _routing / prefer_local）
  ② QUERY 阶段：向每个分片发 ShardSearchRequest（query、from、size、sort、aggs）
       分片 SearchService.executeQueryPhase → QueryPhase.execute
         → addCollectorsAndSearch → IndexSearcher.search → TopScoreDocCollector
       返回 QuerySearchResult（本地 top N、totalHits、maxScore、aggs）
  ③ 协调节点 SearchPhaseController.reducedQueryPhase
       合并 TopDocs（TopDocs.merge）→ 全局 top from+size
       reduce aggregations
       fillDocIdsToLoad → 每个分片要 fetch 的 docID
  ④ FETCH 阶段：向命中分片发 ShardFetchRequest（contextId + docIDs）
       分片 SearchService.executeFetchPhase → FetchPhase.execute
         → buildSearchHits（_source / stored fields / docvalue_fields / scripts / highlight）
       返回 FetchSearchResult（SearchHits）
  ⑤ 协调节点 SearchPhaseController.merge → getHits 按全局顺序拼好
  ⑥ 返回 SearchResponse（hits、total、max_score、took、shards、aggregations）
```

### 4.2 query 阶段在分片内做什么

1. `createContext`：解析 `SearchSourceBuilder`（query/aggs/sort/from/size），拿到 `IndexReader`/`ContextIndexSearcher`（`SearchService.createContext`）
2. `QueryPhase.execute`：
   - `AggregationPhase.preProcess`：把聚合加入 `CollectorManager`
   - `addCollectorsAndSearch`：`rewrittenQuery` + top docs collector + aggs collector → `searcher.search(query, collectorManager)`
   - **一次遍历**同时收集 top hits 和聚合桶（避免扫描两遍）
   - `RescorePhase`、`SuggestPhase`
3. 返回 `QuerySearchResult`（含 `TopDocsAndMaxScore`，本地 `shardIndex` 由 ES 填）

### 4.3 协调节点怎么合并 top docs

- 各分片返回 `TopDocs`（`ScoreDoc[]`，每个 `ScoreDoc` 的 `shardIndex` 指向 shard 请求索引）
- `SearchPhaseController.sortDocs` → `mergeTopDocs`：
  - 按 `_score`：`TopDocs.merge(from, size, shardTopDocs)` 多路归并
  - 按字段：`TopDocs.merge(sort, from, size, shardTopDocs)`，比较 `FieldDoc.fields`
  - 如果只有单分片且 `from=0`：直接返回该分片 top docs（不重复归并）
- `TopDocsStats` 汇总 `totalHits`（精确或 `GREATER_THAN_OR_EQUAL_TO`）、`maxScore`、是否超时/提前终止
- `reducedQueryPhase` 同时 `reduceAggs`、合并 suggest、profile

### 4.4 fetch 阶段在分片内做什么

1. 协调节点发 `ShardFetchRequest`，带 `contextId`（分片的 `SearchContext` 标识）、该分片要 fetch 的 `docIDs`（以及 rank docs 等）；
2. 分片 `SearchService.executeFetchPhase(ShardFetchRequest, ...)`：根据 contextId 找回 `SearchContext`，执行 `FetchPhase.execute`
3. `FetchPhase.buildSearchHits`：
   - `getProcessors` 收集所有 fetch 子阶段；`StoredFieldsSpec.build` 合并所需 stored fields
   - `StoredFieldLoader` 按段加载；`FetchPhaseDocsIterator` 遍历 `docIDs`
   - `prepareHitContext` 拿 `_id`、`_source`（`SourceLoader`）
   - 依次 `processor.process(hitContext)`：`_source` 过滤、`docvalue_fields`、`script_fields`、highlights、nested、inner_hits 等
4. 返回 `FetchSearchResult.hits`（每条 `SearchHit` 含 `_id`、`_source` 等）

### 4.5 协调节点最终拼装

- `SearchPhaseController.getHits`：遍历全局 `sortedDocs`，用 `shardDoc.shardIndex` 找到该分片的 `FetchSearchResult`，按 `counter` 顺序取 `SearchHit`
- 补 `shard`、`score`、`sort`（`FieldDoc.fields` → `sortValues`）、`matched_queries`
- 应用 `from/size` 截断（`numSearchHits = min(fetchHits - from, size)`；深层分页时 fetchHits 可能大于 size）
- 返回 `SearchHits`；`SearchPhaseController.merge` 再拼 suggest/aggregations/profile

### 4.6 分片内 idf vs 全局 idf：DFS_QUERY_THEN_FETCH

- 默认 `search_type=query_then_fetch`：每个分片用自己的 `docFreq` / `docCount` 算 BM25 的 idf，协调节点只合并分数；**分片统计不同，同一文档在不同分片的分数基础不同**
- `dfs_query_then_fetch`：先发一轮 **DFS 阶段**收集各分片的 term/collection 统计，汇总成全局 `df`/`docCount` 再发给分片打分（`QuerySearchResult.aggregatedDfs` / `searcher.setAggregatedDfs`）
- **代价**：多一轮网络往返；数据量小、分片多、同一词在各分片分布极不均时，DFS 能修正 "本地 idf 偏差" 导致的排序不一致；默认省这一轮
- 相关：`QueryPhase` 里 `searchContext.searcher().setAggregatedDfs(readerContext.getAggregatedDfs(...))` 把协调节点的 DFS 结果带进查询（在 fetch/scroll 复用 context 时）

### 4.7 相关性 `_score` 怎么调

- **BM25 参数**：`index.similarity` / `similarity.default`（ES 默认 BM25）；Lucene 默认 `k1=1.2`、`b=0.75`；可在 mapping `similarity` 自定义，或 `index.similarity.default.type` 配参数（`k1`, `b`）
- **字段 boost**：查询时 `field^2`、`boost` 参数乘到 `weight`；mapping 默认 boost 是 1
- **`norms`**：`norms: false` → 不存长度，`LeafSimScorer.norms=null`，`getNormValue` 返回 1；适合不需要 TF 长度归一、只想过滤的字段
- **explain**：`"explain": true` 可看 `idf`、`tf`、`dl`、`avgdl`、`boost` 各项（`BM25Scorer.explain`）
- **排序不依赖分数**：按字段排序时 `_score` 可为 null；`track_scores` 可强制算分数

### 4.8 为什么 fetch 阶段 `docIDs` 不会太大

- Fetch 阶段每个分片加载的文档数 ≤ `from+size`（分散在各分片），通常远小于 query 阶段扫描的文档数
- 但 `from` 很大（深分页）时，每个分片取 `from+size` 再归并，fetch 的入围 docIDs 仍只是全局 `from+size` 中的一部分（按分片分），不过 query 阶段的 top N 堆更大 → E10 讲 `search_after`/`scroll`/PIT

---

## 五、设计取舍

### 5.1 两阶段 vs 一次返回所有内容

- 两阶段：query 只传 docID+score，网络量小；协调节点归并后再按需 fetch；代价是多一轮往返与 search context 保活（PIT/scroll）
- 一次返回：省往返，但每个分片要把 `from+size`（甚至全部命中）的 `_source` 都发回来，协调节点内存/网络爆炸
- **ES 的选择**：先比分数、后取内容；单分片且无 rank 场景合并两阶段省往返

### 5.2 分片本地 idf vs DFS 全局 idf

- 本地 idf：无额外往返，但各分片文档分布不均时，同一 term 的 idf 不同 → 分数不可直接比较，排序可能和应用预期不符
- DFS：多一轮收集 term stats，分数更符合全局语料；代价是额外一次路由/网络与统计合并
- 实践：默认 query_then_fetch；数据量大、分片间分布均匀时差异很小；小索引多分片、词分布极偏时用 DFS 或减少分片

### 5.3 BM25 的取舍

- `k1` 大：词频高的文档优势更大，长文档也更容易靠重复词胜出；小：更快饱和，更看"是否出现"
- `b` 大：长度惩罚强，短文档占优；0：完全不看长度（字段长度差异大可关）
- 默认 `k1=1.2, b=0.75` 是经验折中；`norms: false` 可省存储但放弃长度归一；`explain` 用来验证参数效果

### 5.4 什么放在 query 阶段，什么放在 fetch 阶段

- **query**：决定"哪些文档、什么分数、什么顺序"的都在这里——filter、query、aggs、sort、rescore
- **fetch**：只影响"返回的内容长什么样"——`_source` 过滤、`fields`/`docvalue_fields`、scripts、highlight、inner_hits
- 注意：`script_fields`/`docvalue_fields` 在 fetch 阶段执行（不要把它们当过滤条件）；可以在 query 阶段用聚合提前算，或 mapping 用 `runtime` 字段在 query 时算

### 5.5 排序优化与深分页

- 当索引排序与请求排序对齐时，`search_after`/`canEarlyTerminate` 能跳过数据，避免每页重算；但需要 mapping 里配置 `index.sort.field`
- `from/size` 越大，每个分片的 top N 堆越大 → 协调节点归并 O(分片数 × N)；E10 细讲 `search_after`/PIT/scroll

---

## 六、生产视角

### 6.1 排查查询

```json
GET /my_index/_search
{
  "profile": true,
  "explain": true,
  "track_total_hits": false,
  "query": { "match": { "title": "倒排索引" } },
  "aggs": { "by_tag": { "terms": { "field": "tag" } } },
  "sort": [ "_score" ]
}
```

- `profile`：看 query/collector/rewrite/fetch 各阶段耗时；`advance`/`score`/`next_doc` 计数暴露扫描量
- `explain`：看 BM25 的 idf/tf/dl/avgdl/boost；`"explain": {"query": ...}` 可单独查
- `_search?preference=_shards:0` / `_routing` 可减少无关分片；`search_type=dfs_query_then_fetch` 仅在需要全局 idf 时用
- **慢查询来源**：query 太宽（`match_all` + 大聚合）、`script` 查询、wildcard 前导通配、深分页、fetch 太重（大 `_source`、大量 highlight、inner_hits）
- `terminate_after` 限制每分片最多数多少文档（只适合有足够结果的场景）；`track_total_hits: false` 省统计

### 6.2 调打分和返回内容

- 不需要算分（纯过滤）：`filter` 上下文（`constant_score`/bool filter），跳过打分；`_score` 可无
- 只需要计数：`size: 0` + `track_total_hits` 精确/关闭；`value_count` 聚合不取 `_source`
- 返回字段：优先 `_source.includes` 或 `docvalue_fields`（E3），避免整份大 `_source` 进入 fetch
- `sort` 用 doc values 字段（`keyword`/numeric）；`_doc` 顺序做 scroll/导出最省

### 6.3 参数与默认值

| 项 | 默认 | 作用 |
|---|---|---|
| `search_type` | `query_then_fetch` | 两阶段；`dfs_query_then_fetch` 先收集全局 term 统计 |
| BM25 `k1` / `b` | 1.2 / 0.75 | 词频饱和 / 长度归一 |
| `track_total_hits` | 10000 | 超过阈值返回 `GREATER_THAN_OR_EQUAL_TO`（关系）；`true` 精确 |
| `from + size` | 默认 `0 + 10` | 单分片需返回 top `from+size`；上限由 `index.max_result_window`（默认 10000）限制 |
| `explain` | false | 计算 `Explanation`（成本高，仅调试） |
| `norms` | true（text 默认） | 关闭则无长度归一 |
| `_source` | 开启 | `_source.includes/excludes` 过滤；禁用 `_source` 的字段要换 stored fields/docvalue_fields |

### 6.4 常见坑

| 坑 | 说明 |
|---|---|
| 深分页 `from=99999` | 每分片取 100000 条再归并，协调节点/内存/网络爆炸；用 `search_after` + sort/PIT（E10） |
| 分片数过多、数据量小 | 本地 idf 偏差 + 每次 query 的固定开销；`dfs_query_then_fetch` 可修分数但不修开销 |
| 用 `script_fields` 过滤 | 它在 fetch 阶段执行，不能减少命中文档；过滤用 query/script query |
| `explain: true` 上生产 | 每条命中构造 Explanation，开销大；只对单条调试 |
| 排序字段没 doc values / 没索引 | 排序失败或需要 fielddata；`keyword` 排序/聚合最稳 |
| `_source` 很大 + 大 `size` | fetch 网络/内存重；用 filtered `_source`、`docvalue_fields` 或只返回必要字段 |
| 以为 DFS 是默认 | 默认 `query_then_fetch`，分片 idf 是本地统计；需要全局才显式 `search_type=dfs_query_then_fetch` |
| `size` 只影响返回不减少扫描 | query 阶段仍要扫所有匹配文档到 top N 收集；过滤条件/索引设计才是根本（E6/E10） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ES 一次搜索的过程"

**及格**：
> 协调节点把查询发给每个分片，分片查倒排索引返回 top 文档，协调节点汇总排序后再去分片拿 `_source` 返回给用户。

**良好**：
> 1. **query 阶段**：分片 `QueryPhase` 用 `IndexSearcher` 执行 query，`TopScoreDocCollector` 收集本地 top N（`ScoreDoc`：doc、score），同时聚合；返回 `QuerySearchResult`
> 2. **协调归并**：`SearchPhaseController.reducedQueryPhase` 用 `TopDocs.merge` 汇总各分片 top docs，算全局 top `from+size`、total hits、max score、reduce 聚合
> 3. **fetch 阶段**：`fillDocIdsToLoad` 算出每个分片的 docID 列表；分片 `FetchPhase` 读 `_source`/stored fields/`docvalue_fields`/highlight，返回 `FetchSearchResult`（`SearchHit[]`）
> 4. **最终归并**：`SearchPhaseController.getHits` 按全局顺序拼好命中；单分片且无 rank 时 query+fetch 合并做
> 5. **打分**：BM25，`idf=ln(1+(N-n+0.5)/(n+0.5))`，`tf=freq/(freq+k1*(1-b+b*dl/avgdl))`，默认 `k1=1.2, b=0.75`；`dl` 来自 norms 编码

**优秀**：
> 补充源码：
> - `QueryPhase.executeQuery` → `AggregationPhase.preProcess` → `addCollectorsAndSearch` → `searcher.search(query, collectorManager)`；`QueryPhaseCollectorManager.createQueryPhaseCollectorManager` 把 top hits + aggs collector 合在一起
> - Lucene `IndexSearcher.search(Query, CollectorManager)`：`rewrite(query, needsScores)` → `createWeight` → per leaf `weight.bulkScorer(ctx)` → `scorer.score(leafCollector, liveDocs)`；`CollectorManager.reduce`
> - `TopScoreDocCollector.updateMinCompetitiveScore`：阈值达到后 `scorer.setMinCompetitiveScore(nextUp(pqTop.score))`，WAND 剪枝；`updateGlobalMinCompetitiveScore` 跨 leaf 同步
> - `ScoreDoc`（doc/score/shardIndex）；`FieldDoc.fields`；`QuerySearchResult.topDocs(TopDocsAndMaxScore, sortValueFormats)`/`consumeTopDocs`
> - `SearchPhaseController.reducedQueryPhase`：`sortDocs`/`mergeTopDocs`（`TopDocs.merge`）、`reduceAggs`、`fillDocIdsToLoad`；`merge`/`getHits` 拼 `SearchHit`、`sortValues`、`shard`
> - `SearchService.executeQueryPhase`：`request.numberOfShards()==1` 时 `context.addFetchResult()` + `executeFetchPhase`（省一轮）
> - `FetchPhase.execute` → `buildSearchHits`：`FetchSubPhaseProcessor` 合并 `StoredFieldsSpec`、`StoredFieldLoader`、`FetchPhaseDocsIterator`、`prepareHitContext`；`FetchSourcePhase.process` 的 fast path / `source.filter` / nested 截取
> - BM25：`BM25Similarity()` = `this(1.2f, 0.75f, true)`；`idf(docFreq, docCount)`；`avgFieldLength = sumTotalTermFreq/docCount`；`LeafSimScorer` 从 `reader.getNormValues(field)` 读 `Norms`（1 字节 LENGTH_TABLE）；`BM25Scorer.score = weight - weight/(1 + freq*normInverse)`
> - `SearchType`：默认 `QUERY_THEN_FETCH`；`DFS_QUERY_THEN_FETCH` 先收集 `TermStatistics`/`CollectionStatistics`（`aggregatedDfs`）
> - 排序早停：`canEarlyTerminate(reader, sort)`（索引排序前缀）；`SearchPhaseController.sortDocs` 单分片/无 from 快速返回

### 7.2 追问："为什么分两阶段？fetch 阶段为什么还需要一次网络往返"

> query 阶段每个分片只回 `ScoreDoc`（docID+score，很小），协调节点归并出全局 top N；如果 query 就把 `_source` 发回来，命中多时网络/内存开销大。协调节点归并后才知道每个分片哪些 doc 入围，于是 fetch 只向这些分片要这些 doc 的内容（`ShardFetchRequest` 带 contextId + docIDs）。fetch 阶段同样并行；分片多/命中分散时仍是一轮 fan-out。

### 7.3 追问："BM25 怎么算？k1 和 b 是什么"

> `score = boost * idf * tf`；`idf = ln(1 + (N - n + 0.5)/(n + 0.5))`；`tf = freq / (freq + k1 * (1 - b + b * dl / avgdl))`。`k1` 控制词频饱和（默认 1.2，越大高频词越占优）；`b` 控制文档长度归一（默认 0.75，0 不归一，1 完全归一）；`dl` 来自 norms（1 字节近似），`avgdl = sumTotalTermFreq / docCount`。`norms: false` 时 `dl` 视为 1。

### 7.4 追问："默认的 `_score` 在不同分片里可比吗？DFS 是什么"

> 默认 `query_then_fetch` 时每个分片用**本地** `docFreq`/`docCount` 算 idf，分片间分布不均会让同一文档在不同分片的分数基础不同；协调节点直接合并这些分数。`dfs_query_then_fetch` 先做一轮 DFS 收集各分片 term/collection 统计并汇总（`aggregatedDfs`），分片用全局统计算分，分数更一致；代价是多一轮网络，默认不开。

### 7.5 追问："ES 的 search 怎么做分布式 top N 归并？"

> 每个分片返回本地 top `from+size`（`ScoreDoc[]` + `FieldDoc.fields`）。协调节点 `SearchPhaseController.reducedQueryPhase` 用 `TopDocs.merge`（按 score 或 sort 字段）归并出全局 top `from+size`，`TopDocsStats` 汇总 totalHits/maxScore；`fillDocIdsToLoad` 按 shardIndex 拆出 fetch 的 docID；fetch 回来 `getHits` 依全局顺序用每个分片的 counter 装配 `SearchHit`。单分片且 `from=0` 可直接用分片 top docs。

### 7.6 追问："查询为什么还是慢，怎么定位"

> 先 `profile` 看 query/rewrite/collector 和 fetch 耗时；`explain` 看分数是否合理；确认是否深分页（每分片 top N 大）、query 太宽（`match_all`/前导通配/script）、聚合太重、`_source`/highlight 太重；查看分片数是否过多（固定开销 + 本地 idf 偏差）；检查 `sort` 字段有没有 doc values、是否走 `filter` 上下文免打分；需要精确总数时 `track_total_hits` 的成本。对应措施：过滤前置、缩小查询/聚合、`search_after`/PIT、增大/合并分片（重索引）、`_source` 过滤、`fields`/`docvalue_fields`。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 两阶段 | query：各分片 top N（`ScoreDoc` doc/score）+ aggs；reduce：`SearchPhaseController`；fetch：按 docID 取内容；merge：拼 `SearchHit` |
| query 执行 | `QueryPhase.addCollectorsAndSearch` → `searcher.search(query, collectorManager)` → `rewrite`/`createWeight` → leaf `bulkScorer.score` → `TopScoreDocCollector` |
| reduce | `reducedQueryPhase`：`TopDocs.merge`、`reduceAggs`、`fillDocIdsToLoad`；`merge`/`getHits` 按 shardIndex+counter 拼 |
| fetch | `FetchPhase.buildSearchHits`：`StoredFieldsSpec` + `StoredFieldLoader` + `FetchSubPhaseProcessor`；`FetchSourcePhase`（fast path / filter / nested） |
| 单分片 | `executeQueryPhase` 里 `numberOfShards()==1` 直接 `executeFetchPhase` |
| BM25 | `boost × idf × tf`；`idf=ln(1+(N-n+0.5)/(n+0.5))`；`tf=freq/(freq+k1*(1-b+b*dl/avgdl))`；默认 k1=1.2、b=0.75；norms 1 字节 |
| 排序 | `_score` / `FieldDoc`；索引排序前缀 `canEarlyTerminate`；`search_after`；深分页按分片 top N |
| DFS | 默认本地 idf；`dfs_query_then_fetch` 汇总全局统计（`aggregatedDfs`） |

下一篇：**E7 · 聚合分析的内存代价**——桶聚合、doc values/fielddata、circuit breaker，为什么 `terms` 聚合会 OOM。

---

*本文源码引用自 Elasticsearch 8.15.0（tag `v8.15.0`）与 Lucene 9.11.1（tag `releases/lucene/9.11.1`）的 `QueryPhase.java`、`FetchPhase.java`、`FetchSourcePhase.java`、`SearchService.java`、`SearchPhase.java`、`AbstractSearchAsyncAction.java`、`SearchPhaseController.java`、`QuerySearchResult.java`、`FetchSearchResult.java`、`IndexSearcher.java`、`TopScoreDocCollector.java`、`ScoreDoc.java`、`FieldDoc.java`、`BM25Similarity.java`、`LeafSimScorer.java`、`BulkScorer.java` 等。函数名以该版本为准。*
