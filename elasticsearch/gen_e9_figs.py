#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E9 内容配图（手机版）：集群选主与脑裂防护。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-election-splitbrain.png", FIG_DIR / "web" / "fig1-election-splitbrain.jpg")
