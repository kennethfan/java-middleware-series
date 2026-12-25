#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ1 内容配图（手机版）：队列模型与 Kafka 分区模型对照。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 3 · 从发送到消费的队列路径", "队列在两条路径上的角色",
                  ["生产者按路由选队列 → 写共享 CommitLog",
                   "消费者按队列分配 → 查索引读数据"])

    y = section(b, y, "① 生产者：路由展开成队列，再选一个")
    y = step(b, y, "TopicRouteData", "从 NameServer 拉路由（broker × 队列）", TEAL)
    y = step(b, y, "展开 MessageQueue", "topic + brokerName + queueId", TEAL)
    y = step(b, y, "selectOneMessageQueue", "轮询 + lastBrokerName 故障规避", TEAL)
    y = step(b, y, "写 CommitLog", "队列只是路由单位，不是独立日志", TEAL, arrow_next=False)

    y = section(b, y, "② 存储：写入与索引异步解耦")
    y = step(b, y, "CommitLog.append", "顺序追加 1GB/文件，返回即写成功", BLUE)
    y = step(b, y, "后台分发", "ReputMessageService 按物理偏移扫描", BLUE)
    y = step(b, y, "ConsumeQueue", "每队列 20B 索引指向 CommitLog", BLUE, arrow_next=False)
    y = card(b, y, ["写成功 ≠ 立刻可消费：索引由后台线程异步构建",
                    "分发落后看 dispatchBehindBytes"], color=AMBER)

    y = section(b, y, "③ 消费者：按队列分配，再按队列读")
    y = step(b, y, "Rebalance", "8 队列 / 3 消费者 → 3 / 3 / 2", PURPLE)
    y = step(b, y, "持有队列进度", "每个队列一个 offset（CLUSTERING 存 broker）", PURPLE)
    y = step(b, y, "查 ConsumeQueue", "queueOffset → 20B 索引", PURPLE)
    y = step(b, y, "读 CommitLog", "物理偏移 → 消息体，消费后提交进度", PURPLE, arrow_next=False)

    y = card(b, y, ["一条主线：队列负责路由与分配，共享 CommitLog 负责存数据",
                    "并行度上限 = Topic 队列总数（CLUSTERING）"], color=BLUE)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 2 · 队列分配与边界决策", "MessageQueue 与消费并行度",
                  ["CLUSTERING 下队列决定并行度上限",
                   "边界：消费者多、顺序消息、读写队列不一致"])

    y = section(b, y, "① MessageQueue 只带三个字段")
    y = card(b, y, ["topic：逻辑名称",
                    "brokerName：所在 broker",
                    "queueId：该 broker 内的队列编号",
                    "ConsumerGroup 按队列把消费任务分给成员"], color=BLUE)

    y = section(b, y, "② 一个分配例子：8 队列、3 消费者")
    y = rows_card(b, y, [
        ("消费者 A", "队列 0,1,2（连续区间）"),
        ("消费者 B", "队列 3,4,5（连续区间）"),
        ("消费者 C", "队列 6,7（余数分给靠前的成员）"),
    ], color=TEAL, desc_size=13.5, row_h=44)

    y = section(b, y, "③ 边界与失败决策")
    y = rows_card(b, y, [
        ("消费者数 > 队列数", "多出的消费者分不到队列，只能空闲"),
        ("顺序消息", "同一 key 固定同一队列；全局有序只能 1 队列"),
        ("读写队列不一致", "扩容时先加写队列；读队列暂不变，注意差异"),
        ("故障规避", "重试带 lastBrokerName，跳过刚失败的 broker"),
        ("广播模式", "每个消费者都消费全量队列，不做队列分配"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = section(b, y, "④ 队列数取舍")
    y = card(b, y, ["太少 → 消费者空闲、吞吐上不去",
                    "太多 → Rebalance 管理更多队列、消费线程更多",
                    "经验：目标 TPS / 单消费者 TPS，再结合 broker 数均分"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, (fn, name) in enumerate(((fig1, "fig1-queue"),
                                    (fig3, "fig2-allocate"),
                                    (fig2, "fig3-flow")), 1):
        svg_path = Path(f"/tmp/rq1-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
