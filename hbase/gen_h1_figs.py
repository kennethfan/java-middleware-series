#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H1 内容配图（手机版）：HBase 三层骨架。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-三层骨架-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase 三层骨架", "谁存数据、谁干活、谁调度",
                  ["数据面：Client → RegionServer → HDFS（HFile/WAL）",
                   "控制面：Master + Procedure V2；协调面：ZooKeeper /hbase"])
    y = section(b, y, "① 三层分工", ORANGE)
    y = card(b, y, [
        "Region：一段 RowKey 区间 + 多个 HStore（每 CF 一个）",
        "RegionServer：onlineRegions + RPC + WAL + Cache",
        "Master：分配 / DDL / 均衡 / SCP；不在常规读写路径",
        "ZK：/hbase 下选主、RS 名单、运行标志、meta 位置",
        "HDFS：WAL/HFile 真正落盘；hbase:meta 才是真表",
    ], color=ORANGE)

    y = section(b, y, "② 数据模型：Region 里的 LSM 小引擎", ORANGE)
    y = card(b, y, [
        "Table 按 RowKey 区间切成多个 Region",
        "RegionInfo：表名/startKey/endKey/regionId/replicaId",
        "HRegion：CF→HStore 映射 + WAL + HFileSystem",
        "HStore：MemStore + StoreEngine（HFile）+ 扫描/压缩",
        "写：WAL→MemStore；读：MemStore+HFile；flush→HFile",
    ], color=BLUE)

    y = section(b, y, "③ RegionServer 上线：RPC 报到 + ZK 临时节点", ORANGE)
    y = step(b, y, "HRegionServer.run", "连好 ZK；进入 reportForDuty 重试循环", ORANGE)
    y = step(b, y, "reportForDuty()", "RPC RegionServerStartup 报 port / startCode", ORANGE)
    y = step(b, y, "ServerManager", "Master 拼 ServerName；checkClockSkew / checkIsDead", ORANGE)
    y = step(b, y, "handleReportForDutyResponse", "采用 Master 视角 hostname 确定 serverName", ORANGE)
    y = step(b, y, "createMyEphemeralNode()", "ZK 临时节点 /hbase/rs/<ServerName>", ORANGE, arrow_next=False)

    y = section(b, y, "④ Master 选举：/hbase/master 临时节点", ORANGE)
    y = step(b, y, "HMaster.run", "起 Jetty；startActiveMasterManager", ORANGE)
    y = step(b, y, "备份登记", "临时节点 /hbase/backup-masters/<sn>", ORANGE)
    y = step(b, y, "尝试成为 active", "创建 /hbase/master；成功 → 删除自己的备份节点", ORANGE)
    y = step(b, y, "失败则等待", "读 /hbase/master + watch；等旧主节点消失", ORANGE)
    y = step(b, y, "finishActive...", "MasterRegion → ServerManager / Procedure / Assignment", ORANGE)
    y = step(b, y, "集群上线", "/hbase/running 写入；缺 meta 则 InitMetaProcedure", ORANGE, arrow_next=False)

    y = section(b, y, "⑤ 故障与恢复：ZK 发现，Procedure 恢复", TEAL)
    y = card(b, y, [
        "RS 挂 / session 过期 → /hbase/rs/<sn> 临时节点消失",
        "RegionServerTracker → ServerManager.expireServer",
        "→ submitServerCrash → ServerCrashProcedure（SCP）",
        "Master 挂 → /hbase/master 消失，备主竞选",
        "ZK Expired → ZKWatcher 调 abort 本进程（fencing）",
    ], color=TEAL)

    y = section(b, y, "⑥ 客户端路由：找 meta，再直连 RegionServer", ORANGE)
    y = step(b, y, "ConnectionRegistry", "2.6.7 默认 ZKConnectionRegistry（已 deprecated）", ORANGE)
    y = step(b, y, "找 meta 位置", "读 /hbase/meta-region-server* 节点", ORANGE)
    y = step(b, y, "查 hbase:meta", "得到目标 Region 所在 RegionServer", ORANGE)
    y = step(b, y, "直连 RegionServer", "get / put / scan；位置旧则刷新重试", ORANGE, arrow_next=False)

    y = section(b, y, "⑦ 默认值与易错点（HBase 2.6.7）", ORANGE)
    y = card(b, y, [
        "hbase.rootdir 默认 /tmp/.../hbase → 必须改 HDFS",
        "hbase.cluster.distributed 默认 false（standalone）",
        "zookeeper.znode.parent=/hbase；quorum=127.0.0.1:2181",
        "zookeeper.session.timeout=90000ms，ZK 端可钳制",
        "hbase:meta 默认 1 副本；Master 不在数据面",
    ], color=AMBER)

    y = card(b, y, [
        "HBase 2.6.7（rel/2.6.7，commit a1fad67a…）",
        "下一篇 H2：写路径 WAL → MemStore → flush → HFile",
    ], color=PURPLE)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次读写的端到端定位", "从 Connection 到 Region，再到 Store",
                  ["数据面：meta 定位 → 直连 RegionServer → 执行",
                   "控制面只在 DDL、分配与故障恢复时介入"])
    y = section(b, y, "① 定位与执行主链路", ORANGE)
    y = step(b, y, "1. ConnectionRegistry", "读 /hbase/meta-region-server* 找 meta", ORANGE)
    y = step(b, y, "2. hbase:meta", "按 RowKey 找目标 Region 与所在 RS", ORANGE)
    y = step(b, y, "3. RSRpcServices", "直连目标 RS；Master 不转发请求", ORANGE)
    y = step(b, y, "4. HRegion → HStore", "读 MemStore+HFile；写 WAL→MemStore", ORANGE)
    y = step(b, y, "5. 返回结果", "读返回 Cell；写返回 processed=true（未落 HFile）", ORANGE, arrow_next=False)

    y = section(b, y, "② 位置失效与分支", ORANGE)
    y = card(b, y, [
        "定位过期：NotServingRegionException → 刷新 meta 再试",
        "RS 失联或超时：重试并重新定位，直到重试策略耗尽",
        "Region 分裂：父子引用 + meta 更新（H4 展开）",
        "Master 挂：已有 Region 的读写通常可以继续",
        "DDL / SCP：必须等新 Master 与 Procedure 完成",
    ], color=BLUE)

    y = section(b, y, "③ 三条不变量", ORANGE)
    y = card(b, y, [
        "meta 是路由表，不存业务行；业务行在 HDFS",
        "ZK 只公告 meta 在哪，不存 meta 表内容",
        "Region 移动/分裂不搬迁 HFile，读会碰 MemStore + 多 HFile",
    ], color=TEAL)
    y = footer_box(b, y, ["下一篇 H2：WAL → MemStore → flush 的写入路径。"], color=TEAL)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · RegionServer 的上线、存活与故障状态", "临时节点是存活信号，SCP 是恢复动作",
                  ["旧实例回来时用 startCode + checkIsDead 做 fencing",
                   "Master 选举成功后才初始化 meta 与 Region 分配"])
    y = section(b, y, "① 正常上线", ORANGE)
    y = step(b, y, "STARTING", "preRegistrationInitialization：ZK、线程、tracker", ORANGE)
    y = step(b, y, "reportForDuty", "RPC 上报 port / startCode / 当前时间", ORANGE)
    y = step(b, y, "重试环", "响应为空则退避重试（上限约 5 分钟）", ORANGE)
    y = step(b, y, "确定 serverName", "Master 返回 hostname + 本地 port + startCode", ORANGE)
    y = step(b, y, "REGISTERED", "创建临时节点 /hbase/rs/<ServerName>", ORANGE)
    y = step(b, y, "SERVING", "接读写与心跳；Master 监听 /hbase/rs", ORANGE, arrow_next=False)

    y = section(b, y, "② 故障与恢复分支", TEAL)
    y = rows_card(b, y, [
        ("进程崩溃", "ZK session 关闭 → 临时节点消失"),
        ("session 过期", "ZK 删除 /hbase/rs 节点"),
        ("Master 发现", "RegionServerTracker → expireServer"),
        ("提交恢复", "ServerCrashProcedure（SCP）"),
        ("旧 RS 回来", "checkIsDead 拒绝 → YouAreDeadException"),
        ("本机 ZK 过期", "ZKWatcher 调 abort，主动终止进程"),
    ], color=TEAL)

    y = section(b, y, "③ Master 侧状态", ORANGE)
    y = step(b, y, "BACKUP", "登记 /hbase/backup-masters/<sn> 临时节点", ORANGE)
    y = step(b, y, "竞选", "创建 /hbase/master；成功即 active，删备份节点", ORANGE)
    y = step(b, y, "等待", "失败则读节点 + watch，等旧主节点消失", ORANGE)
    y = step(b, y, "ACTIVE", "finishActiveMasterInitialization 初始化", ORANGE)
    y = step(b, y, "RUNNING", "写 /hbase/running；缺 meta 走 InitMetaProcedure", ORANGE, arrow_next=False)
    y = footer_box(b, y, ["顺序不变量：先报到确定 serverName，再写 /hbase/rs。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-hbase-arch.png", FIG_DIR / "web" / "fig1-hbase-arch.jpg")

    svg_path2 = Path("/tmp/hbase-h1-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-routing-path.png", FIG_DIR / "web" / "fig2-routing-path.jpg")

    svg_path3 = Path("/tmp/hbase-h1-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-rs-lifecycle.png", FIG_DIR / "web" / "fig3-rs-lifecycle.jpg")
