"""缺槽位主动追问的离线契约测试（不调模型、不联网）。

覆盖：
  1. 缺月薪先问月薪（优先级最高）；
  2. 信息齐全时绝不追问（误追问率 0）；
  3. 追问轮次上限（达到 max_rounds 后不再追问）；
  4. 历史里已问过的槽位不重复问，但会接着问下一个缺口；
  5. 用户要文书/问规则时优先出内容或讲规则，不追问；
  6. 现有题库上的闭环模拟指标可复算。

用法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_fact_clarify.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from src.fact_slots import (  # noqa: E402
    CLARIFY_QUESTIONS,
    collect_fact_audit,
    next_clarify,
)

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [PASS] {name}{f'：{detail}' if detail else ''}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}{f'：{detail}' if detail else ''}")


def test_missing_wage() -> None:
    print("\n[1] 缺月薪先问月薪")
    msg = "我在公司干了3年，被违法辞退，能赔多少钱？"
    audit = collect_fact_audit([], msg)
    q = next_clarify(audit, [], msg, 2)
    check("触发追问", q is not None, str(q))
    check("槽位为月薪", (q or {}).get("slot") == "monthly_wage", str(q))
    check("问题即标准问法", (q or {}).get("question") == CLARIFY_QUESTIONS["monthly_wage"])
    check("预算与轮次", (q or {}).get("budget") == 2 and (q or {}).get("rounds_used") == 0)


def test_complete_no_ask() -> None:
    print("\n[2] 信息齐全不追问")
    msg = "我月薪8000，工作3年，被违法辞退，能赔多少钱？"
    audit = collect_fact_audit([], msg)
    check("事实审计 complete", audit["complete"] is True, str(audit.get("missing")))
    check("不追问", next_clarify(audit, [], msg, 2) is None)


def test_budget_cap() -> None:
    print("\n[3] 追问轮次上限")
    history = [
        {"role": "user", "content": "我在公司干了3年，被违法辞退，能赔多少钱？"},
        {"role": "assistant", "content": CLARIFY_QUESTIONS["monthly_wage"]},
        {"role": "user", "content": "先不说这个"},
        {"role": "assistant", "content": CLARIFY_QUESTIONS["work_years"]},
        {"role": "user", "content": "还是不说"},
    ]
    msg = "你就直接算吧"
    audit = collect_fact_audit(history, msg)
    check("仍缺槽位", bool(audit["missing"]), str(audit.get("missing")))
    check("达到上限后不再问", next_clarify(audit, history, msg, 2) is None)


def test_no_repeat() -> None:
    print("\n[4] 已问过的槽位不重复问")
    history = [
        {"role": "user", "content": "我被违法辞退，能赔多少钱？"},
        {"role": "assistant", "content": CLARIFY_QUESTIONS["monthly_wage"]},
    ]
    msg = "月薪还没定"
    audit = collect_fact_audit(history, msg)
    q = next_clarify(audit, history, msg, 2)
    check("不重复问月薪", (q or {}).get("slot") != "monthly_wage", str(q))
    check("改问下一个缺口（工龄）", (q or {}).get("slot") == "work_years", str(q))


def test_skip_document_and_rule() -> None:
    print("\n[5] 要文书 / 问规则时不追问")
    doc = "公司违法辞退我，帮我起草仲裁申请书，能赔多少"
    audit = collect_fact_audit([], doc)
    check("要文书 -> 不追问", next_clarify(audit, [], doc, 2) is None)

    # 文书意图应在后续轮次继续生效：用户补了月薪，也不该再被追问工龄
    history = [
        {"role": "user", "content": doc},
        {"role": "assistant", "content": "仲裁申请书草稿（工龄待补充）……"},
    ]
    follow = "月薪8000元"
    audit2 = collect_fact_audit(history, follow)
    check("上轮要过文书 -> 后续也不追问", next_clarify(audit2, history, follow, 2) is None,
          str(audit2.get("missing")))

    rule = "没签合同二倍工资的仲裁时效怎么算"
    audit2 = collect_fact_audit([], rule)
    check("问时效 -> 不追问", next_clarify(audit2, [], rule, 2) is None, str(audit2.get("claims")))


def test_ambiguous_termination() -> None:
    print("\n[6] 解除方式不明时先问情形")
    msg = "公司昨天把我辞退了，能赔多少钱？"
    audit = collect_fact_audit([], msg)
    q = next_clarify(audit, [], msg, 2)
    check("追问解除方式", (q or {}).get("slot") == "claim_type", str(q))


def test_simulation_metrics() -> None:
    print("\n[7] 现有题库闭环模拟（离线）")
    import clarify_eval

    result = clarify_eval.evaluate()
    after = result["after"]
    check("题库非空", result["universe"]["prompts"] >= 100, str(result["universe"]))
    check("有触发案例", result["universe"]["eligible"] >= 3, str(result["universe"]))
    check("补齐率 1.0", after["slot_fill_rate"] == 1.0, str(after["slot_fill_rate"]))
    check("误追问率 0", after["false_ask_rate"] == 0.0, str(after["false_ask_rate"]))
    check(
        "平均轮次不超过上限",
        (after["avg_rounds"] or 0) <= result["budget"],
        f"{after['avg_rounds']} <= {result['budget']}",
    )


def main() -> int:
    print("缺槽位主动追问离线契约测试")
    test_missing_wage()
    test_complete_no_ask()
    test_budget_cap()
    test_no_repeat()
    test_skip_document_and_rule()
    test_ambiguous_termination()
    test_simulation_metrics()
    print(f"\n结果：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


def test_offline_suite() -> None:
    """pytest 入口：整套离线契约必须全过（不依赖模型 Key）。"""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
