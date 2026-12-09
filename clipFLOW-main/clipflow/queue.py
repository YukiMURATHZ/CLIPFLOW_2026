"""Cola persistente de trabajos en SQLite (Fase 5).

Es un espejo de los trabajos existentes: no cambia cómo se ejecutan, pero
permite listarlos, cancelarlos, reintentarlos y reanudarlos tras un reinicio.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
import time
from typing import Any

from . import config

_LOCK = threading.RLock()
MAX_ATTEMPTS = 3


def _connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(str(config.DB), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _connection():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init() -> None:
    with _LOCK, _connection() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL DEFAULT 'clip',
                payload TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'en_cola',
                progress INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',
                created REAL NOT NULL,
                updated REAL NOT NULL
            )"""
        )


def upsert(job: dict[str, Any]) -> None:
    jid = str(job.get("id") or "").strip()
    if not jid:
        return
    now = float(job.get("updated") or time.time())
    payload = json.dumps(job, ensure_ascii=False)
    try:
        with _LOCK, _connection() as conn:
            conn.execute(
                """INSERT INTO jobs (id, kind, payload, status, progress, attempts, error, created, updated)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     kind=excluded.kind, payload=excluded.payload, status=excluded.status,
                     progress=excluded.progress, attempts=excluded.attempts,
                     error=excluded.error, updated=excluded.updated""",
                (
                    jid,
                    str(job.get("kind") or "clip"),
                    payload,
                    str(job.get("status") or "en_cola"),
                    int(job.get("progress") or 0),
                    int(job.get("attempts") or 0),
                    str(job.get("error") or ""),
                    float(job.get("created") or now),
                    now,
                ),
            )
    except Exception:
        pass


def get(job_id: str) -> dict[str, Any] | None:
    try:
        with _LOCK, _connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (str(job_id),)).fetchone()
        if not row:
            return None
        data = json.loads(row["payload"] or "{}")
        if not isinstance(data, dict):
            data = {}
        data.update({
            "id": row["id"],
            "status": row["status"],
            "progress": int(row["progress"]),
            "attempts": int(row["attempts"]),
            "error": row["error"],
            "kind": row["kind"],
        })
        return data
    except Exception:
        return None


def list_jobs(limit: int = 100, status: str | None = None) -> list[dict[str, Any]]:
    try:
        with _LOCK, _connection() as conn:
            if status:
                rows = conn.execute(
                    "SELECT id FROM jobs WHERE status=? ORDER BY updated DESC LIMIT ?",
                    (status, max(1, min(500, int(limit)))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id FROM jobs ORDER BY updated DESC LIMIT ?",
                    (max(1, min(500, int(limit))),),
                ).fetchall()
        return [j for j in (get(r["id"]) for r in rows) if j]
    except Exception:
        return []


def mark(job_id: str, *, status: str | None = None, progress: int | None = None,
         error: str | None = None, attempts: int | None = None) -> None:
    sets: list[str] = []
    vals: list[Any] = []
    for key, value in (("status", status), ("progress", progress), ("error", error), ("attempts", attempts)):
        if value is not None:
            sets.append(f"{key}=?")
            vals.append(value)
    if not sets:
        return
    sets.append("updated=?")
    vals.append(time.time())
    vals.append(str(job_id))
    try:
        with _LOCK, _connection() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", vals)
    except Exception:
        pass


def mark_interrupted() -> int:
    """Tras un reinicio, los trabajos 'procesando' quedaron interrumpidos."""
    try:
        with _LOCK, _connection() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status='interrumpido', error=?, updated=? "
                "WHERE status IN ('en_cola','procesando')",
                ("El proceso se detuvo; se puede reanudar.", time.time()),
            )
            return int(cur.rowcount or 0)
    except Exception:
        return 0


def pending() -> list[dict[str, Any]]:
    try:
        with _LOCK, _connection() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE status IN ('en_cola','interrumpido') "
                "AND attempts < ? ORDER BY created ASC LIMIT 50",
                (MAX_ATTEMPTS,),
            ).fetchall()
        return [j for j in (get(r["id"]) for r in rows) if j]
    except Exception:
        return []


def stats() -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        with _LOCK, _connection() as conn:
            for row in conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"):
                out[str(row["status"])] = int(row["n"])
    except Exception:
        pass
    return out


def clear_done(older_than_days: int = 7) -> int:
    cutoff = time.time() - max(1, int(older_than_days)) * 86400
    try:
        with _LOCK, _connection() as conn:
            cur = conn.execute(
                "DELETE FROM jobs WHERE status IN ('listo','error','cancelado') AND updated < ?",
                (cutoff,),
            )
            return int(cur.rowcount or 0)
    except Exception:
        return 0
