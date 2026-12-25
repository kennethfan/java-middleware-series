# HBase 源码深挖 ⑦/8 · RowKey 设计与二级索引：热点、预分区与查询边界

**HBase 的物理主键只有 RowKey：Region 按 RowKey 字节范围切，HFile 按 RowKey 字节序排；Admin.createTable(desc, splitKeys) 只设初始分区边界，改变不了"写按 RowKey 落 Region"。** RowKey 单调（时间戳/自增 ID）时，即使预分 100 个 Region，新写仍集中到最后一个 Region；要让写分散，必须把 salt/hash/reverse 编码进 RowKey，并让 splitKeys 与桶/前缀对齐。HBase 2.6.7 核心没有原生二级索引：按非 RowKey 列查要走复合 RowKey、自建索引表（客户端或 RegionCoprocessor 维护）或 Phoenix/Lily Indexer/ES/Solr 等外部系统；主表与索引表没有跨表事务，bulk load 不走 Put hook，快照/复制/失败重试都可能让索引漂移，必须幂等、对账、可重建。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 HBase 子系列共 8 篇（核心 5 + 扩展 3），本文是第 7 篇（扩展 2/3）。H1/H5 讲了 Region 与 hbase:meta/AssignmentManager，H2/H3/H6 讲了 RowKey 之上的 WAL/MemStore/HFile 与 MVCC，H4 讲了 Compaction 与 Region Split（默认 SteppingSplitPolicy、hbase.hregion.max.filesize=10GB 等）。本篇聚焦"RowKey 如何决定 Region/查询/索引"：行键约束与字节序、预分区 API 与 splitKeys 校验、前缀/范围 Scan、二级索引表的设计与一致性边界、Coprocessor 读写 hook 与部署风险。下一篇 H8 进入 HBase 运维与调优。
>
> **源码版本**：Apache HBase **2.6.7**（tag rel/2.6.7，commit a1fad67ad9df4e81335b0524efbc7743fd6be811）。涉及 common/HConstants.java、client/Mutation.java、client/MutableRegionInfo.java、client/RegionLocator.java、client/HRegionLocator.java、client/HBaseAdmin.java、client/Scan.java、client/ClientUtil.java、client/TableDescriptorBuilder.java、filter/PrefixFilter.java、master/HMaster.java、master/ModifyRegionUtils.java、master/procedure/CreateTableProcedure.java、regionserver/HRegion.java、regionserver/RSRpcServices.java、regionserver/RegionCoprocessorHost.java、coprocessor/RegionCoprocessor.java、coprocessor/RegionObserver.java、coprocessor/CoprocessorHost.java、common/util/Bytes.java。
>
> **先说三个容易混淆的点**：① RowKey 上限是 HConstants.MAX_ROW_LENGTH = Short.MAX_VALUE = 32767 字节（Mutation.checkRow 还拒绝 null/空行），不是 64KB；② RowKey 是不可变主键（改 RowKey 等于删旧写新），且字符串编码/Java 字符序与 HBase 的无符号字节序可能不同；③ 预分区只解决"初始 Region 边界"，不能让单调 RowKey 自动散列；想让写分散必须从 RowKey 结构入手（盐/哈希/反转），并注意查询与分区的代价。

---

## 一、先说人话：RowKey 同时决定"Region 路由、排序、热点"

| 决策 | 依据 | 影响 |
|---|---|---|
| 一条数据在哪个 Region | RegionInfo.startKey &lt;= row &lt; endKey；空 start=负无穷、空 end=正无穷；start 含、end 不含 | 写热点/Region 负载；hbase:meta 按 Region 范围路由 |
| 一个 Region 内的物理顺序 | HFile 按 Cell Key 排序（RowKey 是第一排序键，后面还有 family/qualifier/timestamp/type） | Scan 范围/前缀/反向读的连续性 |
| 能否按非 RowKey 列查 | 只能扫主表 + Filter，或查索引表/外部索引 | 查询延迟/吞吐、维护成本、一致性 |
| 初始 Region 数 | 建表时 splitKeys（N 个 splitKey → N+1 个 Region） | 初始并发度；建表后仍会被自动 Split 策略调整 |
| 每次写入的 RowKey 长度 | HConstants.MAX_ROW_LENGTH（32767）与 `Mutation.checkRow` | 内存/HFile/索引大小、极端长键报错 |

**"主键"与"二级索引"的区别**：HBase 的"主索引"是 hbase:meta 的 Region 范围路由 + HFile 的 RowKey 排序，它不是按业务列建的 B-tree；HBase 没有自动维护"按 user_id 查订单"的第二棵主键树。如果查询条件恰好是 RowKey 前缀（例如 userId + reverseTimestamp + orderId），设计 RowKey 就能覆盖；如果不是，就要额外维护一张"索引值 → 主 RowKey"的表，或者引入外部索引。

---

## 二、背景：LSM 只能按一种顺序排，热点与二级索引由此而来

1. **RowKey 是唯一排序维度**：HFile/StoreFile 是 LSM 的不可变有序文件，Region 的边界由 RowKey 字节范围决定；StoreScanner 合并 MemStore/HFile 时也按 Cell Key（行优先）归并。因此按 RowKey 范围/前缀查询可以顺序读，按其它列只能扫描（再用 Filter 过滤，或额外索引）。
2. **按 RowKey 递增/时间局部性会导致尾部热点**：假设 RowKey 是 2026-12-23 13:00:00 这样的时间字符串或 orderId 自增，所有新行都落在最后一个 Region（字节最大）；即使预先分了 16 个 Region，那 15 个也很快冷却，所有写入都压到最后一个 RS，WAL/Flush/Compaction 都集中到单点。**预分区解决不了 RowKey 单调**，只能把范围先切好；要让写分散，必须把 RowKey 的前缀变成可均匀分布的盐/哈希，或者用反转时间等让连续时间分布在范围上。
3. **Region 会被自动 Split 调整**：H4 已讲默认 SteppingSplitPolicy 与 `hbase.hregion.max.filesize=10GB`、regionSplitLimit=1000；预分区是"起点"，之后随数据增长仍会 Split/Merge。预分区太多会增加 Master/meta/RS 管理负担，太少则早期热点；应结合 salt 桶数、数据量和单 Region 目标大小确定。
4. **二级索引是另一个有序表**：按 user_id 查订单，可以建索引表 idx_orders_by_user，其 RowKey = salt(user_id) + user_id + reverseTs + orderId，value 存主表 RowKey/必要列；查询先 Scan 索引表得到 orderId，再批量 Get 主表。这个表本身也是 HBase 表，同样面临热点、预分区、Split、TTL、Compact、备份/恢复；而且主表与索引表是两次写，不是一次跨表事务。

---

## 三、核心数据结构与源码

![HBase RowKey 设计与二级索引：预分区、热点与索引表](07-RowKey设计与二级索引-figs/fig1-rowkey-index.png)

### 3.1 RowKey 约束与 Region 边界判定

RowKey 是字节数组（byte&#91;&#93;），不是字符串；空/null 不允许，上限为 HConstants.MAX_ROW_LENGTH = Short.MAX_VALUE（32767 字节）。Mutation.checkRow 在客户端把住长度：

```java
  static byte[] checkRow(final byte[] row) {
    return checkRow(row, 0, row == null ? 0 : row.length);
  }

  /**
   * @param row Row to check
   * @throws IllegalArgumentException Thrown if <code>row</code> is empty or null or &gt;
   *                                  {@link HConstants#MAX_ROW_LENGTH}
   * @return <code>row</code>
   */
  static byte[] checkRow(final byte[] row, final int offset, final int length) {
    if (row == null) {
      throw new IllegalArgumentException("Row buffer is null");
    }
    if (length == 0) {
      throw new IllegalArgumentException("Row length is 0");
    }
    if (length > HConstants.MAX_ROW_LENGTH) {
      throw new IllegalArgumentException(
        "Row length " + length + " is > " + HConstants.MAX_ROW_LENGTH);
    }
    return row;
  }
```

Region 边界采用 **start 含、end 不含**：空 startKey 表示负无穷，空 endKey 表示正无穷。MutableRegionInfo.containsRow 使用 CellComparatorImpl 的 compareRows（底层是无符号字节序比较）做范围判断，所以分隔 key 等于某个 splitKey 时落入 **右** 侧 Region：

```java
  public boolean containsRange(byte[] rangeStartKey, byte[] rangeEndKey) {
    CellComparator cellComparator = CellComparatorImpl.getCellComparator(tableName);
    if (cellComparator.compareRows(rangeStartKey, rangeEndKey) > 0) {
      throw new IllegalArgumentException("Invalid range: " + Bytes.toStringBinary(rangeStartKey)
        + " > " + Bytes.toStringBinary(rangeEndKey));
    }

    boolean firstKeyInRange = cellComparator.compareRows(rangeStartKey, startKey) >= 0;
    boolean lastKeyInRange = cellComparator.compareRows(rangeEndKey, endKey) < 0
      || Bytes.equals(endKey, HConstants.EMPTY_BYTE_ARRAY);
    return firstKeyInRange && lastKeyInRange;
  }

  /**
   * Return true if the given row falls in this region.
   */
  @Override
  public boolean containsRow(byte[] row) {
    CellComparator cellComparator = CellComparatorImpl.getCellComparator(tableName);
    return cellComparator.compareRows(row, startKey) >= 0
      && (cellComparator.compareRows(row, endKey) < 0
        || Bytes.equals(endKey, HConstants.EMPTY_BYTE_ARRAY));
  }
```

HRegion.rowIsInRange 用同一套 Bytes.compareTo 边界判断：start 空视为负无穷，end 空视为正无穷；只有 start &lt;= row 且 row &lt; end 才返回 true，否则写路径以 WrongRegionException 拒绝并让客户端刷新定位。带 offset/length 的重载逐字节比较 RowKey 缓冲，避免先拷贝整个数组。

排序比较来自 Bytes.compareTo（无符号字节序），与 Java String.compareTo（UTF-16 字符序）不同；含非 ASCII 时两者可能给出不同顺序。范围扫描要稳定，建议 RowKey 用固定宽度、无二义性的编码（如 Bytes.toBytes(long) 8 字节大端），避免可变长字段加普通分隔符造成边界歧义。

HRegionLocator.getRegionLocation(row, replicaId, reload) 是客户端的定位入口：它创建带表名/方法名的 trace span，调用 connection.locateRegion(tableName, row, !reload, true, replicaId) 从 hbase:meta 定位 Region（客户端内部有缓存），再取该 Region 的 HRegionLocation。reload=true 表示强制跳过缓存、重新查 meta；replicaId 用于选择 Region 副本。定位失败或位置过期时抛异常，调用方按重试策略刷新后重试。

RegionLocator.getStartEndKeys() 默认遍历 getAllRegionLocations()，只保留默认副本（RegionReplicaUtil.isDefaultReplica），把每个 RegionInfo 的 startKey 与 endKey 分别填进两个数组返回。它常用于排查表的初始/当前 Region 边界（MapReduce 也用它算 InputSplit），但返回的是某一个时刻的位置快照，表发生 Split/Merge 后需要重新调用。

**RowKey 不可变**：HBase 没有 UPDATE ... SET rowkey=...；修改 RowKey 等于 Delete 旧行 + Put 新行，需业务自己保证幂等。如果要按某个业务列查，最好一开始就把该列设计进 RowKey 前缀，而不是事后改主键。

### 3.2 预分区：Admin.createTable 与 splitKeys 路径

Admin.createTable(TableDescriptor, byte&#91;&#93;&#91;&#93; splitKeys) 的契约是：splitKeys 是初始 Region 边界，N 个 splitKey 产生 N+1 个 Region；splitKeys 不能为空 key、不能重复；startKey/endKey 这些值本身不包含在 splitKeys 里（如果传 Range 重载则不同）：

```java
  @Override
  public Future<Void> createTableAsync(final TableDescriptor desc, final byte[][] splitKeys)
    throws IOException {
    if (desc.getTableName() == null) {
      throw new IllegalArgumentException("TableName cannot be null");
    }
    if (splitKeys != null && splitKeys.length > 0) {
      Arrays.sort(splitKeys, Bytes.BYTES_COMPARATOR);
      // Verify there are no duplicate split keys
      byte[] lastKey = null;
      for (byte[] splitKey : splitKeys) {
        if (Bytes.compareTo(splitKey, HConstants.EMPTY_BYTE_ARRAY) == 0) {
          throw new IllegalArgumentException(
            "Empty split key must not be passed in the split keys.");
        }
        if (lastKey != null && Bytes.equals(splitKey, lastKey)) {
          throw new IllegalArgumentException("All split keys must be unique, " + "found duplicate: "
            + Bytes.toStringBinary(splitKey) + ", " + Bytes.toStringBinary(lastKey));
        }
        lastKey = splitKey;
      }
    }
```

客户端校验通过 RequestConverter.buildCreateTableRequest(desc, splitKeys, ...) 把建表请求发给 Master。Master 的 HMaster.createTable 先 checkInitialized，再让 preCreateTableRegionsInfos coprocessor 有机会取消/改写表描述符；随后取 namespace，判断是否已存在同名表（源码后续步骤），调用 ModifyRegionUtils.createRegionInfos(desc, splitKeys) 生成 RegionInfo&#91;&#93;，再由 TableDescriptorChecker.sanityCheck 校验表描述符，最后提交 CreateTableProcedure。Procedure 状态机负责 HDFS 目录、hbase:meta 写入与 Region 分配（H5 的 Procedure V2 状态机；H4/H5 的 FS layout/Meta/Assign 在这里同样生效）。

ModifyRegionUtils.createRegionInfos 是"splitKeys 如何变 RegionInfo"的落点：没有 splitKeys 时生成 1 个全范围 Region；有 N 个时生成 N+1 个，逐个把 startKey/endKey 设为前一个/当前 splitKey，最后一个 endKey=null（正无穷），所有 Region 使用同一 regionId：

```java
  public static RegionInfo[] createRegionInfos(TableDescriptor tableDescriptor,
    byte[][] splitKeys) {
    long regionId = EnvironmentEdgeManager.currentTime();
    RegionInfo[] hRegionInfos = null;
    if (splitKeys == null || splitKeys.length == 0) {
      hRegionInfos = new RegionInfo[] { RegionInfoBuilder.newBuilder(tableDescriptor.getTableName())
        .setStartKey(null).setEndKey(null).setSplit(false).setRegionId(regionId).build() };
    } else {
      int numRegions = splitKeys.length + 1;
      hRegionInfos = new RegionInfo[numRegions];
      byte[] startKey = null;
      byte[] endKey = null;
      for (int i = 0; i < numRegions; i++) {
        endKey = (i == splitKeys.length) ? null : splitKeys[i];
        hRegionInfos[i] = RegionInfoBuilder.newBuilder(tableDescriptor.getTableName())
          .setStartKey(startKey).setEndKey(endKey).setSplit(false).setRegionId(regionId).build();
        startKey = endKey;
      }
    }
    return hRegionInfos;
  }
```

HBaseAdmin 的 Range 重载先做参数校验：numRegions &lt; 3 抛 IllegalArgumentException；Bytes.compareTo(startKey, endKey) &gt;= 0 抛 IllegalArgumentException；numRegions == 3 时直接以 {startKey, endKey} 作为两个 splitKey 调 createTable(desc, splitKeys)；否则调用 Bytes.split(startKey, endKey, numRegions - 3)，要求结果恰好 numRegions - 1 个 boundary，否则报错。Bytes.split 按字节空间等分，适合有序数值/十六进制边界，不一定匹配业务盐桶；生产仍优先自己计算显式 splitKeys（按字节序严格递增）。

另外，HBaseAdmin 在客户端排序并拒绝空/重复；服务端 ModifyRegionUtils 按传入顺序建 Region，不重复校验，直连 RPC/自写工具也必须保证边界正确。建表完成后 CreateTableFuture.waitForAllRegionsOnline 按 (N+1)&#42;regionReplication 等 Region 全部上线。

### 3.3 前缀扫描：用 start/stop 切割，不要只靠 Filter

按前缀查 RowKey，最直接的写法是 Scan.setStartStopRowForPrefixScan(prefix)：它把 startRow=prefix、stopRow=calculateTheClosestNextRowKeyForPrefix(prefix)；后者把前缀当无符号大整数 +1（处理末尾连续的 0xFF；若全是 0xFF 则 stop 为空/表尾）：

```java
  public Scan setStartStopRowForPrefixScan(byte[] rowPrefix) {
    if (rowPrefix == null) {
      setStartRow(HConstants.EMPTY_START_ROW);
      setStopRow(HConstants.EMPTY_END_ROW);
    } else {
      this.setStartRow(rowPrefix);
      this.setStopRow(ClientUtil.calculateTheClosestNextRowKeyForPrefix(rowPrefix));
    }
    return this;
  }
```

setStartStopRowForPrefixScan 的 stopRow 由 ClientUtil.calculateTheClosestNextRowKeyForPrefix 算出：

```java
  public static byte[] calculateTheClosestNextRowKeyForPrefix(byte[] rowKeyPrefix) {
    // Essentially we are treating it like an 'unsigned very very long' and doing +1 manually.
    // Search for the place where the trailing 0xFFs start
    int offset = rowKeyPrefix.length;
    while (offset > 0) {
      if (rowKeyPrefix[offset - 1] != (byte) 0xFF) {
        break;
      }
      offset--;
    }

    if (offset == 0) {
      // We got an 0xFFFF... (only FFs) stopRow value which is
      // the last possible prefix before the end of the table.
      // So set it to stop at the 'end of the table'
      return HConstants.EMPTY_END_ROW;
    }

    // Copy the right length of the original
    byte[] newStopRow = Arrays.copyOfRange(rowKeyPrefix, 0, offset);
    // And increment the last one
    newStopRow[newStopRow.length - 1]++;
    return newStopRow;
  }
```

不要再用已废弃的 Scan.setRowPrefixFilter（2.5.0 起改用 setStartStopRowForPrefixScan）；该方法**不能与显式 withStartRow/withStopRow 混用**。PrefixFilter 是 Filter 层过滤，通过 filterRowKey 和 hint 跳过不含前缀的区间；有明确前缀范围时 start/stop 裁剪更直接。

PrefixFilter.filterRowKey 是 Filter 层的实现：prefix 为空或 filterAllRemaining() 已为 true 时直接过滤；否则把 firstRowCell 的 row 与 prefix 按相同长度比较：若 row 落在 prefix 之前（反向扫描则在其后），记录 passedPrefix 并返回“已越过前缀、后续行也可跳过”的判断；filterRow = (cmp != 0) 只放行前缀匹配的行；provideHint 在扫描方向明确超前/落后时提示 getNextCellHint() 跳过区间。Filter 层仍要先扫描/seek 到文件，只有 start/stop 边界能在 Region/Store 层裁剪文件与块，所以有明确前缀范围时 setStartStopRowForPrefixScan 更直接。

反向 Scan（Scan.setReversed(true)）要检查 start/stop 方向（见 H3 的 StoreScanner 反向逻辑）；反向前缀可用 PrefixFilter 的 reversed hint 或显式逆序边界。过滤/TTL/版本条件交给 FilterList，范围裁剪仍靠 start/stop。

### 3.4 二级索引表怎么设计：把非主键列变成"另一个 RowKey"

HBase 2.6.7 核心没有内置 secondary index；索引是应用层/索引表/外部系统的设计问题。一个典型索引表：

- **非唯一索引**：indexRowKey = encode(salt(hash(indexValue)) % B) + encode(indexValue) + encode(mainRowKey)；value 可存主表 RowKey（及查询所需的覆盖列），查询按 indexValue 的 scope 前缀 start/stop 扫描，读出 mainRowKey 后批量 Get 主表。末尾拼 mainRowKey 是为了同一 indexValue 下多行不互相覆盖。
- **唯一索引**：indexRowKey = encode(hash(indexValue)) + encode(indexValue)（或直接 indexValue 加盐），value 存 mainRowKey；写入前借助 CheckAndMutate/CAS 或外部唯一约束做判重，不能只依赖 HBase 行锁"天然唯一"（两个人写同一个 key 时后写者可能覆盖，除非先查明）。哈希碰撞时还要验证 value 对应的业务值。
- **覆盖/冗余**：索引表里直接冗余查询需要展示的列，省掉回主表 Get 的延迟，但增加写放大与一致性风险；只存 mainRowKey 时查询是"索引 Scan + 主表 BatchGet"两次读。
- **更新已索引列**：Put 新值前需要知道旧值（prePut 时 Get 旧行/或由业务携带旧值），写新索引、删旧索引；Delete 同理。多版本/TTL 下索引行也要有对齐的 TTL/版本策略，否则会出现"主表已过期但索引还在"或相反。
- **桶数/盐选择**：索引 RowKey 的 hash 前缀必须与索引表的预分区一致；否则索引表自己也会尾部热点。查询时如果按业务值查而索引值前有 salt，需要遍历所有桶再合并/去重（或只对唯一索引按 hash 定位桶）。
- **查询边界**：索引表返回的是"某个 indexValue 的主键集合"；主表 Get 可能发现主行已删除/版本不满足→需过滤/清理；索引写入延迟会产生 stale read，应用要么接受最终一致，要么在查询时校验/重试。

### 3.5 Coprocessor：RegionObserver 的写读 hook 与加载机制

HBase 2.6.7 的 Region Coprocessor SPI 是：实现 RegionCoprocessor（或直接实现 RegionObserver 并注册），覆写 getRegionObserver() 返回 Optional&lt;RegionObserver&gt;；RegionObserver 是接口，所有 hook 都有 default 空实现，2.6.7 不再依赖旧式 BaseRegionObserver 基类，只需实现需要的 prePut/postScannerOpen 等方法。RegionCoprocessor 还提供 getEndpointObserver()/getBulkLoadObserver() 扩展点。

Coprocessor 有优先级与状态（Coprocessor.PRIORITY_SYSTEM/PRIORITY_USER 等）。CoprocessorHost 定义了各类别配置键：hbase.coprocessor.region.classes（全局 Region CP）、hbase.coprocessor.regionserver.classes（RegionServer 级）、hbase.coprocessor.user.region.classes（用户表 Region CP）、hbase.coprocessor.master.classes、hbase.coprocessor.wal.classes；默认开关为 `hbase.coprocessor.abortonerror=true`、hbase.coprocessor.enabled=true、hbase.coprocessor.user.enabled=true。表级 coprocessor 则通过 TableDescriptorBuilder.setCoprocessor 写进表描述符，加载时从 HTD 读取；配置键与表描述符两路都会参与加载。

RegionCoprocessorHost 构造时按固定顺序加载：先 loadSystemCoprocessors(conf, REGION_COPROCESSOR_CONF_KEY) 加载全局 Region CP；若当前表不是系统表，再加载 USER_REGION_COPROCESSOR_CONF_KEY；最后 loadTableCoprocessors(conf) 从 Region 的 HTD 里加载表级 CP。这个顺序意味着系统 CP 先加载、用户 CP 后加载、表级 CP 最后加载；后面的 CP 可以覆盖前面的行为，但优先级/状态与 abortonerror 共同决定异常时是 abort RS 还是卸载 CP。

### 3.6 写路径 hook：prePut/preDelete 在 WAL/MemStore 之前

在 HRegion 的批处理准备阶段，MutationBatchOperation 对每个 Put/Delete 调 callPreMutateCPHook；prePut/preDelete 能修改 Put/Delete、拿到 WALEdit，并可通过 ObserverContext.bypass() 让 host 返回 true（跳过默认写入，把该条标记成 SUCCESS）：

```java
    /**
     * Runs prePut/preDelete/preIncrement/preAppend coprocessor hook for input mutation in a batch
     * @param metrics Array of 2 ints. index 0: count of puts, index 1: count of deletes, index 2:
     *                count of increments and 3: count of appends
     */
    private void callPreMutateCPHook(int index, final WALEdit walEdit, final int[] metrics)
      throws IOException {
      Mutation m = getMutation(index);
      if (m instanceof Put) {
        if (region.coprocessorHost.prePut((Put) m, walEdit)) {
          // pre hook says skip this Put
          // mark as success and skip in doMiniBatchMutation
          metrics[0]++;
          retCodeDetails[index] = OperationStatus.SUCCESS;
        }
      } else if (m instanceof Delete) {
        Delete curDel = (Delete) m;
        if (curDel.getFamilyCellMap().isEmpty()) {
          // handle deleting a row case
          // TODO: prepareDelete() has been called twice, before and after preDelete() CP hook.
          // Can this be avoided?
          region.prepareDelete(curDel);
        }
        if (region.coprocessorHost.preDelete(curDel, walEdit)) {
          // pre hook says skip this Delete
          // mark as success and skip in doMiniBatchMutation
          metrics[1]++;
          retCodeDetails[index] = OperationStatus.SUCCESS;
        }
```

RegionObserver.prePut 的接口签名（2.6.7 推荐的三参版本；四参旧版 deprecated）。

RegionObserver.prePut 在 2.6.7 推荐三参版本 prePut(ObserverContext&lt;RegionCoprocessorEnvironment&gt; c, Put put, WALEdit edit)；默认实现会转调旧的四参版本并把 put.getDurability() 传进去。文档要求：调用 ObserverContext.bypass() 可跳过默认写入以及后续链式 coprocessor；不要在该方法返回后继续持有 put 里的 Cell 引用，需要就复制。由此可以看到写 hook 的语义：它可以在 WAL/MemStore 前改写 Put、生成额外 WALEdit，或直接绕过默认写。

写批次还有 preBatchMutate（拿 row lock 后、WAL append 前）与 postBatchMutate（completeMiniBatchOperations 中先调它再 super.completeMiniBatchOperations 完成 MVCC）；postPut/postDelete 在 doPostOpCleanupForMiniBatch 按成功条目调用。**这些 hook 都在主表 Region 内执行**；CP 用 RegionCoprocessorEnvironment.getConnection() 写索引表是另一个 Region 的独立写/WAL/MVCC，不是主表 WAL 的一部分。prePut 先写索引会在主表失败时留下孤儿；postPut 后写索引会在索引失败时漏索引——两种顺序都需幂等重试与对账。

读路径的 Scan hook 由 RSRpcServices.scan 触发：先 region.getCoprocessorHost().preScannerOpen(scan)（可修改 Scan；不能返回 Scanner），再用 region.getScanner(scan) 建核心 RegionScannerImpl，最后 postScannerOpen(scan, scanner) 允许返回包装后的 RegionScanner；如果 post hook 抛异常，代码会 scanner.close() 再抛出异常：

```java
    if (region.getCoprocessorHost() != null) {
      // preScannerOpen is not allowed to return a RegionScanner. Only post hook can create a
      // wrapper for the core created RegionScanner
      region.getCoprocessorHost().preScannerOpen(scan);
    }
    RegionScannerImpl coreScanner = region.getScanner(scan);
    Shipper shipper = coreScanner;
    RegionScanner scanner = coreScanner;
    try {
      if (region.getCoprocessorHost() != null) {
        scanner = region.getCoprocessorHost().postScannerOpen(scan, scanner);
      }
    } catch (Exception e) {
      // Although region coprocessor is for advanced users and they should take care of the
      // implementation to not damage the HBase system, closing the scanner on exception here does
      // not have any bad side effect, so let's do it
      scanner.close();
      throw e;
    }
```

preScannerOpen(ObserverContext&lt;RegionCoprocessorEnvironment&gt; c, Scan scan) 在 Scanner 打开前调用，不能返回 RegionScanner，只能修改 Scan；postScannerOpen(c, scan, RegionScanner s) 在核心 RegionScannerImpl 打开后调用，可以返回包装后的 scanner。文档同样要求不要在 hook 返回后持有 scanner 返回的 Cell 引用。

bulk load 不走 Put/Delete 的 WAL/MemStore，也不逐行触发 prePut；它走的是文件级 hook，例如 RegionObserver.preBulkLoadHFile(ctx, List&lt;Pair&lt;byte&#91;&#93;, String&gt;&gt; familyPaths)，参数是 {列族, HFile 路径} 列表，CP 可以增删要导入的文件。因此批量导入不会自动维护二级索引，必须在导入前生成索引 HFile、导入后单独构建/重建索引，不能假设 Put hook 会被调用。

---

## 四、关键流程走读

![一条 RowKey 的路由与预分区](07-RowKey设计与二级索引-figs/fig2-rowkey-routing-presplit.png)

图 2 把一次路由拆成“客户端查 meta 定位 → 按 [start,end) 边界匹配 → 直连 RS 二次校验”，同时把预分区的生命周期放在旁边：splitKeys 只决定初始 Region 边界，写入分布仍由 RowKey 的字节序决定；单调 RowKey 即使预分区也仍然集中到尾部。

### 4.1 一条 RowKey 的路由：客户端 → meta → Region

1. 客户端 `Table.put(put)` / Table.get(get) 或 RegionLocator.getRegionLocation(row) 取路由：HRegionLocator.getRegionLocation 调 connection.locateRegion(tableName,row,...)（内部查 hbase:meta 并缓存；reload=true 强制刷新；备副本可按 replicaId 查）。
2. 命中 RegionInfo 后按 startKey &lt;= row &lt; endKey 判断归属（MutableRegionInfo.containsRow/HRegion.rowIsInRange）；空 start/end 表示表首/表尾。
3. 客户端把请求发给该 Region 所在 RS；RS 的 HRegion 再做 rowIsInRange/checkRow 二次校验，不匹配抛 WrongRegionException，客户端刷新 locator 后重试（常见于刚 Split/Merge/迁移）。
4. **热点**：如果 row 单调落在最后一个 Region，全部写请求都进最后一个 Region 的 WAL、MemStore 与 Flush/Compaction；即使它只有 1 个 RS 处理，其它 Region 再空也没用。Region 的 Split（H4）是"数据量到阈值后分裂"，不是"自动把写打散到别的 Region"。

### 4.2 预分区的端到端状态

1. 客户端构造 splitKeys（N 个，通常按目标 RowKey 分布的边界，递增、非空、不重复），调用 Admin.createTable(desc, splitKeys)。
2. HBaseAdmin.createTableAsync 校验并排序 splitKeys，RequestConverter 发 CreateTable RPC；同步调用通过 CreateTableFuture 等表 enabled 且 Region 上线。
3. Master HMaster.createTable 走 ModifyRegionUtils.createRegionInfos 得到 N+1 个 RegionInfo，提交 CreateTableProcedure（H5 的 Procedure V2），按状态写 HDFS 目录、hbase:meta、分配 Region。
4. CreateTableFuture.waitForAllRegionsOnline 轮询 meta 的 RegionLocations，数到 (N+1) &#42; regionReplication 个已分配 Region 才返回；任一 Region 未上线会等到超时/失败。
5. **之后**：每个 Region 仍会随数据增长被 split policy（默认 SteppingSplitPolicy）自动 Split；预分区只保证初始并行度。如果 salt/hash 前缀分布与 splitKeys 不一致，或 RowKey 仍单调，预分区带来的并行度不会兑现。

### 4.3 热点与 RowKey 设计对照

| RowKey 方案 | 写入分布 | 范围/前缀扫描 | 适用与代价 |
|---|---|---|---|
| timestamp/自增 id/订单号递增 | 全落最后一个 Region（尾部热点） | 顺序范围扫描好 | 只适合可接受单点写的低吞吐，或配合反转/哈希 |
| reverse(time)（如 MAX-time） | 最新数据在范围前部，仍在"一个位置"（可能头部热点） | 按时间倒序范围扫好 | 最新数据热仍集中，不是分散；可配合 entityId 前缀 |
| hash(key) + key | 按 hash 均匀（hash 冲突/长耗时哈希要评估） | 等值查询好；范围/前缀扫描被破坏 | 点查/等值查询多、能接受范围查询失效 |
| salt(hash % B) + key | 均匀到 B 个桶 | 按 key 查需遍历 B 桶；按桶内 key 范围可扫 | B 与预分区对齐；B 过大查询放大、B 过小仍热点 |
| entityId + reverse(time) + seq | 同一 entity 集中但不同 entity 分散；若 entity 少则热点 | 单 entity 时间范围扫极佳 | 时序/订单/日志的典型复合键；需处理超热 entity |
| hash(indexValue) + indexValue + mainRowKey（索引表） | 索引值均匀（salt 桶） | 索引等值/前缀扫；回主表 BatchGet | 二级索引标准形态；多一次写/读和一致性问题 |

![二级索引的写入顺序与失败窗口](07-RowKey设计与二级索引-figs/fig3-index-write-window.png)

图 3 把二级索引的一致性难点压缩成“谁先写”的决策：prePut 先写索引会在主表失败时留下孤儿，postPut 后写索引会在索引失败时漏行；bulk load、快照/复制与异步队列又各有绕过或延迟窗口。正确性不靠跨表事务，而靠幂等、重试、对账与可重建。

### 4.4 二级索引读写流程与失败窗口

**同步 CP 索引（prePut 方案）**：应用 Put 进入主表 prePut → 索引 CP 用 env.getConnection() 写索引表（必要时 CheckAndMutate 判唯一）→ 索引成功才继续主表 WAL/MemStore/MVCC。若索引成功而主表失败，留"有索引无主数据"孤儿；索引写失败则主表不继续。把索引放到 postPut/postBatchMutate 则相反：主表已成功，索引失败会漏索引。更新/删除已索引列需读旧值（或由调用方带旧值）先删旧索引再写新索引；查询是"索引范围 Scan → 主表 BatchGet"，要过滤已删主行并按需去重。

**bulk load/快照/复制**：HFile bulk load 不触发 prePut/postPut，必须在导入前/后单独构建索引（或预生成索引 HFile）；快照/克隆/恢复只覆盖对应表，主表与索引表要同一编排、恢复后校验/重建；HBase replication 按表复制、不保证主表与索引表顺序/原子性，跨集群备库需独立校验或容忍滞后。Region Split/Merge/迁移只是数据移动，真正风险仍是主表与索引表两次写及中间态可见。

### 4.5 边界与故障表

| 场景 | 机制/原因 | 处理 |
|---|---|---|
| RowKey 为 null/空 | Mutation.checkRow 抛 IllegalArgumentException("Row %s is empty")/null | 校验业务主键；不允许空行 |
| RowKey > 32767 字节 | HConstants.MAX_ROW_LENGTH 校验失败（Row length ... &gt; 32767） | RowKey 用定长/哈希/短 ID；不要把整段 JSON/URL 作为 RowKey |
| 建表 splitKeys 有空/重复 | HBaseAdmin.createTableAsync 抛 IllegalArgumentException（"Empty split key"/"duplicate"） | 去空、去重、按字节序排序；检查 hex/字符串编码 |
| 预分区后仍单 Region 热 | RowKey 单调（时间/自增）；splitKeys 与业务前缀不匹配 | 改 RowKey 盐/哈希/反转；splitKeys 按桶/前缀切；监控尾部 Region |
| 范围 Scan 拆散/性能差 | salt/hash 在前缀破坏有序性；需 scatter-gather 多桶合并 | 等值查询用 hash/salt；范围查询保留有序前缀或用索引/外部系统 |
| prefix scan 漏/全表 | 只设置 PrefixFilter 或用了 setRowPrefixFilter 再混用 start/stop；或 stop 未按范围裁剪 | 用 Scan.setStartStopRowForPrefixScan，不与 withStart/withStop 混用；反向扫描检查方向 |
| WrongRegionException | 客户端 locator 缓存过期（Split/Merge/迁移） | 刷新 RegionLocator/重试；getRegionLocation(row, true)；不要吞掉异常 |
| 索引查询漏行/脏行 | CP 没加载/表描述符未挂 CP；pre/post 失败窗口；bulk load 未走 hook；快照/复制不同步；TTL 不一致 | 校验 CP 配置/日志/describe；对账任务；重建索引；统一 TTL；bulk load 同步生成索引 |
| 启用 CP 后 RS 异常退出 | hbase.coprocessor.abortonerror 默认 true；CP 非 IOException 或初始化失败 | 测试集群验证 CP；评估 abort 策略；生产设 false 前理解会卸载 CP/DoNotRetry 的语义；监控 CP 异常 |
| CP 写索引表变慢/死锁/放大 | 每次主表写多一次跨 Region RPC；批量小写入；同一 CP 递归/等待配额/连接池耗尽 | 批量化/异步队列；使用独立连接池与超时；避免在 CP 内同步查同表；测 P99 与 RPC 线程占用 |

---

## 五、设计取舍

- **复合 RowKey vs 索引表**：查询始终带 entityId 且要按时间范围扫时，entityId + reverse(time) + seq 最便宜——无第二张表、无一致性窗口、Scan 只走主表；代价是查询维度被主键绑定。索引表支持任意二级列，但写放大、读放大（索引 Scan + 主表 Get）与失败一致性都上升；优先把核心查询模式放进 RowKey，索引只补剩余查询。
- **预分区 vs 自动 Split**：预分区把建表初期的写/读并发铺开，避免从 1 个 Region 逐步裂开的热点；代价是 splitKeys 编码易错、Region 太多占管理资源、后续仍需 Split/Merge。显式 splitKeys 比 startKey/endKey/numRegions 可预测；按 salt 桶数与业务前缀设计，再让默认 SteppingSplitPolicy/`max.filesize=10GB` 接管增长（H4）。
- **盐/哈希 vs 反转**：reverse(timestamp) 保留同实体时间范围扫，但不解决多实体间最新数据集中；salt/hash 分散到 B 个桶，但牺牲全局有序范围，查询需 scatter-gather。通常 entityId + reverse(time)；entity 多且均匀时前缀已分散，不必再 salt；少数大 entity 可只在 entity 内加盐，或按业务拆分。
- **同步 CP vs 异步/离线索引**：同步 prePut 可在索引失败时阻止主表写，但增加写延迟/失败面，且仍有"索引成功主表失败"孤儿；postPut/异步延迟低但漏索引需补偿。更稳的通用方案是主写主表 + 可靠队列/CDC → 消费者幂等更新索引 → 周期性对账；强一致/复杂查询交给 Phoenix/ES/Solr 等外部系统更可控。
- **CP 与索引表自身的风险**：RegionCoprocessorHost 加载全局与表级 CP；默认 abortonerror=true 可让 RS 退出，设 false 又会卸载 CP/DoNotRetryIOException（索引悄悄停更）。表级 CP 绑定 JAR/表描述符版本，滚动重启可能新旧混跑；索引 RowKey 也可能因低基数列/长 RowKey 形成热点或膨胀，需 hash/盐、预分区、版本化与幂等。主表与索引表是两张表、两个 WAL/MVCC 域，行级原子性不跨表；可靠性来自重试、对账、可重建，而不是假装 CP 是跨表事务。

---

## 六、生产视角

### 6.1 默认值/关键约束速查（HBase 2.6.7）

2.6.7 里与 RowKey、预分区、前缀扫描和 Coprocessor 直接相关的约束/默认值可以归成三组：RowKey 长度与校验（MAX_ROW_LENGTH=32767 字节，null/空被 Mutation.checkRow 拒绝）、建表与预分区（N 个 splitKey 产生 N+1 个 Region，客户端排序并拒绝空/重复）、以及 Coprocessor 开关（全局/用户表默认启用、abortonerror=true；客户端 scanner 租约 60s、单次结果 2MB）。下面逐项说明。

| 项 | 默认 | 说明 |
|---|---|---|
| HConstants.MAX_ROW_LENGTH | 32767 | RowKey 最大字节数；实际建议远小于此值（几十到几百字节，索引需拼接 mainRowKey 时更要注意） |
| `Admin.createTable(desc, splitKeys)` | splitKeys.length + 1 个 Region | 空 splitKey/重复由 HBaseAdmin 拒绝；传 Range 重载至少 3 Region，内部 Bytes.split |
| HBaseAdmin 排序 | Bytes.BYTES_COMPARATOR | 客户端会排序 splitKeys；服务端 ModifyRegionUtils 按传入顺序建 Region，因此自定义工具直连 RPC 时要自己保证顺序/校验 |
| hbase.coprocessor.enabled / user.enabled | true / true | 全局 Region CP 与用户表 Region CP 的开关；关闭后表级/全局 CP 不加载（依赖索引的方案会失效） |
| hbase.coprocessor.abortonerror | true | CP 加载失败/非 IOException 异常是否 abort RS；生产需评估，改 false 会使 CP 被卸载并返回 DoNotRetryIOException |
| 表级 CP | TableDescriptorBuilder.setCoprocessor | 写入表描述符的 CoprocessorDescriptor（JAR/类名/优先级/属性）；需确认各 Region 加载一致 |
| Scan.setRowPrefixFilter | 2.5.0 起 deprecated | 用 setStartStopRowForPrefixScan；不能与 withStartRow/withStopRow 混用 |
| hbase.client.scanner.caching | 2147483647 | 默认一次 next 预取极大，生产通常调小以避免单次 RPC 过大；与二级索引查询的合并/batch 一起评估 |

### 6.2 常用检查

- hbase shell：list_regions 'table' 看 Region 边界/所在 RS/大小；describe 'table' 看列族并确认 table CP 是否挂上（部分版本显示 coprocessor）；scan 'hbase:meta', {FILTER=&gt;...} 或 hbck -details 检查 meta 与 Region 一致性；建表可用 create 't','cf', {SPLITS =&gt; &#91;...&#93;}（shell 的便捷方式，等价于 Admin splitKeys；参数语法以实际版本 help 'create' 为准）。
- Java/客户端：RegionLocator.getStartEndKeys() 核对边界、getRegionLocation(row, true) 强制刷新定位；批量导入前用 isTableAvailable(tableName) 确认所有 Region 上线（带 splitKeys 的重载 2.0 起 deprecated）；校验 RowKey 长度/编码。
- Master UI/指标：每个 Region 的写请求数、写字节、MemStore、Flush/Compaction 队列、StoreFile 大小、RIT；尾部 Region 的 read/write 倾斜；RS WAL sync 延迟；索引表读写延迟与大小；建表/Region Split/Merge 事件。
- 索引对账：定期/抽样对比主表与索引表（按主键/时间窗口）；索引 CP 的关键日志（RegionCoprocessorHost、index put 失败、abort/IO 异常、重试）；bulk load/快照/复制/恢复后的全量或增量索引重建；metrics 里 CP 执行时延与异常。
- 容量：RowKey 平均/最大长度、索引表写放大、HFile 大小、Region 数与每 RS Region 数；长 RowKey（尤其索引值+主键拼很长）会推高 HFile/BlockCache 消耗、降低单 Block 有效 Cell 数。

### 6.3 常见问题与处理

| 现象 | 常见原因 | 处理 |
|---|---|---|
| 写入慢/尾部 Region 超载 | RowKey 单调（时间戳/自增 ID），预分区无效 | 监控 Region 写倾斜；用 entity 前缀/盐/哈希/反转时间重构 RowKey；重新建表迁移或双写+切换；预分区与桶对齐 |
| 建表后 Region 数与预期不符/建表失败 | splitKeys 重复/空/未按字节序；startKey/endKey/numRegions 的 Bytes.split 结果不符合预期；RegionReplication 计数；Region 未全部上线超时 | 打印并校验 splitKeys；优先显式 splitKeys；用 getStartEndKeys()/list_regions/isTableAvailable(tableName) 核对；查 Master Procedure/Assignment 日志（H5） |
| RowKey 报长度/空值错误 | Mutation.checkRow：null/空/>32767；Index RowKey 拼接后超长 | 业务侧校验；缩短 RowKey/索引值；索引表只存必要 mainRowKey，不把大 JSON 放 RowKey |
| 二级索引查询漏数据/重复/脏数据 | CP 未加载/表描述符 CP 不一致；pre/post 失败窗口；bulk load 绕过 Put hook；快照/复制/恢复未同步；旧索引未删；TTL 不一致 | 检查 CP 加载与日志；对账+重建；bulk load 流程统一生成索引；主/索引表同快照/备份；删除旧索引要读旧值；统一 TTL/版本策略 |
| 开索引 CP 后 RS 崩溃/请求 DoNotRetry | hbase.coprocessor.abortonerror 默认 true；CP 初始化或运行时非 IOException；设 false 后 CP 被卸载 | 先在 staging 验证 CP/异常处理；观察 RegionCoprocessorHost/RS 日志；合理选择 abort 策略并监控 CP 状态；不要在 CP 里做重逻辑 |
| CP 写索引导致写延迟/死锁/超时 | CP 内同步跨 Region RPC；批量太小；连接/线程池/配额耗尽；同一 Region 递归写 | 批量/异步化索引更新（队列/CDC/对账）；限制 CP 超时与重试；避免 CP 内查同表；压测 P99 与 RPC handler 占用 |
| prefix scan 扫很多或结果为空 | 只设 PrefixFilter 无 start/stop；混用 setRowPrefixFilter 与 withStartRow/withStopRow；反向 Scan 方向错；前缀编码与写入不一致（ASCII/二进制/大小写） | 用 setStartStopRowForPrefixScan；确认不能与 withStart/Stop 混用；检查 RowKey 编码和 byte 边界；用 ClientUtil.calculateTheClosestNextRowKeyForPrefix 验证 stop |
| 按索引查很快变慢/索引表也热点 | 索引值低基数（状态/性别）、未加盐或桶与预分区不对齐；每条主数据多行索引导致索引表很大 | 索引键 hash/salt 分桶 + 预分区；避免低基数列单独索引或加时间分片；覆盖列/回表取舍；监控索引表 Region 倾斜 |
| 索引更新冲突/唯一性无法保证 | 多写并发更新同一索引行；唯一索引没有 CAS/唯一约束；后写覆盖前写 | 唯一索引用条件写/CAS 或外部唯一约束并在冲突时走补偿；非唯一索引把 mainRowKey 拼入 key；业务接受最终一致时用对账修复 |
| 从快照/批量恢复后索引失真 | 只恢复主表/只恢复索引表；bulk load 未触发 hook；复制延迟/断点 | 恢复后重建索引或校验；索引表纳入备份/快照编排；批量导入流程显式构建索引；监控对账差异 |

---

## 七、横向对比与面试映射

| 问题 | 一句话回答 | 源码/机制依据 |
|---|---|---|
| HBase 的主键是什么？ | RowKey；Region 按 RowKey 字节范围切，HFile 按 RowKey 字节序排；hbase:meta 只是 Region 路由 | MutableRegionInfo.containsRow、HRegion.rowIsInRange、Bytes.compareTo、HRegionLocator.getRegionLocation |
| RowKey 最大多少？能空吗？ | 最大 HConstants.MAX_ROW_LENGTH = Short.MAX_VALUE = 32767 字节；null/空被 Mutation.checkRow 拒绝 | HConstants、Mutation.checkRow；Scan 边界也有长度校验 |
| 字符串/数字怎么编码进 RowKey？ | 建议固定宽度、可比较的字节编码（如 Bytes.toBytes(long) 大端 8 字节）；无符号字节序排序，与 Java String 字符序可能不同 | Bytes.compareTo；CellComparator 行比较 |
| 预分区怎么建？ | Admin.createTable(desc, byte&#91;&#93;&#91;&#93; splitKeys)；客户端校验/排序 splitKeys（空/重复抛 IllegalArgumentException），N 个 splitKey 建 N+1 个 Region；Master ModifyRegionUtils.createRegionInfos 按序生成 | HBaseAdmin.createTableAsync、HMaster.createTable、ModifyRegionUtils.createRegionInfos、CreateTableProcedure |
| 预分区能解决热点吗？ | 不能自动解决；它只设初始边界。RowKey 单调（时间/自增）仍会把全部写打到最后一个 Region，必须改 RowKey 分布（盐/哈希/反转/复合） | 写入按 start&lt;=row&lt;end 路由；SteppingSplitPolicy/自动 Split 只按数据量分裂（H4） |
| 前缀查询怎么写？ | Scan.setStartStopRowForPrefixScan(prefix)（旧 setRowPrefixFilter deprecated）；start=prefix，stop=calculateTheClosestNextRowKeyForPrefix；不能和 withStart/Stop 混用；PrefixFilter 是 Filter 层替代 | Scan、ClientUtil、PrefixFilter |
| HBase 有原生二级索引吗？ | 2.6.7 核心没有；RowKey 是唯一排序键；二级索引靠复合 RowKey、索引表（客户端/CP 同步）或 Phoenix/Lily/ES/Solr 等外部系统 | 本文源码核对（核心仅有 Region/Coprocessor SPI，无内置索引维护路径） |
| 怎么用 Coprocessor 做索引？ | 实现 RegionCoprocessor.getRegionObserver() 返回 RegionObserver；写用 prePut/preDelete/preBatchMutate，读用 preScannerOpen/postScannerOpen；通过 getConnection() 写索引表；全局限流/表级 CP 配置加载 | RegionCoprocessor、RegionObserver、RegionCoprocessorHost、HRegion.callPreMutateCPHook、RSRpcServices.scan |
| CP 默认出错会怎样？ | `hbase.coprocessor.abortonerror=true` 默认：非 IOException 异常 abort RS；改 false 则卸载 CP 并给客户端 DoNotRetryIOException；IOException 返回客户端 | CoprocessorHost、RegionObserver 接口注释 |
| 为什么 bulk load 要单独建索引？ | HFile bulk load 不走 Put/Delete/WAL/MemStore 路径，不触发 prePut；仅有 preBulkLoadHFile/postBulkLoadHFile 等文件级 hook | RegionObserver.preBulkLoadHFile；批量导入流程独立生成索引/重建 |
| 主表与索引表原子吗？ | 不原子；两张表/多个 Region、各自 WAL/MVCC；行/表级无跨表事务，需幂等+对账+补偿或重建 | H6 MVCC 是 Region 级；CP hook 只是同一请求中的两个独立写 |

---

## 八、写在最后

RowKey 设计可以总结成三句话：**第一，RowKey 是唯一物理主键，决定了 Region 路由、HFile 排序和 Scan 范围；第二，预分区只设初始边界，分散热点必须靠 RowKey 本身（盐/哈希/反转/复合），别指望切片自动散写；第三，HBase 2.6.7 核心没有原生二级索引，二级索引是另一张表/外部系统，Coprocessor 能把维护挂到写读上，但跨表没有原子性，必须把幂等、重试、对账、可重建当作设计的一部分。** 记住"start 含、end 不含"、MAX_ROW_LENGTH=32767、setStartStopRowForPrefixScan 不能和 start/stop 混用，以及 hbase.coprocessor.abortonerror 默认 true 的可用性风险。

下一篇 **H8 · HBase 运维与调优：从 JVM/RegionServer 到 Compaction、BlockCache 与故障处置**，会把 H1–H7 的源码结论落到参数、指标、诊断路径与容量规划：堆内存/GC、MemStore/Flush/Compaction/BlockCache 调优、Region 数与热点、meta/副本/高可用、慢请求与 RIT、常见故障决策表。这也是 HBase 子系列收官，之后整理 HBase 索引与系列总纲。

> **本文校验**：HBase 2.6.7（rel/2.6.7，commit a1fad67ad9df4e81335b0524efbc7743fd6be811）；代码片段来自 Mutation、MutableRegionInfo、HRegion、HRegionLocator、RegionLocator、HBaseAdmin、HMaster、ModifyRegionUtils、Scan、ClientUtil、PrefixFilter、RSRpcServices、RegionObserver、RegionCoprocessor、CoprocessorHost、RegionCoprocessorHost 等源码（节选）；"HBase 2.6.7 核心无原生二级索引"基于该版本源码树（只有 Region/Coprocessor SPI，无内置索引表维护实现）；默认值来自 `hbase-default.xml`、HConstants、CoprocessorHost、Scan 等。
