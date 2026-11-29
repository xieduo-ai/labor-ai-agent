"""case_analysis 的确定性回归测试。

不调模型，只测「事实 → 焦点 → 要件/期限/金额」的规则链：
  - 违法解除：2N、仲裁时效
  - 试用期：超期赔偿、合同期限折算
  - 竞业限制：补偿、2 年期限、3 个月未付
  - 工伤：伤残补助、30 日/1 年认定期限、缺失要件
  - 事实不全：输出缺口与追问，不硬算

跑法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_case_analysis.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.case_analysis import analyze_case  # noqa: E402
from src.case_model import Case  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


def issue(result, key: str):
    return next((i for i in result.case.issues if i.key == key), None)


def amount(result, scenario: str):
    return next((a for a in result.case.amounts if a.scenario == scenario), None)


def main() -> int:
    as_of = date(2025, 1, 10)

    print("\n[1] 违法解除")
    text = "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退，没有提前通知。"
    facts = {
        "employment_start": "2020-01-01",
        "termination_date": "2025-01-01",
        "monthly_wage": 8000,
        "work_years": 5,
        "written_contract": True,
        "termination_reason": "无理由辞退",
        "written_notice": False,
        "special_protection": False,
        "continue_performance": False,
    }
    r = analyze_case(text, facts=facts, use_llm=False, as_of=as_of)
    i = issue(r, "illegal_termination")
    a = amount(r, "illegal")
    check(i is not None and i.status.value == "supported", "焦点识别为违法解除且要件齐备",
          str(i.status.value if i else None))
    check(a is not None and a.result == 80000, "2N = 8000 × 5 × 2", str(a.result if a else None))
    check(any(d.rule_key == "arbitration_1y" and d.due_date == date(2026, 1, 1)
              for d in r.case.deadlines), "仲裁时效截止 2026-01-01")

    print("\n[2] 试用期超期")
    r = analyze_case(
        "公司跟我签了两年合同，约定试用期六个月，试用期工资7000，转正9000。",
        facts={
            "contract_term": "2年", "probation_months": 6, "probation_wage": 7000,
            "regular_wage": 9000, "local_min_wage": 2000, "probation_performed": True,
            "monthly_wage": 9000, "termination_date": "2025-01-01",
        },
        use_llm=False, as_of=as_of,
    )
    i, a = issue(r, "probation"), amount(r, "probation_compensation")
    check(i is not None and i.status.value == "supported", "试用期焦点要件齐备")
    check(a is not None and a.result == 36000, "超期 4 个月 × 9000", str(a.result if a else None))
    check(r.case.facts.get("contract_months") is not None
          and r.case.facts["contract_months"].value == 24, "合同期限 2 年折算为 24 个月")

    print("\n[3] 竞业限制")
    r = analyze_case(
        "离职时公司让我签了竞业限制，六个月没给补偿，我现在去了同行。",
        facts={
            "non_compete_agreement": True, "non_compete_compensation": "未支付",
            "non_compete_breach": True, "monthly_wage": 8000, "non_compete_months": 6,
            "local_min_wage": 2000, "position": "技术总监", "termination_date": "2025-01-01",
        },
        use_llm=False, as_of=as_of,
    )
    i, a = issue(r, "non_compete"), amount(r, "non_compete_compensation")
    check(i is not None and i.status.value == "supported", "竞业焦点要件齐备")
    check(a is not None and a.result == 14400, "8000 × 30% × 6", str(a.result if a else None))
    check(any(d.rule_key == "non_compete_term_2y" for d in r.case.deadlines),
          "生成竞业限制 2 年期限")
    check(any(d.rule_key == "non_compete_nonpayment_3m" for d in r.case.deadlines),
          "生成 3 个月未付补偿期限")

    print("\n[4] 工伤")
    r = analyze_case(
        "我在工地受伤，工伤认定还没下来，月薪8000，伤残七级，单位没交工伤保险。",
        facts={
            "work_injury_date": "2025-01-01", "injury_grade": 7, "monthly_wage": 8000,
            "insurance_status": "未参保", "employment_start": "2024-01-01",
            "written_contract": True,
        },
        use_llm=False, as_of=as_of,
    )
    i, a = issue(r, "work_injury"), amount(r, "work_injury")
    check(i is not None and i.status.value == "partial", "工伤焦点为部分满足（缺认定/地区）")
    check("injury_recognition" in (i.missing_facts if i else []), "缺失工伤认定事实")
    check(a is not None and a.result == 104000, "七级一次性伤残补助金 13 个月 × 8000",
          str(a.result if a else None))
    check(any(d.rule_key == "injury_recognition_employer_30d" for d in r.case.deadlines),
          "生成用人单位 30 日工伤认定期限")

    print("\n[5] 事实不全")
    r = analyze_case("公司把我辞退了，月薪8000。", facts={"monthly_wage": 8000},
                     use_llm=False, as_of=as_of)
    i = issue(r, "illegal_termination")
    check(i is not None and i.status.value in ("partial", "candidate"), "焦点为部分满足/候选")
    check(bool(i and i.missing_facts), "输出缺失事实清单")
    check(not r.case.amounts, "事实不全时不硬算金额")
    check(bool(r.next_questions), "生成下一步追问")

    print("\n[6] 正则事实与序列化")
    r = analyze_case("我2020年1月1日入职，月薪8000，2025年1月1日被辞退。",
                     use_llm=False, as_of=as_of)
    check(r.case.facts.get("employment_start") is not None, "正则抽取入职日期")
    check(r.case.facts.get("termination_date") is not None, "正则抽取解除日期")
    check(r.case.facts.get("work_years") is not None, "由日期派生工作年限")
    restored = Case.from_dict(r.case.to_dict())
    check(len(restored.issues) == len(r.case.issues), "案件 JSON 往返保留焦点")
    check(len(restored.amounts) == len(r.case.amounts), "案件 JSON 往返保留金额")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
