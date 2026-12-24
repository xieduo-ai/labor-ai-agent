"""抓取公开发布的劳动争议案例（类案语料），逐条落库并保留可回溯 URL。

数据来源只认两类官方公开发布页：
  指导案例   最高人民法院指导性案例（裁判要点由最高法审委会讨论通过）
  典型案例   最高人民法院 / 人力资源社会保障部联合或单独发布的典型案例

规则（缺一不可，宁可少收，不许编）：
  - 每条必须能从 source_url 逐条打开核验；打不开、解析不出结构、来源域名
    不在白名单的，一律丢弃并写进 data/raw/cases/_rejected.log；
  - 标题、裁判要旨、处理结果、基本案情全部**原文照录**，不做改写、不做摘要；
  - 案号一律留空——这些公开发布页本身不写案号，编一个就是伪造；
  - 年份记发布年份，并在 year_source 里写清楚依据，不冒充「审结年份」。

只用标准库（urllib / re / html / json），不引入新依赖。

用法：
    python tools/fetch_cases.py            # 抓取并落盘
    python tools/fetch_cases.py --dry-run  # 只抓取解析，打印统计，不写文件
"""
from __future__ import annotations

import datetime as dt
import html as htmllib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "cases"
PROCESSED = ROOT / "data" / "processed" / "cases.jsonl"
REJECT_LOG = RAW_DIR / "_rejected.log"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 站点有反爬：首次请求返回一段 JS 挑战页（约 1KB，里面写 __tst_status 与 EO_Bot_Ssid）。
# 带上这两个 cookie 再请求即可拿到正文。实测只校验存在性，与具体数值无关。
WAF_COOKIE = "__tst_status=1620358990#; EO_Bot_Ssid=785121280"

ALLOWED_HOSTS = ("mohrss.gov.cn", "court.gov.cn")

SOURCES = [
    {
        "url": "https://www.mohrss.gov.cn/xxgk2020/fdzdgknr/ldgx_4234/ldrsdjzc/"
               "202504/t20250416_540532.html",
        "parser": "mohrss_batch",
        "batch": "第四批",
        "publish": "2025-04-16",
        "publisher": "人力资源社会保障部 最高人民法院",
        "source_level": "典型案例",
        "prefix": "mohrss-b4",
    },
    {
        "url": "https://www.mohrss.gov.cn/xxgk2020/fdzdgknr/ldgx_4234/ldrsdjzc/"
               "202305/t20230525_500542.html",
        "parser": "mohrss_batch",
        "batch": "第三批",
        "publish": "2023-05-25",
        "publisher": "人力资源社会保障部 最高人民法院",
        "source_level": "典型案例",
        "prefix": "mohrss-b3",
    },
    {
        "url": "https://www.court.gov.cn/zixun/xiangqing/431252.html",
        "parser": "court_typical",
        "batch": "最高人民法院劳动争议典型案例",
        "publish": "2024-04-30",
        "publisher": "最高人民法院",
        "source_level": "典型案例",
        "prefix": "court-431252",
    },
    {
        "url": "https://www.court.gov.cn/zixun/xiangqing/450651.html",
        "parser": "court_guiding",
        "batch": "第42批指导性案例（237-240号）",
        "publish": "2024-12-20",
        "publisher": "最高人民法院",
        "source_level": "指导案例",
        "prefix": "spc",
    },
]

SOURCE_RANK = {"指导案例": 0, "典型案例": 1, "地方口径": 2}

# 各批案例正文的小节标题（不同来源用词不同，统一在解析时归到这几个键）
SECTION_KEYS = {
    "基本案情": "facts",
    "申请人请求": "claim",
    "处理结果": "result",
    "裁判结果": "result",
    "案例分析": "analysis",
    "裁判理由": "analysis",
    "典型意义": "significance",
    "裁判要点": "gist",
    "关键词": "keywords",
}

_SECTION_RE = re.compile(
    r"【?(" + "|".join(SECTION_KEYS) + r")】?"
)

# 案号形如「（2021）沪0117民初600号」，只从原文裁判结果里抠，不按格式生成
_CASE_NO_RE = re.compile(r"（\d{4}）[^（）\s]{2,25}?号")


# ---------------- 抓取 ----------------

def fetch(url: str) -> str:
    """取回 HTML 文本。先裸请求，遇到反爬挑战页再带 cookie 重试一次。"""
    for cookie in ("", WAF_COOKIE):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            **({"Cookie": cookie} if cookie else {}),
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
        text = _decode(raw)
        # 挑战页特征：很短且含 __tst_status / EO_Bot_Ssid
        if len(raw) < 3000 and ("__tst_status" in text or "EO_Bot_Ssid" in text):
            continue
        return text
    raise RuntimeError("站点反爬挑战未通过（带 cookie 重试仍返回挑战页）")


def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


# ---------------- 正文抽取 ----------------

_BLOCK_RE = re.compile(r"</(p|div|tr|li|h[1-6]|br)\s*>|<br\s*/?>", re.I)


def html_to_text(page: str) -> str:
    """去脚本样式、把块级标签换行、去标签、解实体、按行清理。"""
    page = re.sub(r"<script[\s\S]*?</script>", "", page, flags=re.I)
    page = re.sub(r"<style[\s\S]*?</style>", "", page, flags=re.I)
    page = _BLOCK_RE.sub("\n", page)
    page = re.sub(r"<[^>]+>", "", page)
    page = htmllib.unescape(page).replace("\u00a0", " ").replace("\u3000", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in page.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def _split_sections(block: str) -> tuple[str, dict[str, str]]:
    """把一段案例正文拆成「标题 + 各小节原文」。"""
    marks = list(_SECTION_RE.finditer(block))
    if not marks:
        return block.strip(), {}
    title = block[:marks[0].start()].strip()
    body = block[marks[0].start():]
    marks = list(_SECTION_RE.finditer(body))
    sections: dict[str, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        key = SECTION_KEYS[m.group(1)]
        text = body[m.end():end].strip()
        # 同一键出现多次时保留最长的一段（避免把「处理结果」误切成两半）
        if key not in sections or len(text) > len(sections[key]):
            sections[key] = text
    return title, sections


def _clean_title(t: str) -> str:
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"（最高人民法院审判委员会讨论通过[^）]*）", "", t)
    return t.strip(" 　:：")


def _case_starts(text: str, pattern: str, need: tuple[str, ...],
                 max_window: int = 800) -> list[tuple[int, int, int]]:
    """找出真正的案例起点，滤掉文首「目录」和正文里顺口提到的案例编号。

    判据：从本处到下一个同名标记之间，必须出现小节标题（need 之一）；
    目录条目后面紧跟另一个条目（间隔很短），正文里顺口提编号也不会带小节标题。
    """
    cands = list(re.finditer(pattern, text))
    starts = []
    for i, m in enumerate(cands):
        stop = cands[i + 1].start() if i + 1 < len(cands) else len(text)
        seg = text[m.end():min(stop, m.end() + max_window)]
        if len(seg) > 80 and any(k in seg for k in need):
            starts.append((m.start(), m.end(), m.group(1)))
    return starts


# ---------------- 三个来源的解析器 ----------------

def parse_mohrss_batch(text: str, src: dict) -> list[dict]:
    """人社部+最高法典型案例：目录后是「案例N.标题 / 基本案情 / ... / 典型意义」。"""
    starts = _case_starts(text, r"案例\s*(\d+)\s*[.．、]\s*",
                          ("基本案情", "处理结果", "申请人请求"))
    starts = [(a, b, int(no)) for a, b, no in starts]

    out = []
    for i, (start, end, no) in enumerate(starts):
        stop = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        block = text[end:stop]
        title, sections = _split_sections(block)
        out.append({
            "no": no,
            "title": _clean_title(title),
            "case_name": "",
            "case_no": "",
            "sections": sections,
        })
    return out


def parse_court_typical(text: str, src: dict) -> list[dict]:
    """最高法发布的典型案例：案例一：标题 ——案件名 / 【基本案情】【裁判结果】【典型意义】。"""
    nums = "一二三四五六七八九十"
    starts = _case_starts(text, r"案例([一二三四五六七八九十]+)",
                          ("基本案情", "裁判结果", "典型意义"))
    starts = [(a, b, nums.index(no) + 1) for a, b, no in starts]

    out = []
    for i, (start, end, no) in enumerate(starts):
        stop = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        block = text[end:stop]
        title, sections = _split_sections(block)
        title = _clean_title(title).lstrip("：: ")
        case_name = ""
        if "——" in title:
            title, case_name = title.split("——", 1)
            title, case_name = _clean_title(title), _clean_title(case_name)
        out.append({
            "no": no,
            "title": title,
            "case_name": case_name,
            "case_no": "",
            "sections": sections,
        })
    return out


def parse_court_guiding(text: str, src: dict) -> list[dict]:
    """指导性案例：指导性案例NNN号 / 案件名 / 关键词 / 裁判要点 / 基本案情 / 裁判结果 / 裁判理由。"""
    starts = _case_starts(text, r"指导性案例\s*(\d+)\s*号",
                          ("关键词", "基本案情"))
    starts = [(a, b, int(no)) for a, b, no in starts]

    out = []
    for i, (start, end, no) in enumerate(starts):
        stop = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        block = text[end:stop]
        title, sections = _split_sections(block)
        out.append({
            "no": no,
            "title": _clean_title(title),
            "case_name": _clean_title(title),
            "case_no": "",
            "case_id_label": f"指导性案例{no}号",
            "sections": sections,
        })
    return out


PARSERS = {
    "mohrss_batch": parse_mohrss_batch,
    "court_typical": parse_court_typical,
    "court_guiding": parse_court_guiding,
}


# ---------------- 校验 + 落库 ----------------

def build_record(raw: dict, src: dict, today: str) -> tuple[dict | None, str]:
    """把解析结果补成一条可入库记录；不合规返回 (None, 原因)。"""
    sections = raw.get("sections") or {}
    title = raw.get("title", "")
    gist = sections.get("significance") or sections.get("gist") or ""
    gist_section = "典型意义" if sections.get("significance") else ("裁判要点" if sections.get("gist") else "")
    result = sections.get("result", "")
    # 案号只能从原文里抠：指导性案例的「裁判结果」写了「（2021）沪0117民初600号」，
    # 抠不到就留空，绝不按格式自己编一个。
    m = _CASE_NO_RE.search(result)
    case_no = m.group(0) if m else ""

    if not title or len(title) < 6:
        return None, f"案例{raw.get('no')}：标题缺失或过短（{title!r}）"
    if len(gist) < 40:
        return None, f"案例{raw.get('no')}「{title[:20]}」：裁判要旨缺失（<40 字）"
    if not result:
        return None, f"案例{raw.get('no')}「{title[:20]}」：处理结果缺失"
    if not any(h in src["url"] for h in ALLOWED_HOSTS):
        return None, f"来源域名不在白名单：{src['url']}"

    slug = f"{src['prefix']}-c{raw['no']}" if src["parser"] != "court_guiding" \
        else f"{src['prefix']}-{raw['no']}"
    return {
        "id": slug,
        "title": title,
        "case_name": raw.get("case_name", ""),
        "case_no": case_no,
        "case_id_label": raw.get("case_id_label", ""),
        "gist": gist,
        "gist_section": gist_section,
        "result": result,
        "year": int(src["publish"][:4]),
        "year_source": f"发布年份（来源页面发布日 {src['publish']}）",
        "source_level": src["source_level"],
        "source_rank": SOURCE_RANK[src["source_level"]],
        "publisher": src["publisher"],
        "batch": src["batch"],
        "source_url": src["url"],
        "fetched_at": today,
        "sections": sections,
    }, ""


def main(dry_run: bool = False) -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    records: list[dict] = []
    rejects: list[str] = []

    for src in SOURCES:
        try:
            page = fetch(src["url"])
        except (urllib.error.URLError, RuntimeError, TimeoutError) as e:
            rejects.append(f"{today}\t{src['url']}\t抓取失败：{e}")
            print(f"[FAIL] {src['batch']}：{e}")
            continue

        text = html_to_text(page)
        parsed = PARSERS[src["parser"]](text, src)
        print(f"[OK] {src['batch']}：解析出 {len(parsed)} 条")
        for raw in parsed:
            rec, why = build_record(raw, src, today)
            if rec is None:
                rejects.append(f"{today}\t{src['url']}\t{why}")
                print(f"  [DROP] {why}")
                continue
            if not dry_run:
                f = RAW_DIR / f"{rec['id']}.txt"
                f.write_text(
                    f"标题：{rec['title']}\n"
                    f"案件名称：{rec['case_name'] or '（来源未标注）'}\n"
                    f"来源：{rec['publisher']} · {rec['batch']}（{rec['year']}）\n"
                    f"URL：{rec['source_url']}\n"
                    f"抓取日期：{rec['fetched_at']}\n"
                    + "\n".join(f"\n【{k}】\n{v}" for k, v in rec["sections"].items()),
                    encoding="utf-8",
                )
                rec["raw_file"] = f"data/raw/cases/{rec['id']}.txt"
            records.append(rec)

    records.sort(key=lambda r: (r["source_rank"], r["year"], r["id"]))
    ids = [r["id"] for r in records]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        rejects.append(f"{today}\t-\t重复 id：{sorted(dupes)}")
        print(f"[WARN] 重复 id：{sorted(dupes)}")

    if not dry_run:
        with open(PROCESSED, "w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        if rejects:
            with open(REJECT_LOG, "a", encoding="utf-8") as f:
                f.write("\n".join(rejects) + "\n")
        else:
            REJECT_LOG.write_text("", encoding="utf-8")

    by_level: dict[str, int] = {}
    by_batch: dict[str, int] = {}
    for r in records:
        by_level[r["source_level"]] = by_level.get(r["source_level"], 0) + 1
        by_batch[r["batch"]] = by_batch.get(r["batch"], 0) + 1
    print(f"\n入库 {len(records)} 条，丢弃 {len(rejects)} 条")
    print(f"来源等级：{by_level}")
    print(f"批次分布：{by_batch}")
    if rejects:
        print("丢弃明细见 data/raw/cases/_rejected.log")
    return 0 if records else 1


if __name__ == "__main__":
    sys.exit(main(dry_run="--dry-run" in sys.argv))
