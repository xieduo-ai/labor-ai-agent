"""合同要素结构化抽取：把一份合同读成一张「要素核对表」。

为什么值得单独做一层
--------------------
逐条审查回答的是「这一条有没有坑」，但劳动者拿到合同最先想确认的是
「期限多久、试用期几个月、工资多少、工作地点在哪、有没有竞业和违约金」。
这些信息散落在全文，靠人翻很容易漏；把它结构化后：
1. 每个要素都带**原文摘录**，能点回去核对，延续项目「可核验」的主线；
2. 能算的要素（期限、试用期上限、试用期工资下限）交给
   src.compliance_rules 的确定性规则，不让模型心算；
3. 模型只负责语义类要素（工作地点、工时、社保、竞业、违约金、解除条件、签章），
   且 quote 必须逐字出现在原文里，否则标为「未逐字核对」。

任何一步失败都只降级、不抛错：审查本身已经完成，要素表是附加信息。
"""
from __future__ import annotations

import json
import re

from src.compliance_rules import (
    evaluate_probation,
    evaluate_probation_wage,
    parse_contract_dates,
    parse_contract_term,
)
from src.llm import chat

# 超过这个长度只把前段交给模型做语义抽取（期限/试用期等规则字段仍用全文）
MAX_FACT_CHARS = 12000

# (key, 展示名)。顺序即前端展示顺序。
FIELD_LABELS = [
    ("contract_type", "合同类型"),
    ("term", "合同期限"),
    ("dates", "起止日期"),
    ("probation", "试用期"),
    ("probation_wage", "试用期工资"),
    ("regular_wage", "转正工资"),
    ("parties", "签约主体"),
    ("work_location", "工作地点"),
    ("work_hours", "工时制度"),
    ("social_insurance", "社会保险"),
    ("non_compete", "竞业限制"),
    ("penalty", "违约金/押金"),
    ("termination", "解除终止条件"),
    ("signature", "签章/签署"),
]

# 语义类要素交给模型，规则类要素（期限/工资）由代码计算
MODEL_KEYS = [
    "parties",
    "work_location",
    "work_hours",
    "social_insurance",
    "non_compete",
    "penalty",
    "termination",
    "signature",
]

FACT_PROMPT = """你是劳动合同要素抽取器。从合同原文抽取下列要素，严格只输出 JSON：
{
  "fields": {
    "parties": {"value": "甲方与乙方名称", "quote": "原文摘录"},
    "work_location": {"value": "工作地点", "quote": "原文摘录"},
    "work_hours": {"value": "标准工时/综合计算工时/不定时等", "quote": "原文摘录"},
    "social_insurance": {"value": "是否约定缴纳及约定内容", "quote": "原文摘录"},
    "non_compete": {"value": "有无竞业限制、期限、补偿", "quote": "原文摘录"},
    "penalty": {"value": "有无违约金/押金及金额", "quote": "原文摘录"},
    "termination": {"value": "解除/终止条件要点", "quote": "原文摘录"},
    "signature": {"value": "签章/签字/签署日期情况", "quote": "原文摘录"}
  }
}

规则（必须遵守）：
1. 只抽取原文明确写出的内容，禁止推断、禁止补全；找不到就把 value 和 quote 都写成空字符串。
2. value 用简短中文概括，不超过 40 字，不要复制整段条款。
3. quote 必须是原文中逐字出现的片段，不超过 60 字，不得改写、不得拼接。
4. 输出必须是合法 JSON，不得包含任何解释文字。"""


def _norm(s: str) -> str:
    """抹掉空白和标点，只用于「quote 是否逐字出现在原文」的比对。"""
    return re.sub(r"[^\u4e00-\u9fff0-9a-zA-Z]", "", s or "")


def _field(key: str, label: str, value: str, quote: str = "",
           source: str = "model", verified: bool | None = None) -> dict:
    return {
        "key": key,
        "label": label,
        "value": (value or "").strip(),
        "quote": (quote or "").strip(),
        "source": source,          # rule = 代码计算；model = 模型抽取
        "verified": verified,      # 模型字段：quote 是否逐字命中原文
    }


def _term_text(text: str) -> str:
    p = parse_contract_term(text)
    if p["indefinite"]:
        return "无固定期限"
    if p["task_based"]:
        return "以完成一定工作任务为期限"
    tm = p["term_months"]
    if not tm:
        return ""
    if tm < 12:
        return f"{tm:g} 个月"
    return f"{tm / 12:g} 年（{tm:g} 个月）"


def _rule_fields(text: str) -> list[dict]:
    """可计算的要素：期限、起止日期、试用期、工资。以代码结果为准。"""
    p = parse_contract_term(text)
    d = parse_contract_dates(text)
    prob = p["probation_months"]
    wv = evaluate_probation_wage(text)
    ev = evaluate_probation(text)

    contract_type = (
        "无固定期限劳动合同" if p["indefinite"]
        else "以完成一定工作任务为期限" if p["task_based"]
        else "固定期限劳动合同" if p["term_months"]
        else ""
    )
    term = _term_text(text)
    probation = f"{prob} 个月" if prob is not None else ""
    if prob is not None and ev["limit_months"] is not None:
        probation += f"（法定上限 {ev['limit_months']} 个月）"

    return [
        _field("contract_type", "合同类型", contract_type, source="rule", verified=True),
        _field("term", "合同期限", term, source="rule", verified=True),
        _field(
            "dates", "起止日期",
            f"{d['start']} 至 {d['end']}" if d["start"] and d["end"] else "",
            source="rule", verified=True,
        ),
        _field("probation", "试用期", probation, source="rule", verified=True),
        _field(
            "probation_wage", "试用期工资",
            f"{wv['probation_wage']} 元/月" if wv["probation_wage"] is not None else "",
            source="rule", verified=True,
        ),
        _field(
            "regular_wage", "转正工资",
            f"{wv['regular_wage']} 元/月" if wv["regular_wage"] is not None else "",
            source="rule", verified=True,
        ),
    ]


def _model_fields(text: str) -> tuple[dict, str]:
    """模型抽取语义要素。返回 ({key: field}, 错误信息)。失败不抛错。"""
    payload = text[:MAX_FACT_CHARS]
    try:
        raw = chat(
            [
                {"role": "system", "content": FACT_PROMPT},
                {"role": "user", "content": f"合同原文：\n{payload}"},
            ],
            json_mode=True,
            temperature=0,
            retries=2,
        )
        data = json.loads(raw)
        fields = data.get("fields")
        if not isinstance(fields, dict):
            return {}, "模型未返回 fields"
    except Exception as e:  # noqa: BLE001  要素抽取失败只降级，不影响审查结果
        return {}, str(e)

    out = {}
    for key in MODEL_KEYS:
        item = fields.get(key) or {}
        if not isinstance(item, dict):
            continue
        value = str(item.get("value", "")).strip()
        quote = str(item.get("quote", "")).strip()
        verified = bool(quote) and _norm(quote) in _norm(text)
        out[key] = _field(key, "", value, quote, "model", verified)
    return out, ""


def _check(level: str, title: str, detail: str, rule: str) -> dict:
    return {"level": level, "title": title, "detail": detail, "rule": rule}


def _checks(text: str) -> list[dict]:
    """确定性要素核对：能算的用规则，缺必备条款的按条列出。"""
    t = (text or "").replace(" ", "")
    out: list[dict] = []

    ev = evaluate_probation(text)
    if ev["exceeded"] is True:
        out.append(_check("高", "试用期超过法定上限", ev["verdict"], "《劳动合同法》第十九条"))
    elif ev["exceeded"] is False:
        out.append(_check("通过", "试用期上限核对", ev["verdict"], "《劳动合同法》第十九条"))

    wv = evaluate_probation_wage(text)
    if wv["below"] is True:
        out.append(_check(
            "高", "试用期工资低于法定下限", wv["verdict"], "《劳动合同法》第二十条",
        ))
    elif wv["below"] is False:
        out.append(_check(
            "通过", "试用期工资下限核对", wv["verdict"], "《劳动合同法》第二十条",
        ))

    if "竞业" in t and not any(k in t for k in ("经济补偿", "竞业补偿", "补偿金")):
        out.append(_check(
            "中", "竞业限制未约定经济补偿",
            "合同约定了竞业限制，但未见经济补偿约定。劳动者履行竞业义务后可主张按法定标准支付补偿，"
            "建议写明补偿标准与支付方式。",
            "《劳动合同法》第二十三条",
        ))

    if "违约金" in t and not any(k in t for k in ("服务期", "培训")):
        out.append(_check(
            "高", "约定由劳动者承担违约金",
            "除服务期和竞业限制两种法定情形外，用人单位不得与劳动者约定由劳动者承担违约金，该约定通常无效。",
            "《劳动合同法》第二十五条",
        ))

    if re.search(r"(自愿)?放弃(缴纳)?(社会)?保险|不(缴纳|办理|参加)(社会)?保险|社保.{0,4}折现", t):
        out.append(_check(
            "高", "约定放弃社会保险",
            "缴纳社会保险是法定义务，约定放弃或折现的条款无效；劳动者仍可要求补缴，企业还可能被追缴并承担滞纳金。",
            "《社会保险法》第五十八条",
        ))

    required = [
        ("工作地点", ("工作地点", "工作地址", "工作场所"), "低"),
        ("劳动报酬", ("工资", "劳动报酬", "薪酬"), "中"),
        ("社会保险", ("社会保险", "社保", "五险"), "中"),
        ("工作时间", ("工作时间", "工时", "每周工作", "每日工作"), "低"),
    ]
    for label, keys, level in required:
        if not any(k in t for k in keys):
            out.append(_check(
                level, f"未识别到{label}",
                f"合同正文中未找到关于{label}的明确约定，属于《劳动合同法》第十七条规定的必备条款，"
                "建议在签约前补充完整。",
                "《劳动合同法》第十七条",
            ))

    if not any(k in t for k in ("盖章", "公章", "签字", "签名", "签章")):
        out.append(_check(
            "低", "未识别到签章信息",
            "未在文本中识别到双方签字、盖章或签署日期。请核对原件是否已由双方签署并各自留存。",
            "《劳动合同法》第十六条",
        ))

    order = {"高": 0, "中": 1, "低": 2, "通过": 3}
    out.sort(key=lambda c: order.get(c["level"], 9))
    return out


def extract_contract_facts(text: str) -> dict:
    """返回 {fields, checks, summary, extract_ok, note}。

    规则字段永远可用；模型字段失败时 extract_ok=False，前端据此提示
    「语义要素未抽取成功，仅展示规则可核验部分」，而不是伪造完整结果。
    """
    rule_fields = _rule_fields(text)
    model_map, err = _model_fields(text)

    fields = []
    for key, label in FIELD_LABELS:
        hit = next((f for f in rule_fields if f["key"] == key), None)
        if hit:
            hit["label"] = label
            fields.append(hit)
        elif key in model_map:
            f = model_map[key]
            f["label"] = label
            fields.append(f)
        else:
            fields.append(_field(key, label, ""))

    checks = _checks(text)
    found = sum(bool(f["value"]) for f in fields)
    verified = sum(f["verified"] is True for f in fields if f["value"])
    summary = {
        "total": len(fields),
        "found": found,
        "verified": verified,
        "missing": len(fields) - found,
        "high": sum(c["level"] == "高" for c in checks),
        "mid": sum(c["level"] == "中" for c in checks),
        "low": sum(c["level"] == "低" for c in checks),
    }
    note = ""
    if err:
        note = f"语义要素抽取失败（{err}），以上仅展示规则可核验部分。"
    elif len(text) > MAX_FACT_CHARS:
        note = f"合同较长，语义要素仅基于前 {MAX_FACT_CHARS} 字抽取；期限与工资仍按全文计算。"

    return {
        "fields": fields,
        "checks": checks,
        "summary": summary,
        "extract_ok": not err,
        "note": note,
    }
