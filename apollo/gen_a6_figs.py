#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A6 内容配图（手机版）：Apollo 高可用与双机房部署。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 启动、发现与故障切换端到端流程",
                  "注册 → 发现 → 长轮询 → 故障切换",
                  ["Config 内嵌 Eureka+Meta；Admin 注册同一 Eureka",
                   "客户端不连 Admin；每环境独立 ConfigDB"])
    y = section(b, y, "① 启动与注册", APOLLO)
    y = step(b, y, "初始化 DB", "PortalDB/ConfigDB 执行 SQL；改种子与 eureka URL", APOLLO)
    y = step(b, y, "启动 Config Service", "8080 内嵌 Eureka+Meta；yml 暂不注册", APOLLO)
    y = step(b, y, "ApplicationReady", "ApolloEurekaClientConfig 翻转注册并 refresh", APOLLO)
    y = step(b, y, "启动 Admin", "8090 直接注册到同一 eureka.service.url", APOLLO)
    y = step(b, y, "启动 Portal", "8070 连 PortalDB；读 meta.servers / 环境变量", APOLLO)
    y = section(b, y, "② 发现与故障切换", TEAL)
    y = step(b, y, "Portal 选 Meta", "多地址随机 ping /services/config，60s 刷新", TEAL)
    y = step(b, y, "Portal 拉 Admin", "每环境 /services/admin 3 次；5min 正常/10s 失败", TEAL)
    y = step(b, y, "Portal 调用 Admin", "随机顺序；GET 超时重试，写仅连接失败重试", TEAL)
    y = step(b, y, "客户端发现 Config", "ConfigServiceLocator 5min 刷新；QPS 1；随机 LB", TEAL)
    y = step(b, y, "长轮询与切换", "90s 读/60s 服务端；304 50% 换；失败退避 1→120s", TEAL)
    y = step(b, y, "兜底", "Config 全挂读 A3 本地缓存；Admin 挂不影响已发布推送", TEAL,
             arrow_next=False)
    y = card(b, y, [
        "会话共享走 PortalDB；切 none 才需 sticky",
        "Admin 访问控制开启后 tokens 空仍放行；需两侧配齐",
    ], color=BLUE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 高可用边界与影响决策", "谁挂了影响什么：降级、默认值与安全",
                  ["Config/Admin/Portal 故障域不同；客户端只访问 Meta/Config",
                   "双机房共享 DB；无内建跨 ConfigDB 复制"])
    y = section(b, y, "① 故障影响与降级", PURPLE)
    y = rows_card(b, y, [
        ("Config Service 全挂", "客户端本地缓存/classpath 兜底；新发布不达"),
        ("ConfigDB 主库故障", "扫描/写入失败；/health 查 App 失败→DOWN"),
        ("Admin Service 挂", "只影响 Portal 写操作；已发布推送不受影响"),
        ("Portal 挂", "管理面/OpenAPI 不可用；客户端不受影响"),
        ("Eureka/Meta 挂", "已启动客户端用缓存实例；新客户端发现失败"),
        ("同城双机房", "共享 ConfigDB/PortalDB；DB HA 外部负责"),
    ], color=PURPLE)
    y = section(b, y, "② 默认值与安全边界", AMBER)
    y = rows_card(b, y, [
        ("异地独立 DB", "拆独立环境+外部同步/发布；无内建多活"),
        ("Admin 访问控制", "默认 false；开启但 tokens 空 check 返回 true"),
        ("Config 缓存/增量", "默认 false；开启每实例增内存，失效靠扫描"),
        ("长轮询与 LB", "服务端 60s（≤90s）；客户端 90s；LB 须 >60s"),
        ("种子与端口", "superAdmin=apollo；salt=someSalt；8080/8090/8070"),
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in [("fig1-ha-multi-dc", fig1), ("fig2-startup-discovery", fig2),
                     ("fig3-ha-boundaries", fig3)]:
        svg_path = Path(f"/tmp/apollo-a6-mobile-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
