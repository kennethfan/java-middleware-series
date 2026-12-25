#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K1 内容配图（手机版）：日志模型、写入/定位流程、Segment 生命周期。"""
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


def fig2():
    b, y = header("图 2 · 写入与定位流程", "从 append 到可读 offset",
                  ["写入只落在 active segment 末尾；索引稀疏",
                   "读取：offset → 索引二分 → 顺序扫 data"])

    y = section(b, y, "① 追加：数据先进入页缓存")
    y = step(b, y, "Log.append", "分区日志入口，校验并找到本地日志", BLUE)
    y = step(b, y, "LocalLog.append", "写 activeSegment；返回后更新 LEO", BLUE)
    y = step(b, y, "LogSegment.append", "记下写入前 physicalPosition", BLUE)
    y = step(b, y, "FileRecords.append", "writeFullyTo(channel)；size 增加", BLUE)
    y = step(b, y, "返回 LEO", "lastOffset + 1 = 下一条可读位置", BLUE, arrow_next=False)

    y = section(b, y, "② 写索引：先判断，再累加")
    y = step(b, y, "bytesSinceLastIndexEntry > 4096？", "默认 index.interval.bytes=4096", TEAL)
    y = step(b, y, "是：写索引", "offsetIndex.append(largestOffset, physicalPosition)", TEAL)
    y = step(b, y, "timeIndex.maybeAppend(...)", "记录最大时间戳对应的偏移，计数清零", TEAL)
    y = step(b, y, "否：只累加", "bytesSinceLastIndexEntry += records.sizeInBytes()", TEAL)
    y = step(b, y, "结果", "每约 4KB 一条稀疏索引，指向批次起点", TEAL, arrow_next=False)

    y = section(b, y, "③ 读取：先定位段，再扫一小段")
    y = step(b, y, "按 offset 找段", "段文件名 = base offset，左补零可字典序比较", TEAL)
    y = step(b, y, "OffsetIndex 二分", "找到 offset ≤ 目标的最大索引项", TEAL)
    y = step(b, y, "从 physicalPosition 顺序扫", "越过目标 offset 之前最多约一个索引间隔", TEAL)
    y = step(b, y, "定位批次", "解压 + CRC 校验 → 按 delta 解出 Record", TEAL, arrow_next=False)

    y = section(b, y, "④ 边界与易错点")
    y = card(b, y, [
        "physicalPosition 是写入前文件大小，索引指向批次开头",
        "索引条件先判断再累加：首条索引要等累计超过 4KB",
        "索引满、offset 差超 32 位、段大小/时间超限都会触发 roll",
        "读完不等于删除：消费者 offset 与 retention 完全不挂钩",
    ], color=AMBER)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · Segment 生命周期", "为什么删除和压缩都简单",
                  ["active 只追加 → roll 后不可变",
                   "两条清理路径：delete 整段删 / compact 重写替换"])

    y = section(b, y, "① 状态流转")
    y = step(b, y, "active", "当前写段：append + 稀疏索引，只追加", BLUE)
    y = step(b, y, "roll", "大小 / 时间 / 索引满 / offset 差超 int32", BLUE)
    y = step(b, y, "immutable", "旧段只读：可并发读、复制、压缩", TEAL)
    y = step(b, y, "两条分支", "delete 整段删除；compact 写新段再替换", TEAL, arrow_next=False)

    y = section(b, y, "② 清理策略")
    y = rows_card(b, y, [
        ("delete（默认）", "retention 到期：整段删除 .log / .index / .timeindex"),
        ("compact", "按 key 保留最新值：写新段，原子替换旧段"),
    ], color=TEAL, desc_size=13.5)

    y = section(b, y, "③ 为什么能这么简单")
    y = card(b, y, [
        "段不可变：清理不改正在被读取的旧段",
        "消费者 offset 独立：删除与消费进度无关",
        "roll 后旧段只读：副本读取可共享页缓存",
        "active segment 不参与 compaction",
        "tombstone（value=null）延后 delete.retention.ms 清理",
    ], color=BLUE)
    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, fn in enumerate((fig1, fig2, fig3), 1):
        svg_path = Path(f"/tmp/kafka-k1-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        name = {1: "fig1-log", 2: "fig2-write-index", 3: "fig3-segment-lifecycle"}[i]
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
