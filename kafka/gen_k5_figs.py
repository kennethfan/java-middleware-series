#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K5 内容配图（手机版）：rebalance 协议、状态机、策略与默认值。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-消费者组与rebalance-figs"


def fig1():
    b, y = header("图 1 · Kafka 消费者组", "rebalance：谁消费哪个分区",
                  ["中心化协调器", "JoinGroup 收订阅，leader 分配，SyncGroup 下发"])

    y = section(b, y, "① 三步协议")
    y = step(b, y, "JoinGroup", "上报订阅、等成员到齐、选 leader", BLUE)
    y = step(b, y, "leader 分配", "按分配策略算出每个成员的分区", BLUE)
    y = step(b, y, "SyncGroup", "leader 上报 → 协调器下发", BLUE, arrow_next=False)

    y = section(b, y, "② 组状态机（GroupMetadata）")
    y = card(b, y, ["Empty：无成员",
                    "PreparingRebalance：等成员加入",
                    "CompletingRebalance：等 leader 分配",
                    "Stable：正常消费"], color=TEAL)
    y = card(b, y, ["Stable --(新成员 / 离组 / 心跳超时 / 订阅或分区变化)-->",
                    "PreparingRebalance",
                    "另有 Dead 终态；generationId 每次成功 rebalance 递增"], color=AMBER)

    y = section(b, y, "③ 触发 rebalance 的原因")
    y = card(b, y, ["成员加入 / 离开 / 心跳超时",
                    "订阅变化 · metadata 变化（分区数）· max.poll 超时",
                    "空组首次加入有 group.initial.rebalance.delay.ms（3s）"], color=AMBER)

    y = section(b, y, "④ 关键默认值")
    y = card(b, y, ["session.timeout.ms = 45000 · heartbeat.interval.ms = 3000",
                    "max.poll.interval.ms = 300000",
                    "group.initial.rebalance.delay.ms = 3000",
                    "__consumer_offsets = 50 分区"], color=BLUE)

    y = section(b, y, "⑤ 分配策略")
    y = rows_card(b, y, [
        ("RangeAssignor", "按 topic 连续区间，简单但不一定均匀"),
        ("RoundRobinAssignor", "所有分区轮询，更均匀"),
        ("StickyAssignor", "尽量保持原分配，减少抖动"),
        ("CooperativeStickyAssignor", "粘性 + 增量（先 revoke 再 assign）"),
    ], color=PURPLE, title_size=15.5, desc_size=13.5)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-rebalance.png", FIG_DIR / "web" / "fig1-rebalance.jpg")
