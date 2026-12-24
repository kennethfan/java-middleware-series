#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M5 内容配图（手机版）：插件与拦截器链。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-插件与拦截器链-figs"
MYBATIS = "#b91c1c"


def fig1():
    b, y = header("图 1 · 插件与拦截器链：四个接口与 JDK 代理",
                  "Interceptor · Plugin · Invocation",
                  ["MyBatis 3.5.20 · 仅 Executor/Statement/Parameter/ResultSet",
                   "四个工厂 pluginAll；后加入插件在最外层"])
    y = section(b, y, "① 四个拦截点", MYBATIS)
    y = step(b, y, "Executor", "物理→CachingExecutor→pluginAll（外层）", MYBATIS)
    y = step(b, y, "Statement", "newStatementHandler：Routing→pluginAll", MYBATIS)
    y = step(b, y, "Parameter", "newParameterHandler：setParameters", MYBATIS)
    y = step(b, y, "ResultSet", "newResultSetHandler：handleResultSets/Cursor", MYBATIS)
    y = step(b, y, "白名单", "Invocation 校验四接口；其他 IllegalArgumentException", MYBATIS, arrow_next=False)

    y = section(b, y, "② XML 注册与签名", TEAL)
    y = step(b, y, "XML", "<plugins><plugin interceptor=...><property/></plugin></plugins>", TEAL)
    y = step(b, y, "顺序", "parseConfiguration：plugins 在 environments/mappers 前", TEAL)
    y = step(b, y, "注解", "@Intercepts({@Signature(type,method,args)})；无继承", TEAL)
    y = step(b, y, "精确", "getMethod(name,args)；错误抛 PluginException", TEAL)
    y = step(b, y, "接口", "getAllInterfaces：直接接口∩signatureMap；否则原对象", TEAL, arrow_next=False)

    y = section(b, y, "③ Plugin.wrap 与 invoke", AMBER)
    y = step(b, y, "wrap", "JDK Proxy.newProxyInstance(target classloader, interfaces)", AMBER)
    y = step(b, y, "匹配", "signatureMap.get(declaringClass).contains(method)", AMBER)
    y = step(b, y, "调用", "intercept(Invocation)；否则 method.invoke", AMBER)
    y = step(b, y, "异常", "catch(Exception)→ExceptionUtil.unwrapThrowable", AMBER)
    y = step(b, y, "Object", "equals/hashCode/toString 不在 map→委托 target", AMBER, arrow_next=False)

    y = section(b, y, "④ Invocation 与调用链", PURPLE)
    y = step(b, y, "proceed", "method.invoke(target,args)；target 是内层代理", PURPLE)
    y = step(b, y, "短路", "不 proceed 跳过内层/缓存/DB/结果；两次 proceed 两次", PURPLE)
    y = step(b, y, "args", "getArgs 数组可改元素；target/method final 无 setter", PURPLE)
    y = step(b, y, "顺序", "pluginAll：先加内层、后加外层；后配置先执行", PURPLE)
    y = step(b, y, "Executor", "在 CachingExecutor 外；不 proceed 跳过缓存/事务", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 易错与默认值", MYBATIS)
    y = card(b, y, [
        "Executor.query 4 参是入口；6 参自调用不过代理",
        "args 精确：Integer.class 非 int.class；Statement 区分",
        "@Intercepts 不继承；父类注解不生效；方法必须存在",
        "插件实例跨线程共享；须无状态/线程安全",
        "改 ms/BoundSql 要同步 CacheKey/参数映射",
        "不调 proceed 即短路；try/finally 做后置",
        "M6：动态 SQL 与 BoundSql",
    ], color=MYBATIS)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-plugin-chain.png", FIG_DIR / "web" / "fig1-plugin-chain.jpg")
