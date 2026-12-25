#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E7 内容配图（手机版）：聚合分析的内存代价。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-聚合分析内存代价-figs"


def fig1():
    b, y = header("图 1 · 聚合分析的内存代价", "桶越多，内存越贵",
                  ["一次扫描同时算 top hits + 聚合", "内存 ≈ 桶数 ×（计数 + 子聚合状态）"])

    y = section(b, y, "① 一次聚合的旅程")
    y = step(b, y, "QueryPhase + AggregationPhase", "AggregatorCollectorManager 共用一次扫描", BLUE)
    y = step(b, y, "BucketCollector.collect", "doc → bucketOrd → 桶计数 / 子聚合", BLUE)
    y = step(b, y, "buildAggregations", "选 shard_size 桶；延迟子聚合回放", TEAL)
    y = step(b, y, "协调节点 reduce", "InternalAggregations → reduceAggs → size", TEAL, arrow_next=False)

    y = section(b, y, "② terms 两遍与延迟子聚合")
    y = card(b, y, ["默认 collect_mode = breadth_first",
                    "BestBucketsDeferringCollector 记录 (docDelta,bucket)",
                    "PackedLongValues 按段存；选桶后回放子聚合",
                    "先选桶再算子聚合：省内存、多一遍回放 CPU",
                    "depth_first：省记录、为被裁桶也付子聚合成本"], color=BLUE)

    y = section(b, y, "③ terms 默认值与执行模式")
    y = card(b, y, ["size=10 · min_doc_count=1 · shard_size=-1",
                    "shard_size 启发式 = size × 1.5 + 10",
                    "默认 execution_hint = global_ordinals",
                    "global_ordinals 快：按唯一值占桶数组/ordinals 缓存",
                    "map：BytesKeyedBucketOrds 哈希建桶，高基数省内存"], color=TEAL)

    y = section(b, y, "④ cardinality 与 composite")
    y = card(b, y, ["HLL++：默认 p=14；每桶 2^p 字节 ≈ 16KB",
                    "precisionFromThreshold：ceil(count/0.75)×4 取 bits",
                    "合并摘要、不合并全量值；精确去重别用",
                    "composite：size + after_key 分页，内存受 size 限制",
                    "每页重扫；size ≤ search.max_buckets"], color=AMBER)

    y = section(b, y, "⑤ 三道保险丝")
    y = card(b, y, ["max_buckets 65536 → TooManyBucketsException",
                    "request breaker 60%：5KB/agg + 大数组",
                    "fielddata breaker 40%：global ordinals 缓存",
                    "total breaker 95%（use_real_memory；否则 70%）",
                    "global ordinals 每次 reader 重开重建"], color=RED)

    y = section(b, y, "⑥ 内存去哪了（乘法）")
    y = card(b, y, ["桶数 ×（计数/数组 + 每桶子聚合状态）",
                    "terms(user) 下挂 terms(item)：|user| × |item|",
                    "高基数 terms + cardinality：桶数 × 16KB",
                    "reduce 中间结果：分片数 × shard_size",
                    "用过滤 / 小 size / composite / 预聚合降乘法"], color=AMBER)

    y = section(b, y, "⑦ 面试速答")
    y = card(b, y, ["size 不是内存上限；shard_size 定分片候选桶",
                    "global_ordinals 快；map 省内存",
                    "桶数超限 → TooManyBucketsException",
                    "字节超限 → CircuitBreakingException",
                    "text 聚合报 fielddata 错 → 用 keyword（E10）"], color=PURPLE)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 一次聚合查询", "文档→桶→选桶→回放→reduce",
                  ["和 top hits 共用一次扫描", "内存大头是桶状态与延迟记录"])

    y = section(b, y, "① 扫描与收集")
    y = step(b, y, "QueryPhase", "AggregationPhase.preProcess 注册 collector", BLUE)
    y = step(b, y, "BucketCollector", "collect(doc, owningBucketOrd) 更新桶", BLUE)
    y = step(b, y, "terms 分桶", "global ordinals → bucketOrd 计数", BLUE, arrow_next=False)

    y = section(b, y, "② 子聚合与延迟")
    y = step(b, y, "breadth_first", "PackedLongValues 记 (docDelta, bucket)", TEAL)
    y = step(b, y, "buildAggregations", "按 order 选 shard_size 个桶", TEAL)
    y = step(b, y, "prepareSelectedBuckets", "只把入选桶回放给子聚合", TEAL, arrow_next=False)

    y = section(b, y, "③ reduce 与输出")
    y = step(b, y, "reduceAggs", "合并同 key 桶、重排、截断到 size", PURPLE)
    y = step(b, y, "InternalAggregations", "分片数 × shard_size 进内存", PURPLE, arrow_next=False)

    y = card(b, y, ["cardinality：合并 HLL 摘要，不传原值",
                    "composite：size + after_key 分页",
                    "map：BytesKeyedBucketOrds 省全局数组",
                    "hits 与 aggs 一次扫描，不省桶内存"], color=AMBER, line_h=26)

    y = footer_box(b, y + 2, [
        "shard_size 未指定时 = size × 1.5 + 10",
        "size 只限制输出桶数，不限制收集时的桶数",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 保险丝与边界决策", "数量、字节、缓存三道闸",
                  ["先看异常类型，再决定治理方向", "调大限额通常只是把失败推迟"])

    y = section(b, y, "① 数量上限")
    y = step(b, y, "桶数累加", "MultiBucketConsumer 计数", BLUE)
    y = step(b, y, "> search.max_buckets", "默认 65536 → TooManyBuckets", BLUE, arrow_next=False)

    y = section(b, y, "② 字节上限")
    y = card(b, y, ["request 60%：5KB/agg + 大数组 + 桶检查",
                    "fielddata 40%：global ordinals 缓存",
                    "total 95%（或 70%）兜底",
                    "超限 → CircuitBreakingException",
                    "aggregator 实例 5KB 起步"], color=AMBER, line_h=26)

    y = section(b, y, "③ 字段选型分支")
    y = card(b, y, ["keyword / numeric：有 doc values",
                    "  默认 global_ordinals；高基数换 map",
                    "text：无列存，默认禁用 fielddata",
                    "  开 fielddata → 堆内 Ordinals，易超限",
                    "全量高基数 → composite + after 分页"], color=PURPLE, line_h=26)

    y = section(b, y, "④ 排查顺序")
    y = card(b, y, ["看异常：TooManyBuckets 还是 CircuitBreaking",
                    "看标签：请求 breaker 还是 fielddata breaker",
                    "降桶数/加过滤/减子聚合/减分片",
                    "再评估 map / composite / 预聚合",
                    "最后才考虑调大限额"], color=TEAL, line_h=26)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-agg-memory.png", FIG_DIR / "web" / "fig1-agg-memory.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-agg-flow.png", FIG_DIR / "web" / "fig2-agg-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-memory-guard.png",
           FIG_DIR / "web" / "fig3-memory-guard.jpg")
