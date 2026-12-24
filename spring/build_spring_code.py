"""Spring 子系列某篇的代码截图一键构建（幂等：每次全量重生成）。

用法：python3 build_spring_code.py 01-三层模型

流程：
  1. 读取 <篇目>.md，抽出 Markdown 代码块
  2. 清空本篇 figs 目录下旧的 code-*.png（保证编号与正文严格对应）
  3. Pygments 渲染 → 临时 HTML
  4. jet-hub-shots.js 截图 → code-1..N.png
  5. 校验张数与尺寸，异常直接报错退出

设计要点：只清本篇目录，不影响其他篇；先用临时目录承接，成功后再落盘，
避免中途失败留下半套图。
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

from pygments import highlight
from pygments.lexers import (BashLexer, CLexer, JavaLexer, PropertiesLexer, ScalaLexer,
                              SqlLexer, TextLexer, YamlLexer)
from pygments.formatters import HtmlFormatter

BASE = Path("/Users/kenneth/agent/article/java-middleware-series/spring")
SHOTS = BASE.parent.parent / "jet-hub-shots.js"   # article/jet-hub-shots.js

stem = sys.argv[1] if len(sys.argv) > 1 else ""
if not stem:
    sys.exit("用法：python3 build_spring_code.py <篇目名>，如 01-三层模型")

# 约定：<篇目>.src.md 保存含代码块的源稿，<篇目>.md 是代码块已转图片引用的成品。
# 重建截图必须从 src 读取，否则成品里已无代码块可抽。
md_path = BASE / f"{stem}.src.md"
if not md_path.exists():
    md_path = BASE / f"{stem}.md"   # 兼容尚无 src 的篇目
figs = BASE / f"{stem}-figs"
if not md_path.exists():
    sys.exit(f"找不到 {stem}.src.md 或 {stem}.md")

md = md_path.read_text(encoding="utf-8")
blocks = re.findall(r"```(\w*)\n(.*?)```", md, re.S)
if not blocks:
    sys.exit(f"{md_path.name} 里没有代码块，无法构建")
print(f"[1/5] 源稿 {md_path.name}，代码块 {len(blocks)} 个")

# ── 2. 渲染预览 HTML ─────────────────────────────────────
LEXERS = {"c": CLexer(), "bash": BashLexer(), "sh": BashLexer(),
          "yaml": YamlLexer(), "yml": YamlLexer(), "sql": SqlLexer(),
          "java": JavaLexer(), "scala": ScalaLexer(), "properties": PropertiesLexer()}
fmt = HtmlFormatter(style="monokai", nowrap=False)

parts = []
for lang, code in blocks:
    lexer = LEXERS.get(lang.lower(), TextLexer()) if lang else TextLexer()
    body = highlight(code.rstrip("\n"), lexer, fmt)
    parts.append(
        f'<section style="width:fit-content;max-width:1200px;background:#272822;'
        f'border:1px solid #3d4037;border-radius:10px;padding:16px 20px;'
        f'margin:0 0 22px;overflow:hidden;">{body}</section>'
    )

doc = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><style>
body{{margin:0;padding:24px;background:#0f1115;}}
.highlight{{background:transparent;}}
section pre{{margin:0;font-family:'SF Mono',Menlo,Consolas,'PingFang SC',monospace;
font-size:15px;line-height:1.7;white-space:pre;tab-size:4;}}
{fmt.get_style_defs('.highlight')}
</style></head><body>
{"".join(parts)}
</body></html>"""

# 用临时目录承接，避免 ASII 路径问题
tmp_dir = Path("/tmp/es-code-build")
if tmp_dir.exists():
    shutil.rmtree(tmp_dir)
tmp_dir.mkdir(parents=True)
preview = tmp_dir / "_code_preview.html"
preview.write_text(doc, encoding="utf-8")
print(f"[2/5] 预览 HTML → {preview}")

# ── 3. 截图（先清理本篇旧图）─────────────────────────────
figs.mkdir(parents=True, exist_ok=True)
old = list(figs.glob("code-*.png"))
for f in old:
    f.unlink()
print(f"[3/5] 已清理旧截图 {len(old)} 张")

res = subprocess.run(
    ["node", str(SHOTS), str(preview), str(figs)],
    capture_output=True, text=True,
)
if res.returncode != 0:
    sys.exit(f"截图失败：\n{res.stderr[-800:]}")
shot = re.search(r"ALL DONE, (\d+) 张截图", res.stdout)
print(f"[4/5] 截图完成：{shot.group(1) if shot else '?'} 张")

# ── 4. 校验 ──────────────────────────────────────────────
from PIL import Image

pngs = sorted(figs.glob("code-*.png"), key=lambda p: int(re.search(r"code-(\d+)", p.name).group(1)))
nums = [int(re.search(r"code-(\d+)", p.name).group(1)) for p in pngs]
ok = True
if len(pngs) != len(blocks):
    print(f"  ✗ 张数不符：期望 {len(blocks)}，实际 {len(pngs)}")
    ok = False
if nums != list(range(1, len(pngs) + 1)):
    print(f"  ✗ 编号不连续：{nums}")
    ok = False
for p in pngs:
    w, h = Image.open(p).size
    if w < 200 or h < 40:
        print(f"  ✗ 尺寸异常：{p.name} {w}x{h}")
        ok = False

print(f"[5/5] 校验{'通过' if ok else '失败'}：{len(pngs)} 张，编号 1..{len(pngs)}")
if not ok:
    sys.exit(1)
