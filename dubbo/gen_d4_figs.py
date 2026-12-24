#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D4 内容配图（手机版）：服务暴露与引用两条装配线。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-export-refer.png", FIG_DIR / "web" / "fig1-export-refer.jpg")
