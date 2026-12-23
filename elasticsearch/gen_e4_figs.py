#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E4 内容配图（手机版）：segment 不可变与 merge 策略。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-segment不可变与merge策略-figs"


def fig1():
    b, y = header("图 1 · segment 与 merge", "写完就不改，靠 merge 收拾",
                  ["删除 = liveDocs 位图；更新 = 删 + 写", "后台 merge 合小段、回收删除"])

    y = section(b, y, "① 不可变换来什么")
    y = card(b, y, ["无锁并发读 · 缓存稳定 · 恢复简单 · docID 稳定",
                    "删除只写 .liv + SegmentCommitInfo.delCount",
                    "更新 = delete + add；旧数据等 merge 才回收"], color=BLUE)

    y = section(b, y, "② 一次更新")
    y = step(b, y, "updateDocument", "删旧 + 写新", BLUE)
    y = step(b, y, "deleteDocuments", "标 liveDocs 位图（.liv）", BLUE)
    y = step(b, y, "新文档", "写进新 segment", BLUE)
    y = step(b, y, "merge 时", "只把存活文档写到新段", TEAL)
    y = step(b, y, "旧段", "无引用后删除", TEAL, arrow_next=False)

    y = section(b, y, "③ TieredMergePolicy 默认")
    y = card(b, y, ["maxMergeAtOnce 10 · maxMergedSegment 5GB",
                    "floorSegment 2MB · segmentsPerTier 10",
                    "deletesPctAllowed 20% · forceDeletes 10%",
                    "mergeFactor = min(maxMergeAtOnce, segsPerTier)"], color=AMBER)

    y = section(b, y, "④ 怎么选段")
    y = card(b, y, ["allowedSegCount：floorSegment 起 ×mergeFactor 分层",
                    "段数 ≤ allowed 且删除 ≤ allowedDel → 不合并",
                    "候选最多 mergeFactor 段，不超 maxMergedSegment",
                    "1.5 倍规则：合并结果必须明显大于最大输入段",
                    "score = skew × size^0.05 × nonDelRatio²"], color=PURPLE)

    y = section(b, y, "⑤ 合并执行：CMS + SegmentMerger")
    y = card(b, y, ["maxThreadCount = max(1, min(4, CPU/2))",
                    "maxMergeCount = maxThreadCount + 5；auto throttle",
                    "maybeStall：merge 落后时写入线程每 250ms 停一下",
                    "SegmentMerger.merge：fields / norms / terms / docvalues",
                    "新段 + segments_N；旧段无引用后删除"], color=TEAL)

    y = section(b, y, "⑥ ES 的 _forcemerge")
    y = card(b, y, ["TransportForceMergeAction → IndexShard.forceMerge",
                    "engine.forceMerge(flush, maxNumSegments,",
                    "onlyExpungeDeletes, uuid)",
                    "默认 max_num_segments=-1",
                    "only_expunge_deletes=false · flush=true",
                    "只读 / 冷索引合到 1 段；约需 2 倍磁盘"], color=RED)

    y = section(b, y, "⑦ 关键数字")
    y = card(b, y, ["time-based：LogByteSizeMergePolicy",
                    "merge_factor 32 · max_merged_segment 100GB",
                    "noCFSRatio 0.1 · ES compound_format 阈值 1GB",
                    "RAM buffer 16MB · maxFullFlushMergeWaitMillis 500ms"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-merge.png", FIG_DIR / "web" / "fig1-merge.jpg")
