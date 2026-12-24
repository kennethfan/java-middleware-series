#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D3 内容配图（手机版）：Dubbo SPI 与自适应扩展点。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-SPI与自适应扩展点-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · Dubbo SPI：加载、选择与激活", "加载 · 选择 · 激活 · 包装",
                  ["Dubbo 3.3.8 · 一个容器/三种声明/四层 Scope",
                   "URL 参数选实现；@SPI 默认/Scope；Wrapper 自动 AOP"])
    y = section(b, y, "① 声明", DUBBO)
    y = step(b, y, "@SPI", "接口标记；value 默认名；scope 默认 APPLICATION", DUBBO)
    y = step(b, y, "@Adaptive", "类级=手写自适应；方法级=生成 $Adaptive", DUBBO)
    y = step(b, y, "@Activate", "group/value/order/onClass；批量激活 Filter/Router", DUBBO)
    y = step(b, y, "@Wrapper", "单参 SPI 构造器；matches/mismatches/order", DUBBO, arrow_next=False)

    y = section(b, y, "② 目录与加载", TEAL)
    y = step(b, y, "加载目录", "META-INF/dubbo/internal > dubbo > services", TEAL)
    y = step(b, y, "覆盖规则", "internal 不可覆盖；dubbo/services 可覆盖", TEAL)
    y = step(b, y, "资源解析", "key=class；Class.forName 初始化；SoftReference 缓存", TEAL)
    y = step(b, y, "分类", "adaptive/wrapper/普通+@Activate；onClass 跳过", TEAL)
    y = step(b, y, "缓存", "cachedClasses/cachedInstances/extensionInstances 等", TEAL, arrow_next=False)

    y = section(b, y, "③ 生成与选择", AMBER)
    y = step(b, y, "生成类", "<Simple>$Adaptive；Compiler SPI；Native 预生成", AMBER)
    y = step(b, y, "URL 来源", "参数 URL 或 getUrl()/返回 URL 的 getter", AMBER)
    y = step(b, y, "extName", "@Adaptive key；无值→类名 camel 拆点；protocol 特例", AMBER)
    y = step(b, y, "方法级 key", "有 Invocation → getMethodParameter(methodName,key,def)", AMBER)
    y = step(b, y, "缺省", "取不到→@SPI 默认；仍空→IllegalStateException", AMBER)
    y = step(b, y, "获取实例", "ScopeModelUtil.getOrDefault → ExtensionLoader.getExtension", AMBER, arrow_next=False)

    y = section(b, y, "④ Wrapper、注入与 Scope", PURPLE)
    y = step(b, y, "Wrapper 链", "WrapperComparator 排序反向包；getExtension(false) 绕过", PURPLE)
    y = step(b, y, "依赖注入", "public setter；ExtensionInjector：adaptive→spi→scopeBean", PURPLE)
    y = step(b, y, "生命周期", "before→inject→after→Lifecycle.initialize（包装后）", PURPLE)
    y = step(b, y, "PostProcessor", "前后拦截；ExtensionAccessorAware 拿 director", PURPLE)
    y = step(b, y, "Scope", "4 层：FRAMEWORK/APPLICATION/MODULE/SELF", PURPLE)
    y = step(b, y, "Director", "getExtensionLoader 本地→parent→scope 匹配创建", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与易错点", DUBBO)
    y = card(b, y, [
        "默认 Scope=APPLICATION；Protocol=FRAMEWORK",
        "Protocol=dubbo；ProxyFactory=javassist",
        "LB=random；Cluster=failover",
        "getExtension(name)=包装；false=raw；true=默认",
        "@Adaptive 无 URL/getter→生成阶段抛错",
        "@Activate：-name/-default/default；order 小在前",
        "Wrapper 同 order 用比较器；getActivate 同类名破平",
        "下一步 D4：服务暴露与引用源码",
    ], color=DUBBO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-spi-extension.png", FIG_DIR / "web" / "fig1-spi-extension.jpg")
