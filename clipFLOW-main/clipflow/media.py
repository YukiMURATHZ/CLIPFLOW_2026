"""Descarga, análisis de audio, selección de momentos y render 9:16 con ffmpeg."""

from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from . import captions, config

KEYWORDS = [
    "no way", "oh my god", "let's go", "clip that", "clip it",
    "increíble", "no puede ser", "jaja", "jajaja", "wow", "vas a ver",
    "espera", "mira esto", "policía", "corre", "ganamos", "victoria",
    "¿qué?", "¿en serio?", "impresionante", "brutal", "bestial", "me muero",
]


def run(cmd: list[str], *, timeout: int | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd,
        encoding="utf-8", errors="replace",
    )


def probe_duration(path: str | Path) -> float:
    r = run([config.ffprobe(), "-v", "error", "-show_entries",
             "format=duration", "-of", "default=nw=1:nk=1", str(path)])
    try:
        return float(r.stdout.strip().splitlines()[0])
    except Exception:
        return 0.0


def has_audio(path: str | Path) -> bool:
    r = run([config.ffprobe(), "-v", "error", "-select_streams", "a",
             "-show_entries", "stream=index", "-of", "csv=p=0", str(path)])
    return bool(r.stdout.strip())


def visual_activity(video: str | Path, step: float = 15.0) -> float:
    """Puntuación visual local: movimiento + cambio de escena (sin modelos ni red)."""
    r = subprocess.run(
        [config.ffmpeg(), "-v", "error", "-i", str(video),
         "-vf", f"fps=1/{step},scale=192:108",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, timeout=1800,
    )
    size = 192 * 108 * 3
    data = np.frombuffer(r.stdout, dtype=np.uint8)
    frames = len(data) // size
    if frames < 2:
        return 0.0
    rgb = data[:frames * size].reshape(frames, 108, 192, 3).astype(np.float32)
    gray = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    movement = float(np.mean(np.abs(np.diff(gray, axis=0))) / 255.0)
    hist = np.array([np.histogram(f, bins=16, range=(0, 256))[0] for f in gray],
                    dtype=np.float32)
    h1, h2 = hist[:-1], hist[1:]
    corr = []
    for a, b in zip(h1, h2):
        if a.std() > 0 and b.std() > 0:
            corr.append(float(np.corrcoef(a, b)[0, 1]))
        else:
            corr.append(1.0)
    scene = float(np.mean(1.0 - np.clip(corr, -1.0, 1.0)))
    base = min(100.0, 45 * movement + 35 * scene + (8.0 if movement > 0.12 else 0.0))
    return round(min(100.0, base + 15.0), 1)


def _yt_cookie_args() -> list[str]:
    args: list[str] = []
    if config.COOKIES_BROWSER:
        args += ["--cookies-from-browser", config.COOKIES_BROWSER]
    if config.COOKIES_FILE and Path(config.COOKIES_FILE).exists():
        args += ["--cookies", config.COOKIES_FILE]
    return args


def _yt_common_args() -> list[str]:
    # YouTube necesita un runtime JS para algunos formatos; node ya está instalado.
    return ["--no-warnings", "--js-runtimes", "node", "--no-playlist"]


def _explicar_error(texto: str) -> str:
    t = texto or ""
    bajo = t.lower()
    if "not a bot" in bajo or "sign in to confirm" in bajo:
        return ("YouTube pidió verificación. Abre el navegador, inicia sesión y "
                "configura CLIPFLOW_COOKIES_BROWSER=chrome antes de iniciar ClipFlow.")
    if "private video" in bajo or "member-only" in bajo:
        return "El video es privado o solo para miembros; ClipFlow no puede abrirlo."
    if "video unavailable" in bajo:
        return "El video no está disponible o fue eliminado."
    if "unsupported url" in bajo:
        return "Ese sitio no es compatible. Usa YouTube, Twitch o Kick."
    lines = [x.strip() for x in t.splitlines() if x.strip()]
    return (lines[-1] if lines else "No se pudo descargar el video")[:500]


def is_url(value: str) -> bool:
    return value.startswith(("http://", "https://"))


def download_audio(url: str, dest: Path) -> Path:
    """Solo audio, en la calidad más baja útil: es suficiente para detectar picos."""
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "source_audio.%(ext)s"
    cmd = [config.yt_dlp(), *_yt_common_args(),
           "-f", "worstaudio/bestaudio/best",
           "-o", str(out), *_yt_cookie_args(), "--", url]
    r = run(cmd, timeout=3600)
    if r.returncode != 0:
        raise RuntimeError(_explicar_error(r.stderr))
    files = sorted(dest.glob("source_audio.*"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise RuntimeError("yt-dlp no produjo ningún archivo de audio")
    return files[-1]


def download_section(url: str, start: float, end: float, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "section.%(ext)s"
    section = f"*{int(start)}-{int(math.ceil(end))}"
    cmd = [
        config.yt_dlp(), *_yt_common_args(), "--download-sections", section,
        "--force-keyframes-at-cuts",
        "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
        "-o", str(out), *_yt_cookie_args(), "--", url,
    ]
    r = run(cmd, timeout=3600)
    if r.returncode != 0 or not list(dest.glob("section.*")):
        # Fallback: audio + video juntos sin section (yt-dlp antiguo o sitio raro)
        cmd = [config.yt_dlp(), *_yt_common_args(),
               "-f", "bv*[height<=1080]+ba/b",
               "-o", str(out), *_yt_cookie_args(), "--", url]
        r2 = run(cmd, timeout=3600)
        if r2.returncode != 0:
            raise RuntimeError(_explicar_error(r2.stderr or r.stderr))
    files = sorted(dest.glob("section.*"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise RuntimeError("No se obtuvo video para el fragmento")
    raw = files[-1]
    dur = probe_duration(raw)
    if dur > (end - start) + 3:
        exact = dest / "section_exact.mp4"
        run([config.ffmpeg(), "-y", "-loglevel", "error", "-ss", f"{start:.3f}",
             "-i", str(raw), "-t", f"{end - start:.3f}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-c:a", "aac", "-b:a", "160k", str(exact)], timeout=1800)
        if exact.exists():
            return exact
    return raw


def prepare_local_section(source: str, start: float, end: float, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "section.mp4"
    run([
        config.ffmpeg(), "-y", "-loglevel", "error", "-ss", f"{start:.3f}",
        "-i", source, "-t", f"{end - start:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "160k", str(out),
    ], timeout=1800)
    if not out.exists():
        raise RuntimeError("No se pudo cortar el fragmento del archivo local")
    return out


def loudness_curve(audio: str | Path, step: float = 0.5) -> list[float]:
    """dB RMS cada `step` segundos, usando ffmpeg + numpy."""
    r = subprocess.run(
        [config.ffmpeg(), "-v", "error", "-i", str(audio),
         "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
        capture_output=True, timeout=3600,
    )
    data = np.frombuffer(r.stdout, dtype=np.float32)
    if data.size == 0:
        return []
    n = max(1, int(16000 * step))
    out: list[float] = []
    for i in range(0, data.size, n):
        chunk = data[i:i + n]
        rms = float(np.sqrt(np.mean(np.square(chunk, dtype=np.float64))))
        out.append(20 * math.log10(rms + 1e-8))
    return out


def _rolling_baseline(values: list[float], idx: int, window: int = 240) -> float:
    lo = max(0, idx - window)
    sample = values[lo:idx] or values[:1]
    return float(np.median(sample)) if sample else -40.0


def find_candidates(
    curve: list[float],
    words: list[dict[str, Any]],
    min_len: float,
    max_len: float,
    count: int,
) -> list[dict[str, Any]]:
    """Picos de volumen + palabras clave -> ventana de clip con score heurístico."""
    if not curve:
        return []
    step = 0.5
    sep = max(60.0, max_len * 2.0)  # evita clips casi repetidos del mismo momento
    peaks: list[tuple[float, float]] = []
    for i, db in enumerate(curve):
        base = _rolling_baseline(curve, i)
        delta = db - base
        if delta < 5.5 or db < -38:
            continue
        lo = max(0, i - 8)
        hi = min(len(curve), i + 9)
        if db < max(curve[lo:hi]):
            continue
        t = i * step
        if peaks and t - peaks[-1][0] < sep:
            if delta > peaks[-1][1]:
                peaks[-1] = (t, delta)
            continue
        peaks.append((t, delta))

    for w in words:
        text = w["text"].lower().strip("¿?.,! ")
        if any(k in text for k in KEYWORDS):
            t = w["start"]
            if not peaks or all(abs(t - p[0]) > sep * 0.8 for p in peaks):
                peaks.append((t, 6.0))

    words_sorted = sorted(words, key=lambda x: x["start"])
    candidates: list[dict[str, Any]] = []
    for t, delta in peaks:
        total = len(curve) * step
        # El momento fuerte queda cerca del final, no en el centro: así el clip
        # incluye la previa y termina en el pico, como en los shorts que funcionan.
        span = min(max_len, max(min_len, min_len + delta * 1.6))
        start = max(0.0, t - span * 0.72)
        end = min(total, t + span * 0.28)

        # Pausa antes del inicio: se compara con la palabra ANTERIOR (la propia
        # palabra queda excluida; antes su fin se incluía y el hueco nunca valía).
        gaps = [w["start"] for w in words_sorted
                if start - 2.0 <= w["start"] <= start + 4.0
                and w["start"] - max(
                    (p["end"] for p in words_sorted if p["start"] < w["start"]), default=0.0
                ) > 0.55]
        if gaps:
            start = min(gaps, key=lambda g: abs(g - start))
        # Pausa del final: se compara con la palabra SIGUIENTE.
        gaps_end = [w["end"] for w in words_sorted
                    if end - 4.0 <= w["end"] <= end + 2.0
                    and (min((p["start"] for p in words_sorted if p["start"] > w["start"]),
                             default=1e9) - w["end"]) > 0.55]
        if gaps_end:
            end = max(gaps_end, key=lambda e: abs(e - end))

        if end - start < min_len:
            if total >= min_len:
                # Si el pico cae al final, movemos el inicio para no acortar el clip.
                start = max(0.0, total - min_len)
                end = total
            else:
                end = min(start + min_len, total)
        if end - start > max_len:
            start = max(0.0, end - max_len)

        overlap = False
        for c in candidates:
            if min(c["end"], end) - max(c["start"], start) > 0.5 * min(c["end"] - c["start"], end - start):
                overlap = True
                break
        if overlap:
            continue

        text = " ".join(w["text"] for w in words_sorted if start <= w["start"] <= end)
        heuristic = min(96, 48 + int(delta * 3.2) + (6 if any(k in text.lower() for k in KEYWORDS) else 0))
        candidates.append({
            "start": round(start, 2),
            "end": round(end, 2),
            "heuristic": heuristic,
            "delta": round(delta, 1),
            "text": text[:1200],
        })

    candidates.sort(key=lambda c: c["heuristic"], reverse=True)
    return candidates[:max(count * 2, count)]


def snap_to_phrase_bounds(
    start: float,
    end: float,
    words: list[dict[str, Any]],
    *,
    min_len: float,
    max_len: float,
    total: float,
    pause_s: float = 0.3,
) -> tuple[float, float]:
    """Ajusta inicio/fin a pausas naturales o fin de oración, respetando min/max."""
    if not words or total <= 0:
        s = max(0.0, min(start, max(0.0, total - min_len)))
        e = min(total, max(s + min_len, end))
        if e - s > max_len:
            s = max(0.0, e - max_len)
        return round(s, 2), round(e, 2)

    ws = sorted(
        [{"start": float(w["start"]), "end": float(w["end"]), "text": str(w.get("text", ""))}
         for w in words if "start" in w and "end" in w],
        key=lambda w: w["start"],
    )
    if not ws:
        return round(max(0.0, start), 2), round(min(total, end), 2)

    def is_boundary(i: int) -> bool:
        t = ws[i]["text"].strip()
        if t.endswith((".", "!", "?", "…")):
            return True
        if i + 1 < len(ws):
            gap = ws[i + 1]["start"] - ws[i]["end"]
            if gap >= pause_s:
                return True
        return False

    starts = [0.0] + [ws[i + 1]["start"] for i in range(len(ws) - 1) if is_boundary(i)]
    ends = [ws[i]["end"] for i in range(len(ws)) if is_boundary(i)] + [total]
    starts = sorted({round(max(0.0, s), 2) for s in starts})
    ends = sorted({round(min(total, e), 2) for e in ends})

    # Prefer boundaries near requested window; never violate min_len.
    target_start, target_end = start, end
    best = (max(0.0, start), min(total, end))
    best_score = float("inf")
    for s in starts:
        if s > target_start + 12:
            continue
        for e in ends:
            if e < target_end - 12:
                continue
            dur = e - s
            if dur < min_len - 0.2 or dur > max_len + 0.2:
                continue
            score = abs(s - target_start) + abs(e - target_end)
            # small bonus if it keeps strong tail near requested end
            score += 0.15 * abs((e - s) - (target_end - target_start))
            if score < best_score:
                best_score = score
                best = (s, e)
    s, e = best
    if e - s < min_len:
        e = min(total, s + min_len)
        s = max(0.0, e - min_len)
    if e - s > max_len:
        # keep tail close to target_end
        e = min(total, max(s + min_len, target_end))
        s = max(0.0, e - max_len)
    return round(max(0.0, s), 2), round(min(total, e), 2)


def combine_candidate_scores(
    candidates: list[dict[str, Any]],
    *,
    weights: dict[str, float],
) -> list[dict[str, Any]]:
    """Combina score semántico + volumen/heurística + visual con pesos configurables."""
    w_sem = max(0.0, float(weights.get("semantic", 0.45)))
    w_vol = max(0.0, float(weights.get("volume", 0.30)))
    w_vis = max(0.0, float(weights.get("visual", 0.25)))
    total = w_sem + w_vol + w_vis
    if total <= 0:
        w_sem, w_vol, w_vis = 0.45, 0.30, 0.25
        total = 1.0
    w_sem, w_vol, w_vis = w_sem / total, w_vol / total, w_vis / total

    out = []
    for c in candidates:
        raw_sem = c.get("semantic_score", c.get("score_semantic"))
        missing_semantic = raw_sem is None
        try:
            sem = float(raw_sem or 0.0)
        except (TypeError, ValueError):
            sem = 0.0
            missing_semantic = True
        try:
            vol = float(c.get("heuristic", 0.0) or 0.0)
        except (TypeError, ValueError):
            vol = 0.0
        try:
            vis = float(c.get("visual", 0.0) or 0.0)
        except (TypeError, ValueError):
            vis = 0.0
        # if semantic missing, redistribute semantic weight proportionally to available signals
        if missing_semantic:
            denom = (w_vol + w_vis) or 1.0
            score = (w_vol / denom) * vol + (w_vis / denom) * vis
        else:
            score = w_sem * sem + w_vol * vol + w_vis * vis
        c2 = dict(c)
        c2["score"] = round(max(0.0, min(100.0, score)), 1)
        c2["score_breakdown"] = {
            "semantic": round(sem, 1),
            "volume": round(vol, 1),
            "visual": round(vis, 1),
            "weights": {"semantic": round(w_sem, 4), "volume": round(w_vol, 4), "visual": round(w_vis, 4)},
        }
        out.append(c2)
    out.sort(key=lambda x: x.get("score", 0), reverse=True)
    return out



def copy_file(src: str | Path, dst: Path) -> Path:
    import shutil
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def waveform_peaks(audio_path: str | Path, width: int = 900) -> list[float]:
    try:
        r = run([config.ffmpeg(), "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", "4000", "-f", "f32le", "-"], timeout=300)
        data = np.frombuffer(r.stdout, dtype=np.float32)
        if data.size == 0:
            return []
        data = np.abs(data)
        width = max(100, min(2000, int(width)))
        chunk = max(1, data.size // width)
        peaks = []
        for i in range(0, data.size, chunk):
            seg = data[i:i+chunk]
            if seg.size:
                peaks.append(float(np.percentile(seg, 95)))
            if len(peaks) >= width:
                break
        mx = max(peaks) or 1.0
        return [round(min(1.0, p / mx), 4) for p in peaks]
    except Exception:
        return []


def extract_audio_segment(src: str | Path, start: float, end: float, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.2, end - start)
    run([config.ffmpeg(), "-y", "-loglevel", "error", "-ss", f"{max(0, start):.3f}", "-i", str(src), "-t", f"{dur:.3f}", "-ac", "1", "-ar", "16000", str(dst)], timeout=300)
    if not dst.exists():
        raise RuntimeError("No se pudo extraer audio del tramo")
    return dst



def _phase4_defaults() -> dict[str, Any]:
    try:
        from . import settings
        return settings.phase4()
    except Exception:
        return {}


def _resolve_phase4(phase4: dict[str, Any] | None = None) -> dict[str, Any]:
    p4 = _phase4_defaults()
    if isinstance(phase4, dict):
        p4.update(phase4)
    return p4


def _collect_words(words: list[dict[str, Any]] | None, raw: str | Path) -> list[dict[str, Any]]:
    if words is not None:
        return words
    w, _ = captions.transcribe(str(raw))
    return w


def _build_progress_filter(duration: float, *, position: str, height: int, color: str) -> str:
    # drawbox x grows with time; clamp duration
    dur = max(0.1, float(duration))
    h = max(2, min(30, int(height)))
    # En drawbox, 'h' es el alto del propio rectángulo; la altura de entrada es 'ih'.
    y = "0" if str(position).lower() == "top" else f"ih-{h}"
    c = str(color or "#7C5CFF").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        c = "7C5CFF"
    # FFmpeg de esta builds no permite usar 't' en la geometría de drawbox.
    # Se simula la barra con 20 cajas de ancho fijo activadas por timeline.
    steps = 20
    parts = []
    for i in range(1, steps + 1):
        tt = dur * i / steps
        parts.append(
            f"drawbox=x=0:y={y}:w='iw*{i / steps:.4f}':h={h}:"
            f"color=0x{c}FF:t=fill:enable='gte(t,{tt:.3f})'"
        )
    return ",".join(parts)


def _audio_filter_for_source(source_label: str, p4: dict[str, Any], filters: dict[str, bool], warnings: list[str], *, denoise_mode: str) -> str:
    chain = [f"[{source_label}]asetpts=N/SR/TB"]
    if p4.get("audio_denoise_enabled") and denoise_mode != "off":
        from . import audio_fx
        pre = audio_fx.denoise_filter(denoise_mode, filters, warnings)
        if pre:
            chain.append(pre)
    chain.append("aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo")
    return ",".join(chain)


def _resolve_music_path(p4: dict[str, Any], warnings: list[str]) -> Path | None:
    if not p4.get("audio_music_enabled"):
        return None
    track = str(p4.get("audio_music_track") or "").strip()
    if not track:
        warnings.append("Música activada pero no hay pista seleccionada; se omitió.")
        return None
    p = Path(track)
    if not p.is_absolute():
        p = (config.MUSIC / track).resolve()
    try:
        from . import audio_fx
        p = audio_fx.ensure_within_data(p)
    except Exception:
        warnings.append("La pista de música está fuera de data/ o es inválida; se omitió.")
        return None
    if not p.exists():
        warnings.append(f"Pista de música no encontrada: {p.name}; se omitió.")
        return None
    if p.suffix.lower() not in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}:
        warnings.append("Formato de música no soportado; se omitió.")
        return None
    return p


def _brand_asset(kind: str, enabled: bool, warnings: list[str]) -> Path | None:
    if not enabled:
        return None
    try:
        from . import brand
        p = brand.get_asset_path(kind)
    except Exception:
        p = None
    if p and p.exists():
        return p
    warnings.append(f"Recurso de marca '{kind}' no encontrado; se omitió.")
    return None


def render_clip(
    raw: str | Path,
    title: str,
    hook: str,
    out_path: Path,
    workdir: Path,
    layout: str = "centro",
    words: list[dict[str, Any]] | None = None,
    *,
    source: str = "",
    reframe_mode: str | None = None,
    facecam_rect: dict[str, Any] | None = None,
    phase4: dict[str, Any] | None = None,
    subtitle_template: dict[str, Any] | str | None = None,
    preview_mode: bool = False,
) -> dict[str, Any]:
    """Render 9:16 con portada, subtítulos, reencuadre y Fase 4 opcional."""
    from . import audio_fx, captions as cap_mod, templates as tpl_mod, zoom as zoom_mod

    workdir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    p4 = _resolve_phase4(phase4)
    p4_enabled = bool(p4.get("enabled", True))
    warnings: list[str] = []
    filters = audio_fx.detect_ffmpeg_filters()

    # Resolve template
    tpl = None
    if isinstance(subtitle_template, dict):
        tpl = tpl_mod.normalize_template(subtitle_template)
    elif isinstance(subtitle_template, str) and subtitle_template.strip():
        tpl = tpl_mod.get_template(subtitle_template.strip())
    else:
        tpl = tpl_mod.get_template(str(p4.get("subtitle_template", "minimal")))

    brand_enabled = p4_enabled and bool(p4.get("brand_enabled"))
    brand_logo_enabled = brand_enabled and bool(p4.get("brand_logo_enabled"))
    brand_intro_enabled = brand_enabled and bool(p4.get("brand_intro_enabled"))
    brand_outro_enabled = brand_enabled and bool(p4.get("brand_outro_enabled"))
    use_brand_color_for_keywords = brand_enabled and bool(p4.get("brand_use_color_for_keywords"))
    brand_color = str(p4.get("brand_color", "#7C5CFF"))

    # prepare working input
    src_input = Path(raw)
    src_info = audio_fx.probe_media(src_input)
    duration = float(src_info.get("duration") or probe_duration(src_input) or 30.0)
    has_a = bool(src_info.get("audio") or has_audio(src_input))

    denoise_mode = str(p4.get("audio_denoise_mode", "auto") or "auto").lower()
    if preview_mode or not p4_enabled or not p4.get("audio_denoise_enabled") or not has_a:
        denoise_mode = "off"

    # A1: denoise ANTES del recorte de silencios. Se genera un input temporal
    # con el audio ya denoizado y se desactiva el denoise del body para no
    # aplicarlo dos veces. Si falla, se omite con aviso y se sigue con el original.
    trim_source = src_input
    if denoise_mode != "off":
        pre_denoise = audio_fx.denoise_filter(denoise_mode, filters, warnings)
        if pre_denoise:
            denoised = workdir / "denoised_input.mp4"
            pre_cmd = [config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(src_input),
                       "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                       "-af", pre_denoise, "-c:a", "aac", "-b:a", "192k",
                       "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(denoised)]
            r_pre = run(pre_cmd, timeout=900, cwd=workdir)
            if denoised.exists() and denoised.stat().st_size > 1000:
                trim_source = denoised
                denoise_mode = "off"  # ya aplicado; el body no lo repite
            else:
                warnings.append(f"Denoise previo omitido: {(r_pre.stderr or '')[-160:]}")

    # Silence trim: after denoise (we use select/aselect), not in preview
    trim_plan = None
    trimmed_input = trim_source
    if p4_enabled and p4.get("audio_silence_trim_enabled") and not preview_mode:
        silences = audio_fx.detect_silences(trim_source, min_silence=float(p4.get("audio_silence_min_s", 0.8)))
        plan = audio_fx.build_trim_plan(duration, silences, min_silence=float(p4.get("audio_silence_min_s", 0.8)), keep_s=float(p4.get("audio_silence_keep_s", 0.3)), min_output_s=2.0)
        if float(plan.get("removed_seconds", 0.0)) > 0.05:
            trimmed = workdir / "trimmed.mp4"
            ok, err = audio_fx.apply_trim_plan(trim_source, trimmed, plan, has_audio=has_a)
            if ok and trimmed.exists():
                trimmed_input = trimmed
                trim_plan = plan
                duration = float(plan.get("output_duration", duration) or duration)
            else:
                warnings.append(f"Recorte de silencios omitido: {err}")
        else:
            trim_plan = plan

    # collect/remap words
    words_in = _collect_words(words, src_input)
    if trim_plan and float(trim_plan.get("removed_seconds", 0.0)) > 0.05:
        # words_in are expected in raw/original clip timeline; remap
        remapped = []
        for w in words_in:
            ws = audio_fx.remap_time(float(w.get("start", 0.0)), trim_plan)
            we = audio_fx.remap_time(float(w.get("end", 0.0)), trim_plan)
            if we - ws >= 0.03:
                remapped.append({"text": str(w.get("text", "")), "start": ws, "end": we})
        words_in = remapped

    intro_sec = 0.0 if preview_mode else 2.0
    srt_final = out_path.with_suffix(".srt")
    # El cuerpo (body.mp4) empieza en t=0: sus subtítulos NO llevan desfase.
    # El SRT final sí, porque el vídeo terminado anteponga la portada (+intro de marca).
    srt_offset = intro_sec

    # Keyword extraction (local/Ollama) max 3 per phrase
    keywords: list[str] = []
    emojis: dict[str, str] = {}
    if p4_enabled and (p4.get("subtitle_keywords") or p4.get("subtitle_emojis")):
        try:
            from . import ai as ai_mod
            phrases_txt = [str(w.get("text", "")) for w in words_in]
            joined = " ".join(phrases_txt)[:4000]
            if p4.get("subtitle_keywords"):
                keywords = ai_mod.extract_keywords(joined, max_keywords=max(3, min(12, len(words_in)//2 + 3)))
            if p4.get("subtitle_emojis"):
                emojis = ai_mod.suggest_emojis(keywords) if keywords else {}
        except Exception as exc:
            warnings.append(f"Keywords/emojis omitidos: {str(exc)[:120]}")

    # Subtitle files
    ass_name, cover_ass_name = "subtitle.ass", "cover.ass"
    # SRT y ASS del cuerpo van en el timeline del cuerpo (sin portada); el SRT
    # final, en el del vídeo terminado. captions.srt es el gemelo de subtitle.ass.
    cap_mod.write_srt(words_in, str(workdir / "captions.srt"), offset=0.0)
    sub_info = cap_mod.write_ass(words_in, title, hook, duration, str(workdir / ass_name), offset=0.0, template=tpl, keywords=keywords, emojis=emojis, brand_color=brand_color if use_brand_color_for_keywords else None, keyword_color=brand_color if use_brand_color_for_keywords else None)
    cap_mod.write_cover_ass(title, hook, str(workdir / cover_ass_name), intro_sec or 2.0, template=tpl)
    if sub_info.get("font_warning"):
        warnings.append(str(sub_info["font_warning"]))
    fontsdir = sub_info.get("fontsdir")

    # Reframe + optional zoom
    mode = (reframe_mode or layout or "center").lower()
    reframe_info: dict[str, Any] = {"mode_used": mode, "detector_used": "none", "fallback": False, "reason": "layout_estatico"}
    zoom_windows = []
    if p4_enabled and p4.get("zoom_enabled") and not preview_mode:
        try:
            phrases = cap_mod.words_to_phrases(words_in, max_words=8, max_gap=0.8, max_dur=3.2)
            zoom_windows = zoom_mod.compute_zoom_windows(duration, phrases, enabled=True, amount_pct=int(p4.get("zoom_amount_pct", 7)), min_gap_s=float(p4.get("zoom_min_gap_s", 4.0)), max_per_clip=int(p4.get("zoom_max_per_clip", 6)))
        except Exception as exc:
            warnings.append(f"Zoom dinámico omitido: {str(exc)[:120]}")
    try:
        from . import reframe as reframe_mod
        reframe_info = reframe_mod.build_filter(mode, source or str(raw), 0.0, duration, trimmed_input, facecam_rect=facecam_rect, zoom_windows=zoom_windows)
        filt_base = reframe_info.get("filter") or "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
    except Exception as exc:
        y = {"arriba": "0", "abajo": "(ih-oh)", "centro": "(ih-oh)/2", "center": "(ih-oh)/2"}.get(mode, "(ih-oh)/2")
        filt_base = ("scale=1080:1920:force_original_aspect_ratio=increase," f"crop=1080:1920:(iw-ow)/2:{y},setsar=1,fps=30")
        reframe_info = {"mode_used": "center", "detector_used": "none", "fallback": True, "reason": f"error_reframe:{str(exc)[:80]}"}

    # Cover frame
    cover = workdir / "cover.jpg"
    cover_filter = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1"
    run([config.ffmpeg(), "-y", "-loglevel", "error", "-ss", f"{min(2.0, duration * 0.25):.3f}", "-i", str(trimmed_input), "-frames:v", "1", "-vf", cover_filter, "-q:v", "2", str(cover)], timeout=120)
    if not cover.exists():
        run([config.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x120b1e:s=1080x1920:d=2", "-frames:v", "1", "-q:v", "2", str(cover)], timeout=120)

    # Subtitle filter
    ass_path = (workdir / ass_name).resolve()
    cover_ass_path = (workdir / cover_ass_name).resolve()
    sub_filter = f"subtitles='{cap_mod.ffmpeg_filter_escape(ass_path)}'"
    cover_sub_filter = f"subtitles='{cap_mod.ffmpeg_filter_escape(cover_ass_path)}'"
    if fontsdir:
        fd = cap_mod.ffmpeg_filter_escape(fontsdir)
        sub_filter = f"subtitles='{cap_mod.ffmpeg_filter_escape(ass_path)}':fontsdir='{fd}'"
        cover_sub_filter = f"subtitles='{cap_mod.ffmpeg_filter_escape(cover_ass_path)}':fontsdir='{fd}'"

    # Optional progress bar (on body/clip, excluding cover; fine to include in body)
    progress_filter = None
    if p4_enabled and p4.get("progress_bar_enabled"):
        progress_filter = _build_progress_filter(duration, position=str(p4.get("progress_bar_position", "bottom")), height=int(p4.get("progress_bar_height_px", 8)), color=str(p4.get("progress_bar_color", "#7C5CFF")))

    # Video filter chain for body
    vf_parts = [filt_base, sub_filter]
    if progress_filter:
        vf_parts.append(progress_filter)
    # logo overlay
    logo_path = _brand_asset("logo", brand_logo_enabled and not preview_mode, warnings)
    logo_input_idx = None

    # Build body command
    cmd = [config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(trimmed_input)]
    inputs = [str(trimmed_input)]
    # music input optional
    music_path = _resolve_music_path(p4, warnings) if (p4_enabled and not preview_mode) else None
    if music_path:
        cmd += ["-stream_loop", "-1", "-i", str(music_path)]
        inputs.append(str(music_path))
    if logo_path:
        cmd += ["-i", str(logo_path)]
        inputs.append(str(logo_path))
        logo_input_idx = len(inputs) - 1

    # Build filter_complex for audio/video composition
    filter_complex = []
    v_label = "[vout]"
    # video chain
    vchain = "[0:v]" + ",".join(vf_parts) + "[vpre]"
    filter_complex.append(vchain)
    last_v = "[vpre]"
    if logo_input_idx is not None:
        pos = str(p4.get("brand_logo_position", "bottom-right"))
        size_pct = max(4, min(30, int(p4.get("brand_logo_size_pct", 12))))
        opacity = max(0.05, min(1.0, float(p4.get("brand_logo_opacity", 0.85))))
        margin = 36
        # El logo mide un porcentaje del ancho final (1080 px), no del logo.
        ow = f"1080*{size_pct/100:.4f}"
        pos_map = {
            "top-left": (str(margin), str(margin)),
            "top-right": (f"W-w-{margin}", str(margin)),
            "bottom-left": (str(margin), f"H-h-{margin}"),
            "bottom-right": (f"W-w-{margin}", f"H-h-{margin}"),
        }
        x, y = pos_map.get(pos, pos_map["bottom-right"])
        filter_complex.append(f"[{logo_input_idx}:v]format=rgba,colorchannelmixer=aa={opacity:.3f},scale={ow}:-1[lg]")
        filter_complex.append(f"{last_v}[lg]overlay={x}:{y}[vlogo]")
        last_v = "[vlogo]"
    filter_complex.append(f"{last_v}format=yuv420p[vout]")

    # audio chain (Ajuste 1: denoise ya aplicado -> trim A/V -> mezcla/ducking -> loudnorm final)
    if has_a:
        a_chain = _audio_filter_for_source("0:a", p4, filters, warnings, denoise_mode=denoise_mode)
        filter_complex.append(f"{a_chain}[abase]")
        audio_current = "[abase]"
    else:
        filter_complex.append("anullsrc=r=48000:cl=stereo[abase]")
        audio_current = "[abase]"

    if music_path and has_a or (music_path and not has_a):
        # mix music
        music_db = max(-40.0, min(0.0, float(p4.get("audio_music_volume_db", -18))))
        music_vol = pow(10.0, music_db / 20.0)
        filter_complex.append(f"[1:a]asetpts=N/SR/TB,aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={music_vol:.6f}[m0]")
        if bool(p4.get("audio_music_ducking", True)) and has_a and filters.get("sidechaincompress"):
            # duck music under voice; keep voice clear
            # [abase] hace falta dos veces (voz del amix + clave del sidechain):
            # asplit lo duplica para que FFmpeg acepte el grafo.
            filter_complex.append("[abase]asplit=2[avoice][akey]")
            filter_complex.append("[m0][akey]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350:makeup=1[mduck]")
            mix_in = "[mduck]"
            audio_current = "[avoice]"
        else:
            if bool(p4.get("audio_music_ducking", True)) and not filters.get("sidechaincompress"):
                warnings.append("Ducking solicitado pero sidechaincompress no está disponible; se mezcló sin ducking.")
            mix_in = "[m0]"
        # duration=first keeps clip length; dropout_transition smooth
        filter_complex.append(f"{audio_current}{mix_in}amix=inputs=2:duration=first:dropout_transition=200:normalize=0[amix]")
        audio_current = "[amix]"
    elif music_path and not has_a:
        pass

    # loudnorm last on final mix
    if p4_enabled and p4.get("audio_loudnorm_enabled") and filters.get("loudnorm"):
        measured = None
        try:
            # measure on processed audio (post denoise+trim+mix) - render temp audio
            tmp_a = workdir / "pre_loudnorm.wav"
            pre_cmd = [config.ffmpeg(), "-y", "-loglevel", "error"]
            pre_cmd += ["-i", str(trimmed_input)]
            if music_path:
                pre_cmd += ["-stream_loop", "-1", "-i", str(music_path)]
            # rebuild audio-only graph
            a_fc = []
            for fc in filter_complex:
                if "[vout]" in fc or fc.startswith("[0:v]") or "overlay=" in fc or "scale=1080:1920" in fc or fc.startswith("[lg]") or fc.startswith(f"[{logo_input_idx}:v]") :
                    continue
                a_fc.append(fc)
            if a_fc:
                pre_cmd += ["-filter_complex", ";".join(a_fc), "-map", audio_current, "-t", f"{duration:.3f}", "-c:a", "pcm_s16le", str(tmp_a)]
                run(pre_cmd, timeout=900, cwd=workdir)
                if tmp_a.exists() and tmp_a.stat().st_size > 1000:
                    measured = audio_fx.measure_loudnorm(tmp_a, i=float(p4.get("audio_loudnorm_i", -14)), tp=float(p4.get("audio_loudnorm_tp", -1.5)), lra=float(p4.get("audio_loudnorm_lra", 11)))
                tmp_a.unlink(missing_ok=True)
        except Exception:
            measured = None
        ln = audio_fx.loudnorm_filter(i=float(p4.get("audio_loudnorm_i", -14)), tp=float(p4.get("audio_loudnorm_tp", -1.5)), lra=float(p4.get("audio_loudnorm_lra", 11)), measured=measured)
        filter_complex.append(f"{audio_current}{ln}[aout]")
        aout = "[aout]"
    else:
        if p4_enabled and p4.get("audio_loudnorm_enabled") and not filters.get("loudnorm"):
            warnings.append("Loudnorm no disponible en FFmpeg; se omitió.")
        filter_complex.append(f"{audio_current}anull[aout]")
        aout = "[aout]"

    # Intro: only in non-preview
    if not preview_mode:
        intro = workdir / "intro.mp4"
        cover_vf = f"scale=1080:1920,setsar=1,fps=30,{cover_sub_filter}"
        # optional logo on intro
        intro_cmd = [config.ffmpeg(), "-y", "-loglevel", "error", "-loop", "1", "-framerate", "30", "-i", str(cover), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        intro_fc = []
        if logo_path:
            intro_cmd += ["-i", str(logo_path)]
            pos = str(p4.get("brand_logo_position", "bottom-right"))
            size_pct = max(4, min(30, int(p4.get("brand_logo_size_pct", 12))))
            opacity = max(0.05, min(1.0, float(p4.get("brand_logo_opacity", 0.85))))
            margin = 36
            # El logo mide un porcentaje del ancho final (1080 px), no del logo.
            ow = f"1080*{size_pct/100:.4f}"
            pos_map = {"top-left": (str(margin), str(margin)), "top-right": (f"W-w-{margin}", str(margin)), "bottom-left": (str(margin), f"H-h-{margin}"), "bottom-right": (f"W-w-{margin}", f"H-h-{margin}")}
            x, y = pos_map.get(pos, pos_map["bottom-right"])
            intro_fc.append(f"[0:v]{cover_vf}[iv0]")
            intro_fc.append(f"[2:v]format=rgba,colorchannelmixer=aa={opacity:.3f},scale={ow}:-1[ilg]")
            intro_fc.append(f"[iv0][ilg]overlay={x}:{y},format=yuv420p[ivout]")
            intro_cmd += ["-filter_complex", ";".join(intro_fc), "-map", "[ivout]", "-map", "1:a:0"]
        else:
            intro_cmd += ["-vf", cover_vf, "-map", "0:v:0", "-map", "1:a:0"]
        intro_cmd += ["-t", f"{intro_sec:.3f}", *config.video_codec_args(), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", str(intro)]
        r_intro = run(intro_cmd, timeout=180, cwd=workdir)
        if not intro.exists():
            raise RuntimeError(f"No se pudo crear portada: {r_intro.stderr[-400:]}")

    # Body render
    body = workdir / ("preview.mp4" if preview_mode else "body.mp4")
    body_cmd = list(cmd)
    body_cmd += ["-filter_complex", ";".join(filter_complex), "-map", v_label, "-map", aout, "-t", f"{duration:.3f}"]
    if preview_mode:
        # fast preview settings, keep style but omit heavy options like music/denoise already avoided
        body_cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(body)]
    else:
        body_cmd += [*config.video_codec_args(), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(body)]
    r_body = run(body_cmd, timeout=1800, cwd=workdir)
    if not body.exists() or body.stat().st_size < 1000:
        raise RuntimeError(f"No se pudo renderizar clip: {r_body.stderr[-500:]}")

    if preview_mode:
        out = body
    else:
        # Concatenate intro/outro if enabled
        outro_path = _brand_asset("outro", brand_outro_enabled, warnings)
        intro_path = _brand_asset("intro", brand_intro_enabled, warnings)
        # brand intro/outro should be before/after main clip; we already have cover intro - treat brand intro as extra before cover? 
        # Spec says intro/outro opcionales; keep cover intro as part of clip identity. Add brand intro before cover and brand outro after body.
        concat_parts = []
        if intro_path:
            concat_parts.append(intro_path)
        concat_parts.append(workdir / "intro.mp4")
        concat_parts.append(body)
        if outro_path:
            concat_parts.append(outro_path)

        # Desfase del SRT final = todo lo antepuesto al cuerpo (portada + intro de marca).
        if intro_path:
            srt_offset = intro_sec + (probe_duration(intro_path) or 0.0)

        concat = workdir / "concat.txt"
        concat.write_text("".join(f"file '{p.as_posix()}'\n" for p in concat_parts), encoding="utf-8")
        final = workdir / "final.mp4"
        r_fin = run([config.ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", "-movflags", "+faststart", str(final)], timeout=600, cwd=workdir)
        if not final.exists():
            # fallback reencode
            inputs_fc = []
            fc_parts = []
            maps = []
            for i, pth in enumerate(concat_parts):
                inputs_fc += ["-i", str(pth)]
                fc_parts.append(f"[{i}:v:0]setsar=1,fps=30[v{i}]")
                fc_parts.append(f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{i}]")
                maps += [f"[v{i}]", f"[a{i}]"]
            fc_parts.append("".join(maps) + f"concat=n={len(concat_parts)}:v=1:a=1[v][a]")
            cmd2 = [config.ffmpeg(), "-y", "-loglevel", "error", *inputs_fc, "-filter_complex", ";".join(fc_parts), "-map", "[v]", "-map", "[a]", *config.video_codec_args(), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final)]
            r_fin = run(cmd2, timeout=1200, cwd=workdir)
        if not final.exists():
            raise RuntimeError(f"No se pudo unir intro/clip/outro: {r_fin.stderr[-400:]}")
        out = final

    out.replace(out_path)
    cap_mod.write_srt(words_in, str(srt_final), offset=srt_offset)

    # final duration and remap table
    final_dur = probe_duration(out_path) or (duration + intro_sec)
    thumb = out_path.with_suffix(".jpg")
    run([config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(out_path), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "3", str(thumb)], timeout=120)

    return {
        "path": out_path,
        "reframe_mode": reframe_info.get("mode_used", mode),
        "detector_used": reframe_info.get("detector_used", "none"),
        "reframe_fallback": bool(reframe_info.get("fallback", False)),
        "reframe_reason": reframe_info.get("reason", ""),
        "trim_plan": trim_plan,
        "silence_removed_seconds": float((trim_plan or {}).get("removed_seconds", 0.0) or 0.0),
        "final_duration": float(final_dur),
        "warnings": warnings,
        "phase4": {
            "subtitle_template": tpl.get("id"),
            "subtitle_keywords": bool(p4.get("subtitle_keywords")),
            "subtitle_emojis": bool(p4.get("subtitle_emojis")),
            "brand_logo": bool(logo_path),
            "intro": bool(brand_intro_enabled and _brand_asset("intro", True, [])),
            "outro": bool(brand_outro_enabled and _brand_asset("outro", True, [])),
            "zoom": bool(zoom_windows),
            "progress_bar": bool(progress_filter),
            "loudnorm": bool(p4.get("audio_loudnorm_enabled")),
            "denoise": bool(p4.get("audio_denoise_enabled")),
            "silence_trim": bool(trim_plan and float(trim_plan.get("removed_seconds", 0.0)) > 0.05),
            "music": bool(music_path),
            "music_track": music_path.name if music_path else "",
        },
    }
