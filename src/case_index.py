"""类案检索：独立的案例索引，不与法条混排。

为什么单独建一套索引：
  法条是「规则」，案例是「规则怎么落到事实上」。两者的检索口径完全不同——
  法条按条号/术语精确命中，案例按「争议焦点 + 用工事实」相似度命中。
  混进同一个 BM25 语料，短条文会被长案例压住，反而两头都不准，所以分开放。

排序规则（对应「来源优先级」）：
  1. 混合召回：0.65 × 向量余弦 + 0.35 × BM25（批内归一），取候选池前 8 条；
  2. 交叉重排：用与法条检索同一套 rerank 模型给「问题 ↔ 案例要旨+事实」打分，
     低于 min_score 的直接不返回——实测纯向量分不可用于绝对门控
     （bge-m3 对中文法律文本普遍给出接近 1 的余弦，连「房东不退押金」都能命中）；
  3. 来源等级加权：指导案例 +0.04 / 典型案例 +0.02 / 地方口径 +0，
     同样相关时指导案例优先，差距明显时仍然是相关度说话。

降级：没有向量缓存或向量接口不可用时只用 BM25 召回，重排也不可用时退回
「混合分 + 必须有关键词重合」门控，并在结果里标 degraded=True，不假装有语义分。

用法：
    python -m src.case_index            # 预建缓存
    python -m src.case_index --force    # 强制重建
"""
from __future__ import annotations

import json
import pickle
import sys

import numpy as np

import config
from src.llm import embed, rerank
from src.tokenize import cut

try:  # rank_bm25 已是项目依赖；缺席时用权重 0 退化成纯向量
    from rank_bm25 import BM25Okapi
except ImportError:  # pragma: no cover
    BM25Okapi = None

CASES_JSONL = config.DATA_PROCESSED / "cases.jsonl"
EMB_PATH = config.DATA_PROCESSED / "cases_emb.npy"
BM_PATH = config.DATA_PROCESSED / "cases_bm25.pkl"

LEVEL_BOOST = {"指导案例": 0.04, "典型案例": 0.02, "地方口径": 0.0}
MIN_CASE_SCORE = 0.30   # 重排分阈值，与法条检索 MIN_RELEVANCE 同一口径
CANDIDATES = 8          # 进重排的候选数

_cache: dict = {}


def load_cases() -> list[dict]:
    """读 cases.jsonl。文件不存在就返回空列表，让上层自然降级。"""
    if not CASES_JSONL.exists():
        return []
    with open(CASES_JSONL, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _embed_text(c: dict) -> str:
    """送进向量的文本：标题 + 要旨 + 结果。事实段落太长，会稀释焦点。"""
    return f"{c['title']} {c.get('case_name','')} {c['gist']} {c['result']}"


def _bm_text(c: dict) -> str:
    """BM25 吃的文本：多带上「基本案情」，让事实描述也能被关键词命中。"""
    sec = c.get("sections") or {}
    return f"{c['title']} {c['gist']} {c['result']} {sec.get('facts', '')}"


def build(force: bool = False) -> int:
    """建向量 + BM25 缓存。返回案例条数。"""
    cases = load_cases()
    if not cases:
        print("没有 data/processed/cases.jsonl，请先运行 python tools/fetch_cases.py")
        return 0
    if EMB_PATH.exists() and BM_PATH.exists() and not force:
        print(f"类案索引已存在（{len(cases)} 条）。要重建请加 --force")
        return len(cases)

    config.sanity_check()
    vecs = embed([_embed_text(c) for c in cases])
    arr = np.asarray(vecs, dtype="float32")
    arr /= np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9
    np.save(EMB_PATH, arr)

    if BM25Okapi is not None:
        tokens = [cut(_bm_text(c)) for c in cases]
        with open(BM_PATH, "wb") as f:
            pickle.dump({"bm25": BM25Okapi(tokens), "tokens": tokens}, f)
    print(f"类案索引完成：{len(cases)} 条，向量 {arr.shape}")
    return len(cases)


def _load() -> dict:
    """惰性加载索引；缓存缺失时尝试就地构建，失败则退回纯关键词。"""
    if _cache:
        return _cache
    cases = load_cases()
    if not cases:
        _cache.update({"cases": [], "emb": None, "bm25": None, "tokens": None})
        return _cache

    emb = None
    if EMB_PATH.exists():
        try:
            arr = np.load(EMB_PATH)
            if arr.shape[0] == len(cases):
                emb = arr
        except (OSError, ValueError):
            emb = None

    bm25, tokens = None, None
    if BM_PATH.exists() and BM25Okapi is not None:
        try:
            with open(BM_PATH, "rb") as f:
                saved = pickle.load(f)
            if len(saved.get("tokens", [])) == len(cases):
                bm25, tokens = saved["bm25"], saved["tokens"]
        except (OSError, pickle.UnpicklingError, KeyError):
            bm25, tokens = None, None

    if emb is None or bm25 is None:
        try:
            build(force=True)
        except Exception as e:  # noqa: BLE001  无密钥/断网：不阻断主链路
            print(f"[case_index] 建索引失败，退回关键词检索：{e}")
        if EMB_PATH.exists():
            try:
                arr = np.load(EMB_PATH)
                emb = arr if arr.shape[0] == len(cases) else None
            except (OSError, ValueError):
                emb = None
        if BM_PATH.exists() and BM25Okapi is not None:
            try:
                with open(BM_PATH, "rb") as f:
                    saved = pickle.load(f)
                if len(saved.get("tokens", [])) == len(cases):
                    bm25, tokens = saved["bm25"], saved["tokens"]
            except (OSError, pickle.UnpicklingError, KeyError):
                pass

    _cache.update({"cases": cases, "emb": emb, "bm25": bm25, "tokens": tokens})
    return _cache


def _cosine(question: str, emb: np.ndarray) -> np.ndarray | None:
    try:
        q = np.asarray(embed([question])[0], dtype="float32")
    except Exception as e:  # noqa: BLE001  向量接口挂了就用 BM25
        print(f"[case_index] 向量召回失败，仅用关键词：{e}")
        return None
    if q.shape[0] != emb.shape[1]:
        return None
    q /= np.linalg.norm(q) + 1e-9
    return emb @ q


def search_cases(question: str, top_k: int = 3, min_score: float = MIN_CASE_SCORE) -> list[dict]:
    """按问题找最相关的类案。返回空列表表示「没有足够相近的案例」。"""
    q = (question or "").strip()
    idx = _load()
    cases = idx["cases"]
    if not q or not cases:
        return []

    n = len(cases)
    vec = np.zeros(n, dtype="float32")
    cos = _cosine(q, idx["emb"]) if idx["emb"] is not None else None
    if cos is not None and len(cos) == n:
        vec = np.clip(cos, 0.0, 1.0)

    bm = np.zeros(n, dtype="float32")
    q_tokens = cut(q)
    if idx["bm25"] is not None and q_tokens:
        scores = np.asarray(idx["bm25"].get_scores(q_tokens), dtype="float32")
        peak = float(scores.max()) if scores.size else 0.0
        if peak > 0:
            bm = np.clip(scores / peak, 0.0, 1.0)

    if cos is None and not bm.any():
        return []
    degraded = cos is None
    base = 0.65 * vec + 0.35 * bm if cos is not None else bm

    pool = np.argsort(-base)[:CANDIDATES]
    pool = [int(i) for i in pool]

    # 交叉重排：向量余弦对中文法律文本普遍偏高，不能做绝对门控；
    # 用重排模型给「问题 ↔ 案例」打一次真相关度分。
    docs = [f"{cases[i]['title']}。{cases[i]['gist']}" for i in pool]
    scores: list[float | None] = [None] * len(pool)
    try:
        for pos, s in rerank(q, docs, top_n=len(docs)):
            if 0 <= pos < len(pool):
                scores[pos] = s
    except Exception as e:  # noqa: BLE001
        print(f"[case_index] 重排失败，退回混合分门控：{e}")

    q_terms = {t for t in q_tokens if len(t) >= 2}
    ranked = []
    for pos, i in enumerate(pool):
        c = cases[i]
        sec = c.get("sections") or {}
        blob = f"{c['title']} {c['gist']} {sec.get('facts', '')}"
        matched = sorted({t for t in q_terms if t in blob}, key=blob.find)[:6]

        s = scores[pos]
        if s is None:
            # 无重排分：只能用混合分，并要求至少一个关键词真重合，避免纯向量噪声
            if not matched or float(base[i]) < min_score:
                continue
            score = float(base[i])
            degraded = True
        else:
            score = float(s)
            if score < min_score:
                continue
        level = c.get("source_level", "典型案例")
        ranked.append((score + LEVEL_BOOST.get(level, 0.0), score, i, matched))

    ranked.sort(key=lambda x: (-x[0], -x[1]))
    out = []
    for _rank, score, i, matched in ranked[:top_k]:
        c = cases[i]
        out.append({
            "id": c["id"],
            "title": c["title"],
            "case_name": c.get("case_name", ""),
            "case_no": c.get("case_no", ""),
            "case_id_label": c.get("case_id_label", ""),
            "gist": c["gist"],
            "gist_section": c.get("gist_section", ""),
            "result": c["result"],
            "year": c.get("year"),
            "source_level": c.get("source_level", ""),
            "publisher": c.get("publisher", ""),
            "batch": c.get("batch", ""),
            "source_url": c.get("source_url", ""),
            "score": round(score, 4),
            "matched": matched,
            "degraded": degraded,
        })
    return out


def _reset_cache() -> None:
    """给测试用：清掉进程内缓存，让下次调用重新读磁盘。"""
    _cache.clear()


if __name__ == "__main__":
    try:
        build(force="--force" in sys.argv)
    except RuntimeError as e:
        raise SystemExit(str(e))
