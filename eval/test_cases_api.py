"""案件工作台 API 回归测试（直接调用路由函数，不依赖 httpx/TestClient）。

覆盖：分析落库、列表/详情、续办沿用焦点并重算金额、生成文书、版本列表、
回滚、删除、参数与 404/400 错误分支、返回体可 JSON 序列化。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_cases_api.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 必须在导入 api.cases 之前指定临时库，避免测试污染 data/cases/
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CASE_DB_PATH"] = str(Path(_TMP.name) / "cases.sqlite3")

from fastapi import HTTPException  # noqa: E402

from api.cases import (  # noqa: E402
    AnalyzeRequest,
    DocumentRequest,
    EvidenceRequest,
    analyze,
    create_document,
    delete_case,
    export_document_file,
    get_case,
    list_cases,
    list_versions,
    rollback,
    update_evidence,
)

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


def expect_http(status: int, fn, label: str) -> None:
    try:
        fn()
        check(False, label, "没有抛 HTTPException")
    except HTTPException as e:
        check(e.status_code == status, label, f"实际 {e.status_code}: {e.detail}")


TEXT = "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退，没有提前通知。"
FACTS = {
    "employment_start": "2020-01-01",
    "termination_date": "2025-01-01",
    "monthly_wage": 8000,
    "work_years": 5,
    "termination_reason": "无理由辞退",
}


def main() -> int:
    print("\n[1] 分析并落库")
    payload = analyze(AnalyzeRequest(text=TEXT, facts=FACTS, region="湖北", use_llm=False))
    case = payload["case"]
    case_id = case["case_id"]
    check(payload["saved"]["version"] == 1 and payload["saved"]["created"] is True,
          "首次分析落库为 v1", str(payload["saved"]))
    check(case["amounts"] and case["amounts"][0]["result"] == 80000, "金额 2N=80000")
    check(json.dumps(payload, ensure_ascii=False), "返回体可 JSON 序列化")

    print("\n[2] 列表与详情")
    rows = list_cases()["cases"]
    check(len(rows) == 1 and rows[0]["case_id"] == case_id, "列表返回摘要")
    detail = get_case(case_id)
    check(detail["case"]["case_id"] == case_id and detail["summary"]["issues"] >= 1,
          "详情返回完整案件与摘要")

    print("\n[3] 续办：沿用焦点、覆盖事实、保留身份")
    original_created = case["created_at"]
    original_title = case["title"]
    cont = analyze(AnalyzeRequest(
        case_id=case_id, text="补充：实际月薪是9000。",
        facts={"monthly_wage": 9000}, use_llm=False,
    ))
    check(cont["saved"]["version"] == 2, "续办后版本递增到 v2", str(cont["saved"]))
    check(cont["case"]["case_id"] == case_id, "沿用原 case_id")
    check(cont["case"]["title"] == original_title and cont["case"]["created_at"] == original_created,
          "保留原标题与创建时间")
    checks = [i["key"] for i in cont["case"]["issues"]]
    check("illegal_termination" in checks, "焦点沿用原案件", str(checks))
    amounts = cont["case"]["amounts"]
    check(any(a["result"] == 90000 for a in amounts), "按新月薪重算为 90000", str(amounts))
    events = cont["case"]["events"]
    check(len(events) == len({(e["label"], e["date"]) for e in events}),
          "续办后时间线不重复", str(events))

    print("\n[4] 生成文书")
    doc_payload = create_document(case_id, DocumentRequest(doc_type="arbitration_application"))
    check(doc_payload["document"]["doc_type"] == "arbitration_application", "生成仲裁申请书")
    check(doc_payload["saved"]["version"] == 3, "文书落库为 v3", str(doc_payload["saved"]))
    check("90,000" in doc_payload["document"]["content"], "文书金额与最新计算一致")
    after = get_case(case_id)["case"]
    check(len(after["documents"]) == 1 and after["status"] == "documented",
          "文书已挂载且状态为 documented")

    print("\n[4.2] 导出文书")
    doc_id = doc_payload["document"]["document_id"]
    exported = export_document_file(case_id, doc_id, "docx")
    check(exported.body[:2] == b"PK", "Word 导出返回 docx 二进制")
    check("attachment" in exported.headers.get("content-disposition", ""),
          "以附件形式下载")
    exported_md = export_document_file(case_id, doc_id, "md")
    check(exported_md.body.decode("utf-8").startswith("# 劳动人事争议仲裁申请书"),
          "Markdown 导出与文书内容一致")
    expect_http(404, lambda: export_document_file(case_id, "doc_missing"), "导出不存在的文书报 404")

    print("\n[4.5] 更新证据状态")
    ev = update_evidence(case_id, EvidenceRequest(evidence={"termination_notice": "possessed"}))
    check(ev["saved"]["version"] == 4, "证据更新落库为 v4", str(ev["saved"]))
    held = [
        item["status"] for issue in ev["case"]["issues"] for item in issue["evidence"]
        if item["key"] == "termination_notice"
    ]
    check(held and all(s == "possessed" for s in held), "证据状态已更新为已持有", str(held))
    check(len(ev["case"]["documents"]) == 1, "更新证据不影响已生成文书")
    expect_http(400, lambda: update_evidence(case_id, EvidenceRequest(evidence={"x": "bad"})),
                "未知证据状态报 400")

    print("\n[5] 版本与回滚")
    vs = list_versions(case_id)["versions"]
    check([v["version"] for v in vs] == [4, 3, 2, 1], "版本列表新的在前", str(vs))
    back = rollback(case_id, 2)
    check(back["version"] == 5, "回滚追加 v5")
    restored = get_case(case_id)["case"]
    check(restored["documents"] == [], "回到 v2 时没有文书")
    check(any(a["result"] == 90000 for a in restored["amounts"]), "回到 v2 的金额状态")

    print("\n[6] 错误分支")
    expect_http(400, lambda: analyze(AnalyzeRequest()), "空请求报 400")
    expect_http(404, lambda: analyze(AnalyzeRequest(case_id="case_missing", text="x")),
                "续办不存在的案件报 404")
    expect_http(404, lambda: get_case("case_missing"), "读取不存在案件报 404")
    expect_http(400, lambda: create_document(case_id, DocumentRequest(doc_type="review_report")),
                "不支持的文书类型报 400")
    expect_http(404, lambda: rollback(case_id, 99), "回滚不存在的版本报 404")

    print("\n[7] 删除")
    check(delete_case(case_id)["deleted"] == case_id, "删除案件")
    expect_http(404, lambda: get_case(case_id), "删除后读取报 404")
    expect_http(404, lambda: delete_case(case_id), "重复删除报 404")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
