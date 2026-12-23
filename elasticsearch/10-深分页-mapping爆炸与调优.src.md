# Elasticsearch 源码深挖 ⑩/10 · 深度分页、mapping 爆炸与调优

**三个最常把 ES 用坏的场景：深分页、字段爆炸、索引设计。`from + size` 每个分片都要取 `from+size` 条再归并，超过 `index.max_result_window`（默认 10000）直接报错；深翻页用 `search_after`（带上一次最后一条的 sort 值 + 唯一 tie-breaker；PIT 会自动补 `_shard_doc`），全量导出用 scroll（受 `search.max_open_scroll_context` 默认 500 限制，不要拿来当用户翻页）。mapping 默认 `dynamic: true`，字段名一动态就长，撞上 `index.mapping.total_fields.limit`（默认 1000）、`depth.limit`（20）、`nested_fields.limit`（50）或 `nested_objects.limit`（10000）就写不进去；用显式 mapping + `dynamic: strict/false`、`dynamic_templates`、`flattened` 治理。索引侧：`index.sort.*`（不可变）、分片/副本、`refresh_interval`、ILM/rollover 与查询写法（filter、profile）要一起看。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第十篇（核心篇，收尾篇）。E1–E9 拆了索引、写入、查询、聚合、分片、选主；这一篇把"用户最常遇到的病"收拢：**分页翻不动、mapping 越写越大、查询和索引设计怎么取舍**，并给出源码依据与可执行排查表。
>
> **源码版本**：Elasticsearch **8.15.0**（tag `v8.15.0`，commit `1a77947f34deddb41af25e6f0ddb8e830159c179`）。涉及 `search/internal/SearchContext.java`、`search/internal/DefaultSearchContext.java`、`search/SearchService.java`、`search/SearchRequest.java`、`search/builder/SearchSourceBuilder.java`、`search/searchafter/SearchAfterBuilder.java`、`search/sort/ShardDocSortField.java`、`search/builder/PointInTimeBuilder.java`、`action/search/OpenPointInTimeRequest.java`、`action/search/RestOpenPointInTimeAction.java`、`action/search/RestClosePointInTimeAction.java`、`index/IndexSettings.java`、`index/IndexSortConfig.java`、`index/mapper/MapperService.java`、`ObjectMapper.java`、`flattened/FlattenedFieldMapper.java`、`DocumentParser.java`、`RootObjectMapper.java` 等。
>
> **注意**：`from + size` 的报错在**分片执行前**的 `DefaultSearchContext.preProcess()` 校验（`maxResultWindow` 截断），`scroll` 批次大小同样受 `index.max_result_window` 限制；`search_after` 不能和 `scroll` 同用、`from` 必须为 0。`index.sort.*` 只能在建索引时设置（`Property.Final`），后续改排序要 reindex。

---

## 一、先说人话：三类问题、三张表

| 病 | 典型症状 | 根因一句话 | 首选解法 |
|---|---|---|---|
| **深分页** | 第 1000 页越来越慢；`Result window is too large` | 每分片都要取 `from+size` 条，协调节点归并；`from+size` 上限 10000 | `search_after` + PIT；全量导出用 scroll |
| **mapping 爆炸** | `Limit of total fields [1000] has been exceeded`；集群状态变大/写入变慢 | 动态字段无限增长（用户自定义 key、嵌套对象、每租户一个字段） | 显式 mapping、`dynamic: strict/false`、`dynamic_templates`、`flattened`、控制嵌套 |
| **索引/查询设计** | 慢查询、GC、merge/refresh 抢占、OOM | 分片过大/过小、大 `_source`、高基数 terms、通配/脚本查询、频繁 refresh | 按写入/查询/恢复压测定分片；filter、`fields`、`profile`、ILM/rollover、`index.sort` |

---

## 二、背景：为什么这些问题会出现在源码里

- **深分页不是数据库 OFFSET**：Lucene 没有随机页表；`from+size` 让每个分片各返回 `from+size` 条，协调节点 `TopDocs.merge`（E6）；页越深每分片堆/网络/fetch 越大
- **`index.max_result_window` 是保护**：`DefaultSearchContext.preProcess()` 拒绝 `from+size > maxResultWindow`；scroll 单批 `size` 也受它限制（错误文案不同）
- **mapping 也是集群状态**：动态新字段会触发 Mapping 更新 → master 发布新 `ClusterState`（E9）；每个新 key 都来一次，字段数/状态大小/写开销一起爆
- **字段预算有硬默认**：`total_fields.limit=1000`、`depth.limit=20`、`nested_fields.limit=50`、`nested_objects.limit=10000`；`MapperService` 合并 mapping 时校验，写文档就可能被拒
- **索引设计影响全链路**：分片数决定并行与每分片 heap/恢复（E8）；`index.sort` 让分页早停（E6）；`refresh_interval`、merge、doc values/字段类型决定写读成本

---

## 三、核心机制与源码

![深度分页、mapping 爆炸与调优](10-深分页-mapping爆炸与调优-figs/fig1-pagination-mapping.png)

### 3.1 `from/size` 的上限与代价

```java
// server/src/main/java/org/elasticsearch/search/internal/DefaultSearchContext.java（preProcess 节选）
    @Override
    public void preProcess() {
        if (hasOnlySuggest()) {
            return;
        }
        long from = from() == -1 ? 0 : from();
        long size = size() == -1 ? DEFAULT_SIZE : size();
        long resultWindow = from + size;
        int maxResultWindow = indexService.getIndexSettings().getMaxResultWindow();

        if (resultWindow > maxResultWindow) {
            if (scrollContext() == null) {
                throw new IllegalArgumentException(
                    "Result window is too large, from + size must be less than or equal to: ["
                        + maxResultWindow + "] but was [" + resultWindow
                        + "]. See the scroll api for a more efficient way to request large data sets. "
                        + "This limit can be set by changing the ["
                        + IndexSettings.MAX_RESULT_WINDOW_SETTING.getKey() + "] index level setting.");
            }
            throw new IllegalArgumentException(
                "Batch size is too large, size must be less than or equal to: ["
                    + maxResultWindow + "] but was [" + resultWindow + "] ...");
        }
```

```java
// server/src/main/java/org/elasticsearch/index/IndexSettings.java（节选）
    /**
     * The Default maximum value of from + size on a query is 10,000.
     */
    public static final Setting<Integer> MAX_RESULT_WINDOW_SETTING = Setting.intSetting(
        "index.max_result_window", 10000, 1, Property.Dynamic, Property.IndexScope);
    ...
    public static final Setting<Integer> MAX_INNER_RESULT_WINDOW_SETTING = Setting.intSetting(
        "index.max_inner_result_window", 100, 1, Property.Dynamic, Property.IndexScope);
```

- 默认 `from=0`、`size=10`（`SearchService`）；`track_total_hits` 默认阈值 **10000**（`SearchContext.DEFAULT_TRACK_TOTAL_HITS_UP_TO`）；超阈值总数可能 `relation: "gte"`，`true` 精确但要遍历匹配、`false` 不算
- **报错在分片执行前**（`preProcess()`）；scroll 限制的是单批 `size`；调大 `window` 能"解锁"但每分片 top N/归并/fetch 同步涨，**不是解法**

### 3.2 `search_after`：无状态游标 + 唯一 tie-breaker

```java
// server/src/main/java/org/elasticsearch/search/SearchRequest.java（validate 与 rewrite 节选）
            if (source.from() > 0 && CollectionUtils.isEmpty(source.searchAfter()) == false) {
                validationException = addValidationError(
                    "[from] parameter must be set to 0 when [search_after] is used", validationException);
            }
    ...
    @Override
    public SearchRequest rewrite(QueryRewriteContext ctx) throws IOException {
        ...
        Object[] searchAfter = source.searchAfter();
        if (source.pointInTimeBuilder() != null && source.sorts() != null && source.sorts().isEmpty() == false
            && (searchAfter == null || searchAfter.length == source.sorts().size() + 1)) {
            SortBuilder<?> lastSort = source.sorts().get(source.sorts().size() - 1);
            if (lastSort instanceof FieldSortBuilder == false
                || FieldSortBuilder.SHARD_DOC_FIELD_NAME.equals(((FieldSortBuilder) lastSort).getFieldName()) == false) {
                List<SortBuilder<?>> newSorts = new ArrayList<>(source.sorts());
                newSorts.add(SortBuilders.pitTiebreaker().unmappedType("long"));
                source = source.shallowCopy().sort(newSorts);
                hasChanged = true;
            }
        }
```

```java
// server/src/main/java/org/elasticsearch/search/sort/ShardDocSortField.java（节选）
    @Override
    public FieldComparator<?> getComparator(int numHits, Pruning enableSkipping) {
        final DocComparator delegate = new DocComparator(numHits, getReverse(), Pruning.NONE);
        return new FieldComparator<Long>() {
            @Override
            public int compare(int slot1, int slot2) { return delegate.compare(slot1, slot2); }
            @Override
            public Long value(int slot) {
                return (((long) shardRequestIndex) << 32) | (delegate.value(slot) & 0xFFFFFFFFL);
            }
            ...
        };
    }
```

- **`search_after`**：无状态；把上一页最后一条的 `sort` 数组放进 `search_after` 继续往下；**`from` 必须为 0、不能与 `scroll` 同用**；不能随机跳页/回退
- 必须有稳定唯一排序（业务唯一键作 tie-breaker，如 `order_id`）；只用 `_score` 会因同分重复/漏项；`SearchAfterBuilder` 只接受 String/Text/数值/Boolean/BigInteger
- **PIT + `search_after`**：PIT 固定 Reader（3.3）；`SearchRequest.rewrite` 在 PIT 有 sort 时自动补 `_shard_doc`（`SortBuilders.pitTiebreaker()`；`ShardDocSortField` 编码 `shardRequestIndex<<32 | doc`）→ 请求要带返回的完整 sort 数组（含 tiebreaker）

### 3.3 PIT（Point in Time）：固定读视图

```java
// server/src/main/java/org/elasticsearch/action/search/OpenPointInTimeRequest.java（validate 节选）
    @Override
    public ActionRequestValidationException validate() {
        ActionRequestValidationException validationException = null;
        if (indices == null || indices.length == 0) {
            validationException = addValidationError("[index] is not specified", validationException);
        }
        if (keepAlive == null) {
            validationException = addValidationError("[keep_alive] is not specified", validationException);
        }
        return validationException;
    }
```

```java
// server/src/main/java/org/elasticsearch/action/search/RestOpenPointInTimeAction.java / RestClosePointInTimeAction.java（路由节选）
    new Route(POST, "/{index}/_pit"), new Route(POST, "/_pit")    // open: keep_alive 必填
    new Route(DELETE, "/_pit")                                    // close: body 带 id
```

- **`POST /orders/_pit?keep_alive=1m`** 返回 `id`；之后 `_search` 带 `"pit": {"id": "...", "keep_alive": "1m"}`，用完 `DELETE /_pit`（`{"id": "..."}`）
- PIT 固定一组 Reader：写入/refresh 推进不影响这次翻页视图；`keep_alive` 到期释放，每次搜索带 `pit.keep_alive` 可续期（别设太长）
- PIT + `search_after` 是深分页推荐组合；PIT 也可配 `from/size` 但仍按 `from+size` 收费（成本）

### 3.4 scroll：全量遍历，不是分页

```java
// server/src/main/java/org/elasticsearch/search/SearchService.java（节选）
    public static final Setting<Integer> MAX_OPEN_SCROLL_CONTEXT = Setting.intSetting(
        "search.max_open_scroll_context", 500, 0, Property.Dynamic, Property.NodeScope);
    ...
            if (request.scroll() != null) {
                decreaseScrollContexts = openScrollContexts::decrementAndGet;
                if (openScrollContexts.incrementAndGet() > maxOpenScrollContext) {
                    throw new TooManyScrollContextsException(maxOpenScrollContext, MAX_OPEN_SCROLL_CONTEXT.getKey());
                }
            }
```

- `POST /orders/_search?scroll=1m` 建 `LegacyReaderContext` 保存分片上下文；后续 `POST /_search/scroll` 带 `scroll_id`，`DELETE /_search/scroll` 清除
- scroll 内不允许 `from>0`、`search_after`、关闭 `track_total_hits`、`size=0`、`rescore`、`collapse` 等
- `search.max_open_scroll_context=500`（node 级）：每 scroll 每分片占一上下文 → `TooManyScrollContextsException`；`size` 受 `index.max_result_window` 限制
- 适合全量扫描/迁移/导出；不适合用户逐页翻（不能跳页、上下文重）；用完必须 `clear scroll`

### 3.5 mapping 爆炸：限制与动态策略

```java
// server/src/main/java/org/elasticsearch/index/mapper/MapperService.java（默认值节选）
    public static final Setting<Long> INDEX_MAPPING_NESTED_FIELDS_LIMIT_SETTING =
        Setting.longSetting("index.mapping.nested_fields.limit", 50L, 0, Property.Dynamic, Property.IndexScope);
    public static final Setting<Long> INDEX_MAPPING_NESTED_DOCS_LIMIT_SETTING =
        Setting.longSetting("index.mapping.nested_objects.limit", 10000L, 0, Property.Dynamic, Property.IndexScope);
    public static final Setting<Long> INDEX_MAPPING_TOTAL_FIELDS_LIMIT_SETTING =
        Setting.longSetting("index.mapping.total_fields.limit", 1000L, 0, Property.Dynamic, Property.IndexScope);
    public static final Setting<Boolean> INDEX_MAPPING_IGNORE_DYNAMIC_BEYOND_LIMIT_SETTING =
        Setting.boolSetting("index.mapping.total_fields.ignore_dynamic_beyond_limit", false, ...);
    public static final Setting<Long> INDEX_MAPPING_DEPTH_LIMIT_SETTING =
        Setting.longSetting("index.mapping.depth.limit", 20L, 1, Property.Dynamic, Property.IndexScope);
    public static final Setting<Long> INDEX_MAPPING_FIELD_NAME_LENGTH_LIMIT_SETTING =
        Setting.longSetting("index.mapping.field_name_length.limit", Long.MAX_VALUE, 1L, ...);
    public static final Setting<Long> INDEX_MAPPING_DIMENSION_FIELDS_LIMIT_SETTING =
        Setting.longSetting("index.mapping.dimension_fields.limit", 32_768L, 0, ...);
```

```java
// server/src/main/java/org/elasticsearch/index/mapper/ObjectMapper.java（Dynamic 枚举节选）
    public enum Dynamic {
        TRUE { ... },       // 自动新增字段（默认）
        FALSE,              // 忽略未映射字段（仍保留在 _source）
        STRICT,             // 遇到未映射字段报错
        RUNTIME { ... }     // 未映射字段作为运行时字段，不进倒排
    }
```

```java
// MapperService.java（getMaxFieldsToAddDuringMerge 节选）
    private static long getMaxFieldsToAddDuringMerge(DocumentMapper currentMapper, IndexSettings indexSettings, MergeReason reason) {
        if (reason.isAutoUpdate() && indexSettings.isIgnoreDynamicFieldsBeyondLimit()) {
            long totalFieldsLimit = indexSettings.getMappingTotalFieldsLimit();
            return Optional.ofNullable(currentMapper)
                .map(DocumentMapper::mappers)
                .map(ml -> ml.remainingFieldsUntilLimit(totalFieldsLimit))
                .orElse(totalFieldsLimit);
        } else {
            return Long.MAX_VALUE;
        }
    }
```

- **默认 `dynamic: true`（根级 `Defaults.DYNAMIC`）**：文档里出现新 key 会自动建 mapping；`strict` 拒绝未知字段（`strict_dynamic_mapping_exception`）；`false` 忽略未知字段但 `_source` 仍保存；`runtime` 生成运行时字段（可以查询但不建索引，需在查询时算）
- **硬限制**：总字段数 1000、嵌套字段 50、单文档嵌套对象 10000、`depth.limit=20`；`field_name_length.limit` 在 8.15 默认不限制（`Long.MAX_VALUE`）；`dimension_fields.limit=32768`（时间序列维度）
- **`index.mapping.total_fields.ignore_dynamic_beyond_limit=true`**：只对**动态自动更新**生效——达到上限后停止新增字段并把文档继续写入（新字段不被索引）；**显式 mapping 更新仍校验上限**（`getMaxFieldsToAddDuringMerge` 注释说明），所以不是"随便调大/忽略"的解法
- **动态模板** `dynamic_templates`：按 `match_mapping_type`/`match`/`unmatch` 等把字符串默认映射成 `keyword`（带 `ignore_above`）或 `date`，避免同一字段既 text 又 keyword 或类型冲突；但模板不会限制字段数量
- **`flattened`**：把任意 JSON 子树压成一个字段类型（内部按 key 存），默认 `depth_limit=20`（`FlattenedFieldMapper.Defaults.DEPTH_LIMIT`）、`ignore_above=Integer.MAX_VALUE`、`doc_values=true`、`indexed=true`；适合"属性键值对/标签 map"这类键不可枚举且只做过滤/聚合的场景；**代价**：失去逐子字段 mapping/类型、精确排序能力有限，不要用来替代全部结构化字段

```java
// server/src/main/java/org/elasticsearch/index/mapper/flattened/FlattenedFieldMapper.java（节选）
    public static class Builder extends FieldMapper.Builder {
        final Parameter<Integer> depthLimit = Parameter.intParam(
            "depth_limit", true, m -> builder(m).depthLimit.get(), Defaults.DEPTH_LIMIT);
        ...
        private final Parameter<Boolean> indexed = Parameter.indexParam(m -> builder(m).indexed.get(), true);
        private final Parameter<Boolean> hasDocValues = Parameter.docValuesParam(m -> builder(m).hasDocValues.get(), true);
        ...
        private final Parameter<Integer> ignoreAbove = Parameter.intParam(
            "ignore_above", true, m -> builder(m).ignoreAbove.get(), Integer.MAX_VALUE);
    ...
    private static class Defaults {
        public static final int DEPTH_LIMIT = 20;
    }
```

### 3.6 字段类型与索引开关：决定查询/排序/聚合能力

| mapping 选项 | 作用 | 代价/注意 |
|---|---|---|
| `type: text` | 分词，全文检索 | 不能直接排序/聚合（默认无 doc values；text fielddata 默认禁用） |
| `type: keyword` | 精确值、排序/聚合 | 高基数字段桶多；`ignore_above` 截断超长值（ES 默认模板常配 256） |
| `type: date` / 数值 / `boolean` | doc values 可用 | 类型一旦建好不能改，只能新字段/reindex |
| `index: false` | 不建倒排，不能查询 | 仍在 `_source`；若 `doc_values=true` 仍可排序/聚合 |
| `doc_values: false` | 不存列存 | 不能排序/聚合/脚本字段访问；`docvalue_fields` 也不可取 |
| `norms: false` | 不存长度归一 | 省内存；BM25 的 `dl` 视为 1（E6），只适合不靠长度打分的字段 |
| `enabled: false` | 对象整体不索引/不解析 | 仅在 `_source` 中保留；不能查询其任意子字段 |
| `dynamic: strict` / `false` / `runtime` | 控制未知字段 | 见 3.5；`strict` 写入才失败，`false` 静默忽略（`_source` 有、索引无） |
| `flattened` | 动态键集合收进一个字段 | 失去子字段类型与完整能力，但阻止 mapping 爆炸 |

### 3.7 索引排序与"下一页更快"

```java
// server/src/main/java/org/elasticsearch/index/IndexSortConfig.java（节选）
 * The index sort settings are <b>final</b> and can be defined only at index creation.
 * <ul>
 *   <li>`index.sort.field`: the field or a list of field to use for the sort</li>
 *   <li>`index.sort.order`: asc or desc</li>
 *   <li>`index.sort.mode`: max or min for multi-valued fields</li>
 *   <li>`index.sort.missing`: missing value</li>
 * </ul>
    public static final Setting<List<String>> INDEX_SORT_FIELD_SETTING = Setting.stringListSetting(
        "index.sort.field", Setting.Property.IndexScope, Setting.Property.Final, ...);
```

- **`index.sort.*` 只能建索引时设置**（`Property.Final`）：每段按此顺序存 → 查询排序匹配时可早停（E6 `canEarlyTerminate`），配 `search_after` 翻页快
- 代价：写入/merge 要排序（E4）、字段须 doc values 不能是 text、改排序只能 reindex；查询排序不匹配则无收益

---

## 四、实战流程

### 4.1 选翻页方案

| 场景 | 方案 | 关键点 |
|---|---|---|
| 浅页（`from+size ≤ 10000`）、要跳页 | `from/size` | 控制 size、避免深页；`track_total_hits` 按需 |
| 连续翻页/无限滚动/导出 | `search_after` + PIT | `from=0`；稳定 sort + tie-breaker（PIT 自动 `_shard_doc`）；`pit.keep_alive` 续期；用完 `DELETE /_pit` |
| 全量遍历（一次性迁移/离线扫描） | `scroll` | `sort: ["_doc"]`；`size` ≤ `max_result_window`；控制并发与 `max_open_scroll_context`；用完 `clear scroll` |
| 按时间范围分批处理 | 时间/ID 游标 | 每批 `range` 查询 + `search_after` 或按时间窗推进；避免重复/漏数 |

### 4.2 一条 PIT + search_after 的请求

```bash
POST /orders/_pit?keep_alive=1m
# 返回 { "id": "..." }

POST /_search
{
  "pit": { "id": "<pit_id>", "keep_alive": "1m" },
  "sort": [ { "created_at": "desc" }, { "_shard_doc": "asc" } ],
  "search_after": [ 1730000000000, 42 ],
  "size": 1000,
  "track_total_hits": false
}
# 下一页：把返回 hits 最后一条的 sort 数组整体放进 search_after

DELETE /_pit
{ "id": "<pit_id>" }
```

- 若 `sort` 只写业务字段，PIT 自动补 `_shard_doc`；`search_after` 要带返回的完整 sort 数组（含 tiebreaker）
- 排序键组合要全局唯一稳定；`size` 不是越大越好（每分片候选/fetch 随 size 涨），导出时压测并关不需要的 `_source`/`total`

### 4.3 scroll（仅全量）

```bash
POST /orders/_search?scroll=1m
{
  "size": 1000,
  "sort": [ "_doc" ],
  "query": { "range": { "created_at": { "gte": "now-7d" } } }
}

POST /_search/scroll
{ "scroll": "1m", "scroll_id": "<scroll_id>" }

DELETE /_search/scroll
{ "scroll_id": "<scroll_id>" }
```

- `sort: ["_doc"]` 最省；scroll 不能 `from>0`、不能 `search_after`、不能关 `track_total_hits`（`SearchRequest.validate` 检查）
- 每个 scroll 上下文占分片 reader；并发高时 `TooManyScrollContextsException`，先 `clear scroll`、缩短 keep_alive、改 PIT

### 4.4 mapping 治理的落地步骤

1. **收口动态映射**：不可控 JSON 用 `dynamic: strict`（拒绝未知）或 `false`（忽略但 `_source` 保留）；核心字段显式声明
2. **字符串模板**：`dynamic_templates` → `keyword` + `ignore_above: 256`；要分词的字段单独声明 `text` + `keyword` 子字段
3. **不可枚举的属性表用 `flattened`**；不要用 `nested` 装无界数组（50/10000 限制且成本高）
4. **字段预算**：默认 1000；`ignore_dynamic_beyond_limit` 只影响动态更新（超限后停加字段继续写），显式 mapping 仍校验，不能替代设计
5. 改类型/删字段/改 `index.sort` 都要 reindex 或重建，用 alias 切换

```json
PUT /orders
{
  "settings": {
    "index.number_of_shards": 3,
    "index.number_of_replicas": 1,
    "index.sort.field": ["created_at", "order_id"],
    "index.sort.order": ["desc", "asc"],
    "index.mapping.total_fields.limit": 2000
  },
  "mappings": {
    "dynamic": "strict",
    "dynamic_templates": [
      { "strings_as_keyword": {
          "match_mapping_type": "string",
          "mapping": { "type": "keyword", "ignore_above": 256 }
      } }
    ],
    "properties": {
      "created_at": { "type": "date" },
      "order_id": { "type": "keyword" },
      "amount": { "type": "scaled_float", "scaling_factor": 100 },
      "ext": { "type": "flattened", "depth_limit": 2 }
    }
  }
}
```

### 4.5 索引设计检查单

- **分片/副本**：分片数按数据量、写入（bulk/refresh/merge）、查询并发、恢复时间与 heap 压测；`number_of_shards` 建后不可直接改（split/shrink/reindex；E8 `number_of_routing_shards` 可预留）；`number_of_replicas` 动态可调
- **字段类型**：过滤/聚合 → `keyword`/数值/date；全文 → `text` + keyword 子字段；扩展属性 → `flattened`；只保留不查 → `enabled:false`/`index:false`
- **生命周期**：时间序列/日志用 data stream / rollover + ILM（滚动、冷热层、删除），避免单索引无限长
- **写入/查询**：`refresh_interval`（E5 批量导入调大或 -1 后手动刷）、bulk 批量；查询用 filter、`profile`（E6）、少取 `_source`/用 `fields`、避免前导通配与大聚合（E7）
- **索引排序**：固定顺序翻页/过滤可建 `index.sort.*`，代价是写入/merge；不是所有索引都加

---

## 五、设计取舍

- **`from/size` vs `search_after` vs `scroll`**：前两者支持随机跳页但成本随 `from` 涨且上限 10000；`search_after` 只能向前、每页成本恒定、配 PIT 一致；`scroll` 是完整快照遍历、占上下文，不适合交互式翻页
- **PIT keep_alive**：太短中途 `SearchContextMissingException`；太长钉住 segment/reader 延迟 merge。按页间隔续期、用完立即关
- **调大 `index.max_result_window`**：解锁深 `from/size`/大 scroll batch，但每分片 top N/归并/heap 风险同涨；优先改分页写法，确需才小幅调并压测
- **mapping 策略**：`strict` 最安全但新增字段就写失败；`false` 兼容但字段静默不入索引（查不到不报错）；`flattened` 收动态键但查询/排序能力有限；`ignore_dynamic_beyond_limit` 超限后新字段不索引但不报错。常见组合：核心显式 + 字符串模板 + 扩展 `flattened`/`dynamic:false`
- **嵌套 vs 扁平 vs 宽表**：`nested` 独立对象查询但贵且受嵌套限制；`flattened` 省 mapping 但不能精确子字段；宽表查询快但字段/写入/存储大，按查询模式选
- **索引排序 vs 写入/merge**：`index.sort` 换早停与页序稳定，代价写排序/merge CPU、只读不可改；顺序翻页/时间序列值得，随机查询为主不盲目加
- **分片/副本**：更多分片并行但每个是独立 Lucene 实例（文件/merge/恢复/cluster state）；副本提升读与容灾但写放大、存储翻倍；`number_of_shards` 不可变，设计期按数据+压测定，别"先多分片以后再说"

---

## 六、生产视角

### 6.1 排查命令与指标

```bash
GET /orders/_mapping
GET /orders/_settings
GET /_cat/indices/orders?v&h=index,health,pri,rep,docs.count,store.size
GET /orders/_stats?filter_path=indices.*.primaries.search,indices.*.primaries.refresh,indices.*.primaries.merges
GET /_nodes/stats/indices/fielddata
GET /_search/scroll/_all      // 不建议生产随手调，仅排查上下文
```

- `profile: true` 看 query/rewrite/collector/fetch 耗时（E6）；`explain: true` 看 BM25；慢日志按 `index.search.slowlog.threshold.query/fetch`
- `_stats` 看 search/refresh/merge；fielddata 看 global ordinals/内存（E3/E7）；`_cat/indices` 看 docs/store/health
- `_mapping` 查字段数量、是否出现 `field_001`/UUID 字段；mapping 变化频繁看 master 日志/cluster state（E9）
- 分片健康看 `_cat/shards`、`_cluster/allocation/explain`；磁盘水位 85/90/95%（E8）

### 6.2 常见异常与处理

| 异常/现象 | 原因 | 处理 |
|---|---|---|
| `Result window is too large, from + size must be less than or equal to: [10000]` | `from+size > index.max_result_window` | 改 `search_after`(+PIT) 或 scroll；避免跳深页；确实需要才评估调大 `index.max_result_window` 并压测每分片 top N |
| `Batch size is too large, size must be less than or equal to: [10000]` | scroll 的单批 `size` 超过 `max_result_window` | 降 `size`；scroll 不设 `from`；大导出控制并发 |
| `search_after` 与 `from` 同用报错 / scroll 用 `search_after` | `from` 必须 0；scroll 不允许 `search_after` | 改写请求；scroll 只用 `scroll_id` 继续 |
| `Trying to create too many scroll contexts` | 打开的 scroll 数超过 `search.max_open_scroll_context=500` | 及时 `clear scroll`、降低并发/缩短 keep_alive；改用 PIT+search_after |
| `SearchContextMissingException` / PIT 过期 | `keep_alive` 太短/未续期 | 每次搜索带 `pit.keep_alive` 续期；过期后重开 PIT 重新翻 |
| `Limit of total fields [1000] has been exceeded` | mapping 字段超限（或 depth/nested 超限） | 停动态新增；显式 mapping + `strict/false` + `flattened`；删字段要 reindex；别只调大上限 |
| `strict_dynamic_mapping_exception` / `mapper_parsing_exception` | `dynamic: strict` 遇未知字段；或类型冲突/非法值 | 补 mapping 或改 `false/runtime/flattened`；看 `failed to parse field`，冲突字段新名/reindex |
| `Fielddata is disabled on text fields` / 排序聚合失败 | text 无 doc values；`doc_values:false` | 用 `keyword` 子字段；排序聚合字段建索引时保持 `doc_values:true` |
| 修改 `number_of_shards`/`index.sort.field` 失败 | `Property.Final`（不可动态改） | 建新索引 + reindex/alias；`index.sort` 只在创建时设 |
| 慢查询/聚合 OOM | 深分页、大 `_source`、通配/脚本、高基数 terms、分片不当 | `profile`/`_nodes/stats/jvm`/fielddata 定位；filter、`fields`、composite、索引排序、rollover+ILM |

### 6.3 关键参数表

| 参数 | 默认 | 作用 / 注意 |
|---|---|---|
| `index.max_result_window` | 10000 | `from+size` 与 scroll 单批 `size` 上限（index 级动态可调） |
| `index.max_inner_result_window` | 100 | inner_hits / top_hits 窗口 |
| `search.max_open_scroll_context` | 500 | 节点级 scroll 上下文上限 |
| `track_total_hits`（请求） | 10000 | 默认阈值后 `relation=gte`；`true` 精确、`false` 不算 |
| `index.mapping.total_fields.limit` | 1000 | mapping 总字段上限（index 级动态） |
| `index.mapping.total_fields.ignore_dynamic_beyond_limit` | false | 只影响动态更新：超限后停止新增字段继续写入；显式 mapping 仍校验 |
| `index.mapping.depth.limit` | 20 | 对象嵌套深度上限 |
| `index.mapping.nested_fields.limit` | 50 | nested 字段数上限 |
| `index.mapping.nested_objects.limit` | 10000 | 单文档所有 nested 对象总数上限 |
| `index.mapping.field_name_length.limit` | `Long.MAX_VALUE` | 字段名长度不限制（可按需设置） |
| `index.sort.field` / `order` / `mode` / `missing` | 无 | 建索引时的 segment 排序，`Property.Final` |
| `flattened.depth_limit` | 20 | flattened 子树最大深度 |
| `flattened.ignore_above` | `Integer.MAX_VALUE` | 子键值长度截断 |
| `index.number_of_shards` / `replicas` | 1 / 1 | 分片不可变，副本可动态调（E8） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ES 深分页为什么慢？怎么优化？"

**良好**：
> `from/size` 每个分片先取 `from+size` 条本地 top docs，协调节点再归并（E6）；页越深每分片 heap/网络/fetch 越大；`from+size` 超 `index.max_result_window`（默认 10000）直接报错。优化：`search_after` + PIT（`from=0`、稳定排序 + 唯一 tie-breaker，PIT 自动补 `_shard_doc`），每次带上一页最后一条的 sort 值继续；全量导出用 scroll，但它有上下文成本（`search.max_open_scroll_context=500`）且不适合随机翻页。

**优秀**（补充源码）：
> - `DefaultSearchContext.preProcess()`：`resultWindow = from+size`，超过 `getMaxResultWindow()` 抛 `Result window is too large...`；scroll 抛 `Batch size is too large...`
> - `IndexSettings.MAX_RESULT_WINDOW_SETTING=10000`；`SearchService.DEFAULT_SIZE=10/DEFAULT_FROM=0`；`SearchContext.DEFAULT_TRACK_TOTAL_HITS_UP_TO=10000`
> - `SearchRequest.rewrite`：PIT 有 sort 时自动补 `SortBuilders.pitTiebreaker()`（`_shard_doc`）；`ShardDocSortField` 编码 `shardRequestIndex<<32 | doc`
> - `SearchRequest.validate`/`SearchService.validateSearchSource`：`search_after` 必须 `from=0`；scroll 禁 `from/search_after/rescore/track_total_hits=false` 等
> - `OpenPointInTimeRequest.validate` 要求 `keep_alive`；REST `POST /{index}/_pit`、`DELETE /_pit`；`SearchService.MAX_OPEN_SCROLL_CONTEXT=500` → `TooManyScrollContextsException`
> - `SearchAfterBuilder` 只接受 String/Text/数值/Boolean/BigInteger 的 sort 值

### 7.2 追问："mapping 爆炸怎么发生？限制有哪些？治理呢？"

> 根级默认 `dynamic: true`，新 JSON key 自动建 mapping；key 若来自用户/日志（UUID、动态属性名）就不停长。硬限制：`index.mapping.total_fields.limit=1000`、`depth.limit=20`、`nested_fields.limit=50`、`nested_objects.limit=10000`（`field_name_length.limit` 默认无限制、`dimension_fields.limit=32768`）。治理：显式 mapping、`dynamic: strict/false`、`dynamic_templates`（字符串统一 keyword）、扩展属性表用 `flattened`（默认 `depth_limit=20`），不要用无界 nested。`ignore_dynamic_beyond_limit` 只影响动态更新（超限后停加字段继续写，显式 mapping 仍校验），不能替代设计；删字段需 reindex。

### 7.3 追问："dynamic 四种模式区别？text 和 keyword 怎么选？"

> `TRUE` 自动加字段（默认）；`FALSE` 未知字段不入索引但 `_source` 保留；`STRICT` 拒绝未知字段；`RUNTIME` 新叶子成为运行时字段（不建倒排、查询时算）。`text` 分词做全文检索、默认无 doc values、不能直接排序聚合；`keyword` 精确值、支持排序聚合，长值配 `ignore_above`；字符串常 `text` + `keyword` 子字段。`index:false` 不能查但 `_source` 有；`doc_values:false` 不能排序聚合；`norms:false` 无长度归一（BM25 的 `dl` 视为 1）；`enabled:false` 整对象只留 `_source`。

### 7.4 追问："`index.sort` 有什么用？什么时候不该加？分片数怎么定？"

> `index.sort.field/order/mode/missing` 建索引时预排序每个 segment（`IndexSortConfig`，`Property.Final`）；查询排序是索引排序前缀时，`search_after`/分页可早停（E6 `canEarlyTerminate`），时间序列按时间倒序翻页有用。代价是写入/merge 排序、字段须 doc values 非 text、不可改；查询顺序不匹配时无收益。分片数按数据量、写入 refresh/merge、查询并发、单节点 heap/磁盘、恢复时间压测；`number_of_shards` 建后不可直接改（split/shrink/reindex，E8 预留 routing shards），副本数可动态调；时间序列用 rollover/ILM 而不是单索引无限长。

### 7.5 追问："慢查询从哪查？"

> `profile: true` 看各阶段耗时与扫描量（E6）；`explain` 看 BM25；`_cat/indices`、`_stats`、`_nodes/stats/indices/fielddata`、`_nodes/stats/jvm`、慢日志看分片/refresh/merge/内存。常见病：深分页、大 `_source`、通配/脚本/正则查询、高基数聚合（E7）、mapping 动态膨胀、分片过多/过少、refresh 太频繁、merge 抢 IO。措施：filter 上下文、`_source` 过滤/`fields`、`search_after`+PIT、composite、rollover/ILM、`index.sort`、`refresh_interval`、分片/副本重设计。

### 7.6 追问："怎么用一段话总结 ES 调优顺序？"

> 先改写法（过滤前置、少取字段、避免深分页/高基数/通配）、再改 mapping（字段类型、dynamic、index/doc_values/norms 选项、flattened）、再改索引生命周期（refresh/merge/rollover+ILM/副本）、最后才是分片/节点与集群设置（`max_result_window`、上限、heap、master 专用）。每次只动一个变量并用 `profile`/`_stats`/压测对比；不要用调大上限或加机器掩盖错误的查询/建模。

---

## 八、写在最后：Elasticsearch 子系列完结

| 篇 | 一句话 |
|---|---|
| E1 倒排索引 | postings 是"词→doc 列表"；倒排查词快，正排/列存服务排序聚合 |
| E2 分词与 FST | 分词产出 term；FST 字典前缀共享、映射 term→ord |
| E3 Postings 与 doc values | postings 压缩编码、skip；doc values 列存；norms/freq 让 BM25 可算 |
| E4 segment 与 merge | 段不可变；TieredMergePolicy 选段；CMS 后台合并；forcemerge 慎用 |
| E5 refresh/flush/translog | 写缓冲+translog→refresh 可搜→flush 提交清 translog；durability 两种模式 |
| E6 query-then-fetch 与 BM25 | query 取 docID+score→reduce→fetch `_source`；BM25 `k1=1.2,b=0.75` |
| E7 聚合内存代价 | 桶数×子聚合状态；global_ordinals/map、breadth_first、HLL++、max_buckets/breaker |
| E8 分片路由与副本 | `floorMod(murmur3(routing), R)/factor`；primary→副本同步；wait_for_active_shards；分配 |
| E9 集群选主与脑裂 | Zen2 PreVote/term/双配置 quorum/PublishRequest→ApplyCommit；3 master-eligible 起步 |
| E10 深分页/mapping/调优 | `search_after`+PIT、scroll 边界；动态 mapping 上限；字段/索引/查询协同设计 |

**E10 收尾记住四句话**：

1. **深翻页别加大 `from`**：`search_after` + PIT（稳定 sort + tie-breaker），全量才 scroll
2. **mapping 要显式**：`dynamic: strict/false` + `dynamic_templates` + `flattened`；记住 1000/20/50/10000 四个默认上限
3. **字段选项决定能力**：text/keyword、`index:false`、`doc_values:false`、`norms:false`、`enabled:false` 各有限制；类型建好不可改
4. **索引/分片/排序是创建时决策**：`number_of_shards`、`index.sort.*` 不可变；分片/副本、refresh、rollover、查询写法要一起压测

**下一篇**：Elasticsearch 子系列索引页（10 篇总览），随后进入下一个子系列 **ZooKeeper（7 篇）**。

---

*本文源码引用自 Elasticsearch 8.15.0（tag `v8.15.0`）的 `SearchContext.java`、`DefaultSearchContext.java`、`SearchService.java`、`SearchRequest.java`、`SearchSourceBuilder.java`、`SearchAfterBuilder.java`、`ShardDocSortField.java`、`PointInTimeBuilder.java`、`OpenPointInTimeRequest.java`、`RestOpenPointInTimeAction.java`、`RestClosePointInTimeAction.java`、`IndexSettings.java`、`IndexSortConfig.java`、`MapperService.java`、`ObjectMapper.java`、`FlattenedFieldMapper.java`、`DocumentParser.java`、`RootObjectMapper.java` 等。函数名、默认值与上限以该版本为准。*
