#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M9 内容配图（手机版）：InnoDB 锁体系。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, PURPLE, RED, SUB, TEAL, W, card, footer_box, header,  # noqa: E402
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


def fig2():
    b, y = header("图 2 · 一条加锁 SQL 的端到端路径", "从表意向锁到行锁，再到等待队列",
                  ["输入：FOR UPDATE / FOR SHARE / DML", "输出：拿到锁 / 等待或超时"])

    y = section(b, y, "① 先拿表级意向锁")
    y = step(b, y, "lock_table", "FOR UPDATE → IX；FOR SHARE → IS", BLUE)
    y = step(b, y, "兼容矩阵比较", "和表上已有表锁/意向锁比一次", BLUE,
             arrow_next=False)

    y = section(b, y, "② 再拿行锁")
    y = step(b, y, "lock_clust_rec / sec_rec", "聚簇记录 / 二级索引记录", TEAL)
    y = step(b, y, "lock_rec_lock_fast", "位图上直接加位（常见路径）", TEAL)
    y = step(b, y, "lock_rec_lock_slow", "冲突时检查兼容、入队、拆分", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 冲突与等待")
    y = step(b, y, "lock_wait_suspend_thread", "挂起线程，等唤醒或超时", RED)

    y = footer_box(b, y, ["快照读 LOCK_NONE 不加锁；隐式锁见下一张图",
                          "等待请求带 LOCK_WAIT 进入锁队列"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 隐式锁转显式与等待边界", "插入先省锁对象，冲突才建显式锁",
                  ["输入：新记录 DB_TRX_ID 指向活跃事务", "输出：转显式 / 等待 / 超时 / 回滚"])

    y = section(b, y, "① 插入：只有隐式锁")
    y = step(b, y, "新记录只写 DB_TRX_ID", "不建 lock_t；由活跃事务隐式保护", AMBER)
    y = step(b, y, "别人要锁这条记录", "读 DB_TRX_ID，判断事务是否活跃", AMBER,
             arrow_next=False)

    y = section(b, y, "② 转换与检查")
    y = step(b, y, "lock_rec_convert_impl_to_expl", "补 LOCK_REC | X | REC_NOT_GAP", TEAL)
    y = step(b, y, "locksys::has_to_wait", "模式与 gap 规则比较", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 冲突出口")
    y = card(b, y, ["兼容 → 加锁成功",
                    "不兼容 → 入等待队列（LOCK_WAIT）",
                    "超时（默认 50s）→ Lock wait timeout",
                    "死锁检测（默认 ON）→ 选 victim 回滚"], color=RED)

    y = footer_box(b, y, ["死锁检测后台每秒一次；victim 醒来 DB_DEADLOCK",
                          "被锁的事务提交/回滚后释放锁，唤醒等待者"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-locks", fig1), ("fig2-lock-flow", fig2),
                     ("fig3-impl-wait", fig3)):
        svg_path = Path(f"/tmp/m9-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
