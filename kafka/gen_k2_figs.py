#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K2 内容配图（手机版）：稀疏索引定位与零拷贝发送。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, TEAL, card, header, render,  # noqa: E402
                        section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-稀疏索引与零拷贝-figs"


def fig1():
    b, y = header("图 1 · Kafka 读路径", "找到它，再发出它",
                  ["稀疏索引把 offset 翻成物理位置", "零拷贝把数据送进 socket"])

    y = section(b, y, "① 一次 fetch 的定位流程")
    y = step(b, y, "floorSegment", "按 baseOffset 找段", BLUE)
    y = step(b, y, "offsetIndex.lookup", "二分找 ≤ 目标的条目", BLUE)
    y = step(b, y, "searchForOffset", "顺序扫 ≤ 4KB", BLUE)
    y = step(b, y, "log.slice", "返回文件切片视图", BLUE, arrow_next=False)

    y = section(b, y, "② OffsetIndex：8 字节一条，稀疏")
    y = card(b, y, ["relative offset 4B + physical position 4B",
                    "每 4096B 日志记一条",
                    "默认上限 10MB（约 131 万条）",
                    "warm 区：先查最后 8192B（热点索引页常驻 page cache）"], color=BLUE)

    y = section(b, y, "③ TimeIndex：12 字节一条")
    y = card(b, y, ["timestamp 8B + relative offset 4B",
                    "仅在 timestamp 变大时追加",
                    "与 OffsetIndex 联手完成「按时间查」"], color=TEAL)

    y = section(b, y, "④ 零拷贝发送：数据不进 JVM 堆")
    y = step(b, y, "FileRecords.writeTo", "文件记录", AMBER)
    y = step(b, y, "transferFrom", "通道传输", AMBER)
    y = step(b, y, "PlaintextTransportLayer", "传输层", AMBER)
    y = step(b, y, "FileChannel.transferTo", "→ Linux sendfile", AMBER, arrow_next=False)
    y = card(b, y, ["页缓存 → 网卡，省掉内核→用户态→内核两次拷贝",
                    "TransferableChannel 解包目标通道",
                    "命中 JDK transferTo 快路径"], color=TEAL)

    y = section(b, y, "⑤ 边界与数字")
    y = card(b, y, ["TLS/SSL：要加密就必须进用户态，零拷贝失效",
                    "压缩：批级压缩，broker 不解压，压缩字节流照样零拷贝",
                    "索引满：shouldRoll 里 offsetIndex().isFull()",
                    "→ 触发段提前滚动",
                    "一次定位 = 选段 O(logN) + 索引二分 O(logN)",
                    "+ 顺序扫 ≤ log.index.interval.bytes"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/kafka-k2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-index.png", FIG_DIR / "web" / "fig1-index.jpg")
