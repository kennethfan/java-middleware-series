#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D8 内容配图（手机版）：序列化与安全。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-serialization.png", FIG_DIR / "web" / "fig1-serialization.jpg")
