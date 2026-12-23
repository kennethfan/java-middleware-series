#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K9 内容配图（手机版）：lag 排查闭环。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, RED, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-消费积压排查-figs"


def fig1():
    b, y = header("图 1 · Kafka 消费积压", "Lag 在涨，先从哪查起",
                  ["lag 是结果，不是原因", "沿「协调 → 抓取 → 处理 → 生产」逐段排除"])

    y = section(b, y, "① lag 是什么")
    y = card(b, y, ["lag = LEO（分区末尾）- committed offset",
                    "单位是「条」，不是时间",
                    "按分区看比看总量有用",
                    "不动不等于没事（可能卡死）",
                    "kafka-consumer-groups.sh --describe --group xxx"], color=BLUE)

    y = section(b, y, "② 一次 poll 的耗时构成")
    y = step(b, y, "updateAssignmentMetadata", "等元数据 / rebalance", BLUE)
    y = step(b, y, "pollForFetches", "发 fetch、等响应", BLUE)
    y = step(b, y, "FetchCollector", "取 ≤ max.poll.records", BLUE)
    y = step(b, y, "业务处理", "不在 poll 里，但决定下次 poll 时间", AMBER, arrow_next=False)

    y = section(b, y, "③ 三种积压形态")
    y = rows_card(b, y, [
        ("整体涨", "消费能力不够 / 消费者挂了"),
        ("个别分区涨", "key 热点、分区倾斜"),
        ("涨涨落落", "rebalance 风暴、重复消费"),
    ], color=RED)

    y = section(b, y, "④ 排查六步")
    y = card(b, y, ["① --describe 看各分区 lag",
                    "② 是否频繁 rebalance",
                    "③ 并行度：消费者 ≤ 分区数？key 倾斜？",
                    "④ fetch 链路：fetch-latency / fetch-size",
                    "⑤ 生产速率 vs 消费速率",
                    "⑥ 业务处理耗时（应用埋点）",
                    "先判形态，再逐段排除，最后落到参数"], color=TEAL)

    y = section(b, y, "⑤ 参数闭环")
    y = card(b, y, ["poll 超时 → 调小 max.poll.records",
                    "单批确实长 → 调大 max.poll.interval.ms",
                    "频繁 rebalance → session.timeout.ms",
                    "静态成员 / CooperativeStickyAssignor",
                    "fetch 太频繁 → fetch.min.bytes",
                    "抓取量小 → max.partition.fetch.bytes",
                    "并行度不够 → 加消费者 / 加分区（注意 key 顺序）"], color=AMBER)

    y = section(b, y, "⑥ 关键默认值")
    y = card(b, y, ["max.poll.records = 500",
                    "max.poll.interval.ms = 300000",
                    "fetch.min.bytes = 1 · fetch.max.wait.ms = 500"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-lag.png", FIG_DIR / "web" / "fig1-lag.jpg")
