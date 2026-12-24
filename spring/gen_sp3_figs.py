#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP3 内容配图（手机版）：@Autowired 依赖注入。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-Autowired依赖注入-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · @Autowired：发现 → 解析依赖 → 候选唯一化",
                  "AutowiredBPP · resolveDependency",
                  ["Spring 6.2.19 · Java 17+ · Jakarta；构造器 / 字段 / 方法",
                   "元数据发现 → 构造器/字段/方法注入 → 多值/@Value → 候选排序"])
    y = section(b, y, "① AABPP 元数据与注入", SPRING)
    y = step(b, y, "类型", "@Autowired/@Value + 可用 @Inject；PriorityOrdered", SPRING)
    y = step(b, y, "发现", "postProcessMergedBeanDefinition→InjectionMetadata", SPRING)
    y = step(b, y, "注入", "postProcessProperties→metadata.inject；value 非 null set", SPRING)
    y = step(b, y, "方法", "AutowiredMethodElement：null+非 required/非 Optional→跳过", SPRING)
    y = step(b, y, "required", "determineRequiredStatus；Optional/@Nullable 再判 false", SPRING)
    y = step(b, y, "缓存", "ShortcutDependencyDescriptor；registerDependentBeans", SPRING, arrow_next=False)

    y = section(b, y, "② 构造器注入", TEAL)
    y = step(b, y, "候选", "determineCandidateConstructors：多 required 报错；默认 ctor", TEAL)
    y = step(b, y, "隐式", "无注解单有参 ctor 也候选；Kotlin primary；无候选 null", TEAL)
    y = step(b, y, "解析", "autowireConstructor→createArgumentArray→resolveArgument", TEAL)
    y = step(b, y, "fallback", "单一构造器/工厂方法：NoSuch→空数组/Collection/Map", TEAL)
    y = step(b, y, "选择", "sortConstructors；typeDiffWeight；lenient=true", TEAL)
    y = step(b, y, "@Bean", "@Bean 方法参数同样走 createArgumentArray", TEAL, arrow_next=False)

    y = section(b, y, "③ resolveDependency 六步", AMBER)
    y = step(b, y, "特殊", "Optional→createOptional；ObjectProvider/ObjectFactory→句柄", AMBER)
    y = step(b, y, "Provider", "jakarta.inject.Provider→Jsr330Factory；@Lazy→ProxyFactory", AMBER)
    y = step(b, y, "Step1/2", "resolveShortcut；@Value：${}→SpEL #{}→convert", AMBER)
    y = step(b, y, "Step3", "usesStandardLookup：依赖名/qualifier 名→getBean", AMBER)
    y = step(b, y, "Step4", "resolveMultipleBeans；findAutowireCandidates", AMBER)
    y = step(b, y, "Step5/6", "determineAutowireCandidate；Class→getBean；类型检查", AMBER, arrow_next=False)

    y = section(b, y, "④ 多值注入与 @Value", PURPLE)
    y = step(b, y, "多值", "Stream/数组/Collection/Set/List/Map<String,V>；List 排序", PURPLE)
    y = step(b, y, "Map", "key 必须 String；key=beanName；@Qualifier 逐候选过滤", PURPLE)
    y = step(b, y, "空集合", "required 无候选→NoSuchBeanDefinition；需 Optional", PURPLE)
    y = step(b, y, "Multi", "MultiElementDescriptor 立即解析候选；否则只存 Class", PURPLE)
    y = step(b, y, "@Value", "Value 注解→${key:default}/SpEL #{}；存在时不查 bean", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 候选与优先级", TEAL)
    y = step(b, y, "候选", "ancestors+resolvable；排除 self；fallback pass；self 最后", TEAL)
    y = step(b, y, "顺序", "Primary→name→Qualifier→@Priority→defaultCandidate", TEAL)
    y = step(b, y, "Primary", "多个 primary→本地优先父，否则 NoUnique", TEAL)
    y = step(b, y, "Priority", "最高优先级值最小；并列最高抛 NoUnique", TEAL)
    y = step(b, y, "Fallback", "fallback 6.2；defaultCandidate=false 仅无 qualifier", TEAL)
    y = step(b, y, "Qualifier", "属性匹配+meta；@Qualifier value 回退 beanName/alias", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "required=false 字段不 set；方法跳过；Optional 给 empty",
        "List/Map 无候选 required 抛异常；Map key 非 String 不多值",
        "字段/参数名命中 beanName 先于 @Priority",
        "@Lazy 注入点是代理；bean 上 @Lazy 是 lazyInit",
        "@Resource 由 CommonAnnotationBPP；@Inject 无 required",
        "SP4：循环依赖与三级缓存",
    ], color=SPRING)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-autowired.png", FIG_DIR / "web" / "fig1-autowired.jpg")
