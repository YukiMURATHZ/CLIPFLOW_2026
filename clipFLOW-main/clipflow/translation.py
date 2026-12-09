"""Subtítulos traducidos con Ollama local (Fase 6)."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from . import ai, audio_fx, config, jobs, settings

_BLOCK_RE = re.compile(
    r"(\d+)\s*\n(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})\s*\n(.*?)(?:\n\n|\Z)",
    flags=re.S,
)


def _safe_id(clip_id: str) -> str:
    return audio_fx.safe_filename(clip_id, default="clip")


def translated_path(clip_id: str, lang: str) -> Path:
    return config.CLIPS / "exports" / f"{_safe_id(clip_id)}_{str(lang or 'en')[:2].lower()}.srt"


def parse_srt(path: Path) -> list[dict[str, str]]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    except Exception:
        return []
    out = []
    for m in _BLOCK_RE.finditer(raw):
        text = " ".join(line.strip() for line in m.group(4).splitlines() if line.strip())
        if text:
            out.append({"start": m.group(2), "end": m.group(3), "text": text})
    return out


def _write_blocks(blocks: list[dict[str, str]], path: Path) -> None:
    lines: list[str] = []
    for i, b in enumerate(blocks, start=1):
        lines += [str(i), f"{b['start']} --> {b['end']}", str(b.get("text") or ""), ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def translate_srt(clip_id: str, target_lang: str | None = None) -> dict[str, Any]:
    p6 = settings.phase6()
    if not p6.get("enabled", True) or not p6.get("translate_enabled", False):
        return {"ok": False, "error": "La traducción está desactivada en Ajustes."}
    meta = jobs.find(clip_id)
    if not meta:
        return {"ok": False, "error": "Clip no encontrado."}
    rel = str(meta.get("srt") or "").strip()
    src = (config.ROOT / rel).resolve()
    if config.ROOT.resolve() not in src.parents or not src.is_file():
        return {"ok": False, "error": "El SRT del clip no está disponible."}
    blocks = parse_srt(src)
    if not blocks:
        return {"ok": False, "error": "El SRT no tiene frases traducibles."}

    lang = str(target_lang or p6.get("translate_target_lang") or "en").strip().lower()[:2]
    source = str(p6.get("translate_source_lang") or "es").strip().lower()[:2]
    texts, warning = ai.translate_texts(
        [b["text"] for b in blocks], source_lang=source, target_lang=lang
    )
    if len(texts) != len(blocks):
        texts = [b["text"] for b in blocks]
    for b, text in zip(blocks, texts):
        b["text"] = text

    dst = translated_path(clip_id, lang)
    _write_blocks(blocks, dst)
    out_rel = str(dst.relative_to(config.ROOT)).replace("\\", "/")
    translations = dict(meta.get("translations") or {})
    translations[lang] = out_rel
    jobs.update_library_item(clip_id, {"translations": translations, "updated_at": time.time()})
    return {
        "ok": True,
        "language": lang,
        "path": out_rel,
        "warning": warning,
        "phrases": len(blocks),
    }
