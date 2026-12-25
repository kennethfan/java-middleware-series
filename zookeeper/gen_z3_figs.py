#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z3 内容配图（手机版）：Watcher 机制与惊群。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次通知的端到端旅程", "一次变更，怎样到达消费者",
                  ["输入：读请求带 watcher，写事务提交",
                   "输出：回调触发；标准 watch 需重新注册"])

    y = section(b, y, "① 主链路", color=GREEN)
    y = step(b, y, "1. 注册", "getData/getChildren 带 watcher", GREEN)
    y = step(b, y, "2. 写事务提交", "create/setData/delete 应用", GREEN)
    y = step(b, y, "3. triggerWatch", "按路径找 watcher，标准模式移除", AMBER)
    y = step(b, y, "4. ACL 校验", "READ 未通过则静默丢弃", AMBER)
    y = step(b, y, "5. 通知包", "ReplyHeader(-1, zxid) + WatcherEvent", TEAL)
    y = step(b, y, "6. 客户端入队", "readResponse → EventThread 单线程", TEAL)
    y = step(b, y, "7. 回调", "materialize 后 process；重读并重注册", PURPLE, arrow_next=False)

    y = section(b, y, "② 边界与分支", color=GREEN)
    y = card(b, y, ["事件只给信号，不带数据；回调必须重读",
                    "多次变更可能合并成一次通知",
                    "STANDARD 只触发一次，持久 watch 才连续",
                    "Expired 后本地/服务端 watch 都失效",
                    "断连重连按 lastZxid 补最终态"], color=RED)
    y = footer_box(b, y, ["事件先于新数据到达：客户端先看到通知，再读到新状态。"], color=TEAL)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 模式与重连判定", "保留还是移除，重挂还是补发",
                  ["STANDARD 触发即删；持久 watch 留在两张表",
                   "重连用 lastZxid 比较节点状态，只补最终态"])

    y = section(b, y, "① 触发后的去向", color=GREEN)
    y = rows_card(b, y, [
        ("STANDARD", "从 data/child 表移除"),
        ("PERSISTENT", "保留；数据/子事件持续触发"),
        ("PERSISTENT_RECURSIVE", "保留；父路径逐级匹配"),
        ("Disconnected", "默认保留本地表，等重连"),
        ("Expired", "会话级 watcher 全部失效"),
    ], color=BLUE)

    y = section(b, y, "② 重连 setWatches 判定", color=GREEN)
    y = rows_card(b, y, [
        ("data：节点不存在", "补 NodeDeleted"),
        ("data：mzxid > lastZxid", "补 NodeDataChanged"),
        ("data：否则", "重新 addWatch"),
        ("exist：节点存在", "补 NodeCreated"),
        ("child：pzxid > lastZxid", "补 NodeChildrenChanged"),
        ("child：否则", "重新 addWatch"),
    ], color=TEAL)
    y = footer_box(b, y, ["只补一个最终态事件，不逐条重放；消费方收到后重读最新值。"], color=TEAL)
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-watch-flow.png", FIG_DIR / "web" / "fig1-watch-flow.jpg")

    svg_path2 = Path("/tmp/zk-z3-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-notify-path.png",
           FIG_DIR / "web" / "fig2-notify-path.jpg")

    svg_path3 = Path("/tmp/zk-z3-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-mode-reconnect.png",
           FIG_DIR / "web" / "fig3-mode-reconnect.jpg")
