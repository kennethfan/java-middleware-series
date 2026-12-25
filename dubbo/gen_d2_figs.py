#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D2 内容配图（手机版）：Dubbo URL 万能配置总线。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-URL万能配置总线-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · Dubbo URL：地址 + 参数 + 属性", "地址 · 参数 · 属性 · 配置总线",
                  ["Dubbo 3.3.8：URL 驱动 Protocol/Cluster/Router/LoadBalance/Filter",
                   "URLParam 不可序列化；跨进程用 URLPlainParam/toSerializableURL"])
    y = section(b, y, "① 结构", DUBBO)
    y = step(b, y, "URL", "URLAddress + URLParam + attributes", DUBBO)
    y = step(b, y, "URLAddress", "PathURLAddress：protocol/user/pass/path/host/port", DUBBO)
    y = step(b, y, "URLParam", "KEY/VALUE 压缩 + EXTRA_PARAMS + METHOD_PARAMETERS", DUBBO)
    y = step(b, y, "attributes", "ScopeModel/ServiceModel；不参与 equals/hashCode", DUBBO, arrow_next=False)

    y = section(b, y, "② 解析与构造", TEAL)
    y = step(b, y, "valueOf", "parseDecodedStr / parseEncodedStr（encoded 开关）", TEAL)
    y = step(b, y, "URLStrParser", "path 去 /；& 或 ;；无= value=key；忽略 #；intern/LRU", TEAL)
    y = step(b, y, "URLBuilder", "可变；from(URL)；build() 去前导 /、port≥0", TEAL)
    y = step(b, y, "方法参数构建", "addMethodParameter 不入 build 的 parameters（3.3.8）", TEAL, arrow_next=False)

    y = section(b, y, "③ 参数读取", AMBER)
    y = step(b, y, "getParameter", "URLParam；缺失/空用 default", AMBER)
    y = step(b, y, "getRawParameter", "protocol/user/pass/host/port/path 合成", AMBER)
    y = step(b, y, "方法级参数", "strict→URL 级回退；methods 约束", AMBER)
    y = step(b, y, "positive/转换", "≤0 用默认；getParameter(key,Class) 转换", AMBER, arrow_next=False)

    y = section(b, y, "④ 调用链上的配置总线", PURPLE)
    y = step(b, y, "ReferenceConfig", "protocol/proxy/cluster 参数选扩展", PURPLE)
    y = step(b, y, "Directory", "REFER_KEY/consumerUrl/queryMap", PURPLE)
    y = step(b, y, "RegistryDirectory", "mergeUrl 后 provider URL → refer", PURPLE)
    y = step(b, y, "Router/LB", "getActivateExtension；方法级 loadbalance", PURPLE)
    y = step(b, y, "Transport", "connections/shareConnections/timeout/payload", PURPLE)
    y = step(b, y, "序列化", "URLParam 不可序列化→URLPlainParam", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与易错点", DUBBO)
    y = card(b, y, [
        "equals/hashCode 不含 attributes",
        "address/param COW；Builder 原地改",
        "getAttributes() 暴露 Map；直改绕过 COW",
        "Builder.addMethodParameter build 不合并",
        "方法参数：methods + method.key",
        "无 methods 时任意 a.b 会拆",
        "toMap 补特殊键；toString 隐 userinfo",
        "下一篇 D3：SPI 与自适应扩展点",
    ], color=DUBBO)
    return svg(y + 20, b)


def fig2():
    """端到端传播：URL 从配置到注册中心、目录、路由与协议。"""
    b, y = header("图 2 · URL 在调用链上的旅程", "从配置参数到每次远程调用",
                  ["写：配置/覆盖合并；读：各层只取自己关心的键",
                   "同一个 URL 在注册、引用、目录、协议层被拆开再合并"])
    y = section(b, y, "① 配置侧生成", DUBBO)
    y = step(b, y, "appendConfig", "汇总消费配置，得到 referenceParameters", DUBBO)
    y = step(b, y, "ReferenceConfig", "consumerUrl + REFER_KEY 挂到 registry URL", DUBBO)
    y = step(b, y, "doExportUrls", "ServiceConfig 生成 provider URL（side=provider）", DUBBO)

    y = section(b, y, "② 注册中心信道", TEAL)
    y = step(b, y, "exportRemote", "provider URL 放进 registry URL 的 EXPORT_KEY", TEAL)
    y = step(b, y, "RegistryProtocol", "取 EXPORT_KEY 本地导出，再 customize/注册", TEAL)
    y = step(b, y, "refer/doRefer", "读 REFER_KEY → consumerUrl → CONSUMER_URL_KEY", TEAL)
    y = step(b, y, "doCreateInvoker", "订阅 URL 补 category=*；cluster.join", TEAL)

    y = section(b, y, "③ 目录与合并", AMBER)
    y = step(b, y, "RegistryDirectory", "notify 后 toInvokers，逐个 provider URL", AMBER)
    y = step(b, y, "mergeUrl", "override > -D > consumer > provider", AMBER)
    y = step(b, y, "protocol.refer", "合并后的 URL 决定协议与 Invoker 行为", AMBER)

    y = section(b, y, "④ 运行时读取", PURPLE)
    y = step(b, y, "RouterChain", "getActivateExtension(url, ROUTER_KEY)", PURPLE)
    y = step(b, y, "LoadBalance", "getMethodParameter(method, loadbalance)", PURPLE)
    y = step(b, y, "DubboProtocol", "connections/shareConnections/timeout", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "读参数顺序：方法级 strict（受 methods 约束）→ URL 级默认；",
        "排查配置不生效：打印该层 URL 与 mergeUrl 后的结果，再看 methods。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """核心数据结构与 COW 状态变化。"""
    b, y = header("图 3 · URL 的三层结构与 Copy-on-Write", "地址、参数、属性：谁变、谁复用",
                  ["URLAddress 决定连接身份；URLParam 决定调用参数",
                   "attributes 是框架上下文，不参与 equals/hashCode"])
    y = section(b, y, "① 结构：一个 URL 装三层", DUBBO)
    y = rows_card(b, y, [
        ("URLAddress（PathURLAddress）", "protocol/user/pass/path/host/port；修改返回新对象"),
        ("URLParam（参数表）", "KEY/VALUE + EXTRA_PARAMS + METHOD_PARAMETERS"),
        ("attributes", "ScopeModel/ServiceModel 等；可变 Map，不进 identity"),
    ], color=DUBBO)

    y = section(b, y, "② 一次修改：引用复用还是新建", TEAL)
    y = step(b, y, "addParameter", "URLParam.addParameter → 新 URLParam", TEAL)
    y = step(b, y, "setHost", "新 PathURLAddress → returnURL", TEAL)
    y = step(b, y, "returnURL", "address/param 引用未变则复用 this", TEAL)
    y = step(b, y, "putAttribute", "ServiceConfigURL 复制 attributes → 新对象", TEAL)
    y = step(b, y, "URLBuilder", "字段原地改；build() 才生成新 URL", TEAL, arrow_next=False)

    y = section(b, y, "③ 身份、序列化与边界", AMBER)
    y = rows_card(b, y, [
        ("equals/hashCode", "只比较 address + param，不含 attributes"),
        ("Map key / 缓存", "改 attributes 不改 identity；改参数会新建 URL"),
        ("URLPlainParam", "关闭压缩，可序列化；跨进程走 toSerializableURL"),
        ("README 级易错点", "3.3.8 Builder.addMethodParameter 不被 build 合并"),
    ], color=AMBER)

    y = footer_box(b, y + 4, [
        "不变量：address/param 不可变 COW，attributes 是例外；",
        "读日志别用 toString 判断 identity（隐藏 userinfo、参数会重排）。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d2-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-url-bus.png", FIG_DIR / "web" / "fig1-url-bus.jpg")

    fig2_path = Path("/tmp/dubbo-d2-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-url-journey.png", FIG_DIR / "web" / "fig2-url-journey.jpg")

    fig3_path = Path("/tmp/dubbo-d2-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-url-structure.png", FIG_DIR / "web" / "fig3-url-structure.jpg")
