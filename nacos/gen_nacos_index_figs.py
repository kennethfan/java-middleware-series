#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Nacos 子系列索引页配图（手机版）：8 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("模型、发现与健康 · 3 篇", "三层模型 · gRPC 注册发现/推送 · 健康检查", BLUE, [
            ("① 三层模型", "Namespace/Group/Service；Cluster/Instance；ServiceManager/Client"),
            ("② 注册与发现", "gRPC/HTTP 双代理；订阅推送；ServiceInfo 快照"),
            ("③ 健康检查", "心跳/连接清理；BeatCheck 拦截链；探测；副本过期 3min"),
        ]),
        ("AP 集群 · 1 篇", "Distro 最终一致 · sync/verify · 快照", TEAL, [
            ("④ Distro 最终一致", "ConnectionBasedClient/IpPort；sync 1s/verify 5s；100ms 引擎；快照"),
        ]),
        ("CP 与配置 · 2 篇", "JRaft 持久/元数据 · 配置发布/dump/监听", AMBER, [
            ("⑤ Raft 与 CP", "3 naming groups；JRaftProtocol 10s 写；状态机/快照 1800s"),
            ("⑥ 配置管理与监听", "DB+dump/通知；30s/6h；长轮询单线程；embedded config 组"),
        ]),
        ("治理与实战 · 2 篇", "Namespace/Group/Gray · 容量/延迟/迁移", PURPLE, [
            ("⑦ 命名空间分组与灰度", "Beta/Tag 无百分比；GrayRuleMatch；RBAC/ROLE_ADMIN/console"),
            ("⑧ 容量延迟与迁移", "端口 8848/9848/9849/7848；三条容量链；ZK/Eureka/Apollo 双注册"),
        ]),
    ]
    return knowledge_map(
        "Nacos 子系列 8 篇",
        ["模型/发现/健康 → Distro/JRaft → 配置/灰度/权限 → 实战迁移",
         "Nacos 2.5.5 · 核心 5 + 扩展 3 · 约 4.24 万字"],
        groups,
        ["源码版本：Alibaba Nacos 2.5.5（tag 2.5.5）",
         "8 篇 · 154 张代码截图 · 按 ① → ⑧ 或主题跳读"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
