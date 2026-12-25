#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N7 内容配图（手机版）：Nacos 命名空间、分组、灰度与权限。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-命名空间分组与灰度-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · 命名空间、分组、灰度与权限", "隔离键 · 灰度匹配 · 查询链 · RBAC",
                  ["配置：tenant+group+dataId；命名：namespace+group+@@service",
                   "灰度：Beta IP / Tag；权限：AuthFilter → RBAC"])
    y = section(b, y, "① 隔离键：Namespace / Group", NACOS)
    y = step(b, y, "NamespaceUtil / tenant_info", "配置 public/blank/null→\"\"；命名默认 public", NACOS)
    y = step(b, y, "GroupKey2", "dataId+group(+tenant)；URL 编码 + 分隔", NACOS)
    y = step(b, y, "NamingUtils", "group@@service；默认 DEFAULT_GROUP", NACOS)
    y = step(b, y, "NamespaceController", "id ^[\\w-]+≤128；CRUD console/namespaces", NACOS, arrow_next=False)

    y = section(b, y, "② 灰度规则、发布与缓存", TEAL)
    y = step(b, y, "GrayRuleManager", "SPI 加载 type_version；内置仅 beta/tag", TEAL)
    y = step(b, y, "BetaGrayRule / TagGrayRule", "ClientIp / Vipserver-Tag；MAX / MAX-1", TEAL)
    y = step(b, y, "ConfigOperationService", "betaIps 优先；写 gray 表+grayName 事件", TEAL)
    y = step(b, y, "ConfigCacheService.dumpGray", "md5/规则/时间戳分支；按 priority 排序", TEAL, arrow_next=False)

    y = section(b, y, "③ 查询链与监听 md5", AMBER)
    y = step(b, y, "DefaultChainRequestExtractor", "appLabels：ClientIp + tag/Vipserver-Tag", AMBER)
    y = step(b, y, "ConfigChainEntryHandler", "读锁+cache；NOT_FOUND / CONFLICT", AMBER)
    y = step(b, y, "GrayRuleMatchHandler", "遍历排序灰度；命中→灰盘 CONFIG_FOUND_GRAY", AMBER)
    y = step(b, y, "SpecialTagNotFoundHandler", "有 tag 无命中→SPECIAL_TAG_CONFIG_NOT_FOUND", AMBER)
    y = step(b, y, "FormalHandler", "正式盘+md5 → CONFIG_FOUND_FORMAL", AMBER)
    y = step(b, y, "ConfigCacheService.getContentMd5", "按标签匹配灰度/正式 md5；监听回查", AMBER, arrow_next=False)

    y = section(b, y, "④ 权限链：AuthFilter → RBAC", PURPLE)
    y = step(b, y, "AuthFilter / @Secured", "auth.enabled；仅注解方法；server identity", PURPLE)
    y = step(b, y, "AuthPluginManager", "system.type → 默认 NacosAuthPluginService", PURPLE)
    y = step(b, y, "validateIdentity", "Bearer/accessToken/用户名密码 → NacosUser", PURPLE)
    y = step(b, y, "validateAuthority", "DefaultAuthenticationManager → RBAC", PURPLE)
    y = step(b, y, "NacosRoleServiceImpl", "ROLE_ADMIN/console 特例；正则+action", PURPLE)
    y = step(b, y, "joinResource", "namespace:group:type/name；* 通配", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", NACOS)
    y = card(b, y, [
        "auth.enabled 默认 false；caching.enabled=true",
        "token expire 18000s；secret 默认空需配置",
        "ROLE_ADMIN 仅 addAdminRole；console/ 仅全局",
        "角色/权限 reload：初始 5s，每 15s",
        "监听键 groupKey；md5 按标签匹配",
        "无命中带 tag 报错；不带 tag 走正式",
        "配置默认 namespace \"\"；命名 public",
        "内置无百分比灰度；GrayRule SPI 扩展",
        "下一篇 N8：容量、延迟与迁移",
    ], color=NACOS)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 灰度发布到命中",
                  "发布 → gray 缓存 → 查询 → 监听 md5",
                  ["beta 优先于 tag；gray 表不改正式配置",
                   "查询按标签命中；带 tag 无命中不回落"])
    y = section(b, y, "① 发布分支", NACOS)
    y = step(b, y, "betaIps 非空?", "是 → BetaGrayRule → gray 表", NACOS)
    y = step(b, y, "tag 非空?", "是 → TagGrayRule → gray 表", NACOS)
    y = step(b, y, "都不为空", "正式发布；灰度分支 return", NACOS)
    y = step(b, y, "publishConfigGray", "construct 规则；校验版本/格式/上限", NACOS)
    y = step(b, y, "ConfigDataChangeEvent", "带 grayName；本地/集群 dump", NACOS, arrow_next=False)

    y = section(b, y, "② 缓存与查询", TEAL)
    y = step(b, y, "dumpGray", "md5/规则/时间戳分别更新", TEAL)
    y = step(b, y, "sortConfigGrays", "priority 降序；同优先级 grayName", TEAL)
    y = step(b, y, "查询链", "Entry → GrayMatch → SpecialTag → Formal", TEAL)
    y = step(b, y, "命中", "灰盘内容 + gray md5 → CONFIG_FOUND_GRAY", TEAL)
    y = step(b, y, "未命中", "带 tag → SPECIAL_TAG_CONFIG_NOT_FOUND", TEAL, arrow_next=False)

    y = section(b, y, "③ 监听", AMBER)
    y = step(b, y, "getContentMd5", "按 ip/tag/labels 匹配首个灰度", AMBER)
    y = step(b, y, "isUptodate", "不同才回查；同 md5 不通知", AMBER, arrow_next=False)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 隔离键、灰度与权限的失败边界",
                  "默认值、未命中与 403 分别来自哪里",
                  ["配置默认 tenant 空串；命名默认 public",
                   "灰度无命中带 tag 报错；鉴权失败看配置与 RBAC"])
    y = section(b, y, "① 隔离键", NACOS)
    y = rows_card(b, y, [
        ("配置 namespace", "blank/public/null → 默认空串；展示 public"),
        ("命名 namespace", "默认 public；Service 三元键 ns+group+name"),
        ("配置 groupKey", "dataId+group(+tenant)，URL 编码 + 连接"),
        ("命名组合名", "group@@service；无 @@ 时 group 默认"),
        ("删除 namespace", "只删 tenant_info；不级联资源"),
    ], color=NACOS)

    y = section(b, y, "② 灰度失败分支", TEAL)
    y = step(b, y, "发布走灰度?", "betaIps 优先；否则 tag；否则正式", TEAL)
    y = step(b, y, "规则类存在且合法?", "否 → VERSION/FORMAT_INVALID", TEAL)
    y = step(b, y, "查询带标签?", "标签匹配首个 priority 灰度 → 命中", TEAL)
    y = step(b, y, "带 tag 无命中?", "SPECIAL_TAG_CONFIG_NOT_FOUND，不回落", TEAL)
    y = step(b, y, "无 tag / 不匹配", "正式 CONFIG_FOUND_FORMAL", TEAL, arrow_next=False)

    y = section(b, y, "③ 权限失败分支", AMBER)
    y = card(b, y, [
        "auth.enabled=false → 所有请求直接放行",
        "无 @Secured → AuthFilter 不进入鉴权",
        "system.type 找不到插件 → enableAuth=false",
        "server identity 为空 → 集群鉴权失败 403",
        "身份失败/无权限 → 按实现返回 401/403",
        "ROLE_ADMIN 全局；console/ 仅全局管理员",
        "角色/权限缓存 15s；改权限需等刷新",
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-gray-auth.png", FIG_DIR / "web" / "fig1-gray-auth.jpg")

    svg_path = Path("/tmp/nacos-n7-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-gray-flow.png", FIG_DIR / "web" / "fig2-gray-flow.jpg")

    svg_path = Path("/tmp/nacos-n7-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-gray-boundary.png", FIG_DIR / "web" / "fig3-gray-boundary.jpg")
