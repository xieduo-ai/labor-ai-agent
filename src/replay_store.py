"""分析事件流的本地存储，用于「一次分析可回放」。

存什么：SSE 事件序列（阶段 / 工具调用与结果 / 引用核验 / 冲突 / 金额 / 安全闸命中）+ 汇总。
不存什么：原始合同文本、合同条款原文、识别出的合同全文、语音转写原文、用户提交的请求体。

隐私口径与项目其他地方一致——**留事件与结论，不留原始文本**：
  - review：`extract` 事件只留「识别方式/页数/字数」，正文整体丢弃；
    条款文本（clause）、修订原文/改后文（original / revised）、法条摘录（quote）一律替换为占位；
  - agent：工具入参里的合同全文（contract_text）与长文本字段丢弃，回答正文（token）保留；
  - fuse：各来源的原话（quote）丢弃，只留结构化值与一致/冲突判定。

存储：SQLite（data/replay/replay.db），与案件库分开，避免回放数据混进案件版本链。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

import config

DB_PATH = config.ROOT / "data" / "replay" / "replay.db"

# 这些键里装的是原始文本，一律不进回放库
_TEXT_KEYS = {"text", "quote", "original", "revised", "contract_text", "content",
              "transcript", "preview", "clause", "clause_text"}
_PLACEHOLDER = "[已移除：原始文本]"
_MAX_LEN = 2500  # 单个字段上限，防止把整份合同塞进某个自述字段


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS replay_runs (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            label TEXT NOT NULL,
            created_at TEXT NOT NULL,
            event_count INTEGER NOT NULL,
            events TEXT NOT NULL,
            summary TEXT NOT NULL
        )
        """
    )
    return conn


def _scrub(value, kind: str, parent_event: str = ""):
    """递归清洗事件数据：丢掉原始文本，保留结构化结论。"""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in _TEXT_KEYS:
                # agent 的回答正文（token 事件）是结论，允许保留
                keep_answer = kind == "agent" and parent_event == "token" and k == "text"
                if not keep_answer:
                    out[k] = _PLACEHOLDER
                    continue
            out[k] = _scrub(v, kind, parent_event)
        return out
    if isinstance(value, list):
        return [_scrub(v, kind, parent_event) for v in value]
    if isinstance(value, str) and len(value) > _MAX_LEN:
        return value[:_MAX_LEN] + "…"
    return value


def sanitize_events(kind: str, events: list[dict]) -> list[dict]:
    """按事件类型清洗。review 的 extract 事件直接只留元数据。"""
    clean: list[dict] = []
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        name = str(ev.get("event", ""))
        if kind == "review" and name == "extract":
            clean.append({
                "event": "extract",
                "method": ev.get("method", ""),
                "pages": ev.get("pages", 0),
                "chars": ev.get("chars", 0),
                "text": _PLACEHOLDER,
            })
            continue
        clean.append(_scrub(ev, kind, name))
    return clean


def save(kind: str, label: str, events: list[dict], summary: dict | None = None) -> dict:
    """存一次分析，返回 {id, event_count, created_at}。"""
    safe_events = sanitize_events(kind, events)
    run_id = f"{kind}-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    created = datetime.now().isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            "INSERT INTO replay_runs (id, kind, label, created_at, event_count, events, summary)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                kind,
                (label or "").strip()[:80],
                created,
                len(safe_events),
                json.dumps(safe_events, ensure_ascii=False),
                json.dumps(_scrub(summary or {}, kind), ensure_ascii=False),
            ),
        )
    return {"id": run_id, "event_count": len(safe_events), "created_at": created}


def recent(limit: int = 20) -> list[dict]:
    """最近的若干次分析（只回元数据，不回事件体）。"""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, kind, label, created_at, event_count FROM replay_runs"
            " ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 100)),),
        ).fetchall()
    return [
        {"id": r[0], "kind": r[1], "label": r[2], "created_at": r[3], "event_count": r[4]}
        for r in rows
    ]


def load(run_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, kind, label, created_at, events, summary FROM replay_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "id": row[0],
        "kind": row[1],
        "label": row[2],
        "created_at": row[3],
        "events": json.loads(row[4]),
        "summary": json.loads(row[5]),
    }


def count() -> int:
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM replay_runs").fetchone()[0]


def db_path() -> Path:
    return DB_PATH
