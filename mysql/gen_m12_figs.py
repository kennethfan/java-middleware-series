#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M12 内容配图（手机版）：MGR 与分库分表。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "12-MGR与分库分表-figs"


def fig1():
    b, y = header("图 1 · MGR 与分库分表", "从主从复制到组复制",
                  ["MGR：多数派 + 认证 + 视图", "分片：分片键 + 路由 + 跨库事务"])

    y = section(b, y, "① MGR vs 主从")
    y = rows_card(b, y, [
        ("主从：主库说了算", "binlog → relay log；主库故障需外部切换"),
        ("MGR：多数派说了算", "GCS/XCom 共识 + 认证 + 自动选主"),
    ], color=BLUE)

    y = section(b, y, "② 事务 pipeline（pipeline_factory.cc）")
    y = step(b, y, "CATALOGING", "事件分类", BLUE)
    y = step(b, y, "CERTIFICATION", "认证 / 冲突检测", PURPLE)
    y = step(b, y, "SQL_THREAD_APPLICATION", "applier 回放", BLUE, arrow_next=False)

    y = section(b, y, "③ 提交：before_commit 钩子")
    y = card(b, y, ["检查成员 ONLINE → 构造 Transaction_message",
                    "（write set + binlog 缓存）",
                    "registerTicket → 流控 do_wait",
                    "→ send_transaction_message → waitTicket 等认证",
                    "认证失败 → 事务回滚；通过 → 本地提交",
                    "write_set → Certification_info",
                    "已认证 snapshot 非当前子集 → 负认证"], color=AMBER)

    y = section(b, y, "④ 视图变更与选主")
    y = card(b, y, ["加入/离开/被驱逐 → 新 view → on_view_changed",
                    "→ View_change_pipeline_action",
                    "选主：Single_primary_message / execute_primary_election",
                    "member_weight 影响权重",
                    "恢复：Recovery_module::start_recovery",
                    "→ recovery_thread_handle（donor 通道 / Clone）"], color=PURPLE)

    y = section(b, y, "⑤ 一致性级别（group_replication_consistency）")
    y = card(b, y, ["EVENTUAL（默认）",
                    "BEFORE_ON_PRIMARY_FAILOVER",
                    "BEFORE ｜ AFTER ｜ BEFORE_AND_AFTER",
                    "BEFORE：事务开始前等前面已认证事务应用完",
                    "AFTER：提交后等所有成员应用完",
                    "代价：延迟↑ 吞吐↓；只对关键事务设高"], color=TEAL)

    y = section(b, y, "⑥ MGR 关键默认值（8.0.40）")
    y = card(b, y, ["single_primary_mode = true",
                    "paxos_single_leader = 0（OFF）",
                    "member_expel_timeout = 5s · member_weight = 50",
                    "flow_control_mode = QUOTA · 阈值 25000"], color=BLUE)

    y = section(b, y, "⑦ 分库分表：不是 MySQL 内置")
    y = card(b, y, ["分片方式：垂直分库 / 垂直分表 / 水平分表",
                    "分片键：查询高频、分布均匀、避免热点和跨分片",
                    "路由：SDK（ShardingSphere-JDBC）/ 代理（Proxy、Vitess）",
                    "跨分页：各分片 topN 归并，深分页用游标",
                    "跨 JOIN：广播表 / 冗余 / 绑定表 / ES",
                    "跨分片事务：2PC/XA、TCC、Saga、本地消息表",
                    "全局 ID：雪花 / 号段；扩容：双写 + binlog + 校验 + 灰度",
                    "MGR 只给单个分片组做高可用；分片仍是架构层的事"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m12-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-mgr.png", FIG_DIR / "web" / "fig1-mgr.jpg")
