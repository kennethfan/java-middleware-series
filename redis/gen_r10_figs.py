#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R10 内容配图（手机版）：哨兵 Sentinel。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-哨兵Sentinel-figs"


def fig1():
    b, y = header("图 1 · 哨兵 Sentinel", "主观 → 客观 → 选举 → 转移",
                  ["每一层都在用额外的确认成本", "换更低的误判率"])

    y = section(b, y, "① 主观下线 SDOWN")
    y = card(b, y, ["单个哨兵判断：PING 无响应超过 down_after_period（30s）",
                    "或主库自报从库 / 检测到主库重启（runid 变化）",
                    "→ 标记 SRI_S_DOWN"], color=BLUE)

    y = section(b, y, "② 客观下线 ODOWN")
    y = card(b, y, ["向其他哨兵发 SENTINEL is-master-down-by-addr",
                    "收到肯定回复，标记 SRI_MASTER_DOWN",
                    "自己 + 其他哨兵达到 quorum → SRI_O_DOWN",
                    "回复超过 5 秒会清除"], color=BLUE)

    y = section(b, y, "③ Leader 选举")
    y = card(b, y, ["每个 epoch 只能投一票（sentinelVoteLeader）",
                    "当选需：绝对多数 voters/2+1 且 ≥ quorum",
                    "避免多个哨兵同时执行切换"], color=PURPLE)

    y = section(b, y, "④ 故障转移状态机")
    y = rows_card(b, y, [
        ("WAIT_START", "等选举结果，确认自己是 Leader（超时放弃）"),
        ("SELECT_SLAVE", "slave_priority 小 → repl_offset 大 → runid 字典序小"),
        ("SEND_SLAVEOF_NOONE", "给选中从库发 SLAVEOF NO ONE，让它升主"),
        ("WAIT_PROMOTION", "等它的 INFO 报告 role:master"),
        ("RECONF_SLAVES", "其他从库 SLAVEOF 新主；受 parallel-syncs 限制"),
        ("UPDATE_CONFIG", "更新配置，广播 +switch-master 事件"),
    ], color=TEAL, title_size=16, desc_size=13.5, row_h=46)

    y = section(b, y, "⑤ 默认参数")
    y = card(b, y, ["down-after-milliseconds = 30000（30s）",
                    "failover-timeout = 180000（180s）",
                    "parallel-syncs = 1",
                    "sentinel_publish_period = 2000（2s）"], color=AMBER)

    y = section(b, y, "⑥ 部署提醒")
    y = card(b, y, ["至少 3 个哨兵、奇数个、跨机器 / 可用区",
                    "哨兵是单线程的，不在数据路径上",
                    "客户端必须支持哨兵协议"], color=TEAL)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/redis-r10-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-sentinel.png", FIG_DIR / "web" / "fig1-sentinel.jpg")
