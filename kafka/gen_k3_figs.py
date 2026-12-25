#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K3 内容配图（手机版）：两线程时序、批次生命周期与失败分支。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, LINE, M, PAPER, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, rows_card, section, step, svg, txt)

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


def fig2():
    b, y = header("图 2 · 两线程时序", "从 send() 到 Future 完成",
                  ["用户线程只把记录交给缓冲", "网络、超时、重试、回调都在 Sender 线程"])

    y = section(b, y, "① 用户线程：入队")
    y = step(b, y, "send(record)", "interceptors.onSend → doSend", BLUE)
    y = step(b, y, "waitOnMetadata", "缺元数据时阻塞，最多 max.block.ms", BLUE)
    y = step(b, y, "serialize + partition", "序列化 key/value，确定分区", BLUE)
    y = step(b, y, "accumulator.append", "追加 active batch；满则申请新 buffer", BLUE)
    y = step(b, y, "return future", "此时还没到 broker；必要时 wakeup Sender", BLUE,
             arrow_next=False)

    y = section(b, y, "② 缓冲：线程之间的交接面")
    y = card(b, y, ["每分区一个 Deque，队尾 active，队头发送中",
                    "buffer 不够：allocate 阻塞，形成背压",
                    "append 后只有 batchIsFull / newBatchCreated 才 wakeup"],
             color=TEAL)

    y = section(b, y, "③ Sender 线程：出队与发送")
    y = step(b, y, "ready + drain", "可发条件成立才取批；移入 incomplete", AMBER)
    y = step(b, y, "sendProduceRequest", "同 broker 的多个分区合并成一个请求", AMBER)
    y = step(b, y, "client.poll", "等待并读取响应，不占用户线程", AMBER)
    y = step(b, y, "handleProduceResponse", "按错误类型分流", AMBER, arrow_next=False)

    y = section(b, y, "④ 结果与边界")
    y = step(b, y, "completeBatch", "成功 → Future 完成、回调执行", TEAL)
    y = step(b, y, "reenqueue / split", "可重试 → 退避重入队；批太大 → 拆批", TEAL)
    y = step(b, y, "failBatch", "不可重试或 delivery.timeout 到期", TEAL, arrow_next=False)
    y = card(b, y, ["send 返回 ≠ 已落盘：Future 完成才代表拿到 ack 结果",
                    "回调在 Sender 线程执行，不能做耗时操作",
                    "flush()/close() 会阻塞等待，不要在回调里调用"], color=AMBER)

    return svg(y + 16, b)


def decision(parts, y, question, yes, no, color=BLUE):
    """单栏决策卡片：问题 → 是/否两条后果。"""
    parts.append(rect(M, y, W - 2 * M, 48, PAPER, color, r=10, sw=1.2))
    parts.append(txt(M + 14, y + 30, question, 16.5, color, "700"))
    parts.append(arrow(M + 28, y + 48, M + 28, y + 62, color=color))
    h = 76
    parts.append(rect(M, y + 62, W - 2 * M, h, CARD, LINE, r=10, sw=1.2))
    parts.append(txt(M + 18, y + 90, "是 → " + yes, 14.5, SUB))
    parts.append(txt(M + 18, y + 114, "否 → " + no, 14.5, SUB))
    return y + 62 + h + 16


def fig3():
    b, y = header("图 3 · 批次的一生", "从 open 到 complete / retry / fail",
                  ["逻辑阶段：不是 ProducerBatch 的枚举", "而是它从进入队列到完成的实际状态"])

    y = section(b, y, "① 生产与积压")
    y = step(b, y, "OPEN", "tryAppend 写入 MemoryRecordsBuilder，挂上 Thunk", BLUE)
    y = step(b, y, "FULL / CLOSED", "hasRoomFor 失败或批满 → closeForRecordAppends", BLUE)
    y = step(b, y, "WAITING", "留在 Deque，等待 batchReady 的某个条件", BLUE,
             arrow_next=False)
    y = card(b, y, ["可发条件：full / linger 到期 / exhausted / flush / close",
                    "退避中的批次即使可发，也要等 backoff 结束"], color=TEAL)

    y = section(b, y, "② 出队与在途")
    y = step(b, y, "DRAIN → IN_FLIGHT", "移出 Deque，进入 incomplete", AMBER)
    y = step(b, y, "SEND", "分配 PID/sequence（K4），按节点合并请求", AMBER)
    y = step(b, y, "POLL", "收响应；期间用户线程可以继续追加新批", AMBER, arrow_next=False)

    y = section(b, y, "③ 响应分支")
    y = decision(b, y, "批太大且包含多条记录？",
                 "splitAndReenqueue，不消耗重试次数", "进入错误分类")
    y = decision(b, y, "错误可重试且未超总期限？",
                 "退避后 reenqueueBatch", "看是否重复序列号或最终失败")
    y = decision(b, y, "成功或重复序列号？",
                 "completeBatch，Future 成功", "failBatch，Future 异常")

    y = section(b, y, "④ 缓冲池的另一侧")
    y = card(b, y, ["free → allocate：创建 batch 前先拿预算",
                    "batch 存活期间 buffer 被占用",
                    "complete / fail：归还 buffer，唤醒等待者",
                    "budget 耗尽：用户线程卡在 allocate 形成背压"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-producer"),
                                    (fig2, "fig2-sequence"),
                                    (fig3, "fig3-batch-lifecycle")), 1):
        svg_path = Path(f"/tmp/kafka-k3-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
