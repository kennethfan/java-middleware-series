#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H3 内容配图（手机版）：HBase 读取路径（StoreScanner / HFile / BlockCache）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig3():
    b, y = header("图 3 · 一次 Get/Scan 的端到端读路径", "Bloom 筛文件，index 找块，缓存兜底",
                  ["输入：RowKey 或区间 + 列族/版本/TTL 条件",
                   "输出：按批返回 Cell；Get 命中即提前 DONE"])
    y = section(b, y, "① 主链路", ORANGE)
    y = step(b, y, "1. RPC", "RSRpcServices.get/scan → HRegion", ORANGE)
    y = step(b, y, "2. Get→Scan", "getInternal：Scan(get) + getScanner", ORANGE)
    y = step(b, y, "3. RegionScanner", "取 readPt；按列族建 StoreScanner", ORANGE)
    y = step(b, y, "4. HStore.getScanners", "key range 命中 HFile + active/snapshot", ORANGE)
    y = step(b, y, "5. 文件过滤", "TTL / keyRange / Bloom；不命中即关闭", ORANGE)
    y = step(b, y, "6. seek + heap", "seek 到 startKey；KeyValueHeap 归并", ORANGE)
    y = step(b, y, "7. matcher", "readPt/版本/Delete/TTL → INCLUDE/SKIP/SEEK", ORANGE)
    y = step(b, y, "8. HFile block", "BlockIndex → BlockCache → HDFS → unpack", ORANGE)
    y = step(b, y, "9. 返回", "ScannerContext 批/大小/时间限制；租约续期", ORANGE, arrow_next=False)

    y = section(b, y, "② 两种形态", ORANGE)
    y = card(b, y, [
        "Get：isGetScan=true；ROW Bloom 生效，DONE 提前退出",
        "Scan：范围条件走 keyRange/TTL，Bloom 默认不筛",
        "大 Scan：cacheBlocks=false 防污染；分批 next",
        "带 Filter 的范围 Scan：禁用 lazy seek",
    ], color=BLUE)

    y = section(b, y, "③ 失败与边界", TEAL)
    y = card(b, y, [
        "Block 类型/编码不符：evict + 抛错或回读 HDFS",
        "Scanner 超 60s 未 next：UnknownScannerException",
        "HFile 被替换：reopenAfterFlush 重建 scanner",
        "单行 >1GB：RowTooBigException；单 RPC ≤100MB",
    ], color=TEAL)
    y = footer_box(b, y, ["不变量：readPt 固定后，只返回 sequenceId ≤ readPt 的 Cell。"], color=TEAL)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · HFile 块定位与 BlockCache 决策", "先 index 再数据块，命中缓存才不读 HDFS",
                  ["BlockCache 缓存 HFile block，不是行或 Result",
                   "index/bloom 块总是尽量缓存，数据块按配置"])
    y = section(b, y, "① 文件内定位", ORANGE)
    y = step(b, y, "root index", "二分 blockKeys 找 root 区间", ORANGE)
    y = step(b, y, "多级 index", "按层读 INTERMEDIATE / LEAF index block", ORANGE)
    y = step(b, y, "data block", "拿到 offset / onDiskSize / nextIndexedKey", ORANGE)
    y = step(b, y, "块内查找", "解压后二分/顺序找 Cell；rewind 回起点", ORANGE, arrow_next=False)

    y = section(b, y, "② 缓存查找决策", ORANGE)
    y = card(b, y, [
        "shouldReadBlockFromCache：DATA 类型看开关",
        "hit：校验 block type + encoding，命中即返回",
        "miss：readBlockData 读 HDFS → validate → unpack",
        "cacheCompressed：决定缓存压缩块还是解压块",
        "index/bloom 即使 cacheBlocks=false 也尽量缓存",
    ], color=BLUE)

    y = section(b, y, "③ 层级与容量", TEAL)
    y = rows_card(b, y, [
        ("L1 LruBlockCache", "默认 40% 堆；SINGLE 25% / MULTI 50% / MEMORY 25%"),
        ("L2 BucketCache", "配 hbase.bucketcache.ioengine 才启用"),
        ("CombinedBlockCache", "meta/index/bloom 放 L1，data 放 L2；先查 L1"),
    ], color=TEAL)

    y = section(b, y, "④ 边界", ORANGE)
    y = card(b, y, [
        "block 类型/编码不符：evict + 抛错，防错块解码",
        "单块 >16MB 不缓存；大 Scan 靠 cacheBlocks=false",
        "cacheCompressed=true 省内存，取出需再解压",
        "默认 parallel seek 关；lazy seek 仅点查可用",
    ], color=AMBER)
    y = footer_box(b, y, ["读不变量：Bloom 无假阴性，只有 false positive；范围 Scan 不靠 Bloom。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-read-path.png", FIG_DIR / "web" / "fig1-read-path.jpg")

    svg_path2 = Path("/tmp/hbase-h3-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-blockcache.png", FIG_DIR / "web" / "fig2-blockcache.jpg")

    svg_path3 = Path("/tmp/hbase-h3-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-read-path.png", FIG_DIR / "web" / "fig3-read-path.jpg")
