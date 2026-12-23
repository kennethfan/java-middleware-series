#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N2 内容配图（手机版）：Nacos 注册与发现全链路。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-register-discovery.png", FIG_DIR / "web" / "fig1-register-discovery.jpg")
