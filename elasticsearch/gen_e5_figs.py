#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E5 内容配图（手机版）：refresh、flush 与 translog。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-refresh-flush与translog-figs"


def fig1():
    b, y = header("图 1 · ES 写入流程", "写入 → refresh → flush",
                  ["写：Lucene 内存缓冲 + translog", "refresh 才可搜；flush 才 commit 并清 translog"])

    y = section(b, y, "① 三件事别混")
    y = card(b, y, ["index：DWPT 内存缓冲 + translog（不可搜）",
                    "refresh：DWPT flush → 新 segment → NRT reader（可搜）",
                    "flush：Lucene commit → roll / trim translog（持久）",
                    "translog fsync：REQUEST 每请求 / ASYNC 每 5s"], color=BLUE)

    y = section(b, y, "② index：InternalEngine.index")
    y = step(b, y, "indexingStrategy", "create / update / noop", BLUE)
    y = step(b, y, "generateSeqNo", "primary 生成；replica 复用", BLUE)
    y = step(b, y, "indexIntoLucene", "addDocs / updateDocs", BLUE)
    y = step(b, y, "translog.add", "写操作进 translog 缓冲", TEAL)
    y = step(b, y, "localCheckpoint", "markSeqNoAsProcessed", TEAL, arrow_next=False)

    y = section(b, y, "③ refresh：可搜的分界")
    y = step(b, y, "AsyncRefreshTask", "默认 1s；或 ?refresh", TEAL)
    y = step(b, y, "scheduledRefresh", "refreshNeeded；search idle 30s 跳过", TEAL)
    y = step(b, y, "ReferenceManager", "maybeRefresh / Blocking", TEAL)
    y = step(b, y, "openIfChanged", "新 NRT reader → 文档可搜", PURPLE, arrow_next=False)

    y = section(b, y, "④ flush：Lucene commit + 清理 translog")
    y = step(b, y, "触发", "hasUncommitted / force / periodic", AMBER)
    y = step(b, y, "translog.rollGeneration", "当前 translog 落定", AMBER)
    y = step(b, y, "commitIndexWriter", "全量 flush + segments_N", AMBER)
    y = step(b, y, "refresh(internal)", "清 version map", AMBER)
    y = step(b, y, "trimUnreferencedReaders", "删除旧 translog", AMBER, arrow_next=False)

    y = section(b, y, "⑤ translog fsync")
    y = card(b, y, ["REQUEST：syncAfterWrite → asyncEnsureTranslogSynced",
                    "→ syncUpTo：writeBufferedOps + channel.force(false)",
                    "ASYNC：AsyncTranslogFSync 每 5s → shard.sync()",
                    "buffer 1MB 触发写入；generation 64MB 滚动"], color=PURPLE)

    y = section(b, y, "⑥ 写入拒绝：三道闸门")
    y = card(b, y, ["write 线程池：size=CPU，queue=10000",
                    "indexing_pressure：10% 堆；副本 1.5× → EsRejectedExec",
                    "index_buffer 10%（floor 48MB）· 5s 检查",
                    ">1.5× 预算 throttle；inactive 5min 释放"], color=RED)

    y = section(b, y, "⑦ 关键默认值")
    y = card(b, y, ["refresh_interval = 1s（-1 关闭）",
                    "durability = REQUEST · sync_interval = 5s",
                    "flush_threshold_size = 10GB · age = 1m",
                    "RAM buffer 16MB · maxBufferedDocs = -1",
                    "generation_threshold_size = 64MB"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-write.png", FIG_DIR / "web" / "fig1-write.jpg")
