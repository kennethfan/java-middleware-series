#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E3 内容配图（手机版）：postings 与 doc values。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-Postings与docvalues-figs"


def fig1():
    b, y = header("图 1 · postings 与 doc values", "两个方向，两种结构",
                  ["postings：term → docID（检索）", "doc values：docID → value（排序/聚合）"])

    y = section(b, y, "① 一次查询的分工")
    y = rows_card(b, y, [
        ("query：postings 筛文档", "term → docID；过滤、打分"),
        ("sort / agg：doc values 取值", "按 docID 顺序取字段值"),
    ], color=BLUE, desc_size=14)

    y = section(b, y, "② postings 的跳：BlockTermState + skip data")
    y = card(b, y, ["BlockTermState：docFreq / totalTermFreq",
                    "termBlockOrd · blockFilePointer",
                    "skip data：每 128 doc，多层跳表",
                    "docID 差值 + doc/pos/pay 指针差值 + impacts",
                    "docFreq > 128 才建；稀有词项不建"], color=TEAL)

    y = section(b, y, "③ doc values 类型（DocValuesType）")
    y = card(b, y, ["NUMERIC：每文档一个 long",
                    "BINARY：每文档一个 byte[]",
                    "SORTED：去重字典 + 每文档 ordinal",
                    "SORTED_NUMERIC：每文档多个 long（排序）",
                    "SORTED_SET：字典 + 每文档多个 ordinal"], color=PURPLE)

    y = section(b, y, "④ 物理格式：Lucene90DocValuesFormat")
    y = card(b, y, [".dvd 数据 + .dvm 元数据；codec = Lucene90",
                    "Numeric：delta / table / gcd / monotonic / const",
                    "Binary：定长 / 变长 / 前缀压缩",
                    "Sorted：ordinals + terms dict",
                    "NUMERIC_BLOCK_SHIFT = 14（16384 值/块）"], color=AMBER)

    y = section(b, y, "⑤ 写入 → 读取")
    y = card(b, y, ["写：MinMaxTracker → min/max/gcd/唯一值",
                    "→ (v - min) / gcd → DirectWriter 位打包",
                    "读：readNumeric 读 table / gcd / minValue",
                    "→ table[values.get(doc)] 或 values*gcd+min"], color=BLUE)

    y = section(b, y, "⑥ ES 侧：FieldData 与 docvalue_fields")
    y = card(b, y, ["IndexFieldDataService → builder.build(cache, breaker)",
                    "IndicesFieldDataCache：size 默认 -1；expire 1h",
                    "SortedNumericIndexFieldData 直接包 DocValues",
                    "docvalue_fields → FetchDocValuesPhase"], color=TEAL)

    y = section(b, y, "⑦ text 聚合：fielddata 与断路器")
    y = card(b, y, ["text 默认无 doc values",
                    "fielddata=true：遍历 terms + postings 建 ordinals",
                    "PagedBytesIndexFieldData.loadDirect",
                    "常驻堆，高基数危险 → 优先 keyword",
                    "fielddata 40% · request 60% · total 95%"], color=RED)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-docvalues.png", FIG_DIR / "web" / "fig1-docvalues.jpg")
