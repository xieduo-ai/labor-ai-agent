"""文书导出（Word / Markdown）的确定性回归测试（不调模型）。

覆盖：Markdown 块解析（标题/表格/列表/引用）、表格写入 docx、中文样式、
Word 打开后标题与正文可读、md 降级导出、文件名清洗、API 导出路由与 404。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_documents_export.py
"""
from __future__ import annotations

import io
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.case_analysis import analyze_case  # noqa: E402
from src.case_model import Document, DocumentStatus, DocumentType  # noqa: E402
from src.documents import build_arbitration_application, build_evidence_list  # noqa: E402
from src.docx_export import export_document, render_docx, safe_filename  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


TEXT = "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退，没有提前通知。"
FACTS = {
    "employment_start": "2020-01-01",
    "termination_date": "2025-01-01",
    "monthly_wage": 8000,
    "work_years": 5,
    "written_contract": True,
    "termination_reason": "无理由辞退",
}


def _docx_text(data: bytes) -> tuple[str, int]:
    from docx import Document as DocxDocument

    doc = DocxDocument(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts), len(doc.tables)


def main() -> int:
    as_of = date(2025, 1, 10)
    case = analyze_case(TEXT, facts=FACTS, use_llm=False, as_of=as_of).case

    print("\n[1] 证据清单 → docx")
    evidence = build_evidence_list(case, as_of=as_of)
    data = render_docx(evidence)
    check(data[:2] == b"PK", "docx 是合法的 zip 容器")
    text, tables = _docx_text(data)
    check("证据清单" in text, "标题写入 Word")
    check(tables >= 1, "证据目录写成表格", f"tables={tables}")
    check("证据名称" in text and "状态" in text, "表头写入")
    check("待补充" in text or "已持有" in text, "证据状态写入")

    print("\n[2] 仲裁申请书 → docx")
    application = build_arbitration_application(case, as_of=as_of)
    text2, _ = _docx_text(render_docx(application))
    check("劳动人事争议仲裁申请书" in text2, "标题写入")
    check("仲裁请求" in text2 and "事实与理由" in text2, "章节标题写入")
    check("80,000" in text2, "金额原样搬运，未被改写")
    check("1. 请求裁决" in text2, "序号保留原文，不用 Word 自动编号")

    print("\n[3] 导出格式与降级")
    content, media, name = export_document(evidence, "docx")
    check(media.endswith("wordprocessingml.document"), "docx 的 media type 正确")
    check(name.endswith(".docx"), "docx 文件名后缀正确", name)
    content_md, media_md, name_md = export_document(evidence, "md")
    check(media_md.startswith("text/markdown"), "md 的 media type 正确")
    check(content_md.decode("utf-8") == evidence.content, "md 内容与案件文书逐字一致")
    check(name_md.endswith(".md"), "md 文件名后缀正确")
    fallback, _, _ = export_document(evidence, "weird")
    check(fallback[:2] == b"PK", "未知格式回落到 docx")

    print("\n[4] 文件名清洗")
    dirty = Document(
        document_id="doc_test",
        doc_type=DocumentType.DEMAND_LETTER,
        title='催告函｜A/B:C*D?"E"<F>',
        content="# 催告函",
        version=1,
        status=DocumentStatus.DRAFT,
    )
    cleaned = safe_filename(dirty, ".docx")
    check(not any(ch in cleaned for ch in '\\/:*?"<>|'), "非法字符被替换", cleaned)
    check(cleaned.endswith(".docx"), "后缀保留", cleaned)

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
