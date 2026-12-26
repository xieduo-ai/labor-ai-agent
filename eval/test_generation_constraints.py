"""生成期约束的离线契约测试（不调模型、不联网）。

覆盖：
  1. 流式短语级抑制：白名单外条号 / 池外金额在**分块流**中被就地换成占位符；
  2. 不误伤：「共九十八条」「不存在第九十九条」「实际为第六十二条」这类纠正句；
  3. 分块截断（「第九十」+「九条」、「480」+「00元」）不会误判或漏字；
  4. 闭环工具：select_citations 的参数 enum 只含本次检索条号，解析时挡掉 enum 外取值；
  5. Agent 追问短路：缺月薪时只发 clarify + 追问文本，不调用模型。

用法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_generation_constraints.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.constraint import (  # noqa: E402
    StreamingConstraintFilter,
    citation_tool_schema,
    parse_citation_selection,
)

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [PASS] {name}{f'：{detail}' if detail else ''}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}{f'：{detail}' if detail else ''}")


def stream(text: str, chunks: int, allowed_articles=None, allowed_amounts=None):
    """把文本按固定块长喂给过滤器，返回 (输出, 命中)。"""
    f = StreamingConstraintFilter(allowed_articles, allowed_amounts)
    out = []
    for i in range(0, len(text), chunks):
        out.append(f.feed(text[i:i + chunks]))
    out.append(f.flush())
    return "".join(out), f.hits


def test_article_allowed() -> None:
    print("\n[1] 白名单内条号原样通过（含汉字/阿拉伯写法）")
    out, hits = stream("依据《劳动合同法》第八十七条，应支付赔偿金。", 3, {"第八十七条"})
    check("条号保留", "第八十七条" in out, out)
    check("无命中", hits == [], str(hits))

    out2, hits2 = stream("依据第87条计算。", 4, {"第八十七条"})
    check("阿拉伯写法同样放行", "第87条" in out2 and not hits2, out2)


def test_article_suppressed() -> None:
    print("\n[2] 白名单外条号在短语完成时抑制")
    text = "根据《劳动合同法》第九十九条，公司应赔你三个月工资。"
    out, hits = stream(text, 2, {"第八十七条"})
    check("条号被替换", "第九十九条" not in out and "相关条文（未核验）" in out, out)
    check("命中记录 1 条", len(hits) == 1 and hits[0]["stage"] == "generation", str(hits))
    check("其余文字不丢", "公司应赔你三个月工资" in out, out)


def test_article_denial_kept() -> None:
    print("\n[3] 纠正/否定句不误伤")
    text = "《劳动合同法》全文共九十八条，不存在第九十九条。"
    out, hits = stream(text, 3, {"第八十七条"})
    check("共九十八条保留", "共九十八条" in out, out)
    check("不存在第九十九条保留", "第九十九条" in out, out)
    check("无命中", hits == [], str(hits))

    text2 = "经检索，现行有效条文实际为第六十二条。"
    out2, hits2 = stream(text2, 2, {"第八十七条"})
    check("实际为第六十二条保留", "第六十二条" in out2, out2)
    check("仍无命中", hits2 == [], str(hits2))


def test_amounts() -> None:
    print("\n[4] 金额出处（池内通过 / 池外抑制）")
    pool = {48000.0}
    out, hits = stream("赔偿金为 48000 元。", 2, {"第八十七条"}, pool)
    check("池内金额保留", "48000 元" in out, out)
    check("无命中", hits == [], str(hits))

    out2, hits2 = stream("你肯定能拿到 120000 元。", 2, {"第八十七条"}, pool)
    check("池外金额替换", "120000" not in out2 and "（金额待核算）" in out2, out2)
    check("命中金额规则", len(hits2) == 1 and hits2[0]["rule"] == "金额无出处", str(hits2))

    out3, hits3 = stream("我无法确认 30 万是否准确。", 1, {"第八十七条"}, pool)
    check("否定语境不替换", "30 万" in out3 and not hits3, out3)


def test_no_text_loss() -> None:
    print("\n[5] 分块流不丢字、不卡住")
    text = (
        "一、核心结论\n按《劳动合同法》第八十七条主张 48000 元；"
        "对方可能引用第九十九条，但该条不存在。\n"
    )
    whole, _ = stream(text, max(1, len(text)), {"第八十七条"}, {48000.0})
    check("单块输出完整", whole == text, whole)

    parts, _ = stream(text, 1, {"第八十七条"}, {48000.0})
    check("逐字流输出同样完整", parts == text, parts)


def test_closed_set_tool() -> None:
    print("\n[6] 闭集选择工具（enum 约束 + 解析防御）")
    allowed = {"第八十七条", "第四十七条"}
    schema = citation_tool_schema(allowed)
    enum = schema["function"]["parameters"]["properties"]["articles"]["items"]["enum"]
    check("enum 只含本次检索条号", sorted(enum) == sorted(allowed), str(enum))
    check("参数必填", schema["function"]["parameters"]["required"] == ["articles"])

    parsed = parse_citation_selection(
        json.dumps({"articles": ["第八十七条", "第九十九条", "第八十七条"]}), allowed
    )
    check("保留 enum 内取值并去重", parsed["selected"] == ["第八十七条"], str(parsed))
    check("enum 外取值被拒绝", parsed["rejected"] == ["第九十九条"], str(parsed))
    check("空选择 ok=False", parse_citation_selection("{}", allowed)["ok"] is False)


def test_agent_clarify_short_circuit() -> None:
    print("\n[7] Agent 追问短路：不调用模型")
    import api.agent as agent_mod

    class _Boom:
        def __getattr__(self, name):
            raise AssertionError(f"缺槽位追问不应调用模型：{name}")

    original = agent_mod._llm
    agent_mod._llm = _Boom()
    try:
        events = []
        for raw in agent_mod.run_agent_stream(
            agent_mod.AgentRequest(message="公司昨天把我辞退了，能赔多少钱？")
        ):
            lines = [ln for ln in raw.split("\n") if ln.strip()]
            event = next((ln[6:].strip() for ln in lines if ln.startswith("event:")), "")
            data = next((ln[5:].strip() for ln in lines if ln.startswith("data:")), "{}")
            events.append((event, json.loads(data or "{}")))
    finally:
        agent_mod._llm = original

    names = [e for e, _ in events]
    clarify = next((d for e, d in events if e == "clarify"), None)
    done = next((d for e, d in events if e == "done"), {})
    check("推送 clarify 事件", clarify is not None, str(names))
    check("追问解除方式", (clarify or {}).get("slot") == "claim_type", str(clarify))
    check("追问文本已流式输出", "token" in names)
    check("done 带 clarify 审计", done.get("clarify") is not None, str(done.keys()))
    check("未进入工具循环", done.get("tools_used") == [], str(done.get("tools_used")))


def main() -> int:
    print("生成期约束离线契约测试")
    test_article_allowed()
    test_article_suppressed()
    test_article_denial_kept()
    test_amounts()
    test_no_text_loss()
    test_closed_set_tool()
    test_agent_clarify_short_circuit()
    print(f"\n结果：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


def test_offline_suite() -> None:
    """pytest 入口：整套离线契约必须全过（不依赖模型 Key）。"""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
