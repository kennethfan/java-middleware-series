#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M5 内容配图（手机版）：优化器为什么选错索引。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-优化器为什么选错索引-figs"


def fig1():
    b, y = header("图 1 · 优化器为什么选错索引", "统计是抽样的，成本是估算的",
                  ["优化器不看真实数据行", "它用统计 + 成本模型挑最便宜的访问方式"])

    y = section(b, y, "① 选索引：枚举 → 估算 → 算成本 → 取最小")
    y = step(b, y, "枚举访问方式", "ref / range / scan", BLUE)
    y = step(b, y, "估算行数", "统计 + index dive", BLUE)
    y = step(b, y, "计算成本", "IO + CPU", TEAL)
    y = step(b, y, "取最小", "best_read_cost", TEAL, arrow_next=False)

    y = section(b, y, "② 统计信息：InnoDB 采样出来的 cardinality")
    y = card(b, y, ["持久化统计：mysql.innodb_index_stats",
                    "mysql.innodb_table_stats",
                    "采样：持久化 20 页 / 临时 8 页",
                    "默认只采叶子页",
                    "算法：找 ≥ A×10 distinct 的层 → 抽 A 组 → 下钻 A 个叶子页",
                    "外推：N × R × N_DIFF_AVG_LEAF",
                    "变更 > 10% 自动重算（间隔 ≥ 10s）"], color=TEAL)

    y = section(b, y, "③ 成本常量：相对值，不是毫秒")
    y = card(b, y, ["1.0  磁盘页读 · 0.25  内存页读",
                    "0.1  行评估 · 0.05  键比较",
                    "顺序 seek：0.9 + 0.1/128 × blocks",
                    "page_read_cost 按内存比例拆分"], color=AMBER)

    y = section(b, y, "④ find_cost_for_ref：三种情况")
    y = rows_card(b, y, [
        ("覆盖索引", "index_scan_cost(keyno, 1, rows)"),
        ("聚簇主键", "read_cost(keyno, 1, rows)"),
        ("普通二级索引", "min(page_read_cost, worst_seeks)"),
    ], color=BLUE)

    y = section(b, y, "⑤ ICP：把条件下推到回表之前")
    y = step(b, y, "idx_cond_push", "优化器下推条件", TEAL)
    y = step(b, y, "innobase_index_cond", "引擎评估：MATCH / NO_MATCH", TEAL)
    y = step(b, y, "row_search_idx_cond_check", "不满足 → 不回表", TEAL, arrow_next=False)

    y = section(b, y, "⑥ MRR：主键先排序，再批量回表")
    y = card(b, y, ["启用：mrr=on · 非覆盖 / 非排序输出",
                    "非聚簇主键 · 非临时表",
                    "mrr_cost_based：表 > Buffer 且 rows > 50",
                    "否则用默认实现",
                    "ha_innobase 走 m_ds_mrr：区间主键缓冲 → 排序 → 批量回表"], color=TEAL)

    y = section(b, y, "⑦ 为什么会选错，以及怎么修")
    y = rows_card(b, y, [
        ("统计采样偏差（默认 20 页）", "→ EXPLAIN ANALYZE 看实际行数"),
        ("变更 < 10% 不自动重算", "→ ANALYZE TABLE（或直方图）"),
        ("eq_range_index_dive_limit = 200", "→ 改写 SQL / 拆分大 IN"),
        ("成本常量不贴合硬件", "→ optimizer_switch / 优化器提示"),
        ("隐式转换 / 函数（M6）", "→ FORCE INDEX（最后手段）"),
    ], color=RED)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-optimizer.png", FIG_DIR / "web" / "fig1-optimizer.jpg")
