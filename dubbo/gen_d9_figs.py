#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D9 内容配图（手机版）：超时、重试与线程模型。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-timeout-thread.png", FIG_DIR / "web" / "fig1-timeout-thread.jpg")
