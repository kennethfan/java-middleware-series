#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D8 内容配图（手机版）：序列化与安全。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-序列化-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · 序列化：SPI、Hessian2、Fastjson2 与安全", "Hessian2 · Fastjson2",
                  ["Dubbo 3.3.8 · 内置仅 hessian2(2) / fastjson2(23)；默认 hessian2",
                   "prefer_serialization → serialization → DUBBO_DEFAULT_SERIALIZATION"])
    y = section(b, y, "① SPI 与选择", DUBBO)
    y = step(b, y, "Serialization", "getContentTypeId≤31；serialize/deserialize→Input/Output", DUBBO)
    y = step(b, y, "ObjectInput/Output", "primitive + readObject/writeObject + RPC 方法", DUBBO)
    y = step(b, y, "默认", "默认 hessian2；DUBBO_DEFAULT_SERIALIZATION", DUBBO)
    y = step(b, y, "选择链", "prefer→serialization→默认；allSerializations 追加", DUBBO)
    y = step(b, y, "包装", "DefaultSerializationExceptionWrapper 统一 IOException", DUBBO)
    y = step(b, y, "服务 ID", "ProtocolSerializationWrapper→PermittedKeeper", DUBBO, arrow_next=False)

    y = section(b, y, "② Hessian2", TEAL)
    y = step(b, y, "入口", "ID=2；x-application/hessian2；需 Hessian2Output 类", TEAL)
    y = step(b, y, "Factory", "Hessian2FactoryManager 按 ClassLoader 缓存；读取按 TCCL", TEAL)
    y = step(b, y, "Serializable", "默认要求；allowNonSerializable 仅 checkSerializable=false 生效", TEAL)
    y = step(b, y, "序列化器", "writeReplace→JavaSerializer；否则 UnsafeSerializer；Record", TEAL)
    y = step(b, y, "白名单", "whitelist=true→allow+STRICT；否则 deny", TEAL)
    y = step(b, y, "兼容", "字段名/类型匹配；transient 跳过", TEAL, arrow_next=False)

    y = section(b, y, "③ Fastjson2（JSONB）", AMBER)
    y = step(b, y, "入口", "ID=23；text/jsonb；需 JSONB；key 是 fastjson2", AMBER)
    y = step(b, y, "写", "JSONB.toBytes(WriteClassName/FieldBased/...)+4B 长度", AMBER)
    y = step(b, y, "读", "4B 长度→JSONB.parseObject→ClassUtils.isMatch", AMBER)
    y = step(b, y, "安全", "Fastjson2SecurityManager extends ContextAutoType", AMBER)
    y = step(b, y, "状态", "STRICT 抛 allow list；WARN deny/其他 warn", AMBER)
    y = step(b, y, "类型", "readObject(cls,Type) 忽略 Type；creator 按 TCCL", AMBER, arrow_next=False)

    y = section(b, y, "④ 三层安全", PURPLE)
    y = step(b, y, "默认", "SerializeCheckStatus 默认 STRICT（DEFAULT_STATUS=STRICT）", PURPLE)
    y = step(b, y, "配置", "serialize-check-status / openCheckClass / blockAll", PURPLE)
    y = step(b, y, "allowlist", "allowlist（158 行）+ 应用资源 + 系统属性", PURPLE)
    y = step(b, y, "blocklist", "blockedlist；disallow 优先于 allow", PURPLE)
    y = step(b, y, "自动信任", "autoTrust=true；registerInterface 递归方法/字段", PURPLE)
    y = step(b, y, "检查器", "DefaultSerializeClassChecker FNV 前缀 + Serializable", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值/易错点", DUBBO)
    y = card(b, y, [
        "内置只有 hessian2、fastjson2；其余无默认模块",
        "ID：hessian2=2、fastjson2=23；≤31；重复先到先得",
        "默认 STRICT，不是 WARN；openCheckClass=false 关闭",
        "Hessian2 默认要 Serializable；allowNonSerializable 不够",
        "Fastjson2 是 JSONB；每对象 4B 长度；带类名",
        "服务配 fastjson2 仍含默认 hessian2",
        "下一步 D9：超时、重试、线程池与调度",
    ], color=DUBBO)
    return svg(y + 20, b)


def fig2():
    """端到端：选择、发送、接收与失败。"""
    b, y = header("图 2 · 从选择到反序列化的端到端流程", "一次 RPC 里的序列化路径",
                  ["输入：请求/响应对象；输出：参数/返回值与错误",
                   "选择链：prefer_serialization → serialization → 默认"])
    y = section(b, y, "① 选择与注册", DUBBO)
    y = step(b, y, "prefer_serialization", "按列表顺序找第一个已加载实现", DUBBO)
    y = step(b, y, "serialization", "单值指定；缺省看全局默认", DUBBO)
    y = step(b, y, "DUBBO_DEFAULT", "默认 hessian2；可系统属性/环境变量覆盖", DUBBO)
    y = step(b, y, "allSerializations", "prefer + serialization + 默认，去重", DUBBO)
    y = step(b, y, "ProtocolSerializationWrapper", "export 时把 ID 注册进 PermittedKeeper", DUBBO, arrow_next=False)

    y = section(b, y, "② 发送端编码", TEAL)
    y = step(b, y, "选 Serialization", "invocation 的 SERIALIZATION_ID 优先，其次 URL", TEAL)
    y = step(b, y, "serialize", "返回 ObjectOutput；Hessian2/JSONB 写字节", TEAL)
    y = step(b, y, "写请求体", "version/service/ver/method/desc/args/attachments", TEAL)
    y = step(b, y, "写响应体", "flag 0..5；附件由请求版本决定", TEAL)
    y = step(b, y, "心跳", "null 字节缓存；响应按 HeartBeatResponse.proto", TEAL, arrow_next=False)

    y = section(b, y, "③ 接收端与检查", AMBER)
    y = step(b, y, "服务级 ID", "keyWithoutGroup 查 permitted 集合；不在→拒绝", AMBER)
    y = step(b, y, "类级白名单", "STRICT：不在 allow→not in allow list", AMBER)
    y = step(b, y, "Serializable", "Hessian2/Fastjson2 各自的 checkSerializable", AMBER)
    y = step(b, y, "反序列化", "Hessian2 字段名/类型；JSONB 4B 长度", AMBER)
    y = step(b, y, "还原", "参数类型/返回值/异常/附件", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败边界", PURPLE)
    y = step(b, y, "名称不存在", "No such extension ... by name", PURPLE)
    y = step(b, y, "ID 不存在", "Unrecognized serialize type from consumer", PURPLE)
    y = step(b, y, "服务拒绝", "Unexpected serialization id / Service not found", PURPLE)
    y = step(b, y, "类检查", "not in allow list / must implement Serializable", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "allSerializations 总追加默认实现：配 fastjson2 时 hessian2 仍允许；",
        "自定义 Serialization 要自己接类级安全检查，服务级 ID 检查仍生效。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """安全校验的状态与失败边界。"""
    b, y = header("图 3 · 序列化安全的状态与失败边界", "三层校验：类、ID、Serializable",
                  ["默认 STRICT，不是 WARN；DISABLE 不关 Serializable",
                   "allow 与 disallow 同时命中时 disallow 优先"])
    y = section(b, y, "① checkStatus 状态", AMBER)
    y = step(b, y, "STRICT（默认）", "类不在 allow → not in allow list，拒绝", AMBER)
    y = step(b, y, "WARN", "不在 allow 可放行并告警；命中 disallow 仍拒绝", AMBER)
    y = step(b, y, "DISABLE", "关闭 allow/disallow 前缀检查；Serializable 仍查", AMBER, arrow_next=False)

    y = section(b, y, "② 三层校验的顺序", DUBBO)
    y = step(b, y, "服务级 ID", "PermittedSerializationKeeper：读请求头 ID 后检查", DUBBO)
    y = step(b, y, "类级 allow/deny", "DefaultSerializeClassChecker：FNV 前缀二分", DUBBO)
    y = step(b, y, "Serializable", "非 primitive 且未实现 Serializable → 拒绝", DUBBO)
    y = step(b, y, "实现方二次检查", "Hessian2 classFactory / Fastjson2 autoType", DUBBO, arrow_next=False)

    y = section(b, y, "③ 常见失败与落点", TEAL)
    y = rows_card(b, y, [
        ("No such extension", "名称/模块不存在（fastjson vs fastjson2）"),
        ("Unrecognized serialize type", "ID 无映射、重复先到先得、>31 被截"),
        ("Unexpected serialization id", "服务 allSerializations 集合不含该 ID"),
        ("Service ... not found", "keeper 中 serviceKey 不匹配/未导出"),
        ("not in allow list", "STRICT 下类不在 allow；WARN 下仅告警"),
        ("must implement Serializable", "Hessian2/Fastjson2 的 Serializable 约束"),
    ], color=TEAL, row_h=46)

    y = footer_box(b, y + 4, [
        "别把错误都归为“序列化器坏了”：设置来源、检查层次都不同；",
        "先按服务级/类级/Serializable 定位，再查两端模块与 ID。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d8-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-serialization.png", FIG_DIR / "web" / "fig1-serialization.jpg")

    fig2_path = Path("/tmp/dubbo-d8-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-serialization-flow.png", FIG_DIR / "web" / "fig2-serialization-flow.jpg")

    fig3_path = Path("/tmp/dubbo-d8-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-security-states.png", FIG_DIR / "web" / "fig3-security-states.jpg")
