#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E10 内容配图（手机版）：深度分页、mapping 爆炸与调优。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-深分页-mapping爆炸与调优-figs"


def fig1():
    b, y = header("图 1 · 深度分页、mapping 爆炸与调优", "深分页、字段爆、设计调优",
                  ["from/size 上限 10000；search_after + PIT", "mapping 默认 dynamic: true；1000 字段上限"])

    y = section(b, y, "① 三种翻页")
    y = card(b, y, ["from/size：每分片取 from+size 条 → merge",
                    "search_after：带最后 sort 值；只能向前",
                    "PIT：固定 Reader；自动补 _shard_doc",
                    "scroll：全量快照；不能跳页；最多 500 上下文",
                    "默认 track_total_hits=10000（超出 relation=gte）"], color=BLUE)

    y = section(b, y, "② from/size 的限制")
    y = card(b, y, ["from+size > index.max_result_window → 报错",
                    "默认 10000；scroll 单批 size 同限",
                    "调大 = 每分片 top N / 堆 / 网络一起涨",
                    "深翻页改 search_after(+PIT)"], color=BLUE)

    y = section(b, y, "③ PIT + search_after")
    y = card(b, y, ["POST /orders/_pit?keep_alive=1m → id",
                    "_search：pit.id + sort + search_after",
                    "sort 用业务唯一键 + _shard_doc 兜底",
                    "search_after 用返回的完整 sort 数组",
                    "from=0；不能与 scroll 同用；用完 DELETE /_pit",
                    "keep_alive 太短 → SearchContextMissingException"], color=TEAL)

    y = section(b, y, "④ scroll 规则")
    y = card(b, y, ["POST /orders/_search?scroll=1m",
                    "后续 POST /_search/scroll 带 scroll_id",
                    "scroll 内禁 from / search_after / rescore",
                    "search.max_open_scroll_context=500",
                    "用完 DELETE /_search/scroll"], color=TEAL)

    y = section(b, y, "⑤ mapping 上限")
    y = card(b, y, ["total_fields.limit = 1000",
                    "depth.limit = 20",
                    "nested_fields.limit = 50",
                    "nested_objects.limit = 10000",
                    "field_name_length 无限制 · dimension 32768",
                    "flattened.depth_limit = 20（默认）"], color=AMBER)

    y = section(b, y, "⑥ dynamic 四模式")
    y = card(b, y, ["TRUE：自动新增 mapping（默认）",
                    "FALSE：忽略未知字段；_source 保留",
                    "STRICT：未知字段写失败",
                    "RUNTIME：未知叶子变运行时字段（不建倒排）",
                    "ignore_dynamic_beyond_limit=false（仅动态）"], color=AMBER)

    y = section(b, y, "⑦ mapping 治理与字段开关")
    y = card(b, y, ["core 显式 + dynamic_templates 统一 keyword",
                    "扩展属性表 → flattened（depth_limit）",
                    "text 全文；keyword 精确 / 排序 / 聚合",
                    "index:false 不查；doc_values:false 不聚合",
                    "norms:false 无长度归一；enabled:false 只留 source",
                    "类型 / 删字段 / index.sort → reindex"], color=AMBER)

    y = section(b, y, "⑧ 索引排序与调优顺序")
    y = card(b, y, ["index.sort.field/order：建索引时；Property.Final",
                    "查询排序是索引排序前缀 → 早停",
                    "分片数不可变；副本可调；rollover/ILM",
                    "refresh / merge / shard 与字段一起压测",
                    "调优顺序：写法 → mapping → 生命周期 → 分片/节点"], color=PURPLE)

    y = section(b, y, "⑨ 排查速查")
    y = card(b, y, ["profile / _stats / _nodes/stats/jvm / fielddata",
                    "slowlog：query/fetch 阈值",
                    "Result window too large → search_after",
                    "TooManyBuckets → composite / 过滤（E7）",
                    "Total fields [1000] → 停动态 / 显式 mapping",
                    "text fielddata 禁用 → keyword"], color=RED)

    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e10-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-pagination-mapping.png", FIG_DIR / "web" / "fig1-pagination-mapping.jpg")
