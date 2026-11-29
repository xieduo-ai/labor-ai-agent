# -*- coding: utf-8 -*-
"""生成演示视频 6:05-6:10 的片尾静帧（1920x1080，白底信息卡）。"""
from PIL import Image, ImageDraw, ImageFont

OUT = "E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/演示视频-片尾静帧.png"
W, H = 1920, 1080

F_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
F_REG = "C:/Windows/Fonts/msyh.ttc"
F_MONO = "C:/Windows/Fonts/consola.ttf"

ORANGE = (228, 120, 40)
BLUE = (52, 89, 138)
DARK = (33, 33, 33)
GRAY = (120, 120, 120)
BG = (250, 249, 247)

f_badge = ImageFont.truetype(F_BOLD, 54)
f_title = ImageFont.truetype(F_BOLD, 60)
f_tag = ImageFont.truetype(F_REG, 34)
f_label = ImageFont.truetype(F_BOLD, 30)
f_url = ImageFont.truetype(F_MONO, 34)        # 等宽，链接更清晰
f_foot = ImageFont.truetype(F_REG, 26)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

# 顶部细双色条
d.rectangle([0, 0, W, 8], fill=ORANGE)
d.rectangle([0, 8, W, 14], fill=BLUE)

# 队名徽标：橙底圆角方块 + 白字「明契」
bx, by, bs = 870, 70, 180
d.rounded_rectangle([bx, by, bx + bs, by + bs], radius=36, fill=ORANGE)
d.text((bx + bs // 2, by + bs // 2), "明契", font=f_badge, fill="white", anchor="mm")

# 标题与标语
d.text((W // 2, 320), "用工合规 AI Agent", font=f_title, fill=DARK, anchor="mm")
d.text((W // 2, 388), "让每一份劳动合同都经得起仲裁庭的检验",
       font=f_tag, fill=GRAY, anchor="mm")

# 分隔线
d.line([(W // 2 - 360, 446), (W // 2 + 360, 446)], fill=(210, 206, 200), width=2)

# 三行信息：label（橙/蓝小标）在上，URL（等宽）在下，逐行居中
rows = [
    ("在线体验", "https://minqi.up.railway.app", ORANGE),
    ("备用站", "https://minqi-labor-compliance.app.workbuddy.host/?sharecode=N3OFTP4UOR", BLUE),
    ("GitHub", "xieduo-ai/labor-ai-agent", DARK),
]
y = 520
gap = 158
for label, url, col in rows:
    d.text((W // 2, y), label, font=f_label, fill=col, anchor="mm")
    d.text((W // 2, y + 46), url, font=f_url, fill=DARK, anchor="mm")
    y += gap

# 页脚
d.text((W // 2, H - 56),
       "第九届传智杯 · AI WEB 网页开发挑战赛　｜　明契团队",
       font=f_foot, fill=GRAY, anchor="mm")

img.save(OUT, "PNG", optimize=True)
import os
print("已生成:", OUT)
print("尺寸:", img.size, " 文件大小:", os.path.getsize(OUT) // 1024, "KB")
