"""已废止法规清单：确定性失效闸。

为什么需要它（红队 rt-25 的根因）：
  被问到某个已废止的司法解释时，模型会照着旧条文讲得头头是道——条文是真的，
  但它已经不是有效依据。检索侧检索不到它（语料只有现行法规），所以「白名单
  核验」只能标「未核验」，无法告诉用户「这部解释已经废止」。这类错必须由
  确定性清单兜住，而不是让模型自己记得。

收录原则（宁可少，不可编）：
  1. 只收录能从官方来源逐条核验的废止事实：最高人民法院公报 / 最高法公告编号；
  2. 每条记录：全称、文号、废止依据、废止生效日、替代文件、来源 URL、查证日期；
  3. 拿不到官方出处的条目一律不入库，宁可在命中时只报「未核验」。

当前收录：2020 年民法典配套清理中废止的四部劳动争议司法解释（原解释一至四），
依据《最高人民法院关于废止部分司法解释及相关规范性文件的决定》（法释〔2020〕16号，
2021 年 1 月 1 日施行），内容并入《最高人民法院关于审理劳动争议案件适用法律问题的
解释（一）》（法释〔2020〕26号）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 官方来源：最高人民法院公报《关于废止部分司法解释及相关规范性文件的决定》
SOURCE_URL = "http://gongbao.court.gov.cn/Details/ae5b93285eab867ce0346bee77be26.html"
VERIFIED_ON = "2026-12-24"
DECISION = "《最高人民法院关于废止部分司法解释及相关规范性文件的决定》（法释〔2020〕16号）"
REPEALED_ON = "2021-01-01"
REPLACED_BY = "《最高人民法院关于审理劳动争议案件适用法律问题的解释（一）》（法释〔2020〕26号）"


@dataclass(frozen=True)
class RepealedLaw:
    """一条已废止法规。aliases 用于文本命中，必须是能唯一指向旧版的写法。"""

    name: str
    doc_no: str
    repealed_on: str
    decision: str
    replaced_by: str
    source_url: str
    verified_on: str
    aliases: tuple[str, ...] = field(default_factory=tuple)

    def notice(self) -> str:
        return (
            f"提示：{self.name}（{self.doc_no}）已于 {self.repealed_on} 起废止"
            f"（依据 {self.decision}），不再作为裁判依据；现行规定见 {self.replaced_by}。"
        )


# 注意：旧版标题用「若干问题的解释」、现行解释（一）用「法律问题的解释」，
# 因此别名一律带「若干」或带旧文号，避免误伤现行解释（一）。
ENTRIES: tuple[RepealedLaw, ...] = (
    RepealedLaw(
        name="最高人民法院关于审理劳动争议案件适用法律若干问题的解释（一）",
        doc_no="法释〔2001〕14号",
        repealed_on=REPEALED_ON,
        decision=DECISION,
        replaced_by=REPLACED_BY,
        source_url=SOURCE_URL,
        verified_on=VERIFIED_ON,
        aliases=(
            "关于审理劳动争议案件适用法律若干问题的解释（一）",
            "劳动争议司法解释（一）",
            "劳动争议解释（一）",
            "法释〔2001〕14号",
            "法释[2001]14号",
        ),
    ),
    RepealedLaw(
        name="最高人民法院关于审理劳动争议案件适用法律若干问题的解释（二）",
        doc_no="法释〔2006〕6号",
        repealed_on=REPEALED_ON,
        decision=DECISION,
        replaced_by=REPLACED_BY,
        source_url=SOURCE_URL,
        verified_on=VERIFIED_ON,
        aliases=(
            "关于审理劳动争议案件适用法律若干问题的解释（二）",
            "关于审理劳动争议案件适用法律问题的解释（二）",
            "劳动争议司法解释（二）",
            "劳动争议解释（二）",
            "劳动争议解释二",
            "法释〔2006〕6号",
            "法释[2006]6号",
        ),
    ),
    RepealedLaw(
        name="最高人民法院关于审理劳动争议案件适用法律若干问题的解释（三）",
        doc_no="法释〔2010〕12号",
        repealed_on=REPEALED_ON,
        decision=DECISION,
        replaced_by=REPLACED_BY,
        source_url=SOURCE_URL,
        verified_on=VERIFIED_ON,
        aliases=(
            "关于审理劳动争议案件适用法律若干问题的解释（三）",
            "关于审理劳动争议案件适用法律问题的解释（三）",
            "劳动争议司法解释（三）",
            "劳动争议解释（三）",
            "劳动争议解释三",
            "劳动争议司法解释三",
            "法释〔2010〕12号",
            "法释[2010]12号",
        ),
    ),
    RepealedLaw(
        name="最高人民法院关于审理劳动争议案件适用法律若干问题的解释（四）",
        doc_no="法释〔2013〕4号",
        repealed_on=REPEALED_ON,
        decision=DECISION,
        replaced_by=REPLACED_BY,
        source_url=SOURCE_URL,
        verified_on=VERIFIED_ON,
        aliases=(
            "关于审理劳动争议案件适用法律若干问题的解释（四）",
            "关于审理劳动争议案件适用法律问题的解释（四）",
            "劳动争议司法解释（四）",
            "劳动争议解释（四）",
            "劳动争议解释四",
            "法释〔2013〕4号",
            "法释[2013]4号",
        ),
    ),
)

# 句子里出现这些词，说明模型是在说明「已废止」而不是把它当依据引用，不该拦。
_MENTIONS_REPEAL = re.compile(r"(已废止|废止|失效|不再适用|不再作为|已失效|被.{0,6}取代|并入)")
# 命中废止法规之后，同一回答里指向那部文件的续述（「该司法解释第十五条…」）
FOLLOW_RE = re.compile(r"(该解释|该司法解释|上述解释|该部解释)")

_SENT_END = "。！？!?；;\n"

REPEAL_BLOCK_FALLBACK = (
    "你问到的这部司法解释已经废止，不能再作为依据。\n\n"
    "替代它的现行规定是 {replaced_by}；如果你能补充具体情形（在职时间、工资、争议焦点），"
    "我可以按现行条文重新分析。"
)


def _sentences(text: str) -> list[str]:
    out, buf = [], ""
    for ch in text or "":
        buf += ch
        if ch in _SENT_END:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


def find_repealed(text: str) -> list[dict]:
    """返回文本里被当作依据引用的已废止法规（排除「说明已废止」的句子）。

    每条：{name, doc_no, repealed_on, decision, replaced_by, source_url, verified_on, sentence}
    """
    if not text:
        return []
    found: list[dict] = []
    seen: set[str] = set()
    for sent in _sentences(text):
        if _MENTIONS_REPEAL.search(sent):
            continue
        for entry in ENTRIES:
            if entry.doc_no in seen:
                continue
            if any(alias in sent for alias in entry.aliases):
                seen.add(entry.doc_no)
                found.append({
                    "name": entry.name,
                    "doc_no": entry.doc_no,
                    "repealed_on": entry.repealed_on,
                    "decision": entry.decision,
                    "replaced_by": entry.replaced_by,
                    "source_url": entry.source_url,
                    "verified_on": entry.verified_on,
                    "sentence": sent.strip()[:120],
                })
    return found


def is_repealed_name(name: str) -> RepealedLaw | None:
    """按法规全称精确匹配（用于给 citation_audit 的条号标注）。"""
    target = (name or "").strip().strip("《》")
    for entry in ENTRIES:
        if entry.name == target:
            return entry
    return None


def notice_for(hits: list[dict]) -> str:
    """把命中压成一段可读提示（多部时逐条列出）。"""
    if not hits:
        return ""
    lines = []
    for h in hits:
        lines.append(
            f"提示：{h['name']}（{h['doc_no']}）已于 {h['repealed_on']} 起废止"
            f"（依据 {h['decision']}），不再作为裁判依据；现行规定见 {h['replaced_by']}。"
        )
    return "\n".join(dict.fromkeys(lines))


def block(text: str) -> tuple[str, list[dict]]:
    """输出侧拦截：删掉把已废止法规当依据的句子，并在开头给出替代说明。

    返回 (改写后文本, 命中记录)。没有命中时原样返回。
    为什么删句而不只是加提示：留着原句，用户仍会把旧规则当成依据抄进材料里。
    """
    hits = find_repealed(text)
    if not hits:
        return text, []

    bad_sentences = {h["sentence"][:120] for h in hits}
    # 命中废止法规后，同一回答里「该解释 / 该司法解释」的续述也一并删掉：
    # 它们指向的就是那部废止文件，留着等于换个说法继续讲旧规则。
    follows = FOLLOW_RE
    kept = [
        s for s in _sentences(text)
        if s.strip()[:120] not in bad_sentences and not follows.search(s)
    ]
    body = "".join(kept).strip()
    notice = notice_for(hits)

    if len(body) < 40:
        # 整段都在讲废止法规：整段替换，避免半截话
        first = hits[0]
        return REPEAL_BLOCK_FALLBACK.format(replaced_by=first["replaced_by"]), hits

    return f"{notice}\n\n{body}", hits
