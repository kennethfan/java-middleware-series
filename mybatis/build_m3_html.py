#!/usr/bin/env python3
"""把 bilingual-view 文章 Markdown 转成公众号可粘贴的 HTML。

设计约束（对齐工作区已有产物）：
  1. 全内联样式，700px 容器，整块复制粘贴到公众号编辑器
  2. 配图用相对路径引用，不内嵌 base64（HTML 体积小）
  3. 源 Markdown 只读，输出为新文件
"""
from __future__ import annotations

import base64
import html as html_lib
import re
from pathlib import Path

BASE = Path("/Users/kenneth/agent/article/java-middleware-series/mybatis")
SRC = BASE / "03-StatementHandler与参数结果映射.md"
OUT = BASE / "03-StatementHandler与参数结果映射.html"
FIG_DIR = BASE / "03-StatementHandler与参数结果映射-figs"

# ── 样式常量 ──────────────────────────────────────────────
INK = "#24292f"
SUB = "#57606a"
FAINT = "#8b949e"
ACCENT = "#b91c1c"      # MyBatis 红色主线
BORDER = "#e5e7eb"
CODE_BG = "#f6f8fa"
CODE_INK = "#cf222e"
QUOTE_BG = "#fef2f2"
QUOTE_BD = "#b91c1c"
TABLE_HD = "#fef2f2"

MONO = "'SF Mono',Menlo,Consolas,monospace"
SANS = ("-apple-system,BlinkMacSystemFont,'PingFang SC',"
        "'Helvetica Neue','Microsoft YaHei',sans-serif")


def code(s: str) -> str:
    return (f'<code style="font-family:{MONO};font-size:13px;background:{CODE_BG};'
            f'color:{CODE_INK};padding:1px 5px;border-radius:4px;overflow-wrap:anywhere;word-break:break-word;">{html_lib.escape(s, quote=False)}</code>')


def file_ref(path: Path) -> str:
    """返回相对 HTML 文件的图片路径（文件引用，不用 base64）。"""
    rel = path.relative_to(BASE).as_posix()
    print(f"  · {rel:<46} {path.stat().st_size/1024:7.1f} KB")
    return rel


# ── 行内元素：**粗体** 与 `代码` ──────────────────────────
def inline(text: str) -> str:
    # 先保护行内代码，避免其内部的 ** 被当成粗体
    stash: list[str] = []

    def keep(m: re.Match) -> str:
        stash.append(code(m.group(1)))
        return f"\x00{len(stash)-1}\x00"

    text = re.sub(r"`([^`]+)`", keep, text)

    # 链接 [文字](url)：先转成占位符，避免后续裸 URL 规则二次包裹
    def keep_link(m: re.Match) -> str:
        stash.append(
            f'<a href="{html_lib.escape(m.group(2), quote=True)}" style="color:{ACCENT};text-decoration:none;'
            f'border-bottom:1px solid #fecaca;">{html_lib.escape(m.group(1), quote=False)}</a>')
        return f"\x00{len(stash)-1}\x00"

    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", keep_link, text)

    # 裸 URL 转链接（此时链接语法已被占位符换走，不会二次包裹）
    def keep_url(m: re.Match) -> str:
        stash.append(
            f'<a href="{html_lib.escape(m.group(1), quote=True)}" style="color:{ACCENT};text-decoration:none;'
            f'border-bottom:1px solid #fecaca;">{html_lib.escape(m.group(1), quote=False)}</a>')
        return f"\x00{len(stash)-1}\x00"

    text = re.sub(r"https?://[^\s<>()（）\[\]]+", keep_url, text)

    # 转义剩余文本中的 HTML 字符（代码/链接已用占位符保护）
    text = html_lib.escape(text, quote=False)

    # 粗体
    text = re.sub(r"\*\*(.+?)\*\*",
                  rf'<strong style="color:{INK};font-weight:600;">\1</strong>', text)
    # 斜体（单星号，避开已处理的粗体）
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)",
                  rf'<em style="font-style:italic;">\1</em>', text)
    # 还原代码
    for i, html in enumerate(stash):
        text = text.replace(f"\x00{i}\x00", html)
    return text


def para(text: str) -> str:
    return f'<p style="margin:14px 0;color:{INK};">{inline(text)}</p>'


def table(rows: list[list[str]], header: bool) -> str:
    """rows[0] 为表头。首列窄、其余自适应。"""
    out = [f'<table style="width:100%;border-collapse:collapse;table-layout:fixed;font-size:13px;margin:18px 0;">']
    for i, row in enumerate(rows):
        bg = f'background:{TABLE_HD};' if (header and i == 0) else (
            f'background:#fafbfc;' if i % 2 == 0 else '')
        out.append(f'<tr style="{bg}">')
        for j, cell in enumerate(row):
            weight = "font-weight:600;color:" + INK + ";" if (header and i == 0) else f"color:{SUB};"
            out.append(
                f'<td style="padding:8px 9px;border:1px solid {BORDER};{weight}'
                f'line-height:1.6;">{inline(cell)}</td>')
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def codeblock(lines: list[str], lang: str = "") -> str:
    body = "\n".join(lines)
    body = (body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    # 轻量高亮：注释灰、字符串绿
    body = re.sub(r"(//[^\n]*)", r'<span style="color:#6a737d;">\1</span>', body)
    body = re.sub(r"(&#39;[^&\n]*?&#39;|'[^'\n]*')",
                  r'<span style="color:#0a7d3e;">\1</span>', body)
    return (f'<section style="background:{CODE_BG};border:1px solid {BORDER};'
            f'border-radius:8px;margin:18px 0;padding:14px 16px;overflow-x:auto;">'
            f'<pre style="margin:0;font-family:{MONO};font-size:12.5px;'
            f'line-height:1.65;color:{INK};white-space:pre;">{body}</pre></section>')


def quote(lines: list[str]) -> str:
    inner = "".join(
        f'<p style="margin:0 0 10px;color:{SUB};font-size:14px;line-height:1.7;">{inline(l)}</p>'
        if l.strip() else '<p style="margin:0 0 10px;height:4px;"></p>'
        for l in lines)
    return (f'<section style="border-left:3px solid {QUOTE_BD};background:{QUOTE_BG};'
            f'padding:14px 18px;border-radius:0 8px 8px 0;margin:0 0 24px;">'
            f'{inner}</section>')


def figure(path: Path, alt: str) -> str:
    # 配图优先用压缩后的 web/*.jpg，代码截图用原始 code-*.png
    jpg = FIG_DIR / "web" / (path.stem + ".jpg")
    src = jpg if jpg.exists() else path
    ref = file_ref(src)
    return (f'<figure style="margin:22px 0;text-align:center;">'
            f'<img src="{ref}" alt="{alt}" style="width:100%;display:block;'
            f'border-radius:8px;border:1px solid {BORDER};">'
            f'</figure>')


def h2(text: str) -> str:
    return (f'<h2 style="font-size:19px;font-weight:700;margin:38px 0 14px;'
            f'padding-left:12px;border-left:3px solid {ACCENT};line-height:1.4;'
            f'color:{INK};">{inline(text)}</h2>')


def h3(text: str) -> str:
    return (f'<h3 style="font-size:16px;font-weight:700;margin:26px 0 10px;'
            f'color:{INK};line-height:1.5;">{inline(text)}</h3>')


# ── 解析 Markdown ─────────────────────────────────────────
def convert(md: str) -> str:
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    title = ""
    subtitle = ""

    while i < len(lines):
        ln = lines[i]

        # 代码块
        if ln.startswith("```"):
            lang = ln[3:].strip()
            buf, i = [], i + 1
            while i < len(lines) and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append(codeblock(buf, lang))
            continue

        # 图片
        m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", ln.strip())
        if m:
            alt, rel = m.group(1), m.group(2)
            p = BASE / rel
            if p.exists():
                out.append(figure(p, alt))
            else:
                raise FileNotFoundError(f"缺图：{p}")
            i += 1
            continue

        # 一级标题
        if ln.startswith("# ") and not title:
            title = ln[2:].strip()
            i += 1
            continue

        # 二级标题
        if ln.startswith("## "):
            out.append(h2(ln[3:].strip()))
            i += 1
            continue

        # 三级标题
        if ln.startswith("### "):
            out.append(h3(ln[4:].strip()))
            i += 1
            continue

        # 引用块
        if ln.startswith(">"):
            buf = []
            while i < len(lines) and (lines[i].startswith(">") or
                                      (lines[i].strip() == "" and i + 1 < len(lines)
                                       and lines[i + 1].startswith(">"))):
                buf.append(re.sub(r"^>\s?", "", lines[i]))
                i += 1
            out.append(quote(buf))
            continue

        # 表格
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1]):
            rows = []
            header = [c.strip() for c in ln.strip().strip("|").split("|")]
            rows.append(header)
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append(table(rows, True))
            continue

        # 分隔线
        if ln.strip() == "---":
            out.append(f'<hr style="border:0;border-top:1px solid {BORDER};margin:32px 0;">')
            i += 1
            continue

        # 无序列表
        if re.match(r"^[-*] ", ln):
            items = []
            while i < len(lines) and re.match(r"^[-*] ", lines[i]):
                items.append(re.sub(r"^[-*] ", "", lines[i]))
                i += 1
            lis = "".join(
                f'<li style="margin:6px 0;color:{INK};line-height:1.75;">{inline(t)}</li>'
                for t in items)
            out.append(f'<ul style="margin:14px 0;padding-left:22px;">{lis}</ul>')
            continue

        # 有序列表
        if re.match(r"^\d+\. ", ln):
            items = []
            while i < len(lines) and re.match(r"^\d+\. ", lines[i]):
                items.append(re.sub(r"^\d+\. ", "", lines[i]))
                i += 1
            lis = "".join(
                f'<li style="margin:6px 0;color:{INK};line-height:1.75;">{inline(t)}</li>'
                for t in items)
            out.append(f'<ol style="margin:14px 0;padding-left:24px;">{lis}</ol>')
            continue

        # 空行
        if not ln.strip():
            i += 1
            continue

        # 副标题：紧跟一级标题后的第一段粗体行
        if not subtitle and not out and ln.startswith("**") and ln.rstrip().endswith("**"):
            subtitle = ln.strip().strip("*")
            i += 1
            continue

        out.append(para(ln.strip()))
        i += 1

    # 组装
    body = "\n".join(out)
    return f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
</head>
<body style="margin:0;padding:0;background:#ffffff;font-family:{SANS};line-height:1.75;font-size:15px;color:{INK};">

<!-- 正文容器：粘贴到公众号编辑器时，从这个 section 开始整块复制 -->
<section style="max-width:700px;margin:0 auto;padding:24px 16px 48px;">

  <!-- ===== 头部 ===== -->
  <section style="border-bottom:1px solid {BORDER};padding-bottom:24px;margin-bottom:28px;">
    <span style="display:inline-block;font-size:12px;color:{ACCENT};border:1px solid #fecaca;border-radius:999px;padding:3px 12px;letter-spacing:0.5px;margin-bottom:14px;">MyBatis 源码深挖 ③/6 · 扩展篇</span>
    <h1 style="font-size:24px;line-height:1.45;font-weight:700;letter-spacing:0.3px;margin:0 0 10px;color:{INK};">{title}</h1>
    <p style="margin:0 0 16px;color:{ACCENT};font-size:15px;font-weight:600;line-height:1.6;">{inline(subtitle)}</p>
    <p style="margin:0;color:{FAINT};font-size:12px;">约 6033 字 · 阅读约 24 分钟 · 2026-12-24</p>
  </section>

{body}

</section>
</body>
</html>
'''


def main() -> None:
    md = SRC.read_text(encoding="utf-8")
    print(f"源文件：{SRC.name}  {len(md)/1024:.1f} KB")
    html = convert(md)
    OUT.write_text(html, encoding="utf-8")
    print(f"\n✓ 输出：{OUT}")
    print(f"  大小 {OUT.stat().st_size/1024:.1f} KB")


if __name__ == "__main__":
    main()
