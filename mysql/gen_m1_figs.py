#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M1 内容配图（手机版）：InnoDB 16KB 页结构。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, GREY, PURPLE, RED, SUB, TEAL, card, header,  # noqa: E402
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


if __name__ == "__main__":
    svg_path = Path("/tmp/m1-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-page.png", FIG_DIR / "web" / "fig1-page.jpg")
