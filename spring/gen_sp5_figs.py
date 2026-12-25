#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP5 内容配图（手机版）：AOP 代理与 Advisor 匹配。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次 AOP 代理创建的端到端流程",
                  "定义 → 匹配 Advisor → 生成代理",
                  ["输入：Bean 实例 + 容器 Advisor；输出：原 Bean 或代理",
                   "6.2.19 · 自动代理器三个 BPP 时点：before/early/after"])
    y = section(b, y, "① 开启与注册自动代理器", SPRING)
    y = step(b, y, "@Enable", "AspectJAutoProxyRegistrar→AopConfigUtils", SPRING)
    y = step(b, y, "internal", "internalAutoProxyCreator：Infra→AspectJAware→Annotation", SPRING)
    y = step(b, y, "属性", "proxyTargetClass/exposeProxy 写入 BeanDefinition", SPRING, arrow_next=False)

    y = section(b, y, "② 三个 BPP 时点", TEAL)
    y = step(b, y, "beforeInit", "自定义 TargetSource→直接生成代理；否则 null", TEAL)
    y = step(b, y, "earlyRef", "循环依赖提前暴露：写 marker→wrapIfNecessary", TEAL)
    y = step(b, y, "afterInit", "marker 不一致才 wrap；否则沿用提前代理", TEAL, arrow_next=False)

    y = section(b, y, "③ 是否代理与创建", AMBER)
    y = step(b, y, "跳过", "targetSourced/advised FALSE/基础设施/@Aspect/shouldSkip", AMBER)
    y = step(b, y, "匹配", "findEligibleAdvisors：候选→canApply→extend→sort", AMBER)
    y = step(b, y, "无匹配", "DO_NOT_PROXY→advised FALSE→返回原 Bean", AMBER)
    y = step(b, y, "有匹配", "createProxy：ProxyFactory→JDK/CGLIB→proxyTypes", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与边界", PURPLE)
    y = rows_card(b, y, [
        ("自调用", "this 是 raw target，不经过代理"),
        ("无接口", "evaluateProxyInterfaces 无合理接口→强制 CGLIB"),
        ("frozen", "再加 Advisor→AopConfigException"),
        ("@Around", "不调 proceed() 会吞目标方法；@After 仍在 finally"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "顺序：Advisor 类级匹配通过后才建代理；方法级匹配在调用时决定是否进链。",
        "正常在 afterInitialization；循环依赖时在 getEarlyBeanReference。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 代理类型选择、跳过条件与生效边界",
                  "JDK 还是 CGLIB：决策与边界",
                  ["决策：proxyTargetClass/无用户接口→看目标类型；否则 JDK",
                   "6.2.19 · 跳过、自调用、final、frozen 的失败与边界"])
    y = section(b, y, "① 选择代理类型的步骤", SPRING)
    y = step(b, y, "入口", "DefaultAopProxyFactory.createAopProxy(config)", SPRING)
    y = step(b, y, "条件", "optimize||proxyTargetClass||!hasUserSuppliedInterfaces", SPRING)
    y = step(b, y, "不成立", "JdkDynamicAopProxy（接口代理）", SPRING)
    y = step(b, y, "成立", "target 为 null/接口/JDK Proxy/lambda→JDK；否则 CGLIB", SPRING)
    y = step(b, y, "无目标", "targetClass==null 且无接口→AopConfigException", SPRING, arrow_next=False)

    y = section(b, y, "② 哪些 Bean 直接跳过", TEAL)
    y = rows_card(b, y, [
        ("基础设施类", "Advice/Pointcut/Advisor/AopInfrastructureBean"),
        ("aspect 自身", "@Aspect 类不进入代理；shouldSkip 跳过"),
        ("无需代理", "findEligibleAdvisors 空→DO_NOT_PROXY→缓存 FALSE"),
        ("自定义 TargetSource", "beforeInstantiation 直接返回代理"),
    ], color=TEAL)

    y = section(b, y, "③ 生效边界与失败", AMBER)
    y = rows_card(b, y, [
        ("自调用", "this 是 raw target，不经过代理（@Transactional 失效）"),
        ("final/private/static", "CGLIB 无法覆写；构造器内调用不拦截"),
        ("JDK 接口", "只代理接口方法；按实现类注入失败"),
        ("frozen", "再修改 Advisor→AopConfigException"),
        ("AopContext", "currentProxy 需 exposeProxy=true"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "前提：AOP 只拦截经代理的外部方法调用；",
        "接口/类选择是代理方式，不是功能开关；自调用永远绕过代理。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-aop-proxy.png", FIG_DIR / "web" / "fig1-aop-proxy.jpg")

    svg_path2 = Path("/tmp/spring-sp5-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-proxy-flow.png", FIG_DIR / "web" / "fig2-proxy-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp5-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-proxy-decision.png", FIG_DIR / "web" / "fig3-proxy-decision.jpg")
