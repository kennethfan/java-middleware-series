#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R9 内容配图（手机版）：PSYNC 部分重同步与全量重同步。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, SUB, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-主从复制-figs"


def fig1():
    b, y = header("图 1 · PSYNC", "断线重连：两条路",
                  ["记住一个 ID 和一个 offset", "能续传就只补增量，不能就全量"])

    y = section(b, y, "① 从库发 PSYNC")
    y = card(b, y, ["PSYNC <replid> <offset>",
                    "有旧缓存 → 用旧 replid + (reploff+1)",
                    "没有 → PSYNC ? -1 强制全量"], color=BLUE)

    y = section(b, y, "② 主库检查两个条件")
    y = card(b, y, ["replid 匹配",
                    "replid 或 replid2（≤ second_replid_offset）",
                    "offset 在 backlog 范围内",
                    "repl_backlog->offset ≤ offset ≤ offset+histlen",
                    "两个都满足 → 部分重同步；任一不满足 → 全量"], color=TEAL)

    y = section(b, y, "③ 分支结果")
    y = rows_card(b, y, [
        ("+CONTINUE（部分重同步）", "发 backlog 缺少的那一段；不用 RDB、不 fork"),
        ("+FULLRESYNC（全量重同步）", "BGSAVE 生成 RDB → 传完后补发缓冲区"),
    ], color=TEAL)
    b.append(txt(M, y - 2, "前提：backlog 还留着（默认 1MB）", 14.5, SUB))
    b.append(txt(M, y + 20, "全量期间新写累积在复制缓冲区；无盘复制默认开（delay 5s）", 14.5, SUB))
    y += 44

    y = section(b, y, "④ 关键数字与默认值")
    y = rows_card(b, y, [
        ("repl-backlog-size = 1MB", "太小 → 断线几秒就只能全量重同步"),
        ("repl-backlog-ttl = 1 小时", "无从库后多久释放 backlog"),
        ("repl-ping-replica-period = 10s", "主库给从库发 PING 的间隔"),
        ("repl-timeout = 60s", "握手 / 传输 / 连接超时"),
        ("repl-diskless-sync = yes", "delay 5s；攒多个从库一起传"),
    ], color=AMBER, title_size=16, desc_size=13.5)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-psync.png", FIG_DIR / "web" / "fig1-psync.jpg")
