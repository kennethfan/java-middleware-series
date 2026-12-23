#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E1 内容配图（手机版）：倒排索引到底倒在哪。"""
from pathlib import Path

from mobile_fig import (M, W, AMBER, BLUE, CARD, INK, LINE, PAPER, PURPLE, SUB, TEAL,
                        arrow, card, header, rect, render, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-倒排索引-figs"


def fig1():
    b, y = header("图 1 · 倒排索引", "词项 → 文档列表",
                  ["Lucene 9.11.1：词典（block tree + FST）", "postings list：.doc / .pos / .pay"])

    y = section(b, y, "① 正排 vs 倒排")
    y = card(b, y, ["正排：文档 → 词项（_source / doc values）",
                    "倒排：词项 → 文档列表（docID + freq）",
                    "检索走倒排；排序聚合走列存"], color=BLUE)

    y = section(b, y, "② 词项字典：block tree + FST")
    y = step(b, y, "FST 块索引", "findTargetArc 定位块；前缀共享压缩", PURPLE)
    y = step(b, y, "block：25~48 个词项", "块内词项字节；DEFAULT_MIN/MAX_BLOCK_SIZE", BLUE)
    y = step(b, y, "TermState", "偏移 + docFreq → 指向 .doc / .pos / .pay", TEAL, arrow_next=False)

    y = section(b, y, "③ postings 压缩编码")
    y = card(b, y, ["BLOCK_SIZE = 128；MAX_SKIP_LEVELS = 10",
                    "docDelta = docID - lastDocID",
                    "freq==1 合并进最低位：docDelta<<1 | 1",
                    "docFreq==1 → singletonDocID 直接进词典项",
                    "writeVIntBlock：分组 varint；freq != 1 再写 VInt"], color=AMBER, line_h=27)

    y = section(b, y, "④ 三个文件")
    y = card(b, y, [".doc：docID + freq + skip data",
                    ".pos：位置（phrase 查询 / 高亮）",
                    ".pay：payload + offset"], color=BLUE)

    y = section(b, y, "⑤ 一次 term 查询")
    y = step(b, y, "analyzer", "文本 → term", TEAL)
    y = step(b, y, "TermsEnum", "seekExact / seekCeil 找词", TEAL)
    y = step(b, y, "PostingsEnum", "nextDoc / advance 迭代 docID", TEAL)
    y = step(b, y, "BM25", "freq / df / docLen → topN", TEAL, arrow_next=False)
    b.append(txt(M, y, "按需解码：FREQS / POSITIONS / OFFSETS", 15.5, SUB))
    y += 34

    y = section(b, y, "⑥ ES 映射：一份数据，多种结构")
    y = card(b, y, ["text：分词 → 倒排检索",
                    "keyword：整串 → 精确 / 排序 / 聚合",
                    "doc_values：列存 → 排序 / 聚合",
                    "_source：原始 JSON"], color=PURPLE)

    y = section(b, y, "⑦ 关键数字")
    y = card(b, y, ["128  BLOCK_SIZE",
                    "25~48  词典块词项数",
                    "10  MAX_SKIP_LEVELS",
                    "9.11.1  Lucene（ES 8.15.0）"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/e1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-inverted.png",
           FIG_DIR / "web" / "fig1-inverted.jpg")
