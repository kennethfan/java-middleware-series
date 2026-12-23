#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z2 内容配图（手机版）：ZNode 与一次服务注册路径。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-ZNode与节点类型-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · ZNode 与一次服务注册", "一个 ZNode，走完注册全程",
                  ["路径 → DataNode → data/ACL/stat/children", "会话 id 绑定临时节点；顺序后缀来自父 cversion"])

    y = section(b, y, "① ZNode 组成", color=GREEN)
    y = card(b, y, ["DataTree.nodes：路径 → DataNode",
                    "data（≤1MB）· acl（Long 引用）",
                    "stat：StatPersisted（8 字段持久化）",
                    "children：惰性 HashSet（只存子名）",
                    "ephemerals / containers / ttls 分类索引"], color=BLUE)

    y = section(b, y, "② 7 种 CreateMode", color=GREEN)
    y = card(b, y, ["PERSISTENT 0 / EPHEMERAL 1",
                    "PERSISTENT_SEQUENTIAL 2",
                    "EPHEMERAL_SEQUENTIAL 3",
                    "CONTAINER 4（owner = Long.MIN_VALUE）",
                    "PERSISTENT_WITH_TTL 5 / SEQUENTIAL_WITH_TTL 6",
                    "TTL 需 -Dzookeeper.extendedTypesEnabled=true"], color=TEAL)

    y = section(b, y, "③ 客户端 create", color=GREEN)
    y = card(b, y, ["ZooKeeper.create(path, data, acl, mode)",
                    "flags = createMode.toFlag()",
                    "opcode：create / createContainer / createTTL",
                    "flags=3 → 临时顺序节点",
                    "返回 response.getPath() 实际路径"], color=BLUE)

    y = section(b, y, "④ 服务端写链", color=GREEN)
    y = step(b, y, "ZooKeeperServer.processPacket", "提交 firstProcessor", GREEN)
    y = step(b, y, "PrepRequestProcessor.pRequest2TxnCreate", "校验 path/会话/ACL；顺序 path += %010d(父 cversion)", GREEN)
    y = step(b, y, "CreateTxn → leader 提议 + quorum 提交", "data、ACL、ephemeral、newCversion（Z4）", AMBER)
    y = step(b, y, "FinalRequestProcessor → ZKDatabase.processTxn", "按 zxid 应用事务", AMBER)
    y = step(b, y, "DataTree.processTxn → createNode", "建 DataNode、挂父 children、登记 ephemerals", AMBER)
    y = step(b, y, "CreateResponse(rc.path) / create2 带 Stat", "返回实际路径；顺序节点带 10 位后缀", TEAL, arrow_next=False)

    y = section(b, y, "⑤ 写路径关键点", color=GREEN)
    y = card(b, y, ["顺序后缀 = 父内部 cversion 的 %010d",
                    "newCversion = parentCVersion + 1",
                    "临时 owner = header.getClientId()（会话 id）",
                    "父节点是临时 → NoChildrenForEphemerals",
                    "Prep 的 outstandingChanges 保证同父不重号"], color=AMBER)

    y = section(b, y, "⑥ Stat 与清理", color=GREEN)
    y = card(b, y, ["version：setData+1；aversion：setACL+1",
                    "delete 校验数据 version（-1 跳过）",
                    "客户端 cversion = stat.cversion×2 - numChildren",
                    "dataLength / numChildren 现算，不持久化",
                    "非 NORMAL 的 ephemeralOwner 显示 0",
                    "容器：60s 检查、10000/分钟；TTL 无子+未改才删"], color=PURPLE)

    y = section(b, y, "⑦ 读路径与坑", color=GREEN)
    y = card(b, y, ["getData / getChildren 本地加锁读 DataNode",
                    "getChildren = new ArrayList<>(HashSet) → 无序",
                    "watcher 在 getData/getChildren 时注册（Z3）",
                    "ls 顺序不可依赖 → 排序 / 顺序后缀",
                    "大目录分桶；同父顺序写是热点",
                    "下一篇：Z3 Watcher 一次性触发与惊群"], color=RED)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-znode-create.png", FIG_DIR / "web" / "fig1-znode-create.jpg")
