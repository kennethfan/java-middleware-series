#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z1 内容配图（手机版）：注册中心与 CAP。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-注册中心与CAP-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · ZooKeeper 与 CAP", "注册中心，分区时选什么？",
                  ["P 是前提：网络分区总会发生", "ZK 选 CP：写靠多数派 → 选主/锁/元数据"])

    y = section(b, y, "① 注册中心要什么", color=GREEN)
    y = card(b, y, ["注册：实例写地址 / 权重 / 元数据",
                    "发现：读列表 + Watcher 变更通知",
                    "健康检查：会话心跳 + 临时节点摘除",
                    "一致性：唯一、有序的成员视图"], color=BLUE)

    y = section(b, y, "② CAP 不是三选二", color=AMBER)
    y = card(b, y, ["P 是前提：网络分区总可能发生",
                    "CP：少数派拒绝写 / 停服，保唯一视图",
                    "AP：两侧继续响应，列表可能旧",
                    "ZK CP · Eureka AP · Nacos 双模",
                    "etcd / Consul CP（Raft）"], color=AMBER)

    y = section(b, y, "③ ZK 的 CP 落在哪", color=GREEN)
    y = card(b, y, ["QuorumMaj：ackSet.size() > half",
                    "half = votingMembers.size() / 2",
                    "3 个 → 过半 2；2 个 → 要 2/2",
                    "observer 不计票，不提升写可用",
                    "写：leader 提议 + 多数 fsync ack"], color=GREEN)

    y = section(b, y, "④ 会话 = 健康检查", color=GREEN)
    y = card(b, y, ["tickTime 默认 3000ms",
                    "min=2×tick（6s）· max=20×tick（60s）",
                    "客户端 ping：readTimeout=2/3×session",
                    "过期：SessionTrackerImpl → killSession",
                    "临时节点随之删除 → watcher 通知",
                    "只证连接活，不是业务 ready"], color=TEAL)

    y = section(b, y, "⑤ 读边界与 sync", color=GREEN)
    y = card(b, y, ["follower 本地读可能滞后",
                    "默认顺序一致 + 单系统视图",
                    "最新已提交：sync() flush 到 leader",
                    "readonlymode.enabled 默认 false；开了只读",
                    "ConnectionLoss 结果未知；SessionExpired 要重注册"], color=PURPLE)

    y = section(b, y, "⑥ 配置与角色", color=GREEN)
    y = card(b, y, ["participant（投票）+ observer（只读）",
                    "server.X=host:2888:3888[:observer]",
                    "peerType=participant（默认）",
                    "initLimit / syncLimit 必配；electionAlg 仅 3",
                    "maxClientCnxns=60（单 IP）",
                    "znode 数据 ≤ 1MB · 顺序后缀 10 位"], color=GREEN)

    y = section(b, y, "⑦ 选型与面试速答", color=GREEN)
    y = card(b, y, ["ZK：CP — 选主 / 锁 / 配置元数据",
                    "Eureka：AP — 发现优先，列表可能旧",
                    "Nacos：AP/CP 双模；etcd/Consul：Raft CP",
                    "2 个 participant 无容错；3 容 1、5 容 2",
                    "单 znode ≤1MB；临时节点不能有子节点",
                    "3.9.7 默认 tickTime=3000ms（6s–60s）"], color=PURPLE)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 端到端流程", "从实例启动，到被摘除",
                  ["输入：实例启动并申请会话", "输出：消费者看到成员变化并重新读取"])

    y = section(b, y, "① 注册与摘除主链路", color=GREEN)
    y = step(b, y, "1. 建会话", "请求 timeout 被夹到 [2t, 20t]", GREEN)
    y = step(b, y, "2. create -e", "写请求转 leader，进入 quorum", GREEN)
    y = step(b, y, "3. 多数派确认", "follower 落盘 ACK，节点可见", AMBER)
    y = step(b, y, "4. 消费者订阅", "getChildren 读列表并挂 watch", AMBER)
    y = step(b, y, "5. 正常下线", "closeSession，节点立即删除", TEAL)
    y = step(b, y, "6. 异常断连", "ping 停止，到期后 killSession", TEAL, arrow_next=False)

    y = section(b, y, "② 分支与边界", color=GREEN)
    y = card(b, y, ["写不到 quorum：create 失败，可重试",
                    "断连但未过期：同会话重连，节点还在",
                    "会话过期：临时节点删除，需重新注册",
                    "watch 只给事件，消费者必须重读列表",
                    "会话活 != 业务 ready：readiness 另做"], color=AMBER)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 会话状态与失效判定", "会话怎么从建立走到过期",
                  ["客户端状态机与服务端计时共同决定临时节点去留",
                   "默认 tickTime=3000ms：会话夹在 6s–60s"])

    y = section(b, y, "① 客户端状态", color=GREEN)
    y = rows_card(b, y, [
        ("CONNECTING", "正在建 TCP；isAlive=true"),
        ("ASSOCIATING", "已发连接请求，等会话建立"),
        ("CONNECTED", "会话可用，可正常收发"),
        ("CONNECTEDREADONLY", "只读模式，仅少数派开启时出现"),
        ("CLOSED / AUTH_FAILED", "终止态，isAlive=false"),
    ], color=BLUE)

    y = section(b, y, "② 时间预算", color=GREEN)
    y = card(b, y, ["sessionTimeout 由客户端申请，服务端夹取",
                    "min = 2×tickTime（默认 6000ms）",
                    "max = 20×tickTime（默认 60000ms）",
                    "connectTimeout = sessionTimeout / 地址数",
                    "readTimeout = sessionTimeout × 2 / 3",
                    "expirationTimeout = sessionTimeout × 4 / 3"], color=AMBER)

    y = section(b, y, "③ 失效判定与去向", color=GREEN)
    y = rows_card(b, y, [
        ("服务端到期", "SessionTrackerImpl → expire → killSession"),
        ("临时节点", "按 ephemerals[session] 批量删除"),
        ("客户端失联", "readTimeout 内无包 → 状态 CLOSED"),
        ("重连未过期", "同 session 重连，watch 仍需补挂"),
        ("会话已过期", "Expired 后必须新建会话并重注册"),
    ], color=TEAL)
    y = footer_box(b, y, ["边界：GC/网络抖动可让活实例被误摘；readiness 需另做。"], color=TEAL)
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-cap-zk.png", FIG_DIR / "web" / "fig1-cap-zk.jpg")

    svg_path2 = Path("/tmp/zk-z1-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-register-lifecycle.png",
           FIG_DIR / "web" / "fig2-register-lifecycle.jpg")

    svg_path3 = Path("/tmp/zk-z1-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-session-states.png",
           FIG_DIR / "web" / "fig3-session-states.jpg")
