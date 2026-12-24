#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D10 内容配图（手机版）：服务治理与生产。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d10-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-governance.png", FIG_DIR / "web" / "fig1-governance.jpg")
