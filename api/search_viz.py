"""检索过程可视化：只读外露检索中间结果，不改变检索行为。

给前端的五项信息：
  1. 改写前后的 query（口语扩展 / 重排视角 / 模型改写分支）
  2. 每条命中的「哪一层召回命中」（混合 RRF 名次、BM25 名次）与重排得分
  3. 命中片段里与问题词重合的位置（前端据此高亮）
  4. 意图拆分结果（多争议点题会把子查询摊开）
  5. 类案（独立索引检索，见 src/case_index.py），带来源等级与可回溯 URL

实现约束：法条部分全部复用 src/retrieve 的现成函数（expand / rerank_text /
rewrite_queries / _rank_one / _load / search_multi），只读调用，不改其逻辑；
类案走独立索引，不与法条混排。
"""
from __future__ import annotations

import jieba
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src import retrieve as R
from src.case_index import search_cases

router = APIRouter(tags=["search"])

# 问题里的功能词，参与高亮会把整句都标黄，没有信息量
_STOP = {"什么", "怎么", "如何", "可以", "是否", "多少", "多久", "能不能", "有没有", "请问", "我们", "他们"}


class SearchVizRequest(BaseModel):
    question: str
    top_k: int = 6


def _terms(question: str) -> list[str]:
    out: list[str] = []
    for t in jieba.lcut(question or ""):
        t = t.strip()
        if len(t) < 2 or t in _STOP or t in out:
            continue
        out.append(t)
    return out


def _spans(text: str, terms: list[str]) -> list[list[int]]:
    """把命中词在原文里的位置合并成不重叠区间，前端直接 <mark> 渲染。"""
    raw: list[tuple[int, int]] = []
    for t in terms:
        start = 0
        while True:
            i = text.find(t, start)
            if i < 0:
                break
            raw.append((i, i + len(t)))
            start = i + len(t)
    if not raw:
        return []
    raw.sort()
    merged = [list(raw[0])]
    for a, b in raw[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


@router.post("/api/search/viz")
def search_viz(req: SearchVizRequest):
    """返回一次生产检索的完整中间态，供前端剖析展示。"""
    q = (req.question or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")

    chunks = R._load()["chunks"]
    hits, plan = R.search_multi(q, top_k=req.top_k)

    # 混合层名次（只读复算，与 _recall 内部同一套权重）
    fused, bm_idx = R._rank_one(R.expand(q), R._load(), 20)
    fused_order = sorted(fused, key=lambda x: -fused[x])
    fused_rank = {i: n + 1 for n, i in enumerate(fused_order)}
    bm_rank = {i: n + 1 for n, i in enumerate(bm_idx)}

    index_of = {(c["law_name"], c["article_no"]): i for i, c in enumerate(chunks)}
    terms = _terms(q)

    items = []
    for pos, h in enumerate(hits, 1):
        i = index_of.get((h["law_name"], h["article_no"]))
        text = h.get("text", "")
        items.append({
            "rank": pos,
            "law_name": h["law_name"],
            "article_no": h["article_no"],
            "text": text,
            "score": h.get("score"),
            "via": h.get("via", ""),
            "match_reason": h.get("match_reason", ""),
            "fused_rank": fused_rank.get(i) if i is not None else None,
            "bm25_rank": bm_rank.get(i) if i is not None else None,
            "vector_only": bool(i is not None and bm_rank.get(i) is None),
            "spans": _spans(text, terms),
        })

    # 类案：独立索引，检索失败不影响法条结果展示
    try:
        cases = search_cases(q, top_k=3)
    except Exception as e:  # noqa: BLE001
        print(f"[search_viz] 类案检索失败：{e}")
        cases = []

    return {
        "question": q,
        "terms": terms,
        "query": {
            "original": q,
            "expanded": R.expand(q),
            "rerank_view": R.rerank_text(q),
            "rewrites": R.rewrite_queries(q),
            "covered_by_dict": R._covered(q),
            "intents": plan.intents,
            "multi": plan.multi,
            "sub_queries": list(plan.queries),
        },
        "hits": items,
        "hit_count": len(items),
        "cases": cases,
        "case_count": len(cases),
        "bm25_only_available": True,
    }
