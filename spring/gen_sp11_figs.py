#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP11 内容配图（手机版）：Spring 事件机制。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "11-事件机制-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · Spring 事件：一次发布的端到端流程", "从 publishEvent 到监听器调用",
                  ["发布对象 → 包装/定类型 → 暂存或多播 → 匹配 → 调用",
                   "Spring 6.2.19 · 默认同步 · 子容器向父容器传播"])
    y = section(b, y, "① 发布入口", BLUE)
    y = step(b, y, "publishEvent", "ApplicationEvent 原样；普通对象包 PayloadApplicationEvent", BLUE)
    y = step(b, y, "事件类型", "typeHint 或 ResolvableType.forInstance；payload 类型单独解析", BLUE)
    y = step(b, y, "父容器传播", "本地多播后父容器再收到；父事件不下发子容器", BLUE, arrow_next=False)

    y = section(b, y, "② 暂存还是立即多播", TEAL)
    y = step(b, y, "earlyApplicationEvents", "refresh 早期先暂存；registerListeners 统一冲刷", TEAL)
    y = step(b, y, "multicastEvent", "多播器已初始化：立即按事件类型分发", TEAL)
    y = step(b, y, "initApplicationEventMulticaster", "同名 Bean 优先；否则 SimpleApplicationEventMulticaster", TEAL, arrow_next=False)

    y = section(b, y, "③ 匹配监听器", AMBER)
    y = step(b, y, "getApplicationListeners", "缓存键 = 事件类型 + source 类型", AMBER)
    y = step(b, y, "supportsEvent", "Generic/Smart 完整判断；Bean 名监听器先按泛型过滤", AMBER)
    y = step(b, y, "排序", "AnnotationAwareOrderComparator：Ordered/@Order/@Priority", AMBER, arrow_next=False)

    y = section(b, y, "④ 调用监听器", PURPLE)
    y = step(b, y, "同步/异步", "有执行器且 supportsAsyncExecution=true → 异步", PURPLE)
    y = step(b, y, "异常处理", "ErrorHandler 存在则交它；否则同步异常向外传播", PURPLE)
    y = step(b, y, "三种监听器", "ApplicationListener / @EventListener / 事务事件", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 边界提醒", SPRING)
    y = card(b, y, [
        "默认没有执行器：发布线程同步调用，顺序由排序决定",
        "配置同名 Bean 的 taskExecutor 才全局异步",
        "早于 @EventListener 的事件需 ApplicationListener Bean",
        "事务事件不异步登记同步，等相位再回调",
    ], color=SPRING)
    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 监听器匹配与调度决策", "匹配、排序、同步/异步、异常",
                  ["事件类型 + source 类型 → 缓存 → 候选监听器",
                   "执行策略：同步、异步、拒绝回退、错误处理"])
    y = section(b, y, "① 匹配输入与缓存", BLUE)
    y = step(b, y, "事件类型", "typeHint 或 ResolvableType.forInstance(event)", BLUE)
    y = step(b, y, "source 类型", "event.getSource().getClass()；source 为空则 null", BLUE)
    y = step(b, y, "ListenerCacheKey", "事件类型 + source 类型；类加载不安全时不缓存", BLUE, arrow_next=False)

    y = section(b, y, "② 候选监听器", TEAL)
    y = step(b, y, "程序化监听器", "supportsEvent 直接判断", TEAL)
    y = step(b, y, "Bean 名监听器", "按 BeanDefinition 泛型提前过滤；否则先实例化", TEAL)
    y = step(b, y, "去重", "代理单例目标：AopProxyUtils.getSingletonTarget", TEAL)
    y = step(b, y, "排序", "AnnotationAwareOrderComparator", TEAL, arrow_next=False)

    y = section(b, y, "③ 执行决策", AMBER)
    y = step(b, y, "有执行器？", "且 listener.supportsAsyncExecution=true", AMBER)
    y = step(b, y, "执行", "异步 execute；RejectedExecutionException → 当前线程回退", AMBER)
    y = step(b, y, "同步", "发布线程直接调用；异常会连累后续监听器", AMBER)
    y = step(b, y, "错误处理", "ErrorHandler 捕获 Throwable；否则异常向外传", AMBER, arrow_next=False)

    y = section(b, y, "④ 边界", PURPLE)
    y = card(b, y, [
        "异步不继承线程上下文：事务、Locale、SecurityContext",
        "事务监听器不异步：登记同步必须在发布线程",
        "排序只决定提交顺序，不等于异步完成顺序",
        "doInvokeListener 只吞事件/payload 类型转换异常",
        "监听器增删会清空缓存；不可缓存类型每次重新匹配",
    ], color=PURPLE)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 事务事件相位状态", "事务事件的注册与回调",
                  ["有事务：登记同步，等相位；无事务：fallback 才执行",
                   "Spring 6.2.19 · TransactionSynchronizationManager"])
    y = section(b, y, "① 发布时：onApplicationEvent", BLUE)
    y = step(b, y, "适配器", "TransactionalApplicationListenerMethodAdapter", BLUE)
    y = step(b, y, "register", "线程事务：同步激活 + 实际事务激活", BLUE)
    y = step(b, y, "响应式分支", "事件 source 为 TransactionContext → 注册响应式同步", BLUE)
    y = step(b, y, "分支", "成功→等回调；失败→fallback 才立即执行", BLUE, arrow_next=False)

    y = section(b, y, "② 相位映射", TEAL)
    y = step(b, y, "BEFORE_COMMIT", "beforeCommit(readOnly)：提交前", TEAL)
    y = step(b, y, "AFTER_COMMIT", "afterCompletion(STATUS_COMMITTED)", TEAL)
    y = step(b, y, "AFTER_ROLLBACK", "afterCompletion(STATUS_ROLLED_BACK)", TEAL)
    y = step(b, y, "AFTER_COMPLETION", "afterCompletion：任意状态都触发", TEAL, arrow_next=False)

    y = section(b, y, "③ 边界决策", AMBER)
    y = card(b, y, [
        "无事务且 fallbackExecution=false（默认）：直接跳过",
        "无事务 + fallback=true：立即执行；ROLLBACK 记 warn",
        "BEFORE_COMMIT 抛异常：阻止提交并触发回滚",
        "提交后相位抛异常：同步工具捕获并记录，不再回滚",
        "AFTER_COMMIT 资源可能仍绑定，但写入不会再次提交",
        "登记同步在发布线程（supportsAsyncExecution=false）",
    ], color=AMBER)
    return svg(y + 16, b)


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for i, fn in enumerate((fig1, fig2, fig3), 1):
        svg_path = Path(f"/tmp/spring-sp11-mobile-{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        name = {1: "fig1-event-flow", 2: "fig2-listener-match", 3: "fig3-tx-event-phase"}[i]
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
