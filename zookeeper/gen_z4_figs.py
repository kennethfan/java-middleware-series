#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z4 内容配图（手机版）：Zab 广播与崩溃恢复。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-Zab协议与崩溃恢复-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · Zab 协议", "先落盘，再提交；换主先对齐",
                  ["广播：PROPOSAL → ACK → COMMIT → 应用", "恢复：DIFF / TRUNC / SNAP + NEWLEADER 屏障"])

    y = section(b, y, "① 两种模式与状态", color=GREEN)
    y = card(b, y, ["广播：leader propose → follower 落盘 ACK",
                    "多数派 ACK → COMMIT → 按 zxid 应用",
                    "observer：只收 INFORM，不投票不 ACK",
                    "恢复：新 leader 推 epoch，learner 追平",
                    "ZabState：ELECTION→DISCOVERY→SYNC→BROADCAST"], color=BLUE)

    y = section(b, y, "② ZXID 与协议包", color=GREEN)
    y = card(b, y, ["ZXID = epoch<<32 | counter",
                    "新任期 counter 从 0；低 32 位全 1 强制重选",
                    "PROPOSAL=2 / ACK=3 / COMMIT=4 / INFORM=8",
                    "NEWLEADER=10 / DIFF=13 / TRUNC=14 / SNAP=15",
                    "QuorumPacket：type / zxid / data / authinfo"], color=TEAL)

    y = section(b, y, "③ 广播链路", color=GREEN)
    y = step(b, y, "Leader.propose", "PROPOSAL(zxid, txn) → forwardingFollowers", GREEN)
    y = step(b, y, "follower fzk.logRequest", "txn log append + fsync（SyncRequestProcessor）", GREEN)
    y = step(b, y, "SendAckRequestProcessor → ACK", "落盘后才回 ACK（zxid）", AMBER)
    y = step(b, y, "Leader.processAck → tryToCommit", "zxid-1 已提交 + hasAllQuorums", AMBER)
    y = step(b, y, "commit + inform", "COMMIT → follower；INFORM → observer", AMBER)
    y = step(b, y, "CommitProcessor → FinalRequestProcessor", "follower：pendingTxns 队首校验后应用", TEAL, arrow_next=False)

    y = section(b, y, "④ 崩溃恢复握手", color=GREEN)
    y = card(b, y, ["loadData：snapshot + txn log 回放",
                    "getEpochToPropose：max(acceptedEpoch)+1",
                    "FOLLOWERINFO → LEADERINFO → ACKEPOCH",
                    "syncFollower：DIFF / TRUNC / SNAP",
                    "NEWLEADER → ACK 落盘；quorum → startZkServer",
                    "UPTODATE：follower 进入广播"], color=TEAL)

    y = section(b, y, "⑤ DIFF / TRUNC / SNAP", color=GREEN)
    y = card(b, y, ["DIFF：落后在 committedLog 窗口内",
                    "TRUNC：follower 有 leader 没有的尾巴",
                    "SNAP：太旧 / 日志断档，整份快照",
                    "依据：peerLastZxid vs min/maxCommittedLog",
                    "TRUNC 会丢 overhang（未提交可丢）"], color=AMBER)

    y = section(b, y, "⑥ overhang", color=GREEN)
    y = card(b, y, ["旧 epoch 已提议、部分落盘、未提交",
                    "新 leader 有 → 随恢复成为历史",
                    "新 leader 无 → TRUNC 截掉 follower 尾巴",
                    "已提交不丢：多数派相交 + 选 zxid 最大",
                    "恢复后全体同一 zxid 前缀"], color=PURPLE)

    y = section(b, y, "⑦ 参数与坑", color=GREEN)
    y = card(b, y, ["tickTime=3000ms；initLimit/syncLimit 必配",
                    "snapCount=100000；autopurge 默认关",
                    "CommitProcessor：写按 session 等 commit",
                    "UNMATCHED_TXN_COMMIT → 进程退出",
                    "读可能落后 → sync / 连 leader",
                    "下一篇 Z5：FastLeaderElection 选举"], color=RED)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 崩溃恢复端到端", "换主之后，怎样对齐同一前缀",
                  ["输入：leader 崩溃或失联",
                   "输出：集群恢复广播；恢复期不接新写"])

    y = section(b, y, "① 恢复主链路", color=GREEN)
    y = step(b, y, "1. 选举", "多数派选出 zxid 最大的候选（Z5）", GREEN)
    y = step(b, y, "2. 新主恢复本地", "loadData：快照 + txn log 回放", GREEN)
    y = step(b, y, "3. epoch 握手", "FOLLOWERINFO → LEADERINFO → ACKEPOCH", AMBER)
    y = step(b, y, "4. 选择同步方式", "比较 peerLastZxid 与 committedLog", AMBER)
    y = step(b, y, "5. 同步日志/快照", "DIFF / TRUNC / SNAP", AMBER)
    y = step(b, y, "6. NEWLEADER 确认", "follower 落盘后 ACK，leader 等 quorum", TEAL)
    y = step(b, y, "7. 开放服务", "startZkServer → UPTODATE → 广播", TEAL, arrow_next=False)

    y = section(b, y, "② 分支与边界", color=GREEN)
    y = card(b, y, ["已提交不丢：多数派相交 + 选 zxid 最大",
                    "follower 多出的尾巴：TRUNC 截断",
                    "leader 多出的旧尾巴：随同步成为历史",
                    "超时 initLimit×tickTime：shutdown 或重选",
                    "observer 不参与 ACK、不投票"], color=RED)
    y = footer_box(b, y, ["直到 NEWLEADER 凑够 quorum，leader 才启动服务并接受新写。"], color=TEAL)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 写入状态与崩溃边界", "什么时候算已提交，崩在哪儿会怎样",
                  ["事务先在多数派落盘，再由 COMMIT 通知应用",
                   "崩溃点决定它被保留、补齐还是截断"])

    y = section(b, y, "① 事务状态迁移", color=GREEN)
    y = rows_card(b, y, [
        ("PROPOSED", "leader 发 PROPOSAL；follower 入 pendingTxns"),
        ("DURABLE", "follower fsync 后回 ACK；多数派持久化"),
        ("COMMITTED", "leader 满足 quorum 与顺序，发 COMMIT"),
        ("APPLIED", "各节点按序交 CommitProcessor 应用"),
    ], color=BLUE)

    y = section(b, y, "② 崩溃点与恢复结果", color=GREEN)
    y = rows_card(b, y, [
        ("未达 quorum", "新主无则丢弃；有则随同步成为历史"),
        ("达 quorum、未 COMMIT", "新主必含；经 DIFF/SNAP 补齐"),
        ("已发 COMMIT", "新主含；未应用者补齐"),
        ("follower 多尾巴", "peerLastZxid 超出 → TRUNC"),
        ("太旧/日志断档", "SNAP 重建 DataTree"),
    ], color=AMBER)

    y = section(b, y, "③ 判定依据", color=GREEN)
    y = card(b, y, ["提交条件：前序 zxid 已提交 + hasAllQuorums",
                    "quorum：voting members 过半，observer 不计",
                    "COMMIT 只带 zxid，follower 必须已有 pendingTxn",
                    "不匹配队首 → UNMATCHED_TXN_COMMIT 退出"], color=PURPLE)
    y = footer_box(b, y, ["已提交不丢：多数派持久化 + 选 zxid 最大 + 恢复同步。"], color=TEAL)
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-zab-flow.png", FIG_DIR / "web" / "fig1-zab-flow.jpg")

    svg_path2 = Path("/tmp/zk-z4-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-recovery-flow.png",
           FIG_DIR / "web" / "fig2-recovery-flow.jpg")

    svg_path3 = Path("/tmp/zk-z4-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-crash-boundary.png",
           FIG_DIR / "web" / "fig3-crash-boundary.jpg")
