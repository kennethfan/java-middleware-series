#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N5 内容配图（手机版）：Nacos Raft/CP 与持久实例/元数据。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-Raft与CP-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · Nacos Raft/CP 与快照", "入口分流 · 提交 · 快照 · 恢复",
                  ["ephemeral → Distro AP（N4）；persistent + 元数据 → JRaft CP",
                   "config 默认 DB+notify/dump（N6）；三组 Raft 各自选主/快照"])
    y = section(b, y, "① CP/AP 按数据类型分流", NACOS)
    y = step(b, y, "InstanceRequestHandler", "ephemeral → Distro AP（N4）", NACOS)
    y = step(b, y, "PersistentInstanceRequestHandler", "Service(..., false) → CP", NACOS)
    y = step(b, y, "NamingMetadataOperateService", "service / instance metadata → CP", NACOS)
    y = step(b, y, "ConfigOperationService", "DB + notify/dump（N6，非 Raft）", NACOS, arrow_next=False)

    y = section(b, y, "② CP 基础层与多 Raft group", NACOS)
    y = step(b, y, "ProtocolManager.getCpProtocol", "延迟初始化；成员 = ip:(port-1000)；默认 7848", NACOS)
    y = step(b, y, "JRaftProtocol", "init→JRaftServer；addRequestProcessors→建组", NACOS)
    y = step(b, y, "JRaftServer.createMultiRaftGroup", "每组 RaftGroupService/日志/状态机/快照", NACOS)
    y = step(b, y, "NacosStateMachine", "apply→processor.onApply；snapshot→operation", NACOS, arrow_next=False)

    y = section(b, y, "③ 持久实例写路径：提交 → apply → 事件", TEAL)
    y = step(b, y, "PersistentInstanceRequestHandler", "clientId=getClientId(addr,false)→register", TEAL)
    y = step(b, y, "PersistentClientOperationServiceImpl", "WriteRequest(ADD/CHANGE/DELETE)→protocol.write", TEAL)
    y = step(b, y, "JRaftProtocol.write", "writeAsync→raftServer.commit；等 10s", TEAL)
    y = step(b, y, "JRaftServer.commit", "leader apply；follower invokeToLeader（5s RPC）", TEAL)
    y = step(b, y, "NacosStateMachine.onApply", "WriteRequest→onApply；异常 setErrorAndRollback", TEAL)
    y = step(b, y, "onInstanceRegister/Deregister", "PersistentIpPortClient + 事件（N2 推送）", TEAL, arrow_next=False)

    y = section(b, y, "④ 三组 Raft 与快照恢复", PURPLE)
    y = step(b, y, "naming_persistent_service_v2", "persistent_instance.zip + CRC64", PURPLE)
    y = step(b, y, "naming_service_metadata", "service_metadata.zip + CRC64", PURPLE)
    y = step(b, y, "naming_instance_metadata", "instance_metadata.zip + CRC64", PURPLE)
    y = step(b, y, "快照周期 30min", "onSnapshotSave/Load；日志回放 + 事件重建", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", NACOS)
    y = card(b, y, [
        "raft 端口 = HTTP 端口 - 1000（默认 7848）",
        "选举超时 5000ms / RPC 超时 5000ms",
        "write 等 10s / getData 等 5s",
        "快照 1800s；apply batch=32；sync=true",
        "persist isResponsibleClient 恒 true",
        "verifyClient / syncClientConnected 不支持 Distro",
        "persistent：无心跳过期；健康状态走 CP",
        "onRequest 不支持 → 本地已 apply 读",
        "配置默认 DB+notify/dump，非 JRaft",
        "下一篇 N6：配置管理与动态监听",
    ], color=NACOS)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · CP 写路径端到端",
                  "持久实例请求 → Raft 提交 → apply → 事件",
                  ["入口按 Service.ephemeral=false 分流到 CP",
                   "leader 直接 apply；follower 转发 leader"])
    y = section(b, y, "① 入口与写请求", NACOS)
    y = step(b, y, "PersistentInstanceRequestHandler", "Service(ephemeral=false)；补 instanceId", NACOS)
    y = step(b, y, "clientId = ip:port", "IpPortBasedClient.getClientId(addr,false)", NACOS)
    y = step(b, y, "PersistentClientOperationServiceImpl", "register/update/deregister → WriteRequest", NACOS)
    y = step(b, y, "JRaftProtocol.write", "future.get(10s)；RPC 超时 5s", NACOS, arrow_next=False)

    y = section(b, y, "② 提交与 apply", TEAL)
    y = step(b, y, "JRaftServer.commit", "leader applyOperation；follower invokeToLeader", TEAL)
    y = step(b, y, "Raft 日志复制", "多数派持久化后提交", TEAL)
    y = step(b, y, "NacosStateMachine.onApply", "WriteRequest → processor.onApply", TEAL)
    y = step(b, y, "PersistentClientOperationServiceImpl", "ADD/CHANGE/DELETE 分支", TEAL)
    y = step(b, y, "onInstanceRegister/Deregister", "Client 变更 + 事件", TEAL, arrow_next=False)

    y = section(b, y, "③ 出口与边界", AMBER)
    y = step(b, y, "事件 → N2 推送", "ClientRegister/Deregister/InstanceMetadata", AMBER)
    y = step(b, y, "业务读", "本地已 apply 状态；非 ReadIndex", AMBER)
    y = step(b, y, "配置", "DB + notify/dump，不走 JRaft", AMBER, arrow_next=False)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 数据分流与 CP 写失败边界",
                  "按入口选协议，按提交结果决定成败",
                  ["ephemeral→Distro；persistent/元数据→JRaft",
                   "配置默认 DB+notify/dump；CP 无多数派失败"])
    y = section(b, y, "① 入口分流", NACOS)
    y = step(b, y, "Service.ephemeral?", "true → InstanceRequestHandler → Distro", NACOS)
    y = step(b, y, "persistent 实例", "PersistentInstanceRequestHandler → CP", NACOS)
    y = step(b, y, "服务/实例元数据", "NamingMetadataOperateService → CP", NACOS)
    y = step(b, y, "配置发布", "ConfigOperationService → DB + notify/dump", NACOS, arrow_next=False)

    y = section(b, y, "② CP 写失败分支", TEAL)
    y = step(b, y, "JRaftProtocol.write", "等 10s；RPC 5s", TEAL)
    y = step(b, y, "无 group / 无 leader", "IllegalArgumentException / NoLeaderException", TEAL)
    y = step(b, y, "无多数派/超时", "future 超时 → SERVER_ERROR", TEAL)
    y = step(b, y, "onApply 异常", "Response.success=false；setErrorAndRollback", TEAL)
    y = step(b, y, "快照校验失败", "Snapshot checksum failed；不继续 apply", TEAL, arrow_next=False)

    y = section(b, y, "③ 读与边界", AMBER)
    y = rows_card(b, y, [
        ("写成功后", "leader 已 apply；多数派日志已提交"),
        ("业务读", "本地 apply 状态；follower 可短暂滞后"),
        ("ReadIndex", "API 存在，但两类 processor 未实现"),
        ("持久实例", "不随连接断开删除；需显式注销"),
        ("健康状态", "CP CHANGE；client/service 不存在则忽略"),
        ("配置一致性", "非 JRaft；不要查 naming_* group"),
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-raft.png", FIG_DIR / "web" / "fig1-raft.jpg")

    svg_path = Path("/tmp/nacos-n5-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-cp-write-flow.png", FIG_DIR / "web" / "fig2-cp-write-flow.jpg")

    svg_path = Path("/tmp/nacos-n5-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-cp-boundary.png", FIG_DIR / "web" / "fig3-cp-boundary.jpg")
