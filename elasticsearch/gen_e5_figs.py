#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E5 内容配图（手机版）：refresh、flush 与 translog。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 写入链路", "从请求到可搜，再到持久",
                  ["Lucene 缓冲与 translog 并行写", "refresh 管可见性，flush 管提交与回收"])

    y = section(b, y, "① 请求进入 primary")
    y = step(b, y, "路由到 primary", "routing 命中主分片（E8）", BLUE)
    y = step(b, y, "InternalEngine.index", "策略判断 → 生成 seqNo → 写 Lucene", BLUE)
    y = step(b, y, "translog.add", "写前日志；REQUEST 请求结束 fsync", BLUE, arrow_next=False)

    y = section(b, y, "② refresh（默认 1 秒）")
    y = step(b, y, "DWPT flush", "内存缓冲 → 新 segment", TEAL)
    y = step(b, y, "openIfChanged", "ReferenceManager 换 NRT reader", TEAL)
    y = step(b, y, "文档可搜", "未 Lucene commit；崩溃靠 translog", TEAL, arrow_next=False)

    y = section(b, y, "③ flush（10GB / 1min / 显式）")
    y = step(b, y, "rollGeneration", "当前 translog 落定，开新 generation", PURPLE)
    y = step(b, y, "commitIndexWriter", "flush 全部 DWPT + 写 segments_N", PURPLE)
    y = step(b, y, "trimUnreferenced", "删除已被 commit 覆盖的旧 translog", PURPLE, arrow_next=False)

    y = card(b, y, ["REQUEST：每请求 fsync，丢数据窗口最小",
                    "ASYNC：每 5s 后台 fsync，宕机最多丢约 5s",
                    "refresh 失败：可见性延迟，不会丢已写数据",
                    "flush 失败：旧 commit 仍有效，靠 translog 重放",
                    "写入拒绝：write 队列 10000 / pressure 10%(15%)"], color=RED, line_h=26)

    y = footer_box(b, y + 2, [
        "可搜 ≠ 已提交：refresh 只换 reader，不写 segments_N",
        "已提交 ≠ 已回收：旧 translog 要等 flush 后才 trim",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 文档的四个状态", "两个开关决定丢多少、晚多久",
                  ["可见性开关：refresh_interval", "持久性开关：translog.durability"])

    y = section(b, y, "① 四个状态（不是严格串行）")
    y = step(b, y, "已写入缓冲", "DWPT 内存 + translog 缓冲；不可搜", BLUE)
    y = step(b, y, "translog 持久", "fsync 完成；仍不可搜", AMBER)
    y = step(b, y, "可搜", "refresh 换 NRT reader；未提交", TEAL)
    y = step(b, y, "已提交", "flush 写 segments_N；可 trim 旧日志", PURPLE, arrow_next=False)

    y = section(b, y, "② durability 分支")
    y = card(b, y, ["REQUEST（默认）：每个写请求结束 fsync",
                    "  返回客户端前已落盘，延迟多一次 fsync",
                    "ASYNC：后台每 sync_interval=5s 一次",
                    "  吞吐高；崩溃丢失窗口约 5 秒"], color=AMBER, line_h=26)

    y = section(b, y, "③ refresh 分支")
    y = card(b, y, ["refresh_interval=1s（默认）：近实时可搜",
                    "refresh_interval=-1：关闭定时，手动 ?refresh",
                    "search idle 30s：无搜索时跳过定时刷新",
                    "refresh=wait_for：等下一次刷新完成后返回"], color=TEAL, line_h=26)

    y = section(b, y, "④ flush 与恢复边界")
    y = card(b, y, ["flush 触发：10GB / 1min / 显式 _flush",
                    "flush 后旧 translog 才能被 trim",
                    "崩溃恢复：最后一个 commit + 后续 translog 重放",
                    "阈值越大：恢复越慢、translog 磁盘占用越高"],
           color=RED, line_h=26)

    y = footer_box(b, y + 2, [
        "refresh 不依赖 fsync：ASYNC 下可能先可搜、后持久",
        "flush 会 flush 全部 DWPT 并内部 refresh，再写 segments_N",
    ])
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-write.png", FIG_DIR / "web" / "fig1-write.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-write-flow.png", FIG_DIR / "web" / "fig2-write-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-durability-state.png",
           FIG_DIR / "web" / "fig3-durability-state.jpg")
