#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D1 内容配图（手机版）：Dubbo 一次 RPC 调用的完整旅程。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    """端到端时序：输入 → 选路 → 远程调用 → Provider → 返回。"""
    b, y = header("图 2 · 一次调用的端到端时序", "从业务方法进入，到业务方法返回",
                  ["输入：业务接口调用；输出：Result.recreate() 还原",
                   "分支：同步阻塞等待 / 异步立即返回；biz 异常不重试"])
    y = section(b, y, "① 入口（Consumer 线程）", DUBBO)
    y = step(b, y, "Proxy", "Javassist 代理拦截，构造 RpcInvocation", DUBBO)
    y = step(b, y, "InvocationUtil", "设置 target/consumerUrl，保存 RpcContext", DUBBO)
    y = step(b, y, "ClusterFilter", "外层集群过滤/拦截器先执行", DUBBO)

    y = section(b, y, "② 候选与选路", TEAL)
    y = step(b, y, "Directory.list", "RouterChain 先裁候选；空则停在这一步", TEAL)
    y = step(b, y, "LoadBalance", "在路由后的候选里选一个（默认 random）", TEAL)
    y = step(b, y, "Failover", "最多 retries+1 轮；每次重选排除 invoked", TEAL)

    y = section(b, y, "③ 一次远程调用", AMBER)
    y = step(b, y, "ConsumerFilter", "Filter 链逐层包住协议 Invoker", AMBER)
    y = step(b, y, "DubboInvoker", "算 timeout；<=0 直接 TIMEOUT_TERMINATE", AMBER)
    y = step(b, y, "Exchange", "twoWay Request；DefaultFuture 等 Response", AMBER)

    y = section(b, y, "④ Provider 处理", PURPLE)
    y = step(b, y, "RequestHandler", "按 serviceKey 从 exporterMap 找 Invoker", PURPLE)
    y = step(b, y, "ProviderFilter", "provider Filter 链，再进业务代理", PURPLE)
    y = step(b, y, "ProxyInvoker", "Wrapper 调业务；结果包成 AppResponse", PURPLE)

    y = section(b, y, "⑤ 返回与还原", DUBBO)
    y = step(b, y, "Response", "HeaderExchangeHandler 回写 status/result", DUBBO)
    y = step(b, y, "Future", "同步 get(timeout) 阻塞；异步直接返回", DUBBO)
    y = step(b, y, "Result.recreate", "还原返回值/异常，RpcContext 恢复", DUBBO, arrow_next=False)

    y = footer_box(b, y + 4, [
        "三个关键停点：路由空→NO_INVOKER；biz 异常→不重试；",
        "timeout<=0→不发请求，直接返回 TIMEOUT_TERMINATE。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """核心状态与失败边界：RpcInvocation 生命周期 + 失败决策表。"""
    b, y = header("图 3 · 调用状态与失败边界", "状态线与失败边界",
                  ["路由决定候选集合；重试只换节点，不改业务参数",
                   "业务异常与调用异常，在 Result 层被明确分开"])
    y = section(b, y, "① RpcInvocation 的状态线", DUBBO)
    y = step(b, y, "created", "方法/参数类型/参数值；attachments 可变", DUBBO)
    y = step(b, y, "prepared", "setInvoker、合并 invoker/client attachments", DUBBO)
    y = step(b, y, "attempt", "Failover：invoked.add；选中节点写 RpcContext", DUBBO)
    y = step(b, y, "deadline", "DubboInvoker：写 TIMEOUT_KEY；<=0 终止", DUBBO)
    y = step(b, y, "result", "AppResponse → AsyncRpcResult → recreate()", DUBBO, arrow_next=False)

    y = section(b, y, "② 失败与边界决策", AMBER)
    y = rows_card(b, y, [
        ("Directory 路由后为空", "checkInvokers 抛 NO_INVOKER_AVAILABLE_AFTER_FILTER"),
        ("e.isBiz() 为 true", "业务异常直接抛出，不进入下一次尝试"),
        ("非 biz 异常", "记录 le；还有次数就重新 list/路由/select"),
        ("尝试次数用完", "汇总 Tried N times 与 providers 抛 RpcException"),
        ("timeout <= 0", "TIMEOUT_TERMINATE；请求不发出，也不重试"),
        ("SYNC / ASYNC", "SYNC 阻塞 get(timeout)；ASYNC 直接返回 future"),
    ], color=AMBER)

    y = footer_box(b, y + 4, [
        "状态不变量：invoked 每轮累加，select 避免重复选同一节点；",
        "RpcContext 在 finally 恢复，线程复用不串上下文。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d1-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-rpc-journey.png", FIG_DIR / "web" / "fig1-rpc-journey.jpg")

    fig2_path = Path("/tmp/dubbo-d1-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-rpc-sequence.png", FIG_DIR / "web" / "fig2-rpc-sequence.jpg")

    fig3_path = Path("/tmp/dubbo-d1-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-state-boundary.png", FIG_DIR / "web" / "fig3-state-boundary.jpg")
