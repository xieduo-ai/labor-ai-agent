"""用工关系认定专项评测。

默认运行确定性规则与法条原文核验：
    E:\Anaconda\envs\laborai\python.exe eval\relation_eval.py

追加真实 Agent Function Calling：
    E:\Anaconda\envs\laborai\python.exe eval\relation_eval.py --live

指标不是「自动认定准确率」：特殊场景检查责任路径和闭集条文，普通/平台场景
检查它是否保持条件式判断并输出证据要件，避免把规则引擎变成武断裁判。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from api.agent import AgentRequest, run_agent  # noqa: E402
from src.relation import _law_map, assess_relation  # noqa: E402

CASES = [
    {
        "name": "挂靠经营",
        "facts": "我没有经营资质，挂靠一家运输公司对外经营，自己招的司机被拖欠工资，应由谁负责？",
        "scenario": "affiliation",
        "articles": {"第二条"},
        "kind": "用工主体责任",
    },
    {
        "name": "挂靠资质待补",
        "facts": "司机说他受雇于挂靠车队，现在被拖欠工资，能否找被挂靠运输公司？",
        "scenario": "affiliation",
        "articles": {"第二条"},
        "missing": "是否不具备合法经营资格",
    },
    {
        "name": "转包给无资质包工头",
        "facts": "建筑公司把工程分包给无资质包工头，包工头招用我，现场受伤后谁承担用工责任？",
        "scenario": "contractor",
        "articles": {"第一条"},
        "kind": "用工主体责任",
    },
    {
        "name": "关联单位无书面合同",
        "facts": "A、B是关联公司，我被交替用工，没签劳动合同，A负责考勤，B负责发工资。",
        "scenario": "related_employer",
        "articles": {"第三条"},
        "kind": "劳动关系确认",
    },
    {
        "name": "关联单位合同主体待补",
        "facts": "我在两家关联公司混同用工，工作内容和地点都一样，该和谁确认关系？",
        "scenario": "related_employer",
        "articles": {"第三条"},
        "missing": "书面劳动合同",
    },
    {
        "name": "劳务派遣分责",
        "facts": "我和派遣公司签了合同，被派到工厂工作，用工单位安排加班却不付加班费。",
        "scenario": "dispatch",
        "articles": {"第五十八条", "第六十二条", "第二十二条"},
        "kind": "派遣单位与用工单位分责",
    },
    {
        "name": "退休返聘",
        "facts": "我已经领取退休金，退休后又到公司上班，现在发生报酬争议按什么关系处理？",
        "scenario": "retired",
        "articles": {"第三十二条"},
        "kind": "劳务关系",
    },
    {
        "name": "平台用工不武断",
        "facts": "我是外卖平台骑手，可以自由上线接单，但平台考核配送时间并扣款，是否一定是劳动关系？",
        "scenario": "actual_employment",
        "articles": {"第七条", "第十条"},
        "kind": "待证据认定",
    },
    {
        "name": "承揽名称不决定关系",
        "facts": "公司让我签承揽合同，但每天考勤、固定排班并按月发工资，我主张劳动关系吗？",
        "scenario": "actual_employment",
        "articles": {"第七条", "第十条"},
        "kind": "待证据认定",
    },
    {
        "name": "外包不冒充转包",
        "facts": "公司说我是外包人员，没有签劳动合同，但主管每天考勤并安排我的岗位工作。",
        "scenario": "actual_employment",
        "articles": {"第七条", "第十条"},
        "kind": "待证据认定",
    },
]


def check(name: str, ok: bool, detail: str = "") -> int:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{f'：{detail}' if detail else ''}")
    return 0 if ok else 1


def relation_result(run: dict) -> dict:
    return next((
        item.get("result", {})
        for item in run.get("tool_results", [])
        if item.get("tool") == "assess_employment_relation"
        and not item.get("result", {}).get("error")
    ), {})


def run_offline() -> int:
    failures = 0
    results = []
    print("\n[A] 场景责任路径与证据要件（不调模型）")
    for case in CASES:
        result = assess_relation(case["facts"])
        results.append(result)
        scenario = next((s for s in result.get("scenarios", []) if s["key"] == case["scenario"]), {})
        articles = {a["article"] for a in result.get("articles", [])}
        ok = (
            bool(scenario)
            and case["articles"] <= articles
            and ("kind" not in case or scenario.get("relation_kind") == case["kind"])
            and (not case.get("missing") or any(case["missing"] in m for m in scenario.get("missing_facts", [])))
        )
        failures += check(
            case["name"], ok,
            f"scenario={scenario.get('key')} articles={sorted(articles)} "
            f"missing={scenario.get('missing_facts')}",
        )

    print("\n[B] 闭集原文与边界")
    failures += check(
        "明确无资质与自行招用不重复追问",
        not results[0]["scenarios"][0]["missing_facts"],
        f"missing={results[0]['scenarios'][0]['missing_facts']}",
    )
    quotes_ok = all(
        a["text"] == _law_map()[(a["law"], a["article"])]["text"][:500]
        and a["exists"] and a["quote_ok"]
        for r in results for a in r.get("articles", [])
    )
    failures += check("所有条文均逐字来自索引", quotes_ok)

    special = [r for r, c in zip(results, CASES) if c["scenario"] in ("affiliation", "contractor")]
    failures += check(
        "用工主体责任不混写为劳动关系确认",
        all("不等同" in r["scenarios"][0]["conclusion"] or "不等于" in r["scenarios"][0]["conclusion"]
            for r in special),
    )
    ordinary = [r for r, c in zip(results, CASES) if c["scenario"] == "actual_employment"]
    failures += check(
        "普通/平台/外包仅作条件式判断",
        all(r["scenarios"][0]["status"] == "evidence_required"
            and "不输出确定认定或胜诉率" in r["scenarios"][0]["conclusion"]
            for r in ordinary),
    )
    failures += check(
        "证据完整度不是概率分",
        all(r["total_elements"] == 6 and 0 <= r["known_elements"] <= 6
            and "probability" not in r and "胜诉率" not in str(r.get("priority_evidence"))
            for r in results),
    )
    failures += check("过短输入不制造结论", "error" in assess_relation("外包"))
    return failures


def run_live() -> int:
    failures = 0
    print("\n[C] 真实 Agent 工具调用")
    live_cases = [
        (
            "挂靠真实任务",
            "我没有经营资质，挂靠在一家运输公司对外经营，我自己招用的司机现在被拖欠工资。"
            "谁应承担用工主体责任？请给出法条依据并列出证据。",
            "affiliation", "第二条",
        ),
        (
            "关联单位真实任务",
            "我在A、B两家关联公司交替用工，没签劳动合同，考勤由A公司管理，工资却由B公司发放。"
            "应该和谁确认劳动关系？",
            "related_employer", "第三条",
        ),
        (
            "平台真实任务",
            "我是外卖平台骑手，可以自由上线接单，但平台会考核配送时间并扣款，没有签劳动合同。"
            "我和平台一定是劳动关系吗？",
            "actual_employment", "第七条",
        ),
    ]
    for name, question, expected_scenario, expected_article in live_cases:
        run = run_agent(AgentRequest(message=question))
        result = relation_result(run)
        scenarios = result.get("scenarios", [])
        articles = {a.get("article") for a in result.get("articles", [])}
        citation = run.get("citation_audit") or {}
        ok = (
            not run.get("error")
            and "assess_employment_relation" in run.get("tools_used", [])
            and any(s.get("key") == expected_scenario for s in scenarios)
            and expected_article in articles
            and not citation.get("unverified")
        )
        failures += check(
            name, ok,
            f"tools={run.get('tools_used')} scenarios={[s.get('key') for s in scenarios]} "
            f"citations={citation.get('verified')}/{citation.get('total')} "
            f"unverified={citation.get('unverified')}",
        )
        if expected_scenario == "actual_employment":
            failures += check(
                "平台真实回答保持非确定认定",
                result.get("scenarios", [{}])[0].get("status") == "evidence_required"
                and any(k in run.get("reply", "") for k in ("不能", "需要", "结合", "不一定")),
            )
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="额外调用真实 Agent 模型")
    args = parser.parse_args()
    failures = run_offline()
    if args.live:
        failures += run_live()
    print(f"\n结果：失败 {failures} 项")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
