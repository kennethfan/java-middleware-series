#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M5 内容配图（手机版）：插件与拦截器链。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 3 · 一次被拦截的调用：注册 → 包装 → 执行", "XML → pluginAll → Plugin → Invocation",
                  ["输入：<plugins> 配置 / addInterceptor；目标为四个接口",
                   "输出：目标方法结果，或 interceptor 的短路返回值"])
    y = section(b, y, "① 注册：启动期", MYBATIS)
    y = step(b, y, "XML", "pluginsElement：resolveClass→无参构造→setProperties", MYBATIS)
    y = step(b, y, "加入链", "configuration.addInterceptor：追加到 ArrayList 末尾", MYBATIS)
    y = step(b, y, "时机", "plugins 在 environments/mappers 之前解析", MYBATIS)
    y = step(b, y, "编程式", "configuration.addInterceptor 同样追加；宜在 build 前", MYBATIS,
             arrow_next=False)

    y = section(b, y, "② 包装：每次创建目标时", TEAL)
    y = step(b, y, "newExecutor", "物理→CachingExecutor→pluginAll（外层）", TEAL)
    y = step(b, y, "newStatementHandler", "RoutingStatementHandler→pluginAll", TEAL)
    y = step(b, y, "内部 Handler", "BaseStatementHandler 构造时再包 Parameter/ResultSet", TEAL)
    y = step(b, y, "pluginAll", "按链顺序 target=interceptor.plugin(target)", TEAL)
    y = step(b, y, "顺序", "先加入的内层、后加入的最外层→后配置先执行", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 执行：Plugin.invoke", AMBER)
    y = step(b, y, "入口", "代理方法→Plugin.invoke(proxy,method,args)", AMBER)
    y = step(b, y, "匹配", "signatureMap.get(declaringClass) 包含 method？", AMBER)
    y = step(b, y, "不匹配", "method.invoke(target,args) 透传内层", AMBER)
    y = step(b, y, "匹配", "new Invocation(target,method,args)→intercept", AMBER)
    y = step(b, y, "proceed", "method.invoke(target,args)：target 可能是内层插件", AMBER)
    y = step(b, y, "异常", "catch(Exception)→ExceptionUtil.unwrapThrowable", AMBER,
             arrow_next=False)
    y = rows_card(b, y, [
        ("不调 proceed", "短路：内层插件、缓存、事务、DB、结果映射都不执行"),
        ("调两次 proceed", "内层逻辑执行两次；插件需自己保证幂等"),
        ("intercept 抛异常", "经 Plugin.invoke 解包后抛给调用方；Error 不捕获"),
    ], color=RED)

    y = section(b, y, "④ 输出与边界", PURPLE)
    y = step(b, y, "Object 方法", "equals/hashCode/toString 不在 map→透传 target", PURPLE)
    y = step(b, y, "查询参数", "常规拦截声明 4 参 query；6 参内部自调不过代理", PURPLE)
    y = step(b, y, "args 修改", "getArgs 可改元素（ms/BoundSql/RowBounds/ResultHandler）", PURPLE)
    y = step(b, y, "不能改", "target/method 无 setter；Invocation 不能改调用目标", PURPLE,
             arrow_next=False)
    y = footer_box(b, y + 2, [
        "关键边界：改 MappedStatement/BoundSql 后要同步 CacheKey/参数映射；",
        "插件实例跨线程共享，必须无状态；后置逻辑放 finally。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 2 · 插件为什么不生效：签名与接口判定", "@Intercepts · 签名判定 · 接口过滤",
                  ["声明：@Signature 精确匹配方法签名",
                   "包装：只代理 target 直接实现的、签名表里出现的接口"])
    y = section(b, y, "① 签名解析：getSignatureMap", MYBATIS)
    y = step(b, y, "取注解", "@Intercepts 必须在当前 interceptor 类上", MYBATIS)
    y = step(b, y, "校验", "没有 @Intercepts→PluginException", MYBATIS)
    y = step(b, y, "找方法", "sig.type().getMethod(sig.method(), sig.args())", MYBATIS)
    y = step(b, y, "找不到", "PluginException：Could not find method on ...", MYBATIS)
    y = step(b, y, "建表", "signatureMap：声明接口→Set<Method>", MYBATIS, arrow_next=False)

    y = section(b, y, "② 可代理接口：getAllInterfaces", TEAL)
    y = step(b, y, "从类开始", "type=target.getClass()；沿 getSuperclass() 向上", TEAL)
    y = step(b, y, "只看直接接口", "每层 type.getInterfaces()；不递归接口父接口", TEAL)
    y = step(b, y, "过滤", "仅保留 signatureMap 中出现的接口", TEAL)
    y = step(b, y, "空结果", "返回原 target：不报错、也不产生代理", TEAL)
    y = step(b, y, "非空", "Proxy.newProxyInstance(loader, interfaces, Plugin)", TEAL,
             arrow_next=False)
    y = rows_card(b, y, [
        ("常见陷阱", "自定义子接口继承 Executor，target 只直接实现子接口→不包代理"),
        ("可代理目标", "SimpleExecutor、CachingExecutor、RoutingStatementHandler"),
        ("Object 方法", "不在签名表中，invoke 直接 method.invoke(target,args)"),
    ], color=TEAL)

    y = section(b, y, "③ 调用匹配与多插件顺序", AMBER)
    y = step(b, y, "匹配键", "method.getDeclaringClass() + Method.equals", AMBER)
    y = step(b, y, "命中", "interceptor.intercept(new Invocation(target,method,args))", AMBER)
    y = step(b, y, "未命中", "method.invoke(target,args) 透传", AMBER)
    y = step(b, y, "多插件", "后加入者最外层；B→A→target（proceed 向内）", AMBER)
    y = step(b, y, "白名单", "Invocation 构造器校验四个接口的声明类", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败边界", PURPLE)
    y = rows_card(b, y, [
        ("无 @Intercepts / 只在父类", "PluginException（注解不继承）"),
        ("方法或参数类型写错", "PluginException：Could not find method"),
        ("自定义子接口实现", "getAllInterfaces 不命中→静默返回原 target"),
        ("非四接口方法", "Invocation 构造器抛 IllegalArgumentException"),
        ("XML 类不可用/无无参构造", "BuilderException（启动期解析失败）"),
        ("覆盖 plugin 返回错类型", "工厂强转时 ClassCastException"),
    ], color=PURPLE)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-plugin-chain.png", FIG_DIR / "web" / "fig1-plugin-chain.jpg")

    svg_path2 = Path("/tmp/mybatis-m5-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig3-plugin-flow.png", FIG_DIR / "web" / "fig3-plugin-flow.jpg")

    svg_path3 = Path("/tmp/mybatis-m5-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig2-signature-decision.png", FIG_DIR / "web" / "fig2-signature-decision.jpg")
