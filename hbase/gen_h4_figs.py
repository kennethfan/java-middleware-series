#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H4 内容配图（手机版）：Compaction、Region Split 与 Merge。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-compaction-split.png", FIG_DIR / "web" / "fig1-compaction-split.jpg")
