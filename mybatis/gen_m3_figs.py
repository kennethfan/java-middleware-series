#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M3 内容配图（手机版）：StatementHandler 与参数/结果映射。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-StatementHandler与参数结果映射-figs"
MYBATIS = "#b91c1c"


def fig1():
    b, y = header("图 1 · StatementHandler 与参数/结果映射", "Statement · Parameter · ResultSet",
                  ["MyBatis 3.5.20 · 默认 PREPARED；#{}→?；ResultSetWrapper",
                   "四段：Statement 装配 → 参数绑定 → 结果集入口 → 行映射"])
    y = section(b, y, "① Statement:", MYBATIS)
    y = step(b, y, "装配", "newStatementHandler：Routing + pluginAll", MYBATIS)
    y = step(b, y, "分派", "STATEMENT/PREPARED/CALLABLE→三实现", MYBATIS)
    y = step(b, y, "prepare", "instantiate→timeout(ms→default→tx)→fetchSize", MYBATIS)
    y = step(b, y, "Simple", "无 parameterize；addBatch(sql)；execute(sql)", MYBATIS)
    y = step(b, y, "Prepared", "prepareStatement/parameterize/addBatch；KEYS", MYBATIS)
    y = step(b, y, "Callable", "prepareCall；OUT 须 jdbcType；handleOutputParameters", MYBATIS, arrow_next=False)

    y = section(b, y, "② 参数绑定", TEAL)
    y = step(b, y, "BoundSql", "sql(?) + mappings + parameterObject + additional(MetaObject)", TEAL)
    y = step(b, y, "取值", "additional→null→简单类型直取→MetaObject.getValue", TEAL)
    y = step(b, y, "绑定", "typeHandler.setParameter(i+1,value,jdbcType)；null→OTHER", TEAL)
    y = step(b, y, "错误", "TypeException；Could not set parameters...", TEAL, arrow_next=False)

    y = section(b, y, "③ 结果集入口", AMBER)
    y = step(b, y, "handleResultSets", "ResultMaps×ResultSets；默认 handler；单 List/多 List of List", AMBER)
    y = step(b, y, "关闭", "handleResultSet finally close；parentMapping 嵌套", AMBER)
    y = step(b, y, "游标", "handleCursorResultSets：必须 1 个 ResultMap", AMBER)
    y = step(b, y, "输出", "handleOutputParameters：OUT/INOUT/ref cursor", AMBER, arrow_next=False)

    y = section(b, y, "④ 行映射与嵌套", PURPLE)
    y = step(b, y, "自动", "auto=PARTIAL；嵌套 FULL；未知列 NONE", PURPLE)
    y = step(b, y, "显式", "mappedColumns；composite/nestedQuery/DEFERRED", PURPLE)
    y = step(b, y, "对象", "createResultObject：TypeHandler/构造器/自动", PURPLE)
    y = step(b, y, "嵌套", "rowKey/nested/ancestorObjects；columnPrefix", PURPLE)
    y = step(b, y, "懒加载", "nestedQuery；deferLoad；lazyLoadingEnabled=false", PURPLE)
    y = step(b, y, "鉴别器", "discriminator：列值→ResultMap；防环", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 易错与默认值", MYBATIS)
    y = card(b, y, [
        "Simple 无参数；Callable OUT 缺 jdbcType",
        "mapUnderscoreToCamelCase 默认 false",
        "callSettersOnNulls false；returnInstanceForEmptyRow false",
        "autoMappingUnknownColumnBehavior 默认 NONE",
        "ResultHandler 不走 localCache；Cursor 单 ResultMap",
        "嵌套+自定义 ResultHandler 受安全开关限制",
        "显式列不存在静默跳过，不回退自动",
        "M4：一级/二级缓存与 TransactionalCache",
    ], color=MYBATIS)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-mapping.png", FIG_DIR / "web" / "fig1-mapping.jpg")
