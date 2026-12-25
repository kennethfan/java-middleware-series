#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP1 内容配图（手机版）：IoC 容器与 BeanDefinition。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig3():
    b, y = header("图 3 · 从定义到可用 Bean 的端到端主链路",
                  "定义 → 启动 → 可 getBean 的实例",
                  ["输入：XML / register / scan / @Bean",
                   "输出：refresh 后容器可命中的单例",
                   "6.2.19 · 主链路与失败分叉"])
    y = section(b, y, "① 四类输入先变成 BeanDefinition", SPRING)
    y = step(b, y, "XML", "Reader→DOM→parse→GenericBeanDefinition", SPRING)
    y = step(b, y, "register", "AnnotatedGenericBeanDefinition；先过 Condition", SPRING)
    y = step(b, y, "scan", "@Component 元注解→ScannedGenericBeanDefinition", SPRING)
    y = step(b, y, "@Bean", "BDRPP 解析配置类→ConfigurationClassBeanDefinition", SPRING, arrow_next=False)

    y = section(b, y, "② refresh 中：把定义加工完整", TEAL)
    y = step(b, y, "BDRPP", "ConfigurationClassPostProcessor：scan/import/@Bean", TEAL)
    y = step(b, y, "覆盖判定", "allowOverriding；覆盖即 reset 并销毁旧单例", TEAL)
    y = step(b, y, "BFPP", "占位符/属性覆盖：只改定义，不创建实例", TEAL)
    y = step(b, y, "BPP 注册", "registerBeanPostProcessors：排序后进入容器", TEAL, arrow_next=False)

    y = section(b, y, "③ 冻结与预实例化：定义变成对象", AMBER)
    y = step(b, y, "冻结", "freezeConfiguration：名称与元数据缓存定型", AMBER)
    y = step(b, y, "预实例化", "preInstantiateSingletons：非懒 singleton→getBean", AMBER)
    y = step(b, y, "创建", "createBean：实例化→属性→初始化（SP2）", AMBER)
    y = step(b, y, "输出", "singletonObjects 可命中；@Lazy 或条件不满足则缺席", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与边界", PURPLE)
    y = rows_card(b, y, [
        ("条件跳过", "类或 @Bean 被 @Conditional/@Profile 跳过，不产生定义"),
        ("覆盖失败", "覆盖开关关闭→BeanDefinitionOverrideException"),
        ("refresh 失败", "destroyBeans+cancelRefresh；定义表不回滚"),
        ("refresh 后注册", "只改 map，不重跑 BDRPP/BFPP，需显式 getBean"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "不变量：定义可先于实例存在，refresh 是定义→实例的启动边界；",
        "注册只写元数据，合并是读取视图，实例化由 getBean 触发。",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · BeanDefinition 状态变迁与覆盖/失败边界",
                  "注册状态机 · 缓存分层 · 覆盖决策",
                  ["状态：未注册 → 已注册 → 已合并 → 已实例化",
                   "覆盖或移除触发 reset：清 merged、销毁旧单例",
                   "6.2.19 · 失败分支与 refresh 边界"])
    y = section(b, y, "① 注册状态随生命周期推进", SPRING)
    y = step(b, y, "未注册", "定义表与缓存都没有；getBeanDefinition 抛异常", SPRING)
    y = step(b, y, "已注册", "validate→map.put→names.add；这里还只是元数据", SPRING)
    y = step(b, y, "已合并", "首次读取：RootBeanDefinition + overrideFrom(parent)", SPRING)
    y = step(b, y, "已实例化", "createBean 完成，singletonObjects 可命中", SPRING)
    y = step(b, y, "已失效", "覆盖/移除→reset：清 merged、destroySingleton，回到已注册", SPRING, arrow_next=False)

    y = section(b, y, "② 三层缓存各存什么", TEAL)
    y = rows_card(b, y, [
        ("beanDefinitionMap/names", "原始定义与注册顺序；手工单例不在此"),
        ("mergedBeanDefinitions", "合并后的 RootBeanDefinition；stale 后重建"),
        ("singletonObjects", "已创建的单例；覆盖时被 reset 销毁"),
    ], color=TEAL)

    y = section(b, y, "③ 覆盖与失败决策", AMBER)
    y = rows_card(b, y, [
        ("校验失败", "validate 抛 BeanDefinitionValidationException→StoreException"),
        ("不允许覆盖", "isBeanDefinitionOverridable=false→BeanDefinitionOverrideException"),
        ("允许覆盖", "put 新定义→resetBeanDefinition→旧单例被销毁"),
        ("别名冲突", "isAlias：允许则移除旧别名，不允许按覆盖规则抛错"),
        ("abstract 定义", "不参与预实例化；getBean 创建前抛 BeanIsAbstractException"),
        ("手工单例", "registerSingleton 不进定义表：getBean 可见、getBeanDefinition 不可见"),
    ], color=AMBER)

    y = footer_box(b, y + 2, [
        "冻结后新增定义仍可写 map，但名称视图与按类型缓存需自行失效；",
        "refresh 失败只销毁实例不回滚定义表，失败的上下文不可复用。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-ioc-definition.png", FIG_DIR / "web" / "fig1-ioc-definition.jpg")

    svg_path2 = Path("/tmp/spring-sp1-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-registry-state.png", FIG_DIR / "web" / "fig2-registry-state.jpg")

    svg_path3 = Path("/tmp/spring-sp1-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-definition-to-bean.png", FIG_DIR / "web" / "fig3-definition-to-bean.jpg")
