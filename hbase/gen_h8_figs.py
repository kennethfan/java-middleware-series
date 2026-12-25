#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H8 内容配图（手机版）：HBase 运维与调优。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-HBase运维与调优-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase 运维与调优", "先做预算，再调参数",
                  ["堆：MemStore 0.4 + BlockCache 0.4 + 空闲堆",
                   "IO/线程：Flush 2 · StoreFile 16 / 90s · handler 30"])
    y = section(b, y, "① 堆预算：MemStore + BlockCache", ORANGE)
    y = step(b, y, "HRegionServer ctor", "validateRegionServerHeapMemoryAllocation", ORANGE)
    y = step(b, y, "MemStore", "global.memstore.size=0.4（lower .95）", ORANGE)
    y = step(b, y, "BlockCache", "hfile.block.cache.size=0.4（LRU）", ORANGE)
    y = step(b, y, "空闲堆 + 其他", "总和不能挤满 -Xmx；MemorySizeUtil 校验", ORANGE, arrow_next=False)

    y = section(b, y, "② Flush：Region 触发 → 全局高水位", ORANGE)
    y = step(b, y, "Region 触发", "128MB / 4×block / 30M changes / 1h", ORANGE)
    y = step(b, y, "MemStoreFlusher", "flusher.count=2；Flush 队列", ORANGE)
    y = step(b, y, "StoreFile 超过 16", "延迟 Flush ≤90s；请求 Split/Compaction", ORANGE)
    y = step(b, y, "全局高水位", "reclaimMemStoreMemory 阻塞写并唤醒 Flush", ORANGE, arrow_next=False)

    y = section(b, y, "③ BlockCache 与 BucketCache", ORANGE)
    y = card(b, y, [
        "policy=LRU；可选 IndexOnlyLRU/TinyLFU/AdaptiveLRU",
        "Lru 默认：25/50/25；min .95 / accept .99 / hard 1.2",
        "BucketCache 默认关（size 空/0）；需 ioengine + size(MB)",
        "HBase 2.0+ 只支持 combined；combinedcache=false 仅告警",
        "L2 外部 Memcached 可选；失败回退 L1",
    ], color=BLUE)

    y = section(b, y, "④ HeapMemoryManager：默认不调优", ORANGE)
    y = card(b, y, [
        "doInit：min/max range 默认=当前比例 → tunerOn=false",
        "启用：配 memstore/cache 的 min.range/max.range",
        "tune()：按 miss/eviction/blocked flush 调比例",
        "guard：memstore + cache + minFreeHeap ≤ 1",
        "默认 tuner=DefaultHeapMemoryTuner；周期 60s",
    ], color=TEAL)

    y = section(b, y, "⑤ Compaction / RPC 默认值", ORANGE)
    y = card(b, y, [
        "blockingStoreFiles=16；blockingWaitTime=90000ms",
        "compaction min 3 / max 10 / ratio 1.2 / min.size 128MB",
        "throughput 目标 50–100MB/s；major 7d±50%",
        "SteppingSplitPolicy；max.filesize=10GB",
        "handler.count=30；callqueue factor .1 / ratio 0",
        "caching=2147483647；max result 2MB；timeout 60s",
    ], color=TEAL)

    y = section(b, y, "⑥ 故障处置：先资源账再根因", ORANGE)
    y = card(b, y, [
        "写入 block：查 memstore 高水位 / Flush 队列",
        "Compaction 积压：16 files / 磁盘 / 小文件 / 长 Scan",
        "RS 被 ZK 判死：90s session / GC pause / HDFS → SCP",
        "长 Scan：占 handler + 固定 readPt + 阻碍清理（H6）",
        "CP abort：abortonerror=true 默认；索引漂移查 H7",
        "oldWALs 增长：复制/SCP/Compaction 卡点；勿直接删",
    ], color=AMBER)

    y = section(b, y, "⑦ 默认值与易错点", ORANGE)
    y = card(b, y, [
        "BucketCache 默认关；combined=false 无效",
        "HeapMemoryManager 默认不调优（min=max）",
        "blockingStoreFiles=16（不是 10/7）；wait=90s",
        "scanner.caching=2147483647（不是 100）",
        "memstore 0.4 与 blockcache 0.4 都是 -Xmx 占比",
        "一次只改一个变量，观察 P99/GC/队列再回滚",
        "下一篇：HBase 子系列索引",
    ], color=ORANGE)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · RegionServer 的内存预算与高水位", "MemStore + BlockCache + 空闲堆 ≤ 堆",
                  ["启动校验：validateRegionServerHeapMemoryAllocation",
                   "默认 0.4 + 0.4；BucketCache 默认关闭"])
    y = section(b, y, "① 堆预算", ORANGE)
    y = card(b, y, [
        "MemStore：默认 0.4×堆（可按绝对值覆盖）",
        "BlockCache：默认 0.4×堆（L1 LruBlockCache）",
        "最小空闲堆：两者与它之和不得超过 100%",
        "HeapMemoryManager：min=max=当前值 → 不调优",
        "BucketCache：默认关闭；只支持 combined 模式",
    ], color=BLUE)

    y = section(b, y, "② MemStore 水位", ORANGE)
    y = rows_card(b, y, [
        ("低于低水位", "只唤醒 Flush；不阻塞写"),
        ("高于低水位", "唤醒 Flush，写继续"),
        ("高于高水位", "reclaimMemStoreMemory 阻塞写，直到降回"),
        ("Region 局部", ">128MB 请求 flush；>4× 阻塞写"),
    ], color=AMBER)

    y = section(b, y, "③ Flush/Compaction 背压", ORANGE)
    y = card(b, y, [
        "FlushHandler 默认 2 个；StoreFile >16 延迟 Flush",
        "blockingWaitTime 90s；期间请求 Split/Compaction",
        "meta Region 豁免 blockingStoreFiles 约束",
        "Compaction 吞吐目标 50–100MB/s",
        "Flush 被拖 → 写被 block → 先查 Compaction/磁盘",
    ], color=AMBER)
    y = footer_box(b, y, ["不变量：任何调优都不能让 MemStore+BlockCache 挤占最小空闲堆。"], color=TEAL)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 写入变慢/block 的端到端定位", "先定位资源账，再改一个变量",
                  ["输入：Put 延迟升高或 updates blocked",
                   "输出：根因归类与下一步动作"])
    y = section(b, y, "① 症状", ORANGE)
    y = step(b, y, "写入变慢/block", "先看 RS 日志与 P99，不先改参数", ORANGE)
    y = step(b, y, "MemStore 高水位", "日志 Memstore is above high water mark", ORANGE)
    y = step(b, y, "StoreFile 过多", "日志 too many store files；Flush 被延迟", ORANGE)
    y = step(b, y, "WAL sync 慢", "slow sync / STUCK for", ORANGE)
    y = step(b, y, "Handler 被占满", "RPC 队列长；长 Scan / 大 batch", ORANGE, arrow_next=False)

    y = section(b, y, "② 资源账分支", TEAL)
    y = rows_card(b, y, [
        ("堆 / GC", "GC pause / Full GC；核对内存预算"),
        ("磁盘 / IO", "WAL sync、Flush/Compaction 吞吐、oldWALs 堆积"),
        ("CPU / 线程", "RPC handler、Flusher 2、Compaction 队列"),
        ("MVCC / Scan", "STUCK for、固定 readPt、scanner 租约"),
    ], color=TEAL)

    y = section(b, y, "③ 动作边界", ORANGE)
    y = card(b, y, [
        "一次只改一个变量；记录基线/回滚",
        "先解根因：热点 RowKey、长 Scan、小文件来源",
        "调大 memstore/blockcache 前确认空闲堆",
        "调高 blockingStoreFiles 会积累读放大/恢复成本",
        "GC/ZK/HDFS 异常会放大为 SCP（H5）",
    ], color=AMBER)
    y = footer_box(b, y, ["顺序：指标 → 日志/线程栈 → 源码 → 改一个变量 → 看 P99。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ops-tuning.png", FIG_DIR / "web" / "fig1-ops-tuning.jpg")

    svg_path2 = Path("/tmp/hbase-h8-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-memory-budget-watermark.png", FIG_DIR / "web" / "fig2-memory-budget-watermark.jpg")

    svg_path3 = Path("/tmp/hbase-h8-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-write-slow-diagnosis.png", FIG_DIR / "web" / "fig3-write-slow-diagnosis.jpg")
