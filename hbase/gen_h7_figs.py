#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H7 内容配图（手机版）：HBase RowKey 设计与二级索引。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-rowkey-index.png", FIG_DIR / "web" / "fig1-rowkey-index.jpg")
