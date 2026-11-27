"""混合检索：向量召回 + BM25 召回 -> RRF 融合 -> Cross-Encoder 重排。

为什么混合：
- 法律问题里大量精确术语（「代通知金」「经济补偿」「竞业限制」），BM25 打得准；
- 用户口语化提问（「公司让我走人不给钱」）向量检索才知道在问解除补偿。
- RRF 只用到排名、不用调权重，是新手最省事的融合方式。

第三层（Phase 2）：
- 复合问题（「试用期超期 + 没签合同 + 欠薪」）先按意图拆成多个子查询分别召回，
  合并候选后再用**原问题**统一重排：子查询负责「找得到」，原问题负责「排得准」。
- 命中条文按「法条互相引用」补 1-hop 关联条文，作为补充而非替代。
"""
import pickle

import numpy as np

import config
from src.article_graph import build_graph
from src.judicial_rules import article_entries
from src.llm import embed, rerank
from src.query_plan import decompose
from src.tokenize import cut

_CACHE = {}

# 口语 -> 法律术语 的查询扩展。
# 用户不会说「延长工作时间支付百分之一百五十的工资报酬」，只会说「一倍半」。
# 检索前把口语词展开成法条里的说法，BM25 和向量都能吃到，原句不动。
TERM_MAP = {
    "一倍半": "加班费 延长工作时间 百分之一百五十 工资报酬",
    "两倍工资": "二倍工资",
    "双倍工资": "二倍工资",
    "走人": "解除劳动合同",
    "让我走": "解除劳动合同",
    "开除": "解除劳动合同 违纪 规章制度",
    "辞退": "解除劳动合同 经济补偿",
    "被裁": "经济性裁员 解除劳动合同 经济补偿",
    "裁员": "经济性裁员",
    "调岗": "变更劳动合同 协商一致",
    "调到": "变更劳动合同 工作地点 协商一致",
    "调去": "变更劳动合同 工作地点 协商一致",
    "调外地": "变更劳动合同 工作地点 协商一致",
    "末位淘汰": "不能胜任工作 解除劳动合同",
    "生活费": "工资 最低工资标准",
    "离职": "解除劳动合同",
    "社保": "社会保险",
    "五险": "社会保险",
    "折成工资": "社会保险费 缴纳社会保险 免除自己的法定责任 排除劳动者权利 无效",
    "私了": "工伤 伤残等级 一次性伤残补助金 工伤保险待遇",
    "搬迁": "客观情况发生重大变化 工作地点 变更劳动合同 经济补偿 解除劳动合同",
    "搬到外省": "客观情况发生重大变化 工作地点 变更劳动合同 经济补偿 解除劳动合同",
    "迟到": "克扣工资 不得克扣 罚款 工资扣除 赔偿损失",
    "不安排工作": "未按照劳动合同约定提供劳动保护或者劳动条件 劳动者可以解除劳动合同 经济补偿",
    "不给我安排工作": "未按照劳动合同约定提供劳动保护或者劳动条件 劳动者可以解除劳动合同 经济补偿",
    "告他": "仲裁 诉讼",
    "产假": "生育 产假 女职工",
    "年假": "年休假",
}

# 「辞退/离职」等泛化词会让重排偏离原争议（例如无固定期限合同的存续规则），
# 所以它们只帮助召回，不参与重排；一倍半、调外地等精确口语词则同时用于重排。
_RERANK_SKIP = {"辞退", "开除", "离职", "走人", "让我走"}


def expand(query: str, skip_terms: set[str] | None = None) -> str:
    """把口语问题补上法律术语，只在后面追加检索用词，不改原句。"""
    skip = skip_terms or set()
    extra = [v for k, v in TERM_MAP.items() if k in query and k not in skip]
    if not extra:
        return query
    return query + " " + " ".join(extra)


def rerank_text(query: str) -> str:
    """重排只加入高精度法律线索，避免泛化动作词淹没原问题。"""
    return expand(query, skip_terms=_RERANK_SKIP)


def _load():
    if _CACHE:
        return _CACHE
    emb_path = config.DATA_PROCESSED / "embeddings.npy"
    bm_path = config.DATA_PROCESSED / "bm25.pkl"
    if not emb_path.exists() or not bm_path.exists():
        raise SystemExit("索引不存在，请先运行：python -m src.index")
    with open(bm_path, "rb") as f:
        pack = pickle.load(f)
    _CACHE["emb"] = np.load(emb_path)
    _CACHE["bm25"] = pack["bm25"]
    _CACHE["chunks"] = pack["chunks"]
    return _CACHE


def _recall(query: str, recall_k: int) -> list[int]:
    """单个查询的混合召回，返回按 RRF 分值排序的候选下标（尚未重排）。"""
    c = _load()
    chunks, bm25 = c["chunks"], c["bm25"]
    recall_k = max(1, min(recall_k, len(chunks)))

    # 0) 查询扩展：口语 -> 法律术语（只用于召回，重排仍用原句）
    q = expand(query)

    # 1) 向量召回
    qv = np.asarray(embed([q])[0], dtype="float32")
    qv /= np.linalg.norm(qv) + 1e-9
    sims = c["emb"] @ qv
    vec_idx = np.argsort(-sims)[:recall_k].tolist()

    # 2) BM25 召回
    scores = bm25.get_scores(cut(q))
    bm_idx = np.argsort(-scores)[:recall_k].tolist()

    # 3) RRF 融合（k=60 是论文里的经验值）
    #    加权：实测纯 BM25 只有 42.5%、纯向量 72.5%，等权融合会把弱信号灌进来
    #    （等权时混合反而降到 52.5%）。所以向量权重高、BM25 只做补充。
    K = 60
    VEC_W, BM_W = 0.8, 0.2
    fused = {}
    for rank, i in enumerate(vec_idx):
        fused[i] = fused.get(i, 0.0) + VEC_W / (K + rank + 1)
    for rank, i in enumerate(bm_idx):
        fused[i] = fused.get(i, 0.0) + BM_W / (K + rank + 1)
    # 加权 RRF 下，BM25-only 的第一名也可能排在全部向量候选之后；若直接
    # 截断为 recall_k，精确词命中会在重排前消失。每路保留 3 个保底名额，
    # 最终相关性仍交给重排模型判断，不把词面命中直接当成答案。
    ordered = sorted(fused, key=lambda x: -fused[x])[:recall_k]
    return ordered + [i for i in bm_idx[:3] if i not in ordered]


def _hits(query: str, cand: list[int], top_k: int) -> list[dict]:
    """对给定候选统一重排，返回 top_k 条。"""
    chunks = _load()["chunks"]
    if not cand:
        return []
    docs = [chunks[i]["text"] for i in cand]
    ranked = rerank(rerank_text(query), docs, top_n=min(top_k, len(cand)))
    out = []
    for pos, score in ranked:
        item = dict(chunks[cand[pos]])
        item["score"] = score
        out.append(item)
    return out


def search(query: str, top_k: int = 6, recall_k: int = 20,
           use_new_rules: bool = False, inject_text: str | None = None):
    """单查询检索。

    默认不注入新规，保持既有评测口径（Recall@5 可直接对比）；
    QA / 合同审查显式传 use_new_rules=True。
    inject_text 用于合同审查：检索词可能被口语扩展过，
    但新规场景匹配要看条款原文，避免「经济补偿」这类扩展词把场景判错。
    """
    hits = _hits(query, _recall(query, recall_k), top_k)
    if use_new_rules:
        hits = inject_new_rules(inject_text or query, hits)
    return hits


def inject_new_rules(text: str, hits: list[dict], limit: int = 3) -> list[dict]:
    """命中新规场景时，把对应条文补到候选末尾（带 via 标记），不改变原有排序。"""
    existing = {(h.get("law_name"), h.get("article_no")) for h in hits}
    top_score = float(hits[0].get("score", 0.0)) if hits else 0.0
    extra: list[dict] = []
    for chunk, scenario in article_entries(text):
        key = (chunk["law_name"], chunk["article_no"])
        if key in existing:
            continue
        item = dict(chunk)
        # 补充条文不是检索命中，分数只用于排序展示，标 0.5 倍便于识别
        item["score"] = round(top_score * 0.5, 4)
        item["via"] = f"新规适用（{scenario.label}）"
        extra.append(item)
        existing.add(key)
        if len(extra) >= limit:
            break
    return hits + extra


def search_multi(question: str, top_k: int = 6, recall_k: int = 20,
                 use_new_rules: bool = True):
    """带意图拆分与关联条文扩展的检索，供问答 / Agent 使用。

    返回 (hits, plan)。多意图时按「每个争议点先占位」的方式合并：
    每个子查询各自重排并保留若干名额，再按名次轮转合并，保证少数派争议点
    不会在原问题的统一重排里被主争议点挤掉；名额有剩余时再用原问题补足。
    单意图时与 search 等价，只多一步关联条文补充。
    默认追加新规适用条文（via 标记），让模型能看到 2025-09-01 后的裁判口径。
    """
    plan = decompose(question)
    if not plan.multi:
        hits = search(question, top_k=top_k, recall_k=recall_k, use_new_rules=False)
    else:
        per = max(2, (top_k + len(plan.queries) - 1) // len(plan.queries))
        buckets = [
            _hits(sub, _recall(sub, recall_k), per)
            for sub in plan.queries
        ]

        hits: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for rank in range(per):
            for bucket in buckets:
                if len(hits) >= top_k or rank >= len(bucket):
                    continue
                key = (bucket[rank]["law_name"], bucket[rank]["article_no"])
                if key in seen:
                    continue
                seen.add(key)
                hits.append(bucket[rank])

        # 某个争议点命中数不足时，用合并候选的全局重排把名额补满
        if len(hits) < top_k:
            cand: list[int] = []
            seen_idx: set[int] = set()
            for sub in plan.queries:
                for i in _recall(sub, recall_k):
                    if i not in seen_idx:
                        seen_idx.add(i)
                        cand.append(i)
            for h in _hits(question, cand, top_k):
                if len(hits) >= top_k:
                    break
                key = (h["law_name"], h["article_no"])
                if key in seen:
                    continue
                seen.add(key)
                hits.append(h)

    if use_new_rules:
        hits = inject_new_rules(question, hits)
    return _with_relations(hits), plan


def _with_relations(hits: list[dict], limit: int = 3) -> list[dict]:
    """补 1-hop 关联条文。标记 via，模型引用时能区分「命中」与「关联」。"""
    c = _load()
    if "graph" not in c:
        c["graph"] = build_graph(c["chunks"])
        c["by_key"] = {(x["law_name"], x["article_no"]): x for x in c["chunks"]}

    have = {(h["law_name"], h["article_no"]) for h in hits}
    extra: list[dict] = []
    for h in hits[:3]:
        for law, art in c["graph"].get((h["law_name"], h["article_no"]), []):
            if len(extra) >= limit:
                break
            if (law, art) in have:
                continue
            src = c["by_key"].get((law, art))
            if not src:
                continue
            item = dict(src)
            item["score"] = round(float(h.get("score", 0)) * 0.9, 4)
            item["via"] = f"关联条文（{h['article_no']} 引用）"
            extra.append(item)
            have.add((law, art))
    return hits + extra


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "试用期最长可以约定多久"
    hits, plan = search_multi(q)
    if plan.multi:
        print(f"识别到 {len(plan.intents)} 个争议点：{'、'.join(plan.intents)}")
    for r in hits:
        tag = f" [{r['via']}]" if r.get("via") else ""
        print(f"[{r.get('score')}] 《{r['law_name']}》{r['article_no']}{tag}  {r['text'][:80]}")
