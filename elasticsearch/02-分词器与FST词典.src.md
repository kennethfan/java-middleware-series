# Elasticsearch 源码深挖 ②/10 · 分词器与 FST 词典

**一条 match 查不到，未必是倒排没建——很可能是写入和查询用了不同的 analyzer。分词器不是"切字符串"，而是一条 CharFilter → Tokenizer → TokenFilter 的链；词项字典也不是哈希表，而是 block tree 加 FST：FST 把词项前缀/后缀共享，用很小的空间存下整本词典，查词时先定位块、再在块内找词。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第二篇（扩展篇）。E1 讲了倒排索引的"词项 → 文档列表"，这一篇讲**词项从哪来（analyzer）**、**词项字典怎么存（block tree + FST）**。
>
> **源码版本**：Elasticsearch **8.15.0**（tag v8.15.0，commit 1a77947f34deddb41af25e6f0ddb8e830159c179）+ Lucene **9.11.1**（tag releases/lucene/9.11.1，commit 0c087dfdd10e0f6f3f6faecc6af4415e671a9e69）。涉及 lucene/core/.../analysis/Analyzer.java、TokenStream.java、TokenFilter.java、analysis/standard/StandardAnalyzer.java、StandardTokenizer.java、util/fst/FST.java、FSTCompiler.java、codecs/lucene90/blocktree/Lucene90BlockTreeTermsWriter.java、org/elasticsearch/index/analysis/NamedAnalyzer.java、CustomAnalyzer.java、AnalysisRegistry.java 等。
>
> **注意**：总纲 E2 的锚点 FST.java 在 Lucene 9.11.1 中存在；但 analyzer 的实现要同时看 Lucene（Analyzer/StandardAnalyzer）和 ES（NamedAnalyzer/CustomAnalyzer/AnalysisRegistry），本文以真实文件为准。

---

## 一、先说人话：分词器是一条链

原始文本先在字符层做可选预处理，再切成 token，最后对 token 逐个做归一化：

1. **CharFilter（可选）**：对字符流做"字符级"改写，例如 HTML 去标签、字符映射。它输入 Reader、输出 Reader，并同步维护偏移；
2. **Tokenizer（必选）**：真正决定"词边界"，把字符流切成一个个 token；
3. **TokenFilter（可选）**：对 token 流做小写、停用词、同义词、词干提取等，可以叠加多个。

**三段的职责**：

| 段 | 抽象 | 输入 → 输出 |
|---|---|---|
| CharFilter | CharFilter extends Reader | 字符流 → 字符流（可改偏移） |
| Tokenizer | Tokenizer extends TokenStream | 字符流 → token 流 |
| TokenFilter | TokenFilter extends TokenStream | token 流 → token 流 |

**一个 token 带什么**：CharTermAttribute（词文本）、OffsetAttribute（起止偏移）、PositionIncrementAttribute（位置增量）、TypeAttribute（词类型）、PayloadAttribute（可选）。

**属性是怎么传的**：AttributeSource 是 token 的"属性容器"，TokenStream 和 TokenFilter 都继承它。Lucene 用**属性复用**（同一组 Attribute 实例在 token 之间复用，避免分配），filter 通过 `addAttribute(CharTermAttribute.class)` 拿到同一个属性对象，修改后就地生效。所以写自定义 TokenFilter 时，"取属性—改属性—调 input.incrementToken()"是固定套路。每个 token 迭代前调用 clearAttributes()，避免上一个 token 的残留值（例如 payload）污染下一个 token；多个 filter 之所以能串起来，是因为它们共享同一个 AttributeSource，后一个 filter 直接读前一个 filter 写进同一组属性的值。

**为什么不是"一个函数搞定"**：字符级改写要改偏移、切词要认词边界、token 级归一化要能任意组合——拆成三段后，CharFilter 负责"文本形态"，Tokenizer 负责"边界"，TokenFilter 负责"语义归一"，各自可替换、可叠加。代价是链的**顺序非常敏感**：先小写再同义词，和先同义词再小写，结果可能完全不同；CharFilter 若没有正确校正偏移，高亮会标错位置。

---

## 二、背景：为什么分词器是"索引和查询"共同的事

- 写入时：text 字段经过 analyzer → 得到 term → 写倒排
- 查询时：match 的查询串也经过**同一个 analyzer** → 得到 term → 查倒排
- **两边不一致 → 查不到**：写入时小写、查询时大写；写入时分词、查询时用 term 不分词；写入时用 keyword、查询用 match
- term / prefix / wildcard 查询**不走 analyzer**（它们是按"索引里的词项"直接匹配），所以常配合 keyword 或手工 analyzer
- 中文：Lucene 自带 StandardTokenizer 按 Unicode 规则切（中文往往按字/连续块），业务里常用 IK 等插件分词

**"查不到"的三种典型形状**：第一种是大小写或同义词不一致，term: "Hello" 对索引里的 hello 必然落空；第二种是边界不一致，写入用 standard 切成多个词，查询用 keyword 分析器把整句当一个词；第三种是 term 绕过 analyzer，直接拿原始字符串去查一个被分词过的字段。前两种看 _analyze 就能发现，第三种要意识到"查询语法本身决定了走不走 analyzer"。

**验证工具**：`POST /index/_analyze` 传入 field + text，直接看 token、position、offset、type；传 analyzer 则按名字指定分析器。前者验证 mapping 实际配置，后者验证某个分析器本身的行为，两者不能混用。

---

## 三、核心数据结构与类

![分词器与 FST 词典](02-分词器与FST词典-figs/fig1-analyzer-fst.png)

### 3.1 Lucene Analyzer：组件、复用与三段式

```java
// lucene/core/src/java/org/apache/lucene/analysis/Analyzer.java（节选）
protected abstract TokenStreamComponents createComponents(String fieldName);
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

**tokenStream 的固定顺序**：先向 ReuseStrategy 要可复用的 TokenStreamComponents；无论是否复用，都先做 initReader(fieldName, reader)——这一步把 CharFilter 链套在原始 Reader 外面；若没有现成组件就调用 createComponents(fieldName) 创建 Tokenizer+TokenFilter 链并登记；最后 setReader 把（可能已经被 CharFilter 包装的）Reader 交给 Tokenizer，返回末端 sink。**顺序不能颠倒**：CharFilter 必须在 createComponents 返回的 Tokenizer 之上包裹，setReader 再驱动整条链。

**TokenStreamComponents 的意义**：它同时持有 source（一个 Consumer&lt;Reader&gt;，把 Reader 灌进 Tokenizer）和 sink（末端 TokenStream，通常是最外层 TokenFilter）。复用时只换 Reader，不重建对象图；所以 setReader 轻量，但如果上一次分析没有消费完，必须先 reset()/close() 把链复位，否则残留状态会让下一次结果错乱。

**要点**：

- createComponents(fieldName) 返回一条 token 链：Tokenizer（source）+ 末端 TokenFilter（sink）
- **复用**：ReuseStrategy 决定按字段/全局复用组件，避免每次查询重新 new 一堆对象；GLOBAL_REUSE_STRATEGY / PER_FIELD_REUSE_STRATEGY 是两种内置策略
- normalize(field, text)：只做字符级和规范化过滤，输出**单个** BytesRef，供 wildcard/prefix/regexp 等查询用
- 注意 normalize 与 tokenStream 的区别：tokenStream 会分词、产生多个 token；normalize 不切词，只做 initReaderForNormalization + normalize 的规范化，并要求恰好产出 1 个 token，否则抛异常——它用于把查询串变成"和索引里某个词项同形"的 BytesRef
- **线程安全**：分析器持有可变的 TokenStream 组件，不能并发共享；ES 的 NamedAnalyzer/IndexAnalyzers 通过按线程或每次调用隔离使用来保证安全，自定义代码不要跨线程复用同一个 Analyzer 实例

TokenStream 的核心只有 incrementToken()（产生下一个 token，返回 false 表示结束）、reset()、end()、close()；TokenFilter 是包装器，持有 input 并把这些调用转发给上游，只有 incrementToken 在中间插入自己的处理逻辑。end() 用于收尾属性（例如最终 offset），close() 释放上游资源——过滤链的调用顺序是"外层进、内层出"。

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

**StandardAnalyzer = StandardTokenizer + LowerCaseFilter + StopFilter**；normalize 只做小写（不做停用词/分词），所以 prefix 查询的规范化与写入一致。为什么 normalize 不带 StopFilter？因为查询的是"词项前缀"，停用词规则是针对整词的，若在 normalize 阶段删词，用户输入的单个前缀可能被误删；而小写是字符级、对前缀安全的。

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
    } else {
      skippedPositions++;
    }
  }
}
```

- incrementToken()：清空属性 → JFlex scanner 取下一个 token → 设置 term/offset/positionIncrement/type → 返回 true；EOF 返回 false
- **超长 token**（&gt; maxTokenLength）跳过但 skippedPositions++，保持位置语义（默认 DEFAULT_MAX_TOKEN_LENGTH = 255）。下一次成功返回时，positionIncrement = skippedPositions + 1，所以"被跳过的词"在位置序列里仍然占位，不会被当作不存在；但如果你把 maxTokenLength 调大或调小，位置和 term 都会随之变化，写入/查询必须一致
- token 的 positionIncrement 决定位置；停用词/被跳过的词通过 positionIncrement 留"空位"（phrase 查询用）

**StopFilter 的细节**：删除停用词时把被删词的 positionIncrement 累加到下一个 token 上，所以 "the quick" 里 the 被删后，quick 的位置仍是 2，phrase 查询不会把 the 当成"不存在"。但这也意味着：如果写入时删了停用词、查询时没有删（或反之），位置序列和 term 集合都会不一致。LowerCaseFilter 只改 CharTermAttribute，不改变 position/offset；所以大小写差异只影响"词项能不能匹配上"，不影响短语位置。

### 3.3 ES 侧：NamedAnalyzer 与 CustomAnalyzer

```java
// server/src/main/java/org/elasticsearch/index/analysis/CustomAnalyzer.java（节选）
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

- mapping 里 analysis.analyzer.&lt;name&gt;：type: custom + char_filter（可选）+ tokenizer + filter
- CustomAnalyzer.createComponents：tokenizerFactory.create() → 依次 tokenFilter.create(tokenStream)，filter 的**书写顺序就是包装顺序**，第一个 filter 紧贴 tokenizer，最后一个成为 sink
- initReader：依次套 CharFilterFactory.create(reader)（顺序与配置一致）。注意这里是在 Reader 层从外到内套，配置的最后一个 CharFilter 会最靠近 Tokenizer；和 TokenFilter 的"第一个最靠近 Tokenizer"方向相反，配置时容易搞混
- position_increment_gap：多值字段之间的位置增量，避免 phrase 跨值误匹配。ES 的 NamedAnalyzer 保存 name、scope、被包装的 Lucene Analyzer 与 positionIncrementGap，getPositionIncrementGap 优先返回字段配置值，否则走父类默认；getWrappedAnalyzer 返回真正的 analyzer，这样 ES 的字段级配置（gap、scope）和 Lucene 的分析链可以解耦

**AnalysisRegistry 的职责**：维护 charFilters/tokenFilters/tokenizers/analyzers 的 provider 映射，getAnalyzer(name) 先查预置（prebuilt）分析器，再查自定义 provider，并用 cachedAnalyzer.computeIfAbsent 按名字缓存创建结果；若 provider 缺失返回 null。这样同一个 analyzer 名在索引创建/查询路径上只构建一次，避免重复创建工厂和词典。索引级再由 IndexAnalyzers 保存默认、搜索和各字段的 analyzer 实例。

```java
// server/src/main/java/org/elasticsearch/index/analysis/AnalysisRegistry.java（节选）
public Analyzer getAnalyzer(String analyzer) throws IOException {
  AnalysisModule.AnalysisProvider<AnalyzerProvider<?>> analyzerProvider =
      this.prebuiltAnalysis.getAnalyzerProvider(analyzer);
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

### 3.4 词项字典：block tree + FST

E1 提过 block tree 和 FST，这里看 FST 怎么构建与查找：

```java
// lucene/core/src/java/org/apache/lucene/util/fst/FSTCompiler.java（节选）
public void add(IntsRef input, T output) throws IOException {
  assert lastInput.length() == 0 || input.compareTo(lastInput.get()) >= 0
      : "inputs are added out of order lastInput=" + lastInput.get() + " vs input=" + input;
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
}
```

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/blocktree/Lucene90BlockTreeTermsWriter.java（节选）
public static final int DEFAULT_MIN_BLOCK_SIZE = 25;
public static final int DEFAULT_MAX_BLOCK_SIZE = 48;
final FSTCompiler<BytesRef> fstCompiler =
    new FSTCompiler.Builder<>(FST.INPUT_TYPE.BYTE1, outputs).build();
fstCompiler.add(Util.toIntsRef(prefix, scratchIntsRef), new BytesRef(bytes, 0, bytes.length));
```

**FST 的几个关键点**：

- **输入必须有序**（add 断言 input.compareTo(lastInput) &gt;= 0，非递减；相同输入连续出现时合并 output）——词项按字典序写入，才能共享前缀（prefixLenPlus1 计算与上一个输入的公共前缀长度，只把分叉后的部分压入 frontier）
- **frontier + suffix cache**：边加边编译；suffixRAMLimitMB 默认 32MB，越大后缀共享越充分、FST 越接近最小；0 关闭后缀共享。它限制的是构建期用于后缀去重的哈希表内存，不是最终索引体积
- **固定长度弧优化**：allowFixedLengthArcs 等让节点弧用数组/二分/直接寻址编码（ARCS_FOR_BINARY_SEARCH、ARCS_FOR_DIRECT_ADDRESSING、ARCS_FOR_CONTINUOUS），查弧时按 label 直接算或二分，避免线性扫
- **block tree 的 FST 存的是"块索引"**：每个块的首词（prefix）→ 该块在 .tim/.tip 中的偏移；块内是压缩后的词项字节（DEFAULT_MIN_BLOCK_SIZE=25、DEFAULT_MAX_BLOCK_SIZE=48）
- 查词：`TermsEnum.seekCeil/seekExact` → 用 FST 的 findTargetArc 沿字节走状态机找到块 → 在块内扫描词项 → 得到 TermState（指向 postings）
- **边界**：FST 找不到对应前缀或块内词项不匹配时，seekExact 返回 false；seekCeil 返回 NOT_FOUND 或 END，调用方据此停止遍历。FST 只保证"块定位"，块内的精确匹配仍要比较完整词项字节

![FST 定位块与块内查找的三条出口](02-分词器与FST词典-figs/fig3-fst-lookup.png)

---

## 四、关键流程

### 4.1 写入时的分析链路

写入侧的顺序是：`IndexRequest → DocumentParser → FieldMapper(TextFieldMapper) → analyzer.tokenStream(field, value) → Tokenizer/TokenFilter 的 incrementToken() → CharTermAttribute 取出词项 → FreqProxTermsWriterPerField.addTerm(termID, docID) → flush 时 Lucene90BlockTreeTermsWriter 建 FST 词典并写 postings`。分步看：

1. ES 在 mapping 解析时确定字段的 analyzer（索引时）和 search_analyzer（查询时，默认等于 analyzer）；
2. 写入一条文档时，TextFieldMapper 创建 tokenStream，反复 incrementToken() 取 token；
3. 每个 token 的 CharTermAttribute 转成 BytesRef，连同 position、offset 交给 FreqProxTermsWriterPerField.addTerm 累积；位置、偏移、类型都会进倒排（E1 的 .pos/.pay）；
4. flush 时按词项排序，Lucene90BlockTreeTermsWriter 写词典（block tree + FST）和 postings；norms 记录字段长度，用于 BM25（E6）。

### 4.2 查询时的分析链路

查询侧按查询类型分成三条路径：

| 查询 | 分析方式 | 产出的查询结构 |
|---|---|---|
| match | field.searchAnalyzer().tokenStream(field, text)，逐个 token | 每个 token 一个 TermQuery，再按 operator 组成 BooleanQuery（OR/AND） |
| term | 不做分析，直接按 BytesRef 查词项 | 单个 TermQuery |
| prefix/wildcard/regexp | analyzer.normalize(field, text) 得单个 BytesRef | 词项级模式匹配 |

关键差异：

- **match 用 search_analyzer**；term 不用 analyzer（所以 term: "Apple" 对已小写的索引查不到）
- match_phrase 还要求 position 相邻（依赖 PositionIncrementAttribute；停用词留下的位置空位会影响相邻判断）
- multi_match 会对每个字段用各自 analyzer；查询串会被分析多次，结果按字段合并
- prefix/wildcard/regexp 走 normalize 而非完整分析：因为它们是"词项级"模式匹配，不需要把查询串切成多个词；normalize 负责把大小写等字符级差异对齐

![写入与查询两条分析链路，以及不一致时的失败分支](02-分词器与FST词典-figs/fig2-analyze-flow.png)

### 4.3 词项查找：FST 定位块 → 块内扫描

1. TermsEnum.seekExact("倒排") 进入 FST，从根节点出发，逐字节调用 findTargetArc（或按固定长度弧直接寻址）匹配下一个字节；
2. 如果某个字节没有对应 arc，直接返回未命中——这是"词项不存在"的最快路径；
3. 字节走完后得到该前缀对应的块偏移，打开 block，读取块内共享前缀 + 各词项后缀；
4. 在块内（最多约 48 项）比较完整词项，命中则返回 TermState（docFreq、.doc 偏移等）；不命中则根据 seekCeil 语义返回下一个更大的词项；
5. 后续就是 E1 的 postings() → PostingsEnum。

### 4.4 索引/查询 analyzer 不一致会怎样

ES 的 TextFieldMapper 在写入时调用字段的 analyzer，在查询时调用 search_analyzer（未配置则等于 analyzer）。match/query_string 走查询分析器；term/prefix/wildcard 不走。_analyze API 可以分别用 field（按 mapping）或 analyzer（按名字）验证；_termvectors 可以看某个文档最终写入的词项与位置，用来对齐"写入侧到底切成了什么"。

一个具体例子：写入时字段用 standard（小写、分词），查询用 term 查 "Hello"，因为索引里实际存的是 hello，必然查不到；换成 match 查 "Hello"，查询侧 standard 把它小写成 hello，就能命中。若字段是 keyword 却用 match 查 "hello world"，整串作为一个词项，只有文档里恰好是 "hello world" 一个词时才命中。

- term 绕过 analyzer → 大小写/分词差异导致查不到
- keyword 字段配 match：整串作为一个词，只有完全相等才命中
- 同义词/停用词在写入和查询两端都要一致（或者查询时加同义词 filter）；只在一端配置，索引词项和查询词项就对不上

---

## 五、设计取舍

### 5.1 CharFilter / Tokenizer / TokenFilter 分离

- 字符级处理（HTML 去标签、映射字符）放 `CharFilter`，因为它改的是"文本流"和偏移
- 切词放 Tokenizer，因为只有它知道"词边界"
- 归一化（小写、stem、同义词）放 TokenFilter，可自由组合
- 取舍：链式组合灵活，但**链的顺序影响结果**；每个 filter 都有开销；用 CharFilter 还要维护 offset 映射，否则高亮偏移会错

### 5.2 Analyzer 复用

- ReuseStrategy 复用 TokenStreamComponents，避免每次查询 new tokenizer/filter
- 代价：analyzer 不是线程安全的（组件被复用），Lucene 要求同一 analyzer 实例不能并发使用；ES 通过 per-thread 或同步保证
- GLOBAL_REUSE_STRATEGY 全局复用最快，但多字段时重置 reader 成本；PER_FIELD_REUSE_STRATEGY 按字段缓存，字段多时占用更多对象但切换字段更省

### 5.3 为什么 FST 比哈希表好

| | 哈希表 | FST（block tree 索引） |
|---|---|---|
| 等值查 | O(1) | O(词长) |
| 前缀/范围 | 不支持 | 支持（按字典序遍历） |
| 内存/磁盘 | 存全部词 + 指针，大 | 前缀/后缀共享，压缩小 |
| 写入 | 简单 | 要求有序、构建复杂 |

取舍：Lucene 要支持前缀查询、范围查询、词典压缩，FST 更合适；哈希表只适合纯等值查。

### 5.4 后缀缓存大小

- suffixRAMLimitMB 默认 32MB：越大越能共享后缀、FST 越小，但构建内存越高
- 设为 0 关闭后缀共享，FST 变大；设为 POSITIVE_INFINITY 保留全部后缀（最小 FST，但内存可能很高）
- 取舍：**构建内存 vs 索引体积**。这是写入/合并期的代价，查询期不受这个参数影响

### 5.5 分词粒度

- 中文按字切（StandardTokenizer）召回高但精度低、索引大；按词切（IK 等）精度高但需要词典/歧义处理
- 取舍：召回/精度/索引大小/词典维护成本

分词粒度还直接影响 FST 和 postings 的体积：按字切时词项数接近字符总数，词典和倒排都更大；按词切时词项数少、词典更依赖词表，但精度更高。所以选分词器不只是"准不准"，也是**索引体积与查询延迟**的取舍；同时写入与查询必须使用同一套分词规则，否则粒度差异会直接变成召回缺失。

---

## 六、生产视角

### 6.1 看分词结果

调用 POST /my_index/_analyze，请求体传 {"field": "title", "text": "Elasticsearch 倒排索引"}；如果想验证某个分析器本身，则传 {"analyzer": "standard", "text": "Hello World"}。返回每个 token 的 token、start_offset、end_offset、position、type——对应 Lucene 的 CharTerm/Offset/Position/Type 四个属性。重点看三件事：token 的切分是否符合预期、position 是否因为停用词/超长 token 跳号、offset 是否能正确对应原文做高亮。

### 6.2 mapping 配置

典型配置是在索引 settings 的 analysis.analyzer 下定义一个 type: custom 的分析器：tokenizer: standard、filter: &#91;"lowercase", "stop"&#93;，可选 char_filter 数组；然后在 mappings 里把字段的 analyzer 和 search_analyzer 都指向它，例如 "title": {"type": "text", "analyzer": "my_analyzer", "search_analyzer": "my_analyzer"}，同时 "tag": {"type": "keyword"}。

- **analyzer 写入，search_analyzer 查询**；不一致时要显式确认，并在索引创建前定好（analyzer 变更通常需要重建索引）
- _mapping 可查字段使用的 analyzer；_analyze 用 field 验证实际生效的配置

### 6.3 常见坑

| 坑 | 说明 |
|---|---|
| 写入/查询 analyzer 不一致 | term vs match、keyword vs text、大小写/同义词差异 |
| 用 match 当子串匹配 | match 是分词后的词项匹配，不是 LIKE '%x%' |
| 停用词/同义词只配了一端 | 写入时删停用词、查询时没删，phrase 位置对不上 |
| 中文用 standard | 按字/连续块切，精度差；需要 IK 等分词器 |
| 以为 _analyze 就是索引行为 | _analyze 走指定 analyzer；实际字段看 mapping 的 analyzer/search_analyzer |
| FST 太大/构建慢 | 词项多、suffixRAMLimitMB 太大、分词粒度过细 |

### 6.4 对齐写入与查询的实操

1. _analyze 用字段名看写入侧结果；再用 analyzer: search_analyzer 看查询侧结果
2. 对比两边 token 是否一致（大小写、分词、停用词、position）
3. _termvectors 看某文档实际写入的词项和位置，确认没有意外分词
4. term 查不到时先确认索引里的真实词项，而不是盲目改 match

### 6.5 参数

| 参数 | 默认 | 作用 |
|---|---|---|
| StandardAnalyzer.DEFAULT_MAX_TOKEN_LENGTH | 255 | 超长 token 跳过 |
| Lucene90BlockTreeTermsWriter.DEFAULT_MIN_BLOCK_SIZE | 25 | 词典块最小词项数 |
| Lucene90BlockTreeTermsWriter.DEFAULT_MAX_BLOCK_SIZE | 48 | 词典块最大词项数 |
| `FSTCompiler.Builder.suffixRAMLimitMB` | 32.0 | 后缀缓存上限（构建期内存） |
| position_increment_gap（ES） | 0 | 多值字段位置间隔 |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："ES 的分词器是什么"

**及格**：
> 分词器把文本切成词项，ES 有 standard、keyword 等 analyzer，也可以自定义。

**良好**：
> 1. analyzer 三段式：CharFilter → Tokenizer → TokenFilter；Lucene 的 Analyzer.createComponents 返回一条 TokenStream 链
> 2. StandardAnalyzer = StandardTokenizer + LowerCaseFilter + StopFilter；StandardTokenizer 用 JFlex scanner 切词并设置 term/offset/position/type
> 3. ES 用 NamedAnalyzer 包装 Lucene Analyzer，CustomAnalyzer 按 mapping 配置创建 tokenizer + char_filter + filter
> 4. 写入用 analyzer，查询用 search_analyzer；match 会分析，term 不会
> 5. 词项字典用 block tree + FST；FST 共享前缀/后缀，FSTCompiler.add 要求词项有序，suffixRAMLimitMB 默认 32MB

**优秀**：
> 补充源码：
> - Analyzer.tokenStream：reuseStrategy.getReusableComponents → initReader → createComponents（首次）→ setReader → getTokenStream；TokenStreamComponents 有 source（Consumer<Reader>）和 sink（末端 TokenStream）
> - `TokenStream.incrementToken()`；TokenFilter 持有 input 并转发 end/close/reset
> - StandardAnalyzer.createComponents：new StandardTokenizer() → new LowerCaseFilter(src) → new StopFilter(tok, stopwords)
> - StandardTokenizer.incrementToken：scanner.getNextToken()；yylength() &gt; maxTokenLength 时 skippedPositions++；posIncrAtt.setPositionIncrement(skippedPositions + 1)
> - NamedAnalyzer：name/scope/analyzer/positionIncrementGap；getWrappedAnalyzer 返回 analyzer
> - CustomAnalyzer.createComponents：tokenizerFactory().create() + 依次 tokenFilter.create；initReader 依次 charFilter.create
> - AnalysisRegistry.getAnalyzer：预置 → analyzers provider → cachedAnalyzer.computeIfAbsent
> - FSTCompiler.add：有序输入、共享前缀 prefixLenPlus1；FSTCompiler.Builder.suffixRAMLimitMB 默认 32.0
> - FST.findTargetArc；Lucene90BlockTreeTermsWriter：DEFAULT_MIN_BLOCK_SIZE=25、DEFAULT_MAX_BLOCK_SIZE=48、fstCompiler.add(prefix, bytes)、FST.fromFSTReader

### 7.2 追问："为什么写入和查询要用同一个 analyzer"

> 倒排里存的是写入时分词后的词项；查询时如果 analyzer 不同（大小写、分词、停用词、同义词），查询词项就对不上索引词项。match 用 search_analyzer（默认等于 analyzer），term 不走 analyzer。所以同一字段的写入/查询 analyzer 要一致，或者显式配置 search_analyzer。

### 7.3 追问："FST 是什么，为什么 Lucene 用它"

> FST 是有限状态转换器，把有序词项集合表示成共享前缀/后缀的自动机，字节格式紧凑。Lucene 的 block tree 用 FST 存块索引：查词先 FST 定位块，再块内扫描。相比哈希表，FST 支持前缀/范围查询、省空间；代价是查词要按字节走状态机、构建要求有序输入。

### 7.4 追问："term 查询和 match 查询的区别"

> term 直接按词项匹配、不做分析；match 先把查询串用字段的 analyzer（search_analyzer）分析成词项，再组成布尔查询。所以 term 对 text 字段要写"索引里实际存在的词"；match 适合自然语言查询。

### 7.5 追问："中文分词怎么做"

> 需要支持中文的分词器：Lucene 自带 StandardTokenizer 按 Unicode 规则切（中文常被切成单字/连续块），召回高但精度一般；生产中通常用 IK 等第三方分词插件，配合自定义词典。也可以按业务建多个字段（分词 + keyword）分别做检索和精确匹配。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| analyzer 三段式 | CharFilter → Tokenizer → TokenFilter；Analyzer.createComponents 返回 TokenStreamComponents |
| 标准链 | StandardTokenizer → LowerCaseFilter → StopFilter；normalize 只小写 |
| ES 封装 | NamedAnalyzer（name/scope/positionIncrementGap）；CustomAnalyzer（tokenizer + char_filter + filter） |
| 写入 vs 查询 | analyzer vs search_analyzer；match 分析，term 不分析 |
| FST | 有序输入、共享前缀/后缀、suffixRAMLimitMB=32MB；FST.findTargetArc |
| block tree | DEFAULT_MIN_BLOCK_SIZE=25、DEFAULT_MAX_BLOCK_SIZE=48；FST 存块索引 |
| token 属性 | term / offset / positionIncrement / type；超长 token 跳过并保留位置 |

下一篇：**E3 · Postings List 与 doc values**——倒排表编码、列式存储、为什么聚合需要 doc values。

---

*本文源码引用自 Elasticsearch 8.15.0（tag v8.15.0）与 Lucene 9.11.1（tag releases/lucene/9.11.1）的 `Analyzer.java`、TokenStream.java、TokenFilter.java、StandardAnalyzer.java、StandardTokenizer.java、FST.java、FSTCompiler.java、Lucene90BlockTreeTermsWriter.java、NamedAnalyzer.java、CustomAnalyzer.java、AnalysisRegistry.java 等。函数名以该版本为准。*
