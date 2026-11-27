"""用工关系认定：场景规则、责任主体与证据要件，全部基于用户原话。

这里不做「胜诉率」或凭关键词直接判定劳动关系。只有条文给出明确请求路径的
转包、挂靠、关联单位、派遣、退休返聘场景输出条件式结论；普通平台/劳务/承揽
争议只整理实际用工要件和待补证据。最重要的边界是：
「承担用工主体责任」不等于「确认存在劳动关系」，两者不能混写。

所有法条原文均从本项目 chunks.jsonl 按法律名 + 条号取出，不手写条文或摘录。
"""
from __future__ import annotations

from functools import lru_cache
import json
import re

import config

LCL = "中华人民共和国劳动合同法"
ARBITRATION = "中华人民共和国劳动争议调解仲裁法"
INTERPRETATION_ONE = "最高人民法院关于审理劳动争议案件适用法律问题的解释（一）"
INTERPRETATION_TWO = "最高人民法院关于审理劳动争议案件适用法律问题的解释（二）"

_BASE_ARTICLES = ((LCL, "第七条"), (LCL, "第十条"))

# 要件清单只描述「还需要什么证据」，不是打分模型，也不换算成胜诉概率。
_ELEMENTS = (
    ("parties", "招用与责任主体", (r"公司", r"单位", r"包工头", r"派遣", r"招用", r"招聘", r"挂靠"),
     ("合同、营业执照或工商登记信息", "招聘记录、入职登记、工牌及工作证")),
    ("management", "劳动管理", (r"考勤", r"排班", r"请假", r"规章制度", r"罚款", r"奖惩", r"管理", r"工作群"),
     ("考勤记录、排班表和请假审批", "工作群指令、规章制度及奖惩记录")),
    ("work_time", "工作时间", (r"上班时间", r"工作时间", r"全职", r"每天", r"每月", r"轮班", r"固定.{0,4}班"),
     ("上下班记录、值班表和排班记录", "工作时长及休息休假安排")),
    ("work_content", "工作内容与业务融入", (r"岗位", r"工作内容", r"主营业务", r"司机", r"骑手", r"工厂", r"办公室", r"销售"),
     ("岗位说明、工作成果和业务派单", "工作场所、工装工具及对外业务往来")),
    ("payment", "报酬支付", (r"工资", r"月薪", r"报酬", r"转账", r"底薪", r"计件", r"提成"),
     ("银行流水、工资条和转账备注", "计件单价、提成规则及结算周期")),
    ("contract_social", "合同与社保", (r"劳动合同", r"劳务合同", r"合作协议", r"社保", r"社会保险", r"五险"),
     ("书面合同、社保缴费记录", "工牌、入职表等其他可相互印证的材料")),
)


@lru_cache(maxsize=1)
def _law_map() -> dict[tuple[str, str], dict]:
    path = config.DATA_PROCESSED / "chunks.jsonl"
    rows = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            rows[(item["law_name"], item["article_no"])] = item
    return rows


def _matches(text: str, patterns: tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for pattern in patterns:
        m = re.search(pattern, text)
        if m and m.group(0) not in out:
            out.append(m.group(0))
    return out


def _articles(specs: list[tuple[str, str, str]]) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for law, article, via in specs:
        key = (law, article)
        if key in seen:
            continue
        chunk = _law_map().get(key)
        if not chunk:
            continue
        seen.add(key)
        out.append({
            "law": law,
            "article": article,
            "text": (chunk.get("text") or "")[:500],
            "via": via,
            "exists": True,
            "quote_ok": True,
        })
    return out


def assess_relation(facts: str) -> dict:
    """返回条件式结论 + 责任主体 + 证据要件，不替代仲裁或法院认定。"""
    text = (facts or "").strip()
    if len(text) < 10:
        return {"error": "请提供实际用工经过，例如谁招聘、谁管理、谁发工资以及是否有资质"}

    scenarios: list[dict] = []
    article_specs: list[tuple[str, str, str]] = []

    def add(key: str, label: str, kind: str, conclusion: str,
            evidence: list[str], missing: list[str], parties: list[str],
            articles: tuple[tuple[str, str], ...]) -> None:
        scenarios.append({
            "key": key,
            "label": label,
            "relation_kind": kind,
            "status": "evidence_required" if missing else "claim_available",
            "conclusion": conclusion,
            "matched_facts": evidence,
            "missing_facts": missing,
            "party_strategy": parties,
        })
        article_specs.extend((law, article, f"用工关系认定·{label}") for law, article in articles)

    affiliation = _matches(text, (r"挂靠",))
    if affiliation:
        missing = []
        if not re.search(r"无(?:经营)?资质|没有(?:经营)?资质|不具备.{0,6}合法经营资格", text):
            missing.append("挂靠方是否不具备合法经营资格")
        if not re.search(r"招用|招聘|招工|招人|招的|我招|其招|自己招|自行招", text):
            missing.append("劳动者是否由挂靠方招用")
        add(
            "affiliation", "挂靠经营用工责任", "用工主体责任",
            "若挂靠方不具备合法经营资格且劳动者由其招用，可请求被挂靠单位承担支付劳动报酬、认定工伤后的工伤保险待遇等用工主体责任；这不等同于请求确认劳动关系。",
            affiliation, missing,
            ["优先核对被挂靠单位名称及挂靠经营线索", "按具体请求将被挂靠单位列为责任主体"],
            ((INTERPRETATION_TWO, "第二条"),),
        )

    contractor = _matches(text, (r"转包", r"分包", r"包工头", r"实际施工人"))
    if contractor:
        missing = []
        if not re.search(r"无(?:经营)?资质|没有(?:经营)?资质|不具备.{0,6}合法经营资格", text):
            missing.append("承包业务接收方是否不具备合法经营资格")
        if not re.search(r"招用|招聘|招工|招人|包工头.{0,6}招", text):
            missing.append("劳动者是否由转包/分包接收方招用")
        add(
            "contractor", "转包/分包用工责任", "用工主体责任",
            "具备合法经营资格的承包人将业务转包或分包给不具备合法经营资格的组织或个人时，其招用的劳动者可请求承包人承担用工主体责任；该路径不等于确认双方存在劳动关系。",
            contractor, missing,
            ["核对承包人、实际招用人及业务转包链条", "保留承包协议、结算款和现场管理线索"],
            ((INTERPRETATION_TWO, "第一条"),),
        )

    related = _matches(text, (r"关联公司", r"关联单位", r"关联企业", r"交替用工", r"混同用工", r"轮流.{0,4}签"))
    if related:
        no_contract = bool(re.search(r"没签|未签|没有签|未订立", text))
        conclusion = (
            "未订立书面劳动合同时，应根据用工管理行为，并综合工作时间、工作内容、报酬支付和社保缴纳确认劳动关系；符合条件时可请求关联单位共同承担劳动报酬、福利待遇等责任。"
            if no_contract else
            "是否已有书面劳动合同需要先核对：有合同的可请求按合同确认；没有合同的，再按管理行为、工时、工作内容、报酬和社保综合确认。"
        )
        add(
            "related_employer", "关联单位交替/同时用工", "劳动关系确认", conclusion,
            related, [] if no_contract else ["是否已经订立书面劳动合同及签约主体"],
            ["逐家核对招聘、管理、发薪和社保主体", "主张共同责任时核对是否存在经劳动者同意的责任约定"],
            ((INTERPRETATION_TWO, "第三条"),),
        )

    dispatch = _matches(text, (r"劳务派遣", r"派遣公司", r"用工单位", r"被派遣"))
    if dispatch:
        add(
            "dispatch", "劳务派遣", "派遣单位与用工单位分责",
            "劳务派遣单位是用人单位；实际用工单位承担劳动条件、加班费、绩效奖金等法定义务。发生劳动争议时，派遣单位和用工单位可作为共同当事人。",
            dispatch, [],
            ["劳动合同主体优先核对派遣单位", "根据请求将派遣单位与实际用工单位一并列为当事人"],
            ((LCL, "第五十八条"), (LCL, "第六十二条"), (ARBITRATION, "第二十二条")),
        )

    retired = _matches(text, (r"已经.{0,6}(退休|领取退休金)", r"已依法享受.{0,8}养老保险待遇", r"退休后.{0,6}(工作|上班|返聘)"))
    if retired:
        add(
            "retired", "退休返聘", "劳务关系",
            "用人单位招用已经依法享受养老保险待遇或领取退休金的人员，相关用工争议按劳务关系处理，不再按一般劳动关系路径分析。",
            retired, [],
            ["核对退休金或养老保险待遇领取证明", "按劳务关系整理报酬及人身损害等请求"],
            ((INTERPRETATION_ONE, "第三十二条"),),
        )

    special_keys = {s["key"] for s in scenarios}
    if not special_keys & {"affiliation", "contractor", "related_employer", "dispatch", "retired"}:
        label = "一般实际用工"
        evidence = _matches(text, (r"确认劳动关系", r"事实劳动关系", r"没签.{0,4}劳动合同", r"未签.{0,4}劳动合同"))
        if re.search(r"平台|骑手|外卖员|网约车|主播|众包|接单", text):
            label = "平台/灵活用工"
            evidence = _matches(text, (r"平台", r"骑手", r"外卖员", r"网约车", r"主播", r"众包", r"接单"))
        elif re.search(r"外包|劳务合同|承揽合同|合作协议|个体工商户", text):
            label = "外包或名为劳务/承揽的实际用工"
            evidence = _matches(text, (r"外包", r"劳务合同", r"承揽合同", r"合作协议", r"个体工商户"))
        add(
            "actual_employment", label, "待证据认定",
            "合同名称或是否签书面合同不单独决定关系性质。用人单位自实际用工之日起建立劳动关系；当前仅作要件核对，需结合招聘、管理、工作内容、报酬及社保等证据判断，不输出确定认定或胜诉率。",
            evidence, ["补齐下方尚未陈述的实际用工要件"],
            ["先确定实际招聘、管理和付薪主体", "再根据证据确定劳动关系确认或其他责任路径"],
            _BASE_ARTICLES,
        )

    elements = []
    evidence_candidates: list[str] = []
    for key, label, patterns, collect in _ELEMENTS:
        evidence = _matches(text, patterns)
        elements.append({
            "key": key,
            "label": label,
            "status": "mentioned" if evidence else "missing",
            "evidence": evidence,
            "to_collect": list(collect),
        })
        evidence_candidates.extend(collect if not evidence else collect[:1])

    known = sum(e["status"] == "mentioned" for e in elements)
    primary = scenarios[0]
    summary = f"{primary['label']}：{primary['conclusion']}"
    return {
        "summary": summary,
        "scenarios": scenarios,
        "elements": elements,
        "known_elements": known,
        "total_elements": len(elements),
        "priority_evidence": list(dict.fromkeys(evidence_candidates))[:10],
        "articles": _articles(article_specs),
        "note": "结论仅基于当事人已陈述事实和闭集规则，不作胜诉率预测；最终认定以仲裁、法院结合证据审查为准。用工主体责任与劳动关系确认分别处理。",
    }
