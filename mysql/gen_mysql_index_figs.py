#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 MySQL 索引页配图（手机版）：12 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, RED, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("存储与索引", "页 · B+ 树 · 两个旁路", TEAL, [
            ("① 页结构", "16KB 的 7 段"),
            ("② B+ 树与聚簇索引", "回表 · 最左前缀"),
            ("③ change buffer 与 AHI", "写旁路 / 读旁路"),
        ]),
        ("SQL 与优化", "执行链路与优化器", BLUE, [
            ("④ SQL 执行全流程", "迭代器 + AccessPath"),
            ("⑤ 优化器选错索引", "统计 · 成本 · ICP/MRR"),
            ("⑥ 索引失效十种场景", "硬失效 vs 软失效"),
        ]),
        ("事务与日志", "持久性与可见性", AMBER, [
            ("⑦ 三种日志", "redo / undo / binlog · 2PC"),
            ("⑧ MVCC 与 ReadView", "m_ids + undo 链"),
        ]),
        ("锁与并发", "模式与加锁范围", PURPLE, [
            ("⑨ 锁体系", "5 模式 · 兼容矩阵 · 隐式锁"),
            ("⑩ next-key lock", "RR 防幻读 · 插入意向锁"),
        ]),
        ("复制与高可用", "高可用与扩展", RED, [
            ("⑪ 主从复制", "三线程 · 半同步 · GTID"),
            ("⑫ MGR 与分库分表", "多数派 · 认证 · 分片"),
        ]),
    ]
    return knowledge_map(
        "MySQL 子系列 12 篇",
        ["存储与索引 → SQL 与优化 → 事务与日志", "→ 锁与并发 → 复制与高可用"],
        groups,
        ["源码版本：MySQL 8.0.40（tag mysql-8.0.40），12 篇 + 索引",
         "阅读顺序：① → ② → … → ⑫，也可按主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/mysql-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
