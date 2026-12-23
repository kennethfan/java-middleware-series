#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R7 内容配图（手机版）：过期删除与内存淘汰。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, GREY, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-过期删除与内存淘汰-figs"


def fig1():
    b, y = header("图 1 · 两套独立机制", "过期删除 ≠ 内存淘汰",
                  ["一个管「数据该不该存在」", "一个管「内存装不下先删谁」"])

    y = section(b, y, "① 过期删除 · TTL 到了")
    y = card(b, y, ["db->expires 字典",
                    "惰性删除：lookupKey → expireIfNeeded()",
                    "访问时才检查，不访问就一直占内存",
                    "主动删除：activeExpireCycle() slow + fast",
                    "每次采样 20 key · fast 1000µs · slow 25% CPU",
                    "从库不自己删，等主库 DEL"], color=TEAL)

    y = section(b, y, "② 内存淘汰 · maxmemory 满了")
    y = card(b, y, ["used_memory > maxmemory 时，命令执行前触发",
                    "performEvictions()：while (mem_freed < mem_tofree)",
                    "每轮抽 maxmemory-samples=5 个",
                    "放进 16 槽候选池，按 idle 分数挑最差",
                    "默认 noeviction：不淘汰，写操作报错"], color=AMBER)

    y = section(b, y, "③ 关键数字")
    y = rows_card(b, y, [
        ("LRU_BITS = 24", "LRU 秒级时间戳 / LFU 16 位时间 + 8 位计数"),
        ("LRU_CLOCK_RESOLUTION", "1000ms；LRU 时钟精度"),
        ("LFU 参数", "INIT 5 / log-factor 10 / decay 1min"),
        ("maxmemory-samples = 5", "每次淘汰采样的 key 数量"),
        ("LAZYFREE_THRESHOLD = 64", "释放工作量 > 64 才走后台线程"),
    ], color=BLUE, title_size=16, desc_size=13.5, row_h=46)

    y = section(b, y, "④ 八种淘汰策略")
    y = rows_card(b, y, [
        ("noeviction", "不淘汰，写报错（默认）"),
        ("allkeys-lru", "所有 key · 最久未用"),
        ("allkeys-lfu", "所有 key · 频率最低"),
        ("allkeys-random", "所有 key · 随机"),
        ("volatile-lru", "有 TTL 的 key · 最久未用"),
        ("volatile-lfu", "有 TTL 的 key · 频率最低"),
        ("volatile-ttl", "有 TTL 的 key · TTL 最短"),
        ("volatile-random", "有 TTL 的 key · 随机"),
    ], color=GREY, title_size=16, desc_size=14, row_h=40)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-expire-evict.png", FIG_DIR / "web" / "fig1-expire-evict.jpg")
