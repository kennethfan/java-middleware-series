#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z5 内容配图（手机版）：FastLeaderElection 选主流程。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-Leader选举-FastLeaderElection-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · FastLeaderElection", "选主：比谁最新，凑够多数",
                  ["LOOKING → 广播 Notification → 收票换票", "peerEpoch → zxid → sid；quorum > N/2"])

    y = section(b, y, "① 角色与状态", color=GREEN)
    y = card(b, y, ["ServerState：LOOKING / FOLLOWING",
                    "LEADING / OBSERVING",
                    "LOOKING → lookForLeader() 返回 Vote",
                    "FastLeaderElection：electionAlg=3 唯一",
                    "electionEpoch = logicalclock（本轮）",
                    "peerEpoch = 候选 leader 的 ZXID epoch"], color=BLUE)

    y = section(b, y, "② 选票与消息", color=GREEN)
    y = card(b, y, ["Notification：leader / zxid / electionEpoch",
                    "peerEpoch / state / sid / qv",
                    "Vote：id / zxid / electionEpoch / peerEpoch",
                    "WorkerSender → QCM.toSend → 发送队列",
                    "WorkerReceiver → recvqueue → lookForLeader"], color=TEAL)

    y = section(b, y, "③ 一轮选举", color=GREEN)
    y = step(b, y, "logicalclock++；提名自己", "(myid, lastLoggedZxid, currentEpoch)", GREEN)
    y = step(b, y, "sendNotifications()", "发给 current+next voters", GREEN)
    y = step(b, y, "收票：totalOrderPredicate", "peerEpoch → zxid → sid 取最大", AMBER)
    y = step(b, y, "electionEpoch 轮次处理", "更大：同步/清 recvset/重评；更小：丢", AMBER)
    y = step(b, y, "getVoteTracker + hasAllQuorums", "QuorumMaj：> votingMembers.size()/2", TEAL)
    y = step(b, y, "finalizeWait = 200ms", "吸收更优提案；无更优才结束", TEAL)
    y = step(b, y, "checkLeader + setPeerState", "LEADING / FOLLOWING / OBSERVING", PURPLE, arrow_next=False)

    y = section(b, y, "④ 迟到节点：outofelection", color=GREEN)
    y = card(b, y, ["收到 FOLLOWING / LEADING 通知",
                    "过多数 + checkLeader（leader 在 LEADING）",
                    "logicalclock 同步对端 electionEpoch",
                    "直接跟随现 leader，不必重选"], color=AMBER)

    y = section(b, y, "⑤ QuorumCnxManager", color=GREEN)
    y = card(b, y, ["election 端口 Listener（常用 3888）",
                    "读对端 sid：sid < myId → 关闭入站",
                    "本端反向 connectOne(sid)（大 id 连小 id）",
                    "每对节点保留一条连接",
                    "mySid == sid → loopback",
                    "sid == myId → 告警 myid 重复"], color=TEAL)

    y = section(b, y, "⑥ 生产坑与参数", color=GREEN)
    y = card(b, y, ["至少 3 个 participant；2 节点无容错",
                    "initLimit / syncLimit 必配（0 报错）",
                    "electionAlg 只支持 3；旧 LeaderElection 已移除",
                    "超时退避 200ms → 60s 重发 / connectAll",
                    "observer 不投票，只跟随",
                    "下一篇 Z6：分布式锁与选主"], color=RED)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 一轮选举的端到端流程", "从 LOOKING 到选定 leader",
                  ["输入：节点进入 LOOKING；输出：进入角色状态",
                   "规则：peerEpoch → zxid → sid；quorum 过半"])

    y = section(b, y, "① 主链路", color=GREEN)
    y = step(b, y, "1. 启动本轮", "logicalclock++，提名自己", GREEN)
    y = step(b, y, "2. 广播提案", "Notification 发给 voting members", GREEN)
    y = step(b, y, "3. 收票比较", "更高轮次同步；同轮按三元组换票", AMBER)
    y = step(b, y, "4. 统计多数", "getVoteTracker + hasAllQuorums", AMBER)
    y = step(b, y, "5. 等待稳定", "finalizeWait=200ms 吸收更优票", TEAL)
    y = step(b, y, "6. 确认 leader", "checkLeader 通过，setPeerState", TEAL)
    y = step(b, y, "7. 进入角色", "LEADING / FOLLOWING / OBSERVING", PURPLE, arrow_next=False)

    y = section(b, y, "② 分支与边界", color=GREEN)
    y = card(b, y, ["收不到票：connectAll / 指数退避重发",
                    "ElectionEpoch 更小：丢弃旧轮次",
                    "ElectionEpoch 更大：清 recvset 重评",
                    "迟到节点：outofelection 直接跟随",
                    "observer 不投票，不参与 quorum"], color=RED)
    y = footer_box(b, y, ["超时退避 200ms → 60000ms；无 quorum 时保持 LOOKING。"], color=TEAL)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 收票与失败判定", "一张票是否算数，走哪条分支",
                  ["electionEpoch 决定轮次；peerEpoch/zxid/sid 决定优劣",
                   "outofelection 让迟到节点不打断现集群"])

    y = section(b, y, "① 收票判定", color=GREEN)
    y = rows_card(b, y, [
        ("electionEpoch > 本机", "同步时钟，清 recvset，重评提案"),
        ("electionEpoch < 本机", "丢弃旧轮次票"),
        ("同一轮次", "totalOrderPredicate 更优则换票重发"),
        ("票数过半", "finalizeWait=200ms 再确认"),
        ("checkLeader 失败", "继续等 leader 的 LEADING 通知"),
        ("无 quorum", "退避重发/connectAll，保持 LOOKING"),
    ], color=TEAL)

    y = section(b, y, "② outofelection", color=GREEN)
    y = rows_card(b, y, [
        ("收到 FOLLOWING/LEADING", "同轮入 recvset，否则入 outofelection"),
        ("过多数 + checkLeader", "同步 logicalclock，直接跟随"),
        ("未过多数", "继续收集通知"),
    ], color=AMBER)
    y = footer_box(b, y, ["迟到节点不必重选：确认现 leader 后直接进入跟随状态。"], color=TEAL)
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-fle-flow.png", FIG_DIR / "web" / "fig1-fle-flow.jpg")

    svg_path2 = Path("/tmp/zk-z5-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-election-flow.png",
           FIG_DIR / "web" / "fig2-election-flow.jpg")

    svg_path3 = Path("/tmp/zk-z5-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-vote-decision.png",
           FIG_DIR / "web" / "fig3-vote-decision.jpg")
