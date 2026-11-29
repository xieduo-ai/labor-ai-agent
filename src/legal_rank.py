"""争议点识别与候选条文法理排序。

Cross-Encoder 擅长判断「词义和语义像不像」，但不等于「能不能直接支持本案结论」。
例如「个人微信发工资」在词面上最接近工资清单，真正直接的依据却是工资支付形式。

本模块只让模型做两件事：
1. 识别用户问题里的争议点；
2. 在检索已经给出的候选集合内排序，并说明选择理由。

它不能新增条号、不能补充库外条文，也不生成最终答案。返回下标会逐项校验，
无效、重复或模型调用失败都退回 Cross-Encoder 顺序，因此不会扩大幻觉面。
"""
import json
import re

import config
from src.llm import chat

_CACHE: dict[str, list[dict]] = {}
_CACHE_LIMIT = 128
_SPACE_RE = re.compile(r"\s+")

SYSTEM = """你是中国劳动法检索的法理排序器，不负责回答用户，也不负责补充法条。

先识别用户问题中的争议点，再只从给定候选条文中排序。排序标准是「该条文能否直接支持本案结论」：
1. 直接规定该具体行为、待遇或法律后果的条文优先；
2. 构成要件、申请程序、举证责任等解决当前障碍的条文其次；
3. 只有一般原则、连带责任或词面相似但不能直接支持结论的条文靠后；
4. 不要因为候选里出现与用户相同的词就优先，也不要新增任何候选外条号；
5. 多个条文分别解决不同争议点时都应保留。

只输出 json：{"issues":["争议点"],"ranked":[{"index":1,"reason":"直接规定……"}]}
index 必须是候选序号。最多输出要求的条数，reason 不超过 40 字。"""


def legal_rerank(question: str, candidates: list[dict], top_k: int = 6) -> list[dict] | None:
    """返回候选重排结果；缺密钥、异常或输出全部无效时返回 None。"""
    if not config.USE_LEGAL_RANK or not config.LLM_API_KEY or len(candidates) <= top_k:
        return None

    q = _SPACE_RE.sub(" ", (question or "").strip())[:300]
    if not q:
        return None

    # 缓存只用于同一进程内的重复子查询；失败结果不缓存。
    key = f"{q}\x00{top_k}\x00" + "|".join(
        f"{c.get('law_name')}#{c.get('article_no')}" for c in candidates
    )
    if key in _CACHE:
        return [dict(x) for x in _CACHE[key]]

    blocks = []
    for i, item in enumerate(candidates, 1):
        text = _SPACE_RE.sub(" ", item.get("text", ""))[:420]
        blocks.append(
            f"[{i}] 《{item.get('law_name', '')}》{item.get('article_no', '')}\n{text}"
        )
    prompt = (
        f"用户问题：{q}\n\n候选条文：\n" + "\n\n".join(blocks)
        + f"\n\n请选出并排序最多 {top_k} 条。"
    )

    try:
        raw = chat(
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            json_mode=True,
        )
        data = json.loads(raw)
        entries = data.get("ranked") or []
    except Exception:  # noqa: BLE001
        return None

    ordered: list[dict] = []
    used: set[int] = set()
    for entry in entries:
        try:
            pos = int(entry.get("index")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if not 0 <= pos < len(candidates) or pos in used:
            continue
        item = dict(candidates[pos])
        reason = _SPACE_RE.sub(" ", str(entry.get("reason", ""))).strip()[:60]
        if reason:
            item["match_reason"] = reason
        ordered.append(item)
        used.add(pos)
        if len(ordered) >= top_k:
            break

    if not ordered:
        return None

    # 模型少选时按原重排顺序补齐，保证下游始终有足量 closed-set 候选。
    for pos, item in enumerate(candidates):
        if len(ordered) >= top_k:
            break
        if pos not in used:
            ordered.append(dict(item))
            used.add(pos)

    if len(_CACHE) >= _CACHE_LIMIT:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = [dict(x) for x in ordered]
    return ordered
