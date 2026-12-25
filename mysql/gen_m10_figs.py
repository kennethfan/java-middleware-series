#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M10 内容配图（手机版）：next-key lock。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, M, RED, SUB, TEAL, card, footer_box, header, render,  # noqa: E402
                        rows_card, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-next-key-lock-figs"


def fig1():
    b, y = header("图 1 · next-key lock", "记录锁 + 间隙锁，挡住幻读",
                  ["RR 下默认 next-key lock；唯一等值退化", "插入意向锁与间隙锁冲突"])

    y = section(b, y, "① 三种精确模式 + 插入意向锁")
    y = rows_card(b, y, [
        ("LOCK_ORDINARY（0）", "next-key：记录 + 前面的间隙"),
        ("LOCK_GAP（512）", "间隙锁：只锁间隙"),
        ("LOCK_REC_NOT_GAP（1024）", "记录锁：只锁记录"),
        ("LOCK_INSERT_INTENTION（2048）", "插入意向：和间隙锁冲突"),
    ], color=BLUE)

    y = section(b, y, "② 幻读：别的事务在间隙里插入")
    y = card(b, y, ["A：SELECT * FROM t WHERE id > 10 FOR UPDATE",
                    "（只有 id=20）→ 加 next-key lock (10,20]",
                    "B：INSERT INTO t VALUES (15)",
                    "15 的后继是 20，20 上有 gap 锁",
                    "→ 插入意向锁等待",
                    "结果：A 第二次当前读仍是 1 行，不幻读"], color=TEAL)

    y = section(b, y, "③ RR 下的加锁决策（row_search_mvcc）")
    y = step(b, y, "set_also_gap_locks", "RC → false（不锁间隙）", BLUE)
    y = step(b, y, "unique_search", "唯一等值且非 NULL → 记录锁", BLUE)
    y = step(b, y, "row_compare_row_to_range", "row_can_be_in_range / gap_can_intersect", BLUE)
    y = step(b, y, "lock_type", "ORDINARY / REC_NOT_GAP / GAP", TEAL, arrow_next=False)

    y = section(b, y, "④ 唯一索引等值：为什么退化成记录锁")
    y = card(b, y, ["unique_search = ROW_SEL_EXACT && 唯一索引",
                    "&& 字段数 == n_unique &&（聚簇 || 无 NULL）",
                    "→ gap_can_intersect_range = false → REC_NOT_GAP",
                    "坑：唯一二级索引含 NULL 时允许重复 NULL → 不优化"], color=AMBER)

    y = section(b, y, "⑤ 等值向右遍历、反向扫描：加 LOCK_GAP")
    y = card(b, y, ["match_mode == ROW_SEL_EXACT 且 cmp != 0",
                    "→ sel_set_rec_lock(..., LOCK_GAP, ...)",
                    "ORDER BY ... DESC 反向扫描：在 next_rec 上加 LOCK_GAP",
                    "“等值向右遍历，最后一个不满足的值加间隙锁”"], color=RED)

    y = section(b, y, "⑥ 插入意向锁：lock_rec_insert_check_and_lock")
    y = step(b, y, "插入位置", "在 rec 后、next_rec 前", AMBER)
    y = step(b, y, "next_rec 有锁？", "无锁 → 直接插", AMBER)
    y = step(b, y, "有锁：检查冲突", "LOCK_X|LOCK_GAP|LOCK_INSERT_INTENTION", AMBER)
    y = step(b, y, "冲突 → 等待", "RecLock::add_to_waitq", TEAL, arrow_next=False)
    b.append(txt(M, y - 2, "只和 gap 锁冲突；插入后新记录继承后继 gap 锁", 14.5, SUB))
    y += 24

    y = section(b, y, "⑦ RR vs RC：skip_gap_locks()")
    y = card(b, y, ["RR / SERIALIZABLE：skip = false",
                    "→ 锁间隙，防幻读",
                    "RC / READ UNCOMMITTED：skip = true",
                    "→ 不锁间隙，可能幻读"], color=TEAL)

    y = section(b, y, "⑧ next-key lock 的代价：死锁")
    y = card(b, y, ["A 删 id=5 拿 (?,5]，B 删 id=6 拿 (5,6]",
                    "A 插 6 等 B，B 插 5 等 A → 死锁",
                    "缓解：改 RC / 缩小范围 / 固定顺序 / 缩短事务",
                    "innodb_print_all_deadlocks 记录全部死锁"], color=RED)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · RR 当前读的加锁决策流程", "从隔离级别到锁类型，再到插入冲突",
                  ["输入：SELECT ... FOR UPDATE / UPDATE / DELETE", "输出：记录锁 / 间隙锁 / next-key / 等待"])

    y = section(b, y, "① 先决定要不要锁间隙")
    y = step(b, y, "set_also_gap_locks", "RR 默认 true；RC 等低隔离级别 false", BLUE,
             arrow_next=False)

    y = section(b, y, "② 扫描到记录后")
    y = step(b, y, "unique_search?", "唯一索引等值 + 无 NULL → true", TEAL)
    y = step(b, y, "row_to_range_relation", "row_can_be_in_range / gap_can_intersect", TEAL)
    y = step(b, y, "lock_type", "ORDINARY / REC_NOT_GAP / GAP / 跳过", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 插入时：与 gap 锁冲突")
    y = step(b, y, "插入意向锁", "LOCK_X | LOCK_GAP | LOCK_INSERT_INTENTION", AMBER)
    y = step(b, y, "lock_rec_other_has_conflicting", "有 gap 锁 → 入等待队列", RED)

    y = footer_box(b, y, ["范围扫描在边界记录加 gap；反向扫描锁 next_rec",
                          "RC 下 skip_gap_locks=true，只加记录锁"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 加锁类型决策矩阵", "两个布尔值 + 唯一搜索开关",
                  ["row_can_be_in_range × gap_can_intersect_range", "再叠加 unique_search 与隔离级别"])

    y = section(b, y, "① 记录在范围内")
    y = rows_card(b, y, [
        ("row=true, gap=true", "LOCK_ORDINARY（next-key：记录+前间隙）"),
        ("row=true, gap=false", "LOCK_REC_NOT_GAP（只锁记录）"),
    ], color=BLUE)

    y = section(b, y, "② 记录不在范围内")
    y = rows_card(b, y, [
        ("row=false, gap=true", "LOCK_GAP（锁记录前面的间隙）"),
        ("row=false, gap=false", "记录不在范围，直接跳过"),
    ], color=AMBER)

    y = section(b, y, "③ 让 gap 变成 false 的开关")
    y = card(b, y, ["RC：skip_gap_locks() = true → 不锁间隙",
                    "unique_search：唯一等值且无 NULL → gap=false",
                    "等值不匹配：在第一个不满足条件的记录上加 LOCK_GAP"],
             color=TEAL)

    y = footer_box(b, y, ["插入意向锁只和 gap 锁冲突；gap 锁之间互相兼容",
                          "gap 锁会让范围内的插入等待，死锁常来自范围重叠"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-nextkey", fig1), ("fig2-lock-decision", fig2),
                     ("fig3-lock-matrix", fig3)):
        svg_path = Path(f"/tmp/m10-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
