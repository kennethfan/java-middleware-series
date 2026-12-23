#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H5 内容配图（手机版）：HBase 高可用与恢复。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-高可用与WAL恢复-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase 高可用与恢复", "ZK 选主，恢复靠 Procedure V2",
                  ["Master 倒：ZK 选主 → MasterRegion + Procedure 恢复",
                   "RS 倒：/hbase/rs 消失 → SCP → WAL split → 重放"])
    y = section(b, y, "① Master 故障切换：ZK 节点 → Procedure 恢复", ORANGE)
    y = step(b, y, "ZK /hbase/master", "active 临时节点；备主 watch", ORANGE)
    y = step(b, y, "active 挂/过期", "节点消失；备主抢节点", ORANGE)
    y = step(b, y, "MasterRegion.open", "死主 WAL → -dead → recovered.wals", ORANGE)
    y = step(b, y, "RegionProcedureStore", "读 master:store 的 proc:d → ProcedureTree", ORANGE)
    y = step(b, y, "ProcedureExecutor", "init 恢复锁/状态；startWorkers 继续或回滚", ORANGE, arrow_next=False)

    y = section(b, y, "② Master 状态与恢复边界", ORANGE)
    y = card(b, y, [
        "master:store/proc:d 存 procedure protobuf",
        "proc:d 删除写空值，cleanup 再删（保留 max pid）",
        "MasterRegion 自带 WAL：WALs/<master>（-dead 回放）",
        "旧 MasterProcWALs 自动迁移（tryMigrate）",
        "threads=max(cpu/4,16)；corruption 默认仅告警",
        "SCP retain.assignment=false（默认重分配）",
    ], color=BLUE)

    y = section(b, y, "③ RS 故障：/hbase/rs 消失 → SCP 状态机", ORANGE)
    y = step(b, y, "/hbase/rs 消失", "RegionServerTracker → expireServer", ORANGE)
    y = step(b, y, "submitServerCrash", "AssignmentManager 提交 SCP（持久化到 master:store）", ORANGE)
    y = step(b, y, "SCP meta 分支", "带 meta：先 split meta WAL → assign meta", ORANGE)
    y = step(b, y, "SCP 普通分支", "GET_REGIONS → mark crashed → SPLIT_LOGS → ASSIGN", ORANGE, arrow_next=False)

    y = section(b, y, "④ WAL 分裂：SplitWALProcedure 派活", ORANGE)
    y = step(b, y, "SplitWALManager", "每 WAL 一个 SplitWALProcedure；worker=RS×2", ORANGE)
    y = step(b, y, "SplitWALProcedure", "ACQUIRE → DISPATCH → RELEASE 检查原文件", ORANGE)
    y = step(b, y, "SplitWALRemote", "派活 RS：SplitWALCallable → SplitLogWorker", ORANGE)
    y = step(b, y, "WALSplitter", "按 region/seqId 过滤 → recovered.edits", ORANGE)
    y = step(b, y, "archive / cleanup", "原 WAL 归档 oldWALs；split 目录删除", ORANGE, arrow_next=False)

    y = section(b, y, "⑤ WAL 过滤规则与输出", ORANGE)
    y = card(b, y, [
        "跳过 replication marker；region 目录不存在则全跳过",
        "lastFlushedSequenceId >= entry.seqId → 跳过",
        "meta marker 只在 keepRegionEvent(entry) 时保留",
        "wal.split.to.hfile=false → recovered.edits",
        "文件名 %019d；目录 recovered.edits",
    ], color=TEAL)

    y = section(b, y, "⑥ Region 打开：recovered.edits 重放", ORANGE)
    y = step(b, y, "HRegion.initialize", "initializeStores → replayRecoveredEditsIfAny", ORANGE)
    y = step(b, y, "replayRecoveredEdits", "读 recovered.edits；按 seqId 升序", ORANGE)
    y = step(b, y, "过滤", "key.seqId <= store maxSeqId → 跳过", ORANGE)
    y = step(b, y, "restoreEdit", "setSequenceId → MemStore；超阈值 flush", ORANGE)
    y = step(b, y, "收尾", "flush + 删 recovered.edits + advanceTo", ORANGE, arrow_next=False)

    y = section(b, y, "⑦ 默认值与易错点", ORANGE)
    y = card(b, y, [
        "split.wal.zk.coordinated=false（ZK 版废弃）",
        "SCP 等 meta loaded，否则 suspend/yield",
        "WAL split 默认写 recovered.edits，不直接写 HFile",
        "SCP 卡住先看 meta online / WAL split 进度",
        "旧 MasterProcWALs 迁移失败 → 新主启动失败",
        "At-Least-Once：rollback 必须幂等",
        "下一篇 H6：MVCC 与并发读写",
    ], color=ORANGE)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ha-recovery.png", FIG_DIR / "web" / "fig1-ha-recovery.jpg")
