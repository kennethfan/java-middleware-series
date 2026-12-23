#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Apollo 子系列索引页配图（手机版）：7 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("模型、推送与容灾 · 3 篇", "Release 快照 · ReleaseMessage/长轮询 · 本地缓存/降级", BLUE, [
            ("① 配置模型与发布", "AppNamespace/Cluster/Namespace/Item/Release/ReleaseHistory"),
            ("② 配置推送与长轮询", "ReleaseMessage 1s 扫描；60s DeferredResult；releaseKey/304"),
            ("③ 客户端缓存与容灾", "LocalFile 默认磁盘缓存+classpath；SourceType；失败保留旧值"),
        ]),
        ("灰度与回滚 · 1 篇", "分支 + 规则 IP/Label 无百分比；合并/回滚 op 0..8", TEAL, [
            ("④ 灰度发布与回滚", "父子 Cluster/Namespace；GrayReleaseRule；deleteItems；GHSA-hv72"),
        ]),
        ("治理、审计与双机房 · 2 篇", "RBAC/审计/OpenAPI · Eureka/Meta/JDBC Session，共享 DB 双机房", AMBER, [
            ("⑤ 权限、审计与 OpenAPI", "9 PermissionType；双身份；三套审计；Token/AccessKey"),
            ("⑥ 高可用与多机房", "8080/8090/8070；Eureka/Meta；JDBC Session；共享 DB"),
        ]),
        ("横向对比与迁移 · 1 篇", "Release 快照 vs ConfigInfo · 长轮询 vs gRPC 推送", PURPLE, [
            ("⑦ Apollo vs Nacos", "dump/缓存；Beta/Tag vs 分支；AuthPlugin；Distro/JRaft；选型迁移"),
        ]),
    ]
    return knowledge_map(
        "Apollo 子系列 7 篇",
        ["模型/推送/容错 → 灰度 → RBAC/审计/HA → vs Nacos",
         "Apollo 2.5.3 · 核心 5 + 扩展 2 · 约 4.32 万字"],
        groups,
        ["源码版本：Apollo 2.5.3 + apollo-java 2.5.0",
         "7 篇 · 155 张代码截图 · 按 ① → ⑦ 或主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/apollo-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
