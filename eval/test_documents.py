"""documents 的确定性回归测试（不调模型）。

覆盖：证据清单结构与缺失提示、仲裁申请书请求/事实/法条/管辖、金额只来自
计算器、互斥救济只列一个且备选单列、缺事实写「待补充」、文书挂载与版本递增、
类型分发与非法类型报错。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_documents.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.case_analysis import analyze_case  # noqa: E402
from src.case_model import DocumentType  # noqa: E402
from src.documents import (  # noqa: E402
    attach,
    build_arbitration_application,
    build_document,
    build_evidence_list,
)
from src.issue_taxonomy import ISSUES  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


ILLEGAL_TEXT = "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退，没有提前通知。"
ILLEGAL_FACTS = {
    "employment_start": "2020-01-01",
    "termination_date": "2025-01-01",
    "monthly_wage": 8000,
    "work_years": 5,
    "written_contract": True,
    "termination_reason": "无理由辞退",
    "written_notice": False,
    "special_protection": False,
    "continue_performance": False,
}


def main() -> int:
    as_of = date(2025, 1, 10)
    r = analyze_case(ILLEGAL_TEXT, facts=ILLEGAL_FACTS, use_llm=False, as_of=as_of)
    case = r.case

    print("\n[1] 证据清单")
    ev = build_evidence_list(case, as_of=as_of)
    check(ev.doc_type == DocumentType.EVIDENCE_LIST, "文书类型为证据清单")
    check("# 证据清单" in ev.content and "证据目录" in ev.content, "包含标题与目录表")
    check("劳动合同/入职登记" in ev.content, "列出焦点所需证据")
    check("需补充的证据" in ev.content, "缺失证据单列成节")
    check("2025年1月10日" in ev.content, "生成日期取 as_of")
    check("待补充" in ev.notes, "备注说明待补充数量", ev.notes)
    check("None" not in ev.content, "没有把空值渲染成 None")

    print("\n[2] 已有证据的状态合并")
    r2 = analyze_case(
        ILLEGAL_TEXT, facts=ILLEGAL_FACTS,
        evidence={"termination_notice": "possessed", "termination_reason_doc": "possessed"},
        use_llm=False, as_of=as_of,
    )
    ev2 = build_evidence_list(r2.case, as_of=as_of)
    check("已持有 2 项" in ev2.notes, "两份已持有证据被正确计数", ev2.notes)
    check("| 已持有 |" in ev2.content, "表格内标注已持有状态")

    print("\n[3] 仲裁申请书")
    doc = build_arbitration_application(case, as_of=as_of)
    check(doc.doc_type == DocumentType.ARBITRATION_APPLICATION, "文书类型为仲裁申请书")
    check("# 劳动人事争议仲裁申请书" in doc.content, "包含标题")
    check("## 仲裁请求" in doc.content and "## 事实与理由" in doc.content,
          "包含请求与事实理由")
    check("违法解除劳动合同赔偿金" in doc.content, "请求写明赔偿性质")
    check("80,000" in doc.content, "金额来自计算器结果 80000")
    check("第八十七条" in doc.content, "引用违法解除条文")
    check("2025年1月1日" in doc.content, "事实部分写明解除日期")
    check("工作5年" in doc.content, "事实部分写明月工资与工作年限")
    check("仲裁委员会管辖" in doc.content, "写明管辖规则")
    check(doc.citations, "文书附带法条引用")
    known = {(a.law, a.article) for spec in ISSUES.values() for a in spec.articles}
    check(all((c.law, c.article) in known for c in doc.citations), "引用全部来自闭集",
          str([(c.law, c.article) for c in doc.citations if (c.law, c.article) not in known]))

    print("\n[4] 挂载与版本递增")
    check(case.documents == [], "生成文书本身不自动挂载")
    attach(case, doc)
    check(len(case.documents) == 1 and case.status == "documented", "挂载后状态推进为 documented")
    doc2 = build_arbitration_application(case, as_of=as_of)
    check(doc2.version == 2, "同类型文书再次生成版本 +1", str(doc2.version))

    print("\n[5] 互斥救济只列一个")
    r3 = analyze_case(
        "公司让我走，说可以协商解除，也可能是违法辞退",
        facts={
            "monthly_wage": 8000, "work_years": 5, "employment_start": "2020-01-01",
            "termination_date": "2025-01-01", "termination_reason": "协商或违法辞退",
        },
        use_llm=False, as_of=as_of,
    )
    doc3 = build_arbitration_application(r3.case, as_of=as_of)
    check("救济方案说明" in doc3.content, "输出互斥救济说明")
    check(doc3.content.count("40,000") == 1, "备选金额只在说明中出现一次",
          str(doc3.content.count("40,000")))
    check("120,000" not in doc3.content, "没有把 2N 与 N 相加")
    check("未列入请求" in doc3.content, "备选明确标注未列入请求")
    check("未列入请求" in doc3.notes, "备注记录互斥取舍")

    print("\n[6] 缺事实不猜金额")
    r4 = analyze_case("公司把我辞退了，月薪8000。", facts={"monthly_wage": 8000},
                      use_llm=False, as_of=as_of)
    doc4 = build_arbitration_application(r4.case, as_of=as_of)
    check("金额待补充核算" in doc4.content, "无计算结果时请求标注待核算")
    check("入职日期待补充" in doc4.content, "缺入职日期写待补充")
    check("人民币0元" not in doc4.content and "人民币 0 元" not in doc4.content,
          "不把缺失金额写成 0")

    print("\n[7] 管辖与类型分发")
    r5 = analyze_case(ILLEGAL_TEXT, facts=ILLEGAL_FACTS, region="湖北",
                      use_llm=False, as_of=as_of)
    doc5 = build_arbitration_application(r5.case, as_of=as_of)
    check("湖北劳动人事争议仲裁委员会" in doc5.content, "地区填入管辖仲裁委")

    check(build_document(case, "evidence_list").doc_type == DocumentType.EVIDENCE_LIST,
          "字符串类型可分发")
    for bad in ("demand_letter", "no_such_type"):
        try:
            build_document(case, bad)
            check(False, f"不支持的类型 {bad} 应报错")
        except ValueError:
            check(True, f"不支持的类型 {bad} 报 ValueError")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
