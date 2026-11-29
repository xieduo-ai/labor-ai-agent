"""案件策略层回归测试：主张组合、互斥择一、风险评分、可主张区间（不调模型）。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_strategy.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 必须在导入 api.cases 之前指定临时库，避免测试污染 data/cases/
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CASE_DB_PATH"] = str(Path(_TMP.name) / "cases.sqlite3")

from api.cases import AnalyzeRequest, analyze, get_strategy, list_versions  # noqa: E402
from src.case_analysis import analyze_case  # noqa: E402
from src.strategy import (  # noqa: E402
    assess_risk,
    build_claim_plan,
    build_strategy,
    settlement_range,
)

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


TEXT = "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退。"
FACTS = {
    "employment_start": "2020-01-01",
    "termination_date": "2025-01-01",
    "monthly_wage": 8000,
    "work_years": 5,
    "termination_reason": "无理由辞退",
}


def main() -> int:
    print("\n[1] 单一焦点：金额与区间一致")
    r = analyze_case("", facts=FACTS, use_llm=False, issue_keys=["illegal_termination"],
                     as_of=date(2025, 1, 10))
    plan = build_claim_plan(r.case)
    check(len(plan.primary) == 1 and plan.primary[0].amount == 80000,
          "违法解除主方案 80000", str(plan.to_dict()))
    check(not plan.alternates and plan.total_alternates == 0, "无备选主张")
    rng = settlement_range(r.case, plan)
    check(rng["low"] == rng["high"] == 80000, "要件完整时区间上下限相等", str(rng))
    check("全额主张" in rng["basis"], "区间说明写明可全额主张")

    print("\n[2] 互斥救济：择一进主方案，备选不相加")
    r = analyze_case("", facts=FACTS, use_llm=False,
                     issue_keys=["illegal_termination", "severance"], as_of=date(2025, 1, 10))
    plan = build_claim_plan(r.case)
    check(plan.total_primary == 80000, "主方案只取违法解除 2N", str(plan.total_primary))
    check(len(plan.alternates) == 1 and plan.alternates[0].amount == 40000,
          "协商解除 N 列为备选", str(plan.to_dict()))
    check(any("只能择一" in n and "不相加" in n for n in plan.notes), "notes 明确互斥不相加",
          str(plan.notes))
    check(all(i.group == "termination_remedy" for i in plan.primary + plan.alternates),
          "同组标记一致")

    print("\n[3] 缺事实：不硬算金额，风险指向补材料")
    r = analyze_case("", facts={"work_years": 5, "termination_reason": "无理由辞退"},
                     use_llm=False, issue_keys=["illegal_termination"], as_of=date(2025, 1, 10))
    plan = build_claim_plan(r.case)
    check(not plan.primary and plan.total_primary == 0, "没有金额时主方案为空")
    check(any("暂无可主张金额" in n for n in plan.notes), "说明暂无可主张金额")
    risk = assess_risk(r.case)
    check(any(f["factor"] == "金额未算出" for f in risk["factors"]), "风险因素含金额未算出",
          str(risk["factors"]))
    check(any("补齐计算参数" in a for a in risk["actions"]), "动作提示补参数", str(risk["actions"]))
    rng = settlement_range(r.case, plan)
    check(rng["high"] == 0 and "暂无可量化" in rng["basis"], "区间为 0 且说明原因")

    print("\n[4] 时效过期：风险升高并置顶动作")
    r = analyze_case("", facts=FACTS, use_llm=False, issue_keys=["illegal_termination"],
                     as_of=date(2026, 2, 1))
    risk = assess_risk(r.case)
    check(any(f["factor"] == "时效紧迫" for f in risk["factors"]), "识别时效紧迫", str(risk["factors"]))
    check(risk["actions"][0].startswith("优先处理时效"), "动作第一条处理时效",
          str(risk["actions"]))
    check(risk["level"] == "高", "过期后风险判为高", str(risk))

    print("\n[5] API：只读策略不产生新版本")
    saved = analyze(AnalyzeRequest(text=TEXT, facts=FACTS))
    case_id = saved["case"]["case_id"]
    version = saved["saved"]["version"]
    strategy = get_strategy(case_id)
    check(strategy["case_id"] == case_id and strategy["title"], "返回案件标识")
    check(strategy["claim_plan"]["total_primary"] == 80000, "主方案合计 80000",
          str(strategy["claim_plan"]))
    check("80,000" in strategy["headline"], "摘要含格式化金额", strategy["headline"])
    check(set(strategy["risk"]) >= {"level", "score", "factors", "actions"}, "风险结构完整")
    check(strategy["settlement"]["low"] <= strategy["settlement"]["high"], "区间有序")
    check(list_versions(case_id)["versions"][0]["version"] == version, "读取策略不落库")

    built = build_strategy(r.case)
    check(built["title"] is not None, "build_strategy 可直接用于其他入口")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
