#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K8 内容配图（手机版）：Controller 与元数据管理。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        section, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-controller.png", FIG_DIR / "web" / "fig1-controller.jpg")
