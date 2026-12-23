#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N4 内容配图（手机版）：Nacos Distro 协议最终一致链路。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-distro.png", FIG_DIR / "web" / "fig1-distro.jpg")
