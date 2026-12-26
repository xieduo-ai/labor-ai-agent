"""劳动法问答：意图拆分检索 -> 充分性判定 -> 拼上下文 -> 生成。

和合同审查的差别：问答是「开放提问」，必须能承认自己不知道。所以检索完先看
重排最高分，低于阈值就直接给拒答话术（附最接近条文），不把不相关条文喂给
模型硬编一个答案。

与流式 Agent（/api/agent/stream）的关系：
  条号口径共用 src/citation.py —— 同一份白名单来源、同一个强制闭集选择工具、
  同一套逐条核验与兜底标注。两条路真正不同的是**抑制时机**：
    流式 Agent 有增量文本，能在生成期就地抑制（src/constraint.py）；
    本链路是非流式（一次性 JSON），拿不到增量文本，所以如实采用
    「强制闭集工具选择 + 事后 guard_text 兜底」，做不了生成期抑制。
  这个差异在返回值 generation_audit 里写明，不假装两边完全一致。
"""
import config
from src.citation import (
    citation_audit,
    select_citations,
    unverified_articles,
    whitelist_from_hits,
    whitelist_message,
)
from src.llm import chat
from src.output_guard import amounts_in
from src.output_guard import audit as guard_audit
from src.output_guard import guard_text
from src.prompts import QA_SYSTEM
from src.retrieve import search_multi


def format_context(hits) -> str:
    blocks = []
    for i, h in enumerate(hits, 1):
        tag = f"（{h['via']}）" if h.get("via") else ""
        blocks.append(
            f"[{i}] 《{h['law_name']}》{h['chapter']} {h['article_no']}{tag}\n{h['text']}"
        )
    return "\n\n".join(blocks)


def insufficient_reply(hits) -> str:
    """依据不足或服务降级时不编结论，并明确区分这两种情况。"""
    degraded = bool(hits) and any(h.get("score") is None for h in hits[:3])
    if degraded:
        lines = [
            "检索服务暂时降级，无法完成条文相关性核验。",
            "",
            "为避免误导，本次不生成确定性法律结论。你可以稍后重试，或先核对下方本地关键词检索到的条文。",
            "",
            "也可拨打 12333 人力资源社会保障服务热线，或向劳动人事争议仲裁委员会咨询。",
        ]
    else:
        lines = [
            "现有法规库中没有足够依据回答这个问题。",
            "",
            "可能的原因是：该事项不在本项目收录的劳动法规范围内，或问题缺少关键事实。",
            "",
            "建议：",
            "1. 补充关键事实（所在地区、入职/离职时间、月工资、是否签书面合同）后重试；",
            "2. 拨打 12333 人力资源社会保障服务热线；",
            "3. 向用人单位所在地的劳动人事争议仲裁委员会咨询。",
        ]
    near = [h for h in hits[:3] if h.get("article_no")]
    if near:
        heading = "本地关键词检索到的条文（未完成相关性核验）：" if degraded else "检索到的最接近条文（不足以支撑结论）："
        lines += ["", heading]
        lines += [f"- 《{h['law_name']}》{h['article_no']}" for h in near]
    return "\n".join(lines)


def answer(question: str, history: list[dict] | None = None, top_k: int = 6):
    config.sanity_check()
    hits, plan = search_multi(question, top_k=top_k)
    return answer_from_hits(question, hits, plan, history)


def answer_from_hits(
    question: str,
    hits,
    plan,
    history: list[dict] | None = None,
    capture: dict | None = None,
):
    """在给定检索结果上走完整生成链路（选择 -> 生成 -> 兜底 -> 核验）。

    `hits / plan` 由调用方给出，是为了让评测脚本能把「同一套检索结果」喂给
    前后两臂做对比，而不是在模块上打补丁（多线程下会互相覆盖）。
    `capture` 传入 dict 时把模型原始输出写进 capture["raw"]，仅供评测留存原文、
    支持离线回放；生产调用不传。
    """
    verified = whitelist_from_hits(hits)

    top_score = float(hits[0].get("score") or 0.0) if hits else 0.0
    # 新规场景是确定性规则命中（如「安家费+服务期」→ 解释（二）第十二条），
    # 不依赖向量相似度；此时不应仅因向量分数低就拒答，否则刚注入的条文永远用不上。
    rule_matched = any(str(h.get("via", "")).startswith("新规适用") for h in hits)
    if top_score < config.MIN_RELEVANCE and not rule_matched:
        return {
            "answer": insufficient_reply(hits),
            "sources": hits,
            "insufficient": True,
            "intents": plan.intents,
            # 即使没生成，也给出空回答的核验结果，保证响应字段稳定（与流式 done 同名）
            "citation_audit": citation_audit("", verified),
            "unverified_articles": [],
            "guard_audit": None,
            "generation_audit": {
                "mode": "insufficient_no_generation",
                "constraint": "none",
                "suppression": "none",
                "allowed_articles": sorted(verified),
                "selected_articles": [],
                "posthoc_article_rewrites": 0,
                "posthoc_amount_rewrites": 0,
            },
        }

    messages = [
        {"role": "system", "content": QA_SYSTEM},
    ]
    # 多轮历史：最多带最近 6 条，避免 context 爆炸
    for h in (history or [])[-6:]:
        messages.append({"role": h["role"], "content": h["content"]})
    messages.append(
        {"role": "user", "content": f"参考资料：\n\n{format_context(hits)}\n\n问题：{question}"}
    )

    # 生成前：让模型在「本次检索命中的条号」闭集里选引用（协议层约束，
    # 与 /api/agent/stream 同一个函数、同一个工具 schema）。
    # 非流式链路没有增量文本，这一步是本链路能做的最强约束。
    selected, selection_audit = select_citations(messages, verified)
    # 同一份白名单话术下发给正文生成（插在 system 后、历史前，避免以 system 结尾）。
    # 只有真正走闭集工具选中时才说「优先引用」，回退到完整白名单时不写这句。
    messages.insert(
        1,
        whitelist_message(
            verified,
            selected if selection_audit.get("mode") == "closed_set_tool" else set(),
        ),
    )

    # 输出安全闸：绝对化承诺（保证胜诉 / 一定能拿 N 万）与越界法律意见
    # 在返回给调用方之前改写成限定表述，命中记录随结果一起给出（见 src/output_guard.py）。
    # 金额池 = 用户问题 ∪ 检索到的法条原文，两者都没有的金额会被换成占位符；
    # 本链路没有计算器，金额只能来自这两处，其他来源不应出现。
    # 条号池 = 本次检索命中的条号，池外条号标成「相关条文（未核验）」。
    # 注意：这是**事后**兜底，不是生成期抑制——用户看不到中间过程，但模型已经
    # 把白名单外条号写出来了，所以这里必须逐处改写并计数（posthoc_*）。
    allowed = amounts_in(question) | amounts_in(format_context(hits))
    raw = chat(messages)
    if capture is not None:
        capture["raw"] = raw
    clean, hits_guard = guard_text(
        raw,
        allowed_amounts=allowed,
        allowed_articles=verified,
        expected_articles=len(hits),
    )
    article_hits = sum(1 for h in hits_guard if h.get("rule") == "条号未核验")
    amount_hits = sum(1 for h in hits_guard if h.get("rule") == "金额无出处")
    return {
        "answer": clean,
        "sources": hits,
        "insufficient": False,
        "intents": plan.intents,
        "guard_audit": guard_audit(hits_guard),
        # 与 /api/agent/stream 的 done.citation_audit 同名同结构
        "citation_audit": citation_audit(clean, verified),
        "unverified_articles": unverified_articles(hits_guard),
        "generation_audit": {
            # 字段名与流式链路对齐，取值如实反映本链路能力
            "mode": "closed_set_tool+posthoc_guard",
            "constraint": "schema_enum",
            "suppression": "none",   # 非流式：没有生成期抑制
            "streaming": False,
            "citation_selection": selection_audit,
            "allowed_articles": sorted(verified),
            "selected_articles": sorted(selected),
            "suppressed_articles": 0,
            "suppressed_amounts": 0,
            "posthoc_article_rewrites": article_hits,
            "posthoc_amount_rewrites": amount_hits,
        },
    }


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "试用期最长可以约定多久？"
    try:
        result = answer(q)
    except RuntimeError as e:  # 缺密钥等配置错误：CLI 给一行提示，不打印整段 traceback
        raise SystemExit(str(e))
    print("\n=== 回答 ===")
    print(result["answer"])
    if result.get("insufficient"):
        print("\n[依据不足：未调用生成模型]")
    print("\n=== 检索到的条文 ===")
    for h in result["sources"]:
        tag = f"  {h['via']}" if h.get("via") else ""
        print(f"- 《{h['law_name']}》{h['article_no']}  score={h.get('score')}{tag}")
