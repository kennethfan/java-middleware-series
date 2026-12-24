#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP4 内容配图（手机版）：循环依赖与三级缓存。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-circular.png", FIG_DIR / "web" / "fig1-circular.jpg")
