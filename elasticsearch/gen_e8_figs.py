#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E8 内容配图（手机版）：分片路由与副本一致性。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 写入复制链路", "路由 → 校验 → 主写 → 复制组",
                  ["primary 是唯一写入者，副本按 seqNo 跟随", "副本失败不回滚主分片"])

    y = section(b, y, "① 路由与定位")
    y = step(b, y, "协调节点", "IndexRouting 算 shardId", BLUE)
    y = step(b, y, "找到 primary", "RoutingTable → 主分片节点", BLUE)
    y = step(b, y, "ConcreteShardRequest", "带 targetAllocationID + primaryTerm", BLUE, arrow_next=False)

    y = section(b, y, "② 主分片校验与执行")
    y = step(b, y, "AsyncPrimaryAction", "校验 primary 角色 / allocId / term", TEAL)
    y = step(b, y, "checkActiveShardCount", "wait_for_active_shards 默认 1", TEAL)
    y = step(b, y, "primary.perform", "Lucene 缓冲 + translog + seqNo", TEAL, arrow_next=False)

    y = section(b, y, "③ 复制到副本组")
    y = step(b, y, "performOnReplicas", "发给复制组所有可提升副本", PURPLE)
    y = step(b, y, "applyIndexOperationOnReplica", "复用主分片 seqNo / term / version", PURPLE)
    y = step(b, y, "返回 checkpoint", "localCheckpoint / globalCheckpoint", PURPLE, arrow_next=False)

    y = section(b, y, "④ 汇总与写后动作")
    y = step(b, y, "AsyncAfterWriteAction", "主/副本并行：REQUEST fsync / refresh", AMBER)
    y = step(b, y, "finish", "ShardInfo(total, successful, failures)", AMBER, arrow_next=False)

    y = card(b, y, ["active 不足 → UnavailableShardsException",
                    "旧主 term/allocation 不符 → 拒绝或重试",
                    "副本失败 → _shards.failed + failShardIfNeeded",
                    "副本失败不回滚主分片；重试靠版本/seqNo 幂等"], color=RED, line_h=26)

    y = footer_box(b, y + 2, [
        "wait_for_active_shards 是写前门槛，不是多数派 quorum",
        "读可落到任意 STARTED 副本，主副滞后时可能读到旧值",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 分片分配状态机", "reroute 的顺序与拒绝分支",
                  ["UNASSIGNED → INITIALIZING → STARTED", "迁移时 RELOCATING；失败回到 UNASSIGNED"])

    y = section(b, y, "① 状态流转")
    y = step(b, y, "UNASSIGNED", "未分配；说明原因在 UnassignedInfo", BLUE)
    y = step(b, y, "INITIALIZING", "目标节点恢复 / 复制数据中", PURPLE)
    y = step(b, y, "STARTED", "可服务；迁移时进入 RELOCATING", TEAL, arrow_next=False)

    y = section(b, y, "② reroute 三步")
    y = step(b, y, "removeDelayMarkers", "清理延迟分配标记", BLUE)
    y = step(b, y, "GatewayAllocator", "先找回已存在的副本数据", BLUE)
    y = step(b, y, "BalancedShardsAllocator", "allocateUnassigned / moveShards", BLUE, arrow_next=False)

    y = section(b, y, "③ decider 分支（任一 NO 则不放）")
    y = card(b, y, ["FilterAllocation：include / exclude / require",
                    "DiskThreshold：low 85 / high 90 / flood 95",
                    "ReplicaAfterPrimaryActive：主未 active 不放假副本",
                    "same_shard：同一分片两份不能同节点",
                    "balance.threshold=1.0：差得不够多不迁移"], color=TEAL, line_h=26)

    y = section(b, y, "④ 失败与边界")
    y = card(b, y, ["节点恢复完成 → applyStartedShards",
                    "  INITIALIZING → STARTED；reroute 只负责分配/迁移"], color=PURPLE, line_h=26)
    y = card(b, y, ["applyFailedShards → UNASSIGNED（ALLOCATION_FAILED）",
                    "失败次数/节点延迟超过上限 → 长期 unassigned",
                    "单节点 + 副本 → yellow（主全 active）",
                    "flood_stage 95% → 索引只读 block，先清盘",
                    "reroute 结束断言 ShardStats 一致"], color=RED, line_h=26)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-routing-replica.png", FIG_DIR / "web" / "fig1-routing-replica.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-replication-flow.png",
           FIG_DIR / "web" / "fig2-replication-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-allocation-state.png",
           FIG_DIR / "web" / "fig3-allocation-state.jpg")
