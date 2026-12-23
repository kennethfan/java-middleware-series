# Elasticsearch 源码深挖 ③/10 · Postings List 与 doc values

**postings 和 doc values 是两套方向相反的结构：postings 是 term → docID 的压缩列表，doc values 是 docID → value 的列存。筛选走向量，取值走列存——排序、聚合、脚本都靠它；text 字段没有列存，开 fielddata 相当于在内存里把倒排再"倒"成列存，代价很大。**

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Elasticsearch 子系列第三篇（扩展篇）。E1 讲了倒排表"term → docID"，这一篇讲**postings 的跳转结构**，以及反向的 **doc values 列存**：编码、读取、为什么聚合必须用它。
>
> **源码版本**：Elasticsearch **8.15.0**（tag `v8.15.0`，commit `1a77947f34deddb41af25e6f0ddb8e830159c179`）+ Lucene **9.11.1**（tag `releases/lucene/9.11.1`，commit `0c087dfdd10e0f6f3f6faecc6af4415e671a9e69`）。涉及 `codecs/BlockTermState.java`、`codecs/lucene99/Lucene99SkipWriter.java`、`index/DocValues.java`、`index/DocValuesType.java`、`codecs/lucene90/Lucene90DocValuesFormat.java`、`Lucene90DocValuesConsumer.java`、`Lucene90DocValuesProducer.java`、`org/elasticsearch/index/fielddata/FieldData.java`、`IndexFieldDataService.java`、`indices/fielddata/cache/IndicesFieldDataCache.java`、`search/fetch/subphase/FetchDocValuesPhase.java`、`indices/breaker/HierarchyCircuitBreakerService.java` 等。
>
> **注意**：总纲 E3 的锚点 `Lucene90PostingsFormat` 在 Lucene 9.11.1 中已不存在；9.x 用 `Lucene99PostingsFormat`（E1 已讲），而 **doc values 的格式仍叫 `Lucene90DocValuesFormat`**。本文两者都用真实类名。

---

## 一、先说人话：两种结构，两个方向

| | postings（倒排） | doc values（列存） |
|---|---|---|
| 方向 | term → docID 列表 | docID → 字段值 |
| 解决的问题 | 哪些文档命中 | 每个文档的字段值是什么 |
| 访问方式 | 按词项遍历 docID | 按 docID 顺序取值 |
| 典型用途 | 全文检索、过滤、打分 | 排序、聚合、脚本、`docvalue_fields` |
| 存储 | `.doc` / `.pos` / `.pay` | `.dvd`（data）/ `.dvm`（meta） |

**一次查询的分工**：

```
query 阶段：postings 做筛选 → 得到 docID 集合（E1/E6）
sort/agg/fetch 阶段：按 docID 去 doc values 取值
```

---

## 二、背景：为什么必须有 doc values

- 倒排表按 **词项** 组织：查"包含 倒排 的文档"很快；但"第 100 号文档的 price 是多少"很慢
- 排序/聚合/脚本要的是 **按 docID 顺序** 取字段值：列存天然适合（同一列连续存放、可压缩、可跳读）
- doc values 在**写入时**从字段值生成，随 segment 一起不可变（E4）
- ES 里 `keyword`、numeric、date 默认 `doc_values: true`；`text` 默认不支持 doc values，要在聚合时开 `fielddata: true`（内存结构，见 4.4）

**ES 字段类型与 doc values 的默认关系**：`keyword`、numeric、`date`、`ip`、`boolean`、`geo_point` 默认建 doc values（`doc_values: true`）；`text` 不建；`_source` 是独立的原始 JSON。排序/聚合/脚本读的都是这些列存；如果字段只用于 `_source` 回显而不检索/聚合，可以 `index: false` + `doc_values: false` 省空间。

---

## 三、核心数据结构与入口

![Postings List 与 doc values](03-Postings与docvalues-figs/fig1-docvalues.png)

### 3.1 postings 的"跳"：BlockTermState 与 skip data

E1 讲了 `BLOCK_SIZE=128` 的块编码。块多了以后，`advance(target)` 不能从头解码，要靠 **skip data** 跳块：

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
  ...
}
```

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
      if (fieldHasPayloads) {
        skipBuffer.writeVInt(curPayloadByteUpto);
      }
      if (fieldHasOffsets || fieldHasPayloads) {
        skipBuffer.writeVLong(curPayPointer - lastSkipPayPointer[level]);
        lastSkipPayPointer[level] = curPayPointer;
      }
    }
    ...
  }
```

- **`BlockTermState`** 记住词项的 `docFreq`、`totalTermFreq`、词典块内的 `termBlockOrd`，以及词典块文件指针；`postings()` 直接从这里跳到 postings 数据
- **skip data**：每 128 个 doc 记一条，多层跳表（`MultiLevelSkipListWriter`）支持跳过多个块；存的是 docID 差值、doc/pos/pay 文件指针差值，以及打分用的 **impacts**（`CompetitiveImpactAccumulator`）
- 只对 `docFreq > 128` 的词项建 skip data；稀有词项不建，节省空间
- skip data 里还带 **impacts**（competitive freq/norm），供 WAND / BlockMax WAND 打分时剪枝：如果某个块的最高可能得分都到不了 top-k，就整块跳过；`advance(target)` 则靠 skip 的 docID 差值直接定位目标块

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

- **SINGLE 与 MULTI**：`NUMERIC`/`BINARY`/`SORTED` 是单值；`SORTED_NUMERIC`/`SORTED_SET` 是多值
- **ordinal**：多值字段存"值字典 + 每文档的 ordinal 列表"，字典去重后节省空间；单值 Sorted 也可以看作"字典 + ord"
- **Text 没有 doc values**：`TextFieldMapper` 不建列存，只能靠倒排检索；要聚合得开 `fielddata`

```java
// lucene/core/src/java/org/apache/lucene/index/DocValues.java（读取入口节选）
public final class DocValues {
  public static NumericDocValues getNumeric(LeafReader reader, String field) ...;
  public static SortedDocValues getSorted(LeafReader reader, String field) ...;
  public static SortedNumericDocValues getSortedNumeric(LeafReader reader, String field) ...;
  public static SortedSetDocValues getSortedSet(LeafReader reader, String field) ...;
  ...
}
```

- 读多值字段时会自动"降级"包装：`getSortedNumeric` 若只有 `NumericDocValues` 就返回 `singleton(single)`；`getSortedSet` 同理
- 遍历方式：`nextDoc()` / `advance(target)` / `advanceExact(target)`（后者判断该 doc 是否有值）

### 3.3 物理格式：Lucene90DocValuesFormat

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/Lucene90DocValuesFormat.java（节选）
public final class Lucene90DocValuesFormat extends DocValuesFormat {
  public Lucene90DocValuesFormat() {
    super("Lucene90");
  }
  static final int NUMERIC_BLOCK_SHIFT = 14;
  static final int NUMERIC_BLOCK_SIZE = 1 << NUMERIC_BLOCK_SHIFT;
  ...
}
```

```java
// Lucene90DocValuesFormat 注释（文件与编码节选）
 *   <li><code>.dvd</code>: DocValues data
 *   <li><code>.dvm</code>: DocValues metadata
 *
 * <p>NUMERIC:
 *   <li>Delta-compressed: per-document integers written as deltas from the minimum
 *       value, compressed with bitpacking (DirectWriter).
 *   <li>Table-compressed: when unique values < 256, write a lookup table; ordinals bitpacked.
 *   <li>GCD-compressed: when all numbers share a common divisor, store quotients.
 *   <li>Monotonic-compressed / Const-compressed: monotonic offsets / single value.
```

- **`.dvd` 存数据，`.dvm` 存元数据**（`NumericEntry` 里有 `minValue`、`gcd`、`bitsPerValue`、`table`、`valuesOffset`、`valuesLength` 等）
- **Numeric 的编码策略**：`delta`（相对 min 的差值位打包）、`table`（唯一值 < 256 时查表）、`gcd`（日期等共享公约数）、`monotonic`（单调偏移）、`const`（单值）
- **分块**：`NUMERIC_BLOCK_SHIFT=14`，即 16384 个值一块，带 jump table 做 O(1) 定位
- **Binary**：定长 / 变长（单调压缩地址）/ 前缀压缩（每 16 个值一组）
- **Sorted**：ordinal → 去重词项的字典（前缀压缩 Binary）+ 每文档 ordinal（Numeric 策略）
- **SortedSet / SortedNumeric**：值列表 + 每文档索引（多值时）

### 3.4 写入：Numeric 的编码选择

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/Lucene90DocValuesConsumer.java（节选）
    final MinMaxTracker minMax = new MinMaxTracker();
    ...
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

```java
// Lucene90DocValuesConsumer.java（writeValuesSingleBlock 节选）
  private void writeValuesSingleBlock(
      SortedNumericDocValues values,
      long numValues,
      int numBitsPerValue,
      long min,
      long gcd,
      LongIntHashMap encode)
      throws IOException {
    DirectWriter writer = DirectWriter.getInstance(data, numValues, numBitsPerValue);
    for (int doc = values.nextDoc(); doc != DocIdSetIterator.NO_MORE_DOCS; doc = values.nextDoc()) {
      for (int i = 0, count = values.docValueCount(); i < count; ++i) {
        long v = values.nextValue();
        if (encode == null) {
          writer.add((v - min) / gcd);
        } else {
          writer.add(encode.get(v));
        }
      }
    }
    writer.finish();
  }
```

- **先统计**：`min`/`max`/`numValues`/`gcd`/唯一值数量，按"位宽更小"选择 table 或 delta/gcd
- **`(v - min) / gcd`** 之后用 `DirectWriter` 做**位打包**（定长 bit pack）；块内可能再分段（`writeValuesMultipleBlocks`）
- 元数据里写：`bitsPerValue`、`min`、`gcd`、数据偏移/长度、jump table 偏移
- `Sorted` 走 `addSortedField`：先写每文档 ordinal，再 `addTermsDict` 写去重词项字典

### 3.5 读取：元数据 + 还原

```java
// lucene/core/src/java/org/apache/lucene/codecs/lucene90/Lucene90DocValuesProducer.java（readNumeric 节选）
  private void readNumeric(IndexInput meta, NumericEntry entry) throws IOException {
    entry.docsWithFieldOffset = meta.readLong();
    entry.docsWithFieldLength = meta.readLong();
    entry.jumpTableEntryCount = meta.readShort();
    entry.denseRankPower = meta.readByte();
    entry.numValues = meta.readLong();
    int tableSize = meta.readInt();
    ...
    if (tableSize >= 0) {
      entry.table = new long[tableSize];
      for (int i = 0; i < tableSize; ++i) {
        entry.table[i] = meta.readLong();
      }
    }
    ...
    entry.gcd = meta.readLong();
    entry.valuesOffset = meta.readLong();
    entry.valuesLength = meta.readLong();
    entry.valueJumpTableOffset = meta.readLong();
  }
```

```java
// Lucene90DocValuesProducer.java（getNumeric 解码节选）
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

- 读取就是写入的逆过程：**查表 → 或直接取值 → 或 `values.get(doc) * gcd + minValue`**
- `denseRankPower` / jump table 用于在"只有部分文档有值"时快速定位第 N 个有值的文档
- doc values 随 segment 不可变；删文档后靠 liveDocs 过滤（E4）

### 3.6 ES 侧：FieldData、缓存与 `docvalue_fields`

ES 的 `MappedFieldType` 把字段映射成 `IndexFieldData`；聚合、排序、脚本、`docvalue_fields` 都通过它拿 doc values：

```java
// server/src/main/java/org/elasticsearch/index/fielddata/IndexFieldDataService.java（节选）
    public <IFD extends IndexFieldData<?>> IFD getForField(MappedFieldType fieldType,
                                                           FieldDataContext fieldDataContext) {
        return getFromBuilder(fieldType, fieldType.fielddataBuilder(fieldDataContext));
    }
    ...
    public <IFD extends IndexFieldData<?>> IFD getFromBuilder(MappedFieldType fieldType,
                                                              IndexFieldData.Builder builder) {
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

```java
// server/src/main/java/org/elasticsearch/indices/fielddata/cache/IndicesFieldDataCache.java（节选）
    public static final Setting<ByteSizeValue> INDICES_FIELDDATA_CACHE_SIZE_KEY = Setting.memorySizeSetting(
        "indices.fielddata.cache.size",
        ByteSizeValue.MINUS_ONE,
        Property.NodeScope
    );
    public static final Setting<TimeValue> INDICES_FIELDDATA_CACHE_EXPIRE = Setting.positiveTimeSetting(
        "indices.fielddata.cache.expire",
        new TimeValue(1, TimeUnit.HOURS),
        Property.NodeScope
    );
```

- **doc values 字段**（keyword/numeric/date）：`SortedNumericIndexFieldData.load(context)` 直接包装 `DocValues.getSortedNumeric(reader, field)`，**不占额外堆**（读的是 Lucene 的磁盘格式）
- **`indices.fielddata.cache.size` 默认 `-1`（不按大小淘汰）**；`indices.fielddata.cache.expire` 默认 1 小时；fielddata 占用由断路器限制（见 6.2）
- **`FieldData.java`** 提供转换工具：`docsWithValue`、`toString`、`unwrapSingleton`、`castToLong` / `castToDouble`、`singleton` 等——把 Lucene 各类 doc values 转成聚合/排序可用的 `NumericDoubleValues`/`SortedBinaryDocValues`

```java
// server/src/main/java/org/elasticsearch/index/fielddata/FieldData.java（节选）
    public static DocValueBits docsWithValue(final SortedNumericDocValues docValues) {
      return new DocValueBits() {
        @Override
        public boolean advanceExact(int doc) throws IOException {
          return docValues.advanceExact(doc);
        }
      };
    }
    ...
    public static SortedBinaryDocValues toString(final SortedSetDocValues values) { ... }
```

```java
// server/src/main/java/org/elasticsearch/search/fetch/subphase/FetchDocValuesPhase.java（节选）
        for (FieldAndFormat fieldAndFormat : dvContext.fields()) {
            SearchExecutionContext searchExecutionContext = context.getSearchExecutionContext();
            MappedFieldType ft = searchExecutionContext.getFieldType(fieldAndFormat.field);
            if (ft == null) {
                continue;
            }
            ValueFetcher fetcher = new DocValueFetcher(
                ft.docValueFormat(fieldAndFormat.format, null),
                searchExecutionContext.getForField(ft, MappedFieldType.FielddataOperation.SEARCH)
            );
            fields.add(new DocValueField(fieldAndFormat.field, fetcher));
        }
```

- 请求里写 `"docvalue_fields": ["price"]` → 就是 `FetchDocValuesPhase` 在 fetch 阶段读 doc values
- 排序和聚合用的是 `IndexFieldData`/`ValuesSource`，底层同样是 `DocValues.getXxx`，不是倒排

---

## 四、关键流程

### 4.1 写入：doc values 怎么生成

```
文档字段值 → NumericDocValuesWriter / SortedDocValuesWriter / ...
  → 统计 min/max/gcd/唯一值（or 收集 ordinals）
  → DirectWriter 位打包 / terms dict 前缀压缩
  → flush 时 Lucene90DocValuesConsumer 写 .dvd + .dvm
```

- 写入按 **docID 顺序** 收集值；单值字段每 doc 一个值，多值字段收集"值列表 + 每文档索引"
- `Sorted*` 先建字典（去重），再写 ordinals；多值 SortedNumeric/SortedSet 额外写 per-doc 计数/地址
- 和 postings 一样，doc values 也是 **segment 级不可变**，合并时按段合并重写（E4）

### 4.2 读取：排序/聚合为什么快

```
Aggregation/Sort 线程
  → 每个 segment：DocValues.getNumeric(reader, "price")
  → 按 docID 顺序 nextDoc() / advanceExact()
  → 位打包解码（1~2 条 CPU 指令/值）
```

- **连续存储**：一列值紧挨着放，位打包后一个 64 位字装多个值，顺序读对 CPU cache 友好
- **压缩**：gcd/table/delta 把 8 字节的 long 压到 1~3 字节
- **按 docID 顺序**：聚合/排序天然要顺序扫；不要随机跳

### 4.3 排序与聚合：为什么不能只用 postings

- 排序：按 `price` 升序 → 需要每个文档的 price；postings 只能"按词找文档"，无法"按文档找值"
- 聚合：`terms` 桶/`avg`/`sum` → 同样需要按 docID 取值
- **例外**：`terms` 聚合基于倒排也能做（value_count 等），但 ES/Lucene 的聚合实现统一走 doc values / fielddata 的 `ValuesSource`，因为要支持多值、脚本、missing 等语义
- **过滤也能用 doc values**：Lucene 有 `IndexOrDocValuesQuery`，对"范围/等值"查询可在索引路径和 doc values 路径间按成本选择——倒排适合高选择性筛选，doc values 适合低选择性/大范围扫描

### 4.4 Text 聚合：fielddata 是把倒排"倒"成列存

`text` 字段默认没有 doc values。要聚合/排序必须开 `fielddata: true`：

```java
// server/src/main/java/org/elasticsearch/index/fielddata/plain/PagedBytesIndexFieldData.java（loadDirect 节选）
        Terms terms = reader.terms(getFieldName());
        ...
        final PagedBytes bytes = new PagedBytes(15);
        ...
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
            ...
```

- 它遍历 **词项 → 其 postings**，反向构建"docID → termOrd"的 `Ordinals` 和 `PagedBytes` 词项表
- 结果常驻 **JVM 堆**，由 `indices.fielddata.cache` 与 fielddata 断路器管理；这就是"text 聚合很贵"的源码原因
- **优先用 `keyword` 字段或 `.keyword` 子字段** 做聚合；`text` 的 fielddata 只用于确实无法改 mapping 的兜底

### 4.5 `docvalue_fields` 与 `_source` 的区别

- `_source`：原始 JSON，可完整取回，但需要 `SourceLookup` 解析
- `docvalue_fields`：从列存直接取字段值，快、支持格式（date/ip 等），但拿不到原始 `_source` 的全部内容、不支持 `_source` 过滤的元数据
- `fields` API / 脚本字段也可以读取 doc values；`stored_fields` 则是 stored fields，不是 doc values

---

## 五、设计取舍

### 5.1 postings vs doc values

| | postings | doc values |
|---|---|---|
| 压缩维度 | docID 差值 + freq/pos | 值域（min/gcd/table）+ 位打包 |
| 适合 | 词项筛选、打分 | 按 doc 取值、排序、聚合 |
| 空间 | 词项多则大 | 字段多则大 |
| 访问 | 按词项迭代 | 随机/顺序 access by docID |

**两者都要建**：一份数据，倒排 + 列存 + `_source`（E1），写放大换查询性能。

### 5.2 为什么不用 postings 做聚合

- 聚合要"每个文档的字段值"，postings 是"每个词项的文档列表"，方向相反
- 想用 postings 算 avg/sum，只能对每个值倒着找、再统计，代价不可控；列存顺序扫一遍即可

### 5.3 编码选择

- `table`：唯一值少（< 256）时最优
- `gcd`：日期/时间戳等有公约数时能省位宽
- `delta`：值域集中在 min 附近时最优
- `monotonic`：递增序列（如 `_doc` 排序/时间序列）
- 代价：每个编码分支都要解码判断，代码复杂；写入时多一次扫描统计

### 5.4 fielddata 的代价

- text 的 fielddata 是 **堆内存** 结构，不是磁盘列存；高基数字段会吃爆堆
- 默认 `fielddata=false` 就是保护；开之前先算基数和字段值长度
- 断路器（6.2）只能兜底，不能解决容量规划问题

### 5.5 不可变与更新

- doc values 和 postings 一样随 segment 不可变；更新 = 标记删除 + 新文档（E4）
- 删文档不会立刻释放列存空间，靠 merge 合并回收；`indices.fielddata.cache` 只影响 fielddata，不影响 doc values 磁盘占用
- Lucene 另有 `DocValuesFieldUpdates` 段内更新文件，可在不重写整段时更新部分 doc values；但 ES 的普通 update 仍是 delete + add，复杂度和 merge 成本由段文件承担

---

## 六、生产视角

### 6.1 mapping 设计

```json
PUT /my_index
{
  "mappings": {
    "properties": {
      "price":   { "type": "double" },
      "tag":     { "type": "keyword" },
      "title":   { "type": "text" },
      "title_kw":{ "type": "keyword" },
      "raw":     { "type": "keyword", "index": false, "doc_values": false }
    }
  }
}
```

- `keyword` / numeric / date：默认 `index: true`、`doc_values: true`
- `text`：建倒排，**不建 doc values**；聚合用 `keyword` 子字段或 `fielddata: true`
- `doc_values: false`：不建列存（省空间，但排序/聚合/脚本不可用）
- `index: false`：不建倒排（省空间，但只能靠 `_source` 取）

### 6.2 断路器默认值（8.15.0）

```text
indices.breaker.fielddata.limit = 40%     # fielddata（text 聚合内存）
indices.breaker.request.limit   = 60%     # 请求级（bucket 等）
indices.breaker.total.limit     = 95%     # use_real_memory=true（默认）；否则 70%
indices.breaker.fielddata.overhead = 1.03
```

- 超过会抛 `CircuitBreakingException`（`Data too large`）；`GET _nodes/stats/breaker` 可看
- `indices.fielddata.cache.size` 默认 `-1`（不按大小淘汰），容量主要靠断路器与 `_cache/clear?fielddata=true` 控制；把 `fielddata.limit` 调小可以让超限更早失败，避免拖垮节点
- `_cache/clear?fielddata=true` 清 fielddata 缓存（不是 doc values）

### 6.3 常用排查

```json
GET /my_index/_search
{
  "sort": [ { "price": "asc" } ],
  "aggs": { "by_tag": { "terms": { "field": "tag" } } },
  "docvalue_fields": ["price"]
}
```

- 聚合报 `Fielddata is disabled on text fields` → 改用 keyword，或在 mapping 开 `fielddata: true`
- `profile: true` 看 aggregation / fetch 阶段耗时；`_nodes/stats/breaker` 看是否触发断路器
- `GET /my_index/_field_usage_stats`（8.x）可看各字段的 doc values 占用

### 6.4 常见坑

| 坑 | 说明 |
|---|---|
| text 上做 terms 聚合 | 默认报错；强行开 fielddata 吃堆、易被断路器打断 |
| 以为 `doc_values: false` 不影响聚合 | 关闭后排序/聚合/脚本都不可用，只能走 `_source` 或脚本字段 |
| 高基数 keyword 聚合 | 桶数爆炸；用 `composite`/`search_after` 分页，或先裁剪 |
| 乱用 `_source` 代替 `docvalue_fields` | `_source` 是原始 JSON，解析成本高；取单字段优先 doc values |
| 更新频繁的字段 | segment 不可变 + merge 重写，doc values 也会被重写（E4） |

---

## 七、横向对比与面试映射

### 7.1 面试怎么答："doc values 是什么，为什么聚合用它"

**及格**：
> doc values 是列式存储，按文档存字段值，ES 的排序和聚合都靠它。

**良好**：
> 1. Lucene 存两套结构：postings（term → docID）用于检索；doc values（docID → value）用于按文档取值
> 2. doc values 类型：NUMERIC / BINARY / SORTED / SORTED_NUMERIC / SORTED_SET；按字段是单值还是多值选
> 3. 物理格式：`.dvd` 数据 + `.dvm` 元数据，类 `Lucene90DocValuesFormat`；Numeric 用 delta/table/gcd/monotonic/const + 位打包，Sorted 用"字典 + 每文档 ordinal"
> 4. 写入时按 docID 收集值、做统计压缩；读取时 `DocValues.getNumeric(reader, field)` 顺序/随机取
> 5. text 默认不建 doc values，聚合要开 fielddata（内存结构，遍历倒排构建 ordinals），代价大

**优秀**：
> 补充源码：
> - `BlockTermState`：`docFreq`、`totalTermFreq`、`termBlockOrd`、`blockFilePointer`
> - `Lucene99SkipWriter.writeSkipData`：每 128 doc 存 skip；docID 差值 + doc/pos/pay 指针差值 + impacts（`CompetitiveImpactAccumulator`）
> - `DocValuesType`：`NONE` / `NUMERIC` / `BINARY` / `SORTED` / `SORTED_NUMERIC` / `SORTED_SET`
> - `DocValues.getNumeric/getSorted/getSortedNumeric/getSortedSet`；`advanceExact`
> - `Lucene90DocValuesFormat`：codec 名 `Lucene90`；`.dvd`/`.dvm`；`NUMERIC_BLOCK_SHIFT=14`（16384）；Numeric 五种策略
> - `Lucene90DocValuesConsumer.addNumericField`：`MinMaxTracker` 算 min/max/space；`gcd`、`uniqueValues` 选 table/delta；`DirectWriter` 位打包 `(v-min)/gcd`
> - `Lucene90DocValuesProducer.readNumeric`：`docsWithFieldOffset`、`jumpTableEntryCount`、`tableSize`、`gcd`、`minValue`、`valuesOffset`；`getNumeric` 解码 table / `values.get(doc)*gcd+minValue`
> - `Lucene90DocValuesConsumer.addSortedField`：先写 ordinals，再 `addTermsDict`
> - ES：`IndexFieldDataService.getForField` → `getFromBuilder` → `builder.build(cache, circuitBreakerService)`；`IndicesFieldDataCache`（`indices.fielddata.cache.size` 默认 -1，`expire` 默认 1h）
> - `FieldData.docsWithValue` / `toString` / `castToLong`；`FetchDocValuesPhase` 用 `DocValueFetcher` 处理 `docvalue_fields`
> - `PagedBytesIndexFieldData.loadDirect`：遍历 terms + postings 构建 `Ordinals` + `PagedBytes`
> - 断路器：`fielddata 40%`、`request 60%`、`total 95%`（真实内存用量）或 70%；`overhead 1.03`

### 7.2 追问："postings 和 doc values 有什么区别"

> postings 是 term → docID 列表，按词项组织，用于检索/过滤/打分；doc values 是 docID → 字段值，按列存，用于排序/聚合/脚本。两者都要建，方向相反、访问模式相反。

### 7.3 追问："为什么 text 字段不能直接聚合"

> text 分词后一个文档有多个词项，Lucene 没有为 text 建 doc values（磁盘列存）；ES 默认 `fielddata: false`。要在 text 上聚合必须把 inverted index 在内存里转成 ordinals（`PagedBytesIndexFieldData`），占堆、高基数时易触发断路器。正确做法是加 `keyword` 子字段或改 mapping。

### 7.4 追问："doc values 怎么压缩"

> Numeric 先算 min/max/gcd/唯一值：唯一值 <256 用 table，否则 `(v-min)/gcd` 再 `DirectWriter` 位打包；单调值可走 monotonic；Binary 用定长/变长/前缀压缩；Sorted 存去重字典 + 每文档 ordinal。块大小 16384 带 jump table。

### 7.5 追问："更新/删除文档时 doc values 怎么办"

> segment 不可变：更新 = 旧文档标记删除 + 新文档写入新 segment；删除只是 liveDocs 过滤；doc values 磁盘空间要等 merge 合并 segment 时重写回收。这也是频繁更新要控制 segment 数量、避免大段不可合并的原因（E4）。

---

## 八、写在最后

| 项 | 记住 |
|---|---|
| 方向 | postings：term → docID；doc values：docID → value |
| postings 跳转 | `BlockTermState` + skip data（每 128 doc，多层跳表、指针差值、impacts） |
| 类型 | NUMERIC / BINARY / SORTED / SORTED_NUMERIC / SORTED_SET |
| 物理 | `.dvd` + `.dvm`；`Lucene90DocValuesFormat`；Numeric 块 16384 |
| 压缩 | delta / table / gcd / monotonic / const + `DirectWriter` 位打包 |
| 读取 | `DocValues.getNumeric/getSorted/getSortedNumeric/getSortedSet`；`advanceExact` |
| ES | `IndexFieldDataService` → `IndexFieldDataCache`；`docvalue_fields` 走 `FetchDocValuesPhase` |
| text 聚合 | `fielddata: true` 才可，内存构建 `Ordinals` + `PagedBytes`，默认关闭 |
| 断路器 | fielddata 40% / request 60% / total 95%（真实内存） |

下一篇：**E4 · segment 不可变与 merge 策略**——为什么段一旦写完就不改、TieredMergePolicy 怎么挑段。

---

*本文源码引用自 Elasticsearch 8.15.0（tag `v8.15.0`）与 Lucene 9.11.1（tag `releases/lucene/9.11.1`）的 `BlockTermState.java`、`Lucene99SkipWriter.java`、`DocValues.java`、`DocValuesType.java`、`Lucene90DocValuesFormat.java`、`Lucene90DocValuesConsumer.java`、`Lucene90DocValuesProducer.java`、`FieldData.java`、`IndexFieldDataService.java`、`IndicesFieldDataCache.java`、`SortedNumericIndexFieldData.java`、`PagedBytesIndexFieldData.java`、`FetchDocValuesPhase.java`、`HierarchyCircuitBreakerService.java`。函数名以该版本为准。*
