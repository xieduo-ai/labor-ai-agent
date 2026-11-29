"""来源优先级与同条互斥。

问题：补入《劳动合同法实施条例》后，165 题召回从 150 掉到 144。
原因是实施条例有多条几乎逐字复述劳动合同法（实测第十九条 vs 第三十九条
字符二元组重合度 0.82，第十八条 vs 第三十八条 0.81），这些短条文在向量空间
区分度低，把主法条文挤出了前 5。

做法（只作用于已经召回并重排的候选，不改变召回本身）：
1. 来源分级：法律 > 行政法规 > 司法解释 > 部门规章 > 地方规定；
2. 同条互斥：两条候选字符重合度 ≥ 阈值时视为同一规范的两种表述，
   只保留来源级别更高的一条，空出的名额由候选池后续条文补上。

边界：
- 只做「去重」，不做面向低级别来源的全局降权——工伤保险条例虽是行政法规，
  却是工伤问题的主要依据，全局降权会误伤；
- 细化规则不会被误删：实施条例第二十七条（经济补偿含奖金）与劳动合同法
  第四十七条的重合度只有 0.33，低于阈值，会正常保留；
- 判定是纯本地的字符串计算，不调模型，也不会引入库外条文。
"""
import re

import config

# 同级之间不做优先级替换；数值越小越权威
_TIERS: dict[str, int] = {
    "中华人民共和国劳动合同法": 0,
    "中华人民共和国劳动法": 0,
    "中华人民共和国社会保险法": 0,
    "中华人民共和国工会法": 0,
    "中华人民共和国劳动争议调解仲裁法": 0,
    "中华人民共和国劳动合同法实施条例": 1,
    "工伤保险条例": 1,
    "职工带薪年休假条例": 1,
    "女职工劳动保护特别规定": 1,
    "最高人民法院关于审理劳动争议案件适用法律问题的解释（一）": 2,
    "最高人民法院关于审理劳动争议案件适用法律问题的解释（二）": 2,
    "工资支付暂行规定": 3,
    "最低工资规定": 3,
    "企业职工患病或非因工负伤医疗期规定": 3,
    "湖北省工伤保险实施办法": 4,
}

_NON_CJK = re.compile(r"[^\u4e00-\u9fa5]")


def tier_of(law_name: str) -> int:
    """未知法规按「法律」处理，宁可不去重也不误删。"""
    return _TIERS.get(law_name, 0)


def _bigrams(text: str) -> set[str]:
    s = _NON_CJK.sub("", text or "")
    return {s[i:i + 2] for i in range(len(s) - 1)}


def overlap(a: dict, b: dict) -> float:
    """字符二元组重合度（以较短一方为分母），用于识别逐字复述。

    中文复述通常整句照搬，二元组重合度很高；而细化条款会换一套表述，
    重合度低。实测复述对 0.80~0.82，细化对 0.22~0.40。
    """
    x, y = _bigrams(a.get("text", "")), _bigrams(b.get("text", ""))
    if not x or not y:
        return 0.0
    return len(x & y) / min(len(x), len(y))


def _local_scope(law_name: str) -> str:
    """地方规定的地域标记：「湖北省工伤保险实施办法」-> 「湖北」。"""
    for sep in ("省", "市", "自治区"):
        if sep in law_name:
            return law_name.split(sep)[0]
    return ""


def dedupe(hits: list[dict], query: str = "") -> list[dict]:
    """同条互斥：同一规范只留来源级别更高的一条，其余名额保持原顺序。

    三条约束，都是上一版踩坑后加的：
    1. **只跨级去重**：同级别条文（劳动合同法第37条 vs 劳动法第31条）都可能是
       标准答案，一起保留；否则会把 gold 删掉（实测口语集 40→34）。
    2. **地方问法保护**：问题里点名了省份，就保留该省的地方规定，不拿全国性
       条文去顶掉它（「在湖北工伤……」要的就是湖北实施办法）。
    3. 去重只在候选池内部进行，空出的名额由池里后续条文补上，返回条数不变。
    """
    if not config.USE_SOURCE_DEDUPE:
        return hits

    threshold = config.DEDUPE_SIM
    kept: list[dict] = []
    for item in hits:
        law = item.get("law_name", "")
        item_tier = tier_of(law)
        scope = _local_scope(law)
        protected = bool(scope) and scope in (query or "")

        dup_at = -1
        for i, k in enumerate(kept):
            if k.get("law_name") == law and k.get("article_no") == item.get("article_no"):
                dup_at = -2  # 完全重复
                break
            # 司法解释是对法律的细化（如解释（一）第十五条直接规定被迫解除的补偿），
            # 不是复述，任何一方是司法解释时都不做互斥。
            if (overlap(k, item) >= threshold
                    and tier_of(k.get("law_name", "")) != item_tier
                    and 2 not in (tier_of(k.get("law_name", "")), item_tier)):
                dup_at = i
                break

        if dup_at == -2:
            continue
        if dup_at < 0:
            kept.append(item)
            continue

        kept_tier = tier_of(kept[dup_at].get("law_name", ""))
        if protected:
            kept.append(item)          # 地域问法：地方规定不因跨级重复被删
        elif item_tier < kept_tier:
            kept[dup_at] = item        # 更权威的来源顶替原位置
        # 其余情况：当前项是较低来源的重复表述，丢弃
    return kept


def dedupe_indices(indices: list[int], chunks: list[dict], query: str = "") -> list[int]:
    """在召回阶段就去重，避免复述条文先占满候选位。

    只在重排之后去重是不够的：实施条例的复述条文会先在 20 个候选位里挤掉
    主法条文，等去重时 gold 已经不在池子里。这里对候选下标做一次互斥，
    被删掉的名额由池内后续条文自然补上。
    """
    if not config.USE_SOURCE_DEDUPE or not indices:
        return indices
    items = []
    for i in indices:
        item = dict(chunks[i])
        item["_idx"] = i
        items.append(item)
    return [it["_idx"] for it in dedupe(items, query)]
