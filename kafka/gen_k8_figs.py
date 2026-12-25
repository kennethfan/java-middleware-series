#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K8 内容配图（手机版）：Controller 选举、元数据写入与失败边界。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, LINE, M, PAPER, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-Controller与元数据管理-figs"


def fig1():
    b, y = header("图 1 · Kafka Controller", "Controller 与元数据：从 ZK 到 KRaft",
                  ["只有一个 active controller 做决策", "元数据本身，在 KRaft 里是一条日志"])

    y = section(b, y, "① Controller 管什么")
    y = card(b, y, ["Topic 生命周期 · 分区 leader 选举",
                    "ISR 变更 · 副本重分配",
                    "Broker 注册/心跳 · 配置 / ACL / 配额",
                    "同一时间只有一个 active controller；其他待命 / standby"], color=BLUE)

    y = section(b, y, "② ZooKeeper 模式")
    y = card(b, y, ["选主：在 ZK 创建临时节点 /controller",
                    "元数据存 ZK",
                    "变更通过 LeaderAndIsrRequest /",
                    "UpdateMetadataRequest 下发",
                    "controllerEpoch 递增；旧 controller 的写入被拒绝"], color=AMBER)

    y = section(b, y, "③ KRaft 模式")
    y = card(b, y, ["controller quorum 用 Raft 选主",
                    "quorum leader = active controller",
                    "元数据存在 Kafka 自己的日志 __cluster_metadata",
                    "standby 只 replay",
                    "broker 通过元数据日志同步；fenced / unfence 控制资格"], color=TEAL)

    y = section(b, y, "④ QuorumController：单线程事件状态机")
    y = card(b, y, ["事件队列 → control manager → ControllerResult",
                    "append Raft 日志；提交后 Future 完成",
                    "active 已乐观应用；standby 在 commit 时 replay",
                    "renounce 时：未提交的请求全部失败",
                    "没写进日志的变更不会宣称成功"], color=BLUE)

    y = section(b, y, "⑤ 关键默认值")
    y = card(b, y, ["broker.heartbeat.interval.ms = 2000",
                    "broker.session.timeout.ms = 9000",
                    "metadata.log.max.record.bytes.between.snapshots = 20MB",
                    "metadata.log.max.snapshot.interval.ms = 1 小时"], color=TEAL)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 一次元数据变更的端到端路径", "从请求到 broker 生效",
                  ["active controller 生成记录", "Raft 提交后 Future 才完成"])

    y = section(b, y, "① 请求进入事件队列")
    y = step(b, y, "Client / Broker 请求", "CreateTopics、AlterPartition、BrokerHeartbeat", BLUE)
    y = step(b, y, "QuorumController 事件队列", "单线程按序处理；先检查 active", BLUE)

    y = section(b, y, "② 生成记录与提交")
    y = step(b, y, "control manager", "生成 ControllerResult：元数据记录 + 应答", TEAL)
    y = step(b, y, "append 元数据日志", "__cluster_metadata；记录带 offset / term", TEAL)
    y = step(b, y, "乐观 replay", "先应用到 active 内存状态，再等 Raft 复制", TEAL)
    y = step(b, y, "quorum 提交", "Future 完成；active 推进 purgatory", TEAL, arrow_next=False)

    y = section(b, y, "③ 传播到 broker")
    y = step(b, y, "broker 拉取元数据日志", "MetadataRequest 增量同步", AMBER)
    y = step(b, y, "更新 MetadataCache", "分区、leader、ISR、配置进入本地视图", AMBER)
    y = step(b, y, "后续请求生效", "leader 选举、ISR 变更、配置按新状态执行", AMBER,
             arrow_next=False)

    y = section(b, y, "④ 失败与边界")
    y = card(b, y, ["不是 active → WrongController / NOT_CONTROLLER",
                    "主动 renounce / 丢多数 → 未提交请求 failAll",
                    "standby 只 replay，不处理写决策",
                    "旧 leader 的 term / epoch 过期 → 请求被拒"], color=BLUE)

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
    b, y = header("图 3 · Controller 状态与失败边界", "谁能写、何时算成功",
                  ["active 是唯一 writer；未提交不算成功", "broker 心跳超时先 fence，恢复后再 unfence"])

    y = section(b, y, "① 角色与交接")
    y = step(b, y, "Standby", "只 replay 已提交日志，等待选举", TEAL)
    y = step(b, y, "Candidate", "Raft 投票 / ZK 抢临时节点", TEAL)
    y = step(b, y, "Active", "唯一 writer；事件队列顺序处理", TEAL)
    y = step(b, y, "Renounce / Fenced", "主动让位或失去资格；未提交操作失败", TEAL, arrow_next=False)

    y = section(b, y, "② 写入与提交边界")
    y = decision(b, y, "当前是 active controller？",
                 "处理请求并生成元数据记录", "拒绝：WrongController / NOT_CONTROLLER")
    y = decision(b, y, "记录已被 quorum 提交？",
                 "Future 完成；standby 可 replay", "不宣称成功；renounce 时 failAll")

    y = section(b, y, "③ Broker 资格")
    y = decision(b, y, "broker 心跳在 session.timeout 内？",
                 "保持 unfenced，可当 leader / 进 ISR", "fence：取消 leader / ISR 资格")

    y = section(b, y, "④ 快照与恢复")
    y = card(b, y, ["新记录达 20MB，或距上次快照满 1 小时 → 生成快照",
                    "快照 + 增量日志恢复状态，不用从头 replay",
                    "SnapshotRegistry 保留版本，支持回滚未提交变更"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-controller"),
                                    (fig2, "fig2-metadata-write"),
                                    (fig3, "fig3-controller-boundary")), 1):
        svg_path = Path(f"/tmp/kafka-k8-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
