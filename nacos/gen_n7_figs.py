#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N7 内容配图（手机版）：Nacos 命名空间、分组、灰度与权限。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-gray-auth.png", FIG_DIR / "web" / "fig1-gray-auth.jpg")
