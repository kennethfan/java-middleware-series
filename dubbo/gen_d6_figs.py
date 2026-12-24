#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D6 内容配图（手机版）：负载均衡策略。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-负载均衡策略源码-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · 负载均衡：权重是底，策略是选法", "LoadBalance · 权重/预热 · 6 种策略",
                  ["Dubbo 3.3.8 · LoadBalance 默认 random；@Adaptive(loadbalance)",
                   "weight 默认 100；warmup 默认 10 分钟；timestamp 触发预热"])
    y = section(b, y, "① 统一入口与权重", DUBBO)
    y = step(b, y, "LoadBalance", "SPI 默认 random；select @Adaptive(loadbalance)", DUBBO)
    y = step(b, y, "Abstract", "空→null；1 个直接；多个 doSelect", DUBBO)
    y = step(b, y, "getWeight", "方法级 weight 默认 100；ClusterInvoker 取 registry URL", DUBBO)
    y = step(b, y, "RegistryService", "URL 参数 weight，无方法/预热", DUBBO)
    y = step(b, y, "预热", "timestamp>0 且 uptime<warmup：线性到 [1,weight]", DUBBO)
    y = step(b, y, "特殊", "uptime<0→1；weight 最终 max(...,0)", DUBBO, arrow_next=False)

    y = section(b, y, "② Random / RoundRobin", TEAL)
    y = step(b, y, "Random 短路", "无方法 weight 且无 timestamp→均匀随机", TEAL)
    y = step(b, y, "Random 权重", "累计和；sameWeight/totalWeight=0 均匀；>4 二分", TEAL)
    y = step(b, y, "RoundRobin", "SWRR：current+=weight，选最大再减 totalWeight", TEAL)
    y = step(b, y, "权重变化", "setWeight 清 current；全 0 固定首个", TEAL)
    y = step(b, y, "回收", "invokers.size!=map.size 且 60s 未更新清理", TEAL)
    y = step(b, y, "key", "serviceKey.method + toIdentityString", TEAL, arrow_next=False)

    y = section(b, y, "③ 观测型策略", AMBER)
    y = step(b, y, "LeastActive", "RpcStatus active 最小；并列按权重随机", AMBER)
    y = step(b, y, "ShortestResponse", "estimate=(active+1)*成功均值；0 成功=0", AMBER)
    y = step(b, y, "滑窗", "slidePeriod 30s；共享线程异步全局 reset", AMBER)
    y = step(b, y, "并列", "least/shortest 并列：权重不同加权/相同均匀", AMBER)
    y = step(b, y, "依赖", "RpcStatus 观测；map 不清理下线节点", AMBER, arrow_next=False)

    y = section(b, y, "④ ConsistentHash", PURPLE)
    y = step(b, y, "缓存", "serviceKey.method selector；invokers.hashCode 变化重建", PURPLE)
    y = step(b, y, "参数", "hash.nodes 默认 160；hash.arguments 默认 0（只第 0 个）", PURPLE)
    y = step(b, y, "环", "MD5(address+i) 四段小端；节点数 4*floor(n/4)", PURPLE)
    y = step(b, y, "请求", "args toString 直接拼接无分隔符；MD5 首段", PURPLE)
    y = step(b, y, "落点", "ceilingEntry 顺时针；环尾 firstEntry", PURPLE)
    y = step(b, y, "注意", "忽略权重；首 Invoker URL 决定配置；无分隔碰撞", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ Adaptive：P2C + 指标", DUBBO)
    y = step(b, y, "P2C", "随机两个（n=2 直接两者）比 load", DUBBO)
    y = step(b, y, "getLoad", "CPU*(sqrt(ewma)+1)*(inflight+1)/(成功率*weight+1)", DUBBO)
    y = step(b, y, "超时", "pickTime>2*timeout→0；缺指标罚 2*timeout", DUBBO)
    y = step(b, y, "选中", "附件 lb_adaptive=mem,load；attributes 记 startTime", DUBBO)
    y = step(b, y, "Filter", "@Activate(loadbalance:adaptive, order=-200000)", DUBBO)
    y = step(b, y, "响应", "读 lb_adaptive 的 curTime/load/rt；异步 1024 队列", DUBBO)
    y = step(b, y, "错误", "onError→addErrorReq；响应 finally 清附件", DUBBO, arrow_next=False)

    y = section(b, y, "⑥ 默认值/易错点", DUBBO)
    y = card(b, y, [
        "weight=100；warmup=600000ms；hash.nodes=160",
        'hash.arguments 默认 "0"，不是 0,1',
        "RoundRobin 60s 回收；全 0 weight 固定首个",
        "ShortestResponse 失败不计成功耗时；全局 reset",
        "Adaptive 无指标附件→providerCPULoad/ewma 初始 0",
        "ConsistentHash 参数无分隔拼接；忽略权重",
        "下一步 D7：协议与编解码（Dubbo 头/Codec2/Triple）",
    ], color=DUBBO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-loadbalance.png", FIG_DIR / "web" / "fig1-loadbalance.jpg")
