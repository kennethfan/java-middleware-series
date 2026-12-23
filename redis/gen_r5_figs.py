#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R5 内容配图（手机版）：fork + 写时复制（COW）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, header, render,  # noqa: E402
                        section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-RDB持久化-figs"


def fig1():
    b, y = header("图 1 · fork 与写时复制", "不复制数据，只复制页表",
                  ["子进程天生拥有一份冻结视图", "父进程继续服务"])

    y = section(b, y, "① fork 瞬间：父子进程共享全部内存页")
    y = card(b, y, ["父进程页表 A、子进程页表 B 指向同一批页",
                    "标记为只读",
                    "COW 开销 ≈ 0"], color=BLUE)

    y = section(b, y, "② 父进程写入某一页：只有那一页被复制")
    y = card(b, y, ["写第 3 页 → 触发缺页中断",
                    "复制这一页 → 各自指向私有副本",
                    "其余 7 页仍共享；COW 增量 = 1 页"], color=TEAL)

    y = section(b, y, "③ COW 的成本，取决于写入量而非数据总量")
    y = card(b, y, ["读多写少（20GB，期间写 10MB）→ COW ≈ 10MB",
                    "持续写入（20GB，写 5GB）→ COW ≈ 5GB",
                    "极端写入（20GB，几乎全改）→ COW 峰值 ≤ 20GB",
                    "改 1 字节和改 4KB 开销相同：复制单位是内存页"], color=AMBER)

    y = section(b, y, "④ 换来的与付出的")
    y = card(b, y, ["换来的：快照停顿与数据量解耦",
                    "1GB 与 100GB 的 fork 停顿都在毫秒级",
                    "付出的：内存峰值可能翻倍",
                    "写密集场景必须按峰值规划容量"], color=RED)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-fork-cow.png", FIG_DIR / "web" / "fig1-fork-cow.jpg")
