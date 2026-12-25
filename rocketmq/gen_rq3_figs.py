#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ3 内容配图（手机版）：生产者发送方式与路由发现。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-生产者发送与路由-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 生产者", "三种发送方式与路由发现",
                  ["SYNC 等结果 · ASYNC 回调 · ONEWAY 发完不管", "发之前先问 NameServer 路由"])

    y = section(b, y, "① 三种发送方式（CommunicationMode）")
    y = rows_card(b, y, [
        ("SYNC", "invokeSync；等结果；默认重试 2 次（共 3 次）"),
        ("ASYNC", "invokeAsync；回调；回调内重试 2 次"),
        ("ONEWAY", "invokeOneway；不等响应、不重试，可能丢"),
    ], color=BLUE)

    y = section(b, y, "② send 主流程")
    y = step(b, y, "校验 → 找路由", "makeSureStateOK → TopicPublishInfo", BLUE)
    y = step(b, y, "选队列", "selectOneMessageQueue", BLUE)
    y = step(b, y, "sendKernelImpl", "构造请求", BLUE)
    y = step(b, y, "invoke", "Sync / Async / Oneway", BLUE, arrow_next=False)

    y = section(b, y, "③ 路由发现：本地缓存 + 按需拉 + 30s 定时刷新")
    y = card(b, y, ["topicPublishInfoTable：本地缓存",
                    "GET_ROUTEINFO_BY_TOPIC（RequestCode 105）",
                    "TopicRouteData → 按 writeQueueNums 展开",
                    "默认每 30s 刷新（pollNameServerInterval=30000）",
                    "找不到 Topic 路由时用默认 Topic 兜底"], color=TEAL)

    y = section(b, y, "④ 选队列与故障规避")
    y = rows_card(b, y, [
        ("ThreadLocalIndex", "轮询选队列"),
        ("lastBrokerName", "重试避开刚失败的 broker"),
        ("sendLatencyFaultEnable", "延迟画像：可用 → 可达 → 轮询"),
    ], color=AMBER)

    y = section(b, y, "⑤ 重试与顺序消息")
    y = card(b, y, ["SYNC：timesTotal = 1 + 2 = 3 次尝试；总超时递减",
                    "ASYNC：onExceptionImpl 换 broker 重试 2 次",
                    "ONEWAY：不重试",
                    "顺序消息 sendSelectImpl：选定队列后直接发",
                    "不再换队列——保证队列内有序"], color=TEAL)

    y = section(b, y, "⑥ 默认值")
    y = card(b, y, ["sendMsgTimeout = 3000ms",
                    "retryTimesWhenSendFailed = 2",
                    "retryTimesWhenSendAsyncFailed = 2",
                    "maxMessageSize = 4MB",
                    "pollNameServerInterval = 30000ms",
                    "sendLatencyFaultEnable = false"], color=BLUE)

    y = card(b, y, ["异步的 onException 不处理 = 丢消息",
                    "重试可能重复，所以消费端要幂等"], color=AMBER)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 一次 send 的完整路径", "先找路由拿队列，再选队列发送",
                  ["路由：本地缓存 / 按需拉 NameServer / 30s 刷新",
                   "三种模式只在最后一步分叉"])

    y = section(b, y, "① 校验与找路由")
    y = step(b, y, "send / sendOneway", "入口按 CommunicationMode 分派", TEAL)
    y = step(b, y, "sendDefaultImpl", "校验状态与消息后进入主循环", TEAL)
    y = step(b, y, "tryToFindTopicPublishInfo", "本地 table 有且可用就直接返回", TEAL)
    y = step(b, y, "按需拉路由", "缺失时 GET_ROUTEINFO_BY_TOPIC 问 NameServer", TEAL)
    y = step(b, y, "TopicRouteData", "按 writeQueueNums 展开 MessageQueue", TEAL, arrow_next=False)

    y = section(b, y, "② 路由展开时过滤什么")
    y = card(b, y, ["只展开有写权限、且有 master 地址的 broker",
                    "队列数取 writeQueueNums，不是 readQueueNums",
                    "后台每 30s 刷新；新 Topic 可能先失败再拉到路由"], color=BLUE)

    y = section(b, y, "③ 选队列与发送")
    y = step(b, y, "selectOneMessageQueue", "轮询 + lastBrokerName 过滤", BLUE)
    y = step(b, y, "sendKernelImpl", "构造请求头（topic/queueId/properties）+ body", BLUE)
    y = step(b, y, "MQClientAPIImpl.sendMessage", "按 CommunicationMode 分发", BLUE)
    y = step(b, y, "SYNC / ASYNC / ONEWAY", "invokeSync / invokeAsync / invokeOneway", BLUE, arrow_next=False)

    y = section(b, y, "④ 三种模式的返回点")
    y = rows_card(b, y, [
        ("SYNC", "等响应，processSendResponse 解析 SendResult"),
        ("ASYNC", "立即返回；回调里处理成功或异常"),
        ("ONEWAY", "不等响应，没有回调，可能丢"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = card(b, y, ["发送前不确认队列一定在线：失败后靠重试与故障规避",
                    "异步回调不处理 onException，等价于丢消息"], color=TEAL)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 重试、规避与边界决策", "重试有上限，顺序不能换队列",
                  ["总超时预算随每次尝试递减",
                   "非 SEND_OK 是否换 broker 由开关决定"])

    y = section(b, y, "① 同步重试循环")
    y = step(b, y, "timesTotal", "1 + retryTimesWhenSendFailed = 3", BLUE)
    y = step(b, y, "选下一个队列", "带 lastBrokerName，尽量避开刚失败 broker", BLUE)
    y = step(b, y, "sendKernelImpl", "剩余超时 = timeout - 已耗时", BLUE)
    y = step(b, y, "SEND_OK ?", "是则返回；否则看是否继续下一次", BLUE, arrow_next=False)

    y = section(b, y, "② 非 SEND_OK 的边界")
    y = card(b, y, ["SEND_OK：直接返回",
                    "刷盘超时 / 从副本超时等非 OK：",
                    "默认 retryAnotherBrokerWhenNotStoreOK=false",
                    "不换 broker；开启后才会 continue 下一轮"], color=AMBER)

    y = section(b, y, "③ 异步重试与背压")
    y = rows_card(b, y, [
        ("异步失败", "onExceptionImpl：未超次数则换 broker 重发"),
        ("异步耗尽", "最后调 sendCallback.onException 交给业务"),
        ("背压开启", "信号量拿不到 → 直接回调 RemotingTooMuchRequestException"),
        ("线程池拒绝", "背压开启时同步执行，否则抛 MQClientException"),
    ], color=PURPLE, desc_size=13.5, row_h=46)

    y = section(b, y, "④ 顺序消息：不允许换队列")
    y = card(b, y, ["sendSelectImpl 用 MessageQueueSelector 定好队列",
                    "直接 sendKernelImpl，不轮询、不换 broker",
                    "同一 key 永远同一队列；失败由业务重试到同一队列",
                    "全局有序只能 1 个队列，代价是串行吞吐"], color=TEAL)

    y = section(b, y, "⑤ 故障规避开关")
    y = card(b, y, ["默认 false：只过滤 lastBrokerName",
                    "开启后：available → reachable → 轮询",
                    "故障画像来自 updateFaultItem",
                    "记录耗时与结果，隔离慢 broker"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, fn in enumerate((fig1, fig2, fig3), 1):
        svg_path = Path(f"/tmp/rq3-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        name = {1: "fig1-producer", 2: "fig2-send-flow", 3: "fig3-retry"}[i]
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
