#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 HBase 子系列索引页配图（手机版）：8 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("基础与读写 · 3 篇", "骨架 · 写路径 WAL/MemStore · 读路径与 BlockCache", BLUE, [
            ("① 三层骨架", "HMaster/RS/ZK；Region/Store/HFile；三层骨架"),
            ("② 写入路径 WAL/MemStore", "doMiniBatchMutate 6 步；WAL/AsyncFSWAL；MemStore 双缓冲"),
            ("③ 读取路径与 BlockCache", "Get=new Scan；StoreScanner/KeyValueHeap；LruBlockCache 0.4"),
        ]),
        ("合并与恢复 · 2 篇", "Compaction/Split · SCP/Procedure V2/WAL 分裂", TEAL, [
            ("④ Compaction 与 Region 分裂", "ExploringCompactionPolicy；SteppingSplitPolicy；Reference 不搬数据"),
            ("⑤ 高可用与 WAL 恢复", "SCP meta 优先；RegionProcedureStore；recovered.edits"),
        ]),
        ("并发、索引与运维 · 3 篇", "MVCC · RowKey 与二级索引 · 内存/Flush/BlockCache 运维", PURPLE, [
            ("⑥ MVCC 与并发读写", "writeNumber/readPt；complete 队列；smallestReadPoint 护版本"),
            ("⑦ RowKey 设计与二级索引", "RowKey 32767/字节序；splitKeys→N+1 Region；CP 索引无跨表事务"),
            ("⑧ HBase 运维与调优", "0.4+0.4+空闲堆；HeapMemoryManager 默认关；Flush 16/90s"),
        ]),
    ]
    return knowledge_map(
        "HBase 子系列 8 篇",
        ["骨架/写/读 → 合并/恢复 → MVCC/RowKey/运维",
         "HBase 2.6.7 · 核心 5 + 扩展 3 · 约 4.93 万字"],
        groups,
        ["源码版本：Apache HBase 2.6.7（rel/2.6.7）",
         "核心 5 篇 + 扩展 3 篇 · 按 ① → ⑧ 或主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
