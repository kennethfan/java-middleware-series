#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ4 内容配图（手机版）：Push 消费 = 拉取 + 长轮询。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-Push消费与长轮询-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 消费端", "Push 消费的真相",
                  ["业务写 listener，框架循环拉取 + 长轮询", "像推，其实是拉"])

    y = section(b, y, "① 客户端：一个队列一个 PullRequest，循环拉取")
    y = step(b, y, "RebalanceService", "分配队列", TEAL)
    y = step(b, y, "ProcessQueue", "本地缓存", TEAL)
    y = step(b, y, "PullRequest", "nextOffset", TEAL)
    y = step(b, y, "PullMessageService", "take() 循环", TEAL, arrow_next=False)

    y = section(b, y, "② pullMessage：先过四道检查，再发异步拉取")
    y = step(b, y, "dropped?", "队列被回收", BLUE)
    y = step(b, y, "isPause?", "暂停 → 1s", BLUE)
    y = step(b, y, "缓存阈值 / maxSpan", "条数或大小 → 50ms", BLUE)
    y = step(b, y, "pullKernelImpl", "PULL_MESSAGE(11) 异步", BLUE, arrow_next=False)

    y = section(b, y, "③ Broker：没消息就挂起，有消息/超时才唤醒")
    y = card(b, y, ["PULL_NOT_FOUND 且带 suspend 标志 → 挂起",
                    "PullRequestHoldService：topic@queueId 挂起",
                    "return null，暂不响应",
                    "notifyMessageArriving：新消息 → 唤醒",
                    "超时唤醒",
                    "长轮询 = 有消息立刻返回 + 没消息挂起"], color=AMBER)

    y = section(b, y, "④ 回调：FOUND → 入缓存 → 消费 → 再拉")
    y = step(b, y, "FOUND", "有消息", PURPLE)
    y = step(b, y, "ProcessQueue.putMessage", "入缓存", PURPLE)
    y = step(b, y, "submitConsumeRequest", "消费线程池", PURPLE)
    y = step(b, y, "listener", "业务处理", PURPLE)
    y = step(b, y, "立即再拉", "pullInterval=0", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 流控与消费默认值")
    y = card(b, y, ["pullThresholdForQueue = 1000",
                    "pullThresholdSizeForQueue = 100MB",
                    "consumeConcurrentlyMaxSpan = 2000",
                    "consumeThreadMin / Max = 20 / 20",
                    "pullBatchSize = 32 · consumeMessageBatchMaxSize = 1"], color=BLUE)

    y = section(b, y, "⑥ 长轮询的关键数字")
    y = card(b, y, ["Broker 最多挂起 15s",
                    "客户端等待 30s",
                    "longPollingEnable = true；scan 5s",
                    "shortPollingTimeMills = 1000",
                    "PULL_MESSAGE 请求码 11"], color=TEAL)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 拉取与长轮询主链路", "一次拉取怎么走完",
                  ["客户端异步拉，Broker 没消息就挂起",
                   "有新消息或超时才唤醒响应"])

    y = section(b, y, "① 客户端：循环发起拉取")
    y = step(b, y, "Rebalance", "分配队列 → 建 ProcessQueue 与 PullRequest", TEAL)
    y = step(b, y, "PullMessageService", "take() 取请求，一个队列一个请求", TEAL)
    y = step(b, y, "pullMessage", "先过 dropped / 暂停 / 缓存阈值检查", TEAL)
    y = step(b, y, "pullKernelImpl", "异步 PULL_MESSAGE(11)，带 suspend 标志", TEAL, arrow_next=False)

    y = section(b, y, "② Broker：查到消息立即返回")
    y = step(b, y, "DefaultPullMessageResultHandler", "按拉取结果分派", BLUE, arrow_next=False)
    y = rows_card(b, y, [
        ("分支 A · 有匹配消息", "立即返回 FOUND + 下次 offset"),
        ("分支 B · 无匹配消息", "PULL_NOT_FOUND + suspend → 挂起"),
    ], color=AMBER, desc_size=13.5, row_h=46)
    y = step(b, y, "挂到 HoldService", "key = topic@queueId，请求标记 suspended", BLUE, arrow_next=False)

    y = section(b, y, "③ 唤醒：新消息或超时")
    y = step(b, y, "notifyMessageArriving", "新消息 offset > 拉取 offset 且过滤匹配", AMBER)
    y = step(b, y, "executeRequestWhenWakeup", "重新处理挂起请求并写响应", AMBER)
    y = step(b, y, "超时兜底", "挂起超时 / HoldService 每 5s 扫描唤醒", AMBER, arrow_next=False)

    y = section(b, y, "④ 客户端回调：按 PullStatus 分支")
    y = rows_card(b, y, [
        ("FOUND", "入 ProcessQueue → 提交消费 → 立即再拉"),
        ("NO_NEW_MSG / NO_MATCHED_MSG", "更新 nextOffset，立即再拉"),
        ("OFFSET_ILLEGAL", "标记 dropped + 更新 offset + 触发 rebalance"),
    ], color=PURPLE, desc_size=13.5, row_h=46)

    y = card(b, y, ["长轮询不等于推：请求仍在客户端发起，Broker 只是延迟响应",
                    "默认最多挂起 15s，客户端等待 30s"], color=TEAL)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 缓存、挂起与背压状态", "缓存超阈值就停止拉取",
                  ["ProcessQueue 是客户端本地缓冲",
                   "消费线程池打满会沿着链条反压回拉取"])

    y = section(b, y, "① ProcessQueue：本地状态")
    y = card(b, y, ["msgTreeMap：按 queueOffset 排序的消息缓存",
                    "msgCount / msgSize：条数与字节数，供流控判断",
                    "consumingMsgOrderlyTreeMap：顺序消费中",
                    "dropped：队列被回收后拒绝后续拉取"], color=BLUE)

    y = section(b, y, "② pullMessage 的四道检查")
    y = rows_card(b, y, [
        ("dropped?", "队列被回收：直接 return，不再拉"),
        ("isPause?", "消费者暂停：延迟 1000ms 再拉"),
        ("缓存条数 / 大小超阈值", "延迟 50ms，等待消费变快"),
        ("maxSpan > 2000", "并发消费跨度超限：延迟 50ms"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = section(b, y, "③ 异常与延迟分支")
    y = card(b, y, ["普通异常：延迟 3000ms 重试拉取",
                    "Broker FLOW_CONTROL：延迟 20ms 再拉",
                    "pullInterval > 0 按间隔；默认 0 立即再拉",
                    "消费线程池拒绝：submitConsumeRequestLater 延迟重投"], color=PURPLE)

    y = section(b, y, "④ 背压闭环")
    y = step(b, y, "消费变慢", "listener 耗时高，消费线程被占住", TEAL)
    y = step(b, y, "缓存堆积", "ProcessQueue 条数/大小/跨度上涨", TEAL)
    y = step(b, y, "拉取被延迟", "50ms 后重试，继续观察阈值", TEAL)
    y = step(b, y, "吞吐受限", "加线程/批量/优化业务，别只调大阈值", TEAL, arrow_next=False)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, fn in enumerate((fig1, fig2, fig3), 1):
        svg_path = Path(f"/tmp/rq4-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        name = {1: "fig1-push", 2: "fig2-longpoll-flow", 3: "fig3-backpressure"}[i]
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
