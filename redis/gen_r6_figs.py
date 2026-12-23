#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R6 内容配图（手机版）：AOF 写回路径与多部分 AOF。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-AOF持久化-figs"


def fig1():
    b, y = header("图 1 · AOF 持久化", "AOF 写回路径与多部分结构",
                  ["命令先进缓冲区，事件循环里批量写盘", "fsync 走后台线程"])

    y = section(b, y, "① 一次写命令的落盘路径")
    y = step(b, y, "写命令", "SET k v", TEAL)
    y = step(b, y, "aof_buf", "sds 缓冲区", TEAL)
    y = step(b, y, "flushAppendOnlyFile", "beforeSleep 时调用", TEAL)
    y = step(b, y, "write() → fsync()", "fsync 落盘；everysec 交 bio 后台线程", BLUE, arrow_next=False)

    y = section(b, y, "② 三种 appendfsync 策略")
    y = rows_card(b, y, [
        ("always", "每条命令执行完立即 fsync；最多丢 1 条；性能差"),
        ("everysec", "每秒后台线程 fsync 一次；约丢 1 秒；默认、性能好"),
        ("no", "只 write，fsync 交给 OS；可能丢几十秒；性能最好"),
    ], color=BLUE, title_size=16.5, desc_size=13.5, row_h=48)

    y = section(b, y, "③ 7.0 多部分 AOF：manifest + 多类文件")
    y = card(b, y, ["appendonlydir/",
                    "appendonly.aof.manifest：清单",
                    "appendonly.aof.1.base.rdb：BASE（默认 RDB）",
                    "appendonly.aof.2.incr.aof：INCR 增量",
                    "appendonly.aof.3.incr.aof：多个 INCR",
                    "HISTORY（type h）：旧 BASE/INCR，确认后清理"], color=AMBER)

    y = section(b, y, "④ 默认配置与混合持久化")
    y = card(b, y, ["appendonly no · appendfsync everysec",
                    "自动 rewrite 100% / 64MB",
                    "混合持久化：BASE 用 RDB 格式",
                    "aof-use-rdb-preamble 默认开启：加载快 + 增量少"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-aof.png", FIG_DIR / "web" / "fig1-aof.jpg")
