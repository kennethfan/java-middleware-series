#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Z2 内容配图（手机版）：ZNode 与一次服务注册路径。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-ZNode与节点类型-figs"
GREEN = "#1f7a4d"


def fig1():
    b, y = header("图 1 · ZNode 与一次服务注册", "一个 ZNode，走完注册全程",
                  ["路径 → DataNode → data/ACL/stat/children", "会话 id 绑定临时节点；顺序后缀来自父 cversion"])

    y = section(b, y, "① ZNode 组成", color=GREEN)
    y = card(b, y, ["DataTree.nodes：路径 → DataNode",
                    "data（≤1MB）· acl（Long 引用）",
                    "stat：StatPersisted（9 字段持久化）",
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


def fig2():
    b, y = header("图 2 · 一次 create 的端到端路径", "从客户端请求，到树上的节点",
                  ["输入：path、data、ACL、CreateMode",
                   "输出：实际 path，create2 另带 Stat"])

    y = section(b, y, "① 主链路", color=GREEN)
    y = step(b, y, "1. 客户端构造请求", "校验 path/ACL/TTL，flags=toFlag()", GREEN)
    y = step(b, y, "2. 服务端入口", "touch 会话 → firstProcessor", GREEN)
    y = step(b, y, "3. Prep 生成事务", "校验 ACL；顺序节点拼 %010d", AMBER)
    y = step(b, y, "4. leader + quorum", "提议、落盘、多数派确认（Z4）", AMBER)
    y = step(b, y, "5. DataTree.createNode", "建 DataNode、挂父 children", TEAL)
    y = step(b, y, "6. 响应 RPC", "create 返回 path；create2 带 Stat", TEAL, arrow_next=False)

    y = section(b, y, "② 失败分支", color=GREEN)
    y = card(b, y, ["NodeExists：路径已存在",
                    "NoNode：父路径不存在，先建持久父",
                    "NoChildrenForEphemerals：父是临时",
                    "Unimplemented：TTL 扩展未开启",
                    "NoAuth：父节点缺少 CREATE 权限"], color=RED)
    y = footer_box(b, y, ["顺序后缀只由 Prep 的父 cversion 决定，重放不再计算。"], color=TEAL)
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 存储结构与节点生命周期", "一个节点，三类索引，四种去向",
                  ["DataTree 用路径哈希存节点，用分类索引做清理",
                   "生命周期由 CreateMode 与 owner 编码决定"])

    y = section(b, y, "① 存储结构", color=GREEN)
    y = card(b, y, ["nodes：path → DataNode（含根与 /zookeeper）",
                    "DataNode：data / acl / stat / children",
                    "ephemerals：sessionId → path 集合",
                    "containers / ttls：特殊路径集合",
                    "aclCache 去重；nodeDataSize 记账"], color=BLUE)

    y = section(b, y, "② 生命周期与清理", color=GREEN)
    y = rows_card(b, y, [
        ("PERSISTENT", "显式 delete；有子节点要先删子"),
        ("EPHEMERAL", "closeSession/过期 → killSession"),
        ("CONTAINER", "空且 cversion>0；默认 60s 检查"),
        ("TTL", "需扩展开关；无子且 TTL 内未改"),
        ("顺序节点", "只是后缀，不改变生命周期"),
    ], color=TEAL)

    y = section(b, y, "③ 写入不变量", color=GREEN)
    y = card(b, y, ["父节点必须先存在；临时节点不能当父",
                    "顺序路径在 Prep 固定，写入事务",
                    "createNode 重放时父 cversion 只增不退",
                    "getChildren 顺序不保证，需自行排序"], color=PURPLE)
    y = footer_box(b, y, ["容器清理是最终一致；TTL 不是创建后绝对过期。"], color=TEAL)
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/zk-z2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-znode-create.png", FIG_DIR / "web" / "fig1-znode-create.jpg")

    svg_path2 = Path("/tmp/zk-z2-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-create-path.png",
           FIG_DIR / "web" / "fig2-create-path.jpg")

    svg_path3 = Path("/tmp/zk-z2-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-node-lifecycle.png",
           FIG_DIR / "web" / "fig3-node-lifecycle.jpg")
