#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M1 内容配图（手机版）：Mapper 接口的代理与执行链。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-Mapper接口为什么能调用SQL-figs"
MYBATIS = "#b91c1c"


def fig1():
    b, y = header("图 1 · Mapper 接口的代理与执行链", "MapperProxy · Registry · MapperMethod",
                  ["MyBatis 3.5.20 · 无实现类 → JDK Proxy → MappedStatement",
                   "接口注册、代理创建、SqlCommand/返回值适配与参数命名"])
    y = section(b, y, "① 注册：MapperRegistry", MYBATIS)
    y = step(b, y, "getMapper", "SqlSession→Configuration→MapperRegistry", MYBATIS)
    y = step(b, y, "registry", "knownMappers：接口→MapperProxyFactory", MYBATIS)
    y = step(b, y, "addMapper", "仅接口；put factory 后 parse；失败 remove", MYBATIS)
    y = step(b, y, "解析", "MapperAnnotationBuilder：XML/注解→MappedStatement", MYBATIS)
    y = step(b, y, "XML", "XMLMapperBuilder.bindMapperForNamespace→addMapper", MYBATIS)
    y = step(b, y, "扫描", "addMappers(pkg)：ResolverUtil 找接口", MYBATIS, arrow_next=False)

    y = section(b, y, "② 代理：MapperProxy", TEAL)
    y = step(b, y, "工厂", "newInstance(session)→MapperProxy", TEAL)
    y = step(b, y, "JDK", "Proxy.newProxyInstance(loader,{iface},handler)", TEAL)
    y = step(b, y, "invoke", "Object 直调；default→MethodHandle；普通→Plain", TEAL)
    y = step(b, y, "cache", "methodCache：Method→MapperMethodInvoker", TEAL)
    y = step(b, y, "Plain", "MapperMethod.execute(sqlSession,args)", TEAL, arrow_next=False)

    y = section(b, y, "③ 映射：SqlCommand 与 MethodSignature", AMBER)
    y = step(b, y, "SqlCommand", "statementId=接口.方法名；缺失 Invalid bound；父接口递归", AMBER)
    y = step(b, y, "Signature", "返回类型→many/map/cursor/optional/void", AMBER)
    y = step(b, y, "execute", "SELECT 分派；DML rowCount；FLUSH", AMBER)
    y = step(b, y, "参数", "ParamNameResolver：@Param/真实名/param1", AMBER)
    y = step(b, y, "特殊", "RowBounds/ResultHandler 跳过；单参原样", AMBER)
    y = step(b, y, "错误", "primitive null→BindingException", AMBER, arrow_next=False)

    y = section(b, y, "④ 易错与边界", PURPLE)
    y = card(b, y, [
        "Mapper 是 JDK 代理，不是实现类",
        "statement id 无参数类型；重载冲突",
        "@Mapper 是 Spring 标记；核心要 addMapper",
        "多参无 @Param 只有 param1/param2",
        "default 方法不解析 SQL",
        "MapperProxy 绑定单个 SqlSession",
        "M2：SqlSession 与 Executor 体系",
    ], color=PURPLE)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次 Mapper 调用的端到端流程", "getMapper → 代理 → 结果",
                  ["输入：接口 Class + Method + 实参；输出：SQL 结果或异常",
                   "MyBatis 3.5.20 · 三个分叉：Object / default / 普通 SQL 方法"])
    y = section(b, y, "① 取代理：查表后创建", MYBATIS)
    y = step(b, y, "getMapper", "DefaultSqlSession→Configuration→MapperRegistry", MYBATIS)
    y = step(b, y, "查表", "knownMappers[接口]→MapperProxyFactory", MYBATIS)
    y = step(b, y, "造代理", "newInstance(session)→Proxy.newProxyInstance", MYBATIS)
    y = step(b, y, "输入", "接口 Class + Method + 实参；代理持有当前 session", MYBATIS,
             arrow_next=False)

    y = section(b, y, "② invoke：先分流再进 SQL", TEAL)
    y = step(b, y, "Object 方法", "toString/hashCode/equals→反射到 handler 自身", TEAL)
    y = step(b, y, "default 方法", "MethodHandle 调默认实现，不查 MappedStatement", TEAL)
    y = step(b, y, "普通方法", "cachedInvoker(method)→methodCache 命中或新建", TEAL,
             arrow_next=False)
    y = rows_card(b, y, [
        ("命中缓存", "Method→MapperMethodInvoker；工厂级共享，跨 session 复用"),
        ("未命中", "new MapperMethod(接口,方法,配置)→PlainMethodInvoker"),
        ("异常", "unwrapThrowable 剥掉 JDK 代理包装，原样抛 BindingException"),
    ], color=TEAL)

    y = section(b, y, "③ MapperMethod：翻译成 SqlSession 调用", AMBER)
    y = step(b, y, "SqlCommand", "statementId=接口.方法名；缺失→Invalid bound", AMBER)
    y = step(b, y, "MethodSignature", "返回类型→many/map/cursor/optional/void", AMBER)
    y = step(b, y, "ParamNameResolver", "@Param→真实名→下标；跳过特殊参数", AMBER)
    y = step(b, y, "execute", "按 SqlCommandType 与签名分派", AMBER, arrow_next=False)
    y = rows_card(b, y, [
        ("SELECT", "void+Handler / many / map / cursor / selectOne"),
        ("DML", "rowCount→void/int/long/boolean，其它抛错"),
        ("FLUSH", "@Flush 方法无 statement→flushStatements"),
    ], color=AMBER)

    y = section(b, y, "④ 输出：返回值适配与失败边界", PURPLE)
    y = step(b, y, "SqlSession", "selectOne/List/Map/Cursor 或 insert/update", PURPLE)
    y = step(b, y, "适配", "many 转数组/集合；Optional 包装；空结果 null", PURPLE)
    y = step(b, y, "失败", "primitive 得 null 或类型不支持→BindingException", PURPLE,
             arrow_next=False)
    y = footer_box(b, y + 2, [
        "不变量：statementId 不含参数类型→方法不能重载；",
        "控制流全在 MapperMethod，代理不缓存查询结果。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 注册状态机与参数数据结构", "状态变迁 · 结构 · 失败回退",
                  ["注册：未注册 → 注册中(put factory) → 已注册",
                   "结构：SqlCommand + MethodSignature + ParamNameResolver"])
    y = section(b, y, "① addMapper 的状态与三个出口", MYBATIS)
    y = step(b, y, "未注册", "knownMappers 无接口；getMapper→not known", MYBATIS)
    y = step(b, y, "校验", "非接口忽略；hasMapper→already known", MYBATIS)
    y = step(b, y, "注册中", "put(接口, MapperProxyFactory)→parse", MYBATIS)
    y = step(b, y, "解析", "注解 + 同名 XML→MappedStatement", MYBATIS)
    y = step(b, y, "已注册", "可 getMapper；同一 Configuration 内不再解析", MYBATIS,
             arrow_next=False)
    y = rows_card(b, y, [
        ("成功", "loadCompleted=true；代理可创建，statement 已写入 StrictMap"),
        ("解析失败", "finally 中 loadCompleted=false→knownMappers.remove 回滚"),
        ("重复注册", "hasMapper=true→BindingException，状态不变"),
    ], color=RED)

    y = section(b, y, "② MapperMethod 的结构", TEAL)
    y = rows_card(b, y, [
        ("SqlCommand", "name=statementId；type=SQL 类型；@Flush 允许无 statement"),
        ("MethodSignature", "returnsMany/Map/Cursor/Optional/Void + 两个特殊参数下标"),
        ("ParamNameResolver", "SortedMap<下标,名字>；names 构造后不可变"),
    ], color=TEAL)

    y = section(b, y, "③ getNamedParams 的三种产物", AMBER)
    y = rows_card(b, y, [
        ("无普通参数", "args 为空或没有普通参数→null"),
        ("单参且无 @Param", "非集合/数组→参数本身；集合→ParamMap(collection/list)"),
        ("多参或带 @Param", "ParamMap：名字 + param1..N；不覆盖 @Param 名"),
    ], color=AMBER)

    y = section(b, y, "④ 失败与边界一览", PURPLE)
    y = rows_card(b, y, [
        ("Invalid bound", "statementId 查不到且方法无 @Flush"),
        ("Parameter not found", "ParamMap.get 的 key 不在 names 中"),
        ("primitive null", "selectOne 返回 null，但方法签名是基本类型"),
        ("already contains key", "StrictMap 重复 statementId（重载/重复定义）"),
        ("not known to registry", "接口未 addMapper/未绑定 XML 就 getMapper"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "注册/解析发生在启动期，代理创建发生在 getMapper 时；",
        "methodCache 只存方法描述器，SQL 执行仍用当前 session。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-proxy-chain.png", FIG_DIR / "web" / "fig1-proxy-chain.jpg")

    svg_path2 = Path("/tmp/mybatis-m1-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-mapper-flow.png", FIG_DIR / "web" / "fig2-mapper-flow.jpg")

    svg_path3 = Path("/tmp/mybatis-m1-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-registry-state.png", FIG_DIR / "web" / "fig3-registry-state.jpg")
