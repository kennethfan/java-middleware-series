#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M1 内容配图（手机版）：Mapper 接口的代理与执行链。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-proxy-chain.png", FIG_DIR / "web" / "fig1-proxy-chain.jpg")
