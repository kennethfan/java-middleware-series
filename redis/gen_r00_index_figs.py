#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Redis 索引页配图（手机版）：12 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, RED, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("基础与数据结构", "先理解谁在执行、数据怎么存", TEAL, [
            ("① 单线程模型", "aeMain · epoll"),
            ("② SDS 与编码", "四种活法 · 44B"),
            ("③ dict 与 rehash", "双表 · 渐进迁移"),
            ("⑥ 跳表与 quicklist", "5 种类型的底层"),
        ]),
        ("持久化", "数据怎么落盘、怎么恢复", BLUE, [
            ("④ RDB 持久化", "fork · COW · RDB11"),
            ("⑦ AOF 持久化", "everysec · rewrite"),
        ]),
        ("内存与并发语义", "什么时候删数据、命令怎么隔离", AMBER, [
            ("⑧ 过期与淘汰", "TTL 过期 vs maxmemory 淘汰"),
            ("⑨ 事务与 Lua", "MULTI · EVAL · Pipeline"),
        ]),
        ("高可用与分布式", "数据冗余、自动切换、分片", RED, [
            ("⑩ 主从复制", "PSYNC · replid"),
            ("⑪ 哨兵 Sentinel", "quorum · 选举"),
            ("⑤ Cluster 集群", "16384 槽 · gossip"),
        ]),
        ("消息队列与缓存", "轻量 MQ 与线上缓存问题", PURPLE, [
            ("⑫ Stream 与缓存三兄弟", "PEL · 穿透/击穿/雪崩"),
        ]),
    ]
    return knowledge_map(
        "Redis 子系列 12 篇",
        ["按主题分组：基础结构 → 持久化", "→ 内存并发 → 高可用 → 消息与缓存"],
        groups,
        ["源码版本：Redis 7.2.0（tag 2962227），12 篇 + 导读 + 索引",
         "文件命名：前缀≠篇号（04-跳表=⑥，11-Cluster=⑤）"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
