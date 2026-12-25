#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D9 内容配图（手机版）：超时、重试与线程模型。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-超时重试与线程池-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · 超时、重试与线程模型", "Timeout · Retry · Thread Model",
                  ["Dubbo 3.3.8 · DEFAULT_TIMEOUT=1000ms；retries=2 → 3 次",
                   "timeout 是客户端等待上限，不是服务端中断"])
    y = section(b, y, "① timeout 来源与裁决", DUBBO)
    y = step(b, y, "来源", "countdown→ctx→invocation→method→service→default", DUBBO)
    y = step(b, y, "计算", "calculateTimeout 合并剩余；写 _TO；移除 countdown", DUBBO)
    y = step(b, y, "零超时", "timeout≤0 → TIMEOUT_TERMINATE", DUBBO)
    y = step(b, y, "定时", "HashedWheel 30ms；sent?SERVER(31):CLIENT(30)", DUBBO)
    y = step(b, y, "服务端", "TimeoutFilter 只告警；迟到响应 lateResponse", DUBBO)
    y = step(b, y, "同步", "SYNC→Threadless；调用线程 waitAndDrain", DUBBO)
    y = step(b, y, "异步", "ASYNC/FUTURE→ExecutorRepository 共享池", DUBBO, arrow_next=False)

    y = section(b, y, "② 重试（Cluster 层）", TEAL)
    y = step(b, y, "次数", "retries=2→3 次；RpcContext.retries 一次性", TEAL)
    y = step(b, y, "范围", "biz 不重试；非 biz 换 provider 重选", TEAL)
    y = step(b, y, "放大", "每轮独立 timeout；总耗时≈3×；非幂等=0", TEAL, arrow_next=False)

    y = section(b, y, "③ Dispatcher 与线程", AMBER)
    y = step(b, y, "分层", "Netty IO → Dispatcher → 业务池", AMBER)
    y = step(b, y, "默认", "Dispatcher @SPI(all)；拒绝 Request→100", AMBER)
    y = step(b, y, "分发", "direct/message/execution/connection", AMBER)
    y = step(b, y, "上下文", "ChannelEventRunnable 保存/恢复 ThreadLocalMap", AMBER)
    y = step(b, y, "IO", "iothreads 默认 min(CPU+1,32)；IO≠业务池", AMBER, arrow_next=False)

    y = section(b, y, "④ 线程池与隔离", PURPLE)
    y = step(b, y, "SPI", "ThreadPool @SPI(fixed)：fixed/cached/limited/eager", PURPLE)
    y = step(b, y, "参数", "threads=200；queues=0→SynchronousQueue", PURPLE)
    y = step(b, y, "拒绝", "AbortPolicy：warn+jstack+event+reject", PURPLE)
    y = step(b, y, "仓库", "ExecutorRepository：consumer MAX / provider port", PURPLE)
    y = step(b, y, "隔离", "service-executor attr→serviceKey；否则 port", PURPLE)
    y = step(b, y, "兜底", "缺失/关闭→framework shared cached", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 易错与默认值", DUBBO)
    y = card(b, y, [
        "timeout 是客户端等待，不是服务端中断",
        "retries=2 总共 3 次；无总 deadline",
        "SYNC 用 ThreadlessExecutor；异步才用共享池",
        "默认 Dispatcher=all；IO 线程≠业务池",
        "fixed core=max=200；queues=0 是 SynchronousQueue",
        "默认 isolation，但只有自定义 Executor 才按服务隔离",
        "D10：服务治理与生产问题",
    ], color=DUBBO)
    return svg(y + 20, b)


def fig2():
    """超时与重试的端到端时序。"""
    b, y = header("图 2 · 超时与重试的端到端时序", "一次调用从 timeout 到重试耗尽",
                  ["输入：路由后的候选 + URL/context 参数；输出：Result 或 TIMEOUT",
                   "每轮尝试独立计时；有 countdown 时共享剩余时间"])
    y = section(b, y, "① 计算本次 timeout", DUBBO)
    y = step(b, y, "timeout 来源", "countdown→client ctx→invocation→URL 方法级→服务级→default", DUBBO)
    y = step(b, y, "calculateTimeout", "合并 countdown/CALL_ATTRIBUTE；写 _TO；移除 countdown", DUBBO)
    y = step(b, y, "timeout<=0", "TIMEOUT_TERMINATE：请求不发，也不进入重试", DUBBO, arrow_next=False)

    y = section(b, y, "② 等待与定时", TEAL)
    y = step(b, y, "callback executor", "SYNC 新建 ThreadlessExecutor；异步用共享池", TEAL)
    y = step(b, y, "DefaultFuture", "按 id 建 future；HashedWheel 注册 30ms 粒度任务", TEAL)
    y = step(b, y, "同步等待", "调用线程 waitAndDrain；超时→TIMEOUT_EXCEPTION", TEAL)
    y = step(b, y, "异步", "立即返回 future；回调在池线程完成", TEAL, arrow_next=False)

    y = section(b, y, "③ 到期与完成", AMBER)
    y = step(b, y, "定时任务", "future 为空/已完成跳过；executor 拒绝→100", AMBER)
    y = step(b, y, "notifyTimeout", "isSent? SERVER_TIMEOUT(31):CLIENT_TIMEOUT(30)", AMBER)
    y = step(b, y, "响应到达", "cancel timer、doReceived；迟到响应记 lateResponse", AMBER, arrow_next=False)

    y = section(b, y, "④ Cluster 重试", PURPLE)
    y = step(b, y, "Failover", "len=retries+1；biz 直接抛；i>0 重新 list/路由", PURPLE)
    y = step(b, y, "per-attempt", "每次重新 calculateTimeout；无 deadline 总计≈attempts×timeout", PURPLE)
    y = step(b, y, "有 countdown", "剩余时间递减；<=0 后续直接终止", PURPLE)
    y = step(b, y, "耗尽", "汇总 providers/Tried N times 抛 RpcException", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "timeout 是客户端等待上限，不是服务端中断：服务端可能仍在执行；",
        "非幂等写用 retries=0 或 failfast；迟到响应不会自动取消。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """线程池选择、隔离与回退边界。"""
    b, y = header("图 3 · 请求最终落到哪个线程池", "ExecutorRepository 的选择与回退",
                  ["isolation 是默认模式，但不是“每服务自动一池”",
                   "没有 service Executor 时按 port 共享；池满回 100"])
    y = section(b, y, "① 选择路径", DUBBO)
    y = step(b, y, "ExecutorRepository", "SPI 默认 isolation；ApplicationConfig 默认隔离模式", DUBBO)
    y = step(b, y, "getExecutorSupport", "default→直接 getExecutor(url)；isolation→隔离支持", DUBBO)
    y = step(b, y, "Provider Key", "有 SERVICE_EXECUTOR 属性→serviceKey；否则 port", DUBBO)
    y = step(b, y, "createExecutorIfAbsent", "双层 map；已 shutdown/terminated 移除重建", DUBBO, arrow_next=False)

    y = section(b, y, "② 回退链", TEAL)
    y = step(b, y, "没配 Executor", "provider 按端口共享；consumer 按 Integer.MAX_VALUE", TEAL)
    y = step(b, y, "default + 配了 Executor", "ServiceConfig 打 WARN 并忽略，仍按端口共享", TEAL)
    y = step(b, y, "非 Request / 无 ProviderModel", "DefaultExecutorSupport.getExecutor(url)", TEAL)
    y = step(b, y, "application 已销毁", "GlobalResourcesRepository.getGlobalExecutorService()", TEAL, arrow_next=False)

    y = section(b, y, "③ 队列与拒绝边界", AMBER)
    y = step(b, y, "queues=0", "SynchronousQueue，不是无界队列；满即拒绝", AMBER)
    y = step(b, y, "AbortPolicyWithReport", "WARN + jstack（10 分钟最多一次）+ 事件", AMBER)
    y = step(b, y, "Request 被拒", "sendFeedback → SERVER_THREADPOOL_EXHAUSTED_ERROR(100)", AMBER, arrow_next=False)

    y = section(b, y, "④ 结果", PURPLE)
    y = step(b, y, "同步回调", "DefaultFuture 取回 ThreadlessExecutor，调用线程 drain", PURPLE)
    y = step(b, y, "异步回调", "共享/隔离池执行", PURPLE)
    y = step(b, y, "上下文", "ChannelEventRunnable 保存/恢复 InternalThreadLocalMap", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "排障先看请求实际用的 executor：有无 service Executor、是否 isolation；",
        "再看池参数 threads/queues/拒绝策略，最后看 timeout 与重试。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d9-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-timeout-thread.png", FIG_DIR / "web" / "fig1-timeout-thread.jpg")

    fig2_path = Path("/tmp/dubbo-d9-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-timeout-retry-flow.png", FIG_DIR / "web" / "fig2-timeout-retry-flow.jpg")

    fig3_path = Path("/tmp/dubbo-d9-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-executor-isolation.png", FIG_DIR / "web" / "fig3-executor-isolation.jpg")
