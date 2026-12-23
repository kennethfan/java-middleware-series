#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R12 内容配图（手机版）：Stream 结构 + 缓存三兄弟。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "12-Stream与缓存-figs"


def fig1():
    b, y = header("图 1 · Stream 与缓存", "Stream 的结构 + 缓存三兄弟",
                  ["一个是消息队列的存储模型", "一个是缓存失效的三种链路"])

    y = section(b, y, "① Stream 的三层结构")
    y = card(b, y, ["消息 ID：ms-seq 128 位，单调递增",
                    "rax + listpack：基数树索引，默认 100 条 / 4096B",
                    "消费组 + PEL：streamCG / NACK，未确认消息记录"], color=BLUE)

    y = section(b, y, "② XADD 写入与裁剪")
    y = card(b, y, ["streamNextID：当前时间更大 → 新 ID",
                    "时钟倒退 → last_id+1，保证严格单调",
                    "节点满（条目数 / 字节数）→ 新建 listpack",
                    "XADD MAXLEN ~ 近似裁剪只在节点边界删"], color=TEAL)

    y = section(b, y, "③ 缓存三兄弟：成因与解法")
    y = rows_card(b, y, [
        ("穿透", "缓存和 DB 都没有 → 布隆过滤器 / 空值缓存"),
        ("击穿", "单个热点过期 → 互斥锁重建 / 逻辑过期"),
        ("雪崩", "大量 key 同时过期 → 随机 TTL / 多级缓存 / 熔断"),
    ], color=AMBER, title_size=17.5, desc_size=14.5)

    y = section(b, y, "④ 缓存三兄弟与 R7 过期机制")
    y = card(b, y, ["穿透：空值缓存依赖 EXPIRE，靠 activeExpireCycle 回收",
                    "击穿：逻辑过期不用真实 TTL，绕开 expireIfNeeded",
                    "雪崩：大量 key 同时过期 → 主动过期循环集中清理"], color=RED)

    y = card(b, y, ["Stream 定位：轻量消息队列（内存级、至少一次）",
                    "不是 Kafka 的替代品"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r12-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-stream.png", FIG_DIR / "web" / "fig1-stream.jpg")
