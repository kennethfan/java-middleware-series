#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z7 内容配图（手机版）：ZK 运维脑裂/容量/连接。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-zk-ops.png", FIG_DIR / "web" / "fig1-zk-ops.jpg")
