#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M1 内容配图（手机版）：InnoDB 16KB 页结构。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, GREY, PURPLE, RED, SUB, TEAL, card, footer_box, header,  # noqa: E402
                        render, section, step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-InnoDB页结构-figs"


def fig1():
    b, y = header("图 1 · InnoDB 页结构", "一页 16KB 里有什么",
                  ["File Header → Page Header → 记录", "→ Page Directory → Trailer"])

    y = section(b, y, "① 一张索引页的七段")
    y = card(b, y, ["File Header：38B",
                    "Page Header：56B",
                    "Infimum / Supremum：两条哨兵",
                    "User Records：next_record 链（key 顺序）",
                    "Free Space：PAGE_HEAP_TOP 起",
                    "Page Directory：2B / slot",
                    "File Trailer：8B"], color=BLUE)
    b.append(txt(M, y - 2, "偏移 0 / 38 / 94 / 99；目录从页尾向前；最后 8B 是 Trailer", 15, SUB))
    y += 26

    y = section(b, y, "② COMPACT 记录头：rec 之前的 5 字节")
    y = step(b, y, "info(4b) + n_owned(4b)", "deleted / min_rec / version / instant", BLUE)
    y = step(b, y, "heap_no(13b) + status(3b)", "0 普通 · 1 节点 · 2 inf · 3 sup", TEAL)
    y = step(b, y, "next_record(16b)", "页内偏移，指向下一条记录", AMBER, arrow_next=False)
    b.append(txt(M, y - 2, "rec - offs 读取；REC_NEXT = rec - 2；heap_no 插入顺序、next 链 key 顺序", 14, SUB))
    y += 26

    y = section(b, y, "③ Page Directory：页尾的稀疏目录")
    y = card(b, y, ["slot 2 字节：记录相对页起点的偏移",
                    "从页尾向前生长（PAGE_DIR = 8）",
                    "slot 指向组内最后一条；n_owned = 组大小",
                    "每组 4~8 条（MIN=4、MAX=8）",
                    "查找：二分 slot → 组内线性"], color=TEAL)

    y = section(b, y, "④ 记住这些数字")
    y = card(b, y, ["16384  默认页大小",
                    "38  File Header · 56  Page Header",
                    "94  PAGE_DATA 起点",
                    "5  COMPACT 记录头 · 4~8  每组记录数",
                    "8  File Trailer · 17855  FIL_PAGE_INDEX"], color=AMBER)

    y = section(b, y, "⑤ 页与页：同层双向链表 + B+ 树层级")
    y = card(b, y, ["Page n-1 ↔ Page n ↔ Page n+1",
                    "同一 PAGE_LEVEL：PREV / NEXT 双链",
                    "PAGE_LEVEL=0：叶子页，存行",
                    ">0：非叶子页，存 键 + 子页号",
                    "根页分裂 → 树高 + 1"], color=PURPLE)

    return svg(y + 16, b)


def fig2():
    b, y = header("图 2 · 主键查询的端到端流程", "从根页到叶子，逐层下降",
                  ["输入：主键 key + dict_index_t 根页号", "输出：叶子页上的行记录 / 未命中"])

    y = section(b, y, "① 每一层都做同一件事")
    y = step(b, y, "根页 page_no", "dict_index_t.page；缺页先从磁盘读入", BLUE)
    y = step(b, y, "页内二分", "page_cur_search_with_match 二分 slot", TEAL)
    y = step(b, y, "组内线性", "next_record 链最多比较 4~8 条", TEAL)
    y = step(b, y, "读 PAGE_LEVEL", "0 = 叶子，>0 = 节点指针页", PURPLE, arrow_next=False)

    y = section(b, y, "② 分支：继续下降还是返回")
    y = card(b, y, ["LEVEL > 0：取记录尾部子页号",
                    "→ 读子页，回到「页内二分」",
                    "LEVEL = 0：叶子页，拿到整行",
                    "→ 输出；落在哨兵两侧则未命中"], title="分支判断", color=AMBER)

    y = section(b, y, "③ 代价与边界")
    y = footer_box(b, y, ["每层都可能缺页，一次 IO 读一整页 16KB",
                          "Buffer Pool 命中只省 IO，页内比较仍要做",
                          "页内查找 = 目录二分 + 组内线性"])

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 插入记录与页分裂决策", "页内先写入，空间不够才分裂",
                  ["先分配空间、挂链、维护目录", "两个容量边界：组大小与页空间"])

    y = section(b, y, "① 页内写入：三个动作")
    y = step(b, y, "在 PAGE_HEAP_TOP 分配", "写 5B 记录头 + 变长列表 + NULL 位图", BLUE)
    y = step(b, y, "挂 next_record 链", "按 key 顺序改前驱的 next 指针", BLUE)
    y = step(b, y, "更新页头与目录", "HEAP_TOP / N_RECS / n_owned", BLUE, arrow_next=False)

    y = section(b, y, "② 两个容量边界")
    y = card(b, y, ["组 ≤ 8 且页空间够：写入完成",
                    "组 > 8：page_dir_split_slot 拆组",
                    "页空间不够：进入页分裂分支"], title="判断顺序", color=AMBER)

    y = section(b, y, "③ 分裂：失败回退路径")
    y = step(b, y, "btr_page_split_and_insert", "页拆成两半，中间键提升父页", RED)
    y = step(b, y, "父页也满？", "是 → 继续向上递归分裂", RED)
    y = step(b, y, "根页分裂", "btr_root_raise_and_insert，树高 +1", RED, arrow_next=False)

    y = footer_box(b, y, ["分裂代价：多页分配、父页修改、兄弟链表维护",
                          "删除只打 REC_INFO_DELETED_FLAG，空间可复用",
                          "随机插入更容易触发分裂，带来写放大"])

    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-page", fig1), ("fig2-lookup-flow", fig2),
                     ("fig3-insert-split", fig3)):
        svg_path = Path(f"/tmp/m1-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
