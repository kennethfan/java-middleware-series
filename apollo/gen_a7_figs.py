#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A7 内容配图（手机版）：Apollo vs Nacos 配置分发哲学。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次配置发布到客户端生效：端到端对比",
                  "发布到生效：Apollo vs Nacos 对比",
                  ["通知只提示变更；内容由客户端回查/校验",
                   "Apollo 用 304 判等；Nacos 校验 md5"])
    y = section(b, y, "① Apollo 路径", APOLLO)
    y = step(b, y, "发布 Release", "写 Release + ReleaseMessage（同事务，key=app+cluster+ns）", APOLLO)
    y = step(b, y, "扫描消息", "每 Config Service 每 1s 扫表，批 500", APOLLO)
    y = step(b, y, "长轮询", "DeferredResult 60s；命中 setResult / 超时 304", APOLLO)
    y = step(b, y, "客户端回查", "/configs 带 releaseKey；304 保留，200 替换", APOLLO)
    y = section(b, y, "② Nacos 路径", TEAL)
    y = step(b, y, "发布 ConfigInfo", "写 DB + ConfigDataChangeEvent；Beta/Tag 写 gray", TEAL)
    y = step(b, y, "节点 dump", "写本地盘 + JVM ConfigCache；失败靠全量/增量补齐", TEAL)
    y = step(b, y, "gRPC 推送", "BatchListen 订阅；ConfigChangeNotify 通知", TEAL)
    y = step(b, y, "客户端校验", "SDK 拉取/比对 md5；HTTP 长轮询回退", TEAL, arrow_next=False)
    y = card(b, y, [
        "共同点：最终一致；通知只提示变更、不携完整内容",
        "Apollo：ReleaseMessage 扫描 → /configs 回查",
        "Nacos：dump+ConfigCache → gRPC → SDK 校验 md5",
    ], color=BLUE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 一致性、HA 与灰度边界决策", "模型、灰度、权限与集群的边界",
                  ["Raft 不等于配置全 CP；两者都最终一致",
                   "两者都无内置百分比灰度与跨机房多活"])
    y = section(b, y, "① 模型、灰度与治理边界", PURPLE)
    y = rows_card(b, y, [
        ("发布语义", "Apollo 整 Namespace 快照；Nacos 单 dataId 当前内容"),
        ("灰度能力", "Apollo 分支发布/合并/回滚；Nacos Beta/Tag 独立表"),
        ("百分比灰度", "两者均无内置；需网关/客户端/扩展"),
        ("权限模型", "Apollo 多级 RBAC+ConsumerToken；Nacos AuthPlugin 默认关"),
        ("审计能力", "Apollo 三套审计；Nacos 无同等 PortalDB 审计体系"),
        ("迁移要点", "Release/灰度/RBAC 无等价物；需双发双订阅"),
    ], color=PURPLE)
    y = section(b, y, "② 一致性、HA 与选型边界", AMBER)
    y = rows_card(b, y, [
        ("Apollo 配置一致性", "DB+ReleaseMessage 扫描；无 Raft；同城共享 DB"),
        ("Nacos 配置一致性", "默认外置 DB+dump+gRPC；embedded 才 config Raft"),
        ("Nacos 临时实例", "Distro AP；同步 N-1；1s/5s/3s"),
        ("Nacos 持久/元数据", "JRaft CP；write 最多等 10s"),
        ("跨机房多活", "两者均无内建；Apollo 共享 DB / Nacos 外部复制"),
        ("选型提示", "治理重→Apollo；注册+配置一体/轻量→Nacos"),
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in [("fig1-apollo-vs-nacos", fig1), ("fig2-publish-deliver-flow", fig2),
                     ("fig3-boundaries", fig3)]:
        svg_path = Path(f"/tmp/apollo-a7-mobile-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
