#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E2 内容配图（手机版）：分词器与 FST 词典。"""
from pathlib import Path

from mobile_fig import (M, AMBER, BLUE, CARD, INK, LINE, PAPER, PURPLE, SUB, TEAL,
                        card, header, render, section, step, svg, txt)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/e2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-analyzer-fst.png",
           FIG_DIR / "web" / "fig1-analyzer-fst.jpg")
