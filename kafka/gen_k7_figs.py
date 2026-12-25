#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K7 内容配图（手机版）：ISR、HW 推进与 Leader Epoch 截断。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, LINE, M, PAPER, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-ISR与副本一致性-figs"


def fig1():
    b, y = header("图 1 · Kafka 副本一致性", "ISR、HW 与 Leader Epoch",
                  ["HW 是「ISR 都复制到哪」", "Leader Epoch 是「哪一代 leader 从哪开始」"])

    y = section(b, y, "① LEO、HW 与 ISR")
    y = card(b, y, ["leader：LEO 200（写到的位置）",
                    "follower：LEO 180",
                    "HW 180 = 所有 ISR 都复制到",
                    "HW 之前 = 消费者可见",
                    "HW 之后 = 只有 leader / 部分副本有"], color=BLUE)

    y = section(b, y, "② 维护 ISR 与推进 HW")
    y = card(b, y, ["推进 HW：maybeIncrementLeaderHW",
                    "→ 对 maximalIsr 取最小 LEO",
                    "低于 min ISR 时不推进 HW；追平后触发扩展",
                    "收缩 ISR：isCaughtUp = LEO 追平",
                    "或 currentTimeMs - lastCaughtUpTimeMs",
                    "<= replica.lag.time.max.ms",
                    "扩展 ISR：follower LEO >= leader HW",
                    "且 >= 当前 leader epoch 起始 offset"], color=TEAL)

    y = section(b, y, "③ acks=all 与 min.insync.replicas")
    y = card(b, y, ["写前：inSyncSize < minIsr && requiredAcks == -1",
                    "→ NotEnoughReplicasException",
                    "写后：请求进 delayedProducePurgatory",
                    "等 HW 追上这条消息的 offset 才返回",
                    "推荐：RF=3 + min.insync.replicas=2 + acks=all"], color=AMBER)

    y = section(b, y, "④ Leader Epoch：精确截断分歧日志")
    y = card(b, y, ["leader-epoch-checkpoint：epoch 0→0 · 1→100 · 2→180",
                    "follower 发 OffsetsForLeaderEpoch 问「epoch X 到哪结束」",
                    "→ 截断到该 epoch 的 end offset",
                    "endOffsetFor：下一个更晚 epoch 的 startOffset",
                    "FetchRequest 带 currentLeaderEpoch / lastFetchedEpoch",
                    "→ 检测分歧、fence 过期 leader"], color=BLUE)

    y = section(b, y, "⑤ 关键默认值")
    y = card(b, y, ["replica.lag.time.max.ms = 30000",
                    "min.insync.replicas = 1（broker 默认；生产建议 2）",
                    "unclean.leader.election.enable = false"], color=TEAL)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 一次副本写入与 acks=all", "从 append 到 HW 推进",
                  ["leader 写日志后并不立即回应", "等 ISR 副本追上 HW，延迟请求才完成"])

    y = section(b, y, "① 写入：先看 ISR 够不够")
    y = step(b, y, "ProduceRequest", "leader 检查 ISR ≥ minISR", BLUE)
    y = step(b, y, "leader append", "leader LEO 前进；新数据在 HW 之上", BLUE)
    y = step(b, y, "DelayedProduce", "等待 HW 覆盖这条消息的 offset", BLUE, arrow_next=False)

    y = section(b, y, "② follower 追赶")
    y = step(b, y, "follower fetch", "fetchOffset = 自己的 LEO", TEAL)
    y = step(b, y, "leader 更新副本状态", "记录 follower LEO / lastCaughtUpTimeMs", TEAL)
    y = step(b, y, "ISR 判定", "isCaughtUp；可能收缩或扩展", TEAL)
    y = step(b, y, "maybeIncrementLeaderHW", "对 maximalIsr 取最小 LEO；underMinIsr 不推进", TEAL,
             arrow_next=False)

    y = section(b, y, "③ HW 推进与响应")
    y = step(b, y, "HW 覆盖消息 offset", "延迟 Produce 完成，acks=all 返回", AMBER)
    y = step(b, y, "消费者 fetch", "默认只能读到 HW（事务下是 LSO）之前", AMBER,
             arrow_next=False)

    y = section(b, y, "④ 失败与分支")
    y = card(b, y, ["ISR < minISR → NotEnoughReplicas，写入被拒",
                    "follower 超时没追上 → shrink ISR",
                    "ISR 缩水后 HW 可能前移，消费可见位置跟着前进",
                    "leader 挂 → 从 ISR 选新 leader；无 ISR 时看 unclean 配置"], color=AMBER)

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
    b, y = header("图 3 · ISR 与 Leader Epoch 边界", "收缩、扩展、截断怎么判定",
                  ["ISR 不是永远满员；日志分歧也不能拍脑袋截断", "每个边界都对应一个明确条件"])

    y = section(b, y, "① ISR 收缩")
    y = decision(b, y, "follower 在 lag.time 内追平过？",
                 "保留在 ISR；等下一次 fetch", "可能 shrink；提交 AlterPartition")
    y = section(b, y, "② ISR 扩展")
    y = decision(b, y, "LEO ≥ leader HW 且 ≥ 当前 epoch 起点？",
                 "可以扩回 ISR", "继续追赶，不加入")
    y = section(b, y, "③ 日志截断")
    y = decision(b, y, "有 Leader Epoch 信息？",
                 "OffsetsForLeaderEpoch → 按 epoch end 截断", "旧路径：按 HW 截断")
    y = section(b, y, "④ acks 边界")
    y = decision(b, y, "acks=all 且 ISR < minISR？",
                 "拒绝写入：NotEnoughReplicas", "写入并等 HW 覆盖")

    y = section(b, y, "⑤ 共同原则")
    y = card(b, y, ["HW 是提交水位，LEO 是本地写入位置",
                    "ISR 变更走 controller，不靠 leader 单方决定",
                    "acks=all 只保证当前 ISR；minISR 防止 ISR 缩得太小"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-replication"),
                                    (fig2, "fig2-replication-ack"),
                                    (fig3, "fig3-isr-boundary")), 1):
        svg_path = Path(f"/tmp/kafka-k7-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
