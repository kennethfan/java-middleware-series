#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M2 内容配图（手机版）：B+ 树与聚簇索引。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, SUB, TEAL, card, header,  # noqa: E402
                        render, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-B+树与聚簇索引-figs"


def fig1():
    b, y = header("图 1 · B+ 树与聚簇索引", "两棵树，一次回表",
                  ["聚簇叶子存整行；二级叶子存索引列 + 主键", "→ 回表查聚簇索引"])

    y = section(b, y, "① 聚簇索引 vs 二级索引")
    y = card(b, y, ["聚簇叶子：整行（主键 + trx_id + roll_ptr）",
                    "二级叶子：索引列 + 主键（UNIQUE 也带）",
                    "回表：二级索引 → 主键 → 聚簇索引",
                    "聚簇由主键决定；无主键用隐藏 DB_ROW_ID"], color=BLUE)

    y = section(b, y, "② B+ 树：根 → 叶子，同层用 PREV/NEXT 串起来")
    y = card(b, y, ["Root（PAGE_LEVEL=2）→ 内部页 → 叶子页（L=0）",
                    "非叶子页：键 + 4B 子页号（REC_STATUS_NODE_PTR）",
                    "叶子页之间是双向链表 → 范围扫描顺着走"], color=PURPLE)

    y = section(b, y, "③ 一次查找：树下降 + 目录二分 + 组内线性")
    y = step(b, y, "btr_cur_search", "从根页下降", TEAL)
    y = step(b, y, "page_cur_search", "目录 slot 二分", TEAL)
    y = step(b, y, "next_record", "组内线性 4~8 条", TEAL)
    y = step(b, y, "叶子页", "PAGE_LEVEL=0", TEAL, arrow_next=False)

    y = section(b, y, "④ 最左前缀：索引 (a,b,c) 的字典序")
    y = card(b, y, ["WHERE a=1 AND b=2 → 命中前缀 ✓",
                    "WHERE a=1 → 前缀范围 ✓",
                    "WHERE b=2 → 缺最左，不走 ✗",
                    "a=1 AND b>2 AND c=3 → b 范围后 c 失效"], color=AMBER)

    y = section(b, y, "⑤ 源码关键符号")
    y = card(b, y, ["DICT_CLUSTERED=1 · DICT_UNIQUE=2",
                    "n_fields（含追加主键）· n_uniq（唯一键长度）",
                    "PAGE_CUR_GE → L · btr_cur_search_to_nth_level",
                    "row_sel_get_clust_rec · btr_page_split_and_insert"], color=TEAL)

    y = section(b, y, "⑥ 主键决定插入方式")
    y = card(b, y, ["自增主键：追加最右叶子 → 顺序写、少分裂",
                    "UUID v4：打散到各页 → 页分裂多、写放大",
                    "主键会被每个二级索引复制 → 主键要短"], color=RED)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-btree.png", FIG_DIR / "web" / "fig1-btree.jpg")
