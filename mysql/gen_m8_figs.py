#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M8 内容配图（手机版）：MVCC 与 ReadView。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, SUB, TEAL, card, header,  # noqa: E402
                        render, rows_card, section, step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-MVCC与ReadView-figs"


def fig1():
    b, y = header("图 1 · MVCC", "ReadView 与 undo 链",
                  ["记录不决定谁能看见", "可见性由 ReadView 判断，旧版本沿 undo 链回溯"])

    y = section(b, y, "① 一条记录的 undo 版本链")
    y = step(b, y, "当前记录 trx_id=300", "DB_ROLL_PTR → 旧版本", BLUE)
    y = step(b, y, "旧版本 trx_id=200", "DB_ROLL_PTR → 更旧版本", PURPLE)
    y = step(b, y, "更旧版本 trx_id=100", "链尾", AMBER, arrow_next=False)
    b.append(txt(M, y - 2, "一致性读：沿 DB_ROLL_PTR 找第一个 changes_visible 的版本", 14.5, SUB))
    y += 24

    y = section(b, y, "② ReadView 的可见性区间")
    y = card(b, y, ["id < m_up_limit_id：可见（已提交）",
                    "id >= m_low_limit_id：不可见（视图之后）",
                    "[up_limit, low_limit)：m_ids 二分",
                    "在集合 → 不可见；不在 → 可见",
                    "id == m_creator_trx_id：自己改的可见",
                    "m_ids 为空 → 可见；m_low_limit_no 给 purge 用"], color=TEAL)

    y = section(b, y, "③ changes_visible 四步")
    y = card(b, y, ["id < m_up_limit_id || id == creator → true",
                    "id >= m_low_limit_id → false",
                    "m_ids.empty() → true",
                    "否则 !binary_search(m_ids, id)"], color=BLUE)

    y = section(b, y, "④ 一次一致性读（聚簇索引）")
    y = step(b, y, "row_search_mvcc", "LOCK_NONE", BLUE)
    y = step(b, y, "trx_assign_read_view", "取 ReadView", BLUE)
    y = step(b, y, "lock_clust_rec_cons_", "读 DB_TRX_ID", BLUE)
    y = step(b, y, "row_vers_build_", "沿 undo 链回溯，直到可见版本", TEAL, arrow_next=False)

    y = section(b, y, "⑤ 二级索引：粗判 + 回表")
    y = card(b, y, ["page_get_max_trx_id(page) → view->sees()",
                    "页级 max trx id 只能粗判",
                    "不确定就回表聚簇：DB_TRX_ID + undo 链精判",
                    "delete-mark 时校验二级记录与聚簇记录对应"], color=AMBER)

    y = section(b, y, "⑥ RC 与 RR：差别在 ReadView 的生命周期")
    y = rows_card(b, y, [
        ("RC（读已提交）", "每条语句开始创建 / 结束关闭；语句间可见新提交"),
        ("RR（可重复读，默认）", "事务首次一致性读时创建，事务内复用"),
    ], color=BLUE)
    b.append(txt(M, y - 2, "transaction_isolation 默认 REPEATABLE READ", 14.5, SUB))
    y += 24

    y = section(b, y, "⑦ purge：最老视图卡住回收")
    y = card(b, y, ["purge 用 trx_sys->mvcc->clone_oldest_view 复制最老视图",
                    "limit->trx_no ≤ view->low_limit_no() 的 undo 才回收",
                    "长事务 → ReadView 不释放 → low_limit_no 不前进",
                    "→ undo 膨胀（History list length 增长）"], color=RED)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-mvcc.png", FIG_DIR / "web" / "fig1-mvcc.jpg")
