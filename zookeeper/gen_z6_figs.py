#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z6 内容配图（手机版）：分布式锁与选主。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 排队到持有/当选", "同一个队列，两种用途",
                  ["输入：候选者建立 EPHEMERAL_SEQUENTIAL 节点",
                   "输出：锁持有者或应用 leader；其余只等前驱"])

    y = section(b, y, "① 主链路", color=GREEN)
    y = step(b, y, "1. 建节点", "锁：x-session-；选主：n_，data=hostname", GREEN)
    y = step(b, y, "2. 客户端排序", "getChildren 无序，按序号排序", GREEN)
    y = step(b, y, "3. 是否队首", "是 → 持有/当选；否 → 找直接前驱", AMBER)
    y = step(b, y, "4. 盯前驱", "exists(prev, watcher) 挂一次性 watch", AMBER)
    y = step(b, y, "5. 前驱消失", "NodeDeleted 回调，重新 getChildren", TEAL)
    y = step(b, y, "6. 重新判定", "自己队首则持有/当选，否则盯新前驱", TEAL)
    y = step(b, y, "7. 释放/让位", "unlock/stop 删节点，唤醒下一位", PURPLE, arrow_next=False)

    y = section(b, y, "② 边界与防护", color=GREEN)
    y = card(b, y, ["getChildren 无序：必须客户端按数值序号排",
                    "前驱在 exists 前消失：重算或重试",
                    "watch 是一次性的：每次醒来都重挂",
                    "会话过期：临时节点自动删，资格失效",
                    "GC 停顿：旧持有者可能还在写，需 fencing"], color=RED)
    y = footer_box(b, y, ["锁与选主共享同一套原语，差别只在节点前缀、data 与回调语义。"], color=TEAL)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 状态与失败边界", "拿不到锁、前驱消失、连接断了怎么办",
                  ["锁：等待 → 队首 → 持有 → 释放",
                   "选主：START → OFFER → DETERMINE → ELECTED/READY"])

    y = section(b, y, "① 锁的等待链", color=GREEN)
    y = rows_card(b, y, [
        ("队首", "isOwner() → lockAcquired()"),
        ("非队首", "exists(直接前驱, LockWatcher) 返回 false"),
        ("前驱删除", "LockWatcher 重入 lock() 重排"),
        ("unlock", "delete(id) → lockReleased() → id=null"),
        ("竞态 exists=null", "无 watch，返回 false，需重试 lock()"),
    ], color=BLUE)

    y = section(b, y, "② 选主状态", color=GREEN)
    y = card(b, y, ["START → OFFER → DETERMINE",
                    "下标 0 → ELECTED；否则 READY 并 watch 前驱",
                    "NodeDeleted（非自己）→ 重新 determine",
                    "exists(prev)=null → 递归 determine",
                    "FAILED → 重建客户端/重新 start"], color=TEAL)

    y = section(b, y, "③ 失败与防护", color=GREEN)
    y = card(b, y, ["ConnectionLoss：重试 10 次，间隔 i×500ms",
                    "SessionExpired：直接抛；选主变 FAILED",
                    "会话过期/GC：旧 leader 仍可能写 → fencing",
                    "watch 自动补挂：同 session 重连 SetWatches（Z3）"], color=AMBER)
    y = footer_box(b, y, ["任何超时都替代不了 fencing：下游用单调 token 拒绝旧持有者。"], color=TEAL)
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-lock-election.png", FIG_DIR / "web" / "fig1-lock-election.jpg")

    svg_path2 = Path("/tmp/zk-z6-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-queue-flow.png",
           FIG_DIR / "web" / "fig2-queue-flow.jpg")

    svg_path3 = Path("/tmp/zk-z6-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-state-boundary.png",
           FIG_DIR / "web" / "fig3-state-boundary.jpg")
