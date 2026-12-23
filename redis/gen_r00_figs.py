#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Redis 导读页配图（手机版）：五篇的层次关系与主线。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, card, header, footer_box, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-导读-figs"


def fig1():
    b, y = header("图 1 · 知识地图", "五篇，一条从单机到分布式的递进线",
                  ["先理解谁在执行，再理解数据怎么组织", "最后理解多节点怎么协同"])

    y = section(b, y, "五层递进")
    y = rows_card(b, y, [
        ("① 单线程模型（谁在执行）", "epoll · 事件循环 · 命令执行链 · 6.0 IO 多线程边界"),
        ("② SDS 与编码转换（数据长什么样）", "五种 SDS 头 · 四种编码 · 44 字节魔数"),
        ("③ dict 与 rehash（核心容器怎么扩）", "双表 · rehashidx · 渐进式迁移 · 负载因子"),
        ("④ RDB 持久化（数据怎么落盘）", "fork · COW · RDB 文件结构 · 双层压缩"),
        ("⑤ Cluster 集群（多节点怎么协同）", "16384 槽 · MOVED/ASK · gossip · 故障转移"),
    ], color=BLUE, title_size=16.5, desc_size=14, row_h=46)

    y = section(b, y, "每一层的核心疑问")
    y = card(b, y, ["① 为什么快？慢命令为什么危险？",
                    "② SET k 12345 到底存了什么？",
                    "③ 几千万 key 扩容为什么不停机？",
                    "④ 20GB 快照为什么零停顿？",
                    "⑤ 没有中心节点怎么保持一致？"], color=AMBER)

    y = footer_box(b, y + 4, ["读法一：按 ①→⑤ 顺序，从单机到分布式",
                              "读法二：只关心某个问题，直接跳到对应那篇"])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r00-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
