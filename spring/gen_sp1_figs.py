#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP1 内容配图（手机版）：IoC 容器与 BeanDefinition。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-IoC容器与BeanDefinition-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · IoC 容器与 BeanDefinition：定义→注册→refresh",
                  "BeanFactory · BeanDefinition · refresh",
                  ["6.2.19 · Java 17+ · Jakarta EE；定义→注册→合并→refresh",
                   "BeanDefinition 是元数据；注册≠实例化"])
    y = section(b, y, "① 容器与元数据", SPRING)
    y = step(b, y, "BeanFactory", "getBean/containsBean/isSingleton/getType；& FactoryBean", SPRING)
    y = step(b, y, "ApplicationContext", "Listable/Hierarchical + Environment/MessageSource/Event", SPRING)
    y = step(b, y, "DefaultListable", "beanDefinitionMap/names；BeanDefinitionRegistry", SPRING)
    y = step(b, y, "BeanDefinition", "class/scope/lazy/autowire/factory/init/role/qualifiers", SPRING)
    y = step(b, y, "实现", "Generic/Annotated/Scanned/Root/ConfigurationClass", SPRING)
    y = step(b, y, "合并", "getMergedBeanDefinition：parent→Root；空→singleton", SPRING, arrow_next=False)

    y = section(b, y, "② 注册与覆盖", TEAL)
    y = step(b, y, "register", "validate→覆盖判定→map/names→resetBeanDefinition", TEAL)
    y = step(b, y, "覆盖", "allowBeanDefinitionOverriding 默认 true；Boot 常关", TEAL)
    y = step(b, y, "FactoryBean", "& 前缀；registerSingleton 不进 definitionMap", TEAL, arrow_next=False)

    y = section(b, y, "③ XML 加载", AMBER)
    y = step(b, y, "入口", "XmlBeanDefinitionReader→Document→DocumentReader", AMBER)
    y = step(b, y, "解析", "parseBeanDefinitions；default/custom namespace", AMBER)
    y = step(b, y, "定义", "parseBeanDefinitionElement → GenericBeanDefinition", AMBER)
    y = step(b, y, "属性", "id/name/class/parent/scope…；property/constructor-arg", AMBER)
    y = step(b, y, "注册", "BeanDefinitionHolder + aliases → registerBeanDefinition", AMBER, arrow_next=False)

    y = section(b, y, "④ 注解与扫描", PURPLE)
    y = step(b, y, "Context", "AnnotationConfigApplicationContext：reader+scanner", PURPLE)
    y = step(b, y, "Reader", "register→AnnotatedGenericBeanDefinition；注册注解处理器", PURPLE)
    y = step(b, y, "注册", "ConditionEvaluator→@Scope→beanName→common→proxy", PURPLE)
    y = step(b, y, "Scan", "findCandidateComponents；@Component 元注解；ScannedDef", PURPLE)
    y = step(b, y, "命名", "显式注解值→短类名首字母小写；@Bean 方法名", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ @Configuration 与 @Bean", SPRING)
    y = step(b, y, "判定", "full=@Configuration(默认 proxyBeanMethods=true)；lite=...", SPRING)
    y = step(b, y, "处理", "ConfigurationClassPostProcessor（BDRPP/PriorityOrdered）", SPRING)
    y = step(b, y, "解析", "ConfigurationClassParser：@ComponentScan/@Import/@Bean", SPRING)
    y = step(b, y, "读取", "@Bean→ConfigurationClassBeanDefinition（factoryBeanName）", SPRING)
    y = step(b, y, "增强", "Enhancer CGLIB；BeanMethodInterceptor；失败提示 lite", SPRING)
    y = step(b, y, "6.2", "无实例 @Bean 的 full 降级 lite；backgroundInit", SPRING, arrow_next=False)

    y = section(b, y, "⑥ refresh 启动模板", TEAL)
    y = step(b, y, "顺序", "prepareRefresh→obtainFreshBeanFactory→prepareBeanFactory", TEAL)
    y = step(b, y, "定义", "invokeBeanFactoryPostProcessors：BDRPP 先→BFPP", TEAL)
    y = step(b, y, "后置", "registerBeanPostProcessors→MessageSource/Event", TEAL)
    y = step(b, y, "实例化", "finishBeanFactoryInitialization：freeze→preInstantiate", TEAL)
    y = step(b, y, "结束", "finishRefresh：LifecycleProcessor→ContextRefreshedEvent", TEAL)
    y = step(b, y, "失败", "destroyBeans/cancelRefresh；上下文不可复用", TEAL, arrow_next=False)

    y = section(b, y, "⑦ 易错与边界", SPRING)
    y = card(b, y, [
        "BeanDefinition 不是实例；注册≠实例化",
        "allowOverriding 默认 true；覆盖 reset+destroySingleton",
        "@Configuration 默认 full→CGLIB；lite 不代理",
        "refresh 后手工 register/BFPP 不会重跑",
        "条件/同名冲突先看 ConditionEvaluator/checkCandidate",
        "SP2：Bean 生命周期与实例化",
    ], color=SPRING)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ioc-definition.png", FIG_DIR / "web" / "fig1-ioc-definition.jpg")
