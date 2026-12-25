#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP10 内容配图（手机版）：Spring Boot 自动配置。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-Boot自动配置-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · Boot 自动配置：入口 → .imports → 条件 → 绑定 → 案例",
                  "Spring Boot 自动配置",
                  ["Spring Boot 3.5.15 · Spring 6.2.19 · @EnableAutoConfiguration",
                   "候选过滤/排序 → 条件装配 → ConfigurationProperties → 自动配置案例"])
    y = section(b, y, "① 入口与元注解", SPRING)
    y = step(b, y, "入口", "@SpringBootApplication=SpringBootConfiguration+EnableAuto+Scan", SPRING)
    y = step(b, y, "根包", "@AutoConfigurationPackage；AutoConfigurationExcludeFilter", SPRING)
    y = step(b, y, "选择器", "ImportSelector：DeferredImportSelector，LOWEST-1", SPRING)
    y = step(b, y, "用户优先", "用户配置先解析；自动配置后解析；MissingBean 才成立", SPRING)
    y = step(b, y, "开关", "spring.boot.enableautoconfiguration；exclude/excludeName", SPRING)
    y = step(b, y, "元注解", "@AutoConfiguration：@Configuration(lite)+Before/After", SPRING, arrow_next=False)

    y = section(b, y, "② 候选、过滤与排序", TEAL)
    y = step(b, y, "来源", ".imports：META-INF/spring/...AutoConfiguration.imports", TEAL)
    y = step(b, y, "装载", "ImportCandidates.load；空→Assert 报错", TEAL)
    y = step(b, y, "排除", "去重 + exclude/excludeName/spring.autoconfigure.exclude", TEAL)
    y = step(b, y, "校验", "checkExcludedClasses：非候选类抛异常", TEAL)
    y = step(b, y, "预过滤", "AutoConfigurationImportFilter+metadata；batch match", TEAL)
    y = step(b, y, "排序", "字母序→@AutoConfigureOrder→Before/After；循环报错", TEAL, arrow_next=False)

    y = section(b, y, "③ 条件装配", AMBER)
    y = step(b, y, "基类", "SpringBootCondition→ConditionOutcome/ConditionMessage", AMBER)
    y = step(b, y, "类", "OnClass：value/name 全在；MissingClass 全缺", AMBER)
    y = step(b, y, "Bean", "OnBean：type/annotation/name；search=ALL", AMBER)
    y = step(b, y, "缺失", "OnMissingBean+ignored；OnSingleCandidate（单/唯一 primary）", AMBER)
    y = step(b, y, "属性", "OnProperty：精确 key、非 relaxed、havingValue、matchIfMissing", AMBER)
    y = step(b, y, "Web/报告", "OnWebApplication；ConditionEvaluationReport（--debug）", AMBER, arrow_next=False)

    y = section(b, y, "④ ConfigurationProperties 绑定", PURPLE)
    y = step(b, y, "注册", "EnableConfigProperties/Scan；排除 @Component", PURPLE)
    y = step(b, y, "后处理", "BindingPostProcessor：PriorityOrdered，HIGHEST+1", PURPLE)
    y = step(b, y, "Binder", "Binder：relaxed、placeholder、ConversionService", PURPLE)
    y = step(b, y, "构造", "单有参构造器隐式；ConstructorBinding；@Autowired 排除", PURPLE)
    y = step(b, y, "校验", "Validated；DefaultValue；ignoreUnknown", PURPLE)
    y = step(b, y, "失败", "ConfigurationPropertiesBindException/BindException", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 自动配置案例", TEAL)
    y = step(b, y, "WebMvc", "WebMvcAutoConfiguration；MissingBean WebMvcSupport", TEAL)
    y = step(b, y, "MVC", "EnableWebMvcConfiguration；WebMvcConfigurer；spring.mvc.*", TEAL)
    y = step(b, y, "DataSource", "Embedded/Pooled；Hikari 默认；spring.datasource.*", TEAL)
    y = step(b, y, "DS Tx", "JdbcTransactionManager；spring.dao.exceptiontranslation", TEAL)
    y = step(b, y, "自动事务", "TransactionAutoConfiguration；自动 EnableTx；CGLIB", TEAL)
    y = step(b, y, "自定义", "imports+AutoConfiguration+MissingBean；stub", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "自动配置入口是 .imports，不是组件扫描",
        "用户配置先解析；MissingBean 自动退让",
        "OnProperty 精确 key；OnBean 需要 after 顺序",
        "ConfigurationProperties 需 Enable/Scan 或组件",
        "AutoConfiguration 是 lite；不要 @ComponentScan",
        "SP11：Spring 事件机制",
    ], color=SPRING)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · Spring Boot 自动配置装载与生效的端到端流程",
                  "入口 → 候选 → 条件 → Bean",
                  ["输入：@SpringBootApplication + classpath + 用户配置",
                   "输出：注册的自动配置 Bean；6.2.19 / Boot 3.5.15"])
    y = section(b, y, "① 入口：DeferredImportSelector", SPRING)
    y = step(b, y, "@EnableAuto", "AutoConfigurationImportSelector（Deferred）", SPRING)
    y = step(b, y, "deferred", "用户配置先解析；自动配置在其后 selectImports", SPRING)
    y = step(b, y, "root path", "@AutoConfigurationPackage 记录根包", SPRING, arrow_next=False)

    y = section(b, y, "② 候选装载、排除、预过滤与排序", TEAL)
    y = step(b, y, ".imports", "ImportCandidates 读 AutoConfiguration.imports", TEAL)
    y = step(b, y, "exclude", "exclude/spring.autoconfigure.exclude；类须是候选", TEAL)
    y = step(b, y, "prefilter", "AutoConfigurationImportFilter 预过滤", TEAL)
    y = step(b, y, "sort", "字母序→@AutoConfigureOrder→Before/After 拓扑", TEAL, arrow_next=False)

    y = section(b, y, "③ 条件评估、注册与绑定", AMBER)
    y = step(b, y, "condition", "SpringBootCondition：class/bean/property/web", AMBER)
    y = step(b, y, "missingBean", "用户已有 Bean→自动配置退让", AMBER)
    y = step(b, y, "register", "条件匹配→@Configuration 解析→BeanDefinition", AMBER)
    y = step(b, y, "bind", "ConfigurationProperties 绑定→Binder", AMBER)
    y = step(b, y, "output", "Bean 可用；条件报告可查", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与边界", PURPLE)
    y = rows_card(b, y, [
        ("空候选", "Assert.state→No auto configuration classes found"),
        ("排除不是候选", "checkExcludedClasses→IllegalStateException"),
        ("循环排序", "AutoConfigure cycle detected"),
        ("缺类", "@ConditionalOnClass 不匹配→跳过（name 安全）"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "自动配置不是组件扫描；顺序是配置解析顺序，不是 Bean 实例化顺序。",
        "DeferredImportSelector：用户 Bean 先注册，MissingBean 才退让。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 自动配置条件匹配、退让与退出边界",
                  "条件不满足就退让：决策与典型出口",
                  ["判定：classpath→Bean→属性→Web 类型；不满足则不注册",
                   "Boot 3.5.15 · WebMvc/DataSource/Transaction 典型退出"])
    y = section(b, y, "① 条件判定（按需组合）", SPRING)
    y = step(b, y, "classpath", "@ConditionalOnClass/MissingClass；用 name 防类加载", SPRING)
    y = step(b, y, "Bean", "@ConditionalOnBean/MissingBean/SingleCandidate；默认 ALL", SPRING)
    y = step(b, y, "property", "@ConditionalOnProperty：精确 key；havingValue/matchIfMissing", SPRING)
    y = step(b, y, "web", "@ConditionalOnWebApplication：SERVLET/REACTIVE/ANY", SPRING)
    y = step(b, y, "custom", "SpringBootCondition/AnyNestedCondition；条件报告", SPRING, arrow_next=False)

    y = section(b, y, "② 退让与退出", TEAL)
    y = rows_card(b, y, [
        ("用户 Bean", "同类型 Bean→@ConditionalOnMissingBean 退让"),
        ("WebMvc", "存在 WebMvcConfigurationSupport→自动配置退出"),
        ("DataSource", "无 DataSource/R2DBC ConnectionFactory；单候选"),
        ("事务", "TransactionManager 已存在→Boot 的 TM 自动配置退让"),
        ("多 DataSource", "@ConditionalOnSingleCandidate 不满足→不创建 TM"),
    ], color=TEAL)

    y = section(b, y, "③ 调试与顺序", AMBER)
    y = rows_card(b, y, [
        ("条件报告", "--debug/debug=true → Positive/Negative/Exclusions"),
        ("预过滤", "OnClass/OnBean/OnWebApplication filter；metadata"),
        ("顺序", "@AutoConfigureAfter 保证 @ConditionalOnBean 看到前置定义"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "退让是静默的：不报错但也不注册，必须看条件报告/DEBUG 日志确认。",
        "@ConditionalOnMissingBean 用户优先靠 DeferredImportSelector 时序。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp10-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-autoconfig.png", FIG_DIR / "web" / "fig1-autoconfig.jpg")

    svg_path2 = Path("/tmp/spring-sp10-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-autoconfig-flow.png", FIG_DIR / "web" / "fig2-autoconfig-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp10-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-autoconfig-boundary.png", FIG_DIR / "web" / "fig3-autoconfig-boundary.jpg")
