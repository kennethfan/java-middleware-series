#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H4 内容配图（手机版）：Compaction、Region Split 与 Merge。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-Compaction与Region分裂-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase 合并与分裂", "Compaction 降读放大，Split/Merge 调边界",
                  ["Compaction：选文件 → 归并 → 新 HFile → 删旧",
                   "Split/Merge：Reference 指回 HFile + Meta 切换，不搬数据"])
    y = section(b, y, "① Compaction：选文件 → Compactor 归并", ORANGE)
    y = step(b, y, "flush / Checker / 用户", "触发 HStore.requestCompaction 或 CompactSplit", ORANGE)
    y = step(b, y, "selectCompaction", "Exploring 策略选子集；min 3/max 10/ratio 1.2", ORANGE)
    y = step(b, y, "Compactor.compact", "多路扫描归并 → 写 .tmp 新 HFile", ORANGE)
    y = step(b, y, "HStore.doCompaction", "commit tmp → replace → WAL marker → 删旧", ORANGE, arrow_next=False)

    y = section(b, y, "② 语义：major 不等于一定清 deletes", ORANGE)
    y = card(b, y, [
        "min 3 / max 10 / ratio 1.2；offpeak ratio 5.0",
        "min.size=128MB；major 周期 7 天 ±50% jitter",
        "allFiles=true → COMPACT_DROP_DELETES",
        "否则 RETAIN：Delete/TTL/旧版本继续保留",
        "默认 ExploringCompactionPolicy；throttle 2.5GB",
    ], color=BLUE)

    y = section(b, y, "③ Split：Stepping 阈值 + 引用守卫", ORANGE)
    y = step(b, y, "checkSplit", "policy.shouldSplit + 最大 Store 的 midKey", ORANGE)
    y = step(b, y, "Stepping", "本 RS 同表 1 个 → 2×flush=256MB；否则 10GB", ORANGE)
    y = step(b, y, "limit / refs", "regionSplitLimit=1000；带 reference 不 split", ORANGE)
    y = step(b, y, "SplitRequest", "READY_TO_SPLIT → Master Procedure", ORANGE, arrow_next=False)

    y = section(b, y, "④ Split 执行：Reference + Meta 切换", ORANGE)
    y = card(b, y, [
        "prepare：快照 / 表修改 / Region 状态检查",
        "关闭并卸载父 Region；checkClosed",
        "createDaughterRegions：splits 下 Reference",
        "写 maxSeqId 文件 → updateMeta 两个子 Region",
        "打开子 Region；postSplit；父目录后续清理",
        "split 不复制 HFile；子 Region 读引用区间",
    ], color=AMBER)

    y = section(b, y, "⑤ Merge：相邻 Region 合成一个", ORANGE)
    y = step(b, y, "checkRegionsToMerge", "同表 / 相邻或重叠 / 在线 / 默认副本", ORANGE)
    y = step(b, y, "prepareMergeRegion", "merge switch、快照、merge qualifier 检查", ORANGE)
    y = step(b, y, "关闭原 Region", "unassign 并 checkClosed", ORANGE)
    y = step(b, y, "createMergedRegion", "merges 下 top Reference 指向原 HFile", ORANGE)
    y = step(b, y, "updateMeta + 打开 merged", "原目录等 Compaction / CatalogJanitor 清理", ORANGE, arrow_next=False)

    y = section(b, y, "⑥ Reference：不搬数据，靠 Compaction 收尾", TEAL)
    y = card(b, y, [
        "split reference：文件名 + 父 Region 编码后缀",
        "merge reference：Reference.createTopReference",
        "HStore.getSplitPoint 拒绝带 reference 的 Store",
        "Compaction 实体化 / 清理引用后才释放父 HFile",
        "merge 前查 hasMergeRegions；Normalizer 默认关",
    ], color=TEAL)

    y = section(b, y, "⑦ 默认值与易错点", ORANGE)
    y = card(b, y, [
        "默认策略 Exploring，不是 RatioBased",
        "major ≠ 一定清 deletes；看 isAllFiles",
        "split 后 HFile 数不减少，要靠 Compaction",
        "默认 split=Stepping；max.filesize 10GB±12.5%",
        "Normalizer：merge.enabled=true；表级默认 false",
        "Normalizer：≥3 Region / ≥3 天 / ≥1MB / ≤100",
        "下一篇 H5：SCP、Procedure V2、WAL 分裂与恢复",
    ], color=ORANGE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 一次 flush 后的两条路", "Compaction 降读放大，Split 调边界",
                  ["输入：新 HFile + 当前 Region/Store 状态",
                   "输出：更少 HFile 或两个子 Region + Meta 更新"])
    y = section(b, y, "① 触发与分叉", ORANGE)
    y = step(b, y, "flush 完成", "MemStoreFlusher：flushResult.isCompactionNeeded()", ORANGE)
    y = step(b, y, "checkSplit", "region.checkSplit()：策略阈值 + splitPoint", ORANGE)
    y = step(b, y, "Compaction 请求", "requestSystemCompaction → CompactSplit", ORANGE)
    y = step(b, y, "Split 请求", "requestSplit → READY_TO_SPLIT → Master", ORANGE, arrow_next=False)

    y = section(b, y, "② Compaction 主链路", ORANGE)
    y = step(b, y, "选择", "Exploring：min 3 / max 10 / ratio 1.2 / size", ORANGE)
    y = step(b, y, "执行", "Compactor：多路归并 → 写 .tmp", ORANGE)
    y = step(b, y, "提交", "commitStoreFiles → WAL marker → 删旧文件", ORANGE)
    y = step(b, y, "效果", "文件数↓、读放大↓；写放大与临时空间↑", ORANGE, arrow_next=False)

    y = section(b, y, "③ Split 主链路", ORANGE)
    y = step(b, y, "判断", "Stepping：1 个同表 Region → 256MB，否则 10GB", ORANGE)
    y = step(b, y, "父关闭", "SplitTableRegionProcedure：unassign + checkClosed", ORANGE)
    y = step(b, y, "建引用", "splits 目录：Reference/HFileLink 指父 HFile", ORANGE)
    y = step(b, y, "Meta 切换", "写两个子 Region；此时不可回滚", ORANGE)
    y = step(b, y, "打开子", "AssignProcedure；父目录后续清理", ORANGE, arrow_next=False)

    y = section(b, y, "④ Merge 路径", TEAL)
    y = card(b, y, [
        "Merge：同表相邻/在线/默认副本 + merge 开关",
        "关闭原 Region → 新 Region 引用原 HFile",
        "updateMeta 后不可回滚；父目录等清理",
        "Normalizer 默认关闭，需显式开启",
    ], color=TEAL)
    y = footer_box(b, y, ["不变量：Split/Merge 不复制 HFile；引用要靠 Compaction 消化。"], color=TEAL)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · Split/Merge 的状态、引用与 Meta 切换", "关父 → 子女引用 → 改 Meta → 开新 Region",
                  ["Reference 不是数据拷贝；父目录由 CatalogJanitor 清理",
                   "Meta 更新前可回滚，更新后只能重试完成"])
    y = section(b, y, "① Split 状态", ORANGE)
    y = step(b, y, "OPEN", "父 Region 正常服务", ORANGE)
    y = step(b, y, "SPLITTING", "prepare：快照/表修改/状态检查", ORANGE)
    y = step(b, y, "CLOSE_PARENT", "unassign 父；checkClosed", ORANGE)
    y = step(b, y, "DAUGHTERS", "splits 下建 Reference，提交子目录", ORANGE)
    y = step(b, y, "UPDATE_META", "父标记 split + 两个子 Region", ORANGE)
    y = step(b, y, "OPEN_CHILDREN", "打开子 Region；postSplit", ORANGE, arrow_next=False)

    y = section(b, y, "② 文件与引用关系", ORANGE)
    y = card(b, y, [
        "父 HFile：保留在原 Region 目录，不搬迁",
        "子 Region A：Reference(top=true, splitRow)",
        "子 Region B：Reference(top=false, splitRow)",
        "读 StoreFileReader：按引用边界过滤 Cell",
        "有 reference：getSplitPoint 返回 empty",
    ], color=BLUE)

    y = section(b, y, "③ Merge 状态", ORANGE)
    y = rows_card(b, y, [
        ("OPEN（原 Region）", "同表、相邻、在线、默认副本"),
        ("MERGING_NEW", "新 Region 目录 + merges 下 top reference"),
        ("UPDATE_META", "删除原 Region，写入 merged Region"),
        ("OPEN（新 Region）", "引用待 Compaction 消化；父目录待清理"),
    ], color=AMBER)

    y = section(b, y, "④ 失败边界", TEAL)
    y = card(b, y, [
        "prepare/close/create 失败：rollbackState 可回滚",
        "UPDATE_META 后失败：不可回滚，只能重试完成",
        "Meta 与 HDFS 不一致：由 Procedure/SCP 恢复",
        "不要手工删除 splits/merges 或 .regioninfo",
    ], color=TEAL)
    y = footer_box(b, y, ["状态不变量：任何时刻只允许父或子/新 Region 之一对外服务。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-compaction-split.png", FIG_DIR / "web" / "fig1-compaction-split.jpg")

    svg_path2 = Path("/tmp/hbase-h4-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-split-merge-state.png", FIG_DIR / "web" / "fig2-split-merge-state.jpg")

    svg_path3 = Path("/tmp/hbase-h4-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-compaction-split-path.png", FIG_DIR / "web" / "fig3-compaction-split-path.jpg")
