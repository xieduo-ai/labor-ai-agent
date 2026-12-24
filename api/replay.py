"""分析回放接口：把一次分析的事件流存到本地 SQLite，并按键回放。

边界：
  - 只存 SSE 事件与汇总，不存原始合同文本 / 语音转写原文（清洗见 src/replay_store.py）；
  - 回放不是重新调模型，只是把存下来的事件按时间轴重播，因此不可能出现「回放时结论变了」；
  - 事件流由前端采集（它本来就逐帧收到），后端只做存储与读取，避免改动三条流式管线。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src import replay_store

router = APIRouter(prefix="/api/replay", tags=["replay"])

ALLOWED_KINDS = ("agent", "review", "fuse")


class SaveRequest(BaseModel):
    kind: str
    label: str = ""
    events: list[dict] = Field(default_factory=list)
    summary: dict | None = None


@router.post("/save")
def save(req: SaveRequest):
    if req.kind not in ALLOWED_KINDS:
        raise HTTPException(status_code=400, detail=f"不支持的回放类型：{req.kind}")
    if not req.events:
        raise HTTPException(status_code=400, detail="事件流为空，无法保存")
    return replay_store.save(req.kind, req.label, req.events, req.summary)


@router.get("/runs")
def runs(limit: int = 20):
    return {"runs": replay_store.recent(limit)}


@router.get("/runs/{run_id}")
def run_detail(run_id: str):
    data = replay_store.load(run_id)
    if data is None:
        raise HTTPException(status_code=404, detail="没有这条回放记录")
    return data
