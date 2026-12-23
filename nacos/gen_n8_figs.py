#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N8 内容配图（手机版）：Nacos 容量、延迟、迁移与回滚。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-容量延迟与迁移-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · Nacos 容量、延迟、迁移与回滚", "端口 · 三条容量链 · 监控 · 双注册切流",
                  ["端口 8848/9848/9849/7848；Distro / JRaft / Config 分别算容量",
                   "迁移：双注册双订阅 + 双发 + 灰度切流 + 保留源端回滚"])
    y = section(b, y, "① 端口、存储与线程", NACOS)
    y = step(b, y, "HTTP / 控制台 8848", "server.port 默认 8848；1.x HTTP/心跳", NACOS)
    y = step(b, y, "SDK gRPC 9848", "8848 + SDK_GRPC_PORT_OFFSET(1000)", NACOS)
    y = step(b, y, "集群 gRPC 9849", "8848 + CLUSTER_GRPC_PORT_OFFSET(1001)", NACOS)
    y = step(b, y, "JRaft 7848", "端口 - RAFT_OFFSET_PORT(1000)；快照 1800s", NACOS)
    y = step(b, y, "存储与线程", "集群默认外置 DB；embedded 需显式开启", NACOS, arrow_next=False)

    y = section(b, y, "② Distro / JRaft 容量与延迟", TEAL)
    y = step(b, y, "Distro verify", "负责 ephemeral × (N-1) / 5s；100ms 扫描", TEAL)
    y = step(b, y, "Distro 同步", "delay 1s；失败 3s 重试；失败响应 ADD 补发", TEAL)
    y = step(b, y, "JRaft 写", "多数派日志 fsync；write 等 10s；RPC 5s", TEAL)
    y = step(b, y, "JRaft 组", "3 naming 组（+embedded config）；多数派", TEAL)
    y = step(b, y, "线程池", "Raft 8/4/4；asyncNotify 100；longPolling 1", TEAL, arrow_next=False)

    y = section(b, y, "③ 配置容量、延迟与磁盘保护", AMBER)
    y = step(b, y, "DumpService", "启动/6h 全量；30s 增量/页 100", AMBER)
    y = step(b, y, "监听推送", "gRPC 回调 3s/重试 try×2s；监听回查", AMBER)
    y = step(b, y, "HTTP 长轮询", "单线程；timeout≥10s；503 延迟 1~3s", AMBER)
    y = step(b, y, "ConfigCacheService", "缓存盘满/配额 → FATAL 退出", AMBER)
    y = step(b, y, "传播路径", "DB → dump → 集群通知 → 对端 dump → 监听回查", AMBER, arrow_next=False)

    y = section(b, y, "④ 迁移与回滚：ZK / Eureka / Apollo", PURPLE)
    y = step(b, y, "ZK → Nacos", "临时→连接/心跳；Watch→订阅快照；锁/选主留 ZK", PURPLE)
    y = step(b, y, "Eureka → Nacos", "租约/自我保护/peer → 连接/心跳/保护阈值/Distro", PURPLE)
    y = step(b, y, "Apollo → 配置", "Release/灰度比例 → 直接发布/Beta-Tag（无百分比）", PURPLE)
    y = step(b, y, "双注册 / 双订阅", "保留源端；影子读；按服务灰度切流", PURPLE)
    y = step(b, y, "回滚与清理", "开关/权重回滚；停双写；观察稳定后清理", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", NACOS)
    y = card(b, y, [
        "端口 8848/9848/9849/7848；集群奇数 3/5",
        "auth 默认 false；集群默认外置 DB",
        "灰度仅 Beta/Tag；无内置百分比",
        "namespace 删除不级联",
        "缓存盘满 FATAL；副本过期 3min",
        "verify ≈ clients×(N-1)/5s",
        "长轮询单线程；Dump 30s/6h",
        "压测/演练通过后再切流",
        "Nacos N1–N8 完结 · 索引收尾",
    ], color=NACOS)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-capacity-migration.png", FIG_DIR / "web" / "fig1-capacity-migration.jpg")
