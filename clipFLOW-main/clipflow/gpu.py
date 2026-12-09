"""Detección de GPU/codecs con caída segura a CPU (Fase 5)."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import config

_ENCODERS: set[str] | None = None
_CUDA: bool | None = None

ENCODER_NAMES = {
    "nvenc": "h264_nvenc",
    "qsv": "h264_qsv",
    "amf": "h264_amf",
}

# Args mínimos de cada códec para el render de prueba.
# Nota: NVENC exige un tamaño mínimo de fotograma (128x128 lo rechaza:
# "Frame Dimension less than the minimum supported value"), y AMF usa
# qp_i/qp_p (no existe la opción -cqp en este FFmpeg).
_PROBE_ARGS = {
    "h264_nvenc": ["-preset", "p5", "-cq", "24", "-b:v", "0"],
    "h264_qsv": ["-preset", "medium", "-global_quality", "24", "-b:v", "0"],
    "h264_amf": ["-quality", "balanced", "-rc", "cqp", "-qp_i", "24", "-qp_p", "24"],
}


def _listed_encoders() -> set[str]:
    """Encoders que FFmpeg declara en `-encoders` (sin ejecutarlos)."""
    found: set[str] = set()
    try:
        r = subprocess.run(
            [config.ffmpeg(), "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=20,
        )
        text = (r.stdout or "") + "\n" + (r.stderr or "")
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] in {"h264_nvenc", "h264_qsv", "h264_amf", "libx264"}:
                found.add(parts[1])
    except Exception:
        pass
    return found


def _render_test(codec: str) -> bool:
    """Render de prueba real de 0.2 s con el encoder (Fase 2).

    El listado de `-encoders` solo dice que FFmpeg incluye el códec; en la
    práctica nvenc/qsv/amf fallan sin driver, sin GPU o con la GPU ocupada.
    Si el render de prueba falla, el encoder se descarta y se cae a libx264.
    """
    with tempfile.TemporaryDirectory(prefix="cf-enc-") as td:
        out = Path(td) / "probe.mp4"
        cmd = [
            config.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=red:s=640x360:d=0.2:r=30",
            "-c:v", codec, *_PROBE_ARGS.get(codec, []),
            "-pix_fmt", "yuv420p", str(out),
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except Exception:
            return False
        return r.returncode == 0 and out.exists() and out.stat().st_size > 0


def available_encoders(force: bool = False) -> set[str]:
    """Encoders que superan un render de prueba real (cached)."""
    global _ENCODERS
    if _ENCODERS is not None and not force:
        return set(_ENCODERS)
    listed = _listed_encoders()
    found: set[str] = set()
    for codec in ("h264_nvenc", "h264_qsv", "h264_amf"):
        if codec in listed and _render_test(codec):
            found.add(codec)
    if "libx264" in listed:
        found.add("libx264")
    _ENCODERS = found
    return set(found)


def encoder_available(name: str) -> bool:
    key = str(name or "").strip().lower()
    actual = ENCODER_NAMES.get(key, key)
    return actual in available_encoders()


def best_encoder() -> str:
    for key in ("nvenc", "qsv", "amf"):
        if encoder_available(key):
            return key
    return "cpu"


def cuda_available(force: bool = False) -> bool:
    global _CUDA
    if _CUDA is not None and not force:
        return bool(_CUDA)
    ok = False
    try:
        # ctranslate2 (faster-whisper) es quien realmente usará la GPU;
        # torch puede ser CPU-only aunque la GPU exista.
        import ctranslate2
        ok = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        ok = False
    if not ok:
        try:
            import torch
            ok = bool(torch.cuda.is_available())
        except Exception:
            ok = False
    _CUDA = ok
    return ok


def describe() -> dict[str, Any]:
    encoders = available_encoders()
    cuda = cuda_available()
    best = best_encoder()
    return {
        "encoders": {
            "nvenc": "h264_nvenc" in encoders,
            "qsv": "h264_qsv" in encoders,
            "amf": "h264_amf" in encoders,
            "cpu": "libx264" in encoders,
        },
        "best_encoder": best,
        "cuda": cuda,
        "whisper_device": "cuda" if cuda else "cpu",
        "fallback_reason": "" if best != "cpu" or cuda else "Sin GPU detectable; se usa CPU.",
    }
