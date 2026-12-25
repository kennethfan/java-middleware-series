#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 K2 内容配图（手机版）：稀疏索引定位与零拷贝发送。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, INK, LINE, M, PAPER, SUB, TEAL, W,  # noqa: E402
                        arrow, card, header, rect, render, section, step, svg, txt)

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


def fig2():
    b, y = header("图 2 · 一次 fetch 的端到端路径", "从 offset 到 sendfile",
                  ["输入是 offset 与字节上限", "输出是文件切片，经过网络层才真正搬数据"])

    y = section(b, y, "① 请求进来：先把边界钉住")
    y = step(b, y, "FetchRequest", "offset、maxBytes；maxPosition 截断到 HW/LSO", BLUE)
    y = step(b, y, "floorSegment", "按段 baseOffset 二分，选第一个 ≤ offset 的段", BLUE)

    y = section(b, y, "② 段内定位：索引给粗位置，扫描定批")
    y = step(b, y, "OffsetIndex.lookup", "二分找 ≤ target 的最大索引项", BLUE)
    y = step(b, y, "translateOffset", "遍历批头，直到 lastOffset ≥ target", BLUE)
    y = step(b, y, "read 计算 fetchSize", "同时受 maxPosition 与 maxSize 约束", BLUE,
             arrow_next=False)
    y = card(b, y, ["minOneMessage：首条批过大时，也至少返回这一批",
                    "translateOffset 返回 null → 本次读取为空"], color=TEAL)

    y = section(b, y, "③ 返回的只是视图")
    y = step(b, y, "FetchDataInfo", "记录起点、文件切片和 offsetMetadata", TEAL)
    y = step(b, y, "log.slice(start, fetchSize)", "只记偏移与长度，不读进堆内存", TEAL,
             arrow_next=False)

    y = section(b, y, "④ 写出：传输层决定物理路径")
    y = step(b, y, "FetchResponse", "把切片、HW / LSO 组装成响应", AMBER)
    y = step(b, y, "FileRecords.writeTo", "把文件位置和长度交给通道", AMBER)
    y = step(b, y, "transferFrom → transferTo", "解包目标通道，匹配 JDK 快路径", AMBER)
    y = step(b, y, "Plaintext", "Linux → sendfile：页缓存直达网卡", TEAL, arrow_next=False)
    y = card(b, y, ["分支：TLS 先读入用户态加密；MemoryRecords 没有文件",
                    "压缩批：broker 不解压，压缩字节流仍可零拷贝"], color=BLUE)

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
    b, y = header("图 3 · 边界与失败决策", "索引可以丢，日志不能丢",
                  ["每个边界都有退路：从日志重来、提前滚动或空读",
                   "零拷贝也有边界：TLS 与内存记录会改走用户态"])

    y = section(b, y, "① 查询边界")
    y = decision(b, y, "索引里有 ≤ 目标的条目？",
                 "取最大条目，得到物理位置", "回到段首 (baseOffset, 0)")
    y = decision(b, y, "扫描找到覆盖目标的批？",
                 "返回批起点与大小，交给 read", "返回空读，不越过可读范围")

    y = section(b, y, "② 写入边界")
    y = decision(b, y, "索引条目写满了吗？",
                 "shouldRoll，换新段继续写", "继续向当前索引追加")

    y = section(b, y, "③ 发送边界")
    y = decision(b, y, "明文 + 文件记录？",
                 "transferTo 命中 sendfile", "TLS 加密或内存记录 → 用户态")

    y = section(b, y, "④ 共同原则")
    y = card(b, y, ["索引是路标：缺失可从 .log 重建，不能反过来改日志",
                    "写满就滚：不覆盖旧条目，段提前切换",
                    "读取有上限：maxPosition 挡住 HW/LSO 之后的数据",
                    "发送看路径：只有明文文件通道才有零拷贝"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, (fn, name) in enumerate(((fig1, "fig1-index"),
                                    (fig2, "fig2-fetch-flow"),
                                    (fig3, "fig3-boundary")), 1):
        svg_path = Path(f"/tmp/kafka-k2-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
