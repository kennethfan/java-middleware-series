#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ6 内容配图（手机版）：事务消息（半消息 + 回查）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-事务消息-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 事务消息", "半消息 + 回查",
                  ["本地事务与消息发送同成同败", "先发半消息，再提交或回滚，没结果就回查"])

    y = section(b, y, "① 流程：半消息 → 本地事务 → 提交 / 回滚")
    y = step(b, y, "send half msg", "TRAN_MSG=true", BLUE)
    y = step(b, y, "half topic", "1 个队列", BLUE)
    y = step(b, y, "local tx", "executeLocalTransaction", BLUE)
    y = step(b, y, "commit / rollback", "endTransactionOneway", BLUE)
    y = step(b, y, "real topic", "或 drop / 回查", BLUE, arrow_next=False)
    y = card(b, y, ["SEND_OK 才执行本地事务",
                    "本地事务抛异常 → UNKNOW",
                    "commit 把半消息重写进真实 topic"], color=TEAL)

    y = section(b, y, "② 半消息改写：parseHalfMessageInner")
    y = card(b, y, ["REAL_TOPIC / REAL_QID 保存原身份",
                    "topic → RMQ_SYS_TRANS_HALF_TOPIC；queueId = 0",
                    "sysFlag 重置为 TRANSACTION_NOT_TYPE",
                    "TRAN_MSG 属性让 Broker 识别预备消息"], color=BLUE)

    y = section(b, y, "③ Broker：commit 重写，rollback 删半消息")
    y = step(b, y, "commit", "EndTransactionProcessor", TEAL)
    y = step(b, y, "endMessageTransaction", "恢复 REAL_TOPIC", TEAL)
    y = step(b, y, "sendFinalMessage", "写回真实 topic", TEAL)
    y = step(b, y, "deletePrepareMessage", "写 op 记录", TEAL, arrow_next=False)
    y = card(b, y, ["回滚：只 deletePrepareMessage",
                    "UNKNOW：不响应，等待回查",
                    "op 记录让回查跳过已完成事务"], color=AMBER)

    y = section(b, y, "④ 回查：每 30s 扫 half topic")
    y = step(b, y, "CheckService 30s", "扫 half topic", AMBER)
    y = step(b, y, "check(6s, 15)", "取半消息", AMBER)
    y = step(b, y, "resolveHalfMsg", "回查 producer", AMBER)
    y = step(b, y, "checkLocalTransaction", "业务查本地事务", AMBER)
    y = step(b, y, "endTransactionOneway", "回写状态", AMBER, arrow_next=False)

    y = section(b, y, "⑤ 默认值")
    y = card(b, y, ["transactionTimeOut = 6000ms",
                    "transactionCheckMax = 15",
                    "transactionCheckInterval = 30000ms",
                    "checkThreadPoolMin/Max = 1 / 1",
                    "half / op topic = 1 queue · TCMT_QUEUE_NUMS = 1"], color=TEAL)

    y = section(b, y, "⑥ 保证什么、不保证什么")
    y = card(b, y, ["保证：本地事务与消息发送最终一致",
                    "回查把 UNKNOW 收敛为 COMMIT / ROLLBACK",
                    "不保证：消费端 exactly-once、实时可见",
                    "超限后半消息转存",
                    "TRANS_CHECK_MAX_TIME_TOPIC，需人工"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/rq6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-tx.png", FIG_DIR / "web" / "fig1-tx.jpg")
