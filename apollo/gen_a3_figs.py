#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A3 内容配图（手机版）：Apollo 客户端读路径与本地缓存降级。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-客户端缓存与容灾-figs"
APOLLO = "#c2410c"


def fig1():
    b, y = header("图 1 · Apollo 客户端读路径与本地缓存降级", "装配 · 缓存 · 启动 · 容错",
                  ["默认 LocalFile(Remote)；Env.LOCAL 仅本地；关文件缓存仅 Remote",
                   "读优先级：-D > Apollo > env > classpath > defaultValue"])
    y = section(b, y, "① 装配链：ConfigService → DefaultConfig", APOLLO)
    y = step(b, y, "ConfigService", "getConfig(namespace)；getAppConfig=application", APOLLO)
    y = step(b, y, "DefaultConfigManager", "Config 表缓存；每 appId+namespace 锁创建", APOLLO)
    y = step(b, y, "DefaultConfigFactoryManager", "ConfigRegistry→缓存→命名工厂→默认", APOLLO)
    y = step(b, y, "DefaultConfigFactory", "YAML/YML→PropertiesCompatible；默认仓库链", APOLLO)
    y = step(b, y, "仓库组合", "LocalFile(Remote)；Env.LOCAL 仅本地；关闭仅 Remote", APOLLO, arrow_next=False)

    y = section(b, y, "② LocalFile 本地文件兜底", TEAL)
    y = step(b, y, "缓存目录", "apollo.cache-dir/<appId> 或 /opt/data/<appId>；/config-cache", TEAL)
    y = step(b, y, "不可写回退", "classpath /config-cache；persist 失败只 warn", TEAL)
    y = step(b, y, "缓存文件名", "appId+cluster+namespace.properties（生效 cluster）", TEAL)
    y = step(b, y, "sync 上游优先", "Remote 成功 → 写盘、SourceType=REMOTE", TEAL)
    y = step(b, y, "降级", "上游失败 → 读盘 LOCAL；再失败 NONE 抛错", TEAL, arrow_next=False)

    y = section(b, y, "③ 启动与 DefaultConfig", AMBER)
    y = step(b, y, "DefaultConfig 构造", "先加载 classpath META-INF/config；再 initialize", AMBER)
    y = step(b, y, "initialize", "repo.init → getConfig → updateConfig；异常 catch+log", AMBER)
    y = step(b, y, "finally", "始终 addChangeListener；恢复后可收到变更", AMBER)
    y = step(b, y, "getProperty 优先级", "系统属性→仓库→环境变量→classpath→default", AMBER, arrow_next=False)

    y = section(b, y, "④ 运行期故障、恢复与变更事件", PURPLE)
    y = step(b, y, "Remote 失败", "trySync catch；保留旧值，SourceType 仍 REMOTE", PURPLE)
    y = step(b, y, "后台继续重试", "5min 周期刷新 + 长轮询退避；不读盘、不清空", PURPLE)
    y = step(b, y, "恢复", "200 新对象 → LocalFile 值变写盘 → DefaultConfig", PURPLE)
    y = step(b, y, "变更核对", "按 getProperty 生效 old/new；无实际差异不发事件", PURPLE)
    y = step(b, y, "启动无盘/坏盘", "Remote+读盘失败→NONE；env/classpath/default 兜底", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", APOLLO)
    y = card(b, y, [
        "文件缓存默认开；K8s 缓存默认关；Env.LOCAL 仅本地",
        "cache 文件 Properties 明文，store 无原子写/校验",
        "priority：-D > Apollo > env > classpath > default",
        "启动远端失败才读盘；运行中失败保留旧值",
        "SourceType：REMOTE / LOCAL / CONFIGMAP / NONE",
        "首次 loadConfigQPS2、readTimeout5s、refresh5min",
        "404 运行中不清空旧值；首次 404 可触发本地降级",
        "下一篇 A4：灰度发布与回滚",
    ], color=APOLLO)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/apollo-a3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-client-cache.png", FIG_DIR / "web" / "fig1-client-cache.jpg")
