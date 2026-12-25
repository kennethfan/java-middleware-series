#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP6 内容配图（手机版）：AOP 拦截器链。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-AOP拦截器链-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · AOP 拦截器链：构建、适配、递归 proceed 与 AspectJ 语义",
                  "拦截器链与 Advice 执行",
                  ["Spring 6.2.19 · DefaultAdvisorChainFactory · ReflectiveMethodInvocation",
                   "链构建 → 适配器 → 递归执行 → AspectJ 参数绑定"])
    y = section(b, y, "① 链构建", SPRING)
    y = step(b, y, "入口", "getInterceptorsAndDynamic...(method,targetClass)", SPRING)
    y = step(b, y, "缓存", "AdvisedSupport：methodCache；adviceChanged 清", SPRING)
    y = step(b, y, "工厂", "ChainFactory：ClassFilter + mm.matches", SPRING)
    y = step(b, y, "静态", "静态匹配→MethodInterceptor 直接入链", SPRING)
    y = step(b, y, "动态", "isRuntime→InterceptorAndDynamicMethodMatcher", SPRING)
    y = step(b, y, "空链", "空链→代理直接反射目标；不建 invocation", SPRING, arrow_next=False)

    y = section(b, y, "② 适配器", TEAL)
    y = step(b, y, "注册", "GlobalAdvisorAdapterRegistry→DefaultAdvisorAdapterRegistry", TEAL)
    y = step(b, y, "默认", "MethodBefore/AfterReturning/Throws 三 adapter", TEAL)
    y = step(b, y, "规则", "MethodInterceptor 直接；否则 UnknownAdviceType", TEAL)
    y = step(b, y, "Before", "MethodBeforeAdviceInterceptor：before→proceed", TEAL)
    y = step(b, y, "After", "AfterReturningAdviceInterceptor：proceed→after→返回", TEAL)
    y = step(b, y, "Throws", "ThrowsAdviceInterceptor：捕获→查 handler→必重抛", TEAL, arrow_next=False)

    y = section(b, y, "③ ReflectiveMethodInvocation", AMBER)
    y = step(b, y, "结构", "proxy/target/method/args/chain/index=-1", AMBER)
    y = step(b, y, "proceed", "index==size-1→invokeJoinpoint；每次 ++index", AMBER)
    y = step(b, y, "动态", "动态匹配 false→递归跳过一个 interceptor", AMBER)
    y = step(b, y, "克隆", "invocableClone：共享 chain/attrs；独立 index/args", AMBER)
    y = step(b, y, "pjp", "ProceedingJoinPoint.proceed()→invocableClone().proceed()", AMBER)
    y = step(b, y, "顺序", "进入正序、退出逆序；异常反向传播", AMBER, arrow_next=False)

    y = section(b, y, "④ AspectJ Advice 语义", PURPLE)
    y = step(b, y, "绑定", "JoinPoint/ProceedingJoinPoint + 切点参数 + ret/throw", PURPLE)
    y = step(b, y, "匹配", "AspectJExpressionPointcut→JoinPointMatch（userAttr）", PURPLE)
    y = step(b, y, "Before/After", "@Before 阻止目标；@After finally 必执行", PURPLE)
    y = step(b, y, "Around", "@Around：pjp.proceed() 0/多次；可吞异常/改返回", PURPLE)
    y = step(b, y, "AfterRet/T", "@AfterReturning 仅正常/returning 过滤；@AfterThrowing 重抛", PURPLE)
    y = step(b, y, "Expose", "AspectJProxyUtils 将 ExposeInterceptor 插链头", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 顺序与边界", TEAL)
    y = step(b, y, "顺序", "advisor 排序（@Order/AspectJPrecedence）", TEAL)
    y = step(b, y, "@After", "finally 最后执行；AfterRet/T 互斥", TEAL)
    y = step(b, y, "Expose", "order=HIGHEST+1；更高优先级会抢前", TEAL)
    y = step(b, y, "线程", "ThreadLocal 不跨线程；异步需手动传参", TEAL)
    y = step(b, y, "CGLIB", "6.2 JDK/CGLIB 共用 ReflectiveMethodInvocation", TEAL)
    y = step(b, y, "事务", "SP7：TransactionInterceptor 同为拦截器", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "空链不建 MethodInvocation；代理直接反射",
        "@Before 抛异常阻止目标；@After 必执行",
        "@AfterReturning 不能改返回值；@AfterThrowing 必重抛",
        "只有 @Around/MethodInterceptor 能吞异常/改返回",
        "pjp.proceed() 多次会让目标执行多次",
        "缺 ExposeInvocationInterceptor→currentJoinPoint 失败",
    ], color=SPRING)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次代理方法调用的端到端链路",
                  "入口 → 取链 → 递归执行 → 返回",
                  ["输入：代理 + Method + 实参；输出：返回值或异常",
                   "6.2.19 · 空链直调；动态切点在调用时匹配"])
    y = section(b, y, "① 代理入口与取链", SPRING)
    y = step(b, y, "invoke", "JDK invoke / CGLIB intercept：处理代理方法、exposeProxy", SPRING)
    y = step(b, y, "getChain", "AdvisedSupport：methodCache 命中即返回", SPRING)
    y = step(b, y, "empty", "空链→invokeJoinpointUsingReflection，不建 MethodInvocation", SPRING, arrow_next=False)

    y = section(b, y, "② 构建拦截器链", TEAL)
    y = step(b, y, "factory", "DefaultAdvisorChainFactory：按 advisors 顺序遍历", TEAL)
    y = step(b, y, "filter", "preFiltered/ClassFilter→MethodMatcher.matches", TEAL)
    y = step(b, y, "adapt", "registry.getInterceptors→MethodInterceptor", TEAL)
    y = step(b, y, "dynamic", "mm.isRuntime→InterceptorAndDynamicMethodMatcher", TEAL, arrow_next=False)

    y = section(b, y, "③ 递归执行与返回", AMBER)
    y = step(b, y, "proceed", "index=-1；到 size-1 时 invokeJoinpoint", AMBER)
    y = step(b, y, "interceptor", "MethodInterceptor.invoke(this)；动态元素失败则跳过", AMBER)
    y = step(b, y, "around", "Around 可 invocableClone().proceed() 多次", AMBER)
    y = step(b, y, "output", "返回值/异常沿栈反向；After 在 finally", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与边界", PURPLE)
    y = rows_card(b, y, [
        ("动态切点", "每次调用按实参匹配；失败跳过该层"),
        ("异常", "AfterThrowing/ThrowsAdvice 处理后必须重抛"),
        ("primitive null", "Around 返回 null→AopInvocationException"),
        ("Expose", "JoinPoint 需要 ExposeInvocationInterceptor 在链前部"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "顺序：Advisor 排序决定进入顺序，退出逆序；空链不建 MethodInvocation。",
        "链按方法缓存，Advisor 变化后 adviceChanged 清理。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 五类 Advice 的执行时机与返回值/异常边界",
                  "五类 Advice 的时机与边界",
                  ["路径：进入→前置→目标→正常返回/异常→退出",
                   "6.2.19 · 只有 Around/MethodInterceptor 能吞异常或改返回值"])
    y = section(b, y, "① 进入与目标", SPRING)
    y = step(b, y, "Before", "目标前执行；抛异常则目标不执行", SPRING)
    y = step(b, y, "Around", "决定是否 proceed；可改参/返回值/吞异常", SPRING)
    y = step(b, y, "目标", "invokeJoinpoint 反射调用 raw target", SPRING, arrow_next=False)

    y = section(b, y, "② 退出阶段", TEAL)
    y = step(b, y, "AfterReturning", "仅正常返回；按 returning 过滤；不能改返回值", TEAL)
    y = step(b, y, "AfterThrowing", "仅匹配 throwing；处理后必须重抛", TEAL)
    y = step(b, y, "After", "finally：正常/异常都执行；异常可能覆盖原异常", TEAL, arrow_next=False)

    y = section(b, y, "③ 边界与特殊规则", AMBER)
    y = rows_card(b, y, [
        ("ThrowsAdvice", "按异常继承链找 handler；仍必须重抛"),
        ("returning=null", "Object+void 仍调用；其余按返回类型判断"),
        ("Around 多次", "invocableClone 独立 index；目标会执行多次"),
        ("JoinPoint", "getThis=proxy；getTarget=raw target"),
        ("线程", "Expose/AopContext 是 ThreadLocal，不跨线程"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "只有 Around/MethodInterceptor 能吞异常、改返回值；",
        "AfterReturning 只观察，AfterThrowing 不能吞异常。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-chain.png", FIG_DIR / "web" / "fig1-chain.jpg")

    svg_path2 = Path("/tmp/spring-sp6-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-chain-flow.png", FIG_DIR / "web" / "fig2-chain-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp6-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-advice-boundary.png", FIG_DIR / "web" / "fig3-advice-boundary.jpg")
