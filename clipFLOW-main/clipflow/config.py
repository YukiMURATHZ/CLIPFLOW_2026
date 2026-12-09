from __future__ import annotations

import os
import shutil
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
JOBS = DATA / "jobs"
CLIPS = DATA / "clips"
LIVE = DATA / "live"
TMP = DATA / "tmp"
SOURCES = DATA / "sources"
EDITOR = DATA / "editor"
FONTS = DATA / "fonts"
BRAND = DATA / "brand"
MUSIC = DATA / "music"
MODELS = DATA / "models"
TEMPLATES_DIR = DATA / "templates"
LOGS = DATA / "logs"
DB = DATA / "jobs.sqlite3"
STATIC = Path(__file__).resolve().parent / "static"

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("CLIPFLOW_OLLAMA_MODEL", "llama3.2:3b")
# "base" transcribe clips cortos mucho más rápido que "small"; se puede cambiar
# con CLIPFLOW_WHISPER_MODEL=small si se prefiere algo más de precisión.
WHISPER_MODEL = os.environ.get("CLIPFLOW_WHISPER_MODEL", "base")
LANGUAGE = os.environ.get("CLIPFLOW_LANGUAGE", "es")

# Cookies de YouTube: "chrome", "edge", "firefox" o ruta a cookies.txt
COOKIES_BROWSER = os.environ.get("CLIPFLOW_COOKIES_BROWSER", "")
COOKIES_FILE = os.environ.get("CLIPFLOW_COOKIES_FILE", "")


def ensure_dirs() -> None:
    for d in (DATA, JOBS, CLIPS, LIVE, TMP, SOURCES, EDITOR, FONTS, BRAND, MUSIC, MODELS, TEMPLATES_DIR, LOGS, STATIC):
        d.mkdir(parents=True, exist_ok=True)


def ffmpeg() -> str:
    return shutil.which("ffmpeg") or "ffmpeg"


def ffprobe() -> str:
    return shutil.which("ffprobe") or "ffprobe"


def yt_dlp() -> str:
    return shutil.which("yt-dlp") or "yt-dlp"


@lru_cache(maxsize=1)
def use_nvenc() -> bool:
    """True solo si h264_nvenc supera un render de prueba real (gpu.py)."""
    try:
        from . import gpu as _gpu
        return _gpu.encoder_available("nvenc")
    except Exception:
        return False


def video_codec_args() -> list[str]:
    """Encoder de video según Ajustes Fase 5, con caída automática a CPU."""
    try:
        from . import settings as _settings
        p5 = _settings.phase5()
    except Exception:
        p5 = {}
    if not p5.get("gpu_enabled", True):
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
    enc = str(p5.get("encoder") or "auto").strip().lower()
    if enc == "auto":
        from . import gpu as _gpu
        enc = _gpu.best_encoder()
    if enc == "nvenc" and use_nvenc():
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-b:v", "0"]
    if enc == "qsv":
        from . import gpu as _gpu
        if _gpu.encoder_available("qsv"):
            return ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "20", "-b:v", "0"]
    if enc == "amf":
        from . import gpu as _gpu
        if _gpu.encoder_available("amf"):
            return ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-cqp", "20"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
