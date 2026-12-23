#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Kafka 索引页配图（手机版）：10 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, RED, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("存储与读路径", "日志为什么快", TEAL, [
            ("① 日志而不是队列", "61B 批头 · 顺序写"),
            ("② 稀疏索引与零拷贝", "8B 条目 · sendfile"),
        ]),
        ("生产端", "消息怎么攒批、怎么可靠", BLUE, [
            ("③ Producer.send", "两线程 · RecordAccumulator"),
            ("④ 幂等与事务", "PID+seq · marker · read_committed"),
        ]),
        ("消费端", "谁来消费、消费到哪、为什么慢", AMBER, [
            ("⑤ 消费者组与 rebalance", "JoinGroup · 分配 · SyncGroup"),
            ("⑥ 位移提交与消费语义", "position · at-least-once"),
            ("⑨ 消费积压排查", "lag 三形态 · 六步 · 参数闭环"),
        ]),
        ("一致性与元数据", "副本与集群的大脑", RED, [
            ("⑦ ISR / HW / Leader Epoch", "HW=min(ISR LEO) · 精确截断"),
            ("⑧ Controller 与元数据", "ZK 临时节点 → KRaft 日志"),
        ]),
        ("调优实战", "把机制收成一张地图", PURPLE, [
            ("⑩ 调优与监控", "吞吐/延迟/可靠性三角 · JMX · 压测"),
        ]),
    ]
    return knowledge_map(
        "Kafka 子系列 10 篇",
        ["按主题分组：存储 → 生产 → 消费", "→ 一致性 → 调优"],
        groups,
        ["源码版本：Apache Kafka 3.7.0（tag 3.7.0），10 篇 + 索引",
         "阅读顺序：① → ② → ③ → ④ → ⑤ → ⑥ → ⑦ → ⑧ → ⑨ → ⑩",
         "也可按主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
