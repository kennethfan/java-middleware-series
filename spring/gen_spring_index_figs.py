#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Spring 子系列索引页配图（手机版）：12 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("容器与依赖注入 · 4 篇", "BeanFactory / BeanDefinition · 生命周期 · DI · 三级缓存", BLUE, [
            ("① IoC 容器与 BeanDefinition", "契约/注册/覆盖/冻结；注解配置入口"),
            ("② Bean 的完整生命周期", "实例化 → 填充 → Aware → 初始化 → 销毁"),
            ("③ @Autowired 依赖注入", "AutowiredAnnotationBeanPostProcessor；候选消歧"),
            ("④ 循环依赖与三级缓存", "提前暴露引用；AOP 时机；构造器环无解"),
        ]),
        ("AOP 与事务 · 4 篇", "代理边界 · 拦截器链 · 事务管理器 · 七种传播", TEAL, [
            ("⑤ AOP 代理", "AutoProxyCreator；JDK/CGLIB；自调用边界"),
            ("⑥ AOP 拦截器链", "ReflectiveMethodInvocation；Adapter；顺序"),
            ("⑦ 事务管理", "PlatformTransactionManager；DataSource；回滚规则"),
            ("⑧ 事务传播", "REQUIRED/REQUIRES_NEW/NESTED；挂起；同步"),
        ]),
        ("Web、Boot、事件与实战 · 4 篇", "MVC · 自动配置 · 事件机制 · 性能调优", AMBER, [
            ("⑨ Spring MVC 请求处理", "DispatcherServlet；九策略；异常/视图/异步"),
            ("⑩ Boot 自动配置", "AutoConfigurationImportSelector；.imports；条件"),
            ("⑪ 事件机制", "Publisher/Multicaster；@EventListener；事务相位"),
            ("⑫ 常见坑与性能调优", "代理/事务失效；Bean 冲突；启动与资源"),
        ]),
    ]
    return knowledge_map(
        "Spring 子系列 12 篇",
        ["容器/注入 → AOP/事务 → MVC/Boot/事件 → 实战调优",
         "Spring Framework 6.2.19 · 核心 5 + 扩展 7 · 约 8.15 万字"],
        groups,
        ["源码版本：Spring Framework 6.2.19（Boot 3.5.15 对照）",
         "12 篇 · 72 张代码截图 · 36 张内容配图 · 按 ①→⑫ 或主题跳读"],
    )


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    svg_path = Path("/tmp/spring-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
