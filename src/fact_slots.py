"""Agent 事实槽位：只从用户原话提取、跨轮合并，并校验计算工具入参。

助手生成的历史内容不参与抽取，避免模型上一轮猜的数字在下一轮变成「事实」。
同一槽位后出现的用户陈述覆盖先前值，因此「其实月薪是 9000」可以显式纠正。

这里不追求替模型理解所有自然语言，只锁定会改变金额或仲裁路径的硬事实；
无法确定的槽位保持缺失，交给模型追问，绝不补默认值。
"""
from __future__ import annotations

import re

SLOT_LABELS = {
    "monthly_wage": "月薪",
    "work_years": "本单位工作年限",
    "region": "所在地区",
    "start_date": "入职日期",
    "separation_date": "解除/离职日期",
    "local_avg_wage": "当地社平工资",
    "unsigned_months": "未签书面合同月数",
    "leave_days": "未休年假天数",
    "hrs_normal": "延时加班小时数",
    "hrs_rest": "休息日加班小时数",
    "hrs_legal": "法定节假日加班小时数",
    "injury_grade": "工伤伤残等级",
    "no_notice": "未提前30日书面通知",
}

SLOT_ORDER = tuple(SLOT_LABELS)

CLAIM_LABELS = {
    "illegal": "违法解除赔偿",
    "maternity": "三期违法解除赔偿",
    "negotiate": "协商解除补偿",
    "layoff": "经济性裁员补偿",
    "incompetent": "不能胜任解除补偿",
    "objective": "客观情况变化解除补偿",
    "probation_fail": "试用期解除",
    "serious_violation": "严重违纪解除",
    "double_wage": "未签合同二倍工资",
    "annual_leave": "未休年假折算",
    "overtime": "加班费",
    "work_injury": "工伤伤残补助",
}

# 这些场景需要哪些事实才能给出确定金额。地区会影响仲裁管辖和社平封顶，
# 但没有地区时仍可先做未封顶估算，因此不列为硬性缺口。
_TERMINATION = {
    "illegal", "maternity", "negotiate", "layoff", "incompetent", "objective"
}


def required_for(claims: list[str]) -> list[str]:
    required: set[str] = set()
    for claim in claims:
        if claim in _TERMINATION or claim in ("probation_fail", "serious_violation"):
            required.update(("monthly_wage", "work_years"))
        elif claim == "double_wage":
            required.update(("monthly_wage", "unsigned_months"))
        elif claim == "annual_leave":
            required.update(("monthly_wage", "leave_days"))
        elif claim == "work_injury":
            required.update(("monthly_wage", "injury_grade"))
        elif claim == "overtime":
            required.add("monthly_wage")
    if "overtime" in claims:
        # 具体小时槽位在合并后单独判断：三类至少填一类。
        required.add("overtime_hours")
    return [k for k in (*SLOT_ORDER, "overtime_hours") if k in required]


_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
           "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_NUM = r"(\d+(?:\.\d+)?|[一二三四五六七八九十两]+)"


def _cn_number(text: str) -> float | None:
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    if text == "十":
        return 10.0
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return float(tens * 10 + ones)
    if text in _CN_NUM:
        return float(_CN_NUM[text])
    return None


def _money(num: str, unit: str = "") -> float:
    value = float(num)
    if unit in ("万", "w", "W"):
        value *= 10000
    elif unit in ("千", "k", "K"):
        value *= 1000
    return value


def _slot(value, evidence: str) -> dict:
    return {"value": value, "evidence": evidence.strip()}


_WORK_RE = re.compile(
    rf"(?:工龄(?:为|是)?|工作(?:了|满)?|干了|入职)\s*{_NUM}\s*(年|个月|月)(半)?"
)
_WAGE_RE = re.compile(
    r"(?P<label>月平均工资|月均工资|月薪(?:是|为)?|月工资|每月工资|工资(?:每月|是|为|约为|大概为)?|每月(?:应发|到手))"
    r"\s*(?:约|大概|差不多|人民币)?\s*(?P<num>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>万|千|k|K|w|W)?\s*(?:元|块)?"
)
_LOCAL_WAGE_RE = re.compile(
    r"(?:社平工资|社会平均工资|职工月平均工资)\s*(?:为|是|约)?\s*"
    r"(\d+(?:\.\d+)?)\s*(万|千|k|K|w|W)?\s*(?:元|块)?"
)
_DATE = r"\d{4}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?"

# 只匹配明确地名，避免把「在公司」「在单位」抽成地区。
_REGIONS = (
    "北京", "上海", "天津", "重庆", "广州", "深圳", "杭州", "南京", "苏州",
    "成都", "武汉", "西安", "长沙", "郑州", "青岛", "济南", "合肥", "福州",
    "厦门", "宁波", "无锡", "东莞", "佛山", "珠海", "沈阳", "大连", "哈尔滨",
    "长春", "石家庄", "太原", "南昌", "昆明", "贵阳", "南宁", "兰州", "西宁",
    "银川", "乌鲁木齐", "拉萨", "海口", "三亚", "呼和浩特", "唐山", "保定",
    "洛阳", "徐州", "常州", "南通", "温州", "嘉兴", "金华", "泉州", "惠州",
    "中山", "烟台", "潍坊", "临沂", "芜湖", "赣州", "绵阳", "柳州", "珠海",
)


def extract_claims(text: str) -> list[str]:
    """识别需要计算的争议类型；没有明确赔偿意图时不制造槽位要求。"""
    t = text or ""
    claims: list[str] = []

    def add(key: str) -> None:
        if key not in claims:
            claims.append(key)

    terminated = bool(re.search(r"辞退|解除|解掉|解聘|开除|炒鱿鱼|裁员|不续签|终止劳动合同", t))
    if re.search(r"二倍工资|双倍工资|(?:没|未|没有)签.{0,6}(?:书面)?劳动合同|不签合同", t):
        add("double_wage")
    if re.search(r"年假|年休假", t) and re.search(r"未休|没休|折算|补偿|多少|追讨", t):
        add("annual_leave")
    if "加班" in t and re.search(r"加班费|多少|追讨|不给|未支付|没有给|欠薪", t):
        add("overtime")
    if "工伤" in t and re.search(r"赔偿|补助|\d+\s*级|[一二三四五六七八九十]+级", t):
        add("work_injury")
    if terminated:
        if re.search(r"孕期|怀孕|产期|哺乳期|三期", t):
            add("maternity")
        if re.search(r"经济性裁员|裁员", t):
            add("layoff")
        if re.search(r"协商一致|协商解除", t):
            add("negotiate")
        if re.search(r"不能胜任|不胜任", t):
            add("incompetent")
        if re.search(r"客观情况", t):
            add("objective")
        if re.search(r"试用期.{0,12}(?:不符合|不合格|辞退)|不符合录用条件", t):
            add("probation_fail")
        if re.search(r"严重违纪|严重失职|严重违反", t):
            add("serious_violation")
        if re.search(r"违法|无理由|突然|非法|强行|直接.{0,4}(?:辞退|开除)|被辞退|被开除", t):
            add("illegal")
    return claims


def extract_slots(text: str) -> dict[str, dict]:
    t = text or ""
    out: dict[str, dict] = {}

    m = _LOCAL_WAGE_RE.search(t)
    if m:
        out["local_avg_wage"] = _slot(_money(m.group(1), m.group(2) or ""), m.group(0))

    for m in _WAGE_RE.finditer(t):
        # 「社平工资10000」不是个人月薪；「拖欠工资2个月」也不是月薪。
        if "社平" in t[max(0, m.start() - 4):m.start()] or (
            m.group("label") == "月平均工资" and "职工" in t[max(0, m.start() - 4):m.start()]
        ):
            continue
        tail = t[m.end():m.end() + 3]
        if not m.group("unit") and re.match(r"(?:个?月|年|天)", tail):
            continue
        out["monthly_wage"] = _slot(_money(m.group("num"), m.group("unit") or ""), m.group(0))
        break

    m = _WORK_RE.search(t)
    if m:
        value = _cn_number(m.group(1))
        unit, half = m.group(2), m.group(3)
        if value is not None and not (unit == "年" and value > 100):
            years = value / 12 if unit in ("月", "个月") else value
            if half:
                years += 0.5
            out["work_years"] = _slot(round(years, 4), m.group(0))

    for region in _REGIONS:
        m = re.search(rf"{re.escape(region)}(?:市|省|自治区)?", t)
        if m:
            out["region"] = _slot(region, m.group(0))
            break

    m = re.search(rf"({_DATE})\s*(?:入职|参加工作|开始工作)", t)
    if not m:
        m = re.search(rf"入职(?:时间|日期)?(?:为|是|在)?\s*({_DATE})", t)
    if m:
        out["start_date"] = _slot(re.sub(r"\s", "", m.group(1)), m.group(0))

    # 日期与解除动词之间常夹着「被无理由」「被公司违法」等修饰，
    # 允许同一句内隔几个字，但不能跨标点，避免把别的日期当解除日。
    m = re.search(
        rf"({_DATE})\s*[^，。；！？\n]{{0,8}}?(?:辞退|解除|离职|终止|开除|裁员|解雇)", t
    )
    if m:
        out["separation_date"] = _slot(re.sub(r"\s", "", m.group(1)), m.group(0))

    patterns = {
        "unsigned_months": (
            rf"{_NUM}\s*个?月.{{0,12}}?(?:没|未|没有)签", rf"(?:没|未|没有)签.{{0,12}}?{_NUM}\s*个?月",
        ),
        "leave_days": (
            rf"{_NUM}\s*天(?:年假|年休假)", rf"(?:年假|年休假).{{0,10}}?{_NUM}\s*天",
        ),
        "hrs_normal": (rf"(?:延时|工作日)加班.{{0,10}}?{_NUM}\s*小时",),
        "hrs_rest": (rf"(?:休息日|周末)加班.{{0,10}}?{_NUM}\s*小时",),
        "hrs_legal": (rf"(?:法定节假日|法定假日|节假日)加班.{{0,10}}?{_NUM}\s*小时",),
        "injury_grade": (rf"工伤.{{0,12}}?{_NUM}\s*级", rf"{_NUM}\s*级工伤"),
    }
    for key, regs in patterns.items():
        for reg in regs:
            m = re.search(reg, t)
            if m:
                value = _cn_number(m.group(1))
                if value is not None:
                    out[key] = _slot(int(value) if key == "injury_grade" else value, m.group(0))
                    break

    if re.search(r"(?:未|没有|不曾)提前\s*(?:30|三十)\s*(?:日|天).{0,8}通知", t):
        m = re.search(r"(?:未|没有|不曾)提前\s*(?:30|三十)\s*(?:日|天).{0,8}通知", t)
        out["no_notice"] = _slot(True, m.group(0))
    return out


def _display(key: str, value) -> str:
    if key in ("monthly_wage", "local_avg_wage"):
        return f"{value:g} 元/月"
    if key == "work_years":
        return f"{value:g} 年"
    if key in ("unsigned_months",):
        return f"{value:g} 个月"
    if key == "leave_days":
        return f"{value:g} 天"
    if key.startswith("hrs_"):
        return f"{value:g} 小时"
    if key == "injury_grade":
        return f"{value} 级"
    if key == "no_notice":
        return "是" if value else "否"
    return str(value)


def collect_fact_audit(history: list[dict], message: str) -> dict:
    """按用户轮次合并事实；返回可直接通过 SSE 发给前端的结构。"""
    turns = [
        str(h.get("content", ""))
        for h in (history or [])
        if h.get("role") == "user" and h.get("content")
    ]
    turns.append(message or "")

    # 当前轮明确换题时以当前争议为准；补充数字、追问「那能赔多少」时沿用上一争议。
    claims = extract_claims(message)
    if not claims:
        for text in reversed(turns[:-1]):
            claims = extract_claims(text)
            if claims:
                break

    slots: dict[str, dict] = {}
    for turn, text in enumerate(turns, 1):
        for key, item in extract_slots(text).items():
            slots[key] = {
                **item,
                "label": SLOT_LABELS[key],
                "display": _display(key, item["value"]),
                "turn": turn,
                "origin": "current" if turn == len(turns) else "history",
            }

    required = required_for(claims)
    # 短回复「8000元，3年」常省略槽位名。陈述式短答中的数值既可用于
    # 补缺，也可纠正前轮旧值；疑问句（如「3年怎么算？」）不按事实陈述处理。
    short_answer = len(turns) > 1 and len(message.strip()) <= 40 and not re.search(
        r"[?？]|怎么|为什么|什么|吗|呢", message
    )
    if short_answer:
        if "monthly_wage" in required:
            m = re.search(r"(\d+(?:\.\d+)?)\s*(元|块|千|k|K|万|w|W)", message)
            if m:
                value = _money(m.group(1), m.group(2))
                slots["monthly_wage"] = {
                    "value": value, "evidence": m.group(0), "label": SLOT_LABELS["monthly_wage"],
                    "display": _display("monthly_wage", value), "turn": len(turns), "origin": "current",
                }
        if "work_years" in required:
            m = re.search(rf"{_NUM}\s*年(半)?", message)
            if m:
                value = _cn_number(m.group(1))
                if value is not None and value <= 100:
                    value += 0.5 if m.group(2) else 0
                    slots["work_years"] = {
                        "value": value, "evidence": m.group(0), "label": SLOT_LABELS["work_years"],
                        "display": _display("work_years", value), "turn": len(turns), "origin": "current",
                    }

    known = [k for k in SLOT_ORDER if k in slots]
    hour_keys = [k for k in ("hrs_normal", "hrs_rest", "hrs_legal") if k in slots]
    missing = [
        k for k in required
        if (k == "overtime_hours" and not hour_keys) or (k != "overtime_hours" and k not in slots)
    ]
    labels = {**SLOT_LABELS, "overtime_hours": "加班小时数（三类至少一项）"}
    return {
        "slots": {k: slots[k] for k in known},
        "known": known,
        "claims": claims,
        "claim_labels": [CLAIM_LABELS.get(c, c) for c in claims],
        "required": required,
        "missing": missing,
        "missing_labels": [labels[k] for k in missing],
        "complete": not missing,
        "turns": len(turns),
        "carried_from_history": [k for k in known if slots[k]["origin"] == "history"],
    }


# ---------- 缺槽位主动追问 ----------
# 只在「要算金额、但关键事实没有用户原话」时启用：先问最关键的一个问题，
# 有轮次上限，历史里已经问过的槽位不再重复问。信息齐全时绝不追问。
CLARIFY_QUESTIONS = {
    "monthly_wage": "为了按法定口径核算，请先告诉我：解除（或离职）前 12 个月的平均月工资大约是多少？（税前，写个约数即可）",
    "work_years": "请补充你在本单位的工作年限（例如「2 年 3 个月」），它直接决定补偿月数。",
    "unsigned_months": "请补充未签书面劳动合同的时间：从入职第 2 个月起算，一共几个月？",
    "leave_days": "请补充未休年假的天数（或对应的年度），年假折算要按日工资计算。",
    "overtime_hours": "请补充加班小时数：工作日延时、休息日、法定节假日分别多少小时？",
    "injury_grade": "请补充工伤伤残等级（例如「十级」），不同等级对应不同补助标准。",
    "local_avg_wage": "请补充用人单位所在地的社平工资（用于判断三倍封顶），不知道可以说明。",
    "start_date": "请补充入职日期（年月即可），用于核对工龄与二倍工资起算点。",
    "separation_date": "请补充解除/离职日期（年月即可），用于核对仲裁时效。",
}
CLAIM_TYPE_QUESTION = (
    "公司是以什么方式与你解除的？（协商一致、公司单方辞退、经济性裁员、"
    "试用期不合格，还是你主动离职？）解除方式不同，计算口径也不同。"
)
CLAIM_TYPE_LABEL = "解除方式"

# 追问优先级：先问最影响金额、且用户一句话就能答的槽位。
_CLARIFY_PRIORITY = (
    "monthly_wage", "work_years", "overtime_hours", "unsigned_months",
    "leave_days", "injury_grade", "separation_date", "start_date", "local_avg_wage",
)


def _clarify_slots(history: list[dict]) -> tuple[set[str], int]:
    """从历史里的助手消息还原「已经问过哪些槽位、问了几轮」。

    只认本模块自己的标准问法：助手回答里出现某个槽位的标准问题原文，
    就算问过该槽位。这样不依赖任何隐藏标记，也不怕用户改口。
    """
    asked: set[str] = set()
    rounds = 0
    for h in history or []:
        if h.get("role") != "assistant":
            continue
        content = str(h.get("content") or "")
        if not content:
            continue
        hit = False
        for key, question in CLARIFY_QUESTIONS.items():
            if question in content:
                asked.add(key)
                hit = True
        if CLAIM_TYPE_QUESTION in content:
            asked.add("claim_type")
            hit = True
        if hit:
            rounds += 1
    return asked, rounds


def _wants_document(message: str) -> bool:
    """用户明确要文书时，优先出草稿（缺失项写「待补充」），不先追问。"""
    return bool(re.search(r"仲裁申请|申请书|起草|文书|催告函|通知书|答辩", message or ""))


# 只有在用户确实要「算钱」时才追问；问「最多能加多少小时」「合法吗」这类
# 规则题不该被追问月薪（否则就是误追问）。
_AMOUNT_INTENT = re.compile(
    r"赔多少|补偿多少|赔偿多少|能拿多少|拿到 ?钱|赔 ?钱|多少钱|金额|怎么算|如何计算|"
    r"几个月|多少个月|多少年|月数|要回多少|主张多少|算一下|算算"
)
# 程序/规则类问题（时效、条件、合法性、标准）优先讲规则，不先追问个人金额。
_RULE_ONLY = re.compile(
    r"时效|期限|多久|多长时间|合法吗|违法吗|有效吗|什么标准|按什么标准|条件|流程|程序"
)
_PERSONAL_AMOUNT = re.compile(r"赔多少|多少钱|金额|拿到 ?钱|主张多少|能拿多少")


def _asks_amount(message: str) -> bool:
    t = message or ""
    if _RULE_ONLY.search(t) and not _PERSONAL_AMOUNT.search(t):
        return False
    return bool(_AMOUNT_INTENT.search(t))


def _ambiguous_termination(message: str) -> bool:
    """识别「被辞退但没说解除方式，又在问金额」的情形。"""
    t = message or ""
    return bool(
        re.search(r"辞退|解除|开除|解雇|裁员|终止劳动合同", t)
        and re.search(r"多少|赔|补偿|赔偿|金额|能拿|要回|主张", t)
    )


def next_clarify(audit: dict, history: list[dict], message: str,
                 max_rounds: int | None = None, *,
                 require_amount_intent: bool = True) -> dict | None:
    """缺关键槽位时返回一条「最该问的问题」；不需要追问时返回 None。

    触发条件（全部满足）：
      1. 本次争议需要计算金额，且存在缺口；
      2. 用户本轮确实在问「算多少钱」（或正在上一轮追问的补充流程里）；
      3. 用户没有明确要求先出文书；
      4. 已有追问轮次未达上限；
      5. 该槽位在历史里没有问过（不重复问）。
    信息齐全（missing 为空）时永远返回 None，保证「误追问率」为 0。

    `require_amount_intent=False` 供文书生成前的事实核对使用：那一场景不看
    用户是否在问钱、也不看是否要文书，只看事实缺口；问法仍是本模块的同一份
    标准问题，不另写一套。
    """
    if max_rounds is None:
        try:
            import config
            max_rounds = config.CLARIFY_MAX_ROUNDS
        except Exception:  # noqa: BLE001  配置不可用时退回保守上限
            max_rounds = 2

    message = message or ""
    asked, rounds = _clarify_slots(history)
    # 文书意图看最近两轮用户话：用户说过「帮我起草申请书」后，后续补充信息
    # 也不该再被追问，直接把缺项写进草稿即可。
    recent_user = " ".join(
        str(h.get("content") or "") for h in (history or [])[-4:] if h.get("role") == "user"
    )
    if require_amount_intent and (_wants_document(message) or _wants_document(recent_user)):
        return None
    if rounds >= max_rounds:
        return None
    # 已经在补信息流程里（上一轮追问过）就不再要求本轮原话出现「算钱」字样，
    # 否则用户只回「8000 元」时会被误判为不想计算。
    in_flow = rounds > 0
    if require_amount_intent and not (_asks_amount(message) or in_flow):
        return None

    claims = audit.get("claims") or []
    if not claims:
        # 没有可计算的争议类型：只在「被辞退 + 问金额」时追问解除方式。
        if _ambiguous_termination(message) and "claim_type" not in asked:
            return {
                "slot": "claim_type",
                "label": CLAIM_TYPE_LABEL,
                "question": CLAIM_TYPE_QUESTION,
                "rounds_used": rounds,
                "budget": max_rounds,
            }
        return None

    missing = list(audit.get("missing") or [])
    if not missing:
        return None

    ordered = [k for k in _CLARIFY_PRIORITY if k in missing]
    ordered += [k for k in missing if k not in ordered]
    for key in ordered:
        if key in asked:
            continue
        question = CLARIFY_QUESTIONS.get(key)
        if not question:
            continue
        label = SLOT_LABELS.get(key, key)
        return {
            "slot": key,
            "label": label,
            "question": question,
            "rounds_used": rounds,
            "budget": max_rounds,
        }
    return None


def fact_context(audit: dict) -> str:
    """给模型的简洁事实约束，不含助手生成内容。"""
    if not audit.get("known") and not audit.get("claims"):
        return ""
    lines = ["【事实槽位核对】以下事实只来自用户原话，工具入参必须一致："]
    for key in audit.get("known", []):
        item = audit["slots"][key]
        lines.append(f"- {item['label']}：{item['display']}（第 {item['turn']} 轮用户陈述）")
    if audit.get("claim_labels"):
        lines.append("- 当前争议：" + "、".join(audit["claim_labels"]))
    if audit.get("missing_labels"):
        lines.append("- 尚缺：" + "、".join(audit["missing_labels"]))
        lines.append("缺少这些事实时不得猜数或编造确定总额；应明确列出需要用户补充的项。")
    return "\n".join(lines)


_CALC_SLOT_MAP = {
    "monthly_wage": "monthly_wage",
    "work_years": "work_years",
    "local_avg_wage": "local_avg_wage",
    "unsigned_months": "unsigned_months",
    "leave_days": "leave_days",
    "hrs_normal": "hrs_normal",
    "hrs_rest": "hrs_rest",
    "hrs_legal": "hrs_legal",
    "injury_grade": "injury_grade",
    "advance_notice": "no_notice",
}


def validate_calc_args(args: dict, audit: dict) -> dict | None:
    """计算前阻断「模型补数」和「与用户原话冲突」的入参。

    返回 None 表示可执行；否则返回可直接作为 tool_result 的错误对象。
    """
    scenario = str(args.get("scenario", "illegal"))
    required = set(required_for([scenario]))
    slots = audit.get("slots", {})
    conflicts: list[dict] = []
    missing: list[dict] = []

    for arg_key, slot_key in _CALC_SLOT_MAP.items():
        known = slot_key in slots
        provided = arg_key in args
        value = args.get(arg_key)
        is_default = value in (None, 0, 0.0, False, "")

        if not provided:
            if slot_key in required:
                missing.append({"slot": slot_key, "label": SLOT_LABELS[slot_key],
                                "reason": "计算工具未传该必需参数"})
            continue

        if not known:
            if slot_key in required or not is_default:
                missing.append({"slot": slot_key, "label": SLOT_LABELS[slot_key],
                                "provided": value, "reason": "用户原话中没有可核对的值"})
            continue

        expected = slots[slot_key]["value"]
        if slot_key == "no_notice":
            mismatch = bool(value) != bool(expected)
        else:
            try:
                mismatch = abs(float(value) - float(expected)) > 1e-6
            except (TypeError, ValueError):
                mismatch = True
        if mismatch:
            conflicts.append({
                "slot": slot_key, "label": SLOT_LABELS[slot_key],
                "provided": value, "expected": expected,
                "expected_display": slots[slot_key]["display"],
            })

    if scenario == "overtime" and not any(k in slots for k in ("hrs_normal", "hrs_rest", "hrs_legal")):
        missing.append({"slot": "overtime_hours", "label": "加班小时数（三类至少一项）",
                        "reason": "用户原话中没有可核对的值"})

    if not conflicts and not missing:
        return None
    return {
        "error": "事实槽位校验未通过：请按用户已确认事实修正，或向用户追问缺失项",
        "fact_check": "blocked",
        "fact_conflicts": conflicts,
        "missing_facts": missing,
        "retryable": bool(conflicts) or any("工具未传" in m["reason"] for m in missing),
    }
