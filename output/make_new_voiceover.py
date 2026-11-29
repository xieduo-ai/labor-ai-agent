# -*- coding: utf-8 -*-
"""按 7 个画面段落，用最终版文稿生成新配音，并无损替换成片音轨。

要点：
- 每段音频从该段起点开始，且必须在该段结束前念完（不串段）。
- 视频流用 -c:v copy，完全不重编码，画质与分辨率不变。
- 音色：zh-CN-YunxiNeural（客观比对中与原音轨基频/谱包络最接近）。
"""
import asyncio, subprocess, tempfile, os, wave, re, sys
from pathlib import Path
import numpy as np
import edge_tts
from docx import Document

FF = r"D:/剪映/JianyingPro/11.8.0.14778/ffmpeg.exe"
VIDEO = Path(r"E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/演示视频.mp4")
DOCX = Path(r"D:/安装包/介绍文档-最终版.docx")
OUT = Path(r"E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/演示视频-新配音.mp4")
TOTAL = 363.61
SR = 48000
VOICE = "zh-CN-YunxiNeural"

# (篇章, 段起点, 段终点, 文稿段索引区间)
SEG = [
    ("引入篇",       0.0,  40.0, 2, 5),
    ("首页介绍篇",  41.0,  75.0, 7, 9),
    ("HR介绍篇",    76.0, 165.0, 11, 13),
    ("劳动者助手篇", 166.0, 307.0, 15, 18),
    ("赔偿计算器篇", 308.0, 348.0, 20, 22),
    ("GitHub仓库篇", 349.0, 357.0, 24, 24),
    ("结尾篇",      358.0, 363.61, 26, 26),
]

T = Path(tempfile.mkdtemp(prefix="vo_"))


def char_count(t):
    return len(re.sub(r"[\s，。、；：！？「」“”‘’（）()—\-/]", "", t))


def decode_pcm(mp3, atempo=1.0):
    """mp3 -> 48kHz mono s16le"""
    cmd = [FF, "-hide_banner", "-loglevel", "error", "-y", "-i", str(mp3)]
    if abs(atempo - 1.0) > 0.01:
        cmd += ["-filter:a", f"atempo={atempo:.4f}"]
    cmd += ["-f", "s16le", "-acodec", "pcm_s16le", "-ar", str(SR), "-ac", "1", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0


async def synth(text, rate, dest):
    for attempt in range(3):
        try:
            await edge_tts.Communicate(text, VOICE, rate=rate).save(str(dest))
            if dest.exists() and dest.stat().st_size > 1000:
                return True
        except Exception as e:
            print(f"    重试 {attempt+1}: {str(e)[:80]}")
            await asyncio.sleep(2)
    return False


def main():
    d = Document(DOCX)
    paras = [p.text.strip() for p in d.paragraphs]

    # 整条音轨缓冲（48kHz stereo）
    nframes = int(TOTAL * SR) + SR
    track = np.zeros(nframes, dtype=np.float64)
    report = []

    for idx, (title, st, en, a, b) in enumerate(SEG):
        texts = [paras[i] for i in range(a, b + 1) if paras[i]]
        text = "".join(texts)
        chars = char_count(text)
        avail = en - st
        target = avail * 0.90                     # 留 10% 尾部空白
        base_dur = chars / 4.50                   # YunxiNeural 默认约 4.5 字/秒
        rate_pct = int(round((base_dur / target - 1) * 100))
        rate_pct = max(-35, min(45, rate_pct))
        rate = f"{rate_pct:+d}%"

        mp3 = T / f"seg{idx:02d}.mp3"
        ok = asyncio.run(synth(text, rate, mp3))
        if not ok:
            print(f"  ✗ {title} 合成失败")
            sys.exit(1)

        pcm = decode_pcm(mp3)
        dur = len(pcm) / SR
        # 时长超出目标时，用 atempo 保持音调压缩到目标内
        if dur > target:
            f = dur / target
            pcm = decode_pcm(mp3, atempo=f)
            dur = len(pcm) / SR
        elif dur < avail * 0.55:
            # 太短则稍放慢，填充得更自然（仍不越过段落）
            f = max(0.75, dur / (avail * 0.78))
            pcm = decode_pcm(mp3, atempo=1.0 / f)
            dur = len(pcm) / SR

        start_i = int(st * SR)
        end_i = min(start_i + len(pcm), nframes)
        track[start_i:end_i] += pcm[:end_i - start_i]
        report.append((title, st, en, chars, dur, rate, start_i / SR))
        print(f"  ✓ {title:14s} 起点{st:6.1f}s  段长{avail:6.1f}s  "
              f"{chars:3d}字  音频{dur:6.1f}s  rate={rate}")

    # 淡入淡出 + 限幅
    fade = int(0.03 * SR)
    track[:fade] *= np.linspace(0, 1, fade)
    track[-fade:] *= np.linspace(1, 0, fade)
    peak = np.max(np.abs(track))
    if peak > 0.95:
        track *= 0.95 / peak

    # 写 stereo WAV
    stereo = np.empty(len(track) * 2, dtype="<i2")
    s16 = np.clip(track * 32767, -32768, 32767).astype("<i2")
    stereo[0::2] = s16
    stereo[1::2] = s16
    wav_path = T / "new_voice.wav"
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(stereo.tobytes())
    print(f"\n新音轨: {wav_path}  ({wav_path.stat().st_size/1024/1024:.1f} MB)")

    # 无损替换：视频流直接 copy
    cmd = [FF, "-hide_banner", "-loglevel", "error", "-y",
           "-i", str(VIDEO), "-i", str(wav_path),
           "-map", "0:v:0", "-map", "1:a:0",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
           "-t", str(TOTAL), "-movflags", "+faststart", str(OUT)]
    subprocess.run(cmd, check=True)
    print(f"成片: {OUT}  ({OUT.stat().st_size/1024/1024:.1f} MB)")

    print("\n=== 段落对齐核对 ===")
    for title, st, en, chars, dur, rate, real_st in report:
        ok = "OK" if real_st + dur <= en else "⚠ 溢出"
        print(f"  {title:14s} {st:6.1f}-{st+dur:6.1f}s / 段界{en:6.1f}s  {ok}")
    return T


if __name__ == "__main__":
    tmp = main()
    print("\n临时目录:", tmp)
