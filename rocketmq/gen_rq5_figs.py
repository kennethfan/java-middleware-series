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


def fig2():
    b, y = header("图 2 · 消费失败的完整去向", "并发与顺序：两条失败路径",
                  ["并发：sendMessageBack 写 %RETRY%，超限进 %DLQ%",
                   "顺序：本地放回 ProcessQueue，阻塞重试"])

    y = section(b, y, "① 并发消费失败")
    y = step(b, y, "RECONSUME_LATER", "listener 返回失败", TEAL)
    y = step(b, y, "processConsumeResult", "CLUSTERING 走 sendMessageBack", TEAL)
    y = step(b, y, "Broker consumerSendMsgBack", "写 %RETRY%{group}，reconsumeTimes+1", TEAL)
    y = step(b, y, "delayLevel = 3 + 旧次数", "首次 10s，阶梯退避", TEAL)
    y = step(b, y, "到点重新投递", "PROPERTY_RETRY_TOPIC 还原原 topic", TEAL, arrow_next=False)
    y = rows_card(b, y, [
        ("未超限", "继续写回 %RETRY%，延迟等级递增"),
        ("次数 ≥ maxReconsumeTimes", "转写 %DLQ%{group}，delayLevel=0"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = section(b, y, "② 顺序消费失败")
    y = step(b, y, "SUSPEND_CURRENT_QUEUE", "队列暂停", AMBER)
    y = step(b, y, "makeMessageToConsumeAgain", "消息放回 ProcessQueue", AMBER)
    y = step(b, y, "延迟 1s 再消费", "阻塞本队列，不跳过", AMBER)
    y = step(b, y, "checkReconsumeTimes", "判断是否超限", AMBER, arrow_next=False)
    y = rows_card(b, y, [
        ("未超限", "继续放回本地重试，队列保持阻塞"),
        ("已超限", "sendMessageBack 到 %RETRY%，Broker 见锁记录直接转 %DLQ%"),
    ], color=AMBER, desc_size=13.5, row_h=46)

    y = section(b, y, "③ 两个边界")
    y = card(b, y, ["BROADCASTING 模式失败消息直接丢弃，不重试",
                    "CLUSTERING 自动订阅 %RETRY%{group}，业务无需手动订阅",
                    "顺序默认无限重试，不设上限就永不进 DLQ"], color=BLUE)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 队列锁租约与重试边界", "顺序消费怎么续锁、何时过期",
                  ["客户端 20s 续锁、30s 认为过期",
                   "Broker 60s 过期；两个阈值错开"])

    y = section(b, y, "① 队列锁生命周期")
    y = step(b, y, "分配队列", "rebalance 选出归属", BLUE)
    y = step(b, y, "lockBatchMQ", "Broker 登记 clientId", BLUE)
    y = step(b, y, "ProcessQueue.locked=true", "记录 lastLockTimestamp", BLUE)
    y = step(b, y, "每 20s 续锁", "lockMQPeriodically 刷新租约", BLUE)
    y = step(b, y, "客户端 30s 过期", "isLockExpired → 停止消费、稍后重试", AMBER)
    y = step(b, y, "Broker 60s 过期", "其他消费者可接管队列", AMBER, arrow_next=False)

    y = section(b, y, "② 三层互斥")
    y = card(b, y, ["Broker 队列锁：同一 Group 一个队列只归一个 clientId",
                    "本地 messageQueueLock：同进程一个队列一把锁",
                    "synchronized 包住消费循环：消费与提交 offset 串行",
                    "连续消费满 60s 释放本地锁，重新提交"], color=TEAL)

    y = section(b, y, "③ 重试边界")
    y = rows_card(b, y, [
        ("并发 maxReconsumeTimes", "默认 16 次，超限进 %DLQ%"),
        ("顺序 maxReconsumeTimes", "默认 Integer.MAX_VALUE，无限重试"),
        ("BROADCASTING", "失败丢弃，不写 %RETRY%"),
        ("顺序单批失败", "整批 SUSPEND，阻塞该队列后续消息"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = section(b, y, "④ 记住这些数字")
    y = card(b, y, ["retryQueueNums = 1 · retryMaxTimes = 16",
                    "suspendCurrentQueueTimeMillis = 1000",
                    "续锁 20s / 客户端 30s / Broker 60s",
                    "delayLevel = 3 + reconsumeTimes（首次 10s）"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, (fn, name) in enumerate(((fig1, "fig1-retry"),
                                    (fig2, "fig2-fail-flow"),
                                    (fig3, "fig3-lock-retry")), 1):
        svg_path = Path(f"/tmp/rq5-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
