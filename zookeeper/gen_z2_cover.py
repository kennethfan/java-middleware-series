"""生成 R3（dict 与 rehash）公众号封面。
构图：左侧标题，右侧「双表迁移三阶段」对照卡片。
"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-middleware-series/zookeeper/02-ZNode与节点类型-figs")
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1880, 800
BG, TEXT, SUB, MUTED = (15, 17, 21), (240, 243, 246), (152, 160, 170), (120, 128, 138)
ACCENT, RED, AMBER, BLUE, PURPLE = (63, 185, 110), (200, 70, 70), (200, 140, 50), (120, 190, 235), (150, 120, 200)
TEAL = (63, 185, 110)
CARD, CARD_BD, GRID = (26, 31, 40), (46, 53, 65), (22, 25, 31)

F_CAND = ["/System/Library/Fonts/STHeiti Medium.ttc",
          "/System/Library/Fonts/Hiragino Sans GB.ttc",
          "/System/Library/Fonts/PingFang.ttc"]
M_CAND = ["/System/Library/Fonts/Menlo.ttc",
          "/System/Library/Fonts/SFMono-Regular.otf"]


def F(s):
    for p in F_CAND:
        try:
            return ImageFont.truetype(p, s)
        except Exception:
            continue
    return ImageFont.load_default()


def M(s):
    for p in M_CAND:
        try:
            return ImageFont.truetype(p, s)
        except Exception:
            continue
    return ImageFont.load_default()


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

for x in range(0, W, 48):
    d.line([(x, 0), (x, H)], fill=GRID)
for y in range(0, H, 48):
    d.line([(0, y), (W, y)], fill=GRID)

d.rectangle([74, 150, 79, 660], fill=ACCENT)
d.text((132, 156), "ZOOKEEPER SOURCE DEEP DIVE   ·   2/7", font=F(22), fill=ACCENT)

d.text((132, 210), "ZNode 与", font=F(44), fill=TEXT)
d.text((132, 296), "节点类型", font=F(40), fill=ACCENT)

d.text((132, 410), "路径 → DataNode → 注册写链", font=F(20), fill=SUB)
d.text((132, 460), "临时绑定会话 · 顺序后缀 = 父 cversion", font=F(18), fill=MUTED)
d.text((132, 646), "zookeeper 3.9.7   ·   DataTree · DataNode", font=M(20), fill=MUTED)
d.text((132 + d.textlength("zookeeper 3.9.7   ·   DataTree · DataNode", font=M(20)), 646), "", font=F(20), fill=MUTED)

# 右侧四张形态卡
rows = [
    ("① DataTree", "路径 → DataNode", "data / acl / stat / children", BLUE),
    ("② CreateMode", "7 种节点类型", "临时 / 顺序 / 容器 / TTL", TEAL),
    ("③ 注册链", "Prep → quorum", "顺序 %010d · CreateTxn", AMBER),
    ("④ Stat", "8 字段持久化", "cversion×2 - numChildren", PURPLE),
]
y = 108
for name, tag, desc, color in rows:
    d.rounded_rectangle([860, y, 1740, y + 128], radius=14, fill=CARD, outline=CARD_BD, width=2)
    d.rectangle([862, y + 18, 867, y + 110], fill=color)
    def _has_wide(t):
        # 中文、CJK 符号（含 ①②③④）、全角标点都交给中文字体
        return any(ord(c) > 0x2000 for c in t)
    d.text((900, y + 16), name, font=(F(28) if _has_wide(name) else M(30)), fill=color)
    d.text((900, y + 60), tag, font=(F(20) if any('\u4e00' <= ch <= '\u9fff' for ch in tag) else M(20)), fill=SUB)
    d.text((1180, y + 60), desc, font=F(19), fill=TEXT)
    y += 148

ts = int(time.time())
out = OUT / f"z2-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"z2-cover-{ts}-1080.png")
print(out)
print(OUT / f"z2-cover-{ts}-1080.png")
