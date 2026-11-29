# -*- coding: utf-8 -*-
"""生成演示视频 0:00-0:20 的片头静帧（1920x1080，左右分屏构图）。
素材全部复用项目自有图片，不引入 AI 生成图。
"""
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from pathlib import Path

OUT = Path("E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/演示视频-片头静帧.png")
ROOT = Path("E:/projects/labor-ai-agent")
EXT = Path("E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯")

W, H = 1920, 1080
HALF = W // 2

F_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
F_REG = "C:/Windows/Fonts/msyh.ttc"
font_title = ImageFont.truetype(F_BOLD, 76)
font_role = ImageFont.truetype(F_BOLD, 56)
font_sub = ImageFont.truetype(F_REG, 30)
font_card = ImageFont.truetype(F_REG, 22)
font_foot = ImageFont.truetype(F_REG, 26)


def cover_crop(im, w, h, cx=0.5, cy=0.5):
    iw, ih = im.size
    s = max(w / iw, h / ih)
    nw, nh = int(iw * s), int(ih * s)
    im = im.resize((nw, nh), Image.LANCZOS)
    x = int((nw - w) * cx)
    y = int((nh - h) * cy)
    return im.crop((x, y, x + w, y + h))


def gradient_overlay(size, top=115, mid=35, bottom=145):
    """上下深、中间浅的黑色渐变，保证白字可读又不压暗主体。"""
    w, h = size
    g = Image.new("L", (1, h))
    px = g.load()
    for y in range(h):
        t = y / max(1, h - 1)
        if t < 0.45:
            a = top + (mid - top) * (t / 0.45)
        else:
            a = mid + (bottom - mid) * ((t - 0.45) / 0.55)
        px[0, y] = int(a)
    g = g.resize((w, h))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer.putalpha(g)
    return layer


def shadow_text(d, xy, text, font, fill=(255, 255, 255),
                shadow=(0, 0, 0), offset=3, anchor=None):
    x, y = xy
    d.text((x + offset, y + offset), text, font=font, fill=shadow, anchor=anchor)
    d.text((x, y), text, font=font, fill=fill, anchor=anchor)


def contract_card(box_w=300, box_h=188):
    """从自有测试合同图裁一块文字局部，做白边小卡。"""
    src = Image.open(EXT / "测试合同图.jpg").convert("RGB")
    crop = src.crop((30, 25, 880, 300))
    card = cover_crop(crop, box_w - 12, box_h - 12, cx=0.5, cy=0.42)
    base = Image.new("RGB", (box_w, box_h), "white")
    base.paste(card, (6, 6))
    return base


# ---------- 底图 ----------
worker = Image.open(ROOT / "frontend/public/hero-worker.webp").convert("RGB")
enterprise = Image.open(ROOT / "frontend/public/hero-enterprise.webp").convert("RGB")
left = cover_crop(worker, HALF, H, cx=0.62, cy=0.52)
right = cover_crop(enterprise, HALF, H, cx=0.72, cy=0.55)

canvas = Image.new("RGB", (W, H), "black")
canvas.paste(left, (0, 0))
canvas.paste(right, (HALF, 0))
canvas = canvas.convert("RGBA")
canvas.alpha_composite(gradient_overlay((HALF, H)), (0, 0))
canvas.alpha_composite(gradient_overlay((HALF, H)), (HALF, 0))
canvas = canvas.convert("RGB")
d = ImageDraw.Draw(canvas)

# 中缝细线
d.line([(HALF, 0), (HALF, H)], fill=(255, 255, 255), width=2)

# ---------- 角色标签 ----------
shadow_text(d, (72, 92), "小陈 · 劳动者", font_role)
shadow_text(d, (72, 172), "入职两年被辞退", font_sub)
shadow_text(d, (72, 212), "手里只有一份合同", font_sub)

shadow_text(d, (HALF + 72, 92), "李 HR · 企业", font_role)
shadow_text(d, (HALF + 72, 172), "30 人公司 · 没有法务", font_sub)
shadow_text(d, (HALF + 72, 212), "合同模板用了三年", font_sub)

# ---------- 中央标题条（含一行全片路线图） ----------
bar = Image.new("RGBA", (W, 212), (0, 0, 0, 155))
canvas.paste(bar, (0, 424), bar)
d = ImageDraw.Draw(canvas)
shadow_text(d, (W // 2, 500), "同一份合同，两个人都怕看错",
            font_title, anchor="mm", offset=4)
shadow_text(d, (W // 2, 588),
            "一份合同 · 两个角色 · 一条时间线　｜　审查 → 拍照 → 语音 → 问答 → Agent → 计算",
            font_sub, anchor="mm", offset=2)

# ---------- 页脚（加深色底条保证可读） ----------
foot_bar = Image.new("RGBA", (W, 74), (0, 0, 0, 130))
canvas.paste(foot_bar, (0, H - 74), foot_bar)
d = ImageDraw.Draw(canvas)
shadow_text(d, (W // 2, H - 37),
            "明契 · 用工合规 AI Agent　｜　第九届传智杯 · AI WEB 网页开发挑战赛",
            font_foot, anchor="mm", offset=2)

OUT.parent.mkdir(parents=True, exist_ok=True)
canvas.save(OUT, "PNG", optimize=True)
print("已生成:", OUT)
print("尺寸:", canvas.size, " 文件大小:", OUT.stat().st_size // 1024, "KB")
