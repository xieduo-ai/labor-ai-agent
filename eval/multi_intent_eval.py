"""多意图检索评测：单查询 vs 意图拆分，比较 top-5 的意图覆盖率。

指标说明：
- 每个案例标注 2 个「争议点」，每个争议点给一组关键词；
- 一条命中只要正文包含该争议点的任一关键词，就算覆盖；
- 覆盖率 = 覆盖的争议点数 / 该案例争议点数；
- 全覆率 = top-5 把所有争议点都覆盖的案例占比。

为什么用关键词而不是人工标注条号：标注条号需要逐条核对 678 条法条，容易标错；
关键词覆盖衡量的是「用户关心的每个点是否都检索到了」，和本功能的目的一致。
脚本启动时先自检每个关键词确实出现在语料里，避免评测集本身写错。

用法：python -m eval.multi_intent_eval
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from src.retrieve import _load, search, search_multi  # noqa: E402

TOP_K = 5


def covered_labels(hits: list[dict], intents: dict[str, list[str]]) -> set[str]:
    return {
        label for label, kws in intents.items()
        if any(any(k in h.get("text", "") for k in kws) for h in hits)
    }


def coverage(hits: list[dict], intents: dict[str, list[str]]) -> float:
    if not intents:
        return 0.0
    return len(covered_labels(hits, intents)) / len(intents)


def check_gold(cases: list[dict]) -> list[str]:
    """自检：每个关键词至少出现在一条语料里，否则评测集写错了。"""
    corpus = " ".join(c["text"] for c in _load()["chunks"])
    bad = []
    for case in cases:
        for label, kws in case["intents"].items():
            if not any(k in corpus for k in kws):
                bad.append(f"{case['q']} -> {label}: {kws} 未出现在语料")
    return bad


def main() -> None:
    path = config.EVAL_DIR / "multi_intent_cases.jsonl"
    cases = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    bad = check_gold(cases)
    if bad:
        print("评测集自检失败：")
        for b in bad:
            print(" -", b)
        return

    rows, out_lines = [], ["question,single_cov,multi_cov,single_full,multi_full,intents"]
    missed_total = missed_recovered = 0
    for case in cases:
        single = search(case["q"], top_k=TOP_K)[:TOP_K]
        multi, plan = search_multi(case["q"], top_k=TOP_K)
        multi = multi[:TOP_K]  # 关联条文可能让条数超过 5，按前 5 条公平比较

        sc, mc = coverage(single, case["intents"]), coverage(multi, case["intents"])
        single_set = covered_labels(single, case["intents"])
        multi_set = covered_labels(multi, case["intents"])
        missed = set(case["intents"]) - single_set
        missed_total += len(missed)
        missed_recovered += len(missed & multi_set)

        rows.append((case["q"], sc, mc, plan.multi))
        out_lines.append(
            f'"{case["q"]}",{sc:.2f},{mc:.2f},{int(sc == 1)},{int(mc == 1)},"{"|".join(plan.intents)}"'
        )
        print(f"\nQ: {case['q']}")
        print(f"  意图: {'、'.join(plan.intents)}  multi={plan.multi}")
        print(f"  单查询覆盖 {sc:.0%} -> 意图拆分覆盖 {mc:.0%}")
        if missed:
            print(f"  单查询漏掉: {'、'.join(sorted(missed))}"
                  f" -> {'已补回' if missed & multi_set else '仍未补回'}")

    n = len(rows)
    s_avg = sum(r[1] for r in rows) / n
    m_avg = sum(r[2] for r in rows) / n
    s_full = sum(1 for r in rows if r[1] == 1) / n
    m_full = sum(1 for r in rows if r[2] == 1) / n

    print("\n" + "=" * 60)
    print(f"平均意图覆盖率 单查询 {s_avg:.1%}  ->  意图拆分 {m_avg:.1%}")
    print(f"全覆率(@{TOP_K})  单查询 {s_full:.1%}  ->  意图拆分 {m_full:.1%}")
    if missed_total:
        print(f"单查询漏掉的争议点 补回率：{missed_recovered}/{missed_total} = {missed_recovered / missed_total:.0%}")
    print(f"其中真正触发拆分的案例：{sum(1 for r in rows if r[3])}/{n}")

    (config.EVAL_DIR / "multi_intent_result.csv").write_text(
        "\n".join(out_lines) + "\n", encoding="utf-8"
    )
    print(f"明细已写入 {config.EVAL_DIR / 'multi_intent_result.csv'}")


if __name__ == "__main__":
    main()
