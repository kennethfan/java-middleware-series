#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M6 内容配图（手机版）：索引失效的十种场景。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, footer_box, header, render,  # noqa: E402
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


def fig2():
    b, y = header("图 2 · WHERE 条件到索引区间的完整路径", "翻译条件 → 生成区间 → 算成本 → 决定",
                  ["输入：Item 条件树 + 索引定义", "输出：区间访问 / 全表扫描"])

    y = section(b, y, "① 条件树翻译")
    y = step(b, y, "COND_ITEM（AND / OR）", "AND 合并；OR 两侧都要有区间", BLUE)
    y = step(b, y, "FUNC_ITEM 比较", "operand 的 real_item 必须是字段", BLUE, arrow_next=False)

    y = section(b, y, "② 叶子条件与区间")
    y = step(b, y, "get_mm_leaf", "类型 / collation / LIKE / IS NULL 判断", TEAL)
    y = step(b, y, "SEL_ROOT 区间", "part 从 0 起，part+1 连续", TEAL, arrow_next=False)

    y = section(b, y, "③ 估行数与成本")
    y = step(b, y, "records_in_range", "等值范围 > 200 时退化为统计值", TEAL)
    y = step(b, y, "成本比较", "区间成本 vs 全表；≤ 2.0 直接不优化", TEAL,
             arrow_next=False)

    y = card(b, y, ["任一步翻译失败 → 硬失效：没有可用区间",
                    "区间有但成本更高 → 软失效：选全表扫描",
                    "区间可用且成本更低 → 走索引",
                    "or 两侧都有索引 → 才可能 index merge"], title="三种出口", color=AMBER)
    y = footer_box(b, y, ["先看 EXPLAIN 的 key 是否为空，再看 type/Extra",
                          "硬失效改写法；软失效看统计与选择性"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 硬失效 / 软失效的判断顺序", "先问能不能生成区间，再问成本",
                  ["硬失效：改写法 / 补索引 / 统一类型", "软失效：看统计、成本与选择性"])

    y = section(b, y, "① 第一问：条件能生成区间吗")
    y = step(b, y, "real_item 是字段？", "函数 / 表达式包住列 → 否（场景 1）", BLUE)
    y = step(b, y, "类型与 collation 可比？", "隐式转换 / 字符集不同 → 否（2、3）", BLUE)
    y = step(b, y, "LIKE 只有前缀通配？", "前导 % 使区间退化 → 否（4）", TEAL)
    y = step(b, y, "OR 两侧都有区间？", "一侧没有 → 整条 OR 无区间（5）", TEAL,
             arrow_next=False)

    y = section(b, y, "② 第二问：前缀连续吗")
    y = card(b, y, ["缺最左前缀 → 硬失效（场景 6）",
                    "范围条件之后被截断 → 部分失效（7）"], title="联合索引的约束", color=RED)

    y = section(b, y, "③ 第三问：成本赢了吗")
    y = card(b, y, ["!= / IS NOT NULL 区间大 → 软失效（8、9）",
                    "小表 / 统计过期 → 主动选全表（10）",
                    "区间可用且成本低 → 走索引"], title="成本比较", color=AMBER)
    y = footer_box(b, y, ["possible_keys 有值 ≠ 一定会用，key 才是答案",
                          "SHOW WARNINGS 可看类型/字符集转换警告"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-index-fail", fig1), ("fig2-range-flow", fig2),
                     ("fig3-hard-soft-decision", fig3)):
        svg_path = Path(f"/tmp/m6-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
