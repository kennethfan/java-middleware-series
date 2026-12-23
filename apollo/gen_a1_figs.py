#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A1 内容配图（手机版）：Apollo 配置模型、发布快照与读取合并。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-配置模型与发布快照-figs"
APOLLO = "#c2410c"


def fig1():
    b, y = header("图 1 · Apollo 配置模型与发布", "模板 · 快照 · 灰度分支 · 读取合并",
                  ["AppNamespace 是模板；Namespace 是 appId+cluster+namespace 实例",
                   "Item 草稿 → Release 快照；读取先灰度、再按 Cluster→DC→default"])
    y = section(b, y, "① 坐标与模板：App / Cluster / Namespace", APOLLO)
    y = step(b, y, "App", "appId；组织/负责人；环境不在实体字段", APOLLO)
    y = step(b, y, "AppNamespace", "Format（properties/json/yaml/yml/xml/txt）；IsPublic", APOLLO)
    y = step(b, y, "Cluster", "ParentClusterId=0 父集群；>0 灰度分支；默认 default", APOLLO)
    y = step(b, y, "Namespace", "appId+clusterName+namespaceName；无 format 字段", APOLLO)
    y = step(b, y, "默认引导", "application/properties；default；实例扇出", APOLLO, arrow_next=False)

    y = section(b, y, "② 草稿 → Commit → Release 快照", TEAL)
    y = step(b, y, "Item 草稿", "key/value/type 0..3/lineNum；key 128 / value 20000", TEAL)
    y = step(b, y, "Commit 变更日志", "ChangeSets JSON；只记草稿修改，不断言发布", TEAL)
    y = step(b, y, "Release 快照", "configurations JSON；releaseKey；IsAbandoned", TEAL)
    y = step(b, y, "ReleaseHistory", "releaseId / previousReleaseId / operation", TEAL)
    y = step(b, y, "发布锁", "编辑同人非紧急发布被拒；发布后解锁", TEAL, arrow_next=False)

    y = section(b, y, "③ 灰度分支", AMBER)
    y = step(b, y, "GrayReleaseRule", "branchName / rules / releaseId / branchStatus", AMBER)
    y = step(b, y, "NamespaceBranchService", "父集群下建子 Cluster + 子 Namespace", AMBER)
    y = step(b, y, "分支发布", "父最新 Release + 子 Items 合并覆盖", AMBER)
    y = step(b, y, "主干合并", "主发布自动合并到子分支；各记历史", AMBER, arrow_next=False)

    y = section(b, y, "④ 读取与合并", PURPLE)
    y = step(b, y, "ConfigController", "去 .properties 后缀；normalize；当前 App + 公共", PURPLE)
    y = step(b, y, "AbstractConfigService", "指定 Cluster→dataCenter→default；灰度优先", PURPLE)
    y = step(b, y, "公共 Namespace", "非本 app 追加公共 owner 的 Release", PURPLE)
    y = step(b, y, "合并顺序", "逆序 putAll：低 index 覆盖高 index", PURPLE)
    y = step(b, y, "304 判等", "releaseKey 用 + 拼接；相同返回 304", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", APOLLO)
    y = card(b, y, [
        "服务端 2.5.3 + 客户端 apollo-java 2.5.0",
        "默认 application / default / properties",
        "公共名加 orgId. 前缀；全局唯一；非 properties 带后缀",
        "Portal 默认环境 FAT/UAT/PRO；每环境独立服务/DB",
        "Release 不物理删；回滚置 IsAbandoned；≥2 活跃",
        "灰度分支是子 Cluster/Namespace 下的独立 Release",
        "下一篇 A2：ReleaseMessage 扫描 + 长轮询",
    ], color=APOLLO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/apollo-a1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-domain-release.png", FIG_DIR / "web" / "fig1-domain-release.jpg")
