#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D2 内容配图（手机版）：Dubbo URL 万能配置总线。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-url-bus.png", FIG_DIR / "web" / "fig1-url-bus.jpg")
