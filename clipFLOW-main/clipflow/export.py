"""Exportación del mismo clip a 9:16, 1:1 y 16:9 (Fase 6)."""
from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

from . import audio_fx, config, jobs, media, settings

ASPECTS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
}


def _safe_id(clip_id: str) -> str:
    return audio_fx.safe_filename(clip_id, default="clip")


def export_path(clip_id: str, aspect: str) -> Path:
    key = aspect.replace(":", "-")
    return config.CLIPS / "exports" / f"{_safe_id(clip_id)}_{key}.mp4"


def list_exports(clip_id: str) -> dict[str, str]:
    meta = jobs.find(clip_id) or {}
    data = meta.get("exports")
    return dict(data) if isinstance(data, dict) else {}


def export_clip(clip_id: str, aspect: str) -> dict[str, Any]:
    p6 = settings.phase6()
    if not p6.get("enabled", True) or not p6.get("export_enabled", False):
        return {"ok": False, "error": "La exportación está desactivada en Ajustes."}
    aspect = str(aspect or "9:16").strip()
    if aspect not in ASPECTS:
        return {"ok": False, "error": "Formato no soportado. Usa 9:16, 1:1 o 16:9."}
    if aspect == "1:1" and not p6.get("export_square", True):
        return {"ok": False, "error": "La exportación 1:1 está desactivada en Ajustes."}
    if aspect == "16:9" and not p6.get("export_wide", True):
        return {"ok": False, "error": "La exportación 16:9 está desactivada en Ajustes."}

    meta = jobs.find(clip_id)
    if not meta:
        return {"ok": False, "error": "Clip no encontrado."}
    rel = str(meta.get("file") or "").strip()
    src = (config.ROOT / rel).resolve()
    if config.ROOT.resolve() not in src.parents or not src.is_file():
        return {"ok": False, "error": "El archivo del clip no está disponible."}

    dst = export_path(clip_id, aspect)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if aspect == "9:16":
        shutil.copy2(src, dst)
    else:
        w, h = ASPECTS[aspect]
        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p"
        )
        cmd = [config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(src),
               "-vf", vf, "-map", "0:v:0", "-map", "0:a:0?",
               *config.video_codec_args(), "-c:a", "aac", "-b:a", "192k",
               "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(dst)]
        r = media.run(cmd, timeout=1200)
        if not dst.exists() or dst.stat().st_size < 1000:
            return {"ok": False, "error": (r.stderr or "No se pudo exportar.")[-300:]}

    out_rel = str(dst.relative_to(config.ROOT)).replace("\\", "/")
    exports = dict(meta.get("exports") or {})
    exports[aspect] = out_rel
    jobs.update_library_item(clip_id, {"exports": exports, "updated_at": time.time()})
    return {"ok": True, "aspect": aspect, "path": out_rel, "exports": exports}
