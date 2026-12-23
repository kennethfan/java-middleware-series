#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R11 内容配图（手机版）：槽位、MOVED 与 ASK。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "11-Cluster集群-figs"


def fig1():
    b, y = header("图 1 · 槽位与重定向", "16384 个槽，分给 N 个节点",
                  ["槽是固定的，节点是可变的", "把「节点变化」和「key 分布」解耦"])

    y = section(b, y, "① 三层结构：Key → Slot → Node")
    y = card(b, y, ["Key：user:1 / user:2 / order:9 / cart:5",
                    "Slot：CRC16(key) & 0x3FFF（固定 16384 个）",
                    "Node：每个节点负责一部分槽"], color=BLUE)

    y = section(b, y, "② MOVED 与 ASK：永久 vs 临时")
    y = rows_card(b, y, [
        ("MOVED", "槽已永久改归属；客户端更新本地槽缓存，以后去新节点"),
        ("ASK", "槽正在迁移；只这一次去新节点，要加 ASKING，缓存不改"),
    ], color=BLUE, desc_size=14.5)

    y = section(b, y, "③ 迁移中间态：为什么不能直接 MOVED")
    y = card(b, y, ["槽 100 从 A 迁往 B（进行中）",
                    "key foo 已迁走 → 在 B 上",
                    "key bar 还没迁 → 仍在 A 上",
                    "取 foo：A 返回 ASK 100 B",
                    "若返回 MOVED → 客户端以为整个槽在 B，取 bar 失败"], color=AMBER)

    y = section(b, y, "④ 为什么是 16384")
    y = card(b, y, ["位图 2KB（65536 槽要 8KB），心跳消息不能带太多",
                    "2^14 可用 & 0x3FFF 代替取模",
                    "官方建议节点数 ≤ 1000"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r11-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-slots.png", FIG_DIR / "web" / "fig1-slots.jpg")
