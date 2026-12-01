"""演示案件种子：3~5 个可复现的典型案例，用于比赛演示与回归。

原则
----
- 全部为虚构事实，不含任何真实姓名、单位或个人信息；
- 只走确定性分析（use_llm=False），金额与法条由计算器/闭集产生；
- 可重复执行：已存在同名「【演示】」案件就跳过，`--reset` 先删除再重建。

用法
----
    E:\\Anaconda\\envs\\laborai\\python.exe tools\\seed_demo_cases.py
    E:\\Anaconda\\envs\\laborai\\python.exe tools\\seed_demo_cases.py --reset

需要临时库时先设置 CASE_DB_PATH。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import case_store  # noqa: E402
from src.case_analysis import analyze_case  # noqa: E402
from src.documents import attach, build_document  # noqa: E402

PREFIX = "【演示】"

DEMO_CASES: list[dict] = [
    {
        "title": f"{PREFIX}无理由辞退——违法解除赔偿金（2N）",
        "region": "武汉",
        "text": "我在公司干了5年，月薪8000，2026年10月15日被无理由辞退，也没有提前通知。",
        "facts": {
            "employment_start": "2021-10-15",
            "termination_date": "2026-10-15",
            "monthly_wage": 8000,
            "work_years": 5,
            "written_contract": True,
            "termination_reason": "无理由辞退",
            "written_notice": False,
            "special_protection": False,
            "continue_performance": False,
        },
        "document": "arbitration_application",
    },
    {
        "title": f"{PREFIX}入职九个月未签书面合同——二倍工资差额",
        "region": "武汉",
        "text": "公司一直没跟我签书面劳动合同，我从2025年9月1日干到2026年6月30日，"
                "月薪10000，最后合同到期不续签。",
        "facts": {
            "employment_start": "2025-09-01",
            "termination_date": "2026-06-30",
            "monthly_wage": 10000,
            "work_years": 0.83,
            "written_contract": False,
            "unsigned_months": 9,
            "employee_fault": False,
            "termination_reason": "合同到期不续签",
            "termination_type": "劳动合同到期终止，单位不续签",
            "contract_term": "1年",
        },
    },
    {
        "title": f"{PREFIX}长期加班未付加班费——三类加班折算",
        "region": "武汉",
        "text": "公司经常安排加班，工作日延时加班120小时、休息日加班80小时、"
                "法定节假日加班8小时，从来没给过加班费，月薪10000，2026年10月15日离职。",
        "facts": {
            "employment_start": "2021-10-15",
            "termination_date": "2026-10-15",
            "monthly_wage": 10000,
            "work_years": 5,
            "written_contract": True,
            "work_hours_system": "标准工时",
            "overtime_normal_hours": 120,
            "overtime_rest_hours": 80,
            "overtime_legal_hours": 8,
            "overtime_paid": False,
        },
    },
    {
        "title": f"{PREFIX}两年合同约定六个月试用期——违法试用期赔偿",
        "region": "武汉",
        "text": "公司跟我签了2年合同，却约定6个月试用期，试用期月薪6000，转正后8000，"
                "6个月试用期都履行完了，2026年7月1日离职。",
        "facts": {
            "employment_start": "2026-01-01",
            "termination_date": "2026-07-01",
            "monthly_wage": 8000,
            "work_years": 0.5,
            "written_contract": True,
            "contract_term": "2年",
            "probation_months": 6,
            "probation_wage": 6000,
            "regular_wage": 8000,
            "local_min_wage": 2000,
            "probation_performed": True,
            "probation_served_months": 6,
        },
    },
    {
        "title": f"{PREFIX}欠薪且未缴社保——被迫解除与经济补偿",
        "region": "武汉",
        "text": "公司拖欠我2个月工资共24000元，也没缴社保，我被迫解除劳动合同，"
                "2026年10月31日离职，月薪12000，干了5年6个月。",
        "facts": {
            "employment_start": "2021-04-30",
            "termination_date": "2026-10-31",
            "monthly_wage": 12000,
            "work_years": 5.5,
            "written_contract": True,
            "forced_resignation": True,
            "statutory_ground": "拖欠工资、未依法缴纳社会保险费",
            "wage_arrears": True,
            "unpaid_amount": 24000,
            "unpaid_months": 2,
            "unpaid_period": "2026年9月-10月",
            "paid_amount": 0,
        },
    },
    {
        "title": f"{PREFIX}严重违纪被开除——合法解除，0 补偿",
        "region": "武汉",
        "text": "公司以我严重违反规章制度为由把我开除，我在公司干了5年，月薪8000，"
                "2026年10月15日解除劳动合同。",
        "facts": {
            "employment_start": "2021-10-15",
            "termination_date": "2026-10-15",
            "monthly_wage": 8000,
            "work_years": 5,
            "written_contract": True,
            "termination_reason": "严重违纪",
        },
    },
    {
        "title": f"{PREFIX}不能胜任且未提前通知——经济补偿 N+1",
        "region": "武汉",
        "text": "公司以我不能胜任工作为由辞退我，没有提前30天通知，"
                "我在公司干了5年，月薪8000，2026年10月15日解除劳动合同。",
        "facts": {
            "employment_start": "2021-10-15",
            "termination_date": "2026-10-15",
            "monthly_wage": 8000,
            "work_years": 5,
            "written_contract": True,
            "termination_reason": "不能胜任工作，经培训仍不能胜任",
            "advance_notice": True,
        },
    },
]


def _demo_rows() -> list[dict]:
    return [
        row for row in case_store.list_cases(limit=200)
        if (row.get("title") or "").startswith(PREFIX)
    ]


def seed(reset: bool = False) -> list[dict]:
    """按标题去重写入演示案件，返回本次结果摘要。"""
    existing = {row["title"]: row["case_id"] for row in _demo_rows()}
    if reset:
        for case_id in existing.values():
            case_store.delete(case_id)
        existing = {}

    results: list[dict] = []
    for spec in DEMO_CASES:
        if spec["title"] in existing:
            results.append({
                "title": spec["title"],
                "case_id": existing[spec["title"]],
                "skipped": True,
            })
            continue

        analysis = analyze_case(
            spec["text"],
            facts=spec["facts"],
            region=spec.get("region", ""),
            use_llm=False,
        )
        case = analysis.case
        case.title = spec["title"]
        saved = case_store.save(case, action="seed_demo")

        if spec.get("document"):
            document = build_document(case, spec["document"])
            attach(case, document)
            saved = case_store.save(case, action="seed_demo:document")

        results.append({
            "title": spec["title"],
            "case_id": case.case_id,
            "version": saved["version"],
            "issues": [i.label for i in case.issues],
            "amounts": [
                {"label": a.label, "result": a.result}
                for a in case.amounts if a.result is not None
            ],
            "documents": len(case.documents),
        })
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="写入劳动法 AI 演示案件")
    parser.add_argument("--reset", action="store_true", help="先删除已有演示案件再重建")
    args = parser.parse_args(argv)

    rows = seed(reset=args.reset)
    created = sum(1 for r in rows if not r.get("skipped"))
    skipped = len(rows) - created
    print(f"演示案件：新建 {created} 个，跳过 {skipped} 个，共 {len(rows)} 个")
    for r in rows:
        if r.get("skipped"):
            print(f"  - [跳过] {r['title']}  {r['case_id']}")
            continue
        amounts = "、".join(f"{a['label']}{a['result']:,.0f}元" for a in r["amounts"])
        print(f"  - {r['title']}  {r['case_id']}  v{r['version']}")
        print(f"    焦点：{'、'.join(r['issues']) or '—'}")
        print(f"    金额：{amounts or '—'}")
        if r["documents"]:
            print(f"    已附文书：{r['documents']} 份")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
