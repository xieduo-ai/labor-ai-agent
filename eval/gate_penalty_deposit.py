"""门禁测试：违约金/押金口语问题的检索 Recall@5

不依赖 pandas，只跑检索层，输出 CSV 到 stdout。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.retrieve import search_multi


def evaluate(qa_path: str, top_k: int = 5) -> tuple[int, int, list[dict]]:
    rows = [json.loads(l) for l in open(qa_path, encoding="utf-8") if l.strip()]
    hits = 0
    total = 0
    details = []
    for r in rows:
        q = r["question"]
        gold = set(r["gold_articles"])
        results = search_multi(q, top_k=top_k)
        # search_multi 返回 (hits, ...)，hits 是 list[dict]
        hits_list = results[0] if isinstance(results, tuple) else results
        got = set()
        for art in hits_list:
            got.add(f"{art['law_name']}#{art['article_no']}")
        hit = len(got & gold) > 0
        if hit:
            hits += 1
        total += 1
        details.append({
            "qid": r.get("qid", ""),
            "question": q[:30],
            "hit": hit,
            "gold": list(gold),
            "got_top1": list(got)[:1],
        })
    return hits, total, details


if __name__ == "__main__":
    for path in sys.argv[1:]:
        h, t, d = evaluate(path)
        print(f"\n=== {Path(path).name} ===")
        print(f"Recall@5: {h}/{t} = {h/t:.1%}")
        for row in d:
            if not row["hit"]:
                print(f"  MISS: {row['question']} | gold={row['gold']}")
