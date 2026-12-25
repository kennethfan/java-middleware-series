#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K5 内容配图（手机版）：加入组时序、状态机、超时与默认值。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, LINE, M, PAPER, PURPLE, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, rows_card, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-消费者组与rebalance-figs"


def fig1():
    b, y = header("图 1 · Kafka 消费者组", "rebalance：谁消费哪个分区",
                  ["中心化协调器", "JoinGroup 收订阅，leader 分配，SyncGroup 下发"])

    y = section(b, y, "① 三步协议")
    y = step(b, y, "JoinGroup", "上报订阅、等成员到齐、选 leader", BLUE)
    y = step(b, y, "leader 分配", "按分配策略算出每个成员的分区", BLUE)
    y = step(b, y, "SyncGroup", "leader 上报 → 协调器下发", BLUE, arrow_next=False)

    y = section(b, y, "② 组状态机（GroupMetadata）")
    y = card(b, y, ["Empty：无成员",
                    "PreparingRebalance：等成员加入",
                    "CompletingRebalance：等 leader 分配",
                    "Stable：正常消费"], color=TEAL)
    y = card(b, y, ["Stable --(新成员 / 离组 / 心跳超时 / 订阅或分区变化)-->",
                    "PreparingRebalance",
                    "另有 Dead 终态；generationId 每轮新分配递增"], color=AMBER)

    y = section(b, y, "③ 触发 rebalance 的原因")
    y = card(b, y, ["成员加入 / 离开 / 心跳超时",
                    "订阅变化 · metadata 变化（分区数）· max.poll 超时",
                    "空组首次加入有 group.initial.rebalance.delay.ms（3s）"], color=AMBER)

    y = section(b, y, "④ 关键默认值")
    y = card(b, y, ["session.timeout.ms = 45000 · heartbeat.interval.ms = 3000",
                    "max.poll.interval.ms = 300000",
                    "group.initial.rebalance.delay.ms = 3000",
                    "__consumer_offsets = 50 分区"], color=BLUE)

    y = section(b, y, "⑤ 分配策略")
    y = rows_card(b, y, [
        ("RangeAssignor", "按 topic 连续区间，简单但不一定均匀"),
        ("RoundRobinAssignor", "所有分区轮询，更均匀"),
        ("StickyAssignor", "尽量保持原分配，减少抖动"),
        ("CooperativeStickyAssignor", "粘性 + 增量（先 revoke 再 assign）"),
    ], color=PURPLE, title_size=15.5, desc_size=13.5)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 加入组的端到端时序", "从 FindCoordinator 到分区生效",
                  ["新成员先拿 memberId 才真正加入", "leader 在客户端算分配，协调器只转发"])

    y = section(b, y, "① 找组与申请身份")
    y = step(b, y, "FindCoordinator", "group.id hash 到 __consumer_offsets 分区，找 leader", BLUE)
    y = step(b, y, "JoinGroup（空 memberId）", "带订阅、策略、session / rebalance timeout", BLUE)
    y = step(b, y, "MEMBER_ID_REQUIRED", "登记 pending member，返回新 memberId", BLUE)
    y = step(b, y, "JoinGroup（带 memberId）", "重发；组进入 PreparingRebalance", BLUE,
             arrow_next=False)

    y = section(b, y, "② 等成员到齐，选出 leader")
    y = step(b, y, "等待成员到齐", "所有已知成员重新加入；空组有 initial delay", TEAL)
    y = step(b, y, "initNextGeneration", "generationId+1；选共同协议；切 CompletingRebalance", TEAL)
    y = step(b, y, "JoinGroup 响应", "leader 拿全员订阅；follower 拿空分配任务", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 分配与生效")
    y = step(b, y, "leader 运行 assignor", "Range / CooperativeSticky 算出每个成员的分区", AMBER)
    y = step(b, y, "SyncGroup", "leader 上报；follower 空请求等；协调器保存并下发", AMBER)
    y = step(b, y, "onJoinComplete", "COOPERATIVE 先 revoke 差额，再 assign，触发回调", AMBER)
    y = step(b, y, "Stable", "心跳维持；提交 offset 时 generation 校验", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与重试")
    y = card(b, y, ["MEMBER_ID_REQUIRED → 带新 memberId 自动重试",
                    "REBALANCE_IN_PROGRESS → 重新 JoinGroup",
                    "ILLEGAL_GENERATION → 旧代提交被拒，重新加入",
                    "NOT_COORDINATOR → 重新 FindCoordinator",
                    "FENCED_INSTANCE_ID → 静态成员同 id 重叠"], color=BLUE)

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
    b, y = header("图 3 · 状态与超时边界", "两套状态机，两类超时",
                  ["协调器看成员是否到齐；成员看心跳与 poll", "新一轮 rebalance 递增 generationId，旧代失效"])

    y = section(b, y, "① 协调器上的 GroupMetadata")
    y = step(b, y, "Empty", "无成员；收到 JoinGroup → PreparingRebalance", BLUE)
    y = step(b, y, "PreparingRebalance", "收 JoinGroup；等成员到齐或 rebalanceTimeout", BLUE)
    y = step(b, y, "CompletingRebalance", "leader 已选；generation +1；等 SyncGroup", BLUE)
    y = step(b, y, "Stable", "分配已下发；正常心跳与消费", BLUE, arrow_next=False)
    y = card(b, y, ["成员全退 → Empty；组再次变化 → PreparingRebalance",
                    "Dead：元数据被清理，不再服务"], color=TEAL)

    y = section(b, y, "② 客户端成员状态")
    y = step(b, y, "UNJOINED", "尚未加入；发 JoinGroup", TEAL)
    y = step(b, y, "PREPARING_REBALANCE", "已发 JoinGroup，等响应", TEAL)
    y = step(b, y, "COMPLETING_REBALANCE", "已收 JoinGroup，等分配", TEAL)
    y = step(b, y, "STABLE", "拿到分配，发心跳；REBALANCE_IN_PROGRESS 再入组", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 两类超时")
    y = decision(b, y, "心跳在 session.timeout 内？",
                 "协调器续期成员", "移除成员，触发 rebalance")
    y = decision(b, y, "两次 poll 间隔 ≤ max.poll？",
                 "继续消费与心跳", "客户端主动离组，触发 rebalance")

    y = section(b, y, "④ 触发与 fencing")
    y = card(b, y, ["成员加入 / 离开 / 订阅或分区数变化 → 重新加入",
                    "generationId 递增；提交 offset 带 generation 校验",
                    "静态成员在 session 窗口内可用同 instance.id 回归",
                    "同 instance.id 重叠实例会被 FENCED_INSTANCE_ID 顶替"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-rebalance"),
                                    (fig2, "fig2-join-sequence"),
                                    (fig3, "fig3-rebalance-states")), 1):
        svg_path = Path(f"/tmp/kafka-k5-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
