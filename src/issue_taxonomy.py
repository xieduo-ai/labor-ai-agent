"""争议焦点分类与请求权基础映射。

这一层解决三个问题：
1. 用户说的事实，可能对应哪些争议焦点（闭集，不靠模型自由发明）；
2. 每个焦点要证明什么（构成要件）、由谁举证、要哪些证据；
3. 每个焦点对应哪些法条、哪些期限、哪个计算场景。

原则
----
- 只引用本项目知识库中真实存在的条文；`validate_articles()` 会逐条校验。
- 焦点、要件、证据都是「检查表」，不是「胜诉率预测」；结论必须带条件。
- 模型可以做焦点识别和摘要，但要件是否满足、金额多少由规则层决定。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import config
from src.case_model import ArticleRef, Burden, RiskLevel

# ---------- 法律名称常量（必须与 chunks.jsonl 的 law_name 完全一致）----------
LCL = "中华人民共和国劳动合同法"
LABOR = "中华人民共和国劳动法"
ARB = "中华人民共和国劳动争议调解仲裁法"
INJURY = "工伤保险条例"
SOCIAL = "中华人民共和国社会保险法"
ANNUAL = "职工带薪年休假条例"
MATERNITY = "女职工劳动保护特别规定"
WAGE = "工资支付暂行规定"
MINWAGE = "最低工资规定"
MEDICAL = "企业职工患病或非因工负伤医疗期规定"
JI1 = "最高人民法院关于审理劳动争议案件适用法律问题的解释（一）"
JI2 = "最高人民法院关于审理劳动争议案件适用法律问题的解释（二）"


def A(law: str, article: str, role: str = "basis") -> ArticleRef:
    return ArticleRef(law=law, article=article, role=role)


@dataclass(frozen=True)
class ElementSpec:
    key: str
    label: str
    required: bool = True
    burden: Burden = Burden.CLAIMANT
    fact_keys: tuple[str, ...] = ()
    evidence_keys: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class EvidenceSpec:
    key: str
    label: str
    kind: str = "document"  # document / record / witness / expert / electronic
    proves: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class IssueSpec:
    key: str
    label: str
    claim_type: str
    priority: str = "core"  # core / extended
    trigger_keywords: tuple[str, ...] = ()
    articles: tuple[ArticleRef, ...] = ()
    required_facts: tuple[str, ...] = ()
    elements: tuple[ElementSpec, ...] = ()
    evidence: tuple[EvidenceSpec, ...] = ()
    deadline_keys: tuple[str, ...] = ()
    calc_scenario: str | None = None
    related_issues: tuple[str, ...] = ()
    alternative_group: str = ""  # 同一组救济只能择一主张
    risk_level: RiskLevel = RiskLevel.NONE
    review_hint: str = ""
    note: str = ""


def E(key, label, *, required=True, burden=Burden.CLAIMANT, facts=(), evidence=(), note="") -> ElementSpec:
    return ElementSpec(key, label, required, burden, tuple(facts), tuple(evidence), note)


def V(key, label, *, kind="document", proves=(), note="") -> EvidenceSpec:
    return EvidenceSpec(key, label, kind, tuple(proves), note)


# ---------- 24 个争议焦点 ----------

ISSUES: dict[str, IssueSpec] = {
    "illegal_termination": IssueSpec(
        key="illegal_termination",
        label="违法解除或终止劳动合同",
        claim_type="termination",
        priority="core",
        trigger_keywords=("辞退", "开除", "解雇", "违法解除", "无故辞退", "末位淘汰", "强制离职", "让我走"),
        articles=(
            A(LCL, "第四十八条"), A(LCL, "第八十七条"), A(LCL, "第四十七条"),
            A(LCL, "第四十二条"), A(JI1, "第四十四条", role="evidence"),
        ),
        required_facts=("employment_start", "termination_date", "monthly_wage", "work_years",
                        "termination_reason", "special_protection", "continue_performance"),
        elements=(
            E("relation_exists", "劳动关系存在", facts=("employment_start",),
              evidence=("labor_contract", "payroll", "social_insurance")),
            E("termination_act", "用人单位作出解除/终止决定",
              facts=("termination_date", "termination_reason"),
              evidence=("termination_notice", "chat_record", "recording")),
            E("illegality", "解除理由或程序不符合法定情形", burden=Burden.EMPLOYER,
              facts=("termination_reason",),
              evidence=("termination_reason_doc", "rules", "attendance"),
              note="用人单位对解除合法性负举证责任；无理由、末位淘汰、程序违法通常构成违法解除。"),
            E("special_protection", "是否处于三期、医疗期、工伤等禁止解除情形", required=False,
              facts=("special_protection",),
              evidence=("pregnancy_proof", "medical_record", "injury_decision")),
            E("remedy_choice", "劳动者不要求继续履行或合同已不能继续履行", required=False,
              facts=("continue_performance",), evidence=("communication",)),
        ),
        evidence=(
            V("labor_contract", "劳动合同/入职登记", proves=("relation_exists",)),
            V("payroll", "工资流水/工资条", kind="record", proves=("relation_exists", "wage_base")),
            V("social_insurance", "社保缴费记录", kind="record", proves=("relation_exists",)),
            V("termination_notice", "解除/终止通知书", proves=("termination_act",)),
            V("chat_record", "微信/钉钉等沟通记录", kind="electronic", proves=("termination_act",)),
            V("recording", "谈话录音", kind="electronic", proves=("termination_act",)),
            V("termination_reason_doc", "解除理由/考核材料", proves=("illegality",)),
            V("rules", "规章制度/员工手册", proves=("illegality",)),
            V("attendance", "考勤记录", kind="record", proves=("illegality",)),
            V("pregnancy_proof", "怀孕/生育证明", proves=("special_protection",)),
            V("medical_record", "病历/病假材料", proves=("special_protection",)),
            V("injury_decision", "工伤认定决定", proves=("special_protection",)),
            V("communication", "继续履行/赔偿选择的沟通记录", kind="electronic", proves=("remedy_choice",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="illegal",
        related_issues=("severance", "maternity", "medical_period", "work_injury"),
        alternative_group="termination_remedy",
        risk_level=RiskLevel.HIGH,
        review_hint="合同约定的解除条件不得低于法定标准；出现“末位淘汰”“孕期辞退”“无理由辞退”直接判高。",
    ),

    "forced_resignation": IssueSpec(
        key="forced_resignation",
        label="被迫解除劳动合同（第38条）",
        claim_type="termination",
        priority="core",
        trigger_keywords=("被迫解除", "辞职", "不干了", "欠薪离职", "不缴社保离职", "第38条", "38条"),
        articles=(A(LCL, "第三十八条"), A(LCL, "第四十六条"), A(LCL, "第四十七条")),
        required_facts=("statutory_ground", "termination_date", "monthly_wage", "work_years"),
        elements=(
            E("statutory_ground", "存在未足额支付工资、未缴社保、劳动条件/规章制度违法等第38条情形",
              facts=("statutory_ground",), evidence=("payroll", "social_insurance", "labor_condition_evidence", "rules")),
            E("notice", "劳动者以该理由解除并通知用人单位",
              facts=("termination_date",),
              evidence=("resignation_notice", "delivery_proof", "chat_record")),
            E("causal_link", "解除理由与第38条情形对应", facts=("statutory_ground",), evidence=("resignation_notice",)),
            E("tenure_wage", "工作年限与月工资", facts=("work_years", "monthly_wage"),
              evidence=("labor_contract", "payroll")),
        ),
        evidence=(
            V("payroll", "工资流水/欠薪记录", kind="record", proves=("statutory_ground",)),
            V("social_insurance", "社保缴费记录", kind="record", proves=("statutory_ground",)),
            V("labor_condition_evidence", "劳动条件/调岗降薪证据", proves=("statutory_ground",)),
            V("rules", "违法规章制度", proves=("statutory_ground",)),
            V("resignation_notice", "被迫解除通知书", proves=("notice", "causal_link")),
            V("delivery_proof", "EMS/邮件/聊天送达凭证", kind="electronic", proves=("notice",)),
            V("chat_record", "沟通记录", kind="electronic", proves=("notice",)),
            V("labor_contract", "劳动合同", proves=("tenure_wage",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="negotiate",
        related_issues=("wage_arrears", "social_insurance", "rules_violation", "contract_change"),
        alternative_group="termination_remedy",
        risk_level=RiskLevel.HIGH,
        note="第38条被迫解除按 N 计算经济补偿；compensation.py 暂用 negotiate 承载，后续增加 forced_resignation 场景。",
    ),

    "severance": IssueSpec(
        key="severance",
        label="经济补偿（N）",
        claim_type="compensation",
        priority="core",
        trigger_keywords=(
            "经济补偿", "补偿金", "N", "协商解除", "裁员", "合同到期",
            "不能胜任", "客观情况", "情势变更", "经济性裁员", "试用期解除",
            "不符合录用条件", "严重违纪", "严重违反", "严重失职",
        ),
        articles=(A(LCL, "第四十六条"), A(LCL, "第四十七条")),
        required_facts=("termination_type", "work_years", "monthly_wage", "local_avg_wage", "high_wage"),
        elements=(
            E("ground_46", "解除/终止情形属于第46条应当支付经济补偿的情形", facts=("termination_type",),
              evidence=("termination_notice", "termination_reason_doc")),
            E("tenure", "工作年限", facts=("work_years",), evidence=("labor_contract", "tenure_proof")),
            E("wage_base", "解除前十二个月平均工资", facts=("monthly_wage",), evidence=("payroll",)),
            E("cap", "是否触发三倍封顶/十二年上限", required=False,
              facts=("local_avg_wage", "high_wage"), evidence=("local_avg_wage_doc",)),
        ),
        evidence=(
            V("termination_notice", "解除/终止通知", proves=("ground_46",)),
            V("termination_reason_doc", "解除理由材料", proves=("ground_46",)),
            V("labor_contract", "劳动合同", proves=("tenure",)),
            V("tenure_proof", "入职登记/社保记录", kind="record", proves=("tenure",)),
            V("payroll", "工资流水/工资条", kind="record", proves=("wage_base",)),
            V("local_avg_wage_doc", "当地上年度职工月平均工资", proves=("cap",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="negotiate",
        related_issues=("illegal_termination", "forced_resignation", "contract_renewal"),
        alternative_group="termination_remedy",
        risk_level=RiskLevel.MEDIUM,
        note="协商/裁员/不能胜任/客观变化等情形共用 N 引擎；具体 scenario 由焦点与事实决定。",
    ),

    "probation": IssueSpec(
        key="probation",
        label="试用期违法",
        claim_type="contract",
        priority="core",
        trigger_keywords=("试用期", "试用", "转正"),
        articles=(A(LCL, "第十九条"), A(LCL, "第二十条"), A(LCL, "第八十三条")),
        required_facts=("contract_term", "probation_months", "probation_wage", "regular_wage",
                        "local_min_wage", "probation_performed"),
        elements=(
            E("term_known", "合同期限可确定", facts=("contract_term",), evidence=("labor_contract",)),
            E("length_cap", "试用期是否超过法定上限", facts=("probation_months", "contract_term"),
              evidence=("labor_contract",)),
            E("wage_floor", "试用期工资是否低于转正工资80%或当地最低工资",
              facts=("probation_wage", "regular_wage", "local_min_wage"),
              evidence=("payroll", "local_min_wage_doc")),
            E("performed", "违法约定的试用期是否已经履行", facts=("probation_performed",),
              evidence=("labor_contract", "payroll")),
        ),
        evidence=(
            V("labor_contract", "劳动合同", proves=("term_known", "length_cap", "performed")),
            V("payroll", "工资流水/工资条", kind="record", proves=("wage_floor", "performed")),
            V("assessment_record", "试用期考核记录", proves=("performed",)),
            V("local_min_wage_doc", "当地最低工资标准", proves=("wage_floor",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="probation_compensation",
        related_issues=("no_written_contract", "minimum_wage"),
        risk_level=RiskLevel.HIGH,
        note="赔偿金=试用期满月工资×已履行的超过法定试用期的期间；需在 compensation.py 增加该计算器。",
    ),

    "no_written_contract": IssueSpec(
        key="no_written_contract",
        label="未订立书面劳动合同二倍工资",
        claim_type="contract",
        priority="core",
        trigger_keywords=("没签合同", "未签合同", "没有签合同", "二倍工资", "双倍工资", "书面劳动合同"),
        articles=(A(LCL, "第十条"), A(LCL, "第八十二条"), A(JI2, "第六条"), A(JI2, "第七条")),
        required_facts=("employment_start", "written_contract", "unsigned_months", "monthly_wage", "employee_fault"),
        elements=(
            E("employment_start", "用工之日起建立劳动关系", facts=("employment_start",),
              evidence=("onboarding_record", "payroll", "attendance")),
            E("no_written", "超过一个月未订立书面劳动合同", facts=("written_contract", "unsigned_months"),
              evidence=("labor_contract", "chat_record")),
            E("one_month_to_one_year", "未签期间在用工满一个月次日至满一年前", facts=("unsigned_months",)),
            E("fault", "非劳动者故意或重大过失", burden=Burden.EMPLOYER,
              facts=("employee_fault",), evidence=("onboarding_record", "chat_record")),
            E("amount", "二倍工资差额计算", facts=("monthly_wage", "unsigned_months"), evidence=("payroll",)),
        ),
        evidence=(
            V("onboarding_record", "入职登记/录用通知", proves=("employment_start", "fault")),
            V("payroll", "工资流水/工资条", kind="record", proves=("employment_start", "amount")),
            V("attendance", "考勤记录", kind="record", proves=("employment_start",)),
            V("chat_record", "沟通记录", kind="electronic", proves=("no_written", "fault")),
            V("labor_contract", "已签/未签的书面合同", proves=("no_written",)),
            V("social_insurance", "社保记录", kind="record", proves=("employment_start",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="double_wage",
        related_issues=("no_fixed_term", "employment_relation"),
        risk_level=RiskLevel.HIGH,
        note="二倍工资按月计算；时效起算存在地区差异，需按当地裁审口径提示。",
    ),

    "wage_arrears": IssueSpec(
        key="wage_arrears",
        label="拖欠或克扣工资",
        claim_type="wage",
        priority="core",
        trigger_keywords=("欠薪", "拖欠", "克扣", "不发工资", "降薪", "欠工资", "结工资"),
        articles=(A(LABOR, "第五十条"), A(LCL, "第三十条"), A(LCL, "第八十五条"), A(WAGE, "第九条")),
        required_facts=("monthly_wage", "unpaid_period", "paid_amount", "unpaid_amount", "termination_date"),
        elements=(
            E("relation", "劳动关系存在", facts=("employment_start",), evidence=("labor_contract", "payroll")),
            E("wage_standard", "约定/实际工资标准", facts=("monthly_wage",), evidence=("payroll", "wage_rules")),
            E("unpaid", "存在应付未付事实", facts=("unpaid_period", "unpaid_amount"),
              evidence=("payroll", "bank_statement", "attendance")),
            E("amount", "欠付金额可计算", facts=("paid_amount", "unpaid_amount"), evidence=("payroll", "bank_statement")),
            E("non_employee_fault", "非因劳动者原因造成", burden=Burden.EMPLOYER, facts=("unpaid_period",)),
        ),
        evidence=(
            V("labor_contract", "劳动合同", proves=("relation",)),
            V("payroll", "工资条/工资表", kind="record", proves=("relation", "wage_standard", "unpaid", "amount")),
            V("bank_statement", "银行流水", kind="record", proves=("unpaid", "amount")),
            V("attendance", "考勤记录", kind="record", proves=("unpaid",)),
            V("wage_rules", "工资制度/绩效考核办法", proves=("wage_standard",)),
            V("demand_record", "催告记录", kind="electronic", proves=("unpaid",)),
        ),
        deadline_keys=("arbitration_1y", "arbitration_wage_termination_1y"),
        calc_scenario="wage_arrears",
        related_issues=("minimum_wage", "overtime", "forced_resignation"),
        risk_level=RiskLevel.HIGH,
        note="本金=欠付工资；加付赔偿金50%-100%需劳动行政部门责令后逾期不支付才产生，需在计算器中单列。",
    ),

    "overtime": IssueSpec(
        key="overtime",
        label="加班费",
        claim_type="wage",
        priority="core",
        trigger_keywords=("加班", "加班费", "996", "超时", "值班", "调休"),
        articles=(A(LABOR, "第四十四条"), A(LABOR, "第四十一条"), A(LCL, "第三十一条"), A(LCL, "第八十五条")),
        required_facts=("work_hours_system", "overtime_normal_hours", "overtime_rest_hours",
                        "overtime_legal_hours", "monthly_wage", "overtime_paid"),
        elements=(
            E("overtime_fact", "存在用人单位安排的加班事实", facts=("overtime_normal_hours", "overtime_rest_hours", "overtime_legal_hours"),
              evidence=("attendance", "schedule", "chat_record", "witness")),
            E("hours", "加班类型与时长可区分", facts=("overtime_normal_hours", "overtime_rest_hours", "overtime_legal_hours"),
              evidence=("attendance", "schedule", "overtime_approval")),
            E("rate_base", "加班费计算基数", facts=("monthly_wage",), evidence=("payroll", "wage_rules")),
            E("unpaid", "未支付或未足额支付", facts=("overtime_paid",), evidence=("payroll",)),
            E("approval", "是否经过审批/制度安排", required=False, facts=("work_hours_system",),
              evidence=("overtime_approval", "rules")),
        ),
        evidence=(
            V("attendance", "考勤/打卡记录", kind="record", proves=("overtime_fact", "hours")),
            V("schedule", "排班表", kind="record", proves=("overtime_fact", "hours")),
            V("overtime_approval", "加班审批单", proves=("hours", "approval")),
            V("payroll", "工资条/工资流水", kind="record", proves=("rate_base", "unpaid")),
            V("wage_rules", "工资/加班制度", proves=("rate_base", "approval")),
            V("chat_record", "工作群指令", kind="electronic", proves=("overtime_fact",)),
            V("witness", "同事证言", kind="witness", proves=("overtime_fact",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="overtime",
        related_issues=("work_hours", "wage_arrears"),
        risk_level=RiskLevel.MEDIUM,
        note="工作日150%、休息日200%、法定节假日300%；先区分情形，禁止一刀切。",
    ),

    "annual_leave": IssueSpec(
        key="annual_leave",
        label="未休年休假工资",
        claim_type="wage",
        priority="core",
        trigger_keywords=("年假", "年休假", "未休", "带薪年假"),
        articles=(A(ANNUAL, "第三条"), A(ANNUAL, "第五条"), A(LABOR, "第四十五条")),
        required_facts=("total_work_years", "annual_leave_days", "annual_leave_taken", "monthly_wage", "leave_year"),
        elements=(
            E("tenure", "累计工作年限", facts=("total_work_years",), evidence=("social_insurance", "tenure_proof")),
            E("entitlement", "应休年休假天数", facts=("annual_leave_days",), evidence=("tenure_proof", "rules")),
            E("taken", "已休天数", facts=("annual_leave_taken",), evidence=("leave_request", "attendance")),
            E("unused", "未休天数", facts=("annual_leave_days", "annual_leave_taken"), evidence=("leave_request",)),
            E("wage_base", "日工资基数", facts=("monthly_wage",), evidence=("payroll",)),
        ),
        evidence=(
            V("social_insurance", "社保/工作年限记录", kind="record", proves=("tenure",)),
            V("tenure_proof", "历次劳动合同/离职证明", proves=("tenure", "entitlement")),
            V("rules", "年休假制度", proves=("entitlement",)),
            V("leave_request", "年假申请/审批记录", proves=("taken", "unused")),
            V("attendance", "考勤记录", kind="record", proves=("taken",)),
            V("payroll", "工资流水", kind="record", proves=("wage_base",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="annual_leave",
        related_issues=("wage_arrears", "termination_certificate"),
        risk_level=RiskLevel.MEDIUM,
        note="应休未休按日工资300%支付（含已付工资，实为额外200%）；跨年度安排需按当地口径判断。",
    ),

    "social_insurance": IssueSpec(
        key="social_insurance",
        label="未缴或断缴社会保险",
        claim_type="social",
        priority="core",
        trigger_keywords=("社保", "社会保险", "五险", "断缴", "补缴", "不缴社保"),
        articles=(A(SOCIAL, "第五十八条"), A(SOCIAL, "第六十条"), A(SOCIAL, "第六十三条"),
                  A(LCL, "第三十八条"), A(LCL, "第四十六条")),
        required_facts=("social_insurance_status", "unpaid_period", "forced_resignation", "monthly_wage", "work_years"),
        elements=(
            E("relation", "劳动关系存在", facts=("employment_start",), evidence=("labor_contract", "payroll")),
            E("non_payment", "未缴/断缴/未足额缴纳", facts=("social_insurance_status",),
              evidence=("social_insurance_record", "payroll")),
            E("period", "未缴期间", facts=("unpaid_period",), evidence=("social_insurance_record",)),
            E("loss_or_forced", "造成待遇损失或劳动者据此被迫解除", facts=("forced_resignation",),
              evidence=("resignation_notice", "medical_record", "social_insurance_record")),
        ),
        evidence=(
            V("labor_contract", "劳动合同", proves=("relation",)),
            V("payroll", "工资流水", kind="record", proves=("relation", "non_payment")),
            V("social_insurance_record", "社保缴费记录", kind="record", proves=("non_payment", "period")),
            V("resignation_notice", "被迫解除通知", proves=("loss_or_forced",)),
            V("medical_record", "医疗/生育等待遇损失材料", proves=("loss_or_forced",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario=None,
        related_issues=("forced_resignation", "work_injury", "maternity"),
        risk_level=RiskLevel.HIGH,
        note="补缴通常走社保征收机构/劳动监察；仲裁可主张被迫解除经济补偿或待遇损失，不能把补缴简单算成现金赔偿。",
    ),

    "work_injury": IssueSpec(
        key="work_injury",
        label="工伤认定与工伤保险待遇",
        claim_type="injury",
        priority="core",
        trigger_keywords=("工伤", "受伤", "职业病", "伤残", "工伤认定", "劳动能力鉴定", "猝死"),
        articles=(A(INJURY, "第十七条"), A(INJURY, "第二十一条"), A(INJURY, "第二十三条"),
                  A(INJURY, "第三十三条"), A(INJURY, "第三十七条"), A(INJURY, "第六十二条"),
                  A(SOCIAL, "第三十六条")),
        required_facts=("work_injury_date", "injury_recognition", "injury_grade", "monthly_wage",
                        "insurance_status", "region"),
        elements=(
            E("relation", "劳动关系存在", facts=("employment_start",), evidence=("labor_contract", "payroll", "social_insurance")),
            E("accident", "工作时间、工作场所、工作原因受到事故伤害/患职业病",
              facts=("work_injury_date",), evidence=("medical_record", "attendance", "witness")),
            E("recognition", "工伤认定", facts=("injury_recognition",), evidence=("injury_decision",)),
            E("appraisal", "劳动能力鉴定", required=False, facts=("injury_grade",), evidence=("appraisal",)),
            E("benefits", "待遇项目与标准", facts=("monthly_wage", "insurance_status", "region"),
              evidence=("payroll", "social_insurance_record", "local_injury_standard")),
        ),
        evidence=(
            V("labor_contract", "劳动合同", proves=("relation",)),
            V("payroll", "工资流水", kind="record", proves=("relation", "benefits")),
            V("social_insurance", "社保缴费记录", kind="record", proves=("relation", "benefits")),
            V("medical_record", "病历/诊断证明", proves=("accident",)),
            V("attendance", "考勤记录", kind="record", proves=("accident",)),
            V("witness", "同事证言", kind="witness", proves=("accident",)),
            V("injury_decision", "工伤认定决定书", proves=("recognition",)),
            V("appraisal", "劳动能力鉴定结论", kind="expert", proves=("appraisal",)),
            V("local_injury_standard", "省级工伤补助金标准", proves=("benefits",)),
        ),
        deadline_keys=("injury_recognition_employer_30d", "injury_recognition_employee_1y", "sick_leave_12m"),
        calc_scenario="work_injury",
        related_issues=("social_insurance", "medical_period"),
        risk_level=RiskLevel.HIGH,
        note="当前计算器只算一次性伤残补助金；一次性工伤医疗补助金、一次性伤残就业补助金、护理费等按省级标准另算。",
    ),

    "maternity": IssueSpec(
        key="maternity",
        label="女职工三期保护",
        claim_type="termination",
        priority="core",
        trigger_keywords=("怀孕", "孕期", "产期", "哺乳", "产假", "三期", "生育"),
        articles=(A(MATERNITY, "第五条"), A(MATERNITY, "第七条"),
                  A(LCL, "第四十二条"), A(LCL, "第四十五条"), A(LCL, "第八十七条")),
        required_facts=("pregnancy_status", "termination_date", "monthly_wage", "work_years", "maternity_leave_days"),
        elements=(
            E("three_periods", "处于孕期/产期/哺乳期", facts=("pregnancy_status",),
              evidence=("pregnancy_proof", "birth_record")),
            E("adverse_action", "降薪、辞退或解除劳动合同", facts=("termination_date",),
              evidence=("termination_notice", "payroll")),
            E("illegality", "违反三期保护规定", burden=Burden.EMPLOYER, facts=("pregnancy_status",),
              evidence=("pregnancy_proof", "termination_notice")),
            E("remedy", "继续履行或2N赔偿", facts=("continue_performance", "work_years", "monthly_wage"),
              evidence=("labor_contract", "payroll")),
        ),
        evidence=(
            V("pregnancy_proof", "怀孕/产检证明", proves=("three_periods", "illegality")),
            V("birth_record", "生育/产假记录", proves=("three_periods",)),
            V("termination_notice", "解除/降薪通知", proves=("adverse_action", "illegality")),
            V("payroll", "工资流水", kind="record", proves=("adverse_action", "remedy")),
            V("leave_record", "产假/哺乳假记录", proves=("three_periods",)),
            V("labor_contract", "劳动合同", proves=("remedy",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="maternity",
        related_issues=("illegal_termination", "social_insurance"),
        alternative_group="termination_remedy",
        risk_level=RiskLevel.HIGH,
        note="三期违法解除按2N；产假天数按《女职工劳动保护特别规定》第七条及地方奖励假叠加。",
    ),

    "non_compete": IssueSpec(
        key="non_compete",
        label="竞业限制",
        claim_type="contract",
        priority="core",
        trigger_keywords=("竞业", "竞业限制", "保密协议", "竞业补偿", "竞业违约金"),
        articles=(A(LCL, "第二十三条"), A(LCL, "第二十四条"),
                  A(JI1, "第三十六条"), A(JI1, "第三十八条"),
                  A(JI2, "第十三条"), A(JI2, "第十四条"), A(JI2, "第十五条")),
        required_facts=("non_compete_agreement", "non_compete_compensation", "non_compete_breach",
                        "monthly_wage", "region_min_wage"),
        elements=(
            E("agreement", "存在竞业限制约定", facts=("non_compete_agreement",), evidence=("agreement",)),
            E("eligible_person", "劳动者属于高管/高技/其他负保密义务人员", facts=("position",),
              evidence=("labor_contract", "position_description")),
            E("scope_term", "范围、地域、期限是否合理（期限不超过二年）",
              facts=("non_compete_agreement",), evidence=("agreement",)),
            E("compensation", "是否按月支付经济补偿", facts=("non_compete_compensation",),
              evidence=("compensation_record", "payroll")),
            E("breach", "是否存在违约行为/劳动者是否履行", facts=("non_compete_breach",),
              evidence=("new_employment", "breach_evidence", "social_insurance_record")),
        ),
        evidence=(
            V("agreement", "竞业限制协议/条款", proves=("agreement", "scope_term")),
            V("labor_contract", "劳动合同", proves=("eligible_person",)),
            V("position_description", "岗位说明", proves=("eligible_person",)),
            V("compensation_record", "竞业补偿支付记录", kind="record", proves=("compensation",)),
            V("payroll", "工资流水", kind="record", proves=("compensation",)),
            V("new_employment", "新单位入职/社保记录", kind="record", proves=("breach",)),
            V("breach_evidence", "违约证据", kind="electronic", proves=("breach",)),
        ),
        deadline_keys=("non_compete_term_2y", "non_compete_nonpayment_3m", "arbitration_1y"),
        calc_scenario="non_compete_compensation",
        related_issues=("service_period", "penalty_deposit"),
        risk_level=RiskLevel.HIGH,
        note="未约定补偿时按离职前十二个月平均工资30%/月，且不低于劳动合同履行地最低工资；三个月未付可请求解除。",
    ),

    "service_period": IssueSpec(
        key="service_period",
        label="服务期与培训违约金",
        claim_type="contract",
        priority="extended",
        trigger_keywords=("服务期", "培训", "培训费", "专项培训", "服务期违约金"),
        articles=(A(LCL, "第二十二条"), A(JI2, "第十二条")),
        required_facts=("training_cost", "service_term", "service_remaining", "breach"),
        elements=(
            E("training_cost", "用人单位提供专项培训费用", facts=("training_cost",),
              evidence=("training_agreement", "training_cost_receipt")),
            E("service_term", "约定服务期", facts=("service_term",), evidence=("service_term_clause",)),
            E("breach", "劳动者违反服务期约定", facts=("breach",), evidence=("resignation_date",)),
            E("amortization", "违约金不超过培训费用并按未履行期限分摊",
              facts=("service_remaining",), evidence=("training_cost_receipt", "service_term_clause")),
        ),
        evidence=(
            V("training_agreement", "培训协议", proves=("training_cost", "service_term")),
            V("training_cost_receipt", "培训费用凭证", proves=("training_cost", "amortization")),
            V("service_term_clause", "服务期条款", proves=("service_term", "amortization")),
            V("resignation_date", "离职时间证明", proves=("breach",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="service_period_penalty",
        related_issues=("non_compete", "penalty_deposit"),
        risk_level=RiskLevel.MEDIUM,
    ),

    "penalty_deposit": IssueSpec(
        key="penalty_deposit",
        label="违法违约金、押金或扣押证件",
        claim_type="contract",
        priority="extended",
        trigger_keywords=("押金", "保证金", "扣押证件", "服装费", "体检费", "违法违约金"),
        articles=(A(LCL, "第九条"), A(LCL, "第二十五条"), A(LCL, "第八十四条")),
        required_facts=("deposit_amount", "deposit_type", "illegal_penalty"),
        elements=(
            E("collection", "收取财物或扣押证件", facts=("deposit_amount", "deposit_type"),
              evidence=("receipt", "transfer_record", "id_record")),
            E("illegal_penalty", "约定由劳动者承担违约金不属于服务期/竞业限制两种法定情形",
              facts=("illegal_penalty",), evidence=("contract_clause",)),
            E("amount", "金额可确定", facts=("deposit_amount",), evidence=("receipt", "transfer_record")),
        ),
        evidence=(
            V("receipt", "收据/押金条", proves=("collection", "amount")),
            V("transfer_record", "转账记录", kind="record", proves=("collection", "amount")),
            V("contract_clause", "违约金/押金条款", proves=("illegal_penalty",)),
            V("id_record", "证件扣押记录", proves=("collection",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="refund",
        related_issues=("service_period", "non_compete"),
        risk_level=RiskLevel.HIGH,
    ),

    "labor_dispatch": IssueSpec(
        key="labor_dispatch",
        label="劳务派遣",
        claim_type="relation",
        priority="extended",
        trigger_keywords=("劳务派遣", "派遣", "用工单位", "同工同酬"),
        articles=(A(LCL, "第五十七条"), A(LCL, "第五十八条"), A(LCL, "第六十条"),
                  A(LCL, "第六十二条"), A(LCL, "第六十三条"), A(LCL, "第六十六条"),
                  A(LCL, "第六十七条"), A(LCL, "第九十二条"), A(ARB, "第二十二条")),
        required_facts=("dispatch_agreement", "position_scope", "monthly_wage", "actual_management"),
        elements=(
            E("dispatch_relation", "存在劳务派遣关系", facts=("dispatch_agreement",),
              evidence=("dispatch_agreement", "labor_contract")),
            E("position_scope", "岗位是否属于临时性/辅助性/替代性", facts=("position_scope",),
              evidence=("position_description",)),
            E("equal_pay", "同工同酬/工资支付", facts=("monthly_wage",), evidence=("payroll",)),
            E("joint_liability", "派遣单位与用工单位的责任", facts=("actual_management",),
              evidence=("management_record", "dispatch_agreement")),
        ),
        evidence=(
            V("dispatch_agreement", "劳务派遣协议", proves=("dispatch_relation", "joint_liability")),
            V("labor_contract", "劳动合同", proves=("dispatch_relation",)),
            V("position_description", "岗位说明", proves=("position_scope",)),
            V("payroll", "工资流水", kind="record", proves=("equal_pay",)),
            V("management_record", "用工单位管理记录", kind="record", proves=("joint_liability",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario=None,
        related_issues=("employment_relation", "social_insurance"),
        risk_level=RiskLevel.MEDIUM,
    ),

    "part_time": IssueSpec(
        key="part_time",
        label="非全日制用工",
        claim_type="relation",
        priority="extended",
        trigger_keywords=("非全日制", "兼职", "小时工", "每天几小时"),
        articles=(A(LCL, "第六十八条"), A(LCL, "第六十九条"), A(LCL, "第七十条"),
                  A(LCL, "第七十一条"), A(LCL, "第七十二条")),
        required_facts=("daily_hours", "weekly_hours", "pay_cycle", "written_contract", "probation"),
        elements=(
            E("hours", "平均每日不超过四小时、每周不超过二十四小时",
              facts=("daily_hours", "weekly_hours"), evidence=("attendance", "schedule")),
            E("pay_cycle", "劳动报酬结算支付周期不超过十五日", facts=("pay_cycle",), evidence=("payroll",)),
            E("no_probation", "不得约定试用期", facts=("probation",), evidence=("labor_contract",)),
            E("termination", "任何一方可随时通知终止，不支付经济补偿", facts=("termination_date",),
              evidence=("termination_notice",)),
        ),
        evidence=(
            V("attendance", "考勤记录", kind="record", proves=("hours",)),
            V("schedule", "排班表", kind="record", proves=("hours",)),
            V("payroll", "工资流水", kind="record", proves=("pay_cycle",)),
            V("labor_contract", "非全日制合同/协议", proves=("no_probation",)),
            V("termination_notice", "终止通知", proves=("termination",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario=None,
        related_issues=("overtime", "employment_relation"),
        risk_level=RiskLevel.MEDIUM,
        note="名为非全日制、实际工时超标或按月结算的，可能被认定为全日制劳动关系。",
    ),

    "employment_relation": IssueSpec(
        key="employment_relation",
        label="劳动关系确认与用工主体责任",
        claim_type="relation",
        priority="extended",
        trigger_keywords=("劳动关系", "确认劳动关系", "外包", "挂靠", "平台", "骑手", "主播",
                          "承揽", "包工头", "关联公司", "混同用工"),
        articles=(A(LCL, "第七条"), A(LCL, "第十条"), A(JI2, "第一条"), A(JI2, "第二条"), A(JI2, "第三条")),
        required_facts=("employment_management", "work_content", "payment", "contract_social"),
        elements=(
            E("parties", "招用与责任主体", facts=("employment_management",), evidence=("recruitment", "business_license")),
            E("management", "劳动管理（考勤、排班、请假、奖惩）", facts=("employment_management",),
              evidence=("attendance", "work_group", "rules")),
            E("work_content", "工作内容属于用人单位业务组成部分", facts=("work_content",),
              evidence=("position_description", "work_product")),
            E("payment", "报酬支付", facts=("payment",), evidence=("payroll", "bank_statement")),
            E("contract_social", "合同与社保", facts=("contract_social",), evidence=("labor_contract", "social_insurance")),
        ),
        evidence=(
            V("recruitment", "招聘/录用记录", proves=("parties",)),
            V("business_license", "营业执照/工商登记", proves=("parties",)),
            V("attendance", "考勤记录", kind="record", proves=("management",)),
            V("work_group", "工作群指令", kind="electronic", proves=("management",)),
            V("rules", "规章制度/奖惩记录", proves=("management",)),
            V("position_description", "岗位说明/业务派单", proves=("work_content",)),
            V("work_product", "工作成果", proves=("work_content",)),
            V("payroll", "工资流水", kind="record", proves=("payment",)),
            V("labor_contract", "劳动合同/劳务协议", proves=("contract_social",)),
            V("social_insurance", "社保记录", kind="record", proves=("contract_social",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario=None,
        related_issues=("labor_dispatch", "part_time", "work_injury"),
        risk_level=RiskLevel.MEDIUM,
        note="“承担用工主体责任”不等于“确认劳动关系”，两者不能混写；确认劳动关系是否受仲裁时效限制存在争议。",
    ),

    "medical_period": IssueSpec(
        key="medical_period",
        label="医疗期与医疗期满解除",
        claim_type="termination",
        priority="extended",
        trigger_keywords=("医疗期", "病假", "患病", "非因工负伤", "医疗期满"),
        articles=(A(LCL, "第四十条"), A(LCL, "第四十二条"), A(LCL, "第四十六条"), A(LCL, "第四十七条"),
                  A(MEDICAL, "第二条"), A(MEDICAL, "第三条"), A(MEDICAL, "第四条")),
        required_facts=("medical_condition", "medical_period", "termination_date", "monthly_wage",
                        "work_years", "company_years", "reassignment"),
        elements=(
            E("illness", "患病或非因工负伤", facts=("medical_condition",), evidence=("medical_record", "sick_leave")),
            E("medical_period", "医疗期长度", facts=("medical_period", "work_years", "company_years"),
              evidence=("medical_record", "medical_period_calc")),
            E("inability", "医疗期满不能从事原工作，也不能从事另行安排的工作", facts=("reassignment",),
              evidence=("reassignment_notice", "medical_record")),
            E("procedure", "提前三十日书面通知或额外支付一个月工资", facts=("termination_date",),
              evidence=("termination_notice",)),
            E("remedy", "经济补偿（N+1）", facts=("work_years", "monthly_wage"), evidence=("labor_contract", "payroll")),
        ),
        evidence=(
            V("medical_record", "病历/诊断证明", proves=("illness", "medical_period", "inability")),
            V("sick_leave", "病假条/请假记录", proves=("illness",)),
            V("medical_period_calc", "医疗期计算材料", kind="record", proves=("medical_period",)),
            V("reassignment_notice", "调岗/另行安排通知", proves=("inability",)),
            V("termination_notice", "解除通知", proves=("procedure",)),
            V("labor_contract", "劳动合同", proves=("remedy",)),
            V("payroll", "工资流水", kind="record", proves=("remedy",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario="medical",
        related_issues=("illegal_termination", "severance", "work_injury"),
        alternative_group="termination_remedy",
        risk_level=RiskLevel.HIGH,
        note="医疗期长度按实际工作年限和本单位工作年限分档（3-24个月）；医疗期满解除为N，未提前30日书面通知的另加1个月代通知金（N+1）。",
    ),

    "rules_violation": IssueSpec(
        key="rules_violation",
        label="规章制度违法或解除依据不成立",
        claim_type="termination",
        priority="extended",
        trigger_keywords=("员工手册", "规章制度", "严重违纪", "罚款", "末位淘汰", "公示", "民主程序"),
        articles=(A(LCL, "第四条"), A(LCL, "第三十八条"), A(LCL, "第三十九条"),
                  A(LCL, "第八十条"), A(JI1, "第五十条")),
        required_facts=("rules_exist", "democratic_process", "publicity", "rule_content",
                        "employee_notice", "termination_reason"),
        elements=(
            E("rule_exists", "存在规章制度/员工手册", facts=("rules_exist",), evidence=("employee_handbook",)),
            E("democratic_process", "涉及切身利益的制度经民主程序", facts=("democratic_process",),
              evidence=("employee_congress_record",)),
            E("publicity", "已公示或告知劳动者", facts=("publicity", "employee_notice"),
              evidence=("publicity_signature", "training_record")),
            E("legality", "制度内容不违反法律、法规", facts=("rule_content",), evidence=("employee_handbook",)),
            E("application", "解除依据与制度条款对应", facts=("termination_reason",), evidence=("termination_notice",)),
        ),
        evidence=(
            V("employee_handbook", "员工手册/规章制度", proves=("rule_exists", "legality")),
            V("employee_congress_record", "职工代表大会/全体职工讨论记录", proves=("democratic_process",)),
            V("publicity_signature", "公示/签收记录", proves=("publicity",)),
            V("training_record", "培训/考试记录", proves=("publicity", "employee_notice")),
            V("termination_notice", "解除通知", proves=("application",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario=None,
        related_issues=("forced_resignation", "illegal_termination"),
        risk_level=RiskLevel.HIGH,
        note="制度未经民主程序或未公示，通常不能作为解除依据；若制度违法损害权益，劳动者可被迫解除并主张N。",
    ),

    "termination_certificate": IssueSpec(
        key="termination_certificate",
        label="离职证明、档案和社保转移",
        claim_type="procedure",
        priority="extended",
        trigger_keywords=("离职证明", "解除证明", "档案", "社保转移", "离职手续"),
        articles=(A(LCL, "第五十条"), A(LCL, "第八十九条")),
        required_facts=("termination_date", "termination_certificate", "transfer_done", "loss"),
        elements=(
            E("termination", "劳动合同已解除/终止", facts=("termination_date",), evidence=("termination_notice",)),
            E("certificate", "未出具解除/终止证明", facts=("termination_certificate",), evidence=("demand_record",)),
            E("transfer", "未在十五日内办理档案和社保转移", facts=("transfer_done",),
              evidence=("social_insurance_record", "demand_record")),
            E("loss", "造成劳动者损失", facts=("loss",), evidence=("new_employment", "loss_proof")),
        ),
        evidence=(
            V("termination_notice", "解除/终止通知", proves=("termination",)),
            V("demand_record", "催告记录", kind="electronic", proves=("certificate", "transfer")),
            V("social_insurance_record", "社保记录", kind="record", proves=("transfer",)),
            V("new_employment", "新单位录用/入职材料", proves=("loss",)),
            V("loss_proof", "损失证明", proves=("loss",)),
        ),
        deadline_keys=("termination_transfer_15d", "arbitration_1y"),
        calc_scenario=None,
        related_issues=("severance", "social_insurance"),
        risk_level=RiskLevel.MEDIUM,
    ),

    "contract_change": IssueSpec(
        key="contract_change",
        label="调岗降薪或变更劳动合同",
        claim_type="contract",
        priority="extended",
        trigger_keywords=("调岗", "降薪", "变更合同", "调整岗位", "工作地点变更"),
        articles=(A(LCL, "第三十五条"), A(LCL, "第四十条"), A(LCL, "第三十八条")),
        required_facts=("change_content", "consent", "written_form", "reasonableness", "objection"),
        elements=(
            E("change", "存在调岗/降薪/工作地点变更", facts=("change_content",), evidence=("change_notice", "payroll")),
            E("consent", "是否协商一致", facts=("consent",), evidence=("chat_record", "change_notice")),
            E("writing", "是否采用书面形式", facts=("written_form",), evidence=("change_notice", "labor_contract")),
            E("reasonableness", "变更是否具有合理性", facts=("reasonableness",),
              evidence=("position_description", "change_notice")),
            E("objection", "劳动者是否明确提出异议", facts=("objection",), evidence=("chat_record", "objection_notice")),
        ),
        evidence=(
            V("change_notice", "调岗/降薪通知", proves=("change", "writing", "reasonableness")),
            V("payroll", "工资流水", kind="record", proves=("change",)),
            V("chat_record", "沟通记录", kind="electronic", proves=("consent", "objection")),
            V("labor_contract", "劳动合同", proves=("writing",)),
            V("position_description", "原岗位说明", proves=("reasonableness",)),
            V("objection_notice", "异议通知", proves=("objection",)),
        ),
        deadline_keys=("arbitration_1y",),
        calc_scenario=None,
        related_issues=("forced_resignation", "wage_arrears", "rules_violation"),
        risk_level=RiskLevel.HIGH,
        note="未经协商一致的单方调岗降薪通常不合法；若构成被迫解除，可按N主张经济补偿。",
    ),

    "minimum_wage": IssueSpec(
        key="minimum_wage",
        label="低于最低工资标准",
        claim_type="wage",
        priority="extended",
        trigger_keywords=("最低工资", "低于最低工资", "工资太低"),
        articles=(A(LABOR, "第四十八条"), A(LABOR, "第四十九条"),
                  A(MINWAGE, "第三条"), A(MINWAGE, "第五条"), A(MINWAGE, "第六条"),
                  A(LCL, "第八十五条")),
        required_facts=("monthly_wage", "local_min_wage", "work_hours", "unpaid_period"),
        elements=(
            E("wage_below", "正常工作时间工资低于当地最低工资", facts=("monthly_wage", "local_min_wage"),
              evidence=("payroll", "local_min_wage_doc")),
            E("period", "低于标准的期间", facts=("unpaid_period",), evidence=("payroll", "attendance")),
            E("difference", "差额可计算", facts=("monthly_wage", "local_min_wage"), evidence=("payroll",)),
        ),
        evidence=(
            V("payroll", "工资流水/工资条", kind="record", proves=("wage_below", "period", "difference")),
            V("local_min_wage_doc", "当地最低工资标准", proves=("wage_below", "difference")),
            V("attendance", "考勤记录", kind="record", proves=("period",)),
        ),
        deadline_keys=("arbitration_1y", "arbitration_wage_termination_1y"),
        calc_scenario="minimum_wage",
        related_issues=("wage_arrears", "probation"),
        risk_level=RiskLevel.HIGH,
        note="差额=当地最低工资-正常工作时间实发工资；加班费、津贴是否计入最低工资按当地口径。",
    ),

    "arbitration_limitation": IssueSpec(
        key="arbitration_limitation",
        label="仲裁时效",
        claim_type="procedure",
        priority="extended",
        trigger_keywords=("时效", "仲裁时效", "过期", "超过一年", "时效抗辩"),
        articles=(A(ARB, "第二十七条"), A(JI2, "第二十条")),
        required_facts=("knowledge_date", "interruption", "suspension", "wage_arrears"),
        elements=(
            E("start_date", "知道或应当知道权利被侵害之日", facts=("knowledge_date",), evidence=("termination_date", "demand_record")),
            E("one_year", "是否超过一年", facts=("knowledge_date",)),
            E("interruption", "是否存在中断事由", required=False, facts=("interruption",), evidence=("demand_record",)),
            E("suspension", "是否存在中止事由", required=False, facts=("suspension",), evidence=("force_majeure",)),
            E("wage_exception", "拖欠劳动报酬的特殊规则", required=False, facts=("wage_arrears",)),
            E("suit_deadline", "不服仲裁裁决的起诉期限", required=False,
              facts=("award_received_date",), evidence=("award_record",)),
        ),
        evidence=(
            V("termination_date", "解除/终止日期证明", proves=("start_date", "one_year")),
            V("demand_record", "催告/主张权利记录", kind="electronic", proves=("interruption",)),
            V("force_majeure", "不可抗力/正当理由证明", proves=("suspension",)),
            V("award_record", "仲裁裁决书及送达凭证", kind="document", proves=("suit_deadline",)),
        ),
        deadline_keys=("arbitration_1y", "arbitration_wage_termination_1y", "suit_after_award_15d"),
        calc_scenario=None,
        related_issues=("wage_arrears", "illegal_termination"),
        risk_level=RiskLevel.HIGH,
    ),

    "jurisdiction": IssueSpec(
        key="jurisdiction",
        label="仲裁管辖",
        claim_type="procedure",
        priority="extended",
        trigger_keywords=("管辖", "哪里仲裁", "劳动合同履行地", "用人单位所在地"),
        articles=(A(ARB, "第二十一条"), A(JI1, "第三条"), A(JI1, "第四条"),
                  A(JI1, "第五条"), A(JI1, "第十二条")),
        required_facts=("performance_place", "employer_location", "registration_place", "social_insurance_place"),
        elements=(
            E("performance_place", "劳动合同履行地", facts=("performance_place",), evidence=("work_location", "attendance")),
            E("employer_location", "用人单位所在地", facts=("employer_location", "registration_place"),
              evidence=("business_license",)),
            E("choice", "两地不一致时的管辖选择", facts=("performance_place", "employer_location")),
        ),
        evidence=(
            V("work_location", "工作地点证明", proves=("performance_place",)),
            V("attendance", "考勤记录", kind="record", proves=("performance_place",)),
            V("business_license", "营业执照/工商登记", proves=("employer_location",)),
            V("social_insurance_record", "社保缴纳记录", kind="record", proves=("employer_location",)),
        ),
        deadline_keys=(),
        calc_scenario=None,
        related_issues=("arbitration_limitation",),
        risk_level=RiskLevel.MEDIUM,
        note="劳动争议由劳动合同履行地或用人单位所在地仲裁委管辖；双方分别申请的，由履行地管辖。",
    ),
}


# ---------- 检索与校验 ----------

def get_issue(key: str) -> IssueSpec | None:
    return ISSUES.get(key)


def core_issues() -> list[IssueSpec]:
    return [s for s in ISSUES.values() if s.priority == "core"]


def match_issues(text: str, limit: int = 5) -> list[tuple[str, int]]:
    """按触发词命中数排序；只做召回，不做最终认定。"""
    q = text or ""
    scored = []
    for spec in ISSUES.values():
        score = sum(1 for kw in spec.trigger_keywords if kw in q)
        if score:
            scored.append((spec.key, score))
    scored.sort(key=lambda x: (-x[1], x[0]))
    return scored[:limit]


def _existing_articles() -> set[tuple[str, str]]:
    path = Path(config.DATA_PROCESSED) / "chunks.jsonl"
    existing: set[tuple[str, str]] = set()
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            existing.add((row["law_name"], row["article_no"]))
    return existing


def validate_articles() -> list[str]:
    """校验所有焦点引用的条文都在知识库中；返回缺失列表。"""
    existing = _existing_articles()
    missing: list[str] = []
    for spec in ISSUES.values():
        for ref in spec.articles:
            if (ref.law, ref.article) not in existing:
                missing.append(f"{spec.key}: 《{ref.law}》{ref.article}")
    return missing


def validate_deadlines() -> list[str]:
    from src.deadlines import RULES

    missing: list[str] = []
    for spec in ISSUES.values():
        for key in spec.deadline_keys:
            if key not in RULES:
                missing.append(f"{spec.key}: {key}")
    return missing


def validate_calc_scenarios() -> list[str]:
    """检查焦点引用的计算场景是否已在 compensation.SCENARIOS 中实现。"""
    from src.compensation import SCENARIOS

    missing: list[str] = []
    for spec in ISSUES.values():
        if spec.calc_scenario and spec.calc_scenario not in SCENARIOS:
            missing.append(f"{spec.key}: {spec.calc_scenario}")
    return missing


if __name__ == "__main__":
    print(f"焦点总数：{len(ISSUES)}（core={len(core_issues())}）")
    print("条文缺失：", validate_articles() or "无")
    print("期限缺失：", validate_deadlines() or "无")
    print("计算场景待补：", validate_calc_scenarios() or "无")
    for key in ("probation", "illegal_termination", "non_compete", "work_injury"):
        spec = ISSUES[key]
        print(f"- {key}: {spec.label} | 要件 {len(spec.elements)} | 证据 {len(spec.evidence)} | 期限 {spec.deadline_keys}")
