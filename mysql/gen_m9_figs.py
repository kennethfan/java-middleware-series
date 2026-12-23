#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M9 内容配图（手机版）：InnoDB 锁体系。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, PURPLE, RED, SUB, TEAL, W, card, header,  # noqa: E402
                        rect, render, rows_card, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-锁体系-figs"


def fig1():
    b, y = header("图 1 · InnoDB 锁体系", "共享锁、排他锁与意向锁",
                  ["五种模式、一张兼容矩阵", "表锁用 IS/IX，行锁用 S/X"])

    y = section(b, y, "① 五种锁模式（lock0types.h）")
    y = card(b, y, ["IS：意向共享（表级）",
                    "IX：意向排他（表级）",
                    "S：共享（行 / 表）",
                    "X：排他（行 / 表）",
                    "AI：自增锁（表级）"], color=BLUE)

    y = section(b, y, "② 兼容矩阵（lock0priv.h）")
    cols = ["IS", "IX", "S", "X", "AI"]
    matrix = [
        ("IS", ["+", "+", "+", "-", "+"]),
        ("IX", ["+", "+", "-", "-", "+"]),
        ("S", ["+", "-", "+", "-", "-"]),
        ("X", ["-", "-", "-", "-", "-"]),
        ("AI", ["+", "+", "-", "-", "-"]),
    ]
    x0, y0, cw = 176, y + 8, 72
    b.append(rect(M, y - 2, W - 2 * M, 168, "#FFFFFF"))
    for j, c in enumerate(cols):
        b.append(txt(x0 + j * cw + cw / 2, y0 + 16, c, 14, SUB, "700", "middle", family="Menlo, monospace"))
    for i, (row, vals) in enumerate(matrix):
        yy = y0 + 44 + i * 26
        b.append(txt(x0 - 44, yy, row, 14, INK, "700", "middle", family="Menlo, monospace"))
        for j, v in enumerate(vals):
            color = TEAL if v == "+" else RED
            b.append(txt(x0 + j * cw + cw / 2, yy, v, 16, color, "700", "middle", family="Menlo, monospace"))
    y += 168 + 6
    b.append(txt(M, y, "IS ↔ IS/IX/S/AI · IX ↔ IS/IX/AI（与 S/X 冲突）", 14.5, SUB))
    b.append(txt(M, y + 22, "S ↔ IS/S；X ↔ 全部冲突；AI ↔ IS/IX", 14.5, SUB))
    b.append(txt(M, y + 44, "行锁只用 S/X；表锁多用 IS/IX；LOCK TABLES 才用 S/X 表锁", 14.5, SUB))
    y += 72

    y = section(b, y, "③ type_mode：一个字段装下模式、类型、标志")
    y = card(b, y, ["mode（0xF）｜ type（0xF0）",
                    "flags：WAIT / GAP / REC_NOT_GAP / INSERT_INTENTION",
                    "LOCK_TABLE=16 · LOCK_REC=32",
                    "LOCK_WAIT=256 · LOCK_GAP=512",
                    "LOCK_REC_NOT_GAP=1024",
                    "LOCK_INSERT_INTENTION=2048"], color=AMBER)

    y = section(b, y, "④ lock_t：表锁与行锁共用，行锁靠位图")
    y = rows_card(b, y, [
        ("lock_t", "trx · index · hash · type_mode"),
        ("rec_lock", "page_id + n_bits；位图紧跟其后"),
        ("bitmap[heap_no]", "第 i 位 = 该记录被锁；同页同模式可合并"),
    ], color=PURPLE)

    y = section(b, y, "⑤ 加锁时机")
    y = rows_card(b, y, [
        ("SELECT（快照读）", "无表锁 / 无行锁（MVCC）"),
        ("SELECT ... FOR SHARE", "IS + 行 S"),
        ("SELECT ... FOR UPDATE", "IX + 行 X"),
        ("UPDATE / DELETE", "IX + 行 X"),
        ("INSERT", "IX + 隐式 X（DB_TRX_ID）"),
        ("LOCK TABLES READ / WRITE", "S / X 表锁"),
    ], color=BLUE)

    y = section(b, y, "⑥ 隐式锁 → 显式锁")
    y = step(b, y, "新记录", "只有 DB_TRX_ID", AMBER)
    y = step(b, y, "别人要锁它", "发现 trx 活跃", AMBER)
    y = step(b, y, "convert_impl_to_expl", "补 X 显式锁", AMBER)
    y = step(b, y, "兼容检查", "冲突就等待", TEAL, arrow_next=False)

    y = section(b, y, "⑦ 等待与死锁")
    y = card(b, y, ["拿不到锁 → lock_wait_suspend_thread 挂起",
                    "innodb_lock_wait_timeout 默认 50 秒",
                    "lock_wait_timeout_thread 每秒建 wait-for 图找环",
                    "innodb_deadlock_detect 默认 ON",
                    "死锁日志：SHOW ENGINE INNODB STATUS"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-locks.png", FIG_DIR / "web" / "fig1-locks.jpg")
