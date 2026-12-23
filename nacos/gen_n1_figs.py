#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N1 内容配图（手机版）：Nacos 三层模型的两套视角。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-三层模型-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · Nacos 领域模型", "Service → Cluster → Instance",
                  ["Namespace + Group 寻址；Cluster 是实例分区与健康检查单元",
                   "客户端 ServiceInfo 快照 vs 服务端 PublishInfo + Metadata"])
    y = section(b, y, "① 五层标识：从 Namespace 到 Instance", NACOS)
    y = step(b, y, "Namespace", "默认 public；客户端由 NamingService/上下文携带", NACOS)
    y = step(b, y, "Group", "默认 DEFAULT_GROUP；组合名 group@@service", NACOS)
    y = step(b, y, "Service", "key=namespace+group+name；equals 忽略 ephemeral", NACOS)
    y = step(b, y, "Cluster", "默认 DEFAULT；ServiceMetadata.clusters 存配置", NACOS)
    y = step(b, y, "Instance", "ip:port；healthy/enabled/weight/ephemeral", NACOS, arrow_next=False)

    y = section(b, y, "② 客户端：Service / Instance / ServiceInfo", NACOS)
    y = card(b, y, [
        "Service：name/groupName/appName/metadata",
        "Service.protectThreshold 默认 0.0",
        "Instance 默认：weight=1.0 / healthy=true",
        "Instance 默认：enabled=true / ephemeral=true",
        "Instance：clusterName / serviceName / metadata",
        "instanceId 可空；由服务端补生成",
        "ServiceInfo：hosts / clusters / checksum",
        "ServiceInfo.cacheMillis=1000；allIPs=false",
        "validate：allIPs 或 healthy && weight>0",
        "不看 enabled；不判断 ephemeral",
    ], color=TEAL)

    y = section(b, y, "③ 服务端：PublishInfo + 三层 Metadata", NACOS)
    y = step(b, y, "Service", "namespace/group/name；ephemeral/revision", NACOS)
    y = step(b, y, "InstancePublishInfo", "ip/port/healthy/cluster/extendDatum", NACOS)
    y = step(b, y, "InstanceMetadata", "weight=1.0/enabled=true/extendData（独立变更）", NACOS)
    y = step(b, y, "ServiceMetadata", "ephemeral / protectThreshold=0.0 / clusters", NACOS)
    y = step(b, y, "ClusterMetadata", "健康检查 port=80 / Tcp / useInstancePort=true", NACOS, arrow_next=False)

    y = section(b, y, "④ 映射与 ID：内部实体 → API Instance", NACOS)
    y = card(b, y, [
        "parseToApiInstance：PublishInfo → Instance",
        "extendDatum → instanceId/enabled/weight",
        "其余 extendDatum → metadata；ephemeral=Service",
        "updateInstanceMetadata：覆盖 weight/enabled",
        "instanceId 空 → InstanceIdGeneratorManager",
        "PreservedMetadataKeys：register.source + 心跳键",
    ], color=AMBER)

    y = section(b, y, "⑤ 默认值与模型边界", NACOS)
    y = card(b, y, [
        "namespace=public；group=DEFAULT_GROUP",
        "cluster=DEFAULT；SERVICE_INFO_SPLITER=@@",
        "心跳 interval 5s / timeout 15s / ip delete 30s",
        "HealthCheckInstancePublishInfo：v1.x 子类",
        "BatchInstancePublishInfo：一次发布多个实例",
        "ServiceInfo 无 namespace；Service.equals=ns+g+n",
        "InstancePublishInfo.equals 不含 cluster",
        "下一篇 N2：注册与发现全流程",
    ], color=NACOS)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-nacos-model.png", FIG_DIR / "web" / "fig1-nacos-model.jpg")
