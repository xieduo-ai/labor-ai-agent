"""劳动法 AI · MCP Server（stdio / streamable-http）

把案件内核以 MCP 工具的形式暴露给外部 Agent（Claude Desktop、Cursor、Trae 等）：
外部模型可直接调用「检索法条 / 算赔偿 / 审合同 / 建案件 / 出文书」，金额与法条
仍然只由本项目内的确定性与闭集逻辑产生，外部模型不参与算数。

用法
----
    # stdio（MCP 客户端默认方式）
    E:\\Anaconda\\envs\\laborai\\python.exe mcp_server.py

    # streamable-http（远程接入，默认 127.0.0.1:8765）
    $env:MCP_TRANSPORT="streamable-http"; E:\\Anaconda\\envs\\laborai\\python.exe mcp_server.py

MCP 客户端配置示例（stdio）：
    {
      "mcpServers": {
        "labor-ai": {
          "command": "E:/Anaconda/envs/laborai/python.exe",
          "args": ["E:/projects/labor-ai-agent/mcp_server.py"],
          "env": {"PYTHONPATH": "E:/projects/labor-ai-agent"}
        }
      }
    }
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp.server.mcpserver import MCPServer  # noqa: E402

from src.tools import (  # noqa: E402
    analyze_case_tool,
    assess_employment_relation,
    calc_compensation_tool,
    case_strategy_tool,
    draft_arbitration_letter,
    generate_document_tool,
    review_contract_tool,
    search_law,
)

mcp = MCPServer(
    name="labor-ai-agent",
    version="1.0.0",
    instructions=(
        "中国劳动法案件内核。金额只由确定性计算器产生，法条只来自闭集知识库；"
        "事实不足时返回缺口与追问，不猜测。建议顺序：先 search_law 查依据，"
        "再用 analyze_case 建案件（会落库并返回 case_id），随后 case_strategy 出策略、"
        "generate_document 出文书。"
    ),
)


@mcp.tool(
    name="search_law",
    description="检索中国劳动法律法规条文（闭集知识库，返回法律名/条号/原文/相关度）。",
)
def search_law_tool(query: str, top_k: int = 5) -> dict:
    return search_law(query=query, top_k=top_k)


@mcp.tool(
    name="calc_compensation",
    description=(
        "计算经济补偿 N、违法解除赔偿金 2N、代通知金、二倍工资、加班费、工伤等。"
        "只做确定性计算，参数不足会返回错误与缺失项，不会估算。"
        "scenario 取值：illegal(违法解除2N) / negotiate(协商或到期N) / incompetent / "
        "objective / layoff / medical / probation_fail / serious_violation / "
        "double_wage / annual_leave / overtime / work_injury / probation_compensation / "
        "wage_arrears / non_compete_compensation / service_period_penalty / refund / "
        "minimum_wage / maternity。"
    ),
)
def calc_compensation(
    monthly_wage: float = 0.0,
    work_years: float = 0.0,
    scenario: str = "illegal",
    local_avg_wage: float | None = None,
    advance_notice: bool = False,
    unsigned_months: float = 11.0,
    leave_days: float = 0.0,
    hrs_normal: float = 0.0,
    hrs_rest: float = 0.0,
    hrs_legal: float = 0.0,
    injury_grade: int = 10,
    contract_months: float = 0.0,
    unfixed_term: bool = False,
    probation_months: float = 0.0,
    probation_served_months: float | None = None,
    regular_wage: float | None = None,
    unpaid_amount: float = 0.0,
    unpaid_months: float = 0.0,
    non_compete_months: float = 1.0,
    local_min_wage: float = 0.0,
    training_cost: float = 0.0,
    service_months: float = 0.0,
    service_remaining_months: float = 0.0,
    deposit_amount: float = 0.0,
    min_wage_months: float = 1.0,
) -> dict:
    return calc_compensation_tool(
        monthly_wage=monthly_wage,
        work_years=work_years,
        scenario=scenario,
        local_avg_wage=local_avg_wage,
        advance_notice=advance_notice,
        unsigned_months=unsigned_months,
        leave_days=leave_days,
        hrs_normal=hrs_normal,
        hrs_rest=hrs_rest,
        hrs_legal=hrs_legal,
        injury_grade=injury_grade,
        contract_months=contract_months,
        unfixed_term=unfixed_term,
        probation_months=probation_months,
        probation_served_months=probation_served_months,
        regular_wage=regular_wage,
        unpaid_amount=unpaid_amount,
        unpaid_months=unpaid_months,
        non_compete_months=non_compete_months,
        local_min_wage=local_min_wage,
        training_cost=training_cost,
        service_months=service_months,
        service_remaining_months=service_remaining_months,
        deposit_amount=deposit_amount,
        min_wage_months=min_wage_months,
    )


@mcp.tool(
    name="assess_employment_relation",
    description="判断是否构成劳动关系（仅依据用户原话，不采信模型补述）。facts 传事实描述文本。",
)
def assess_relation(facts: str) -> dict:
    return assess_employment_relation(facts=facts)


@mcp.tool(
    name="review_contract",
    description="逐条审查劳动合同，返回风险条款、依据与修订建议（closed-set 引用）。",
)
def review_contract(contract_text: str) -> dict:
    return review_contract_tool(contract_text=contract_text)


@mcp.tool(
    name="analyze_case",
    description=(
        "把事实经过变成结构化案件：争议焦点、要件、期限、金额、缺口与追问，并落库返回 case_id。"
        "只做确定性解析，不调用模型。"
    ),
)
def analyze_case(text: str, region: str = "", save: bool = True, max_issues: int = 5) -> dict:
    return analyze_case_tool(text=text, region=region, save=save, max_issues=max_issues)


@mcp.tool(
    name="case_strategy",
    description="读取已登记案件，返回主张组合（互斥救济择一）、风险评分与可主张区间。",
)
def case_strategy(case_id: str) -> dict:
    return case_strategy_tool(case_id=case_id)


@mcp.tool(
    name="generate_document",
    description=(
        "基于已登记案件生成文书并保存；支持 evidence_list / arbitration_application / "
        "forced_resignation_notice / demand_letter。缺事实处写「待补充」，不编内容。"
    ),
)
def generate_document(case_id: str, doc_type: str = "arbitration_application") -> dict:
    return generate_document_tool(case_id=case_id, doc_type=doc_type)


@mcp.tool(
    name="draft_arbitration_letter",
    description="根据当事人陈述直接起草仲裁申请书草稿（不落库）。",
)
def draft_letter(facts: str) -> dict:
    return draft_arbitration_letter(facts=facts)


def main() -> None:
    transport = os.environ.get("MCP_TRANSPORT", "stdio").strip() or "stdio"
    if transport == "stdio":
        mcp.run("stdio")
        return
    host = os.environ.get("MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("MCP_PORT", "8765"))
    mcp.run("streamable-http", host=host, port=port)


if __name__ == "__main__":
    main()
