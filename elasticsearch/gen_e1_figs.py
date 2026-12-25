#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E1 内容配图（手机版）：倒排索引到底倒在哪。"""
from pathlib import Path

from mobile_fig import (M, W, AMBER, BLUE, CARD, INK, LINE, PAPER, PURPLE, RED, SUB, TEAL,
                        arrow, card, footer_box, header, rect, render, section, step, svg, txt)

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


def fig2():
    b, y = header("图 2 · 一次 term 查询", "从查询文本到 Top N",
                  ["词典负责找词，postings 负责列文档", "查不到词或字段无位置时走分支"])

    y = section(b, y, "① 输入与定位")
    y = step(b, y, "查询文本", "Query 构造：term / match 已解析", BLUE)
    y = step(b, y, "seekExact(term)", "FST 沿字节走 arc 定位到块", BLUE)
    y = step(b, y, "块内比较", "块 25~48 项；命中则读出 TermState", BLUE)

    y = section(b, y, "② 失败分支（命中则跳过）")
    y = card(b, y, ["词项不存在：FST 走不到或块内不匹配",
                    "→ seekExact 返回 false，直接空结果",
                    "不会打开 postings，也不分配枚举",
                    "命中：带着 TermState 直接进入 ③"], color=RED, line_h=26)

    y = section(b, y, "③ 打开 postings")
    y = step(b, y, "TermState", "docStartFP / docFreq / singletonDocID", TEAL)
    y = step(b, y, "postings(flags)", "按字段与 flags 选枚举实现", TEAL)
    y = step(b, y, "解码块", "128 doc 一块；差值还原 docID", TEAL)
    y = step(b, y, "advance/nextDoc", "多词求交集或并集，单向推进", TEAL, arrow_next=False)

    y = section(b, y, "④ 输出")
    y = step(b, y, "BM25 打分", "df / tf / docLen / avgDocLen", AMBER)
    y = step(b, y, "TopDocs", "取前 N 个 docID", AMBER)
    y = step(b, y, "fetch 原文", "_source / stored fields 按 docID 取", AMBER, arrow_next=False)

    y = footer_box(b, y + 6, [
        "只请求 FREQS：不读 .pos；phrase / 高亮才升级到 POSITIONS",
        "docFreq==1：singletonDocID 直接来自词典，postings 为空",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 编码与解码的边界", "写时决定存什么，读时决定解什么",
                  ["编码分支必须读写严格对称", "否则文件指针错位，后续数据全错"])

    y = section(b, y, "① 写时：postings 怎么裁")
    y = card(b, y, ["docFreq == 1 ?",
                    "  是 → singletonDocID 只进词典",
                    "         不写 .doc，也不占块",
                    "  否 → 每 128 doc 一块写 .doc",
                    "freq == 1 ?",
                    "  是 → 最低位写 1，不额外写词频",
                    "  否 → 最低位写 0，再写 VInt 词频"], color=AMBER, line_h=26)

    y = section(b, y, "② 字段级：IndexOptions 决定存",
    )
    y = card(b, y, ["DOCS：只存 docID",
                    "DOCS_AND_FREQS：+ 词频",
                    "DOCS_AND_FREQS_AND_POSITIONS：+ 位置",
                    "…AND_OFFSETS：+ 偏移，写进 .pay",
                    "存得越多，倒排越大、写入越慢"], color=BLUE, line_h=26)

    y = section(b, y, "③ 读时：flags 决定解")
    y = card(b, y, ["整块：doc 位打包 + 词频单独 PFor",
                    "  不需要词频 → pforUtil.skip 整块跳过",
                    "块尾：writeVIntBlock / readVIntBlock",
                    "  要词频：取最低位，0 再读 VInt",
                    "  不要词频：只右移丢位，不读 VInt",
                    "字段无词频：doc 值原样使用"], color=TEAL, line_h=26)

    y = section(b, y, "④ 枚举选择的两个分支")
    y = card(b, y, ["无位置 或 未请求 POSITIONS：",
                    "  → BlockDocsEnum，只读 .doc",
                    "字段有位置 且 请求 POSITIONS：",
                    "  → EverythingEnum，兼读 .pos/.pay",
                    "能力不够时不补算，调用位置方法会失败"], color=PURPLE, line_h=26)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/e1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-inverted.png",
           FIG_DIR / "web" / "fig1-inverted.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-query-flow.png",
           FIG_DIR / "web" / "fig2-query-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-encoding-decision.png",
           FIG_DIR / "web" / "fig3-encoding-decision.jpg")
