# Elasticsearch 源码深挖 ③/10 · Postings List 与 doc values

**postings 和 doc values 是两套方向相反的结构：postings 是 term → docID 的压缩列表，doc values 是 docID → value 的列存。筛选走向量，取值走列存——排序、聚合、脚本都靠它；text 字段没有列存，开 fielddata 相当于在内存里把倒排再"倒"成列存，代价很大。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第三篇（扩展篇）。E1 讲了倒排表"term → docID"，这一篇讲**postings 的跳转结构**，以及反向的 **doc values 列存**：编码、读取、为什么聚合必须用它。
>
> **源码版本**：Elasticsearch **8.15.0**（tag v8.15.0，commit 1a77947f34deddb41af25e6f0ddb8e830159c179）+ Lucene **9.11.1**（tag releases/lucene/9.11.1，commit 0c087dfdd10e0f6f3f6faecc6af4415e671a9e69）。涉及 codecs/BlockTermState.java、codecs/lucene99/Lucene99SkipWriter.java、index/DocValues.java、index/DocValuesType.java、codecs/lucene90/Lucene90DocValuesFormat.java、Lucene90DocValuesConsumer.java、Lucene90DocValuesProducer.java、org/elasticsearch/index/fielddata/FieldData.java、IndexFieldDataService.java、indices/fielddata/cache/IndicesFieldDataCache.java、search/fetch/subphase/FetchDocValuesPhase.java、indices/breaker/HierarchyCircuitBreakerService.java 等。
>
> **注意**：总纲 E3 的锚点 Lucene90PostingsFormat 在 Lucene 9.11.1 中已不存在；9.x 用 Lucene99PostingsFormat（E1 已讲），而 **doc values 的格式仍叫 Lucene90DocValuesFormat**。本文两者都用真实类名。

---

## 一、先说人话：两种结构，两个方向

| | postings（倒排） | doc values（列存） |
|---|---|---|
| 方向 | term → docID 列表 | docID → 字段值 |
| 解决的问题 | 哪些文档命中 | 每个文档的字段值是什么 |
| 访问方式 | 按词项遍历 docID | 按 docID 顺序取值 |
| 典型用途 | 全文检索、过滤、打分 | 排序、聚合、脚本、`docvalue_fields` |
| 存储 | .doc / .pos / .pay | .dvd（data）/ .dvm（meta） |

**一次查询的分工**：query 阶段用 postings 做筛选，得到 docID 集合（E1/E6）；sort/agg/fetch 阶段拿着这些 docID 去 doc values 取值。两套结构的交汇点是 **docID**：postings 产出 docID，doc values 按 docID 消费。这也解释了一个常见现象——"检索很慢"和"聚合很慢"通常不是同一个原因：前者卡在词典定位、多词归并和解码，后者卡在列存的解码、堆内存或 bucket 数量。

**为什么方向相反还要两套都存**：如果只有倒排，按文档取字段值就得扫所有词项；如果只有列存，按词找文档就得全表扫描。Lucene 用写放大（同一份字段值同时写倒排和列存，再加 _source）换取两类查询各自的最优访问路径。代价是磁盘、写入 CPU 和 merge 重写成本都上升，所以才有 index: false、doc_values: false 这类"按查询需求裁剪"的开关。

---

## 二、背景：为什么必须有 doc values

- 倒排表按 **词项** 组织：查"包含 倒排 的文档"很快；但"第 100 号文档的 price 是多少"很慢
- 排序/聚合/脚本要的是 **按 docID 顺序** 取字段值：列存天然适合（同一列连续存放、可压缩、可跳读）
- doc values 在**写入时**从字段值生成，随 segment 一起不可变（E4）
- ES 里 `keyword`、numeric、date 默认 doc_values: true；text 默认不支持 doc values，要在聚合时开 fielddata: true（内存结构，见 4.4）

**不可变带来的三个好处**：一是列存可以按"整列"设计压缩（delta/table/gcd/位打包），不必为单条记录更新预留空间；二是读取路径不需要加锁或处理并发修改，段内偏移可以提前算好、写进 .dvm；三是删除只需要额外的 liveDocs 位图，不需要原地改列存。代价是更新/删除的空间回收要等 merge——所以"频繁更新"和"大段不合并"会一起把磁盘和查询拖慢。

**ES 字段类型与 doc values 的默认关系**：keyword、numeric、date、ip、boolean、geo_point 默认建 doc values（doc_values: true）；text 不建；_source 是独立的原始 JSON。排序/聚合/脚本读的都是这些列存；如果字段只用于 _source 回显而不检索/聚合，可以 index: false + doc_values: false 省空间。注意 doc_values: false 并不会省掉 _source，只是关掉列存；index: false 只是关掉倒排。两个开关互相独立。

---

## 三、核心数据结构与入口

![Postings List 与 doc values](03-Postings与docvalues-figs/fig1-docvalues.png)

### 3.1 postings 的"跳"：BlockTermState 与 skip data

E1 讲了 BLOCK_SIZE=128 的块编码。块多了以后，advance(target) 不能从头解码，要靠 **skip data** 跳块：

```java
// lucene/core/src/java/org/apache/lucene/codecs/BlockTermState.java
public class BlockTermState extends OrdTermState {
  /** how many docs have this term */
  public int docFreq;
  /** total number of occurrences of this term */
  public long totalTermFreq;
  /** the term's ord in the current block */
  public int termBlockOrd;
  /** fp into the terms dict primary file (_X.tim) that holds this term */
  public long blockFilePointer;
}
```

**BlockTermState 是词典到 postings 的交接凭证**：docFreq 决定要不要走 skip、totalTermFreq 用于打分与位置块判断、termBlockOrd 是词项在块内的序号、blockFilePointer 指向词典主文件里这个词项的描述。Lucene99PostingsWriter 写完后还会把 docStartFP、posStartFP、payStartFP、skipOffset、singletonDocID 等填进去；读取端 postings() 拿着这些偏移直接 seek，不需要再查一次词典。

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene99/Lucene99SkipWriter.java（writeSkipData 节选）
protected void writeSkipData(int level, DataOutput skipBuffer) throws IOException {
  int delta = curDoc - lastSkipDoc[level];
  skipBuffer.writeVInt(delta);
  lastSkipDoc[level] = curDoc;
  skipBuffer.writeVLong(curDocPointer - lastSkipDocPointer[level]);
  lastSkipDocPointer[level] = curDocPointer;
  if (fieldHasPositions) {
    skipBuffer.writeVLong(curPosPointer - lastSkipPosPointer[level]);
    lastSkipPosPointer[level] = curPosPointer;
    skipBuffer.writeVInt(curPosBufferUpto);
    ...
  }
```

**skip data 的写入顺序与不变量**：每 128 个 doc 形成一个跳点；同一层里各跳点的 curDoc 递增，所以 delta = curDoc - lastSkipDoc&#91;level&#93; 用 VInt 存；文件指针也按差值存（curDocPointer - lastSkipDocPointer&#91;level&#93;），因为 postings 是顺序写的，指针只增不减。writeSkipData 只在 fieldHasPositions 时附带 .pos 指针与 posBufferUpto；有 payload/offset 时再写 .pay 指针。MultiLevelSkipListWriter 把跳点组织成多层：低层条目密、高层条目疏，advance 从最高层往下跳，最多 MAX_SKIP_LEVELS=10 层。

**什么时候写、什么时候不写**：只有 docFreq &gt; BLOCK_SIZE 的词项才写 skip（与 E1 一致），稀有词项直接顺序解码更省。skip data 里还带 **impacts**（competitive freq/norm），供 WAND / BlockMax WAND 打分时剪枝：如果某个块的最高可能得分都到不了 top-k，就整块跳过；advance(target) 则靠 skip 的 docID 差值直接定位目标块。**失败边界**：target 小于当前 doc 时 advance 不允许回退（反查会抛 IllegalArgumentException）；target 超过最后一个 doc 时返回 NO_MORE_DOCS。skip 只能往后跳，不能回退，这是所有文档迭代器的统一约定。

### 3.2 doc values 的六种类型

```java
// lucene/core/src/java/org/apache/lucene/index/DocValuesType.java
public enum DocValuesType {
  NONE,
  NUMERIC,          // 每个文档一个 long
  BINARY,           // 每个文档一个 byte[]
  SORTED,           // 去重后的 byte[] 字典 + 每文档 ordinal
  SORTED_NUMERIC,   // 每文档多个 long（已排序）
  SORTED_SET,       // 去重后的 byte[] 字典 + 每文档多个 ordinal
}
```

- **SINGLE 与 MULTI**：NUMERIC/BINARY/SORTED 是单值；SORTED_NUMERIC/SORTED_SET 是多值
- **ordinal**：多值字段存"值字典 + 每文档的 ordinal 列表"，字典去重后节省空间；单值 Sorted 也可以看作"字典 + ord"
- **Text 没有 doc values**：TextFieldMapper 不建列存，只能靠倒排检索；要聚合得开 fielddata

**读取入口的降级包装**：DocValues.getNumeric/getSorted/getSortedNumeric/getSortedSet 统一封装"字段在某个 segment 里到底用了哪种类型"。读多值字段时会自动"降级"包装：getSortedNumeric 若只有 NumericDocValues 就返回 singleton(single)；getSortedSet 若只有 SortedDocValues 就包装成单元素集合。这样做是为了让上层的聚合/排序代码只面对一种接口，不必在每个调用点判断单值还是多值。遍历方式有 nextDoc() / advance(target) / advanceExact(target)：前两者顺序推进，advanceExact(target) 判断"该 doc 有没有值"并直接定位，适合稀疏字段；没有值时不报错，返回 false。

### 3.3 物理格式：Lucene90DocValuesFormat

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/Lucene90DocValuesFormat.java（节选）
public final class Lucene90DocValuesFormat extends DocValuesFormat {
  public Lucene90DocValuesFormat() {
    super("Lucene90");
  }
  static final int NUMERIC_BLOCK_SHIFT = 14;
  static final int NUMERIC_BLOCK_SIZE = 1 << NUMERIC_BLOCK_SHIFT;
}
```

**.dvd 存数据，.dvm 存元数据**。.dvm 里每个字段一条记录：类型、偏移、长度、编码参数（minValue、gcd、bitsPerValue、table）、valuesOffset、valuesLength、jump table 偏移等。读取端先读 .dvm 建 NumericEntry，再按需 seek .dvd，所以"打开段"和"真正读值"是两件事，英文字段很多时打开段的元数据开销也要留意。

**Numeric 的编码策略**：

| 策略 | 触发条件 | 存储方式 |
|---|---|---|
| const | 全字段只有一个值 | 只在元数据存值，不写数据 |
| table | 唯一值 < 256 且位宽更小 | 查表 + 每文档索引位打包 |
| gcd | 所有值共享公约数（如日期、时间戳） | 存商 (v-min)/gcd |
| delta | 相对 min 的差值 | 差值位打包 |
| monotonic | 值单调递增（如 _doc 顺序、时间序列） | 存单调偏移，可跳读 |

- **分块**：NUMERIC_BLOCK_SHIFT=14，即 16384 个值一块，带 jump table 做 O(1) 定位；块太大则编码参数难以贴合局部数据，块太小则跳表开销大
- **Binary**：定长 / 变长（单调压缩地址）/ 前缀压缩（每 16 个值一组）
- **Sorted**：ordinal → 去重词项的字典（前缀压缩 Binary）+ 每文档 ordinal（Numeric 策略）
- **SortedSet / SortedNumeric**：值列表 + 每文档索引（多值时）

### 3.4 写入：Numeric 的编码选择

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/Lucene90DocValuesConsumer.java（节选）
final MinMaxTracker minMax = new MinMaxTracker();
long gcd = 0;
LongHashSet uniqueValues = ords ? null : new LongHashSet();
...
if (minMax.max != 0 && gcd != 1) {
  ...
}
if (uniqueValues != null
    && uniqueValues.size() < 256
    && DirectWriter.unsignedBitsRequired(uniqueValues.size() - 1)
        < DirectWriter.unsignedBitsRequired((max - min) / gcd)) {
  numBitsPerValue = DirectWriter.unsignedBitsRequired(uniqueValues.size() - 1);
  ...
} else {
  ...
  numBitsPerValue = DirectWriter.unsignedBitsRequired((max - min) / gcd);
  ...
}
meta.writeByte((byte) numBitsPerValue);
meta.writeLong(min);
meta.writeLong(gcd);
```

**写入顺序**：先按 docID 顺序扫描一遍，累计 min/max/numValues/gcd 与唯一值集合；再决定编码——table 的条件是"唯一值个数 < 256 且用 table 索引的位宽严格小于 (max-min)/gcd 的位宽"，否则退到 delta/gcd 位打包。**先统计后编码**意味着写入时每个字段多扫一遍（或边收集边统计），换来更小的位宽。gcd 初始为 0，遇到第一个值后取绝对值，之后与后续值求最大公约数；若最终 gcd 为 1 则退化为纯 delta。

真正落数据时，writeValuesSingleBlock 用 DirectWriter.getInstance(data, numValues, numBitsPerValue) 建写入器，对每个 doc 的每个值执行 `writer.add((v - min) / gcd)`；table 模式下改为 writer.add(encode.get(v))，最后 writer.finish() 收尾。

- **(v - min) / gcd** 之后用 DirectWriter 做**位打包**（定长 bit pack）；值多时按块走 writeValuesMultipleBlocks，每块单独选位宽，并写 jump table
- 元数据里写：bitsPerValue、min、gcd、数据偏移/长度、jump table 偏移
- Sorted 走 addSortedField：先写每文档 ordinal（Numeric 策略），再 addTermsDict 写去重词项字典（前缀压缩 Binary）
- **空值与缺失**：字段没值的文档不写值，用 docsWithField 位图/索引标记；多值字段另有 per-doc count。写端必须保证 numValues 与写入次数严格一致，否则读端按 valuesOffset/valuesLength 定位会错位

### 3.5 读取：元数据 + 还原

读端从 .dvm 读出 NumericEntry 的各字段，再根据 table 是否存在选择解码方式：

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/Lucene90DocValuesProducer.java（getNumeric 解码节选）
if (entry.table != null) {
  final long[] table = entry.table;
  return new DenseNumericDocValues(maxDoc) {
    @Override
    public long longValue() throws IOException {
      return table[(int) values.get(doc)];
    }
  };
} else if (entry.gcd == 1 && entry.minValue == 0) {
  return new DenseNumericDocValues(maxDoc) {
    @Override
    public long longValue() throws IOException {
      return values.get(doc);
    }
  };
} else {
  final long mul = entry.gcd;
  final long delta = entry.minValue;
  return new DenseNumericDocValues(maxDoc) {
    @Override
    public long longValue() throws IOException {
      return mul * values.get(doc) + delta;
    }
  };
}
```

- 读取就是写入的逆过程：**查表 → 或直接取值 → 或 values.get(doc) &#42; gcd + minValue**；values.get(doc) 来自 DirectWriter 的位解包
- 元数据读取顺序固定：docsWithFieldOffset、docsWithFieldLength、jumpTableEntryCount、denseRankPower、numValues、tableSize/table、gcd、valuesOffset、valuesLength、valueJumpTableOffset——读写顺序必须完全一致，这是二进制格式的基本约束
- denseRankPower / jump table 用于在"只有部分文档有值"时快速定位第 N 个有值的文档；稀疏字段因此不必解码中间缺失的文档
- doc values 随 segment 不可变；删文档后靠 liveDocs 过滤（E4）。**失败边界**：advanceExact(doc) 对无值文档返回 false，调用方不能读 longValue()；doc 只能前进不能后退；超出 maxDoc 会越界

![Numeric doc values 的编码选择与读取还原](03-Postings与docvalues-figs/fig3-numeric-encoding.png)

### 3.6 ES 侧：FieldData、缓存与 docvalue_fields

ES 的 MappedFieldType 把字段映射成 IndexFieldData；聚合、排序、脚本、docvalue_fields 都通过它拿 doc values：

```java
// server/src/main/java/org/elasticsearch/index/fielddata/IndexFieldDataService.java（节选）
public <IFD extends IndexFieldData<?>> IFD getFromBuilder(
    MappedFieldType fieldType, IndexFieldData.Builder builder) {
  final String fieldName = fieldType.name();
  IndexFieldDataCache cache;
  synchronized (this) {
    cache = fieldDataCaches.get(fieldName);
    if (cache == null) {
      String cacheType = indexSettings.getValue(INDEX_FIELDDATA_CACHE_KEY);
      if (FIELDDATA_CACHE_VALUE_NODE.equals(cacheType)) {
        cache = indicesFieldDataCache.buildIndexFieldDataCache(listener, index(), fieldName);
      } else if ("none".equals(cacheType)) {
        cache = new IndexFieldDataCache.None();
      } else {
        throw new IllegalArgumentException(...);
      }
      fieldDataCaches.put(fieldName, cache);
    }
  }
  return (IFD) builder.build(cache, circuitBreakerService);
}
```

**缓存的三层**：IndexFieldDataService 按字段名找/建 IndexFieldDataCache（受 index.fielddata.cache 设置控制，默认走节点级缓存或 none），IndicesFieldDataCache 管理节点级缓存与淘汰，最后 builder.build(cache, circuitBreakerService) 把断路器接上。indices.fielddata.cache.size 默认 -1（不按大小淘汰），indices.fielddata.cache.expire 默认 1 小时——也就是说**默认不会因为"缓存满了"自动腾地方**，容量主要靠断路器和手工清理兜底。

- **doc values 字段**（keyword/numeric/date）：SortedNumericIndexFieldData.load(context) 直接包装 DocValues.getSortedNumeric(reader, field)，**不占额外堆**（读的是 Lucene 的磁盘格式）
- **indices.fielddata.cache.size 默认 -1（不按大小淘汰）**；indices.fielddata.cache.expire 默认 1 小时；fielddata 占用由断路器限制（见 6.2）
- **FieldData.java** 提供转换工具：docsWithValue、toString、unwrapSingleton、castToLong / castToDouble、singleton 等——把 Lucene 各类 doc values 转成聚合/排序可用的 NumericDoubleValues/SortedBinaryDocValues
- **docvalue_fields 的读取入口**：FetchDocValuesPhase 遍历请求里的 FieldAndFormat，用 searchExecutionContext.getFieldType 找字段类型（找不到就直接跳过该字段），再创建 DocValueFetcher 包装 IndexFieldData，放进 DocValueField；真正取数发生在 fetch 阶段。排序和聚合用的是 IndexFieldData/ValuesSource，底层同样是 DocValues.getXxx，不是倒排

---

## 四、关键流程

### 4.1 写入：doc values 怎么生成

1. 文档的字段值先由对应 &#42;DocValuesWriter 收集，按 docID 顺序记录；单值字段每 doc 一个值，多值字段收集"值列表 + 每文档索引"；
2. 扫描统计 min/max/numValues/gcd/唯一值数量，按 3.4 的规则选 table / delta / gcd / const / monotonic；
3. Lucene90DocValuesConsumer 在 flush 时用 DirectWriter 位打包写入 .dvd，同时把 NumericEntry 写进 .dvm；Sorted&#42; 先 addSortedField 写 ordinals，再 addTermsDict 写去重字典；
4. 和 postings 一样，doc values 也是 **segment 级不可变**，合并时按段合并重写（E4）。

**失败/边界**：写端要求值按 docID 非递减出现，乱序会被断言/异常拦截；同一 doc 多值必须有序（SortedNumeric/SortedSet 语义要求），否则 ordinals 或二分查找假设被破坏。字段在所有文档都没值时，元数据里 numValues=0，读取端仍需能构造空迭代器并让 advanceExact 返回 false，而不是 NPE。

### 4.2 读取：排序/聚合为什么快

1. 每个 segment 用 `DocValues.getNumeric(reader, "price")` 拿到迭代器；
2. 按 docID 顺序 nextDoc() / advanceExact() 推进，values.get(doc) 位解包后还原成原始值；
3. 聚合组件把值喂给 ValuesSource，排序组件把值放进优先队列，最后在 coordinating 层合并各分片结果。

- **连续存储**：一列值紧挨着放，位打包后一个 64 位字装多个值，顺序读对 CPU cache 友好
- **压缩**：gcd/table/delta 把 8 字节的 long 压到 1~3 字节
- **按 docID 顺序**：聚合/排序天然要顺序扫；不要随机跳。SortedDocValues 的字典本身是有序的，所以 terms 聚合可以按 ordinal 顺序产出桶，桶的顺序就是字典序

![一次聚合查询：postings 筛出 docID，doc values 取值，text 字段的另一条分支](03-Postings与docvalues-figs/fig2-agg-flow.png)

### 4.3 排序与聚合：为什么不能只用 postings

- 排序：按 price 升序 → 需要每个文档的 price；postings 只能"按词找文档"，无法"按文档找值"
- 聚合：terms 桶/avg/sum → 同样需要按 docID 取值
- **例外**：terms 聚合基于倒排也能做（value_count 等），但 ES/Lucene 的聚合实现统一走 doc values / fielddata 的 ValuesSource，因为要支持多值、脚本、missing 等语义
- **过滤也能用 doc values**：Lucene 有 IndexOrDocValuesQuery，对"范围/等值"查询可在索引路径和 doc values 路径间按成本选择——倒排适合高选择性筛选，doc values 适合低选择性/大范围扫描

### 4.4 Text 聚合：fielddata 是把倒排"倒"成列存

text 字段默认没有 doc values。要聚合/排序必须开 fielddata: true：

```java
// server/src/main/java/org/elasticsearch/index/fielddata/plain/PagedBytesIndexFieldData.java（loadDirect 节选）
Terms terms = reader.terms(getFieldName());
final PagedBytes bytes = new PagedBytes(15);
TermsEnum termsEnum = estimator.beforeLoad(terms);
try (OrdinalsBuilder builder = new OrdinalsBuilder(reader.maxDoc(), acceptableTransientOverheadRatio)) {
  PostingsEnum docsEnum = null;
  for (BytesRef term = termsEnum.next(); term != null; term = termsEnum.next()) {
    final long termOrd = builder.nextOrdinal();
    termOrdToBytesOffset.add(bytes.copyUsingLengthPrefix(term));
    docsEnum = termsEnum.postings(docsEnum, PostingsEnum.NONE);
    for (int docId = docsEnum.nextDoc(); docId != DocIdSetIterator.NO_MORE_DOCS; docId = docsEnum.nextDoc()) {
      builder.addDoc(docId);
    }
  }
  PagedBytes.Reader bytesReader = bytes.freeze(true);
  final Ordinals ordinals = builder.build();
}
```

**执行顺序**：拿字段的 Terms → 遍历每个词项（字典序）→ 给词项分配 ordinal、把词项字节拷进 PagedBytes → 用 termsEnum.postings(..., PostingsEnum.NONE) 取该词项的 docID 列表（只要 docID，不要 freq/pos）→ 对每个 doc 调 builder.addDoc(docId) 把"doc → termOrd"写进 Ordinals。本质是把倒排"转置"成列存：从"词项 → doc 列表"变成"doc → 词项 ord 列表"。

- 结果常驻 **JVM 堆**，由 indices.fielddata.cache 与 fielddata 断路器管理；这就是"text 聚合很贵"的源码原因
- **失败边界**：堆增长可能触发 fielddata 断路器（默认 40%）抛 CircuitBreakingException，而不是 OOM；如果字段基数极高，OrdinalsBuilder 的构建本身就可能非常慢，请求超时先于断路器触发；fielddata 不能跨查询复用为 doc values，也不会落盘
- **优先用 keyword 字段或 .keyword 子字段** 做聚合；text 的 fielddata 只用于确实无法改 mapping 的兜底

### 4.5 docvalue_fields 与 _source 的区别

- _source：原始 JSON，可完整取回，但需要 SourceLookup 解析；取单个字段也要解析整段 JSON
- docvalue_fields：从列存直接取字段值，快、支持格式（date/ip 等），但拿不到原始 _source 的全部内容、不支持 _source 过滤的元数据
- fields API / 脚本字段也可以读取 doc values；stored_fields 则是 stored fields，不是 doc values（只有显式 store: true 的字段才有）

---

## 五、设计取舍

### 5.1 postings vs doc values

| | postings | doc values |
|---|---|---|
| 压缩维度 | docID 差值 + freq/pos | 值域（min/gcd/table）+ 位打包 |
| 适合 | 词项筛选、打分 | 按 doc 取值、排序、聚合 |
| 空间 | 词项多则大 | 字段多则大 |
| 访问 | 按词项迭代 | 随机/顺序 access by docID |

**两者都要建**：一份数据，倒排 + 列存 + _source（E1），写放大换查询性能。

### 5.2 为什么不用 postings 做聚合

- 聚合要"每个文档的字段值"，postings 是"每个词项的文档列表"，方向相反
- 想用 postings 算 avg/sum，只能对每个值倒着找、再统计，代价不可控；列存顺序扫一遍即可
- 只有"按词项分组计数"这种天然按词项组织的聚合，理论上可以复用倒排；但那样要另写一套支持多值/脚本/missing 的实现，Lucene/ES 选择统一接口

### 5.3 编码选择

- table：唯一值少（< 256）时最优
- gcd：日期/时间戳等有公约数时能省位宽
- delta：值域集中在 min 附近时最优
- monotonic：递增序列（如 _doc 排序/时间序列）
- 代价：每个编码分支都要解码判断，代码复杂；写入时多一次扫描统计。编码选择是"按字段/按块"决定的，同一列不同块可能用不同位宽，所以读取必须依赖 .dvm 的元数据而不是猜测

### 5.4 fielddata 的代价

- text 的 fielddata 是 **堆内存** 结构，不是磁盘列存；高基数字段会吃爆堆
- 默认 fielddata=false 就是保护；开之前先算基数和字段值长度
- 断路器（6.2）只能兜底，不能解决容量规划问题；而且断路器触发时是**当前请求失败**，不是"自动降级成不用 fielddata"
- fielddata 的构建发生在查询期，首查可能很慢；缓存被清理后要重新构建

### 5.5 不可变与更新

- doc values 和 postings 一样随 segment 不可变；更新 = 标记删除 + 新文档（E4）
- 删文档不会立刻释放列存空间，靠 merge 合并回收；`indices.fielddata.cache` 只影响 fielddata，不影响 doc values 磁盘占用
- Lucene 另有 DocValuesFieldUpdates 段内更新文件，可在不重写整段时更新部分 doc values；但 ES 的普通 update 仍是 delete + add，复杂度和 merge 成本由段文件承担

---

## 六、生产视角

### 6.1 mapping 设计

在设计 mapping 时，可以把字段按用途分三类：price 用 double（默认 index: true、doc_values: true）；tag 用 keyword（默认建倒排与列存）；title 用 text（建倒排、不建 doc values）；另可加 title_kw 作为 keyword 子字段专供排序/聚合；对只回显的 raw 字段设 keyword + index: false + doc_values: false。

- keyword / numeric / date：默认 index: true、doc_values: true
- text：建倒排，**不建 doc values**；聚合用 keyword 子字段或 fielddata: true
- doc_values: false：不建列存（省空间，但排序/聚合/脚本不可用）
- index: false：不建倒排（省空间，但只能靠 _source 取）

### 6.2 断路器默认值（8.15.0）

| 配置 | 值 | 说明 |
|---|---|---|
| indices.breaker.fielddata.limit | 40% | fielddata（text 聚合内存） |
| indices.breaker.request.limit | 60% | 请求级（bucket 等） |
| indices.breaker.total.limit | 95% | use_real_memory=true（默认）；否则 70% |
| indices.breaker.fielddata.overhead | 1.03 | 估算系数 |

- 超过会抛 CircuitBreakingException（Data too large）；GET _nodes/stats/breaker 可看
- indices.fielddata.cache.size 默认 -1（不按大小淘汰），容量主要靠断路器与 `_cache/clear?fielddata=true` 控制；把 fielddata.limit 调小可以让超限更早失败，避免拖垮节点
- _cache/clear?fielddata=true 清 fielddata 缓存（不是 doc values）；清理后下一次聚合会重新从倒排构建，延迟会尖刺

### 6.3 常用排查

- 验证一个查询：GET /my_index/_search，请求体带 "sort": &#91;{"price": "asc"}&#93;、"aggs": {"by_tag": {"terms": {"field": "tag"}}}、"docvalue_fields": &#91;"price"&#93;
- 聚合报 Fielddata is disabled on text fields → 改用 keyword，或在 mapping 开 fielddata: true
- profile: true 看 aggregation / fetch 阶段耗时；_nodes/stats/breaker 看是否触发断路器
- GET /my_index/_field_usage_stats（8.x）可看各字段的 doc values 占用

### 6.4 常见坑

| 坑 | 说明 |
|---|---|
| text 上做 terms 聚合 | 默认报错；强行开 fielddata 吃堆、易被断路器打断 |
| 以为 doc_values: false 不影响聚合 | 关闭后排序/聚合/脚本都不可用，只能走 _source 或脚本字段 |
| 高基数 keyword 聚合 | 桶数爆炸；用 composite/search_after 分页，或先裁剪 |
| 乱用 _source 代替 docvalue_fields | _source 是原始 JSON，解析成本高；取单字段优先 doc values |
| 更新频繁的字段 | segment 不可变 + merge 重写，doc values 也会被重写（E4） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："doc values 是什么，为什么聚合用它"

**及格**：
> doc values 是列式存储，按文档存字段值，ES 的排序和聚合都靠它。

**良好**：
> 1. Lucene 存两套结构：postings（term → docID）用于检索；doc values（docID → value）用于按文档取值
> 2. doc values 类型：NUMERIC / BINARY / SORTED / SORTED_NUMERIC / SORTED_SET；按字段是单值还是多值选
> 3. 物理格式：.dvd 数据 + .dvm 元数据，类 Lucene90DocValuesFormat；Numeric 用 delta/table/gcd/monotonic/const + 位打包，Sorted 用"字典 + 每文档 ordinal"
> 4. 写入时按 docID 收集值、做统计压缩；读取时 DocValues.getNumeric(reader, field) 顺序/随机取
> 5. text 默认不建 doc values，聚合要开 fielddata（内存结构，遍历倒排构建 ordinals），代价大

**优秀**：
> 补充源码：
> - BlockTermState：docFreq、totalTermFreq、termBlockOrd、blockFilePointer
> - Lucene99SkipWriter.writeSkipData：每 128 doc 存 skip；docID 差值 + doc/pos/pay 指针差值 + impacts（CompetitiveImpactAccumulator）
> - DocValuesType：NONE / NUMERIC / BINARY / SORTED / SORTED_NUMERIC / SORTED_SET
> - `DocValues.getNumeric/getSorted/getSortedNumeric/getSortedSet`；advanceExact
> - Lucene90DocValuesFormat：codec 名 Lucene90；.dvd/.dvm；NUMERIC_BLOCK_SHIFT=14（16384）；Numeric 五种策略
> - Lucene90DocValuesConsumer.addNumericField：MinMaxTracker 算 min/max/space；gcd、uniqueValues 选 table/delta；DirectWriter 位打包 (v-min)/gcd
> - Lucene90DocValuesProducer.readNumeric：docsWithFieldOffset、jumpTableEntryCount、tableSize、gcd、minValue、valuesOffset；getNumeric 解码 table / values.get(doc)&#42;gcd+minValue
> - Lucene90DocValuesConsumer.addSortedField：先写 ordinals，再 addTermsDict
> - ES：IndexFieldDataService.getForField → getFromBuilder → builder.build(cache, circuitBreakerService)；IndicesFieldDataCache（indices.fielddata.cache.size 默认 -1，expire 默认 1h）
> - FieldData.docsWithValue / toString / castToLong；FetchDocValuesPhase 用 DocValueFetcher 处理 docvalue_fields
> - PagedBytesIndexFieldData.loadDirect：遍历 terms + postings 构建 Ordinals + PagedBytes
> - 断路器：fielddata 40%、request 60%、total 95%（真实内存用量）或 70%；overhead 1.03

### 7.2 追问："postings 和 doc values 有什么区别"

> postings 是 term → docID 列表，按词项组织，用于检索/过滤/打分；doc values 是 docID → 字段值，按列存，用于排序/聚合/脚本。两者都要建，方向相反、访问模式相反。

### 7.3 追问："为什么 text 字段不能直接聚合"

> text 分词后一个文档有多个词项，Lucene 没有为 text 建 doc values（磁盘列存）；ES 默认 fielddata: false。要在 text 上聚合必须把 inverted index 在内存里转成 ordinals（PagedBytesIndexFieldData），占堆、高基数时易触发断路器。正确做法是加 keyword 子字段或改 mapping。

### 7.4 追问："doc values 怎么压缩"

> Numeric 先算 min/max/gcd/唯一值：唯一值 <256 用 table，否则 (v-min)/gcd 再 DirectWriter 位打包；单调值可走 monotonic；Binary 用定长/变长/前缀压缩；Sorted 存去重字典 + 每文档 ordinal。块大小 16384 带 jump table。

### 7.5 追问："更新/删除文档时 doc values 怎么办"

> segment 不可变：更新 = 旧文档标记删除 + 新文档写入新 segment；删除只是 liveDocs 过滤；doc values 磁盘空间要等 merge 合并 segment 时重写回收。这也是频繁更新要控制 segment 数量、避免大段不可合并的原因（E4）。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 方向 | postings：term → docID；doc values：docID → value |
| postings 跳转 | BlockTermState + skip data（每 128 doc，多层跳表、指针差值、impacts） |
| 类型 | NUMERIC / BINARY / SORTED / SORTED_NUMERIC / SORTED_SET |
| 物理 | .dvd + .dvm；Lucene90DocValuesFormat；Numeric 块 16384 |
| 压缩 | delta / table / gcd / monotonic / const + DirectWriter 位打包 |
| 读取 | DocValues.getNumeric/getSorted/getSortedNumeric/getSortedSet；advanceExact |
| ES | IndexFieldDataService → IndexFieldDataCache；docvalue_fields 走 FetchDocValuesPhase |
| text 聚合 | fielddata: true 才可，内存构建 Ordinals + PagedBytes，默认关闭 |
| 断路器 | fielddata 40% / request 60% / total 95%（真实内存） |

下一篇：**E4 · segment 不可变与 merge 策略**——为什么段一旦写完就不改、TieredMergePolicy 怎么挑段。

---

*本文源码引用自 Elasticsearch 8.15.0（tag v8.15.0）与 Lucene 9.11.1（tag releases/lucene/9.11.1）的 `BlockTermState.java`、Lucene99SkipWriter.java、DocValues.java、DocValuesType.java、Lucene90DocValuesFormat.java、Lucene90DocValuesConsumer.java、Lucene90DocValuesProducer.java、FieldData.java、IndexFieldDataService.java、IndicesFieldDataCache.java、SortedNumericIndexFieldData.java、PagedBytesIndexFieldData.java、FetchDocValuesPhase.java、HierarchyCircuitBreakerService.java。函数名以该版本为准。*
