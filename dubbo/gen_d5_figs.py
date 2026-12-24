#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D5 内容配图（手机版）：集群容错与路由。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d5-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-cluster-router.png", FIG_DIR / "web" / "fig1-cluster-router.jpg")
