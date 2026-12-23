#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A2 内容配图（手机版）：Apollo ReleaseMessage 扫描与长轮询推送。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-配置推送与长轮询-figs"
APOLLO = "#c2410c"


def fig1():
    b, y = header("图 1 · Apollo 配置推送", "Outbox · 扫描 · 长轮询 · 拉取",
                  ["ReleaseMessage.Id=notificationId；releaseKey 是 Release 版本",
                   "HTTP 长轮询 + 60s 超时 304；没有 WebSocket/SSE 推送端点"])
    y = section(b, y, "① Outbox：发布事务写消息", APOLLO)
    y = step(b, y, "发布/回滚/灰度/删除", "事务内写 Release + ReleaseMessage；分支用父 cluster", APOLLO)
    y = step(b, y, "ReleaseMessage", "Id 自增=notificationId；Message=appId+cluster+namespace", APOLLO)
    y = step(b, y, "DatabaseMessageSender", "toClean 队列 100；异步删同 key 旧 Id（批 100）", APOLLO, arrow_next=False)

    y = section(b, y, "② 扫描器：各 Config 节点自己扫 DB", TEAL)
    y = step(b, y, "ReleaseMessageScanner", "1s 轮询 / 批 500；启动 maxId=当前最大，不回放旧", TEAL)
    y = step(b, y, "Id 空洞补偿", "missingReleaseMessages 追 10 轮；findAllById 补扫", TEAL)
    y = step(b, y, "监听器列表", "RMSC / 灰度规则 / ConfigCache / 文件Cache / NCV2", TEAL)
    y = step(b, y, "ReleaseMessageServiceWithCache", "key→最新消息；长轮询初始比较与 messages 用", TEAL, arrow_next=False)

    y = section(b, y, "③ 服务端长轮询：NotificationControllerV2", AMBER)
    y = step(b, y, "GET /notifications/v2", "notifications=[namespace,notificationId]；DeferredResult", AMBER)
    y = step(b, y, "WatchKeysUtil", "指定 cluster / dataCenter / default + 公共 owner key", AMBER)
    y = step(b, y, "先注册再检查", "deferredResults[watchKey]；查最新 Id；closeEntityManager", AMBER)
    y = step(b, y, "超时或命中", "60s 超时 304；最新 Id > clientId → 200 通知+messages", AMBER)
    y = step(b, y, "handleMessage", "按 watchKey 找等待者；>100 异步单线程 100ms/批", AMBER, arrow_next=False)

    y = section(b, y, "④ 客户端：远端长轮询与拉取", PURPLE)
    y = step(b, y, "每 appId 一长轮询循环", "长轮询 QPS2；初始延迟 2s；读超时 90s；批量 namespace", PURPLE)
    y = step(b, y, "200 通知 / 304 超时", "更新 notificationId/messages；回调 repo；304 换节点", PURPLE)
    y = step(b, y, "失败退避", "1→120s 指数；重新选 Config Service", PURPLE)
    y = step(b, y, "RemoteConfigRepository", "通知后 trySync → GET /configs 带 messages", PURPLE)
    y = step(b, y, "拉取结果", "304 保持；200 全量/增量更新；5min 周期刷新兜底", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", APOLLO)
    y = card(b, y, [
        "config-service.cache.enabled 默认 false；RMSC 常驻缓存",
        "long.polling.timeout=60s（1..90s）；客户端读超时 90s",
        "消息扫描间隔 1s（最小 100ms）；批 500；空洞追 10 轮",
        "通知批量阈值 100；异步批间隔 100ms",
        "通知 ID=ReleaseMessage.Id；releaseKey 是 Release 版本",
        "公共 namespace 追加 owner appId watchKey",
        "WebSocket/SSE 未实现；网关 idle timeout >60s",
        "下一篇 A3：客户端本地缓存与容灾",
    ], color=APOLLO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/apollo-a2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-notification-flow.png", FIG_DIR / "web" / "fig1-notification-flow.jpg")
