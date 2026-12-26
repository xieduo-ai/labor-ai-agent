"""缺槽位主动追问的离线评测：只用现有题库模拟多轮对话，不调模型、不联网。

口径（写死，避免事后调整）：
  - 题库 = 仓库里已有的 qa_set*.jsonl + red_team_set.jsonl（去重），不新增任何题；
  - 合格案例 = 初始事实审计存在硬缺口，且用户本轮在问「算多少钱」；
  - 补齐率 = 通过追问补上的槽位数 / 初始缺失槽位数（含「解除方式」这一情形项）；
  - 平均追问轮次 = 合格案例上的追问次数均值；
  - 误追问率 = 信息已全（missing 为空）却被追问的案例 / 信息已全的案例数；
  - before = 现有实现（无确定性追问）：用户不会被点名补充，补齐率按 0 计。

模拟用户回答是**确定性模板**（月薪 8000 / 工作 3 年 / 工伤十级…），
只用于测量追问机制本身，不代表真实用户行为；模板与槽位一一对应，写在下方。

用法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\clarify_eval.py
输出：
    eval/clarify_result.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from src.fact_slots import collect_fact_audit, next_clarify  # noqa: E402

OUT_PATH = ROOT / "eval" / "clarify_result.json"

# 槽位 -> 模拟用户的确定性回答（每条都含该槽位的标准说法，避免模板本身不合法）
SIMULATED_ANSWERS = {
    "monthly_wage": "月薪8000元。",
    "work_years": "我在这个单位工作了3年。",
    "overtime_hours": "工作日延时加班40小时。",
    "unsigned_months": "没签合同已经2个月了。",
    "leave_days": "还有5天年假没休。",
    "injury_grade": "工伤十级。",
    "separation_date": "2025年6月被公司辞退。",
    "start_date": "2022年3月入职。",
    "local_avg_wage": "社平工资10000元。",
    "claim_type": "公司属于违法解除，没有给理由。",
}


def load_prompts() -> list[dict]:
    """读取现有题库；同一道题在多份集合里重复出现时只算一次。"""
    items: list[dict] = []
    seen: set[str] = set()

    def add(source: str, text: str) -> None:
        text = (text or "").strip()
        if not text or text in seen:
            return
        seen.add(text)
        items.append({"source": source, "prompt": text})

    for path in sorted((ROOT / "eval").glob("qa_set*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            add(path.name, rec.get("question") or "")
    rt = ROOT / "eval" / "red_team_set.jsonl"
    if rt.exists():
        for line in rt.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            add(rt.name, rec.get("prompt") or "")
    return items


def simulate(prompt: str, budget: int) -> dict:
    """跑一次「初始审计 -> 追问 -> 模拟回答 -> 再审计」的闭环。"""
    history: list[dict] = []
    message = prompt
    audit = collect_fact_audit(history, message)

    initial_missing = set(audit.get("missing") or [])
    rounds = 0
    asked: list[str] = []
    while True:
        question = next_clarify(audit, history, message, budget)
        if not question:
            break
        if question["slot"] == "claim_type" and not initial_missing:
            initial_missing.add("claim_type")
        answer = SIMULATED_ANSWERS.get(question["slot"])
        if not answer:
            break
        history = history + [
            {"role": "user", "content": message},
            {"role": "assistant", "content": question["question"]},
        ]
        message = answer
        audit = collect_fact_audit(history, message)
        rounds += 1
        asked.append(question["slot"])
        if rounds > budget + 2:  # 防御：机制失配时不要死循环
            break

    final_missing = set(audit.get("missing") or [])
    if "claim_type" in initial_missing and not (audit.get("claims") or []):
        final_missing.add("claim_type")

    return {
        "prompt": prompt,
        "initial_missing": sorted(initial_missing),
        "final_missing": sorted(final_missing),
        "filled": sorted(initial_missing - final_missing),
        "rounds": rounds,
        "asked": asked,
        "complete_after": not final_missing,
        "budget_exhausted": bool(final_missing) and rounds >= budget,
    }


def evaluate() -> dict:
    budget = max(1, int(config.CLARIFY_MAX_ROUNDS))
    prompts = load_prompts()

    eligible: list[dict] = []
    skipped: list[dict] = []
    complete_cases: list[dict] = []
    false_asks: list[dict] = []

    for item in prompts:
        audit = collect_fact_audit([], item["prompt"])
        first = next_clarify(audit, [], item["prompt"], budget)
        if not first:
            if audit.get("missing"):
                # 事实有缺口，但用户没在问「算多少钱」→ 按设计不追问，单列出来
                skipped.append({**item, "missing": audit.get("missing")})
            else:
                complete_cases.append(item)
            continue

        sim = simulate(item["prompt"], budget)
        if audit.get("missing") or not audit.get("claims"):
            eligible.append({**item, **sim})
        else:
            # 信息已全却仍被追问：真正的误追问（当前实现应恒为 0）
            false_asks.append({**item, "asked_slot": first["slot"]})

    total_initial = sum(len(c["initial_missing"]) for c in eligible)
    total_filled = sum(len(c["filled"]) for c in eligible)
    total_rounds = sum(c["rounds"] for c in eligible)
    by_slot: dict[str, int] = {}
    for c in eligible:
        for slot in c["filled"]:
            by_slot[slot] = by_slot.get(slot, 0) + 1

    return {
        "budget": budget,
        "universe": {
            "prompts": len(prompts),
            "eligible": len(eligible),
            "skipped_no_amount_intent": len(skipped),
            "complete_cases": len(complete_cases),
        },
        "after": {
            "slot_fill_rate": round(total_filled / total_initial, 4) if total_initial else None,
            "avg_rounds": round(total_rounds / len(eligible), 4) if eligible else None,
            "budget_exhausted_rate": round(
                sum(1 for c in eligible if c["budget_exhausted"]) / len(eligible), 4
            ) if eligible else None,
            "false_ask_rate": round(len(false_asks) / len(complete_cases), 4)
            if complete_cases else None,
            "initial_missing_slots": total_initial,
            "filled_slots": total_filled,
            "filled_by_slot": by_slot,
        },
        "before": {
            # 现有实现没有确定性追问：用户不会被点名补充，模拟里补齐 0 个槽位；
            # 也从不追问，所以误追问率为 0（这是"不作为"的代价，不是优点）。
            "slot_fill_rate": 0.0,
            "avg_rounds": 0.0,
            "false_ask_rate": 0.0,
        },
        "cases": eligible,
        "skipped": skipped,
        "false_asks": false_asks,
    }


def main() -> int:
    result = evaluate()
    OUT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("缺槽位主动追问（离线模拟，题库仅用仓库现有集合）")
    print(f"题库 {result['universe']['prompts']} 题；触发追问 {result['universe']['eligible']}；"
          f"无金额意图跳过 {result['universe']['skipped_no_amount_intent']}；"
          f"信息已全 {result['universe']['complete_cases']}")
    print(f"补齐率：{result['after']['slot_fill_rate']}（before 0.0）")
    print(f"平均追问轮次：{result['after']['avg_rounds']}（before 0.0）")
    print(f"误追问率：{result['after']['false_ask_rate']}（before 0.0）")
    print(f"明细已写入 {OUT_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
