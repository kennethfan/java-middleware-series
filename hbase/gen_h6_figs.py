#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H6 内容配图（手机版）：HBase MVCC 与并发读写。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-MVCC与并发读写-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase MVCC 与并发读写", "writeNumber / readPt：版本靠过滤",
                  ["写：begin → WAL seqId → MemStore → completeAndWait",
                   "读：固定 readPt → 跳过 seqId > readPt → flush 不换读点"])
    y = section(b, y, "① 写：writeNumber 从分配到可见", ORANGE)
    y = step(b, y, "mvcc.begin()", "writePoint+1；WriteEntry 入 writeQueue", ORANGE)
    y = step(b, y, "WAL stamp", "FSWALEntry 把 writeNumber 盖章到 Cell seqId", ORANGE)
    y = step(b, y, "写 MemStore", "active segment 存入；版本链多一版", ORANGE)
    y = step(b, y, "completeAndWait", "complete 推 readPoint；等自己可见", ORANGE)
    y = step(b, y, "complete（失败/marker）", "失败 finally 也 complete 清队列", ORANGE, arrow_next=False)

    y = section(b, y, "② MVCC 队列：按头推进（head-of-line）", ORANGE)
    y = card(b, y, [
        "writePoint：最大已分配写编号（begin 递增）",
        "readPoint：连续 complete 的前缀最高编号",
        "队头未完成 → 后面写 completed 也不能推进",
        "completeAndWait 被卡时 waitForRead 每 10ms 查",
        "STUCK for ... millis 日志 = 队头在途写未完成",
        "advanceTo 要求 readPoint == writePoint（无在途）",
    ], color=BLUE)

    y = section(b, y, "③ 读：RegionScannerImpl 冻结 readPt", ORANGE)
    y = step(b, y, "Scan/Get 进入", "RegionScannerImpl 构造时决定 readPt", ORANGE)
    y = step(b, y, "readPoint 选择", "mvccReadPoint > 0 / nonce / getReadPoint(isolation)", ORANGE)
    y = step(b, y, "默认 READ_COMMITTED", "用 mvcc.getReadPoint()；READ_UNCOMMITTED=Long.MAX", ORANGE)
    y = step(b, y, "注册 scannerReadPoints", "读点放入 map；关闭/异常 remove", ORANGE)
    y = step(b, y, "StoreScanner/MemStore", "同一 readPt 传到底层 scanners", ORANGE, arrow_next=False)

    y = section(b, y, "④ 过滤：三层都跳过 seqId > readPt", ORANGE)
    y = card(b, y, [
        "StoreScanner.readPt final；创建时传入",
        "StoreFileScanner：cur.seqId > readPt → hfs.next()",
        "SegmentScanner.updateCurrent：seqId <= readPoint 才取",
        "DefaultMemStore.getScanners：active + snapshot",
        "HFile 命中 BlockCache 也在 scanner 输出层过滤",
        "Get 每次新建 scanner → 写 complete 后可见",
    ], color=TEAL)

    y = section(b, y, "⑤ Scan 一致性：readPt 固定不变", ORANGE)
    y = step(b, y, "Scan 打开", "readPt 固定在创建时；后续新写不可见", ORANGE)
    y = step(b, y, "flush 发生", "HFile/MemStore 层切换；StoreScanner 重开", ORANGE)
    y = step(b, y, "reopenAfterFlush", "重 seek 新 scanners，仍用同一个 readPt", ORANGE)
    y = step(b, y, "正常 flush", "maxFlushedSeqId 更新；数据层改变、可见性不变", ORANGE)
    y = step(b, y, "recovery flush", "mvcc.advanceTo(flushSeq) 让恢复出的 HFile 可见", ORANGE, arrow_next=False)

    y = section(b, y, "⑥ smallestReadPoint 保护旧版本", ORANGE)
    y = step(b, y, "HRegion.getSmallestReadPoint", "min(mvcc.readPoint, 所有 open scanner readPt)", ORANGE)
    y = step(b, y, "upsert", "maxVersions==1 的 delta：传 smallestReadPoint", ORANGE)
    y = step(b, y, "MutableSegment.upsert", "只删 Put 且 seqId <= readpoint；至少留一版", ORANGE)
    y = step(b, y, "Compactor", "smallestReadPoint + minSeqIdToKeep → 保留/清 seqId", ORANGE)
    y = step(b, y, "长 Scan 不关", "钉住 smallestReadPoint → 旧版本/墓碑留到关闭", ORANGE, arrow_next=False)

    y = section(b, y, "⑦ flush 同步点 & 默认/易错", ORANGE)
    y = card(b, y, [
        "getNextSequenceId：mvcc.begin + completeAndWait",
        "marker：WALKey(mvcc)→append/sync→complete",
        "START 不 sync；COMMIT sync=true",
        "flushOpSeqId 走 MVCC，但 reader 不看 marker",
        "默认 READ_COMMITTED；Get 取新、Scan 固定 readPt",
        "读点锁开关默认 false（单 ReentrantLock）",
        "读不拿行锁；同行写串行；无跨行全局快照",
        "下一篇 H7：RowKey 设计、预分区与二级索引",
    ], color=ORANGE)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 读点与版本可见性", "三种读点：可见性与清理",
                  ["writePoint 是最大分配号；readPoint 是连续完成水位",
                   "readPt 是 Scanner 冻结水位；smallestReadPoint 是清理保护线"])
    y = section(b, y, "① 写队列与 readPoint", ORANGE)
    y = card(b, y, [
        "writeQueue 按 writeNumber 顺序保存 WriteEntry",
        "begin：writePoint++，入队，并可顺带分配 WAL 槽位",
        "complete：从队头连续 completed 前缀推进 readPoint",
        "队头未完成：后面的写即使 complete 也推不动",
        "completeAndWait：自己仍不可见则 waitForRead",
        "advanceTo：仅 readPoint == writePoint 时可推进",
    ], color=BLUE)

    y = section(b, y, "② 三种读点", ORANGE)
    y = rows_card(b, y, [
        ("readPoint", "MVCC 的连续完成水位；默认 Get/新 Scan 取它"),
        ("readPt", "某 Scanner 创建时冻结；过滤 seqId > readPt 的 Cell"),
        ("smallestReadPoint", "min(readPoint, 所有开放 Scanner 的 readPt)"),
    ], color=TEAL)

    y = section(b, y, "③ 读过滤与清理边界", ORANGE)
    y = card(b, y, [
        "读：HFile / MemStore scanner 都跳过 seqId > readPt",
        "默认 READ_COMMITTED；UNCOMMITTED=Long.MAX",
        "delta upsert：只删 ≤ smallestReadPoint 的旧 Put",
        "Compactor：按 smallestReadPoint 决定保留/清理版本",
        "长 Scan 钉住旧 readPt → 旧版本无法清理",
        "advanceTo 遇在途写 → Already used this mvcc",
    ], color=AMBER)
    y = footer_box(b, y, ["不变量：任何清理只能删除所有开放 Scanner 都看不见的版本。"], color=TEAL)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 一次 Put 从 begin 到 Get 可见", "写编号盖章、完成推进、读按水位过滤",
                  ["输入：一次写事务的 WriteEntry；输出：后续新读可见",
                   "同一条编号贯穿 WAL、MemStore 与 Scanner 过滤"])
    y = section(b, y, "① 写路径", ORANGE)
    y = step(b, y, "begin", "writePoint++；WriteEntry 入 writeQueue", ORANGE)
    y = step(b, y, "WAL 盖章", "stampRegionSequenceId：Cell/WALKey seqId = writeNumber", ORANGE)
    y = step(b, y, "写 MemStore", "写进 active segment；此时尚未 complete", ORANGE)
    y = step(b, y, "complete", "标记 completed；按队头连续前缀推进 readPoint", ORANGE)
    y = step(b, y, "completeAndWait", "若自身仍不可见，waitForRead 等前面写完成", ORANGE, arrow_next=False)

    y = section(b, y, "② 读路径", ORANGE)
    y = step(b, y, "新 Get / Scan", "RegionScannerImpl 取 readPt = getReadPoint()", ORANGE)
    y = step(b, y, "过滤", "StoreFileScanner/MemStore 跳过 seqId > readPt", ORANGE)
    y = step(b, y, "结果", "旧 readPt 看不到新写；新 readPt 能看到", ORANGE, arrow_next=False)

    y = section(b, y, "③ 可见性对照", TEAL)
    y = rows_card(b, y, [
        ("写完成前 Get", "readPt < writeNumber；返回旧值"),
        ("写完成后 Get", "readPt ≥ writeNumber；返回新值"),
        ("早先打开的 Scan", "readPt 冻结；仍看旧值"),
        ("长 Scan 未关", "smallestReadPoint 被拉低；旧版本保留"),
    ], color=TEAL)

    y = section(b, y, "④ 失败与边界", ORANGE)
    y = card(b, y, [
        "写异常：finally 中 mvcc.complete(writeEntry)",
        "不做 completeAndWait，避免再等待；队列不永久卡住",
        "marker：complete 即可，客户端不读 marker",
        "advanceTo：要求 readPoint == writePoint，否则抛错",
        "READ_UNCOMMITTED：readPt=Long.MAX_VALUE，脏读",
    ], color=AMBER)
    y = footer_box(b, y, ["不变量：写编号先盖章，完成按队列推进；读只按自己的水位过滤。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-mvcc-visibility.png", FIG_DIR / "web" / "fig1-mvcc-visibility.jpg")

    svg_path2 = Path("/tmp/hbase-h6-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-readpoints-boundaries.png", FIG_DIR / "web" / "fig2-readpoints-boundaries.jpg")

    svg_path3 = Path("/tmp/hbase-h6-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-put-to-get-visibility.png", FIG_DIR / "web" / "fig3-put-to-get-visibility.jpg")
