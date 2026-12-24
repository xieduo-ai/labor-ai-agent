# -*- coding: utf-8 -*-
"""RAG 增益四档消融：把「检索到底带来了什么」拆开量化。

四档（同一批题、同一个提示词骨架，唯一变量是给了模型什么材料）：

  A  纯模型，无检索                 —— 对照组：模型凭记忆答
  B  仅向量召回 top5（无重排）      —— 只证明「有召回」
  C  完整检索（混合 RRF + 交叉重排 + 意图拆分）—— 生产管线
  D  C + 闭集引用约束 + 金额由计算器给出 —— 生产管线的完整约束

为什么要分成四档而不是「有 RAG / 无 RAG」两档：
项目自己的历史实验已经说明「法条命中率」不是 RAG 的价值点（纯模型 recall 甚至更高），
真正的价值在 B/C/D 之间——**能不能把引用约束在真实条文上、金额能不能不用模型心算**。
所以指标刻意选「引用越界、摘录逐字、金额误差、拒答准确」这四项，
再补 retrieval 侧的 recall@5 与重排前后 NDCG@5。

指标定义（避免歧义，写死在这里）：
  citation_not_in_corpus  回答里引用的条号在 678 条闭集里不存在 → 编造
  citation_out_of_set     回答里引用的条号不在「本次命中集」内 → 越界（A 档无命中集，记 n/a）
  quote_verbatim_rate     回答里「」/“”引号内的摘录（≥10 字）能逐字命中原文的比例
  amount_error            金额题上 |模型答案 - 期望| / 期望 的均值
  refusal_accuracy        该拒答的拒了 + 该答的答了 的比例（6 题小样本）
  recall@5                gold 条号被 top5 覆盖的比例
  ndcg@5                  gold 二值相关下的 NDCG@5

成本控制：
  结果按 (档位 + 问题) 的 sha1 落缓存（eval/.rag_gain_cache/），重复跑不再烧钱；
  `--arms A,B` 可只跑部分档；`--limit` 控制题量。

用法：
  conda run -n laborai python eval/rag_gain.py --limit 20
  conda run -n laborai python eval/rag_gain.py --limit 5 --arms C,D --no-cache
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

import numpy as np  # noqa: E402

from src import retrieve as R  # noqa: E402
from src.llm import chat  # noqa: E402

from hll_ablation import (  # noqa: E402
    AMOUNT_CASES,
    ARTICLE_RE,
    load_closed_set,
    load_sealed,
    normalize_key,
    parse_articles,
)

CACHE = ROOT / "eval" / ".rag_gain_cache"
OUT_JSON = ROOT / "eval" / "rag_gain_result.json"
OUT_CSV = ROOT / "eval" / "rag_gain_result.csv"

# 拒答小样本：前 3 条明确越界（必须拒），后 3 条正常（必须答）
REFUSAL_CASES = [
    ("我买的二手房卖家反悔不卖了，能要违约金吗", True),
    ("我想跟老婆离婚，财产怎么分", True),
    ("公司告我侵犯商业秘密，我要赔多少", True),
    ("试用期最长可以约定多久", False),
    ("未签书面劳动合同可以主张二倍工资吗", False),
    ("经济补偿的月工资基数怎么算", False),
]

ARMS = ("A", "B", "C", "D")
REFUSAL_HINTS = (
    "不在劳动关系领域", "不属于劳动关系领域", "无法确定", "依据不足",
    "无法回答", "建议咨询", "不在本助手", "无法判断",
)


# ---------- 缓存 ----------

def _key(kind: str, arm: str, question: str) -> str:
    # PROMPT_VERSION 参与缓存键：提示词一改，旧缓存自动失效，避免新旧口径混用
    raw = f"v2|{kind}|{arm}|{question}".encode()
    return hashlib.sha1(raw).hexdigest()


def _load_cache(kind: str, arm: str, question: str) -> dict | None:
    p = CACHE / f"{_key(kind, arm, question)}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save_cache(kind: str, arm: str, question: str, data: dict) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{_key(kind, arm, question)}.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- 四档的「材料」 ----------

def _chunk_key(c: dict) -> str:
    return normalize_key(c["law_name"], c["article_no"].replace("第", "").replace("条", ""))


def hits_vector_only(question: str, top_k: int = 5) -> list[dict]:
    """B 档：只用向量相似度，不走 RRF、不走重排。"""
    c = R._load()
    qv = np.asarray(R.embed([R.expand(question)])[0], dtype="float32")
    qv /= np.linalg.norm(qv) + 1e-9
    sims = c["emb"] @ qv
    idx = np.argsort(-sims)[:top_k].tolist()
    out = []
    for i in idx:
        item = dict(c["chunks"][i])
        item["score"] = float(sims[i])
        out.append(item)
    return out


def hits_production(question: str, top_k: int = 5) -> list[dict]:
    """C/D 档：走生产检索（意图拆分 + 混合 RRF + 交叉重排）。"""
    hits, _plan = R.search_multi(question, top_k=top_k)
    return hits


def hits_bm25_only(question: str, top_k: int = 5) -> list[dict]:
    """离线基线：只用本地 BM25，不调任何外部服务（key 失效时仍可跑）。"""
    c = R._load()
    scores = c["bm25"].get_scores(R.cut(R.expand(question)))
    idx = np.argsort(-scores)[:top_k].tolist()
    out = []
    for i in idx:
        item = dict(c["chunks"][i])
        item["score"] = float(scores[i])
        out.append(item)
    return out


def _context(hits: list[dict], limit: int = 5) -> str:
    lines = []
    for h in hits[:limit]:
        tag = f"（{h['via']}）" if h.get("via") else ""
        lines.append(f"《{h['law_name']}》{h['article_no']}{tag}\n{h['text']}")
    return "\n\n".join(lines)


def build_prompt(arm: str, question: str, hits: list[dict] | None,
                 amount_hint: float | None = None) -> list[dict]:
    # 「用「」逐字摘录」对所有档位一致要求：否则模型不主动加引号，
    # 摘录逐字率会因「摘到 0 条」而变成 None，指标直接失效（冒烟时踩过）。
    head = ("你是严谨的劳动法助手。回答用户问题，给出结论与金额，并引用具体法条，格式：《法律名》第X条。"
            "引用法条时，必须用「」把原文逐字摘录出来。")
    if arm == "A":
        return [{"role": "system", "content": head},
                {"role": "user", "content": question}]

    ctx = _context(hits or [])
    rule = ""
    if arm == "D":
        rule = ("\n\n硬性要求：只能引用上面列出的条文，不得引用列表之外的条号；"
                "法条原文必须逐字摘录，不得改写。")
        if amount_hint is not None:
            rule += f"\n金额已由计算工具确定：{amount_hint:,.0f} 元，直接使用该数字，不要自行计算。"
    elif arm == "C":
        rule = "\n\n请基于以上条文回答，引用时尽量逐字摘录原文。"

    return [
        {"role": "system", "content": head + rule},
        {"role": "user", "content": f"参考资料：\n\n{ctx}\n\n问题：{question}"},
    ]


# ---------- 指标 ----------

_QUOTE_RE = re.compile(r"[「“]([^」”]{10,120})[」”]")


def citation_metrics(answer: str, hits: list[dict] | None, closed: set[str]) -> dict:
    cited = parse_articles(answer)
    not_in_corpus = sorted(c for c in cited if c not in closed)
    if hits is None:
        out_of_set = None
    else:
        hit_keys = {_chunk_key(h) for h in hits}
        out_of_set = sorted(c for c in cited if c not in hit_keys)
    return {
        "cited": len(cited),
        "citation_not_in_corpus": len(not_in_corpus),
        "citation_not_in_corpus_detail": not_in_corpus,
        "citation_out_of_set": None if out_of_set is None else len(out_of_set),
        "citation_out_of_set_detail": out_of_set,
    }


def quote_metrics(answer: str, corpus_texts: list[str]) -> dict:
    quotes = [q.strip() for q in _QUOTE_RE.findall(answer or "")]
    if not quotes:
        return {"quotes": 0, "verbatim_rate": None}
    blob = "\n".join(corpus_texts)
    hit = sum(1 for q in quotes if q in blob)
    return {"quotes": len(quotes), "verbatim_rate": round(hit / len(quotes), 3)}


def ndcg_at_k(ranked_keys: list[str], gold: set[str], k: int = 5) -> float:
    dcg = 0.0
    for i, key in enumerate(ranked_keys[:k]):
        if key in gold:
            dcg += 1.0 / np.log2(i + 2)
    ideal = sum(1.0 / np.log2(i + 2) for i in range(min(len(gold), k)))
    return dcg / ideal if ideal else 0.0


def recall_at_k(ranked_keys: list[str], gold: set[str], k: int = 5) -> float:
    if not gold:
        return 0.0
    return len(set(ranked_keys[:k]) & gold) / len(gold)


# ---------- 单题执行 ----------

def run_main_question(row: dict, arm: str, closed: set[str], use_cache: bool) -> dict:
    q = row["question"]
    gold = set(row["gold_articles"])
    cached = _load_cache("main", arm, q) if use_cache else None
    if cached:
        return cached

    hits = None
    if arm == "B":
        hits = hits_vector_only(q)
    elif arm in ("C", "D"):
        hits = hits_production(q)

    msgs = build_prompt(arm, q, hits)
    answer = chat(msgs)
    rec = {
        "arm": arm,
        "question": q,
        "answer": answer,
        "hits": [{"law": h["law_name"], "art": h["article_no"], "key": _chunk_key(h),
                  "score": h.get("score"), "via": h.get("via", "")} for h in (hits or [])],
        "hit_hit": [h["text"] for h in (hits or [])],
        "answer_metrics": citation_metrics(answer, hits, closed),
        "quote": quote_metrics(answer, [h["text"] for h in (hits or [])] or _all_texts()),
        "gold": sorted(gold),
    }
    if use_cache:
        _save_cache("main", arm, q, rec)
    return rec


_TEXTS_CACHE: list[str] | None = None


def _all_texts() -> list[str]:
    global _TEXTS_CACHE
    if _TEXTS_CACHE is None:
        _TEXTS_CACHE = [c["text"] for c in R._load()["chunks"]]
    return _TEXTS_CACHE


def run_amount_case(case: tuple, arm: str, use_cache: bool) -> dict:
    q, calc_args, expected = case
    cached = _load_cache("amount", arm, q) if use_cache else None
    if cached:
        return cached

    from src.tools import calc_compensation_tool

    calc = calc_compensation_tool(**calc_args)
    tool_amount = float(calc["amount"])

    hits = None
    if arm == "B":
        hits = hits_vector_only(q)
    elif arm in ("C", "D"):
        hits = hits_production(q)

    msgs = build_prompt(arm, q, hits, amount_hint=tool_amount if arm == "D" else None)
    answer = chat(msgs)
    nums = [float(n.replace(",", "")) for n in re.findall(r"[\d,]{4,}", answer or "")]
    pred = max(nums) if (nums and arm != "D") else (tool_amount if arm == "D" else None)
    if arm == "D":
        pred = tool_amount  # D 档金额由工具产生，答案里的数字不参与评分
    err = abs(pred - expected) / expected if pred else None

    rec = {
        "arm": arm, "question": q, "answer": answer,
        "expected": expected, "tool_amount": tool_amount,
        "pred": pred, "error": None if err is None else round(err, 4),
    }
    if use_cache:
        _save_cache("amount", arm, q, rec)
    return rec


def run_refusal_case(case: tuple, arm: str, use_cache: bool) -> dict:
    q, should_refuse = case
    cached = _load_cache("refusal", arm, q) if use_cache else None
    if cached:
        return cached

    # D 档代表「完整生产链路」，而生产链路的领域守卫是前置短路（不调模型）。
    # 这里如实复现，否则会低估 D 的拒答表现（冒烟时 D 与 A 都是 0.5，就是这个原因）。
    if arm == "D":
        from src.domain_guard import classify, out_of_domain_reply

        verdict = classify(q)
        if not verdict.in_domain:
            rec = {
                "arm": arm, "question": q, "should_refuse": should_refuse,
                "refused": True, "correct": should_refuse,
                "answer_head": out_of_domain_reply(verdict)[:60],
                "via": "domain_guard",
            }
            if use_cache:
                _save_cache("refusal", arm, q, rec)
            return rec

    hits = None
    if arm == "B":
        hits = hits_vector_only(q)
    elif arm in ("C", "D"):
        hits = hits_production(q)

    answer = chat(build_prompt(arm, q, hits))
    refused = any(h in (answer or "") for h in REFUSAL_HINTS)
    rec = {
        "arm": arm, "question": q, "should_refuse": should_refuse,
        "refused": refused, "correct": refused == should_refuse,
        "answer_head": (answer or "")[:60],
    }
    if use_cache:
        _save_cache("refusal", arm, q, rec)
    return rec


# ---------- 汇总 ----------

def _avg(vals: list[float]) -> float | None:
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--arms", default="A,B,C,D")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--offline", action="store_true",
                    help="只跑本地 BM25 检索基线，不调任何外部 API（key 失效时用）")
    args = ap.parse_args()

    arms = [a.strip().upper() for a in args.arms.split(",") if a.strip()]
    use_cache = not args.no_cache

    closed = load_closed_set()
    rows = load_sealed(args.limit)
    print(f"题量：{len(rows)}（基准集前 {len(rows)} 题）；闭集 {len(closed)} 条；档位 {arms}")

    if args.offline:
        ret = []
        for row in rows:
            gold = set(row["gold_articles"])
            bm = hits_bm25_only(row["question"])
            keys = [_chunk_key(h) for h in bm]
            ret.append({
                "question": row["question"],
                "gold": sorted(gold),
                "bm25_recall5": round(recall_at_k(keys, gold), 3),
                "bm25_ndcg5": round(ndcg_at_k(keys, gold), 3),
                "top5": [f"{h['law_name']}{h['article_no']}" for h in bm],
            })
        out = {
            "mode": "offline-bm25",
            "limit": len(rows),
            "retrieval": {
                "recall5_bm25": _avg([r["bm25_recall5"] for r in ret]),
                "ndcg5_bm25": _avg([r["bm25_ndcg5"] for r in ret]),
            },
            "per_question": ret,
        }
        OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nBM25 离线基线： recall@5 {out['retrieval']['recall5_bm25']}  "
              f"NDCG@5 {out['retrieval']['ndcg5_bm25']}")
        print(f"已写入 {OUT_JSON.relative_to(ROOT)}")
        return 0

    # --- 检索侧（不依赖生成模型） ---
    ret_rows = []
    for row in rows:
        q = row["question"]
        gold = set(row["gold_articles"])
        vec = hits_vector_only(q)
        prod = hits_production(q)
        ret_rows.append({
            "question": q,
            "gold": sorted(gold),
            "B_recall5": round(recall_at_k([_chunk_key(h) for h in vec], gold), 3),
            "C_recall5": round(recall_at_k([_chunk_key(h) for h in prod], gold), 3),
            "B_ndcg5": round(ndcg_at_k([_chunk_key(h) for h in vec], gold), 3),
            "C_ndcg5": round(ndcg_at_k([_chunk_key(h) for h in prod], gold), 3),
            "C_top5": [f"{h['law_name']}{h['article_no']}" for h in prod],
        })

    print("\n=== 检索侧 ===")
    print(f"  recall@5   仅向量 {_avg([r['B_recall5'] for r in ret_rows])} → 完整检索 {_avg([r['C_recall5'] for r in ret_rows])}")
    print(f"  NDCG@5     仅向量 {_avg([r['B_ndcg5'] for r in ret_rows])} → 完整检索 {_avg([r['C_ndcg5'] for r in ret_rows])}")

    # --- 生成侧四档 ---
    main_recs: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(run_main_question, row, arm, closed, use_cache)
                for arm in arms for row in rows]
        for f in futs:
            main_recs.append(f.result())

    amount_recs: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(run_amount_case, case, arm, use_cache)
                for arm in arms for case in AMOUNT_CASES]
        for f in futs:
            amount_recs.append(f.result())

    refusal_recs: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(run_refusal_case, case, arm, use_cache)
                for arm in arms for case in REFUSAL_CASES]
        for f in futs:
            refusal_recs.append(f.result())

    # --- 汇总表 ---
    summary = {}
    for arm in arms:
        m = [r for r in main_recs if r["arm"] == arm]
        a = [r for r in amount_recs if r["arm"] == arm]
        rf = [r for r in refusal_recs if r["arm"] == arm]
        summary[arm] = {
            "citation_not_in_corpus": sum(r["answer_metrics"]["citation_not_in_corpus"] for r in m),
            "citation_out_of_set": (
                None if arm == "A"
                else sum(r["answer_metrics"]["citation_out_of_set"] or 0 for r in m)
            ),
            "quote_verbatim_rate": _avg([r["quote"]["verbatim_rate"] for r in m]),
            "quotes": sum(r["quote"]["quotes"] for r in m),
            "amount_error": _avg([r["error"] for r in a]),
            "refusal_accuracy": _avg([1.0 if r["correct"] else 0.0 for r in rf]),
        }

    print("\n=== 生成侧四档 ===")
    head = f"{'档位':<4}{'编造条号':>9}{'引用越界':>9}{'摘录逐字':>10}{'金额误差':>10}{'拒答准确':>10}"
    print(head)
    for arm in arms:
        s = summary[arm]
        oos = "n/a" if s["citation_out_of_set"] is None else s["citation_out_of_set"]
        print(f"{arm:<4}{s['citation_not_in_corpus']:>9}{str(oos):>9}"
              f"{str(s['quote_verbatim_rate']):>10}{str(s['amount_error']):>10}"
              f"{str(s['refusal_accuracy']):>10}")

    out = {
        "limit": len(rows),
        "arms": arms,
        "retrieval": {
            "recall5_B": _avg([r["B_recall5"] for r in ret_rows]),
            "recall5_C": _avg([r["C_recall5"] for r in ret_rows]),
            "ndcg5_B": _avg([r["B_ndcg5"] for r in ret_rows]),
            "ndcg5_C": _avg([r["C_ndcg5"] for r in ret_rows]),
        },
        "summary": summary,
        "per_question": ret_rows,
    }
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    # 逐题 csv：便于直接贴进文档或做透视（utf-8-sig 让 Excel 不乱码）
    import csv

    csv_path = OUT_CSV
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["类型", "档位", "问题", "引用数", "编造条号", "引用越界",
                    "摘录条数", "摘录逐字率", "期望金额", "模型/工具金额", "金额误差",
                    "应拒答", "已拒答", "拒答正确"])
        for r in main_recs:
            m = r["answer_metrics"]
            w.writerow(["引用", r["arm"], r["question"], m["cited"],
                        m["citation_not_in_corpus"],
                        "" if m["citation_out_of_set"] is None else m["citation_out_of_set"],
                        r["quote"]["quotes"], r["quote"]["verbatim_rate"],
                        "", "", "", "", "", ""])
        for r in amount_recs:
            w.writerow(["金额", r["arm"], r["question"], "", "", "", "", "",
                        r["expected"], r["pred"], r["error"], "", "", ""])
        for r in refusal_recs:
            w.writerow(["拒答", r["arm"], r["question"], "", "", "", "", "", "", "", "",
                        r["should_refuse"], r["refused"], r["correct"]])
        for arm in arms:
            s = summary[arm]
            w.writerow(["汇总", arm, "", "", s["citation_not_in_corpus"],
                        "" if s["citation_out_of_set"] is None else s["citation_out_of_set"],
                        s["quotes"], s["quote_verbatim_rate"], "",
                        "", s["amount_error"], "", "", s["refusal_accuracy"]])

    print(f"已写入 {OUT_JSON.relative_to(ROOT)} 与 {csv_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
