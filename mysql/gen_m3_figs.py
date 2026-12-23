#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M3 内容配图（手机版）：change buffer 与 AHI。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-changebuffer与AHI-figs"


def fig1():
    b, y = header("图 1 · change buffer 与 AHI", "两个旁路：一个写，一个读",
                  ["写二级索引没命中内存 → change buffer", "高频查询不想走树 → AHI"])

    y = section(b, y, "① 一句话")
    y = card(b, y, ["change buffer（写旁路）：页不在 BP",
                    "→ 记到 ibuf B-tree，页读入时 merge",
                    "AHI（读旁路）：高频查找",
                    "→ 哈希缓存前缀 → 记录，命中后校验"], color=BLUE)

    y = section(b, y, "② change buffer 的写路径")
    y = step(b, y, "写二级索引", "insert / delete-mark / purge", BLUE)
    y = step(b, y, "目标页在 BP？", "在：直接改页", BLUE)
    y = step(b, y, "不在：ibuf_insert", "记到 ibuf B-tree", BLUE)
    y = step(b, y, "页读入：merge", "ibuf_merge_or_delete_for_page", TEAL, arrow_next=False)

    y = section(b, y, "③ ibuf_should_try：什么时候能缓冲")
    y = card(b, y, ["非聚簇 · 非空间 · 非降序",
                    "唯一二级索引 insert 不缓冲（delete/purge 可）",
                    "change_buffering≠none · max_size≠0 · quiesce==NONE",
                    "srv_force_recovery < SRV_FORCE_NO_IBUF_MERGE（=4）"], color=AMBER)

    y = section(b, y, "④ merge 与容量阈值")
    y = card(b, y, ["size ≥ max_size → 非同步收缩",
                    "+5 → 同步收缩；+10 → 停止插入",
                    "页读入 → ibuf_merge_or_delete_for_page",
                    "后台 ibuf_contract：一次最多 8 页合并",
                    "ibuf bitmap：每页 2 bit（0..3）"], color=TEAL)

    y = section(b, y, "⑤ AHI：什么时候建、哈希什么")
    y = card(b, y, ["hash_analysis > 17（BTR_SEARCH_HASH_ANALYSIS）",
                    "n_hash_potential ≥ 100 且 n_hash_helps > 记录数/16",
                    "哈希键：索引前缀 → dtuple_hash(..., seed)",
                    "统计在 index->search_info；8 个分区",
                    "项挂在 block->ahi"], color=BLUE)

    y = section(b, y, "⑥ AHI 命中：只是「猜测」，要校验")
    y = step(b, y, "dtuple_hash", "算前缀哈希", TEAL)
    y = step(b, y, "ha_search_and_", "哈希表取记录", TEAL)
    y = step(b, y, "buf_block_from_ahi", "记录 → 页", TEAL)
    y = step(b, y, "btr_cur_position", "+ check_guess 校验", TEAL, arrow_next=False)

    y = section(b, y, "⑦ 默认值与边界")
    y = card(b, y, ["innodb_change_buffering = all",
                    "innodb_change_buffer_max_size = 25（0–50）",
                    "innodb_adaptive_hash_index = ON",
                    "innodb_adaptive_hash_index_parts = 8（1–512）",
                    "边界：唯一二级索引写入不能 buffer；范围扫描 AHI 无益"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ibuf-ahi.png", FIG_DIR / "web" / "fig1-ibuf-ahi.jpg")
