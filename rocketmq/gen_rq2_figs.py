#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ2 内容配图（手机版）：CommitLog 与 ConsumeQueue。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 写入、分发与读取主链路", "一份日志，两种视角",
                  ["写只追加 CommitLog，索引后台异步构建",
                   "读先查 20B 索引，再按物理偏移随机读"])

    y = section(b, y, "① 写路径：只追加共享日志")
    y = step(b, y, "生产者发送", "Broker 收到消息", TEAL)
    y = step(b, y, "分配 queueOffset", "按 topic-queue 加锁定位逻辑位置", TEAL)
    y = step(b, y, "appendMessage", "topicQueueLock + putMessageLock 串行追加", TEAL)
    y = step(b, y, "1GB 文件边界", "写满返回 END_OF_FILE，换文件重写整条", TEAL)
    y = step(b, y, "默认 ASYNC_FLUSH", "返回成功 ≠ 每条 fsync，副本兜底", TEAL, arrow_next=False)

    y = section(b, y, "② 分发路径：后台把消息翻译成索引")
    y = step(b, y, "ReputMessageService", "从 reputFromOffset 追到 confirmOffset", BLUE)
    y = step(b, y, "DispatchRequest", "逐条解析消息的队列与偏移", BLUE)
    y = step(b, y, "按事务类型分支", "非事务/commit 写；prepared/rollback 跳过", BLUE)
    y = step(b, y, "ConsumeQueue / IndexFile", "20B 索引；按 key 查的索引", BLUE, arrow_next=False)
    y = card(b, y, ["分发落后反映在 dispatchBehindBytes",
                    "写成功 ≠ 立刻可消费，消费可能停在旧索引"], color=AMBER)

    y = section(b, y, "③ 读路径：先定位，再随机读")
    y = step(b, y, "queueOffset", "消费者要读的逻辑第 N 条", PURPLE)
    y = step(b, y, "ConsumeQueue", "取 20B：物理偏移 8B + 大小 4B + tag 哈希 8B", PURPLE)
    y = step(b, y, "CommitLog.getData", "offset % 1GB 定位文件内位置", PURPLE)
    y = step(b, y, "读消息体", "page cache 命中则快，冷数据变慢", PURPLE, arrow_next=False)

    y = section(b, y, "④ 三种节奏")
    y = card(b, y, ["写入：顺序追加，随队列数增加不增加写路径",
                    "分发：后台顺序读日志 + 追加索引",
                    "消费：索引 + 随机读，追最新数据更容易命中缓存"], color=TEAL)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 恢复与一致性决策", "两份数据怎么对齐",
                  ["ConsumeQueue 可重建，CommitLog 才要保护",
                   "恢复先看退出是否正常，再决定扫描范围"])

    y = section(b, y, "① 启动恢复的顺序")
    y = step(b, y, "recoverConsumeQueue", "先恢复索引，得到 maxPhyOffsetOfConsumeQueue", PURPLE)
    y = step(b, y, "lastExitOK ?", "上次是否正常退出，决定走哪条分支", PURPLE, arrow_next=False)
    y = rows_card(b, y, [
        ("lastExitOK = true", "recoverNormally：从倒数第 3 个文件扫尾、校验"),
        ("lastExitOK = false", "recoverAbnormally：结合索引最大偏移补建"),
    ], color=AMBER, desc_size=13.5, row_h=46)
    y = step(b, y, "recoverTopicQueueTable", "最后恢复每个队列的写位置", PURPLE, arrow_next=False)

    y = section(b, y, "② 边界与处置")
    y = rows_card(b, y, [
        ("正常退出", "扫尾部 3 个文件；无效字节截断到最后有效消息"),
        ("异常退出", "以索引已覆盖位置为界，补齐未分发的 ConsumeQueue"),
        ("索引文件损坏", "删除/截断后用 CommitLog 重放重建"),
        ("重建期间", "broker 对外不可写；耗时随数据量线性增长"),
    ], color=AMBER, desc_size=13.5, row_h=46)

    y = section(b, y, "③ 为什么恢复要先看索引")
    y = card(b, y, ["ConsumeQueue 记录了已索引到的最大物理位置",
                    "这个位置是 CommitLog 截断/补建的分界线",
                    "先索引后日志，两份数据才能对齐"], color=BLUE)

    y = section(b, y, "④ 代价挂在哪")
    y = card(b, y, ["写：一份顺序写，吞吐友好",
                    "读：索引 + 随机读，冷数据有读放大",
                    "恢复：两份数据要一致，重建索引慢",
                    "可靠性：默认异步刷盘，靠主从副本兜底"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, fn in enumerate((fig1, fig2, fig3), 1):
        svg_path = Path(f"/tmp/rq2-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        name = {1: "fig1-store", 2: "fig2-io-flow", 3: "fig3-recovery"}[i]
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
