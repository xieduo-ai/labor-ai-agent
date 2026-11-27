"""修订版合同生成：把「风险清单」落成可以直接替换的条款文本。

分工与审查一致：
- 哪些条款需要改、为什么改，由 src.review 的 issues 决定，这里不再重新判断；
- 模型只负责「改写」，且必须保留原条款编号与商业安排，
  不得编造原文没有的工资/期限数字；需要法定上下限时，用 issues 里规则层给出的数字。

模型输出会做一次结构校验：编号必须对应输入条款，revised 为空或过短则降级为
「需人工修改」，只保留修改建议，绝不拿一段空话冒充修订稿。
"""
from __future__ import annotations

import json

from src.llm import chat

MAX_REVISE = 12
_ORDER = {"高": 0, "中": 1, "低": 2}

REVISE_SYSTEM = """你是劳动合同修订助手。根据给定条款和已发现的问题，输出可直接替换原文的修订条款。

严格只输出 JSON：
{
  "revisions": [
    {
      "idx": 1,
      "revised": "修改后的完整条款文本（保留原文编号，如「第一条」；只写该条款，不要解释）",
      "changes": ["修改点 1（简短，说明改了什么、依据什么）", "修改点 2"]
    }
  ]
}

要求：
1. 只修正 issues 指出的问题；原文没有问题的商业安排（岗位、工资、地点等）保持不变。
2. 不得编造原文没有的数字。需要具体数字时，只能用 issues 的 suggestion 中给出的法定上限/下限；
   确实无法确定时写「____」，不要猜。
3. revised 必须是完整、可直接替换原文的条款文本，保留原文编号；不要只写修改片段。
4. idx 必须与输入 clauses 的 idx 对应；确实没有把握的条款可以省略，不要输出空条款。
5. changes 用 1-3 条短句说明修改点，不要复述整段条款。"""


def _issue_brief(it: dict) -> dict:
    return {
        "risk_level": it.get("risk_level", ""),
        "risk_type": it.get("risk_type", ""),
        "issue": it.get("issue", ""),
        "suggestion": it.get("suggestion", ""),
    }


def _score(entry: dict) -> int:
    return min(
        (_ORDER.get(it.get("risk_level", ""), 9) for it in entry.get("issues") or []),
        default=9,
    )


def _as_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def revise_clauses(entries: list[dict], max_clauses: int = MAX_REVISE) -> dict:
    """entries: [{seq, label, clause, issues:[...]}]；返回 {ok, items, skipped, note}。

    items 里每条包含 seq/label/original/revised/changes/status：
      status = revised  模型已改写
      status = manual   模型未给出可用改写，仅保留修改建议
    """
    risky = [e for e in entries if e.get("issues")]
    if not risky:
        return {"ok": True, "items": [], "skipped": 0, "note": "未发现需要修订的条款"}

    risky.sort(key=_score)
    selected = risky[:max_clauses]
    skipped = len(risky) - len(selected)

    payload = [
        {
            "idx": e["seq"],
            "label": e.get("label", ""),
            "clause": e.get("clause", ""),
            "issues": [_issue_brief(it) for it in e["issues"]],
        }
        for e in selected
    ]
    try:
        raw = chat(
            [
                {"role": "system", "content": REVISE_SYSTEM},
                {"role": "user", "content": json.dumps({"clauses": payload}, ensure_ascii=False)},
            ],
            json_mode=True,
            temperature=0,
            retries=2,
        )
        data = json.loads(raw)
        revisions = data.get("revisions") or []
        if not isinstance(revisions, list):
            revisions = []
    except Exception as e:  # noqa: BLE001  修订失败要如实告知，不能假装生成成功
        return {
            "ok": False,
            "items": [],
            "skipped": len(risky),
            "note": f"修订版生成失败（{e}），请按风险卡里的修改建议人工调整。",
        }

    by_idx: dict[int, dict] = {}
    for r in revisions:
        if not isinstance(r, dict):
            continue
        try:
            idx = int(r.get("idx"))
        except (TypeError, ValueError):
            continue
        by_idx[idx] = r

    items = []
    for e in selected:
        suggestions = [
            _as_text(it.get("suggestion")) for it in e["issues"]
            if _as_text(it.get("suggestion"))
        ]
        r = by_idx.get(e["seq"]) or {}
        revised = _as_text(r.get("revised"))
        changes = r.get("changes") or []
        if isinstance(changes, str):
            changes = [changes]
        changes = [_as_text(c) for c in changes if _as_text(c)]
        # 少于 10 个字的「修订稿」没有替换价值，按人工处理
        status = "revised" if len(revised) >= 10 else "manual"
        if status == "manual" and not changes:
            changes = suggestions
        items.append({
            "seq": e["seq"],
            "label": e.get("label", ""),
            "original": e.get("clause", ""),
            "revised": revised if status == "revised" else "",
            "changes": changes,
            "status": status,
        })

    revised_n = sum(i["status"] == "revised" for i in items)
    note = f"已生成 {revised_n} 条修订条款" if items else "未能生成可用的修订条款"
    if skipped:
        note += f"；另有 {skipped} 条风险条款超出单次修订上限，请按风险卡建议处理"
    return {"ok": True, "items": items, "skipped": skipped, "note": note}
