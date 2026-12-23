#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公众号手机端内容配图工具（560px 逻辑宽，竖排单栏，2x 渲染）。

适配微信公众号手机端（正文宽约 343–390px）：
  - 逻辑画布宽 560px，显示到手机后缩放约 0.6x，正文 18–20px 仍有 11–13px
  - 单栏/竖排布局，不用三栏并排
  - 标题 25–30px，小节标题 21px，正文 17.5–19px
  - SVG 用 Chrome 以 2x 渲染成 PNG，再缩到 1080 宽，同时存 web JPG
"""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path

from PIL import Image

W = 560
M = 24

BG, CARD, INK, SUB, FAINT = "#FAFAF7", "#FFFFFF", "#1A1A1A", "#5E5E5E", "#8B8B8B"
LINE, PAPER = "#DEDED6", "#F4F4EF"
TEAL, AMBER, RED, BLUE, PURPLE, GREY = "#0F6E66", "#A85B0A", "#A32B2B", "#2A4F8F", "#6B4F9E", "#8B8B8B"
ACCENT = AMBER
FONT = "PingFang SC, Hiragino Sans GB, sans-serif"
MONO = "Menlo, Consolas, monospace"

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def txt(x, y, s, size=18, fill=INK, weight="400", anchor="start", family=FONT, ls=0):
    extra = f' letter-spacing="{ls}"' if ls else ""
    return (f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
            f'fill="{fill}" font-weight="{weight}" text-anchor="{anchor}"{extra}>{esc(s)}</text>')


def rect(x, y, w, h, fill=CARD, stroke=LINE, r=12, sw=1.5):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')


def arrow(x1, y1, x2, y2, color=ACCENT, sw=2, dash=None, head=9):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    body = f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{sw}"{d}/>'
    ang = math.atan2(y2 - y1, x2 - x1)
    p1 = (x2 - head * math.cos(ang) + head * 0.55 * math.sin(ang),
          y2 - head * math.sin(ang) - head * 0.55 * math.cos(ang))
    p2 = (x2 - head * math.cos(ang) - head * 0.55 * math.sin(ang),
          y2 - head * math.sin(ang) + head * 0.55 * math.cos(ang))
    head_svg = (f'<polygon points="{x2:.1f},{y2:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" '
                f'fill="{color}"/>')
    return body + head_svg


def svg(height, parts, bg=BG):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height}" '
            f'viewBox="0 0 {W} {height}"><rect width="{W}" height="{height}" fill="{bg}"/>'
            + "".join(parts) + "</svg>")


def header(kicker, title, sub_lines):
    """返回 (parts, next_y)。标题最多两行，副标题每行不超过 26 个中文字。"""
    b = [txt(M, 34, kicker, 12.5, SUB, "500", ls=1.5),
         txt(M, 72, title, 26, INK, "700")]
    y = 98
    for line in sub_lines:
        b.append(txt(M, y, line, 13.5, SUB))
        y += 20
    return b, y + 12


def section(parts, y, title, color=INK, size=21):
    parts.append(txt(M, y + 10, title, size, color, "700"))
    return y + 26


def card(parts, y, lines, color=BLUE, h=None, x=M, w=W - 2 * M, line_h=27, size=17.5,
         first_color=None, title=None):
    """单栏卡片：左侧色条 + 若干行文字。lines 可为字符串或 (text, color)。"""
    pad = 16
    if title:
        lines = [title] + list(lines)
        pad = 18
    if h is None:
        h = pad * 2 + line_h * len(lines) - 4
    parts.append(rect(x, y, w, h, CARD))
    parts.append(f'<rect x="{x}" y="{y}" width="5" height="{h}" rx="2.5" fill="{color}"/>')
    ty = y + pad + 13
    for i, line in enumerate(lines):
        if isinstance(line, tuple):
            text, c = line
        else:
            text, c = line, (first_color if (i == 0 and first_color) else INK)
        parts.append(txt(x + 18, ty, text, size, c, "600" if i == 0 and title else "400"))
        ty += line_h
    return y + h + 14


def step(parts, y, label, desc, color=BLUE, x=M, w=W - 2 * M, arrow_next=True, h=52):
    """单栏流程步骤：标题 + 说明一行。"""
    parts.append(rect(x, y, w, h, PAPER, color, r=10, sw=1.2))
    parts.append(txt(x + 14, y + 22, label, 16.5, color, "700", family=MONO))
    parts.append(txt(x + 14, y + 42, desc, 15.5, SUB))
    if arrow_next:
        parts.append(arrow(x + 28, y + h, x + 28, y + h + 14, color=color, sw=2))
    return y + h + 16


def rows_card(parts, y, rows, color=BLUE, x=M, w=W - 2 * M, title_size=17, desc_size=14.5,
              row_h=46, pad=14):
    """条目卡片：每项两行（标题 + 说明）。"""
    h = pad * 2 + len(rows) * row_h - 4
    parts.append(rect(x, y, w, h, CARD))
    parts.append(f'<rect x="{x}" y="{y}" width="5" height="{h}" rx="2.5" fill="{color}"/>')
    ty = y + pad + 16
    for name, desc in rows:
        parts.append(txt(x + 18, ty, name, title_size, INK, "600"))
        if desc:
            parts.append(txt(x + 18, ty + 20, desc, desc_size, SUB))
        ty += row_h
    return y + h + 14


def footer_box(parts, y, lines, color=TEAL, size=14.5, line_h=22):
    """脚注框：若干行纯文字。"""
    pad = 14
    h = pad * 2 + line_h * len(lines) - 4
    parts.append(rect(M, y, W - 2 * M, h, "#F0F7F6", "#B8D9D5", 12))
    ty = y + pad + 13
    for line in lines:
        parts.append(txt(M + 16, ty, line, size, SUB))
        ty += line_h
    return y + h


def knowledge_map(title, sub_lines, groups, footer_lines):
    """知识地图：5 个主题分组，每组竖排条目（标题 + 一句话）。"""
    b, y = header("图 1 · 知识地图", title, sub_lines)
    for gtitle, gsub, color, items in groups:
        b.append(txt(M, y + 4, gtitle, 19, color, "700"))
        b.append(txt(M + 2, y + 26, gsub, 13.5, SUB))
        y += 36
        pad = 14
        h = pad * 2 + len(items) * 46 - 4
        b.append(rect(M, y, W - 2 * M, h, CARD))
        b.append(f'<rect x="{M}" y="{y}" width="5" height="{h}" rx="2.5" fill="{color}"/>')
        ty = y + pad + 16
        for name, desc in items:
            b.append(txt(M + 18, ty, name, 17.5, INK, "600"))
            b.append(txt(M + 18, ty + 20, desc, 14.5, SUB))
            ty += 46
        y += h + 14
    y = footer_box(b, y + 4, footer_lines)
    return svg(y + 20, b)


def render(svg_path: Path, png_path: Path, jpg_path: Path, height: int | None = None, scale: int = 2):
    """用 Chrome 渲染 SVG（逻辑宽 560）为 2x PNG，再缩到 1080 宽；同时输出 web JPG。"""
    if height is None:
        m = re.search(r'<svg[^>]*\bheight="(\d+)"', svg_path.read_text(encoding="utf-8"))
        height = int(m.group(1))
    tmp = Path("/tmp") / f"mobfig-{svg_path.stem}.svg"
    tmp.write_text(svg_path.read_text(encoding="utf-8"), encoding="utf-8")
    shot = Path("/tmp") / f"mobfig-{svg_path.stem}.png"
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                    f"--force-device-scale-factor={scale}", f"--window-size={W},{height}",
                    f"--screenshot={shot}", f"file://{tmp}"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    im = Image.open(shot).convert("RGB")
    if im.width != 1080:
        im = im.resize((1080, round(1080 * im.height / im.width)), Image.LANCZOS)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(png_path)
    jpg_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(jpg_path, quality=88)
    print(f"{png_path} {im.size}")
