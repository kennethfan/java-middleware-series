#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP12 内容配图（手机版）：Spring 常见坑与性能调优。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "12-常见坑与性能调优-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · Spring 排障地图：症状 → 证据 → 修复", "先证据，后改动",
                  ["启动期：BeanDefinition / 条件 / refresh / 扩展点",
                   "运行期：代理 / 事务 / 线程 / 事件 / 资源"])
    y = section(b, y, "① 启动期症状", BLUE)
    y = step(b, y, "扫不到/重复", "BeanDefinition 来源、beanName、@ComponentScan 重叠", BLUE)
    y = step(b, y, "自动配置不对", "条件评估报告、.imports、@Primary/@Qualifier", BLUE)
    y = step(b, y, "启动慢", "refresh 阶段耗时、Advisor 匹配、单例初始化", BLUE)
    y = step(b, y, "循环依赖", "构造器环/字段环；allow-circular-references", BLUE, arrow_next=False)

    y = section(b, y, "② 运行期症状", TEAL)
    y = step(b, y, "增强不生效", "调用是否经过代理：自调用/private/final/static", TEAL)
    y = step(b, y, "事务不回滚", "异常是否到拦截器、rollbackFor、传播、线程", TEAL)
    y = step(b, y, "上下文丢失", "ThreadLocal 不跨 @Async/事件执行器/MVC 异步", TEAL)
    y = step(b, y, "抖动/阻塞", "慢监听器、长事务、连接池、队列", TEAL, arrow_next=False)

    y = section(b, y, "③ 证据与顺序", AMBER)
    y = step(b, y, "调用证据", "AopUtils.isAopProxy / 代理类型 / 调用栈是否到拦截器", AMBER)
    y = step(b, y, "事务证据", "TransactionSynchronizationManager 同步激活、rollback-only", AMBER)
    y = step(b, y, "启动证据", "条件报告 / Bean 列表 / StartupStep / 阶段日志", AMBER)
    y = card(b, y, [
        "修复顺序：调用边界 → 代理/事务 → Bean 冲突 → 启动/资源",
        "不要先做：开 Bean 覆盖、全局 lazy、加大线程池",
    ], color=PURPLE)
    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 代理与事务：调用边界判定", "切面/事务到底有没有生效",
                  ["一次调用：代理入口 → 匹配 Advisor → 拦截器链 → 事务 → 目标",
                   "任何一处绕过，后面的增强都不会执行"])
    y = section(b, y, "① 调用与代理", BLUE)
    y = step(b, y, "调用方持有代理", "不是目标对象：this / new / 缓存目标都会绕过", BLUE)
    y = step(b, y, "代理类型", "JDK 接口代理 / CGLIB 类代理；接口方法必须匹配", BLUE)
    y = step(b, y, "可覆盖性", "不能 private / static / final；final 类不能 CGLIB", BLUE, arrow_next=False)

    y = section(b, y, "② 切面是否匹配", TEAL)
    y = step(b, y, "wrapIfNecessary", "基础设施类、shouldSkip=true → 不代理", TEAL)
    y = step(b, y, "findEligibleAdvisors", "没有匹配 Advisor → 不创建代理", TEAL)
    y = step(b, y, "切点", "包名/注解/方法签名写错 → 不命中", TEAL)
    y = step(b, y, "顺序", "@Order 决定拦截器顺序；事务切面与自定义切面", TEAL, arrow_next=False)

    y = section(b, y, "③ 事务拦截", AMBER)
    y = step(b, y, "TransactionInterceptor", "解析属性 → createTransaction → proceed", AMBER)
    y = step(b, y, "异常/返回", "异常到达且匹配 rollbackOn → 回滚；正常返回 → 提交", AMBER)
    y = step(b, y, "失效入口", "自调用 / 新线程 / 非代理 / 无事务管理器", AMBER, arrow_next=False)

    y = section(b, y, "④ 边界判定", PURPLE)
    y = card(b, y, [
        "FAIL：注解存在但调用未经过代理 → 无切面/无事务",
        "FAIL：受检异常未配置 rollbackFor → 默认不回滚",
        "FAIL：异常在目标方法内被 catch → 拦截器看不到",
        "FAIL：REQUIRES_NEW 独立提交；外层回滚不回滚内层",
        "FAIL：AFTER_COMMIT 后的 DB 写入不会再次提交",
    ], color=PURPLE)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 启动耗时地图：refresh 阶段与优化杠杆", "启动慢，先拆阶段",
                  ["成本集中在：扫描/解析 → BeanDefinition → BPP/Advisor → 单例与外部资源",
                   "用 StartupStep/阶段日志/条件报告定位，再改"])
    y = section(b, y, "① refresh 顺序", BLUE)
    y = step(b, y, "准备", "prepareRefresh / obtainFreshBeanFactory：环境与 BeanFactory", BLUE)
    y = step(b, y, "BFPP", "扫描、配置解析、条件评估、自动配置、BeanDefinition 注册", BLUE)
    y = step(b, y, "BPP", "registerBeanPostProcessors：监听器/切面/事务后处理器", BLUE)
    y = step(b, y, "单例", "preInstantiateSingletons；afterSingletonsInstantiated", BLUE)
    y = step(b, y, "收尾", "finishRefresh→onRefresh→ContextRefreshed", BLUE, arrow_next=False)

    y = section(b, y, "② 成本热点 → 杠杆", TEAL)
    y = rows_card(b, y, [
        ("扫描", "宽包/重复 @ComponentScan → 收窄包、@Indexed"),
        ("配置", "full @Configuration 的 CGLIB → 无互调改 lite"),
        ("代理", "大量 Advisor/宽切点 → 收窄切点、去掉无效切面"),
        ("单例", "@PostConstruct 远程/连接池/线程池 → 延后或后台化"),
        ("自动配置", "不需要的模块 → 条件报告 + 排除"),
    ], color=TEAL, desc_size=13.5)

    y = section(b, y, "③ 权衡与边界", AMBER)
    y = card(b, y, [
        "懒加载：启动快，首次调用慢、错误后移、破坏 fail-fast",
        "6.2 backgroundInit：候选后台并行；depends-on 留主线",
        "Boot 3.5：全局 lazy 默认 false；谨慎开启",
        "AOT/原生：减少运行时扫描/反射，仍需构建与代理/资源适配",
        "先量测后调 JVM/线程池；不要用覆盖/循环依赖开关掩盖问题",
    ], color=AMBER)
    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, fn in enumerate((fig1, fig2, fig3), 1):
        svg_path = Path(f"/tmp/spring-sp12-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        name = {1: "fig1-troubleshoot-map", 2: "fig2-proxy-tx-boundary", 3: "fig3-startup-cost"}[i]
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
