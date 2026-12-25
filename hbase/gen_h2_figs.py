#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H2 内容配图（手机版）：一次 Put 的 WAL/MemStore/flush 路径。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-写入路径WAL与MemStore-figs"
ORANGE = "#C2410C"


def fig1():
    b, y = header("图 1 · HBase 写入路径", "一次 Put：WAL 先走，MemStore 后写",
                  ["数据面：RSRpcServices → HRegion → WAL → MemStore",
                   "flush 异步：active → snapshot → HFile → WAL 标记"])
    y = section(b, y, "① Put 的 6 步（doMiniBatchMutate）", ORANGE)
    y = step(b, y, "lockRowsAndBuild", "行锁 + Region updatesLock 读锁", ORANGE)
    y = step(b, y, "prepareMiniBatch", "补时间戳 / delta / CP hook", ORANGE)
    y = step(b, y, "buildWALEdits", "按 nonce 拼 WALEdit；SKIP_WAL 跳过", ORANGE)
    y = step(b, y, "doWALAppend", "appendData 拿 txid → sync → writeEntry", ORANGE)
    y = step(b, y, "writeMiniBatch", "applyFamilyMapToMemStore → HStore → MemStore", ORANGE)
    y = step(b, y, "completeMiniBatch", "postBatchMutate CP hook + mvcc.completeAndWait", ORANGE, arrow_next=False)

    y = section(b, y, "② WAL 层：append 与 sync 分离", ORANGE)
    y = card(b, y, [
        "WALFactory：default→AsyncFSWAL/FSHLog",
        "appendData：mvcc.begin→FSWALEntry→stamp cells",
        "WALKeyImpl：region/table/sequenceId/writeEntry",
        "WALEdit：一批 Cell（per nonce）；marker 另走",
        "HRegion.sync：Meta 总 sync；普通按 durability 分流",
    ], color=BLUE)

    y = section(b, y, "③ Durability：默认 hflush，不是 fsync", AMBER)
    y = card(b, y, [
        "hbase.wal.hsync=false → 默认 SYNC_WAL",
        "SYNC_WAL：wal.sync(txid,false)（hflush）",
        "FSYNC_WAL：wal.sync(txid,true)（hsync）",
        "SKIP_WAL：不写 WAL；ASYNC_WAL：写但不等 sync",
        "hbase.wal.provider=default → AsyncFSWALProvider",
        "WAL sync 超时 5 分钟 → abort RegionServer",
    ], color=AMBER)

    y = section(b, y, "④ MemStore：active / snapshot 双缓冲", TEAL)
    y = card(b, y, [
        "DefaultMemStore：active + snapshot 双缓冲",
        "写：HStore.add → AbstractMemStore.add",
        "HRegion.applyToMemStore：add / delta upsert",
        "snapshot：active→immutable；新写进新 active",
        "flush 成功 clearSnapshot；失败靠 WAL 重放",
    ], color=TEAL)

    y = section(b, y, "⑤ flush 触发：Region / 全局 / 周期", PURPLE)
    y = card(b, y, [
        "Region：heap+offHeap > 128MB → requestFlush",
        "Region 硬阻塞：>4×flush size",
        "全局：RS MemStore > 40% 堆 → 刷最大 Region",
        "周期：1h（系统表 5min）/ 3000 万编辑 + 随机延迟",
        "StoreFile 太多：延迟最多 90s + 请求 compaction/split",
    ], color=PURPLE)

    y = section(b, y, "⑥ flush：snapshot 快切，HFile 异步写", ORANGE)
    y = step(b, y, "requestFlush()", "writestate.flushRequested 防重；进 DelayQueue", ORANGE)
    y = step(b, y, "flushcache()", "读锁 + flushing 标志；FlushPolicy 选 Store", ORANGE)
    y = step(b, y, "prepare", "updates 写锁 + WAL startCacheFlush + START", ORANGE)
    y = step(b, y, "snapshot", "memstore.snapshot() 切 immutable；释放写锁", ORANGE)
    y = step(b, y, "write HFile", "DefaultStoreFlusher 扫描 snapshot 写临时文件", ORANGE)
    y = step(b, y, "commit", "commitStoreFiles + clearSnapshot + COMMIT", ORANGE, arrow_next=False)

    y = section(b, y, "⑦ 默认值与易错点", ORANGE)
    y = card(b, y, [
        "flush 不在 Put 内同步完成：返回成功 ≠ 已生成 HFile",
        "WALEdit 先于 MemStore；sequenceId 来自 MVCC 写编号",
        "mvcc.completeAndWait 后才让写可见",
        "128MB 请求线 / 4× 阻塞线 / 40% 全局线",
        "flush 失败：ABORT_FLUSH → abort RS",
        "下一篇 H3：读路径 MemStore + HFile + BlockCache",
    ], color=ORANGE)
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 一次 Put 的端到端写路径", "同步段短，异步段长",
                  ["同步：行锁 → WAL append/sync → MemStore → MVCC",
                   "异步：阈值触发 → snapshot → 临时 HFile → commit"])
    y = section(b, y, "① 同步写段（客户端返回前）", ORANGE)
    y = step(b, y, "1. RPC 与配额校验", "toPut、cell size、quota；进 Region.put", ORANGE)
    y = step(b, y, "2. Region 入口", "只读/资源检查；startRegionOperation", ORANGE)
    y = step(b, y, "3. 行锁与 mini-batch", "lockRowsAndBuildMiniBatch；同行互斥", ORANGE)
    y = step(b, y, "4. updates 读锁", "lock(updatesLock.readLock)；disableInterrupts", ORANGE)
    y = step(b, y, "5. 准备与 WALEdit", "prepareMiniBatchOperations；buildWALEdits", ORANGE)
    y = step(b, y, "6. append + sync", "mvcc.begin → appendData → sync(txid)", ORANGE)
    y = step(b, y, "7. 写 MemStore", "applyFamilyMapToMemStore → HStore.add", ORANGE)
    y = step(b, y, "8. MVCC complete", "completeAndWait；写编号提交，读可见", ORANGE, arrow_next=False)

    y = section(b, y, "② 异步 flush 段（返回之后）", TEAL)
    y = step(b, y, "触发", "Region >128MB / 全局 >40% 堆 / 周期检查", TEAL)
    y = step(b, y, "排队", "requestFlush → MemStoreFlusher DelayQueue", TEAL)
    y = step(b, y, "切快照", "updates 写锁 → START_FLUSH → snapshot()", TEAL)
    y = step(b, y, "写 HFile", "DefaultStoreFlusher 写临时文件", TEAL)
    y = step(b, y, "提交", "commitStoreFiles → COMMIT_FLUSH → 回收 WAL", TEAL, arrow_next=False)

    y = section(b, y, "③ 失败与边界", ORANGE)
    y = card(b, y, [
        "WAL sync 超时：abort RS，不能当普通错误重试",
        "flush 写/commit 失败：ABORT_FLUSH → abort RS",
        "抛 DroppedSnapshotException；靠 WAL 重放恢复",
        "SKIP_WAL：只写 MemStore，崩溃可丢",
        "SYNC_WAL=hflush；FSYNC_WAL=hsync",
        "返回成功 ≠ HFile 已生成",
    ], color=AMBER)
    y = footer_box(b, y, ["顺序不变量：WAL append/sync → MemStore → MVCC complete。"], color=TEAL)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · MemStore 双缓冲与 flush 三层阈值", "active 接写，snapshot 供 flush",
                  ["不变量：snapshot 清掉前，读必须合并 active + snapshot",
                   "三层阈值：Region 128MB / 阻塞 4× / 全局 40% 堆"])
    y = section(b, y, "① 两个 segment", TEAL)
    y = rows_card(b, y, [
        ("active（可变）", "当前写入的 MutableSegment；读实时可见"),
        ("snapshot（不可变）", "flush 中保留；读仍需合并；commit 后清"),
    ], color=TEAL)

    y = section(b, y, "② flush 状态流转", ORANGE)
    y = step(b, y, "准备", "updates 写锁 → START_FLUSH → snapshot()", ORANGE)
    y = step(b, y, "写 HFile", "新 active 继续接写；snapshot 写临时文件", ORANGE)
    y = step(b, y, "提交", "commitStoreFiles → COMMIT_FLUSH（sync）", ORANGE)
    y = step(b, y, "清理", "clearSnapshot → completeCacheFlush → 回收 WAL", ORANGE, arrow_next=False)

    y = section(b, y, "③ 三层阈值与周期", AMBER)
    y = rows_card(b, y, [
        ("128MB 请求线", "Region MemStore > flush.size → requestFlush"),
        ("4× 阻塞线", "checkResources 抛 RegionTooBusyException"),
        ("40% 堆全局线", "超限刷最大 Region，降到 95%×上限"),
        ("周期线", "1 小时或 3000 万编辑；随机延迟 0–300s"),
    ], color=AMBER)

    y = section(b, y, "④ 失败边界", ORANGE)
    y = card(b, y, [
        "HFile 写/commit 失败：ABORT_FLUSH → abort RS",
        "抛 DroppedSnapshotException；靠 WAL 重放恢复",
        "WAL sync 超时：WALSyncTimeoutIOException → abort RS",
        "不完整的 snapshot 不能继续对外服务",
    ], color=AMBER)
    y = footer_box(b, y, ["读不变量：snapshot 未清前，扫描同时包含 active 与 snapshot。"], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-write-path.png", FIG_DIR / "web" / "fig1-write-path.jpg")

    svg_path2 = Path("/tmp/hbase-h2-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-memstore-flush.png", FIG_DIR / "web" / "fig2-memstore-flush.jpg")

    svg_path3 = Path("/tmp/hbase-h2-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-put-path.png", FIG_DIR / "web" / "fig3-put-path.jpg")
