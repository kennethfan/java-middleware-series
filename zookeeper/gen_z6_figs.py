#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z6 内容配图（手机版）：分布式锁与选主。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-分布式锁与选主-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · 分布式锁与选主", "临时顺序节点 + watch 前驱",
                  ["create -e -s 排队；最小序号持有/当选", "getChildren 无序 → 客户端按序号排序"])

    y = section(b, y, "① 角色与节点", color=GREEN)
    y = card(b, y, ["父路径：持久节点（/locks、/leader）",
                    "候选：EPHEMERAL_SEQUENTIAL（%010d）",
                    "锁：x-<sessionId>-<seq>",
                    "选主：n_<seq>，data = hostname",
                    "序号来自父内部 cversion（Z2）"], color=BLUE)

    y = section(b, y, "② 谁赢 / 谁等", color=GREEN)
    y = card(b, y, ["getChildren → 按序号排序（无序！）",
                    "最小序号 = owner / leader",
                    "其余 exists(直接前驱, watcher)",
                    "前驱删除 → NodeDeleted → 重判",
                    "只唤醒下一位（防惊群，Z3）"], color=TEAL)

    y = section(b, y, "③ WriteLock 流程", color=GREEN)
    y = step(b, y, "create(dir/locks/x-session-)", "EPHEMERAL_SEQUENTIAL", GREEN)
    y = step(b, y, "getChildren + TreeSet<ZNodeName>", "按 Integer 序号排序", GREEN)
    y = step(b, y, "有更小节点？", "是：exists(前驱, LockWatcher)", AMBER)
    y = step(b, y, "前驱删除 → LockWatcher → lock()", "重排：判断自己是否最小", AMBER)
    y = step(b, y, "最小且 isOwner → lockAcquired", "持有；unlock 删除节点 + lockReleased", TEAL, arrow_next=False)

    y = section(b, y, "④ 选主流程", color=GREEN)
    y = step(b, y, "makeOffer：create(n_, hostname)", "EPHEMERAL_SEQUENTIAL；root 预建", GREEN)
    y = step(b, y, "determineElectionStatus", "getChildren + 读 data + IdComparator 排序", GREEN)
    y = step(b, y, "index 0 → becomeLeader", "ELECTED；其余 becomeReady(prev)", AMBER)
    y = step(b, y, "exists(prev, this)", "非空 → READY；null → 递归重判", AMBER)
    y = step(b, y, "前驱删 → NodeDeleted → 重判", "stop() 删除 offer 让位", TEAL, arrow_next=False)

    y = section(b, y, "⑤ 边界与 fencing", color=GREEN)
    y = card(b, y, ["前驱在 getChildren/exists 间消失",
                    "→ LeaderElectionSupport 递归重判",
                    "→ WriteLock 只 warn 返回 false（无 watch）",
                    "ConnectionLoss 重试 10 次 × 递增 500ms",
                    "SessionExpired 直接抛 / FAILED → 重建",
                    "GC 停顿 → 旧 leader 双写窗口",
                    "下游校验单调 token（序号 / czxid）"], color=RED)

    y = section(b, y, "⑥ 生产与参数", color=GREEN)
    y = card(b, y, ["同 session 同 dir 只用 1 个锁实例（非可重入）",
                    "getChildren 无序：必须客户端排序",
                    "序号 Integer 解析；root 必须预建",
                    "回调在 EventThread，勿做重活",
                    "生产：Curator 锁/选主 + ConnectionStateListener",
                    "下一篇 Z7：ZK 运维（脑裂、容量、连接数）"], color=PURPLE)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-lock-election.png", FIG_DIR / "web" / "fig1-lock-election.jpg")
