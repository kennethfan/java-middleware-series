#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R8 内容配图（手机版）：Pipeline / MULTI-EXEC / Lua 原子性对比。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, SUB, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-事务Lua与Pipeline-figs"


def fig1():
    b, y = header("图 1 · 原子性的三个层次", "Pipeline、MULTI/EXEC 与 Lua",
                  ["看起来都是批量执行", "提供的保证完全不同"])

    y = section(b, y, "① Pipeline")
    y = card(b, y, ["客户端把多条命令一次性写入 socket，只等一次响应",
                    "服务端逐条执行，中间可插入其他客户端的命令",
                    "没有原子性 · 省的是 N 次网络往返"], color=BLUE)

    y = section(b, y, "② MULTI / EXEC")
    y = card(b, y, ["MULTI 入队，EXEC 时连续执行不被打断",
                    "入队出错 → EXECABORT；WATCH 的 key 被改 → nil",
                    "有隔离性但无回滚：运行时错误不撤销前面的命令"], color=AMBER)

    y = section(b, y, "③ Lua")
    y = card(b, y, ["整个脚本一次跑完，期间没有其他命令能插进来",
                    "可以写 if / 循环；按 sha1 缓存，EVALSHA 调用",
                    "代价：阻塞主线程；写过数据后 SCRIPT KILL 杀不掉"], color=TEAL)

    y = section(b, y, "④ 对比速查")
    y = rows_card(b, y, [
        ("Pipeline", "原子性 ✗ · 回滚 — · 条件逻辑 ✗"),
        ("MULTI/EXEC", "原子性 ✓ · 回滚 ✗ · 条件逻辑 ✗"),
        ("Lua", "原子性 ✓ · 回滚 ✗ · 条件逻辑 ✓"),
    ], color=BLUE, desc_size=14.5)

    b.append(txt(M, y - 2, "共同前提：Redis 单线程执行；不让出事件循环就不会被打断",
                 14.5, INK))
    y += 24

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-atomicity.png", FIG_DIR / "web" / "fig1-atomicity.jpg")
