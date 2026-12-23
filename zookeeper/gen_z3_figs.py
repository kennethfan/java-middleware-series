#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z3 内容配图（手机版）：Watcher 机制与惊群。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-Watcher机制与惊群-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · Watcher 机制", "一次触发，如何通知到 N 个客户端",
                  ["服务端 WatchManager + 客户端 EventThread", "标准 watch 一次性；重连 SetWatches 补发"])

    y = section(b, y, "① 注册与触发面", color=GREEN)
    y = card(b, y, ["getData / exists → dataWatches",
                    "getChildren → childWatches",
                    "create：NodeCreated + 父 NodeChildrenChanged",
                    "setData：NodeDataChanged",
                    "delete：NodeDeleted + 父 NodeChildrenChanged"], color=BLUE)

    y = section(b, y, "② 服务端 WatchManager", color=GREEN)
    y = card(b, y, ["watchTable：path → Set<Watcher>",
                    "watch2Paths：Watcher → path → WatchStats",
                    "STANDARD / PERSISTENT / PERSISTENT_RECURSIVE",
                    "triggerWatch：自身先 removeMode(STANDARD)",
                    "父路径只匹配 PERSISTENT_RECURSIVE",
                    "方法 synchronized；锁内收集、锁外通知"], color=TEAL)

    y = section(b, y, "③ 一次通知的旅程", color=GREEN)
    y = step(b, y, "getData / getChildren(..., watcher)", "DataTree 注册 ServerCnxn", GREEN)
    y = step(b, y, "事务应用 triggerWatch", "DataTree.create / delete / setData", GREEN)
    y = step(b, y, "NIOServerCnxn.process(event, acl)", "checkACL(READ) → ReplyHeader(-1, zxid) + WatcherEvent", AMBER)
    y = step(b, y, "ClientCnxn.readResponse", "识别 NOTIFICATION_XID = -1", AMBER)
    y = step(b, y, "EventThread.queueEvent", "单线程队列；回调串行", TEAL)
    y = step(b, y, "ZKWatchManager.materialize", "移除一次性 watcher；持久保留", TEAL)
    y = step(b, y, "Watcher.process(event)", "业务回调：重读最新值 + 重新注册", PURPLE, arrow_next=False)

    y = section(b, y, "④ 一次性与持久", color=GREEN)
    y = card(b, y, ["默认 STANDARD：触发即从服务端移除",
                    "回调里 getData(..., watcher) 重新注册",
                    "PERSISTENT：addWatch，不自动移除",
                    "PERSISTENT_RECURSIVE：覆盖子树，逐段检查",
                    "removeWatches 显式移除（checkWatches）"], color=AMBER)

    y = section(b, y, "⑤ 断线重连", color=GREEN)
    y = card(b, y, ["Disconnected：保留 watch 表（默认）",
                    "同 session 重连 → SetWatches(lastZxid)",
                    "128KB/批；持久用 SetWatches2",
                    "DataTree.setWatches 比较 mzxid / pzxid",
                    "补最终态事件或重挂；只补一个",
                    "Expired：会话级 watcher 已清 → 新建会话"], color=TEAL)

    y = section(b, y, "⑥ 惊群与防护", color=GREEN)
    y = card(b, y, ["热点父节点 × N 个 watch → N 条通知",
                    "+ N 次重读 + N 次重注册",
                    "治：缩小 watch 路径 / 锁看前驱节点",
                    "回调只入业务线程池，EventThread 别堵",
                    "去抖合并 / 持久 watch（注意递归成本）",
                    "observer 分摊连接与通知"], color=RED)

    y = section(b, y, "⑦ 陷阱与速答", color=GREEN)
    y = card(b, y, ["事件只是信号：重读最新值",
                    "多变更合并；读副本可能旧（Z1）",
                    "3.9.7 发送前 READ ACL 失败 → 静默丢",
                    "wchs/wchc/wchp 需 4lw 白名单",
                    "WatchedEvent.zxid 判断对应事务",
                    "下一篇 Z4：Zab 广播 / 恢复"], color=PURPLE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-watch-flow.png", FIG_DIR / "web" / "fig1-watch-flow.jpg")
