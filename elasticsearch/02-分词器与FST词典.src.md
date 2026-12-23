# Elasticsearch 源码深挖 ②/10 · 分词器与 FST 词典

**一条 `match` 查不到，未必是倒排没建——很可能是写入和查询用了不同的 analyzer。分词器不是"切字符串"，而是一条 `CharFilter → Tokenizer → TokenFilter` 的链；词项字典也不是哈希表，而是 block tree 加 FST：FST 把词项前缀/后缀共享，用很小的空间存下整本词典，查词时先定位块、再在块内找词。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第二篇（扩展篇）。E1 讲了倒排索引的"词项 → 文档列表"，这一篇讲**词项从哪来（analyzer）**、**词项字典怎么存（block tree + FST）**。
>
> **源码版本**：Elasticsearch **8.15.0**（tag `v8.15.0`，commit `1a77947f34deddb41af25e6f0ddb8e830159c179`）+ Lucene **9.11.1**（tag `releases/lucene/9.11.1`，commit `0c087dfdd10e0f6f3f6faecc6af4415e671a9e69`）。涉及 `lucene/core/.../analysis/Analyzer.java`、`TokenStream.java`、`TokenFilter.java`、`analysis/standard/StandardAnalyzer.java`、`StandardTokenizer.java`、`util/fst/FST.java`、`FSTCompiler.java`、`codecs/lucene90/blocktree/Lucene90BlockTreeTermsWriter.java`、`org/elasticsearch/index/analysis/NamedAnalyzer.java`、`CustomAnalyzer.java`、`AnalysisRegistry.java` 等。
>
> **注意**：总纲 E2 的锚点 `FST.java` 在 Lucene 9.11.1 中存在；但 analyzer 的实现要同时看 Lucene（`Analyzer`/`StandardAnalyzer`）和 ES（`NamedAnalyzer`/`CustomAnalyzer`/`AnalysisRegistry`），本文以真实文件为准。

---

## 一、先说人话：分词器是一条链

```
原始文本
  → CharFilter（可选：字符级预处理，如 HTML 去标签）
  → Tokenizer（分词：切成 token）
  → TokenFilter（可选：小写、停用词、同义词、stemming……）
  → 词项（term）→ 写入倒排索引 / 查询时匹配
```

**三段的职责**：

| 段 | 抽象 | 输入 → 输出 |
|---|---|---|
| CharFilter | `CharFilter extends Reader` | 字符流 → 字符流（可改偏移） |
| Tokenizer | `Tokenizer extends TokenStream` | 字符流 → token 流 |
| TokenFilter | `TokenFilter extends TokenStream` | token 流 → token 流 |

**一个 token 带什么**：`CharTermAttribute`（词文本）、`OffsetAttribute`（起止偏移）、`PositionIncrementAttribute`（位置增量）、`TypeAttribute`（词类型）、`PayloadAttribute`（可选）。

**属性是怎么传的**：`AttributeSource` 是 token 的"属性容器"，`TokenStream` 和 `TokenFilter` 都继承它。Lucene 用**属性复用**（同一组 Attribute 实例在 token 之间复用，避免分配），filter 通过 `addAttribute(CharTermAttribute.class)` 拿到同一个属性对象，修改后就地生效。所以写自定义 TokenFilter 时，"取属性—改属性—调 `input.incrementToken()`" 是固定套路。

---

## 二、背景：为什么分词器是"索引和查询"共同的事

- 写入时：`text` 字段经过 analyzer → 得到 term → 写倒排
- 查询时：`match` 的查询串也经过**同一个 analyzer** → 得到 term → 查倒排
- **两边不一致 → 查不到**：写入时小写、查询时大写；写入时分词、查询时用 `term` 不分词；写入时用 `keyword`、查询用 `match`
- `term` / `prefix` / `wildcard` 查询**不走 analyzer**（它们是按"索引里的词项"直接匹配），所以常配合 `keyword` 或手工 `analyzer`
- 中文：Lucene 自带 `StandardTokenizer` 按 Unicode 规则切（中文往往按字/连续块），业务里常用 IK 等插件分词

**验证工具**：`POST /index/_analyze {"field":"title","text":"..."}` 直接看 token、position、offset、type。

---

## 三、核心数据结构与类

![分词器与 FST 词典](02-分词器与FST词典-figs/fig1-analyzer-fst.png)

### 3.1 Lucene `Analyzer`：组件、复用与三段式

```java
// lucene/core/src/java/org/apache/lucene/analysis/Analyzer.java（节选）
  protected abstract TokenStreamComponents createComponents(String fieldName);
  ...
  public final TokenStream tokenStream(final String fieldName, final Reader reader) {
    TokenStreamComponents components = reuseStrategy.getReusableComponents(this, fieldName);
    final Reader r = initReader(fieldName, reader);
    if (components == null) {
      components = createComponents(fieldName);
      reuseStrategy.setReusableComponents(this, fieldName, components);
    }
    components.setReader(r);
    return components.getTokenStream();
  }
```

```java
// Analyzer.java（TokenStreamComponents 节选）
  public static final class TokenStreamComponents {
    /** Original source of the tokens. */
    protected final Consumer<Reader> source;
    /** Sink tokenstream, such as the outer tokenfilter decorating the chain. */
    protected final TokenStream sink;
    ...
    public TokenStreamComponents(final Consumer<Reader> source, final TokenStream result) {
      this.source = source;
      this.sink = result;
    }
    public TokenStreamComponents(final Tokenizer tokenizer, final TokenStream result) {
      this(tokenizer::setReader, result);
    }
    ...
    private void setReader(final Reader reader) {
      source.accept(reader);
    }
    public TokenStream getTokenStream() {
      return sink;
    }
  }
```

**要点**：

- `createComponents(fieldName)` 返回一条 token 链：`Tokenizer`（source）+ 末端 `TokenFilter`（sink）
- `tokenStream(field, reader)`：先 `initReader`（**CharFilter 链**）→ 复用或创建组件 → `setReader` → 返回 sink
- **复用**：`ReuseStrategy` 决定按字段/全局复用组件，避免每次查询重新 new 一堆对象；`GLOBAL_REUSE_STRATEGY` / `PER_FIELD_REUSE_STRATEGY`
- `normalize(field, text)`：只做字符级和规范化过滤，输出**单个** BytesRef，供 `wildcard`/`prefix`/`regexp` 等查询用
- 注意 `normalize` 与 `tokenStream` 的区别：`tokenStream` 会分词、产生多个 token；`normalize` 不切词，只做 `initReaderForNormalization` + `normalize` 的规范化，并要求恰好产出 1 个 token，否则抛异常——它用于把查询串变成"和索引里某个词项同形"的 BytesRef

```java
// lucene/core/src/java/org/apache/lucene/analysis/TokenStream.java
public abstract class TokenStream extends AttributeSource implements Closeable {
  ...
  public abstract boolean incrementToken() throws IOException;
  ...
  public void end() throws IOException {
    // no-op by default
  }
}
```

```java
// lucene/core/src/java/org/apache/lucene/analysis/TokenFilter.java
public abstract class TokenFilter extends TokenStream {
  /** The source of tokens for this filter. */
  protected final TokenStream input;

  protected TokenFilter(TokenStream input) {
    super(input);
    this.input = input;
  }
  ...
  @Override
  public void end() throws IOException {
    input.end();
  }
}
```

**TokenFilter 是"包装器"**：`new LowerCaseFilter(tokenizer)` 把 tokenizer 包起来；多个 filter 层层包装，最后返回最外层 sink。`incrementToken()` 负责"把属性从输入流搬过来并做处理"。

### 3.2 内置标准分词器：StandardAnalyzer 的链

```java
// lucene/core/src/java/org/apache/lucene/analysis/standard/StandardAnalyzer.java（节选）
  @Override
  protected TokenStreamComponents createComponents(final String fieldName) {
    final StandardTokenizer src = new StandardTokenizer();
    src.setMaxTokenLength(maxTokenLength);
    TokenStream tok = new LowerCaseFilter(src);
    tok = new StopFilter(tok, stopwords);
    return new TokenStreamComponents(
        r -> {
          src.setMaxTokenLength(StandardAnalyzer.this.maxTokenLength);
          src.setReader(r);
        },
        tok);
  }

  @Override
  protected TokenStream normalize(String fieldName, TokenStream in) {
    return new LowerCaseFilter(in);
  }
```

**`StandardAnalyzer` = `StandardTokenizer` + `LowerCaseFilter` + `StopFilter`**；`normalize` 只做小写（不做停用词/分词），所以 `prefix` 查询的规范化与写入一致。

```java
// lucene/core/src/java/org/apache/lucene/analysis/standard/StandardTokenizer.java（incrementToken 节选）
  @Override
  public final boolean incrementToken() throws IOException {
    clearAttributes();
    skippedPositions = 0;

    while (true) {
      int tokenType = scanner.getNextToken();

      if (tokenType == StandardTokenizerImpl.YYEOF) {
        return false;
      }

      if (scanner.yylength() <= maxTokenLength) {
        posIncrAtt.setPositionIncrement(skippedPositions + 1);
        scanner.getText(termAtt);
        final int start = scanner.yychar();
        offsetAtt.setOffset(correctOffset(start), correctOffset(start + termAtt.length()));
        typeAtt.setType(StandardTokenizer.TOKEN_TYPES[tokenType]);
        return true;
      } else
        // When we skip a too-long term, we still increment the
        // position increment
        skippedPositions++;
    }
  }
```

- `incrementToken()`：清空属性 → JFlex scanner 取下一个 token → 设置 `term`/`offset`/`positionIncrement`/`type` → 返回 true；EOF 返回 false
- **超长 token**（`> maxTokenLength`）跳过但 `skippedPositions++`，保持位置语义（默认 `DEFAULT_MAX_TOKEN_LENGTH = 255`）
- token 的 `positionIncrement` 决定位置；停用词/被跳过的词通过 `positionIncrement` 留"空位"（phrase 查询用）

- `LowerCaseFilter`：把 `CharTermAttribute` 转小写；`StopFilter`：删除停用词时把被删词的位置增量累加到下一个 token 上（`PositionIncrementAttribute`），所以 `"the quick"` 里 `the` 被删后，`quick` 的位置仍是 2，phrase 查询不会把 `the` 当成"不存在"

### 3.3 ES 侧：NamedAnalyzer 与 CustomAnalyzer

```java
// server/src/main/java/org/elasticsearch/index/analysis/NamedAnalyzer.java（节选）
    public NamedAnalyzer(String name, AnalyzerScope scope, Analyzer analyzer, int positionIncrementGap) {
        super(ERROR_STRATEGY);
        this.name = name;
        this.scope = scope;
        this.analyzer = analyzer;
        this.positionIncrementGap = positionIncrementGap;
        ...
    }
    ...
    @Override
    protected Analyzer getWrappedAnalyzer(String fieldName) {
        return this.analyzer;
    }

    @Override
    public int getPositionIncrementGap(String fieldName) {
        if (positionIncrementGap != Integer.MIN_VALUE) {
            return positionIncrementGap;
        }
        return super.getPositionIncrementGap(fieldName);
    }
```

- ES 用 `NamedAnalyzer` 包装 Lucene `Analyzer`：名字、作用域（索引/全局/内置）、`positionIncrementGap`（多值字段之间的位置间隔）
- `NamedAnalyzer` 继承 Lucene 的 `Analyzer`，`getWrappedAnalyzer` 返回真正的 analyzer

```java
// server/src/main/java/org/elasticsearch/index/analysis/CustomAnalyzer.java（createComponents / initReader 节选）
    @Override
    protected TokenStreamComponents createComponents(String fieldName) {
        Tokenizer tokenizer = this.tokenizerFactory().create();
        TokenStream tokenStream = tokenizer;
        for (TokenFilterFactory tokenFilter : tokenFilters()) {
            tokenStream = tokenFilter.create(tokenStream);
        }
        return new TokenStreamComponents(tokenizer, tokenStream);
    }

    @Override
    protected Reader initReader(String fieldName, Reader reader) {
        CharFilterFactory[] charFilters = charFilters();
        if (CollectionUtils.isEmpty(charFilters) == false) {
            for (CharFilterFactory charFilter : charFilters) {
                reader = charFilter.create(reader);
            }
        }
        return reader;
    }
```

**这就是"三段式"在 ES 的落地**：

- mapping 里 `analysis.analyzer.<name>`：`type: custom` + `char_filter`（可选）+ `tokenizer` + `filter`
- `CustomAnalyzer.createComponents`：`tokenizerFactory.create()` → 依次 `tokenFilter.create(tokenStream)`
- `initReader`：依次套 `CharFilterFactory.create(reader)`（顺序与配置一致）
- `position_increment_gap`：多值字段之间的位置增量，避免 phrase 跨值误匹配

```java
// server/src/main/java/org/elasticsearch/index/analysis/AnalysisRegistry.java（节选）
    public Analyzer getAnalyzer(String analyzer) throws IOException {
        AnalysisModule.AnalysisProvider<AnalyzerProvider<?>> analyzerProvider = this.prebuiltAnalysis.getAnalyzerProvider(analyzer);
        if (analyzerProvider == null) {
            AnalysisModule.AnalysisProvider<AnalyzerProvider<?>> provider = analyzers.get(analyzer);
            return provider == null ? null : cachedAnalyzer.computeIfAbsent(analyzer, (key) -> {
                try {
                    return provider.get(environment, key).get();
                } catch (IOException ex) {
                    throw new ElasticsearchException("failed to load analyzer for name " + key, ex);
                }
            });
        }
        return analyzerProvider.get(environment, analyzer).get();
    }
```

- `AnalysisRegistry` 维护 `charFilters`/`tokenFilters`/`tokenizers`/`analyzers` 的 provider 映射；`getAnalyzer(name)` 查预置或自定义，并**缓存**（`cachedAnalyzer`）
- 索引级 `IndexAnalyzers` 保存默认/搜索/各字段的 analyzer

### 3.4 词项字典：block tree + FST

E1 提过 block tree 和 FST，这里看 FST 怎么构建与查找：

```java
// lucene/core/src/java/org/apache/lucene/util/fst/FSTCompiler.java（节选）
  /**
   * Add the next input/output pair. The provided input must be sorted after the previous one
   * according to {@link IntsRef#compareTo}. ...
   */
  public void add(IntsRef input, T output) throws IOException {
    ...
    assert lastInput.length() == 0 || input.compareTo(lastInput.get()) >= 0
        : "inputs are added out of order lastInput=" + lastInput.get() + " vs input=" + input;
    ...
    // compare shared prefix length
    int pos1 = 0;
    int pos2 = input.offset;
    final int pos1Stop = Math.min(lastInput.length(), input.length);
    while (true) {
      if (pos1 >= pos1Stop || lastInput.intAt(pos1) != input.ints[pos2]) {
        break;
      }
      pos1++;
      pos2++;
    }
    final int prefixLenPlus1 = pos1 + 1;
```

```java
// FSTCompiler.java（Builder 的 suffixRAMLimitMB 注释节选）
     * The approximate maximum amount of RAM (in MB) to use holding the suffix cache, which enables
     * the FST to share common suffixes. ...
     * <p>Default = {@code 32.0} MB.
```

```java
// lucene/core/src/java/org/apache/lucene/util/fst/FST.java（节选）
  /**
   * Finds an arc leaving the incoming arc, replacing the arc in place. This returns null if the arc
   * was not found, else the incoming arc.
   */
  public Arc<T> findTargetArc(int labelToMatch, Arc<T> follow, Arc<T> arc, BytesReader in)
      throws IOException {
    ...
  }
```

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/blocktree/Lucene90BlockTreeTermsWriter.java（节选）
      final FSTCompiler<BytesRef> fstCompiler =
          new FSTCompiler.Builder<>(FST.INPUT_TYPE.BYTE1, outputs).build();
      ...
      fstCompiler.add(Util.toIntsRef(prefix, scratchIntsRef), new BytesRef(bytes, 0, bytes.length));
      ...
      index = FST.fromFSTReader(fstCompiler.compile(), fstCompiler.getFSTReader());
```

**FST 的几个关键点**：

- **输入必须有序**（`add` 断言 `input.compareTo(lastInput) >= 0`）——词项按字典序写入，才能共享前缀（`prefixLenPlus1`）
- **frontier + suffix cache**：边加边编译；`suffixRAMLimitMB` 默认 32MB，越大后缀共享越充分、FST 越接近最小；0 关闭后缀共享
- **固定长度弧优化**：`allowFixedLengthArcs` 等让节点弧用数组/二分/直接寻址编码（`ARCS_FOR_BINARY_SEARCH`、`ARCS_FOR_DIRECT_ADDRESSING`、`ARCS_FOR_CONTINUOUS`）
- **block tree 的 FST 存的是"块索引"**：每个块的首词（prefix）→ 该块在 `.tim`/`.tip` 中的偏移；块内是压缩后的词项字节（`DEFAULT_MIN_BLOCK_SIZE=25`、`DEFAULT_MAX_BLOCK_SIZE=48`）
- 查词：`TermsEnum.seekCeil/seekExact` → 用 FST 找到块 → 在块内扫描词项 → 得到 `TermState`（指向 postings）

---

## 四、关键流程

### 4.1 写入时的分析链路

```
IndexRequest → DocumentParser → FieldMapper (TextFieldMapper)
  → analyzer.tokenStream(field, value)
  → Tokenizer.incrementToken() → TokenFilter...incrementToken()
  → 每个 token 的 CharTermAttribute → FreqProxTermsWriterPerField.addTerm(termID, docID)
  → flush 时 Lucene90BlockTreeTermsWriter 建 FST 词典 + 写 postings
```

- ES 在 mapping 解析时确定字段的 `analyzer`（索引时）和 `search_analyzer`（查询时，默认等于 `analyzer`）
- 写入的 token 位置、偏移、类型都会进倒排（E1 的 `.pos`/`.pay`）
- `norms` 记录字段长度，用于 BM25（E6）

### 4.2 查询时的分析链路

```
match query:
  query string → field.searchAnalyzer().tokenStream(field, text)
  → 每个 token → TermQuery(term)
  → 组合成 BooleanQuery（OR/AND，按 operator）
term query:
  不做分析，直接按 BytesRef 查词项
prefix/wildcard/regexp:
  analyzer.normalize(field, text) → 单个 BytesRef，再做前缀/通配匹配
```

- **`match` 用 search_analyzer**；`term` 不用 analyzer（所以 `term: "Apple"` 对已小写的索引查不到）
- `match_phrase` 还要求 `position` 相邻（依赖 `PositionIncrementAttribute`）
- `multi_match` 会对每个字段用各自 analyzer

### 4.3 词项查找：FST 定位块 → 块内扫描

```
TermsEnum.seekExact("倒排")
  → 从 FST 根节点出发，逐字节 findTargetArc（或按块索引直接定位）
  → 找到块（block），读块内词项（共享前缀 + 后缀）
  → 匹配到词项 → 返回 TermState（docFreq、.doc 偏移等）
  → postings() → PostingsEnum
```

### 4.4 索引/查询 analyzer 不一致会怎样

ES 的 `TextFieldMapper` 在写入时调用字段的 `analyzer`，在查询时调用 `search_analyzer`（未配置则等于 `analyzer`）。`match`/`query_string` 走查询分析器；`term`/`prefix`/`wildcard` 不走。`_analyze` API 可以分别用 `field`（按 mapping）或 `analyzer`（按名字）验证；`_termvectors` 可以看某个文档最终写入的词项与位置，用来对齐"写入侧到底切成了什么"。


```json
// 写入：standard（小写、分词）
PUT /idx { "mappings": { "properties": { "title": { "type": "text", "analyzer": "standard" } } } }
// 查询：
GET /idx/_search { "query": { "term": { "title": "Hello" } } }  // 查不到：索引里是 hello
GET /idx/_search { "query": { "match": { "title": "Hello" } } } // 能查到：match 会用 standard 分词小写
```

- `term` 绕过 analyzer → 大小写/分词差异导致查不到
- `keyword` 字段配 `match`：整串作为一个词，只有完全相等才命中
- 同义词/停用词在写入和查询两端都要一致（或者查询时加同义词 filter）

---

## 五、设计取舍

### 5.1 CharFilter / Tokenizer / TokenFilter 分离

- 字符级处理（HTML 去标签、映射字符）放 `CharFilter`，因为它改的是"文本流"和偏移
- 切词放 `Tokenizer`，因为只有它知道"词边界"
- 归一化（小写、stem、同义词）放 `TokenFilter`，可自由组合
- 取舍：链式组合灵活，但**链的顺序影响结果**；每个 filter 都有开销

### 5.2 Analyzer 复用

- `ReuseStrategy` 复用 `TokenStreamComponents`，避免每次查询 new tokenizer/filter
- 代价：analyzer 不是线程安全的（组件被复用），Lucene 要求同一 analyzer 实例不能并发使用；ES 通过 per-thread 或同步保证
- `GLOBAL_REUSE_STRATEGY` 全局复用最快，但多字段时重置 reader 成本；`PER_FIELD_REUSE_STRATEGY` 按字段缓存

### 5.3 为什么 FST 比哈希表好

| | 哈希表 | FST（block tree 索引） |
|---|---|---|
| 等值查 | O(1) | O(词长) |
| 前缀/范围 | 不支持 | 支持（按字典序遍历） |
| 内存/磁盘 | 存全部词 + 指针，大 | 前缀/后缀共享，压缩小 |
| 写入 | 简单 | 要求有序、构建复杂 |

取舍：Lucene 要支持前缀查询、范围查询、词典压缩，FST 更合适；哈希表只适合纯等值查。

### 5.4 后缀缓存大小

- `suffixRAMLimitMB` 默认 32MB：越大越能共享后缀、FST 越小，但构建内存越高
- 设为 0 关闭后缀共享，FST 变大；设为 `POSITIVE_INFINITY` 保留全部后缀（最小 FST，但内存可能很高）
- 取舍：**构建内存 vs 索引体积**

### 5.5 分词粒度

- 中文按字切（StandardTokenizer）召回高但精度低、索引大；按词切（IK 等）精度高但需要词典/歧义处理
- 取舍：召回/精度/索引大小/词典维护成本

分词粒度还直接影响 FST 和 postings 的体积：按字切时词项数接近字符总数，词典和倒排都更大；按词切时词项数少、词典更依赖词表，但精度更高。所以选分词器不只是"准不准"，也是**索引体积与查询延迟**的取舍。

---

## 六、生产视角

### 6.1 看分词结果

```json
POST /my_index/_analyze
{ "field": "title", "text": "Elasticsearch 倒排索引" }

POST /my_index/_analyze
{ "analyzer": "standard", "text": "Hello World" }
```

返回每个 token 的 `token`、`start_offset`、`end_offset`、`position`、`type`——对应 Lucene 的属性。

### 6.2 mapping 配置

```json
PUT /my_index
{
  "settings": {
    "analysis": {
      "analyzer": {
        "my_analyzer": {
          "type": "custom",
          "tokenizer": "standard",
          "filter": ["lowercase", "stop"]
        }
      }
    }
  },
  "mappings": {
    "properties": {
      "title": { "type": "text", "analyzer": "my_analyzer", "search_analyzer": "my_analyzer" },
      "tag":   { "type": "keyword" }
    }
  }
}
```

- **`analyzer` 写入，`search_analyzer` 查询**；不一致时要显式确认
- `_mapping` 可查字段使用的 analyzer

### 6.3 常见坑

| 坑 | 说明 |
|---|---|
| 写入/查询 analyzer 不一致 | `term` vs `match`、`keyword` vs `text`、大小写/同义词差异 |
| 用 `match` 当子串匹配 | `match` 是分词后的词项匹配，不是 `LIKE '%x%'` |
| 停用词/同义词只配了一端 | 写入时删停用词、查询时没删，phrase 位置对不上 |
| 中文用 standard | 按字/连续块切，精度差；需要 IK 等分词器 |
| 以为 `_analyze` 就是索引行为 | `_analyze` 走指定 analyzer；实际字段看 mapping 的 `analyzer`/`search_analyzer` |
| FST 太大/构建慢 | 词项多、`suffixRAMLimitMB` 太大、分词粒度过细 |

### 6.4 对齐写入与查询的实操

1. `_analyze` 用字段名看写入侧结果；再用 `analyzer: search_analyzer` 看查询侧结果
2. 对比两边 token 是否一致（大小写、分词、停用词）
3. `_termvectors` 看某文档实际写入的词项和位置，确认没有意外分词
4. `term` 查不到时先确认索引里的真实词项，而不是盲目改 `match`

### 6.4 参数

| 参数 | 默认 | 作用 |
|---|---|---|
| `StandardAnalyzer.DEFAULT_MAX_TOKEN_LENGTH` | 255 | 超长 token 跳过 |
| `Lucene90BlockTreeTermsWriter.DEFAULT_MIN_BLOCK_SIZE` | 25 | 词典块最小词项数 |
| `Lucene90BlockTreeTermsWriter.DEFAULT_MAX_BLOCK_SIZE` | 48 | 词典块最大词项数 |
| `FSTCompiler.Builder.suffixRAMLimitMB` | 32.0 | 后缀缓存上限 |
| `position_increment_gap`（ES） | 0 | 多值字段位置间隔 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ES 的分词器是什么"

**及格**：
> 分词器把文本切成词项，ES 有 standard、keyword 等 analyzer，也可以自定义。

**良好**：
> 1. analyzer 三段式：CharFilter → Tokenizer → TokenFilter；Lucene 的 `Analyzer.createComponents` 返回一条 `TokenStream` 链
> 2. `StandardAnalyzer` = StandardTokenizer + LowerCaseFilter + StopFilter；`StandardTokenizer` 用 JFlex scanner 切词并设置 term/offset/position/type
> 3. ES 用 `NamedAnalyzer` 包装 Lucene Analyzer，`CustomAnalyzer` 按 mapping 配置创建 tokenizer + char_filter + filter
> 4. 写入用 `analyzer`，查询用 `search_analyzer`；`match` 会分析，`term` 不会
> 5. 词项字典用 block tree + FST；FST 共享前缀/后缀，`FSTCompiler.add` 要求词项有序，`suffixRAMLimitMB` 默认 32MB

**优秀**：
> 补充源码：
> - `Analyzer.tokenStream`：`reuseStrategy.getReusableComponents` → `initReader` → `createComponents`（首次）→ `setReader` → `getTokenStream`；`TokenStreamComponents` 有 `source`（Consumer<Reader>）和 `sink`（末端 TokenStream）
> - `TokenStream.incrementToken()`；`TokenFilter` 持有 `input` 并转发 `end/close/reset`
> - `StandardAnalyzer.createComponents`：`new StandardTokenizer()` → `new LowerCaseFilter(src)` → `new StopFilter(tok, stopwords)`
> - `StandardTokenizer.incrementToken`：`scanner.getNextToken()`；`yylength() > maxTokenLength` 时 `skippedPositions++`；`posIncrAtt.setPositionIncrement(skippedPositions + 1)`
> - `NamedAnalyzer`：`name/scope/analyzer/positionIncrementGap`；`getWrappedAnalyzer` 返回 `analyzer`
> - `CustomAnalyzer.createComponents`：`tokenizerFactory().create()` + 依次 `tokenFilter.create`；`initReader` 依次 `charFilter.create`
> - `AnalysisRegistry.getAnalyzer`：预置 → `analyzers` provider → `cachedAnalyzer.computeIfAbsent`
> - `FSTCompiler.add`：有序输入、共享前缀 `prefixLenPlus1`；`FSTCompiler.Builder.suffixRAMLimitMB` 默认 32.0
> - `FST.findTargetArc`；`Lucene90BlockTreeTermsWriter`：`DEFAULT_MIN_BLOCK_SIZE=25`、`DEFAULT_MAX_BLOCK_SIZE=48`、`fstCompiler.add(prefix, bytes)`、`FST.fromFSTReader`

### 7.2 追问："为什么写入和查询要用同一个 analyzer"

> 倒排里存的是写入时分词后的词项；查询时如果 analyzer 不同（大小写、分词、停用词、同义词），查询词项就对不上索引词项。`match` 用 `search_analyzer`（默认等于 `analyzer`），`term` 不走 analyzer。所以同一字段的写入/查询 analyzer 要一致，或者显式配置 `search_analyzer`。

### 7.3 追问："FST 是什么，为什么 Lucene 用它"

> FST 是有限状态转换器，把有序词项集合表示成共享前缀/后缀的自动机，字节格式紧凑。Lucene 的 block tree 用 FST 存块索引：查词先 FST 定位块，再块内扫描。相比哈希表，FST 支持前缀/范围查询、省空间；代价是查词要按字节走状态机、构建要求有序输入。

### 7.4 追问："`term` 查询和 `match` 查询的区别"

> `term` 直接按词项匹配、不做分析；`match` 先把查询串用字段的 analyzer（search_analyzer）分析成词项，再组成布尔查询。所以 `term` 对 `text` 字段要写"索引里实际存在的词"；`match` 适合自然语言查询。

### 7.5 追问："中文分词怎么做"

> 需要支持中文的分词器：Lucene 自带 `StandardTokenizer` 按 Unicode 规则切（中文常被切成单字/连续块），召回高但精度一般；生产中通常用 IK 等第三方分词插件，配合自定义词典。也可以按业务建多个字段（分词 + keyword）分别做检索和精确匹配。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| analyzer 三段式 | CharFilter → Tokenizer → TokenFilter；`Analyzer.createComponents` 返回 `TokenStreamComponents` |
| 标准链 | `StandardTokenizer` → `LowerCaseFilter` → `StopFilter`；`normalize` 只小写 |
| ES 封装 | `NamedAnalyzer`（name/scope/positionIncrementGap）；`CustomAnalyzer`（tokenizer + char_filter + filter） |
| 写入 vs 查询 | `analyzer` vs `search_analyzer`；`match` 分析，`term` 不分析 |
| FST | 有序输入、共享前缀/后缀、`suffixRAMLimitMB=32MB`；`FST.findTargetArc` |
| block tree | `DEFAULT_MIN_BLOCK_SIZE=25`、`DEFAULT_MAX_BLOCK_SIZE=48`；FST 存块索引 |
| token 属性 | term / offset / positionIncrement / type；超长 token 跳过并保留位置 |

下一篇：**E3 · Postings List 与 doc values**——倒排表编码、列式存储、为什么聚合需要 doc values。

---

*本文源码引用自 Elasticsearch 8.15.0（tag `v8.15.0`）与 Lucene 9.11.1（tag `releases/lucene/9.11.1`）的 `Analyzer.java`、`TokenStream.java`、`TokenFilter.java`、`StandardAnalyzer.java`、`StandardTokenizer.java`、`FST.java`、`FSTCompiler.java`、`Lucene90BlockTreeTermsWriter.java`、`NamedAnalyzer.java`、`CustomAnalyzer.java`、`AnalysisRegistry.java` 等。函数名以该版本为准。*
