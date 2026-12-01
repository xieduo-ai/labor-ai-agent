"""MCP Server 集成测试（真实 stdio 协议握手，不调模型）。

覆盖：
- 工具注册：8 个工具全部暴露，名称稳定；
- stdio 握手：initialize / tools/list / tools/call 真实走 MCP 协议；
- 金额仍由确定性计算器产生：calc_compensation 返回 40000，而非模型生成；
- 案件链路：analyze_case 落库返回 case_id → case_strategy 可读取；
- 缺口不猜：缺参数时返回 error，不返回金额。

跑法（用项目 conda 环境，需已安装 mcp）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_mcp_server.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CASE_DB_PATH"] = str(Path(_TMP.name) / "mcp_cases.sqlite3")
os.environ["PYTHONPATH"] = str(ROOT)

from mcp import ClientSession  # noqa: E402
from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: E402

import mcp_server  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


def _payload(result) -> dict:
    """把 CallToolResult 统一成 dict：优先结构化输出，其次解析首个文本块。"""
    data = getattr(result, "structured_content", None)
    if isinstance(data, dict):
        return data
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"text": text}
    return {}


async def _run() -> None:
    print("\n[1] 工具注册（进程内）")
    tools = await mcp_server.mcp.list_tools()
    names = sorted(t.name for t in tools)
    expected = sorted([
        "search_law", "calc_compensation", "assess_employment_relation", "review_contract",
        "analyze_case", "case_strategy", "generate_document", "draft_arbitration_letter",
    ])
    check(names == expected, "8 个 MCP 工具全部注册", str(names))

    print("\n[2] stdio 协议握手")
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / "mcp_server.py")],
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        cwd=str(ROOT),
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init = await session.initialize()
            check(bool(init.server_info), "initialize 成功", str(init.server_info))
            listed = await session.list_tools()
            check(len(listed.tools) == 8, "tools/list 返回 8 个工具", str(len(listed.tools)))

            print("\n[3] 金额由确定性计算器产生")
            r = await session.call_tool(
                "calc_compensation",
                {"monthly_wage": 8000, "work_years": 5, "scenario": "negotiate"},
            )
            data = _payload(r)
            check(data.get("amount") == 40000.0, "N = 40000", str(data.get("amount")))
            check("formula" in data, "返回计算公式", str(data)[:120])

            r2 = await session.call_tool(
                "calc_compensation",
                {"monthly_wage": 8000, "work_years": 5, "scenario": "illegal"},
            )
            check(_payload(r2).get("amount") == 80000.0, "2N = 80000", str(_payload(r2).get("amount")))

            print("\n[4] 案件链路：分析 → 策略")
            r3 = await session.call_tool(
                "analyze_case",
                {"text": "我干了5年月薪8000，因不能胜任工作被辞退，没提前通知。"},
            )
            case = _payload(r3)
            case_id = case.get("case_id")
            check(bool(case_id), "analyze_case 返回 case_id", str(case_id))
            check(
                any("不能胜任" in str(a.get("label")) for a in case.get("amounts", [])),
                "不能胜任路由到 N 场景",
                str(case.get("amounts")),
            )
            r4 = await session.call_tool("case_strategy", {"case_id": case_id})
            strategy = _payload(r4)
            check("claim_plan" in strategy or "error" not in strategy,
                  "case_strategy 可读取已登记案件", str(strategy)[:160])

            print("\n[5] 缺口不猜")
            r5 = await session.call_tool(
                "calc_compensation",
                {"monthly_wage": 0, "work_years": 0, "scenario": "negotiate"},
            )
            bad = _payload(r5)
            check("error" in bad, "缺参数返回 error 而不是 0 元", str(bad)[:160])


def main() -> int:
    asyncio.run(_run())
    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
