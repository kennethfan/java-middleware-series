#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D6 内容配图（手机版）：负载均衡策略。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    """端到端：一次 LoadBalance.select 的流程。"""
    b, y = header("图 2 · 一次 LoadBalance 选择的端到端流程", "从 initLoadBalance 到选中 Invoker",
                  ["输入：路由后的候选列表 + 方法级 loadbalance 参数",
                   "输出：一个 Invoker；选不到回到 Cluster 的 reselect"])
    y = section(b, y, "① 选策略与短路", DUBBO)
    y = step(b, y, "initLoadBalance", "首候选 URL 方法级 loadbalance；缺省 random", DUBBO)
    y = step(b, y, "Abstract.select", "空→null；1 个→直接；多个→doSelect", DUBBO)
    y = step(b, y, "doSelect", "各策略独立实现，只看路由后的候选", DUBBO)

    y = section(b, y, "② 权重与预热", TEAL)
    y = step(b, y, "getWeight", "方法级 weight 默认 100；ClusterInvoker 读 registryUrl", TEAL)
    y = step(b, y, "timestamp/warmup", "timestamp 缺失不预热；warmup 默认 10 分钟", TEAL)
    y = step(b, y, "calculateWarmup", "uptime<0→1；weight<=0 不预热", TEAL)

    y = section(b, y, "③ 六种策略的选法", AMBER)
    y = step(b, y, "Random", "累计权重 + 二分/线性；无权重线索均匀", AMBER)
    y = step(b, y, "RoundRobin", "SWRR current+=weight；选中减 totalWeight", AMBER)
    y = step(b, y, "LeastActive", "RpcStatus.active 最小；并列按权重", AMBER)
    y = step(b, y, "ShortestResponse", "(active+1)*成功均值；30s 全局 reset", AMBER)
    y = step(b, y, "ConsistentHash", "MD5 环；参数下标拼接；ceilingEntry", AMBER)
    y = step(b, y, "Adaptive", "P2C 两候选比较 getLoad；无指标退化", AMBER, arrow_next=False)

    y = section(b, y, "④ 返回与失效处理", PURPLE)
    y = step(b, y, "返回", "选中 Invoker 交给 invokeWithContext", PURPLE)
    y = step(b, y, "不可用/已选", "Cluster.select 的 availableCheck/reselect 处理", PURPLE)
    y = step(b, y, "状态写入", "Adaptive 写 lb_adaptive/attributes 等指标起点", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "weight/warmup/timeout 都是 URL 方法级参数，不是自有配置文件；",
        "策略只负责选节点；重试/换节点由 D5 的 ClusterInvoker 承担。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """各策略依赖的观测状态与失效边界。"""
    b, y = header("图 3 · 策略依赖的状态与失效边界", "状态不更新时，算法会怎么退化",
                  ["每个策略都依赖一份运行期状态；先查状态，再查算法",
                   "map/selector/RpcStatus 都不主动清理下线节点"])
    y = section(b, y, "① 策略依赖的状态与退化", AMBER)
    y = rows_card(b, y, [
        ("Random", "首候选无 weight/timestamp → 均匀随机"),
        ("RoundRobin", "权重变则 current=0；全 0 权重固定首个"),
        ("LeastActive", "RpcStatus.active 全 0 → 退化为按权重"),
        ("ShortestResponse", "0 次成功 estimate=0；30s 全局异步 reset"),
        ("ConsistentHash", "invokers.hashCode 不变则旧环；权重不参与"),
        ("Adaptive", "无指标附件→load 0；>2*timeout 直接 0"),
    ], color=AMBER, row_h=46)

    y = section(b, y, "② 三条最常踩的失效链", TEAL)
    y = step(b, y, "权重位置", "ClusterInvoker 读 registryUrl；classic invoker 读自身 URL", TEAL)
    y = step(b, y, "预热前提", "timestamp 缺失或 uptime<0，预热分支不走", TEAL)
    y = step(b, y, "Adaptive 回填", "onResponse 无 lb_adaptive 只累计成功不加 load", TEAL, arrow_next=False)

    y = footer_box(b, y + 4, [
        "排障顺序：确认状态是否写入 → 是否过期/重置 → 再看公式；",
        "RpcStatus/selector/map 不自动回收下线节点。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d6-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-loadbalance.png", FIG_DIR / "web" / "fig1-loadbalance.jpg")

    fig2_path = Path("/tmp/dubbo-d6-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-lb-select-flow.png", FIG_DIR / "web" / "fig2-lb-select-flow.jpg")

    fig3_path = Path("/tmp/dubbo-d6-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-state-boundaries.png", FIG_DIR / "web" / "fig3-state-boundaries.jpg")
