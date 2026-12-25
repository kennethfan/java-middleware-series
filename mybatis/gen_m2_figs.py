#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M2 内容配图（手机版）：SqlSession 与 Executor 执行链。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-SqlSession与Executor体系-figs"
MYBATIS = "#b91c1c"


def fig1():
    b, y = header("图 1 · SqlSession 与 Executor 执行链", "Transaction · Executor · CachingExecutor",
                  ["MyBatis 3.5.20 · openSession → Transaction + Executor",
                   "ExecutorType：SIMPLE / REUSE / BATCH；默认 SIMPLE + autoCommit=false"])
    y = section(b, y, "① 会话工厂：openSession", MYBATIS)
    y = step(b, y, "openSession", "Environment→TransactionFactory→Transaction", MYBATIS)
    y = step(b, y, "默认", "SIMPLE；autoCommit=false；level=null", MYBATIS)
    y = step(b, y, "连接", "openSession(Connection)：读 autoCommit；newTransaction(conn)", MYBATIS)
    y = step(b, y, "会话", "DefaultSqlSession(config, executor, autoCommit)", MYBATIS)
    y = step(b, y, "开关", "dirty/autoCommit；isCommitOrRollbackRequired", MYBATIS)
    y = step(b, y, "动作", "commit/rollback/close；selectOne>1→TooManyResults", MYBATIS, arrow_next=False)

    y = section(b, y, "② Executor 选择", TEAL)
    y = step(b, y, "newExecutor", "BATCH→Batch；REUSE→Reuse；其余→Simple", TEAL)
    y = step(b, y, "缓存入口", "cacheEnabled→CachingExecutor", TEAL)
    y = step(b, y, "插件", "interceptorChain.pluginAll(executor)", TEAL)
    y = step(b, y, "默认值", "defaultExecutorType=SIMPLE；cacheEnabled=true", TEAL, arrow_next=False)

    y = section(b, y, "③ BaseExecutor 模板", AMBER)
    y = step(b, y, "一级缓存", "localCache=PerpetualCache；key=msId+分页+sql+参数+env", AMBER)
    y = step(b, y, "命中", "resultHandler==null 才查；queryCursor 不查", AMBER)
    y = step(b, y, "刷新", "flushCache/update 清；STATEMENT 结束清", AMBER)
    y = step(b, y, "延迟", "deferredLoads/queryStack；EXECUTION_PLACEHOLDER", AMBER)
    y = step(b, y, "事务", "commit：clear→flush→tx.commit；close→rollback", AMBER, arrow_next=False)

    y = section(b, y, "④ 物理执行器与事务", PURPLE)
    y = step(b, y, "Simple", "每次 prepare/close；游标 closeOnCompletion", PURPLE)
    y = step(b, y, "Reuse", "Map<sql,Statement>；flush/close 才关", PURPLE)
    y = step(b, y, "Batch", "同 sql+ms 组批；update 返回哨兵", PURPLE)
    y = step(b, y, "Batch flush", "查询先 flush；executeBatch→BatchResult", PURPLE)
    y = step(b, y, "Caching", "二级：ms.getCache+useCache+无 OUT", PURPLE)
    y = step(b, y, "事务", "JdbcTransaction 懒/重置；Managed no-op", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 易错与默认值", MYBATIS)
    y = card(b, y, [
        "DefaultSqlSession 非线程安全；模板才线程安全",
        "cacheEnabled 控制二级入口，不控制一级缓存",
        "autoCommit=false+dirty 未 commit，close 会 rollback",
        "selectOne>1 抛 TooManyResults；dirtySelect 会标脏",
        "ResultHandler/queryCursor 不查本地缓存",
        "BATCH update 返回哨兵；真实计数看 flushStatements",
        "M3：StatementHandler 与参数/结果映射",
    ], color=MYBATIS)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次查询在 SqlSession/Executor 中的流程", "装配 → 缓存 → 执行 → 回写",
                  ["输入：Mapper 调用或 SqlSession API + 参数 + RowBounds",
                   "输出：List/对象/Cursor；事务与缓存副作用随路径产生"])
    y = section(b, y, "① 装配：openSession 给会话配齐执行器", MYBATIS)
    y = step(b, y, "openSession", "Environment→TransactionFactory→Jdbc/Managed", MYBATIS)
    y = step(b, y, "newExecutor", "BATCH/REUSE→对应实现；其余→SimpleExecutor", MYBATIS)
    y = step(b, y, "包缓存", "cacheEnabled=true→CachingExecutor", MYBATIS)
    y = step(b, y, "包插件", "interceptorChain.pluginAll 在最外层", MYBATIS)
    y = step(b, y, "会话", "共享 config + executor/autoCommit/dirty", MYBATIS, arrow_next=False)

    y = section(b, y, "② 查询：先二级入口，再一级缓存", TEAL)
    y = step(b, y, "CachingExecutor", "cache+useCache+无 handler/OUT 才查 TCM", TEAL)
    y = step(b, y, "BaseExecutor", "BoundSql + CacheKey；flushCache 先清 localCache", TEAL)
    y = step(b, y, "查本地", "resultHandler==null 才 get；命中直接返回", TEAL)
    y = step(b, y, "未命中", "占位→doQuery→移除占位→成功才 put", TEAL, arrow_next=False)
    y = rows_card(b, y, [
        ("缓存命中", "返回 List，不进入物理执行器"),
        ("ResultHandler 查询", "跳过 localCache，直接查数据库并逐行回调"),
        ("queryCursor", "不查 localCache，返回 DefaultCursor 延迟读"),
    ], color=TEAL)

    y = section(b, y, "③ 执行：物理执行器与结果回写", AMBER)
    y = step(b, y, "Simple", "每次 prepareStatement→执行→finally close", AMBER)
    y = step(b, y, "Reuse", "按 SQL 复用 prepareStatement；每次重绑参数", AMBER)
    y = step(b, y, "Batch", "连续同 sql+ms 组批；查询前先 flushStatements", AMBER)
    y = step(b, y, "收尾", "queryStack 归零→deferredLoads→STATEMENT 清缓存", AMBER,
             arrow_next=False)
    y = footer_box(b, y + 2, [
        "失败：Executor closed / SQLException 包成 ExceptionFactory；",
        "selectOne 多条→TooManyResultsException；失败结果不写 localCache。",
    ])

    y = section(b, y, "④ 写与事务：在模板里统一收口", PURPLE)
    y = step(b, y, "update", "先 clearLocalCache，再 doUpdate；Batch 返回哨兵", PURPLE)
    y = step(b, y, "commit", "clear→flushStatements→required 才事务提交", PURPLE)
    y = step(b, y, "rollback", "clear→flushStatements(true)→required 才回滚", PURPLE)
    y = step(b, y, "close", "forceRollback=!autoCommit&&dirty；再关事务", PURPLE, arrow_next=False)
    y = rows_card(b, y, [
        ("BATCH 行数", "update 返回 Integer.MIN_VALUE+1002，真实计数看 BatchResult"),
        ("二级缓存提交", "CachingExecutor.commit 同时 tcm.commit（M4 展开）"),
        ("自动提交", "autoCommit=true 时 JDBC 已提交，commit(required=false)"),
    ], color=PURPLE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 会话状态与 CacheKey 结构", "autoCommit / dirty · 缓存键",
                  ["状态：dirty 决定默认会话的 commit / rollback / close",
                   "结构：CacheKey = 语句 + 分页 + SQL + 参数 + 环境"])
    y = section(b, y, "① dirty 从哪来、到哪去", MYBATIS)
    y = step(b, y, "初始", "autoCommit=false；dirty=false", MYBATIS)
    y = step(b, y, "普通查询", "select/selectCursor：不改变 dirty", MYBATIS)
    y = step(b, y, "标脏查询", "dirtySelect=true→dirty=true（close 也会 rollback）", MYBATIS)
    y = step(b, y, "写操作", "insert/update/delete→先 dirty=true，再执行", MYBATIS)
    y = step(b, y, "提交/回滚", "required=!autoCommit&&dirty；完成后 dirty=false", MYBATIS)
    y = step(b, y, "关闭", "同一表达式决定 executor.close(forceRollback)", MYBATIS,
             arrow_next=False)
    y = rows_card(b, y, [
        ("忘记 commit", "autoCommit=false 且 dirty→close 触发 rollback，写入丢失"),
        ("只读会话", "dirty=false→commit 不提交 JDBC 事务"),
        ("autoCommit=true", "写操作即时提交；commit/rollback 的 required=false"),
        ("dirtySelect", "只做了一次查询也可能让 close 回滚"),
    ], color=RED)

    y = section(b, y, "② CacheKey 由哪些字段组成", TEAL)
    y = rows_card(b, y, [
        ("ms.getId()", "不同 statement 的方法 id；同一 SQL 不同语句也不共用"),
        ("offset / limit", "RowBounds 窗口不同→key 不同"),
        ("boundSql.getSql()", "动态 SQL 最终文本（#{} 已变 ?）"),
        ("非 OUT 参数值", "additional→null→简单类型→MetaObject.getValue"),
        ("environment.id", "多数据源/环境隔离；环境为空则跳过"),
    ], color=TEAL)

    y = section(b, y, "③ 一级缓存命中条件", AMBER)
    y = rows_card(b, y, [
        ("同一 Executor", "每个 SqlSession 新建 Executor 与 PerpetualCache"),
        ("无 ResultHandler", "resultHandler!=null 时不读 localCache"),
        ("非 queryCursor", "queryCursor 直接 doQueryCursor"),
        ("未被刷新", "flushCache/update/STATEMENT 顶层结束会清空"),
        ("占位处理", "queryFromDatabase 先放占位，成功后替换，失败不缓存"),
    ], color=AMBER)

    y = section(b, y, "④ 常见失败边界", PURPLE)
    y = rows_card(b, y, [
        ("TooManyResults", "selectOne 命中多行，属于会话层不是映射层"),
        ("Executor was closed", "关闭后再用 SqlSession/Executor"),
        ("Caching OUT params", "带 OUT 的 CALLABLE 不能走二级缓存"),
        ("BatchUpdateException", "批量 flush 失败→BatchExecutorException（M2）"),
    ], color=PURPLE)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-session-executor.png", FIG_DIR / "web" / "fig1-session-executor.jpg")

    svg_path2 = Path("/tmp/mybatis-m2-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-session-query-flow.png", FIG_DIR / "web" / "fig2-session-query-flow.jpg")

    svg_path3 = Path("/tmp/mybatis-m2-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-session-state.png", FIG_DIR / "web" / "fig3-session-state.jpg")
