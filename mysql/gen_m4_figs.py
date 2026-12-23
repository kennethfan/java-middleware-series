#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M4 内容配图（手机版）：SQL 执行全流程。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, SUB, TEAL, card, header,  # noqa: E402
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


if __name__ == "__main__":
    svg_path = Path("/tmp/m4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-pipeline.png", FIG_DIR / "web" / "fig1-pipeline.jpg")
