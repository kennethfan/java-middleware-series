#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D3 内容配图（手机版）：Dubbo SPI 与自适应扩展点。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    """一次 getExtension 的加载、缓存与装配时序。"""
    b, y = header("图 2 · 一次 getExtension 的装配时序", "从 name 到包装后的实例",
                  ["先查缓存，再保证类已加载，最后才 new 与包装",
                   "raw 按 Class 共享；包装链按 name 缓存；失败带着原因抛出"])
    y = section(b, y, "① 入口与缓存", DUBBO)
    y = step(b, y, "getExtension", "空 name 拒绝；\"true\" 走默认扩展", DUBBO)
    y = step(b, y, "cacheKey", "wrap=true 用 name；false 追加 _origin", DUBBO)
    y = step(b, y, "Holder", "双重检查；synchronized(holder) 内再查", DUBBO)

    y = section(b, y, "② 类加载（只做一次）", TEAL)
    y = step(b, y, "cachedClasses", "Holder + ReentrantLock；失败也缓存", TEAL)
    y = step(b, y, "LoadingStrategy", "internal → dubbo → services 按 priority", TEAL)
    y = step(b, y, "loadResource", "按行读；Class.forName(..., true) 会初始化类", TEAL)
    y = step(b, y, "loadClass", "@Adaptive / Wrapper / 普通扩展三分", TEAL)
    y = step(b, y, "exceptions", "缺类/重复/构造失败按行记录；查找时汇总原因", TEAL)

    y = section(b, y, "③ 创建与包装", AMBER)
    y = step(b, y, "extensionInstances", "按 Class 取 raw；没有才 create", AMBER)
    y = step(b, y, "postProcess", "before → 注入 setter → after", AMBER)
    y = step(b, y, "Wrapper", "按 WrapperComparator 排序后倒序包", AMBER)
    y = step(b, y, "matches", "@Wrapper(matches/mismatches) 过滤包装", AMBER)
    y = step(b, y, "Lifecycle", "initExtension：initialize() 最后才调", AMBER, arrow_next=False)

    y = section(b, y, "④ 结果与边界", PURPLE)
    y = step(b, y, "cachedInstances", "最终实例写回 Holder，后续直接命中", PURPLE)
    y = step(b, y, "getExtension(false)", "绕过 wrapper，拿 raw；缓存键不同", PURPLE)
    y = step(b, y, "失败路径", "创建失败缓存到 createAdaptiveInstanceError 等字段", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "顺序重点：先有 raw 实例，再包装，最后 Lifecycle.initialize；",
        "最外层 wrapper 若未实现 Lifecycle，raw 的 initialize 可能不触发。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """Adaptive 选择扩展名与 Scope 的决策图。"""
    b, y = header("图 3 · Adaptive 的选择与 Scope 决策", "URL 的哪个键，决定用哪个实现",
                  ["先找 URL（参数或 getter），再决定方法级还是 URL 级",
                   "取不到就用 @SPI 默认名；最后按 Scope 找 ExtensionLoader"])
    y = section(b, y, "① 生成代码如何拿到 URL", DUBBO)
    y = step(b, y, "param URL", "方法参数直接有 URL：判空后使用", DUBBO)
    y = step(b, y, "getter", "否则找参数对象的 public 无参 getter", DUBBO)
    y = step(b, y, "getUrl() 优先", "找不到返回 URL 的 getter → 生成阶段失败", DUBBO, arrow_next=False)

    y = section(b, y, "② 扩展名怎么取", TEAL)
    y = step(b, y, "has Invocation", "getMethodParameter(methodName,key,default)", TEAL)
    y = step(b, y, "no Invocation", "getParameter(key,default)，只读 URL 级", TEAL)
    y = step(b, y, "key 来源", "@Adaptive.value；空则接口名 camelCase 拆点", TEAL)
    y = step(b, y, "protocol 特例", "key=protocol 时直接 url.getProtocol()", TEAL)
    y = step(b, y, "无值", "有 @SPI 默认名用默认；仍为空抛异常", TEAL, arrow_next=False)

    y = section(b, y, "③ Scope 决定用哪个 loader", PURPLE)
    y = step(b, y, "ScopeModel", "ScopeModelUtil.getOrDefault(url.getScopeModel(), 接口)", PURPLE)
    y = step(b, y, "getExtensionLoader", "按 FRAMEWORK/APPLICATION/MODULE/SELF 查", PURPLE)
    y = step(b, y, "getExtension", "getExtension(extName) 得到实现并调用", PURPLE, arrow_next=False)

    y = section(b, y, "④ 四个 Scope 的共享范围", AMBER)
    y = rows_card(b, y, [
        ("FRAMEWORK", "整个框架共享；Protocol/ProxyFactory"),
        ("APPLICATION（默认）", "同一应用的所有模块共享；跨应用隔离"),
        ("MODULE", "每个模块独立；需要模块级配置/状态时使用"),
        ("SELF", "每个 scope 自己创建；如 ExtensionInjector"),
    ], color=AMBER)

    y = footer_box(b, y + 4, [
        "类级 @Adaptive 直接复用实现类，每个 SPI 只能有一个；",
        "方法级则生成 <接口>$Adaptive；无 @Adaptive 方法抛 UOE。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d3-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-spi-extension.png", FIG_DIR / "web" / "fig1-spi-extension.jpg")

    fig2_path = Path("/tmp/dubbo-d3-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-extension-load.png", FIG_DIR / "web" / "fig2-extension-load.jpg")

    fig3_path = Path("/tmp/dubbo-d3-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-adaptive-scope.png", FIG_DIR / "web" / "fig3-adaptive-scope.jpg")
