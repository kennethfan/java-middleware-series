#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K4 内容配图（手机版）：幂等重试、事务状态与 read_committed。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, LINE, M, PAPER, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, rows_card, section, step, svg, txt)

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


def fig2():
    b, y = header("图 2 · 幂等重试的端到端路径", "响应丢了，为什么不会写两遍",
                  ["客户端重试必须复用同一批 sequence", "broker 用 PID + epoch + 序列窗口识别重复"])

    y = section(b, y, "① 第一次发送")
    y = step(b, y, "1. send batch", "PID=7 · epoch=2 · seq=10..12（3 条）", BLUE)
    y = step(b, y, "2. broker 校验", "epoch 2 匹配；10 = 上次 lastSeq(9)+1", BLUE)
    y = step(b, y, "3. append + ack", "写入日志成功；响应在回程丢失", BLUE)
    y = step(b, y, "4. timeout retry", "客户端重发同一批，sequence 不变", BLUE, arrow_next=False)

    y = section(b, y, "② 重试到达 broker")
    y = step(b, y, "5. findDuplicateBatch", "同 PID/epoch，且首尾 sequence 完全一致", TEAL)
    y = step(b, y, "6. 返回已存结果", "复用第一次的 offset / timestamp，不写日志", TEAL)
    y = step(b, y, "7. Future 完成", "客户端只收到一次成功结果", TEAL, arrow_next=False)

    y = section(b, y, "③ 如果不是重复批")
    y = card(b, y, ["sequence 连续且无重复 → 正常写入并推进状态",
                    "中间有空缺 → OutOfOrderSequence 异常",
                    "epoch 落后 → 旧实例被 fence",
                    "状态过期 → UNKNOWN_PRODUCER_ID",
                    "客户端重建 PID/sequence 状态"], color=AMBER)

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
    b, y = header("图 3 · 事务状态与可见性边界", "从 InitProducerId 到 read_committed",
                  ["客户端只管本地状态，协调器把结果写进日志和 marker",
                   "读隔离级别决定消费者能看见哪一段日志"])

    y = section(b, y, "① 事务的关键状态")
    y = step(b, y, "initTransactions", "InitProducerId 拿 PID/epoch；旧实例被 fence", BLUE)
    y = step(b, y, "beginTransaction", "只切本地状态 IN_TRANSACTION，不发请求", BLUE)
    y = step(b, y, "首次写新分区", "AddPartitionsToTxn；协调器进入 Ongoing", BLUE)
    y = step(b, y, "commit / abort", "EndTxn → PrepareCommit / PrepareAbort", BLUE)
    y = step(b, y, "写 marker", "向各分区写 COMMIT/ABORT 控制批；完成后 Complete*", BLUE,
             arrow_next=False)

    y = section(b, y, "② 可见性：LSO 怎么截断")
    y = card(b, y, ["LSO = 第一个未决事务的起点；没有未决事务则等于 HW",
                    "read_committed 只返回 offset < LSO 的数据",
                    "FetchResponse 附带 abortedTransactions 列表",
                    "marker 是控制批，不交给业务消费者"], color=TEAL)

    y = section(b, y, "③ 消费者过滤决策")
    y = decision(b, y, "isolation.level 是 read_committed？",
                 "只读 LSO 之前，再过滤 aborted", "可读 HW，包含未提交/最终中止")
    y = decision(b, y, "batch 的 producerId 在 aborted 集合？",
                 "跳到 nextOffset 继续读", "正常交付；遇到 marker 后移除标记")

    y = section(b, y, "④ 失败与边界")
    y = card(b, y, ["事务超时：协调器主动 abort，并写 ABORT marker",
                    "epoch 不匹配：旧实例被 PRODUCER_FENCED",
                    "或 INVALID_PRODUCER_ID_MAPPING",
                    "并发转换：CONCURRENT_TRANSACTIONS，客户端重试",
                    "长事务未决：LSO 卡住，read_committed 消费延迟上升"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-txn"),
                                    (fig2, "fig2-idempotent-retry"),
                                    (fig3, "fig3-txn-state")), 1):
        svg_path = Path(f"/tmp/kafka-k4-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
