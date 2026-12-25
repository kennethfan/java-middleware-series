#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M5 内容配图（手机版）：优化器为什么选错索引。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header, render,  # noqa: E402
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


def fig2():
    b, y = header("图 2 · 选索引的端到端流程", "条件 → 候选 → 估算 → 成本 → 计划",
                  ["输入：WHERE 条件、索引、统计、成本常量", "输出：成本最小的 AccessPath"])

    y = section(b, y, "① 生成候选")
    y = step(b, y, "test_quick_select", "范围条件变候选区间；否则剩 ref/scan", BLUE)
    y = step(b, y, "find_best_ref", "枚举 ref：覆盖 / 聚簇 / 二级索引", BLUE, arrow_next=False)

    y = section(b, y, "② 估行数")
    y = step(b, y, "records_in_range / dive", "少量等值逐个估；大 IN 退化为统计", TEAL)
    y = step(b, y, "两张统计表", "采样页得到每个索引前缀的 cardinality", TEAL, arrow_next=False)

    y = section(b, y, "③ 算成本并比较")
    y = step(b, y, "page_read_cost", "按内存比例拆 IO；再叠 CPU 评估", PURPLE)
    y = step(b, y, "best_access_path", "ref / range / scan 取成本最小", PURPLE,
             arrow_next=False)

    y = card(b, y, ["索引成本更低 → 选索引访问",
                    "全表扫描成本更低 → 选 scan",
                    "候选都失效（条件写法）→ 只剩 scan"], title="最终选择", color=AMBER)
    y = footer_box(b, y, ["rows 是估算值；实际行数看 EXPLAIN ANALYZE",
                          "候选、估算、成本三者任一失真都会选错"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 统计/成本失真与修复顺序", "先确认选错，再改输入",
                  ["五个失真点：采样、重算、退化、常量、条件", "修复顺序：证据 → 统计 → SQL → hint"])

    y = section(b, y, "① 会带偏决策的五处")
    y = rows_card(b, y, [
        ("采样偏差", "默认 20 页 / 临时 8 页，长尾可能没抽到"),
        ("统计过期", "变更 < 10% 不自动重算；间隔 ≥ 10s"),
        ("估算退化", "等值范围 ≥ 200：index dive 改用统计"),
        ("成本不贴合", "1.0 / 0.25 是相对权重，不感知 SSD"),
        ("条件写法", "函数 / 隐式转换让候选消失（M6）"),
    ], color=RED)

    y = section(b, y, "② 修复顺序")
    y = step(b, y, "EXPLAIN ANALYZE", "先确认 rows 偏差与实际耗时", TEAL)
    y = step(b, y, "optimizer_trace", "看候选、区间与成本比较", TEAL)
    y = step(b, y, "ANALYZE TABLE / 直方图", "重建统计后再看计划", TEAL)
    y = step(b, y, "改写 SQL / 调开关", "仍不行才考虑索引提示", TEAL, arrow_next=False)

    y = footer_box(b, y, ["FORCE INDEX 只冻结当前数据分布，数据变了要复查",
                          "修复后仍要用 EXPLAIN ANALYZE 验证实际耗时"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-optimizer", fig1), ("fig2-select-flow", fig2),
                     ("fig3-error-boundary", fig3)):
        svg_path = Path(f"/tmp/m5-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
