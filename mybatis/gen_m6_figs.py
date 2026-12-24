#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M6 内容配图（手机版）：动态 SQL 流水线。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m6-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-dynamic-sql.png", FIG_DIR / "web" / "fig1-dynamic-sql.jpg")
