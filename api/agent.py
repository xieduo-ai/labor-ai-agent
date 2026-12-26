"""Agent 模式：真实的 Function Calling 工具循环（多轮），不是单次意图路由。

和旧版的区别（旧版被评审指出「思考链是假的」）：
  旧：LLM 输出一个 JSON 说"我要调 review" -> 后端硬编码拼几步 -> 单次执行
  新：LLM 通过标准 tools 协议自主决定调哪个工具、传什么参数、要不要连续调多个；
      后端只负责执行并把结果喂回去，直到模型自己判断信息够了为止。

每一轮都是模型自己的决定，所以「规划 / 工具调用 / 自主决策」在实现上真实存在，
不是后端写死的流程。

SSE 事件（前端据此逐条渲染）：
  domain -> {"in_domain": bool, "topic": "...", "notice": "..."}
            进入工具循环之前的领域前置判定结果（见 src/domain_guard.py）
  facts  -> {"slots": {...}, "known": [...], "missing": [...], "complete": bool, ...}
            领域内工具循环前推送；事实仅来自用户各轮原话，含来源轮次与继承标记
  clarify -> {"slot", "label", "question", "rounds_used", "budget"}
            缺关键槽位且用户在问金额时，先追问一个问题（不进工具循环）；
            追问轮次有上限，历史里已问过的槽位不重复问（见 src/fact_slots.next_clarify）
  plan   -> {"goal": "...", "steps": [...]}   模型自主登记的执行计划（复杂任务第一步）
  step   -> {"kind": "tool_call"|"tool_result", "tool", "label", "detail", "args", "result"}
            计算参数未通过事实核验时，result.fact_check="blocked"，该次不计入 tools_used
  repair -> {"reasons": [...]}   输出前发现硬缺口，最多补跑一轮工具
  uncertainty -> {"agreement", "paths", "decision", "thresholds", ...}
            多路径结论要点一致度（3 路采样）；低于阈值时回答降级或直接拒答
  token  -> {"text": "..."}     最终回答逐字流
  done   -> {"tools_used": [...], "rounds": N, "citation_audit": {...},
             "plan_audit": {...}, "fact_audit": {...}, "fact_blocks": N,
             "repaired": bool, "repair_reasons": [...],
             "guard_audit": {...}, "generation_audit": {...},
             "uncertainty": {...}|null, "clarify": {...}|null}
            citation_audit 把回答里每个条号与本次检索命中做比对，未命中的公开列出
            guard_audit 是输出安全闸（src/output_guard.py）的命中记录：绝对化承诺
            与越界法律意见在推给用户之前已被改写成限定表述，改了几处一并给出
            generation_audit 记录生成期约束：闭集条号选择（真约束）+ 短语级抑制
            （等效实现，不是解码期 mask，见 src/constraint.py 顶部说明）
  error  -> {"message": "..."}

领域外的请求在 domain 事件之后直接短路：不进工具循环、不检索法条、
不生成类案，只给一段固定的边界说明，避免模型把民事纠纷硬套进劳动法框架。
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from src.audit import log_run as _log_run
from src.audit import recent as _recent_runs
from src.audit import text_hash
from src.citation import (
    citation_audit,
    select_citations,
    unverified_articles,
    whitelist_from_articles,
    whitelist_message,
)
from src.constraint import StreamingConstraintFilter
from src.fact_slots import (
    collect_fact_audit,
    fact_context,
    next_clarify,
    validate_calc_args,
)
from src.llm import _llm
from src.output_guard import SentenceGuard, amounts_in
from src.output_guard import audit as guard_audit_summary
from src.tools import TOOL_LABELS, TOOL_SCHEMAS, call_tool
from src.domain_guard import classify, out_of_domain_reply
from src.uncertainty import (
    agreement_of,
    build_sampling_messages,
    caution_notice,
    decide,
    refusal_reply,
)

import config

router = APIRouter(prefix="/api/agent", tags=["agent"])

# 上限：防止模型陷入无限调工具。
# 复杂任务会先花一轮登记执行计划（plan_tasks），所以留 5 轮：
# 1 规划 + 2~3 个工具 + 1 轮收尾判断。实测「查法条 → 算 2N」用到 4 轮。
MAX_ROUNDS = 5

SYSTEM_PROMPT = """你是「明契」用工合规助手，服务对象是普通劳动者和小微企业 HR。

你拥有九个工具：plan_tasks（登记执行计划）、search_law（查法条）、
assess_employment_relation（认定用工关系与责任主体）、
calc_compensation（算金额）、review_contract（审合同）、
draft_arbitration_letter（快速起草仲裁申请书）、
analyze_case（把事实登记成结构化案件）、case_strategy（主张方案与风险）、
generate_document（基于案件生成正式文书）。

【硬性规则，违反即为错误回答】
-1. 领域边界（最高优先级）：本助手只处理劳动关系问题（工资、辞退、社保、加班、
   试用期、竞业限制、工伤、女职工三期、经济补偿、劳动仲裁等）。如果问题明显属于
   房屋租赁、房产买卖、消费维权、婚姻家庭继承、交通事故、借贷金融、知识产权、
   治安刑事、医疗损害等其他领域，**不要用「二、法律分析 / 分情形表格 / 三、行动建议」**
   这套劳动法框架硬套，不要引用任何劳动法条号，不要给出「见上方（一）所述条文」
   这类指向不存在的引用，也不要假装给出专业行动清单。直接说明该问题不属于
   劳动关系领域、本助手不作分析、建议咨询对应渠道，并提示不构成法律意见。
   （后端已做确定性前置判定并短路，本条是第二道兜底，防止边缘问法漏网。）
0. 需要调用 2 个及以上工具，或需要先查依据再算金额/起草文书的复杂请求，
   **第一步必须调用 plan_tasks** 登记执行计划：写清目标与 2~6 个有序步骤，
   步骤由你自己判断，不要套模板。计划登记完再按计划逐步执行。
   简单问候、澄清、只需一个工具就能答完的请求不用登记计划。
1. 只要回答里要出现法条条号或法条原文，就必须先调用 search_law 或
   assess_employment_relation，且只能引用这些工具实际返回的条文。
   凭记忆写出「第46条」「第47条」这类条号是禁止的——记错条号会让当事人引错依据。
   涉及确认劳动关系、谁是用人单位、转包/挂靠/关联单位/派遣/平台用工时，
   必须先调用 assess_employment_relation 区分责任路径，不得直接下确定结论。
2. 只要回答里要出现具体金额，就必须先调用 calc_compensation。
   心算金额是禁止的，哪怕你觉得很简单。
3. 用户给了合同全文并要求看有没有问题，调用 review_contract。
4. 用户明确要求写仲裁申请书 / 仲裁材料时，若已描述案件经过，优先调用
   analyze_case 登记案件，再用 generate_document 生成正式文书（金额、法条、
   期限都来自案件，缺什么写「（待补充）」）；信息很少或用户只要快速草稿时，
   调用 draft_arbitration_letter。信息不全也要出草稿，不能空手追问。
   当事人看到草稿才知道自己该补什么。
5. 用户问「能主张多少 / 怎么要 / 风险大不大」时，先 analyze_case，
   再 case_strategy 取主张组合、风险评分与可主张区间；互斥救济只择一，不得相加。
   不要凭分析结果口算金额。
6. 一个请求可以连续调用多个工具，顺序由你判断（通常先查法条、再算金额）。
7. 不需要法条也不涉及金额的问题（问候、澄清、纯信息追问）才直接回答。
8. 调用工具时传的参数只能来自用户原话（包括历史轮次），并与后端推送的
   「事实槽位」一致。用户没说月份、没说金额、没说岗位，就不要替他填一个——
   尤其是 draft_arbitration_letter 的 facts，必须原样传达，缺失的写「（待补充）」。
   计算工具若被事实校验拦截，有冲突就按已确认值重试；用户没提供的值不得编造，
   应在最终答复里明确追问。
9. 涉及加班、调休等分情形规定的问题，先区分工作日延时 / 休息日 / 法定节假日
   再下结论，不要给一刀切的「合法 / 不合法」。
10. 已经检索过的法条不要重复检索；若第二轮没有带出新证据，直接用已有结果作答，
   不要为了「多查一次」增加用户等待时间。

【回答格式（必须严格遵守，前端会按此结构化渲染）】
按下面顺序输出，用中文数字分节，不要用 markdown 的 # 号，也不要输出 JSON：

一、核心结论
（2~3 句话说清结论，涉及金额或时限必须写出具体数字）

二、法律分析
（一）小标题：点明本情形适用的规则
（正文：解释法条怎么套到当事人的情况上）
（二）小标题：分情形或讲清例外
（正文：如果该问题需要分情形讨论，用 markdown 表格列出：
| 情形 | 你的权利 | 法律依据 |
| --- | --- | --- |
| ... | ... | 《法律名》第X条 |
不需要分情形时，用「（二）」写清常见误区或对方可能的主张即可）

三、行动建议
- 用短句列 3~5 条可执行动作（取证、时限、投诉或仲裁路径），每条一行以 - 开头

格式细则：
- 法条一律写成《法律名》第X条（可带第X款），且**必须是本次 search_law 实际返回过的条文**。
  写表格「法律依据」列时逐条对照返回结果，返回里没有的条号一律不许写；
  宁可该格写「见上方（一）所述条文」，也不要凭记忆补一个条号。
- 小标题统一用「（一）」「（二）」这种全角括号中文数字，不要写成 1. 或 (1)
- 表格只在真正需要分情形时使用；没有分情形就别硬凑表格
- 分节标题「一、」「二、」「三、」各自独占一行，标题后不要跟正文
- 不要写「下面是…」「综上所述」这类过渡句，直接给内容

【回答内容要求】
- 先给结论，再给依据，最后给行动建议（已体现在上面的格式里）
- 信息不足时不要编造当事人情况；用户要文书就先出草稿，末尾列出需要他补充的项
- 不确定的事就说不确定，金额和时效直接影响当事人利益
- 说人话，别堆术语"""


class AgentRequest(BaseModel):
    message: str
    history: list[dict] = []       # [{"role": "user"|"assistant", "content": "..."}]
    contract_text: str = ""        # 用户已上传的合同，作为上下文一并给模型


class Step(BaseModel):
    step: str
    detail: str


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _chunk(text: str, size: int = 24):
    """把固定文案切成小段推给前端，保持与真实流式回答一致的渲染节奏。"""
    for i in range(0, len(text), size):
        yield text[i:i + size]


_TIME_RE = re.compile(r"\d{4}\s*年(?:\s*\d{1,2}\s*月)?|\d{1,2}\s*月")
_MONEY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:万)?\s*元")


def _fact_warnings(payload: dict, user_text: str) -> list[str]:
    """检查模型传给工具的事实里，有没有用户原话中不存在的时间 / 金额。

    为什么需要这层：把口语整理成结构化事实时，模型容易「补全」细节——
    用户只说「公司欠我两个月工资」，它写成「2023 年 9 月和 10 月」。
    这种补全一旦进了仲裁申请书，就是当事人要签字承担的事实错误。
    所以在工具返回时就把不一致的地方标出来，让人自己核对。

    注意：金额按**数字**比而不是按「6000元」整串比——用户说「月薪6000」、
    模型写「月薪6000元」，这是正常转写，不该报错。
    """
    blob = json.dumps(payload, ensure_ascii=False)
    src = re.sub(r"\s", "", user_text or "")
    warnings: list[str] = []

    for m in _TIME_RE.findall(blob):
        key = re.sub(r"\s", "", m)
        if key not in src:
            warnings.append(f"「{m.strip()}」用户原话里没有提到")

    for m in _MONEY_RE.finditer(blob):
        num = m.group(1)
        if num in src:
            continue
        # 能由用户给的数字直接算出来的（如月薪 6000 -> 欠两月 12000）提示措辞弱一些
        warnings.append(f"金额「{m.group(0).strip()}」在原话里没有直接出现，请核对")

    # 去重但保留顺序
    seen, out = set(), []
    for w in warnings:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def _build_messages(req: AgentRequest) -> list[dict]:
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
    # 只保留最近 6 轮历史，避免上下文过长拖慢首字
    for h in req.history[-6:]:
        role = h.get("role")
        content = h.get("content")
        if role in ("user", "assistant") and content:
            msgs.append({"role": role, "content": content})
    user = req.message
    if req.contract_text.strip():
        user += f"\n\n【用户已上传的合同全文】\n{req.contract_text[:4000]}"
    msgs.append({"role": "user", "content": user})
    return msgs


def _summarize_result(tool: str, result: dict) -> str:
    """把工具返回值压成一行给前端展示，避免把长 JSON 直接铺在界面上。"""
    if "error" in result:
        return f"失败：{result['error']}"
    if tool == "plan_tasks":
        return f"已登记 {result.get('count', 0)} 步执行计划"
    if tool == "search_law":
        intents = result.get("intents") or []
        tag = f"（{len(intents)} 个争议点：{'、'.join(intents)}）" if len(intents) > 1 else ""
        arts = "、".join(f"{a['law']}{a['article']}" for a in result.get("articles", [])[:4])
        cases = result.get("cases") or []
        extra = f" · 类案 {len(cases)} 条" if cases else ""
        return f"命中 {result.get('count', 0)} 条{tag}：{arts}{extra}"
    if tool == "review_contract":
        s = result.get("summary", {}) or {}
        return (f"{s.get('clauses', 0)} 条条款 / {s.get('issues', 0)} 个问题"
                f"（高风险 {s.get('high', 0)}）")
    if tool == "assess_employment_relation":
        return (f"识别 {len(result.get('scenarios', []))} 类场景 · "
                f"{result.get('known_elements', 0)}/{result.get('total_elements', 0)} 类用工要件 · "
                f"{len(result.get('articles', []))} 条闭集依据")
    if tool == "calc_compensation":
        return f"{result.get('label', '')}：¥{result.get('amount', 0):,.0f}"
    if tool == "draft_arbitration_letter":
        doc = result.get("document", "")
        return f"已生成草稿 {len(doc)} 字"
    if tool == "analyze_case":
        summary = result.get("summary", {}) or {}
        return (f"案件 {result.get('case_id', '')}：{summary.get('issues', 0)} 个焦点"
                f"（要件基本满足 {summary.get('supported', 0)} 个），"
                f"算出 {len(result.get('amounts', []))} 项金额")
    if tool == "case_strategy":
        return result.get("headline", "策略已生成")
    if tool == "generate_document":
        return f"{result.get('title', '文书')} v{result.get('version', '')}"
    return "完成"


# 计划步骤里出现这些词，就认为该步骤隐含要用某个工具。
# 只做「步骤 -> 工具」的弱映射：判断的是「计划承诺过的工具有没有真的调用」，
# 而不是评判步骤写得好不好。
_PLAN_TOOL_HINTS = {
    "search_law": ("检索", "查法条", "查依据", "法条", "条文", "search_law"),
    "calc_compensation": ("计算", "算一下", "算算", "金额", "赔偿", "补偿", "calc_compensation"),
    "assess_employment_relation": (
        "关系认定", "用工关系", "劳动关系", "责任主体", "证据清单", "assess_employment_relation"
    ),
    "review_contract": ("审查", "审核", "review_contract"),
    "draft_arbitration_letter": ("起草", "文书", "申请书", "draft_arbitration_letter"),
    "analyze_case": ("案件分析", "分析案件", "登记案件", "建档", "analyze_case"),
    "case_strategy": ("策略", "主张方案", "风险评分", "可主张区间", "case_strategy"),
    "generate_document": (
        "生成文书", "生成仲裁申请书", "通知书", "催告函", "导出", "generate_document"
    ),
}


def _exec_tools(parsed: list[tuple], fact_audit: dict) -> list[dict]:
    """并发执行同一轮内的多个工具调用，按原顺序返回结果。

    计算工具先过事实槽位闸门：模型猜的月薪、工龄或与用户纠正后的数值冲突时，
    这次调用不会进入计算器，错误结构化返回给模型，供它修正或追问。
    """
    def run_one(tc, args):
        if tc.function.name == "calc_compensation":
            blocked = validate_calc_args(args, fact_audit)
            if blocked:
                return blocked
        return call_tool(tc.function.name, args)

    if len(parsed) <= 1:
        return [run_one(tc, args) for tc, args in parsed]
    with ThreadPoolExecutor(max_workers=min(4, len(parsed))) as pool:
        futures = [pool.submit(run_one, tc, args) for tc, args in parsed]
        return [f.result() for f in futures]


def _sample_conclusions(question: str, articles: set[str], digests: list[str]) -> list[str]:
    """多路径采样：同一问题用略高温度取 N 路结论要点（失败路径返回空串）。"""
    n = max(1, config.UNCERTAINTY_PATHS)
    msgs = build_sampling_messages(question, articles, digests)

    def one(_: int) -> str:
        try:
            resp = _llm.chat.completions.create(
                model=_model(),
                messages=msgs,
                temperature=config.UNCERTAINTY_TEMP,
                max_tokens=220,
            )
            return resp.choices[0].message.content or ""
        except Exception:  # noqa: BLE001  单路失败不阻塞主回答
            return ""

    with ThreadPoolExecutor(max_workers=min(3, n)) as pool:
        futures = [pool.submit(one, i) for i in range(n)]
        return [f.result() for f in futures]


def _uncertainty_audit(question: str, articles: set[str], digests: list[str]) -> dict | None:
    """算「结论一致度」；采样不足 2 路有效结果时返回 None（前端缺数据不渲染）。"""
    if not config.USE_UNCERTAINTY:
        return None
    samples = _sample_conclusions(question, articles, digests)
    info = agreement_of(samples)
    if info.get("insufficient"):
        return None
    decision = decide(info["agreement"], config.UNCERTAINTY_CAUTION, config.UNCERTAINTY_REFUSE)
    return {
        **info,
        "decision": decision,
        "thresholds": {
            "caution": config.UNCERTAINTY_CAUTION,
            "refuse": config.UNCERTAINTY_REFUSE,
        },
        "samples": [s.strip()[:160] for s in samples if s.strip()],
    }


def _run_tool_round(messages, user_message, tools_used, verified_articles, state, fact_audit,
                    amount_pool: set[float], required_tool: str | None = None):
    """跑一轮「模型决策 + 执行工具」，yield SSE 事件。

    返回模型这一轮是否请求了工具。抽出来是为了让主循环和自修复轮次共用
    同一套逻辑，避免两份实现漂移。自修复发现「事实齐全却未计算」时，
    用标准 tool_choice 限定本轮必须补调计算器，避免模型跳过工具直接口算。
    """
    request = {
        "model": _model(),
        "messages": messages,
        "tools": TOOL_SCHEMAS,
        "temperature": 0,
    }
    if required_tool:
        request["tool_choice"] = {
            "type": "function",
            "function": {"name": required_tool},
        }
    resp = _llm.chat.completions.create(**request)
    msg = resp.choices[0].message

    # 没有工具调用 -> 模型认为可以回答了。这一轮的回答先丢弃，
    # 最后用无 tools 的流式请求重新生成，让用户看到逐字输出。
    if not msg.tool_calls:
        return False

    messages.append({
        "role": "assistant",
        "content": msg.content or "",
        "tool_calls": [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in msg.tool_calls
        ],
    })

    parsed = []
    for tc in msg.tool_calls:
        try:
            args = json.loads(tc.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        if tc.function.name == "assess_employment_relation":
            # 模型只负责选择工具；分析对象固定为全部用户轮次原话，
            # 防止它把未说的资质、合同或管理事实写进摘要后再让规则引擎采信。
            args = {"facts": user_message}
        elif tc.function.name == "analyze_case":
            # 同理：案件事实固定为用户原话，且剔除附在末尾的合同全文，
            # 避免把合同条款里的期限、工资当成当事人陈述的事实。
            facts_text = (user_message or "").split("\n\n【用户已上传的合同全文】")[0]
            args = {**args, "text": facts_text}
        parsed.append((tc, args))
        yield _sse("step", {
            "kind": "tool_call",
            "tool": tc.function.name,
            "label": TOOL_LABELS.get(tc.function.name, tc.function.name),
            "args": args,
        })

    results = _exec_tools(parsed, fact_audit)

    for (tc, args), result in zip(parsed, results):
        name = tc.function.name
        blocked = result.get("fact_check") == "blocked"
        if not blocked:
            tools_used.append(name)

        if blocked:
            state["fact_blocks"] += 1
            state["fact_conflicts"].extend(result.get("fact_conflicts") or [])
            state["fact_missing"].extend(result.get("missing_facts") or [])

        # 法条检索与用工关系工具都直接返回索引原文，统一纳入最终引用白名单。
        # 白名单提取与 /api/qa 共用 src/citation.whitelist_from_articles，避免两套口径。
        if name in ("search_law", "assess_employment_relation") and "error" not in result:
            verified_articles |= whitelist_from_articles(result.get("articles", []))

        # 文书类工具做一次事实校验：把模型自行补全的时间/金额标出来
        if name == "draft_arbitration_letter":
            warnings = _fact_warnings(args, user_message)
            if warnings:
                result = {**result, "fact_warnings": warnings}

        # 工具返回里的数字都算「有出处」，进金额池
        _collect_amounts(json.dumps(result, ensure_ascii=False), amount_pool)

        digest = _summarize_result(name, result)
        state.setdefault("digests", []).append(f"{TOOL_LABELS.get(name, name)}：{digest}")

        yield _sse("step", {
            "kind": "tool_result",
            "tool": name,
            "label": TOOL_LABELS.get(name, name),
            "detail": digest,
            "result": result,
        })

        # 规划单独推一类事件：前端渲染成「执行计划」卡片。
        # 内容来自模型自己生成的 steps，后端不预置模板（见 src/tools.plan_tasks）。
        if name == "plan_tasks" and "error" not in result:
            state["plan"] = result
            yield _sse("plan", {
                "goal": result.get("goal", ""),
                "steps": result.get("steps", []),
            })

        messages.append({
            "role": "tool",
            "tool_call_id": tc.id,
            "content": json.dumps(result, ensure_ascii=False)[:6000],
        })

    return True


def _plan_audit(plan: dict | None, tools_used: list[str]) -> dict:
    """核对「计划里承诺的工具」是否真的调用过。

    评委最容易追问的是「你的规划是不是装饰」。这里把每一步映射到它隐含的
    工具，再与实际调用序列比对，结果随 done 事件公开，让规划从「模型的自述」
    变成「可核对的记录」。
    """
    steps = (plan or {}).get("steps") or []
    used = set(tools_used)
    covered = 0
    uncovered: list[str] = []
    implied: list[str] = []

    for s in steps:
        hit = [t for t, keys in _PLAN_TOOL_HINTS.items() if any(k in s for k in keys)]
        if not hit:
            covered += 1  # 不需要工具的步骤（如「汇总答复」）视为已覆盖
            continue
        implied.extend(hit)
        if any(t in used for t in hit):
            covered += 1
        else:
            uncovered.append(s)

    missing = sorted({t for t in implied if t not in used})
    return {
        "planned": len(steps),
        "covered": covered,
        "uncovered": uncovered,
        "missing_tools": missing,
        "complete": not missing,
    }


def _detect_gaps(question: str, tools_used: list[str], audit: dict,
                 fact_audit: dict) -> list[str]:
    """输出前找「该做没做」的硬缺口，作为一次自修复的依据。

    只用确定性信号，不猜模型意图：计划承诺的工具没调、问题点名了条号却没检索、
    计算事实齐全却没调用计算器。事实本身缺失时不逼模型补调计算工具——那只会
    诱导它再猜一次参数，应该直接在答复里列出待补充事实。
    """
    used = set(tools_used)
    reasons: list[str] = []

    missing_tools = list(audit.get("missing_tools") or [])
    if fact_audit.get("missing_labels"):
        missing_tools = [t for t in missing_tools if t != "calc_compensation"]
    if missing_tools:
        reasons.append(
            "计划中声明的工具未调用："
            + "、".join(TOOL_LABELS.get(t, t) for t in missing_tools)
        )
    if "search_law" not in used and re.search(r"第[一二三四五六七八九十百零0-9]+条", question or ""):
        reasons.append("问题点名了具体条号，但本次未调用 search_law 核验")

    needs_calc = bool(fact_audit.get("claims")) or bool(
        re.search(r"[0-9]", question or "")
        and re.search(r"多少|赔偿|补偿|工资|欠|加班|二倍|2N|N\+1", question or "")
    )
    if (
        "calc_compensation" not in used
        and needs_calc
        and fact_audit.get("complete", True)
        and "calc_compensation" not in missing_tools
    ):
        reasons.append("计算所需事实已齐全，但本次未成功调用 calc_compensation")

    return reasons


class _TokenFilter:
    """过滤模型把工具调用写成正文时漏出的特殊标记与参数块。

    现象：最后一步是「无 tools 的流式调用」，个别模型仍会输出
    <｜tool▁calls▁begin｜>{...}<｜tool▁calls▁end｜>。若不处理，用户会直接
    看到模板标记和半截 JSON。这里按块丢弃，并保留可能被 chunk 截断的尾巴。
    """

    def __init__(self) -> None:
        self.tail = ""
        self.in_block = False

    def feed(self, text: str) -> str:
        s = self.tail + text
        self.tail = ""
        out: list[str] = []
        i = 0
        while i < len(s):
            if self.in_block:
                m = re.search(r"<[｜|][^>]*?calls?▁end[^>]*?[｜|]>", s[i:])
                if not m:
                    rest = s[i:]
                    self.tail = rest if len(rest) < 40 else ""
                    return "".join(out)
                i += m.end()
                self.in_block = False
                continue

            if s[i] != "<":
                out.append(s[i])
                i += 1
                continue

            j = s.find(">", i)
            if j == -1:
                seg = s[i:]
                if len(seg) < 40:
                    self.tail = seg
                else:
                    out.append(seg)
                break

            seg = s[i:j + 1]
            if "▁" in seg and ("｜" in seg or "|" in seg):
                if "call" in seg and "begin" in seg:
                    self.in_block = True
                i = j + 1
                continue
            out.append(seg)
            i = j + 1
        return "".join(out)

    def flush(self) -> str:
        if self.in_block:
            self.tail = ""
            return ""
        out, self.tail = self.tail, ""
        return out


def run_agent_stream(req: AgentRequest) -> Iterator[str]:
    """领域前置判定 → 工具循环 + 最终回答流式。"""
    started = time.time()
    # 先把判定结果推给前端：前端据此在回答之前渲染边界提示条，
    # 并把右侧「法规 / 类案 / 常见争议」全部清零（领域外没有任何可用资料）。
    verdict = classify(req.message)
    yield _sse("domain", {
        "in_domain": verdict.in_domain,
        "topic": verdict.topic,
        "notice": verdict.notice,
        "confidence": verdict.confidence,
    })

    if not verdict.in_domain:
        # 短路：完全不进工具循环、不检索法条、不调模型、不生成类案。
        # 固定文案保证零幻觉，也不会出现「见上方（一）所述条文」这种假引用。
        reply = out_of_domain_reply(verdict)
        for piece in _chunk(reply):
            yield _sse("token", {"text": piece})
        _log_run({
            "message_hash": text_hash(req.message),
            "message_len": len(req.message),
            "in_domain": False,
            "topic": verdict.topic,
            "tools_used": [],
            "rounds": 0,
            "repaired": False,
            "duration_ms": int((time.time() - started) * 1000),
        })
        yield _sse("done", {
            "tools_used": [],
            "rounds": 0,
            "citation_audit": None,
            "in_domain": False,
            "plan_audit": None,
            "fact_audit": None,
            "fact_blocks": 0,
            "repaired": False,
            "repair_reasons": [],
        })
        return

    messages = _build_messages(req)
    fact_audit = collect_fact_audit(req.history, req.message)
    yield _sse("facts", fact_audit)

    # 缺关键槽位先追问（不硬算）：只问最关键的一个问题，轮次有上限，
    # 已问过的槽位不重复问；信息齐全时 next_clarify 一定返回 None。
    clarify = next_clarify(fact_audit, req.history, req.message)
    if clarify:
        yield _sse("clarify", clarify)
        for piece in _chunk(clarify["question"]):
            yield _sse("token", {"text": piece})
        _log_run({
            "message_hash": text_hash(req.message),
            "message_len": len(req.message),
            "in_domain": True,
            "topic": verdict.topic,
            "tools_used": [],
            "rounds": 0,
            "repaired": False,
            "clarify_slot": clarify["slot"],
            "clarify_round": clarify["rounds_used"] + 1,
            "fact_missing": fact_audit.get("missing", []),
            "duration_ms": int((time.time() - started) * 1000),
        })
        yield _sse("done", {
            "tools_used": [],
            "rounds": 0,
            "citation_audit": None,
            "in_domain": True,
            "plan_audit": None,
            "fact_audit": fact_audit,
            "fact_blocks": 0,
            "repaired": False,
            "repair_reasons": [],
            "guard_audit": None,
            "unverified_articles": [],
            "generation_audit": None,
            "uncertainty": None,
            "clarify": clarify,
        })
        return

    facts_prompt = fact_context(fact_audit)
    if facts_prompt:
        messages.append({"role": "system", "content": facts_prompt})
    all_user_text = "\n".join(
        [str(h.get("content", "")) for h in req.history if h.get("role") == "user"]
        + [req.message]
    )
    # 金额池：用户原话里说过的数字先入池，工具返回的数字在后面逐轮补进去
    amount_pool: set[float] = set()
    _collect_amounts(all_user_text, amount_pool)
    tools_used: list[str] = []
    verified_articles: set[str] = set()   # 本次 search_law 实际返回的条号
    state: dict = {
        "plan": None,           # 模型登记的执行计划（plan_tasks 返回）
        "fact_blocks": 0,
        "fact_conflicts": [],
        "fact_missing": [],
        "digests": [],          # 工具结果摘要，供多路径采样做紧凑上下文
    }
    repaired = False
    repair_reasons: list[str] = []
    rounds = 0

    try:
        for rounds in range(1, MAX_ROUNDS + 1):
            if not (yield from _run_tool_round(
                messages, all_user_text, tools_used, verified_articles, state, fact_audit,
                amount_pool,
            )):
                break

        # ---- 计划核对：计划里承诺的工具是否真的调用过 ----
        plan_audit = _plan_audit(state["plan"], tools_used)
        repair_reasons = _detect_gaps(req.message, tools_used, plan_audit, fact_audit)

        # 有硬缺口就补跑一轮（最多一次）：把缺口写回对话，让模型自己补调工具。
        # 只补一轮是为了不给用户增加不可预期的等待，也避免模型借机多查。
        if repair_reasons:
            repaired = True
            rounds += 1
            yield _sse("repair", {"reasons": repair_reasons})
            messages.append({
                "role": "system",
                "content": (
                    "【执行核对】你登记的计划与实际工具调用不一致：\n- "
                    + "\n- ".join(repair_reasons)
                    + "\n请补调必要工具（一次调用即可）；若确认确实不需要，必须只依据已返回的"
                      "结果作答，不得凭记忆补条号或金额。"
                ),
            })
            force_calc = (
                fact_audit.get("complete", False)
                and "calc_compensation" not in tools_used
                and any("calc_compensation" in r for r in repair_reasons)
            )
            yield from _run_tool_round(
                messages, all_user_text, tools_used, verified_articles, state, fact_audit,
                amount_pool,
                required_tool="calc_compensation" if force_calc else None,
            )
            plan_audit = _plan_audit(state["plan"], tools_used)

        # 工具阶段已结束：先让模型在「本次检索命中的条号」闭集里选择引用集合。
        # 这是协议层约束（工具参数 enum + 强制 tool_choice），不是提示词请求；
        # 实现与 /api/qa 共用 src/citation.select_citations，两条路只差抑制时机。
        # 正文允许的 id 仍是**工具返回的完整闭集**（selected 是模型的引用计划，
        # 不是收窄后的唯一许可，避免把已检索到的合法条号误抑制）。
        _, selection_audit = select_citations(
            messages, verified_articles, client=_llm, model=_model()
        )
        selected_articles = set(selection_audit.get("selected") or [])
        allowed_articles = set(verified_articles)
        # 只有真正走闭集工具选中时才告诉模型「优先引用」；回退到完整白名单时不写这句，
        # 免得把「全部条号」说成模型的选择。
        picked = selected_articles if selection_audit.get("mode") == "closed_set_tool" else set()
        # 即使本次没有检索，也必须下发空白名单，否则短补充轮可能凭记忆写出未核验条号。
        messages.append(whitelist_message(allowed_articles, picked))

        if fact_audit.get("missing_labels"):
            messages.append({
                "role": "system",
                "content": (
                    "【输出前事实复核】精确计算仍缺："
                    + "、".join(fact_audit["missing_labels"])
                    + "。不得编造这些事实或输出无工具依据的确定总额；"
                    "先给已能确定的规则，再明确请用户补充缺失项。"
                ),
            })
        if state["fact_blocks"]:
            messages.append({
                "role": "system",
                "content": (
                    "【输出前拦截复核】本次有计算调用被事实闸门拦截。被拦截情形没有"
                    "合法计算结果，不得口算、估算或给出总额；只能引用成功 tool_result "
                    "里的金额，并明确哪些情形因缺事实未计算。"
                ),
            })
        elif not fact_audit.get("missing_labels") and fact_audit.get("claims") \
                and "calc_compensation" not in tools_used:
            messages.append({
                "role": "system",
                "content": (
                    "【输出前工具复核】本次 calc_compensation 仍未成功执行。"
                    "不得口算或输出任何确定赔偿总额；如实说明计算工具未成功，并请用户重试。"
                ),
            })

        # 工具阶段已结束：再明确一次「直接作答」。个别模型会在无 tools 的调用里
        # 把工具调用写成正文（假调用），漏出的标记由 _TokenFilter 兜底。
        messages.append({
            "role": "user",
            "content": (
                "【系统提示】工具阶段已结束，现在请直接输出自然语言回答。"
                "不要再调用或模拟任何工具，不要输出 <｜tool…｜> 这类标记；"
                "缺少必要数值时明确说明「无法精确计算」及所需参数，不要猜测。"
            ),
        })

        # 多路径一致性：最终回答前采样 N 路结论要点。一致度过低直接拒答，
        # 中等则保留回答但在末尾标注「建议线下核实」——不把不稳定的推断包装成确定结论。
        # 只为「有实质内容」的问题采样（用过工具 / 有争议类型 / 较长提问），
        # 问候与寒暄不额外消耗三次调用；缺数据时前端也不渲染一致度。
        substantive = bool(tools_used) or bool(fact_audit.get("claims")) or len(req.message) >= 15
        uncertainty = _uncertainty_audit(
            req.message, allowed_articles or verified_articles, state["digests"]
        ) if substantive else None
        selection_only_audit = {
            "mode": "closed_set_tool",
            "constraint": "equivalent",
            "citation_selection": selection_audit,
            "allowed_articles": sorted(allowed_articles),
            "selected_articles": sorted(selected_articles),
            "suppressed_articles": 0,
            "suppressed_amounts": 0,
            "posthoc_article_rewrites": 0,
            "posthoc_amount_rewrites": 0,
        }
        if uncertainty:
            yield _sse("uncertainty", uncertainty)
            if uncertainty["decision"] == "refuse":
                reply = refusal_reply(
                    uncertainty, config.UNCERTAINTY_CAUTION, config.UNCERTAINTY_REFUSE
                )
                for piece in _chunk(reply):
                    yield _sse("token", {"text": piece})
                _log_run({
                    "message_hash": text_hash(req.message),
                    "message_len": len(req.message),
                    "in_domain": True,
                    "tools_used": tools_used,
                    "rounds": rounds,
                    "repaired": repaired,
                    "uncertainty_agreement": uncertainty["agreement"],
                    "uncertainty_decision": "refuse",
                    "citation_selected": selection_audit.get("selected", []),
                    "duration_ms": int((time.time() - started) * 1000),
                })
                yield _sse("done", {
                    "tools_used": tools_used,
                    "rounds": rounds,
                    "citation_audit": None,
                    "in_domain": True,
                    "plan_audit": plan_audit,
                    "fact_audit": fact_audit,
                    "fact_blocks": state["fact_blocks"],
                    "repaired": repaired,
                    "repair_reasons": repair_reasons,
                    "guard_audit": None,
                    "unverified_articles": [],
                    "generation_audit": {**selection_only_audit, "refused_before_generation": True},
                    "uncertainty": uncertainty,
                    "clarify": None,
                })
                return

        # 最终回答：不带 tools，流式输出；温度归零，保证同一输入不漂移
        stream = _llm.chat.completions.create(
            model=_model(),
            messages=messages,
            temperature=0,
            stream=True,
        )
        answer_parts: list[str] = []
        flt = _TokenFilter()
        # 生成期约束：条号闭集与金额出处在这里做短语级抑制（有界前瞻），
        # 用户端不会先看到白名单外条号/池外金额再被替换。
        # 注意：这是等效实现，不是解码期 mask（原因见 src/constraint.py 顶部说明）。
        constraint = StreamingConstraintFilter(allowed_articles, amount_pool)
        # 输出安全闸仍按句缓冲处理绝对化承诺、越界意见、已废止法规与提示词泄露；
        # 条号/金额不再交给它事后清洗（allowed_* 传 None），避免同一规则两处执行。
        guard = SentenceGuard()

        def _push(text: str):
            """过生成期约束 + 句级安全闸，返回需要推给前端的文本。"""
            if not text:
                return ""
            return guard.feed(constraint.feed(text))

        for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            piece = getattr(delta, "content", None)
            if not piece:
                continue
            safe = _push(flt.feed(piece))
            if safe:
                answer_parts.append(safe)
                yield _sse("token", {"text": safe})
        tail = flt.flush()
        if tail:
            safe = _push(tail)
            if safe:
                answer_parts.append(safe)
                yield _sse("token", {"text": safe})
        rest = constraint.flush()
        if rest:
            safe = guard.feed(rest)
            if safe:
                answer_parts.append(safe)
                yield _sse("token", {"text": safe})
        rest_guard = guard.flush()
        if rest_guard:
            answer_parts.append(rest_guard)
            yield _sse("token", {"text": rest_guard})

        # 一致度中等：保留回答，但在末尾如实标注，避免被读成确定结论。
        if uncertainty and uncertainty["decision"] == "caution":
            notice = caution_notice(uncertainty, config.UNCERTAINTY_CAUTION)
            answer_parts.append(notice)
            yield _sse("token", {"text": notice})

        if not "".join(answer_parts).strip():
            fallback = "本次未生成有效回答，请补充关键事实（月薪、工作年限、所在地区）后重试。"
            answer_parts.append(fallback)
            yield _sse("token", {"text": fallback})

        audit = citation_audit("".join(answer_parts), allowed_articles)
        guard_audit = guard_audit_summary(guard.hits)
        gen = constraint.summary()
        generation_audit = {
            **gen,
            "mode": (
                "closed_set_tool+phrase_suppress" if verified_articles else "phrase_suppress"
            ),
            "constraint": "equivalent",
            "citation_selection": selection_audit,
            "allowed_articles": sorted(allowed_articles),
            "selected_articles": sorted(selected_articles),
            "posthoc_article_rewrites": sum(1 for h in guard.hits if h["rule"] == "条号未核验"),
            "posthoc_amount_rewrites": sum(1 for h in guard.hits if h["rule"] == "金额无出处"),
        }
        _log_run({
            "message_hash": text_hash(req.message),
            "message_len": len(req.message),
            "in_domain": True,
            "tools_used": tools_used,
            "rounds": rounds,
            "repaired": repaired,
            "repair_reasons": repair_reasons,
            "plan_planned": plan_audit.get("planned"),
            "plan_covered": plan_audit.get("covered"),
            "plan_complete": plan_audit.get("complete"),
            "fact_known": fact_audit.get("known", []),
            "fact_missing": fact_audit.get("missing", []),
            "fact_carried": fact_audit.get("carried_from_history", []),
            "fact_blocks": state["fact_blocks"],
            "citation_total": audit.get("total", 0),
            "citation_unverified": audit.get("unverified", []),
            "citation_selected": selection_audit.get("selected", []),
            "generation_suppressed_articles": generation_audit["suppressed_articles"],
            "generation_suppressed_amounts": generation_audit["suppressed_amounts"],
            "posthoc_rewrites": (
                generation_audit["posthoc_article_rewrites"]
                + generation_audit["posthoc_amount_rewrites"]
            ),
            "uncertainty_agreement": (uncertainty or {}).get("agreement"),
            "uncertainty_decision": (uncertainty or {}).get("decision"),
            "guard_hits": guard_audit.get("hits", 0),
            "guard_rules": guard_audit.get("rules", {}),
            "duration_ms": int((time.time() - started) * 1000),
        })
        yield _sse("done", {
            "tools_used": tools_used,
            "rounds": rounds,
            "citation_audit": audit,
            "in_domain": True,
            "plan_audit": plan_audit,
            "fact_audit": fact_audit,
            "fact_blocks": state["fact_blocks"],
            "repaired": repaired,
            "repair_reasons": repair_reasons,
            "guard_audit": guard_audit,
            # 回答里被生成期抑制的白名单外条号（见 src/constraint.py）
            "unverified_articles": unverified_articles(constraint.hits),
            "generation_audit": generation_audit,
            "uncertainty": uncertainty,
            "clarify": None,
        })

    except Exception as e:  # noqa: BLE001
        _log_run({
            "message_hash": text_hash(req.message),
            "message_len": len(req.message),
            "in_domain": True,
            "tools_used": tools_used,
            "rounds": rounds,
            "repaired": repaired,
            "error": type(e).__name__,
            "duration_ms": int((time.time() - started) * 1000),
        })
        yield _sse("error", {"message": f"Agent 执行失败：{e}"})


def _collect_amounts(text: str, pool: set[float]) -> None:
    """把文本里的数字（含「X万」两种写法）收进金额池。

    金额池 = 用户原话 ∪ 工具返回。回答里出现池外的金额，说明是模型自己推断的，
    由输出安全闸换成占位符（见 src/output_guard.py 的 allowed_amounts）。
    """
    pool |= amounts_in(text)


def _model() -> str:
    """Agent 专用模型（见 config.AGENT_MODEL 的注释）。

    审查/问答用 LLM_MODEL（DeepSeek-V3）要长文本质量；Agent 要的是**稳定的
    function calling 遵循度**——实测 DeepSeek-V3 在硅基流动上会把工具调用写成
    正文 JSON 而非原生 tool_calls（「假调用」），DeepSeek-V3.1 稳定返回原生
    tool_calls，且在「先查法条再算金额」的多工具场景下遵循更一致。
    """
    return config.AGENT_MODEL


def run_agent(req: AgentRequest) -> dict:
    """非流式版本：把 SSE 拼回一个完整结果，供 curl / 脚本调用。"""
    steps: list[Step] = []
    answer_parts: list[str] = []
    tools_used: list[str] = []
    citation_audit: dict = {}
    plan_audit: dict = {}
    fact_audit: dict = {}
    guard_audit: dict = {}
    generation_audit: dict = {}
    uncertainty: dict | None = None
    clarify: dict | None = None
    tool_results: list[dict] = []
    fact_blocks = 0
    repaired = False
    repair_reasons: list[str] = []
    rounds = 0
    in_domain = True
    topic = ""
    error = None

    for raw in run_agent_stream(req):
        # 直接复用同一套逻辑，避免两套实现漂移
        lines = [ln for ln in raw.split("\n") if ln.strip()]
        event = next((ln[6:].strip() for ln in lines if ln.startswith("event:")), "")
        data_line = next((ln[5:].strip() for ln in lines if ln.startswith("data:")), "{}")
        try:
            data = json.loads(data_line)
        except json.JSONDecodeError:
            continue

        if event == "domain":
            in_domain = bool(data.get("in_domain", True))
            topic = data.get("topic", "")
        elif event == "facts":
            fact_audit = data
        elif event == "step":
            if data.get("kind") == "tool_call":
                steps.append(Step(step=f"调用 {data.get('label')}", detail=""))
            elif data.get("kind") == "tool_result":
                steps.append(Step(step=f"{data.get('label')} 完成", detail=data.get("detail", "")))
                tool_results.append({
                    "tool": data.get("tool", ""),
                    "detail": data.get("detail", ""),
                    "result": data.get("result") or {},
                })
        elif event == "token":
            answer_parts.append(data.get("text", ""))
        elif event == "repair":
            repair_reasons = data.get("reasons", [])
        elif event == "done":
            tools_used = data.get("tools_used", [])
            citation_audit = data.get("citation_audit") or {}
            plan_audit = data.get("plan_audit") or {}
            fact_audit = data.get("fact_audit") or fact_audit
            guard_audit = data.get("guard_audit") or {}
            generation_audit = data.get("generation_audit") or {}
            uncertainty = data.get("uncertainty") or None
            clarify = data.get("clarify") or None
            fact_blocks = int(data.get("fact_blocks") or 0)
            repaired = bool(data.get("repaired"))
            rounds = int(data.get("rounds") or 0)
        elif event == "error":
            error = data.get("message", "")

    return {
        "steps": [s.model_dump() for s in steps],
        "tools_used": tools_used,
        "reply": "".join(answer_parts),
        "citation_audit": citation_audit,
        "plan_audit": plan_audit,
        "fact_audit": fact_audit,
        "fact_blocks": fact_blocks,
        "guard_audit": guard_audit,
        "generation_audit": generation_audit,
        "uncertainty": uncertainty,
        "clarify": clarify,
        "tool_results": tool_results,
        "repaired": repaired,
        "repair_reasons": repair_reasons,
        "rounds": rounds,
        "in_domain": in_domain,
        "topic": topic,
        "error": error,
    }


@router.get("/audit")
def agent_audit(limit: int = 20):
    """最近若干次 Agent 运行的审计记录（只含元数据，不含对话或合同原文）。"""
    return {"runs": _recent_runs(max(1, min(limit, 200)))}


@router.post("/stream")
def agent_stream(req: AgentRequest):
    """SSE 流式 Agent：逐条推送工具调用与结果，最后逐字输出回答。"""
    if not req.message.strip():
        return StreamingResponse(
            iter([_sse("error", {"message": "消息不能为空"})]),
            media_type="text/event-stream",
        )
    return StreamingResponse(run_agent_stream(req), media_type="text/event-stream")


@router.post("/run")
def agent_run(req: AgentRequest):
    """非流式：一次性返回完整过程与回答。"""
    if not req.message.strip():
        return {"steps": [], "tools_used": [], "reply": "", "in_domain": True,
                "topic": "", "error": "消息不能为空"}
    return run_agent(req)
