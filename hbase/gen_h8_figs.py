#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H8 内容配图（手机版）：HBase 运维与调优。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ops-tuning.png", FIG_DIR / "web" / "fig1-ops-tuning.jpg")
