"""案件分析编排：把一段事实变成可核验的案件档案。

流程
----
用户叙述
  → 事实抽取（正则兜底 + 模型 JSON 抽取 + 调用方显式事实）
  → 派生事实（入职/离职日期折算工龄、合同期限折算月数等）
  → 焦点召回（触发词 + 模型闭集分类）
  → 按 IssueSpec 实例化要件、证据、期限
  → 金额计算（只调用 compensation.calc_compensation）
  → 缺失事实清单 + 下一步追问

边界
----
- 模型只做「抽取」和「分类」，不下法律结论、不算金额。
- 事实必须带出处；模型给出但原文找不到的值标记 verified=False，并进入警告。
- 缺事实就显示缺口，不用默认值把案件「补完整」。
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from src.case_model import (
    Amount,
    ArticleRef,
    AuditEntry,
    Case,
    Deadline,
    DeadlineStatus,
    Element,
    ElementStatus,
    Event,
    Evidence,
    EvidenceStatus,
    Fact,
    FactStatus,
    Issue,
    IssueStatus,
    Jurisdiction,
    Provenance,
)
from src.compensation import calc_compensation
from src.deadlines import RULES, compute, medical_period_months
from src.fact_slots import extract_slots
from src.issue_taxonomy import ARB, ISSUES, JI1, IssueSpec, match_issues
from src.llm import chat
from src.termination import (
    classify_termination,
    is_legal_no_compensation,
    termination_type_label,
)

# ---------- 事实目录 ----------

FACT_LABELS: dict[str, str] = {
    "actual_management": "实际用工管理情况",
    "annual_leave_days": "应休年假天数",
    "annual_leave_taken": "已休年假天数",
    "breach": "违约或违反约定情况",
    "change_content": "调岗降薪或变更内容",
    "company_years": "本单位工作年限",
    "consent": "是否协商一致",
    "continue_performance": "是否要求继续履行合同",
    "contract_social": "合同与社保情况",
    "contract_term": "合同期限",
    "contract_months": "合同期限（月）",
    "daily_hours": "每日工作小时数",
    "democratic_process": "制度是否经民主程序",
    "deposit_amount": "押金或财物金额",
    "deposit_type": "押金或财物类型",
    "dispatch_agreement": "劳务派遣协议情况",
    "employee_fault": "劳动者是否有故意或重大过失",
    "employee_notice": "劳动者是否知悉制度",
    "employer_location": "用人单位所在地",
    "employment_management": "劳动管理情况",
    "employment_start": "入职日期",
    "forced_resignation": "是否被迫解除",
    "high_wage": "是否属于高薪（三倍封顶）",
    "illegal_penalty": "是否约定违法违约金",
    "injury_grade": "工伤伤残等级",
    "injury_recognition": "工伤认定情况",
    "insurance_status": "是否参加工伤保险",
    "interruption": "时效中断事由",
    "knowledge_date": "知道或应当知道权利被侵害日期",
    "leave_year": "年假年度",
    "leave_days": "未休年假天数",
    "local_avg_wage": "当地上年度职工月平均工资",
    "local_min_wage": "当地最低工资标准",
    "loss": "损失情况",
    "maternity_leave_days": "产假天数",
    "medical_condition": "病情或伤情",
    "medical_period": "医疗期",
    "monthly_wage": "月工资",
    "non_compete_agreement": "竞业限制约定",
    "non_compete_breach": "竞业限制违约行为",
    "non_compete_compensation": "竞业限制补偿支付情况",
    "non_compete_months": "竞业限制补偿月数",
    "objection": "劳动者是否提出异议",
    "overtime_legal_hours": "法定节假日加班小时数",
    "overtime_normal_hours": "工作日加班小时数",
    "hrs_normal": "工作日加班小时数",
    "hrs_rest": "休息日加班小时数",
    "hrs_legal": "法定节假日加班小时数",
    "overtime_paid": "加班费支付情况",
    "overtime_rest_hours": "休息日加班小时数",
    "paid_amount": "已付工资金额",
    "pay_cycle": "工资结算支付周期",
    "payment": "报酬支付情况",
    "performance_place": "劳动合同履行地",
    "position": "岗位",
    "position_scope": "岗位性质",
    "pregnancy_status": "孕期、产期或哺乳期情况",
    "probation": "是否约定试用期",
    "probation_months": "约定试用期月数",
    "probation_performed": "实际履行试用期情况",
    "probation_served_months": "实际履行试用期月数",
    "probation_wage": "试用期工资",
    "publicity": "制度是否公示或告知",
    "reasonableness": "变更是否合理",
    "reassignment": "是否另行安排工作",
    "region": "地区",
    "region_min_wage": "当地最低工资标准",
    "registration_place": "用人单位注册地",
    "regular_wage": "试用期满月工资",
    "rule_content": "规章制度内容",
    "rules_exist": "是否存在规章制度",
    "service_remaining": "尚未履行的服务期",
    "service_remaining_months": "尚未履行的服务期月数",
    "service_term": "服务期",
    "service_months": "服务期总月数",
    "social_insurance_place": "社保缴纳地",
    "social_insurance_status": "社保缴纳情况",
    "special_protection": "是否处于三期、医疗期或工伤等特殊保护",
    "statutory_ground": "是否存在第38条情形",
    "suspension": "时效中止事由",
    "termination_certificate": "离职证明出具情况",
    "termination_date": "解除或终止日期",
    "termination_reason": "解除理由",
    "termination_type": "解除或终止类型",
    "total_work_years": "累计工作年限",
    "training_cost": "专项培训费用",
    "transfer_done": "档案和社保转移情况",
    "unpaid_amount": "欠付工资金额",
    "unpaid_period": "欠付工资期间",
    "unsigned_months": "未签书面合同月数",
    "wage_arrears": "是否存在欠薪",
    "weekly_hours": "每周工作小时数",
    "work_content": "工作内容",
    "work_hours": "工作时间",
    "work_hours_system": "工时制度",
    "work_injury_date": "工伤事故发生日期",
    "work_years": "本单位工作年限",
    "written_contract": "是否签订书面劳动合同",
    "written_form": "是否采用书面形式",
    "written_notice": "是否书面通知",
    "advance_notice": "是否未提前30日通知",
    "unfixed_term": "是否无固定期限合同",
    "sick_leave_start": "停工留薪期开始日期",
    "award_received_date": "收到仲裁裁决书日期",
    "non_compete_start": "竞业限制起算日期",
    "non_compete_compensation_due_date": "竞业补偿应支付日期",
    "min_wage_months": "低于最低工资的月数",
}

FACT_UNITS: dict[str, str] = {
    "monthly_wage": "元/月", "local_avg_wage": "元/月", "local_min_wage": "元/月",
    "region_min_wage": "元/月", "regular_wage": "元/月", "probation_wage": "元/月",
    "unpaid_amount": "元", "paid_amount": "元", "deposit_amount": "元", "training_cost": "元",
    "work_years": "年", "company_years": "年", "total_work_years": "年",
    "contract_months": "月", "probation_months": "月", "probation_served_months": "月",
    "unsigned_months": "月", "non_compete_months": "月", "min_wage_months": "月",
    "service_months": "月", "service_remaining_months": "月",
    "annual_leave_days": "天", "annual_leave_taken": "天", "maternity_leave_days": "天",
    "leave_days": "天", "medical_period": "月",
    "overtime_normal_hours": "小时", "overtime_rest_hours": "小时", "overtime_legal_hours": "小时",
    "hrs_normal": "小时", "hrs_rest": "小时", "hrs_legal": "小时",
    "daily_hours": "小时", "weekly_hours": "小时",
    "injury_grade": "级",
}

DATE_FACTS = {
    "employment_start", "termination_date", "work_injury_date", "knowledge_date",
    "sick_leave_start", "award_received_date", "non_compete_start",
    "non_compete_compensation_due_date",
}
MONEY_FACTS = {
    "monthly_wage", "local_avg_wage", "local_min_wage", "region_min_wage",
    "regular_wage", "probation_wage", "unpaid_amount", "paid_amount",
    "deposit_amount", "training_cost",
}
YEAR_FACTS = {"work_years", "company_years", "total_work_years", "service_remaining"}
MONTH_FACTS = {
    "contract_months", "probation_months", "probation_served_months", "unsigned_months",
    "non_compete_months", "min_wage_months", "service_months", "service_remaining_months",
    "medical_period",
}
DAY_FACTS = {"annual_leave_days", "annual_leave_taken", "maternity_leave_days", "leave_days"}
HOUR_FACTS = {
    "overtime_normal_hours", "overtime_rest_hours", "overtime_legal_hours",
    "hrs_normal", "hrs_rest", "hrs_legal", "daily_hours", "weekly_hours",
}
BOOL_FACTS = {
    "continue_performance", "forced_resignation", "written_contract", "written_notice",
    "written_form", "special_protection", "high_wage", "employee_fault", "pregnancy_status",
    "probation", "probation_performed", "rules_exist", "democratic_process", "publicity",
    "employee_notice", "consent", "objection", "non_compete_agreement", "non_compete_breach",
    "payment", "actual_management", "unfixed_term", "advance_notice", "illegal_penalty",
    "wage_arrears", "interruption", "suspension", "loss", "transfer_done", "termination_certificate",
    "injury_recognition", "reassignment", "reasonableness",
}

BASE_FACT_KEYS = (
    "employment_start", "termination_date", "monthly_wage", "work_years", "region",
    "contract_term", "written_contract", "termination_reason", "written_notice",
    "social_insurance_status", "special_protection", "continue_performance",
)

CALC_FACT_KEYS = (
    "monthly_wage", "work_years", "local_avg_wage", "advance_notice", "unsigned_months",
    "leave_days", "hrs_normal", "hrs_rest", "hrs_legal", "injury_grade",
    "contract_months", "unfixed_term", "probation_months", "probation_served_months",
    "regular_wage", "unpaid_amount", "unpaid_months", "non_compete_months",
    "local_min_wage", "training_cost", "service_months", "service_remaining_months",
    "deposit_amount", "min_wage_months",
)

DEADLINE_BASE_FACTS = {
    "arbitration_1y": ("knowledge_date", "termination_date"),
    "arbitration_wage_termination_1y": ("termination_date",),
    "injury_recognition_employer_30d": ("work_injury_date",),
    "injury_recognition_employee_1y": ("work_injury_date",),
    "sick_leave_12m": ("sick_leave_start", "work_injury_date"),
    "suit_after_award_15d": ("award_received_date",),
    "non_compete_term_2y": ("non_compete_start", "termination_date"),
    "non_compete_nonpayment_3m": ("non_compete_compensation_due_date", "termination_date"),
    "termination_transfer_15d": ("termination_date",),
}

QUESTION_OVERRIDES = {
    "employment_start": "请问您的入职日期是哪一天？",
    "termination_date": "请问解除或终止劳动合同是哪一天？",
    "monthly_wage": "请问离职前十二个月的平均工资是多少？",
    "work_years": "请问您在本单位工作了多久？",
    "written_contract": "请问您和单位签过书面劳动合同吗？",
    "social_insurance_status": "请问单位有没有为您缴纳社保？",
    "termination_reason": "单位当时给出的解除理由是什么？",
    "probation_months": "合同约定的试用期是几个月？",
    "contract_term": "这份合同是几年期的？还是无固定期限？",
    "injury_grade": "工伤劳动能力鉴定是几级？",
    "local_min_wage": "请问劳动合同履行地是哪个城市？当地最低工资是多少？",
}


@dataclass
class CaseAnalysisResult:
    case: Case
    matched_issues: list[str] = field(default_factory=list)
    missing_facts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    next_questions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case": self.case.to_dict(),
            "matched_issues": self.matched_issues,
            "missing_facts": self.missing_facts,
            "warnings": self.warnings,
            "next_questions": self.next_questions,
        }


# ---------- 值归一化 ----------

def _to_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).replace(",", "").replace("，", "").strip()
    if not s:
        return None
    mult = 1.0
    if "万" in s:
        mult = 10000.0
    elif "千" in s or "k" in s.lower():
        mult = 1000.0
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) * mult if m else None


def _to_date_value(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    m = re.search(r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _to_years(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    s = str(value)
    years = re.search(r"(\d+(?:\.\d+)?)\s*年", s)
    months = re.search(r"(\d+(?:\.\d+)?)\s*个?月", s)
    if years or months:
        total = (float(years.group(1)) if years else 0.0) + (float(months.group(1)) / 12 if months else 0.0)
        return round(total, 4)
    return _to_number(s)


def _to_months(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    s = str(value)
    years = re.search(r"(\d+(?:\.\d+)?)\s*年", s)
    months = re.search(r"(\d+(?:\.\d+)?)\s*个?月", s)
    if years or months:
        return (float(years.group(1)) * 12 if years else 0.0) + (float(months.group(1)) if months else 0.0)
    return _to_number(s)


def _to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("是", "有", "已", "对", "true", "yes", "y", "1", "已签", "已缴", "已支付"):
        return True
    if s in ("否", "没有", "未", "无", "不", "false", "no", "n", "0", "未签", "未缴", "未支付"):
        return False
    return None


def _normalize_fact_value(key: str, value: Any) -> Any:
    if value is None:
        return None
    if key in DATE_FACTS:
        return _to_date_value(value)
    if key in MONEY_FACTS:
        return _to_number(value)
    if key in YEAR_FACTS:
        return _to_years(value)
    if key in MONTH_FACTS:
        return _to_months(value)
    if key in DAY_FACTS or key in HOUR_FACTS:
        return _to_number(value)
    if key == "injury_grade":
        n = _to_number(value)
        return int(n) if n is not None else None
    if key in BOOL_FACTS:
        return _to_bool(value)
    s = str(value).strip()
    return s or None


def _has(facts: dict[str, Fact], key: str) -> bool:
    f = facts.get(key)
    if f is None or f.value is None:
        return False
    return not (isinstance(f.value, str) and not f.value.strip())


def _fact_date(facts: dict[str, Fact], key: str) -> date | None:
    if not _has(facts, key):
        return None
    return _to_date_value(facts[key].value)


def _label(key: str) -> str:
    return FACT_LABELS.get(key, key)


def _unit(key: str) -> str:
    return FACT_UNITS.get(key, "")


def _set_fact(
    case: Case,
    key: str,
    value: Any,
    *,
    source: str = "user",
    quote: str = "",
    status: FactStatus = FactStatus.STATED,
    verified: bool | None = None,
) -> None:
    norm = _normalize_fact_value(key, value)
    if norm is None or (isinstance(norm, str) and not norm.strip()):
        return
    case.facts[key] = Fact(
        key=key,
        label=_label(key),
        value=norm,
        unit=_unit(key),
        status=status,
        provenance=Provenance(source=source, quote=quote, verified=verified),
    )


# ---------- 事实抽取 ----------

def _parse_json(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return {}
        try:
            data = json.loads(m.group(0))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}


def _fact_prompt_lines(keys: list[str]) -> str:
    lines = []
    for key in keys:
        unit = _unit(key)
        suffix = f"，单位：{unit}" if unit else ""
        lines.append(f"- {key}：{_label(key)}{suffix}")
    return "\n".join(lines)


def _extract_facts_llm(text: str, keys: list[str]) -> tuple[dict[str, dict], str | None]:
    if not text.strip() or not keys:
        return {}, None
    messages = [
        {
            "role": "system",
            "content": (
                "你是劳动法案件事实抽取器。只抽取用户明确陈述的事实，不推断、不补全、不评价。"
                "返回 json：{\"facts\": {\"字段名\": {\"value\": 值, \"quote\": \"原文片段\"}}}。"
                "没有提到的字段不要输出。日期用 YYYY-MM-DD；金额用元；年限用年；月数用月；"
                "是否类用 true/false。quote 必须来自用户原文。"
            ),
        },
        {
            "role": "user",
            "content": f"可选字段：\n{_fact_prompt_lines(keys)}\n\n用户叙述：\n{text}",
        },
    ]
    try:
        raw = chat(messages, temperature=0, json_mode=True)
    except Exception as e:  # noqa: BLE001
        return {}, f"事实抽取模型调用失败：{e}"
    data = _parse_json(raw)
    facts = data.get("facts")
    return (facts if isinstance(facts, dict) else {}), None


def _classify_issues_llm(text: str) -> tuple[list[str], str | None]:
    if not text.strip():
        return [], None
    issue_lines = "\n".join(f"- {k}：{v.label}" for k, v in ISSUES.items())
    messages = [
        {
            "role": "system",
            "content": (
                "你是劳动争议焦点分类器。只能从给定闭集中选择，不得发明新的焦点。"
                "返回 json：{\"issues\": [\"key\", ...]}，按可能性从高到低，最多 5 个。"
                "如果叙述没有明确争议，返回空数组。"
            ),
        },
        {
            "role": "user",
            "content": f"可选焦点：\n{issue_lines}\n\n用户叙述：\n{text}",
        },
    ]
    try:
        raw = chat(messages, temperature=0, json_mode=True)
    except Exception as e:  # noqa: BLE001
        return [], f"焦点分类模型调用失败：{e}"
    data = _parse_json(raw)
    items = data.get("issues")
    if not isinstance(items, list):
        return [], None
    return [str(k) for k in items if str(k) in ISSUES][:5], None


def _quote_in_text(quote: str, text: str) -> bool:
    q = re.sub(r"\s+", "", quote or "")
    t = re.sub(r"\s+", "", text or "")
    return bool(q) and q in t


# 单位单方解除/终止动词（不含「辞职/离职」，那是劳动者主动，归被迫解除路径）。
_TERMINATION_VERB_RE = re.compile(r"(?:辞退|开除|解雇|解除|终止|裁员)")


def _extract_termination_reason(text: str) -> tuple[str, str] | None:
    """从叙述中抽取解除理由的上下文窗口，供场景分类器使用；抽不到返回 None。

    做法：找到第一个解除动词，截取它前后各一段（不跨标点）作为理由窗口，
    让 classify_termination 在窗口里匹配关键词。窗口是原文的真子串，所以
    verified=True 成立——不凭空生成理由。没有解除动词时返回 None，避免给
    纯欠薪/未签合同案件硬塞一个解除理由。
    """
    t = text or ""
    m = _TERMINATION_VERB_RE.search(t)
    if not m:
        return None
    start, end = m.start(), m.end()
    # 向左扩到最近的句读标点，最多 16 字；向右扩到句读标点，最多 6 字
    left = t[max(0, start - 16):start]
    right = t[end:end + 6]
    left = re.split(r"[，。；！？\n]", left)[-1]
    right = re.split(r"[，。；！？\n]", right)[0]
    window = (left + m.group(0) + right).strip()
    window = re.sub(r"\s+", "", window)
    if len(window) < 2:
        return None
    return window, window


def _merge_regex_facts(case: Case, text: str) -> None:
    try:
        slots = extract_slots(text or "")
    except Exception:  # noqa: BLE001
        return
    mapping = {
        "start_date": "employment_start",
        "separation_date": "termination_date",
        "no_notice": "advance_notice",
    }
    for key, item in slots.items():
        target = mapping.get(key, key)
        _set_fact(
            case, target, item.get("value"),
            source="rule", quote=item.get("evidence", ""),
            status=FactStatus.STATED, verified=True,
        )

    # 解除理由用于路由金额场景；只在尚未由显式事实/模型给出时用正则兜底，
    # 且理由片段必须来自原文（verified=True），不凭空生成。
    if "termination_reason" not in case.facts:
        extracted = _extract_termination_reason(text or "")
        if extracted:
            reason, quote = extracted
            _set_fact(
                case, "termination_reason", reason,
                source="rule", quote=quote,
                status=FactStatus.STATED, verified=True,
            )


def _merge_llm_facts(case: Case, text: str, raw: dict[str, dict], keys: list[str]) -> None:
    allowed = set(keys)
    for key, item in raw.items():
        if key not in allowed or not isinstance(item, dict):
            continue
        value = item.get("value")
        quote = str(item.get("quote") or "")
        norm = _normalize_fact_value(key, value)
        if norm is None:
            continue
        verified = _quote_in_text(quote, text)
        _set_fact(
            case, key, norm, source="model", quote=quote,
            status=FactStatus.STATED, verified=verified,
        )


def _derive_facts(case: Case, needed_keys: set[str] | None = None) -> None:
    facts = case.facts
    # 日期折算工龄
    if not _has(facts, "work_years"):
        start, end = _fact_date(facts, "employment_start"), _fact_date(facts, "termination_date")
        if start and end and end > start:
            _set_fact(
                case, "work_years", round((end - start).days / 365.25, 2),
                source="rule", quote=f"{start.isoformat()} 至 {end.isoformat()}",
                status=FactStatus.DERIVED,
            )
    # 合同期限/无固定期限
    if _has(facts, "contract_term"):
        term = facts["contract_term"].value
        text = str(term)
        if "无固定" in text:
            _set_fact(case, "unfixed_term", True, source="rule", status=FactStatus.DERIVED)
        elif not _has(facts, "contract_months"):
            months = _to_months(term)
            if months:
                _set_fact(case, "contract_months", months, source="rule", status=FactStatus.DERIVED)
    # 试用期实际履行
    if not _has(facts, "probation_served_months") and _has(facts, "probation_performed"):
        performed = facts["probation_performed"].value
        if isinstance(performed, bool):
            if performed and _has(facts, "probation_months"):
                _set_fact(case, "probation_served_months", facts["probation_months"].value,
                          source="rule", status=FactStatus.DERIVED)
        elif performed:
            _set_fact(case, "probation_served_months", performed,
                      source="rule", status=FactStatus.DERIVED)
    # 服务期
    if not _has(facts, "service_months") and _has(facts, "service_term"):
        months = _to_months(facts["service_term"].value)
        if months:
            _set_fact(case, "service_months", months, source="rule", status=FactStatus.DERIVED)
    if not _has(facts, "service_remaining_months") and _has(facts, "service_remaining"):
        months = _to_months(facts["service_remaining"].value)
        if months is not None:
            _set_fact(case, "service_remaining_months", months, source="rule", status=FactStatus.DERIVED)
    # 最低工资别名（两个方向都补齐，焦点用 region_min_wage，计算器用 local_min_wage）
    if not _has(facts, "local_min_wage") and _has(facts, "region_min_wage"):
        _set_fact(case, "local_min_wage", facts["region_min_wage"].value,
                  source="rule", status=FactStatus.DERIVED)
    if not _has(facts, "region_min_wage") and _has(facts, "local_min_wage"):
        _set_fact(case, "region_min_wage", facts["local_min_wage"].value,
                  source="rule", status=FactStatus.DERIVED)
    # 书面通知与代通知金
    if not _has(facts, "advance_notice") and _has(facts, "written_notice"):
        notice = facts["written_notice"].value
        if isinstance(notice, bool):
            _set_fact(case, "advance_notice", not notice, source="rule", status=FactStatus.DERIVED)
    # 解除类型：已从用户原话判定出具体情形时，落成事实，避免重复追问。
    # 只在本案确实涉及 severance 焦点时才派生，且不覆盖用户/模型给出的事实。
    if (
        needed_keys
        and "termination_type" in needed_keys
        and not _has(facts, "termination_type")
        and _has(facts, "termination_reason")
    ):
        reason_text = str(facts["termination_reason"].value)
        type_label = termination_type_label(reason_text)
        if type_label:
            _set_fact(
                case, "termination_type", type_label,
                source="rule", quote=f"按你陈述的解除理由：{reason_text}",
                status=FactStatus.DERIVED,
            )
    # 医疗期：只在本案确实涉及医疗期焦点时派生，避免给无关案件塞事实
    if needed_keys and "medical_period" in needed_keys and not _has(facts, "medical_period"):
        total_years = facts["total_work_years"].value if _has(facts, "total_work_years") else None
        company_years = (
            facts["company_years"].value if _has(facts, "company_years")
            else (facts["work_years"].value if _has(facts, "work_years") else None)
        )
        if total_years is not None and company_years is not None:
            months = medical_period_months(float(total_years), float(company_years))
            _set_fact(
                case, "medical_period", months, source="rule", status=FactStatus.DERIVED,
                quote=f"累计工龄{total_years:g}年、本单位{company_years:g}年",
            )


_EVENT_LABELS = {
    "employment_start": "入职",
    "work_injury_date": "工伤事故发生",
    "sick_leave_start": "停工留薪期开始",
    "termination_date": "解除/终止劳动合同",
    "award_received_date": "收到仲裁裁决书",
    "non_compete_start": "竞业限制起算",
    "non_compete_compensation_due_date": "竞业补偿应支付",
}


def _derive_events(case: Case) -> None:
    """把关键日期事实抽成时间线；只搬运已有事实，不新增日期。"""
    for key, label in _EVENT_LABELS.items():
        d = _fact_date(case.facts, key)
        if d is None:
            continue
        if any(e.label == label and e.date == d for e in case.events):
            continue
        fact = case.facts[key]
        case.events.append(Event(
            event_id=f"evt_{uuid.uuid4().hex[:8]}",
            date=d,
            label=label,
            description=fact.label,
            provenance=fact.provenance,
        ))
    case.events.sort(key=lambda e: (e.date or date.max))


# ---------- 期限/金额 ----------

def _deadline_base(facts: dict[str, Fact], rule_key: str) -> tuple[str, date] | None:
    for key in DEADLINE_BASE_FACTS.get(rule_key, ()):
        d = _fact_date(facts, key)
        if d:
            return key, d
    return None


def _instantiate_deadline(rule_key: str, facts: dict[str, Fact], as_of: date | None, case_id: str) -> Deadline:
    rule = RULES.get(rule_key)
    if rule is None:
        return Deadline(
            deadline_id=f"dl_{uuid.uuid4().hex[:8]}", rule_key=rule_key,
            label=rule_key, status=DeadlineStatus.UNKNOWN, note="未找到期限规则",
        )
    base = _deadline_base(facts, rule_key)
    if base is None:
        return Deadline(
            deadline_id=f"dl_{uuid.uuid4().hex[:8]}", rule_key=rule_key, label=rule.label,
            base_event=rule.base_event, duration=rule.duration, unit=rule.unit,
            status=DeadlineStatus.UNKNOWN, articles=list(rule.articles),
            note=f"缺少起算日：{rule.base_event}；请补充对应日期后再算。",
        )
    base_key, base_date = base
    result = compute(rule_key, base_date, as_of=as_of)
    return Deadline(
        deadline_id=f"dl_{uuid.uuid4().hex[:8]}", rule_key=rule_key, label=result.label,
        base_event=f"{result.base_event}（{_label(base_key)}）", base_date=result.base_date,
        duration=rule.duration, unit=rule.unit, due_date=result.due_date,
        status=result.status, days_left=result.days_left,
        articles=list(result.articles), note=result.note,
    )


def _calc_required_facts(scenario: str | None) -> set[str]:
    """金额计算真正必需的事实；与「要件事实」分开，避免把可选事实算成缺口。"""
    mapping = {
        "illegal": {"monthly_wage", "work_years"},
        "maternity": {"monthly_wage", "work_years"},
        "negotiate": {"monthly_wage", "work_years"},
        "layoff": {"monthly_wage", "work_years"},
        "incompetent": {"monthly_wage", "work_years"},
        "objective": {"monthly_wage", "work_years"},
        "medical": {"monthly_wage", "work_years"},
        # 第 39 条合法解除无补偿：仍需工资与工龄，用于在 breakdown 里给出
        # 「若违法解除则 2N」的对照金额，否则只能给一个光秃秃的 0。
        "probation_fail": {"monthly_wage", "work_years"},
        "serious_violation": {"monthly_wage", "work_years"},
        "double_wage": {"monthly_wage", "unsigned_months"},
        "annual_leave": {"monthly_wage", "leave_days"},
        "overtime": {"monthly_wage"},
        "work_injury": {"monthly_wage", "injury_grade"},
        "probation_compensation": {"probation_months"},
        "non_compete_compensation": {"monthly_wage"},
        "service_period_penalty": {"training_cost", "service_months", "service_remaining_months"},
        "refund": {"deposit_amount"},
        "minimum_wage": {"monthly_wage", "local_min_wage", "min_wage_months"},
    }
    return set(mapping.get(scenario or "", set()))


def _required_fact_keys(spec: IssueSpec) -> set[str]:
    """必需要件事实 + 金额必需事实；可选要件的事实不算缺口。"""
    required = {k for e in spec.elements if e.required for k in e.fact_keys}
    calc = _calc_required_facts(spec.calc_scenario)
    optional = {k for e in spec.elements if not e.required for k in e.fact_keys}
    required |= calc
    required -= (optional - calc)
    return required or set(spec.required_facts)


def _calc_ready(scenario: str | None, facts: dict[str, Fact]) -> bool:
    if not scenario:
        return False
    has = lambda k: _has(facts, k)  # noqa: E731
    if scenario in ("illegal", "maternity", "negotiate", "layoff", "incompetent", "objective",
                    "medical", "probation_fail", "serious_violation"):
        return has("monthly_wage") and has("work_years")
    if scenario == "double_wage":
        return has("monthly_wage") and has("unsigned_months")
    if scenario == "annual_leave":
        return has("monthly_wage") and has("leave_days")
    if scenario == "overtime":
        return has("monthly_wage") and any(has(k) for k in ("hrs_normal", "hrs_rest", "hrs_legal"))
    if scenario == "work_injury":
        return has("monthly_wage") and has("injury_grade")
    if scenario == "probation_compensation":
        return (
            has("probation_months")
            and (has("contract_months") or has("unfixed_term"))
            and (has("regular_wage") or has("monthly_wage"))
        )
    if scenario == "wage_arrears":
        return has("unpaid_amount") or (has("unpaid_months") and has("monthly_wage"))
    if scenario == "non_compete_compensation":
        return has("monthly_wage")
    if scenario == "service_period_penalty":
        return has("training_cost") and has("service_months") and has("service_remaining_months")
    if scenario == "refund":
        return has("deposit_amount")
    if scenario == "minimum_wage":
        return has("monthly_wage") and has("local_min_wage") and has("min_wage_months")
    return False


def _calc_kwargs(facts: dict[str, Fact]) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    for key in CALC_FACT_KEYS:
        if _has(facts, key):
            kwargs[key] = facts[key].value
    # 竞业补偿未给月数时按 1 个月展示月标准，由调用方决定是否累计
    if "non_compete_months" not in kwargs and "non_compete_compensation" in facts:
        kwargs["non_compete_months"] = 1.0
    return kwargs


# 这些焦点的金额场景不由 IssueSpec 写死，而是按用户陈述的解除理由动态选择：
# severance 要在 negotiate / incompetent / objective / layoff / probation_fail /
# serious_violation 之间路由，否则不能胜任、经济性裁员、严重违纪等已实现的
# 计算器永远不会被触发。
DYNAMIC_SCENARIO_ISSUES = frozenset({"severance"})


def _resolve_scenario(spec: IssueSpec, facts: dict[str, Fact]) -> str | None:
    """决定本焦点用哪个 compensation 场景；非动态焦点直接用 spec.calc_scenario。"""
    if spec.key not in DYNAMIC_SCENARIO_ISSUES:
        return spec.calc_scenario
    reason = facts.get("termination_reason")
    reason_text = str(reason.value) if reason is not None else ""
    return classify_termination(reason_text, default=spec.calc_scenario or "negotiate")


def _instantiate_amount(spec: IssueSpec, facts: dict[str, Fact], issue_id: str) -> tuple[Amount | None, str | None]:
    scenario = _resolve_scenario(spec, facts)
    if not _calc_ready(scenario, facts):
        return None, None
    kwargs = _calc_kwargs(facts)
    try:
        result = calc_compensation(scenario=scenario, **kwargs)
    except (ValueError, TypeError) as e:
        return None, f"{spec.label}金额未计算：{e}"
    amount = Amount(
        amount_id=f"amt_{uuid.uuid4().hex[:8]}",
        scenario=scenario or "",
        label=result.get("label", spec.label),
        inputs={k: v for k, v in kwargs.items()},
        result=result.get("amount"),
        formula=result.get("formula", ""),
        breakdown=list(result.get("breakdown") or []),
        articles=list(spec.articles),
        status="estimated",
        note=result.get("note", ""),
    )
    warning = None
    if scenario == "non_compete_compensation" and not _has(facts, "non_compete_months"):
        warning = "竞业限制补偿按月计算，未提供补偿月数，金额按 1 个月展示。"
    return amount, warning


# ---------- 焦点实例化 ----------

def _element_status(es_fact_keys: tuple[str, ...], facts: dict[str, Fact], required: bool) -> ElementStatus:
    if not es_fact_keys:
        return ElementStatus.UNKNOWN
    present = [k for k in es_fact_keys if _has(facts, k)]
    if len(present) == len(es_fact_keys):
        return ElementStatus.SATISFIED
    if present:
        return ElementStatus.UNKNOWN
    return ElementStatus.MISSING if required else ElementStatus.UNKNOWN


def _instantiate_issue(
    spec: IssueSpec,
    case: Case,
    *,
    evidence_status: dict[str, str],
    as_of: date | None,
    case_id: str,
) -> tuple[Issue, list[Deadline], Amount | None, list[str]]:
    facts = case.facts
    warnings: list[str] = []
    required_keys = _required_fact_keys(spec)
    # 缺口按要件声明顺序输出，保证追问顺序稳定
    ordered_keys = [k for k in spec.required_facts if k in required_keys]
    ordered_keys += [k for k in sorted(required_keys) if k not in ordered_keys]
    missing = [k for k in ordered_keys if not _has(facts, k)]

    elements: list[Element] = []
    for es in spec.elements:
        status = _element_status(es.fact_keys, facts, es.required)
        missing_keys = [k for k in es.fact_keys if not _has(facts, k)]
        if status == ElementStatus.SATISFIED:
            finding = "事实已具备"
        elif status == ElementStatus.MISSING:
            finding = "缺少事实：" + "、".join(_label(k) for k in missing_keys)
        else:
            finding = "部分事实已具备，待补充"
        elements.append(Element(
            key=es.key, label=es.label, required=es.required, status=status,
            burden=es.burden, fact_keys=list(es.fact_keys), evidence_keys=list(es.evidence_keys),
            finding=finding, note=es.note,
        ))

    evidence: list[Evidence] = []
    for vs in spec.evidence:
        raw_status = evidence_status.get(vs.key, "missing")
        try:
            ev_status = EvidenceStatus(raw_status)
        except ValueError:
            ev_status = EvidenceStatus.MISSING
        evidence.append(Evidence(
            key=vs.key, label=vs.label, kind=vs.kind, status=ev_status,
            proves=list(vs.proves), note=vs.note,
        ))

    amount, amount_warning = _instantiate_amount(spec, facts, spec.key)
    if amount_warning:
        warnings.append(amount_warning)

    # 合法解除（第 39 条：严重违纪 / 试用期不符合录用条件）不构成违法解除：
    # 抑制 2N 金额并把焦点标为不适用，避免策略层把 2N 当成主方案误导用户。
    # 是否真的合法仍取决于单位能否举证——结论里会提示「证据不足可转 2N」。
    reason_fact = facts.get("termination_reason")
    reason_text = str(reason_fact.value) if reason_fact is not None else ""
    suppressed_illegal = (
        spec.key == "illegal_termination" and is_legal_no_compensation(reason_text)
    )
    if suppressed_illegal:
        amount = None
        for el in elements:
            if el.key == "illegality":
                el.status = ElementStatus.MISSING
                el.finding = (
                    "解除理由属《劳动合同法》第39条合法解除情形，不满足违法解除要件；"
                    "若单位无法举证证明该理由或程序违法，则可能转为违法解除（2N）。"
                )

    # 第 40/41 条是合法的单方解除理由：仅凭理由本身不能认定违法解除(2N)。
    # 只有单位无法证明理由成立/程序合法时，才转 2N。这里不预先给出 2N 金额，
    # 避免「不能胜任/裁员」被策略层误当成违法解除主方案。
    conditional_illegal = (
        spec.key == "illegal_termination"
        and classify_termination(reason_text) in {"incompetent", "objective", "layoff"}
    )
    if conditional_illegal:
        amount = None
        for el in elements:
            if el.key == "illegality":
                el.status = ElementStatus.MISSING
                el.finding = (
                    "单位以第40/41条法定理由解除；仅凭理由不能认定违法解除，"
                    "需单位举证证明法定理由成立且程序合法，否则可另行主张2N。"
                )

    if amount:
        case.add_amount(amount)

    deadlines: list[Deadline] = []
    for rule_key in spec.deadline_keys:
        deadline = _instantiate_deadline(rule_key, facts, as_of, case_id)
        deadlines.append(deadline)

    required_elements = [e for e in elements if e.required]
    if suppressed_illegal:
        issue_status = IssueStatus.EXCLUDED
    elif not any(_has(facts, k) for k in required_keys):
        issue_status = IssueStatus.CANDIDATE
    elif missing:
        issue_status = IssueStatus.PARTIAL
    elif required_elements and all(e.status == ElementStatus.SATISFIED for e in required_elements):
        issue_status = IssueStatus.SUPPORTED
    else:
        issue_status = IssueStatus.PARTIAL

    issue = Issue(
        issue_id=f"issue_{uuid.uuid4().hex[:8]}",
        key=spec.key,
        label=spec.label,
        claim_type=spec.claim_type,
        status=issue_status,
        risk_level=spec.risk_level,
        alternative_group=spec.alternative_group,
        summary=f"{spec.label}：{len(required_keys) - len(missing)}/{len(required_keys)} 项必要事实已具备",
        elements=elements,
        evidence=evidence,
        articles=list(spec.articles),
        deadline_keys=list(spec.deadline_keys),
        amount_ids=[amount.amount_id] if amount else [],
        missing_facts=missing,
        notes=spec.note,
    )
    if suppressed_illegal:
        issue.conclusion = (
            "按你陈述的解除理由（严重违纪 / 试用期不符合录用条件），属《劳动合同法》第39条"
            "合法解除，单位无需支付经济补偿，也不构成违法解除（2N）。若单位无法举证证明该"
            "解除理由或解除程序违法，你仍可主张违法解除赔偿金。"
        )
    elif conditional_illegal:
        issue.conclusion = (
            "单位以《劳动合同法》第40/41条法定理由解除，现有事实不足以直接认定违法解除（2N）；"
            "若单位无法证明法定理由成立或履行法定程序，可另行主张 2N。"
        )
    elif missing:
        issue.conclusion = "暂不能下结论，还缺：" + "、".join(_label(k) for k in missing) + "。"
    elif amount:
        if float(amount.result or 0) == 0:
            # 合法解除无补偿：不输出「约 ¥0」，避免把「不适用」显示成金额。
            issue.conclusion = f"{amount.label}；最终以证据和当地裁审口径为准。"
        else:
            issue.conclusion = f"按现有事实，{amount.label}约 ¥{amount.result:,.0f}；最终以证据和当地裁审口径为准。"
    else:
        issue.conclusion = "必要事实已具备，但金额或法律适用仍需结合证据复核。"
    return issue, deadlines, amount, warnings


# ---------- 主入口 ----------

def analyze_case(
    text: str,
    *,
    facts: dict[str, Any] | None = None,
    evidence: dict[str, str] | None = None,
    region: str = "",
    as_of: date | None = None,
    use_llm: bool = True,
    max_issues: int = 5,
    issue_keys: list[str] | None = None,
) -> CaseAnalysisResult:
    """分析一段劳动法案件叙述，返回结构化案件档案。

    facts 是调用方已知的确定性事实（优先级最高）；use_llm=False 时只用正则
    和显式事实，适合回归测试与离线环境。

    issue_keys 供续办使用：传入案件已有的焦点，即使本次只补充事实、不重新
    叙述经过，也能沿用原焦点重算要件与金额，不会因为文本没有触发词而丢焦点。
    """
    text = text or ""
    head = text.strip().splitlines()[0][:40] if text.strip() else ""
    case = Case.new(title=head or "劳动法案件", region=region)
    case.status = "analyzed"
    # 保留完整叙述：文书生成前的事实追问要用它判断上下文（不是新建字段，
    # 该字段本来就是给「争议经过」用的，此前一直空着）。
    case.dispute_summary = text.strip()
    warnings: list[str] = []
    case.audit.append(AuditEntry(at=datetime.now(), action="analysis_started",
                                 detail={"text_length": len(text), "use_llm": use_llm}))

    # 1. 先召回焦点，决定要抽取哪些事实。
    # 触发词命中时以触发词为准：模型分类容易把「被辞退」扩展成欠薪、未签合同等
    # 与本案无关的焦点，导致多个救济口径同时出金额。只有触发词完全没命中时
    # 才请模型做闭集兜底分类。
    keyword_issues = [k for k, _ in match_issues(text, limit=8)]
    llm_issues: list[str] = []
    if use_llm and not keyword_issues and not issue_keys:
        llm_issues, issue_warning = _classify_issues_llm(text)
        if issue_warning:
            warnings.append(issue_warning)
    seeds = [k for k in (issue_keys or []) if k in ISSUES]
    candidates = list(dict.fromkeys(seeds + keyword_issues + llm_issues))[:max_issues]

    # 2. 事实抽取
    candidate_keys = set(BASE_FACT_KEYS)
    for key in candidates:
        candidate_keys.update(ISSUES[key].required_facts)
    candidate_keys = sorted(candidate_keys)

    _merge_regex_facts(case, text)
    if use_llm:
        raw_facts, fact_warning = _extract_facts_llm(text, candidate_keys)
        if fact_warning:
            warnings.append(fact_warning)
        else:
            _merge_llm_facts(case, text, raw_facts, candidate_keys)

    for key, value in (facts or {}).items():
        if isinstance(value, Fact):
            case.facts[key] = value
        else:
            _set_fact(case, key, value, source="user", status=FactStatus.CONFIRMED, verified=True)

    _derive_facts(case, set(candidate_keys))
    _derive_events(case)
    if region and not _has(case.facts, "region"):
        _set_fact(case, "region", region, source="user", status=FactStatus.CONFIRMED, verified=True)
    # 只填事实、不写叙述时（表单式录入），用已陈述的解除理由给案件一个可读标题，
    # 避免文书标题变成「劳动人事争议仲裁申请书｜劳动法案件」。
    if not head:
        reason = case.facts.get("termination_reason")
        if reason is not None and reason.value not in (None, ""):
            case.title = str(reason.value)[:40]

    # 3. 焦点实例化
    matched: list[str] = []
    for key in candidates:
        spec = ISSUES.get(key)
        if spec is None:
            continue
        issue, deadlines, _amount, issue_warnings = _instantiate_issue(
            spec, case, evidence_status=(evidence or {}), as_of=as_of, case_id=case.case_id,
        )
        matched.append(key)
        case.add_issue(issue)
        warnings.extend(issue_warnings)
        for deadline in deadlines:
            if not any(d.rule_key == deadline.rule_key and d.base_date == deadline.base_date
                       for d in case.deadlines):
                case.add_deadline(deadline)

    # 3.1 互斥救济提示：违法解除赔偿金与协商/裁员/医疗期等经济补偿只能择一主张
    alt_groups: dict[str, list[Issue]] = {}
    for issue in case.issues:
        if issue.alternative_group:
            alt_groups.setdefault(issue.alternative_group, []).append(issue)
    for group_issues in alt_groups.values():
        if len(group_issues) > 1:
            warnings.append(
                "以下焦点属于同一组解除/终止救济，只能择一主张，金额不能相加："
                + "、".join(i.label for i in group_issues)
            )

    # 4. 管辖
    performance = case.facts.get("performance_place")
    employer = case.facts.get("employer_location")
    if performance or employer:
        case.jurisdiction = Jurisdiction(
            region=case.region,
            contract_performance_place=str(performance.value) if performance else "",
            employer_location=str(employer.value) if employer else "",
            chosen=str(performance.value) if performance else (str(employer.value) if employer else ""),
            articles=[ArticleRef(ARB, "第二十一条"), ArticleRef(JI1, "第三条")],
            note="劳动争议由劳动合同履行地或用人单位所在地仲裁委管辖；双方分别申请的，由履行地管辖。",
        )

    # 5. 汇总缺失事实与警告
    missing = sorted({k for issue in case.issues for k in issue.missing_facts})
    for key, fact in case.facts.items():
        if fact.provenance.verified is False:
            warnings.append(f"事实「{_label(key)}」未能在原文中找到出处，建议核对。")
    for d in case.deadlines:
        if d.rule_key.startswith("arbitration_") and d.status == DeadlineStatus.EXPIRED:
            warnings.append(f"仲裁时效可能已过：{d.label}，截止日 {d.due_date}。")
    if not case.issues:
        warnings.append("未识别出明确争议焦点，建议补充争议经过、时间和诉求。")

    questions = _next_questions(missing)
    case.audit.append(AuditEntry(at=datetime.now(), action="analysis_finished",
                                 detail={"issues": len(case.issues), "missing": len(missing),
                                         "warnings": len(warnings), "amounts": len(case.amounts)}))
    return CaseAnalysisResult(
        case=case,
        matched_issues=matched,
        missing_facts=missing,
        warnings=list(dict.fromkeys(warnings)),
        next_questions=questions,
    )


def _next_questions(missing: list[str], limit: int = 8) -> list[str]:
    questions = []
    for key in missing:
        q = QUESTION_OVERRIDES.get(key, f"请补充：{_label(key)}。")
        if q not in questions:
            questions.append(q)
        if len(questions) >= limit:
            break
    return questions


if __name__ == "__main__":
    demo_text = "我在公司干了5年，月薪8000，昨天被无理由辞退，没有提前通知。"
    demo_facts = {
        "employment_start": "2020-01-01",
        "termination_date": "2025-01-01",
        "monthly_wage": 8000,
        "work_years": 5,
        "written_contract": True,
        "termination_reason": "无理由辞退",
        "written_notice": False,
        "special_protection": False,
        "continue_performance": False,
    }
    result = analyze_case(demo_text, facts=demo_facts, use_llm=False)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2)[:3000])
