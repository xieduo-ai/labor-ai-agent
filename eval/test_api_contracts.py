"""关键链路契约测试（不调模型、不联网、不依赖 httpx）。

覆盖对象是「前端会直接用到的那些入口」，而不是检索/计算内部：
  - /api/health 探活字段
  - /api/calc 三个代表性场景 + 阈值/参数校验
  - /api/qa 领域外短路（必须零模型调用、零法条返回）
  - /api/agent/stream 领域外短路的事件序列（domain → token → done）
  - /api/review_text 过短文本必须 4xx，不能进入审查管线

为什么直接调函数而不是起 HTTP：
  项目环境里没有 httpx，FastAPI 的 TestClient 用不了；而这些端点本身就是
  普通函数 / 生成器，直接调用能把契约锁死，且不需要额外的测试依赖。

用法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_api_contracts.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi import HTTPException  # noqa: E402

import main  # noqa: E402
from api.agent import AgentRequest, run_agent_stream  # noqa: E402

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


def parse_sse(raw: str) -> list[dict]:
    """把一帧 SSE 文本解析成 {event, ...data}。"""
    event = ""
    data = ""
    for line in raw.split("\n"):
        if line.startswith("event: "):
            event = line[7:].strip()
        elif line.startswith("data: "):
            data += line[6:]
    if not event:
        return []
    try:
        return [{"event": event, **json.loads(data or "{}")}]
    except json.JSONDecodeError:
        return [{"event": event, "_raw": data}]


# ---------- 1. 探活 ----------

def test_health() -> None:
    print("\n[1] /api/health")
    body = main.health()
    check("返回 ok", body.get("status") == "ok", str(body.get("status")))
    check("带服务名", body.get("service") == "labor-ai-agent", str(body.get("service")))


# ---------- 2. 计算器入口 ----------

def test_calc() -> None:
    print("\n[2] /api/calc")
    # 违法解除 2N：8000 × 3 年 × 2 = 48000
    r = main.calc(main.CalcRequest(monthly_wage=8000, work_years=3, scenario="illegal"))
    check("违法解除 2N", round(float(r["amount"])) == 48000, f"amount={r['amount']}")

    # 协商解除 N：8000 × 3 = 24000
    r = main.calc(main.CalcRequest(monthly_wage=8000, work_years=3, scenario="negotiate"))
    check("协商解除 N", round(float(r["amount"])) == 24000, f"amount={r['amount']}")

    # 三倍封顶：月薪 5 万、社平 1 万、15 年 → 基数 3 万 × 12 年 = 36 万
    r = main.calc(main.CalcRequest(
        monthly_wage=50000, work_years=15, scenario="negotiate", local_avg_wage=10000
    ))
    check("三倍封顶生效", bool(r.get("capped")), f"capped={r.get('capped')}")
    check("封顶后金额 36 万", round(float(r["amount"])) == 360000, f"amount={r['amount']}")

    # 参数不合法必须以 4xx 暴露，不能静默算一个错数
    try:
        main.calc(main.CalcRequest(monthly_wage=-1, work_years=3, scenario="illegal"))
        check("非法参数抛 4xx", False, "没有抛异常")
    except HTTPException as e:
        check("非法参数抛 4xx", 400 <= e.status_code < 500, f"status={e.status_code}")


# ---------- 3. 问答领域外短路 ----------

def test_qa_out_of_domain() -> None:
    print("\n[3] /api/qa 领域外短路")
    res = main.qa(main.QARequest(question="房东不退我押金还把锁换了，怎么办"))
    check("标记为领域外", res.in_domain is False, f"in_domain={res.in_domain}")
    check("不返回任何法条", res.sources == [], f"sources={len(res.sources)}")
    check("给出边界说明", "不在劳动关系领域" in res.answer or "不属于劳动关系领域" in res.answer)


def test_qa_empty_question() -> None:
    print("\n[4] /api/qa 空问题")
    try:
        main.qa(main.QARequest(question="   "))
        check("空问题 4xx", False, "没有抛异常")
    except HTTPException as e:
        check("空问题 4xx", e.status_code == 400, f"status={e.status_code}")


# ---------- 4. Agent 流式事件契约 ----------

def _collect(req: AgentRequest) -> list[dict]:
    events: list[dict] = []
    for raw in run_agent_stream(req):
        events.extend(parse_sse(raw))
    return events


def test_agent_out_of_domain() -> None:
    print("\n[5] /api/agent/stream 领域外短路")
    events = _collect(AgentRequest(message="我买了二手房，卖家反悔不卖了，能要违约金吗"))
    names = [e["event"] for e in events]
    check("首帧是 domain", names[0] == "domain", f"first={names[0]}")
    check("domain 标记领域外", events[0].get("in_domain") is False)
    check("没有任何工具调用", "step" not in names, f"events={sorted(set(names))}")
    check("没有检索白名单", not events[-1].get("citation_audit"), str(events[-1].get("citation_audit")))
    check("末帧是 done", names[-1] == "done", f"last={names[-1]}")
    check("有正文输出", "token" in names)
    check("轮次为 0", events[-1].get("rounds") == 0, f"rounds={events[-1].get('rounds')}")


def test_agent_empty_message() -> None:
    print("\n[6] /api/agent/stream 空消息")
    resp = main.agent_router  # 仅确认路由已注册，避免 import 未使用
    check("agent 路由已挂载", resp is not None)
    from api.agent import agent_stream
    out = agent_stream(AgentRequest(message="  "))
    check("空消息返回事件流", hasattr(out, "body_iterator"))


# ---------- 5. 合同审查入口 ----------

def test_review_text_too_short() -> None:
    print("\n[7] /api/review_text 过短")
    # review_text 是 async def，必须真正 await 才会走到参数校验
    try:
        asyncio.run(main.review_text(main.ReviewTextRequest(text="太短")))
        check("过短文本 4xx", False, "没有抛异常")
    except HTTPException as e:
        check("过短文本 4xx", e.status_code == 400, f"status={e.status_code}")


# ---------- 6. 多源融合入口 ----------

def _fuse_table() -> dict:
    return {
        "slots": [
            {
                "key": "monthly_wage", "label": "月薪", "status": "conflict",
                "value": None, "display": None,
                "candidates": [
                    {"source_id": "src-1", "display": "6500 元/月", "quote": "应发6500", "value": 6500},
                    {"source_id": "src-2", "display": "8000 元/月", "quote": "月薪8000", "value": 8000},
                ],
            },
            {
                "key": "start_date", "label": "入职日期", "status": "missing",
                "value": None, "display": None, "candidates": [],
            },
        ],
        "conflicts": [
            {"slot": "monthly_wage", "label": "月薪",
             "values": ["6500 元/月", "8000 元/月"], "candidates": []},
        ],
        "summary": {"sources": 2, "dropped": 0, "slots": 1, "agreed": 0, "conflicts": 1, "missing": 1},
    }


def test_fuse_resolve() -> None:
    print("\n[8] /api/fuse/resolve 写回与非法来源")
    res = main.fuse_resolve(main.FuseResolveRequest(
        table=_fuse_table(), decisions={"monthly_wage": "src-1"},
    ))
    slot = res["table"]["slots"][0]
    check("写回选中值", slot["value"] == 6500, slot["value"])
    check("状态变为 resolved", slot["status"] == "resolved", slot["status"])
    check("冲突已清空", res["table"]["conflicts"] == [], res["table"]["conflicts"])
    check("applied 记录槽位", res["applied"] == ["monthly_wage"], res["applied"])

    bad = main.fuse_resolve(main.FuseResolveRequest(
        table=_fuse_table(), decisions={"monthly_wage": "src-9"},
    ))
    check("非法来源被拒绝", bad["applied"] == [] and bool(bad["rejected"]), bad)

    try:
        main.fuse_resolve(main.FuseResolveRequest(table={"slots": "oops"}, decisions={}))
        check("结构错误 4xx", False, "没有抛异常")
    except HTTPException as e:
        check("结构错误 4xx", e.status_code == 400, f"status={e.status_code}")


def test_fuse_stream_empty() -> None:
    print("\n[9] /api/fuse/stream 空材料")
    from api.fuse_stream import stream_fuse
    frames = list(stream_fuse([], [], [], ""))
    events = [parse_sse(f)[0] for f in frames]
    check("空材料返回 error", events[0]["event"] == "error", events[0])
    check("错误信息可读", "至少" in events[0]["message"], events[0]["message"])


def main_run() -> int:
    test_health()
    test_calc()
    test_qa_out_of_domain()
    test_qa_empty_question()
    test_agent_out_of_domain()
    test_agent_empty_message()
    test_review_text_too_short()
    test_fuse_resolve()
    test_fuse_stream_empty()
    print(f"\n结果：通过 {PASS} 项，失败 {FAIL} 项")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main_run())
