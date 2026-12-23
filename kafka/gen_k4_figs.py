#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K4 内容配图（手机版）：幂等、事务生命周期与 read_committed。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-幂等与事务生产者-figs"


def fig1():
    b, y = header("图 1 · Kafka 事务", "幂等与事务：从 PID 到 marker",
                  ["PID + sequence 负责去重", "transactions 负责跨分区原子与可见性"])

    y = section(b, y, "① 幂等：PID + sequence 去重")
    y = rows_card(b, y, [
        ("PID", "broker 分配"),
        ("epoch", "递增，fence 旧实例"),
        ("sequence", "每分区独立、按批分配"),
        ("ProducerStateEntry", "保留最近 5 批"),
    ], color=BLUE)
    y = card(b, y, ["重复批次的 sequence 范围一致",
                    "→ findDuplicateBatch 返回已存 offset，不重写日志"], color=TEAL)

    y = section(b, y, "② 事务生命周期")
    y = step(b, y, "initTransactions", "拿 PID / epoch", TEAL)
    y = step(b, y, "beginTransaction", "本地状态 IN_TRANSACTION", TEAL)
    y = step(b, y, "AddPartitionsToTxn", "首次写分区才发", TEAL)
    y = step(b, y, "EndTxn", "commit / abort", TEAL)
    y = step(b, y, "Write markers", "向各分区写控制批", TEAL, arrow_next=False)
    y = card(b, y, ["__transaction_state 主题（默认 50 分区）",
                    "协调器就是它的 leader"], color=AMBER)

    y = section(b, y, "③ 协调器上的事务状态")
    y = card(b, y, ["Empty 0 · Ongoing 1 · PrepareCommit 2",
                    "PrepareAbort 3 · CompleteCommit 4 · CompleteAbort 5",
                    "Dead 6 · PrepareEpochFence 7（fencing 旧 epoch）"], color=BLUE)

    y = section(b, y, "④ read_committed：LSO 与 aborted 过滤")
    y = card(b, y, ["LSO = 第一个未决事务的起点",
                    "未提交数据不可见",
                    "FetchResponse 附带 abortedTransactions",
                    "客户端按 producerId 跳过 aborted batch",
                    "控制批（EndTransactionMarker）不返回给用户",
                    "LSO = HW（无进行中事务）"], color=TEAL)

    y = section(b, y, "⑤ 关键数字")
    y = rows_card(b, y, [
        ("NUM_BATCHES_TO_RETAIN = 5", "broker 保留的批次元数据窗口"),
        ("__transaction_state = 50 分区", "事务日志默认分区数"),
        ("transaction.timeout.ms = 60s", "事务超时（客户端默认）"),
        ("transaction.max.timeout.ms = 15min", "broker 允许的最大事务超时"),
        ("transactional.id.expiration.ms = 7 天", "过期 transactionalId 清理"),
    ], color=AMBER, title_size=15.5, desc_size=13.5)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-txn.png", FIG_DIR / "web" / "fig1-txn.jpg")
