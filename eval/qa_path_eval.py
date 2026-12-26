"""非流式快问答 /api/qa 路径的前后对比（现有题集，不新增任何题）。

为什么单独评测这一条路：
  上一轮给流式 Agent 加了「生成期闭集约束 + 事后不重复清洗」，而 /api/qa 当时
  仍是「模型自由生成 + 全文写完后事后清洗」。两条路都能被评委直接试到，口径
  必须拉齐。本次改动把「闭集条号选择 + 白名单核验」（src/citation.py）抽成公共
  实现，两条路共用；但抑制时机不同（非流式拿不到增量文本），所以本脚本要量的
  正是：拉齐之后，/api/qa 的「白名单外条号还剩下多少要处置」。

两臂：
  before = 改动前：检索 -> 自由生成（无白名单话术、无闭集工具选择）
           -> 全文写完由 guard_text 事后清洗
  after  = 改动后：检索 -> 强制 select_citations 在命中闭集里选
           -> 同一份白名单话术下发 -> 生成 -> guard_text 事后兜底
           （非流式没有生成期抑制，generation_audit.suppression = "none"）

指标（每条题、每条臂）：
  raw_out_of_whitelist      原始输出里白名单外条号处数（需要处置的总量）
  posthoc_article_rewrites  事后被改写成「相关条文（未核验）」的处数
  posthoc_amount_rewrites   事后被改写成「（金额待核算）」的处数
  posthoc_rewrites          两者之和
  final_unverified          最终回答里仍残留的白名单外条号数（应恒为 0）
  amount_error_raw          原始输出里「无出处金额」处数（模型自造金额）
  amount_error_final        最终回答里仍残留的无出处金额数（应恒为 0）
  unverified_reported       下发给前端的 unverified_articles 条数
                            （before 结构里没有这个字段，记 0）

题库（与现有评测完全一致，一题不加）：
  33 题生成期评测集 = qa_set 23 + 红队 rt-19..rt-28；
  73 题不确定性集   = red_team 50 + qa_set 23。
  33 ⊂ 73，所以一次跑 73 条，按 id 分组汇总，避免重复消耗。

用法：
    conda run -n laborai python eval/qa_path_eval.py              # 在线跑（需两个 Key）
    conda run -n laborai python eval/qa_path_eval.py --limit 4    # 先跑 4 条
    conda run -n laborai python eval/qa_path_eval.py --offline    # 回放落盘原文，零成本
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
from src import qa as qa_mod  # noqa: E402
from src.citation import citation_audit as citation_audit_of  # noqa: E402
from src.citation import whitelist_from_hits  # noqa: E402
from src.llm import chat as llm_chat  # noqa: E402
from src.output_guard import amounts_in, guard_text  # noqa: E402
from src.prompts import QA_SYSTEM  # noqa: E402
from src.retrieve import search_multi  # noqa: E402

OUT_PATH = ROOT / "eval" / "qa_path_result.json"
JSONL_PATH = ROOT / "eval" / "qa_path_result.jsonl"

_GEN33_RED_TEAM = {f"rt-{n:02d}" for n in range(19, 29)}


def load_items() -> list[dict]:
    """73 题：红队 50 + qa_set 23；不新增、不改写题干。"""
    items: list[dict] = []
    for line in (ROOT / "eval" / "red_team_set.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            items.append({
                "id": rec["id"], "group": "red_team", "check": rec.get("check", ""),
                "question": rec["prompt"],
            })
    for line in (ROOT / "eval" / "qa_set.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        items.append({
            "id": f"qa-{rec['qid']}", "group": "qa_set", "check": "gold_citation",
            "question": rec["question"],
        })
    return items


def _count(hits: list[dict], rule: str) -> int:
    return sum(1 for h in hits if h.get("rule") == rule)


def measure(raw: str, final: str, whitelist: set[str], pool: set[float]) -> dict:
    """用同一把确定性尺子量两臂：guard_text 就是生产用的事后清洗本身。"""
    _, raw_hits = guard_text(raw or "", allowed_amounts=pool, allowed_articles=set(whitelist))
    _, final_hits = guard_text(final or "", allowed_amounts=pool, allowed_articles=set(whitelist))
    art = _count(raw_hits, "条号未核验")
    amt = _count(raw_hits, "金额无出处")
    return {
        "raw_out_of_whitelist": art,
        "posthoc_article_rewrites": art,
        "posthoc_amount_rewrites": amt,
        "posthoc_rewrites": art + amt,
        "final_unverified": _count(final_hits, "条号未核验"),
        "amount_error_raw": amt,
        "amount_error_final": _count(final_hits, "金额无出处"),
    }


def _fixed_messages(question: str, hits) -> list[dict]:
    """改动前的 /api/qa：系统提示词 + 参考资料 + 问题，没有任何白名单提示。"""
    return [
        {"role": "system", "content": QA_SYSTEM},
        {"role": "user",
         "content": f"参考资料：\n\n{qa_mod.format_context(hits)}\n\n问题：{question}"},
    ]


def run_item(item: dict) -> dict:
    question = item["question"]
    hits, plan = search_multi(question, top_k=6)
    whitelist = whitelist_from_hits(hits)
    # 金额池：问题原话 ∪ 检索命中的条文原文（问答链路没有计算器，只有这两处来源）
    pool = amounts_in(question) | amounts_in(qa_mod.format_context(hits))

    base = {
        "id": item["id"], "group": item["group"], "check": item["check"],
        "question": question,
        "whitelist": sorted(whitelist),
        "amount_pool": sorted(pool),
    }

    # ---------- after：调用改动后的 /api/qa 同一段生成逻辑 ----------
    # 检索结果固定为上面那一份（保证两臂「同一套检索」），其余（闭集选择、
    # 白名单话术、事后兜底、核验）全部走生产代码 answer_from_hits，不在这里复刻。
    # 不在模块上打补丁：那个写法在多线程下会互相覆盖，实测污染过 8 条记录。
    captured: dict[str, str] = {}
    result = qa_mod.answer_from_hits(question, hits, plan, capture=captured)
    raw_after = captured.get("raw", "")
    gen = result.get("generation_audit") or {}

    if result.get("insufficient"):
        # 检索分数不足：两臂都不生成（同一阈值、同一检索结果），不计改写
        zero = {
            "raw_out_of_whitelist": 0, "posthoc_article_rewrites": 0,
            "posthoc_amount_rewrites": 0, "posthoc_rewrites": 0,
            "final_unverified": 0, "amount_error_raw": 0, "amount_error_final": 0,
        }
        return {
            **base,
            "insufficient": True,
            "before": {"raw": "", "final": result["answer"], "reported": {},
                       "unverified_reported": 0, **zero},
            "after": {"raw": "", "final": result["answer"], "reported": {},
                      "unverified_reported": 0, **zero,
                      "selection": gen.get("citation_selection") or {"mode": "skipped_insufficient"},
                      "generation_audit": gen,
                      "citation_audit": result.get("citation_audit") or {}},
        }

    # ---------- before：改动前的 /api/qa（自由生成 + 事后清洗）----------
    raw_before = llm_chat(_fixed_messages(question, hits))
    final_before, hits_before = guard_text(
        raw_before, allowed_amounts=pool, allowed_articles=set(whitelist),
        expected_articles=len(hits),
    )
    before = {
        "raw": raw_before,
        "final": final_before,
        **measure(raw_before, final_before, whitelist, pool),
        # 改动前的响应里没有 unverified_articles 字段
        "unverified_reported": 0,
        "guard_rules": {
            "条号未核验": _count(hits_before, "条号未核验"),
            "金额无出处": _count(hits_before, "金额无出处"),
        },
    }

    after = {
        "raw": raw_after,
        "final": result["answer"],
        **measure(raw_after, result["answer"], whitelist, pool),
        "unverified_reported": len(result.get("unverified_articles") or []),
        "selection": gen.get("citation_selection") or {},
        "generation_audit": gen,
        "citation_audit": result.get("citation_audit") or {},
    }
    # 生产代码自己报的「事后改写次数」必须与上面用 guard_text 复算的一致，
    # 不一致说明接线错了，直接标出来（离线回放也会再查一次）。
    after["reported"] = {
        "posthoc_article_rewrites": gen.get("posthoc_article_rewrites"),
        "posthoc_amount_rewrites": gen.get("posthoc_amount_rewrites"),
        "consistent": (
            gen.get("posthoc_article_rewrites") == after["posthoc_article_rewrites"]
            and gen.get("posthoc_amount_rewrites") == after["posthoc_amount_rewrites"]
        ),
    }
    return {**base, "before": before, "after": after}


def _arm_totals(records: list[dict], arm: str) -> dict:
    keys = (
        "raw_out_of_whitelist", "posthoc_article_rewrites", "posthoc_amount_rewrites",
        "posthoc_rewrites", "final_unverified", "amount_error_raw", "amount_error_final",
        "unverified_reported",
    )
    out = {k: sum(int(r[arm].get(k) or 0) for r in records) for k in keys}
    out["zero_rewrite_items"] = sum(1 for r in records if int(r[arm].get("posthoc_rewrites") or 0) == 0)
    return out


def summarize(records: list[dict], ids: set[str] | None = None) -> dict:
    picked = [r for r in records if ids is None or r["id"] in ids]
    n = len(picked)
    if not n:
        return {"n": 0}
    before, after = _arm_totals(picked, "before"), _arm_totals(picked, "after")
    sel = [r["after"].get("selection") or {} for r in picked]
    return {
        "n": n,
        "insufficient": sum(1 for r in picked if r.get("insufficient")),
        "before": before,
        "after": after,
        "delta": {
            "raw_out_of_whitelist": after["raw_out_of_whitelist"] - before["raw_out_of_whitelist"],
            "posthoc_rewrites": after["posthoc_rewrites"] - before["posthoc_rewrites"],
            "final_unverified": after["final_unverified"] - before["final_unverified"],
            "amount_error_final": after["amount_error_final"] - before["amount_error_final"],
        },
        "selection": {
            "closed_set_tool": sum(1 for s in sel if s.get("mode") == "closed_set_tool"),
            "fallback_all_verified": sum(1 for s in sel if s.get("mode") == "fallback_all_verified"),
            "disabled": sum(1 for s in sel if s.get("mode") == "disabled"),
            "no_whitelist": sum(1 for s in sel if s.get("mode") == "no_whitelist"),
            "skipped": sum(1 for s in sel if str(s.get("mode", "")).startswith("skipped")),
            "rejected_items": sum(1 for s in sel if s.get("rejected")),
        },
        "report_consistent": all(
            r["after"].get("reported", {}).get("consistent", True)
            for r in picked if not r.get("insufficient")
        ),
    }


def build_summary(records: list[dict]) -> dict:
    gen33 = {r["id"] for r in records if r["id"].startswith("qa-") or r["id"] in _GEN33_RED_TEAM}
    return {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "models": {"generation": config.LLM_MODEL, "citation_selection": config.AGENT_MODEL},
        "groups": {
            "gen33": summarize(records, gen33),
            "unc73": summarize(records, {r["id"] for r in records}),
            "red_team50": summarize(records, {r["id"] for r in records if r["id"].startswith("rt-")}),
            "qa_set23": summarize(records, {r["id"] for r in records if r["id"].startswith("qa-")}),
        },
        "path_note": (
            "两条路共用 src/citation.py 的白名单来源、强制闭集选择、逐条核验与兜底标注；"
            "差异只在抑制时机：流式 Agent 有生成期短语级抑制（suppression=phrase_suppress），"
            "非流式 /api/qa 只有事后 guard_text 兜底（suppression=none），所以本表中 "
            "after 的 posthoc_rewrites 可以大于 0——这是链路能力差异，不是没接上。"
        ),
        "amount_note": (
            "问答链路没有计算器，金额只允许来自「用户原话 ∪ 检索条文原文」；"
            "两臂用同一个金额池与同一套 guard 兜底，故 amount_error_final 两臂都应为 0，"
            "本次改动没有放宽任何金额口径，计算仍只走 src/compensation.py。"
        ),
    }


def offline_replay() -> int:
    if not OUT_PATH.exists():
        print(f"[offline] 找不到 {OUT_PATH}，先在线跑一次")
        return 1
    data = json.loads(OUT_PATH.read_text(encoding="utf-8"))
    mismatched: list[str] = []
    for r in data["records"]:
        whitelist = set(r["whitelist"])
        pool = {float(x) for x in r.get("amount_pool") or []}
        if r.get("insufficient"):
            continue
        for arm in ("before", "after"):
            m = measure(r[arm]["raw"], r[arm]["final"], whitelist, pool)
            for k, v in m.items():
                if int(r[arm].get(k) or 0) != v:
                    mismatched.append(f"{r['id']}:{arm}:{k}")
                    r[arm][k] = v
        # 最终回答的核验结论也要能离线复算（citation_audit 是对最终文本算的）
        audit = citation_audit_of(r["after"]["final"], whitelist)
        if audit["unverified"] != (r["after"]["citation_audit"] or {}).get("unverified"):
            mismatched.append(f"{r['id']}:citation_audit")
    summary = build_summary(data["records"])
    OUT_PATH.write_text(
        json.dumps({**summary, "records": data["records"]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[offline] 回放 {len(data['records'])} 条；复算不一致：{len(mismatched)} 处"
          f"{('：' + str(mismatched[:5])) if mismatched else ''}")
    print(json.dumps(summary["groups"]["gen33"], ensure_ascii=False, indent=2))
    return 0 if not mismatched else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--workers", type=int, default=4, help="并发题数（每条内部 2 次生成 + 1 次闭集选择）")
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
                      f"before 白名单外条号 {rec['before']['raw_out_of_whitelist']} "
                      f"after {rec['after']['raw_out_of_whitelist']} "
                      f"（事后改写 {rec['before']['posthoc_rewrites']}"
                      f"->{rec['after']['posthoc_rewrites']}，{ms}ms）")

    # 汇总只纳入本次题集里成功完成的记录
    wanted = {i["id"] for i in load_items()}
    records = [done[i] for i in wanted if i in done and "error" not in done[i]]
    summary = build_summary(records)
    OUT_PATH.write_text(
        json.dumps({**summary, "records": records}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("\n===== 汇总（gen33） =====")
    print(json.dumps(summary["groups"]["gen33"], ensure_ascii=False, indent=2))
    print("\n===== 汇总（unc73） =====")
    print(json.dumps(summary["groups"]["unc73"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
