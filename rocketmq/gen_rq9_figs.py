#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ9 内容配图（手机版）：Kafka vs RocketMQ 两种消息模型。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, SUB, TEAL, card, header, render,  # noqa: E402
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


if __name__ == "__main__":
    svg_path = Path("/tmp/rq9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-compare.png", FIG_DIR / "web" / "fig1-compare.jpg")
