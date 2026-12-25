#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ6 内容配图（手机版）：事务消息（半消息 + 回查）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 事务消息主流程", "半消息、本地事务与回查",
                  ["半消息对消费者不可见",
                   "没等到结果，Broker 反过来回查业务状态"])

    y = section(b, y, "① 发送半消息，再执行本地事务")
    y = step(b, y, "sendMessageInTransaction", "打 TRAN_MSG / PGROUP 标记", BLUE)
    y = step(b, y, "Broker prepareMessage", "parseHalfMessageInner 改写", BLUE)
    y = step(b, y, "返回 SEND_OK", "只有 OK 才执行本地事务", BLUE)
    y = step(b, y, "executeLocalTransaction", "业务写 DB 并返回状态", BLUE, arrow_next=False)
    y = card(b, y, ["非 SEND_OK：直接 ROLLBACK_MESSAGE",
                    "本地事务抛异常：状态保持 UNKNOW，留给回查"], color=AMBER)

    y = section(b, y, "② 三种结果")
    y = rows_card(b, y, [
        ("COMMIT_MESSAGE", "endTransactionOneway → EndTransactionProcessor"),
        ("ROLLBACK_MESSAGE", "rollbackMessage → 删除半消息、写 op 记录"),
        ("UNKNOW", "不响应，等 CheckService 回查"),
    ], color=TEAL, desc_size=13.5, row_h=46)

    y = section(b, y, "③ commit 在 Broker 里做什么")
    y = step(b, y, "commitMessage", "定位懒前缀的半消息", TEAL)
    y = step(b, y, "endMessageTransaction", "恢复 REAL_TOPIC / REAL_QID", TEAL)
    y = step(b, y, "sendFinalMessage", "按真实 topic 重写正式消息", TEAL)
    y = step(b, y, "deletePrepareMessage", "写 op 记录，回查时跳过", TEAL, arrow_next=False)

    y = section(b, y, "④ 回查：Broker 主动问生产者")
    y = step(b, y, "CheckService 每 30s", "onWaitEnd 调 check(6s, 15)", AMBER)
    y = step(b, y, "扫描 half topic", "跳过已写 op 的 offset", AMBER)
    y = step(b, y, "resolveHalfMsg", "按 PGROUP 找 producer channel", AMBER)
    y = step(b, y, "checkLocalTransaction", "业务查共享存储", AMBER)
    y = step(b, y, "endTransactionOneway", "fromTransactionCheck=true", AMBER, arrow_next=False)
    y = card(b, y, ["回查满 15 次仍未知：",
                    "转存 TRANS_CHECK_MAX_TIME_TOPIC",
                    "生产者不在线：channel 为空，等下次扫描继续"], color=BLUE)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 事务状态与回查边界", "UNKNOW 怎么收敛",
                  ["状态由业务回调给出，Broker 只负责推进",
                   "回查不是无限：超限转存，语义仍是 at-least-once"])

    y = section(b, y, "① 状态流转")
    y = step(b, y, "half message", "写入 half topic", BLUE)
    y = step(b, y, "SEND_OK ?", "是则执行本地事务，否则回滚", BLUE)
    y = step(b, y, "COMMIT / ROLLBACK", "endTransaction 一次处理完成", BLUE)
    y = step(b, y, "UNKNOW / 超时未提交", "进入回查队列", AMBER)
    y = step(b, y, "checkLocalTransaction", "返回确定状态或继续 UNKNOW", AMBER)
    y = step(b, y, "超 15 次", "转存 TRANS_CHECK_MAX_TIME_TOPIC", AMBER, arrow_next=False)

    y = section(b, y, "② 回查准入")
    y = card(b, y, ["半消息存在时间 > transactionTimeOut（6s）",
                    "未被 op 记录标记为已提交/已回滚",
                    "回查次数 < transactionCheckMax（15）",
                    "命中才 putBackHalfMsgQueue 并 resolveHalfMsg"], color=TEAL)

    y = section(b, y, "③ 边界")
    y = rows_card(b, y, [
        ("消息可见性", "commit 重写真实 topic 后才可被消费"),
        ("重复投递", "at-least-once，消费端需要幂等"),
        ("生产者离线", "channel 为空，回查失败，等重新上线"),
        ("回查线程池", "默认 1/1；大量挂起会排队"),
        ("不支持", "事务消息与延迟/批量不能混用"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = section(b, y, "④ 默认值")
    y = card(b, y, ["transactionTimeOut = 6000ms",
                    "transactionCheckMax = 15",
                    "transactionCheckInterval = 30000ms",
                    "checkThreadPoolMin/Max = 1 / 1",
                    "half / op topic 均为 1 队列"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, (fn, name) in enumerate(((fig1, "fig1-tx"),
                                    (fig2, "fig2-tx-flow"),
                                    (fig3, "fig3-tx-state")), 1):
        svg_path = Path(f"/tmp/rq6-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
