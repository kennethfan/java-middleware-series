#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP4 内容配图（手机版）：循环依赖与三级缓存。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-循环依赖与三级缓存-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · 循环依赖与三级缓存：读路径、提前暴露与一致性",
                  "三级缓存与提前暴露",
                  ["Spring 6.2.19 · singleton + 字段/setter 才可解",
                   "构造器循环不解；三级工厂按需消费；raw 不一致会报错"])
    y = section(b, y, "① 三级缓存", SPRING)
    y = step(b, y, "一级", "singletonObjects：成品；containsSingleton 只看它", SPRING)
    y = step(b, y, "二级", "earlySingletonObjects：早期引用（raw/提前代理）", SPRING)
    y = step(b, y, "三级", "singletonFactories：ObjectFactory；按需消费", SPRING)
    y = step(b, y, "状态", "registeredSingletons；singletonsCurrentlyInCreation", SPRING)
    y = step(b, y, "6.2", "tryLock/lenient 创建；getSingletonMutex 已废弃", SPRING, arrow_next=False)

    y = section(b, y, "② 读路径 getSingleton", TEAL)
    y = step(b, y, "入口", "getSingleton(name)→getSingleton(name,true)", TEAL)
    y = step(b, y, "顺序", "一级→(创建中)二级→(allowEarly)三级", TEAL)
    y = step(b, y, "迁移", "factory.getObject()；remove 三级成功→写二级", TEAL)
    y = step(b, y, "false", "getSingleton(name,false) 不消费三级，只读一/二级", TEAL)
    y = step(b, y, "锁", "tryLock 失败返回 null；避免非创建线程推断", TEAL, arrow_next=False)

    y = section(b, y, "③ 创建/失败/销毁", AMBER)
    y = step(b, y, "创建", "getSingleton(name,ObjectFactory)；before/afterSingletonCreation", AMBER)
    y = step(b, y, "重复", "已在创建中→BeanCurrentlyInCreationException", AMBER)
    y = step(b, y, "add", "addSingleton putIfAbsent；清三级/二级；registered add", AMBER)
    y = step(b, y, "失败", "doGetBean lambda：destroySingleton(name)", AMBER)
    y = step(b, y, "销毁", "依赖方先销毁；6.2 销毁后移除；销毁中禁新建", AMBER, arrow_next=False)

    y = section(b, y, "④ 提前暴露与 AOP", PURPLE)
    y = step(b, y, "条件", "singleton+allowCircular+currentlyInCreation", PURPLE)
    y = step(b, y, "时机", "createBeanInstance 后、populate/initialize 前", PURPLE)
    y = step(b, y, "工厂", "addSingletonFactory(name,()->getEarlyBeanReference)", PURPLE)
    y = step(b, y, "AOP", "AbstractAutoProxyCreator：earlyBeanReferences+wrap", PURPLE)
    y = step(b, y, "收口", "getSingleton(name,false) 比对；raw vs wrapped 抛异常", PURPLE)
    y = step(b, y, "开关", "allowCircularReferences 默认 true；Boot 2.6+ 默认 false", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 构造器 vs 字段/setter", TEAL)
    y = step(b, y, "构造器", "createBeanInstance/autowireConstructor；无工厂", TEAL)
    y = step(b, y, "字段", "populateBean；getBean→早期引用→可解", TEAL)
    y = step(b, y, "打断", "@Lazy 注入代理 / ObjectProvider 句柄（SP3）", TEAL)
    y = step(b, y, "其它", "prototype 无三级；custom scope；dependsOn 环异常", TEAL)
    y = step(b, y, "建议", "不要依赖循环；raw injection 默认禁止", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "三级不是每次三层；正常完成只留一级",
        "构造器循环不能靠三级缓存解决",
        "二级存早期引用（raw/代理）；三级存 ObjectFactory",
        "getSingleton(name,false) 不消费三级",
        "allowRaw 默认 false；Boot 2.6+ 默认禁循环",
        "SP5：AOP 代理与拦截器链",
    ], color=SPRING)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · A↔B 字段循环依赖的端到端时序",
                  "A 与 B 如何互相拿到早期引用",
                  ["输入：A/B 定义 + 非懒 singleton；输出：两者都完成初始化",
                   "6.2.19 · 前提：allowCircularReferences=true，字段/setter 注入"])
    y = section(b, y, "① A 创建并提前暴露", SPRING)
    y = step(b, y, "startA", "getSingleton(ObjectFactory)：beforeSingletonCreation 登记 A", SPRING)
    y = step(b, y, "instanceA", "createBeanInstance：A 构造器/实例已就绪", SPRING)
    y = step(b, y, "exposeA", "addSingletonFactory(A)：三级写入 ObjectFactory", SPRING)
    y = step(b, y, "populateA", "populateBean(A) 需要 B→getBean(B)", SPRING, arrow_next=False)

    y = section(b, y, "② B 创建并向 A 注入早期引用", TEAL)
    y = step(b, y, "startB", "beforeSingletonCreation 登记 B；创建 B 实例", TEAL)
    y = step(b, y, "exposeB", "addSingletonFactory(B)；B 也需要 A", TEAL)
    y = step(b, y, "getA", "getSingleton(A,true)：三级工厂→早期引用→二级", TEAL)
    y = step(b, y, "injectA", "B 注入 A 早期引用；B 初始化完成", TEAL, arrow_next=False)

    y = section(b, y, "③ 收尾：两级完成与一致性", AMBER)
    y = step(b, y, "finishB", "addSingleton(B)：一级成品，清 B 三级/二级", AMBER)
    y = step(b, y, "finishA", "A 继续 populate/init；最终 addSingleton(A)", AMBER)
    y = step(b, y, "checkA", "getSingleton(A,false)→早期引用；A 收尾采用它", AMBER)
    y = step(b, y, "output", "A、B 都进一级；引用同一早期对象（或代理）", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与边界", PURPLE)
    y = rows_card(b, y, [
        ("构造器循环", "A 在 createBeanInstance 就要 B→B 再要 A→无三级→异常"),
        ("三级未消费", "无循环时 addSingleton 直接清三级，二级为空"),
        ("allow=false", "不注册三级工厂→字段/setter 循环也失败"),
        ("raw vs wrapped", "早期 raw 与最终代理不一致→BeanCurrentlyInCreationException"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "不变量：提前暴露在实例化之后、populate 之前；",
        "循环双方都必须是 singleton，且依赖发生在字段/setter 注入阶段。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 三级缓存状态推进与循环依赖边界",
                  "三张 Map 的状态与失败出口",
                  ["状态：未创建→创建中(三级工厂)→二级早期引用→一级成品→销毁",
                   "6.2.19 · 构造器/字段、allow=false、prototype 与 raw-vs-wrapped"])
    y = section(b, y, "① 一次单例的状态推进", SPRING)
    y = step(b, y, "未创建", "三张 Map 与 registered 都没有该名字", SPRING)
    y = step(b, y, "创建中", "addSingletonFactory：三级工厂 + registered", SPRING)
    y = step(b, y, "早期引用", "getSingleton(true)：factory.getObject→二级；后续读二级", SPRING)
    y = step(b, y, "成品", "addSingleton：一级 putIfAbsent；清三级/二级；回调", SPRING)
    y = step(b, y, "销毁", "destroySingleton：destroyBean→清三缓存/registered", SPRING, arrow_next=False)

    y = section(b, y, "② 正常/异常分支", TEAL)
    y = rows_card(b, y, [
        ("无循环", "三级工厂未被消费；addSingleton 直接清掉；二级始终空"),
        ("构造器循环", "实例化阶段就要对方→无三级→抛异常"),
        ("字段/setter", "populateBean 阶段→三级可消费→可行（singleton+allow）"),
        ("allow=false", "不注册三级→字段循环也失败；prototype 无三级"),
        ("raw vs wrapped", "早期 raw 与最终代理不一致→默认抛异常"),
    ], color=TEAL)

    y = section(b, y, "③ 为什么两级不够", AMBER)
    y = rows_card(b, y, [
        ("二级过早固化", "实例化后直接写二级只能放 raw，无法按需生成代理"),
        ("三级按需", "第一次被消费时才 factory.getObject；原子 remove 成功才写二级"),
        ("正常完成", "无消费者时三级被清；二级保持为空"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "三级工厂的消费是原子的：singletonFactories.remove 成功才写二级；",
        "缓存不长期保存中间态，成品入一级时三级/二级都会被清掉。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-circular.png", FIG_DIR / "web" / "fig1-circular.jpg")

    svg_path2 = Path("/tmp/spring-sp4-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-circular-flow.png", FIG_DIR / "web" / "fig2-circular-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp4-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-circular-state.png", FIG_DIR / "web" / "fig3-circular-state.jpg")
