"""把 Redis 子系列任意篇目的代码块渲染成深色高亮 HTML（供截图）。

用法：python3 gen_redis_code.py 02-SDS与编码转换
产出：<篇目>-figs/_code_preview.html
之后用 ../../jet-hub-shots.js 截图
"""
import re
import sys
from pathlib import Path

from pygments import highlight
from pygments.lexers import BashLexer, CLexer, TextLexer
from pygments.formatters import HtmlFormatter

BASE = Path("/Users/kenneth/agent/article/java-middleware-series/redis")
stem = sys.argv[1] if len(sys.argv) > 1 else "01-单线程模型"

MD = BASE / f"{stem}.md"
OUT = BASE / f"{stem}-figs" / "_code_preview.html"

md = MD.read_text(encoding="utf-8")
blocks = re.findall(r"```(\w*)\n(.*?)```", md, re.S)
print(f"抽到代码块：{len(blocks)} 个")

LEXERS = {"c": CLexer(), "c++": CLexer(), "bash": BashLexer(), "sh": BashLexer(), "conf": TextLexer()}
fmt = HtmlFormatter(style="monokai", nowrap=False)
css = fmt.get_style_defs(".highlight")

parts = []
for i, (lang, code) in enumerate(blocks, 1):
    lexer = LEXERS.get(lang.lower(), TextLexer()) if lang else TextLexer()
    body = highlight(code.rstrip("\n"), lexer, fmt)
    parts.append(
        f'<section style="width:fit-content;max-width:1140px;background:#272822;'
        f'border:1px solid #3d4037;border-radius:10px;padding:16px 20px;'
        f'margin:0 0 22px;overflow:hidden;">{body}</section>'
    )

doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><style>
body{{margin:0;padding:24px;background:#0f1115;}}
.highlight{{background:transparent;}}
section pre{{margin:0;font-family:'SF Mono',Menlo,Consolas,'PingFang SC',monospace;
font-size:15px;line-height:1.7;white-space:pre;}}
{css}
</style></head><body>
{"".join(parts)}
</body></html>"""

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(doc, encoding="utf-8")
print(f"→ {OUT}")
