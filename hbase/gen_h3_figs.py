#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H3 内容配图（手机版）：HBase 读取路径（StoreScanner / HFile / BlockCache）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-读取路径与BlockCache-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase 读取路径", "一次 Get/Scan：堆归并，再查 HFile",
                  ["RPC → HRegion → RegionScannerImpl → StoreScanner",
                   "HStore：MemStore + StoreFileScanner → KeyValueHeap"])
    y = section(b, y, "① 入口：Get 也是 Scan", ORANGE)
    y = step(b, y, "RSRpcServices.get/scan", "定位 Region；scan 还要拿 scanner lease", ORANGE)
    y = step(b, y, "HRegion.getInternal", "Get → new Scan(get) → getScanner", ORANGE)
    y = step(b, y, "RegionScannerImpl", "readPt + 每 CF 一个 StoreScanner", ORANGE)
    y = step(b, y, "HStore.getScanners", "命中 HFile + MemStore active/snapshot", ORANGE, arrow_next=False)

    y = section(b, y, "② StoreScanner：先筛文件，再建堆", ORANGE)
    y = card(b, y, [
        "StoreScanner：选文件 → seek → resetKVHeap",
        "过滤：TTL / key range / Bloom 先筛 HFile",
        "Bloom 默认 ROW：只对 Get 点查；范围 Scan 返回 true",
        "MemStore：active + snapshot 两个 scanner 来源",
        "KeyValueHeap：按 Comparator 归并；readPt 跳过新写",
    ], color=BLUE)

    y = section(b, y, "③ HFile：BlockIndex 定位 → BlockCache → HDFS", ORANGE)
    y = step(b, y, "HFileScanner.seekTo", "先问 dataBlockIndexReader", ORANGE)
    y = step(b, y, "BlockIndex 二分", "root key → intermediate/leaf → data", ORANGE)
    y = step(b, y, "readBlock(offset)", "BlockCacheKey 先查 BlockCache", ORANGE)
    y = step(b, y, "miss 读 HDFS", "readBlockData → unpack → 回填 cache", ORANGE)
    y = step(b, y, "块内查找", "nextIndexedKey 范围内 reseek 不重读 index", ORANGE, arrow_next=False)

    y = section(b, y, "④ BlockCache：默认 L1，L2 可选", TEAL)
    y = card(b, y, [
        "L1 LruBlockCache：hfile.block.cache.size=0.4 堆",
        "优先级 SINGLE / MULTI / MEMORY = 25 / 50 / 25",
        "L2 BucketCache 默认关（ioengine 空、size=0）",
        "Combined：meta→L1、data→L2（开了 L2 后）",
        "index / Bloom 尽量缓存；cacheBlocks 仅关数据",
        "key=file+offset+type+encoding；max block 16MB",
    ], color=TEAL)

    y = section(b, y, "⑤ matcher 与可见性：版本、Delete、TTL", PURPLE)
    y = card(b, y, [
        "RegionScannerImpl.nextInternal：storeHeap.peek()",
        "Matcher：INCLUDE / SKIP / SEEK_NEXT_ROW / COL",
        "StoreFileScanner：跳过 seqId > readPt（MVCC）",
        "版本 / Delete / TTL 读时过滤；Compaction 才清",
        "DONE：Get 提前退出；Scan 继续按行/限制返回",
    ], color=PURPLE)

    y = section(b, y, "⑥ Scan 边界：租约、结果上限、大行", ORANGE)
    y = card(b, y, [
        "ScannerContext：batch / size / time limits",
        "scanner lease 默认 60s；超时报 UnknownScanner",
        "server 单次≤100MB；client 默认≤2MB",
        "max row size 1GB → RowTooBigException",
        "大 Scan 设 cacheBlocks(false) 防污染 L1",
    ], color=AMBER)

    y = section(b, y, "⑦ 默认值与易错点", ORANGE)
    y = card(b, y, [
        "Scan.cacheBlocks=true 默认；大 Scan 要手动关",
        "Bloom 不帮范围 Scan；默认 ROW",
        "Get 也走 StoreScanner/KeyValueHeap，不是 hash",
        "policy=LRU；parallel seek 默认关",
        "HFile block 默认 64KB；Bloom chunk 128KB",
        "StoreFile 数 × block seek = 读放大",
        "下一篇 H4：Compaction 与 Region 分裂",
    ], color=ORANGE)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-read-path.png", FIG_DIR / "web" / "fig1-read-path.jpg")
