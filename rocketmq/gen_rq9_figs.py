#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ9 内容配图（手机版）：Kafka vs RocketMQ 两种消息模型。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, SUB, TEAL, card, header, render,  # noqa: E402
                        step,
                        rows_card, section, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-Kafka与RocketMQ对比-figs"


def fig1():
    b, y = header("图 1 · Kafka vs RocketMQ", "两种消息模型：日志 vs 队列 + 索引",
                  ["Kafka 分区是一条独立日志", "RocketMQ 队列只是 20B 索引，数据在共享 CommitLog"])

    y = section(b, y, "① 一句话")
    y = rows_card(b, y, [
        ("Kafka：分区 = 独立日志", "每分区 .log/.index/.timeindex + ISR"),
        ("RocketMQ：队列 = 索引", "共享 CommitLog + 每队列 20B ConsumeQueue"),
    ], color=BLUE, desc_size=14)

    y = section(b, y, "② 存储结构")
    y = card(b, y, ["Kafka：RecordBatch 61B 批头；段文件 1GB",
                    "OffsetIndex 8B 条目，每 4096B 一条",
                    "顺序读 + 零拷贝",
                    "RocketMQ：CommitLog 1GB 顺序写（全局共享）",
                    "ConsumeQueue 20B/条（offset 8 + size 4 + tag 8）",
                    "查索引 + 随机读（page cache）"], color=TEAL)

    y = section(b, y, "③ 副本与元数据")
    y = rows_card(b, y, [
        ("Kafka", "分区级 ISR + leader epoch；ZK → KRaft"),
        ("RocketMQ", "Broker 主从（DLedger/Controller）；NameServer 无状态"),
    ], color=BLUE, desc_size=14)

    y = section(b, y, "④ 消费与协调")
    y = rows_card(b, y, [
        ("Kafka：poll 拉取", "Broker 端 GroupCoordinator（JoinGroup/SyncGroup）"),
        ("RocketMQ：Push 封装", "后台拉取 + 长轮询 15s；客户端 Rebalance"),
    ], color=BLUE, desc_size=14)

    y = section(b, y, "⑤ 功能差异")
    y = rows_card(b, y, [
        ("延迟消息", "Kafka：无原生延迟；RocketMQ：18 级 + 时间轮"),
        ("事务", "Kafka：事务协调器 / 流处理 EOS；RocketMQ：半消息 + 回查"),
        ("重试 / 死信", "Kafka：业务自建；RocketMQ：%RETRY%/%DLQ% 内置"),
    ], color=AMBER, desc_size=14)
    b.append(txt(M, y - 2, "Kafka 靠原语 + 生态；RocketMQ 把业务常用能力内置", 14.5, SUB))
    y += 24

    y = section(b, y, "⑥ 怎么选")
    y = rows_card(b, y, [
        ("选 Kafka", "日志采集 · CDC · 流计算 · Kafka Streams"),
        ("选 RocketMQ", "业务消息 · 延迟/事务 · 重试/死信"),
    ], color=TEAL, desc_size=14)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 同一条消息在两边怎么走", "端到端路径对比",
                  ["Kafka：分区独立日志 + 顺序读零拷贝",
                   "RocketMQ：共享 CommitLog + 索引 + 随机读"])

    y = section(b, y, "① Kafka 路径")
    y = step(b, y, "Producer", "批量、压缩、按分区追加", TEAL)
    y = step(b, y, "Partition .log", "段文件 + 稀疏索引（每 4KB）", TEAL)
    y = step(b, y, "ISR 复制", "leader epoch、leader/follower", TEAL)
    y = step(b, y, "Consumer poll()", "按 offset 顺序读 + sendfile", TEAL)
    y = step(b, y, "GroupCoordinator", "JoinGroup / SyncGroup 协调", TEAL, arrow_next=False)

    y = section(b, y, "② RocketMQ 路径")
    y = step(b, y, "Producer", "轮询选队列、按模式发送", BLUE)
    y = step(b, y, "CommitLog", "全局顺序追加 1GB/文件", BLUE)
    y = step(b, y, "后台分发", "异步写每队列 20B ConsumeQueue", BLUE)
    y = step(b, y, "PullMessageService", "异步拉 + Broker 长轮询挂起", BLUE)
    y = step(b, y, "ProcessQueue → listener", "消费后提交进度", BLUE, arrow_next=False)

    y = section(b, y, "③ 读路径差别")
    y = card(b, y, ["Kafka：分区内连续读，零拷贝直达 socket",
                    "RocketMQ：先读索引，再按物理偏移随机读 CommitLog",
                    "冷数据 page cache 不命中时，RocketMQ 读放大更明显",
                    "消费协调：Kafka 在 Broker，RocketMQ 在客户端 Rebalance"], color=AMBER)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 能力边界与选型决策", "不是同一件事的“事务”",
                  ["Kafka 强在日志流与副本一致性",
                   "RocketMQ 强在业务消息功能开箱即用"])

    y = section(b, y, "① 事务不是一回事")
    y = rows_card(b, y, [
        ("Kafka 事务", "transactional.id + 协调器 + read_committed / LSO"),
        ("RocketMQ 事务消息", "半消息 + 本地事务 + 回查，业务最终一致"),
        ("消费语义", "两者都可能重复，exactly-once 需幂等或事务配合"),
    ], color=AMBER, desc_size=13.5, row_h=46)

    y = section(b, y, "② 能力边界")
    y = rows_card(b, y, [
        ("延迟 / 重试 / 死信", "Kafka 无原生，业务组合；RocketMQ 内置"),
        ("副本与元数据", "Kafka 分区级 ISR + KRaft；RocketMQ Broker 级主从 + NameServer"),
        ("读路径", "Kafka 顺序读 + 零拷贝；RocketMQ 索引 + 随机读"),
        ("生态", "Kafka Streams / Connect 广；RocketMQ 业务消息场景强"),
    ], color=BLUE, desc_size=13.5, row_h=46)

    y = section(b, y, "③ 选型决策")
    y = card(b, y, ["日志采集 / CDC / 流计算 / Flink 生态 → Kafka",
                    "电商订单 / 支付 / 延迟关单 / 事务消息 → RocketMQ",
                    "迁移不能搬磁盘：双写 + 影子消费 + 灰度切换"], color=TEAL)

    y = section(b, y, "④ 记住这些默认值")
    y = card(b, y, ["Kafka：acks=all · 幂等默认开 · batch 16KB",
                    "Kafka：RecordBatch 61B · 索引条目 8B",
                    "RocketMQ：CommitLog 1GB · ConsumeQueue 20B",
                    "RocketMQ：发送超时 3s · 重试 2 次 · 消费线程 20"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, (fn, name) in enumerate(((fig1, "fig1-compare"),
                                    (fig2, "fig2-path-compare"),
                                    (fig3, "fig3-boundary")), 1):
        svg_path = Path(f"/tmp/rq9-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
