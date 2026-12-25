#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M4 内容配图（手机版）：SQL 执行全流程。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, SUB, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-SQL执行全流程-figs"


def fig1():
    b, y = header("图 1 · SQL 执行全流程", "从连接器到 InnoDB 的一条流水线",
                  ["MySQL 8.0：连接 → 解析/预处理 → 优化", "→ 迭代器执行 → handler → InnoDB"])

    y = section(b, y, "① 连接器")
    y = step(b, y, "login_connection", "check_connection → acl_authenticate", BLUE)
    y = step(b, y, "do_command()", "循环；一个连接一个线程（THD）", BLUE, arrow_next=False)

    y = section(b, y, "② 解析与预处理")
    y = step(b, y, "parse_sql", "thd->sql_parser() → LEX", PURPLE)
    y = step(b, y, "Sql_cmd_dml::prepare", "open_tables_for_query；权限/语义检查", PURPLE, arrow_next=False)

    y = section(b, y, "③ 优化器")
    y = step(b, y, "JOIN::optimize", "Query_expression::optimize", TEAL)
    y = step(b, y, "make_join_plan", "optimize_cond → create_access_paths", TEAL)
    y = step(b, y, "AccessPath", "CreateIteratorFromAccessPath 建迭代器树", TEAL, arrow_next=False)

    y = section(b, y, "④ 执行器")
    y = step(b, y, "Query_expression::execute", "ExecuteIteratorQuery", TEAL)
    y = step(b, y, "m_root_iterator", "Init() / Read()；逐行拉取", TEAL, arrow_next=False)

    y = section(b, y, "⑤ 存储引擎")
    y = step(b, y, "handler::ha_index_read_map", "ha_index_next → row_search_mvcc", AMBER)
    y = step(b, y, "row_search_mvcc", "B+ 树定位 + MVCC 可见性 + 加锁", AMBER, arrow_next=False)

    y = section(b, y, "⑥ 返回结果")
    y = step(b, y, "send_result_set_metadata", "→ send_data → send_eof", RED)
    y = step(b, y, "Read() 返回值", "0 行 / -1 结束 / 1 错误；LIMIT 提前停止", RED, arrow_next=False)

    y = section(b, y, "⑦ 写语句：INSERT 走另一条链")
    y = card(b, y, ["Sql_cmd_insert_values::execute_inner",
                    "→ write_record → ha_write_row → row_insert_for_mysql",
                    "INSERT 不走查询优化器",
                    "UPDATE/DELETE 仍是 prepare → optimize → execute",
                    "DDL / SHOW / SET 直接 Sql_cmd::execute"], color=AMBER)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · SELECT 的三阶段与拉取循环", "先准备，再优化，最后逐行拉",
                  ["输入：客户端 COM_QUERY 的一条 SELECT", "输出：结果集元数据 + 逐行数据 + EOF"])

    y = section(b, y, "① 三个入口")
    y = step(b, y, "Sql_cmd_dml::prepare", "打开表、解析字段、权限与语义检查", BLUE)
    y = step(b, y, "unit->optimize(...)", "条件化简、连接顺序、AccessPath + 迭代器", TEAL)
    y = step(b, y, "unit->execute", "进入 ExecuteIteratorQuery，开始拉取", TEAL, arrow_next=False)

    y = section(b, y, "② 拉取循环")
    y = step(b, y, "m_root_iterator->Init()", "初始化迭代器树：open / 定位", PURPLE)
    y = step(b, y, "m_root_iterator->Read()", "0=一行；-1=结束；1=错误", PURPLE)
    y = step(b, y, "send_data / send_eof", "每行 send_data；结束 send_eof", PURPLE,
             arrow_next=False)

    y = section(b, y, "③ 分支：跳过、提前停、报错")
    y = card(b, y, ["已 prepare：跳过 prepare，只重开表/检权限",
                    "LIMIT 满足：根迭代器提前停止向下读",
                    "Read 返回 1 或 is_error：终止并返回错误"], title="执行时的判断", color=AMBER)

    y = footer_box(b, y, ["EXPLAIN 看计划；EXPLAIN ANALYZE 看实际执行",
                          "INSERT 不走查询优化器，直接 write_record"])
    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · RowIterator 树的拉取状态与边界", "上层 Read 向下要一行",
                  ["根 → 连接 → 索引扫描 → handler → InnoDB", "状态机管着 first/next 与结束/错误"])

    y = section(b, y, "① 调用链：自顶向下要行")
    y = step(b, y, "m_root_iterator->Read()", "根迭代器向子迭代器要一行", BLUE)
    y = step(b, y, "NestedLoopIterator::Read()", "外层读一行；内层 Init 后再读", BLUE)
    y = step(b, y, "IndexScanIterator::Read()", "m_first ? first : next", TEAL)
    y = step(b, y, "ha_innobase::general_fetch", "row_search_mvcc 返回一行", TEAL,
             arrow_next=False)

    y = section(b, y, "② 状态与失败边界")
    y = card(b, y, ["IndexScan：首次 first，之后 next；-1 结束",
                    "NestedLoop：外层结束 → 整体结束",
                    "错误：Read 返回 1 → HandleError 上报",
                    "LIMIT：上层取够即停，下层不再 Read"], title="状态变化", color=AMBER)

    y = footer_box(b, y, ["SELECT 1 无表无访问路径，不调用 handler",
                          "有 LIMIT 的点查取够即停，不再向下读",
                          "范围扫描沿叶子页链表继续推进，不回到根"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-pipeline", fig1), ("fig2-three-stage-loop", fig2),
                     ("fig3-iterator-state", fig3)):
        svg_path = Path(f"/tmp/m4-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
