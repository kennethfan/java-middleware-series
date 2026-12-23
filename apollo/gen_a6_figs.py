#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A6 内容配图（手机版）：Apollo 高可用与双机房部署。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-高可用与多机房部署-figs"
APOLLO = "#c2410c"


def fig1():
    b, y = header("图 1 · Apollo 高可用与双机房部署", "三层进程 · 服务发现 · 会话共享 · 双机房",
                  ["Config 8080=Meta+Eureka+Config；Admin 8090；Portal 8070",
                   "每环境独立 ConfigDB；PortalDB 共享；客户端不连 Admin"])
    y = section(b, y, "① 三层进程与依赖", APOLLO)
    y = step(b, y, "客户端", "→ Meta/Config；不访问 Admin；连接≈长轮询 appId", APOLLO)
    y = step(b, y, "Config Service", "8080：Config+Meta+内嵌 Eureka；读 ConfigDB", APOLLO)
    y = step(b, y, "Admin Service", "8090：Portal 写入口；读写 ConfigDB；注册 Eureka", APOLLO)
    y = step(b, y, "Portal", "8070：UI+OpenAPI；读 PortalDB；调 Admin；JDBC Session", APOLLO)
    y = step(b, y, "DB", "每环境独立 ConfigDB；PortalDB 共享；无自动跨库同步", APOLLO, arrow_next=False)

    y = section(b, y, "② 注册、发现与 Meta", TEAL)
    y = step(b, y, "Eureka", "Config 默认内嵌；ApplicationReady 翻转自注册", TEAL)
    y = step(b, y, "eureka.service.url", "ConfigDB ServerConfig；每环境列全量 /eureka/", TEAL)
    y = step(b, y, "Meta", "/services/config|admin；默认 Eureka 查实例；忽略机房", TEAL)
    y = step(b, y, "Portal Meta", "DB JSON > env _meta > props；多地址随机 ping 60s", TEAL)
    y = step(b, y, "Admin 地址", "5min 正常/10s 失败；随机顺序；GET 超时可重试", TEAL)
    y = step(b, y, "外部发现", "nacos/consul/zookeeper/k8s/database/custom profile", TEAL, arrow_next=False)

    y = section(b, y, "③ 客户端、长轮询与推送", AMBER)
    y = step(b, y, "ConfigServiceLocator", "5min 刷新；QPS1；超时 1s；重试 2 次", AMBER)
    y = step(b, y, "随机 LB", "RandomConfigServiceLoadBalancerClient", AMBER)
    y = step(b, y, "LongPoll", "90s 读超时；服务端 60s(≤90s)；304 50% 换实例", AMBER)
    y = step(b, y, "故障重试", "清空实例+退避；A3 本地缓存兜底", AMBER)
    y = step(b, y, "发布链路", "Portal→Admin→ConfigDB；各 Config 每 1s 扫消息", AMBER)
    y = step(b, y, "Portal 写重试", "仅连接失败重试；读超时不重试防重复发布", AMBER, arrow_next=False)

    y = section(b, y, "④ 双机房与安全边界", PURPLE)
    y = step(b, y, "同城双机房", "两机房各 Portal/Config/Admin；共享 ConfigDB/PortalDB", PURPLE)
    y = step(b, y, "外部 DB HA", "MGR/PXC/半同步；DB 复制/选主不在 Apollo 内", PURPLE)
    y = step(b, y, "异地隔离", "独立环境/独立 DB + 外部发布/同步；无内建多活", PURPLE)
    y = step(b, y, "Admin 访问控制", "默认关；tokens 空放行；Portal JSON token", PURPLE)
    y = step(b, y, "Eureka/健康", "自保护 false；/health 查 App；默认无认证", PURPLE)
    y = step(b, y, "默认种子", "superAdmin=apollo；salt=someSalt；envs=dev", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与生产边界", APOLLO)
    y = card(b, y, [
        "端口 8080/8090/8070；Graceful 10s；Config 缓存默认 false",
        "Eureka 自保护 false；eureka.service.url 默认 localhost",
        "Portal 默认 JDBC Session（SPRING_SESSION 表）",
        "可切 Redis；Session=none 才需 LB sticky",
        "long.polling.timeout=60s（上限 90s）；客户端 90s",
        "Admin 访问控制默认 false；开启空 token 仍放行",
        "同城双机房=共享同一份 ConfigDB/PortalDB",
        "异地独立 DB 无内建同步；用独立环境/外部流程",
        "Portal 包默认开启审计；superAdmin/salt 立即改",
        "下一篇 A7：Apollo vs Nacos 配置分发哲学",
    ], color=APOLLO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/apollo-a6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ha-multi-dc.png", FIG_DIR / "web" / "fig1-ha-multi-dc.jpg")
