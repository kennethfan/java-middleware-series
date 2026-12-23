#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z5 内容配图（手机版）：FastLeaderElection 选主流程。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-fle-flow.png", FIG_DIR / "web" / "fig1-fle-flow.jpg")
