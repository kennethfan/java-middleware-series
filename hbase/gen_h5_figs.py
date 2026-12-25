#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H5 内容配图（手机版）：HBase 高可用与恢复。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · RegionServer 崩溃到 Region 恢复", "meta 先上线，WAL 再 split",
                  ["输入：/hbase/rs/<sn> 临时节点消失",
                   "输出：Region 重新上线；原 WAL 归档 oldWALs"])
    y = section(b, y, "① 发现与提交", ORANGE)
    y = step(b, y, "ZK 节点消失", "RegionServerTracker → expireServer", ORANGE)
    y = step(b, y, "提交 SCP", "submitServerCrash(sn, true, force)", ORANGE)
    y = step(b, y, "SCP 持久化", "写入 master:store；Master 挂了也能续", ORANGE, arrow_next=False)

    y = section(b, y, "② meta 优先分支", ORANGE)
    y = step(b, y, "carryingMeta", "先 markRegionsAsCrashed(meta)", ORANGE)
    y = step(b, y, "SPLIT_META_LOGS", "只 split meta WAL；循环检查到完成", ORANGE)
    y = step(b, y, "ASSIGN_META", "先 assign hbase:meta 并上线", ORANGE)
    y = step(b, y, "继续普通 Region", "meta 未加载时非 meta SCP yield", ORANGE, arrow_next=False)

    y = section(b, y, "③ 普通 Region 恢复", ORANGE)
    y = step(b, y, "GET_REGIONS", "取死 RS 的 Region 并标 crashed", ORANGE)
    y = step(b, y, "SPLIT_LOGS", "每个 WAL 一个 SplitWALProcedure", ORANGE)
    y = step(b, y, "派到活 RS", "SplitWALRemote → Callable → WALSplitter", ORANGE)
    y = step(b, y, "recovered.edits", "按 Region/seqId 写文件；原 WAL 归档", ORANGE)
    y = step(b, y, "ASSIGN", "TransitRegionStateProcedure 重新分配", ORANGE)
    y = step(b, y, "打开 Region", "replayRecoveredEdits → flush → 清理", ORANGE, arrow_next=False)

    y = section(b, y, "④ 失败与重试", TEAL)
    y = card(b, y, [
        "worker 崩溃/一般错误：Procedure retry、换 worker",
        "DoNotRetryIOException：上层重试/换服务器",
        "WAL 损坏：skip.errors=false 默认重试",
        "meta 不在线：非 meta SCP 挂起等待",
    ], color=TEAL)
    y = footer_box(b, y, ["顺序不变量：meta 在线 → WAL 分裂 → 重新分配 → replay。"], color=TEAL)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · Master 恢复：WAL 回放与状态机", "WAL 回放与 Procedure 状态机",
                  ["ZK 只选主；恢复靠 MasterRegion 与 Procedure Store",
                   "新主先回放 MasterRegion WAL，再加载 Procedure 状态"])
    y = section(b, y, "① 启动恢复顺序", ORANGE)
    y = step(b, y, "Master 选举", "ZK /hbase/master 临时节点决定 active", ORANGE)
    y = step(b, y, "MasterRegion.open", "死主 WAL → -dead → recovered.wals", ORANGE)
    y = step(b, y, "replayWALs", "recoverFileLease → rename → HRegion 回放", ORANGE)
    y = step(b, y, "RegionProcedureStore", "扫描 master:store 的 proc:d → ProcedureTree", ORANGE)
    y = step(b, y, "ProcedureExecutor", "load 重建栈/锁；startWorkers 稍后", ORANGE, arrow_next=False)

    y = section(b, y, "② Procedure 持久化结构", ORANGE)
    y = card(b, y, [
        "master:store 的 proc:d 列保存 Procedure protobuf",
        "row key 含 procId；删除写空值保留 maxProcId",
        "parent/child 关系由 ProcedureTree.build 重建",
        "有 child：insert(proc, subprocs) 持久化子树",
        "完成且无父：delete(proc, childIds)；否则 update",
        "FAILED 走 rollback；rollback 可能多次调用",
    ], color=BLUE)

    y = section(b, y, "③ 状态与失败边界", TEAL)
    y = rows_card(b, y, [
        ("RUNNABLE/RUNNING", "Worker 取任务执行；结果落 store"),
        ("WAITING/WAITING_TIMEOUT", "等依赖或退避；超时后重新调度"),
        ("FAILED", "进入 rollback；rollback 必须幂等"),
        ("SUCCESS/ROLLEDBACK", "清理 child；完成后按 TTL 回收"),
    ], color=TEAL)

    y = section(b, y, "④ 崩溃影响", ORANGE)
    y = card(b, y, [
        "store lease 丢失：listener abort Master",
        "Procedure 损坏：abortOnCorruption=false 仅告警",
        "旧 MasterProcWALs：tryMigrate 迁移，失败阻塞启动",
        "MasterRegion WAL 同步失败 → Master abort",
    ], color=AMBER)
    y = footer_box(b, y, ["不变量：状态先持久化再执行；新主按 At-Least-Once 重放。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ha-recovery.png", FIG_DIR / "web" / "fig1-ha-recovery.jpg")

    svg_path2 = Path("/tmp/hbase-h5-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-scp-wal-split-recovery.png", FIG_DIR / "web" / "fig2-scp-wal-split-recovery.jpg")

    svg_path3 = Path("/tmp/hbase-h5-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-master-procedure-state.png", FIG_DIR / "web" / "fig3-master-procedure-state.jpg")
