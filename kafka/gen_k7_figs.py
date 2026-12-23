#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K7 内容配图（手机版）：ISR、HW 与 Leader Epoch。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        section, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-replication.png", FIG_DIR / "web" / "fig1-replication.jpg")
