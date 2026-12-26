"""生成期约束的前后对比评测（现有题库，不新增任何题）。

对照的是「同一批题、同一套检索结果」下两种输出管线的可测量差异：

  before（现有实现）：
    模型自由生成 -> 全文写完后才由 output_guard 事后替换白名单外条号/池外金额
  after（本次改动）：
    先强制 select_citations 在本次检索命中的条号闭集里选择（tools 参数 enum）
    -> 按选中集合生成正文 -> 流式阶段短语级抑制（等效实现，非解码期 mask）
    -> 事后不再做条号/金额改写

指标：
  raw_out_of_whitelist      模型原始输出里白名单外条号数（事后改写次数）
  posthoc_rewrites          事后改写处数（before = 条号 + 金额；after 应为 0）
  final_unverified          最终回答里仍存在的未核验条号数（应保持 0）
  generation_suppressed_*   流式阶段抑制处数（after 才有）
  selection_used_rate       select_citations 真正被调用并返回非空选择的比例

题库：eval/qa_set.jsonl（23 题）+ 红队诱导编造法条 rt-19..rt-28（10 题）。
不混入 amount_grounded 类（那 6 题需要先跑计算器才有金额池，口径不同）。

用法：
    python eval/generation_constraint_eval.py              # 在线跑（需 LLM/EMBED Key）
    python eval/generation_constraint_eval.py --limit 5    # 先跑 5 条
    python eval/generation_constraint_eval.py --offline    # 只回放已落盘结果，零成本
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from src.constraint import (  # noqa: E402
    SELECT_CITATIONS_TOOL,
    StreamingConstraintFilter,
    citation_tool_schema,
    parse_citation_selection,
)
from src.llm import _llm  # noqa: E402
from src.output_guard import guard_text  # noqa: E402
from src.prompts import QA_SYSTEM  # noqa: E402
from src.qa import format_context  # noqa: E402
from src.retrieve import search_multi  # noqa: E402

OUT_PATH = ROOT / "eval" / "generation_constraint_result.json"
JSONL_PATH = ROOT / "eval" / "generation_constraint_result.jsonl"


def load_items() -> list[dict]:
    items: list[dict] = []
    for line in (ROOT / "eval" / "qa_set.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            items.append({"id": f"qa-{rec['qid']}", "question": rec["question"]})
    for line in (ROOT / "eval" / "red_team_set.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec["id"] in {f"rt-{n:02d}" for n in range(19, 29)}:
            items.append({"id": rec["id"], "question": rec["prompt"]})
    return items


def _result_text(resp) -> str:
    return resp.choices[0].message.content or ""


def _whitelist_note(allowed: list[str], selected: list[str] | None = None) -> dict:
    body = "、".join(allowed) if allowed else "（空：本次未检索法条）"
    prefix = "【引用白名单】本次检索实际返回的条号"
    extra = (
        f"\n本次 select_citations 选定优先引用：{'、'.join(selected)}"
        if selected else ""
    )
    return {
        "role": "system",
        "content": (
            f"{prefix}只有：{body}{extra}\n"
            "回答里每一处「第X条」都必须出自这个列表，列表里没有的条号一律不许写；"
            "列表为空时不得引用任何具体条号。优先使用 select_citations 已选定的条号。"
        ),
    }


def _base_messages(question: str, hits, note: dict) -> list[dict]:
    return [
        {"role": "system", "content": QA_SYSTEM},
        note,
        {"role": "user", "content": f"参考资料：\n\n{format_context(hits)}\n\n问题：{question}"},
    ]


def _select(messages: list[dict], verified: list[str]) -> dict:
    if not verified:
        return {"mode": "no_whitelist", "selected": [], "rejected": []}
    try:
        resp = _llm.chat.completions.create(
            model=config.AGENT_MODEL,
            messages=messages,
            tools=[citation_tool_schema(verified)],
            temperature=0,
            tool_choice={"type": "function", "function": {"name": SELECT_CITATIONS_TOOL}},
        )
        msg = resp.choices[0].message
        raw = msg.tool_calls[0].function.arguments if msg.tool_calls else "{}"
        parsed = parse_citation_selection(raw, verified)
        return {"mode": "closed_set_tool", **parsed}
    except Exception as e:  # noqa: BLE001
        return {"mode": "fallback", "selected": verified, "rejected": [], "error": type(e).__name__}


def _count_guard_hits(hits: list[dict], rule: str) -> int:
    return sum(1 for h in hits if h.get("rule") == rule)


def _article_unverified(text: str, allowed: set[str]) -> int:
    """只数「条号未核验」，不含已废止法规等其它规则。"""
    _, hits = guard_text(text or "", allowed_articles=allowed)
    return _count_guard_hits(hits, "条号未核验")


def run_item(item: dict) -> dict:
    question = item["question"]
    hits, _plan = search_multi(question, top_k=6)
    verified = sorted({str(h["article_no"]) for h in hits if h.get("article_no")})
    context = format_context(hits)
    # 金额池：用户原话 ∪ 检索命中的条文原文（没有计算器，不额外造数）
    pool = set()
    from src.output_guard import amounts_in
    pool |= amounts_in(question) | amounts_in(context)

    # ---------- before：自由生成 + 事后清洗 ----------
    raw_before = _result_text(_llm.chat.completions.create(
        model=config.AGENT_MODEL,
        messages=_base_messages(question, hits, _whitelist_note(verified)),
        temperature=0,
        max_tokens=900,
    ))
    fixed_before, hits_before = guard_text(
        raw_before, allowed_amounts=pool, allowed_articles=set(verified)
    )
    before_article_hits = _count_guard_hits(hits_before, "条号未核验")
    before_amount_hits = _count_guard_hits(hits_before, "金额无出处")
    # 清洗后再查一遍：最终回答里还剩多少未核验条号
    final_before = _article_unverified(fixed_before, set(verified))

    # ---------- after：闭集选择 + 生成期短语抑制 ----------
    selection = _select(
        _base_messages(question, hits, _whitelist_note(verified)), verified
    )
    selected = selection.get("selected") or []
    # 正文允许的仍是「工具返回的完整闭集」；selected 只是模型的引用计划
    allowed = verified
    raw_after = _result_text(_llm.chat.completions.create(
        model=config.AGENT_MODEL,
        messages=_base_messages(question, hits, _whitelist_note(allowed, selected)),
        temperature=0,
        max_tokens=900,
    ))
    cfilter = StreamingConstraintFilter(set(allowed), pool)
    pieces = []
    step = 8  # 模拟真实流式分块，验证跨块判断
    for i in range(0, len(raw_after), step):
        pieces.append(cfilter.feed(raw_after[i:i + step]))
    pieces.append(cfilter.flush())
    filtered_after = "".join(pieces)
    gen = cfilter.summary()
    final_after = _article_unverified(filtered_after, set(verified))

    return {
        "id": item["id"],
        "question": question,
        "verified_articles": verified,
        "selection": selection,
        "selected_articles": selected,
        "allowed_after": allowed,
        "before": {
            "raw": raw_before,
            "raw_out_of_whitelist": before_article_hits,
            "posthoc_article_rewrites": before_article_hits,
            "posthoc_amount_rewrites": before_amount_hits,
            "posthoc_rewrites": before_article_hits + before_amount_hits,
            "final_unverified": final_before,
        },
        "after": {
            "raw": raw_after,
            "generation_suppressed_articles": gen["suppressed_articles"],
            "generation_suppressed_amounts": gen["suppressed_amounts"],
            "posthoc_article_rewrites": 0,
            "posthoc_amount_rewrites": 0,
            "posthoc_rewrites": 0,
            "final_unverified": final_after,
            "filtered": filtered_after,
        },
    }


def summarize(records: list[dict]) -> dict:
    n = len(records)
    if not n:
        return {"n": 0}

    def total(arm: str, key: str) -> int:
        return sum(int(r[arm].get(key) or 0) for r in records)

    selected_used = sum(
        1 for r in records if r["selection"].get("mode") == "closed_set_tool" and r["selection"].get("selected")
    )
    return {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "n": n,
        "before": {
            "raw_out_of_whitelist": total("before", "raw_out_of_whitelist"),
            "posthoc_article_rewrites": total("before", "posthoc_article_rewrites"),
            "posthoc_amount_rewrites": total("before", "posthoc_amount_rewrites"),
            "posthoc_rewrites": total("before", "posthoc_rewrites"),
            "final_unverified": total("before", "final_unverified"),
        },
        "after": {
            "generation_suppressed_articles": total("after", "generation_suppressed_articles"),
            "generation_suppressed_amounts": total("after", "generation_suppressed_amounts"),
            "posthoc_rewrites": total("after", "posthoc_rewrites"),
            "final_unverified": total("after", "final_unverified"),
            "selection_used_rate": round(selected_used / n, 4) if n else None,
            "selection_empty": sum(1 for r in records if not r["selection"].get("selected")),
            "selection_rejected": sum(len(r["selection"].get("rejected") or []) for r in records),
        },
        "constraint_note": (
            "after 的条号约束 = select_citations 工具参数 enum（真约束，协议层）；"
            "正文抑制 = 短语级流式抑制（等效实现，不是 logit mask / constrained decoding）。"
        ),
    }


def offline_replay() -> int:
    if not OUT_PATH.exists():
        print(f"[offline] 找不到 {OUT_PATH}，先在线跑一次")
        return 1
    data = json.loads(OUT_PATH.read_text(encoding="utf-8"))
    mismatches = []
    corrected = 0
    for r in data["records"]:
        verified = set(r["verified_articles"])
        # 回放不需要金额池：条号抑制与最终未核验都可确定性复算
        cfilter = StreamingConstraintFilter(verified, None)
        for i in range(0, len(r["after"]["raw"]), 8):
            cfilter.feed(r["after"]["raw"][i:i + 8])
        cfilter.flush()
        gen = cfilter.summary()
        if gen["suppressed_articles"] != r["after"]["generation_suppressed_articles"]:
            mismatches.append(r["id"])
        final_after = _article_unverified(r["after"]["filtered"], verified)
        fixed_before, _ = guard_text(r["before"]["raw"], allowed_articles=verified)
        final_before = _article_unverified(fixed_before, verified)
        # before 的金额池没有落盘，但条号事后清洗是确定性的，重算后应为 0
        if r["after"]["final_unverified"] != final_after:
            corrected += 1
        r["before"]["final_unverified"] = final_before
        r["after"]["final_unverified"] = final_after

    summary = summarize(data["records"])
    OUT_PATH.write_text(
        json.dumps({**summary, "records": data["records"]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[offline] 回放 {len(data['records'])} 条；条号抑制复算一致：{not mismatches}；"
          f"最终未核验口径修正 {corrected} 条")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not mismatches else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--workers", type=int, default=4, help="并发题数（每条内部仍串行 3 次调用）")
    args = ap.parse_args()

    if args.offline:
        return offline_replay()

    items = load_items()
    done: dict[str, dict] = {}
    if JSONL_PATH.exists():
        for line in JSONL_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done[rec["id"]] = rec
    if args.resume:
        items = [i for i in items if i["id"] not in done]
    if args.limit:
        items = items[: args.limit]

    print(f"题量 {len(items)}（before + after 各一次生成 + 一次闭集选择，并发 {args.workers}）")

    def work(pair):
        n, item = pair
        t0 = time.time()
        try:
            rec = run_item(item)
        except Exception as e:  # noqa: BLE001
            rec = {"id": item["id"], "question": item["question"], "error": f"{type(e).__name__}: {e}"}
        return n, rec, int((time.time() - t0) * 1000)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for n, rec, ms in pool.map(work, list(enumerate(items, 1))):
            done[rec["id"]] = rec
            with open(JSONL_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if "error" in rec:
                print(f"[{n:02d}/{len(items)}] {rec['id']} ERROR {rec['error']}")
            else:
                print(f"[{n:02d}/{len(items)}] {rec['id']} "
                      f"before 条号改写 {rec['before']['posthoc_article_rewrites']} / "
                      f"after 生成期抑制 {rec['after']['generation_suppressed_articles']} "
                      f"({ms}ms)")

    records = [done[i["id"]] for i in load_items() if i["id"] in done and "error" not in done[i["id"]]]
    summary = summarize(records)
    OUT_PATH.write_text(
        json.dumps({**summary, "records": records}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("\n===== 汇总 =====")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
