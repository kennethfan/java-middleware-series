#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M6 内容配图（手机版）：索引失效的十种场景。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-索引失效十种场景-figs"


def fig1():
    b, y = header("图 1 · 索引失效的十种场景", "硬失效与软失效",
                  ["生成不了区间（硬）", "vs 能生成区间但优化器没选（软）"])

    y = section(b, y, "① 先分清：硬失效还是软失效")
    y = card(b, y, ["硬失效：get_mm_tree() 返回 nullptr / ALWAYS",
                    "软失效：能生成区间，成本比较后全表扫"], color=RED)

    y = section(b, y, "② 条件的源码路径")
    y = step(b, y, "WHERE 条件", "Item 树", BLUE)
    y = step(b, y, "get_mm_tree", "条件 → SEL_TREE", BLUE)
    y = step(b, y, "SEL_ROOT", "区间", BLUE)
    y = step(b, y, "成本比较", "AccessPath", TEAL, arrow_next=False)

    y = section(b, y, "③ 十种场景速查")
    y = rows_card(b, y, [
        ("函数 / 表达式（硬）", "非 FIELD_ITEM：get_mm_tree 不建区间"),
        ("隐式类型转换（硬）", "字符串 vs 数字 → REAL；comparable_in_index"),
        ("字符集 / collation（硬）", "comparable_in_index 返回 false"),
        ("前导模糊 LIKE '%x'（硬）", "my_like_range 区间退化"),
        ("OR（硬）", "tree_or：两侧都要有区间树"),
        ("违背最左前缀（硬）", "store_min_key：part + 1 连续"),
        ("范围条件截断后续列（半）", "NEAR_MIN / NO_MIN_RANGE 后不再串"),
        ("!= / NOT IN / NOT LIKE（软）", "get_ne_mm_tree 两区间，成本常偏高"),
        ("IS NULL / IS NOT NULL（软）", "可生成区间；分布决定是否划算"),
        ("优化器主动全表扫描（软）", "cost ≤ 2.0 提前退出 / 成本比较"),
    ], color=AMBER, title_size=16.5, desc_size=13.5, row_h=44)

    y = section(b, y, "④ 关键判断都在条件树里")
    y = card(b, y, ["get_mm_tree()：条件树 → SEL_TREE",
                    "tree_or()：两侧都要有树",
                    "get_mm_leaf()：LIKE / IS NULL / 比较",
                    "comparable_in_index()：类型与字符集",
                    "item_cmp_type()：字符串+数字 → REAL",
                    "store_min_key()：part + 1 连续"], color=TEAL)

    y = section(b, y, "⑤ 修复顺序")
    y = step(b, y, "改写 SQL", "列的范围 / 去函数", TEAL)
    y = step(b, y, "统一类型", "类型 / 字符集 / 常量", TEAL)
    y = step(b, y, "调索引", "最左前缀 / 函数索引", TEAL)
    y = step(b, y, "验证", "EXPLAIN ANALYZE / FORCE INDEX", TEAL, arrow_next=False)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-index-fail.png", FIG_DIR / "web" / "fig1-index-fail.jpg")
