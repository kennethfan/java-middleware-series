#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M3 内容配图（手机版）：StatementHandler 与参数/结果映射。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · StatementHandler 的装配与执行流程", "装配 → 准备 → 绑定 → 映射",
                  ["输入：Executor + MappedStatement + parameter + BoundSql",
                   "输出：List/对象/Cursor 或更新计数；失败在对应阶段抛出"])
    y = section(b, y, "① 装配：工厂与三层 Handler", MYBATIS)
    y = step(b, y, "入口", "Executor.doUpdate/doQuery→newStatementHandler", MYBATIS)
    y = step(b, y, "Routing", "statementType→Simple/Prepared/Callable", MYBATIS)
    y = step(b, y, "Base 构造", "boundSql 为空→generateKeys→getBoundSql", MYBATIS)
    y = step(b, y, "两个 Handler", "最终 BoundSql 确定后才建 Parameter/ResultSet", MYBATIS,
             arrow_next=False)

    y = section(b, y, "② 准备与参数绑定", TEAL)
    y = step(b, y, "prepare", "instantiateStatement→timeout→fetchSize", TEAL)
    y = step(b, y, "失败", "任何异常先 closeStatement 再抛", TEAL)
    y = step(b, y, "Simple", "parameterize 为空：Statement 不能绑 ?", TEAL)
    y = step(b, y, "Prepared", "parameterHandler.setParameters(ps)", TEAL)
    y = step(b, y, "Callable", "先 registerOutParameter，再 setParameters", TEAL,
             arrow_next=False)

    y = section(b, y, "③ 执行与结果回写", AMBER)
    y = step(b, y, "update", "execute→getUpdateCount→KeyGenerator.processAfter", AMBER)
    y = step(b, y, "query", "execute→handleResultSets（按 resultMaps 逐个）", AMBER)
    y = step(b, y, "游标", "execute→handleCursorResultSets（必须 1 个）", AMBER)
    y = step(b, y, "结果对象", "createResultObject→自动映射→显式映射", AMBER)
    y = step(b, y, "收尾", "每个 ResultSet finally close；CALLABLE 回写 OUT", AMBER,
             arrow_next=False)

    y = section(b, y, "④ 输出与失败边界", PURPLE)
    y = rows_card(b, y, [
        ("单结果集", "DefaultResultHandler 收集→折叠成一个 List"),
        ("多结果集", "每个 resultMap 一个 List→返回 List of List"),
        ("Cursor", "DefaultCursor 延迟读行，调用方负责关闭"),
        ("失败①", "Simple 写 #{} 不被绑定；Callable OUT 缺 jdbcType"),
        ("失败②", "无 ResultMap / Cursor 多 ResultMap / 构造器无法创建对象"),
    ], color=PURPLE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 参数结构与结果映射决策", "BoundSql · 绑定优先级 · 映射开关",
                  ["参数：值从哪来、写到哪个下标、NULL 如何声明",
                   "映射：自动/显式/嵌套/懒加载的先后与默认值"])
    y = section(b, y, "① BoundSql 的结构", MYBATIS)
    y = rows_card(b, y, [
        ("sql", "动态 SQL 解析后的最终文本：#{}→?，${} 已替换"),
        ("parameterMappings", "与 SQL 的 ? 一一对应、有序"),
        ("parameterObject", "方法入参对象（单参原样/ParamMap/集合包装）"),
        ("additionalParameters", "MetaObject 包装的 Map：__frch_*、<bind>"),
    ], color=MYBATIS)

    y = section(b, y, "② 参数取值优先级与下标", TEAL)
    y = step(b, y, "跳过 OUT", "mode==OUT 不参与输入绑定", TEAL)
    y = step(b, y, "取 additional", "hasAdditionalParameter(property) 优先", TEAL)
    y = step(b, y, "取参数对象", "parameter==null→null；否则简单类型直取", TEAL)
    y = step(b, y, "取属性", "MetaObject.getValue(property)（支持嵌套）", TEAL)
    y = step(b, y, "设值", "value==null&&jdbcType==null→jdbcTypeForNull", TEAL)
    y = step(b, y, "下标", "i+1 按完整 mappings 计数，与 OUT 位置一致", TEAL,
             arrow_next=False)
    y = rows_card(b, y, [
        ("null + 未设 jdbcType", "默认 JdbcType.OTHER；Oracle 等须显式 jdbcType"),
        ("绑定失败", "TypeException/SQLException→Could not set parameters for mapping"),
        ("OUT 注册", "Callable 缺 jdbcType→The JDBC Type must be specified"),
    ], color=RED)

    y = section(b, y, "③ 结果对象创建的决策顺序", AMBER)
    y = rows_card(b, y, [
        ("① 结果类型有 TypeHandler", "按第一列（或第一个映射的列）直接 getResult"),
        ("② constructorMappings 非空", "按构造器参数逐个取值后 ObjectFactory.create"),
        ("③ 接口或无参可建", "ObjectFactory.create(resultType)"),
        ("④ 允许自动映射", "单构造器/@AutomapConstructor/argNameBased"),
        ("都不满足", "抛 Do not know how to create an instance of ..."),
    ], color=AMBER)

    y = section(b, y, "④ 映射决策与默认值", PURPLE)
    y = rows_card(b, y, [
        ("自动映射范围", "PARTIAL 默认（无嵌套）；FULL 含嵌套；NONE 关闭"),
        ("显式映射", "只认 mappedColumnNames；列不存在则跳过不回退"),
        ("未映射列", "findProperty(column, mapUnderscore=false)→hasSetter"),
        ("空值/空行", "callSettersOnNulls=false；returnInstanceForEmptyRow=false"),
        ("未知列", "autoMappingUnknownColumnBehavior=NONE（可 WARNING/FAILING）"),
        ("嵌套结果", "resultOrdered/rowKey/nestedResultObjects/columnPrefix"),
        ("嵌套查询", "lazyLoadingEnabled=false→默认 eager；可 deferLoad"),
        ("安全开关", "safeRowBoundsEnabled=false；safeResultHandlerEnabled=true"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "边界：nestedResultMapId 是 JOIN 合并；",
        "nestedQueryId 是额外 SQL，显式列错不回退自动映射。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m3-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-mapping.png", FIG_DIR / "web" / "fig1-mapping.jpg")

    svg_path2 = Path("/tmp/mybatis-m3-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-statement-flow.png", FIG_DIR / "web" / "fig2-statement-flow.jpg")

    svg_path3 = Path("/tmp/mybatis-m3-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-mapping-decision.png", FIG_DIR / "web" / "fig3-mapping-decision.jpg")
