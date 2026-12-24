#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M4 内容配图（手机版）：一级缓存与二级缓存。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-一级缓存与二级缓存-figs"
MYBATIS = "#b91c1c"


def fig1():
    b, y = header("图 1 · 一级缓存与二级缓存：两层边界与事务暂存",
                  "LocalCache · TransactionalCache",
                  ["MyBatis 3.5.20 · L1=Executor.localCache；L2=namespace Cache",
                   "cacheEnabled 控 L2 入口，不控 L1；commit 才写 L2"])
    y = section(b, y, "① 一级缓存：BaseExecutor", MYBATIS)
    y = step(b, y, "所在", "localCache=PerpetualCache；localOutputParameterCache", MYBATIS)
    y = step(b, y, "作用域", "每 SqlSession/Executor；localCacheScope=SESSION 默认", MYBATIS)
    y = step(b, y, "查询", "resultHandler==null 才查；queryCursor 不查", MYBATIS)
    y = step(b, y, "写入", "占位 EXECUTION_PLACEHOLDER→doQuery→put list", MYBATIS)
    y = step(b, y, "清理", "update 清；flushCache 顶层清；STATEMENT 归零清", MYBATIS)
    y = step(b, y, "提交", "commit/rollback/close 清；CALLABLE OUT 回填", MYBATIS, arrow_next=False)

    y = section(b, y, "② CacheKey 与二级入口", TEAL)
    y = step(b, y, "组成", "ms.id+offset+limit+sql+非 OUT 参数值+env.id", TEAL)
    y = step(b, y, "取值", "additional→null→简单类型→MetaObject", TEAL)
    y = step(b, y, "比较", "hashcode/checksum/count/updateList；ArrayUtil.equals", TEAL)
    y = step(b, y, "门控", "cacheEnabled→CachingExecutor；getCache+useCache", TEAL)
    y = step(b, y, "查询", "tcm.getObject 命中返回；未命中 delegate→tcm.putObject", TEAL)
    y = step(b, y, "事务", "commit→tcm.commit；rollback(required=true)→tcm.rollback", TEAL, arrow_next=False)

    y = section(b, y, "③ TransactionalCache", AMBER)
    y = step(b, y, "字段", "entriesToAddOnCommit/entriesMissedInCache/clearOnCommit", AMBER)
    y = step(b, y, "get/put", "get delegate 记 miss；put 只入 pending", AMBER)
    y = step(b, y, "commit", "clearOnCommit→delegate.clear；flush pending；missed 写 null", AMBER)
    y = step(b, y, "rollback", "missed→removeObject；丢弃 pending/clear", AMBER)
    y = step(b, y, "锁", "BlockingCache：get 未命中持锁；commit/rollback 释放", AMBER)
    y = step(b, y, "边界", "每 session tcm；同 session 第二次靠 L1", AMBER, arrow_next=False)

    y = section(b, y, "④ Cache/CacheBuilder 装配", PURPLE)
    y = step(b, y, "基类", "PerpetualCache HashMap；无淘汰；String id 构造", PURPLE)
    y = step(b, y, "装饰", "eviction→Scheduled→Serialized→Logging→Sync", PURPLE)
    y = step(b, y, "默认", "eviction=LRU 1024；readWrite=true；blocking=false", PURPLE)
    y = step(b, y, "配置", "XML <cache> / @CacheNamespace；cache-ref 共享实例", PURPLE)
    y = step(b, y, "自定义", "非 Perpetual 只加 Logging；标准装饰跳过", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 易错与默认值", MYBATIS)
    y = card(b, y, [
        "cacheEnabled 控 L2 入口，不控 L1",
        "useCache=false 仍可能命中 L1",
        "L2 miss 但 L1 hit → 暂存待 commit",
        "rollback 不执行 clear；clearOnCommit 丢弃",
        "cache-ref 共享 Cache，flush 相互影响",
        "BlockingCache 必须正常 commit/rollback 解锁",
        "M5：插件/拦截器链",
    ], color=MYBATIS)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-cache.png", FIG_DIR / "web" / "fig1-cache.jpg")
