#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ2 内容配图（手机版）：CommitLog 与 ConsumeQueue。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-CommitLog与ConsumeQueue-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 存储分离", "CommitLog 与 ConsumeQueue",
                  ["写一份（共享日志）", "读两份（20B 索引 + 随机读）"])

    y = section(b, y, "① 写：所有队列共享一份 CommitLog")
    y = step(b, y, "Producer", "发送", TEAL)
    y = step(b, y, "assignOffset", "queueOffset", TEAL)
    y = step(b, y, "CommitLog", "顺序追加 1GB/文件", TEAL)
    y = step(b, y, "异步刷盘", "ASYNC_FLUSH", TEAL, arrow_next=False)
    y = card(b, y, ["写入只追加 CommitLog",
                    "topicQueueLock 分配到队列 + putMessageLock 全局串行"], color=BLUE)

    y = section(b, y, "② 分发：后台异步构建索引")
    y = step(b, y, "ReputMessageService", "doReput", AMBER)
    y = step(b, y, "DispatchRequest", "解析", AMBER)
    y = step(b, y, "ConsumeQueue", "20B 索引", AMBER)
    y = step(b, y, "IndexFile", "按 key 查（可选）", AMBER, arrow_next=False)
    y = card(b, y, ["写入成功 ≠ 立刻可消费",
                    "分发落后 = dispatchBehindBytes()"], color=AMBER)

    y = section(b, y, "③ 读：查索引，再读 CommitLog")
    y = step(b, y, "queueOffset", "逻辑位置", BLUE)
    y = step(b, y, "ConsumeQueue", "取 20B 条目", BLUE)
    y = step(b, y, "commitLogOffset", "物理位置", BLUE)
    y = step(b, y, "CommitLog", "随机读（page cache）", BLUE, arrow_next=False)
    y = card(b, y, ["读放大：冷数据 page cache 不命中时变慢",
                    "读最新数据通常命中"], color=TEAL)

    y = section(b, y, "④ ConsumeQueue 条目：严格 20 字节")
    y = card(b, y, ["CommitLog 物理偏移 8B",
                    "消息大小 4B",
                    "Tag 哈希 8B"], color=TEAL)

    y = section(b, y, "⑤ 恢复：两份数据对齐")
    y = step(b, y, "recoverConsumeQueue", "得到 maxPhy", PURPLE)
    y = step(b, y, "recoverNormally", "lastExitOK / 倒数第 3 文件", PURPLE)
    y = step(b, y, "recoverAbnormally", "异常退出", PURPLE)
    y = step(b, y, "recoverTopicQueueTable", "队列写位置", PURPLE, arrow_next=False)
    y = card(b, y, ["ConsumeQueue 可重建",
                    "CommitLog 和多副本才是真正要保护的"], color=AMBER)

    y = section(b, y, "⑥ 默认值")
    y = card(b, y, ["mappedFileSizeCommitLog = 1GB",
                    "mappedFileSizeConsumeQueue = 6MB（300000 × 20B）",
                    "flushDiskType = ASYNC_FLUSH",
                    "messageIndexEnable = true"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/rq2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-store.png", FIG_DIR / "web" / "fig1-store.jpg")
