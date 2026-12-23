#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ1 内容配图（手机版）：队列模型与 Kafka 分区模型对照。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-队列模型-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 队列模型", "队列，而不是分区",
                  ["MessageQueue = (topic, brokerName, queueId)", "路由和分配的单位，不是独立日志"])

    y = section(b, y, "① 模型：Topic → MessageQueue")
    y = card(b, y, ["Topic → brokerA-Q0 / brokerA-Q1",
                    "brokerB-Q0 / brokerB-Q1",
                    "CLUSTERING（默认）：每个队列只被组内一个消费者消费",
                    "BROADCASTING：每个消费者都收全量"], color=BLUE)

    y = section(b, y, "② 队列共享一份 CommitLog（存储分离）")
    y = card(b, y, ["CommitLog（全 broker 共享）：顺序追加 · 单文件 1GB",
                    "ConsumeQueue（每队列一份）：20B",
                    "offset(8) + size(4) + tagHash(8)",
                    "队列只是索引 —— 可以不心疼地把队列数设大"], color=TEAL)

    y = section(b, y, "③ 对照：Kafka 的 Partition 是「独立日志」")
    y = card(b, y, ["Partition 0 / 1 / 2 各有 .log / .index",
                    "每个分区有日志、索引、ISR、leader epoch",
                    "分片数增长时，文件与元数据也增长"], color=BLUE)

    y = section(b, y, "④ 两种「分片」的差别")
    y = rows_card(b, y, [
        ("物理存储", "RocketMQ：共享日志 + 20B 索引；Kafka：分区独立文件"),
        ("副本", "RocketMQ：broker 级主从；Kafka：分区级 ISR"),
        ("顺序与并行", "都是队列/分区内有序；并行度 ≤ 数量"),
        ("消费进度", "RocketMQ：broker OffsetManager；Kafka：__consumer_offsets"),
    ], color=AMBER, desc_size=13.5)

    y = section(b, y, "⑤ 默认值")
    y = card(b, y, ["TopicConfig: read/writeQueueNums = 16",
                    "BrokerConfig: defaultTopicQueueNums = 8",
                    "DefaultMQProducer: defaultTopicQueueNums = 4",
                    "ConsumeQueue: CQ_STORE_UNIT_SIZE = 20"], color=TEAL)

    y = card(b, y, ["核心差异：Kafka 分区是物理日志",
                    "RocketMQ 队列是逻辑索引——可以更轻更多"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/rq1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-queue.png", FIG_DIR / "web" / "fig1-queue.jpg")
