#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ4 内容配图（手机版）：Push 消费 = 拉取 + 长轮询。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/rq4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-push.png", FIG_DIR / "web" / "fig1-push.jpg")
