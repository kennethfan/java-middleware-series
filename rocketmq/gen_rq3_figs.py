#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ3 内容配图（手机版）：生产者发送方式与路由发现。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, INK, M, TEAL, card, header, render,  # noqa: E402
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


if __name__ == "__main__":
    svg_path = Path("/tmp/rq3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-producer.png", FIG_DIR / "web" / "fig1-producer.jpg")
