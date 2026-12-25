#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N3 内容配图（手机版）：Nacos 健康检查三条链、端到端与状态迁移。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 健康检查端到端", "信号输入 → 判定 → 状态 → 事件 → 快照",
                  ["gRPC 连接、HTTP 心跳、persistent 主动探测",
                   "最终都经事件/索引进入 N2 推送，不直接改 enabled"])
    y = section(b, y, "① 输入与判定", NACOS)
    y = step(b, y, "输入信号", "gRPC 连接 / HTTP beat / 主动探测", NACOS)
    y = step(b, y, "选择链路", "ConnectionBased / IpPortBased / Persistent", NACOS)
    y = step(b, y, "观察窗口", "3min 副本 / 15s→30s / checkTimes=3", NACOS)
    y = step(b, y, "状态写入", "release / healthy 翻转 / 删除 / CP update", NACOS, arrow_next=False)

    y = section(b, y, "② 事件到响应", TEAL)
    y = step(b, y, "发布事件", "ClientRelease / ServiceChanged / Deregister", TEAL)
    y = step(b, y, "索引与推送", "N2 订阅索引 → PushDelayTask", TEAL)
    y = step(b, y, "选择实例", "ServiceUtil.selectInstances...", TEAL)
    y = step(b, y, "保护阈值", "健康比 ≤ threshold → 副本置 healthy", TEAL)
    y = step(b, y, "客户端快照", "ServiceInfo 更新 → 监听器", TEAL, arrow_next=False)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 健康状态迁移与边界",
                  "HEALTHY → UNHEALTHY → REMOVED",
                  ["超时只改健康，30s 才删除；断连可立即释放",
                   "保护阈值只改本次响应副本，不改存储"])
    y = section(b, y, "① 主干状态", NACOS)
    y = step(b, y, "HEALTHY", "心跳/探测正常；可被路由", NACOS)
    y = step(b, y, "UNHEALTHY", "超时或连续失败；实例仍在，可恢复", NACOS)
    y = step(b, y, "REMOVED", "过期删除或连接释放；需重新注册", NACOS, arrow_next=False)

    y = section(b, y, "② 迁移触发与分支", TEAL)
    y = rows_card(b, y, [
        ("15s 无 beat", "HEALTHY → UNHEALTHY；发 ServiceChanged"),
        ("beat 到达", "UNHEALTHY → HEALTHY；刷新 lastHeartBeatTime"),
        ("30s 无 beat", "UNHEALTHY → REMOVED；expireInstance=true 才删"),
        ("native 连接断开", "任意状态 → REMOVED；立即 release，不等 3min"),
        ("非 native 3min 未 verify", "REMOVED；负责节点失联的副本兜底"),
        ("persistent 连败 3 次", "HEALTHY → UNHEALTHY；CP updateInstance"),
        ("persistent 连成 3 次", "UNHEALTHY → HEALTHY；CP updateInstance"),
        ("healthy/total ≤ 阈值", "本次响应副本置 healthy；存储状态不变"),
    ], color=TEAL)

    y = section(b, y, "③ 状态与边界", AMBER)
    y = card(b, y, [
        "healthy 独立于 enabled/weight",
        "超时优先级：Metadata → extendDatum → 常量",
        "checkTimes=3 是探测计数，不是心跳次数",
        "expireInstance=false：只标不删",
        "保护只影响本次分发：reachProtectionThreshold",
        "持久健康写 CP；ephemeral 走连接/心跳",
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-health-check.png", FIG_DIR / "web" / "fig1-health-check.jpg")

    svg_path = Path("/tmp/nacos-n3-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-health-flow.png", FIG_DIR / "web" / "fig2-health-flow.jpg")

    svg_path = Path("/tmp/nacos-n3-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-health-state.png", FIG_DIR / "web" / "fig3-health-state.jpg")
