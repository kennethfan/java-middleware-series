#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K3 内容配图（手机版）：Producer 两线程流水线与默认值。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-Producer.send的完整旅程-figs"


def fig1():
    b, y = header("图 1 · Kafka Producer", "一条消息的两线程生产线",
                  ["用户线程只管进队列", "Sender 线程负责攒批、发送、重试和回调"])

    y = section(b, y, "① 用户线程：send 的五步")
    y = step(b, y, "send()", "拦截器；waitOnMetadata 可能阻塞最多 max.block.ms", BLUE)
    y = step(b, y, "serialize()", "序列化 key / value", BLUE)
    y = step(b, y, "partition()", "分区器选分区", BLUE)
    y = step(b, y, "append()", "写入 ProducerBatch", BLUE, arrow_next=False)

    y = section(b, y, "② 缓冲：按分区组织的批次队列")
    y = card(b, y, ["topic-partition → Deque<ProducerBatch>",
                    "队尾收新消息，队头发送中",
                    "ProducerBatch = MemoryRecordsBuilder + Thunks",
                    "BufferPool：总预算 buffer.memory（32MB）",
                    "按 batch.size（16KB）粒度复用"], color=TEAL)

    y = section(b, y, "③ 什么时候可以发：batchReady")
    y = card(b, y, ["full || waitedTimeMs >= lingerMs",
                    "|| exhausted || closed / flushInProgress",
                    "linger.ms=0 时 expired 恒为真：马上可发",
                    "批量效果因此有限"], color=AMBER)

    y = section(b, y, "④ Sender 线程：发送、响应与重试")
    y = step(b, y, "ready()", "找可发送的批次", AMBER)
    y = step(b, y, "drain()", "取出", AMBER)
    y = step(b, y, "sendProduceRequest", "发给 broker", AMBER)
    y = step(b, y, "client.poll()", "收响应", AMBER)
    y = step(b, y, "complete / retry", "回调 / 重试", AMBER, arrow_next=False)
    y = card(b, y, ["成功 → completeBatch；可重试 → reenqueueBatch",
                    "太大 → splitAndReenqueue",
                    "回调在 Sender 线程执行：别做耗时操作"], color=TEAL)

    y = section(b, y, "⑤ 关键默认值（Kafka 3.7）")
    y = card(b, y, ["batch.size = 16384 · linger.ms = 0",
                    "buffer.memory = 32MB · max.block.ms = 60s",
                    "delivery.timeout.ms = 120s · acks = all",
                    "enable.idempotence = true · max.in.flight = 5"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-producer.png", FIG_DIR / "web" / "fig1-producer.jpg")
