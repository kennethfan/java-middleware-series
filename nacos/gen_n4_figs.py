#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N4 内容配图（手机版）：Nacos Distro 协议最终一致链路。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-Distro最终一致-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · Distro 最终一致全链路", "推送 · 校验 · 快照 · 重试",
                  ["范围：负责节点的 ephemeral Client 发布实例 + revision",
                   "不含 subscribers / persistent；AP 无 quorum，最终一致"])
    y = section(b, y, "① 负责节点与数据范围", NACOS)
    y = step(b, y, "ClientManagerDelegate", "ConnectionBased / EphemeralIpPort / Persistent 分流", NACOS)
    y = step(b, y, "DistroClientDataProcessor", "仅 ephemeral + isResponsibleClient 才同步", NACOS)
    y = step(b, y, "ConnectionBasedClient", "isResponsibleClient = isNative（直连节点负责）", NACOS)
    y = step(b, y, "EphemeralIpPortClientManager", "responsibility = DistroMapper.responsible", NACOS, arrow_next=False)

    y = section(b, y, "② 变更推送：延迟合并 → 内部 RPC → 落地", NACOS)
    y = step(b, y, "ClientChangedEvent", "add/removeServiceInstance；Disconnect→DELETE", NACOS)
    y = step(b, y, "DistroProtocol.sync", "syncToAllServer；delay=1000ms 入延迟队列", NACOS)
    y = step(b, y, "DistroDelayTask", "同 key 合并；保留最新动作", NACOS)
    y = step(b, y, "DistroDelayTaskProcessor", "DELETE→SyncDelete；ADD/CHANGE→SyncChange", NACOS)
    y = step(b, y, "DistroSyncChangeTask", "执行时 getDistroData 取最新；异步发送", NACOS)
    y = step(b, y, "DistroClientTransportAgent", "ClusterRpcClientProxy；超时 3000ms", NACOS)
    y = step(b, y, "DistroDataRequestHandler", "VERIFY/SNAPSHOT/ADD/CHANGE/DELETE/QUERY", NACOS)
    y = step(b, y, "processData → upgradeClient", "syncClientConnected；索引事件（N2）", NACOS, arrow_next=False)

    y = section(b, y, "③ 失败重试与 Verify 对账", TEAL)
    y = step(b, y, "AbstractDistroExecuteTask", "失败/onFailed → handleFailedTask", TEAL)
    y = step(b, y, "DistroClientTaskFailedHandler", "retry delay=3000ms → 重新入延迟队列", TEAL)
    y = step(b, y, "DistroVerifyTimedTask", "每 5000ms；发 clientId + revision", TEAL)
    y = step(b, y, "对端 verifyClient", "连接副本续 lastRenewTime；IpPort 调度心跳", TEAL)
    y = step(b, y, "verify 返回 FAIL", "ClientVerifyFailedEvent → 源端 ADD（delay=0）", TEAL)
    y = step(b, y, "verify 超时/异常", "不发布修复事件；下一轮 5s 再校验", TEAL, arrow_next=False)

    y = section(b, y, "④ 启动快照与边界", PURPLE)
    y = step(b, y, "DistroLoadDataTask", "等 peer/storage；逐个远端拉 snapshot", PURPLE)
    y = step(b, y, "getDatumSnapshot", "ephemeral 且非 ConnectionBasedClient", PURPLE)
    y = step(b, y, "processSnapshot", "逐个 ClientSyncData → upgradeClient", PURPLE)
    y = step(b, y, "finishInitial=true", "verify 开始参与；失败每 30000ms 重试", PURPLE)
    y = step(b, y, "不复制", "subscribers / persistent（N5 Raft）", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", NACOS)
    y = card(b, y, [
        "syncDelay=1000ms / timeout=3000ms",
        "syncRetry=3000ms / verifyInterval=5000ms",
        "verifyTimeout=3000ms + load retry=30000ms",
        "loadTimeout=30000ms；延迟引擎扫描 100ms",
        "ClientExpiredTime=3min；IpPort 30s/10s 规则",
        "getVerifyData 包含 native ConnectionBased",
        "ConnectionBasedClient 不进启动快照",
        "ClientSyncData 不含 subscribers",
        "下一篇 N5：Raft 与 CP 一致性",
    ], color=NACOS)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次实例变更的复制链路",
                  "事件 → 合并 → RPC → 落地 → 推送",
                  ["负责节点 ephemeral 变更才进入 Distro",
                   "执行时取最新数据；失败重试 3s"])
    y = section(b, y, "① 触发与排队", NACOS)
    y = step(b, y, "ClientChanged", "负责节点 ephemeral client 增删实例", NACOS)
    y = step(b, y, "DistroClientDataProcessor", "isInvalidClient：责任 + ephemeral", NACOS)
    y = step(b, y, "DistroProtocol.sync", "每个远端成员：DistroKey + target", NACOS)
    y = step(b, y, "DistroDelayTask", "同 key 合并；默认延迟 1000ms", NACOS)
    y = step(b, y, "DelayEngine", "每 100ms 扫描到期任务", NACOS, arrow_next=False)

    y = section(b, y, "② 执行与落地", TEAL)
    y = step(b, y, "DistroSyncChangeTask", "执行时 getDistroData 取最新", TEAL)
    y = step(b, y, "DistroClientTransportAgent", "RPC 异步发送；3s 超时", TEAL)
    y = step(b, y, "DistroDataRequestHandler", "按 ADD/CHANGE/DELETE 分发", TEAL)
    y = step(b, y, "processData", "反序列化 ClientSyncData", TEAL)
    y = step(b, y, "upgradeClient", "对比实例、删旧 service、setRevision", TEAL)
    y = step(b, y, "事件 → N2 推送", "ClientRegister/Deregister → 订阅者", TEAL, arrow_next=False)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 副本一致性的状态与失败分支",
                  "Push、Verify、Load 各管一段",
                  ["正常：延迟 1s + 异步 RPC；失败 3s 重试",
                   "对账：5s verify；缺失/不匹配 0 延迟补发"])
    y = section(b, y, "① 状态推进", NACOS)
    y = step(b, y, "S0 本地写入", "Client.addServiceInstance → ClientChanged", NACOS)
    y = step(b, y, "S1 延迟队列", "按 (key,target) 合并；默认 1s", NACOS)
    y = step(b, y, "S2 异步发送", "成员健康才发；超时 3s", NACOS)
    y = step(b, y, "S3 远端应用", "processData → upgradeClient", NACOS)
    y = step(b, y, "S4 revision 一致", "verify 成功续期；副本可用", NACOS, arrow_next=False)

    y = section(b, y, "② 失败分支", TEAL)
    y = rows_card(b, y, [
        ("S2 失败/超时", "onFailed → 3s 重试，重新入延迟队列"),
        ("S3 缺失/不匹配", "verify 返回 FAIL → ClientVerifyFailedEvent"),
        ("修复补发", "syncToTarget ADD，delay=0"),
        ("verify 异常", "不发布事件，等下一轮 5s"),
        ("启动加载", "snapshot 失败 30s 重试；成功 finishInitial"),
        ("快照范围", "跳过 ConnectionBased 与 persistent"),
    ], color=TEAL)

    y = section(b, y, "③ 边界", AMBER)
    y = card(b, y, [
        "数据范围：仅负责节点 ephemeral 发布数据",
        "不带 subscribers：订阅留在连接本地",
        "sync 不检查 isInitialized；verify 会跳过",
        "DistroFilter 仅旧 HTTP 路由，不走内部复制",
        "AP 无 quorum：分区可短暂双写",
        "目标非 UP/RPC 不可用：直接 onFailed",
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-distro.png", FIG_DIR / "web" / "fig1-distro.jpg")

    svg_path = Path("/tmp/nacos-n4-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-distro-flow.png", FIG_DIR / "web" / "fig2-distro-flow.jpg")

    svg_path = Path("/tmp/nacos-n4-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-distro-failure.png", FIG_DIR / "web" / "fig3-distro-failure.jpg")
