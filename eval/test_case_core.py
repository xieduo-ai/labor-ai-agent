"""功能内核扩展测试：时间线、医疗期、24 焦点覆盖、新文书（不调模型）。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_case_core.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.case_analysis import (  # noqa: E402
    BOOL_FACTS,
    DATE_FACTS,
    DAY_FACTS,
    HOUR_FACTS,
    MONEY_FACTS,
    MONTH_FACTS,
    YEAR_FACTS,
    analyze_case,
)
from src.documents import build_demand_letter, build_document  # noqa: E402
from src.issue_taxonomy import ISSUES  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


def _dummy(key: str):
    """按事实类型给一个合法值，用于覆盖 24 个焦点的实例化。"""
    if key in DATE_FACTS:
        return "2024-01-01"
    if key in MONEY_FACTS:
        return 8000
    if key in YEAR_FACTS:
        return 5
    if key in MONTH_FACTS:
        return 6
    if key in DAY_FACTS:
        return 5
    if key in HOUR_FACTS:
        return 10
    if key == "injury_grade":
        return 7
    if key in BOOL_FACTS:
        return True
    return "示例"


ILLEGAL_TEXT = "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退。"
ILLEGAL_FACTS = {
    "employment_start": "2020-01-01",
    "termination_date": "2025-01-01",
    "monthly_wage": 8000,
    "work_years": 5,
    "termination_reason": "无理由辞退",
}


def main() -> int:
    as_of = date(2025, 1, 10)

    print("\n[1] 事件时间线")
    r = analyze_case(
        "",
        facts={
            "employment_start": "2020-01-01",
            "work_injury_date": "2024-03-01",
            "termination_date": "2025-01-01",
        },
        use_llm=False,
    )
    labels = [e.label for e in r.case.events]
    check(labels == ["入职", "工伤事故发生", "解除/终止劳动合同"], "按日期生成并排序",
          str(labels))
    check(r.case.events[0].date == date(2020, 1, 1), "事件保留原始日期")
    check(all(e.provenance is not None for e in r.case.events), "事件带事实出处")

    print("\n[2] 医疗期派生")
    r = analyze_case(
        "我生病住院，医疗期怎么算",
        facts={"total_work_years": 12, "company_years": 6, "monthly_wage": 8000,
               "sick_leave_start": "2025-01-01"},
        use_llm=False,
    )
    mp = r.case.facts.get("medical_period")
    check(mp is not None and mp.value == 9, "累计 12 年 / 本单位 6 年 → 医疗期 9 个月",
          str(mp.value if mp else None))
    r2 = analyze_case("", facts={"total_work_years": 12, "company_years": 6, "monthly_wage": 8000},
                      use_llm=False)
    check("medical_period" not in r2.case.facts, "无关案件不派生医疗期")

    print("\n[3] 24 焦点全量覆盖")
    bad: list[tuple[str, str]] = []
    for key, spec in ISSUES.items():
        facts = {k: _dummy(k) for k in spec.required_facts}
        res = analyze_case("", facts=facts, use_llm=False, issue_keys=[key])
        found = res.case.get_issue(key)
        if found is None or found.status.value == "candidate":
            bad.append((key, found.status.value if found else "missing"))
        if found is not None and (not found.elements or not found.articles):
            bad.append((key, "empty-elements-or-articles"))
    check(not bad, f"{len(ISSUES)} 个焦点均可实例化且要件/法条齐全", str(bad))
    check(all(a.result is not None and a.result >= 0 for a in res.case.amounts),
          "已算出的金额都是非负数")

    print("\n[4] 被迫解除通知书与催告函")
    r = analyze_case(ILLEGAL_TEXT, facts=ILLEGAL_FACTS, use_llm=False, as_of=as_of)
    notice = build_document(r.case, "forced_resignation_notice")
    check(notice.doc_type.value == "forced_resignation_notice", "分发到被迫解除通知书")
    check("# 被迫解除劳动合同通知书" in notice.content, "包含标题")
    check("第三十八条" in notice.content and "第四十六条" in notice.content, "引用第 38/46 条")
    check("2020年1月1日" in notice.content, "写明入职日期")
    check("（用人单位名称待补充）" in notice.content, "缺单位名称时明确占位")

    demand = build_demand_letter(r.case, as_of=as_of)
    check(demand.doc_type.value == "demand_letter", "催告函类型正确")
    check("80,000" in demand.content and "合计" in demand.content, "金额取自计算结果并合计")
    check("三日内" in demand.content, "写明催告期限")
    known = {(a.law, a.article) for spec in ISSUES.values() for a in spec.articles}
    check(demand.citations and all((c.law, c.article) in known for c in demand.citations),
          "催告函引用来自闭集")

    empty = analyze_case("", facts={}, use_llm=False)
    demand_empty = build_demand_letter(empty.case, as_of=as_of)
    check("暂无可量化款项" in demand_empty.content, "无金额时说明待补充，不写 0")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
