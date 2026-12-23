#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A4 内容配图（手机版）：Apollo 灰度分支、规则匹配与合并回滚。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-灰度发布与回滚-figs"
APOLLO = "#c2410c"


def fig1():
    b, y = header("图 1 · Apollo 灰度分支、规则与合并回滚", "分支 · 规则 · 合并 · 回滚联动",
                  ["一父一分支：子 Cluster + 子 Namespace；分支未发布规则不生效",
                   "规则=appId 相等 && (IP 命中 || Label 命中)；* 全选；无百分比"])
    y = section(b, y, "① 分支与规则模型", APOLLO)
    y = step(b, y, "createBranch", "父 Cluster ParentClusterId=0；建子 Cluster+Namespace", APOLLO)
    y = step(b, y, "子 Cluster / Namespace", "name=时间戳-哈希；不复制 Items/Release", APOLLO)
    y = step(b, y, "GrayReleaseRule", "Rules JSON / ReleaseId 分支 Release / Status 0/1/2", APOLLO)
    y = step(b, y, "RuleItem", "clientAppId + clientIpList/clientLabelList", APOLLO)
    y = step(b, y, "匹配", "appId 相等 && (IP命中 || Label命中)；无百分比", APOLLO, arrow_next=False)

    y = section(b, y, "② 规则加载、匹配与读取", TEAL)
    y = step(b, y, "GrayReleaseRulesHolder", "按 config appId+cluster+ns 缓存；ruleId 排序", TEAL)
    y = step(b, y, "更新通道", "启动全量 + 60s 重扫 + ReleaseMessage 即时重载", TEAL)
    y = step(b, y, "findReleaseIdFromGrayRule", "仅 ACTIVE；匹配首个 releaseId；0 忽略", TEAL)
    y = step(b, y, "ConfigService 读取", "子 Release 活跃→灰度；否则最新主干 Release", TEAL)
    y = step(b, y, "hasGrayReleaseRule", "反向索引 clientAppId+ns+IP/Label", TEAL, arrow_next=False)

    y = section(b, y, "③ 发布、合并与回滚", AMBER)
    y = step(b, y, "分支发布", "父最新 Release + 子 Items − grayDelKeys", AMBER)
    y = step(b, y, "branchRelease", "子 Release + 更新规则 releaseId + 父坐标历史(2)", AMBER)
    y = step(b, y, "主干发布", "新主干 + 分支修改 key；不同才发分支(5)", AMBER)
    y = step(b, y, "分支合并", "updateAndPublish→主 Release(4)；默认删分支(8)", AMBER)
    y = step(b, y, "合并规则", "主干 itemModifiedCnt>0 拒绝；deleteItems 清空", AMBER)
    y = step(b, y, "回滚联动", "旧废弃主干→新主干+分支修改；不同发 6", AMBER, arrow_next=False)

    y = section(b, y, "④ 安全与生命周期", PURPLE)
    y = step(b, y, "deleteBranch", "规则[]+DELETED/MERGED；软删子 Cluster/Namespace", PURPLE)
    y = step(b, y, "子 Release 保留", "父存在时子 Release 保留供父历史引用", PURPLE)
    y = step(b, y, "GHSA-hv72 校验", "checkBranch / parentClusterId / checkSameNamespace", PURPLE)
    y = step(b, y, "Portal 流程", "建分支→改/发布分支→设规则→验证→合并/放弃", PURPLE)
    y = step(b, y, "操作历史 0..8", "3 规则 / 4 合并 / 5 主发分支 / 6 回滚分支", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", APOLLO)
    y = card(b, y, [
        "一父 Namespace 一分支；分支名 yyyyMMddHHmmss-16hex",
        "规则项仅 appId/IP/Label；* 全选；无百分比",
        "规则扫描 apollo.gray-release-rule-scan.interval=60s",
        "分支未发布 releaseId=0 不生效；非 ACTIVE 约 2 轮淘汰",
        "合并清空 deleteItems；默认 deleteBranch=true",
        "主干回滚也回滚分支(op6)；子 Release 保留",
        "下一篇 A5：权限、审计与 OpenAPI",
    ], color=APOLLO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/apollo-a4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-gray-release.png", FIG_DIR / "web" / "fig1-gray-release.jpg")
