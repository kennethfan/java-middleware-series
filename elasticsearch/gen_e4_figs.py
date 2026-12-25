#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E4 内容配图（手机版）：segment 不可变与 merge 策略。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 写入、删除与 merge 的完整路径", "段从产生到回收",
                  ["写后不变：删除只标位图，更新删旧写新", "后台 merge 重写存活文档并回收空间"])

    y = section(b, y, "① 写入路径")
    y = step(b, y, "addDocument", "内存缓冲 → 满 16MB 或 flush", BLUE)
    y = step(b, y, "新 segment", "写完即不可变，docID 稳定", BLUE, arrow_next=False)

    y = section(b, y, "② 删除与更新（独立路径）")
    y = step(b, y, "deleteDocuments", "写 BufferedUpdates，不急改磁盘", AMBER)
    y = step(b, y, "liveDocs (.liv)", "delGen+1、delCount 更新；查询跳过 0", AMBER, arrow_next=False)
    y = card(b, y, ["update = delete(old) + add(new)",
                    "旧文档标删，新文档另写新段"], color=AMBER, line_h=26)

    y = section(b, y, "③ 触发 merge")
    y = step(b, y, "maybeMerge", "flush / commit / getReader / merge 完成", TEAL)
    y = step(b, y, "策略选段", "Tiered 分层算 allowedSegCount", TEAL)
    y = step(b, y, "CSM 调度", "并发线程跑；积压超上限则 stall 写入", TEAL)
    y = step(b, y, "SegmentMerger", "只重写存活文档：fields/norms/postings/dv", TEAL, arrow_next=False)

    y = section(b, y, "④ 提交与回收")
    y = step(b, y, "新 segments_N", "原子切换可见段集合", PURPLE)
    y = step(b, y, "旧段引用归零", "reader 释放后删除文件，空间回收", PURPLE, arrow_next=False)

    y = card(b, y, ["merge 失败：不切换 segments_N，旧段仍可读",
                    "stall：积压 ≥ maxMergeCount，每 250ms 检查",
                    "forceMerge：只对只读/冷索引，约需 2 倍磁盘"], color=RED, line_h=26)

    y = footer_box(b, y + 2, [
        "update = delete(old) + add(new)，不是原地改字段",
        "文本字段的 update 写放大最大：新文档整条重写",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · TieredMergePolicy 选段", "分层算额度，打分挑候选",
                  ["先算允许段数，再挑候选、过滤、打分", "跳过的分支同样重要"])

    y = section(b, y, "① 算额度")
    y = step(b, y, "允许段数", "floorSegment × mergeFactor 逐层", BLUE)
    y = step(b, y, "早退判断", "段数 ≤ 允许 且删除 ≤ 允许 → 空 spec", BLUE, arrow_next=False)

    y = section(b, y, "② 生成候选")
    y = card(b, y, ["排除：正在 merge 的段、超大段",
                    "从每个起点取最多 mergeFactor 段",
                    "总大小不超过 maxMergedSegmentBytes",
                    "代价：候选越多，打分循环越长"], color=PURPLE, line_h=26)

    y = section(b, y, "③ 过滤与打分")
    y = card(b, y, ["1.5 倍规则：合并结果 < 最大输入段×1.5",
                    "  且删除占比未超标 → 跳过",
                    "score = skew × totalBytes^0.05",
                    "        × nonDelRatio^2",
                    "skew 越小越均衡；能回收删除的加分",
                    "选 score 最小 → 一个 OneMerge"], color=TEAL, line_h=26)

    y = section(b, y, "④ 边界分支")
    y = card(b, y, ["全是超大段 → 返回空，不强行合并",
                    "forceMerge(maxNum) → findForcedMerges",
                    "forceMergeDeletes → 删除占比 ≥ 10% 才合",
                    "max_num_segments 与 only_expunge_deletes 互斥",
                    "forceMerge 段数目标受 maxMergedSegment 约束"], color=AMBER, line_h=26)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-merge.png", FIG_DIR / "web" / "fig1-merge.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-merge-flow.png",
           FIG_DIR / "web" / "fig2-merge-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-tiered-select.png",
           FIG_DIR / "web" / "fig3-tiered-select.jpg")
