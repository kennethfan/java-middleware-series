#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N8 内容配图（手机版）：Nacos 容量、延迟、迁移与回滚。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 1 · 容量与延迟的三条链",
                  "端口 → 协议 → 资源与时间参数",
                  ["Distro verify ≈ 负责 client × (N-1) / 5s",
                   "Raft 写等多数派；配置写 DB 后异步 dump"])
    y = section(b, y, "① 端口与连接", NACOS)
    y = step(b, y, "HTTP 8848", "控制台/OpenAPI/1.x HTTP", NACOS)
    y = step(b, y, "SDK gRPC 9848", "8848+1000；客户端长连接/推送", NACOS)
    y = step(b, y, "集群 gRPC 9849", "8848+1001；Distro/集群通知", NACOS)
    y = step(b, y, "Raft 7848", "8848-1000；三组+embedded", NACOS, arrow_next=False)

    y = section(b, y, "② Distro AP", TEAL)
    y = step(b, y, "verify", "负责 ephemeral × (N-1) / 5s", TEAL)
    y = step(b, y, "sync", "delay 1s；失败 3s 重试；100ms 扫描", TEAL)
    y = step(b, y, "副本过期", "3min；IpPort 30s/10s 规则", TEAL, arrow_next=False)

    y = section(b, y, "③ Raft CP", PURPLE)
    y = step(b, y, "写入口", "leader apply / follower 转发", PURPLE)
    y = step(b, y, "多数派", "日志 fsync + RTT + apply", PURPLE)
    y = step(b, y, "等待/快照", "写 10s；RPC 5s；快照 30min", PURPLE, arrow_next=False)

    y = section(b, y, "④ 配置", AMBER)
    y = step(b, y, "发布", "DB 写 + notify/dump", AMBER)
    y = step(b, y, "兜底", "增量 30s + 全量 6h", AMBER)
    y = step(b, y, "监听", "gRPC 推送 / HTTP 单线程长轮询", AMBER, arrow_next=False)

    y = section(b, y, "⑤ 资源", NACOS)
    y = card(b, y, [
        "线程：Raft 8/4/4；asyncNotify 100",
        "长轮询 1；capacityManagement 1",
        "内存：连接、监听、allSubs、Raft 状态",
        "磁盘：Raft 日志/快照、配置缓存、DB",
        "缓存盘满/配额 → FATAL 退出",
    ], color=NACOS)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 2 · 延迟与失败边界",
                  "先按数据类型算，再看失败边界",
                  ["ephemeral 最终一致；persistent 多数派提交",
                   "配置先 DB 成功；监听与缓存异步追平"])
    y = section(b, y, "① 按数据类型", NACOS)
    y = step(b, y, "ephemeral 注册", "Distro；延迟 1s+网络/verify 5s", NACOS)
    y = step(b, y, "persistent 写", "Raft；多数派 RTT+fsync+apply", NACOS)
    y = step(b, y, "服务/实例元数据", "Raft 写；失败返回 SERVER_ERROR", NACOS)
    y = step(b, y, "配置发布", "DB 成功即返回；dump/监听追平", NACOS, arrow_next=False)

    y = section(b, y, "② 失败/过载", TEAL)
    y = rows_card(b, y, [
        ("节点不够/跨 AZ", "Raft 多数派 RTT 变高；3/5 奇数"),
        ("加节点", "Distro verify = clients×(N-1)/5s 放大"),
        ("无多数派", "CP 写超时/失败；不会先成功后收敛"),
        ("配置盘满", "No space/Disk quota → FATAL 退出"),
        ("长轮询堆积", "单线程 + allSubs；触发 503 限流"),
        ("通知失败", "500+n²×1000ms；30s/6h 兜底"),
    ], color=TEAL)

    y = section(b, y, "③ 边界", AMBER)
    y = card(b, y, [
        "发布成功 ≠ 所有节点缓存已更新",
        "CP 读本地 apply；follower 可能滞后",
        "2.x gRPC 监听比 HTTP 长轮询省资源",
        "auth/集群 DB/灰度百分比需前置确认",
        "namespace 删除不级联",
        "Apollo 百分比灰度需自建 SPI/网关",
    ], color=AMBER)
    return svg(y + 20, b)


def fig4():
    b, y = header("图 3 · 迁移端到端",
                  "盘点 → 双通道 → 切流 → 回滚",
                  ["ZK/Eureka 只迁服务发现；协调原语留源端",
                   "配置双发；监听方切读；保留源端回滚"])
    y = section(b, y, "① 盘点与准备", NACOS)
    y = step(b, y, "盘点", "服务/实例/客户端/锁依赖/配置", NACOS)
    y = step(b, y, "映射表", "namespace/group/service/dataId", NACOS)
    y = step(b, y, "容量与参数", "奇数节点、端口、DB/磁盘/监控", NACOS)
    y = step(b, y, "安全/灰度", "auth/RBAC、Beta/Tag、回滚负责人", NACOS, arrow_next=False)

    y = section(b, y, "② 双通道", TEAL)
    y = step(b, y, "双注册", "源 + Nacos 同时注册", TEAL)
    y = step(b, y, "双订阅/影子读", "保留源订阅；比对实例/健康/延迟", TEAL)
    y = step(b, y, "配置双发", "导入校验；监听方双读/比对 md5", TEAL, arrow_next=False)

    y = section(b, y, "③ 切流与回滚", AMBER)
    y = step(b, y, "灰度切流", "非核心 → 小流量 → 按服务", AMBER)
    y = step(b, y, "观察门禁", "错误率/P99/推送/verify/Raft", AMBER)
    y = step(b, y, "回滚", "读切回源；停 Nacos 写；保留源", AMBER)
    y = step(b, y, "清理", "停源注册；下线；归档映射", AMBER, arrow_next=False)

    y = section(b, y, "④ 边界", PURPLE)
    y = card(b, y, [
        "ZK 锁/选主/顺序：不映射，保留 ZK",
        "Eureka 自我保护：无等价，需演练",
        "Apollo Release/百分比：无等价",
        "地址映射不可逆会造成双份/孤儿",
        "切流前必须演练回滚与快照恢复",
        "观察窗口稳定后再清理源端",
    ], color=PURPLE)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-capacity-migration.png", FIG_DIR / "web" / "fig1-capacity-migration.jpg")

    svg_path = Path("/tmp/nacos-n8-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-capacity-chain.png", FIG_DIR / "web" / "fig2-capacity-chain.jpg")

    svg_path = Path("/tmp/nacos-n8-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-latency-boundary.png", FIG_DIR / "web" / "fig3-latency-boundary.jpg")

    svg_path = Path("/tmp/nacos-n8-mobile-fig4.svg")
    svg_path.write_text(fig4(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig4-migration-cutover.png", FIG_DIR / "web" / "fig4-migration-cutover.jpg")
