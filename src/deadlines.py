"""期限计算：把法条里的「期间」变成可复算的日期。

只做「起算点明确、时长明确」的规则；需要事实判断的（例如劳动能力鉴定
「伤情相对稳定」）只给条件提示，不硬算，避免把不确定的日期伪装成确定答案。

计算口径
--------
- 期间开始的当日不计入，自下一日开始计算（《民法典》期间计算通例）；
- 最后一日是休息日/法定节假日的，顺延到休假日结束后的第一个工作日；
- 中断/中止不自动推断，必须由调用方传入 `suspended_days` 或显式重置起算点。
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from src.case_model import ArticleRef, DeadlineStatus

ARB = "中华人民共和国劳动争议调解仲裁法"
INJURY = "工伤保险条例"
LCL = "中华人民共和国劳动合同法"
JI1 = "最高人民法院关于审理劳动争议案件适用法律问题的解释（一）"
MEDICAL = "企业职工患病或非因工负伤医疗期规定"


@dataclass(frozen=True)
class DeadlineRule:
    key: str
    label: str
    base_event: str
    duration: int | None
    unit: str = "day"             # day / month / year
    articles: tuple[ArticleRef, ...] = ()
    interruptible: bool = False
    suspension: bool = False
    urgent_days: int = 30
    note: str = ""


@dataclass
class DeadlineResult:
    rule_key: str
    label: str
    base_event: str
    base_date: date
    due_date: date
    days_left: int
    status: DeadlineStatus
    articles: tuple[ArticleRef, ...] = ()
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "rule_key": self.rule_key,
            "label": self.label,
            "base_event": self.base_event,
            "base_date": self.base_date.isoformat(),
            "due_date": self.due_date.isoformat(),
            "days_left": self.days_left,
            "status": self.status.value,
            "articles": [a.to_dict() for a in self.articles],
            "note": self.note,
        }


RULES: dict[str, DeadlineRule] = {
    "arbitration_1y": DeadlineRule(
        key="arbitration_1y",
        label="劳动仲裁时效",
        base_event="知道或者应当知道权利被侵害之日",
        duration=1,
        unit="year",
        articles=(ArticleRef(ARB, "第二十七条", role="procedure"),),
        interruptible=True,
        suspension=True,
        urgent_days=30,
        note="向对方主张权利、向有关部门请求救济或对方同意履行会中断时效；"
             "不可抗力等正当理由会中止。劳动关系存续期间拖欠劳动报酬不受一年限制，"
             "劳动关系终止的，应自终止之日起一年内提出。",
    ),
    "arbitration_wage_termination_1y": DeadlineRule(
        key="arbitration_wage_termination_1y",
        label="拖欠劳动报酬的仲裁时效（劳动关系终止后）",
        base_event="劳动关系终止之日",
        duration=1,
        unit="year",
        articles=(ArticleRef(ARB, "第二十七条", role="procedure"),),
        interruptible=True,
        suspension=True,
        urgent_days=30,
        note="仅适用于劳动关系存续期间因拖欠劳动报酬发生的争议；"
             "存续期间不受一年限制，终止后一年内提出。",
    ),
    "injury_recognition_employer_30d": DeadlineRule(
        key="injury_recognition_employer_30d",
        label="用人单位工伤认定申请期限",
        base_event="事故伤害发生之日或者被诊断、鉴定为职业病之日",
        duration=30,
        unit="day",
        articles=(ArticleRef(INJURY, "第十七条", role="procedure"),),
        urgent_days=7,
        note="遇有特殊情况，经报社会保险行政部门同意可以适当延长；"
             "用人单位未在期限内申请的，在此期间发生的工伤待遇等费用由用人单位负担。",
    ),
    "injury_recognition_employee_1y": DeadlineRule(
        key="injury_recognition_employee_1y",
        label="职工/近亲属/工会工伤认定申请期限",
        base_event="事故伤害发生之日或者被诊断、鉴定为职业病之日",
        duration=1,
        unit="year",
        articles=(ArticleRef(INJURY, "第十七条", role="procedure"),),
        urgent_days=30,
        note="用人单位未申请的，工伤职工或者其近亲属、工会组织可在一年内直接申请。",
    ),
    "sick_leave_12m": DeadlineRule(
        key="sick_leave_12m",
        label="停工留薪期",
        base_event="停工留薪期开始之日",
        duration=12,
        unit="month",
        articles=(ArticleRef(INJURY, "第三十三条", role="basis"),),
        urgent_days=30,
        note="一般不超过12个月；伤情严重或情况特殊，经市级劳动能力鉴定委员会确认可以适当延长，"
             "但延长不得超过12个月。",
    ),
    "suit_after_award_15d": DeadlineRule(
        key="suit_after_award_15d",
        label="不服仲裁裁决的起诉期限",
        base_event="收到仲裁裁决书之日",
        duration=15,
        unit="day",
        articles=(ArticleRef(ARB, "第五十条", role="procedure"),),
        urgent_days=7,
        note="适用于《劳动争议调解仲裁法》第四十七条规定以外的其他劳动争议案件；"
             "期满不起诉的，裁决书发生法律效力。",
    ),
    "non_compete_term_2y": DeadlineRule(
        key="non_compete_term_2y",
        label="竞业限制期限上限",
        base_event="劳动合同解除或者终止之日",
        duration=2,
        unit="year",
        articles=(ArticleRef(LCL, "第二十四条", role="basis"),),
        urgent_days=30,
        note="竞业限制期限不得超过二年；超过部分通常无效。",
    ),
    "non_compete_nonpayment_3m": DeadlineRule(
        key="non_compete_nonpayment_3m",
        label="竞业限制补偿未支付满三个月",
        base_event="应当支付竞业限制经济补偿之日",
        duration=3,
        unit="month",
        articles=(ArticleRef(JI1, "第三十八条", role="remedy"),),
        urgent_days=15,
        note="因用人单位原因三个月未支付经济补偿，劳动者请求解除竞业限制约定的，人民法院应予支持。",
    ),
    "termination_transfer_15d": DeadlineRule(
        key="termination_transfer_15d",
        label="解除/终止后办理档案和社保转移期限",
        base_event="解除或者终止劳动合同之日",
        duration=15,
        unit="day",
        articles=(ArticleRef(LCL, "第五十条", role="procedure"),),
        urgent_days=7,
        note="用人单位应在解除或终止时出具证明，并在十五日内办理档案和社会保险关系转移手续。",
    ),
}


def add_months(d: date, months: int) -> date:
    """按月加，遇到月末自动落到目标月最后一天（1/31 + 1 月 -> 2/28 或 2/29）。"""
    total = d.month - 1 + months
    year = d.year + total // 12
    month = total % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 2 月 29 日
        return d.replace(year=d.year + years, day=28)


def is_workday(d: date, holidays: set[date] | None = None) -> bool:
    return d.weekday() < 5 and d not in (holidays or set())


def adjust_to_workday(d: date, holidays: set[date] | None = None) -> date:
    """最后一日是休息日/节假日的，顺延到休假日结束后的第一个工作日。"""
    while not is_workday(d, holidays):
        d += timedelta(days=1)
    return d


def compute(
    rule_key: str,
    base_date: date,
    *,
    as_of: date | None = None,
    suspended_days: int = 0,
    holidays: set[date] | None = None,
) -> DeadlineResult:
    """按规则计算截止日。suspended_days 只用于「中止后继续计算」的场景。"""
    rule = RULES.get(rule_key)
    if rule is None:
        raise KeyError(f"未知期限规则：{rule_key}")
    if rule.duration is None:
        raise ValueError(f"规则 {rule_key} 没有固定时长，不能直接计算")

    start = base_date + timedelta(days=1)  # 期间开始当日不计入
    if rule.unit == "day":
        due = start + timedelta(days=rule.duration - 1)
    elif rule.unit == "month":
        due = add_months(start, rule.duration) - timedelta(days=1)
    elif rule.unit == "year":
        due = add_years(start, rule.duration) - timedelta(days=1)
    else:
        raise ValueError(f"规则 {rule_key} 的时间单位不合法：{rule.unit}")

    if suspended_days:
        due += timedelta(days=suspended_days)
    due = adjust_to_workday(due, holidays)

    today = as_of or date.today()
    days_left = (due - today).days
    if days_left < 0:
        status = DeadlineStatus.EXPIRED
    elif days_left <= rule.urgent_days:
        status = DeadlineStatus.URGENT
    else:
        status = DeadlineStatus.PENDING

    return DeadlineResult(
        rule_key=rule.key,
        label=rule.label,
        base_event=rule.base_event,
        base_date=base_date,
        due_date=due,
        days_left=days_left,
        status=status,
        articles=rule.articles,
        note=rule.note,
    )


def compute_many(
    base_dates: dict[str, date],
    *,
    as_of: date | None = None,
    holidays: set[date] | None = None,
) -> list[DeadlineResult]:
    """按 {rule_key: base_date} 批量计算，按截止日排序。"""
    results = [
        compute(key, base, as_of=as_of, holidays=holidays)
        for key, base in base_dates.items()
        if key in RULES and base
    ]
    return sorted(results, key=lambda r: r.due_date)


def medical_period_months(work_years: float, company_years: float) -> int:
    """医疗期长度（《企业职工患病或非因工负伤医疗期规定》第三条口径）。

    work_years    实际工作年限
    company_years 在本单位工作年限
    """
    if work_years < 10:
        return 3 if company_years < 5 else 6
    if company_years < 5:
        return 6
    if company_years < 10:
        return 9
    if company_years < 15:
        return 12
    if company_years < 20:
        return 18
    return 24


if __name__ == "__main__":
    samples = [
        ("arbitration_1y", date(2025, 1, 1)),
        ("injury_recognition_employer_30d", date(2025, 1, 1)),
        ("suit_after_award_15d", date(2025, 1, 1)),
        ("non_compete_term_2y", date(2025, 1, 1)),
        ("termination_transfer_15d", date(2025, 1, 1)),
    ]
    for key, base in samples:
        print(compute(key, base, as_of=date(2025, 1, 10)).to_dict())
    print("medical period:", medical_period_months(12, 6), "个月")
