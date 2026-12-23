#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ8 内容配图（手机版）：NameServer 路由与 Broker 高可用。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-NameServer与高可用-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 路由与高可用", "NameServer 为什么不需要 ZK",
                  ["无状态路由登记处 + Broker 注册/心跳", "+ Broker 主从 HA"])

    y = section(b, y, "① NameServer 内存里的五张表（没有持久化）")
    y = card(b, y, ["topicQueueTable · brokerAddrTable · clusterAddrTable",
                    "brokerLiveTable · filterServerTable",
                    "topic→队列 · brokerName→地址 · cluster→broker",
                    "存活信息 · filter server"], color=BLUE)

    y = section(b, y, "② 注册：Broker 向所有 NameServer 注册（每 30s）")
    y = step(b, y, "Broker", "启动 / 每 30s", TEAL)
    y = step(b, y, "BrokerOuterAPI", "registerBrokerAll", TEAL)
    y = step(b, y, "全部 NameServer", "逐个发送", TEAL)
    y = step(b, y, "RouteInfoManager", "五张表 + live", TEAL)
    y = step(b, y, "返回 masterAddr", "给 slave 用", TEAL, arrow_next=False)

    y = section(b, y, "③ 剔除：断连立即删，5s 扫描、2min 超时")
    y = step(b, y, "channel close", "Housekeeping", AMBER)
    y = step(b, y, "onChannelDestroy", "unRegisterBroker", AMBER)
    y = step(b, y, "scan 每 5s", "brokerLiveTable", AMBER)
    y = step(b, y, "2min 超时", "closeChannel + 删除", AMBER, arrow_next=False)
    y = card(b, y, ["心跳 = 注册（30s）或 BROKER_HEARTBEAT（5.x）",
                    "lastUpdateTimestamp 超时即失效"], color=TEAL)

    y = section(b, y, "④ 客户端路由：30s 刷新 + 按需")
    y = step(b, y, "MQClientInstance", "定时 30s", BLUE)
    y = step(b, y, "NameServer", "pickupTopicRouteData", BLUE)
    y = step(b, y, "TopicRouteData", "topicQueue + brokerAddrs", BLUE)
    y = step(b, y, "本地缓存", "TopicPublishInfo", BLUE, arrow_next=False)

    y = section(b, y, "⑤ Broker 高可用：主从复制在 Broker 自己身上")
    y = card(b, y, ["DefaultHAService：AcceptSocketService / HAClient",
                    "GroupTransferService；SlaveSynchronize 限频 60s，timer 3s",
                    "自动切换：DLedger / Controller；经典模式需人工"], color=BLUE)

    y = section(b, y, "⑥ 为什么不需要 ZK")
    y = card(b, y, ["路由可重建：NameServer 重启后靠 Broker 重新注册",
                    "节点之间不互相同步（AP 倾向）",
                    "选主/副本交给 Broker：DLedger（Raft CommitLog）",
                    "或 5.x Controller 模式；客户端缓存 + 重试兜底"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/rq8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-namesrv.png", FIG_DIR / "web" / "fig1-namesrv.jpg")
