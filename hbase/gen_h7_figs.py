#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H7 内容配图（手机版）：HBase RowKey 设计与二级索引。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-RowKey设计与二级索引-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase RowKey 设计与二级索引", "RowKey 定路由，预分区只管起点",
                  ["热点：RowKey 单调 → 尾 Region；盐/哈希/反转才能分散",
                   "索引：核心无原生二级索引；索引表 + CP，无跨表事务"])
    y = section(b, y, "① RowKey：路由、排序与长度上限", ORANGE)
    y = step(b, y, "RowKey = byte[]", "非空；MAX_ROW_LENGTH=32767", ORANGE)
    y = step(b, y, "无符号字节序", "Bytes.compareTo；start 含、end 不含", ORANGE)
    y = step(b, y, "Region 路由", "hbase:meta；start <= row < end", ORANGE)
    y = step(b, y, "HFile 排序", "RowKey 第一排序键 → 范围/前缀扫", ORANGE, arrow_next=False)

    y = section(b, y, "② 预分区：从 splitKeys 到 Region", ORANGE)
    y = step(b, y, "Admin.createTable(desc, splitKeys)", "客户端校验：空/重复/排序", ORANGE)
    y = step(b, y, "Request → HMaster", "RequestConverter 发 CreateTable RPC", ORANGE)
    y = step(b, y, "ModifyRegionUtils", "N 个 splitKey → N+1 个 RegionInfo", ORANGE)
    y = step(b, y, "CreateTableProcedure", "FS layout → meta → assign regions", ORANGE)
    y = step(b, y, "waitForAllRegionsOnline", "(N+1) × replica 全部上线", ORANGE, arrow_next=False)

    y = section(b, y, "③ 热点：预分区不改变 RowKey 落点", ORANGE)
    y = card(b, y, [
        "时间戳/自增 ID 单调 → 尾部 Region 单点",
        "预分区不改变落点；只会把范围先切好",
        "盐/hash 前缀均匀 → 范围扫要 scatter-gather",
        "reverse(time) 保留同实体时间范围",
        "entityId + reverse(time) + seq：把查询进主键",
    ], color=BLUE)

    y = section(b, y, "④ 前缀 Scan：start/stop 裁剪", ORANGE)
    y = card(b, y, [
        "Scan.setStartStopRowForPrefixScan(prefix)",
        "start=prefix；stop=前缀按无符号 +1",
        "末尾 0xFF 进位；全 FF → EMPTY_END_ROW",
        "不能跟 withStartRow/withStopRow 混用",
        "setRowPrefixFilter 已废弃；PrefixFilter 是 Filter",
    ], color=TEAL)

    y = section(b, y, "⑤ 索引表：把二级列变成 RowKey", ORANGE)
    y = card(b, y, [
        "非唯一：salt + indexValue + mainRowKey → 不覆盖",
        "唯一：hash(indexValue) + indexValue；CAS 判重",
        "查询：索引 Scan → mainRowKey → 主表 BatchGet",
        "覆盖列减少回表；写放大与一致性成本上升",
    ], color=TEAL)

    y = section(b, y, "⑥ Coprocessor：写/读 hook", ORANGE)
    y = step(b, y, "prePut/preDelete", "HRegion.callPreMutateCPHook；早于 WAL/MemStore", ORANGE)
    y = step(b, y, "env.getConnection()", "写索引表 = 另一 Region 的独立写/MVCC", ORANGE)
    y = step(b, y, "preScannerOpen", "RSRpcServices.scan 可改 Scan", ORANGE)
    y = step(b, y, "postScannerOpen", "可包装 RegionScanner；异常要 close", ORANGE)
    y = step(b, y, "preBulkLoadHFile", "bulk load 不走 prePut；索引单独建", ORANGE, arrow_next=False)

    y = section(b, y, "⑦ 一致性与默认风险", ORANGE)
    y = card(b, y, [
        "索引与主表没有跨表事务；pre/post 都有失败窗口",
        "abortonerror=true：CP 异常可能 abort RS",
        "bulk load/快照/复制/重试 → 索引漂移",
        "幂等 + 对账 + 可重建；快照恢复后校验索引",
        "索引表也会热点：hash/盐 + 预分区",
        "下一篇 H8：运维与调优",
    ], color=ORANGE)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一条 RowKey 的路由与预分区", "客户端查 meta，再按 [start,end) 落到 RS",
                  ["输入：RowKey 字节串；输出：目标 Region 与 RS",
                   "预分区只用 splitKeys 设初始边界"])
    y = section(b, y, "① 路由", ORANGE)
    y = step(b, y, "客户端定位", "RegionLocator → connection.locateRegion()", ORANGE)
    y = step(b, y, "hbase:meta", "按 RowKey 找 [startKey,endKey) 与 RS", ORANGE)
    y = step(b, y, "边界判定", "start <= row < end；空边界=表首/表尾", ORANGE)
    y = step(b, y, "直连 RS", "HRegion.rowIsInRange 二次校验", ORANGE)
    y = step(b, y, "位置过期", "WrongRegionException → reload 后重试", ORANGE, arrow_next=False)

    y = section(b, y, "② 预分区", ORANGE)
    y = step(b, y, "splitKeys 校验", "排序；拒绝空 key / 重复 key", ORANGE)
    y = step(b, y, "建 RegionInfo", "N 个 splitKey → N+1 个 Region", ORANGE)
    y = step(b, y, "CreateTableProcedure", "写 HDFS/meta/分配；等全部上线", ORANGE)
    y = step(b, y, "自动 Split", "数据增长后由 SteppingSplitPolicy 接管", ORANGE, arrow_next=False)

    y = section(b, y, "③ 热点与边界", TEAL)
    y = card(b, y, [
        "RowKey 单调 → 写集中到最后一个 Region",
        "盐/哈希/反转把前缀打散；范围查询可能变 scatter",
        "salt 桶数要与 splitKeys 对齐",
        "0xFF 前缀 stop 为空；全 0xFF 无后缀",
        "RowKey 上限 32767 字节；null/空被 checkRow 拒绝",
    ], color=AMBER)
    y = footer_box(b, y, ["不变量：start 含、end 不含；预分区只是初始边界，不负责散写。"], color=TEAL)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 二级索引的写入顺序与失败窗口", "同步索引：谁先写，谁承担孤儿或漏行",
                  ["主表 RowKey 与索引表 RowKey 配对",
                   "两张表各有 WAL/MVCC，没有跨表事务"])
    y = section(b, y, "① 数据关系", ORANGE)
    y = card(b, y, [
        "主表：mainRowKey → 业务列",
        "索引表 RowKey = hash(index) + index + mainRow",
        "索引表 value = mainRow；查询：索引 Scan → 主表 Get",
        "更新已索引列：读旧值，删旧索引再写新索引",
    ], color=BLUE)

    y = section(b, y, "② 写入顺序与失败窗口", ORANGE)
    y = rows_card(b, y, [
        ("prePut 写索引", "索引成功、主表失败 → 有索引无主数据（孤儿）"),
        ("postPut 写索引", "主表成功、索引失败 → 有主数据无索引（漏行）"),
        ("异步 / 队列", "主表先成功；索引最终一致，需重放/对账"),
        ("bulk load", "不走 prePut；必须单独生成/重建索引"),
        ("快照 / 复制", "主表与索引表需同一编排；跨表不原子"),
    ], color=AMBER)

    y = section(b, y, "③ 决策与兜底", TEAL)
    y = card(b, y, [
        "同步 CP：延迟↑、失败面↑、仍有孤儿要清理",
        "异步/可靠队列：延迟低，但要幂等消费+对账",
        "唯一索引：CheckAndMutate/唯一约束 + 冲突补偿",
        "非唯一索引：mainRowKey 拼进索引 RowKey",
        "统一 TTL/版本策略；定期对账 + 可重建",
        "CP 默认 abortOnError=true；评估可用性风险",
    ], color=TEAL)
    y = footer_box(b, y, ["不变量：跨表没有原子提交；正确性靠幂等、重试、对账与重建。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-rowkey-index.png", FIG_DIR / "web" / "fig1-rowkey-index.jpg")

    svg_path2 = Path("/tmp/hbase-h7-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-rowkey-routing-presplit.png", FIG_DIR / "web" / "fig2-rowkey-routing-presplit.jpg")

    svg_path3 = Path("/tmp/hbase-h7-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-index-write-window.png", FIG_DIR / "web" / "fig3-index-write-window.jpg")
