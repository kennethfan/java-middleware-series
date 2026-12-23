#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R1 内容配图（手机版）：事件循环、SET 命令链路、单线程取舍。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, M, RED, SUB, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-单线程模型-figs"


def fig1():
    b, y = header("图 1 · 事件循环", "aeMain：一个 while 循环撑起全部请求",
                  ["命令执行单线程", "网络 I/O 与后台任务另有分工"])

    y = section(b, y, "① 主循环")
    y = card(b, y, ["aeMain()：while (!stop) aeProcessEvents(...)",
                    "src/ae.c"], color=AMBER)

    y = section(b, y, "② 一轮循环的四步")
    y = step(b, y, "beforesleep 回调", "刷写上一轮回复缓冲区；处理 rehash、过期 key", TEAL)
    y = step(b, y, "aeApiPoll()", "Linux 下 epoll_wait；就绪 fd 填进 fired[]", BLUE)
    y = step(b, y, "aftersleep 回调", "epoll 返回后的收尾钩子", TEAL)
    y = step(b, y, "遍历 fired[] 逐个处理", "可读 → readQueryFromClient；可写 → sendReplyToClient", AMBER, arrow_next=False)

    y = section(b, y, "③ 结论")
    y = card(b, y, ["一个请求全程在同一线程串行完成",
                    "无锁、无上下文切换、原子操作免费",
                    "代价：慢命令会阻塞所有人"], color=RED)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 命令链路", "一条 SET 命令的完整旅程",
                  ["从 socket 到键值写入，全程串行"])

    y = section(b, y, "① 从连接到回复")
    y = step(b, y, "connect()", "客户端发起 TCP 连接", TEAL)
    y = step(b, y, "acceptTcpHandler()", "accept 建连，注册读事件", TEAL)
    y = step(b, y, "readQueryFromClient()", "读取 socket 数据到 querybuf", TEAL)
    y = step(b, y, "processInputBuffer()", "解析 RESP → argv = [SET, name, redis]", TEAL)
    y = step(b, y, "processCommand()", "查命令表、参数校验、前置检查", TEAL)
    y = step(b, y, "setCommand()", "真正写入键值（src/t_string.c）", TEAL)
    y = step(b, y, "addReply()", "结果放入输出缓冲区，不直接 write", BLUE)
    y = step(b, y, "sendReplyToClient()", "下一轮 beforesleep 或可写事件时 write", BLUE, arrow_next=False)

    y = card(b, y, ["单线程串行执行，是 Redis 原子性与高性能的共同根基"], color=AMBER)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 取舍", "单线程的得与失",
                  ["理解了这个取舍", "就理解了 Redis 的大部分行为"])

    y = section(b, y, "① 得")
    y = rows_card(b, y, [
        ("无锁化", "所有命令串行执行，dict / ziplist 里几乎看不到锁"),
        ("原子操作免费", "INCR / SETNX / Lua 天然原子，分布式锁的根基"),
        ("代码简单可预测", "无死锁、无内存可见性问题，性能不随并发劣化"),
    ], color=TEAL)

    y = section(b, y, "② 失")
    y = rows_card(b, y, [
        ("慢命令阻塞全局", "KEYS / 大 key 删除期间，所有客户端排队"),
        ("命令执行只用 1 核", "多核机器靠多实例 + Cluster 横向扩展"),
    ], color=RED)

    y = section(b, y, "③ Redis 6.0 的折中")
    y = card(b, y, ["多线程只做网络 I/O 读写，命令执行仍是单线程",
                    "缓解协议解析瓶颈，保住无锁与原子性",
                    "io-threads N（默认 1，建议 4 核以上再开）"], color=AMBER)

    return svg(y + 16, b)


if __name__ == "__main__":
    out = [("fig1-eventloop", fig1), ("fig2-set-command", fig2), ("fig3-tradeoff", fig3)]
    for name, fn in out:
        svg_path = Path("/tmp") / f"redis-r1-{name}-mobile.svg"
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
