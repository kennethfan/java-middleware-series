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


if __name__ == "__main__":
    svg_path = Path("/tmp/rq7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-delay.png", FIG_DIR / "web" / "fig1-delay.jpg")
