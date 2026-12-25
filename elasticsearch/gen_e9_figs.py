#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E9 内容配图（手机版）：集群选主与脑裂防护。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-集群选主与脑裂防护-figs"


def fig1():
    b, y = header("图 1 · 集群选主与脑裂防护", "多数派选主，term 防旧主",
                  ["Zen2：没有 minimum_master_nodes", "3 个 master-eligible 才容错 1 台；2 个不行"])

    y = section(b, y, "① 核心概念")
    y = card(b, y, ["VotingConfiguration：voted*2 > size",
                    "选举：lastCommitted + lastAccepted 各自多数",
                    "发布：lastCommitted + latestPublished 各自多数",
                    "term 单调递增；同 term version 严格递增",
                    "旧主/旧消息 → CoordinationStateRejectedException"], color=BLUE)

    y = section(b, y, "② 发现与 bootstrap")
    y = step(b, y, "discovery.seed_hosts / seed_providers", "找 peer；discovery.type 默认 multi-node", BLUE)
    y = step(b, y, "cluster.initial_master_nodes", "仅首次 bootstrap；匹配 node name/地址", BLUE)
    y = step(b, y, "ClusterBootstrapService", "requirements 凑够多数 → 初始投票配置", TEAL)
    y = step(b, y, "Cluster UUID 固定", "之后重启不再 bootstrap", TEAL, arrow_next=False)

    y = section(b, y, "③ 选主时序")
    y = step(b, y, "LeaderChecker 失败 ×3", "1s 间隔 / 10s 超时 / retry 3", AMBER)
    y = step(b, y, "PreVoteRequest", "已有 leader → 拒绝（leader 重选除外）", AMBER)
    y = step(b, y, "isElectionQuorum", "预投票凑够 → startElection", AMBER)
    y = step(b, y, "StartJoinRequest", "term = max(currentTerm, maxTermSeen)+1", AMBER)
    y = step(b, y, "handleStartJoin → Join", "提 term、清票、带 lastAccepted 版本", AMBER)
    y = step(b, y, "handleJoin 收票", "electionWon → becomeLeader()", AMBER, arrow_next=False)

    y = section(b, y, "④ 发布与提交")
    y = step(b, y, "PublishRequest", "leader 校验 LEADER & term；只一个在途", TEAL)
    y = step(b, y, "follower 校验", "term 一致 + version 递增 → lastAccepted", TEAL)
    y = step(b, y, "PublishResponse", "达到 isPublishQuorum", TEAL)
    y = step(b, y, "ApplyCommitRequest", "广播 → handleCommit 应用", TEAL, arrow_next=False)

    y = section(b, y, "⑤ 故障检测与模式")
    y = card(b, y, ["FOLLOWER / CANDIDATE / LEADER",
                    "LeaderChecker：1s / 10s / 3 次失败",
                    "FollowersChecker：1s / 10s / 3 次失败",
                    "publish.timeout 30s · info_timeout 10s",
                    "凑不够 quorum / 超时 → 下台 CANDIDATE"], color=RED)

    y = section(b, y, "⑥ 投票配置维护")
    y = card(b, y, ["auto_shrink_voting_configuration = true",
                    "target = max(奇数化(live), minimum 3)",
                    "新配置必须 hasQuorum(liveNodes)",
                    "下线：exclusion API → 等缩小 → 关节点 → 清除",
                    "加节点由 Reconfigurator 在后续发布调整"], color=AMBER)

    y = section(b, y, "⑦ 脑裂防线与速答")
    y = card(b, y, ["PreVote 防打断；term 单调防旧主",
                    "选举 / 发布都需两个配置各自多数",
                    "2 个 master-eligible：一台挂 = 无仲裁",
                    "initial_master_nodes 只首次用，之后别留",
                    "master GC 停顿 → 多数派选新主，旧主降级",
                    "Zen2 不是 Raft；文档复制是 primary-based"], color=PURPLE)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 选主与发布流程", "从发现到提交，都要多数",
                  ["选举要两个配置各自多数", "发布也拿到多数 ack 才提交"])

    y = section(b, y, "① 发现与首次 bootstrap")
    y = step(b, y, "discovery.seed_hosts", "找到 peer；默认 multi-node", BLUE)
    y = step(b, y, "ClusterBootstrapService", "initial_master_nodes 凑够多数", BLUE)
    y = step(b, y, "初始投票配置", "占位节点 + 固定 cluster UUID", BLUE, arrow_next=False)

    y = section(b, y, "② 选举：term 更高才有效")
    y = step(b, y, "LeaderChecker 失败", "1s / 10s / 3 次 → CANDIDATE", AMBER)
    y = step(b, y, "PreVoteRequest", "已有 leader → 拒绝", AMBER)
    y = step(b, y, "startElection", "term = max(current, maxSeen) + 1", AMBER)
    y = step(b, y, "StartJoinRequest → Join", "handleJoin 收票 → electionWon", AMBER)
    y = step(b, y, "becomeLeader", "isElectionQuorum：双配置多数", AMBER, arrow_next=False)

    y = section(b, y, "③ 发布与提交")
    y = step(b, y, "PublishRequest", "term 匹配、version 严格递增", TEAL)
    y = step(b, y, "PublishResponse", "follower 记录 lastAccepted 后 ack", TEAL)
    y = step(b, y, "isPublishQuorum", "双配置多数 → ApplyCommitRequest", TEAL)
    y = step(b, y, "handleCommit", "各节点应用提交状态", TEAL, arrow_next=False)

    y = section(b, y, "④ 失败与拒绝分支")
    y = card(b, y, ["票不够 → 留在 CANDIDATE 重试 PreVote",
                    "publish 凑不够 → FailedToCommitClusterState",
                    "publish.timeout 30s → 取消发布并下台",
                    "旧 term / 同 term 旧 version → 拒绝",
                    "Join 携带状态比本节点新 → 拒绝"], color=RED, line_h=26)

    y = footer_box(b, y + 2, [
        "term 单调：旧主消息自带旧 term，无法覆盖新主",
        "version 同 term 严格递增：重复/乱序发布被拒",
    ])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 节点模式与分区边界", "FOLLOWER / CANDIDATE / LEADER",
                  ["模式切换由 term 与多数票决定", "分区时只有多数侧能提交"])

    y = section(b, y, "① 三种模式")
    y = card(b, y, ["FOLLOWER：跟随 leader，收 PublishRequest",
                    "  心跳/检查失败 → CANDIDATE",
                    "CANDIDATE：PreVote → 拉 Join 票",
                    "  electionWon → LEADER；失败继续重试",
                    "LEADER：发心跳与发布状态",
                    "  见更高 term → FOLLOWER；publish 超时 → CANDIDATE"],
           color=BLUE, line_h=26)

    y = section(b, y, "② 分区场景")
    y = card(b, y, ["3 节点分成 2 + 1：",
                    "  多数侧 2/3 可选主、可发布",
                    "  少数侧 1/3 拿不到 quorum，停止提交",
                    "2 节点分成 1 + 1：",
                    "  两边都 < 2/2，集群不可用但不脑裂",
                    "旧主恢复：见更高 term 降级，旧发布被拒"], color=RED, line_h=26)

    y = section(b, y, "③ 容量与边界")
    y = card(b, y, ["3 个 master-eligible：容错 1 台",
                    "2 个：挂 1 台即无仲裁，无容错",
                    "5 个：容错 2 台，但 quorum/发布更重",
                    "奇数配置；自动收缩至少保留 3",
                    "pre-vote 防落后节点用高 term 打断健康主"], color=TEAL, line_h=26)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-election-splitbrain.png", FIG_DIR / "web" / "fig1-election-splitbrain.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-election-flow.png", FIG_DIR / "web" / "fig2-election-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-splitbrain-state.png",
           FIG_DIR / "web" / "fig3-splitbrain-state.jpg")
