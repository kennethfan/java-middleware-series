"""生成 R3（dict 与 rehash）公众号封面。
构图：左侧标题，右侧「双表迁移三阶段」对照卡片。
"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-middleware-series/rocketmq/03-生产者发送与路由-figs")
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1880, 800
BG, TEXT, SUB, MUTED = (15, 17, 21), (240, 243, 246), (152, 160, 170), (120, 128, 138)
ACCENT, RED, AMBER, BLUE, PURPLE = (232, 124, 68), (200, 70, 70), (200, 140, 50), (120, 190, 235), (150, 120, 200)
TEAL = (232, 124, 68)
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
d.text((132, 156), "ROCKETMQ SOURCE DEEP DIVE   ·   3/9", font=F(22), fill=ACCENT)

d.text((132, 210), "生产者", font=F(56), fill=TEXT)
d.text((132, 296), "发送与路由", font=F(46), fill=ACCENT)

d.text((132, 410), "SYNC · ASYNC · ONEWAY", font=F(24), fill=SUB)
d.text((132, 460), "路由 30s 刷新 · 重试 2 次 · 故障规避", font=F(20), fill=MUTED)
d.text((132, 646), "rocketmq 5.2.0   ·   DefaultMQProducerImpl", font=M(20), fill=MUTED)
d.text((132 + d.textlength("rocketmq 5.2.0   ·   DefaultMQProducerImpl", font=M(20)), 646), "", font=F(20), fill=MUTED)

# 右侧四张形态卡
rows = [
    ("① 三种方式", "SYNC/ASYNC/ONEWAY", "invokeSync / Async / Oneway", BLUE),
    ("② 主流程", "sendDefaultImpl", "找路由 → 选队列 → sendKernelImpl", TEAL),
    ("③ 路由", "30s", "topicPublishInfoTable ↔ NameServer", AMBER),
    ("④ 重试", "1+2 次", "lastBrokerName 避开失败 broker", PURPLE),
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
out = OUT / f"rq3-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"rq3-cover-{ts}-1080.png")
print(out)
print(OUT / f"rq3-cover-{ts}-1080.png")
