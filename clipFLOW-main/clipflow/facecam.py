"""Presets de facecam por canal/fuente para modo Streamer (Fase 2)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import config

_LOCK = threading.RLock()


def _path() -> Path:
    return config.DATA / "facecam_presets.json"


def _read() -> dict[str, Any]:
    try:
        with open(_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _write(data: dict[str, Any]) -> None:
    _path().parent.mkdir(parents=True, exist_ok=True)
    tmp = _path().with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(_path())


def normalize_source(source: str) -> str:
    s = (source or "").strip()
    if not s:
        return "unknown"
    if "://" not in s and not Path(s).exists():
        # maybe local-ish name
        pass
    if "://" in s:
        try:
            u = urlparse(s)
            host = (u.hostname or "").lower().replace("www.", "")
            parts = [p for p in u.path.split("/") if p]
            if "youtube.com" in host or "youtu.be" in host:
                if host == "youtu.be" and parts:
                    return f"youtube:{parts[0].lower()}"
                if parts and parts[0].startswith("@"):
                    return f"youtube:{parts[0].lower()}"
                if len(parts) >= 2 and parts[0] in {"channel", "c", "user"}:
                    return f"youtube:{parts[1].lower()}"
                return "youtube:channel"
            if "twitch.tv" in host:
                if parts:
                    return f"twitch:{parts[0].lower()}"
                return "twitch:channel"
            if "kick.com" in host:
                if parts:
                    return f"kick:{parts[0].lower()}"
                return "kick:channel"
            return f"{host}:channel"
        except Exception:
            return "unknown"
    # local file: use parent dir name as loose "channel" or filename stem
    p = Path(s)
    return f"local:{p.stem.lower()[:64]}"


def clamp_rect(rect: dict[str, Any]) -> dict[str, float]:
    def f(k: str, d: float) -> float:
        try:
            v = float(rect.get(k, d))
        except Exception:
            v = d
        return max(0.0, min(1.0, v))

    x = f("x", 0.65)
    y = f("y", 0.03)
    w = f("w", 0.3)
    h = f("h", 0.28)
    if w < 0.05:
        w = 0.05
    if h < 0.05:
        h = 0.05
    if x + w > 1.0:
        x = max(0.0, 1.0 - w)
    if y + h > 1.0:
        y = max(0.0, 1.0 - h)
    return {"x": round(x, 5), "y": round(y, 5), "w": round(w, 5), "h": round(h, 5)}


def get_preset(source: str) -> dict[str, Any] | None:
    key = normalize_source(source)
    with _LOCK:
        data = _read()
        item = data.get(key)
        if not isinstance(item, dict):
            return None
        rect = item.get("rect")
        if not isinstance(rect, dict):
            return None
        return {
            "channel": key,
            "rect": clamp_rect(rect),
            "updated_at": item.get("updated_at"),
        }


def save_preset(source: str, rect: dict[str, Any]) -> dict[str, Any]:
    key = normalize_source(source)
    item = {
        "rect": clamp_rect(rect),
        "updated_at": __import__("time").time(),
    }
    with _LOCK:
        data = _read()
        data[key] = item
        _write(data)
    return {"channel": key, **item}


def delete_preset(source: str) -> bool:
    key = normalize_source(source)
    with _LOCK:
        data = _read()
        if key in data:
            del data[key]
            _write(data)
            return True
    return False
