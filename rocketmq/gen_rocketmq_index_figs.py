#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RocketMQ 索引页配图（手机版）：9 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, RED, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("模型与存储", "队列模型 + 共享日志", TEAL, [
            ("① 队列而不是分区", "MessageQueue · 20B 索引"),
            ("② CommitLog 与 CQ", "写一份 · 读两份"),
        ]),
        ("生产与消费", "发送、拉取、顺序、重试", BLUE, [
            ("③ 生产者发送与路由", "SYNC/ASYNC/ONEWAY · 30s 路由"),
            ("④ Push 消费与长轮询", "拉 + 挂起 15s"),
            ("⑤ 顺序与重试死信", "队列锁 · %RETRY%/%DLQ%"),
        ]),
        ("高级特性", "事务与延迟", AMBER, [
            ("⑥ 事务消息", "半消息 + 本地事务 + 回查"),
            ("⑦ 延迟消息与定时", "18 级 · TimerWheel"),
        ]),
        ("集群与治理", "路由与高可用", PURPLE, [
            ("⑧ NameServer 与高可用", "五张表 · 注册 30s · 扫描 5s · 2min"),
        ]),
        ("横向对比", "读完两套源码之后", RED, [
            ("⑨ Kafka vs RocketMQ", "分区日志 vs 队列 + 索引"),
        ]),
    ]
    return knowledge_map(
        "RocketMQ 子系列 9 篇",
        ["按主题分组：模型与存储 → 生产与消费", "→ 高级特性 → 集群治理 → 横向对比"],
        groups,
        ["源码版本：Apache RocketMQ 5.2.0（tag rocketmq-all-5.2.0）",
         "9 篇 + 索引",
         "阅读顺序：① → ② → ③ → ④ → ⑤ → ⑥ → ⑦ → ⑧ → ⑨，可跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/rocketmq-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
