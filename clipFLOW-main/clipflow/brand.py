"""Kit de marca para ClipFlow Fase 4."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Any

from . import audio_fx, config

MAX_LOGO_BYTES = 5 * 1024 * 1024
MAX_VIDEO_BYTES = 100 * 1024 * 1024
ALLOWED_LOGO_EXT = {".png"}
ALLOWED_VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}


def _meta_path() -> Path:
    return config.BRAND / "brand.json"


def _read_meta() -> dict[str, Any]:
    try:
        data = json.loads(_meta_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _write_meta(data: dict[str, Any]) -> None:
    p = _meta_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def status() -> dict[str, Any]:
    config.ensure_dirs()
    m = _read_meta()
    logo = config.BRAND / "logo.png"
    intro = config.BRAND / "intro.mp4"
    outro = config.BRAND / "outro.mp4"
    return {
        "has_logo": logo.exists(),
        "logo_path": "data/brand/logo.png" if logo.exists() else "",
        "has_intro": intro.exists(),
        "intro_path": "data/brand/intro.mp4" if intro.exists() else "",
        "has_outro": outro.exists(),
        "outro_path": "data/brand/outro.mp4" if outro.exists() else "",
        "meta": m,
    }


def _validate_upload(filename: str, size: int, allowed: set[str], max_bytes: int, kind: str) -> str:
    safe = audio_fx.safe_filename(filename, default=f"{kind}.bin")
    ext = Path(safe).suffix.lower()
    if ext not in allowed:
        raise ValueError(f"Formato no permitido para {kind}. Usa: {', '.join(sorted(allowed))}")
    if size <= 0:
        raise ValueError(f"El archivo de {kind} está vacío.")
    if size > max_bytes:
        mb = max_bytes // (1024 * 1024)
        raise ValueError(f"El archivo de {kind} supera el máximo de {mb} MB.")
    if ".." in safe or "/" in safe or "\\" in safe:
        raise ValueError(f"Nombre de archivo inválido para {kind}.")
    return safe


def save_logo_upload(src_tmp: Path, original_name: str) -> dict[str, Any]:
    config.ensure_dirs()
    size = src_tmp.stat().st_size if src_tmp.exists() else 0
    _validate_upload(original_name, size, ALLOWED_LOGO_EXT, MAX_LOGO_BYTES, "logo")
    dst = config.BRAND / "logo.png"
    tmp = config.BRAND / f".logo-{uuid.uuid4().hex[:6]}.tmp.png"
    shutil.copy2(src_tmp, tmp)
    # Basic validation via ffprobe
    info = audio_fx.probe_media(tmp)
    if not info.get("video"):
        tmp.unlink(missing_ok=True)
        raise ValueError("El logo PNG no es válido.")
    os_replace(tmp, dst)
    m = _read_meta(); m["logo_name"] = audio_fx.safe_filename(original_name, default="logo.png"); m["logo_updated_at"] = __import__("time").time(); _write_meta(m)
    return status()


def save_video_upload(src_tmp: Path, original_name: str, kind: str) -> dict[str, Any]:
    if kind not in {"intro", "outro"}:
        raise ValueError("Tipo de video inválido.")
    config.ensure_dirs()
    size = src_tmp.stat().st_size if src_tmp.exists() else 0
    safe = _validate_upload(original_name, size, ALLOWED_VIDEO_EXT, MAX_VIDEO_BYTES, kind)
    # normalize to mp4 1080x1920
    dst = config.BRAND / f"{kind}.mp4"
    tmp_norm = config.BRAND / f".{kind}-{uuid.uuid4().hex[:6]}.norm.mp4"
    ok, err = audio_fx.normalize_media_to_vertical(src_tmp, tmp_norm, fps=30)
    if not ok:
        tmp_norm.unlink(missing_ok=True)
        raise ValueError(f"No se pudo validar/normalizar {kind}: {err}")
    os_replace(tmp_norm, dst)
    m = _read_meta(); m[f"{kind}_name"] = safe; m[f"{kind}_updated_at"] = __import__("time").time(); _write_meta(m)
    return status()


def os_replace(src: Path, dst: Path) -> None:
    import os
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.replace(str(src), str(dst))


def delete_asset(kind: str) -> dict[str, Any]:
    if kind not in {"logo", "intro", "outro"}:
        raise ValueError("Tipo de asset inválido.")
    ext = ".png" if kind == "logo" else ".mp4"
    p = config.BRAND / f"{kind}{ext}"
    p.unlink(missing_ok=True)
    m = _read_meta(); m.pop(f"{kind}_name", None); _write_meta(m)
    return status()


def get_asset_path(kind: str) -> Path | None:
    ext = ".png" if kind == "logo" else ".mp4"
    p = config.BRAND / f"{kind}{ext}"
    return p if p.exists() else None
