#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N2 内容配图（手机版）：Nacos 注册与发现全链路。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-注册与发现-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · 注册与发现全链路", "一次注册、一次订阅、一次推送",
                  ["注册：InstanceRequest → EphemeralOperationService → Client 索引",
                   "发现：SubscribeService → PushDelayTask → NotifySubscriber → 快照"])
    y = section(b, y, "① 客户端入口：NamingService 与代理", NACOS)
    y = step(b, y, "NacosNamingService.init", "InstancesChangeNotifier + ServiceInfoHolder + Delegate", NACOS)
    y = step(b, y, "NamingClientProxyDelegate", "HTTP + gRPC + ServiceInfoUpdateService + SecurityProxy", NACOS)
    y = step(b, y, "registerService 选路", "ephemeral→gRPC；persistent→gRPC/HTTP 回退", NACOS, arrow_next=False)

    y = section(b, y, "② 注册：InstanceRequest 到 Client 索引", NACOS)
    y = step(b, y, "InstanceRequest", "namespace / service / group / type / instance", NACOS)
    y = step(b, y, "InstanceRequestHandler", "Service(ephemeral=true)；补 instanceId", NACOS)
    y = step(b, y, "EphemeralClientOperationServiceImpl", "校验 service/client；addServiceInstance", NACOS)
    y = step(b, y, "ClientRegisterServiceEvent", "+ InstanceMetadataEvent；Distro(N4)", NACOS, arrow_next=False)

    y = section(b, y, "③ 订阅：本地缓存优先，再 gRPC Subscribe", NACOS)
    y = step(b, y, "getServiceInfoBySubscribe", "subscribe=true：本地缓存→缺则 gRPC subscribe", NACOS)
    y = step(b, y, "SubscribeServiceRequestHandler", "构造 Subscriber；ServiceUtil 初始 ServiceInfo", NACOS)
    y = step(b, y, "subscribeService", "addServiceSubscriber + ClientSubscribeServiceEvent", NACOS)
    y = step(b, y, "ClientServiceIndexesManager", "subscriberIndexes；首次→ServiceSubscribedEvent", NACOS, arrow_next=False)

    y = section(b, y, "④ 推送：事件 → 延迟任务 → NotifySubscriber", NACOS)
    y = step(b, y, "NamingSubscriberServiceV2Impl", "ServiceChanged→全部；Subscribed→单 client", NACOS)
    y = step(b, y, "PushDelayTask", "默认 delay=500ms；pushEnabled 检查", NACOS)
    y = step(b, y, "PushExecutorRpcImpl", "NotifySubscriberRequest via RpcPushService", NACOS)
    y = step(b, y, "ServiceUtil.selectInstances...", "healthyOnly=false / enableOnly=true", NACOS, arrow_next=False)

    y = section(b, y, "⑤ 客户端：ServiceInfoHolder 更新快照", TEAL)
    y = step(b, y, "NamingPushRequestHandler", "NotifySubscriberRequest → processServiceInfo", TEAL)
    y = step(b, y, "ServiceInfoHolder.processServiceInfo", "key=group@@name；空推送忽略；diff", TEAL)
    y = step(b, y, "InstancesChangeEvent", "scope + Diff → InstancesChangeNotifier", TEAL)
    y = step(b, y, "InstancesChangeNotifier → EventListener", "selector 过滤 cluster；DiskCache", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 默认值与边界", NACOS)
    y = card(b, y, [
        "asyncQuerySubscribeService 默认关（不轮询）",
        "pushEmptyProtection 默认 false；空 hosts 总忽略",
        "PushConfig：delay 500ms / timeout 5000ms",
        "SwitchDomain：pushEnabled=true；cache=10s",
        "ServiceInfoUpdateService 开启后 1000ms 起调",
        "ServiceInfoHolder map：group@@name（无 clusters）",
        "NamingProxy 2.5.5 已不存在→Delegate",
        "ephemeral / persistent 两条处理链",
        "下一篇 N3：心跳、健康检查与剔除",
    ], color=NACOS)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次注册到一次推送",
                  "客户端 → 服务端写 → 索引事件 → 推送",
                  ["ephemeral 默认：gRPC 长连接 + 重做缓存",
                   "订阅以服务为单位；推送按订阅者集群过滤"])
    y = section(b, y, "① 注册写路径", NACOS)
    y = step(b, y, "registerInstance", "校验实例 → Delegate 选代理", NACOS)
    y = step(b, y, "NamingGrpcClientProxy", "cacheInstanceForRedo → InstanceRequest", NACOS)
    y = step(b, y, "InstanceRequestHandler", "构造 ephemeral Service；补 instanceId", NACOS)
    y = step(b, y, "EphemeralOperation", "Client.addServiceInstance + revision", NACOS)
    y = step(b, y, "publish events", "ClientRegisterServiceEvent / MetadataEvent", NACOS, arrow_next=False)

    y = section(b, y, "② 索引到推送", TEAL)
    y = step(b, y, "ClientServiceIndexesManager", "publisherIndexes + ServiceChangedEvent", TEAL)
    y = step(b, y, "NamingSubscriberServiceV2Impl", "ServiceChanged/Subscribed → PushDelayTask", TEAL)
    y = step(b, y, "PushDelayTaskExecuteEngine", "pushEnabled? 延迟 500ms 合并", TEAL)
    y = step(b, y, "PushExecutorRpcImpl", "selectInstances... → NotifySubscriber", TEAL)
    y = step(b, y, "NamingPushRequestHandler", "收到请求 → processServiceInfo", TEAL, arrow_next=False)

    y = section(b, y, "③ 客户端落快照", AMBER)
    y = step(b, y, "ServiceInfoHolder", "key=group@@name；空推送忽略", AMBER)
    y = step(b, y, "diff + InstancesChangeEvent", "有变化才发事件与写 DiskCache", AMBER)
    y = step(b, y, "InstancesChangeNotifier", "scope + selector → EventListener", AMBER, arrow_next=False)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 订阅快照的状态与失败决策",
                  "本地缓存、推送、重连各走哪条分支",
                  ["无缓存 → 订阅；有缓存未订阅 → 尝试订阅",
                   "空/错误推送忽略；diff 才发事件；断连靠 redo"])
    y = section(b, y, "① 订阅入口决策", NACOS)
    y = step(b, y, "本地有 ServiceInfo?", "否 → gRPC SubscribeServiceRequest", NACOS)
    y = step(b, y, "已订阅?", "是 → 直接用本地缓存", NACOS)
    y = step(b, y, "有缓存但未订阅?", "尝试订阅；失败则保留本地缓存", NACOS)
    y = step(b, y, "订阅成功", "服务端返回初始快照 → processServiceInfo", NACOS, arrow_next=False)

    y = section(b, y, "② 推送处理决策", TEAL)
    y = step(b, y, "收到 NotifySubscriber", "取 ServiceInfo，key=group@@name", TEAL)
    y = step(b, y, "key 为空?", "是 → 记录告警并返回 null", TEAL)
    y = step(b, y, "空 hosts / 错误推送?", "是 → 返回旧快照，保留原值", TEAL)
    y = step(b, y, "正常快照", "替换 map，计算 InstancesDiff", TEAL)
    y = step(b, y, "diff 有变化?", "是 → 发 InstancesChangeEvent + 写 DiskCache", TEAL)
    y = step(b, y, "无变化", "不通知监听器，也不写盘", TEAL, arrow_next=False)

    y = section(b, y, "③ 失败与补偿", AMBER)
    y = rows_card(b, y, [
        ("gRPC 断连", "redoService 重放注册/订阅；重连后重建"),
        ("pushEnabled=false", "延迟任务不执行，快照停在旧值"),
        ("async query 默认 false", "无定时轮询兜底；开启后 1000ms 起调"),
        ("pushEmptyProtection 默认 false", "空推送始终忽略；开启后仍看 validate"),
        ("本地 map key", "group@@name，不带 clusters/namespace"),
        ("持久实例", "走 Persistent 链，不随连接断开清理"),
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-register-discovery.png", FIG_DIR / "web" / "fig1-register-discovery.jpg")

    svg_path = Path("/tmp/nacos-n2-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-register-discovery-flow.png", FIG_DIR / "web" / "fig2-register-discovery-flow.jpg")

    svg_path = Path("/tmp/nacos-n2-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-snapshot-failure.png", FIG_DIR / "web" / "fig3-snapshot-failure.jpg")
