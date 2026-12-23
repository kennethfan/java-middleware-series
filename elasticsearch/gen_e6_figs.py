#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E6 内容配图（手机版）：query-then-fetch 与 BM25。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, M, PURPLE, SUB, TEAL, card, header, render,  # noqa: E402
                        section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-query-then-fetch与BM25-figs"


def fig1():
    b, y = header("图 1 · query-then-fetch", "先比分数，再取内容",
                  ["query：分片 top N（docID+score）+ 聚合", "fetch：只取入围文档的 _source / fields"])

    y = section(b, y, "① 两阶段分工")
    y = card(b, y, ["query：ScoreDoc(doc, score, shardIndex) + aggs",
                    "reduce：TopDocs.merge → 全局 top from+size",
                    "fetch：ShardFetchRequest（contextId + docIDs）",
                    "merge：按全局顺序拼 SearchHit"], color=BLUE)

    y = section(b, y, "② query 阶段（分片内）")
    y = step(b, y, "executeQueryPhase", "SearchService.createContext", BLUE)
    y = step(b, y, "QueryPhase.executeQuery", "AggregationPhase.preProcess", BLUE)
    y = step(b, y, "addCollectorsAndSearch", "QueryPhaseCollectorManager", BLUE)
    y = step(b, y, "IndexSearcher.search", "rewrite → createWeight → bulkScorer", TEAL)
    y = step(b, y, "TopScoreDocCollector", "minCompetitiveScore 剪枝", TEAL, arrow_next=False)
    b.append(txt(M, y - 2, "→ QuerySearchResult（TopDocsAndMaxScore）", 14.5, SUB))
    y += 24

    y = section(b, y, "③ 协调节点归并")
    y = card(b, y, ["SearchPhaseController.reducedQueryPhase",
                    "sortDocs / mergeTopDocs（TopDocs.merge）",
                    "reduceAggs · TopDocsStats（totalHits / maxScore）",
                    "fillDocIdsToLoad → 每分片 docID 列表",
                    "单分片 / from=0 直接返回分片 top docs"], color=TEAL)

    y = section(b, y, "④ fetch 阶段（命中分片）")
    y = step(b, y, "executeFetchPhase", "ShardFetchRequest（contextId + docIDs）", AMBER)
    y = step(b, y, "FetchPhase.buildSearchHits", "FetchContext / SourceLoader", AMBER)
    y = step(b, y, "StoredFieldsSpec", "汇总所有子阶段需要的 stored fields", AMBER)
    y = step(b, y, "FetchPhaseDocsIterator", "逐段加载 _source / _id", AMBER)
    y = step(b, y, "FetchSubPhaseProcessor", "FetchSourcePhase / docvalue / highlight", AMBER, arrow_next=False)

    y = section(b, y, "⑤ 最终归并")
    y = card(b, y, ["SearchPhaseController.getHits",
                    "按 sortedDocs 的 shardIndex 取 FetchSearchResult",
                    "counter++ 取 SearchHit；补 score / sort / shard",
                    "from / size 截断 → SearchHits"], color=PURPLE)

    y = section(b, y, "⑥ BM25 打分")
    y = card(b, y, ["score = boost × idf × tf",
                    "idf = ln(1 + (N - n + 0.5) / (n + 0.5))",
                    "tf = freq / (freq + k1 × (1 - b + b × dl / avgdl))",
                    "k1=1.2 · b=0.75 · discountOverlaps=true",
                    "dl 来自 norms（1 字节 LENGTH_TABLE）",
                    "score：weight - weight/(1 + freq*normInverse)"], color=AMBER)

    y = section(b, y, "⑦ 关键开关")
    y = card(b, y, ["默认 search_type=query_then_fetch（分片本地 idf）",
                    "dfs_query_then_fetch：先汇总全局 term 统计",
                    "track_total_hits=10000 · max_result_window=10000",
                    "单分片 + 无 rank：query 后直接 executeFetchPhase",
                    "canEarlyTerminate：索引排序是请求排序前缀"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-query-fetch.png", FIG_DIR / "web" / "fig1-query-fetch.jpg")
