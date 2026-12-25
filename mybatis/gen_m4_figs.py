#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M4 内容配图（手机版）：一级缓存与二级缓存。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 一次查询与提交的缓存路径", "L2 入口 → L1 → DB → 提交/回滚",
                  ["输入：Mapper 调用 + 参数/RowBounds + BoundSql",
                   "输出：List/对象；L1 立即写，L2 暂存到 commit 才写"])
    y = section(b, y, "① 装配：L1 与 L2 的入口", MYBATIS)
    y = step(b, y, "openSession", "newExecutor：Simple/Reuse/Batch + 事务", MYBATIS)
    y = step(b, y, "二级入口", "cacheEnabled=true 才包 CachingExecutor", MYBATIS)
    y = step(b, y, "插件", "pluginAll 在最外层；可拦截缓存/事务", MYBATIS)
    y = step(b, y, "输入", "statement + 参数 + RowBounds → BoundSql/CacheKey", MYBATIS,
             arrow_next=False)

    y = section(b, y, "② 查询：先 L2，再 L1，最后 DB", TEAL)
    y = step(b, y, "有 Cache", "ms.getCache()==null→直接 delegate", TEAL)
    y = step(b, y, "L2 条件", "useCache=true、handler==null、非 CALLABLE OUT", TEAL)
    y = step(b, y, "L2 读", "tcm.getObject：命中直接返回，不查 L1", TEAL)
    y = step(b, y, "L1 读", "flushCacheRequired 顶层清；handler==null 才查", TEAL)
    y = step(b, y, "L1 命中", "返回 List；CALLABLE 回填 OUT 参数", TEAL)
    y = step(b, y, "L1 未命中", "占位→doQuery→移除→成功 put；失败不缓存", TEAL,
             arrow_next=False)
    y = rows_card(b, y, [
        ("L2 命中", "直接 return，不进入 delegate，也不填充 L1"),
        ("L1 命中", "返回结果；CachingExecutor 把结果 tcm.putObject 到 L2 暂存"),
        ("ResultHandler / 游标", "二级与一级都绕过（游标不读不写 L1）"),
    ], color=TEAL)

    y = section(b, y, "③ 写与事务：L1 清、L2 暂存/落盘", AMBER)
    y = step(b, y, "update", "L2 flushCacheIfRequired→tcm.clear；L1 由 delegate 清", AMBER)
    y = step(b, y, "L1 写入", "一级缓存立即写；下一条 update 清空", AMBER)
    y = step(b, y, "L2 写入", "只进 entriesToAddOnCommit，不写共享 Cache", AMBER)
    y = step(b, y, "commit", "delegate→tcm：clear→flush→missed 写 null",
             AMBER)
    y = step(b, y, "rollback", "delegate.rollback；required 才 tcm.rollback（不写 pending）",
             AMBER)
    y = step(b, y, "close", "forceRollback? tcm.rollback : tcm.commit，再关 delegate", AMBER,
             arrow_next=False)
    y = footer_box(b, y + 2, [
        "边界：二级缓存跨 session 靠 namespace Cache 共享；",
        "事务暂存是 session 级；cache-ref 共享同一实例，flush 互相影响。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · TransactionalCache 状态与装饰链", "pending · missed · clear",
                  ["状态迁移：get/put/clear → commit/rollback",
                   "装饰顺序：eviction→Scheduled→Serialized→Logging→Sync→Blocking"])
    y = section(b, y, "① 三个字段与初始状态", MYBATIS)
    y = rows_card(b, y, [
        ("entriesToAddOnCommit", "本事务要写入的键值；putObject 只放这里"),
        ("entriesMissedInCache", "get 时 delegate 未命中的 key；用于 commit 写 null / rollback 解锁"),
        ("clearOnCommit", "clear() 置 true；本事务 get 直接返回 null，commit 才 delegate.clear"),
    ], color=MYBATIS)

    y = section(b, y, "② 状态如何迁移", TEAL)
    y = step(b, y, "初始", "pending 空、missed 空、clearOnCommit=false", TEAL)
    y = step(b, y, "get 未命中", "delegate 返回 null→missed.add(key)；返回 null", TEAL)
    y = step(b, y, "put", "只进 pending，不写共享 Cache", TEAL)
    y = step(b, y, "clear", "clearOnCommit=true；pending.clear；本事务 get 返回 null", TEAL)
    y = step(b, y, "commit", "clearOnCommit：delegate.clear；flush；missed→null；reset", TEAL)
    y = step(b, y, "rollback", "missed→delegate.removeObject；丢弃 pending/clear；reset", TEAL,
             arrow_next=False)
    y = rows_card(b, y, [
        ("回滚不 clear", "rollback 不执行 delegate.clear，旧缓存仍在（事务失败不污染共享缓存）"),
        ("close 选择", "forceRollback 决定 tcm.rollback 或 commit"),
        ("BlockingCache", "missed 写 null / removeObject 释放锁；clear 不清锁"),
    ], color=RED)

    y = section(b, y, "③ CacheBuilder 的装饰顺序（内→外）", AMBER)
    y = step(b, y, "① 基类", "PerpetualCache(HashMap)；自定义实现也可作为基类", AMBER)
    y = step(b, y, "② eviction", "默认 LruCache(1024)；也可 FIFO/SOFT/WEAK/自定义", AMBER)
    y = step(b, y, "③ Scheduled", "flushInterval 非空才包；访问时惰性 clear", AMBER)
    y = step(b, y, "④ Serialized", "readWrite=true 才包；要求 Serializable + 深拷贝", AMBER)
    y = step(b, y, "⑤ Logging", "统计命中率；所有标准路径都包", AMBER)
    y = step(b, y, "⑥ Synchronized", "方法级互斥；不保证业务组合原子性", AMBER)
    y = step(b, y, "⑦ Blocking", "blocking=true 最外包；按 key 锁 miss", AMBER, arrow_next=False)
    y = footer_box(b, y + 2, [
        "注意：只有 PerpetualCache 基类才应用标准装饰器；",
        "自定义 Cache 实现仅加 LoggingCache，其余需自行实现。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/mybatis-m4-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-cache.png", FIG_DIR / "web" / "fig1-cache.jpg")

    svg_path2 = Path("/tmp/mybatis-m4-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-cache-flow.png", FIG_DIR / "web" / "fig2-cache-flow.jpg")

    svg_path3 = Path("/tmp/mybatis-m4-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-txcache-state.png", FIG_DIR / "web" / "fig3-txcache-state.jpg")
