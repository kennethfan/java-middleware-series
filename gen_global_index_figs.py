#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成全局索引页配图（手机版）：12 个子系列的知识地图。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

FIG_DIR = ROOT / "00-索引-figs"


def fig1():
    groups = [
        ("缓存、消息与数据库 · 4 个系列", "Redis · Kafka · RocketMQ · MySQL", BLUE, [
            ("Redis · 12 篇", "3.86 万字 · 5+7 篇 · 单线程/数据结构/集群"),
            ("Kafka · 10 篇", "2.76 万字 · 5+5 篇 · 日志/零拷贝/ISR/Controller"),
            ("RocketMQ · 9 篇", "2.44 万字 · 5+4 篇 · 队列/事务/延迟/NameServer"),
            ("MySQL · 12 篇", "3.66 万字 · 5+7 篇 · B+树/执行/日志/MVCC/锁/复制"),
        ]),
        ("检索、协调、宽表、配置与 RPC · 6 个系列", "Elasticsearch · ZooKeeper · HBase · Nacos · Apollo · Dubbo", TEAL, [
            ("Elasticsearch · 10 篇", "3.19 万字 · 5+5 篇 · 倒排/分片/查询/聚合/选主"),
            ("ZooKeeper · 7 篇", "2.52 万字 · 5+2 篇 · ZNode/Watcher/Zab/选主/锁/运维"),
            ("HBase · 8 篇", "4.08 万字 · 5+3 篇 · 写读/Compaction/SCP/MVCC/RowKey/调优"),
            ("Nacos · 8 篇", "4.24 万字 · 5+3 篇 · 发现/Distro/Raft/配置/灰度/迁移"),
            ("Apollo · 7 篇", "4.32 万字 · 5+2 篇 · Release/长轮询/灰度/权限/HA"),
            ("Dubbo · 10 篇", "5.68 万字 · 5+5 篇 · URL/SPI/协议/序列化/治理"),
        ]),
        ("待完成 · 2 个系列 · 18 篇", "MyBatis → Spring", PURPLE, [
            ("MyBatis · 6 篇", "规划 5+1 篇 · Mapper/Executor/缓存/插件"),
            ("Spring · 12 篇", "规划 5+7 篇 · IoC/AOP/事务/传播/MVC/Boot"),
        ]),
    ]
    return knowledge_map(
        "全局索引 · 12 个子系列",
        ["已完成 10/12 系列 · 93/111 篇 · 36.75 万字",
         "每个子系列只保留一个入口：00-索引.html"],
        groups,
        ["合计：已完成 10/12 系列 · 93/111 篇（83.8%）",
         "已交付约 36.75 万字 · 1840 张代码截图",
         "下一步：MyBatis（6 篇）"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/global-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
