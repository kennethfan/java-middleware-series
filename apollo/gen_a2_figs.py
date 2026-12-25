#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A2 内容配图（手机版）：Apollo ReleaseMessage 扫描与长轮询推送。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次发布通知的端到端时序", "Outbox → 扫描 → 长轮询 → 回查",
                  ["发布事务写 Release + ReleaseMessage；查询串只传版本",
                   "通知只推 Id 与 messages，正文由 /configs 回查"])
    y = section(b, y, "① 写侧与扫描：DB 为单一真相", APOLLO)
    y = step(b, y, "发布事务", "同一事务写 Release 与 ReleaseMessage（Id 自增）", APOLLO)
    y = step(b, y, "DatabaseMessageSender", "插消息；toClean 队列 100 异步删同 key 旧行", APOLLO)
    y = step(b, y, "ReleaseMessageScanner", "每 1s 查 Id>maxId，批 500；空洞最多追 10 轮", APOLLO)
    y = step(b, y, "fireMessageScanned", "按序回调：RMSC→灰度→缓存→文件→NCV2", APOLLO)
    y = section(b, y, "② 长轮询与回查：两阶段握手", TEAL)
    y = step(b, y, "GET /notifications/v2", "带 appId/cluster/notifications（各 namespace 的 Id）", TEAL)
    y = step(b, y, "WatchKeysUtil", "展开 cluster/dataCenter/default + 公共 owner key", TEAL)
    y = step(b, y, "先注册再查最新", "任一 key 最新 Id>客户端 Id → 200 通知", TEAL)
    y = step(b, y, "否则挂起 60s", "DeferredResult 超时返 304；closeEntityManager", TEAL)
    y = step(b, y, "客户端回查 /configs", "带 releaseKey/messages；304 保留，200 替换", TEAL,
             arrow_next=False)
    y = card(b, y, [
        "通知版本：notificationId = ReleaseMessage.Id",
        "内容版本：releaseKey 只在 /configs 判等",
        "长轮询客户端：每 appId 一条循环，QPS 2，读超时 90s",
        "失败退避：1→120s 指数；5min 周期刷新兜底",
    ], color=BLUE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 三套 ID 与失败/边界决策", "别混 ID：版本、内容与缓存失效",
                  ["notificationId=ReleaseMessage.Id（DB 自增）",
                   "releaseKey=Release 版本；messages=watchKey→Id"])
    y = section(b, y, "① 三套 ID 的分工", PURPLE)
    y = rows_card(b, y, [
        ("notificationId", "ReleaseMessage.Id 自增；客户端按大小判断落后"),
        ("releaseKey", "Release 快照版本；/configs 304 判等，可 + 拼多段"),
        ("messages", "watchKey→消息 Id；客户端带回，用于服务端缓存失效"),
    ], color=PURPLE)
    y = section(b, y, "② 失败与边界决策", AMBER)
    y = rows_card(b, y, [
        ("扫描 Id 空洞", "记 missing，最多追 10 轮；事务回滚/未提交造成"),
        ("启动不回放", "scanner maxId=当前最大；历史由 RMSC 全量加载"),
        ("等待者 >100", "转单线程异步批 100、间隔 100ms（防惊群）"),
        ("60s 无变化", "DeferredResult 超时返回 304，并注销 watchKey"),
        ("客户端超时", "读超时 90s；失败退避 1→120s 并重新选节点"),
        ("304 换节点", "50% 概率清空当前地址，下一轮重新负载均衡"),
        ("通知后 304", "/configs 未变保留旧值；长轮询继续下一轮"),
        ("缓存开启时", "消息失效+预热；messages 可强制失效重查"),
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in [("fig1-notification-flow", fig1), ("fig2-notify-end-to-end", fig2),
                     ("fig3-ids-and-boundaries", fig3)]:
        svg_path = Path(f"/tmp/apollo-a2-mobile-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
