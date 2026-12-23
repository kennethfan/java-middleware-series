#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K1 内容配图（手机版）：日志模型、段文件、RecordBatch 批头与写入路径。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-日志而不是队列-figs"


def fig1():
    b, y = header("图 1 · Kafka 日志模型", "日志，而不是队列",
                  ["Topic → Partition → Segment → RecordBatch", "只追加、不删除、靠 offset 读"])

    y = section(b, y, "① 队列 vs 日志")
    y = rows_card(b, y, [
        ("队列：消费即删", "broker 记录投递/确认；一条消息通常只被一个消费者消费"),
        ("日志：只追加", "消费者各自维护 offset；同一份数据可被多个消费组重读"),
    ], color=BLUE, desc_size=14)

    y = section(b, y, "② 一个分区 = 一串段文件（Segment）")
    y = card(b, y, ["00000000000000000000.log",
                    ".index / .timeindex / .txnindex",
                    "文件名 = base offset 左补零到 20 位",
                    "ls 字典序 = 数值序",
                    "默认：segment 1GB / 7 天",
                    "索引每 4096 字节一条（稀疏）"], color=TEAL)

    y = section(b, y, "③ RecordBatch 批头：固定 61 字节")
    y = card(b, y, ["BaseOffset 8 · Length 4 · LeaderEpoch 4",
                    "Magic 1 · CRC 4 · Attributes 2",
                    "LastOffsetDelta 4 · BaseTimestamp 8 · MaxTimestamp 8",
                    "ProducerId 8 · ProducerEpoch 2",
                    "BaseSequence 4 · RecordsCount 4",
                    "批内 Record 用 delta 编码：OffsetDelta / TimestampDelta",
                    "单条开销上限 21 字节"], color=BLUE)

    y = section(b, y, "④ 写入路径：顺序追加")
    y = step(b, y, "Log.append", "分区日志入口", BLUE)
    y = step(b, y, "LocalLog.append", "本地日志", BLUE)
    y = step(b, y, "LogSegment.append", "段文件", BLUE)
    y = step(b, y, "FileRecords.append", "→ 页缓存", BLUE, arrow_next=False)
    y = card(b, y, ["MemoryRecords.writeFullyTo(channel) → 页缓存",
                    "索引每 4096B 一条 → offsetIndex.append"], color=TEAL)

    y = section(b, y, "⑤ 为什么用日志，以及代价")
    y = card(b, y, ["为什么：顺序写 + 批量 + 压缩；broker 不用追踪每个消费者",
                    "代价：不能消费即删",
                    "只能按 retention 整段淘汰，或用 compact 按 key 保留"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-log.png", FIG_DIR / "web" / "fig1-log.jpg")
