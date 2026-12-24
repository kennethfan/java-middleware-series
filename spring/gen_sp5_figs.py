#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP5 内容配图（手机版）：AOP 代理与 Advisor 匹配。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-AOP代理-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · AOP 代理：注册、创建、Advisor 匹配与 JDK/CGLIB",
                  "AOP 代理与 Advisor 匹配",
                  ["Spring 6.2.19 · @EnableAspectJAutoProxy · ProxyFactory",
                   "代理创建 → Advisor 匹配 → JDK/CGLIB；SP6 讲拦截器链"])
    y = section(b, y, "① 开启与注册", SPRING)
    y = step(b, y, "注解", "@EnableAspectJAutoProxy→AspectJAutoProxyRegistrar", SPRING)
    y = step(b, y, "注册", "AopConfigUtils：internalAutoProxyCreator", SPRING)
    y = step(b, y, "升级", "Infrastructure→AspectJAware→AnnotationAware", SPRING)
    y = step(b, y, "属性", "proxyTargetClass=false；exposeProxy=false", SPRING)
    y = step(b, y, "Boot", "默认 proxy-target-class=true（CGLIB）", SPRING, arrow_next=False)

    y = section(b, y, "② AbstractAutoProxyCreator", TEAL)
    y = step(b, y, "时机", "Before/AfterInstantiation；getEarlyBeanReference", TEAL)
    y = step(b, y, "短路", "自定义 TargetSource→createProxy；否则 null", TEAL)
    y = step(b, y, "wrap", "infrastructure/shouldSkip→raw；DO_NOT_PROXY→raw", TEAL)
    y = step(b, y, "构建", "ProxyFactory.copyFrom；evaluateProxyInterfaces", TEAL)
    y = step(b, y, "规则", "有合理接口→JDK；否则 setProxyTargetClass", TEAL)
    y = step(b, y, "缓存", "proxyTypes/advisedBeans/earlyBeanReferences", TEAL, arrow_next=False)

    y = section(b, y, "③ Advisor 匹配", AMBER)
    y = step(b, y, "来源", "findAdvisorBeans + @Aspect；Infra 只 ROLE_INFRA", AMBER)
    y = step(b, y, "过滤", "findEligibleAdvisors→findAdvisorsThatCanApply", AMBER)
    y = step(b, y, "canApply", "ClassFilter→MethodMatcher.TRUE→方法匹配", AMBER)
    y = step(b, y, "扩展", "AspectJ：ExposeInvocationInterceptor；偏序排序", AMBER)
    y = step(b, y, "切面", "builder 扫 beanName；@Aspect→Advisor", AMBER)
    y = step(b, y, "advice", "Around→Before→After→AfterRet→AfterThrow", AMBER, arrow_next=False)

    y = section(b, y, "④ JDK/CGLIB 代理", PURPLE)
    y = step(b, y, "选择", "optimize/proxyTargetClass/无接口→按 targetClass", PURPLE)
    y = step(b, y, "JDK", "接口/JDK Proxy/lambda→JdkDynamicAopProxy", PURPLE)
    y = step(b, y, "CGLIB", "否则 ObjenesisCglibAopProxy（子类）", PURPLE)
    y = step(b, y, "默认", "ProxyFactory 默认 false；无合理接口仍 CGLIB", PURPLE)
    y = step(b, y, "限制", "final 类/final/private/static 方法不拦；构造器不拦", PURPLE)
    y = step(b, y, "调用", "chain→ReflectiveMethodInvocation；空链反射", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 边界与排障", TEAL)
    y = step(b, y, "自调用", "this 调用不走代理；@Transactional 自调用失效", TEAL)
    y = step(b, y, "AopContext", "currentProxy 需 exposeProxy=true", TEAL)
    y = step(b, y, "注入", "JDK 按接口注入；CGLIB 可按实现类", TEAL)
    y = step(b, y, "aspect", "aspect 是 bean；需 aspectjweaver；per-target 非单例", TEAL)
    y = step(b, y, "环绕", "@Around 必须 proceed()；@After 最后执行", TEAL)
    y = step(b, y, "异常", "AopConfigException：final/不可见/frozen", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "@EnableAspectJAutoProxy 默认 JDK；Boot 默认 CGLIB",
        "有合理接口→JDK；无接口→CGLIB；接口目标仍 JDK",
        "this 自调用/private/final/static/构造器不拦",
        "aspect 被排除自动代理；需 bean+aspectjweaver",
        "JDK 只接口方法；按实现类注入失败",
        "SP6：拦截器链与 ReflectiveMethodInvocation",
    ], color=SPRING)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-aop-proxy.png", FIG_DIR / "web" / "fig1-aop-proxy.jpg")
