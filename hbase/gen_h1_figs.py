#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H1 内容配图（手机版）：HBase 三层骨架。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-hbase-arch.png", FIG_DIR / "web" / "fig1-hbase-arch.jpg")
