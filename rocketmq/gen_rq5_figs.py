#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ5 内容配图（手机版）：顺序、重试与死信。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-顺序与重试死信-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 顺序与重试", "顺序、重试与死信",
                  ["失败的消息去哪了", "并发走 %RETRY%，顺序本地重试，超限进 %DLQ%"])

    y = section(b, y, "① 三种机制，别混")
    y = rows_card(b, y, [
        ("顺序消息", "同一 key 同一队列；队列锁 + 单线程消费"),
        ("重试队列", "%RETRY%{group}；延迟等级 3 + reconsumeTimes"),
        ("死信队列", "%DLQ%{group}；重试超限 → 人工处理"),
    ], color=BLUE)

    y = section(b, y, "② 并发失败")
    y = step(b, y, "RECONSUME_LATER", "消费失败", TEAL)
    y = step(b, y, "sendMessageBack", "请求码 36", TEAL)
    y = step(b, y, "%RETRY%{group}", "delayLevel 3 + 次数", TEAL)
    y = step(b, y, "重新投递", "还原原 topic", TEAL)
    y = step(b, y, "%DLQ%{group}", "reconsumeTimes ≥ 16", TEAL, arrow_next=False)
    y = card(b, y, ["第 1 次重试 10s，阶梯退避到第 16 次 2h",
                    "超限由 broker 写死信（delayTimeLevel=0）"], color=AMBER)

    y = section(b, y, "③ 顺序失败")
    y = step(b, y, "SUSPEND_QUEUE", "放回 ProcessQueue", AMBER)
    y = step(b, y, "延迟 1s 再消费", "阻塞本队列", AMBER)
    y = step(b, y, "checkReconsume", "次数未超继续", AMBER)
    y = step(b, y, "sendMessageBack", "超限 → %RETRY%", AMBER)
    y = step(b, y, "Broker 见锁记录", "直接 → %DLQ%", AMBER, arrow_next=False)
    y = card(b, y, ["顺序默认 maxReconsumeTimes = Integer.MAX_VALUE",
                    "不设上限就永不进 DLQ"], color=AMBER)

    y = section(b, y, "④ 顺序保证")
    y = step(b, y, "MessageQueueSelector", "同 key 同队列", BLUE)
    y = step(b, y, "LOCK_BATCH_MQ", "RebalanceLockManager", BLUE)
    y = step(b, y, "messageQueueLock", "本地 synchronized", BLUE)
    y = step(b, y, "失败阻塞", "不定向跳过", BLUE, arrow_next=False)

    y = section(b, y, "⑤ 默认值")
    y = card(b, y, ["retryMaxTimes = 16 · retryQueueNums = 1",
                    "suspendCurrentQueueTimeMillis = 1000",
                    "lockInterval / client / broker = 20s / 30s / 60s",
                    "MAX_TIME_CONSUME_CONTINUOUSLY = 60000",
                    "delayLevel = 3 + reconsumeTimes"], color=TEAL)

    y = section(b, y, "⑥ 延迟等级：18 级，重试从 level 3 开始")
    y = card(b, y, ["1s · 5s · 10s · 30s · 1m · 2m · 3m · 4m · 5m · 6m",
                    "7m · 8m · 9m · 10m · 20m · 30m · 1h · 2h",
                    "第 1 次重试 = level 3 = 10s",
                    "第 16 次 = level 18 = 2h，正好用满 18 级"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/rq5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-retry.png", FIG_DIR / "web" / "fig1-retry.jpg")
