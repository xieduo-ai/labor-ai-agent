"""仲裁申请书「事实 → 文书 → 导出」的离线契约测试（不调模型、不联网）。

覆盖：
  1. 模板渲染：只填月薪 / 工龄 / 解除情形（不写叙述）也能出完整文书；
  2. 金额一致性：文书里的金额与 compensation 计算结果逐字一致；
  3. 条号闭集：文书里出现的每个「第X条」都在 ISSUES 闭集内；
  4. 缺事实追问：缺工龄时复用 fact_slots.next_clarify 的标准问题，不生成；
  5. 模型降级：开启润色但无密钥 / 模型报错 / 模型引入新数字时，一律回到模板；
  6. 导出：Markdown 内容与文书逐字一致，文件名带生成日期与情形。

跑法（与 CI 一致：密钥清空）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_document_flow.py
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from src.case_analysis import analyze_case  # noqa: E402
from src.compensation import calc_compensation  # noqa: E402
from src.docx_export import export_document  # noqa: E402
from src.documents import (  # noqa: E402
    build_arbitration_application,
    document_clarify,
    export_name_extra,
)
from src.fact_slots import CLARIFY_QUESTIONS  # noqa: E402
from src.issue_taxonomy import ISSUES  # noqa: E402

PASS = 0
FAIL = 0

AS_OF = date(2026, 12, 26)
REASON = "公司无正当理由将我辞退"
FULL_FACTS = {
    "monthly_wage": 8000,
    "work_years": 3,
    "employment_start": "2022-01-01",
    "termination_date": "2025-01-01",
    "termination_reason": REASON,
}


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [PASS] {name}{f'：{detail}' if detail else ''}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}{f'：{detail}' if detail else ''}")


def _case(facts: dict):
    """只给事实、不写叙述：等价于前端表单式录入（月薪 / 工龄 / 解除情形）。"""
    return analyze_case(
        "", facts=facts, use_llm=False, as_of=AS_OF, issue_keys=["illegal_termination"]
    ).case


def _articles_in(text: str) -> set[str]:
    return set(re.findall(r"第[一二三四五六七八九十百零〇两\d]+条", text))


def test_template_render() -> None:
    print("\n[1] 模板渲染：只有事实也能出完整文书")
    case = _case(FULL_FACTS)
    doc = build_arbitration_application(case, as_of=AS_OF)
    content = doc.content
    check("标题", content.startswith("# 劳动人事争议仲裁申请书"), content[:24])
    for section in ("## 申请人", "## 被申请人", "## 仲裁请求", "## 事实与理由",
                    "## 法律依据", "## 证据", "## 管辖", "## 落款"):
        check(f"章节 {section}", section in content)
    check("当事人缺失写待补充", "（待补充）" in content)
    check("标题带入解除理由", "公司无正当理由将我辞退" in doc.title, doc.title)
    check("无 None 泄漏", "None" not in content)
    check("无空金额", "人民币0元" not in content and "人民币 0 元" not in content)


def test_amount_consistency() -> None:
    print("\n[2] 金额一致性：文书金额 = compensation 计算结果")
    expected = calc_compensation(monthly_wage=8000, work_years=3, scenario="illegal")
    check("计算器结果 2N=48000", expected["amount"] == 48000, str(expected["amount"]))
    formatted = f"{float(expected['amount']):,.0f}"
    check("千分位格式", formatted == "48,000", formatted)

    content = build_arbitration_application(_case(FULL_FACTS), as_of=AS_OF).content
    check("文书出现 48,000", "48,000" in content)
    check("请求写明 2N 性质", "违法解除劳动合同赔偿金" in content)
    check("公式原样搬运", expected["formula"] in content, expected["formula"])


def test_citation_closed_set() -> None:
    print("\n[3] 条号闭集：每个条号都来自 issue_taxonomy")
    content = build_arbitration_application(_case(FULL_FACTS), as_of=AS_OF).content
    allowed = {a.article for spec in ISSUES.values() for a in spec.articles}
    found = _articles_in(content)
    check("出现违法解除条文", "第八十七条" in found, str(sorted(found)))
    check("无闭集外条号", not (found - allowed), str(sorted(found - allowed)))
    check("条号数合理", 1 <= len(found) <= 8, str(sorted(found)))


def test_missing_fact_clarify() -> None:
    print("\n[4] 缺关键事实：复用 next_clarify 的标准追问")
    # 不带日期与工龄：work_years 无从派生，是真正的事实缺口
    partial_facts = {"monthly_wage": 8000, "termination_reason": REASON}
    partial = _case(partial_facts)
    clarify = document_clarify(partial, "arbitration_application", message="我被辞退了，想要赔偿")
    check("返回追问", bool(clarify), str(clarify))
    if clarify:
        check("问的是工作年限", clarify["slot"] == "work_years", clarify.get("slot", ""))
        check("问法与聊天链路同一份",
              clarify["question"] == CLARIFY_QUESTIONS["work_years"], clarify["question"])

    full = _case(FULL_FACTS)
    check("事实齐全不追问", document_clarify(full, "arbitration_application",
                                            message="我被辞退了，想要赔偿") is None)

    # 追问答不上时也不编：草稿照出，金额写「待补充核算」
    draft = build_arbitration_application(partial, as_of=AS_OF).content
    check("缺工龄不猜金额", "金额待补充核算" in draft or "待补充" in draft)


def test_model_fallback() -> None:
    print("\n[5] 模型降级：不可用时与模板逐字一致")
    case = _case(FULL_FACTS)
    template = build_arbitration_application(case, as_of=AS_OF, polish=False).content

    origin_key = config.LLM_API_KEY
    try:
        # 5.1 没有密钥：不发请求，直接用模板
        config.LLM_API_KEY = ""
        doc_no_key = build_arbitration_application(case, as_of=AS_OF, polish=True)
        check("无密钥正文与模板一致", doc_no_key.content == template)
        check("备注标注模板", "模板" in doc_no_key.notes, doc_no_key.notes)

        # 5.2 有密钥但模型报错：捕获异常后退回模板
        config.LLM_API_KEY = "test-key"
        import src.llm as llm_module

        origin_chat = llm_module.chat

        def boom(*_args, **_kwargs):
            raise RuntimeError("model down")

        llm_module.chat = boom
        try:
            doc_fail = build_arbitration_application(case, as_of=AS_OF, polish=True)
        finally:
            llm_module.chat = origin_chat
        check("模型报错正文与模板一致", doc_fail.content == template)

        # 5.3 模型引入新数字：内容校验拦下，仍回到模板
        def invented(*_args, **_kwargs):
            return "申请人于2019年1月1日入职，月工资9000元，公司当日将其辞退。"

        llm_module.chat = invented
        try:
            doc_bad = build_arbitration_application(case, as_of=AS_OF, polish=True)
        finally:
            llm_module.chat = origin_chat
        check("新数字被拦下", doc_bad.content == template)
        check("备注显示已降级", "降级" in doc_bad.notes, doc_bad.notes)

        # 5.4 合规改写（数字与条号原样保留）才被采用
        from src import documents as documents_module

        narrative = documents_module._narrative(case)

        def good(*_args, **_kwargs):
            return "\n\n".join(p.replace("被申请人", "被申请人（用人单位）") for p in narrative)

        llm_module.chat = good
        try:
            doc_ok = build_arbitration_application(case, as_of=AS_OF, polish=True)
        finally:
            llm_module.chat = origin_chat
        check("合规改写被采用", "被申请人（用人单位）" in doc_ok.content)
        check("金额未被改写", "48,000" in doc_ok.content)
        check("条号未被改写", "第八十七条" in doc_ok.content)
        check("备注标注模型润色", "模型润色" in doc_ok.notes, doc_ok.notes)
    finally:
        config.LLM_API_KEY = origin_key


def test_export() -> None:
    print("\n[6] 导出：Markdown 内容一致，文件名带日期与情形")
    case = _case(FULL_FACTS)
    doc = build_arbitration_application(case, as_of=AS_OF)
    extra = export_name_extra(case, doc)
    # 生成日期取文书自身的 created_at，不写死：写死会让这条用例在第二天必然失败
    stamp = doc.created_at.strftime("%Y%m%d")
    check("附加信息含生成日期", stamp in extra, extra)
    check("附加信息含情形", "违法解除" in extra, extra)

    content, media, name = export_document(doc, "md", extra=extra)
    check("媒体类型", media.startswith("text/markdown"), media)
    check("文件名后缀", name.endswith(".md"), name)
    check("文件名含日期与情形", stamp in name and "违法解除" in name, name)
    check("文件名无非法字符", not any(ch in name for ch in '\\/:*?"<>|'), name)
    check("Markdown 与文书逐字一致", content.decode("utf-8") == doc.content)


def test_api_precheck_and_filename() -> None:
    """API 层：precheck 不生成不落库；导出文件名带日期与情形。"""
    print("\n[7] API：precheck 与导出")
    import os
    import tempfile

    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    origin_db = os.environ.get("CASE_DB_PATH")
    os.environ["CASE_DB_PATH"] = str(Path(tmp.name) / "cases.sqlite3")
    try:
        from api.cases import AnalyzeRequest, DocumentRequest, analyze, create_document, export_document_file

        payload = analyze(AnalyzeRequest(
            facts=FULL_FACTS, issue_keys=["illegal_termination"], use_llm=False,
        ))
        case_id = payload["case"]["case_id"]
        pre = create_document(case_id, DocumentRequest(precheck=True))
        check("precheck 不生成文书", pre["document"] is None and pre["saved"] is None, str(pre))
        check("事实齐全不追问", pre["clarify"] is None, str(pre["clarify"]))

        made = create_document(case_id, DocumentRequest())
        check("正式生成返回文书", bool(made["document"]))
        check("文书含 48,000 与第八十七条",
              "48,000" in made["document"]["content"] and "第八十七条" in made["document"]["content"])

        exported = export_document_file(case_id, made["document"]["document_id"], "md")
        header = exported.headers.get("content-disposition", "")
        stamp = made["document"]["created_at"][:10].replace("-", "")
        check("导出为附件", "attachment" in header, header)
        check("文件名带日期", stamp in header, header)
        check("文件名带情形（URL 编码）", "%E8%BF%9D%E6%B3%95%E8%A7%A3%E9%99%A4" in header, header)
    finally:
        if origin_db is None:
            os.environ.pop("CASE_DB_PATH", None)
        else:
            os.environ["CASE_DB_PATH"] = origin_db
        tmp.cleanup()


def test_offline_suite() -> None:
    """pytest 入口：一次跑完全部契约点。"""
    test_template_render()
    test_amount_consistency()
    test_citation_closed_set()
    test_missing_fact_clarify()
    test_model_fallback()
    test_export()
    test_api_precheck_and_filename()
    assert FAIL == 0, f"{FAIL} 项失败"


def main() -> int:
    test_template_render()
    test_amount_consistency()
    test_citation_closed_set()
    test_missing_fact_clarify()
    test_model_fallback()
    test_export()
    test_api_precheck_and_filename()
    print(f"\n{PASS} 项通过，{FAIL} 项失败")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
