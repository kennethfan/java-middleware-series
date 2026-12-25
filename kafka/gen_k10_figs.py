#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K10 内容配图（手机版）：调优地图、可靠性链与边界决策。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, INK, LINE, M, PAPER, PURPLE, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-调优与监控-figs"


def fig1():
    b, y = header("图 1 · Kafka 调优", "吞吐、延迟与可靠性三角",
                  ["没有全都最好的配置", "每次调参都是在三角上移动"])

    y = section(b, y, "① 三角：每个参数都在一边上移动")
    y = card(b, y, ["吞吐：批量 · 压缩 · 顺序写",
                    "延迟：linger · fetch wait · 业务",
                    "可靠性：acks=all · minISR · 多副本",
                    "linger↑ → 延迟↑；acks=all → 延迟/成本↑",
                    "小批 / 短 wait → 吞吐↓",
                    "第一步：确认业务更在意哪一个"], color=BLUE)

    y = section(b, y, "② 三套典型配置（方向，具体数值要压测）")
    y = card(b, y, ["吞吐优先：batch 64KB~256KB · linger 5~20ms",
                    "延迟优先：batch 16KB · linger 0",
                    "可靠性优先：batch 32KB~64KB",
                    "事务 + read_committed"], color=AMBER)

    y = section(b, y, "③ 关键监控：先看哪里")
    y = card(b, y, ["Broker：UnderReplicatedPartitions",
                    "UnderMinIsrPartitionCount · ActiveControllerCount = 1",
                    "Producer：batch-size-avg · record-error-rate",
                    "bufferpool-wait-time · request-latency-avg",
                    "Consumer：records-lag-max · records-consumed-rate",
                    "fetch-latency-avg · rebalance-rate-per-hour"], color=TEAL)

    y = section(b, y, "④ 调优闭环")
    y = step(b, y, "量基线", "先有数据", PURPLE)
    y = step(b, y, "找瓶颈", "只改一处", PURPLE)
    y = step(b, y, "观测", "p99 / 吞吐 / 错误率", PURPLE)
    y = step(b, y, "留回滚", "不要一次改十个参数", PURPLE, arrow_next=False)

    b.append(txt(M, y - 2, "acks=all 要配合 min.insync.replicas + unclean=false",
                 14.5, INK, "600"))
    b.append(txt(M, y + 20, "+ 复制因子，才真正不丢", 14.5, INK, "600"))
    y += 44

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 一条消息的调优地图", "从攒批到提交，参数作用在哪",
                  ["每个参数都对应路径上的一次等待 / 复制 / 拷贝", "先量基线，再动瓶颈段"])

    y = section(b, y, "① 生产端")
    y = step(b, y, "Producer 攒批", "batch.size / linger.ms；buffer.memory 兜底", BLUE)
    y = step(b, y, "压缩", "compression.type 批级生效；批越大收益越高", BLUE)
    y = step(b, y, "发送与确认", "acks=all + minISR + RF；HW 追上才返回", BLUE,
             arrow_next=False)

    y = section(b, y, "② Broker 与副本")
    y = step(b, y, "顺序追加页缓存", "不每条 fsync；留内存给 page cache", TEAL)
    y = step(b, y, "ISR 复制", "num.replica.fetchers / replica.fetch.*；HW 推进", TEAL)
    y = step(b, y, "保留与磁盘", "segment / retention / compression；副本因子", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 消费端")
    y = step(b, y, "fetch 拉取", "fetch.min/max/wait；max.partition.fetch.bytes", AMBER)
    y = step(b, y, "poll 交付", "max.poll.records；FetchBuffer", AMBER)
    y = step(b, y, "业务处理", "p99；超过 max.poll.interval 就离组", AMBER)
    y = step(b, y, "提交 offset", "commitSync / Async；lag 收敛", AMBER, arrow_next=False)

    y = section(b, y, "④ 每一段的观测点")
    y = card(b, y, ["Producer：batch-size-avg / record-error-rate",
                    "bufferpool-wait / request-latency",
                    "Broker：UnderReplicated / RequestHandlerAvgIdlePercent",
                    "Consumer：lag / records-consumed-rate / fetch-latency",
                    "资源：CPU / 磁盘 IO / 网络 / page cache"], color=BLUE)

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
    b, y = header("图 3 · 可靠性配置链", "少一环，就可能以为可靠",
                  ["acks=all 只是一环", "可靠性要连同 minISR、副本、选举、幂等一起看"])

    y = section(b, y, "① 写入确认")
    y = decision(b, y, "acks=all？",
                 "等当前 ISR 全部复制", "leader 写成功即返回")
    y = section(b, y, "② 副本下限")
    y = decision(b, y, "minISR ≥ 2 且 RF = 3？",
                 "ISR 缩水仍保留一次容错", "ISR 到 1 也能写入，leader 挂就丢")
    y = section(b, y, "③ 选举边界")
    y = decision(b, y, "unclean.leader.election.enable=false？",
                 "不从非 ISR 选主", "可能选到缺数据的副本")
    y = section(b, y, "④ 重试去重")
    y = decision(b, y, "enable.idempotence=true？",
                 "重试不重复写", "重试可能重复 / 乱序")

    y = section(b, y, "⑤ 资源边界")
    y = card(b, y, ["log.flush.* 默认 MAX：靠副本 + 页缓存",
                    "不是每条 fsync；JVM 堆不要挤占 page cache",
                    "分区不是越多越好；句柄、副本线程、元数据都会涨",
                    "压缩选型看 CPU 与网络/磁盘谁更紧"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-tuning"),
                                    (fig2, "fig2-tuning-map"),
                                    (fig3, "fig3-reliability-chain")), 1):
        svg_path = Path(f"/tmp/kafka-k10-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
