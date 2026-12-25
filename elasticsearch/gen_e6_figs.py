#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E6 内容配图（手机版）：query-then-fetch 与 BM25。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, M, PURPLE, RED, SUB, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg, txt)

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


def fig2():
    b, y = header("图 2 · 分布式搜索流程", "query 比分数，fetch 取内容",
                  ["coordinator 归并 top N 后才取 _source", "fetch 只发给有入围 docID 的分片"])

    y = section(b, y, "① query 阶段：各分片出本地 Top N")
    y = step(b, y, "协调节点 fan-out", "向每个分片发 ShardSearchRequest", BLUE)
    y = step(b, y, "QueryPhase", "IndexSearcher → TopScoreDocCollector", BLUE)
    y = step(b, y, "QuerySearchResult", "本地 top N（docID+score）+ 聚合", BLUE, arrow_next=False)

    y = section(b, y, "② reduce：协调节点归并")
    y = step(b, y, "TopDocs.merge", "按 score 或 sort 字段归并", TEAL)
    y = step(b, y, "fillDocIdsToLoad", "按 shardIndex 拆出各分片 docID", TEAL, arrow_next=False)

    y = section(b, y, "③ fetch 阶段：只取入围文档")
    y = step(b, y, "ShardFetchRequest", "contextId + 该分片 docID 列表", PURPLE)
    y = step(b, y, "FetchPhase", "StoredFieldsSpec + 子阶段装配 SearchHit", PURPLE)
    y = step(b, y, "FetchSearchResult", "_id / _source / fields / sort", PURPLE, arrow_next=False)

    y = section(b, y, "④ 最终拼装")
    y = step(b, y, "SearchPhaseController.merge", "按全局顺序用 counter 取 SearchHit", AMBER)
    y = step(b, y, "SearchResponse", "hits / total / max_score / aggregations", AMBER, arrow_next=False)

    y = card(b, y, ["单分片且无 rank：query 后直接 fetch，省一轮",
                    "部分分片失败：allow_partial_results 决定是否返回部分",
                    "fetch 只发给有 docID 的分片；空列表直接返回",
                    "search context 需保活到 fetch 完成"], color=RED, line_h=26)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 打分与阶段边界", "哪些在 query，哪些在 fetch",
                  ["打分只需要 docID + score，内容后取", "本地 idf 还是全局 idf 是明确取舍"])

    y = section(b, y, "① 一次打分的输入")
    y = card(b, y, ["score = boost × idf × tf",
                    "idf：本地 docFreq/docCount（默认）",
                    "tf：freq 来自 postings；dl 来自 norms",
                    "dl 压成 1 字节，explain 可能标近似",
                    "norms=false：不存长度，dl 视为 1"], color=BLUE, line_h=26)

    y = section(b, y, "② 分支：本地 idf 还是 DFS")
    y = card(b, y, ["单分片：不存在跨分片偏差",
                    "多分片且分布不均 → 可考虑 DFS",
                    "dfs_query_then_fetch：先汇总全局统计",
                    "代价：多一轮网络；默认不开启",
                    "filter 上下文：不算分，score 可为空"], color=AMBER, line_h=26)

    y = section(b, y, "③ query 与 fetch 的职责边界")
    y = card(b, y, ["query：命中集合、分数、排序、聚合",
                    "fetch：_source、fields、docvalue_fields",
                    "fetch：script_fields、highlight、inner_hits",
                    "script_fields 不能做过滤，它已在 fetch 阶段",
                    "深分页：每分片 top from+size 先变大"], color=TEAL, line_h=26)

    y = footer_box(b, y + 6, [
        "total_hits 被提前终止时会变成 GREATER_THAN_OR_EQUAL_TO",
        "排序字段要走 doc values；索引排序前缀可触发 early terminate",
    ])
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-query-fetch.png", FIG_DIR / "web" / "fig1-query-fetch.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-query-fetch-flow.png",
           FIG_DIR / "web" / "fig2-query-fetch-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-score-boundary.png",
           FIG_DIR / "web" / "fig3-score-boundary.jpg")
