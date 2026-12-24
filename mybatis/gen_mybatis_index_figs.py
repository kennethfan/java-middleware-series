#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 MyBatis 子系列索引页配图（手机版）：6 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("基础链路 · 2 篇", "JDK 代理 · SqlSession / Executor", BLUE, [
            ("① Mapper 接口为什么能调用 SQL", "JDK Proxy；MapperMethod；ParamNameResolver"),
            ("② SqlSession 与 Executor 体系", "DefaultSqlSession；Simple/Reuse/Batch"),
        ]),
        ("映射与动态 SQL · 2 篇", "StatementHandler · 参数/结果映射 · OGNL", TEAL, [
            ("③ StatementHandler 与参数/结果映射", "Routing；ParameterHandler；ResultSetHandler"),
            ("⑥ 动态 SQL", "SqlSource/Raw/Dynamic；SqlNode；__frch_"),
        ]),
        ("缓存与插件 · 2 篇", "两级缓存 · 四个拦截点", AMBER, [
            ("④ 一级缓存与二级缓存", "L1 localCache；CachingExecutor；TransactionalCache"),
            ("⑤ 插件与拦截器链", "四个拦截点；Plugin；Invocation；顺序"),
        ]),
    ]
    return knowledge_map(
        "MyBatis 子系列 6 篇",
        ["Mapper 代理/Executor → 参数结果/动态 SQL → 缓存/插件",
         "MyBatis 3.5.20 · 核心 5 + 扩展 1 · 约 3.50 万字"],
        groups,
        ["源码版本：MyBatis 3.5.20",
         "6 篇 · 146 张代码截图 · 按 ① → ⑥ 或主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
