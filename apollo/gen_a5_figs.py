#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A5 内容配图（手机版）：Apollo 权限、审计与 OpenAPI。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-权限审计与开放平台-figs"
APOLLO = "#c2410c"


def fig1():
    b, y = header("图 1 · Apollo 权限、审计与 OpenAPI", "权限模型 · 双身份 · 三套审计 · 两套凭据",
                  ["User/Consumer 共享 RBAC；superAdmin 配置列表（SQL 种子 apollo）",
                   "OpenAPI=ConsumerToken；Config Service=AccessKey 签名"])
    y = section(b, y, "① 权限模型：Permission + Role", APOLLO)
    y = step(b, y, "Permission", "PermissionType + TargetId；共 9 个权限点", APOLLO)
    y = step(b, y, "Role 关联", "Role + RolePermission；UserRole / ConsumerRole", APOLLO)
    y = step(b, y, "角色名/目标", "RoleType+appId+ns(+env) / +appId+env+cluster", APOLLO)
    y = step(b, y, "修改/发布命中", "namespace(env无关/env)/cluster；三候选任一", APOLLO)
    y = step(b, y, "superAdmin", "Portal 配置列表；SQL 种子 apollo；直接放行", APOLLO, arrow_next=False)

    y = section(b, y, "② 判定与开关", TEAL)
    y = step(b, y, "AbstractPermissionValidator", "三选一；Assign/Create target appId", TEAL)
    y = step(b, y, "UserPermissionValidator", "appAdmin；private ns switch=true 要 CreateNamespace", TEAL)
    y = step(b, y, "UnifiedPermissionValidator", "UserTypeResolver 设 USER/CONSUMER；委托", TEAL)
    y = step(b, y, "PortalConfig 开关", "createApp/manageMaster 默认 false；privateNs=true", TEAL, arrow_next=False)

    y = section(b, y, "③ OpenAPI：ConsumerToken 与过滤链", AMBER)
    y = step(b, y, "双路径身份", "Portal 会话 USER（-99 跳过 token）/ Consumer CONSUMER", AMBER)
    y = step(b, y, "ConsumerToken", "sha256(appId|yyyyMMddHHmmss|salt)；默认 2099-01-01", AMBER)
    y = step(b, y, "ConsumerAuthenticationFilter", "Authorization 原始 token；401/429；rateLimit 0 不限", AMBER)
    y = step(b, y, "Consumer 权限", "有 CreateNamespace 可改/发该 app；无 superAdmin", AMBER)
    y = step(b, y, "ConsumerAudit", "非 GET 异步；队列 10000 / 批100每5s", AMBER)
    y = step(b, y, "读接口边界", "很多 GET 无 per-app @PreAuthorize；网关补充", AMBER, arrow_next=False)

    y = section(b, y, "④ 审计与 AccessKey", PURPLE)
    y = step(b, y, "旧 Audit", "AuditService：EntityName/Id/Op INSERT/UPDATE/DELETE", PURPLE)
    y = step(b, y, "apollo-audit", "框架 false；Portal 包 true；@ApolloAuditLog", PURPLE)
    y = step(b, y, "AuditLog", "Trace/Span/Operator/OpType；查询仅 superAdmin", PURPLE)
    y = step(b, y, "数据影响", "AuditLogDataInfluence 字段/old/new；HTTP 注入 trace", PURPLE)
    y = step(b, y, "AccessKey", "AppId/Secret/Mode；上限 5；仅 appAdmin 管理", PURPLE)
    y = step(b, y, "签名校验", "Timestamp+HMAC-SHA1；60s；FILTER 强制/OBSERVER 观察", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", APOLLO)
    y = card(b, y, [
        "superAdmin SQL 种子 apollo；9 PermissionType",
        "createApp/manageMaster 默认 false；privateNs=true",
        "ConsumerToken salt SQL 种子 someSalt；必须改",
        "Portal 会话可调 OpenAPI；无 token 时走 USER 权限",
        "审计 Portal 包默认开；查询仅超管；ConsumerAudit 有损",
        "AccessKey secret 32hex 明文；先禁后删",
        "GHSA-v8jm 路径规范化在 2.5.3",
        "下一篇 A6：高可用与多机房部署",
    ], color=APOLLO)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 权限与 OpenAPI 请求端到端流程",
                  "认证 → 身份路由 → 权限判定 → 审计",
                  ["Portal 用户与 OpenAPI Consumer 共享 RBAC，但校验器不同",
                   "三个 filter 顺序：-99 会话 / -98 token / -97 身份"])
    y = section(b, y, "① 认证与身份路由", APOLLO)
    y = step(b, y, "进入 Portal / OpenAPI", "Portal 会话，或 Authorization 放原始 token", APOLLO)
    y = step(b, y, "PortalUserSessionFilter", "order -99：识别 Portal 会话，打已认证属性", APOLLO)
    y = step(b, y, "ConsumerAuthenticationFilter", "order -98：/openapi/* 校验 token；401/429", APOLLO)
    y = step(b, y, "UserTypeResolverFilter", "order -97：设 authType=USER 或 CONSUMER", APOLLO)
    y = section(b, y, "② 权限判定与写操作", TEAL)
    y = step(b, y, "UnifiedPermissionValidator", "按 authType 委托 User/Consumer 校验器", TEAL)
    y = step(b, y, "UserPermissionValidator", "superAdmin 直通；三候选任一命中", TEAL)
    y = step(b, y, "ConsumerPermissionValidator", "有 CreateNamespace 即放行改/发全 app", TEAL)
    y = step(b, y, "业务写接口", "@PreAuthorize 通过后执行，角色/发布落库", TEAL)
    y = step(b, y, "审计落库", "AuditLog+DataInfluence / 旧 Audit / ConsumerAudit", TEAL)
    y = step(b, y, "AccessKey 链路", "Config 客户端：FILTER 强制 HMAC-SHA1，OBSERVER 观察", TEAL,
             arrow_next=False)
    y = card(b, y, [
        "superAdmin=Portal 配置列表（SQL 种子 apollo）",
        "ConsumerToken=sha256(appId|时间|salt)，默认 2099-01-01",
        "AccessKey 只覆盖配置读取/文件/长轮询路径",
        "ConsumerAudit 仅记非 GET，异步有损",
        "审计查询：新审计开启后仅 superAdmin",
    ], color=BLUE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 权限与凭据边界决策", "谁能做什么：角色、开关与凭据边界",
                  ["Consumer 无 superAdmin；有 CreateNamespace 可改全 app",
                   "AccessKey 与 ConsumerToken 是两套独立凭据"])
    y = section(b, y, "① 权限开关与默认值", PURPLE)
    y = rows_card(b, y, [
        ("创建应用开关", "默认 false 不限制；true 需 CreateApplication"),
        ("管理 Master 开关", "默认 false 不限制；true 需 ManageAppMaster"),
        ("私有 Namespace", "默认 true：appAdmin 可建；公共仍需 CreateNamespace"),
        ("修改/发布判定", "env 无关/单 env/cluster 三候选任一命中"),
        ("Consumer 权限", "CreateNamespace 可改/发全 app；不可 superAdmin"),
        ("审计默认", "框架 false / Portal 包 true；开启后查询仅 superAdmin"),
    ], color=PURPLE)
    y = section(b, y, "② 凭据与失败边界", AMBER)
    y = rows_card(b, y, [
        ("ConsumerToken", "Authorization 原始 token；过期/无则 401"),
        ("Token 限流", "rateLimit>0 走 Guava；超限 429；0 不限"),
        ("ConsumerAudit", "仅非 GET，队列 10000/批 100/5s，可能丢"),
        ("AccessKey", "FILTER 强制 HMAC-SHA1；OBSERVER 只预检日志"),
        ("AccessKey 管理", "仅 appAdmin；每 app 上限 5；先禁后删"),
        ("路径解析", "2.5.3 GHSA-v8jm：先剥矩阵参数再解码，防绕过"),
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in [("fig1-rbac-audit-openapi", fig1), ("fig2-auth-flow", fig2),
                     ("fig3-permission-boundaries", fig3)]:
        svg_path = Path(f"/tmp/apollo-a5-mobile-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
