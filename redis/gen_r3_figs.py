#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R3 内容配图（手机版）：dict 双表结构与渐进式 rehash。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, header, render,  # noqa: E402
                        section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-dict与rehash-figs"


def fig1():
    b, y = header("图 1 · 渐进式 rehash", "扩容，被拆成百万次迁移",
                  ["两张表长期并存", "每次操作顺带迁移一步"])

    y = section(b, y, "① 正常状态：单表服务")
    y = card(b, y, ["ht_table[0] 服务；ht_table[1] = NULL",
                    "rehashidx = -1 → 所有读写只查第一张表",
                    "查找成本：O(1)"], color=BLUE)

    y = section(b, y, "② 触发扩容：分配新表，但一个元素都没搬")
    y = card(b, y, ["ht_table[0]（旧表，只读不增）",
                    "ht_table[1]（新表，接收新写入）",
                    "rehashidx = 0 → 两张表并存，查找要查两张"], color=AMBER)

    y = section(b, y, "③ 迁移中：每次操作搬一个桶")
    y = card(b, y, ["每次操作搬一个桶；已搬走的部分变空",
                    "新写入进 ht_table[1]（已迁移 + 新写入）",
                    "rehashidx = 5 → 每步 O(1)，单次停顿微秒级"], color=TEAL)

    y = section(b, y, "④ 一次性 vs 渐进式")
    y = card(b, y, ["一次性 rehash：1 次 O(N) 停顿，1000 万 key 可能秒级阻塞",
                    "渐进式：N 次 O(1) 抖动；总工作量相同，延迟被摊平"], color=RED)

    y = section(b, y, "⑤ 三个防呆设计")
    y = card(b, y, ["empty_visits = n×10：遇大量空桶时提前返回",
                    "pauserehash：fork 持久化期间暂停迁移，避免放大 COW"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-rehash.png", FIG_DIR / "web" / "fig1-rehash.jpg")
