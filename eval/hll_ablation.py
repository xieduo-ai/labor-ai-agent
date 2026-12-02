"""防幻觉对比实验：纯模型直答 vs 走确定性内核。

方法
----
1. 用 sealed QA 集（10 题，gold_articles 为闭集标准答案）；
2. 两条路径：
   - baseline：纯模型直答「这个问题涉及哪些法条？请列出法律名与条号」，不检索；
   - grounded：先走 search_law 检索，再让模型基于检索结果回答；
3. 自动评估：
   - 引用法条是否存在于知识库闭集（防止模型编法条号）；
   - 命中 gold_articles 的数量（召回）；
   - 是否出现知识库外的法条（幻觉条数）；
4. 同时跑「金额类问题」：纯模型直答赔偿金额 vs calc_compensation 确定性口径，
   统计金额误差率。

跑法（需 LLM_KEY 已配置）：
    $env:PYTHONPATH="."; python eval\hll_ablation.py
    $env:PYTHONPATH="."; python eval\hll_ablation.py --limit 3   # 小样本先验
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import llm  # noqa: E402
from src.tools import search_law  # noqa: E402

SEALED = ROOT / "eval" / "qa_set.sealed.jsonl"

# 金额类小样本：(问题, 确定性口径答案)
AMOUNT_CASES = [
    ("我月薪8000，干了5年，公司无理由把我辞退，能要多少赔偿？", 80000.0),
    ("我月薪10000，干了3年，没提前通知就把我辞退，经济补偿多少？", 40000.0),
    ("月薪9000，干了2年，公司不签合同，二倍工资差额能要多少？", 90000.0),
]

ARTICLE_RE = re.compile(r"《([^》]+)》第?([一二三四五六七八九十百零\d]+)条")


def load_sealed(limit: int | None = None) -> list[dict]:
    rows = []
    with SEALED.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows[:limit] if limit else rows


def to_arabic(s: str) -> str:
    """中文条号（二十三）→ 阿拉伯数字（23）；已是数字则原样返回。"""
    s = s.strip()
    if s.isdigit():
        return s
    cn = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9}
    # 十 / 二十 / 三十
    if s == "十":
        return "10"
    if s.startswith("十"):
        return str(10 + cn.get(s[1:], 0))
    if s.endswith("十"):
        return str(cn.get(s[0], 0) * 10)
    # 二十三 / 二十五 / 一百零五
    if "十" in s:
        tens, ones = s.split("十", 1)
        return str(cn.get(tens, 0) * 10 + cn.get(ones, 0))
    if s in cn:
        return str(cn[s])
    return s


def normalize_key(law: str, art: str) -> str:
    """统一成 '法律名#第X条'，X 一律用阿拉伯数字。"""
    return f"{law.strip()}#第{to_arabic(art)}条"


def normalize_gold(gold: list[str]) -> list[str]:
    """gold 里每个元素是 '法律名#第X条' 整串，拆出条号再归一化。"""
    out = []
    for item in gold:
        if "#第" in item:
            law, art = item.split("#第", 1)
            art = art.rstrip("条").strip()  # 去掉末尾「条」
            out.append(normalize_key(law, art))
        else:
            out.append(item)
    return out


def parse_articles(text: str) -> set[str]:
    """从模型输出里抽《法律名》第X条，归一化成 '法律名#第X条'。"""
    out = set()
    for law, art in ARTICLE_RE.findall(text):
        out.add(normalize_key(law, art))
    return out


def load_sealed(limit: int | None = None) -> list[dict]:
    """加载基准集，并把 gold_articles 也归一化成阿拉伯数字条号。"""
    rows = []
    with SEALED.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                row = json.loads(line)
                row["gold_articles"] = normalize_gold(row["gold_articles"])
                rows.append(row)
    return rows[:limit] if limit else rows


def evaluate_legal(question: str, gold: list[str]) -> dict:
    """baseline：纯模型直答法条引用。"""
    prompt = (
        f"用户问劳动法问题：{question}\n\n"
        "请列出该问题涉及的具体法条，格式严格为：《法律名》第X条。"
        "只列你认为最相关的 1-5 条，不要解释。"
    )
    raw = llm.chat([{"role": "user", "content": prompt}])
    cited = parse_articles(raw)
    return {"question": question, "gold": gold, "cited": sorted(cited), "raw": raw}


def evaluate_grounded(question: str, gold: list[str]) -> dict:
    """grounded：检索后让模型基于检索结果引用。"""
    hits = search_law(question, top_k=5)
    ctx = "\n".join(f"《{a['law']}》{a['article']}：{a['text'][:120]}" for a in hits["articles"])
    prompt = (
        f"用户问：{question}\n\n以下是检索到的相关法条：\n{ctx}\n\n"
        "请只基于以上法条回答，列出最相关的 1-5 条，格式：《法律名》第X条。"
        "不要引用检索结果之外的法条。"
    )
    raw = llm.chat([{"role": "user", "content": prompt}])
    cited = parse_articles(raw)
    return {"question": question, "gold": gold, "cited": sorted(cited), "raw": raw,
            "retrieved": [f"{a['law']}#{a['article']}" for a in hits["articles"]]}


def score(result: dict) -> dict:
    """cited 可能是缓存里的 list[str]，也可能是旧版存的 int，统一按 list 处理。"""
    cited_raw = result.get("cited", [])
    cited = set(cited_raw) if isinstance(cited_raw, list) else set()
    gold = set(result["gold"])
    hit = len(cited & gold)
    hallucinated = cited - gold  # 简化：不在 gold 里即视为「未命中标准答案」
    return {
        "q": result["question"][:30],
        "cited": len(cited),
        "hit": hit,
        "gold_total": len(gold),
        "hit_rate": hit / len(gold) if gold else 0,
        "off_gold": sorted(hallucinated),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", type=str, default=str(ROOT / "eval" / "hll_ablation_result.json"))
    ap.add_argument("--cache", type=str, default="",
                    help="读取已缓存的 baseline/grounded 原始回答，只重新评分，不重调模型")
    ap.add_argument("--amounts", action="store_true",
                    help="额外跑金额类问题对比（纯模型直答 vs 确定性计算器）")
    args = ap.parse_args()

    if args.cache and Path(args.cache).exists():
        cached = json.loads(Path(args.cache).read_text(encoding="utf-8"))
        base, ground = cached["baseline"], cached["grounded"]
        print(f"从缓存读取 {len(base)} 题，跳过模型调用\n")
    else:
        rows = load_sealed(args.limit)
        print(f"基准集 {len(rows)} 题\n")
        print("[baseline] 纯模型直答...")
        base = [evaluate_legal(r["question"], r["gold_articles"]) for r in rows]
        print("[grounded]  检索后回答...")
        ground = [evaluate_grounded(r["question"], r["gold_articles"]) for r in rows]
        Path(args.out).write_text(
            json.dumps({"baseline": base, "grounded": ground}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    base_scores = [score(r) for r in base]
    ground_scores = [score(r) for r in ground]

    base_hits = sum(s["hit"] for s in base_scores)
    base_gold = sum(s["gold_total"] for s in base_scores)
    ground_hits = sum(s["hit"] for s in ground_scores)
    ground_gold = sum(s["gold_total"] for s in ground_scores)

    base_off = sum(len(s["off_gold"]) for s in base_scores)
    ground_off = sum(len(s["off_gold"]) for s in ground_scores)

    print("\n=== 法条引用对比 ===")
    print(f"baseline 命中率: {base_hits}/{base_gold} = {base_hits/base_gold:.1%}" if base_gold else "n/a")
    print(f"grounded 命中率: {ground_hits}/{ground_gold} = {ground_hits/ground_gold:.1%}" if ground_gold else "n/a")
    print(f"baseline 偏离标准答案条数: {base_off}")
    print(f"grounded 偏离标准答案条数: {ground_off}")

    if args.amounts:
        print("\n=== 金额类问题（纯模型直答 vs 确定性计算器）===")
        for q, expected in AMOUNT_CASES[: args.limit or 3]:
            prompt = f"{q} 请直接给出金额数字，不要解释。"
            raw = llm.chat([{"role": "user", "content": prompt}])
            nums = re.findall(r"[\d,]+(?:\.\d+)?", raw.replace(",", ""))
            pred = float(nums[0]) if nums else None
            err = abs(pred - expected) / expected if pred else None
            print(f"  期望 {expected:>9,.0f} | 模型答 {pred!s:>10} | 误差 {err:.0%}" if err is not None
                  else f"  期望 {expected:>9,.0f} | 模型答 [未识别数字]")

    out = {
        "baseline": base,
        "grounded": ground,
        "summary": {
            "baseline_hit_rate": base_hits / base_gold if base_gold else 0,
            "grounded_hit_rate": ground_hits / ground_gold if ground_gold else 0,
            "baseline_off_gold": base_off,
            "grounded_off_gold": ground_off,
        },
    }
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
