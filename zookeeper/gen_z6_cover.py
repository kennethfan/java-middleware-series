"""生成 R3（dict 与 rehash）公众号封面。
构图：左侧标题，右侧「双表迁移三阶段」对照卡片。
"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-middleware-series/zookeeper/06-分布式锁与选主-figs")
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
d.text((132, 156), "ZOOKEEPER SOURCE DEEP DIVE   ·   6/7", font=F(22), fill=ACCENT)

d.text((132, 210), "分布式锁与选主", font=F(40), fill=TEXT)
d.text((132, 296), "临时顺序 + watch 前驱", font=F(28), fill=ACCENT)

d.text((132, 410), "最小序号持有；只 watch 前驱", font=F(20), fill=SUB)
d.text((132, 460), "EPHEMERAL_SEQUENTIAL · 会话过期自动释放", font=F(17), fill=MUTED)
d.text((132, 646), "zookeeper 3.9.7   ·   WriteLock · LeaderElection", font=M(20), fill=MUTED)
d.text((132 + d.textlength("zookeeper 3.9.7   ·   WriteLock · LeaderElection", font=M(20)), 646), "", font=F(20), fill=MUTED)

# 右侧四张形态卡
rows = [
    ("① 排队", "EPHEMERAL_SEQ", "最小序号持有", BLUE),
    ("② 等待", "exists(前驱)", "删前驱 → 重判", TEAL),
    ("③ 排序", "getChildren 无序", "客户端按序号排", AMBER),
    ("④ 防坑", "竞态 / 无 fencing", "token / Curator", PURPLE),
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
out = OUT / f"z6-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"z6-cover-{ts}-1080.png")
print(out)
print(OUT / f"z6-cover-{ts}-1080.png")
