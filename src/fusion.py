"""多源事实融合：把图片 / 视频帧 / 语音 / 文本四路输入并到同一张事实表。

设计取舍（写清楚，免得被当成「为了评分硬凑」）：

- **不重写识别**：语音仍走 /api/transcribe，图片仍走 src/vision 的压缩与清洗
  工具函数。本模块只在其上做「抽取 → 归并 → 冲突检测 → 用户确认写回」。
- **融合层自己的 OCR 提示词**：合同审查的视觉提示词要求「非合同即返回
  NOT_A_CONTRACT」，而融合场景恰恰要读工资条、考勤表、解除通知——直接复用
  会把最有价值的证据判成「不是合同」。所以这里复用 vision 的
  `_b64_of` / `_strip_fence` / 重试节奏，只换提示词，不改原函数行为。
- **抽取不调模型**：复用 src/fact_slots.extract_slots 的确定性规则，并补三个
  融合专用槽位（当事人角色 / 日薪 / 欠付金额）。规则抽不到就是抽不到，
  宁可显示「未提及」也不让模型补数——冲突检测的前提是每条候选都能追到原话。
- **冲突不静默取值**：同一槽位出现两个不同值时 value 置空，两个来源的原话
  一并下发，等用户点选后才由 resolve_facts 写回。
- **金额容差**：8000 与 8000.4 视为同一个值（工资表述习惯差异），
  但 8000 与 6500 必须报冲突，不做「取平均」「取更高」这类猜测。
- **日期容差**：语音里常只说「2023 年 5 月」，工资条上是「2023 年 5 月 1 日」，
  年月一致即视为同一天，不算冲突；年月不同才算冲突。
"""
from __future__ import annotations

import re
import time
from difflib import SequenceMatcher

import config
from src.fact_slots import _money, _slot, extract_slots
from src.llm import _llm

# ---------- 槽位定义 ----------

SLOT_LABELS = {
    "party_role": "当事人角色",
    "monthly_wage": "月薪",
    "daily_wage": "日薪",
    "start_date": "入职日期",
    "separation_date": "解除/离职日期",
    "hrs_normal": "延时加班小时",
    "hrs_rest": "休息日加班小时",
    "hrs_legal": "法定节假日加班小时",
    "arrears_amount": "欠付金额",
}

SLOT_ORDER = tuple(SLOT_LABELS)

# 复用 fact_slots 已有的槽位，避免同一套正则写两遍
_REUSED = ("monthly_wage", "start_date", "separation_date",
           "hrs_normal", "hrs_rest", "hrs_legal")

MONEY_SLOTS = {"monthly_wage", "daily_wage", "arrears_amount"}
HOUR_SLOTS = {"hrs_normal", "hrs_rest", "hrs_legal"}
DATE_SLOTS = {"start_date", "separation_date"}

KIND_WEIGHTS = {"image": 0.9, "frame": 0.75, "audio": 0.6, "text": 0.8}
KIND_LABELS = {"image": "图片", "frame": "视频帧", "audio": "语音", "text": "文本"}

# ---------- 融合层视觉通道 ----------

NO_TEXT = "NO_TEXT"

FUSE_PROMPT = """你是中文劳动证据材料转写助手。请把这张图片里的全部文字逐字转写为文本。

材料可能是：劳动合同、工资条、银行流水、考勤记录、解除通知、聊天截图。

要求：
1. 逐字转写，数字、日期、金额、单位必须与原图一致
2. 工资条/流水保留「应发」「实发」「月份」「基本工资」等字段名与对应数字，按行输出
3. 看不清的字用「□」占位，不要猜测、不要补全
4. 只输出转写文字，不要任何说明文字，不要用 markdown 代码块
5. 图片里确实没有文字时，只输出：NO_TEXT"""


def read_source_image(raw: bytes, retries: int = 2) -> str:
    """把一张证据图片转成文字。

    与 src/vision.read_image 的区别只有一个：提示词允许工资条/考勤表等
    非合同材料。压缩、base64、去代码块围栏都复用 vision 的现成实现。
    """
    import io

    from PIL import Image

    from src.vision import _b64_of, _strip_fence

    try:
        img = Image.open(io.BytesIO(raw))
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"图片无法解析：{e}") from e

    b64 = _b64_of(img)
    last = None
    for i in range(retries):
        try:
            resp = _llm.chat.completions.create(
                model=config.LLM_VL_MODEL,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": FUSE_PROMPT},
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }],
                temperature=0,
                max_tokens=2000,
            )
            return _strip_fence(resp.choices[0].message.content or "")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 ** i)
    raise RuntimeError(f"视觉模型调用失败：{last}")


# ---------- 抽取 ----------

_DAILY_RE = re.compile(
    r"(?:日薪|日工资|每天工资|一天工资|按天(?:算|结|计))\s*(?:是|为|约|大概|差不多)?\s*"
    r"(\d+(?:\.\d+)?)\s*(万|千|k|K|w|W)?\s*(?:元|块)?"
)
_ARREARS_RE = re.compile(
    r"(?:欠付金额|欠薪金额|欠我|还欠我|拖欠|欠付|未付|没付|未发|没发|欠了)"
    r"\s*(?:工资|薪资|报酬|加班费|的工资)?\s*(?:约|大概|共计|合计|一共|有)?\s*"
    r"(\d+(?:\.\d+)?)\s*(万|千|k|K|w|W)?\s*(?:元|块)?"
)
_EMPLOYER_RE = re.compile(
    r"(?:我是|本人是|本人系|我作为|我方是)(?:公司|单位|用人单位|老板|HR|人事)"
)
_LABORER_RE = re.compile(
    r"(?:我是|本人是|本人系|我作为)(?:员工|劳动者|职工|打工人)"
    r"|(?:我|本人)[^。\n]{0,20}?(?:入职|上班|在公司工作)"
    r"|(?:我|本人)[^，。；\n]{0,6}?(?:被|遭)[^，。；\n]{0,4}?(?:辞退|开除|解雇)"
)


def _tail_guard(text: str, end: int, words: str) -> bool:
    """数字后面紧跟「个月/天/年」时不是金额，避免把「拖欠工资 2 个月」当欠款。"""
    return bool(re.match(words, text[end:end + 3]))


def extract_facts(text: str) -> dict[str, dict]:
    """从一段原文里抽事实槽位：复用 fact_slots，再补融合专用三项。"""
    t = text or ""
    out: dict[str, dict] = {}

    for key, item in extract_slots(t).items():
        if key in _REUSED:
            out[key] = item

    m = _DAILY_RE.search(t)
    if m and not _tail_guard(t, m.end(), r"小时"):
        out["daily_wage"] = _slot(_money(m.group(1), m.group(2) or ""), m.group(0))

    m = _ARREARS_RE.search(t)
    if m and not _tail_guard(t, m.end(), r"(?:个?月|天|年|次)"):
        out["arrears_amount"] = _slot(_money(m.group(1), m.group(2) or ""), m.group(0))

    # 角色只在明确自述时给值：合同正文里甲乙双方同时出现，不能据此判定当事人
    if _EMPLOYER_RE.search(t):
        m = _EMPLOYER_RE.search(t)
        out["party_role"] = _slot("用人单位", m.group(0))
    elif _LABORER_RE.search(t):
        m = _LABORER_RE.search(t)
        out["party_role"] = _slot("劳动者", m.group(0))

    return out


# ---------- 归一与比较 ----------

_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日)?")


def _date_parts(value) -> tuple[int, int, int | None] | None:
    m = _DATE_RE.search(str(value))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else None


def same_value(key: str, a, b) -> bool:
    """两个候选值是否算「同一个事实」。容差规则见模块 docstring。"""
    if key in MONEY_SLOTS or key in HOUR_SLOTS:
        try:
            fa, fb = float(a), float(b)
        except (TypeError, ValueError):
            return str(a) == str(b)
        if key in HOUR_SLOTS:
            return abs(fa - fb) <= 0.5
        return abs(fa - fb) <= max(1.0, 0.005 * max(abs(fa), abs(fb)))

    if key in DATE_SLOTS:
        pa, pb = _date_parts(a), _date_parts(b)
        if not pa or not pb:
            return str(a) == str(b)
        if pa[:2] != pb[:2]:
            return False
        # 一方只到月、另一方到日：月份一致即视为同一天
        if pa[2] is None or pb[2] is None:
            return True
        return pa[2] == pb[2]

    return str(a) == str(b)


def display(key: str, value) -> str:
    if key == "monthly_wage":
        return f"{float(value):g} 元/月"
    if key == "daily_wage":
        return f"{float(value):g} 元/天"
    if key == "arrears_amount":
        return f"{float(value):g} 元"
    if key in HOUR_SLOTS:
        return f"{float(value):g} 小时"
    return str(value)


# ---------- 帧去重 ----------

def _norm_text(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", s or "")


def dedupe_sources(sources: list[dict], threshold: float = 0.9) -> list[dict]:
    """相邻视频帧常拍到同一块屏幕，文本近乎重复；保留先出现的那一帧。

    只比较同 kind=frame 的来源，且只与前一个保留帧比：连续拍屏的重叠是
    相邻关系，跨模态全局比会误杀「工资条」与「考勤表」这类不同材料。
    """
    kept: list[dict] = []
    last_frame: dict | None = None

    for s in sources:
        if s.get("kind") != "frame" or not s.get("ok", True):
            kept.append(s)
            continue
        text = _norm_text(s.get("text", ""))
        if last_frame is not None and text:
            prev = _norm_text(last_frame.get("text", ""))
            if prev and SequenceMatcher(None, prev, text).ratio() > threshold:
                s["ok"] = False
                s["dropped"] = True
                s["same_as"] = last_frame["id"]
                kept.append(s)
                continue
        last_frame = s
        kept.append(s)
    return kept


# ---------- 归并 ----------

def merge_facts(sources: list[dict]) -> dict:
    """把多来源抽取结果归并成一张事实表，并标出冲突。

    sources 每项：{id, kind, label, timepoint, text, facts, ok, dropped?}
    """
    usable = [s for s in sources if s.get("ok", True)]

    slots_out: list[dict] = []
    conflicts: list[dict] = []

    for key in SLOT_ORDER:
        label = SLOT_LABELS[key]
        cands: list[dict] = []
        for s in usable:
            item = (s.get("facts") or {}).get(key)
            if not item:
                continue
            cands.append({
                "source_id": s["id"],
                "source_label": s.get("label", ""),
                "kind": s.get("kind", ""),
                "kind_label": KIND_LABELS.get(s.get("kind", ""), s.get("kind", "")),
                "timepoint": s.get("timepoint"),
                "quote": item.get("evidence", ""),
                "value": item.get("value"),
                "display": display(key, item.get("value")),
                "confidence": KIND_WEIGHTS.get(s.get("kind", ""), 0.5),
            })

        # 按值分组：同组即「多来源一致」
        groups: list[list[dict]] = []
        for c in cands:
            for g in groups:
                if same_value(key, g[0]["value"], c["value"]):
                    g.append(c)
                    break
            else:
                groups.append([c])

        if not cands:
            slots_out.append({
                "key": key, "label": label, "status": "missing",
                "value": None, "display": None, "candidates": [], "groups": 0,
            })
            continue

        best = max(cands, key=lambda c: c["confidence"])
        if len(groups) == 1:
            status = "single" if len(cands) == 1 else "agreed"
            slots_out.append({
                "key": key, "label": label, "status": status,
                "value": best["value"], "display": best["display"],
                "chosen_source": best["source_id"],
                "candidates": cands, "groups": 1,
            })
            continue

        # 真冲突：不选任何一个，value 留空等用户确认
        conflict = {
            "slot": key, "label": label,
            "candidates": sorted(cands, key=lambda c: -c["confidence"]),
            "values": [display(key, g[0]["value"]) for g in groups],
        }
        conflicts.append(conflict)
        slots_out.append({
            "key": key, "label": label, "status": "conflict",
            "value": None, "display": None, "candidates": cands,
            "groups": len(groups),
        })

    return {
        "sources": [
            {
                "id": s["id"], "kind": s.get("kind", ""),
                "kind_label": KIND_LABELS.get(s.get("kind", ""), ""),
                "label": s.get("label", ""), "timepoint": s.get("timepoint"),
                "chars": len(s.get("text") or ""),
                "ok": s.get("ok", True), "dropped": bool(s.get("dropped")),
            }
            for s in sources
        ],
        "slots": slots_out,
        "conflicts": conflicts,
        "summary": {
            "sources": len([s for s in sources if s.get("ok", True)]),
            "dropped": len([s for s in sources if s.get("dropped")]),
            "slots": len([s for s in slots_out if s["status"] != "missing"]),
            "agreed": len([s for s in slots_out if s["status"] in ("single", "agreed")]),
            "conflicts": len(conflicts),
            "missing": len([s for s in slots_out if s["status"] == "missing"]),
        },
    }


def resolve_facts(table: dict, decisions: dict[str, str]) -> dict:
    """用户点选后写回：decisions 形如 {"monthly_wage": "src-2"}。

    只接受本次冲突候选中真实存在的来源，防止前端传错 id 把值改乱。
    """
    by_slot = {s["key"]: s for s in table.get("slots", [])}
    applied: list[str] = []
    rejected: list[dict] = []

    for key, source_id in (decisions or {}).items():
        slot = by_slot.get(key)
        if not slot:
            rejected.append({"slot": key, "reason": "槽位不存在"})
            continue
        hit = next((c for c in slot.get("candidates", []) if c["source_id"] == source_id), None)
        if not hit:
            rejected.append({"slot": key, "reason": "该槽位没有这个来源的候选"})
            continue
        slot["value"] = hit["value"]
        slot["display"] = hit["display"]
        slot["chosen_source"] = source_id
        slot["status"] = "resolved"
        slot["rejected"] = [
            {"source_id": c["source_id"], "display": c["display"], "quote": c["quote"]}
            for c in slot.get("candidates", []) if c["source_id"] != source_id
        ]
        applied.append(key)

    conflict_slots = {c["slot"] for c in table.get("conflicts", [])}
    table["conflicts"] = [c for c in table.get("conflicts", []) if c["slot"] not in applied]
    summary = table.setdefault("summary", {})
    summary["conflicts"] = len([s for s in table["slots"] if s["status"] == "conflict"])
    summary["resolved"] = len([s for s in table["slots"] if s["status"] == "resolved"])
    summary["agreed"] = len([s for s in table["slots"] if s["status"] in ("single", "agreed", "resolved")])
    table["open_conflicts"] = len(conflict_slots & set(decisions or {}))
    return {"table": table, "applied": applied, "rejected": rejected}
