#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K6 内容配图（手机版）：位移提交与消费语义。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, M, PURPLE, SUB, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-位移提交与消费语义-figs"


def fig1():
    b, y = header("图 1 · Kafka 位移提交", "offset 提交与三种消费语义",
                  ["position 在内存里，committed offset 在 broker 上", "提交的是「下一条」"])

    y = section(b, y, "① 两个位置")
    y = rows_card(b, y, [
        ("position（内存）", "poll 返回时前进，下一条要读"),
        ("committed offset（broker）", "__consumer_offsets 里，提交 position"),
    ], color=BLUE)
    y = card(b, y, ["提交 N = [0, N) 都处理完",
                    "无参 commit 提交 subscriptions.allConsumed()"], color=TEAL)

    y = section(b, y, "② 三种消费语义")
    y = rows_card(b, y, [
        ("at-most-once", "先 commit 再处理；崩溃 → 丢消息"),
        ("at-least-once（Kafka 默认）", "先处理后 commit；崩溃 → 重复消费"),
        ("exactly-once", "结果 + offset 同一事务；不丢不重"),
    ], color=AMBER)
    b.append(txt(M, y - 2, "自动提交默认是 at-least-once：保证不丢，重复交给应用消化",
                 14.5, SUB))
    y += 24

    y = section(b, y, "③ 自动提交发生在哪里")
    y = card(b, y, ["poll() → maybeAutoCommitOffsetsAsync(now)",
                    "定时器到期（auto.commit.interval.ms=5000）",
                    "→ commitOffsetsAsync(subscriptions.allConsumed())",
                    "失败只打日志（可重试的调整 timer）",
                    "onJoinPrepare（rebalance 前）提交并等待",
                    "close() 做同步自动提交",
                    "不是独立后台线程，而是在 poll / close / rebalance",
                    "回调触发"], color=TEAL)

    y = section(b, y, "④ 手动提交：两种 API")
    y = rows_card(b, y, [
        ("commitSync()", "阻塞等待结果，自动重试；关键位置 / rebalance 前用"),
        ("commitAsync()", "非阻塞、默认不重试（避免旧提交覆盖新提交）；看回调"),
    ], color=AMBER, desc_size=14)

    y = section(b, y, "⑤ 存到哪：__consumer_offsets")
    y = card(b, y, ["key = (group, topic, partition)",
                    "value = offset, metadata, commitTimestamp, leaderEpoch",
                    "追加成功后更新协调器缓存",
                    "compaction 只保留每个 key 的最新值",
                    "offsets.retention.minutes 默认 7 天",
                    "事务式提交用 sendOffsetsToTransaction",
                    "exactly-once = 事务结果 + offset 原子生效",
                    "+ read_committed"], color=PURPLE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-offset.png", FIG_DIR / "web" / "fig1-offset.jpg")
