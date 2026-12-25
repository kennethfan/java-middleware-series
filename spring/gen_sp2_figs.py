#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP2 内容配图（手机版）：Bean 的完整生命周期。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-Bean生命周期-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · Bean 生命周期：create → populate → initialize → destroy",
                  "doGetBean · BPP · 销毁",
                  ["Spring Framework 6.2.19 · Java 17+ · Jakarta；BPP 可短路",
                   "doGetBean→createBean→doCreateBean→populate/initialize→销毁注册"])
    y = section(b, y, "① 入口与实例化", SPRING)
    y = step(b, y, "入口", "doGetBean：缓存/parent/dependsOn/scope", SPRING)
    y = step(b, y, "短路", "beforeInstantiation 非 null→afterInit 后返回", SPRING)
    y = step(b, y, "实例化", "createBeanInstance：supplier→factory→autowire→instantiate", SPRING)
    y = step(b, y, "包装", "BeanWrapperImpl；CGLIB；@Bean→factoryMethod", SPRING)
    y = step(b, y, "MBP", "applyMergedBeanDefinitionPostProcessors", SPRING)
    y = step(b, y, "early", "singleton+allowCircularReferences+创建中→addSingletonFactory", SPRING, arrow_next=False)

    y = section(b, y, "② 属性填充 populateBean", TEAL)
    y = step(b, y, "检查", "null/record；postProcessAfterInstantiation=false 跳过", TEAL)
    y = step(b, y, "自动", "XML autowire byName/byType；postProcessProperties", TEAL)
    y = step(b, y, "注入", "@Autowired/@Value/@Resource（SP3）；返回 null 跳过 apply", TEAL)
    y = step(b, y, "应用", "ValueResolver 解析 ref/inner/转换→BeanWrapper", TEAL, arrow_next=False)

    y = section(b, y, "③ 初始化 initializeBean", AMBER)
    y = step(b, y, "Aware", "BeanName/BeanClassLoader/BeanFactoryAware（仅 3 个）", AMBER)
    y = step(b, y, "BPP before", "ApplicationContextAwareProcessor；@PostConstruct", AMBER)
    y = step(b, y, "回调", "InitializingBean.afterPropertiesSet→自定义 initMethodNames", AMBER)
    y = step(b, y, "BPP after", "AOP 自动代理等；null 停链；synthetic 跳过", AMBER)
    y = step(b, y, "异常", "BeanCreationException；early ref/AOP raw 注入检查", AMBER, arrow_next=False)

    y = section(b, y, "④ 销毁", PURPLE)
    y = step(b, y, "注册", "仅非 prototype 且 requiresDestruction；singleton→Adapter", PURPLE)
    y = step(b, y, "推断", "默认 (inferred)；DisposableBean 跳过；ExecutorService shutdown", PURPLE)
    y = step(b, y, "执行", "DestructionAwareBPP→DisposableBean→AutoCloseable/custom", PURPLE)
    y = step(b, y, "异常", "只 warn 继续；Future 等待/reactive；可带 boolean 参数", PURPLE)
    y = step(b, y, "顺序", "destroySingletons 逆序 disposableBeans；依赖方先销毁", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ FactoryBean / 短路 / 6.2", TEAL)
    y = step(b, y, "FactoryBean", "getBean(name)=产品；getBean(&name)=本体；产品缓存", TEAL)
    y = step(b, y, "产品", "postProcessObjectFromFactoryBean→afterInitialization", TEAL)
    y = step(b, y, "短路", "beforeInstantiation 非 null：不 populate/Aware/init/销毁注册", TEAL)
    y = step(b, y, "BPP", "before/after null 停链；@Order 对 BPP 不生效", TEAL)
    y = step(b, y, "6.2", "initMethodNames/destroyMethodNames 数组；backgroundInit", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "prototype 不注册销毁；singleton/scope 才销毁",
        "默认 inferred；DisposableBean 跳过推断",
        "@PostConstruct 在 BPP before；早于 initMethod",
        "BPP null 停链；afterInstantiation=false 略过",
        "FactoryBean 产品/本体(&)；产品也 afterInit",
        "SP3：@Autowired 与依赖解析",
    ], color=SPRING)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次 getBean 的端到端生命周期",
                  "从入口到销毁注册的完整旅程",
                  ["输入：beanName + 合并定义；输出：初始化完成的对象",
                   "6.2.19 · 分叉：beforeInstantiation 短路 / 原型 / 异常"])
    y = section(b, y, "① 取得定义与实例化入口", SPRING)
    y = step(b, y, "doGetBean", "缓存命中→产品；否则合并定义+dependsOn+scope", SPRING)
    y = step(b, y, "短路判断", "beforeInstantiation 非 null→afterInitialization 后返回", SPRING)
    y = step(b, y, "doCreateBean", "createBeanInstance→Merged BPP→early exposure", SPRING, arrow_next=False)

    y = section(b, y, "② 属性填充与初始化", TEAL)
    y = step(b, y, "populateBean", "afterInstantiation→autowire→properties→apply", TEAL)
    y = step(b, y, "initializeBean", "Aware→BPP before→afterPropertiesSet→initMethod→BPP after", TEAL)
    y = step(b, y, "输出", "singletonObjects 成品；FactoryBean 经 getObject", TEAL, arrow_next=False)

    y = section(b, y, "③ 销毁注册与执行", AMBER)
    y = step(b, y, "销毁注册", "仅非 prototype 且 requiresDestruction→DisposableBeanAdapter", AMBER)
    y = step(b, y, "销毁执行", "逆序：DestructionAwareBPP→DisposableBean→close/custom", AMBER)
    y = step(b, y, "边界", "销毁异常 warn 后继续；prototype 需手动 destroy", AMBER, arrow_next=False)

    y = section(b, y, "④ 短路与失败出口", PURPLE)
    y = rows_card(b, y, [
        ("短路", "beforeInstantiation 非 null：跳过 populate/init/销毁注册"),
        ("原型", "每次创建、不注册销毁；同线程重入抛 BeanCurrentlyInCreation"),
        ("创建失败", "lambda 内 destroySingleton，清除提前暴露的半成品"),
        ("属性链开关", "afterInstantiation=false 跳过填充；properties=null 停链"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "生命周期顺序由 doCreateBean 固定：实例化→属性→初始化→销毁注册；",
        "每个阶段都留了 BPP 扩展点，返回 null/false 就是提前退出。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 生命周期状态、短路与销毁边界",
                  "状态推进 · 短路出口 · 失败边界",
                  ["状态：创建中 → 提前暴露 → 已初始化 → 销毁中",
                   "短路：beforeInstantiation / populate / init 三个出口",
                   "6.2.19 · 销毁顺序与异常策略"])
    y = section(b, y, "① 单例状态随创建推进", SPRING)
    y = step(b, y, "创建中", "markBeanAsCreated；加入 singletonsCurrentlyInCreation", SPRING)
    y = step(b, y, "提前暴露", "singleton+allowCircularReferences→注册 ObjectFactory", SPRING)
    y = step(b, y, "属性填充", "populateBean；null/record 或开关关闭时跳过", SPRING)
    y = step(b, y, "初始化中", "Aware→BPP before→afterPropertiesSet→initMethod→BPP after", SPRING)
    y = step(b, y, "可用", "singletonObjects 成品；afterInitialization 可返回代理", SPRING)
    y = step(b, y, "销毁中", "disposableBeans 逆序；BPP→DisposableBean→close", SPRING, arrow_next=False)

    y = section(b, y, "② 短路出口：从哪一步提前返回", TEAL)
    y = rows_card(b, y, [
        ("beforeInstantiation", "非 null→只跑 afterInitialization；不 populate/不注册销毁"),
        ("afterInstantiation", "返回 false→跳过属性填充；仍继续初始化"),
        ("postProcessProperties", "返回 null→跳过 applyPropertyValues；后续属性处理器停止"),
        ("BPP before/after", "返回 null→停止对应链，保留上一个非 null 结果"),
    ], color=TEAL)

    y = section(b, y, "③ 销毁、失败与默认值", AMBER)
    y = rows_card(b, y, [
        ("创建失败", "lambda 内 destroySingleton，清掉提前暴露的半成品"),
        ("prototype", "每次创建、不注册销毁；同一线程重入抛 BeanCurrentlyInCreation"),
        ("销毁异常", "DisposableBean/AutoCloseable/自定义方法异常 warn 后继续"),
        ("生命周期钩子", "@PostConstruct 依赖 jakarta 注解；@PreDestroy 在销毁前"),
        ("销毁推断", "DisposableBean 跳过；ExecutorService 优先 shutdown/自定义 close"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "注册销毁≠会执行：prototype 手动清理，JVM 需关闭钩子；",
        "三个短路出口的返回值语义不同，写 BPP 时先想清楚要阻断哪条链。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-lifecycle.png", FIG_DIR / "web" / "fig1-lifecycle.jpg")

    svg_path2 = Path("/tmp/spring-sp2-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-lifecycle-flow.png", FIG_DIR / "web" / "fig2-lifecycle-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp2-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-lifecycle-boundary.png", FIG_DIR / "web" / "fig3-lifecycle-boundary.jpg")
