#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP3 内容配图（手机版）：@Autowired 依赖注入。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次 @Autowired 注入的端到端流程",
                  "注入点 → 解析 → 候选 → 实例",
                  ["输入：字段/方法/构造器参数 + 注解；输出：值或异常",
                   "6.2.19 · 构造器在实例化阶段，字段/方法在属性填充阶段"])
    y = section(b, y, "① 发现注入点", SPRING)
    y = step(b, y, "元数据", "postProcessMergedBeanDefinition 扫字段/方法", SPRING)
    y = step(b, y, "构造器", "determineCandidateConstructors 在 createBeanInstance", SPRING)
    y = step(b, y, "登记", "InjectionMetadata.checkConfigMembers 防重复注入", SPRING, arrow_next=False)

    y = section(b, y, "② 解析依赖", TEAL)
    y = step(b, y, "特殊形态", "Optional/ObjectFactory/ObjectProvider/@Lazy 先分派", TEAL)
    y = step(b, y, "doResolve", "shortcut→@Value→名字→多值→候选→唯一化→getBean", TEAL)
    y = step(b, y, "构造器", "ConstructorResolver.autowireConstructor 解析参数", TEAL, arrow_next=False)

    y = section(b, y, "③ 注入与输出", AMBER)
    y = step(b, y, "字段/方法", "postProcessProperties→metadata.inject→反射写入", AMBER)
    y = step(b, y, "输出", "值或代理；单候选缓存 ShortcutDependencyDescriptor", AMBER)
    y = step(b, y, "异常", "required 缺失→UnsatisfiedDependencyException", AMBER, arrow_next=False)

    y = section(b, y, "④ 分叉与边界", PURPLE)
    y = rows_card(b, y, [
        ("只写 @Value", "Step 2 先求值，不再查 Bean；空/转换失败在 cause 链"),
        ("多值", "List/Map/数组按 beanName 收集；Map key 必须 String"),
        ("多候选", "按图 3 顺序唯一化；仍无解抛 NoUniqueBeanDefinition"),
        ("构造器循环", "通常无解，@Lazy 参数可打断（SP4）"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "顺序：构造器注入在实例化阶段；字段/方法注入在 populateBean；",
        "字段/方法注入早于 @PostConstruct 与 afterPropertiesSet。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 候选唯一化、优先级与失败边界",
                  "多候选怎么选：确定性顺序",
                  ["顺序：Primary→名字→Qualifier→Priority→defaultCandidate",
                   "6.2.19 · 空候选/多候选/类型不符的出口"])
    y = section(b, y, "① 候选从哪里来", SPRING)
    y = step(b, y, "来源", "按类型查当前与祖先工厂 + resolvableDependencies", SPRING)
    y = step(b, y, "过滤", "isAutowireCandidate：类型/泛型/qualifier/defaultCandidate", SPRING)
    y = step(b, y, "fallback", "首轮为空→forFallbackMatch；集合还要求名字/qualifier", SPRING)
    y = step(b, y, "self", "默认排除自身；无结果且非多值时最后允许 self", SPRING, arrow_next=False)

    y = section(b, y, "② 唯一化顺序：命中即返回", TEAL)
    y = step(b, y, "Primary", "唯一 primary；同级多个抛异常；本地优先于父", TEAL)
    y = step(b, y, "名字/别名", "字段名/参数名匹配 beanName/alias", TEAL)
    y = step(b, y, "Qualifier", "qualifier 元数据先，value 回退 beanName/alias", TEAL)
    y = step(b, y, "@Priority", "数值最小优先；并列最高抛异常", TEAL)
    y = step(b, y, "defaultCandidate", "唯一默认候选；否则 resolvableDependencies", TEAL)
    y = step(b, y, "无解", "NoUniqueBeanDefinitionException；集合可空返回 null", TEAL, arrow_next=False)

    y = section(b, y, "③ 多值、空值与失败", AMBER)
    y = rows_card(b, y, [
        ("数组/List/Set", "收集所有候选；按 @Order/@Priority 排序"),
        ("Map<String,V>", "key 必须 String；key=beanName；value=实例"),
        ("空集合", "普通注入点 required 抛异常；构造器 fallback 给空"),
        ("类型不符", "BeanNotOfRequiredTypeException（代理/FactoryBean）"),
        ("构造器参数", "ConstructorDependencyDescriptor 不走名字快捷查找"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "注意：@Order 不能替多候选选唯一；@Fallback 只在无普通候选时生效；",
        "@Autowired(required=false) 只影响 required 判断，不等于找得到。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-autowired.png", FIG_DIR / "web" / "fig1-autowired.jpg")

    svg_path2 = Path("/tmp/spring-sp3-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-injection-flow.png", FIG_DIR / "web" / "fig2-injection-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp3-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-candidate-decision.png", FIG_DIR / "web" / "fig3-candidate-decision.jpg")
