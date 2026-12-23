#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A7 内容配图（手机版）：Apollo vs Nacos 配置分发哲学。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-Apollo-vs-Nacos-figs"
APOLLO = "#c2410c"


def fig1():
    b, y = header("图 1 · Apollo vs Nacos 配置分发哲学", "快照治理 · 长轮询 · dump · gRPC",
                  ["Apollo 2.5.3：Release 快照 + ReleaseMessage + HTTP 长轮询",
                   "Nacos 2.5.5：ConfigInfo + dump/Cache + gRPC 推送"])
    y = section(b, y, "① 模型与发布", APOLLO)
    y = step(b, y, "Apollo Release", "ReleaseKey 快照；一次发布整个 Namespace", APOLLO)
    y = step(b, y, "Nacos ConfigInfo", "dataId+group+tenant；content+md5；无 ReleaseKey", APOLLO)
    y = step(b, y, "Apollo 发布", "Admin 写 DB：Release + ReleaseMessage", APOLLO)
    y = step(b, y, "Nacos 发布", "写 DB + 事件；Beta/Tag 独立 gray 表", APOLLO, arrow_next=False)

    y = section(b, y, "② 通知与缓存", TEAL)
    y = step(b, y, "Apollo 扫描", "每 Config Service 每 1s 扫消息表，批 500", TEAL)
    y = step(b, y, "Apollo 长轮询", "HTTP 60s DeferredResult；setResult 即推送", TEAL)
    y = step(b, y, "Nacos dump", "每节点 DB→磁盘+JVM CacheItem；6h/30s", TEAL)
    y = step(b, y, "Nacos gRPC", "listen + ConfigChangeNotify；HTTP 长轮询回退", TEAL)
    y = step(b, y, "客户端差异", "Apollo /configs+文件兜底；Nacos SDK 订阅/拉取", TEAL, arrow_next=False)

    y = section(b, y, "③ 灰度能力", AMBER)
    y = step(b, y, "Apollo 规则", "appId+IP/Label 或 *；无百分比", AMBER)
    y = step(b, y, "Apollo 分支", "子 Cluster/Namespace+Release；合并/回滚", AMBER)
    y = step(b, y, "Nacos Beta", "betaIps 精确 IP；priority MAX", AMBER)
    y = step(b, y, "Nacos Tag", "Vipserver-Tag 精确；priority MAX-1", AMBER)
    y = step(b, y, "共同点", "都无内置百分比；百分比需网关/扩展", AMBER, arrow_next=False)

    y = section(b, y, "④ 权限、审计与开放", PURPLE)
    y = step(b, y, "Apollo RBAC", "9 PermissionType + app/ns/env/cluster", PURPLE)
    y = step(b, y, "Apollo 开放", "ConsumerToken+限流；旧 Audit+AuditLog", PURPLE)
    y = step(b, y, "Nacos Auth", "AuthPlugin SPI+RBAC；auth 默认关", PURPLE)
    y = step(b, y, "Nacos 权限", "ROLE_ADMIN 全局；console 特例；通配动作", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 集群一致性、HA 与多机房", BLUE)
    y = step(b, y, "Apollo HA", "内嵌 Eureka/Meta；ConfigDB+PortalDB", BLUE)
    y = step(b, y, "Apollo 推送", "DB 扫描+长轮询；同城双机房共享 DB", BLUE)
    y = step(b, y, "Nacos AP", "临时实例 Distro；同步 N-1，1s/5s/3s", BLUE)
    y = step(b, y, "Nacos CP", "持久/元数据 JRaft；10s 写等待", BLUE)
    y = step(b, y, "Nacos 配置", "默认外置 DB+dump；embedded 才 config Raft", BLUE)
    y = step(b, y, "共同边界", "最终一致；无跨机房多活；DB HA 外部", BLUE, arrow_next=False)

    y = section(b, y, "⑥ 选型速记", APOLLO)
    y = card(b, y, [
        "发布治理/灰度分支/RBAC+审计 → Apollo",
        "注册+配置一体/gRPC/轻量集群 → Nacos",
        "轻灰度 Beta/Tag → Nacos；分支回滚 → Apollo",
        "两者均无百分比；Nacos Raft ≠ 配置全 CP",
        "迁移：模型/灰度/权限/HA 重建 + 双发双订阅",
        "Apollo 系列 7 篇完结；下一篇 Dubbo 10 篇",
    ], color=APOLLO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/apollo-a7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-apollo-vs-nacos.png", FIG_DIR / "web" / "fig1-apollo-vs-nacos.jpg")
