"""司法解释（二）专项评测：检索候选覆盖 + 合同审查规则覆盖。

跑法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\judicial_eval.py

两部分：
A. 检索：同一问题分别跑「基线 top-5」与「top-5 + 新规注入」，
   比较目标条文是否出现在提供给模型的候选里。
   注意口径：增强模式会额外注入最多 3 条新规，所以这不是严格的 Recall@5，
   而是「模型实际能看到的候选覆盖」。基线一列用于证明注入前后的增量。
B. 合同审查：不调模型，直接测 apply_review_rules 的确定性补引，
   同时检查合规条款不会被误报。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.judicial_rules import apply_review_rules  # noqa: E402
from src.retrieve import search  # noqa: E402

CASES = ROOT / "eval" / "judicial_cases.jsonl"

# (条款, 期望条文号集合, 期望新增 issue 数)
REVIEW_CASES = [
    (
        "第二条 乙方自愿放弃缴纳社会保险，甲方将相应费用直接计入乙方工资。",
        {"第十九条"}, 1,
    ),
    (
        "第三条 乙方离职后二年内不得从事同行业工作。",
        {"第十三条", "第三十六条"}, 2,
    ),
    (
        "第三条 乙方离职后二年内不得在北京市从事与原岗位相同的工作，甲方按月支付经济补偿。",
        set(), 0,
    ),
    (
        "第五条 乙方离职后全国范围内不得从事同行业工作，甲方按月支付经济补偿。",
        {"第十三条"}, 1,
    ),
    (
        "第四条 甲方每月10日以货币形式足额支付乙方工资。",
        set(), 0,
    ),
]


def _keys(hits: list[dict]) -> set[tuple[str, str]]:
    return {(h.get("law_name"), h.get("article_no")) for h in hits}


def _gold(row: dict) -> set[tuple[str, str]]:
    return {tuple(g.split("#", 1)) for g in row["gold_articles"]}


def run_retrieval(top_k: int = 5) -> int:
    rows = [
        json.loads(ln)
        for ln in CASES.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    base_ok = enh_ok = 0
    failures = []
    print("\n[A] 检索候选覆盖（基线 top-5 vs top-5 + 新规注入）")
    for r in rows:
        gold = _gold(r)
        base = search(r["question"], top_k=top_k, use_new_rules=False)
        enh = search(r["question"], top_k=top_k, use_new_rules=True)
        b = bool(_keys(base) & gold)
        e = bool(_keys(enh) & gold)
        base_ok += b
        enh_ok += e
        injected = [
            f"{h['law_name'][-5:]}{h['article_no']}"
            for h in enh
            if str(h.get("via", "")).startswith("新规适用")
        ]
        flag = "PASS" if e else "FAIL"
        print(f"  [{flag}] 基线{'✓' if b else '×'} 增强{'✓' if e else '×'}  {r['question']}")
        if injected:
            print(f"         注入：{'、'.join(injected)}")
        if not e:
            failures.append(r["question"])

    n = len(rows)
    print(
        f"\n  基线覆盖 {base_ok}/{n} = {base_ok / n:.1%}；"
        f"增强覆盖 {enh_ok}/{n} = {enh_ok / n:.1%}；"
        f"净提升 +{enh_ok - base_ok}"
    )
    return len(failures)


def run_review() -> int:
    print("\n[B] 合同审查新规补引（不调模型）")
    failures = 0
    for clause, expect_articles, expect_issues in REVIEW_CASES:
        issues, audit = apply_review_rules([], clause)
        got = {
            b["article"]
            for it in issues
            for b in (it.get("legal_basis") or [])
        }
        ok = expect_articles <= got and len(issues) == expect_issues
        if not ok:
            failures += 1
        flag = "PASS" if ok else "FAIL"
        print(f"  [{flag}] {clause[:34]}…  期望条文={sorted(expect_articles) or '无'}"
              f" 实际={sorted(got) or '无'}  issue={len(issues)}")

    # 合并已有 issue：不新增重复卡片，但把风险等级抬到高、补上第十九条
    existing = [{
        "risk_level": "中", "risk_type": "社保", "issue": "约定放弃社保",
        "legal_basis": [], "suggestion": "", "insufficient_basis": True,
    }]
    merged, audit = apply_review_rules(existing, "乙方自愿放弃缴纳社会保险")
    basis_ok = any(b["article"] == "第十九条" for b in merged[0].get("legal_basis", []))
    merge_ok = len(merged) == 1 and merged[0]["risk_level"] == "高" and basis_ok
    print(
        f"  [{'PASS' if merge_ok else 'FAIL'}] 已有社保 issue 合并："
        f"issue={len(merged)} 等级={merged[0]['risk_level']} 补引={basis_ok}"
    )
    if not merge_ok:
        failures += 1
    return failures


def main() -> None:
    r_fail = run_retrieval()
    v_fail = run_review()
    print(f"\n结果：检索增强失败 {r_fail} 条；审查规则失败 {v_fail} 条")
    if r_fail or v_fail:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
