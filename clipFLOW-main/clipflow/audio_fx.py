"""Efectos de audio y utilidades para ClipFlow Fase 4."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import config

_FILTER_CACHE: dict[str, bool] | None = None


def run(cmd: list[str], *, timeout: int | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, encoding="utf-8", errors="replace")


def detect_ffmpeg_filters(force: bool = False) -> dict[str, bool]:
    global _FILTER_CACHE
    if _FILTER_CACHE is not None and not force:
        return dict(_FILTER_CACHE)
    wanted = ["loudnorm", "arnndn", "afftdn", "sidechaincompress", "silencedetect", "silenceremove"]
    found = {k: False for k in wanted}
    try:
        r = run([config.ffmpeg(), "-hide_banner", "-filters"], timeout=30)
        text = (r.stdout or "") + "\n" + (r.stderr or "")
        for name in wanted:
            found[name] = bool(re.search(rf"\b{name}\b", text))
    except Exception:
        pass
    _FILTER_CACHE = found
    return dict(found)


def ffmpeg_filter_escape(path: str | Path) -> str:
    """Escape centralizado para rutas dentro de filtros FFmpeg (Windows/Linux).

    En Windows `C:/...` debe quedar `C\\:/...` (una sola barra escape); las
    comas, espacios, comillas y punto y coma se escapan una sola vez.
    """
    s = str(path).replace("\\", "/")
    s = re.sub(r"^([A-Za-z]):", r"\1\\:", s)
    return s.replace("'", "\\'").replace(",", "\\,").replace(";", "\\;").replace(" ", "\\ ")


def denoise_filter(mode: str, filters: dict[str, bool], warnings: list[str]) -> str:
    """Devuelve el filtro de reducción de ruido (o '' si no aplica)."""
    mode = str(mode or "auto").strip().lower()
    if mode == "auto":
        mode = "arnndn" if filters.get("arnndn") else ("afftdn" if filters.get("afftdn") else "off")
    if mode == "off":
        return ""
    if mode == "arnndn" and filters.get("arnndn"):
        model = config.MODELS / "arnndn-model.onnx"
        if model.exists():
            return f"arnndn=m='{ffmpeg_filter_escape(model)}'"
        warnings.append("Denoise arnndn activado pero falta data/models/arnndn-model.onnx; se omitió.")
        return ""
    if mode == "afftdn" and filters.get("afftdn"):
        return "afftdn=nf=-25"
    warnings.append(f"Denoise '{mode}' no disponible en FFmpeg; se omitió.")
    return ""


def ensure_within_data(path: str | Path) -> Path:
    p = Path(path).resolve()
    root = config.DATA.resolve()
    if root not in p.parents and p != root:
        raise ValueError("Ruta fuera de data/")
    return p


def safe_filename(name: str, *, default: str = "file.bin") -> str:
    base = Path(str(name or "")).name
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not base:
        base = default
    if ".." in base:
        base = base.replace("..", "_")
    return base[:120]


def probe_media(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    cmd = [config.ffprobe(), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(p)]
    r = run(cmd, timeout=60)
    info = {"ok": False, "video": False, "audio": False, "duration": 0.0, "w": 0, "h": 0, "fps": 30.0}
    try:
        data = json.loads(r.stdout or "{}")
    except Exception:
        return info
    fmt = data.get("format") or {}
    try:
        info["duration"] = float(fmt.get("duration") or 0.0)
    except Exception:
        pass
    for s in data.get("streams") or []:
        if s.get("codec_type") == "video":
            info["video"] = True
            info["w"] = int(s.get("width") or 0)
            info["h"] = int(s.get("height") or 0)
            fps = str(s.get("avg_frame_rate") or s.get("r_frame_rate") or "30/1")
            if "/" in fps:
                a, b = fps.split("/", 1)
                try:
                    info["fps"] = max(1.0, float(a) / float(b or 1))
                except Exception:
                    pass
        if s.get("codec_type") == "audio":
            info["audio"] = True
    info["ok"] = bool(info["video"] or info["audio"])
    return info


def normalize_media_to_vertical(src: str | Path, dst: Path, *, fps: int = 30) -> tuple[bool, str]:
    src_p = Path(src)
    info = probe_media(src_p)
    if not info.get("ok") or not info.get("video"):
        return False, "El archivo no tiene video válido."
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = f"scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={max(1,min(60,int(fps)))},format=yuv420p"
    cmd = [config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(src_p)]
    if not info.get("audio"):
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += ["-vf", vf, "-map", "0:v:0", "-map", "0:a:0" if info.get("audio") else "1:a:0"]
    if not info.get("audio"):
        cmd += ["-shortest"]
    cmd += [*config.video_codec_args(), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(dst)]
    r = run(cmd, timeout=900)
    if r.returncode != 0 or not dst.exists() or dst.stat().st_size < 1000:
        return False, (r.stderr or r.stdout or "No se pudo normalizar el video.")[-240:]
    return True, ""


def detect_silences(path: str | Path, *, min_silence: float = 0.8, noise_db: float = -35.0) -> list[dict[str, float]]:
    filters = detect_ffmpeg_filters()
    if not filters.get("silencedetect"):
        return []
    cmd = [config.ffmpeg(), "-hide_banner", "-i", str(path), "-af", f"silencedetect=noise={noise_db}dB:d={min_silence}", "-f", "null", "-"]
    r = run(cmd, timeout=600)
    text = (r.stderr or "") + "\n" + (r.stdout or "")
    silences: list[dict[str, float]] = []
    cur: dict[str, float] = {}
    for line in text.splitlines():
        m1 = re.search(r"silence_start:\s*([-\d.]+)", line)
        m2 = re.search(r"silence_end:\s*([-\d.]+)", line)
        if m1:
            try:
                cur = {"start": float(m1.group(1))}
            except Exception:
                cur = {}
        if m2 and cur.get("start") is not None:
            try:
                end = float(m2.group(1)); start = float(cur["start"])
                if end > start:
                    silences.append({"start": start, "end": end})
            except Exception:
                pass
            cur = {}
    silences.sort(key=lambda x: x["start"])
    return silences


def build_trim_plan(duration: float, silences: list[dict[str, float]], *, min_silence: float, keep_s: float, min_output_s: float) -> dict[str, Any]:
    dur = max(0.0, float(duration))
    keep_s = max(0.05, float(keep_s))
    min_silence = max(0.1, float(min_silence))
    min_output_s = max(0.0, float(min_output_s))
    intervals: list[tuple[float, float]] = []
    for s in sorted(silences, key=lambda x: x["start"]):
        a = max(0.0, float(s.get("start", 0.0))); b = min(dur, float(s.get("end", 0.0)))
        if b - a < min_silence:
            continue
        removable = max(0.0, (b - a) - keep_s)
        if removable <= 0.01:
            continue
        trim_a = a + keep_s / 2.0
        trim_b = b - keep_s / 2.0
        if trim_b - trim_a <= 0.01:
            continue
        intervals.append((trim_a, trim_b))
    merged: list[tuple[float, float]] = []
    for a, b in sorted(intervals):
        if not merged or a > merged[-1][1]:
            merged.append((a, b))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
    removed = sum(b - a for a, b in merged)
    allowed_remove = max(0.0, dur - min_output_s)
    if removed > allowed_remove and removed > 0:
        scale = allowed_remove / removed
        capped = []
        for a, b in merged:
            seg = b - a
            new_seg = seg * scale
            if new_seg <= 0.01:
                continue
            mid = (a + b) / 2.0
            na, nb = mid - new_seg / 2.0, mid + new_seg / 2.0
            capped.append((max(0.0, na), min(dur, nb)))
        merged = capped
        removed = sum(b - a for a, b in merged)
    keep: list[tuple[float, float]] = []
    cur = 0.0
    for a, b in merged:
        if a - cur > 0.05:
            keep.append((cur, a))
        cur = max(cur, b)
    if dur - cur > 0.05:
        keep.append((cur, dur))
    if not keep:
        keep = [(0.0, dur)]
    out_dur = max(0.0, dur - removed)
    return {
        "duration": dur,
        "silences": [{"start": round(a, 3), "end": round(b, 3)} for a, b in merged],
        "kept_segments": [{"start": round(a, 3), "end": round(b, 3)} for a, b in keep],
        "removed_seconds": round(removed, 3),
        "output_duration": round(out_dur, 3),
    }


def remap_time(t: float, plan: dict[str, Any]) -> float:
    dur = float(plan.get("duration", 0.0) or 0.0)
    kept = plan.get("kept_segments") or []
    t = max(0.0, min(dur, float(t)))
    nt = 0.0
    for seg in kept:
        a = float(seg.get("start", 0.0)); b = float(seg.get("end", 0.0))
        if t < a:
            return round(nt, 3)
        if t <= b:
            return round(nt + (t - a), 3)
        nt += (b - a)
    return round(nt, 3)


def remap_ranges(ranges: list[dict[str, Any]], plan: dict[str, Any], *, min_dur: float = 0.05) -> list[dict[str, Any]]:
    out = []
    for r in ranges:
        s = remap_time(float(r.get("start", 0.0)), plan)
        e = remap_time(float(r.get("end", 0.0)), plan)
        if e - s < min_dur:
            continue
        nr = dict(r)
        nr["start"] = round(s, 3); nr["end"] = round(e, 3)
        if isinstance(nr.get("words"), list):
            nw = []
            for w in nr["words"]:
                ws = remap_time(float(w.get("start", 0.0)), plan)
                we = remap_time(float(w.get("end", 0.0)), plan)
                if we - ws >= 0.03:
                    nw.append({"text": str(w.get("text", "")), "start": round(ws, 3), "end": round(we, 3)})
            nr["words"] = nw
        out.append(nr)
    return out


def apply_trim_plan(src: str | Path, dst: Path, plan: dict[str, Any], *, has_audio: bool = True) -> tuple[bool, str]:
    kept = plan.get("kept_segments") or []
    if not kept:
        return False, "No hay segmentos para recorte."
    dur = float(plan.get("duration", 0.0) or 0.0)
    if len(kept) == 1 and abs(float(kept[0]["start"])) < 0.01 and abs(float(kept[0]["end"]) - dur) < 0.01:
        shutil.copy2(src, dst)
        return True, ""
    dst.parent.mkdir(parents=True, exist_ok=True)
    v_select = "+".join([f"between(t,{float(s['start']):.3f},{float(s['end']):.3f})" for s in kept])
    a_select = "+".join([f"between(t,{float(s['start']):.3f},{float(s['end']):.3f})" for s in kept])
    vf = f"select='{v_select}',setpts=N/FRAME_RATE/TB"
    af = f"aselect='{a_select}',asetpts=N/SR/TB"
    cmd = [config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(src), "-vf", vf]
    if has_audio:
        cmd += ["-af", af]
    else:
        cmd += ["-an"]
    cmd += ["-map", "0:v:0"]
    if has_audio:
        cmd += ["-map", "0:a:0"]
    cmd += [*config.video_codec_args(), "-pix_fmt", "yuv420p"]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    cmd += ["-movflags", "+faststart", str(dst)]
    r = run(cmd, timeout=1200)
    if r.returncode != 0 or not dst.exists() or dst.stat().st_size < 1000:
        return False, (r.stderr or r.stdout or "No se pudo aplicar recorte de silencios.")[-240:]
    return True, ""


def _parse_loudnorm_json(text: str) -> dict[str, Any] | None:
    m = re.search(r"\{\s*\"input_i\"", text)
    if not m:
        return None
    # find matching-ish block
    start = text.rfind("{", 0, m.start() + 1)
    if start < 0:
        start = m.start()
    # naive: grab from start to next closing brace pair containing input_i
    blk = text[start:]
    # try to find end
    brace = 0
    end = -1
    for i, ch in enumerate(blk):
        if ch == "{":
            brace += 1
        elif ch == "}":
            brace -= 1
            if brace == 0:
                end = i + 1
                break
    if end > 0:
        try:
            return json.loads(blk[:end])
        except Exception:
            pass
    return None


def measure_loudnorm(path: str | Path, *, i: float = -14, tp: float = -1.5, lra: float = 11) -> dict[str, Any] | None:
    cmd = [config.ffmpeg(), "-hide_banner", "-i", str(path), "-af", f"loudnorm=I={i}:TP={tp}:LRA={lra}:print_format=json", "-f", "null", "-"]
    r = run(cmd, timeout=600)
    return _parse_loudnorm_json((r.stderr or "") + "\n" + (r.stdout or ""))


def loudnorm_filter(*, i: float, tp: float, lra: float, measured: dict[str, Any] | None = None) -> str:
    if measured:
        try:
            vals = {
                "input_i": float(measured["input_i"]),
                "input_tp": float(measured["input_tp"]),
                "input_lra": float(measured["input_lra"]),
                "input_thresh": float(measured["input_thresh"]),
                "target_offset": float(measured["target_offset"]),
            }
            # Audio silencioso puede dar -inf/-nan; FFmpeg rechaza esos valores.
            if not all(math.isfinite(v) for v in vals.values()):
                return f"loudnorm=I={i}:TP={tp}:LRA={lra}"
            mi = max(-99.0, min(0.0, vals["input_i"]))
            mtp = max(-99.0, min(0.0, vals["input_tp"]))
            mlra = max(0.0, min(99.0, vals["input_lra"]))
            mth = max(-99.0, min(0.0, vals["input_thresh"]))
            off = max(-99.0, min(99.0, vals["target_offset"]))
            return (
                f"loudnorm=I={i}:TP={tp}:LRA={lra}:"
                f"measured_I={mi}:measured_TP={mtp}:measured_LRA={mlra}:"
                f"measured_thresh={mth}:offset={off}:linear=true:print_format=summary"
            )
        except Exception:
            pass
    return f"loudnorm=I={i}:TP={tp}:LRA={lra}"
