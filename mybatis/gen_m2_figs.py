#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M2 内容配图（手机版）：SqlSession 与 Executor 执行链。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-session-executor.png", FIG_DIR / "web" / "fig1-session-executor.jpg")
