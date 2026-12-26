"""案件工作台 API：分析 → 落库 → 续办 → 生成文书 → 版本回溯。

路由
----
POST   /api/cases/analyze                       分析叙述并落库（带 case_id 即续办）
GET    /api/cases                               案件列表（摘要）
GET    /api/cases/{case_id}                     读取完整案件
DELETE /api/cases/{case_id}                     彻底删除（含历史版本）
GET    /api/cases/{case_id}/versions            版本列表
POST   /api/cases/{case_id}/rollback/{version}  回滚（追加新版本，不删历史）
POST   /api/cases/{case_id}/evidence            更新证据持有状态并重算要件
POST   /api/cases/{case_id}/documents           生成并挂载文书
GET    /api/cases/{case_id}/documents/{id}/export 导出文书（Word / Markdown）

设计约束
--------
- 续办以已有案件事实为底，本次传入的事实覆盖旧值，焦点沿用原案件；
- 金额与法条仍只由 case_analysis / documents 产生，API 不做任何推断或加法；
- 落库失败不影响分析结果返回，保证用户至少拿到本次结论。
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from src import case_store
from src.case_analysis import analyze_case
from src.case_model import Case, Event, EvidenceStatus
from src.docx_export import export_document
from src.documents import attach, build_document, document_clarify, export_name_extra
from src.strategy import build_strategy

router = APIRouter(prefix="/api/cases", tags=["cases"])


class AnalyzeRequest(BaseModel):
    text: str = ""
    case_id: str = ""
    facts: dict[str, Any] = {}
    evidence: dict[str, str] = {}
    region: str = ""
    use_llm: bool = True
    max_issues: int = 5
    save: bool = True
    # 表单式录入时由前端显式指定争议焦点（闭集键名），等价于「用户已经勾选诉求」；
    # 不传时仍按叙述关键词召回，不改变原有行为。
    issue_keys: list[str] = []


class DocumentRequest(BaseModel):
    doc_type: str = "arbitration_application"
    as_of: date | None = None
    # precheck=True 时只做「关键事实是否齐全」的追问，不生成、不落库
    precheck: bool = False
    # 用户对本案的口语陈述，用于追问时判断上下文；不传则用案件里的争议经过
    message: str = ""
    # 允许模型把口语事实整理成书面表述；模型不可用时自动沿用模板。
    # 默认关闭：离线用例与 API 调用保持纯模板、可复现；前端显式开启。
    polish: bool = False


class EvidenceRequest(BaseModel):
    evidence: dict[str, str] = {}


def _load_or_404(case_id: str) -> Case:
    case = case_store.load(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"案件不存在：{case_id}")
    return case


def _merge_events(fresh: list[Event], existing: list[Event]) -> list[Event]:
    """合并时间线：同（标签, 日期）只保留一条，最后按日期排序。"""
    merged = list(fresh)
    seen = {(e.label, e.date) for e in merged}
    for event in existing:
        key = (event.label, event.date)
        if key not in seen:
            merged.append(event)
            seen.add(key)
    merged.sort(key=lambda e: (e.date or date.max))
    return merged


def _apply_continuation(existing: Case, fresh: Case) -> Case:
    """续办时把新分析结果并回原案件：沿用身份信息、文书与审计历史。"""
    fresh.case_id = existing.case_id
    fresh.title = existing.title or fresh.title
    fresh.created_at = existing.created_at
    fresh.parties = list(existing.parties)
    fresh.events = _merge_events(fresh.events, existing.events)
    fresh.documents = list(existing.documents)
    fresh.notes = existing.notes
    fresh.dispute_summary = fresh.dispute_summary or existing.dispute_summary
    fresh.audit = list(existing.audit) + list(fresh.audit)
    if not (fresh.jurisdiction.chosen or fresh.jurisdiction.region):
        fresh.jurisdiction = existing.jurisdiction
    fresh.status = "documented" if fresh.documents else "analyzed"
    return fresh


@router.post("/analyze")
def analyze(req: AnalyzeRequest) -> dict[str, Any]:
    """分析案件叙述。带 case_id 时在已有案件上续办，事实合并、焦点沿用。"""
    if not req.text.strip() and not req.facts and not req.case_id:
        raise HTTPException(status_code=400, detail="请提供案件叙述、事实字段或 case_id")

    existing = _load_or_404(req.case_id) if req.case_id else None

    # 已有事实保留原 provenance（Fact 对象），本次传入的普通值覆盖同名事实
    merged: dict[str, Any] = dict(existing.facts) if existing else {}
    merged.update(req.facts)

    result = analyze_case(
        req.text,
        facts=merged,
        evidence=req.evidence,
        region=req.region or (existing.region if existing else ""),
        use_llm=req.use_llm,
        max_issues=req.max_issues,
        issue_keys=list(dict.fromkeys(
            ([i.key for i in existing.issues] if existing else []) + list(req.issue_keys)
        )) or None,
    )
    if existing:
        _apply_continuation(existing, result.case)

    payload = result.to_dict()
    payload["saved"] = None
    if req.save:
        payload["saved"] = case_store.save(
            result.case, action="continue" if existing else "analyze"
        )
    return payload


@router.get("")
def list_cases(limit: int = 20, status: str = "", query: str = "") -> dict[str, Any]:
    return {"cases": case_store.list_cases(limit=limit, status=status, query=query)}


@router.get("/{case_id}")
def get_case(case_id: str) -> dict[str, Any]:
    case = _load_or_404(case_id)
    return {"case": case.to_dict(), "summary": case.summary()}


@router.get("/{case_id}/strategy")
def get_strategy(case_id: str) -> dict[str, Any]:
    """主张组合 + 风险评分 + 可主张区间；只读，不落库、不改版本。"""
    return build_strategy(_load_or_404(case_id))


@router.delete("/{case_id}")
def delete_case(case_id: str) -> dict[str, Any]:
    if not case_store.delete(case_id):
        raise HTTPException(status_code=404, detail=f"案件不存在：{case_id}")
    return {"deleted": case_id}


@router.get("/{case_id}/versions")
def list_versions(case_id: str) -> dict[str, Any]:
    _load_or_404(case_id)
    return {"versions": case_store.versions(case_id)}


@router.post("/{case_id}/rollback/{version}")
def rollback(case_id: str, version: int) -> dict[str, Any]:
    _load_or_404(case_id)
    try:
        case = case_store.rollback(case_id, version)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=e.args[0] if e.args else "版本不存在")
    return {"case": case.to_dict(), "version": case_store.versions(case_id)[0]["version"]}


@router.post("/{case_id}/evidence")
def update_evidence(case_id: str, req: EvidenceRequest) -> dict[str, Any]:
    """更新证据持有状态并重算要件；已登记的事实与金额一并刷新。"""
    case = _load_or_404(case_id)
    allowed = {s.value for s in EvidenceStatus}
    unknown = {k: v for k, v in req.evidence.items() if v not in allowed}
    if unknown:
        raise HTTPException(status_code=400, detail=f"未知证据状态：{unknown}")

    merged = {ev.key: ev.status.value for issue in case.issues for ev in issue.evidence}
    merged.update(req.evidence)

    result = analyze_case(
        "", facts=dict(case.facts), evidence=merged, region=case.region,
        use_llm=False, issue_keys=[i.key for i in case.issues],
    )
    _apply_continuation(case, result.case)
    payload = result.to_dict()
    payload["saved"] = case_store.save(result.case, action="evidence")
    return payload


@router.post("/{case_id}/documents")
def create_document(case_id: str, req: DocumentRequest) -> dict[str, Any]:
    """生成文书、挂到案件上并落库。金额只来自案件里的 Amount。

    `precheck=True` 只返回「还缺哪项关键事实、该问什么」，不生成、不落库：
    前端先用它追问，用户确认后再正式生成，避免缺事实时凭空补内容。
    """
    case = _load_or_404(case_id)
    clarify = document_clarify(
        case, req.doc_type, message=req.message or case.dispute_summary
    )
    if req.precheck:
        return {"document": None, "saved": None, "clarify": clarify}

    try:
        document = build_document(case, req.doc_type, as_of=req.as_of, polish=req.polish)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    attach(case, document)
    saved = case_store.save(case, action=f"document:{document.doc_type.value}")
    return {"document": document.to_dict(), "saved": saved, "clarify": clarify}


@router.get("/{case_id}/documents/{document_id}/export")
def export_document_file(
    case_id: str,
    document_id: str,
    fmt: str | None = Query(None, alias="format"),
) -> Response:
    """导出文书：默认 Word，`format=md` 导出 Markdown。内容与案件里存的完全一致。"""
    case = _load_or_404(case_id)
    document = next((d for d in case.documents if d.document_id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail=f"文书不存在：{document_id}")

    # 文件名带上生成日期与情形，用户下载多份时不至于分不清
    content, media_type, filename = export_document(
        document, fmt or "docx", extra=export_name_extra(case, document)
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )


if __name__ == "__main__":
    # 冒烟：不带 LLM 也能走完 分析 → 落库 → 生成文书
    demo = analyze(AnalyzeRequest(
        text="我在公司干了5年，月薪8000，2025年1月1日被无理由辞退。",
        facts={"employment_start": "2020-01-01", "termination_date": "2025-01-01",
               "monthly_wage": 8000, "work_years": 5},
        use_llm=False,
    ))
    print(json.dumps(demo["saved"], ensure_ascii=False))
    cid = demo["case"]["case_id"]
    print(json.dumps(create_document(cid, DocumentRequest())["saved"], ensure_ascii=False))
    delete_case(cid)
