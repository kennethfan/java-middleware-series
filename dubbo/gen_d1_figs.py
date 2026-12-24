#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D1 内容配图（手机版）：Dubbo 一次 RPC 调用的完整旅程。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-一次RPC完整旅程-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · Dubbo 一次 RPC 调用的完整旅程", "代理 → Cluster → Router → Protocol",
                  ["Dubbo 3.3.8 · Invoker.invoke(Invocation) 是唯一主线",
                   "retries=2（共 3 次尝试）；timeout=1000ms；LB=random"])
    y = section(b, y, "① 入口：代理与引用组装", DUBBO)
    y = step(b, y, "Proxy", "Javassist 默认，失败回退 JDK；invoke 只造 RpcInvocation", DUBBO)
    y = step(b, y, "InvocationUtil", "设置 consumerUrl/target；invoker.invoke(...).recreate()", DUBBO)
    y = step(b, y, "ReferenceConfig", "refer；直连→Static+Cluster；registry→DynamicDirectory", DUBBO)
    y = step(b, y, "RegistryProtocol", "DynamicDirectory；RouterChain；subscribe；Cluster.join", DUBBO, arrow_next=False)

    y = section(b, y, "② 路由与容错", TEAL)
    y = step(b, y, "Directory", "有效 Invokers 克隆；RouterChain main/backup", TEAL)
    y = step(b, y, "Router", "StateRouter 先；普通 Router 按优先级；空→NO_INVOKER", TEAL)
    y = step(b, y, "LoadBalance", "默认 random；reselect 10；availablecheck=true；sticky=false", TEAL)
    y = step(b, y, "Failover", "retries=2→3 次尝试；每轮重新 list/路由，排除 invoked", TEAL)
    y = step(b, y, "异常语义", "biz 不重试；非 biz 才重试；retries+1", TEAL, arrow_next=False)

    y = section(b, y, "③ 协议与 Filter", AMBER)
    y = step(b, y, "ClusterFilter", "ClusterFilter/Interceptor 包 Cluster 外；MockWrapper", AMBER)
    y = step(b, y, "Consumer Filter", "ProtocolFilterWrapper.refer；REFERENCE_FILTER_KEY", AMBER)
    y = step(b, y, "DubboInvoker", "选 ExchangeClient；timeout 默认 1000ms；Request twoWay", AMBER)
    y = step(b, y, "同步/异步", "统一 AsyncRpcResult；SYNC get(timeout)；ASYNC 返回", AMBER, arrow_next=False)

    y = section(b, y, "④ Provider 与返回", PURPLE)
    y = step(b, y, "Exchange", "HeaderExchangeHandler：twoWay→Request；Response", PURPLE)
    y = step(b, y, "DubboProtocol", "exporterMap 按 serviceKey(port,path,version,group) 找 Invoker", PURPLE)
    y = step(b, y, "Provider Filter", "export 建 provider Filter；SERVICE_FILTER_KEY", PURPLE)
    y = step(b, y, "AbstractProxyInvoker", "Javassist Wrapper 调业务；包 AsyncRpcResult", PURPLE)
    y = step(b, y, "返回", "DefaultFuture 完成 future；Result.recreate()；RpcContext 恢复", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", DUBBO)
    y = card(b, y, [
        "failover/random；retries=2；timeout=1000ms",
        "availablecheck=true；reselect=10；sticky=false",
        "直连/注册中心：consumer filter 位置不同",
        "Filter 双层：ClusterFilter 与 Protocol Filter",
        "Provider 找 exporter 失败→RemotingException",
        "3.3.8：RouterChain 双链；Diagnostics；deadline 前移",
        "下一篇 D2：URL 是 Dubbo 的万能配置总线",
    ], color=DUBBO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-rpc-journey.png", FIG_DIR / "web" / "fig1-rpc-journey.jpg")
