"""文书生成：把案件档案变成可直接使用的证据清单、仲裁申请书、被迫解除通知书与催告函。

原则
----
- 只用案件里已有的事实、焦点、要件、金额、法条；缺什么就写「待补充」，
  不替用户编事实、编金额、编条文。
- 金额一律取自 case.amounts（由 compensation 计算器产生），这里只负责排版。
- 同一组互斥救济（如违法解除 2N 与协商解除 N）只列金额最高的一个，并在
  「救济方案说明」里写出备选方案，避免把不能同时主张的金额相加。

输出
----
Document.content 使用 Markdown，前端可直接渲染，也可一键导出为 Word/PDF。
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime

from src.case_model import (
    ArticleRef,
    Case,
    Document,
    DocumentStatus,
    DocumentType,
    Issue,
)
from src.fact_slots import next_clarify, required_for, SLOT_LABELS
from src.issue_taxonomy import ISSUES, LCL

# ---------- 排版常量 ----------

_KIND_LABELS = {
    "document": "书证",
    "record": "记录",
    "witness": "证人证言",
    "expert": "鉴定意见",
    "electronic": "电子数据",
}

_STATUS_LABELS = {
    "possessed": "已持有",
    "missing": "待补充",
    "disputed": "有争议",
    "not_needed": "无需",
}

# 合并同一证据在多处出现时的状态：已持有 > 有争议 > 待补充 > 无需
_STATUS_RANK = {"not_needed": 0, "missing": 1, "disputed": 2, "possessed": 3}

_ISSUE_STATUS_LABELS = {
    "supported": "要件基本满足",
    "partial": "部分要件满足",
    "candidate": "待核对",
    "unsupported": "要件不足",
    "excluded": "不适用",
}

_KIND_SUGGESTIONS = {
    "document": "向单位或劳动行政部门调取原件",
    "record": "导出工资流水、考勤或社保缴费记录",
    "electronic": "保留原始载体，必要时做证据保全",
    "witness": "提前联系证人并确认能否出庭",
    "expert": "依法申请鉴定并取得鉴定意见书",
}


# ---------- 小工具 ----------

def _enum_value(value) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _fmt_money(value: float | int | None) -> str:
    if value is None:
        return "（待核算）"
    v = float(value)
    return f"{v:,.0f}" if v.is_integer() else f"{v:,.2f}"


def _fmt_num(value: float | int | None) -> str:
    if value is None:
        return "（待补充）"
    v = float(value)
    return f"{v:g}"


def _fmt_date(value) -> str:
    """案件里可能是 date 对象，也可能是落库后读回的 ISO 字符串。"""
    if isinstance(value, (date, datetime)):
        return f"{value.year}年{value.month}月{value.day}日"
    s = str(value or "").strip()
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日"
    return s or "（待补充）"


def _cell(text: str) -> str:
    """表格单元格里不能出现竖线和换行。"""
    return re.sub(r"\s+", " ", str(text or "")).replace("|", "／").strip()


def _article_text(ref: ArticleRef) -> str:
    return f"《{ref.law}》{ref.article}"


def _dedupe_articles(refs) -> list[ArticleRef]:
    seen: set[tuple[str, str]] = set()
    out: list[ArticleRef] = []
    for ref in refs:
        key = (ref.law, ref.article)
        if key not in seen:
            seen.add(key)
            out.append(ref)
    return out


def _group_articles(refs) -> list[str]:
    """同一个法律的条号合并成一行，顺序按首次出现。"""
    order: list[str] = []
    bucket: dict[str, list[str]] = {}
    for ref in refs:
        if ref.law not in bucket:
            bucket[ref.law] = []
            order.append(ref.law)
        if ref.article not in bucket[ref.law]:
            bucket[ref.law].append(ref.article)
    return [f"《{law}》{'、'.join(bucket[law])}" for law in order]


def _fact_value(case: Case, key: str):
    fact = case.facts.get(key)
    return fact.value if fact is not None and fact.value not in (None, "") else None


def _party(case: Case, role: str):
    return next((p for p in case.parties if _enum_value(p.role) == role), None)


def _next_version(case: Case, doc_type: DocumentType) -> int:
    versions = [d.version for d in case.documents if d.doc_type == doc_type]
    return max(versions, default=0) + 1


def _issue_amount(case: Case, issue: Issue):
    return next((a for a in case.amounts if a.amount_id in issue.amount_ids), None)


def _amount_result(case: Case, issue: Issue) -> float | None:
    """焦点对应金额的数值；无金额或未算出返回 None。"""
    amount = _issue_amount(case, issue)
    if amount is None or amount.result is None:
        return None
    return float(amount.result)


# ---------- 生成前追问（复用 fact_slots.next_clarify）----------

# 导出文件名里的「情形」短标签；只用于命名，不影响正文。
_SCENARIO_SHORT = {
    "illegal": "违法解除",
    "maternity": "三期违法解除",
    "negotiate": "协商解除",
    "layoff": "经济性裁员",
    "incompetent": "不能胜任解除",
    "objective": "客观情况变化",
    "medical": "医疗期满解除",
    "probation_fail": "试用期解除",
    "serious_violation": "严重违纪解除",
    "double_wage": "未签合同二倍工资",
    "annual_leave": "未休年假",
    "overtime": "加班费",
    "work_injury": "工伤",
    "wage_arrears": "欠薪",
    "minimum_wage": "最低工资差额",
    "refund": "押金返还",
    "non_compete_compensation": "竞业补偿",
    "probation_compensation": "违法试用期",
    "service_period_penalty": "服务期违约金",
}


def _case_claims(case: Case) -> list[str]:
    """案件涉及的计算场景，顺序稳定；用于判断金额类关键事实是否齐全。"""
    claims: list[str] = []
    for issue in case.issues:
        spec = ISSUES.get(issue.key)
        if spec is not None and spec.calc_scenario:
            claims.append(spec.calc_scenario)
    claims += [a.scenario for a in case.amounts if a.scenario]
    return list(dict.fromkeys(c for c in claims if c))


def _audit_from_case(case: Case) -> dict:
    """把已落库案件还原成 next_clarify 需要的事实审计结构。

    只搬运案件里已有的事实，不推断：missing 就是「必需事实里案件没有的项」。
    """
    claims = _case_claims(case)
    required = required_for(claims)
    present = {
        k: f.value for k, f in case.facts.items()
        if f.value not in (None, "")
    }
    hour_keys = [k for k in ("hrs_normal", "hrs_rest", "hrs_legal") if k in present]
    missing = [
        k for k in required
        if (k == "overtime_hours" and not hour_keys) or (k != "overtime_hours" and k not in present)
    ]
    labels = {**SLOT_LABELS, "overtime_hours": "加班小时数（三类至少一项）"}
    return {
        "slots": {k: {"value": v, "label": labels.get(k, k), "display": str(v)}
                  for k, v in present.items()},
        "known": [k for k in present if k in labels],
        "claims": claims,
        "required": required,
        "missing": missing,
        "missing_labels": [labels.get(k, k) for k in missing],
        "complete": not missing,
    }


def document_clarify(case: Case, doc_type: DocumentType | str, *, message: str = "") -> dict | None:
    """出文书前先问最关键的一个缺失事实；不需要追问时返回 None。

    问法与聊天链路完全同一份（`src.fact_slots.py::next_clarify`）：
    文档场景不看「用户本轮是否在问赔多少钱」，只看事实是否齐全，因此显式
    关闭金额意图门槛；其余触发条件（不再重复问已问过的槽位、轮次上限）不变。
    """
    payload = _audit_from_case(case)
    if not payload["missing"]:
        return None
    prompt = message.strip() or case.dispute_summary or case.title
    return next_clarify(payload, [], prompt, require_amount_intent=False)


# ---------- 事实叙述的书面化（可选，模型不可用时用模板）----------

_POLISH_PROMPT = (
    "你是劳动争议仲裁申请书的书面化助手。把下面的事实段落改写成「事实与理由」"
    "的书面表述：使用第三人称（申请人 / 被申请人），语言正式、简洁、按时间顺序。\n"
    "硬约束：\n"
    "1. 不得增加、删减、推测任何事实，不得补充年月日、公司名称、岗位或理由；\n"
    "2. 不得新增、改动任何数字或金额，也不得改动任何「第X条」；\n"
    "3. 只输出改写后的正文段落，段落之间空一行；不要标题、序号、解释或 Markdown。"
)

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
_ARTICLE_REF_RE = re.compile(r"第[一二三四五六七八九十百零〇两\d]+条")


def _polish_narrative(paragraphs: list[str], *, enabled: bool) -> tuple[list[str], str]:
    """把口语事实整理成书面表述；返回（段落, 模式 model|template）。

    只在显式开启且确实配置了模型密钥时才调用一次模型；任何异常、超长、
    新增数字或条号都退回模板原文，保证「模型不可用也能出文书」。
    """
    if not enabled or not paragraphs:
        return paragraphs, "template"
    import config

    if not getattr(config, "LLM_API_KEY", ""):
        return paragraphs, "template"
    source = "\n\n".join(paragraphs)
    try:
        from src.llm import chat

        raw = chat(
            [
                {"role": "system", "content": _POLISH_PROMPT},
                {"role": "user", "content": source},
            ],
            temperature=0,
            retries=1,
        )
    except Exception:  # noqa: BLE001  模型故障不能拖垮文书生成
        return paragraphs, "template"

    polished = [p.strip() for p in re.split(r"\n{2,}", (raw or "").strip()) if p.strip()]
    text = "\n\n".join(polished)
    if not polished:
        return paragraphs, "template"
    if not (0.5 <= len(text) / max(1, len(source)) <= 2.0):
        return paragraphs, "template"
    # 金额与条号必须原样来自事实/闭集：既不许引入新值，也不许漏掉原值
    src_numbers = set(_NUM_RE.findall(source))
    if set(_NUM_RE.findall(text)) != src_numbers:
        return paragraphs, "template"
    if set(_ARTICLE_REF_RE.findall(text)) != set(_ARTICLE_REF_RE.findall(source)):
        return paragraphs, "template"
    return polished, "model"


# ---------- 证据归并 ----------

def _collect_evidence(case: Case) -> list[dict]:
    """跨焦点合并同一份证据，并记下它能证明哪些要件、服务于哪些焦点。"""
    merged: dict[str, dict] = {}
    for issue in case.issues:
        for ev in issue.evidence:
            item = merged.setdefault(ev.key, {
                "key": ev.key,
                "label": ev.label,
                "kind": ev.kind,
                "status": _enum_value(ev.status),
                "proves": [],
                "issues": [],
                "note": ev.note,
            })
            for element_key in ev.proves:
                for el in issue.elements:
                    if el.key == element_key and el.label not in item["proves"]:
                        item["proves"].append(el.label)
            if issue.label not in item["issues"]:
                item["issues"].append(issue.label)
            if _STATUS_RANK.get(_enum_value(ev.status), 0) > _STATUS_RANK.get(item["status"], 0):
                item["status"] = _enum_value(ev.status)
            if not item["note"] and ev.note:
                item["note"] = ev.note
    return list(merged.values())


# ---------- 证据清单 ----------

def build_evidence_list(case: Case, *, as_of: date | None = None) -> Document:
    today = as_of or date.today()
    items = _collect_evidence(case)
    held = [it for it in items if it["status"] == "possessed"]
    missing = [it for it in items if it["status"] == "missing"]
    disputed = [it for it in items if it["status"] == "disputed"]

    lines = [
        "# 证据清单",
        "",
        f"- 案件：{case.title or case.case_id}",
        "- 举证方：申请人",
        f"- 生成日期：{_fmt_date(today)}",
        f"- 证据总数：{len(items)} 项（已持有 {len(held)} 项，待补充 {len(missing)} 项"
        + (f"，有争议 {len(disputed)} 项" if disputed else "")
        + "）",
        "",
    ]

    if items:
        lines += [
            "## 证据目录",
            "",
            "| 序号 | 证据名称 | 类型 | 证明对象 | 关联焦点 | 状态 | 备注 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for idx, it in enumerate(items, 1):
            lines.append(
                f"| {idx} | {_cell(it['label'])} | {_KIND_LABELS.get(it['kind'], it['kind'])} "
                f"| {_cell('、'.join(it['proves']) or '—')} "
                f"| {_cell('、'.join(it['issues']))} "
                f"| {_STATUS_LABELS.get(it['status'], it['status'])} "
                f"| {_cell(it['note'] or '—')} |"
            )
        lines.append("")
    else:
        lines += ["尚未从争议焦点中识别出证据需求，请先完成案件分析。", ""]

    if missing:
        lines += [
            "## 需补充的证据",
            "",
            "| 序号 | 证据名称 | 类型 | 证明对象 | 取证建议 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for idx, it in enumerate(missing, 1):
            suggestion = it["note"] or _KIND_SUGGESTIONS.get(it["kind"], "向相关单位调取")
            lines.append(
                f"| {idx} | {_cell(it['label'])} | {_KIND_LABELS.get(it['kind'], it['kind'])} "
                f"| {_cell('、'.join(it['proves']) or '—')} | {_cell(suggestion)} |"
            )
        lines.append("")

    lines += [
        "> 说明：证据状态由案件分析产生；「待补充」仅表示尚未确认持有，"
        "不代表无法取得。提交时请按仲裁委要求准备原件与复印件。",
    ]

    return Document(
        document_id=f"doc_{uuid.uuid4().hex[:8]}",
        doc_type=DocumentType.EVIDENCE_LIST,
        title=f"证据清单｜{case.title or case.case_id}",
        content="\n".join(lines),
        citations=[],
        version=_next_version(case, DocumentType.EVIDENCE_LIST),
        status=DocumentStatus.DRAFT,
        created_at=datetime.now(),
        notes=f"共 {len(items)} 项证据，已持有 {len(held)} 项，待补充 {len(missing)} 项。",
    )


# ---------- 仲裁申请书 ----------

def _select_claims(case: Case) -> tuple[list[Issue], list[Issue]]:
    """返回（请求事项、被排除的互斥备选）。

    互斥组内按金额从高到低选一个；金额相同则保留在案件中靠前的焦点。
    程序性焦点（时效、管辖）不写入请求事项。
    """
    eligible = [
        i for i in case.issues
        if i.claim_type != "procedure" and _enum_value(i.status) in ("supported", "partial")
    ]
    chosen_ids = {id(i) for i in eligible if not i.alternative_group}
    groups: dict[str, list[Issue]] = {}
    for issue in eligible:
        if issue.alternative_group:
            groups.setdefault(issue.alternative_group, []).append(issue)

    for items in groups.values():
        def amount_of(item: Issue) -> float:
            amount = _issue_amount(case, item)
            return float(amount.result) if amount and amount.result is not None else -1.0

        best = max(items, key=amount_of)  # 并列时 max 返回先出现者
        chosen_ids.add(id(best))

    claims = [i for i in case.issues if id(i) in chosen_ids]
    excluded = [i for i in eligible if id(i) not in chosen_ids]
    return claims, excluded


def _party_lines(case: Case) -> list[str]:
    applicant = _party(case, "employee")
    respondent = _party(case, "employer")

    def lines_for(party, *, personal: bool) -> list[str]:
        if personal:
            labels = ("姓名：", "身份证号：", "住址：", "联系电话：")
        else:
            labels = ("名称：", "统一社会信用代码：", "地址：", "联系电话：")
        values = [
            party.name if party else "",
            party.credit_code if party else "",
            party.address if party else "",
            party.contact if party else "",
        ]
        return [f"{label}{value or '（待补充）'}" for label, value in zip(labels, values)]

    return [
        "## 申请人",
        *lines_for(applicant, personal=True),
        "",
        "## 被申请人",
        *lines_for(respondent, personal=False),
        "",
    ]


def _narrative(case: Case) -> list[str]:
    """只拼接已有事实，缺的写「待补充」，不补默认值。"""
    start = _fact_value(case, "employment_start")
    end = _fact_value(case, "termination_date")
    position = _fact_value(case, "position")
    contract = _fact_value(case, "written_contract")
    wage = _fact_value(case, "monthly_wage")
    years = _fact_value(case, "work_years")
    reason = _fact_value(case, "termination_reason")

    paras: list[str] = []
    if start:
        s = f"申请人与被申请人于{_fmt_date(start)}建立劳动关系"
        if position:
            s += f"，在{position}岗位工作"
        if contract is True:
            s += "，双方签订了书面劳动合同"
        elif contract is False:
            s += "，双方未签订书面劳动合同"
        paras.append(s + "。")
    else:
        paras.append("申请人与被申请人建立劳动关系（入职日期待补充）。")

    if wage:
        s = f"申请人离职前月工资为{_fmt_money(wage)}元"
        if years:
            s += f"，在被申请人处工作{_fmt_num(years)}年"
        paras.append(s + "。")
    elif years:
        paras.append(f"申请人在被申请人处工作{_fmt_num(years)}年（工资标准待补充）。")

    if end:
        if reason:
            paras.append(f"{_fmt_date(end)}，被申请人以“{reason}”为由解除劳动合同。")
        else:
            paras.append(f"{_fmt_date(end)}，双方劳动关系解除或终止。")
    elif reason:
        paras.append(f"被申请人以“{reason}”为由解除劳动合同（解除日期待补充）。")

    # 已陈述的程序事实也写进叙述，避免只留在要件表里
    notice = _fact_value(case, "advance_notice")
    if notice is True:
        paras.append("解除前，被申请人未提前三十日以书面形式通知申请人。")

    # 用户原话只在结构化叙述不足时补进来：已有「入职—工资工龄—解除」三段时
    # 再重复一遍口语陈述只会让文书面目不清（有模型时那段会被改写，无模型时
    # 就保留原话，宁可不写成看似书面的错误表述）。
    summary = (case.dispute_summary or "").strip()
    if summary and len(paras) < 2:
        paras.append(summary)
    return paras


def _issue_section(case: Case, issue: Issue) -> list[str]:
    amount = _issue_amount(case, issue)
    lines = [f"### {issue.label}", ""]
    lines.append(f"- 认定状态：{_ISSUE_STATUS_LABELS.get(_enum_value(issue.status), '待核对')}")
    required = [el for el in issue.elements if el.required]
    if required:
        lines.append("- 要件事实：")
        for el in required:
            lines.append(f"  - {el.label}：{el.finding or '待补充'}")
    basis = _group_articles(issue.articles)
    if basis:
        lines.append(f"- 法律依据：{'；'.join(basis)}")
    if amount and amount.result is not None:
        if float(amount.result) == 0:
            # 合法解除无经济补偿：不写成「金额 0 元」的金钱给付。
            lines.append(f"- 计算结果：{amount.label}")
        else:
            lines.append(f"- 计算：{amount.formula or amount.label}，金额 {_fmt_money(amount.result)} 元")
    if issue.conclusion:
        lines.append(f"- 结论：{issue.conclusion}")
    lines.append("")
    return lines


def build_arbitration_application(
    case: Case,
    *,
    as_of: date | None = None,
    polish: bool = False,
) -> Document:
    today = as_of or date.today()
    claims, excluded = _select_claims(case)
    # 金额为 0 的焦点（第39条合法解除）不构成金钱给付：不写成「请求支付 0 元」，
    # 单独放进救济方案说明，避免文书自相矛盾。
    zero_claims = [i for i in claims if _amount_result(case, i) == 0]
    monetary_claims = [i for i in claims if _amount_result(case, i) != 0]
    evidence = _collect_evidence(case)
    missing_evidence = [it for it in evidence if it["status"] == "missing"]

    lines = ["# 劳动人事争议仲裁申请书", ""]

    # 当事人
    lines += _party_lines(case)

    # 仲裁请求
    lines += ["## 仲裁请求", ""]
    if not monetary_claims:
        if zero_claims:
            lines += ["本案经评估未形成金钱给付请求（属合法解除、无经济补偿，详见救济方案说明）。", ""]
        else:
            lines += ["（尚未形成可主张的请求，请补充事实或先完成案件分析。）", ""]
    else:
        total = 0.0
        counted = 0
        for idx, issue in enumerate(monetary_claims, 1):
            amount = _issue_amount(case, issue)
            if amount and amount.result is not None:
                total += float(amount.result)
                counted += 1
                lines.append(
                    f"{idx}. 请求裁决被申请人支付{amount.label}人民币"
                    f"{_fmt_money(amount.result)}元。"
                )
            else:
                lines.append(f"{idx}. 请求裁决被申请人依法支付{issue.label}（金额待补充核算）。")
        if counted >= 2:
            lines += ["", f"以上第 1 至第 {len(monetary_claims)} 项中可量化金额合计人民币{_fmt_money(total)}元。"]
        lines.append("")

    # 事实与理由
    lines += ["## 事实与理由", ""]
    narrative, polish_mode = _polish_narrative(_narrative(case), enabled=polish)
    for para in narrative:
        lines += [para, ""]
    if claims:
        for issue in claims:
            lines += _issue_section(case, issue)

    # 法律依据
    citations = _dedupe_articles(
        [ref for issue in claims for ref in issue.articles]
        + [ref for issue in claims for amount in [_issue_amount(case, issue)] if amount for ref in amount.articles]
    )
    lines += ["## 法律依据", ""]
    if citations:
        lines += [f"- {line}" for line in _group_articles(citations)]
    else:
        lines.append("- （待补充）")
    lines.append("")

    # 证据
    lines += ["## 证据", ""]
    if evidence:
        lines.append(
            f"随附《证据清单》，共 {len(evidence)} 项，其中已持有 "
            f"{sum(1 for it in evidence if it['status'] == 'possessed')} 项、"
            f"待补充 {len(missing_evidence)} 项。"
        )
    else:
        lines.append("证据材料待补充。")
    lines.append("")

    # 管辖
    lines += ["## 管辖", ""]
    jurisdiction = case.jurisdiction
    place = jurisdiction.chosen or jurisdiction.region or case.region
    if place:
        lines.append(
            f"本案由{place}劳动人事争议仲裁委员会管辖"
            "（劳动争议由劳动合同履行地或用人单位所在地仲裁委管辖）。"
        )
    else:
        lines.append("本案由劳动合同履行地或用人单位所在地劳动人事争议仲裁委员会管辖（具体仲裁委待补充）。")
    lines.append("")

    # 救济方案说明：互斥备选 + 合法解除（无经济补偿）
    if excluded or zero_claims:
        lines += ["## 救济方案说明", ""]
        if excluded:
            lines.append(
                "下列焦点与申请书所列请求属于同一组解除/终止救济，只能择一主张、金额不能相加；"
                "本申请书已按金额较高者列明，备选方案如下："
            )
            for issue in excluded:
                amount = _issue_amount(case, issue)
                if amount and amount.result is not None and float(amount.result) > 0:
                    lines.append(f"- {issue.label}：{_fmt_money(amount.result)} 元（备选，未列入请求）")
                else:
                    lines.append(f"- {issue.label}（备选，金额待核算，未列入请求）")
        if zero_claims:
            lines.append(
                "下列焦点经核实属《劳动合同法》第三十九条合法解除，用人单位无需支付经济补偿，"
                "故不列为金钱请求；若单位无法举证证明解除理由或程序违法，可另行主张违法解除赔偿金："
            )
            for issue in zero_claims:
                lines.append(f"- {issue.label}：无经济补偿，未列入请求")
        lines.append("")

    # 落款
    lines += [
        "## 落款",
        "",
        "申请人（签名）：",
        "",
        f"日期：{_fmt_date(today)}",
    ]

    notes_parts: list[str] = []
    if excluded:
        notes_parts.append("互斥救济已择一列明：" + "、".join(i.label for i in excluded) + "未列入请求。")
    if zero_claims:
        notes_parts.append(
            "合法解除无经济补偿：" + "、".join(i.label for i in zero_claims) + "未列入请求。"
        )
    if polish:
        notes_parts.append(
            "事实表述：模型润色（数字与条号已逐项核对回原文）。" if polish_mode == "model"
            else "事实表述：模板（模型不可用，已自动降级）。"
        )
    notes = "".join(notes_parts)

    return Document(
        document_id=f"doc_{uuid.uuid4().hex[:8]}",
        doc_type=DocumentType.ARBITRATION_APPLICATION,
        title=f"劳动人事争议仲裁申请书｜{case.title or case.case_id}",
        content="\n".join(lines),
        citations=citations,
        version=_next_version(case, DocumentType.ARBITRATION_APPLICATION),
        status=DocumentStatus.DRAFT,
        created_at=datetime.now(),
        notes=notes,
    )


def _respondent(case: Case) -> str:
    party = _party(case, "employer")
    return (party.name if party and party.name else "（用人单位名称待补充）")


def build_forced_resignation_notice(case: Case, *, as_of: date | None = None) -> Document:
    """被迫解除劳动合同通知书（《劳动合同法》第 38 条）。"""
    today = as_of or date.today()
    issue = case.get_issue("forced_resignation")
    start = _fact_value(case, "employment_start")
    end = _fact_value(case, "termination_date")
    ground = _fact_value(case, "statutory_ground")

    if isinstance(ground, str) and ground.strip():
        ground_text = ground.strip()
    elif ground is True:
        ground_text = "存在《劳动合同法》第三十八条规定的情形（具体情形待补充）"
    else:
        ground_text = "贵单位存在未及时足额支付劳动报酬、未依法缴纳社会保险费等违法情形（具体情形待补充）"

    when = f"自{_fmt_date(end)}起" if end else "自贵单位收到本通知书之日起"
    lines = [
        "# 被迫解除劳动合同通知书",
        "",
        f"致：{_respondent(case)}",
        "",
        f"本人于{_fmt_date(start)}入职贵单位。因{ground_text}，"
        f"依据《中华人民共和国劳动合同法》第三十八条，本人{when}解除与贵单位的劳动合同。",
        "",
        "请贵单位依法办理以下事项：",
        "",
        "1. 支付经济补偿金（按《劳动合同法》第四十六条、第四十七条计算）；",
        "2. 出具解除劳动合同证明，并在十五日内办理档案和社会保险关系转移手续；",
        "3. 结清工资、加班费、未休年休假工资等应付款项。",
        "",
        "逾期未办理的，本人将向劳动人事争议仲裁委员会申请仲裁。",
        "",
        "通知人（签名）：",
        "",
        f"日期：{_fmt_date(today)}",
    ]

    citations = _dedupe_articles([
        ArticleRef(LCL, "第三十八条"),
        ArticleRef(LCL, "第四十六条"),
        ArticleRef(LCL, "第四十七条"),
        ArticleRef(LCL, "第五十条"),
    ] + (list(issue.articles) if issue else []))

    return Document(
        document_id=f"doc_{uuid.uuid4().hex[:8]}",
        doc_type=DocumentType.FORCED_RESIGNATION_NOTICE,
        title=f"被迫解除劳动合同通知书｜{case.title or case.case_id}",
        content="\n".join(lines),
        citations=citations,
        version=_next_version(case, DocumentType.FORCED_RESIGNATION_NOTICE),
        status=DocumentStatus.DRAFT,
        created_at=datetime.now(),
        notes="模板文书：提交前请核对第 38 条具体情形、解除日期，并保留 EMS/邮件等送达凭证。",
    )


def build_demand_letter(case: Case, *, as_of: date | None = None) -> Document:
    """催告函：把案件里已算出的款项整理成书面催告。"""
    today = as_of or date.today()
    claims, _excluded = _select_claims(case)

    rows: list[str] = []
    total = 0.0
    skipped_zero: list[str] = []
    for issue in claims:
        result = _amount_result(case, issue)
        if result is None:
            continue
        if result <= 0:
            # 合法解除无经济补偿不属于催告款项，不能写进「合计 0 元」。
            skipped_zero.append(issue.label)
            continue
        amount = _issue_amount(case, issue)
        total += result
        rows.append(
            f"| {len(rows) + 1} | {_cell(amount.label)} | {_fmt_money(amount.result)} "
            f"| {_cell(amount.formula or '—')} |"
        )

    lines = [
        "# 催告函",
        "",
        f"致：{_respondent(case)}",
        "",
        f"本人于{_fmt_date(_fact_value(case, 'employment_start'))}入职贵单位。"
        "截至本函出具之日，贵单位尚有下列款项未支付：",
        "",
    ]
    if rows:
        lines += [
            "| 序号 | 项目 | 金额（元） | 计算依据 |",
            "| --- | --- | --- | --- |",
            *rows,
            "",
            f"以上合计人民币{_fmt_money(total)}元。",
        ]
    else:
        if skipped_zero:
            lines.append("（本案未产生可催告款项：经核属合法解除、无经济补偿。）")
        else:
            lines.append("（暂无可量化款项：请先补充月工资、工作年限等事实后重新计算。）")
    if skipped_zero:
        lines += [
            "",
            f"另：{'、'.join(skipped_zero)}经核属合法解除、无经济补偿，不属于本函催告范围。",
        ]
    lines += [
        "",
        "请于收到本函之日起三日内付清上述款项。逾期本人将依法申请劳动人事争议仲裁，"
        "并就欠薪、社保等问题向劳动保障监察部门投诉。",
        "",
        "催告人（签名）：",
        "",
        f"日期：{_fmt_date(today)}",
    ]

    citations = _dedupe_articles([
        ref for issue in claims
        if (_amount_result(case, issue) or 0) > 0
        for ref in issue.articles
    ])

    return Document(
        document_id=f"doc_{uuid.uuid4().hex[:8]}",
        doc_type=DocumentType.DEMAND_LETTER,
        title=f"催告函｜{case.title or case.case_id}",
        content="\n".join(lines),
        citations=citations,
        version=_next_version(case, DocumentType.DEMAND_LETTER),
        status=DocumentStatus.DRAFT,
        created_at=datetime.now(),
        notes="模板文书：金额取自案件计算器结果；发出前请核对收款账户与送达方式。",
    )


# ---------- 对外入口 ----------

def build_document(
    case: Case,
    doc_type: DocumentType | str,
    *,
    as_of: date | None = None,
    polish: bool = False,
) -> Document:
    """按类型生成文书；暂不支持的类型直接报错，不返回半成品。"""
    try:
        dt = doc_type if isinstance(doc_type, DocumentType) else DocumentType(doc_type)
    except ValueError as e:
        raise ValueError(f"未知文书类型：{doc_type}") from e
    if dt == DocumentType.EVIDENCE_LIST:
        return build_evidence_list(case, as_of=as_of)
    if dt == DocumentType.ARBITRATION_APPLICATION:
        return build_arbitration_application(case, as_of=as_of, polish=polish)
    if dt == DocumentType.FORCED_RESIGNATION_NOTICE:
        return build_forced_resignation_notice(case, as_of=as_of)
    if dt == DocumentType.DEMAND_LETTER:
        return build_demand_letter(case, as_of=as_of)
    raise ValueError(f"暂不支持的文书类型：{dt.value}")


def export_name_extra(case: Case, document: Document) -> str:
    """导出文件名的附加信息：生成日期 + 本案情形（如 20261226_违法解除）。"""
    parts = [document.created_at.strftime("%Y%m%d")]
    scenario = ""
    fact = case.facts.get("termination_type")
    if fact is not None and fact.value not in (None, ""):
        scenario = str(fact.value)
    else:
        for amount in case.amounts:
            if amount.scenario:
                scenario = _SCENARIO_SHORT.get(amount.scenario, amount.scenario)
                break
    if not scenario:
        scenario = "劳动仲裁"
    parts.append(scenario)
    return "_".join(p for p in parts if p)


def attach(case: Case, document: Document) -> Document:
    """把文书挂到案件上；案件状态推进到 documented。"""
    case.documents.append(document)
    if case.status in ("draft", "analyzed"):
        case.status = "documented"
    case.touch()
    return document
