# -*- coding: utf-8 -*-
"""v5：v4 基础上，按用户要求把段尾留白上限从 1.5s 放宽到 5s 左右，
停顿只落在其左右两侧；连贯句保护机制保留。
1) 全片统一语速（单一 rate；仅极紧段落用小幅 atempo，<=1.12，且报告出来）
2) 每段段尾留白 <= 3 秒（多余时间转为句间停顿，不留成尾部空白）
3) 多音字发音修正（同音字替换，仅用于合成文本，不改文稿与画面）

视频流仍 -c:v copy，零重编码。
"""
import asyncio, subprocess, tempfile, os, wave, re, sys
from pathlib import Path
import numpy as np
import edge_tts
from docx import Document

FF = r"D:/剪映/JianyingPro/11.8.0.14778/ffmpeg.exe"
VIDEO = Path(r"E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/演示视频.mp4")
DOCX = Path(r"D:/安装包/介绍文档-最终版-已修正.docx")  # 源文件被 WPS 占用，改用修正版
OUT = Path(r"E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/演示视频-新配音-v5.mp4")
SRT = Path(r"E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/演示视频-字幕-v5.srt")
TOTAL, SR = 363.61, 48000
VOICE = "zh-CN-YunxiNeural"
RATE = "+36%"          # 全片唯一语速（档位经过反推：使最紧的引入篇也无需额外加速）
TAIL = 5.0             # 目标段尾留白（用户已放宽到 5s 左右；短段自适应收紧）
MAX_GAP = 5.0          # 句间停顿上限（长画面段需要较大停顿）
MIN_GAP = 0.12
MAX_ATEMPO = 1.06      # 兜底：仅当个别段仍溢出时启用，幅度<=6%

SEG = [
    ("引入篇",       0.0,  40.0, 2, 5),
    ("首页介绍篇",  41.0,  75.0, 7, 9),
    ("HR介绍篇",    76.0, 165.0, 11, 13),
    ("劳动者助手篇", 166.0, 307.0, 15, 18),
    ("赔偿计算器篇", 308.0, 348.0, 20, 22),
    ("GitHub仓库篇", 349.0, 357.0, 24, 24),
    ("结尾篇",      358.0, 363.61, 26, 26),
]

# 仅用于 TTS 合成的同音字替换：保证「没」读 méi、「重」读 chóng
PRON = {
    "埋没埋雷": "埋梅埋雷",
    "重排序":   "虫排序",
    "重听录音": "虫听录音",
    # 文稿错字兜底：即使读到旧版文稿，配音也念「感谢」
    "感觉大家观看": "感谢大家观看",
}
# 用户指定：以下连贯句内部不得有句间停顿，必须整句一次合成。
# 做法：把其内部逗号临时替换为私用区占位符，使 split_sents 无法切开；
# 生成句子列表时还原。这样停顿自然落在整句的左右两侧。
PH = "\uE000"
ATOMIC = [
    "下方是AI技术的硬性指标，我们力求让AI答得有出处，算得出数，错了能暴露",
    "我在公司干了三年，月薪8000，昨天突然被辞退，能赔多少",
]


def restore(s):
    return s.replace(PH, "，")


T = Path(tempfile.mkdtemp(prefix="vo2_"))


def pron(t):
    for a, b in PRON.items():
        t = t.replace(a, b)
    return t


def split_sents(text):
    for a in ATOMIC:
        text = text.replace(a, a.replace("，", PH))
    parts = re.split(r"(?<=[。！？；])", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(p) > 28:
            buf = ""
            for s in re.split(r"(?<=[，])", p):
                if not s.strip():
                    continue
                if len(buf) + len(s) <= 28:
                    buf += s
                else:
                    if buf.strip():
                        out.append(buf.strip())
                    buf = s
            if buf.strip():
                out.append(buf.strip())
        else:
            out.append(p)
    return [restore(s) for s in out if s.strip()]


def srt_time(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def fold_caption(t, limit=24):
    """长句在靠近中点的逗号后折成两行，避免 1080p 下一行过宽"""
    if len(t) <= limit:
        return t
    cuts = [i + 1 for i, c in enumerate(t) if c in "，、；"]
    if not cuts:
        return t
    mid = len(t) // 2
    k = min(cuts, key=lambda i: abs(i - mid))
    return t[:k] + chr(10) + t[k:]


def write_srt(subs, path):
    lines = []
    for i, (txt, st, en) in enumerate(subs, 1):
        lines.append(str(i))
        lines.append(srt_time(st) + " --> " + srt_time(en))
        lines.append(fold_caption(txt.strip()))
        lines.append("")
    Path(path).write_text(chr(10).join(lines), encoding="utf-8")
    return len(subs)


def max_internal_silence(x, win=0.02, thr=0.008):
    """一句话内部最长的连续静音（秒）：用于证明没有人为插入停顿"""
    n = int(win * SR); m = len(x) // n
    if m < 1:
        return 0.0
    rms = np.sqrt(np.mean(x[:m * n].reshape(m, n) ** 2, axis=1))
    best = cur = 0
    for q in (rms < thr):
        cur = cur + 1 if q else 0
        best = max(best, cur)
    return best * win


def decode_pcm(mp3, atempo=1.0):
    cmd = [FF, "-hide_banner", "-loglevel", "error", "-y", "-i", str(mp3)]
    if abs(atempo - 1.0) > 0.005:
        cmd += ["-filter:a", f"atempo={atempo:.4f}"]
    cmd += ["-f", "s16le", "-acodec", "pcm_s16le", "-ar", str(SR), "-ac", "1", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0


async def synth_all(sents):
    sem = asyncio.Semaphore(4)
    paths = [T / f"s{i:03d}.mp3" for i in range(len(sents))]

    async def one(i, text, dest):
        async with sem:
            for a in range(3):
                try:
                    await edge_tts.Communicate(pron(text), VOICE, rate=RATE).save(str(dest))
                    if dest.exists() and dest.stat().st_size > 500:
                        return True
                except Exception as e:
                    print(f"  重试 {i:03d}-{a+1}: {str(e)[:70]}")
                await asyncio.sleep(1.2)
            return False

    oks = await asyncio.gather(*[one(i, s, p) for i, (s, p) in enumerate(zip(sents, paths))])
    if not all(oks):
        print("  ✗ 合成失败句:", [i for i, o in enumerate(oks) if not o])
        sys.exit(1)
    return paths


def main():
    paras = [p.text.strip() for p in Document(DOCX).paragraphs]
    seg_sents = []
    for title, st, en, a, b in SEG:
        text = "".join(paras[i] for i in range(a, b + 1) if paras[i])
        seg_sents.append(split_sents(text))
    all_sents = [s for g in seg_sents for s in g]
    print(f"共 {len(all_sents)} 句，统一语速 rate={RATE}，开始合成…")
    paths = asyncio.run(synth_all(all_sents))
    pcm_all = [decode_pcm(p) for p in paths]
    print("合成完成，开始排布\n")

    track = np.zeros(int(TOTAL * SR) + SR, dtype=np.float64)
    cursor = 0
    report = []
    subs = []

    for (title, st, en, a, b), group in zip(SEG, seg_sents):
        n = len(group)
        idx0, idx1 = cursor, cursor + n
        cursor = idx1
        dur = en - st
        seg = pcm_all[idx0:idx1]
        speech = sum(len(x) / SR for x in seg)

        # 段尾留白自适应：优先保证「全片零变速」，把紧段的留白压到刚好装得下
        # （下限 0.3s，上限 TAIL=1.5s，全部满足用户「不超过 3 秒」）
        min_gap_sum = MIN_GAP * max(0, n - 1)
        tail = TAIL
        if speech + min_gap_sum + tail > dur:
            tail = max(0.30, dur - speech - min_gap_sum)
        avail = dur - tail - min_gap_sum
        atempo = 1.0
        if speech > avail:
            atempo = min(MAX_ATEMPO, speech / avail)
            seg = [decode_pcm(paths[j], atempo) for j in range(idx0, idx1)]
            speech = sum(len(x) / SR for x in seg)

        if n == 1:
            # 单句短段（结尾篇）：必须靠近段落开头起声，同时段尾留白 <= 3s
            # 因此把段尾留白上限收到 2.9s，段首最多空约 1s
            single_tail = min(tail, 2.90)
            pos = st + max(0.0, dur - single_tail - speech)
            if pos - st > 1.20:
                pos = st + 1.20
            i0 = int(pos * SR)
            track[i0:i0 + len(seg[0])] += seg[0]
            subs.append((group[0], pos, pos + len(seg[0]) / SR))
            real_tail = en - (pos + speech)
            gap = 0.0
        else:
            gap = (dur - tail - speech) / (n - 1)
            gap = max(MIN_GAP, min(MAX_GAP, gap))
            pos = st
            for j, x in enumerate(seg):
                i0 = int(pos * SR)
                track[i0:i0 + len(x)] += x
                subs.append((group[j], pos, pos + len(x) / SR))
                pos += len(x) / SR + gap
            real_tail = en - (pos - gap)

        overflow = max(0.0, -real_tail)
        report.append((title, n, speech, gap, real_tail, atempo, overflow))
        for j, txt in enumerate(group):
            if any(k in txt for k in ("答得有出处", "干了三年")):
                print(f"      └ 连贯句[{j:02d}] {len(txt)}字 内部最长静音 "
                      f"{max_internal_silence(seg[j]):.2f}s（仅 TTS 自然韵律，无人为停顿）")
        print(f"  ✓ {title:14s} {n:2d}句 语音{speech:6.1f}s 句间{gap:4.2f}s "
              f"段尾留白{real_tail:5.2f}s atempo={atempo:.3f} "
              f"{'⚠溢出%.2fs'%overflow if overflow>0.01 else ''}")

    fade = int(0.03 * SR)
    track[:fade] *= np.linspace(0, 1, fade)
    track[-fade:] *= np.linspace(1, 0, fade)
    peak = np.max(np.abs(track))
    if peak > 0.95:
        track *= 0.95 / peak

    s16 = np.clip(track * 32767, -32768, 32767).astype("<i2")
    stereo = np.empty(len(s16) * 2, dtype="<i2")
    stereo[0::2] = s16; stereo[1::2] = s16
    wav = T / "voice_v5.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(stereo.tobytes())

    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(VIDEO), "-i", str(wav),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-t", str(TOTAL), "-movflags", "+faststart", str(OUT)], check=True)

    print(f"\n成片: {OUT} ({OUT.stat().st_size/1024/1024:.1f} MB)")
    print("\n=== 三条要求验收 ===")
    n_sub = write_srt(subs, SRT)
    print(f"  字幕: {SRT.name} ({n_sub} 条，逐句按实际音轨对齐)")

    print(f"  ① 统一语速: 全部 {RATE}；atempo 最大 {max(r[5] for r in report):.3f}")
    bad_tail = [(r[0], round(r[4], 2)) for r in report if r[4] > 5.5]
    bad_ovf = [(r[0], round(r[6], 2)) for r in report if r[6] > 0.01]
    print(f"  ② 段尾留白 >5.5s: {bad_tail if bad_tail else '无'}")
    print(f"     语音溢出段界: {bad_ovf if bad_ovf else '无'}")
    print("  ③ 发音修正:", "、".join(f"{k}→{v}" for k, v in PRON.items()))
    print("\n临时目录:", T)


if __name__ == "__main__":
    main()
