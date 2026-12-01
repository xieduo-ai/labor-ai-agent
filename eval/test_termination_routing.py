"""解除情形路由的确定性回归测试（不调模型）。

覆盖：
- classify_termination 闭集分类（关键词 → compensation 场景）
- 文本里抽取解除理由窗口（不凭空生成）
- severance 焦点按理由动态选场景：不能胜任/客观变化/裁员 → N，
  第40条情形未提前通知 → N+1，第39条合法解除 → 0
- 合法解除（严重违纪 / 试用期不符合）时 illegal_termination(2N) 被抑制，
  策略层不会把 2N 当主方案
- 起诉期限 suit_after_award_15d 接入仲裁时效焦点
- 防回归：compensation 的每个场景都有入口（无死代码）

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_termination_routing.py
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.case_analysis import _extract_termination_reason, analyze_case  # noqa: E402
from src.compensation import SCENARIOS  # noqa: E402
from src.documents import build_arbitration_application, build_demand_letter  # noqa: E402
from src.issue_taxonomy import ISSUES  # noqa: E402
from src.strategy import build_strategy  # noqa: E402
from src.termination import (  # noqa: E402
    TERMINATION_SCENARIO_RULES,
    all_scenarios,
    classify_termination,
    is_legal_no_compensation,
)

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


BASE_FACTS = dict(
    employment_start="2020-01-01",
    termination_date="2025-01-01",
    monthly_wage=8000,
    work_years=5,
)


def _severance_amount(case):
    sev = next((i for i in case.issues if i.key == "severance"), None)
    if sev is None:
        return None
    ids = set(sev.amount_ids)
    return next((a for a in case.amounts if a.amount_id in ids), None)


def _issue(case, key):
    return next((i for i in case.issues if i.key == key), None)


def main() -> int:
    print("\n[1] classify_termination 闭集分类")
    cases = [
        ("不能胜任工作", "incompetent"),
        ("经培训或调岗仍不能胜任", "incompetent"),
        ("客观情况发生重大变化", "objective"),
        ("情势变更", "objective"),
        ("经济性裁员", "layoff"),
        ("公司裁员", "layoff"),
        ("试用期不符合录用条件", "probation_fail"),
        ("严重违纪", "serious_violation"),
        ("严重失职营私舞弊", "serious_violation"),
        ("被依法追究刑事责任", "serious_violation"),
        ("协商一致解除", "negotiate"),
        ("无理由辞退", "negotiate"),  # 不命中任何特定情形 → 兜底
    ]
    for reason, expected in cases:
        check(classify_termination(reason) == expected,
              f"「{reason}」→ {expected}", f"实际 {classify_termination(reason)}")
    check(is_legal_no_compensation("严重违纪"), "严重违纪 → 合法无补偿")
    check(is_legal_no_compensation("试用期不符合录用条件"), "试用期不符合 → 合法无补偿")
    check(not is_legal_no_compensation("不能胜任"), "不能胜任 → 不是合法无补偿")
    check(not is_legal_no_compensation("无理由辞退"), "无理由辞退 → 不是合法无补偿")

    print("\n[2] 解除理由窗口抽取")
    check(_extract_termination_reason("因不能胜任被辞退") is not None, "「被辞退」能抽到窗口")
    win, _ = _extract_termination_reason("公司说我严重违纪把我开除了") or (None, None)
    check(win and "严重违纪" in win, "「把我开除」向左扩到严重违纪", str(win))
    win, _ = _extract_termination_reason("单位经济性裁员，干了5年") or (None, None)
    check(win and "裁员" in win, "「经济性裁员」直接命中", str(win))
    check(_extract_termination_reason("公司拖欠三个月工资一直没给") is None,
          "无解除动词时不硬塞理由")

    print("\n[3] severance 动态选场景（显式事实）")
    routing = [
        ("不能胜任工作", False, "不能胜任工作解除经济补偿金（N）", 40000.0),
        ("不能胜任工作，经培训仍不能胜任", True, "不能胜任工作解除经济补偿金（N）", 48000.0),
        ("客观情况发生重大变化", False, "客观情况变化解除经济补偿金（N）", 40000.0),
        ("经济性裁员", False, "经济性裁员经济补偿金（N）", 40000.0),
        ("协商一致解除", False, "协商一致解除经济补偿金（N）", 40000.0),
    ]
    for reason, advance, label, amount in routing:
        facts = dict(BASE_FACTS, termination_reason=reason, advance_notice=advance)
        case = analyze_case("", facts=facts, use_llm=False,
                            issue_keys=["severance"]).case
        amt = _severance_amount(case)
        check(amt is not None and amt.label == label and abs(amt.result - amount) < 0.01,
              f"「{reason}」(advance={advance}) → {label}={amount}",
              f"实际 {amt.label if amt else None}={amt.result if amt else None}")

    print("\n[3b] 第40/41条法定理由不直接认定违法解除")
    for reason in ("不能胜任工作", "客观情况发生重大变化", "经济性裁员"):
        case = analyze_case(
            "", facts=dict(BASE_FACTS, termination_reason=reason),
            use_llm=False, issue_keys=["illegal_termination", "severance"],
        ).case
        ill = _issue(case, "illegal_termination")
        check(ill is not None and ill.status.value == "partial",
              f"「{reason}」违法解除焦点为 partial", ill.status.value if ill else None)
        check(not any(a.scenario == "illegal" for a in case.amounts),
              f"「{reason}」不预先给出 2N 金额",
              str([(a.scenario, a.result) for a in case.amounts]))
    unlawful = analyze_case(
        "", facts=dict(BASE_FACTS, termination_reason="无理由辞退"),
        use_llm=False, issue_keys=["illegal_termination"],
    ).case
    check(any(a.scenario == "illegal" and a.result == 80000 for a in unlawful.amounts),
          "无理由辞退仍给出 2N=80000", str([(a.scenario, a.result) for a in unlawful.amounts]))

    print("\n[4] 第39条合法解除 → 0 补偿，且 2N 被抑制")
    for reason in ("严重违纪", "试用期不符合录用条件"):
        case = analyze_case("", facts=dict(BASE_FACTS, termination_reason=reason),
                            use_llm=False, issue_keys=["illegal_termination", "severance"]).case
        amt = _severance_amount(case)
        ill = _issue(case, "illegal_termination")
        check(amt is not None and amt.result == 0.0,
              f"「{reason}」金额为 0", f"实际 {amt.result if amt else None}")
        check(ill is not None and ill.status.value == "excluded",
              f"「{reason}」违法解除焦点为 excluded",
              f"实际 {ill.status.value if ill else None}")
        check(not any(a.scenario == "illegal" for a in case.amounts),
              f"「{reason}」案件里没有 2N 金额",
              str([(a.scenario, a.result) for a in case.amounts]))

    print("\n[5] 策略层不会把合法解除的 2N 当主方案")
    case = analyze_case("", facts=dict(BASE_FACTS, termination_reason="严重违纪"),
                        use_llm=False, issue_keys=["illegal_termination", "severance"]).case
    strategy = build_strategy(case)
    primary = strategy.get("claim_plan", {}).get("primary", [])
    check(all("2N" not in (p.get("label") or "") for p in primary),
          "主方案不含 2N", str(primary))
    check(strategy.get("claim_plan", {}).get("total_primary", 0) == 0,
          "主方案合计为 0", str(strategy.get("claim_plan", {}).get("total_primary")))

    print("\n[6] 起诉期限接入仲裁时效焦点")
    with_date = analyze_case(
        "", facts={"award_received_date": "2025-06-01"}, use_llm=False,
        as_of=date(2025, 6, 10), issue_keys=["arbitration_limitation"],
    ).case
    suit = next((d for d in with_date.deadlines if d.rule_key == "suit_after_award_15d"), None)
    check(suit is not None and suit.due_date and suit.due_date.isoformat() == "2025-06-16",
          "收到裁决书 +15 天 = 起诉截止日", str(getattr(suit, "due_date", None)))
    check(suit is not None and suit.status.value == "urgent",
          "距截止 ≤7 天标为 urgent", str(suit.status.value if suit else None))
    without = analyze_case("", facts={}, use_llm=False,
                           issue_keys=["arbitration_limitation"]).case
    suit2 = next((d for d in without.deadlines if d.rule_key == "suit_after_award_15d"), None)
    check(suit2 is not None and suit2.status.value == "unknown",
          "缺裁决书日期时期限为 unknown（提示补充）",
          str(suit2.status.value if suit2 else None))

    print("\n[7] 解除类型事实派生，不重复追问")
    derived = analyze_case(
        "", facts=dict(BASE_FACTS, termination_reason="不能胜任工作"),
        use_llm=False, issue_keys=["severance"],
    ).case
    tt = derived.facts.get("termination_type")
    sev = _issue(derived, "severance")
    check(tt is not None and "第40条第2项" in str(tt.value),
          "不能胜任 → termination_type 派生为第40条第2项", str(tt.value if tt else None))
    check(sev is not None and sev.status.value == "supported",
          "派生解除类型后 severance 达到 supported", sev.status.value if sev else None)
    check(bool(tt and tt.provenance.source == "rule"), "派生来源标为 rule",
          tt.provenance.source if tt else None)
    unknown = analyze_case(
        "", facts=dict(BASE_FACTS, termination_reason="无理由辞退"),
        use_llm=False, issue_keys=["severance"],
    ).case
    check("termination_type" not in unknown.facts, "理由不明确时不替用户认定解除类型")

    print("\n[8] 合法解除文书不写「0 元」请求")
    zero_case = analyze_case(
        "", facts=dict(BASE_FACTS, termination_reason="严重违纪"),
        use_llm=False, issue_keys=["illegal_termination", "severance"],
    ).case
    zero_pat = re.compile(r"(?<![\d,])0(?:\.00)?元")
    for label, doc in (
        ("仲裁申请书", build_arbitration_application(zero_case)),
        ("催告函", build_demand_letter(zero_case)),
    ):
        lines = [ln for ln in doc.content.split("\n") if zero_pat.search(ln)]
        check(not lines, f"{label}不含 0 元请求行", str(lines))
    arb = build_arbitration_application(zero_case).content
    check("无经济补偿" in arb and "救济方案说明" in arb,
          "仲裁申请书说明合法解除无补偿")

    print("\n[9] 防回归：所有金额场景都有入口，无死代码")
    referenced = {s.calc_scenario for s in ISSUES.values() if s.calc_scenario}
    reachable = referenced | set(all_scenarios())
    dead = sorted(set(SCENARIOS) - reachable)
    check(not dead, "compensation 每个场景都被焦点或分类器引用", f"死场景: {dead}")
    classified = {s for s, _ in TERMINATION_SCENARIO_RULES}
    check(classified <= set(SCENARIOS), "分类器产出的场景都在 compensation 闭集内",
          f"越界: {sorted(classified - set(SCENARIOS))}")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
