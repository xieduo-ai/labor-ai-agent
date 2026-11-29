# -*- coding: utf-8 -*-
"""从口播词生成剪映可导入的 SRT 字幕 + 分段纯文本配音稿，并核对语速。

兼容已恢复的「谢多第一人称贡献版」(v3) 段落格式：
  ## 片头（PNG，20s） / ## S02 首页（30s） / ... / ## 片尾（PNG，5s）
文末「### 配音备注」与「## 附：...」不进口播。

成片母版时间轴严格按实际拼接时长；片头实际 26s（v3 文稿写 20s，以成片为准）。
S10 与片尾合并为一个 14.07s 窗口分配字幕（原稿标注「S10 可跨到片尾」）。
"""
import re
from pathlib import Path

BASE = Path(r"E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯")
SRC = BASE / "演示视频-口播词（口语化）.md"
SRT = BASE / "演示视频-字幕.srt"
TXT = BASE / "演示视频-配音文本（分段）.txt"

# (标签, 成片起, 成片止) —— 与 演示视频-画面母版（无配音）.mp4 一致
SEG = [
    ("片头", 0.00, 26.00),
    ("S02 首页", 26.00, 56.35),
    ("S03 审合同", 56.35, 137.49),
    ("S04 拍合同", 137.49, 179.99),
    ("S05 语音输入", 179.99, 204.11),
    ("S06 快速问答", 204.11, 250.87),
    ("S07 领域外提示", 250.87, 276.55),
    ("S08 深度分析", 276.55, 357.31),
    ("S09 赔偿计算器", 357.31, 398.01),
    ("S10 GitHub", 398.01, 407.08),
    ("片尾", 407.08, 419.08),
]

PUNCT = r"[，。！？、；：「」『』（）()\s—\-\.`*|]"


def ts(sec):
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms == 1000:
        s += 1
        ms = 0
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def nchars(s):
    return len(re.sub(PUNCT, "", s))


def split_lines(text, maxlen=24):
    parts = re.split(r"(?<=[。！？])", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(p) <= maxlen:
            out.append(p)
        else:
            buf = ""
            for chunk in re.split(r"(?<=[，、；：])", p):
                if not chunk:
                    continue
                if len(buf) + len(chunk) <= maxlen:
                    buf += chunk
                else:
                    if buf:
                        out.append(buf.strip())
                    buf = chunk
            if buf.strip():
                out.append(buf.strip())
    return out


def parse_sections(md):
    """抓前 11 个 '## ' 段落（文末附录也是 '## '，按序取前 11 个即可）。"""
    blocks = []
    for m in re.finditer(r"^## ([^\n]+)\n(.*?)(?=^---$)", md, re.M | re.S):
        title = m.group(1).strip()
        if title.startswith("附："):
            continue
        body = re.sub(r"\n{2,}", "\n", m.group(2).strip())
        # 去掉可能混入的引用说明行
        body = "\n".join(l for l in body.splitlines() if not l.startswith(">"))
        blocks.append((title, body.strip()))
        if len(blocks) == 11:
            break
    return blocks


def main():
    md = SRC.read_text(encoding="utf-8")
    blocks = parse_sections(md)
    if len(blocks) != 11:
        print(f"  ✗ 只解析到 {len(blocks)} 段，应为 11 段")
        for t, _ in blocks:
            print("    ", t)
        return

    srt_lines, txt_lines, report = [], [], []
    idx = 0

    # 把 (段, 字幕行列表, 时间窗) 准备好；S10 与片尾合并窗口
    windows = []
    for i, ((name, start, end), (title, body)) in enumerate(zip(SEG, blocks)):
        lines = split_lines(body.replace("\n", ""))
        windows.append((name, start, end, lines, body))

    # 合并 S10 + 片尾的时间窗
    s10 = windows[9]
    end = windows[10]
    merged_start, merged_end = s10[1], end[2]
    # 前 9 段各自分配；最后两段合并分配
    groups = [(w[0], w[1], w[2], w[3], w[4]) for w in windows[:9]]
    groups.append(("S10 GitHub + 片尾", merged_start, merged_end,
                   s10[3] + end[3], s10[4] + "\n" + end[4]))

    for name, start, seg_end, lines, body in groups:
        chars = sum(nchars(x) for x in lines)
        dur = seg_end - start
        report.append((name, start, seg_end, chars, chars / dur))

        gap = 0.25
        usable = dur - 0.4 - gap * (len(lines) - 1)
        weights = [max(1, nchars(x)) for x in lines]
        total = sum(weights)
        t = start + 0.2
        for ln, w in zip(lines, weights):
            d = usable * w / total
            idx += 1
            srt_lines.append(f"{idx}\n{ts(t)} --> {ts(t + d)}\n{ln}\n")
            t += d + gap

        txt_lines.append(f"【{name}  {ts(start)[:-4]}–{ts(seg_end)[:-4]}】\n{body}\n")

    # SRT 不带 BOM；txt 带 BOM 便于 Windows 记事本
    SRT.write_text("\n".join(srt_lines), encoding="utf-8")
    TXT.write_text("\n".join(txt_lines), encoding="utf-8-sig")

    print(f"字幕: {SRT}  ({len(srt_lines)} 条)")
    print(f"文本: {TXT}")
    print("\n=== 语速核对（>4.5 字/秒 偏紧，>5.5 念不完） ===")
    for name, s, e, c, rate in report:
        flag = "✗ 念不完" if rate > 5.5 else ("⚠ 偏紧" if rate > 4.5 else "OK")
        print(f"  {name:22s} {ts(s)[:-4]}–{ts(e)[:-4]}  {e-s:6.1f}s  {c:3d}字  {rate:4.1f}字/秒  {flag}")


if __name__ == "__main__":
    main()
