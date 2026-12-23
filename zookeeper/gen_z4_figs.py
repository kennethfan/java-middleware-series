#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z4 内容配图（手机版）：Zab 广播与崩溃恢复。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-zab-flow.png", FIG_DIR / "web" / "fig1-zab-flow.jpg")
