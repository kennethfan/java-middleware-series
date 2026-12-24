#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP2 内容配图（手机版）：Bean 的完整生命周期。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-lifecycle.png", FIG_DIR / "web" / "fig1-lifecycle.jpg")
