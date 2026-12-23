#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 N6 内容配图（手机版）：Nacos 配置发布、dump/缓存与动态监听。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/nacos-n6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-config.png", FIG_DIR / "web" / "fig1-config.jpg")
