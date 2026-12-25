#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D5 内容配图（手机版）：集群容错与路由。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-集群容错与路由-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · 集群容错与路由：三段流水线", "Cluster · Invoker · RouterChain",
                  ["Dubbo 3.3.8 · Cluster 选策略 → Invoker 选候选 → doInvoke",
                   "路由：RouterChain 双链 + StateRouter + legacy Router"])
    y = section(b, y, "① Cluster 与调用骨架", DUBBO)
    y = step(b, y, "Cluster", "默认 failover；join(true) 包 filter/interceptor", DUBBO)
    y = step(b, y, "Wrapper", "MockClusterWrapper / ScopeClusterWrapper 套外层", DUBBO)
    y = step(b, y, "invoke", "list→checkInvokers→initLoadBalance→doInvoke", DUBBO)
    y = step(b, y, "select", "sticky；availableCheck；reselectCount=10；LB→reselect", DUBBO)
    y = step(b, y, "context", "invokeWithContext 设 RpcContext/remote；finally 清", DUBBO, arrow_next=False)

    y = section(b, y, "② 容错策略", TEAL)
    y = step(b, y, "Failover", "重试其他 Invoker；总尝试=retries+1；业务异常不重试", TEAL)
    y = step(b, y, "Failfast/Failsafe", "一次失败即抛 / 吞异常返回空结果", TEAL)
    y = step(b, y, "Failback", "首调失败空结果；5s 定时后台重试≤retries", TEAL)
    y = step(b, y, "Forking", "并发 forks；首个正常 Result 胜出；全失败才抛", TEAL)
    y = step(b, y, "Broadcast", "串行全部；percent 控提前中止；有异常最终仍抛", TEAL)
    y = step(b, y, "Available/Mergeable", "首个可用；无 merger 单组；有则 .method/Merger", TEAL)
    y = step(b, y, "ZoneAware/Mock", "preferred→zone→LB；mock force/fail-mock", TEAL, arrow_next=False)

    y = section(b, y, "③ 路由双轨", AMBER)
    y = step(b, y, "RouterChain", "main/backup 两条 SingleRouterChain 热切换", AMBER)
    y = step(b, y, "SingleRouterChain", "先 StateRouter 链→legacy Router；CandidateGuard/Tail", AMBER)
    y = step(b, y, "默认工厂", "tag100/service140/provider-app145/app150/script-app200", AMBER)
    y = step(b, y, "StateRouter", "BitList；doRoute 后 and 交集；shouldFailFast=true", AMBER)
    y = step(b, y, "setInvokers", "backup→main→switchAction→main→backup", AMBER)
    y = step(b, y, "目录", "list 读锁/克隆候选/getSingleChain/doList", AMBER, arrow_next=False)

    y = section(b, y, "④ 条件、标签、脚本路由", PURPLE)
    y = step(b, y, "Condition", "=> 拆 when/then；& AND；, OR；!= 排除", PURPLE)
    y = step(b, y, "Condition 语义", "then 空=黑名单；普通空结果 force=false 回退", PURPLE)
    y = step(b, y, "动态条件", "service/app/provider-app 监听 YAML 条件规则", PURPLE)
    y = step(b, y, "Tag", "provider .tag-router；tag 取 attachment/URL；* 跳过", PURPLE)
    y = step(b, y, "Tag 特性", "层级 beta|team1；有序 dubbo.tag；force.use.tag", PURPLE)
    y = step(b, y, "Script", "type+rule 编译；绑定 invokers/invocation/context", PURPLE)
    y = step(b, y, "Script 结果", "retainAll 交集；异常回落原候选；script-app", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 易错点速记", DUBBO)
    y = card(b, y, [
        "Failover retries 是重试次数：总次数 = retries+1",
        "Broadcast percent 不是容忍失败率；最终仍抛异常",
        "Forking 首个正常 Result（含异常）就胜出",
        "StateRouter 只能裁剪不能新增；双链/Invoker 必须一致",
        "Condition then 空返回空；普通空结果非 force 回退",
        "Tag 无规则/无匹配回退无标签；force.use.tag 才强制",
        "下一步 D6：负载均衡策略源码",
    ], color=DUBBO)
    return svg(y + 20, b)


def fig2():
    """端到端：一次调用经过 Cluster 与 RouterChain 的时序。"""
    b, y = header("图 2 · 一次集群调用的端到端时序", "从 Cluster.invoke 到 provider 返回",
                  ["输入：Invocation；输出：Result 或异常",
                   "每轮重试都重新 list/路由/选节点，避免使用旧候选"])
    y = section(b, y, "① 骨架入口", DUBBO)
    y = step(b, y, "Cluster.join", "join(true) 先包 consumer 过滤链/拦截器", DUBBO)
    y = step(b, y, "ClusterInvoker", "进入具体策略（默认 Failover）", DUBBO)
    y = step(b, y, "invoke", "checkDestroyed → list → checkInvokers", DUBBO)

    y = section(b, y, "② Directory 与路由", TEAL)
    y = step(b, y, "AbstractDirectory", "routerChain 读锁 + invokerRefresh 读锁", TEAL)
    y = step(b, y, "克隆候选", "validInvokers/invokers 快照，避免并发修改", TEAL)
    y = step(b, y, "getSingleChain", "按原列表身份选 main/backup 链", TEAL)
    y = step(b, y, "StateRouter", "先 state 链；结果 and 交集，只裁剪不新增", TEAL)
    y = step(b, y, "legacy Router", "按 compareTo 顺序执行；空结果看 failFast", TEAL)
    y = step(b, y, "checkInvokers", "空 → NO_INVOKER_AVAILABLE_AFTER_FILTER", TEAL)

    y = section(b, y, "③ 选节点与调用", AMBER)
    y = step(b, y, "initLoadBalance", "首候选 URL 方法级 loadbalance，缺省 random", AMBER)
    y = step(b, y, "doInvoke", "策略自己决定循环次数/并发/广播", AMBER)
    y = step(b, y, "select", "sticky → LB → selected/不可用 → reselect", AMBER)
    y = step(b, y, "invokeWithContext", "写 RpcContext/remote；finally 恢复", AMBER)
    y = step(b, y, "Provider", "过滤器 → 业务 → 返回 Result", AMBER, arrow_next=False)

    y = section(b, y, "④ 返回与重试分支", PURPLE)
    y = step(b, y, "成功", "返回结果；Failover 有历史失败时记 warn", PURPLE)
    y = step(b, y, "biz 异常", "isBiz() 直接抛，任何策略都不重试", PURPLE)
    y = step(b, y, "非 biz 异常", "Failover 记 le 后下一轮；Failfast 立即抛", PURPLE)
    y = step(b, y, "耗尽/超时", "汇总抛 RpcException；Forking poll 超时", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "路由先裁剪、LB 再选：空路由在 checkInvokers 就失败，不会进入 LB；",
        "路由结果只能由 invokers 交集得到，不会凭空新增候选。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """容错策略的失败与边界决策表。"""
    b, y = header("图 3 · 容错策略的失败边界", "失败时：重试、跳过还是返回？",
                  ["同一套 invoke/select 骨架，策略只改失败语义",
                   "注意：重试上限、业务异常、并发首个结果、广播 threshold"])
    y = section(b, y, "① 策略对失败的处理", AMBER)
    y = rows_card(b, y, [
        ("Failover（默认）", "非 biz 重试，共 retries+1 次；biz 立即抛；耗尽汇总抛"),
        ("Failfast", "只调 1 次；业务异常原样抛，其他异常包装"),
        ("Failsafe", "吞所有异常，返回空 AsyncRpcResult；调用方不感知"),
        ("Failback", "首调失败返空；后台 5s 定时重试最多 retries 次"),
        ("Forking", "首个正常 Result 胜出（可含业务异常）；全抛才失败"),
        ("Broadcast", "percent 只控提前中止；有异常最终仍抛"),
        ("Available", "第一个可用；全不可用抛，不走 LB"),
        ("Mergeable", "有 merger 并发合并；失败组跳过；无 merger 只调首个可用"),
        ("ZoneAware", "preferred → 同 zone → LB → 首个可用；force 失败抛"),
        ("Mock（Wrapper）", "force 直接 mock；fail-mock 仅非 biz 异常回落"),
    ], color=AMBER, row_h=44)

    y = section(b, y, "② 三条容易记反的边界", DUBBO)
    y = step(b, y, "retries+1", "retries=2 是额外重试 2 次，总尝试 3 次", DUBBO)
    y = step(b, y, "业务异常", "isBiz() 不算调用失败，不进入重试/不触发 mock", DUBBO)
    y = step(b, y, "空路由", "RoutingConflict 上抛；普通空结果看 force/failFast", DUBBO, arrow_next=False)

    y = footer_box(b, y + 4, [
        "非幂等写用 failfast 或 retries=0；Failback 首调已返回空；",
        "Forking 超时不取消已发请求，业务需幂等；percent 不是容忍率。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d5-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-cluster-router.png", FIG_DIR / "web" / "fig1-cluster-router.jpg")

    fig2_path = Path("/tmp/dubbo-d5-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-cluster-call-flow.png", FIG_DIR / "web" / "fig2-cluster-call-flow.jpg")

    fig3_path = Path("/tmp/dubbo-d5-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-strategy-decisions.png", FIG_DIR / "web" / "fig3-strategy-decisions.jpg")
