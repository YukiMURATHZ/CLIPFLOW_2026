"""Agrupación de clips por video de origen (Fase 6)."""
from __future__ import annotations

import hashlib
import time
from typing import Any

from . import config, jobs


def _source_key(clip: dict[str, Any]) -> str:
    return str(
        clip.get("source_url")
        or clip.get("source")
        or clip.get("job")
        or "sin-fuente"
    ).strip()


def _project_id(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _window_available(clip: dict[str, Any]) -> bool:
    rel = str((clip.get("source_window") or {}).get("path") or "").strip()
    if rel:
        p = config.ROOT / rel
        if p.exists():
            return True
    return (config.SOURCES / str(clip.get("id")) / "source_window.mp4").exists()


def list_projects() -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for clip in jobs.library():
        key = _source_key(clip)
        proj = groups.setdefault(key, {
            "id": _project_id(key),
            "source": key,
            "title": str(clip.get("title") or "Proyecto").strip()[:80],
            "created": float(clip.get("created") or time.time()),
            "clips": [],
            "reuse_analysis": False,
        })
        proj["clips"].append({
            "id": clip.get("id"),
            "title": clip.get("title") or "Clip",
            "score": clip.get("score"),
            "file": clip.get("file"),
            "duration": clip.get("duration"),
        })
        if _window_available(clip):
            proj["reuse_analysis"] = True
        created = float(clip.get("created") or 0.0)
        if created and created < proj["created"]:
            proj["created"] = created
    out = sorted(groups.values(), key=lambda p: p["created"], reverse=True)
    for p in out:
        p["count"] = len(p["clips"])
    return out


def get_project(project_id: str) -> dict[str, Any] | None:
    pid = str(project_id or "").strip()
    for p in list_projects():
        if p["id"] == pid:
            return p
    return None
