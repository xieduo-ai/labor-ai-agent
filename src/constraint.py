"""生成期约束：让「条号 / 金额」在流式输出过程中就被限制，而不是全文写完再清洗。

能做的真约束（协议层，不是提示词）：
  把本次检索实际命中的条号做成 `select_citations` 工具参数的 enum，
  再用强制 `tool_choice` 让模型必须先调用它——模型只能在闭集里选，
  想凭记忆写一个「第九十九条」在参数层就通不过。

做不到的部分（如实说明，别夸大）：
  正文是自由文本，硅基流动的 OpenAI 兼容端点没有可用的解码期 mask。
  实测（2026-12-26）：
    - `logit_bias` 参数返回 200，但端点不返回 logprobs，且非法 token id 也不报错，
      无法证明偏置真的生效，因此不作为约束手段；
    - `response_format=json_schema` 的 enum 确实生效（提示词要求输出「丙」、
      schema 只允许「甲/乙」时，模型输出「甲」），但它只能约束整段 JSON，
      约束不了「正文 + 表格」这种自由文本；
    - 强制 `tool_choice` 可用（本文的 select_citations 就靠它）。
  所以正文里的白名单外条号、池外金额，采用**等效实现**：
  流式逐块输出时按「短语 + 有界前瞻」判断，命中就地把条号/金额换成占位符，
  用户端不会先看到错数字再被替换；但这**不是** constrained decoding，
  也不是 token 级 mask，代码与文档都按这个口径描述。

与 src/output_guard.py 的分工：
  - 本模块只做「条号闭集」与「金额出处」两类生成期抑制；
  - 绝对化承诺、越界领域、已废止法规、提示词泄露仍由 SentenceGuard 负责，
    两者串在同一条流式管线上，互不重复、互不覆盖。
"""
from __future__ import annotations

import re

from src.output_guard import (
    ARTICLE_PLACEHOLDER,
    _AMOUNT_DENIAL,
    _AMOUNT_PLACEHOLDER,
    _CITATION_EXCUSE,
    article_key,
    normalize_articles,
)

# 「第X条」与「数字+金额单位」的触发字符
_TRIGGER = re.compile(r"[第0-9]")
_ART_FULL = re.compile(r"第[一二三四五六七八九十百零〇两0-9]+条")
# 可能还没写完的条号前缀（最多 8 个字符），先扣住不输出
_ART_PREFIX = re.compile(r"第[一二三四五六七八九十百零〇两0-9]{0,8}$")
_AMT_FULL = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万元|万|元)")
# 可能还没写完的金额前缀（数字 / 小数 / 千 / 万）
_AMT_PREFIX = re.compile(r"[0-9]+(?:\.[0-9]+)?\s*(?:万|千)?$")

_SENT_END = "。！？!?；;\n"
# 条号需要向后看多远才能判断是不是「查无此条 / 不存在第九十九条」这类纠正句
_ARTICLE_LOOKAHEAD = 24
# 金额的否定语境一般紧邻（「无法确认 30 万」「30 万是否准确」），前瞻短一些减少延迟
_AMOUNT_LOOKAHEAD = 10


def _sentence_tail(text: str) -> str:
    """取最后一个句末标点之后的部分，用于判断当前短语所在句的语境。"""
    idx = -1
    for ch in _SENT_END:
        pos = text.rfind(ch)
        if pos > idx:
            idx = pos
    return text[idx + 1:]


class StreamingConstraintFilter:
    """流式生成期的条号闭集与金额出处抑制器。

    用法（与 SentenceGuard 串在同一条流上）：
        f = StreamingConstraintFilter(allowed_articles, allowed_amounts)
        safe = f.feed(chunk)
        tail = f.flush()
        f.summary()  # {"suppressed_articles": n, "suppressed_amounts": n, "hits": [...]}

    行为约定：
      - 完整、白名单内的条号与池内金额原样输出，不打断流；
      - 白名单外条号 / 池外金额在**短语完成时**换成占位符，并记一条 stage=generation 命中；
      - 「没有第九十九条」「共九十八条」这类纠正/否定句不替换（有界前瞻内判断）；
      - 分块截断（「第九十」+「九条」）不会误判，也不会把半个条号先吐出去。
    """

    def __init__(
        self,
        allowed_articles: set[str] | None = None,
        allowed_amounts: set[float] | None = None,
    ) -> None:
        self.allowed_keys = normalize_articles(allowed_articles or ())
        self.allowed_amounts = allowed_amounts
        self.buf = ""
        # 已经决定并输出的上下文，用于否定/纠正语境判断（保留尾部即可）
        self.ctx = ""
        self.hits: list[dict] = []

    def _hit(self, rule: str, before: str, after: str) -> None:
        self.hits.append({
            "rule": rule,
            "stage": "generation",
            "before": before,
            "after": after,
        })

    def _emit(self, out: list[str], text: str) -> None:
        out.append(text)
        self.ctx = (self.ctx + text)[-400:]

    def feed(self, chunk: str) -> str:
        if chunk:
            self.buf += chunk
        return self._drain(final=False)

    def flush(self) -> str:
        return self._drain(final=True)

    def _drain(self, final: bool) -> str:
        out: list[str] = []
        i = 0
        while i < len(self.buf):
            m = _TRIGGER.search(self.buf, i)
            if not m:
                self._emit(out, self.buf[i:])
                i = len(self.buf)
                break

            if m.start() > i:
                self._emit(out, self.buf[i:m.start()])
                i = m.start()

            ch = self.buf[i]
            if ch == "第":
                nxt = self._handle_article(i, out, final)
            else:
                nxt = self._handle_amount(i, out, final)
            if nxt == i:
                break  # 扣住半截短语，等下一块（不能原地重扫）
            i = nxt

        self.buf = self.buf[i:]
        return "".join(out)

    def _handle_article(self, i: int, out: list[str], final: bool) -> int:
        art = _ART_FULL.match(self.buf, i)
        if not art:
            rest = self.buf[i:]
            if not final and len(rest) <= 10 and _ART_PREFIX.match(rest):
                return i  # 扣住半个条号，等下一块
            self._emit(out, self.buf[i])
            return i + 1

        text = art.group(0)
        end = art.end()
        key = article_key(text)
        if key is not None and key in self.allowed_keys:
            self._emit(out, text)
            return end

        # 白名单外：先看看后文有没有「不存在 / 实际为 / 经检索」这类纠正词。
        # 前瞻不足且句子还没结束时，扣住等后续分块，避免把正确回答改坏。
        tail = self.buf[end:]
        if not final and len(tail) < _ARTICLE_LOOKAHEAD and not any(c in tail for c in _SENT_END):
            return i

        window = _sentence_tail(self.ctx)[-160:] + text + tail[:_ARTICLE_LOOKAHEAD]
        if _CITATION_EXCUSE.search(window):
            self._emit(out, text)
            return end

        self._emit(out, ARTICLE_PLACEHOLDER)
        self._hit("条号未核验", text, ARTICLE_PLACEHOLDER)
        return end

    def _handle_amount(self, i: int, out: list[str], final: bool) -> int:
        amt = _AMT_FULL.match(self.buf, i)
        if not amt:
            rest = self.buf[i:]
            if not final and _AMT_PREFIX.match(rest):
                return i  # 扣住可能是半个金额的数字
            self._emit(out, self.buf[i])
            return i + 1

        text = amt.group(0)
        end = amt.end()
        value = float(amt.group(1)) * (10000 if "万" in amt.group(2) else 1)

        if self.allowed_amounts is None or value <= 0 or _amount_allowed(value, self.allowed_amounts):
            self._emit(out, text)
            return end

        tail = self.buf[end:]
        if not final and len(tail) < _AMOUNT_LOOKAHEAD and not any(c in tail for c in _SENT_END):
            return i

        window = _sentence_tail(self.ctx)[-160:] + text + tail[:_AMOUNT_LOOKAHEAD]
        if _AMOUNT_DENIAL.search(window):
            self._emit(out, text)
            return end

        self._emit(out, _AMOUNT_PLACEHOLDER)
        self._hit("金额无出处", text, _AMOUNT_PLACEHOLDER)
        return end

    def summary(self) -> dict:
        articles = [h for h in self.hits if h["rule"] == "条号未核验"]
        amounts = [h for h in self.hits if h["rule"] == "金额无出处"]
        return {
            "mode": "phrase_suppress",
            "constraint": "equivalent",  # 等效实现，不是 constrained decoding
            "suppressed_articles": len(articles),
            "suppressed_amounts": len(amounts),
            "hits": self.hits,
        }


def _amount_allowed(value: float, pool: set[float]) -> bool:
    return any(abs(value - a) <= max(1.0, value * 0.01) for a in pool)


# ---------- 闭集条号选择工具（真约束：参数 enum 只允许检索命中的条号）----------

SELECT_CITATIONS_TOOL = "select_citations"


def citation_tool_schema(allowed_articles) -> dict:
    """把本次检索命中的条号做成工具参数 enum。

    这不是「提示模型别乱写」，而是标准 tools 协议里的参数约束：
    模型必须先调用本工具，返回的每个条号都必须来自 enum。
    """
    items = sorted({str(a) for a in (allowed_articles or ()) if str(a).strip()})
    return {
        "type": "function",
        "function": {
            "name": SELECT_CITATIONS_TOOL,
            "description": (
                "从本次检索实际返回的条号中选择回答将要引用的条号。"
                "只能从给定列表中选择，不得新增列表外的条号；"
                "若本次结论不需要引用具体条文，返回空数组。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "articles": {
                        "type": "array",
                        "items": {"type": "string", "enum": items},
                        "description": "将要引用的条号（按引用顺序，最多 5 条）",
                    }
                },
                "required": ["articles"],
                "additionalProperties": False,
            },
        },
    }


def parse_citation_selection(raw_args: str | dict | None, allowed_articles) -> dict:
    """解析 select_citations 的返回，并把 enum 外的值挡掉（防御端点未严格执行）。

    返回 {"selected": [...], "rejected": [...], "ok": bool}。
    """
    allowed = {str(a) for a in (allowed_articles or ())}
    if isinstance(raw_args, dict):
        args = raw_args
    else:
        try:
            import json
            args = json.loads(raw_args or "{}")
        except (json.JSONDecodeError, TypeError):
            args = {}

    picked: list[str] = []
    rejected: list[str] = []
    for item in args.get("articles") or []:
        text = str(item).strip()
        if not text:
            continue
        if text in allowed and text not in picked:
            picked.append(text)
        elif text not in allowed:
            rejected.append(text)
    return {"selected": picked, "rejected": rejected, "ok": bool(picked)}
