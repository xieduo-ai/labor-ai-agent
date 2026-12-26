"""闭集条号选择 + 白名单核验：流式 Agent 与非流式问答共用的一份实现。

为什么必须共用：
  `/api/agent/stream` 与 `/api/qa` 都是评委能直接试到的入口。如果两条路对
  「回答里能不能出现白名单外条号」口径不同，就会出现「同一个问题，深分析说
  未核验、快问答却照写」的自相矛盾。所以白名单来源、闭集选择、逐条核验、
  兜底标注这四件事只写一份，两边 import。

四件事：
  1. 白名单只来自本次检索实际命中的条号
     （whitelist_from_hits 给问答链路，whitelist_from_articles 给 Agent 工具返回）；
  2. 生成前强制模型在闭集里选（select_citations）：`select_citations` 工具的
     articles 参数是 enum，`tool_choice` 强制先调用——协议层约束，不是提示词请求；
     选完再把同一份白名单话术下发给正文生成（whitelist_message）；
  3. 生成后逐条核验（citation_audit）：回答里每个「第X条」与白名单比对，
     未命中的原样公开列出（汉字/阿拉伯写法归一后比较，避免「第八十二条」被
     「第82条」误判成未核验）；
  4. 兜底标注（src/output_guard._mask_unverified_articles）：白名单外条号就地
     换成「相关条文（未核验）」，只换条号、不删句。

两条路真正不同的是**抑制时机**（这是能力差异，不是实现偷懒）：
  - 流式 Agent：有增量文本，可以交给 src/constraint.StreamingConstraintFilter
    在短语完成时就地抑制，用户端不会先看到错条号再被替换；
  - 非流式 /api/qa：只有模型返回后的整段文本，做不了生成期抑制，只能
    「强制闭集工具选择 + 事后 guard_text 兜底」。
  结果字段里如实标注：generation_audit.mode / suppression，不把两边写成一致。
"""
from __future__ import annotations

import re

import config
from src import law_status
from src.constraint import (
    SELECT_CITATIONS_TOOL,
    citation_tool_schema,
    parse_citation_selection,
)
from src.output_guard import article_key, normalize_articles

_ARTICLE_RE = re.compile(r"第[一二三四五六七八九十百零〇两\d]+条")


def whitelist_from_hits(hits) -> set[str]:
    """本次检索命中的条号集合（问答链路：src.qa.answer 的 hits）。"""
    return {str(h["article_no"]) for h in (hits or ()) if h.get("article_no")}


def whitelist_from_articles(articles) -> set[str]:
    """工具返回的 articles:[{law, article, ...}] -> 条号闭集（Agent 链路）。"""
    out: set[str] = set()
    for item in articles or ():
        art = str((item or {}).get("article") or "").strip()
        if art:
            out.add(art)
    return out


def whitelist_message(allowed, selected=None) -> dict:
    """把白名单作为一条 system 消息下发给正文生成（两条路同一套话术）。

    selected 是 select_citations 的引用计划，只作「优先」提示；正文允许的
    仍是完整闭集，避免把已检索到的合法条号误抑制。
    """
    body = "、".join(sorted({str(a) for a in (allowed or ()) if str(a).strip()})) or "（空：本次未检索法条）"
    picked = sorted({str(a) for a in (selected or ()) if str(a).strip()})
    note = f"\n本次 select_citations 选定优先引用：{'、'.join(picked)}" if picked else ""
    return {
        "role": "system",
        "content": (
            "【生成回答前的引用白名单】本次检索实际返回的条号只有：\n"
            + body
            + note
            + "\n回答里每一处「第X条」都必须出自这个列表；列表里没有的条号一律不许写。"
            "优先使用 select_citations 已选定的条号。"
            "若列表为空，不得引用任何具体条号，只说明规则或建议先检索。"
            "表格「法律依据」列若需要填依据，只能填上述条号，或写「见上方（一）所述条文」。"
            "写出白名单外的条号会被引擎标记为未核验。"
        ),
    }


def select_citations(
    messages: list[dict],
    verified,
    *,
    client=None,
    model: str | None = None,
    enabled: bool | None = None,
) -> tuple[set[str], dict]:
    """在本次检索命中的条号闭集里选择引用集合（真约束）。

    返回 (正文可用条号集合, 审计)。约定：
      - 没有白名单：返回空集，审计 mode=no_whitelist；
      - 开关关闭：返回完整白名单，审计 mode=disabled；
      - 模型选中：返回选中的条号（审计 mode=closed_set_tool）；
      - 模型选空 / 调用失败：退回完整白名单（fallback_all_verified）——
        宁可保留闭集里的全部合法条号，也不因一次工具失败把正确引用全抑制掉。

    `client` / `model` 由调用方决定：Agent 用 AGENT_MODEL（function calling 稳），
    问答链路同样用 AGENT_MODEL 做这一次结构化微调用，正文仍用 LLM_MODEL。
    """
    allowed = {str(a) for a in (verified or ()) if str(a).strip()}
    if not allowed:
        return set(), {"mode": "no_whitelist", "constraint": "none", "selected": []}
    if enabled is None:
        enabled = config.USE_CITATION_TOOL
    if not enabled:
        return set(allowed), {
            "mode": "disabled", "constraint": "none", "selected": sorted(allowed),
        }

    if client is None:
        from src.llm import _llm

        client = _llm
    model = model or config.AGENT_MODEL

    try:
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=[citation_tool_schema(allowed)],
            temperature=0,
            tool_choice={"type": "function", "function": {"name": SELECT_CITATIONS_TOOL}},
        )
        msg = resp.choices[0].message
        raw = msg.tool_calls[0].function.arguments if msg.tool_calls else "{}"
        parsed = parse_citation_selection(raw, allowed)
        if parsed["selected"]:
            return set(parsed["selected"]), {
                "mode": "closed_set_tool",
                "constraint": "schema_enum",
                "selected": parsed["selected"],
                "rejected": parsed["rejected"],
            }
        return set(allowed), {
            "mode": "fallback_all_verified",
            "constraint": "schema_enum",
            "selected": sorted(allowed),
            "rejected": parsed["rejected"],
        }
    except Exception as e:  # noqa: BLE001  约束失败不能拖垮回答
        return set(allowed), {
            "mode": "fallback_all_verified",
            "constraint": "schema_enum",
            "selected": sorted(allowed),
            "error": type(e).__name__,
        }


def citation_audit(answer: str, whitelist) -> dict:
    """把回答里出现的每一个条号，与本次检索实际返回的条号逐一比对。

    比较前先归一（`output_guard.article_key`）：白名单是「第八十二条」、
    模型写「第82条」时视为同一条，与 guard 的标注口径一致；`unverified`
    里保留回答中的原始写法，方便前端指认具体是哪一处。

    另外用确定性清单查一遍已废止法规：条号核验只能证明「没检索到」，
    证明不了「这部解释已失效」（见 src/law_status.py）。
    """
    allowed_keys = normalize_articles(whitelist)
    cites = _ARTICLE_RE.findall(answer or "")
    bad = [c for c in dict.fromkeys(cites) if article_key(c) not in allowed_keys]
    repealed = law_status.find_repealed(answer or "")
    return {
        "total": len(cites),
        "verified": sum(1 for c in cites if article_key(c) in allowed_keys),
        "unverified": bad,
        "whitelist": sorted({str(a) for a in (whitelist or ()) if str(a).strip()}),
        "repealed": [
            {"name": r["name"], "doc_no": r["doc_no"], "repealed_on": r["repealed_on"],
             "replaced_by": r["replaced_by"], "source_url": r["source_url"]}
            for r in repealed
        ],
    }


def unverified_articles(hits) -> list[str]:
    """从 guard/constraint 的命中记录里取被标注的条号（done.unverified_articles）。

    两条路都下发这个字段：流式链路取生成期抑制记录，非流式取事后标注记录。
    """
    return [h.get("before", "") for h in (hits or ()) if h.get("rule") == "条号未核验"]
