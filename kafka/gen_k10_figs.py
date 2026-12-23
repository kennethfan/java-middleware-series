#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K10 内容配图（手机版）：吞吐/延迟/可靠性三角与监控。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-调优与监控-figs"


def fig1():
    b, y = header("图 1 · Kafka 调优", "吞吐、延迟与可靠性三角",
                  ["没有全都最好的配置", "每次调参都是在三角上移动"])

    y = section(b, y, "① 三角：每个参数都在一边上移动")
    y = card(b, y, ["吞吐：批量 · 压缩 · 顺序写",
                    "延迟：linger · fetch wait · 业务",
                    "可靠性：acks=all · minISR · 多副本",
                    "linger↑ → 延迟↑；acks=all → 延迟/成本↑",
                    "小批 / 短 wait → 吞吐↓",
                    "第一步：确认业务更在意哪一个"], color=BLUE)

    y = section(b, y, "② 三套典型配置（方向，具体数值要压测）")
    y = card(b, y, ["吞吐优先：batch 64KB~256KB · linger 5~20ms",
                    "延迟优先：batch 16KB · linger 0",
                    "可靠性优先：batch 32KB~64KB",
                    "事务 + read_committed"], color=AMBER)

    y = section(b, y, "③ 关键监控：先看哪里")
    y = card(b, y, ["Broker：UnderReplicatedPartitions",
                    "UnderMinIsrPartitionCount · ActiveControllerCount = 1",
                    "Producer：batch-size-avg · record-error-rate",
                    "bufferpool-wait-time · request-latency-avg",
                    "Consumer：records-lag-max · records-consumed-rate",
                    "fetch-latency-avg · rebalance-rate-per-hour"], color=TEAL)

    y = section(b, y, "④ 调优闭环")
    y = step(b, y, "量基线", "先有数据", PURPLE)
    y = step(b, y, "找瓶颈", "只改一处", PURPLE)
    y = step(b, y, "观测", "p99 / 吞吐 / 错误率", PURPLE)
    y = step(b, y, "留回滚", "不要一次改十个参数", PURPLE, arrow_next=False)

    b.append(txt(M, y - 2, "acks=all 要配合 min.insync.replicas + unclean=false",
                 14.5, INK, "600"))
    b.append(txt(M, y + 20, "+ 复制因子，才真正不丢", 14.5, INK, "600"))
    y += 44

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k10-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-tuning.png", FIG_DIR / "web" / "fig1-tuning.jpg")
