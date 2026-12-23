#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R4 内容配图（手机版）：五种数据类型的底层编码与切换阈值。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-跳表与压缩列表-figs"


def fig1():
    b, y = header("图 1 · 五种数据类型的底层", "小数据用紧凑结构，大数据自动切换",
                  ["同一个 ZSET，超过 128 个元素", "→ 从 listpack 变成 skiplist + dict"])

    y = section(b, y, "① 编码与阈值（Redis 7.2）")
    y = rows_card(b, y, [
        ("String", "int / embstr → raw；> 44 字节"),
        ("List", "listpack → quicklist；8KB / 节点（默认）"),
        ("Hash", "listpack → hashtable；512 条 / 值 64B"),
        ("Set", "intset / listpack → hashtable；512 / 128·64B"),
        ("ZSet", "listpack → skiplist + dict；128 条 / 值 64B"),
    ], color=TEAL, desc_size=14, row_h=46)

    y = section(b, y, "② 各编码的能力")
    y = card(b, y, ["listpack / intset：紧凑，小数据省内存",
                    "quicklist：分段，头尾 O(1)",
                    "hashtable：O(1) 查找",
                    "skiplist + dict：范围 O(logN)、查分 O(1)"], color=BLUE)

    y = section(b, y, "③ 原则与转换方向")
    y = card(b, y, ["阈值是「省下的内存」抵不上「多出的复杂度」时的平衡点",
                    "常规增删是单向的",
                    "ZUNIONSTORE 等聚合命令可从零构建结果，能降回 listpack"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-encodings.png", FIG_DIR / "web" / "fig1-encodings.jpg")
