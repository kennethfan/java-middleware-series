#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M3 内容配图（手机版）：change buffer 与 AHI。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, footer_box, header, render,  # noqa: E402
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


def fig2():
    b, y = header("图 2 · 二级索引写的 change buffer 旁路", "目标页不在内存，才先记下来",
                  ["输入：二级索引 insert / delete-mark", "输出：直接改页，或先记 ibuf 再 merge"])

    y = section(b, y, "① 先看目标页在不在池里")
    y = step(b, y, "btr_cur_search_to_nth_level", "定位二级索引叶子页", BLUE)
    y = step(b, y, "页在 Buffer Pool？", "命中 → 直接改页，不走旁路", BLUE, arrow_next=False)

    y = section(b, y, "② 不在池：ibuf_should_try 判断")
    y = card(b, y, ["非聚簇、非空间、无降序索引",
                    "非唯一二级索引（除非 delete/purge）",
                    "表不在 quiesce；buffering≠none",
                    "max_size≠0；非字典空间",
                    "force_recovery < NO_IBUF_MERGE"], title="全部满足才缓冲", color=AMBER)

    y = section(b, y, "③ 写入 ibuf 与容量边界")
    y = step(b, y, "ibuf_insert", "把 op + (space, page_no) 写入 ibuf B-tree", TEAL)
    y = step(b, y, "超 max+0 / +5 / +10", "非同步收缩 / 同步收缩 / 拒绝本次插入", RED)
    y = step(b, y, "页读入或后台收缩", "ibuf_merge_or_delete_for_page 应用并删除", TEAL,
             arrow_next=False)

    y = footer_box(b, y, ["条件不满足 → 退回正常读页路径",
                          "唯一二级索引 insert 必须先读页校验唯一性",
                          "页在池时改页，change buffer 只是延迟暂存"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · AHI 的建立、命中与失效", "按页缓存；命中后仍要校验",
                  ["输入：等值查询；输出：快路径记录 / 回退树", "状态由索引统计与页变化共同驱动"])

    y = section(b, y, "① 四个状态")
    y = card(b, y, ["未建：每次查找走 B+ 树，累计 potential",
                    "分析中：hash_analysis > 17 开始统计收益",
                    "已建：页级哈希表，等值查询可直接猜",
                    "失效：页修改/换出，删除哈希项或重建"], title="AHI 生命周期", color=BLUE)

    y = section(b, y, "② 建立与命中判定")
    y = step(b, y, "n_hash_potential ≥ 100", "且页 n_hash_helps > 记录数 / 16", TEAL)
    y = step(b, y, "dtuple_hash(前缀)", "prefix_info 的 n_fields / n_bytes", TEAL)
    y = step(b, y, "ha_search_and_get_data", "取记录 → block → 定位游标", TEAL)
    y = step(b, y, "btr_search_check_guess", "回页内比较；失败回退 B+ 树", TEAL,
             arrow_next=False)

    y = footer_box(b, y, ["范围扫描 / 全表扫描：哈希无益，仍走树",
                          "页被换出 Buffer Pool：哈希项随之消失",
                          "高并发 latch 竞争明显时可关闭 AHI"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-ibuf-ahi", fig1), ("fig2-write-path", fig2),
                     ("fig3-ahi-lifecycle", fig3)):
        svg_path = Path(f"/tmp/m3-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
