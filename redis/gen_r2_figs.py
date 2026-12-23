#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R2 内容配图（手机版）：redisObject 与四种字符串编码。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-SDS与编码转换-figs"


def fig1():
    b, y = header("图 1 · 字符串编码", "一个字符串的四种活法",
                  ["redisObject 的 encoding 字段", "决定底层怎么存"])

    y = section(b, y, "① redisObject")
    y = card(b, y, ["type:4 · encoding:4 · lru:24 · refcount · *ptr",
                    "type = 你看到的；encoding = 实际存的"], color=TEAL)

    y = section(b, y, "② 四种编码")
    y = rows_card(b, y, [
        ("INT", "12345：ptr 里直接存数值；0 字节 SDS；仅 robj 16B"),
        ("共享整数", "0 ~ 9999：启动预建 10000 个对象；引用复用、零分配"),
        ("EMBSTR", "≤ 44 字节：robj + SDS 一次 malloc；连续内存、cache 友好"),
        ("RAW", "> 44 字节：robj 与 SDS 分开 malloc；两次分配"),
    ], color=BLUE, desc_size=14, row_h=46)

    y = section(b, y, "③ 转换时机")
    y = card(b, y, ["tryObjectEncoding() 在每次写命令时",
                    "尝试降级编码，越省越好"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-encodings.png", FIG_DIR / "web" / "fig1-encodings.jpg")
