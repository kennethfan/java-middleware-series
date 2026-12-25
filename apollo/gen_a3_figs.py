#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A3 内容配图（手机版）：Apollo 客户端读路径与本地缓存降级。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 启动到运行：一次读到配置的完整路径",
                  "装配 → 首次同步 → 降级 → 生效",
                  ["默认 LocalFile(Remote)；启动上游失败才读盘",
                   "运行期失败保留旧内存值，不切盘不清空"])
    y = section(b, y, "① 装配与首次加载", APOLLO)
    y = step(b, y, "ConfigService.getConfig", "DefaultConfigManager 查表+双检锁；选工厂", APOLLO)
    y = step(b, y, "装配仓库链", "默认 LocalFile(Remote)；LOCAL 仅本地；关缓存仅 Remote", APOLLO)
    y = step(b, y, "DefaultConfig 构造", "先加载 classpath META-INF/config 资源", APOLLO)
    y = step(b, y, "initialize + sync", "LocalFile 先问 Remote；首次同步拉 /configs", APOLLO)
    y = step(b, y, "上游成功", "写 cache 文件；SourceType=REMOTE；首次也落盘", APOLLO)
    y = step(b, y, "上游失败", "读本地 cache→LOCAL；无盘/坏盘→NONE 抛错", APOLLO)
    y = step(b, y, "catch + finally", "吞掉异常只记日志；仍注册变更监听", APOLLO)
    y = section(b, y, "② 读取与运行期", TEAL)
    y = step(b, y, "getProperty", "系统属性→仓库→环境变量→classpath→默认值", TEAL)
    y = step(b, y, "运行期远端失败", "trySync 保留旧值；SourceType 仍 REMOTE", TEAL)
    y = step(b, y, "恢复/200 新对象", "值不同才写盘；按生效值计算并发事件", TEAL, arrow_next=False)
    y = card(b, y, [
        "不变量 1：启动上游失败才读本地 cache 文件",
        "不变量 2：运行期失败不切盘、不清空内存旧值",
        "不变量 3：事件只对 getProperty 生效值差异发",
    ], color=BLUE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 降级链与 SourceType 状态边界",
                  "失败时走哪条路：磁盘、兜底还是 NONE",
                  ["启动阶段失败才读盘；运行期失败保留旧值",
                   "读取优先级：-D > Apollo > env > classpath > default"])
    y = section(b, y, "① 仓库装配与启动降级", PURPLE)
    y = rows_card(b, y, [
        ("K8s 缓存开", "走 K8sConfigMap 仓库（再包本地）"),
        ("文件缓存开", "LocalFile(Remote)；Env.LOCAL 只 LocalFile"),
        ("两者都关", "只用 RemoteConfigRepository；无本地兜底"),
        ("启动上游成功", "写盘 + SourceType=REMOTE；首次也落盘"),
        ("上游失败·有盘", "读 cache → LOCAL；重启可用旧值"),
        ("上游失败·无盘", "NONE 抛错被 initialize 吞；仍注册 listener"),
        ("运行中失败", "trySync 吞异常保留旧值；不读盘不清空"),
        ("运行中恢复", "200 新对象→值不同写盘→fire 变更事件"),
        ("写盘失败/坏盘", "persist 仅 warn；坏文件下次启动走 NONE"),
    ], color=PURPLE)
    y = section(b, y, "② 文件路径与格式边界", TEAL)
    y = footer_box(b, y, [
        "cache：<appId>+<cluster>+<namespace>.properties 明文",
        "目录：apollo.cache-dir 或 /opt/data/<appId>/config-cache",
        "不可写回退 classpath /config-cache；无原子写/加密",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in [("fig1-client-cache", fig1), ("fig2-read-path", fig2),
                     ("fig3-degrade-states", fig3)]:
        svg_path = Path(f"/tmp/apollo-a3-mobile-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
