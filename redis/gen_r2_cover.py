"""生成 R2（SDS 与编码转换）公众号封面。
构图：左侧标题，右侧「同一个字符串的四种存储形态」对照卡片。
"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-middleware-series/redis/02-SDS与编码转换-figs")
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1880, 800
BG, TEXT, SUB, MUTED = (15, 17, 21), (240, 243, 246), (152, 160, 170), (120, 128, 138)
ACCENT, RED, AMBER, BLUE, PURPLE = (15, 110, 102), (200, 70, 70), (200, 140, 50), (90, 140, 210), (150, 120, 200)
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
d.text((132, 156), "REDIS SOURCE DEEP DIVE   ·   ②/12", font=F(22), fill=ACCENT)

d.text((132, 210), "一个字符串", font=F(64), fill=TEXT)
d.text((132, 296), "四种活法", font=F(64), fill=ACCENT)

d.text((132, 410), "SDS、robj 与编码转换", font=F(30), fill=SUB)
d.text((132, 460), "44 字节的魔数，藏在 jemalloc 的 size class 里", font=F(21), fill=MUTED)
d.text((132, 646), "redis 7.2.0   ·   INT / EMBSTR / RAW / ", font=M(20), fill=MUTED)
d.text((132 + d.textlength("redis 7.2.0   ·   INT / EMBSTR / RAW / ", font=M(20)), 646), "共享整数", font=F(20), fill=MUTED)

# 右侧四张形态卡
rows = [
    ("INT", "12345", "ptr 里直接存值，0 字节 SDS", RED),
    ("共享整数", "0 ~ 9999", "预建一万个对象，引用复用", AMBER),
    ("EMBSTR", "≤ 44 字节", "robj 与 SDS 一次 malloc", BLUE),
    ("RAW", "> 44 字节", "分开两次 malloc", PURPLE),
]
y = 108
for name, tag, desc, color in rows:
    d.rounded_rectangle([860, y, 1740, y + 128], radius=14, fill=CARD, outline=CARD_BD, width=2)
    d.rectangle([862, y + 18, 867, y + 110], fill=color)
    d.text((900, y + 16), name, font=(F(28) if any('\u4e00' <= ch <= '\u9fff' for ch in name) else M(30)), fill=color)
    d.text((900, y + 60), tag, font=(F(20) if any('\u4e00' <= ch <= '\u9fff' for ch in tag) else M(20)), fill=SUB)
    d.text((1180, y + 60), desc, font=F(19), fill=TEXT)
    y += 148

ts = int(time.time())
out = OUT / f"r2-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"r2-cover-{ts}-1080.png")
print(out)
print(OUT / f"r2-cover-{ts}-1080.png")
