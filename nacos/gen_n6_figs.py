#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N6 内容配图（手机版）：Nacos 配置发布、dump/缓存与动态监听。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-配置管理与动态监听-figs"
NACOS = "#2563eb"


def fig1():
    b, y = header("图 1 · 配置发布、dump 与动态监听", "DB 权威 · dump/缓存 · 通知后回查",
                  ["发布写 DB → ConfigDataChangeEvent → 本地 dump + 集群通知",
                   "监听只推坐标/变更 groupKey；客户端回查内容与 md5"])
    y = section(b, y, "① 发布写库与事件", NACOS)
    y = step(b, y, "ConfigController / ConfigPublish", "HTTP / gRPC publish；校验/加密/tenant", NACOS)
    y = step(b, y, "ConfigOperationService", "DB 写（CAS/insert/update；灰度 N7）", NACOS)
    y = step(b, y, "ConfigChangePublisher", "发 ConfigDataChangeEvent；embedded 非 standalone 跳过", NACOS, arrow_next=False)

    y = section(b, y, "② 分发：本地 dump + 集群通知", TEAL)
    y = step(b, y, "DumpService", "ConfigDataChangeEvent → DumpRequest（本地）", TEAL)
    y = step(b, y, "DumpProcessor → ConfigCacheService", "读 DB → 写盘/JVM → LocalDataChangeEvent", TEAL)
    y = step(b, y, "AsyncNotifyService", "通知对端 ConfigChangeClusterSyncRequest（重试）", TEAL)
    y = step(b, y, "DumpChangeConfigWorker", "30s 增量；启动 + 6h 全量 dump 兜底", TEAL, arrow_next=False)

    y = section(b, y, "③ 监听与回查：gRPC 与 HTTP 长轮询", AMBER)
    y = step(b, y, "ConfigBatchListenRequestHandler", "注册 groupKey+md5；返回已变更项", AMBER)
    y = step(b, y, "RpcConfigChangeNotifier", "LocalDataChangeEvent → 推坐标（无内容）", AMBER)
    y = step(b, y, "ConfigController.listener → LongPolling", "HTTP 挂起；返回 groupKey / 超时 200 空", AMBER)
    y = step(b, y, "客户端回查 ConfigQuery/GET", "拉内容/md5（灰度匹配）；更新缓存再监听", AMBER, arrow_next=False)

    y = section(b, y, "④ 嵌入式存储：第四组 Raft", PURPLE)
    y = step(b, y, "DistributedDatabaseOperateImpl", "nacos_config Raft；SQL 经 CPProtocol 提交", PURPLE)
    y = step(b, y, "EmbeddedApplyHook", "afterApply → ConfigDumpEvent → ConfigCacheService", PURPLE)
    y = step(b, y, "EmbeddedDumpService", "等 leader；仅 leader 全量/周期 dump", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值与边界", NACOS)
    y = card(b, y, [
        "full dump：启动 + 每 6h；增量 30s/分页 100",
        "集群通知：回调 1000ms；500+n²×1000ms",
        "gRPC 推送：回调 3000ms；重试 2s 递增",
        "长轮询：delay 500ms；min 10s；503 限流",
        "StatTask 10s；缓存盘满 FATAL 退出",
        "只推坐标；内容客户端回查（无内容推送）",
        "md5 不变仅时间戳更新 → 不写盘/不发事件",
        "embedded 集群显式开启；standalone Derby 默认",
        "下一篇 N7：命名空间、分组与灰度",
    ], color=NACOS)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次配置发布到客户端生效",
                  "DB → 事件 → dump → 监听 → 回查",
                  ["发布只写 DB 与发事件，不直接推内容",
                   "监听通知只带坐标；内容由客户端回查"])
    y = section(b, y, "① 发布与事件", NACOS)
    y = step(b, y, "publishConfig", "校验/加密；灰度走 N7", NACOS)
    y = step(b, y, "写 DB", "insertOrUpdate/add；CAS/重复键失败", NACOS)
    y = step(b, y, "ConfigDataChangeEvent", "dataId/group/tenant/lastModified", NACOS, arrow_next=False)

    y = section(b, y, "② 本地与集群 dump", TEAL)
    y = step(b, y, "DumpService", "DumpRequest → DumpProcessor 重读 DB", TEAL)
    y = step(b, y, "ConfigCacheService", "时间戳/md5 判定；写盘 + JVM", TEAL)
    y = step(b, y, "LocalDataChangeEvent", "md5 变化才发布", TEAL)
    y = step(b, y, "AsyncNotifyService", "通知其它成员 dump；失败退避重试", TEAL, arrow_next=False)

    y = section(b, y, "③ 监听与回查", AMBER)
    y = step(b, y, "gRPC batch listen", "注册 md5；返回已变更项", AMBER)
    y = step(b, y, "推送坐标", "ConfigChangeNotifyRequest（无内容）", AMBER)
    y = step(b, y, "HTTP 长轮询", "返回 groupKey / 超时 200 空", AMBER)
    y = step(b, y, "客户端回查", "ConfigQuery/GET 拉内容；带新 md5 再监听", AMBER, arrow_next=False)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 缓存与通知的判定边界",
                  "时间戳、md5、重试与嵌入式分叉",
                  ["时间戳旧忽略；md5 同只更新时间",
                   "md5 变才写盘并发事件；失败有兜底"])
    y = section(b, y, "① 缓存判定", NACOS)
    y = step(b, y, "写入 dump", "lastModifiedTs 与本地比较", NACOS)
    y = step(b, y, "时间戳更旧?", "是 → 忽略，不写盘不发事件", NACOS)
    y = step(b, y, "md5 相同?", "是 → 只更新时间戳，不发事件", NACOS)
    y = step(b, y, "md5 变化", "写磁盘 + 更新 JVM + LocalDataChangeEvent", NACOS)
    y = step(b, y, "删除配置", "清盘/清缓存 + LocalDataChangeEvent", NACOS, arrow_next=False)

    y = section(b, y, "② 通知失败分支", TEAL)
    y = rows_card(b, y, [
        ("集群通知失败", "500+n²×1000ms 退避；无绝对次数上限"),
        ("gRPC 推送失败", "tryTimes×2s；超上限注销连接"),
        ("长轮询无变更", "挂起至 max(10s, header-500ms)"),
        ("限流", "1~3s 后 503；客户端重试"),
        ("通知丢失/重启", "30s 增量 + 启动/6h 全量兜底"),
        ("缓存盘满", "FATAL 退出，不是普通异常"),
    ], color=TEAL)

    y = section(b, y, "③ 边界", AMBER)
    y = card(b, y, [
        "发布成功 ≠ 所有节点缓存已更新",
        "通知不带内容：客户端必须回查",
        "md5 没变不会唤醒长轮询",
        "embedded 集群 DB 写走 nacos_config Raft",
        "embedded 模式 ConfigChangePublisher 直接 return",
        "集群默认外置 DB；standalone Derby 本地",
    ], color=AMBER)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-config.png", FIG_DIR / "web" / "fig1-config.jpg")

    svg_path = Path("/tmp/nacos-n6-mobile-fig2.svg")
    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-config-flow.png", FIG_DIR / "web" / "fig2-config-flow.jpg")

    svg_path = Path("/tmp/nacos-n6-mobile-fig3.svg")
    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-config-boundary.png", FIG_DIR / "web" / "fig3-config-boundary.jpg")
