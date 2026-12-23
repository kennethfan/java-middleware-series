#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Elasticsearch 索引页配图（手机版）：10 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("存储与索引 · 4 篇", "倒排、词典、postings/doc values、segment/merge", BLUE, [
            ("① 倒排索引", "postings 词→文档；词典 FST；列存 doc values"),
            ("② 分词器与 FST 词典", "Analyzer 链、分词产出、FST 前缀共享"),
            ("③ Postings 与 doc values", "skip/block 编码；列存、ordinals、breaker"),
            ("④ segment 与 merge", "段不可变；TieredMergePolicy；CMS 合并"),
        ]),
        ("写入、查询与聚合 · 3 篇", "DWPT/translog · 两阶段查询/BM25 · 桶状态", TEAL, [
            ("⑤ refresh、flush 与 translog", "DWPT 缓冲→可搜→commit；durability 两模式"),
            ("⑥ query-then-fetch 与 BM25", "两阶段取内容；BM25 k1=1.2 / b=0.75"),
            ("⑦ 聚合分析的内存代价", "桶状态、global_ordinals、HLL++、breaker"),
        ]),
        ("分布式与实战 · 3 篇", "routing/副本 · 选主/防脑裂 · 深分页/mapping/调优", AMBER, [
            ("⑧ 分片路由与副本一致性", "routing 公式；primary→副本；active shards"),
            ("⑨ 集群选主与脑裂防护", "PreVote/term/双配置 quorum；≥3 master"),
            ("⑩ 深分页、mapping 与调优", "search_after+PIT；1000 字段；索引排序"),
        ]),
    ]
    return knowledge_map(
        "Elasticsearch 子系列 10 篇",
        ["索引 → 写入 → 查询 → 聚合", "→ 分片路由 → 选主 → 深分页与调优"],
        groups,
        ["源码版本：Elasticsearch 8.15.0 + Lucene 9.11.1",
         "核心 5 篇 + 扩展 5 篇 · 顺序 ① → ⑩，也可按主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/es-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
