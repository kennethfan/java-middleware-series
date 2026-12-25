#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M6 内容配图（手机版）：动态 SQL 流水线。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-动态SQL-figs"
MYBATIS = "#b91c1c"


def fig1():
    b, y = header("图 1 · 动态 SQL：SqlSource → SqlNode → BoundSql",
                  "SqlSource · SqlNode · DynamicContext",
                  ["3.5.20 · Raw 预解析；Dynamic 每次展开",
                   "XMLScriptBuilder→SqlNode→SqlSourceBuilder→BoundSql"])
    y = section(b, y, "① SqlSource 入口", MYBATIS)
    y = step(b, y, "入口", "XMLLanguageDriver：XNode→XMLScriptBuilder；注解→TextSql", MYBATIS)
    y = step(b, y, "静态", "RawSqlSource：构造期 apply+parse；getBoundSql 复用", MYBATIS)
    y = step(b, y, "动态", "Dynamic：Context→apply→parse→StaticSqlSource", MYBATIS)
    y = step(b, y, "附加", "bindings→BoundSql.additional（_param/_dbId/__frch_*）", MYBATIS)
    y = step(b, y, "提供", "ProviderSqlSource：每次调 provider 生成 SQL 再解析", MYBATIS, arrow_next=False)

    y = section(b, y, "② XML 节点与 ${}/#{}", TEAL)
    y = step(b, y, "文本", "TextSqlNode：${}→OGNL；null→''；无 injectionFilter", TEAL)
    y = step(b, y, "节点", "StaticText/If/Choose/Mixed；Mixed 总 true", TEAL)
    y = step(b, y, "条件", "If：evalBoolean；Choose：首个 true when 否则 otherwise", TEAL)
    y = step(b, y, "参数", "#{item}→?+ParameterMapping；${}→文本替换", TEAL, arrow_next=False)

    y = section(b, y, "③ ForEachSqlNode", AMBER)
    y = step(b, y, "空值", "null：nullable=false 抛错；true/空集合 不输出", AMBER)
    y = step(b, y, "遍历", "Iterable/数组/Map entrySet；item/index", AMBER)
    y = step(b, y, "绑定", "bind index/item + __frch_index_i/__frch_item_i", AMBER)
    y = step(b, y, "改写", "#{item...}→#{__frch_item_n...}；分隔符惰性", AMBER)
    y = step(b, y, "结束", "remove item/index；__frch_* 留在 bindings", AMBER, arrow_next=False)

    y = section(b, y, "④ Trim / Where / Set / Bind", PURPLE)
    y = step(b, y, "缓冲", "Trim：FilteredContext 缓冲；trim 后非空才加", PURPLE)
    y = step(b, y, "where", "prefix WHERE；override AND/OR（换行/制表）", PURPLE)
    y = step(b, y, "set", "prefix SET；去尾逗号；空内容不加 SET", PURPLE)
    y = step(b, y, "trim", "prefix/suffix + override；| 分隔，大写匹配", PURPLE)
    y = step(b, y, "bind", "OgnlCache 求值→bind；进 additionalParameters", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ Context / OGNL / SqlSourceBuilder", TEAL)
    y = step(b, y, "Context", "ContextMap：bindings→MetaObject；简单类型回退", TEAL)
    y = step(b, y, "拼接", "StringJoiner(' ')；getUniqueNumber()", TEAL)
    y = step(b, y, "OGNL", "evaluateBoolean：Boolean/Number/非null；OgnlCache 缓存", TEAL)
    y = step(b, y, "解析", "SqlSourceBuilder：#{}→?；propertyType 多级推断", TEAL)
    y = step(b, y, "属性", "javaType/jdbcType/mode/numericScale；拒 expression", TEAL)
    y = step(b, y, "边界", "M4 CacheKey 用最终 SQL；${} 注入风险", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与默认值", MYBATIS)
    y = card(b, y, [
        "XML 无 injectionFilter；${} 禁接用户输入",
        "#{} 的 expression 被 SqlSourceBuilder 拒绝",
        "where 只去开头 AND/OR；全空 SET 不报错",
        "foreach null 默认抛错；空集合不输出括号",
        "注解 ${} 先 PropertyParser 配置变量替换",
        "M6 完结；下一篇 Spring 12 篇",
    ], color=MYBATIS)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 动态 SQL 的端到端流水线", "XML/注解 → SqlSource → BoundSql",
                  ["输入：Mapper 脚本 + parameterObject",
                   "输出：最终 SQL（?）+ ParameterMapping + additionalParameters"])
    y = section(b, y, "① 入口：脚本怎么变成 SqlSource", MYBATIS)
    y = step(b, y, "XML", "XNode→XMLScriptBuilder.parseScriptNode", MYBATIS)
    y = step(b, y, "注解", "PropertyParser 替换配置 ${}→TextSqlNode 判动态", MYBATIS)
    y = step(b, y, "节点解析", "文本→Text/StaticText；元素→NodeHandler", MYBATIS)
    y = step(b, y, "判定", "文本含未转义 ${} 或出现任意元素→isDynamic=true", MYBATIS,
             arrow_next=False)
    y = rows_card(b, y, [
        ("DynamicSqlSource", "每次 getBoundSql 都重新 apply + parse"),
        ("RawSqlSource", "构造期 apply + parse 一次，之后复用 StaticSqlSource"),
    ], color=MYBATIS)

    y = section(b, y, "② 两种路径：静态预解析 vs 每次展开", TEAL)
    y = step(b, y, "Raw 构造", "DynamicContext(null)→root.apply→SqlSourceBuilder.parse", TEAL)
    y = step(b, y, "Raw 查询", "getBoundSql 直接委托 StaticSqlSource", TEAL)
    y = step(b, y, "Dynamic 入口", "每次 getBoundSql：new DynamicContext", TEAL)
    y = step(b, y, "Dynamic apply", "rootSqlNode.apply：if/choose/foreach/trim/bind/${}", TEAL)
    y = step(b, y, "Dynamic parse", "SqlSourceBuilder.parse→StaticSqlSource→BoundSql", TEAL)
    y = step(b, y, "附加参数", "context.bindings→boundSql.additionalParameters", TEAL,
             arrow_next=False)

    y = section(b, y, "③ SqlNode 展开：谁决定 SQL 文本", AMBER)
    y = step(b, y, "Mixed", "顺序执行全部子节点，忽略返回值", AMBER)
    y = step(b, y, "If", "evaluateBoolean(test)→写 SQL 并返回 true/false", AMBER)
    y = step(b, y, "Choose", "首个返回 true 的 when；否则 otherwise", AMBER)
    y = step(b, y, "ForEach", "evaluateIterable→每轮 PrefixedContext→__frch_*", AMBER)
    y = step(b, y, "Trim", "缓冲子 SQL→trim→prefix/suffix override", AMBER)
    y = step(b, y, "Text/VarDecl", "Text：${} OGNL；VarDecl：<bind> 求值进 bindings", AMBER,
             arrow_next=False)

    y = section(b, y, "④ 输出与消费", PURPLE)
    y = step(b, y, "BoundSql", "sql + parameterMappings + parameterObject + additional", PURPLE)
    y = step(b, y, "参数绑定", "DefaultParameterHandler 先查 additional（M3）", PURPLE)
    y = step(b, y, "缓存键", "M4 CacheKey 用展开后的 SQL 与非 OUT 参数", PURPLE)
    y = step(b, y, "失败", "unknown element / foreach null / OGNL / invalid property", PURPLE,
             arrow_next=False)
    y = footer_box(b, y + 2, [
        "不变量：#{}→? 与 ParameterMapping 一一对应；${} 不进 Mapping。",
        "动态分支/foreach 数量改变最终 SQL，CacheKey 随之不同。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · DynamicContext 与 ${} / #{} 决策", "bindings · OGNL · ParameterMapping",
                  ["数据：ContextMap + _parameter + _databaseId + uniqueNumber",
                   "决策：文本替换 vs 参数占位；foreach/trim 的边界"])
    y = section(b, y, "① DynamicContext 的数据结构", MYBATIS)
    y = rows_card(b, y, [
        ("bindings", "ContextMap：先查 HashMap，再回退参数对象的 MetaObject"),
        ("_parameter / _databaseId", "构造时写入；一个指整个参数，一个是数据库 id"),
        ("sqlBuilder / uniqueNumber", "StringJoiner(' ') 拼 SQL；递增号给 __frch_ 后缀"),
        ("bind()", "直接 put 进 bindings；<bind>、foreach 都走这里"),
    ], color=MYBATIS)

    y = section(b, y, "② ${} 与 #{}：两条完全不同的路", TEAL)
    y = step(b, y, "${} 入口", "TextSqlNode.apply：GenericTokenParser + OGNL", TEAL)
    y = step(b, y, "${} 结果", "值直接拼进 SQL；null→''；不进 ParameterMapping", TEAL)
    y = step(b, y, "${} 风险", "XML 无 injectionFilter；用户输入=注入；白名单", TEAL)
    y = step(b, y, "{} 入口", "SqlSourceBuilder.parse：GenericTokenParser", TEAL)
    y = step(b, y, "{} 结果", "#{}→? + ParameterMapping；PreparedStatement 绑定", TEAL)
    y = step(b, y, "{} 属性", "javaType/jdbcType/mode/typeHandler；不认 expression", TEAL,
             arrow_next=False)
    y = rows_card(b, y, [
        ("注解里的 ${}", "先由 PropertyParser 按配置 variables 替换；未被替换才留给运行时"),
        ("#{} 的 null", "jdbcType 未指定时 M3 用 jdbcTypeForNull（默认 OTHER）"),
        ("顺序", "${} 先展开文本，{} 后再解析 ?；${} 中的 #{} 文本不会二次绑定"),
    ], color=TEAL)

    y = section(b, y, "③ ForEach / Trim / Where / Set 的决策", AMBER)
    y = step(b, y, "foreach 空值", "null+nullable=false→BuilderException；否则不输出", AMBER)
    y = step(b, y, "foreach 来源", "Iterable/数组/Map entrySet；其它→not iterable", AMBER)
    y = step(b, y, "foreach 绑定", "item/index→__frch_item_i/index_i；结束 remove item/index", AMBER)
    y = step(b, y, "foreach 改写", "#{item...}→#{__frch_item_i...}；separator 惰性", AMBER)
    y = step(b, y, "trim", "先缓冲、trim 非空才 prefix/suffix；override 只删一项", AMBER)
    y = step(b, y, "where/set", "WHERE 去开头 AND/OR；SET 去尾逗号；空内容不输出", AMBER,
             arrow_next=False)

    y = section(b, y, "④ 失败边界与默认值", PURPLE)
    y = rows_card(b, y, [
        ("未知标签", "BuilderException：Unknown element <...> in SQL statement"),
        ("多个 otherwise", "BuilderException：Too many default elements in choose"),
        ("OGNL 异常", "BuilderException：Error evaluating expression ..."),
        ("foreach 非集合", "BuilderException：... was not iterable"),
        ("非法 #{} 属性", "An invalid property '...'；expression 被拒绝"),
        ("默认", "nullableOnForEach=false；XML injectionFilter=null"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "排障顺序：先看 XML 节点是否被识别，再看 OGNL/test 求值，",
        "最后看 #{} 属性与 additionalParameters 是否存在对应 key。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-dynamic-sql.png", FIG_DIR / "web" / "fig1-dynamic-sql.jpg")

    svg_path2 = Path("/tmp/mybatis-m6-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-dynamic-flow.png", FIG_DIR / "web" / "fig2-dynamic-flow.jpg")

    svg_path3 = Path("/tmp/mybatis-m6-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-context-decision.png", FIG_DIR / "web" / "fig3-context-decision.jpg")
