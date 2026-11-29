"""案件策略层：把焦点、金额、证据、期限汇总成可执行的主张方案。

三条原则：
  1. 不产生新金额：所有数字都来自 case.amounts（计算器结果），这里只做分组与合计；
  2. 互斥救济不相加：同组只选金额最高的一项进主方案，其余列为备选；
  3. 风险可解释：每个扣分因素都带名称、明细和分值，便于在界面展示。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from src.case_model import Case, DeadlineStatus, EvidenceStatus, IssueStatus, RiskLevel

# 只有要件基本满足的焦点才进入主张范围；candidate 只提示待核对
_CLAIM_STATUSES = {IssueStatus.SUPPORTED, IssueStatus.PARTIAL}

# 风险等级阈值（满分 100）
_HIGH_RISK = 60
_MEDIUM_RISK = 30


@dataclass
class ClaimItem:
    label: str
    amount_id: str
    amount: float
    issue_keys: list[str] = field(default_factory=list)
    basis: str = ""
    status: str = ""
    group: str = ""

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "amount_id": self.amount_id,
            "amount": round(self.amount, 2),
            "issue_keys": self.issue_keys,
            "basis": self.basis,
            "status": self.status,
            "group": self.group,
        }


@dataclass
class ClaimPlan:
    primary: list[ClaimItem]
    alternates: list[ClaimItem]
    total_primary: float
    total_alternates: float
    notes: list[str]

    def to_dict(self) -> dict:
        return {
            "primary": [i.to_dict() for i in self.primary],
            "alternates": [i.to_dict() for i in self.alternates],
            "total_primary": round(self.total_primary, 2),
            "total_alternates": round(self.total_alternates, 2),
            "notes": self.notes,
        }


def _money(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def _brief(labels: list[str], limit: int = 5) -> str:
    """长清单只展示前几项，避免提示语过长。"""
    shown = "、".join(labels[:limit])
    return shown if len(labels) <= limit else f"{shown} 等 {len(labels)} 项"


def build_claim_plan(case: Case) -> ClaimPlan:
    """按互斥组择一、组外并列，生成主方案与备选方案。"""
    amounts = {a.amount_id: a for a in case.amounts}
    ungrouped: list[ClaimItem] = []
    groups: dict[str, list[ClaimItem]] = {}
    seen: set[str] = set()

    for issue in case.issues:
        if issue.status not in _CLAIM_STATUSES:
            continue
        for amount_id in issue.amount_ids:
            amount = amounts.get(amount_id)
            if amount is None or amount.result is None or amount_id in seen:
                continue
            seen.add(amount_id)
            item = ClaimItem(
                label=amount.label,
                amount_id=amount_id,
                amount=float(amount.result),
                issue_keys=[issue.key],
                basis=amount.formula or "",
                status=issue.status.value,
                group=issue.alternative_group or "",
            )
            if item.group:
                groups.setdefault(item.group, []).append(item)
            else:
                ungrouped.append(item)

    primary = list(ungrouped)
    alternates: list[ClaimItem] = []
    notes: list[str] = []

    for group, items in sorted(groups.items()):
        items.sort(key=lambda i: i.amount, reverse=True)
        chosen = items[0]
        primary.append(chosen)
        alternates.extend(items[1:])
        if len(items) > 1:
            notes.append(
                "以下主张属于同一组救济（{}），只能择一，金额不相加："
                "主方案选「{}」{} 元；备选「{}」{} 元。".format(
                    group,
                    chosen.label, _money(chosen.amount),
                    "、".join(i.label for i in items[1:]),
                    _money(sum(i.amount for i in items[1:])),
                )
            )

    primary.sort(key=lambda i: i.amount, reverse=True)
    alternates.sort(key=lambda i: i.amount, reverse=True)
    if not primary and not alternates:
        notes.append("暂无可主张金额：焦点尚未达到 supported/partial，或缺少事实无法计算。")

    return ClaimPlan(
        primary=primary,
        alternates=alternates,
        total_primary=sum(i.amount for i in primary),
        total_alternates=sum(i.amount for i in alternates),
        notes=notes,
    )


def settlement_range(case: Case, plan: ClaimPlan | None = None) -> dict:
    """可主张区间：下限只看要件完整的焦点，上限为主方案合计。

    这不是胜诉率或和解价预测，只回答「材料能撑住多少」。
    """
    plan = plan or build_claim_plan(case)
    low = sum(i.amount for i in plan.primary if i.status == IssueStatus.SUPPORTED.value)
    high = plan.total_primary
    if high <= 0:
        basis = "暂无可量化金额，先补齐月工资、工作年限等事实。"
    elif low == high:
        basis = "全部主张焦点要件完整，可直接按主方案全额主张。"
    else:
        partial = sum(i.amount for i in plan.primary if i.status != IssueStatus.SUPPORTED.value)
        basis = (
            f"下限 {_money(low)} 元为要件完整部分；上限 {_money(high)} 元含 "
            f"{_money(partial)} 元待补事实/证据的焦点。"
        )
    return {"low": round(low, 2), "high": round(high, 2), "basis": basis}


def assess_risk(case: Case) -> dict:
    """0-100 分的可解释风险评分：分值越高越需要先补材料。"""
    factors: list[dict] = []
    actions: list[str] = []
    score = 0

    weak = [i for i in case.issues if i.status in (IssueStatus.PARTIAL, IssueStatus.CANDIDATE)]
    if weak:
        impact = min(30, 10 * len(weak))
        score += impact
        factors.append({
            "factor": "要件尚未闭环",
            "detail": "、".join(f"{i.label}（{i.status.value}）" for i in weak),
            "impact": impact,
        })
        gaps: list[str] = []
        for issue in weak:
            for key in issue.missing_facts:
                if key not in gaps:
                    gaps.append(key)
        if gaps:
            actions.append("补充事实：" + "、".join(gaps) + "。")
        else:
            actions.append("核对未满足要件的事实与证据：" + "、".join(i.label for i in weak) + "。")

    evidence_gaps: dict[str, str] = {}
    for issue in case.issues:
        required_elements = {e.key for e in issue.elements if e.required}
        for ev in issue.evidence:
            # 可选要件（如三期、继续履行）的证据缺失不计入风险，避免虚高
            if ev.status == EvidenceStatus.MISSING and required_elements & set(ev.proves):
                evidence_gaps.setdefault(ev.key, ev.label)
    if evidence_gaps:
        impact = min(20, 5 * len(evidence_gaps))
        score += impact
        labels = list(evidence_gaps.values())
        factors.append({
            "factor": "证据缺口",
            "detail": _brief(labels),
            "impact": impact,
        })
        actions.append("补齐证据：" + _brief(labels) + "。")

    live = [d for d in case.deadlines if d.days_left is not None]
    if live:
        nearest = min(live, key=lambda d: d.days_left or 0)
        days = nearest.days_left or 0
        impact = 0
        if days < 0 or nearest.status == DeadlineStatus.EXPIRED:
            # 时效过期属于致命风险，直接抬高评分
            impact = 40
            detail = f"{nearest.label} 已过期 {-days} 天"
        elif days <= 15:
            impact = 25
            detail = f"{nearest.label} 仅剩 {days} 天"
        elif days <= 30:
            impact = 15
            detail = f"{nearest.label} 剩 {days} 天"
        elif days <= 60:
            impact = 5
            detail = f"{nearest.label} 剩 {days} 天"
        if impact:
            score += impact
            factors.append({"factor": "时效紧迫", "detail": detail, "impact": impact})
            due = nearest.due_date.isoformat() if nearest.due_date else "待定"
            actions.insert(0, f"优先处理时效：{nearest.label} 截止 {due}（剩余 {days} 天）。")

    unbilled = [i for i in case.issues if i.status in _CLAIM_STATUSES and not i.amount_ids]
    if unbilled:
        impact = min(20, 5 * len(unbilled))
        score += impact
        factors.append({
            "factor": "金额未算出",
            "detail": "、".join(i.label for i in unbilled),
            "impact": impact,
        })
        actions.append("补齐计算参数：" + "、".join(i.label for i in unbilled) + "。")

    risky = [
        i for i in case.issues
        if i.risk_level == RiskLevel.HIGH and i.status in (IssueStatus.SUPPORTED, IssueStatus.PARTIAL)
    ]
    if risky:
        impact = min(15, 5 * len(risky))
        score += impact
        factors.append({
            "factor": "焦点本身风险高",
            "detail": "、".join(i.label for i in risky),
            "impact": impact,
        })

    score = min(100, score)
    if score >= _HIGH_RISK:
        level = RiskLevel.HIGH.value
    elif score >= _MEDIUM_RISK:
        level = RiskLevel.MEDIUM.value
    elif score > 0:
        level = RiskLevel.LOW.value
    else:
        level = RiskLevel.NONE.value

    if not actions:
        actions.append("材料基本齐备：核对被申请人主体信息后生成仲裁申请书。")

    return {
        "level": level,
        "score": score,
        "factors": factors,
        "actions": actions[:5],
        "evidence_gaps": list(evidence_gaps.values()),
    }


def build_strategy(case: Case) -> dict:
    """给 API 用的完整策略包：主张方案 + 风险 + 可主张区间。"""
    plan = build_claim_plan(case)
    risk = assess_risk(case)
    rng = settlement_range(case, plan)

    if plan.total_primary:
        headline = (
            f"主方案合计 {_money(plan.total_primary)} 元，"
            f"风险 {risk['level']}（{risk['score']} 分）"
        )
    else:
        headline = f"暂无可主张金额，风险 {risk['level']}（{risk['score']} 分）"

    return {
        "case_id": case.case_id,
        "title": case.title,
        "headline": headline,
        "claim_plan": plan.to_dict(),
        "risk": risk,
        "settlement": rng,
    }
