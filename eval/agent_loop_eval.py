"""Agent 事实—计划—工具—引用闭环评测。

默认只跑确定性测试，不调用模型：
    E:\Anaconda\envs\laborai\python.exe eval\agent_loop_eval.py

追加真实 Function Calling 与两轮补充事实验证：
    E:\Anaconda\envs\laborai\python.exe eval\agent_loop_eval.py --live

真实测试只打印元数据和计算结果，不把对话原文或事实值写入文件。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from api.agent import (  # noqa: E402
    AgentRequest,
    _detect_gaps,
    _plan_audit,
    _run_tool_round,
    run_agent,
)
from src.fact_slots import (  # noqa: E402
    collect_fact_audit,
    fact_context,
    validate_calc_args,
)


def check(name: str, ok: bool, detail: str = "") -> int:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{f'：{detail}' if detail else ''}")
    return 0 if ok else 1


def successful_calcs(run: dict) -> list[dict]:
    return [
        item["result"]
        for item in run.get("tool_results", [])
        if item.get("tool") == "calc_compensation"
        and not item.get("result", {}).get("error")
    ]


def run_offline() -> int:
    failures = 0
    print("\n[A] 事实槽位与工具门控（不调模型）")

    single_text = "我在北京干了3年，月薪8000，昨天突然被辞退，能赔多少？"
    single = collect_fact_audit([], single_text)
    failures += check(
        "单轮争议与必要事实",
        single["claims"] == ["illegal"] and single["complete"],
        f"claims={single['claims']} missing={single['missing']}",
    )
    failures += check(
        "单轮金额、年限、地区",
        single["slots"]["monthly_wage"]["value"] == 8000
        and single["slots"]["work_years"]["value"] == 3
        and single["slots"]["region"]["value"] == "北京",
    )

    first_turn = "我在上海工作，突然被公司辞退，能赔多少？"
    multi = collect_fact_audit(
        [
            {"role": "user", "content": first_turn},
            {"role": "assistant", "content": "请补充月薪和工龄。"},
        ],
        "8000元，3年",
    )
    failures += check(
        "短回复补槽与跨轮地区继承",
        multi["complete"]
        and multi["slots"]["monthly_wage"]["value"] == 8000
        and multi["slots"]["work_years"]["value"] == 3
        and multi["slots"]["region"]["origin"] == "history"
        and "region" in multi["carried_from_history"],
        f"turns={multi['turns']} carried={multi['carried_from_history']}",
    )

    unpolluted = collect_fact_audit(
        [
            {"role": "user", "content": "我突然被辞退了，能赔多少？"},
            {"role": "assistant", "content": "你月薪10000元，工龄5年，可赔100000元。"},
        ],
        "还需要哪些信息？",
    )
    failures += check(
        "助手历史不污染事实",
        "monthly_wage" not in unpolluted["slots"]
        and "work_years" not in unpolluted["slots"]
        and {"monthly_wage", "work_years"} <= set(unpolluted["missing"]),
        f"known={unpolluted['known']} missing={unpolluted['missing']}",
    )

    corrected = collect_fact_audit(
        [
            {"role": "user", "content": "我月薪8000，干了3年，被突然辞退。"},
            {"role": "assistant", "content": "按月薪8000元计算。"},
        ],
        "其实月薪是9000元",
    )
    failures += check(
        "用户后轮纠正前值",
        corrected["slots"]["monthly_wage"]["value"] == 9000
        and corrected["slots"]["monthly_wage"]["origin"] == "current"
        and corrected["slots"]["work_years"]["origin"] == "history",
        f"wage={corrected['slots']['monthly_wage']['display']}",
    )

    correction_history = [
        {"role": "user", "content": "我在上海干了2年，最近公司突然解掉了我，能赔多少？"},
        {"role": "assistant", "content": "请补充月薪。"},
    ]
    bare_corrected = collect_fact_audit(correction_history, "8000元，3年")
    bare_question = collect_fact_audit(correction_history, "3年怎么算？")
    failures += check(
        "短答可纠正旧工龄且口语解掉可识别、疑问句不误改",
        bare_corrected["slots"]["monthly_wage"]["value"] == 8000
        and bare_corrected["slots"]["work_years"]["value"] == 3
        and bare_corrected["slots"]["work_years"]["origin"] == "current"
        and bare_question["slots"]["work_years"]["value"] == 2
        and bare_question["slots"]["work_years"]["origin"] == "history",
        f"short={bare_corrected['slots']['work_years']['display']} "
        f"question={bare_question['slots']['work_years']['display']}",
    )

    conflict = validate_calc_args(
        {"monthly_wage": 9000, "work_years": 3, "scenario": "illegal"}, single
    )
    failures += check(
        "冲突参数被拦截",
        bool(conflict)
        and conflict["fact_check"] == "blocked"
        and conflict["fact_conflicts"][0]["slot"] == "monthly_wage"
        and conflict["fact_conflicts"][0]["expected"] == 8000,
        f"conflicts={conflict.get('fact_conflicts') if conflict else None}",
    )
    valid = validate_calc_args(
        {"monthly_wage": 8000, "work_years": 3, "scenario": "illegal"}, single
    )
    failures += check("一致参数允许计算", valid is None)

    guessed = validate_calc_args(
        {"monthly_wage": 8000, "work_years": 3, "scenario": "illegal"}, unpolluted
    )
    guessed_slots = {m["slot"] for m in (guessed or {}).get("missing_facts", [])}
    failures += check(
        "模型补出用户未说的工龄会被拦截",
        bool(guessed) and "work_years" in guessed_slots,
        f"missing={sorted(guessed_slots)}",
    )

    print("\n[B] 输出前自修复边界（不调模型）")
    missing_reasons = _detect_gaps(
        "突然被辞退能赔多少", [], _plan_audit(None, []), unpolluted
    )
    failures += check(
        "缺事实时不诱导补调计算器",
        not any("calc_compensation" in r or "计算所需事实已齐全" in r for r in missing_reasons),
        f"reasons={missing_reasons}",
    )
    complete_reasons = _detect_gaps(
        single_text, [], _plan_audit(None, []), single
    )
    failures += check(
        "事实齐全但未计算时触发自修复",
        any("calc_compensation" in r for r in complete_reasons),
        f"reasons={complete_reasons}",
    )

    planned = _plan_audit(
        {"steps": ["检索违法解除依据", "调用计算器核算赔偿"]}, ["search_law"]
    )
    planned_reasons = _detect_gaps(single_text, ["search_law"], planned, unpolluted)
    failures += check(
        "缺事实时过滤计划中的计算缺口",
        planned["missing_tools"] == ["calc_compensation"]
        and not any("calc_compensation" in r or "赔偿计算" in r for r in planned_reasons),
        f"plan_missing={planned['missing_tools']} reasons={planned_reasons}",
    )
    return failures


def run_live() -> int:
    failures = 0
    print("\n[C] 真实单轮复合任务（Function Calling）")
    question = (
        "我在北京干了3年，月薪8000，昨天突然被公司辞退。"
        "请查法律依据、计算赔偿，并告诉我仲裁时效。"
    )
    single = run_agent(AgentRequest(message=question))
    failures += check("单轮执行无错误", not single.get("error"), single.get("error") or "")
    calcs = successful_calcs(single)
    failures += check(
        "检索与计算工具均成功",
        "search_law" in single["tools_used"] and bool(calcs),
        f"tools={single['tools_used']} rounds={single['rounds']}",
    )
    failures += check(
        "违法解除 2N 结果为 48000 元",
        any(float(c.get("amount", -1)) == 48000 for c in calcs),
        f"amounts={[c.get('amount') for c in calcs]}",
    )
    plan = single.get("plan_audit") or {}
    failures += check(
        "模型计划登记且实际覆盖",
        plan.get("planned", 0) >= 2 and plan.get("complete") is True,
        f"plan={plan.get('covered')}/{plan.get('planned')} missing={plan.get('missing_tools')}",
    )
    citation = single.get("citation_audit") or {}
    failures += check(
        "回答引用均来自本次检索",
        citation.get("total", 0) > 0 and not citation.get("unverified"),
        f"citations={citation.get('verified')}/{citation.get('total')} "
        f"unverified={citation.get('unverified')}",
    )

    print("\n[D] 真实两轮补充事实")
    first_message = "我在上海公司干了2年，昨天公司无原因突然解掉了我，能赔偿多少钱？"
    first = run_agent(AgentRequest(message=first_message))
    failures += check("第一轮执行无错误", not first.get("error"), first.get("error") or "")
    first_facts = first.get("fact_audit") or {}
    failures += check(
        "第一轮识别月薪缺口且不伪造计算结果",
        "monthly_wage" in first_facts.get("missing", [])
        and first_facts.get("slots", {}).get("work_years", {}).get("value") == 2
        and not successful_calcs(first),
        f"missing={first_facts.get('missing')} blocks={first.get('fact_blocks')}",
    )
    failures += check(
        "第一轮缺事实不触发计算自修复",
        not any("计算所需事实已齐全" in r for r in first.get("repair_reasons", [])),
        f"repairs={first.get('repair_reasons')}",
    )

    history = [
        {"role": "user", "content": first_message},
        {"role": "assistant", "content": first.get("reply", "")},
    ]
    second = run_agent(AgentRequest(message="8000元，3年", history=history))
    failures += check("第二轮执行无错误", not second.get("error"), second.get("error") or "")
    second_facts = second.get("fact_audit") or {}
    region = second_facts.get("slots", {}).get("region", {})
    failures += check(
        "第二轮继承上海并采信短回复",
        second_facts.get("complete") is True
        and region.get("value") == "上海"
        and region.get("origin") == "history"
        and second_facts.get("slots", {}).get("monthly_wage", {}).get("value") == 8000
        and second_facts.get("slots", {}).get("work_years", {}).get("value") == 3
        and second_facts.get("slots", {}).get("work_years", {}).get("origin") == "current",
        f"turns={second_facts.get('turns')} carried={second_facts.get('carried_from_history')}",
    )
    second_calcs = successful_calcs(second)
    failures += check(
        "第二轮用已确认事实算出 48000 元",
        any(float(c.get("amount", -1)) == 48000 for c in second_calcs),
        f"amounts={[c.get('amount') for c in second_calcs]} "
        f"blocks={second.get('fact_blocks')}",
    )

    print("\n[E] 强制计算自修复（真实 tool_choice）")
    forced_question = "我在北京干了3年，月薪8000，昨天突然被辞退，能赔多少？"
    forced_facts = collect_fact_audit([], forced_question)
    forced_tools: list[str] = []
    forced_state = {"plan": None, "fact_blocks": 0, "fact_conflicts": [], "fact_missing": []}
    forced_messages = [
        {"role": "system", "content": fact_context(forced_facts)},
        {"role": "user", "content": forced_question},
    ]
    forced_events = list(_run_tool_round(
        forced_messages,
        forced_question,
        forced_tools,
        set(),
        forced_state,
        forced_facts,
        required_tool="calc_compensation",
    ))
    failures += check(
        "自修复轮无法跳过计算器",
        forced_tools == ["calc_compensation"]
        and any('"amount": 48000.0' in raw for raw in forced_events)
        and forced_state["fact_blocks"] == 0,
        f"tools={forced_tools} blocks={forced_state['fact_blocks']}",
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
