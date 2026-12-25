#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 RQ7 内容配图（手机版）：延迟等级与时间轮定时消息。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-延迟消息与定时-figs"


def fig1():
    b, y = header("图 1 · RocketMQ 延迟消息", "18 个等级与时间轮",
                  ["延迟等级走 SCHEDULE 主题", "任意定时消息（5.x）走 rmq_sys_wheel_timer"])

    y = section(b, y, "① 两套机制")
    y = rows_card(b, y, [
        ("延迟等级 delayLevel", "SCHEDULE_TOPIC_XXXX · 18 级"),
        ("任意时间定时（5.x）", "rmq_sys_wheel_timer · TimerWheel"),
    ], color=BLUE, desc_size=14)

    y = section(b, y, "② 延迟等级：改写 → 到期时间 → 到点重写")
    y = step(b, y, "setDelayLevel(3)", "DELAY_TIME_LEVEL", BLUE)
    y = step(b, y, "HookUtils", "transformDelayLevel", BLUE)
    y = step(b, y, "SCHEDULE_TOPIC", "queueId = level - 1", BLUE)
    y = step(b, y, "tagsCode", "到期时间", BLUE)
    y = step(b, y, "ScheduleService", "到点重写", BLUE, arrow_next=False)
    y = card(b, y, ["offsetTable 持久化到 config/delayOffset.json；重启恢复",
                    "同一等级只有一个队列，串行处理"], color=TEAL)

    y = section(b, y, "③ 18 个等级：messageDelayLevel")
    y = card(b, y, ["1s · 5s · 10s · 30s · 1m · 2m · 3m · 4m · 5m · 6m",
                    "7m · 8m · 9m · 10m · 20m · 30m · 1h · 2h",
                    "level 1..18，queueId = level - 1",
                    "重试延迟也是用这套等级（3 + reconsumeTimes）"], color=AMBER)

    y = section(b, y, "④ 5.x 定时消息：TimerMessageStore + TimerWheel")
    y = step(b, y, "setDelayTimeSec", "TIMER_DELAY_SEC", TEAL)
    y = step(b, y, "transformTimer", "精度 1s · ≤3 天", TEAL)
    y = step(b, y, "wheel_timer", "TIMER_TOPIC", TEAL)
    y = step(b, y, "TimerMessageStore", "7 天槽位", TEAL)
    y = step(b, y, "到点写回", "REAL_TOPIC", TEAL, arrow_next=False)
    y = card(b, y, ["超 3 天 → WHEEL_TIMER_MSG_ILLEGAL",
                    "流控 → WHEEL_TIMER_FLOW_CONTROL",
                    "timerWheelEnable 默认 true"], color=BLUE)

    y = section(b, y, "⑤ 默认值")
    y = card(b, y, ["messageDelayLevel = 18 级",
                    "timerPrecisionMs = 1000ms · timerMaxDelaySec = 3 天",
                    "timerWheelEnable = true · TIMER_WHEEL_TTL_DAY = 7 天",
                    "调度常量 = 1s / 100ms / 10s"], color=TEAL)

    y = section(b, y, "⑥ 记住这几条")
    y = card(b, y, ["两套互斥：delayLevel>0 时 timer 属性会被清掉",
                    "超过最大等级会被 clamp 到 maxDelayLevel",
                    "不是毫秒精确：等级轮询 100ms / 时间轮 1s",
                    "时间轮 TTL 7 天，停机超 7 天可能丢消息"], color=AMBER)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 延迟等级消息的一生", "发送改写 → 到期时间 → 到点重写",
                  ["延迟消息先放进 SCHEDULE 主题暂存",
                   "到期时间藏在 ConsumeQueue 的 tagsCode 里"])

    y = section(b, y, "① 发送：改写到暂存主题")
    y = step(b, y, "setDelayTimeLevel(3)", "写属性 DELAY_TIME_LEVEL", BLUE)
    y = step(b, y, "HookUtils 改写", "超过 maxDelayLevel 则 clamp", BLUE)
    y = step(b, y, "保存原身份", "REAL_TOPIC / REAL_QID", BLUE)
    y = step(b, y, "SCHEDULE_TOPIC_XXXX", "queueId = level - 1", BLUE, arrow_next=False)

    y = section(b, y, "② 写入与到期时间")
    y = step(b, y, "追加 CommitLog", "与普通消息共享日志", TEAL)
    y = step(b, y, "分发到 ConsumeQueue", "SCHEDULE 队列的索引", TEAL)
    y = step(b, y, "tagsCode = 写入时间 + 延迟", "computeDeliverTimestamp(level, ts)", TEAL, arrow_next=False)

    y = section(b, y, "③ 到点投递")
    y = step(b, y, "每级一个定时任务", "从 offsetTable 的 offset 读队列", AMBER)
    y = step(b, y, "读 tagsCode 判断到期", "未到期：100ms 后再看", AMBER)
    y = step(b, y, "messageTimeUp", "清延迟属性、还原真实 topic/queueId", AMBER)
    y = step(b, y, "重写回真实 Topic", "消费者按普通消息收到", AMBER, arrow_next=False)
    y = card(b, y, ["offsetTable 持久化到 delayOffset.json，重启恢复",
                    "同等级只有一个队列，串行；不同等级并行"], color=TEAL)

    y = section(b, y, "④ 关键数字")
    y = card(b, y, ["首次检查 1s；未到期 100ms；异常重试 10s",
                    "18 档：1s 5s 10s 30s 1m ... 1h 2h",
                    "重试延迟 = 3 + reconsumeTimes"], color=BLUE)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 两条延迟路径与边界", "等级延迟 vs 时间轮定时",
                  ["两条路径互斥：delayLevel>0 会清掉 timer 属性",
                   "时间轮面向任意时间，1s 精度、最长 3 天"])

    y = section(b, y, "① 走哪条路径")
    y = rows_card(b, y, [
        ("delayTimeLevel > 0", "等级路径：SCHEDULE 主题，18 档，queue=level-1"),
        ("timer 属性（5.x）", "时间轮：rmq_sys_wheel_timer，1s 精度，≤3 天"),
        ("两者混用", "等级优先，timer 属性被清掉，只走等级路径"),
    ], color=BLUE, desc_size=13.5, row_h=46)

    y = section(b, y, "② 时间轮槽位")
    y = card(b, y, ["Slot 固定 32 字节：timeMs / firstPos / lastPos / num / magic",
                    "7 天 × 86400 秒 = 604800 个槽（1s 精度）",
                    "入队：挂到对应时间槽；出队：到点读出写回真实 Topic",
                    "TimerMessageStore 用多组 enqueue/dequeue 线程推进"], color=TEAL)

    y = section(b, y, "③ 边界与错误码")
    y = rows_card(b, y, [
        ("超过最大等级", "clamp 到 maxDelayLevel，不报错"),
        ("定时超过 3 天", "WHEEL_TIMER_MSG_ILLEGAL"),
        ("timerWheelEnable=false", "WHEEL_TIMER_NOT_ENABLE"),
        ("流控 isReject(deliverMs)", "WHEEL_TIMER_FLOW_CONTROL"),
        ("停机超过 7 天", "槽位可能被覆盖，存在丢消息风险"),
    ], color=AMBER, desc_size=13.5, row_h=44)

    y = section(b, y, "④ 默认值")
    y = card(b, y, ["messageDelayLevel = 18 档（1s ... 2h）",
                    "timerPrecisionMs = 1000 · timerMaxDelaySec = 3 天",
                    "TIMER_WHEEL_TTL_DAY = 7 天",
                    "时间轮主题 = rmq_sys_wheel_timer"], color=BLUE)

    return svg(y + 16, b)


if __name__ == "__main__":
    for i, (fn, name) in enumerate(((fig1, "fig1-delay"),
                                    (fig2, "fig2-level-flow"),
                                    (fig3, "fig3-timer-boundary")), 1):
        svg_path = Path(f"/tmp/rq7-fig{i}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
