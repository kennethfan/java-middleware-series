#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E2 内容配图（手机版）：分词器与 FST 词典。"""
from pathlib import Path

from mobile_fig import (M, AMBER, BLUE, CARD, INK, LINE, PAPER, PURPLE, RED, SUB, TEAL,
                        card, footer_box, header, render, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-分词器与FST词典-figs"


def fig1():
    b, y = header("图 1 · 分词器与 FST", "CharFilter → Tokenizer",
                  ["→ TokenFilter：三段式分词链", "Lucene 9.11.1：analyzer + block tree + FST"])

    y = section(b, y, "① analyzer 三段式")
    y = step(b, y, "CharFilter", "字符级预处理：Reader → Reader", BLUE)
    y = step(b, y, "Tokenizer", "切成 token：CharTerm / Offset / Position", TEAL)
    y = step(b, y, "TokenFilter", "小写 / 停用词 / 同义词；属性原地复用", AMBER, arrow_next=False)

    y = section(b, y, "② StandardAnalyzer 的链")
    y = card(b, y, ["StandardTokenizer → LowerCaseFilter → StopFilter",
                    "incrementToken：JFlex scanner",
                    "  → term / offset / position / type",
                    "normalize：只做小写，输出单个 BytesRef"], color=BLUE)

    y = section(b, y, "③ ES 侧封装")
    y = card(b, y, ["NamedAnalyzer：包装 Lucene Analyzer",
                    "name / scope / positionIncrementGap",
                    "CustomAnalyzer：tokenizer + char_filter + filter",
                    "AnalysisRegistry.getAnalyzer：预置 / provider / 缓存"], color=PURPLE)

    y = section(b, y, "④ FST：构建与查找")
    y = card(b, y, ["FSTCompiler.add：输入必须有序；共享前缀",
                    "suffixRAMLimitMB 默认 32MB；越大越接近最小 FST",
                    "FST.findTargetArc：逐字节走状态机定位块",
                    "block tree：FST 存块索引；块内 25~48 项"], color=TEAL, line_h=27)

    y = section(b, y, "⑤ 写入 vs 查询")
    y = card(b, y, ["写入：analyzer → tokenStream → term → 倒排 + FST",
                    "查询：match → search_analyzer；term 不分析",
                    "prefix / wildcard：用 normalize 得到单个 BytesRef"], color=AMBER)

    y = section(b, y, "⑥ 取舍")
    y = card(b, y, ["哈希表：等值 O(1)，不支持前缀 / 范围，内存大",
                    "FST + block tree：支持前缀 / 范围，压缩小；要求有序",
                    "analyzer 复用：GLOBAL / PER_FIELD；组件非线程安全"], color=BLUE)

    y = section(b, y, "⑦ 关键数字")
    y = card(b, y, ["32MB  suffixRAMLimitMB",
                    "25~48  block 词项数",
                    "255  maxTokenLength",
                    "9.11.1  Lucene（ES 8.15.0）"], color=TEAL)

    y = section(b, y, "⑧ 常见坑")
    y = card(b, y, ["term 不分析；keyword 不分词",
                    "写入 / 查询 analyzer 一致；中文分词影响索引体积"], color=AMBER)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 写入与查询两条链", "在词项这一层相遇",
                  ["同一套 analyzer / search_analyzer", "任何一端不同，词项就对不上"])

    y = section(b, y, "① 写入侧：文本变词项")
    y = step(b, y, "IndexRequest", "DocumentParser → FieldMapper", BLUE)
    y = step(b, y, "analyzer.tokenStream", "CharFilter → Tokenizer → Filter", BLUE)
    y = step(b, y, "token 属性", "term / position / offset / type", BLUE)
    y = step(b, y, "addTerm + flush", "写 postings；block tree + FST 词典", BLUE, arrow_next=False)

    y = section(b, y, "② 查询侧：按类型三选一")
    y = step(b, y, "match", "search_analyzer 分词 → 多个 TermQuery", TEAL, arrow_next=False)
    y = step(b, y, "term", "不分析 → 单个 TermQuery", TEAL, arrow_next=False)
    y = step(b, y, "prefix / wildcard", "normalize → 单个 BytesRef 再匹配", TEAL, arrow_next=False)

    y = section(b, y, "③ 失败分支：词项对不上")
    y = card(b, y, ["大小写 / 分词粒度 / 停用词 / 同义词",
                    "任一处两端不一致 → 查不到词项",
                    "term 不会替你小写，match 才会",
                    "对齐：search_analyzer 显式配置",
                    "验证：_analyze + _termvectors"], color=RED, line_h=26)

    y = footer_box(b, y + 2, [
        "写入 analyzer 与查询 search_analyzer 默认相同",
        "改 analyzer 或分词器通常要重建索引，旧词项不会自动重切",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · FST 定位块的三条出口", "先找块，再在块内找词",
                  ["FST 只存块索引，不是整本词典", "块内再比较完整词项，最多约 48 项"])

    y = section(b, y, "① 沿词项字节走状态机")
    y = step(b, y, "FST 根节点", "从首字节开始找 arc", PURPLE)
    y = step(b, y, "findTargetArc(byte)", "按字节逐级前进，共享前缀只存一次", PURPLE)
    y = step(b, y, "走完整个词项", "拿到 output：块偏移与块内前缀", PURPLE, arrow_next=False)

    y = section(b, y, "② 三条出口")
    y = card(b, y, ["出口 A：某个字节没有 arc",
                    "  → seekExact 返回 false（词项不存在）",
                    "出口 B：走完并找到块，块内命中",
                    "  → 返回 TermState（docFreq / 文件偏移）",
                    "出口 C：seekCeil / 前缀遍历",
                    "  → 返回下一个更大的词项，END 则停"], color=AMBER, line_h=26)

    y = section(b, y, "③ block tree 的约束")
    y = card(b, y, ["词项按 UTF-8 字节序写，FST 输入必须有序",
                    "块 25~48 项；块内共享前缀 + 后缀字节",
                    "suffixRAMLimitMB=32：构建期后缀去重缓存",
                    "缓存越小 FST 越大；0 表示关闭后缀共享",
                    "失败不是异常：NOT_FOUND / END 都是正常返回"], color=TEAL, line_h=26)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/e2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-analyzer-fst.png",
           FIG_DIR / "web" / "fig1-analyzer-fst.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-analyze-flow.png",
           FIG_DIR / "web" / "fig2-analyze-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-fst-lookup.png",
           FIG_DIR / "web" / "fig3-fst-lookup.jpg")
