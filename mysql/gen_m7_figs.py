#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M7 内容配图（手机版）：redo / undo / binlog。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, M, SUB, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-三种日志各管什么-figs"


def fig1():
    b, y = header("图 1 · 三种日志", "redo / undo / binlog",
                  ["各管一件事：持久性、回滚与 MVCC", "复制与恢复"])

    y = section(b, y, "① 各管什么")
    y = rows_card(b, y, [
        ("redo log（InnoDB · 物理/生理页修改）", "WAL：先写日志再刷脏页 · 崩溃重放 · 循环写"),
        ("undo log（InnoDB · 逻辑旧版本）", "回滚 · MVCC 读旧版本 · purge 清理"),
        ("binlog（Server · 逻辑变更）", "ROW/STATEMENT/MIXED · 主从/PITR/CDC"),
    ], color=BLUE)

    y = section(b, y, "② redo：WAL 与 checkpoint")
    y = step(b, y, "修改 Buffer Pool 页", "mtr 里改", BLUE)
    y = step(b, y, "mtr commit", "redo → log buffer", BLUE)
    y = step(b, y, "log writer", "写 redo 文件", BLUE)
    y = step(b, y, "fsync 刷盘", "innodb_flush_log_at_trx_commit", BLUE, arrow_next=False)
    b.append(txt(M, y - 2, "checkpoint：该 LSN 前脏页已落盘；恢复从这里重放", 14.5, SUB))
    y += 24

    y = section(b, y, "③ undo：rollback segment 与 undo 记录")
    y = card(b, y, ["行操作 → trx_undo_report_row_operation",
                    "undo 记录 + rollback ptr（7B）",
                    "类型：INSERT_REC=11 · UPD_EXIST_REC=12",
                    "UPD_DEL_REC=13 · DEL_MARK_REC=14",
                    "状态：ACTIVE → PREPARED（2PC）",
                    "→ TO_FREE / TO_PURGE",
                    "purge 等没有 ReadView 需要旧版本后再清理"], color=TEAL)

    y = section(b, y, "④ binlog：Server 层事件流（ROW 格式）")
    y = step(b, y, "Gtid_log_event", "全局事务号", AMBER)
    y = step(b, y, "Table_map_log_event", "表结构映射", AMBER)
    y = step(b, y, "Write / Update / Delete_rows", "行镜像", AMBER)
    y = step(b, y, "Xid_log_event", "事务提交标记", AMBER, arrow_next=False)

    y = section(b, y, "⑤ 两阶段提交：prepare → binlog → commit")
    y = rows_card(b, y, [
        ("① prepare", "tc_log->prepare → ha_prepare_low；undo 状态 PREPARED"),
        ("② flush + sync", "ordered_commit：flush → sync；写 binlog 并 fsync"),
        ("③ commit", "process_commit_stage_queue → InnoDB 提交"),
    ], color=BLUE)
    y = card(b, y, ["HA_IGNORE_DURABILITY：prepare 阶段此刻不刷盘",
                    "binlog 里要有 XID，崩溃恢复时才算数"], color=AMBER)

    y = section(b, y, "⑥ 崩溃恢复：redo 重放 + binlog 决定 prepared 事务")
    y = card(b, y, ["InnoDB：recv_find_max_checkpoint",
                    "→ 从 checkpoint 重放 redo",
                    "PREPARED 事务等待 2PC 决定",
                    "Server：Binlog_recovery::recover() 收集 XID",
                    "有 XID → 提交 prepared；没有 → 回滚"], color=TEAL)

    y = section(b, y, "⑦ 关键默认值（8.0.40）")
    y = card(b, y, ["flush_log_at_trx_commit = 1 · redo_log_capacity = 100MB",
                    "sync_binlog = 1 · binlog_format = ROW",
                    "binlog_cache_size = 32KB · undo_log_truncate = ON",
                    "rollback_segments = 128 · binlog_expire = 30 天"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/m7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-logs.png", FIG_DIR / "web" / "fig1-logs.jpg")
