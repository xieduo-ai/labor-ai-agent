"""案件档案持久化：SQLite 落 Case，支持续办与版本回溯。

为什么单独一层
--------------
case_analysis 负责「算」，这一层只负责「记住」：有哪些案件、改到第几版、每版
长什么样。前端刷新、隔天接着办、导出文书都靠它，不用把事实再问用户一遍。

版本策略
--------
- cases 表只留最新一版，列表页读取快；case_versions 追加保留每一版快照。
- 每次 save 版本号 +1 并写一份快照；rollback 也是追加新版本，历史永不被覆盖。
- 版本号属于存储层，Case 模型不感知存储，to_dict() 原样落库、from_dict() 原样读回。

隐私
----
只存结构化案件档案（用户主动续办所需的字段），不存原始对话、合同全文或录音。
数据库在本地 data/cases/ 下，delete() 连同历史版本一并删除；不会发往任何外部服务。
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

import config
from src.case_model import Case

DEFAULT_DB_NAME = "cases.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id    TEXT PRIMARY KEY,
    title      TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'draft',
    region     TEXT NOT NULL DEFAULT '',
    version    INTEGER NOT NULL DEFAULT 1,
    payload    TEXT NOT NULL,
    summary    TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS case_versions (
    case_id    TEXT NOT NULL,
    version    INTEGER NOT NULL,
    payload    TEXT NOT NULL,
    action     TEXT NOT NULL DEFAULT 'save',
    created_at TEXT NOT NULL,
    PRIMARY KEY (case_id, version)
);

CREATE INDEX IF NOT EXISTS idx_cases_updated ON cases(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_versions_case ON case_versions(case_id, version DESC);
"""


def _db_path() -> Path:
    """单测可用 CASE_DB_PATH 指到临时文件，避免污染真实案件库。"""
    override = os.getenv("CASE_DB_PATH", "").strip()
    return Path(override) if override else config.CASES_DIR / DEFAULT_DB_NAME


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None：关掉 sqlite3 的隐式事务，改由下面显式 BEGIN/COMMIT，
    # 避免「不能嵌套事务」的报错，也让读改写在一个事务里完成。
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(_SCHEMA)
    return conn


def _json_loads(text: str | None, fallback: Any) -> Any:
    try:
        return json.loads(text) if text else fallback
    except json.JSONDecodeError:
        return fallback


# ---------- 读写 ----------

def save(case: Case, *, action: str = "save") -> dict[str, Any]:
    """保存案件并追加一个版本快照。

    action 只用于审计（save / analyze / document / rollback_from_v3 等），
    不参与业务判断。返回 {"case_id", "version", "created", "updated_at"}。
    """
    if not (case.case_id or "").strip():
        raise ValueError("case_id 不能为空：请先用 Case.new() 创建案件")

    case.touch()
    payload = json.dumps(case.to_dict(), ensure_ascii=False)
    summary = json.dumps(case.summary(), ensure_ascii=False)
    updated_at = case.updated_at.isoformat(timespec="seconds")

    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT version FROM cases WHERE case_id = ?", (case.case_id,)
        ).fetchone()
        is_new = row is None
        version = 1 if is_new else int(row["version"]) + 1

        conn.execute(
            "INSERT INTO cases (case_id, title, status, region, version, payload, summary,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(case_id) DO UPDATE SET"
            " title = excluded.title, status = excluded.status, region = excluded.region,"
            " version = excluded.version, payload = excluded.payload,"
            " summary = excluded.summary, updated_at = excluded.updated_at",
            (
                case.case_id, case.title, case.status, case.region, version,
                payload, summary, case.created_at.isoformat(timespec="seconds"), updated_at,
            ),
        )
        conn.execute(
            "INSERT INTO case_versions (case_id, version, payload, action, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (case.case_id, version, payload, action, updated_at),
        )
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    return {
        "case_id": case.case_id,
        "version": version,
        "created": is_new,
        "updated_at": updated_at,
    }


def load(case_id: str) -> Case | None:
    """读取最新一版案件；不存在返回 None。"""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT payload FROM cases WHERE case_id = ?", (case_id,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    data = _json_loads(row["payload"], None)
    return Case.from_dict(data) if isinstance(data, dict) else None


def exists(case_id: str) -> bool:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT 1 FROM cases WHERE case_id = ?", (case_id,)
        ).fetchone()
    finally:
        conn.close()
    return row is not None


def list_cases(limit: int = 20, *, status: str = "", query: str = "") -> list[dict]:
    """案件列表（新的在前）。只返回摘要字段，不返回整份 payload。"""
    sql = (
        "SELECT case_id, title, status, region, version, summary, created_at, updated_at"
        " FROM cases WHERE 1 = 1"
    )
    params: list[Any] = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if query.strip():
        like = f"%{query.strip()}%"
        sql += " AND (title LIKE ? OR region LIKE ?)"
        params.extend([like, like])
    sql += " ORDER BY updated_at DESC LIMIT ?"
    params.append(max(1, min(int(limit), 100)))

    conn = _connect()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    out = []
    for row in rows:
        item = dict(row)
        item["summary"] = _json_loads(item.get("summary"), {})
        out.append(item)
    return out


def versions(case_id: str) -> list[dict]:
    """版本列表（新的在前），只给版本号/动作/时间，不拉全文。"""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT version, action, created_at, length(payload) AS size"
            " FROM case_versions WHERE case_id = ? ORDER BY version DESC",
            (case_id,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def load_version(case_id: str, version: int) -> Case | None:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT payload FROM case_versions WHERE case_id = ? AND version = ?",
            (case_id, int(version)),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    data = _json_loads(row["payload"], None)
    return Case.from_dict(data) if isinstance(data, dict) else None


def rollback(case_id: str, version: int) -> Case:
    """回到历史版本：以该版本内容追加一个新版本（不删历史），返回案件对象。"""
    case = load_version(case_id, version)
    if case is None:
        raise KeyError(f"案件不存在或版本不存在：{case_id} v{version}")
    save(case, action=f"rollback_from_v{version}")
    return case


def delete(case_id: str) -> bool:
    """彻底删除案件与全部历史版本。返回是否真的删到了数据。"""
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))
        deleted = cur.rowcount > 0
        conn.execute("DELETE FROM case_versions WHERE case_id = ?", (case_id,))
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()
    return deleted


if __name__ == "__main__":
    demo = Case.new(title="演示案件", region="湖北")
    print(save(demo, action="create"))
    print(list_cases(limit=5))
    print(versions(demo.case_id))
    print("deleted:", delete(demo.case_id))
