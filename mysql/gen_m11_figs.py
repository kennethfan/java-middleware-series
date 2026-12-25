#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M11 内容配图（手机版）：主从复制与读写分离。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, SUB, TEAL, card, footer_box, header, render,  # noqa: E402
                        rows_card, section, step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "11-主从复制与读写分离-figs"


def fig1():
    b, y = header("图 1 · 主从复制", "三个线程、两份日志、两套位点",
                  ["源库 dump → 从库 IO → relay log", "→ SQL/协调线程 → worker"])

    y = section(b, y, "① 复制链路")
    y = step(b, y, "源库：binlog / Binlog_sender", "dump 线程读 binlog", BLUE)
    y = step(b, y, "binlog 事件流", "before / after_send_event", AMBER)
    y = step(b, y, "从库：IO 线程 → relay log", "SQL/协调线程 + worker", TEAL, arrow_next=False)
    b.append(txt(M, y - 2, "Master_info：源库 binlog 位点", 14.5, SUB))
    b.append(txt(M, y + 20, "Relay_log_info：relay log 位点", 14.5, SUB))
    b.append(txt(M, y + 42, "GTID 模式：server_uuid:gno", 14.5, SUB))
    y += 68

    y = section(b, y, "② 从库 IO 线程：handle_slave_io")
    y = step(b, y, "mysql_binlog_fetch", "读事件", BLUE)
    y = step(b, y, "after_read_event", "半同步读头", BLUE)
    y = step(b, y, "queue_event", "写 relay log", BLUE)
    y = step(b, y, "after_queue_event", "半同步回 ACK", AMBER, arrow_next=False)
    b.append(txt(M, y - 2, "rpl->flags |= MYSQL_RPL_GTID：把 gtid_executed 发给源库", 14.5, TEAL))
    y += 24

    y = section(b, y, "③ 从库 SQL/协调线程：单线程或 MTS")
    y = rows_card(b, y, [
        ("单线程：replica_parallel_workers=0", "applier_reader.read_next_event() → ev->apply_event(rli)"),
        ("MTS：默认 4 worker", "LOGICAL_CLOCK；Slave_job_item → slave_worker_exec_job_group"),
    ], color=PURPLE)
    b.append(txt(M, y - 2, "replica_preserve_commit_order=true", 14.5, SUB))
    b.append(txt(M, y + 20, "Commit_order_manager：register_trx / wait / finish", 14.5, SUB))
    y += 44

    y = section(b, y, "④ 半同步：等的是 binlog ACK")
    y = card(b, y, ["源库：report_update → writeTranxInBinlog",
                    "→ 等待点（默认 AFTER_COMMIT）→ commitTrx 等 ACK",
                    "从库：after_read_event → slaveReadSyncHeader",
                    "after_queue_event → slaveReply 发回 binlog 位点",
                    "超时 10000ms 或从库不足 → 降级为异步",
                    "wait_for_replica_count 默认 1",
                    "ACK 只是 binlog 到了 IO 线程，不代表已回放"], color=AMBER)

    y = section(b, y, "⑤ GTID：不用记文件名+偏移")
    y = card(b, y, ["GTID = server_uuid:gno",
                    "提交：generate_automatic_gtid → acquire_ownership",
                    "AUTO_POSITION=1：从库发 gtid_executed",
                    "源库只发缺失事务",
                    "监控：Retrieved_Gtid_Set vs Executed_Gtid_Set",
                    "gtid_mode：OFF → OFF_PERMISSIVE",
                    "→ ON_PERMISSIVE → ON",
                    "代价：enforce_gtid_consistency；errant transaction"], color=TEAL)

    y = section(b, y, "⑥ 读写分离与延迟")
    y = card(b, y, ["延迟来源：大事务 / DDL / 单线程回放",
                    "从库慢查询与锁 / 并行度不够 / 网络与 relay log 写入",
                    "Seconds_Behind_Source：时间戳估算，IO 停了可能 0/NULL",
                    "一致性：写后读主库；WAIT_FOR_EXECUTED_GTID_SET",
                    "半同步；延迟从库",
                    "read_only / super_read_only"], color=BLUE)

    y = section(b, y, "⑦ 关键默认值（8.0.40）")
    y = card(b, y, ["replica_parallel_workers = 4 · LOGICAL_CLOCK",
                    "replica_preserve_commit_order = true",
                    "rpl_semi_sync_source_timeout = 10000",
                    "wait_point = AFTER_COMMIT · wait_for_replica_count = 1"], color=AMBER)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 一条事务从主库到从库的端到端链路", "binlog → relay log → 回放",
                  ["输入：主库提交（binlog 已写/刷盘）", "输出：从库数据更新，或等待/复制中断"])

    y = section(b, y, "① 源库：写 binlog 并发发送")
    y = step(b, y, "提交 / 写 binlog", "GTID 事件 + 行事件；sync_binlog 控制刷盘", BLUE)
    y = step(b, y, "Binlog_sender::send_binlog", "按 file:pos 或 GTID 集合读事件", BLUE)
    y = step(b, y, "send_events", "before/after_send_event；半同步收 ACK", BLUE,
             arrow_next=False)

    y = section(b, y, "② 从库：收事件、写 relay log")
    y = step(b, y, "handle_slave_io", "mysql_binlog_fetch → after_read_event", TEAL)
    y = step(b, y, "queue_event", "写 relay log；after_queue_event 回 ACK", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 从库：回放")
    y = step(b, y, "handle_slave_sql", "协调线程读 relay log；分给 worker", PURPLE)
    y = step(b, y, "worker apply", "回放事务；preserve_commit_order 控提交", PURPLE)

    y = footer_box(b, y, ["Master_info：源库位点；Relay_log_info：relay 位点",
                          "GTID：gtid_executed 集合替代 file:pos"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 延迟定位与读写分离决策", "先判断延迟在哪一段，再决定读哪里",
                  ["输入：从库延迟 / 写后读请求", "输出：定位瓶颈 + 路由策略"])

    y = section(b, y, "① 延迟发生在哪一段")
    y = rows_card(b, y, [
        ("源库 dump / binlog", "大事务、长事务不落盘、binlog 增长"),
        ("网络 + IO 线程", "网络抖动、relay log 写入慢、磁盘满"),
        ("SQL / worker 回放", "单线程、大事务/DDL、从库慢查询/锁等待"),
        ("提交顺序", "preserve_commit_order 让 worker 等前序提交"),
    ], color=BLUE)

    y = section(b, y, "② 读写分离决策")
    y = card(b, y, ["要读己之写 → 写后读走主库",
                    "能等 → WAIT_FOR_EXECUTED_GTID_SET",
                    "可弱一致 → 从库 + 延迟监控",
                    "半同步只保证 binlog 到 IO，不保证回放"], color=AMBER)

    y = footer_box(b, y, ["Seconds_Behind_Source 不可全信",
                          "看 Retrieved_Gtid_Set 与 Executed_Gtid_Set 的差"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-replication", fig1), ("fig2-replica-flow", fig2),
                     ("fig3-lag-decision", fig3)):
        svg_path = Path(f"/tmp/m11-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
