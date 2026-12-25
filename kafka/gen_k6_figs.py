#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K6 内容配图（手机版）：位移提交、恢复与消费语义边界。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, LINE, M, PAPER, PURPLE, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, rows_card, section, step, svg, txt)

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


def fig2():
    b, y = header("图 2 · 一次提交的端到端路径", "从 poll 到重启恢复",
                  ["position 在内存前进，committed offset 在 broker", "提交的是下一条要读的 offset"])

    y = section(b, y, "① 消费与内存位置")
    y = step(b, y, "poll() 返回记录", "position 推进到这批末尾 N", BLUE)
    y = step(b, y, "业务处理", "完成与否由应用决定；position 仍是 N", BLUE)

    y = section(b, y, "② 什么时候提交")
    y = step(b, y, "手动提交", "commitSync 等待并重试；commitAsync 发一次", AMBER)
    y = step(b, y, "自动提交", "下一次 poll 检查 timer，到期异步提交", AMBER)
    y = step(b, y, "rebalance / close", "onJoinPrepare 异步等待；close 同步提交", AMBER,
             arrow_next=False)

    y = section(b, y, "③ 协调器与日志")
    y = step(b, y, "OffsetCommitRequest", "携带 group、generationId、memberId", TEAL)
    y = step(b, y, "校验 generation", "不匹配 → ILLEGAL_GENERATION / UNKNOWN_MEMBER_ID", TEAL)
    y = step(b, y, "追加 __consumer_offsets", "key=(group,topic,partition)，value=position", TEAL)
    y = step(b, y, "更新内存缓存", "日志追加成功后才更新", TEAL, arrow_next=False)

    y = section(b, y, "④ 恢复与事务")
    y = step(b, y, "重启 / 重平衡", "读取 committed offset，从 N 接着读", PURPLE)
    y = step(b, y, "崩溃在提交前", "N 未落日志 → 重放，at-least-once", PURPLE)
    y = step(b, y, "事务式提交", "输出与 offset 同事务；read_committed 只看见已提交", PURPLE,
             arrow_next=False)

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
    b, y = header("图 3 · 提交边界决策", "自动提交、失败、rebalance 与 reset",
                  ["不同选择对应丢失、重复或受控的 exactly-once", "提交失败、旧代提交和重置都有自己的边界"])

    y = section(b, y, "① 语义与提交方式")
    y = decision(b, y, "需要严格控制处理完成？",
                 "关闭自动提交，处理完后手动提交", "自动提交：下一次 poll 按 timer 提交")
    y = decision(b, y, "提交失败需要安全重试？",
                 "commitSync 等待并重试", "commitAsync 不重试，交给回调判断")

    y = section(b, y, "② 状态与恢复边界")
    y = decision(b, y, "成员还属于当前 generation？",
                 "可正常提交；revoke 前及时 commitSync", "提交被拒：generation / memberId 失效")
    y = decision(b, y, "没有任何 committed offset？",
                 "按 auto.offset.reset 选起点", "从 committed offset 继续")

    y = section(b, y, "③ 原子性选择")
    y = decision(b, y, "结果与 offset 需要原子生效？",
                 "sendOffsetsToTransaction + read_committed", "至少一次 + 业务幂等")

    y = section(b, y, "④ 后果对照")
    y = card(b, y, ["先提交后处理 → 崩溃丢消息；先处理后提交 → 崩溃重复",
                    "自动提交失败只打日志；关键提交必须自己检查",
                    "旧提交晚到由 generation 拦住，不能覆盖新进度"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-offset"),
                                    (fig2, "fig2-commit-flow"),
                                    (fig3, "fig3-commit-boundary")), 1):
        svg_path = Path(f"/tmp/kafka-k6-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
