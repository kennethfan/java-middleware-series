#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N1 内容配图（手机版）：Nacos 三层模型、字段环游与判定边界。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 实例字段环游",
                  "API Instance → 服务端模型 → API 与快照",
                  ["写：身份、发布面、管理面拆开存",
                   "读：InstanceUtil 拼回 API，再落 ServiceInfo"])
    y = section(b, y, "① 写入拆分：一次注册落到四类对象", NACOS)
    y = step(b, y, "API Instance", "ip:port + 状态 + 配置 + metadata", NACOS)
    y = step(b, y, "Service", "ns+group+name 定身份；ephemeral", NACOS)
    y = step(b, y, "InstancePublishInfo", "ip/port/healthy/cluster/extendDatum", NACOS)
    y = step(b, y, "InstanceMetadata", "weight/enabled/extendData（管理面）", NACOS)
    y = step(b, y, "ServiceMetadata", "阈值/selector/clusters 健康配置", NACOS, arrow_next=False)

    y = section(b, y, "② 读取回拼：先基础视图，再覆盖管理面", TEAL)
    y = step(b, y, "parseToApiInstance", "ip/port/serviceName/cluster + healthy", TEAL)
    y = step(b, y, "extendDatum 分支", "拆 instanceId/enabled/weight，余进 metadata", TEAL)
    y = step(b, y, "updateInstanceMetadata", "用管理面覆盖 enabled/weight/extendData", TEAL)
    y = step(b, y, "ServiceInfo 快照", "hosts + checksum + cacheMillis（无 ns）", TEAL, arrow_next=False)

    y = section(b, y, "③ 读写的边界", AMBER)
    y = card(b, y, [
        "Service 身份只看 ns + group + name",
        "InstancePublishInfo 相等不看 cluster",
        "metadataId 才把 ip/port/cluster 拼在一起",
        "API weight/enabled 有两个来源：发布面与管理面",
        "ephemeral 来自 Service，不是实例健康状态",
    ], color=AMBER)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 健康、启用、权重与兜底判定",
                  "三个开关互不替代，validate 只看健康与权重",
                  ["healthy：心跳/探活；enabled：人工摘流",
                   "weight>0：参与路由；ephemeral：生命周期"])
    y = section(b, y, "① 四个状态各管一件事", NACOS)
    y = rows_card(b, y, [
        ("healthy=false", "心跳/探活失败；正常路由不选，validate 不认"),
        ("enabled=false", "人工摘流；路由过滤，但 validate 仍可能为真"),
        ("weight<=0", "负载均衡跳过；validate 视为无效实例"),
        ("ephemeral=false", "持久实例；不靠会话心跳，需显式删除"),
    ], color=NACOS)

    y = section(b, y, "② validate 的判定顺序", TEAL)
    y = step(b, y, "allIPs == true?", "是 → 直接 true，不检查 hosts", TEAL)
    y = step(b, y, "hosts 为空?", "是 → false，没有任何可判定节点", TEAL)
    y = step(b, y, "存在 healthy && weight>0?", "是 → true；否则 false；不看 enabled", TEAL)
    y = step(b, y, "结果的含义", "只表示快照有可用节点，不替代路由过滤", TEAL, arrow_next=False)

    y = section(b, y, "③ 缓存与身份边界", AMBER)
    y = card(b, y, [
        "cacheMillis=1000；lastRefTime 超时即过期",
        "key = group@@name@@clusters，无 namespace",
        "ServiceInfo 没有 namespace 字段",
        "跨集群别只按 ip:port 去重：metadataId 带 cluster",
        "空 service/group 直接抛异常，不靠默认值兜底",
        "preserved.* 是内部语义键，业务 metadata 避开",
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-nacos-model.png", FIG_DIR / "web" / "fig1-nacos-model.jpg")

    svg_path = Path("/tmp/nacos-n1-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-field-roundtrip.png", FIG_DIR / "web" / "fig2-field-roundtrip.jpg")

    svg_path = Path("/tmp/nacos-n1-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-validate-boundary.png", FIG_DIR / "web" / "fig3-validate-boundary.jpg")
