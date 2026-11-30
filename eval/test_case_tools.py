"""Agent 案件工具的确定性回归测试（不调模型）。

覆盖：analyze_case 建档/金额/待补事实、case_strategy 主张与风险、
generate_document 生成并落库、非法入参报错、call_tool 分发。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_case_tools.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 必须在导入 case_store 之前指定临时库，避免污染真实数据
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CASE_DB_PATH"] = str(Path(_TMP.name) / "cases.sqlite3")

from src import case_store  # noqa: E402
from src.tools import (  # noqa: E402
    CASE_DOC_TYPES,
    TOOL_IMPL,
    TOOL_LABELS,
    TOOL_SCHEMAS,
    analyze_case_tool,
    call_tool,
    case_strategy_tool,
    generate_document_tool,
)

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


TEXT = "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退，没有提前通知。"


def main() -> int:
    print("\n[1] analyze_case 建档")
    result = analyze_case_tool(TEXT)
    case_id = result.get("case_id", "")
    check(bool(case_id), "返回 case_id")
    check(result.get("saved_version") == 1, "首次登记为 v1", str(result.get("saved_version")))
    check(len(result.get("issues", [])) >= 1, "识别出焦点", str(result.get("issues")))
    amounts = result.get("amounts", [])
    check(any(abs((a.get("result") or 0) - 80000) < 0.01 for a in amounts),
          "金额来自确定性计算器（2N=80000）", str(amounts))
    check(bool(result.get("deadlines")), "派生仲裁时效等期限")
    check(bool(result.get("events")), "派生事件时间线")
    check(case_store.load(case_id) is not None, "案件已落库，可被读取")

    print("\n[2] 不编事实")
    thin = analyze_case_tool("公司把我辞退了，没给赔偿。")
    check("error" not in thin, "短叙述仍可分析", str(thin))
    check(not thin.get("amounts"), "没给工资和工龄时不产生金额", str(thin.get("amounts")))
    check(bool(thin.get("next_questions") or thin.get("missing_facts")),
          "列出待补充事实/追问")
    check("error" in analyze_case_tool("辞退了"), "叙述过短报错")
    # 清理不受影响的临时案件
    case_store.delete(thin["case_id"])

    print("\n[3] case_strategy")
    strategy = case_strategy_tool(case_id)
    check(strategy.get("case_id") == case_id, "返回同一案件")
    plan = strategy.get("claim_plan", {})
    check(bool(plan.get("primary")), "主方案有主张", str(plan.get("primary")))
    check(plan.get("total_primary", 0) > 0, "主方案合计大于 0", str(plan.get("total_primary")))
    risk = strategy.get("risk", {})
    check("score" in risk and "level" in risk, "风险评分可解释", str(risk))
    check(strategy.get("settlement", {}).get("high", 0) >= plan.get("total_primary", 0) - 0.01,
          "可主张区间上限不小于主方案")
    check("error" in case_strategy_tool("case_missing"), "不存在案件报错")

    print("\n[4] generate_document")
    doc = generate_document_tool(case_id, "arbitration_application")
    check(doc.get("doc_type") == "arbitration_application", "生成仲裁申请书")
    check("仲裁请求" in doc.get("content", ""), "正文含仲裁请求")
    check("80,000" in doc.get("content", ""), "金额与计算器一致")
    check(doc.get("saved_version", 0) >= 2, "文书落库且版本递增", str(doc.get("saved_version")))
    reloaded = case_store.load(case_id)
    check(reloaded is not None and len(reloaded.documents) == 1, "文书挂到案件上")

    evidence = generate_document_tool(case_id, "evidence_list")
    check("证据清单" in evidence.get("content", ""), "可生成证据清单")
    bad = generate_document_tool(case_id, "review_report")
    check("error" in bad and bad.get("supported_doc_types") == list(CASE_DOC_TYPES),
          "不支持的文书类型给出可选清单", str(bad))
    check("error" in generate_document_tool("case_missing", "arbitration_application"),
          "不存在案件报错")

    print("\n[5] 注册与分发")
    names = {s["function"]["name"] for s in TOOL_SCHEMAS}
    for name in ("analyze_case", "case_strategy", "generate_document"):
        check(name in names and name in TOOL_IMPL and name in TOOL_LABELS,
              f"{name} 已注册 schema/实现/标签")
    via_call = call_tool("case_strategy", {"case_id": case_id})
    check(via_call.get("case_id") == case_id, "call_tool 可分发新工具")
    check("error" in call_tool("generate_document", {"case_id": case_id, "doc_type": "bad"}),
          "call_tool 把参数错误转成 error，不崩溃")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
