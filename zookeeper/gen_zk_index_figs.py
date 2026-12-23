#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 ZooKeeper 子系列索引页配图（手机版）：7 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("基础与机制 · 3 篇", "CAP 定位 · znode/节点类型 · watcher 通知与惊群", BLUE, [
            ("① 注册中心与 CAP", "2n+1 quorum；会话/临时节点；CP 读边界"),
            ("② ZNode 与节点类型", "DataTree/DataNode/Stat；7 种 CreateMode；顺序后缀"),
            ("③ Watcher 机制与惊群", "一次性 watch；WatchManager；SetWatches 补发"),
        ]),
        ("一致性与选主 · 2 篇", "Zab 广播/恢复 · FastLeaderElection 选主", TEAL, [
            ("④ Zab 协议与崩溃恢复", "ZXID；落盘 ACK→COMMIT；overhang；NEWLEADER"),
            ("⑤ Leader 选举源码", "比较 (peerEpoch,zxid,sid)；finalizeWait=200ms"),
        ]),
        ("应用与运维 · 2 篇", "临时顺序节点锁/选主 · 脑裂/容量/连接", PURPLE, [
            ("⑥ 分布式锁与选主", "watch 前驱；WriteLock/LeaderElectionSupport；fencing"),
            ("⑦ ZK 运维", "forceSync；快照/日志；maxClientCnxns=60/IP；AdminServer"),
        ]),
    ]
    return knowledge_map(
        "ZooKeeper 子系列 7 篇",
        ["CAP → ZNode → Watcher → Zab", "→ 选举 → 锁与选主 → 运维"],
        groups,
        ["源码版本：ZooKeeper 3.9.7（release-3.9.7）",
         "核心 5 篇 + 扩展 2 篇 · 顺序 ① → ⑦，也可按主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
