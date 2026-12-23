#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N3 内容配图（手机版）：Nacos 健康检查三条链与保护阈值。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-健康检查-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · 三条健康检查链", "先识别实例类型，再看超时、探测与保护",
                  ["gRPC 连接过期 · HTTP 心跳 15s/30s · persistent 主动探测",
                   "健康比例 ≤ protectThreshold → 本次快照兜底"])
    y = section(b, y, "① 2.x gRPC 临时实例：连接绑定", NACOS)
    y = step(b, y, "ConnectionBasedClient", "connectionId / isNative / lastRenewTime", NACOS)
    y = step(b, y, "Distro verifyClient", "revision 匹配→setLastRenewTime()（N4）", NACOS)
    y = step(b, y, "ExpiredClientCleaner", "每 5s；非 native 超 3min→清理", NACOS)
    y = step(b, y, "clientDisconnected", "release + ClientReleaseEvent + 索引清理", NACOS, arrow_next=False)

    y = section(b, y, "② HTTP/1.x 临时实例：心跳链", AMBER)
    y = step(b, y, "ClientBeatProcessorV2", "刷新 lastHeartBeatTime；恢复 healthy=true", AMBER)
    y = step(b, y, "ClientBeatCheckTaskV2", "每 5s；InstanceBeatCheckTask 拦截链", AMBER)
    y = step(b, y, "UnhealthyInstanceChecker", "15s（heart.beat.timeout）→ healthy=false", AMBER)
    y = step(b, y, "ExpiredInstanceChecker", "30s（ip.delete.timeout）→ 删实例/注销", AMBER, arrow_next=False)

    y = section(b, y, "③ 持久实例：主动探测 → CP 更新", TEAL)
    y = step(b, y, "HealthCheckTaskV2", "按 ServiceMetadata → ClusterMetadata", TEAL)
    y = step(b, y, "HealthCheckProcessorV2Delegate", "TCP / HTTP / MySQL / NONE processor", TEAL)
    y = step(b, y, "TcpHealthCheckProcessor", "connect 500ms；tryStartCheck 防重入", TEAL)
    y = step(b, y, "HealthCheckCommonV2", "checkTimes=3 → checkOk / checkFail", TEAL)
    y = step(b, y, "PersistentHealthStatusSynchronizer", "updateInstance → CP（N5）", TEAL, arrow_next=False)

    y = section(b, y, "④ 分发保护：ServiceUtil 阈值", PURPLE)
    y = step(b, y, "selectInstancesWithHealthy...", "select + selector；healthy/total ≤ threshold", PURPLE)
    y = step(b, y, "protectThreshold = 0.0F", "默认仅全不健康触发（负值按 0）", PURPLE)
    y = step(b, y, "deepCopy setHealthy(true)", "reachProtectionThreshold=true；不写存储", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", NACOS)
    y = card(b, y, [
        "心跳超时 = 15s / 删除 = 30s（HTTP）",
        "clientExpiredTime = 3min（连接副本）",
        "checkTimes = 3（持久探测，非心跳）",
        "ClusterMetadata：Tcp / port80 / 实例端口",
        "TCP connect timeout = 500ms",
        "expireInstance=true；healthCheckEnabled=true",
        "超时：InstanceMetadata→extendDatum→常量",
        "healthy / enabled / weight 相互独立",
        "下一篇 N4：Distro 与 verifyClient",
    ], color=NACOS)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-health-check.png", FIG_DIR / "web" / "fig1-health-check.jpg")
