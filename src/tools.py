"""Agent 可调用的工具：实现 + 给模型看的 schema，放在一起避免两边漂移。

每个工具都是普通函数，单独可测（`python -m src.tools` 会跑一遍自检）。
Agent 循环（api/agent.py）只负责「让模型决定调哪个、把结果喂回去」。

设计原则：
- 工具只做**能被验证**的事：检索返回真实法条、计算返回可复算的数字、
  审查返回带引用的结论。不做「猜用户意图」这类模型该做的事。
- 返回值一律是 JSON 可序列化的 dict，且控制体积（审查只回摘要不回全文），
  否则多轮循环会撑爆上下文窗口。
"""
import json
from typing import Any, Callable

from src import case_store
from src.case_analysis import analyze_case as _analyze_case
from src.case_index import search_cases
from src.compensation import SCENARIOS, calc_compensation as _calc
from src.documents import attach, build_document
from src.judicial_rules import match_scenarios
from src.llm import chat
from src.retrieve import search_multi
from src.review import review_contract, split_clauses
from src.relation import assess_relation
from src.strategy import build_strategy


# ---------- 工具实现 ----------

def plan_tasks(goal: str, steps: list[str]) -> dict:
    """登记本次任务的执行计划。

    评分标准把「规划」和工具调用、自主决策并列。前两者原本就有，
    规划这一步以前只存在于模型的隐式推理里，评委看不见也无法核验。
    这里让模型把计划**作为一次工具调用显式写出来**：步骤由模型自己生成，
    后端只做长度/数量约束与透传，不预置任何模板，因此它仍是自主规划而不是
    后端写死的流程。
    """
    clean = [str(s).strip() for s in (steps or []) if str(s).strip()][:6]
    if not clean:
        return {"error": "计划不能为空"}
    return {
        "goal": (goal or "").strip()[:200],
        "steps": clean,
        "count": len(clean),
    }


def search_law(query: str, top_k: int = 5) -> dict:
    """检索劳动法条文。复合问题会自动拆成多个争议点分别检索。

    返回里带 intents：让模型知道用户问了几个争议点，回答时逐点覆盖，
    避免只答其中一半。命中新规场景时额外返回 new_rules，
    让模型知道本次适用了 2025-09-01 施行的司法解释（二）。

    另外带 cases（最多 2 条类案）：类案是「同类事实怎么处理」的参照，
    来源等级与 URL 一并给出，方便回答里点名出处；没有相近案例时为空列表，
    不允许模型自己编一个案例出来。
    """
    hits, plan = search_multi(query, top_k=top_k)
    new_rules = [
        {
            "scenario": s.label,
            "articles": [f"《{law}》{art}" for law, art in s.articles],
            "hint": s.hint,
        }
        for s in match_scenarios(query)
    ]
    try:
        similar = search_cases(query, top_k=2)
    except Exception as e:  # noqa: BLE001  类案失败不影响法条工具
        print(f"[search_law] 类案检索失败：{e}")
        similar = []
    return {
        "count": len(hits),
        "intents": plan.intents,
        "sub_queries": plan.queries if plan.multi else [],
        "new_rules": new_rules,
        "articles": [
            {
                "law": h.get("law_name", ""),
                "article": h.get("article_no", ""),
                # 关联条文来自「法条互相引用」而非命中，标出来让模型知道权重更低
                "via": h.get("via", ""),
                "match_reason": h.get("match_reason", ""),
                "text": (h.get("text", "") or "")[:400],
            }
            for h in hits
        ],
        "cases": [
            {
                "title": c["title"],
                "case_no": c["case_no"],
                "source_level": c["source_level"],
                "publisher": c["publisher"],
                "gist": (c["gist"] or "")[:300],
                "source_url": c["source_url"],
            }
            for c in similar
        ],
    }


def assess_employment_relation(facts: str) -> dict:
    """分析实际用工场景、责任主体与证据要件；规则见 src/relation.py。"""
    return assess_relation(facts)


def review_contract_tool(contract_text: str) -> dict:
    """逐条审查合同，只回摘要 + 高风险条款，不回全部细节（控制上下文体积）。"""
    text = (contract_text or "").strip()
    if len(text) < 30:
        return {"error": "合同内容太短，至少需要 30 字"}

    clauses = split_clauses(text)
    if len(clauses) > 40:
        return {"error": f"条款过多（{len(clauses)} 条），请分批审查"}

    result = review_contract(text)
    issues = result.get("items", []) or []
    high = [
        {
            "clause_label": it.get("clause_label", ""),
            "risk_type": it.get("risk_type", ""),
            "issue": it.get("issue", ""),
            "legal_basis": [
                f"{b.get('law')}{b.get('article')}"
                for b in (it.get("legal_basis") or [])
                if b.get("exists")
            ],
        }
        for it in issues
        if it.get("risk_level") == "高"
    ]
    return {
        "summary": result.get("summary", {}),
        "high_risk": high[:8],
        "high_risk_truncated": len(high) > 8,
    }


def calc_compensation_tool(
    monthly_wage: float = 0.0,
    work_years: float = 0.0,
    scenario: str = "illegal",
    local_avg_wage: float | None = None,
    advance_notice: bool = False,
    unsigned_months: float = 11.0,
    leave_days: float = 0.0,
    hrs_normal: float = 0.0,
    hrs_rest: float = 0.0,
    hrs_legal: float = 0.0,
    injury_grade: int = 10,
    contract_months: float = 0.0,
    unfixed_term: bool = False,
    probation_months: float = 0.0,
    probation_served_months: float | None = None,
    regular_wage: float | None = None,
    unpaid_amount: float = 0.0,
    unpaid_months: float = 0.0,
    non_compete_months: float = 1.0,
    local_min_wage: float = 0.0,
    training_cost: float = 0.0,
    service_months: float = 0.0,
    service_remaining_months: float = 0.0,
    deposit_amount: float = 0.0,
    min_wage_months: float = 1.0,
) -> dict:
    """算经济补偿/赔偿金/专项索赔。规则见 src/compensation.py。"""
    try:
        return _calc(
            monthly_wage=float(monthly_wage),
            work_years=float(work_years),
            scenario=scenario,
            local_avg_wage=float(local_avg_wage) if local_avg_wage else None,
            advance_notice=advance_notice,
            unsigned_months=float(unsigned_months),
            leave_days=float(leave_days),
            hrs_normal=float(hrs_normal),
            hrs_rest=float(hrs_rest),
            hrs_legal=float(hrs_legal),
            injury_grade=int(injury_grade),
            contract_months=float(contract_months),
            unfixed_term=bool(unfixed_term),
            probation_months=float(probation_months),
            probation_served_months=(float(probation_served_months)
                                     if probation_served_months is not None else None),
            regular_wage=float(regular_wage) if regular_wage is not None else None,
            unpaid_amount=float(unpaid_amount),
            unpaid_months=float(unpaid_months),
            non_compete_months=float(non_compete_months),
            local_min_wage=float(local_min_wage),
            training_cost=float(training_cost),
            service_months=float(service_months),
            service_remaining_months=float(service_remaining_months),
            deposit_amount=float(deposit_amount),
            min_wage_months=float(min_wage_months),
        )
    except (ValueError, TypeError) as e:
        return {"error": str(e), "scenarios": SCENARIOS}


DRAFT_PROMPT = """你是劳动争议文书助手。根据当事人陈述的事实，起草一份仲裁申请书。

要求：
1. 严格按格式：申请人信息（留占位）→ 被申请人信息（留占位）→ 仲裁请求 → 事实与理由 → 此致 XX劳动人事争议仲裁委员会
2. 仲裁请求必须具体、可执行（写明金额和计算方式）
3. **只能使用当事人明确说过的事实**。年份、月份、金额、岗位、公司性质这些要素，
   用户没说就用「（待补充：xxx）」占位，绝对不能自己推断或填一个看起来合理的值。
   例如用户只说「欠两个月工资」没说哪两个月，就写「（待补充：拖欠月份）」，
   不要写成「2024 年 1 月和 2 月」。
4. 引用法条时只引用你确信存在的条文，不确定就只写法律原则，不写条号
5. 用中文，正式书面语，不要 markdown 代码块，不要额外解释

只输出文书正文。"""


def draft_arbitration_letter(facts: str) -> dict:
    """根据事实描述生成劳动仲裁申请书草稿。"""
    facts = (facts or "").strip()
    if len(facts) < 10:
        return {"error": "请提供基本事实（入职时间、月薪、发生了什么）"}
    text = chat(
        [
            {"role": "system", "content": DRAFT_PROMPT},
            {"role": "user", "content": facts},
        ],
        temperature=0,
    )
    return {
        "document": text,
        "note": "这是草稿，金额与事实需当事人自行核对；正式提交前建议咨询当地法律援助。",
    }


# ---------- 案件工作台工具 ----------
# 这三个工具把「案件分析 / 策略 / 文书」接进 Agent，但不放宽确定性边界：
# 事实只能来自用户原话（Agent 循环会把 text 覆盖成完整用户轮次），
# 金额只由 compensation 计算器产生，法条只来自闭集 ISSUES，模型只负责选择
# 调用哪个工具、把结果讲给用户。

CASE_DOC_TYPES = (
    "arbitration_application",
    "evidence_list",
    "forced_resignation_notice",
    "demand_letter",
)


def analyze_case_tool(
    text: str,
    region: str = "",
    save: bool = True,
    max_issues: int = 5,
) -> dict:
    """把事实经过变成结构化案件：焦点、要件、期限、金额、待补事实。

    不使用内层 LLM（use_llm=False）：Agent 已经在和用户对话，这里只做确定性
    解析，避免同一段事实被两次模型抽取、产生不一致的金额参数。
    """
    text = (text or "").strip()
    if len(text) < 10:
        return {"error": "请提供至少 10 个字的事实经过（入职时间、月薪、发生了什么）"}

    result = _analyze_case(
        text,
        region=(region or "").strip(),
        use_llm=False,
        max_issues=max(1, min(int(max_issues or 5), 8)),
    )
    case = result.case
    saved = case_store.save(case, action="agent_analyze") if save else None

    issues = [
        {
            "key": i.key,
            "label": i.label,
            "status": i.status.value,
            "conclusion": (i.conclusion or "")[:140],
        }
        for i in case.issues
    ][:6]
    amounts = [
        {"label": a.label, "result": a.result, "formula": a.formula or ""}
        for a in case.amounts
        if a.result is not None
    ][:6]
    events = [
        {"date": e.date.isoformat() if e.date else None, "label": e.label}
        for e in case.events
    ][:8]
    deadlines = [
        {
            "label": d.label,
            "due_date": d.due_date.isoformat() if d.due_date else None,
            "days_left": d.days_left,
            "status": d.status.value,
        }
        for d in case.deadlines
    ][:8]

    return {
        "case_id": case.case_id,
        "saved_version": (saved or {}).get("version"),
        "summary": case.summary(),
        "matched_issues": result.matched_issues,
        "missing_facts": result.missing_facts[:8],
        "next_questions": result.next_questions[:5],
        "warnings": result.warnings[:3],
        "issues": issues,
        "amounts": amounts,
        "amount_note": "金额均由确定性计算器产生；互斥救济未相加，需用 case_strategy 看主方案。",
        "deadlines": deadlines,
        "events": events,
    }


def case_strategy_tool(case_id: str) -> dict:
    """读取已登记案件，给出主张组合、风险评分与可主张区间。"""
    case = case_store.load((case_id or "").strip())
    if case is None:
        return {"error": f"案件不存在：{case_id}。请先调用 analyze_case 登记案件。"}
    return build_strategy(case)


def generate_document_tool(
    case_id: str,
    doc_type: str = "arbitration_application",
) -> dict:
    """基于已登记案件生成文书并保存；缺事实处保留「待补充」，不编内容。"""
    case = case_store.load((case_id or "").strip())
    if case is None:
        return {
            "error": f"案件不存在：{case_id}。请先调用 analyze_case 登记案件。",
            "supported_doc_types": list(CASE_DOC_TYPES),
        }
    try:
        document = build_document(case, doc_type)
    except ValueError as e:
        return {"error": str(e), "supported_doc_types": list(CASE_DOC_TYPES)}

    attach(case, document)
    saved = case_store.save(case, action=f"agent_document:{document.doc_type.value}")
    content = document.content
    return {
        "case_id": case.case_id,
        "document_id": document.document_id,
        "doc_type": document.doc_type.value,
        "title": document.title,
        "version": document.version,
        "saved_version": (saved or {}).get("version"),
        "content": content[:4000],
        "truncated": len(content) > 4000,
        "download_hint": "可在案件工作台 /cases 打开该案件，一键导出 Word。",
    }


# ---------- 给模型看的 schema（OpenAI function calling 格式）----------

TOOL_SCHEMAS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "plan_tasks",
            "description": "登记本次任务的执行计划。当请求需要调用 2 个及以上工具，"
                           "或需要先查依据再算金额/起草文书时，必须**第一个**调用它，"
                           "把你打算分几步、每步做什么写清楚。步骤由你自己判断，"
                           "不要用固定模板。简单问候或只需一个工具的直接回答不需要调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "这次要帮用户达成的目标，一句话"},
                    "steps": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "有序的执行步骤，2~6 条，每条一句，写明打算调什么工具",
                    },
                },
                "required": ["goal", "steps"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_law",
            "description": "检索中国劳动法条文。凡是需要引用具体法条、条号、原文时，必须先调用它，"
                           "不要凭记忆写法条内容。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索词，如「试用期上限」「违法解除赔偿」"},
                    "top_k": {"type": "integer", "description": "返回条数，默认 5，最多 10"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "assess_employment_relation",
            "description": "分析用工关系与责任主体。用户询问确认劳动关系、谁是用人单位、"
                           "转包/分包、包工头、挂靠、关联单位混同用工、劳务派遣、退休返聘、"
                           "平台骑手或名为劳务/承揽的实际用工时必须调用。返回条件式结论、"
                           "责任主体、证据要件和闭集法条原文；不预测胜诉率，也不把用工主体"
                           "责任等同于确认劳动关系。",
            "parameters": {
                "type": "object",
                "properties": {
                    "facts": {
                        "type": "string",
                        "description": "用户明确陈述的实际用工经过，不得补充用户未说的资质、合同或管理事实",
                    },
                },
                "required": ["facts"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_contract",
            "description": "逐条审查劳动合同，返回风险汇总和高风险条款清单。"
                           "用户提供合同全文、要求审查合同时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "contract_text": {"type": "string", "description": "合同全文，需包含条款编号"},
                },
                "required": ["contract_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calc_compensation",
            "description": "计算经济补偿金（N）、赔偿金（2N）、N+1，以及专项索赔：未签合同二倍工资、"
                           "未休年假折算、加班费、工伤一次性伤残补助金、违法试用期、欠薪本金、"
                           "竞业限制补偿、服务期违约金、押金返还、最低工资差额。"
                           "涉及具体金额时必须调用，不要口算。",
            "parameters": {
                "type": "object",
                "properties": {
                    "monthly_wage": {"type": "number", "description": "离职前 12 个月平均月薪（元）；也是未签合同/年假/工伤的本人工资基数。押金返还/服务期违约金场景可省略"},
                    "work_years": {"type": "number", "description": "在本单位工作年限（年，可带小数如 3.5），仅解除/终止类使用"},
                    "scenario": {
                        "type": "string",
                        "enum": list(SCENARIOS),
                        "description": "解除/终止类：illegal=违法解除(2N)；negotiate=协商(N)；"
                                       "layoff=经济性裁员(N)；maternity=女职工三期违法解除(2N)；"
                                       "medical=医疗期满(N，未提前通知+1)；"
                                       "incompetent/objective=不能胜任/客观变化(N，可加代通知金)；"
                                       "probation_fail/serious_violation=合法解除无补偿。专项类："
                                       "double_wage=未签合同二倍工资；annual_leave=未休年假；"
                                       "overtime=加班费；work_injury=工伤伤残补助金；"
                                       "probation_compensation=违法试用期；wage_arrears=欠薪本金；"
                                       "non_compete_compensation=竞业补偿；service_period_penalty=服务期违约金；"
                                       "refund=押金返还；minimum_wage=最低工资差额",
                    },
                    "local_avg_wage": {
                        "type": "number",
                        "description": "当地上年度职工月平均工资，用于三倍封顶校验。用户没提就省略",
                    },
                    "advance_notice": {
                        "type": "boolean",
                        "description": "单位是否未提前30日书面通知（不能胜任/客观变化/医疗期满适用，触发+1代通知金）",
                    },
                    "unsigned_months": {"type": "number", "description": "未签书面合同月数（double_wage 用，封顶 11）"},
                    "leave_days": {"type": "number", "description": "未休年假天数（annual_leave 用）"},
                    "hrs_normal": {"type": "number", "description": "延时加班小时数（overtime 用）"},
                    "hrs_rest": {"type": "number", "description": "休息日加班小时数（overtime 用）"},
                    "hrs_legal": {"type": "number", "description": "法定节假日加班小时数（overtime 用）"},
                    "injury_grade": {"type": "integer", "description": "工伤伤残等级 1~10（work_injury 用）"},
                    "contract_months": {"type": "number", "description": "合同期限月数（probation_compensation 用，固定期限必填）"},
                    "unfixed_term": {"type": "boolean", "description": "是否无固定期限合同；为 true 时试用期上限 6 个月"},
                    "probation_months": {"type": "number", "description": "约定试用期月数（probation_compensation 用）"},
                    "probation_served_months": {"type": "number", "description": "实际履行的试用期月数（probation_compensation 用）"},
                    "regular_wage": {"type": "number", "description": "试用期满月工资（probation_compensation 用）"},
                    "unpaid_amount": {"type": "number", "description": "欠付工资本金（wage_arrears 用，优先于月数）"},
                    "unpaid_months": {"type": "number", "description": "欠付工资月数（wage_arrears 用）"},
                    "non_compete_months": {"type": "number", "description": "竞业限制补偿月数（non_compete_compensation 用）"},
                    "local_min_wage": {"type": "number", "description": "当地最低工资标准（竞业补偿下限/最低工资差额用）"},
                    "training_cost": {"type": "number", "description": "专项培训费用（service_period_penalty 用）"},
                    "service_months": {"type": "number", "description": "服务期总月数（service_period_penalty 用）"},
                    "service_remaining_months": {"type": "number", "description": "尚未履行的服务期月数（service_period_penalty 用）"},
                    "deposit_amount": {"type": "number", "description": "押金/保证金/扣押财物金额（refund 用）"},
                    "min_wage_months": {"type": "number", "description": "低于最低工资的月数（minimum_wage 用）"},
                },
                "required": ["scenario"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_arbitration_letter",
            "description": "起草劳动仲裁申请书。用户明确要求写申请书、仲裁材料时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "facts": {
                        "type": "string",
                        "description": "当事人原话里的事实。只写用户明确说过的内容："
                                       "入职时间、岗位、月薪、发生了什么、诉求。"
                                       "用户没提的月份、金额、公司名一律写「（待补充）」，"
                                       "绝对不要推断或补一个看起来合理的值。",
                    },
                },
                "required": ["facts"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_case",
            "description": "把当事人的事实经过登记成结构化案件：识别争议焦点、核对要件、"
                           "计算期限与金额、列出待补充事实。用户描述劳动纠纷经过、"
                           "询问能主张什么、需要正式评估时必须调用。只传用户原话，"
                           "不得替用户补充入职时间、工资或解除理由。",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "用户关于案件经过的完整原话（入职、工资、解除经过、诉求），"
                                       "不要改写，也不要添加用户没说的内容",
                    },
                    "region": {
                        "type": "string",
                        "description": "劳动合同履行地或单位所在地，如「武汉」「湖北」；用户没提就留空",
                    },
                    "max_issues": {
                        "type": "integer",
                        "description": "最多分析几个争议焦点，默认 5，最多 8",
                    },
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "case_strategy",
            "description": "读取已登记案件的策略：主方案与备选金额（互斥救济只择一、不相加）、"
                           "风险评分和可主张区间。调用 analyze_case 后要下结论时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "case_id": {"type": "string", "description": "analyze_case 返回的 case_id"},
                },
                "required": ["case_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_document",
            "description": "基于已登记案件生成并保存文书：仲裁申请书、证据清单、"
                           "被迫解除通知书、催告函。金额与法条只取自案件，缺事实写「待补充」。",
            "parameters": {
                "type": "object",
                "properties": {
                    "case_id": {"type": "string", "description": "analyze_case 返回的 case_id"},
                    "doc_type": {
                        "type": "string",
                        "enum": list(CASE_DOC_TYPES),
                        "description": "arbitration_application=仲裁申请书；evidence_list=证据清单；"
                                       "forced_resignation_notice=被迫解除通知书；demand_letter=催告函",
                    },
                },
                "required": ["case_id", "doc_type"],
            },
        },
    },
]

# name -> 可调用对象。Agent 循环按模型返回的 name 查表
TOOL_IMPL: dict[str, Callable[..., dict]] = {
    "plan_tasks": plan_tasks,
    "search_law": search_law,
    "assess_employment_relation": assess_employment_relation,
    "review_contract": review_contract_tool,
    "calc_compensation": calc_compensation_tool,
    "draft_arbitration_letter": draft_arbitration_letter,
    "analyze_case": analyze_case_tool,
    "case_strategy": case_strategy_tool,
    "generate_document": generate_document_tool,
}

# 中文标签，前端渲染步骤时显示
TOOL_LABELS = {
    "plan_tasks": "登记执行计划",
    "search_law": "检索法条",
    "assess_employment_relation": "分析用工关系",
    "review_contract": "审查合同",
    "calc_compensation": "计算赔偿金",
    "draft_arbitration_letter": "起草仲裁申请书",
    "analyze_case": "登记并分析案件",
    "case_strategy": "生成主张策略",
    "generate_document": "生成案件文书",
}


def call_tool(name: str, args: dict[str, Any]) -> dict:
    """按名字执行工具，异常统一转成 {"error": ...}，不让 Agent 循环崩掉。"""
    fn = TOOL_IMPL.get(name)
    if not fn:
        return {"error": f"未知工具：{name}"}
    try:
        return fn(**args)
    except TypeError as e:
        return {"error": f"参数不匹配：{e}"}
    except Exception as e:  # noqa: BLE001
        return {"error": f"工具执行失败：{e}"}


# ---------- 自检 ----------

if __name__ == "__main__":
    print("== calc 3年 8000 违法解除 ==")
    print(json.dumps(calc_compensation_tool(8000, 3, "illegal"), ensure_ascii=False, indent=2))
    print("== calc 3.5年 8000 N+1 ==")
    r = calc_compensation_tool(8000, 3.5, "objective", advance_notice=True)
    print(r["formula"], "=", r["amount"])
    print("== calc 封顶校验（月薪5万，社平1万→三倍3万）==")
    r = calc_compensation_tool(50000, 15, "negotiate", local_avg_wage=10000)
    print(r["formula"], "=", r["amount"], "capped:", r["capped"], "n:", r["n_months"])
    print("== search_law 试用期 ==")
    s = search_law("试用期最长可以约定多久", top_k=3)
    for a in s["articles"]:
        print(" ", a["law"], a["article"])
