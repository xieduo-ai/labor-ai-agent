"""口语问题 -> 法条式检索查询的改写。

为什么需要这一步：
    `TERM_MAP` 是人工枚举的「口语 → 法律术语」词典，用户换个说法就失效。
    实测未参与调优的题集只有 70%~83%，缺口基本都出在没被收录的说法上
    （"工资条""没救回来""押金"）。继续往词典里堆词，天花板就是词典覆盖率。

这里让模型在检索前把同一个问题改写成 1~2 条法条式查询，作为额外的召回视角：
    "公司每个月发工资都不给工资条"
      -> "工资支付 书面记录 工资清单"
改写只影响「用什么词去检索」，不产出结论、不带条号；
最终引用仍走 closed-set（候选编号反查），所以不引入新的幻觉面。

降级设计：
    模型调用失败、超时、输出不合规、缺密钥，一律返回空列表，检索退回原查询。
    改写是增益项，不能成为新的单点故障，也不能让离线规则评测跑不起来。
"""
import json
import re

import config
from src.llm import chat

_CACHE: dict[str, list[str]] = {}
_CACHE_LIMIT = 256

# 改写只用于检索：如果模型擅自写了条号，去掉它，避免把"猜的条号"带进候选
_ARTICLE_RE = re.compile(r"第[一二三四五六七八九十百零〇\d]+条")
_SPACE_RE = re.compile(r"\s+")

SYSTEM = """你是中国劳动法检索的查询改写器。把用户的口语问题改写成最多 2 条用于检索法条的书面查询。

规则：
1. 用法律术语替换口语。例如「炒鱿鱼」写成「违法解除劳动合同 赔偿金」，「不给工资条」写成「工资支付 书面记录 工资清单」，「上下班路上被撞」写成「上下班途中 交通事故 工伤认定」。
2. 保留用户已有的事实要素（金额、年限、地区、伤残等级、天数等），绝不新增事实。
3. 不写条号，不给结论和建议，不回答用户，不解释。
4. 每条不超过 40 个字，可以是关键词组合。

只输出 json：{"queries": ["第一条查询", "第二条查询"]}"""


def rewrite_queries(question: str, n: int = 2) -> list[str]:
    """返回最多 n 条改写查询；任何异常都返回空列表。"""
    if not config.USE_QUERY_REWRITE:
        return []

    q = _SPACE_RE.sub(" ", (question or "").strip())
    # 太短的输入（"年假几天"）改写增益很小，反而多一次调用
    if len(q) < 6:
        return []
    if q in _CACHE:
        return _CACHE[q]

    ok = True
    try:
        raw = chat(
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": q},
            ],
            temperature=0,
            json_mode=True,
        )
        items = json.loads(raw).get("queries") or []
    except Exception:  # noqa: BLE001
        ok, items = False, []

    out: list[str] = []
    for item in items:
        text = _SPACE_RE.sub(" ", _ARTICLE_RE.sub(" ", str(item))).strip()[:60]
        if len(text) >= 4 and text != q and text not in out:
            out.append(text)
        if len(out) >= n:
            break

    # 只缓存成功结果：偶发超时不该让这个问题的改写永久失效
    if ok:
        if len(_CACHE) >= _CACHE_LIMIT:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[q] = out
    return out
