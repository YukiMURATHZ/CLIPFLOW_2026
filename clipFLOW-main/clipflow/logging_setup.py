"""Logging a archivo con rotación y mensajes en español (Fase 5)."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from . import config, settings

_CONFIGURED = False


def log_path() -> Path:
    return config.LOGS / "clipflow.log"


def setup() -> None:
    global _CONFIGURED
    p5 = settings.phase5()
    if not p5.get("log_enabled", True) or _CONFIGURED:
        return
    config.ensure_dirs()
    handler = RotatingFileHandler(
        str(log_path()), maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    ))
    level = getattr(logging, str(p5.get("log_level", "info")).upper(), logging.INFO)
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(level)
    _CONFIGURED = True
    logging.getLogger("clipflow").info("ClipFlow iniciado; registro activado.")


def tail(lines: int = 100) -> list[str]:
    try:
        data = log_path().read_text(encoding="utf-8", errors="replace").splitlines()
        return data[-max(1, min(500, int(lines))):]
    except Exception:
        return []


def error(message: str, *, exc: BaseException | None = None) -> None:
    logging.getLogger("clipflow").error("%s%s", message, f" | {exc}" if exc else "")


def info(message: str) -> None:
    logging.getLogger("clipflow").info(message)


def status() -> dict[str, Any]:
    path = log_path()
    try:
        rel = str(path.relative_to(config.ROOT)).replace("\\", "/")
    except ValueError:
        rel = str(path).replace("\\", "/")
    return {
        "enabled": bool(settings.phase5().get("log_enabled", True)),
        "path": rel,
        "lines": len(tail(500)),
    }
