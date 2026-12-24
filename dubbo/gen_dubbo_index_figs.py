#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Dubbo 子系列索引页配图（手机版）：10 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("基础链路 · 4 篇", "Invoker 调用链 · URL 总线 · SPI 扩展 · 服务暴露/引用", BLUE, [
            ("① 一次 RPC 完整旅程", "Invoker/Filter/Cluster → Codec → 结果链"),
            ("② URL 万能配置总线", "协议/参数/方法参数/属性/作用域；UrlUtils 选择与合并"),
            ("③ SPI 与自适应扩展点", "@SPI/@Adaptive/@Activate；ExtensionLoader/Wrapper/Scope"),
            ("④ 服务暴露与引用", "ServiceConfig/ReferenceConfig；Protocol"),
        ]),
        ("集群、负载均衡与协议 · 3 篇", "容错路由 · 负载均衡 · 16B 协议头", TEAL, [
            ("⑤ 集群容错与路由", "Failover 等 8 种 Cluster；RouterChain；Tag/Condition"),
            ("⑥ 负载均衡策略源码", "AbstractLoadBalance；Random/RR/LeastActive/Hash"),
            ("⑦ 协议与编解码", "0xdabb/16B；Codec2；ExchangeCodec/DubboCodec"),
        ]),
        ("序列化与运行模型 · 2 篇", "hessian2/fastjson2 · 安全 · timeout/线程池", AMBER, [
            ("⑧ 序列化", "Serialization；hessian2/fastjson2；STRICT"),
            ("⑨ 超时、重试与线程池", "五级 timeout；DefaultFuture；retries；Dispatcher"),
        ]),
        ("治理与生产 · 1 篇", "Mock 降级 · TPS/executes/actives · 注册中心缓存/重试 · 泛化", PURPLE, [
            ("⑩ 服务治理与生产", "Mock 降级；本地限流；Failback/缓存/空保护"),
        ]),
    ]
    return knowledge_map(
        "Dubbo 子系列 10 篇",
        ["调用链/URL/SPI/暴露引用 → 集群/负载/协议 → 序列化/运行模型 → 治理",
         "Apache Dubbo Java 3.3.8 · 核心 5 + 扩展 5 · 约 5.68 万字"],
        groups,
        ["源码版本：Apache Dubbo Java 3.3.8",
         "10 篇 · 254 张代码截图 · 按 ① → ⑩ 或主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
