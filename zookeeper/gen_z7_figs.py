#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z7 内容配图（手机版）：ZK 运维脑裂/容量/连接。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-ZK运维-脑裂容量连接数-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · ZK 运维", "运维：脑裂、容量与连接",
                  ["forceSync / sessionTimeout / fencing",
                   "maxClientCnxns=60/IP · maxCnxns=0 · outstanding=1000"])

    y = section(b, y, "① 脑裂三层", color=GREEN)
    y = card(b, y, ["服务端：多数派 + epoch → 不会双主提交",
                    "forceSync=yes（no 掉电丢已 ACK 写）",
                    "会话：默认 6s~60s（tickTime*2~*20）",
                    "GC 停顿 → 会话过期 → 旧主未感知",
                    "防护：监听 Expired + fencing token",
                    "localSessionsEnabled 默认 false"], color=BLUE)

    y = section(b, y, "② 容量：内存 + 磁盘", color=GREEN)
    y = card(b, y, ["znode 全在内存 DataTree；单 znode ≤1MB",
                    "jute.maxbuffer=0xfffff（无前缀 JVM -D）",
                    "snapCount=100000 / snapSize=4GB（一半+随机）",
                    "preAllocSize=64MB；commitLogCount=500",
                    "autopurge.purgeInterval=0 默认关",
                    "snapRetainCount=3；dataLogDir 独立快盘"], color=TEAL)

    y = section(b, y, "③ 连接与请求", color=GREEN)
    y = card(b, y, ["maxClientCnxns=60 / IP（NAT/LB 大坑）",
                    "maxCnxns=0 不限（zookeeper.maxCnxns）",
                    "NIO selector max(sqrt(cores/2),1) / worker 2*cores",
                    "sessionlessCnxnTimeout=10000ms",
                    "globalOutstandingLimit=1000；throttled_wait=0",
                    "largeRequestThreshold=-1 默认关；largeMax=100MB",
                    "multiRead.maxOps=1000 / 64MB（3.9.7）"], color=AMBER)

    y = section(b, y, "④ 观测与暴露面", color=GREEN)
    y = card(b, y, ["4lw 默认仅 srvr（+isro）；其余列白名单",
                    "AdminServer 默认 0.0.0.0:8080 /commands",
                    "→ admin.enableServer=false 或绑本地",
                    "jvm.pause.monitor 默认 false；info 1s / warn 10s",
                    "ACL 默认 OPEN_ACL_UNSAFE 要收紧",
                    "reconfigEnabled 默认 false"], color=PURPLE)

    y = section(b, y, "⑤ 故障链", color=GREEN)
    y = step(b, y, "请求洪峰 / 连接风暴", "inflight/inProcess > 1000 → 节流 → 重试", GREEN)
    y = step(b, y, "大请求 / multiRead / 快照", "堆尖刺 → 长 GC/OOM", GREEN)
    y = step(b, y, "GC 停顿 / 盘慢满", "会话过期 / 无法写 txn log → 选主", AMBER)
    y = step(b, y, "旧 leader 未感知", "双写外部系统 → fencing token 兜底", AMBER)
    y = step(b, y, "排查顺序", "srvr → 日志 → GC/df → heap", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 配置与速记", color=GREEN)
    y = card(b, y, ["zoo.cfg 未识别键 → zookeeper.<key> 系统属性",
                    "jute.maxbuffer 例外：只能 -D 且两端一致",
                    "奇数 participant 3/5/7；observer 不投票",
                    "initLimit/syncLimit 无默认必配",
                    "forceSync=yes（默认）不要关",
                    "下一篇：ZooKeeper 子系列索引页"], color=RED)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 连接、请求与磁盘的端到端", "一次请求，可能在哪一层被挡住",
                  ["输入：客户端连接 + 请求；输出：提交并落盘",
                   "每层都有默认上限与对应的失败信号"])

    y = section(b, y, "① 主链路", color=GREEN)
    y = step(b, y, "1. TCP 建连", "maxClientCnxns=60/IP；maxCnxns=0 不限", GREEN)
    y = step(b, y, "2. 会话协商", "timeout 夹到 [2t,20t]，默认 6s–60s", GREEN)
    y = step(b, y, "3. 请求进入", "globalOutstandingLimit=1000 触发节流", AMBER)
    y = step(b, y, "4. 大请求/读放大", "largeRequestThreshold=-1 关；multiRead 限额", AMBER)
    y = step(b, y, "5. 写事务落盘", "SyncRequestProcessor append+fsync", TEAL)
    y = step(b, y, "6. 快照/日志轮转", "snapCount/大小阈值 → roll + snapshot", TEAL)
    y = step(b, y, "7. 磁盘清理", "autopurge 默认关；至少留 3 份", PURPLE, arrow_next=False)

    y = section(b, y, "② 各层失败信号", color=GREEN)
    y = card(b, y, ["同 IP 第 61 条：Too many connections from",
                    "outstanding 超限：请求被 throttled",
                    "盘慢/满：无法写 txn log → 不可写",
                    "堆/GC 压力：长停顿 → 会话过期/选主",
                    "jute.maxbuffer 两端不一致：Len error"], color=RED)
    y = footer_box(b, y, ["默认值只是起点：按出口 IP、GC、磁盘与 SLA 实测调。"], color=TEAL)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 故障边界与决策", "出问题时，先分清是哪一层",
                  ["脑裂分两层：服务端多数派与应用层会话",
                   "容量/连接各有硬边界，先定位再调参"])

    y = section(b, y, "① 一致性边界", color=GREEN)
    y = rows_card(b, y, [
        ("分区少数派", "无 quorum，不能选主/提交写"),
        ("forceSync=no", "宕机可能丢已 ACK 写"),
        ("GC 停顿", "会话过期，旧 leader 可能双写"),
        ("应用层防线", "监听 Expired/Disconnected + fencing"),
    ], color=BLUE)

    y = section(b, y, "② 容量/连接边界", color=GREEN)
    y = rows_card(b, y, [
        ("znode 超限", ">1MB / jute.maxbuffer 不一致"),
        ("堆压力", "DataTree+连接+大请求 → GC/OOM"),
        ("磁盘", "快照/日志未清理 → 写失败"),
        ("连接", "60/IP；NAT 后全员共享配额"),
        ("暴露面", "4lw 白名单 + AdminServer 8080"),
    ], color=AMBER)
    y = footer_box(b, y, ["排查顺序：srvr → 日志 → GC/df → heap；先定位再调参。"], color=TEAL)
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-zk-ops.png", FIG_DIR / "web" / "fig1-zk-ops.jpg")

    svg_path2 = Path("/tmp/zk-z7-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-request-path.png",
           FIG_DIR / "web" / "fig2-request-path.jpg")

    svg_path3 = Path("/tmp/zk-z7-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-failure-boundary.png",
           FIG_DIR / "web" / "fig3-failure-boundary.jpg")
