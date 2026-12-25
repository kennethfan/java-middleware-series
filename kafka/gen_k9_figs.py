#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K9 内容配图（手机版）：lag 排查闭环、消费延迟链路与 rebalance 风暴。"""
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


def fig2():
    b, y = header("图 2 · 一条消息的消费延迟链路", "从生产到提交，慢在哪一段",
                  ["lag 只是末端结果", "fetch、poll、process、commit 是不同阶段"])

    y = section(b, y, "① 生产与存储")
    y = step(b, y, "producer → broker", "生产速率 / LEO 增长", BLUE)
    y = step(b, y, "副本复制", "ISR 与 fetch 延迟（K7）", BLUE)

    y = section(b, y, "② 消费抓取")
    y = step(b, y, "consumer fetch", "fetch.min.bytes / max.bytes / partition bytes", TEAL)
    y = step(b, y, "FetchBuffer", "按 fetch 参数缓存；应用还没看到", TEAL)
    y = step(b, y, "poll 返回", "max.poll.records 限制每次拿多少", TEAL)

    y = section(b, y, "③ 处理与提交")
    y = step(b, y, "业务处理", "p99；不在 Kafka 指标里", AMBER)
    y = step(b, y, "commit offset", "lag = LEO - committed offset", AMBER)
    y = step(b, y, "下一次 poll", "超过 max.poll.interval 就离组", AMBER, arrow_next=False)

    y = section(b, y, "④ 每一段的观测点")
    y = card(b, y, ["fetch-latency-avg / fetch-size-avg / fetch-rate",
                    "records-consumed-rate 对比生产速率",
                    "records-lag-max 比平均更容易发现热点",
                    "业务 p99 / commit-latency-avg"], color=BLUE)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · rebalance 风暴的恶性循环", "慢处理如何把自己越推越深",
                  ["每一圈都消耗处理时间", "打断链条的关键在入口"])

    y = section(b, y, "① 循环")
    y = step(b, y, "一批 500 条", "max.poll.records 默认 500", RED)
    y = step(b, y, "处理 > max.poll.interval", "单批耗时超过 300s", RED)
    y = step(b, y, "consumer leaves group", "poll timeout has expired", RED)
    y = step(b, y, "rebalance", "分区重新分配，暂停消费", RED)
    y = step(b, y, "从 committed offset 重放", "重复消费，积压继续", RED)
    y = step(b, y, "下一批更慢", "lag 更大，再次超时", RED, arrow_next=False)
    y = card(b, y, ["循环回到第一步：重放让下一批更慢",
                    "在风暴中，调大超时只是延长每一圈的时间"], color=AMBER)

    y = section(b, y, "② 打断点")
    y = step(b, y, "调到入口：max.poll.records", "让单批在 interval 内完成", TEAL)
    y = step(b, y, "调大 max.poll.interval", "给慢处理更多时间，但故障发现更晚", TEAL)
    y = step(b, y, "增加消费者 / 分区", "提升总处理能力，注意 key 顺序", TEAL)
    y = step(b, y, "静态成员 / Cooperative", "减少非必要 rebalance", TEAL, arrow_next=False)

    y = section(b, y, "③ 原则")
    y = card(b, y, ["先让单批在期限内完成，再谈总吞吐",
                    "优化业务本身；参数只能改变边界，不能增加算力"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-lag"),
                                    (fig2, "fig2-consume-latency-path"),
                                    (fig3, "fig3-rebalance-storm")), 1):
        svg_path = Path(f"/tmp/kafka-k9-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
