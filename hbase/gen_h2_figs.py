#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 H2 内容配图（手机版）：一次 Put 的 WAL/MemStore/flush 路径。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/hbase-h2-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-write-path.png", FIG_DIR / "web" / "fig1-write-path.jpg")
