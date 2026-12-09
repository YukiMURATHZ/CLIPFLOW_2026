"""Chequeo local de dependencias y pasos para arreglarlas (Fase 5)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any

from . import __version__, ai, config, gpu

_REPORT: dict[str, Any] | None = None


def _item(name: str, ok: bool, message: str, fix: str = "") -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "message": message, "fix": fix}


def _probe(cmd: list[str], timeout: int = 15) -> bool:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0
    except Exception:
        return False


def check(force: bool = False) -> dict[str, Any]:
    global _REPORT
    if _REPORT is not None and not force:
        return _REPORT

    items: list[dict[str, Any]] = []
    ffmpeg_ok = bool(shutil.which("ffmpeg")) or _probe([config.ffmpeg(), "-version"], 10)
    items.append(_item(
        "FFmpeg", ffmpeg_ok,
        "Listo para recortar y renderizar." if ffmpeg_ok else "No se encontró FFmpeg.",
        "Instala FFmpeg y reinicia ClipFlow." if not ffmpeg_ok else "",
    ))
    ffprobe_ok = bool(shutil.which("ffprobe")) or _probe([config.ffprobe(), "-version"], 10)
    items.append(_item(
        "ffprobe", ffprobe_ok,
        "Listo para medir videos." if ffprobe_ok else "No se encontró ffprobe.",
        "Instala FFmpeg (incluye ffprobe) y reinicia." if not ffprobe_ok else "",
    ))
    ytdlp_ok = _probe([sys.executable, "-m", "yt_dlp", "--version"], 20)
    items.append(_item(
        "yt-dlp", ytdlp_ok,
        "Descarga local disponible." if ytdlp_ok else "yt-dlp no está instalado o no responde.",
        "Pulsa 'Actualizar yt-dlp' en Ajustes > Fase 5." if not ytdlp_ok else "",
    ))
    node_ok = bool(shutil.which("node")) or _probe(["node", "--version"], 10)
    items.append(_item(
        "Node.js", node_ok,
        "YouTube puede resolver el reproductor." if node_ok else "Node.js no detectado (opcional).",
        "Instala Node.js si YouTube pide verificación." if not node_ok else "",
    ))
    try:
        __import__("faster_whisper")  # solo comprobar que está instalado
        whisper_ok = True
    except Exception:
        whisper_ok = False
    items.append(_item(
        "faster-whisper", whisper_ok,
        "Transcripción local lista." if whisper_ok else "Falta el módulo de transcripción.",
        "Instala faster-whisper en el venv." if not whisper_ok else "",
    ))
    ollama_ok = False
    try:
        ollama_ok = ai.available()
    except Exception:
        ollama_ok = False
    models = ai.models() if ollama_ok else []
    model_ok = ollama_ok and config.OLLAMA_MODEL in models
    items.append(_item(
        "Ollama", ollama_ok,
        f"Modelo {config.OLLAMA_MODEL} listo." if model_ok else (
            "Ollama activo, pero falta el modelo." if ollama_ok else "Ollama no detectado (opcional)."
        ),
        "" if model_ok else f"Ejecuta: ollama pull {config.OLLAMA_MODEL}",
    ))

    info = gpu.describe()
    gpu_ok = info.get("best_encoder") != "cpu" or bool(info.get("cuda"))
    items.append(_item(
        "GPU", gpu_ok,
        f"Encoder: {info.get('best_encoder')}; Whisper: {info.get('whisper_device')}.",
        "Sin GPU: ClipFlow usa CPU x264 y Whisper en CPU." if not gpu_ok else "",
    ))

    critical = {"FFmpeg", "ffprobe", "yt-dlp", "faster-whisper"}
    ok = all(it["ok"] for it in items if it["name"] in critical)
    _REPORT = {
        "ok": ok,
        "items": items,
        "gpu": info,
        "version": __version__,
    }
    return _REPORT


def update_ytdlp() -> dict[str, Any]:
    """Actualiza yt-dlp dentro del venv; sin tokens ni cuentas."""
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"],
            capture_output=True, text=True, timeout=300,
        )
        ok = r.returncode == 0
        check(force=True)
        return {
            "ok": ok,
            "message": "yt-dlp actualizado." if ok else (r.stderr or r.stdout or "No se pudo actualizar.")[-400:],
        }
    except Exception as exc:
        return {"ok": False, "message": f"No se pudo actualizar yt-dlp: {str(exc)[:200]}"}
