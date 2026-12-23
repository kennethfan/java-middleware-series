#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E8 内容配图（手机版）：分片路由与副本一致性。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-分片路由与副本一致性-figs"


def fig1():
    b, y = header("图 1 · 分片路由与副本一致性", "routing 定位置，副本保一致",
                  ["路由公式 → 主分片 → 复制组 → 汇总 _shards", "master 的 reroute 决定分片放哪台节点"])

    y = section(b, y, "① 路由公式")
    y = card(b, y, ["hash = murmur3(routing ?? _id)",
                    "shardId = floorMod(hash, R) / factor",
                    "默认 shards=1 · replicas=1 · routingPartition=1",
                    "Partitioned：hash(routing) + floorMod(hash(id), N)",
                    "同 routing 同分片；按 routing 搜索查 N 个分区"], color=BLUE)

    y = section(b, y, "② 找分片：写主读副本")
    y = step(b, y, "IndexRouting", "算 shardId；routing_path 可从 source 取", BLUE)
    y = step(b, y, "RoutingTable", "IndexRoutingTable → IndexShardRoutingTable", BLUE)
    y = step(b, y, "OperationRouting", "getShards / searchShards", TEAL)
    y = step(b, y, "preference / 自适应", "副本选择：_local / 自定义 hash / 响应统计", TEAL, arrow_next=False)

    y = section(b, y, "③ 写入复制")
    y = step(b, y, "AsyncPrimaryAction", "校验 primary / allocationId / primaryTerm", AMBER)
    y = step(b, y, "ReplicationOperation", "checkActiveShardCount（默认 wait=1）", AMBER)
    y = step(b, y, "primary.perform", "Lucene 缓冲 + translog（seqNo）", AMBER)
    y = step(b, y, "handlePrimaryResult", "复制组 → globalCheckpoint → 副本 fan-out", AMBER)
    y = step(b, y, "applyIndexOperationOnReplica", "副本按 seqNo / primaryTerm 应用", AMBER)
    y = step(b, y, "finish()", "主后置 + 副本回包 → ShardInfo", AMBER, arrow_next=False)

    y = section(b, y, "④ 写后动作（主/副本并行）")
    y = card(b, y, ["AsyncAfterWriteAction",
                    "REQUEST 且 location != null → syncAfterWrite",
                    "refresh=wait_for / true → refresh",
                    "副本失败：_shards.failed + failShardIfNeeded",
                    "不回滚主分片；active 不足 → UnavailableShardsException"], color=TEAL)

    y = section(b, y, "⑤ 分配状态机")
    y = card(b, y, ["UNASSIGNED → INITIALIZING → STARTED",
                    "迁移：RELOCATING + primary_delegation",
                    "主分片未 active → 副本不分配",
                    "失败 → ALLOCATION_FAILED → reroute"], color=AMBER)

    y = section(b, y, "⑥ reroute 链路")
    y = step(b, y, "applyStarted / applyFailedShards", "更新分片状态", TEAL)
    y = step(b, y, "AllocationService.reroute", "先 removeDelayMarkers", TEAL)
    y = step(b, y, "GatewayAllocator", "已有副本：Primary/ReplicaShardAllocator", TEAL)
    y = step(b, y, "BalancedShardsAllocator", "allocateUnassigned + moveShards", TEAL)
    y = step(b, y, "deciders", "Filter · ReplicaAfterPrimary · DiskThreshold", TEAL)
    y = step(b, y, "RoutingTable 更新", "ClusterState 发布", TEAL, arrow_next=False)

    y = section(b, y, "⑦ 默认值与保护")
    y = card(b, y, ["disk：low 85% · high 90% · flood 95%",
                    "balance：index 0.55 · shard 0.45 · threshold 1.0",
                    "write_load 10 · disk_usage 2e-11",
                    "max shards/index 1024（es.index.max_number_of_shards）",
                    "flood → read_only_allow_delete block"], color=RED)

    y = section(b, y, "⑧ 面试速答")
    y = card(b, y, ["wait_for_active_shards 不是多数派 quorum",
                    "写前门槛 ≠ 副本回包；复制仍发全组",
                    "旧主靠 primaryTerm + allocationId 拒写",
                    "routing 必须一致；否则读写错分片",
                    "副本与主不同节点：单节点 + 副本 = yellow"], color=PURPLE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-routing-replica.png", FIG_DIR / "web" / "fig1-routing-replica.jpg")
