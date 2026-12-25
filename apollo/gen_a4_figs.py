#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A4 内容配图（手机版）：Apollo 灰度分支、规则匹配与合并回滚。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 灰度分支全生命周期", "建分支 → 发布 → 规则 → 合并/回滚",
                  ["一个父 Namespace 一个分支；分支初始不复制 Items",
                   "命中规则取分支活跃 Release，否则回退主干"])
    y = section(b, y, "① 创建、发布与规则", APOLLO)
    y = step(b, y, "createBranch", "父集群 parentClusterId=0；建子 Cluster+Namespace", APOLLO)
    y = step(b, y, "分支编辑/发布", "父最新 Release + 子 Items − grayDelKeys", APOLLO)
    y = step(b, y, "branchRelease", "写子 Release；更新规则 releaseId；父坐标记 2", APOLLO)
    y = step(b, y, "PUT .../rules", "URL 绑定坐标；强制 ACTIVE；记 3；发父消息", APOLLO)
    y = section(b, y, "② 读取与主干联动", TEAL)
    y = step(b, y, "客户端读取", "带 ip/label；findRelease 查规则与活跃 Release", TEAL)
    y = step(b, y, "命中规则", "ACTIVE+匹配+Release 活跃→分支；否则主干", TEAL)
    y = step(b, y, "主干发布", "算新主干+分支修改 key；不同才发 5", TEAL)
    y = step(b, y, "合并回主干", "主干无草稿、deleteItems 清空→4；默认删分支 8", TEAL)
    y = step(b, y, "主干回滚", "旧主干→新主干+分支修改；不同才发 6", TEAL)
    y = step(b, y, "放弃分支", "规则 [] + DELETED；记 7；子 Release 父存在时保留", TEAL,
             arrow_next=False)
    y = card(b, y, [
        "操作码：2 灰度发 / 3 规则 / 4 合并主干 / 5 主发合分支",
        "6 回滚合分支 / 7 弃灰度 / 8 合并删灰度",
        "合并清空 deleteItems：分支删除不传播到主干",
        "GHSA-hv72：分支须属于父集群；回滚须同 namespace",
    ], color=BLUE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 规则匹配与分支状态边界", "一条规则如何命中：条件、状态与失败",
                  ["匹配=appId 相等 &&（IP 命中 || Label 命中）",
                   "无百分比；同坐标按 ruleId 升序取首个 ACTIVE 匹配"])
    y = section(b, y, "① 规则项与匹配", PURPLE)
    y = rows_card(b, y, [
        ("clientAppId", "与客户端 appId 忽略大小写相等，无通配"),
        ("clientIpList", "含客户端 IP 或 *；空集合不命中"),
        ("clientLabelList", "含客户端 label 或 *；与 IP 是 OR 关系"),
        ("多规则项", "GrayReleaseRuleCache 任一项命中即命中"),
        ("规则排序", "同坐标按 ruleId 升序；取首个 ACTIVE 且匹配"),
    ], color=PURPLE)
    y = section(b, y, "② 状态与失败边界", AMBER)
    y = rows_card(b, y, [
        ("releaseId=0", "分支从未发布；缓存加载直接跳过"),
        ("branchStatus", "仅 ACTIVE=1 参与匹配；DELETED/MERGED 不参与"),
        ("非 ACTIVE 缓存", "约 2 轮扫描未续期后移除（默认约 120s）"),
        ("命中不活跃", "findActiveOne 失败；回退主干最新活跃 Release"),
        ("规则更新", "插新行删旧行 + 父坐标消息；60s 扫描兜底"),
        ("删除分支", "规则 []；子 Release 父存在时保留供历史"),
        ("合并限制", "主干 itemModifiedCnt>0 拒绝；deleteItems 清空"),
        ("越权防护", "GHSA-hv72：分支须属父集群；回滚须同 namespace"),
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in [("fig1-gray-release", fig1), ("fig2-branch-lifecycle", fig2),
                     ("fig3-rule-states", fig3)]:
        svg_path = Path(f"/tmp/apollo-a4-mobile-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
