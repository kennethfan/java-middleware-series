#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A1 内容配图（手机版）：Apollo 配置模型、发布快照与读取合并。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次配置变更的端到端链路", "编辑 → 发布快照 → 读取选版 → 304/200",
                  ["写侧只认 Release 快照，读侧按坐标降级并合并",
                   "未发布不可见；合并低 index 覆盖高 index"])
    y = section(b, y, "① 写侧：草稿到不可变快照", APOLLO)
    y = step(b, y, "Item 保存", "校验 key≤128、value≤20000；注释行可存", APOLLO)
    y = step(b, y, "Commit 提交", "ChangeSets 记新增/修改/删除与旧值，仍不可见", APOLLO)
    y = step(b, y, "checkLock + 读 Items", "同人非紧急发布被拒；空 key 跳过，保持顺序", APOLLO)
    y = step(b, y, "Release 快照", "releaseKey + 全量 JSON 落库；解锁并记历史", APOLLO)
    y = section(b, y, "② 读侧：定位、选版与判等", TEAL)
    y = step(b, y, "GET /configs", "去 .properties 后缀，按公共名/大小写归一", TEAL)
    y = step(b, y, "loadConfig 降级", "指定 Cluster → dataCenter → default", TEAL)
    y = step(b, y, "findRelease 选版", "灰度规则命中且 Release 活跃则优先，否则主干", TEAL)
    y = step(b, y, "304 或 200", "多 releaseKey 用 + 拼接；相等 304，否则合并", TEAL,
             arrow_next=False)
    y = card(b, y, [
        "不变量 1：客户端版本只由 releaseKey 判等",
        "不变量 2：releases 逆序 putAll，本应用先、公共后",
        "不变量 3：任何一步读不到 Release 才回退下一层",
    ], color=BLUE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 读取决策树与失败边界", "为什么读到这份值：降级、合并、404",
                  ["每次 findRelease 先灰度规则，再最新活跃 Release",
                   "本应用 Release 在低 index，覆盖公共 owner 同名 key"])
    y = section(b, y, "① 逐级查找与合并", PURPLE)
    y = rows_card(b, y, [
        ("① 指定 Cluster", "非 default 先查；有活跃 Release 即返回"),
        ("② dataCenter 降级", "非空且≠cluster 时再查一层；无则继续"),
        ("③ default 兜底", "仍无则看公共；主干版本从这里兜底"),
        ("④ 灰度优先", "规则 ACTIVE+匹配+Release 活跃；否则主干"),
        ("⑤ 公共 Namespace", "不属于本 app 时追加 owner 的 Release"),
        ("⑥ 合并覆盖", "releases 逆序 putAll：低 index 覆盖高 index"),
        ("⑦ releaseKey 判等", "多段用 + 连接；与请求相等返回 304"),
        ("⑧ 空结果", "releases 为空返回 404 并记 NotFound"),
    ], color=PURPLE)
    y = section(b, y, "② 入口归一与部署边界", TEAL)
    y = footer_box(b, y, [
        "入口先去 .properties 后缀，再按公共名/大小写归一",
        "公共名带 orgId. 前缀且全局唯一；发布一次全局生效",
        "环境在 Portal/部署层：各环境独立服务与 DB",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in [("fig1-domain-release", fig1), ("fig2-publish-read-flow", fig2),
                     ("fig3-read-decision", fig3)]:
        svg_path = Path(f"/tmp/apollo-a1-mobile-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
