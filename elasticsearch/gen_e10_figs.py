#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 E10 内容配图（手机版）：深度分页、mapping 爆炸与调优。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, RED, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg)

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


def fig2():
    b, y = header("图 2 · 翻页方案的选择与校验", "校验在前，执行在后",
                  ["from/size 有窗口上限", "search_after + PIT 是深翻页解法"])

    y = section(b, y, "① 选方案")
    y = card(b, y, ["浅页 + 要跳页 → from/size",
                    "连续翻页 / 深翻页 → search_after + PIT",
                    "全量导出 → scroll（快照遍历，不能跳页）",
                    "按时间分批 → 时间/ID 游标"], color=BLUE, line_h=26)

    y = section(b, y, "② 请求校验（按请求类型命中）")
    y = step(b, y, "max_result_window", "from+size > 10000 → 报错", AMBER, arrow_next=False)
    y = step(b, y, "scroll 单批", "size > 10000 → Batch size too large", AMBER, arrow_next=False)
    y = step(b, y, "search_after", "from 必须为 0；PIT 可补 _shard_doc", AMBER, arrow_next=False)

    y = section(b, y, "③ 三种执行路径（三选一）")
    y = step(b, y, "from/size", "每分片取 from+size → TopDocs.merge", TEAL, arrow_next=False)
    y = step(b, y, "search_after + PIT", "固定 Reader；带 last sort 数组继续", TEAL, arrow_next=False)
    y = step(b, y, "scroll", "建 reader 上下文；scroll_id 续批", TEAL, arrow_next=False)

    y = section(b, y, "④ 边界与失败")
    y = card(b, y, ["结果窗口：from+size 或 scroll size 超限",
                    "scroll 上下文 > 500 → TooManyScrollContexts",
                    "PIT keep_alive 过期 → SearchContextMissing",
                    "search_after 不可回退/跳页；scroll 不可跳页",
                    "index.sort 是查询排序前缀 → 可早停",
                    "调大 max_result_window = 每分片 top N 同步涨"], color=RED, line_h=26)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 动态字段与 mapping 上限", "新字段写入时会发生什么",
                  ["dynamic 决定新字段去向", "上限 1000 / 20 / 50 / 10000"])

    y = section(b, y, "① 新字段到达")
    y = step(b, y, "文档含未知字段", "文档解析 → 判断根/对象级 dynamic", BLUE)
    y = step(b, y, "进入 dynamic 分支", "TRUE / FALSE / STRICT / RUNTIME", BLUE, arrow_next=False)

    y = section(b, y, "② 四种分支")
    y = card(b, y, ["TRUE（默认）：自动新增 mapping",
                    "  新增前检查字段/深度/嵌套上限",
                    "FALSE：忽略未知字段，_source 仍保留",
                    "STRICT：未知字段写入失败",
                    "RUNTIME：生成运行时字段，不建倒排"], color=AMBER, line_h=26)

    y = section(b, y, "③ 硬上限（超限即写失败）")
    y = card(b, y, ["total_fields.limit = 1000",
                    "depth.limit = 20",
                    "nested_fields.limit = 50",
                    "nested_objects.limit = 10000",
                    "ignore_dynamic_beyond_limit 只管动态更新",
                    "显式 mapping 更新仍校验上限"], color=RED, line_h=26)

    y = section(b, y, "④ 治理顺序")
    y = step(b, y, "显式 mapping", "核心字段先声明", TEAL)
    y = step(b, y, "dynamic_templates", "字符串统一 keyword + ignore_above", TEAL)
    y = step(b, y, "flattened", "键不可枚举的属性表收进一个字段", TEAL)
    y = step(b, y, "reindex / alias", "改类型、删字段、改排序才重建", TEAL, arrow_next=False)

    y = footer_box(b, y + 2, [
        "ignore_dynamic_beyond_limit=true 只影响动态新增，不是解除上限",
        "flattened 默认 depth_limit=20；放弃子字段独立 mapping",
    ])
    return svg(y + 16, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/es-e10-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-pagination-mapping.png", FIG_DIR / "web" / "fig1-pagination-mapping.jpg")

    svg_path.write_text(fig2(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig2-pagination-flow.png",
           FIG_DIR / "web" / "fig2-pagination-flow.jpg")

    svg_path.write_text(fig3(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig3-mapping-limit.png",
           FIG_DIR / "web" / "fig3-mapping-limit.jpg")
