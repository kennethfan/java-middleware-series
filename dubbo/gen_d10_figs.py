#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D10 内容配图（手机版）：服务治理与生产。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-服务治理与生产-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · 服务治理：降级、限流、注册中心与泛化", "Mock · Limit · Registry · Generic",
                  ["Dubbo 3.3.8 · mock / tps / executes / actives / generic",
                   "四类治理能力都先看实际 URL 上的参数"])
    y = section(b, y, "① 服务降级", DUBBO)
    y = step(b, y, "入口", "Cluster SPI mock=MockClusterWrapper → MockClusterInvoker", DUBBO)
    y = step(b, y, "取值", "mock：false/0/null/N/A→不降级；force→直接 mock", DUBBO)
    y = step(b, y, "fail", "其余（fail/true/return/throw/类名）→失败再 mock", DUBBO)
    y = step(b, y, "表达式", "return null/empty/JSON；throw 异常类；默认 Mock 类", DUBBO)
    y = step(b, y, "边界", "biz 不 mock；force 绕过真实；WARN 日志", DUBBO, arrow_next=False)

    y = section(b, y, "② 限流", TEAL)
    y = step(b, y, "TPS", "Provider @Activate(tps)；DefaultTPSLimiter/StatItem", TEAL)
    y = step(b, y, "算法", "tps.interval 默认 60s；固定窗口；服务/方法 key", TEAL)
    y = step(b, y, "并发", "ExecuteLimit Provider；ActiveLimit Consumer", TEAL)
    y = step(b, y, "计数", "RpcStatus.beginCount/endCount；max<=0 不限", TEAL)
    y = step(b, y, "报错", "LIMIT_EXCEEDED_EXCEPTION / exceed max service tps", TEAL)
    y = step(b, y, "边界", "单 JVM 本地；非分布式；参数缺失不装配", TEAL, arrow_next=False)

    y = section(b, y, "③ 注册中心故障", AMBER)
    y = step(b, y, "缓存", "file-cache 默认 true；~/.dubbo/dubbo-registry-*.cache", AMBER)
    y = step(b, y, "重试", "DubboRegistryRetryTimer；retry.period=5000", AMBER)
    y = step(b, y, "次数", "retry.times 默认 -1 永久；AbstractRetryTask", AMBER)
    y = step(b, y, "启动", "check=true 无缓存直接抛；check=false 记录+重试", AMBER)
    y = step(b, y, "订阅", "subscribe 失败先 getCacheUrls 通知缓存", AMBER)
    y = step(b, y, "目录", "empty:// 清空；空 list 空保护/忽略", AMBER, arrow_next=False)

    y = section(b, y, "④ 泛化调用", PURPLE)
    y = step(b, y, "接口", "GenericService：$invoke/$invokeAsync", PURPLE)
    y = step(b, y, "取值", "generic：true/nativejava/bean/gson/protobuf-json/raw.return", PURPLE)
    y = step(b, y, "消费", "GenericImplFilter(20000)；GENERIC_IMPL_MARKER", PURPLE)
    y = step(b, y, "提供", "GenericFilter(-20000)；findMethod...", PURPLE)
    y = step(b, y, "结构", "PojoUtils：Map(class 默认)/List/enum/日期", PURPLE)
    y = step(b, y, "安全", "GenericException；异常类还原走类检查", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 易错与默认值", DUBBO)
    y = card(b, y, [
        "mock=fail 只兜非 biz；force 跳过真实",
        "三者单 JVM；默认 -1/0/0 不限",
        "tps.interval 默认 60s；固定窗口",
        "check=true 无缓存启动失败；缓存是订阅快照",
        "empty:// 清空；空 list 保护/忽略",
        "泛化 Map 带 class；重载传 parameterTypes",
        "系列 10/10 完成；D1–D10 全景",
    ], color=DUBBO)
    return svg(y + 20, b)


def fig2():
    """端到端：一次调用经过治理层的决策流程。"""
    b, y = header("图 2 · 一次调用经过治理层的端到端流程", "一次调用的治理决策链",
                  ["输入：Invocation/URL 治理参数；输出：真实结果或治理异常",
                   "先看参数是否出现（@Activate 门控），再看本地/集群边界"])
    y = section(b, y, "① 入口与降级", DUBBO)
    y = step(b, y, "URL 参数", "mock/tps/executes/actives/generic/check/file-cache", DUBBO)
    y = step(b, y, "MockClusterWrapper", "包装 Cluster 外层；MockClusterInvoker", DUBBO)
    y = step(b, y, "mock 判定", "空→真实；force→直接 mock；其余 fail-mock", DUBBO)
    y = step(b, y, "异常规则", "仅非 biz 异常回退 mock；业务异常重抛", DUBBO, arrow_next=False)

    y = section(b, y, "② 限流与并发", TEAL)
    y = step(b, y, "TpsLimitFilter", "Provider 固定窗口；key=service#method 或 service", TEAL)
    y = step(b, y, "ExecuteLimitFilter", "Provider 方法并发；RpcStatus.beginCount 超限拒绝", TEAL)
    y = step(b, y, "ActiveLimitFilter", "Consumer 并发；awaitSlot 受 timeout/deadline", TEAL, arrow_next=False)

    y = section(b, y, "③ 注册中心与目录", AMBER)
    y = step(b, y, "注册/订阅", "注册中心失败：check/缓存/重试三分支", AMBER)
    y = step(b, y, "FailbackRegistry", "register 失败重试；subscribe 失败先 getCacheUrls", AMBER)
    y = step(b, y, "empty://", "单条显式清空：forbidden=true + destroy", AMBER)
    y = step(b, y, "空 list", "接口级看 cache 空保护；应用级直接忽略", AMBER, arrow_next=False)

    y = section(b, y, "④ 泛化转换", PURPLE)
    y = step(b, y, "GenericImplFilter", "Consumer order=20000；正常接口→$invoke", PURPLE)
    y = step(b, y, "GenericFilter", "Provider order=-20000；$invoke→真实方法", PURPLE)
    y = step(b, y, "PojoUtils", "POJO↔Map/List；include.class；realize 还原", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "三种限流都是单 JVM 本地计数，没有集群配额；",
        "注册中心缓存是订阅快照，provider 注册失败不会写进缓存。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """注册中心失败、空地址与目录保护的状态边界。"""
    b, y = header("图 3 · 空地址与注册中心故障边界", "三种输出：清空、回退缓存、保留现状",
                  ["核心区别：单条 empty:// 是显式清空；空 list 是“没拿到/保护”",
                   "subscribe 失败：缓存优先；check 决定启动是否失败"])
    y = section(b, y, "① register / subscribe 失败", AMBER)
    y = rows_card(b, y, [
        ("register + check=true", "抛 IllegalStateException，不进入重试"),
        ("register + check=false", "记录失败，addFailedRegistered 定时重试"),
        ("subscribe + 有缓存", "notify 缓存地址；记录 registry.cache；仍重试"),
        ("subscribe + 无缓存 + check", "抛 IllegalStateException，启动失败"),
        ("subscribe + 无缓存 + noCheck", "记录并重试；期间可能没有 provider"),
        ("retry.times 耗尽", "RETRY_EXHAUSTED 停止；之后恢复也不自动重启"),
    ], color=AMBER, row_h=46)

    y = section(b, y, "② 目录对空地址的处理", TEAL)
    y = rows_card(b, y, [
        ("单条 empty://", "forbidden=true；销毁全部 Invoker；路由链清空"),
        ("接口级空 list + 缓存", "回退 cachedInvokerUrls（EMPTY_PROTECTION_USING_CACHE）"),
        ("接口级空 list 无缓存", "记录 EMPTY_WITHOUT_CACHE 返回；不建新 Invoker"),
        ("应用级空 list", "记录 ignore for protection，保留现有 Invoker"),
        ("NO_INVOKER_CREATED", "URL/协议转换没产出 Invoker，不是注册中心失效"),
    ], color=TEAL, row_h=46)

    y = section(b, y, "③ 恢复与清理", DUBBO)
    y = step(b, y, "recover", "启动时把已注册/已订阅 URL 重新加入失败表", DUBBO)
    y = step(b, y, "retry 定时", "HashedWheelTimer：retry.period 默认 5000ms", DUBBO)
    y = step(b, y, "destroy", "停止 timer；优雅下线先停注册/订阅再销毁", DUBBO, arrow_next=False)

    y = footer_box(b, y + 4, [
        "服务真的缩容到 0 要用显式下线（empty://），不要依赖空 list；",
        "缓存文件默认异步写，最后一次通知可能丢；多实例不要共用 registry.file。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d10-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-governance.png", FIG_DIR / "web" / "fig1-governance.jpg")

    fig2_path = Path("/tmp/dubbo-d10-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-governance-flow.png", FIG_DIR / "web" / "fig2-governance-flow.jpg")

    fig3_path = Path("/tmp/dubbo-d10-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-empty-registry-boundaries.png", FIG_DIR / "web" / "fig3-empty-registry-boundaries.jpg")
