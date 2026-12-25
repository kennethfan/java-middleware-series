#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ8 内容配图（手机版）：NameServer 路由与 Broker 高可用。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 注册、路由查询与失效剔除", "NameServer 只做登记",
                  ["Broker 向所有 NameServer 注册，30s 一次",
                   "客户端 30s 拉路由；断连或超时就把 Broker 删掉"])

    y = section(b, y, "① Broker 注册")
    y = step(b, y, "Broker 启动 / 每 30s", "registerBrokerAll", TEAL)
    y = step(b, y, "遍历全部 NameServer", "BrokerOuterAPI 逐个发", TEAL)
    y = step(b, y, "RouteInfoManager", "更新五张内存表", TEAL)
    y = step(b, y, "返回 masterAddr", "slave 拿 haServerAddr 连主", TEAL, arrow_next=False)

    y = section(b, y, "② 客户端拿路由")
    y = step(b, y, "MQClientInstance", "每 30s 定时刷新", BLUE)
    y = step(b, y, "GET_ROUTEINFO_BY_TOPIC", "请求码 105", BLUE)
    y = step(b, y, "pickupTopicRouteData", "组装 TopicRouteData", BLUE)
    y = step(b, y, "本地缓存", "发送/消费选择 MessageQueue", BLUE, arrow_next=False)

    y = section(b, y, "③ 失效剔除的两条路")
    y = step(b, y, "路径 A · 通道断开/异常/空闲", "BrokerHousekeepingService 回调", AMBER, arrow_next=False)
    y = step(b, y, "onChannelDestroy", "立即 unRegisterBroker 删表", AMBER, arrow_next=False)
    y = step(b, y, "路径 B · 每 5s 扫描", "brokerLiveTable 超时检查", AMBER)
    y = step(b, y, "2 分钟无更新", "closeChannel + 删除", AMBER, arrow_next=False)
    y = card(b, y, ["心跳 = 注册（30s）或 BROKER_HEARTBEAT（5.x）",
                    "slave 注册也会刷新 brokerAddrTable"], color=TEAL)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 存活判定与高可用边界", "NameServer 不选主，切换靠 Broker",
                  ["brokerId=0 是 master，>0 是 slave",
                   "经典主从无自动切换；DLedger / Controller 才有"])

    y = section(b, y, "① 存活判定")
    y = step(b, y, "注册 / 心跳", "刷新 BrokerLiveInfo.lastUpdateTimestamp", BLUE)
    y = step(b, y, "每 5s 扫描", "lastUpdate + heartbeatTimeout < now ?", BLUE)
    y = step(b, y, "超过 2 分钟", "关闭 channel 并 unRegister", BLUE, arrow_next=False)
    y = card(b, y, ["brokerLiveTable 存 channel、haServerAddr、DataVersion",
                    "brokerAddrTable 中同一 IP:PORT 只保留一个 brokerId"], color=TEAL)

    y = section(b, y, "② 角色与复制")
    y = rows_card(b, y, [
        ("brokerId = 0", "master，可读写；brokerId > 0 是 slave"),
        ("ASYNC_MASTER", "主写成功即返回，不等 slave"),
        ("SYNC_MASTER", "等 slave 确认；inSyncReplicas 默认 1 含 master"),
        ("slaveReadEnable", "默认 false，消费者不从 slave 读"),
    ], color=BLUE, desc_size=13.5, row_h=44)

    y = section(b, y, "③ 自动切换的几种模式")
    y = rows_card(b, y, [
        ("经典主从", "不自动切换，需人工或外部工具"),
        ("DLedger", "CommitLog 走 Raft，主挂自动选举"),
        ("Controller 模式", "独立 Controller quorum 选主并通知 Broker"),
        ("Slave Acting Master", "主挂时最小 brokerId 的 slave 代理"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = section(b, y, "④ 默认值")
    y = card(b, y, ["registerNameServerPeriod = 30s",
                    "scanNotActiveBrokerInterval = 5s",
                    "BROKER_CHANNEL_EXPIRED_TIME = 2min",
                    "haListenPort = 10912 · slave 元数据同步限频 60s"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, (fn, name) in enumerate(((fig1, "fig1-namesrv"),
                                    (fig2, "fig2-register-flow"),
                                    (fig3, "fig3-ha-boundary")), 1):
        svg_path = Path(f"/tmp/rq8-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
