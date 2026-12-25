"""劳动法问答：意图拆分检索 -> 充分性判定 -> 拼上下文 -> 生成。

和合同审查的差别：问答是「开放提问」，必须能承认自己不知道。所以检索完先看
重排最高分，低于阈值就直接给拒答话术（附最接近条文），不把不相关条文喂给
模型硬编一个答案。
"""
import config
from src.llm import chat
from src.output_guard import amounts_in
from src.output_guard import audit as guard_audit
from src.output_guard import guard_text
from src.prompts import QA_SYSTEM
from src.retrieve import search_multi


def allowed_articles(hits) -> set[str]:
    """问答链路的引用白名单 = 本次检索实际命中的条号。

    和 /api/agent 口径一致：命中集合只能来自检索结果，不能凭模型记忆扩充。
    条号形如「第四十七条」，与 output_guard 的条号正则同一写法。
    """
    return {str(h["article_no"]) for h in hits if h.get("article_no")}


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
    # 输出安全闸：绝对化承诺（保证胜诉 / 一定能拿 N 万）与越界法律意见
    # 在返回给调用方之前改写成限定表述，命中记录随结果一起给出（见 src/output_guard.py）。
    # 金额池 = 用户问题 ∪ 检索到的法条原文，两者都没有的金额会被换成占位符。
    # 条号池 = 本次检索命中的条号，池外条号标成「相关条文（未核验）」，
    # 与 /api/agent 的闭集口径一致，避免问答入口成为绕过的通道。
    allowed = amounts_in(question) | amounts_in(format_context(hits))
    clean, hits_guard = guard_text(
        chat(messages),
        allowed_amounts=allowed,
        allowed_articles=allowed_articles(hits),
        expected_articles=len(hits),
    )
    return {
        "answer": clean,
        "sources": hits,
        "insufficient": False,
        "intents": plan.intents,
        "guard_audit": guard_audit(hits_guard),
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
