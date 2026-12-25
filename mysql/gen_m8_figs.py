#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M8 内容配图（手机版）：MVCC 与 ReadView。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, SUB, TEAL, card, footer_box, header,  # noqa: E402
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


def fig2():
    b, y = header("图 2 · 一致性读如何找到可见版本", "快照读：从最新版本沿 undo 链回溯",
                  ["输入：普通 SELECT（LOCK_NONE）+ ReadView", "输出：可见版本 / 该行不存在"])

    y = section(b, y, "① 先拿快照，再读当前记录")
    y = step(b, y, "trx_assign_read_view", "视图不活跃才 view_open；RR 复用 / RC 重建", BLUE)
    y = step(b, y, "读取当前记录", "row_get_rec_trx_id 取 DB_TRX_ID", BLUE, arrow_next=False)

    y = section(b, y, "② 判断当前版本是否可见")
    y = step(b, y, "changes_visible(trx_id)", "小于低水位或等于自己 → 可见", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 不可见：沿 undo 链回溯")
    y = card(b, y, ["可见 → 直接返回当前版本",
                    "不可见 → 用 DB_ROLL_PTR 取上一个版本",
                    "回溯到可见版本 → 返回该版本",
                    "链尾仍不可见 → old_vers = nullptr，跳过该行"], color=AMBER)

    y = footer_box(b, y, ["二级索引先 PAGE_MAX_TRX_ID 粗判 → 不确定回表精判",
                          "一致性读不阻塞写；当前读（FOR UPDATE）走另一条路"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 可见性判定与 ReadView 生命周期", "同一套算法，不同的创建/关闭时机",
                  ["输入：记录 trx_id + ReadView", "输出：可见 / 不可见与 RC/RR 差异"])

    y = section(b, y, "① changes_visible 的判定顺序")
    y = card(b, y, ["1 id < m_up_limit_id → 可见（已提交）",
                    "2 id == m_creator_trx_id → 可见（自己）",
                    "3 id >= m_low_limit_id → 不可见",
                    "4 否则 m_ids 二分：在集合不可见，不在可见",
                    "m_ids 为空 → 可见"], title="按源码顺序", color=BLUE)

    y = section(b, y, "② 生命周期：RC 与 RR")
    y = rows_card(b, y, [
        ("RR（默认）", "事务首次一致性读创建，事务内复用；提交/回滚关闭"),
        ("RC", "每条语句开始创建，语句结束关闭；语句间可见新提交"),
    ], color=TEAL)

    y = footer_box(b, y, ["链尾仍不可见 → 快照里该行不存在",
                          "视图不关 → low_limit_no 不推进 → purge 不能回收",
                          "二级索引页级粗判 → 回表精判"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-mvcc", fig1), ("fig2-consistent-read", fig2),
                     ("fig3-visibility-lifecycle", fig3)):
        svg_path = Path(f"/tmp/m8-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
