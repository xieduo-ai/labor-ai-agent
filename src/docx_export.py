"""把案件文书（Markdown）导出为 Word。

只用文档里已有的文字，不做任何补写或改写：解析 `#`/`##`/`###` 标题、表格、
列表、引用与普通段落，逐块搬进 docx。缺少 python-docx 时由调用方退化为
Markdown 下载，不影响主流程。
"""
from __future__ import annotations

import io
import re

from src.case_model import Document

_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)-\s+(.*)$")
_NUMBER = re.compile(r"^\s*\d+[.、]\s+")
_QUOTE = re.compile(r"^>\s?(.*)$")
_SEPARATOR_CELL = re.compile(r"^:?-{3,}:?$")

_MEDIA_DOCX = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_MEDIA_MD = "text/markdown; charset=utf-8"
_BAD_FILENAME = re.compile(r'[\\/:*?"<>|\r\n]+')


def _strip_inline(text: str) -> str:
    """去掉 Markdown 的行内标记，Word 里不需要。"""
    return text.replace("**", "").replace("`", "").strip()


def _split_row(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [_strip_inline(cell) for cell in body.split("|")]


def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(_SEPARATOR_CELL.match(cell) for cell in cells)


def _parse_blocks(markdown: str) -> list[tuple[str, object]]:
    """把 Markdown 切成块；表格连续行合并为一个 table 块。"""
    blocks: list[tuple[str, object]] = []
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped.startswith("|"):
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = _split_row(lines[i])
                if not _is_separator(cells):
                    rows.append(cells)
                i += 1
            if rows:
                blocks.append(("table", rows))
            continue

        m = _HEADING.match(stripped)
        if m:
            blocks.append(("heading", (len(m.group(1)), _strip_inline(m.group(2)))))
            i += 1
            continue

        m = _BULLET.match(line)
        if m:
            indent = len(m.group(1).expandtabs(4)) // 2
            blocks.append(("bullet", (indent, _strip_inline(m.group(2)))))
            i += 1
            continue

        if _NUMBER.match(line):
            # 原文已带序号，直接按段落搬运，避免 Word 自动编号跨列表连续
            blocks.append(("number", _strip_inline(stripped)))
            i += 1
            continue

        m = _QUOTE.match(stripped)
        if m:
            blocks.append(("quote", _strip_inline(m.group(1))))
            i += 1
            continue

        blocks.append(("paragraph", _strip_inline(stripped)))
        i += 1
    return blocks


def _set_style_font(style, latin: str, east_asia: str, size: float) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt

    style.font.name = latin
    style.font.size = Pt(size)
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), east_asia)


def _prepare_styles(doc) -> None:
    from docx.shared import RGBColor

    _set_style_font(doc.styles["Normal"], "宋体", "宋体", 11)
    for name, size in (("Heading 1", 18), ("Heading 2", 15), ("Heading 3", 13)):
        try:
            style = doc.styles[name]
        except KeyError:
            continue
        _set_style_font(style, "黑体", "黑体", size)
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.font.bold = True


def _add_table(doc, rows: list[list[str]]) -> None:
    from docx.shared import Pt

    width = max(len(r) for r in rows)
    table = doc.add_table(rows=0, cols=width)
    table.style = "Table Grid"
    for idx, row in enumerate(rows):
        cells = table.add_row().cells
        for col in range(width):
            text = row[col] if col < len(row) else ""
            paragraph = cells[col].paragraphs[0]
            run = paragraph.add_run(text)
            run.font.size = Pt(10)
            if idx == 0:
                run.bold = True
    doc.add_paragraph()


def render_docx(document: Document) -> bytes:
    """返回 docx 二进制；没有 python-docx 时抛 ImportError 交给调用方降级。"""
    try:
        from docx import Document as DocxDocument
    except ImportError as e:  # pragma: no cover - 仅在缺依赖时触发
        raise ImportError("未安装 python-docx") from e

    from docx.shared import Cm

    doc = DocxDocument()
    _prepare_styles(doc)
    doc.core_properties.title = document.title

    for kind, payload in _parse_blocks(document.content):
        if kind == "heading":
            level, text = payload  # type: ignore[misc]
            if text:
                doc.add_heading(text, level=min(level, 3))
        elif kind == "table":
            _add_table(doc, payload)  # type: ignore[arg-type]
        elif kind == "bullet":
            indent, text = payload  # type: ignore[misc]
            style = "List Bullet 2" if indent >= 2 else "List Bullet"
            try:
                paragraph = doc.add_paragraph(text, style=style)
            except KeyError:
                paragraph = doc.add_paragraph("• " + text)
            if indent == 1:
                paragraph.paragraph_format.left_indent = Cm(0.75)
        elif kind == "number":
            paragraph = doc.add_paragraph(payload)  # type: ignore[arg-type]
            paragraph.paragraph_format.left_indent = Cm(0.75)
        elif kind == "quote":
            paragraph = doc.add_paragraph(payload)  # type: ignore[arg-type]
            paragraph.paragraph_format.left_indent = Cm(0.5)
        else:
            doc.add_paragraph(payload)  # type: ignore[arg-type]

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def safe_filename(document: Document, suffix: str, *, extra: str = "") -> str:
    """文件名 = 文书标题[_附加信息（日期/情形）]；只清洗非法字符，不改写标题。"""
    base = document.title or document.doc_type.value
    if extra:
        base = f"{base}_{extra}"
    name = _BAD_FILENAME.sub("_", base).strip("_")
    return f"{(name or 'document')[:80]}{suffix}"


def export_document(
    document: Document, fmt: str = "docx", *, extra: str = ""
) -> tuple[bytes, str, str]:
    """按格式导出：返回（内容, media type, 文件名）。

    docx 不可用时自动退化为 Markdown，保证用户总能拿到内容。
    `extra` 用于在文件名后追加生成日期与情形，便于用户区分多份文书。
    """
    fmt = (fmt or "docx").lower()
    if fmt != "md":
        try:
            return render_docx(document), _MEDIA_DOCX, safe_filename(document, ".docx", extra=extra)
        except ImportError:
            pass
    return (
        document.content.encode("utf-8"),
        _MEDIA_MD,
        safe_filename(document, ".md", extra=extra),
    )
