#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D4 内容配图（手机版）：服务暴露与引用两条装配线。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-服务暴露与引用-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · 服务暴露与引用：两条装配线", "ServiceConfig · RegistryProtocol · Injvm",
                  ["Dubbo 3.3.8 · 导出 = ServiceConfig → URL → Protocol → Exporter",
                   "引用 = ReferenceConfig → 聚合 URL → Directory/Cluster → Proxy"])
    y = section(b, y, "① 导出：ServiceConfig", DUBBO)
    y = step(b, y, "export", "Deployer prepare/start；refresh；delay/manual/registerType", DUBBO)
    y = step(b, y, "模型", "ServiceDescriptor/ProviderModel；ServiceMetadata", DUBBO)
    y = step(b, y, "scope", "none 不导；remote 跳本地；local 跳远程", DUBBO)
    y = step(b, y, "exportLocal", "injvm://127.0.0.1:0 + exporter.listener=injvm", DUBBO)
    y = step(b, y, "exportRemote", "registry URL 属性 EXPORT_KEY = provider URL", DUBBO)
    y = step(b, y, "doExportUrl", "ProxyFactory.getInvoker → protocolSPI.export", DUBBO, arrow_next=False)

    y = section(b, y, "② RegistryProtocol.export", TEAL)
    y = step(b, y, "override", "provider:// + category=configurators + check=false", TEAL)
    y = step(b, y, "doLocalExport", "bounds 两级缓存 + ReferenceCountExporter", TEAL)
    y = step(b, y, "真实导出", "protocol.export(InvokerDelegate(origin,providerUrl))", TEAL)
    y = step(b, y, "register", "customizeURL；两处 register 都 true 才注册", TEAL)
    y = step(b, y, "注册后", "RegisterStatedURL；2.6 override 订阅；notifyExport", TEAL)
    y = step(b, y, "reExport", "本地重导→reExportUnregister/Register；失败重试", TEAL, arrow_next=False)

    y = section(b, y, "③ 真实协议与本地", AMBER)
    y = step(b, y, "DubboProtocol", "DubboExporter→exporterMap；openServer→serverMap", AMBER)
    y = step(b, y, "createServer", "codec=dubbo；心跳；Exchangers.bind(handler)", AMBER)
    y = step(b, y, "Injvm", "InjvmExporter/InjvmInvoker；isInjvmRefer 本地优先", AMBER)
    y = step(b, y, "本地调用", "token 透传；超时≤0 TIMEOUT_TERMINATE", AMBER)
    y = step(b, y, "深拷贝", "ParamDeepCopyUtil；ThreadLocal 清理/恢复", AMBER, arrow_next=False)

    y = section(b, y, "④ 引用：ReferenceConfig", PURPLE)
    y = step(b, y, "get/init", "Deployer；ConsumerModel；appendConfig；register", PURPLE)
    y = step(b, y, "createProxy", "显式 url/parseUrl 或 aggregateUrlFromRegistry", PURPLE)
    y = step(b, y, "本地优先", "无 url/未配 injvm/已有 exporter→injvm://", PURPLE)
    y = step(b, y, "createInvoker", "单 URL refer；多 registry→双层 Cluster", PURPLE)
    y = step(b, y, "proxy", "consumer://；publishServiceDefinition；ProxyFactory", PURPLE)
    y = step(b, y, "check", "check=true：isAvailable→sleep 100→失败 cleanup", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ RegistryProtocol.refer", DUBBO)
    y = step(b, y, "refer", "REFER_KEY；group 多值/*→MERGEABLE_CLUSTER", DUBBO)
    y = step(b, y, "consumerUrl", "CONSUMER_URL_KEY 属性；path generic/interface", DUBBO)
    y = step(b, y, "migration", "ServiceDiscoveryMigrationInvoker + ProtocolListener", DUBBO)
    y = step(b, y, "directory", "接口级 RegistryDirectory / 应用级 Directory", DUBBO)
    y = step(b, y, "subscribe", "shouldRegister 才注册 consumer；category=*", DUBBO)
    y = step(b, y, "join", "buildRouterChain→subscribe→cluster.join(dir,true)", DUBBO, arrow_next=False)

    y = section(b, y, "⑥ 易错点速记", DUBBO)
    y = card(b, y, [
        "Attributes：EXPORT_KEY / REFER_KEY /",
        "CONSUMER_URL_KEY；不是 parameters",
        "scope：none / local / remote；默认本地+远程",
        "register=false / MANUAL / NEVER→直连或注册=false",
        "checkInvokerAvailable(0)：先 sleep 100ms 复检",
        "notify→toInvokers；reExport 失败 retryTimer",
        "下一步 D5：集群容错与路由",
    ], color=DUBBO)
    return svg(y + 20, b)


def fig2():
    """一次服务引用的端到端时序。"""
    b, y = header("图 2 · 一次引用（refer）的端到端时序", "从 ReferenceConfig 到代理对象",
                  ["输入：接口/配置；输出：可直接调用的代理",
                   "关键分支：显式 url / registry / 本地优先 injvm"])
    y = section(b, y, "① 触发与模型", DUBBO)
    y = step(b, y, "ReferenceConfig.get", "destroyed 拒绝；Deployer prepare/start", DUBBO)
    y = step(b, y, "init", "refresh；ServiceMetadata；ConsumerModel 注册", DUBBO)
    y = step(b, y, "appendConfig", "生成 referenceParameters", DUBBO)

    y = section(b, y, "② URL 聚合", TEAL)
    y = step(b, y, "显式 url?", "parseUrl；注册中心 URL 挂 REFER_KEY", TEAL)
    y = step(b, y, "否则 loadRegistries", "每个 registry URL 挂 REFER_KEY + monitor", TEAL)
    y = step(b, y, "urls 仍为空", "shouldJvmRefer 为真才构造 injvm URL", TEAL)

    y = section(b, y, "③ RegistryProtocol.refer", AMBER)
    y = step(b, y, "group 判断", "多值或 * → MERGEABLE_CLUSTER_NAME", AMBER)
    y = step(b, y, "doRefer", "读 REFER_KEY，构造 consumerUrl", AMBER)
    y = step(b, y, "MigrationInvoker", "ServiceDiscoveryMigrationInvoker 兼容两层目录", AMBER)
    y = step(b, y, "doCreateInvoker", "Directory + 可选注册 consumer + RouterChain", AMBER)
    y = step(b, y, "subscribe", "订阅 URL 补 category=*；cluster.join", AMBER)

    y = section(b, y, "④ 通知、代理与失败边界", PURPLE)
    y = step(b, y, "notify", "目录 refreshInvoker → toInvokers → mergeUrl", PURPLE)
    y = step(b, y, "protocol.refer", "provider URL → DubboInvoker/LazyClient", PURPLE)
    y = step(b, y, "getProxy", "proxyFactory 生成代理；可选 checkInvokerAvailable", PURPLE)
    y = step(b, y, "失败", "init 异常 logAndCleanup；destroyed 后 get 恒抛", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "订阅要 category=*；consumer 注册只在 isShouldRegister() 时发生；",
        "显式 url 默认远程（injvm=true 例外），本地优先需已有本地 exporter。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """本地优先、scope 分流与导出失败边界。"""
    b, y = header("图 3 · 本地优先与导出状态决策", "injvm 还是远程？导出到哪？",
                  ["引用侧先看 url 与 injvm，再看本地 exporter 与 scope",
                   "导出侧按 scope 分流；register 要 provider 与 registry 同时为真"])
    y = section(b, y, "① 引用侧：这次走本地吗", DUBBO)
    y = step(b, y, "显式 url?", "有则默认远程；injvm=true 才例外", DUBBO)
    y = step(b, y, "injvm 显式?", "按配置值；scope=remote 拒绝，local 强制", DUBBO)
    y = step(b, y, "本地 exporter?", "有且非 broadcast、非 generic → 走 injvm", DUBBO, arrow_next=False)

    y = section(b, y, "② 导出侧：scope 怎么分流", TEAL)
    y = rows_card(b, y, [
        ("scope=none", "本地和远程都不导出；exportUrl 直接跳过"),
        ("scope=local", "只 exportLocal；不向注册中心导出"),
        ("scope=remote", "只 exportRemote；跳过 exportLocal"),
        ("默认未配", "先 exportLocal，再 exportRemote（本地+远程）"),
    ], color=TEAL)

    y = section(b, y, "③ 注册与失败边界", AMBER)
    y = step(b, y, "export", "init → doExport → exporters 按 RegisterType 分桶", AMBER)
    y = step(b, y, "register", "provider register 与 registry register 同时为真才注册", AMBER)
    y = step(b, y, "失败", "doLocalExport 抛错；re-export 失败按 retry.period 重试", AMBER)
    y = step(b, y, "unexport", "先 unregister，再 waitForIdle，再逐个 unexport", AMBER)
    y = step(b, y, "init 失败", "logAndCleanup：清 invoker/ref/ConsumerModel", AMBER, arrow_next=False)

    y = footer_box(b, y + 4, [
        "InjvmInvoker 仍要算 timeout、透传 token、深拷贝参数；",
        "本地调用不等于直接调 ref —— 它仍走 Invoker 链与 Result。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d4-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-export-refer.png", FIG_DIR / "web" / "fig1-export-refer.jpg")

    fig2_path = Path("/tmp/dubbo-d4-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-refer-sequence.png", FIG_DIR / "web" / "fig2-refer-sequence.jpg")

    fig3_path = Path("/tmp/dubbo-d4-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-local-export-decisions.png", FIG_DIR / "web" / "fig3-local-export-decisions.jpg")
