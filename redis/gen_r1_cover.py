"""生成 R1（Redis 单线程模型）公众号封面。
构图：左侧标题，右侧「单线程 vs 多线程 I/O」对照卡片。
"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-middleware-series/redis/01-单线程模型-figs")
W, H = 1880, 800
BG, TEXT, SUB, MUTED = (15, 17, 21), (240, 243, 246), (152, 160, 170), (120, 128, 138)
ACCENT, RED = (15, 110, 102), (163, 43, 43)
CARD, CARD_BD, GRID = (26, 31, 40), (46, 53, 65), (22, 25, 31)

F_CAND = ["/System/Library/Fonts/STHeiti Medium.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc", "/System/Library/Fonts/PingFang.ttc"]
M_CAND = ["/System/Library/Fonts/Menlo.ttc", "/System/Library/Fonts/SFMono-Regular.otf"]


def F(s):
    for p in F_CAND:
        try: return ImageFont.truetype(p, s)
        except Exception: pass
    return ImageFont.load_default()


def M(s):
    for p in M_CAND:
        try: return ImageFont.truetype(p, s)
        except Exception: pass
    return ImageFont.load_default()


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
for x in range(0, W, 48): d.line([(x,0),(x,H)], fill=GRID)
for y in range(0, H, 48): d.line([(0,y),(W,y)], fill=GRID)

d.rectangle([74,158,79,648], fill=ACCENT)
d.text((132,164), "REDIS SOURCE DEEP DIVE   01/12", font=F(23), fill=ACCENT)
d.text((132,218), "Redis 的单线程", font=F(64), fill=TEXT)
d.text((132,300), "到底「单」在哪", font=F(64), fill=TEXT)
d.text((132,414), "从 epoll 到事件循环的完整代码路径", font=F(28), fill=SUB)
d.text((132,462), "一个 while 循环，撑起 10 万级 QPS", font=F(21), fill=MUTED)
d.text((132,646), "Redis 7.2   ·   ae.c / networking.c   ·   ", font=M(20), fill=MUTED)
d.text((132+d.textlength("Redis 7.2   ·   ae.c / networking.c   ·   ", font=M(20)),646),
       "源码深挖", font=F(20), fill=MUTED)


def mixed(x, y, parts, size=22):
    cur=x
    for text,code in parts:
        f=M(size) if code else F(size)
        d.text((cur,y),text,font=f,fill=TEXT)
        cur+=d.textlength(text,font=f)


def card(y,color,label,rows):
    d.rounded_rectangle([940,y,1760,y+178],radius=16,fill=CARD,outline=CARD_BD,width=2)
    d.rectangle([942,y+24,947,y+154],fill=color)
    d.text((976,y+22),label,font=F(21),fill=color)
    for i,parts in enumerate(rows): mixed(976,y+62+i*34,parts)


card(120,RED,"命令执行 · 单线程",[
    [("一个线程串行执行所有命令",False)],
    [("无锁  ·  原子操作免费",False)],
    [("慢命令会阻塞所有人",False)],
])
d.text((1300,322),"↓  Redis 6.0 的折中  ↓",font=F(23),fill=ACCENT)
card(430,ACCENT,"网络 I/O · 多线程",[
    [("io-threads N",True),("  并行读写 socket",False)],
    [("命令执行仍然是单线程",False)],
    [("兼顾吞吐与无锁",False)],
])

ts=int(time.time())
out=OUT/f"r1-cover-{ts}.png"
img.save(out)
img.resize((1080,round(1080*H/W)),Image.LANCZOS).save(OUT/f"r1-cover-{ts}-1080.png")
print(out); print(OUT/f"r1-cover-{ts}-1080.png")
