# -*- coding: utf-8 -*-
"""把传智杯录屏拼成一条 1920x1080 / 30fps / H.264 / 无音轨的画面母版。

背景：QQ 录屏的 9 段产品画面是 1920x1144（非 16:9）、帧率 30~32fps 参差、且带静音 AAC 音轨；
片头/片尾 PNG 是 1920x1080。直接 concat 会花屏/跳帧，故统一规范化后再无损拼接。
等比缩放 + 极细黑边（pad），不裁任何画面，保住地址栏与关键数字。
"""
import subprocess
import os
import sys
from pathlib import Path


def find_ffmpeg():
    """剪映升级会换版本目录（9.7.1.13726 -> 11.8.0.14778），不能硬编码。
    优先取版本号最大的那个目录下的 ffmpeg.exe。"""
    root = Path("D:/剪映/JianyingPro")
    cands = sorted(root.glob("*/ffmpeg.exe"))
    if cands:
        def ver(p):
            parts = p.parent.name.split(".")
            return tuple(int(x) for x in parts if x.isdigit())
        return str(max(cands, key=ver))
    return "ffmpeg"  # 退回 PATH 里的系统 ffmpeg


FF = find_ffmpeg()
BASE = Path(r"E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯")
SRC = BASE / "录屏"
TMP = BASE / "录屏" / "_normalized"
OUT = BASE / "演示视频-画面母版（无配音）.mp4"

OPENER = BASE / "演示视频-片头静帧.png"
ENDER = BASE / "演示视频-片尾静帧.png"

# (标签, 来源, 类型, 静帧时长)
SEGMENTS = [
    ("片头", OPENER, "image", 26),
    ("S02_首页", SRC / "QQ20261113-140032.mp4", "video", None),
    ("S03_两年期审查", SRC / "QQ20261113-141803.mp4", "video", None),
    ("S04_三年期照片", SRC / "QQ20261113-142109.mp4", "video", None),
    ("S05_语音", SRC / "QQ20261113-142624.mp4", "video", None),
    ("S06_问答", SRC / "QQ20261113-143226.mp4", "video", None),
    ("S07_领域", SRC / "QQ20261113-143423.mp4", "video", None),
    ("S08_深度分析", SRC / "QQ20261113-143850.mp4", "video", None),
    ("S09_计算器", SRC / "QQ20261113-144758.mp4", "video", None),
    ("S10_GitHub", SRC / "QQ20261113-150850.mp4", "video", None),
    ("片尾", ENDER, "image", 12),
]

ENC = ["-c:v", "h264_amf", "-b:v", "4M", "-maxrate", "5M",
       "-bufsize", "8M", "-pix_fmt", "yuv420p", "-r", "30"]

VF_VIDEO = ("scale=1920:1080:force_original_aspect_ratio=decrease,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black,"
            "setsar=1,fps=30,format=yuv420p")
VF_IMAGE = "scale=1920:1080,setsar=1,fps=30,format=yuv420p"


def run(args, label):
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0 or not Path(args[-1]).exists() or Path(args[-1]).stat().st_size < 1000:
        print(f"  ✗ {label} 失败\n{r.stderr[-800:]}")
        sys.exit(1)
    return r


def main():
    TMP.mkdir(parents=True, exist_ok=True)
    parts = []

    for i, (tag, src, kind, secs) in enumerate(SEGMENTS):
        out = TMP / f"{i:02d}_{tag}.mp4"
        if isinstance(src, Path) and not src.exists():
            print(f"  ✗ 缺素材: {src}")
            sys.exit(1)
        if kind == "image":
            cmd = [FF, "-hide_banner", "-loglevel", "error", "-y",
                   "-loop", "1", "-framerate", "30", "-t", str(secs), "-i", str(src),
                   "-vf", VF_IMAGE, "-an"] + ENC + [str(out)]
        else:
            cmd = [FF, "-hide_banner", "-loglevel", "error", "-y",
                   "-i", str(src), "-vf", VF_VIDEO, "-an"] + ENC + [str(out)]
        run(cmd, tag)
        print(f"  ✓ {tag:16s} -> {out.stat().st_size // 1024:>6} KB")
        parts.append(out)

    # concat 列表（绝对路径 + -safe 0）
    lst = TMP / "concat.txt"
    lst.write_text("\n".join(f"file '{p.as_posix()}'" for p in parts) + "\n", encoding="utf-8")

    cmd = [FF, "-hide_banner", "-loglevel", "error", "-y",
           "-f", "concat", "-safe", "0", "-i", str(lst),
           "-c", "copy", "-an", "-movflags", "+faststart", str(OUT)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0:
        print("  ✗ concat 失败\n" + r.stderr[-1200:])
        sys.exit(1)

    print(f"\n成片: {OUT}")
    print(f"大小: {OUT.stat().st_size / 1024 / 1024:.1f} MB")


if __name__ == "__main__":
    main()
