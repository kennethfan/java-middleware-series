#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E3 内容配图（手机版）：postings 与 doc values。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次聚合查询", "postings 筛 docID，doc values 取值",
                  ["筛选用倒排，取值用列存", "text 字段走 fielddata 分支"])

    y = section(b, y, "① 筛选：得到 docID")
    y = step(b, y, "查询 / filter", "analyzer 产出 term，构造 Query", BLUE)
    y = step(b, y, "postings 求交并", "term → docID 列表；跳块加速", BLUE)
    y = step(b, y, "docID 集合", "只保留命中文档，顺序递增", BLUE, arrow_next=False)

    y = section(b, y, "② 取值：按 docID 查列存")
    y = step(b, y, "IndexFieldData", "按字段名取 FieldData 实例", TEAL)
    y = step(b, y, "DocValues.getXxx", "包装磁盘列存，不额外占堆", TEAL)
    y = step(b, y, "还原值", "位解包 → table / gcd+min 还原", TEAL, arrow_next=False)

    y = section(b, y, "③ 分支：字段有没有 doc values")
    y = card(b, y, ["keyword / numeric / date：有列存",
                    "  → 读 .dvd，顺序扫一遍即可",
                    "text：默认没有列存",
                    "  → 聚合报错：Fielddata is disabled",
                    "  → 开 fielddata：遍历倒排建 Ordinals + PagedBytes",
                    "     常驻 JVM 堆，受断路器 40% 约束"], color=RED, line_h=26)

    y = section(b, y, "④ 输出")
    y = step(b, y, "桶 / 排序结果", "分片内先聚合或取 TopN", AMBER)
    y = step(b, y, "协调节点归并", "跨分片合并桶、再排序取全局 TopN", AMBER, arrow_next=False)

    y = footer_box(b, y + 6, [
        "postings 和 doc values 在 docID 处交汇：一个产出，一个消费",
        "doc_values=false 时排序/聚合/脚本不可用，_source 仍能回显",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · Numeric 编码选择与还原", "先统计，再选位宽",
                  ["写时按值域选编码，读时按元数据还原", "块大小 16384，带 jump table"])

    y = section(b, y, "① 写入前：统计")
    y = step(b, y, "收集值", "按 docID 顺序扫描", BLUE)
    y = step(b, y, "统计", "min / max / gcd / 唯一值 / numValues", BLUE)
    y = step(b, y, "选编码", "位宽更小的方案优先", BLUE, arrow_next=False)

    y = section(b, y, "② 编码分支")
    y = card(b, y, ["全部值相同 → const：只写元数据",
                    "唯一值 < 256 且位宽更小 → table",
                    "gcd > 1 → 存 (v - min) / gcd",
                    "否则 → delta 差值位打包",
                    "单调递增 → monotonic 偏移",
                    "然后 DirectWriter 定长位打包"], color=PURPLE, line_h=26)

    y = section(b, y, "③ 落盘与读取")
    y = step(b, y, "DirectWriter", "numBitsPerValue 位/值，分块写 .dvd", TEAL)
    y = step(b, y, "元数据 .dvm", "bits / min / gcd / table / 偏移", TEAL)
    y = step(b, y, "读取还原", "table[ord] 或 v*gcd+min", TEAL, arrow_next=False)

    y = card(b, y, ["读取三分支（3.5 节源码）：",
                    "  table != null → table[ord]",
                    "  gcd == 1 且 min == 0 → 原值",
                    "  其余 → value * gcd + min",
                    "advanceExact=false 表示该 doc 无值",
                    "数值乱序或计数不一致 → 读写错位"], color=AMBER, line_h=26)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-docvalues.png", FIG_DIR / "web" / "fig1-docvalues.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-agg-flow.png", FIG_DIR / "web" / "fig2-agg-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-numeric-encoding.png",
           FIG_DIR / "web" / "fig3-numeric-encoding.jpg")
