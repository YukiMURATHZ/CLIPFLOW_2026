"""Edición de clips Fase 3: timeline, subtítulos, preview, re-render no destructivo."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import captions, config, jobs, media, settings

_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}
_PROCS: dict[str, subprocess.Popen] = {}
_INTRO = 2.0


def _job_path(job_id: str) -> Path:
    return config.EDITOR / f"{job_id}.json"


def _read(path: Path, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _source_ref(meta: dict[str, Any]) -> str:
    return str(meta.get("source_url") or meta.get("source") or meta.get("url") or "")


def source_window_path(clip_id: str) -> Path:
    return config.SOURCES / clip_id / "source_window.mp4"


def source_window_meta_path(clip_id: str) -> Path:
    return config.SOURCES / clip_id / "meta.json"


def ensure_source_window(meta: dict[str, Any], *, progress: Any = None) -> dict[str, Any] | None:
    """Crea/asegura ventana fuente ±30s al crear clip. Obligatorio en En vivo."""
    p3 = settings.phase3()
    margin = max(5, int(p3.get("max_expand_seconds", 30)))
    days = max(1, int(p3.get("source_window_days", 7)))
    clip_id = str(meta["id"])
    src = _source_ref(meta)
    if not src:
        return None
    # original clip times in source coordinates
    start = float(meta.get("source_start", meta.get("start", 0.0) or 0.0))
    end = float(meta.get("source_end", meta.get("end", start + 60.0) or (start + 60.0)))
    if end <= start:
        end = start + 60.0
    win_start = max(0.0, start - margin)
    win_end = end + margin
    sw_path = source_window_path(clip_id)
    sw_meta = source_window_meta_path(clip_id)
    if sw_path.exists():
        m = _read(sw_meta, {})
        if m:
            m.setdefault("path", str(sw_path))
            m.setdefault("expires_at", time.time() + days * 86400)
            return m

    work = config.TMP / f"srcwin-{clip_id}-{uuid.uuid4().hex[:6]}"
    try:
        if progress:
            progress("Guardando ventana fuente para edición (±30 s)")
        local = Path(src)
        if local.is_file():
            seg = media.prepare_local_section(local, win_start, win_end, work)
        else:
            seg = media.download_section(src, win_start, win_end, work)
        sw_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(seg, sw_path)
        m = {
            "clip_id": clip_id,
            "source": src,
            "path": str(sw_path),
            "window_start": round(win_start, 3),
            "window_end": round(win_end, 3),
            "clip_start": round(start, 3),
            "clip_end": round(end, 3),
            "created_at": time.time(),
            "expires_at": time.time() + days * 86400,
        }
        _write(sw_meta, m)
        return m
    except Exception as exc:
        if progress:
            progress(f"Aviso: no se pudo guardar ventana fuente: {str(exc)[:160]}")
        if bool(meta.get("live")):
            # obligatorio en vivo: intentar copiar desde clip final si existe, al menos rango actual
            try:
                clip_file = config.ROOT / str(meta.get("file", ""))
                if clip_file.exists():
                    sw_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(clip_file, sw_path)
                    m = {
                        "clip_id": clip_id,
                        "source": src,
                        "path": str(sw_path),
                        "window_start": round(start, 3),
                        "window_end": round(end, 3),
                        "clip_start": round(start, 3),
                        "clip_end": round(end, 3),
                        "created_at": time.time(),
                        "expires_at": time.time() + days * 86400,
                        "limited": True,
                    }
                    _write(sw_meta, m)
                    return m
            except Exception:
                pass
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def ensure_source_window_from_buffer(
    meta: dict[str, Any],
    buffer_file: Path | str,
    *,
    buffer_duration: float | None = None,
    progress: Any = None,
) -> dict[str, Any] | None:
    """Ventana fuente creada desde el buffer grabado (En vivo).

    En vivo no se puede descargar del stream: yt-dlp arrancaría en el segundo 0
    del directo y guardaría contenido que no corresponde a los tiempos del clip.
    Se recorta la ventana directamente del buffer ya unido, con los tiempos del
    clip y margen (Ajustes > Fase 3) hacia los lados donde el buffer tiene ese
    contenido. La ventana se marca `from_buffer` para poder distinguirla de las
    antiguas (malas) al re-renderizar.
    """
    buf = Path(buffer_file) if buffer_file else None
    if not buf or not buf.is_file():
        return None
    p3 = settings.phase3()
    margin = max(5, int(p3.get("max_expand_seconds", 30)))
    days = max(1, int(p3.get("source_window_days", 7)))
    clip_id = str(meta["id"])
    start = float(meta.get("source_start", meta.get("start", 0.0) or 0.0))
    end = float(meta.get("source_end", meta.get("end", start + 60.0) or (start + 60.0)))
    if end <= start:
        end = start + 60.0
    clip_dur = end - start
    total = float(buffer_duration or 0.0) or (media.probe_duration(buf) or 0.0)
    if total <= clip_dur:
        return None
    # El clip ocupa los últimos `clip_dur` segundos del buffer grabado.
    clip_in_buffer = max(0.0, total - clip_dur)
    win_buf_start = max(0.0, clip_in_buffer - margin)
    win_buf_end = min(total, clip_in_buffer + clip_dur + margin)
    if win_buf_end - win_buf_start <= 0:
        return None
    sw_path = source_window_path(clip_id)
    sw_meta = source_window_meta_path(clip_id)
    if sw_path.exists():
        m = _read(sw_meta, {})
        if m:
            m.setdefault("path", str(sw_path))
            m.setdefault("expires_at", time.time() + days * 86400)
            return m
    work = config.TMP / f"srcbuf-{clip_id}-{uuid.uuid4().hex[:6]}"
    try:
        if progress:
            progress("Guardando ventana fuente desde el buffer grabado (±30 s)")
        seg = media.prepare_local_section(str(buf), win_buf_start, win_buf_end, work)
        sw_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(seg, sw_path)
        m = {
            "clip_id": clip_id,
            "source": str(buf),
            "path": str(sw_path),
            # coordenadas del clip (0 = inicio del clip)
            "window_start": round(start + (win_buf_start - clip_in_buffer), 3),
            "window_end": round(start + (win_buf_end - clip_in_buffer), 3),
            "clip_start": round(start, 3),
            "clip_end": round(end, 3),
            "created_at": time.time(),
            "expires_at": time.time() + days * 86400,
            "from_buffer": True,
        }
        _write(sw_meta, m)
        return m
    except Exception as exc:
        if progress:
            progress(f"Aviso: no se pudo guardar ventana fuente desde el buffer: {str(exc)[:160]}")
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cleanup_expired_source_windows() -> int:
    now = time.time()
    removed = 0
    if not config.SOURCES.exists():
        return 0
    for d in config.SOURCES.iterdir():
        if not d.is_dir():
            continue
        m = _read(d / "meta.json", {})
        exp = float(m.get("expires_at", 0) or 0)
        if exp and exp < now:
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed


def _clip_meta(clip_id: str) -> dict[str, Any] | None:
    for it in jobs.library():
        if str(it.get("id")) == str(clip_id):
            return it
    return None


def _window_info(meta: dict[str, Any]) -> dict[str, Any]:
    clip_id = str(meta["id"])
    sw = _read(source_window_meta_path(clip_id), {})
    p = Path(str(sw.get("path", ""))) if sw.get("path") else source_window_path(clip_id)
    exists = p.exists()
    exp = float(sw.get("expires_at", 0) or 0)
    expired = bool(exp and exp < time.time())
    if expired:
        exists = False
    from_buffer = bool(sw.get("from_buffer", False))
    # Ventanas de clips en vivo creadas antes del arreglo se generaban
    # descargando desde el segundo 0 del directo (o copiando el MP4 final):
    # contienen contenido equivocado. La marca `from_buffer` las identifica y
    # `usable` impide re-renderizar con ellas.
    usable = exists and (not bool(meta.get("live")) or from_buffer)
    return {
        "available": exists,
        "usable": usable,
        "from_buffer": from_buffer,
        "path": str(p) if exists else "",
        "expires_at": exp,
        "expired": expired,
        "window_start": float(sw.get("window_start", meta.get("source_start", meta.get("start", 0.0))) or 0.0),
        "window_end": float(sw.get("window_end", meta.get("source_end", meta.get("end", 0.0))) or 0.0),
        "limited": bool(sw.get("limited", False)),
    }


def _editor_dir(clip_id: str) -> Path:
    return config.EDITOR / "clips" / str(clip_id)


def _subtitles_path(clip_id: str) -> Path:
    return _editor_dir(clip_id) / "subtitles.json"


def _phrases_to_source_coords(phrases: list[dict[str, Any]], clip_start: float) -> list[dict[str, Any]]:
    """Convierte tiempos relativos al clip (0..duración) a tiempos de la fuente.

    El SRT y la transcripción del MP4 están en el timeline del clip (la portada
    de 2 s ya se ha restado). El editor, los marcadores y `phrases_to_clip_words`
    trabajan en coordenadas de la fuente, así que hay que sumar `clip_start`.
    """
    offset = max(0.0, float(clip_start or 0.0))
    if offset <= 0 or not phrases:
        return phrases
    out = []
    for ph in phrases or []:
        p = dict(ph)
        try:
            p["start"] = round(float(p.get("start", 0.0)) + offset, 3)
            p["end"] = round(float(p.get("end", 0.0)) + offset, 3)
        except (TypeError, ValueError):
            pass
        words = p.get("words")
        if isinstance(words, list):
            nw = []
            for w in words:
                try:
                    nw.append({**w, "start": round(float(w["start"]) + offset, 3),
                               "end": round(float(w["end"]) + offset, 3)})
                except (TypeError, ValueError, KeyError):
                    nw.append(w)
            p["words"] = nw
        out.append(p)
    return out


def load_subtitles(meta: dict[str, Any]) -> list[dict[str, Any]]:
    clip_id = str(meta["id"])
    p = _subtitles_path(clip_id)
    data = _read(p, None)
    if isinstance(data, list) and data:
        # Repara guardados antiguos que estaban en tiempo relativo al clip.
        clip_start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
        clip_end = float(meta.get("source_end", meta.get("end", clip_start + 60.0)) or (clip_start + 60.0))
        try:
            first = float(data[0].get("start", 0.0))
            last_end = max(float(ph.get("end", 0.0)) for ph in data)
            if clip_start > 0.5 and first < clip_start - 0.5 and last_end <= (clip_end - clip_start) + 5.0:
                data = _phrases_to_source_coords(data, clip_start)
                save_subtitles(clip_id, data)
        except Exception:
            pass
        return data
    # build from SRT if exists, else from clip words by transcribing? prefer SRT; fallback empty
    srt = config.ROOT / str(meta.get("srt", ""))
    phrases = []
    if srt.exists():
        phrases = phrases_from_srt(srt)
    else:
        # try transcribe clip file
        clip_file = config.ROOT / str(meta.get("file", ""))
        if clip_file.exists():
            try:
                words, _ = captions.transcribe(str(clip_file))
                # words include intro offset? transcribe on final clip gives times in clip timeline
                phrases = captions.words_to_phrases([{"text": w["text"], "start": max(0.0, float(w["start"]) - _INTRO), "end": max(0.0, float(w["end"]) - _INTRO)} for w in words])
            except Exception:
                phrases = []
    clip_start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
    phrases = _phrases_to_source_coords(phrases, clip_start)
    save_subtitles(clip_id, phrases)
    return phrases


def save_subtitles(clip_id: str, phrases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    norm = normalize_phrases(phrases)
    _write(_subtitles_path(clip_id), norm)
    return norm


def normalize_phrases(phrases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for ph in phrases or []:
        start = float(ph.get("start", 0.0) or 0.0)
        end = float(ph.get("end", start + 0.5) or (start + 0.5))
        if end <= start:
            end = start + 0.2
        text = str(ph.get("text", "")).strip()
        words = ph.get("words") if isinstance(ph.get("words"), list) else []
        norm_words = []
        for w in words:
            try:
                norm_words.append({"text": str(w.get("text", "")).strip(), "start": float(w.get("start")), "end": float(w.get("end"))})
            except Exception:
                pass
        norm_words = [w for w in norm_words if w["text"]]
        if not norm_words and text:
            norm_words = captions.retime_phrase_words(text, [], start, end)
        if not text and norm_words:
            text = " ".join(w["text"] for w in norm_words).strip()
        out.append({"start": round(start, 3), "end": round(end, 3), "text": text, "words": norm_words})
    out.sort(key=lambda x: x["start"])
    return out


def phrases_from_srt(path: Path) -> list[dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []
    blocks = [b.strip() for b in raw.replace("\r\n", "\n").split("\n\n") if b.strip()]
    phrases = []
    for b in blocks:
        lines = [l.strip() for l in b.splitlines() if l.strip()]
        if len(lines) < 2:
            continue
        # find timing line
        timing = next((l for l in lines if "-->" in l), None)
        if not timing:
            continue
        try:
            a, b2 = [x.strip() for x in timing.split("-->")]
            st = _parse_ts(a) - _INTRO
            en = _parse_ts(b2) - _INTRO
            text_idx = lines.index(timing) + 1
            text = " ".join(lines[text_idx:]).strip()
            if en <= st:
                en = st + 0.2
            st = max(0.0, st); en = max(st + 0.1, en)
            phrases.append({"start": round(st,3), "end": round(en,3), "text": text, "words": captions.retime_phrase_words(text, [], st, en)})
        except Exception:
            continue
    return phrases


def _parse_ts(ts: str) -> float:
    h, m, rest = ts.split(":")
    s, ms = rest.replace(",", ".").split(".")
    return int(h)*3600 + int(m)*60 + int(s) + int(ms[:3].ljust(3, "0"))/1000


def get_editor_state(clip_id: str) -> dict[str, Any]:
    meta = _clip_meta(clip_id)
    if not meta:
        raise FileNotFoundError("Clip no encontrado")
    cleanup_expired_source_windows()
    p3 = settings.phase3()
    win = _window_info(meta)
    clip_start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
    clip_end = float(meta.get("source_end", meta.get("end", clip_start + 60.0)) or (clip_start + 60.0))
    orig_start = float(meta.get("original_source_start", clip_start))
    orig_end = float(meta.get("original_source_end", clip_end))
    margin = max(5, int(p3.get("max_expand_seconds", 30)))
    # Límite de amplitud respecto del rango original. Puede ser negativo: en un
    # clip en vivo con `source_start=0` la ventana creada desde el buffer sí
    # tiene contenido anterior (window_start < 0) y ahí se puede ampliar.
    max_start = orig_start - margin
    max_end = orig_end + margin
    usable = bool(win.get("usable", win.get("available", False)))
    if usable:
        max_start = max(max_start, win["window_start"])
        max_end = min(max_end, win["window_end"])
    else:
        # Sin ventana fuente disponible, solo se puede recortar dentro del clip actual.
        max_start = clip_start
        max_end = clip_end
    phrases = load_subtitles(meta) if p3.get("enabled", True) else []
    wave = []
    try:
        clip_file = config.ROOT / str(meta.get("file", ""))
        if clip_file.exists():
            wave = media.waveform_peaks(clip_file, width=900)
    except Exception:
        wave = []
    versions = meta.get("versions") or []
    return {
        "ok": True,
        "clip": meta,
        "editor_enabled": bool(p3.get("enabled", True)),
        "intro_offset": _INTRO,
        "source_available": usable,
        "source_expired": bool(win["expired"]),
        "source_expires_at": win["expires_at"],
        "source_limited_reason": "" if usable else (
            "La ventana fuente de este clip en vivo se guardó con contenido equivocado y no se puede usar para re-renderizar; solo puedes editar dentro del rango actual del clip."
            if win["available"] and not usable else
            "La ventana fuente expiró o no está disponible. Solo puedes recortar dentro del rango actual del clip."
        ),
        "max_expand_seconds": margin,
        "clip_start": clip_start,
        "clip_end": clip_end,
        "original_start": orig_start,
        "original_end": orig_end,
        "min_start": max_start,
        "max_end": max_end,
        "phrases": phrases,
        "waveform": wave,
        "versions": versions,
        "can_restore": len(versions) > 0,
    }


def update_subtitles(clip_id: str, phrases: list[dict[str, Any]]) -> dict[str, Any]:
    meta = _clip_meta(clip_id)
    if not meta:
        raise FileNotFoundError("Clip no encontrado")
    norm = save_subtitles(clip_id, phrases)
    # regenerate SRT for current clip range using current source_start
    start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
    end = float(meta.get("source_end", meta.get("end", start + 60.0)) or (start + 60.0))
    words = phrases_to_clip_words(norm, start, end)
    srt_path = config.ROOT / str(meta.get("srt", f"data/clips/{meta.get('job','')}/{clip_id}.srt"))
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    captions.write_srt(words, str(srt_path), offset=_INTRO)
    jobs.update_library_item(clip_id, {"srt": str(srt_path.relative_to(config.ROOT)).replace('\\','/')})
    return {"ok": True, "phrases": norm}


def phrases_to_clip_words(phrases: list[dict[str, Any]], clip_start: float, clip_end: float) -> list[dict[str, Any]]:
    # phrases times are in source coordinates
    words = []
    for ph in normalize_phrases(phrases):
        for w in ph.get("words") or []:
            ws = float(w["start"]); we = float(w["end"])
            if we <= clip_start or ws >= clip_end:
                continue
            ws = max(ws, clip_start) - clip_start
            we = min(we, clip_end) - clip_start
            if we > ws:
                words.append({"text": str(w["text"]), "start": ws, "end": we})
    words.sort(key=lambda x: x["start"])
    return words


def _editor_job_new(clip_id: str, kind: str) -> dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "clip_id": clip_id, "kind": kind, "status": "en_cola", "progress": 0, "log": [], "message": "En cola", "created": time.time(), "result": None}
    with _LOCK:
        _JOBS[job_id] = job
        _write(_job_path(job_id), job)
    return job


def get_job(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        if job_id in _JOBS:
            return _JOBS[job_id]
    return _read(_job_path(job_id), None)


def _update_job(job: dict[str, Any], **kw: Any) -> None:
    with _LOCK:
        job.update(kw)
        if "log_msg" in kw:
            job.setdefault("log", []).append({"t": time.time(), "m": kw.pop("log_msg")})
        if "log_msg" in job:
            job.pop("log_msg", None)
        job["updated"] = time.time()
        _write(_job_path(job["id"]), job)


def cancel_job(job_id: str) -> bool:
    job = get_job(job_id)
    if not job:
        return False
    with _LOCK:
        proc = _PROCS.get(job_id)
    if proc and proc.poll() is None:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        except Exception:
            pass
    _update_job(job, status="cancelado", message="Cancelado por el usuario", log_msg="Render cancelado")
    return True


def start_preview(clip_id: str, *, start: float, end: float, phrases: list[dict[str, Any]], title: str, hook: str, phase4: dict[str, Any] | None = None, subtitle_template: str | None = None) -> str:
    p3 = settings.phase3()
    if not p3.get("enabled", True):
        raise RuntimeError("El editor está desactivado en Ajustes")
    if not p3.get("preview_enabled", True):
        raise RuntimeError("La vista previa está desactivada en Ajustes")
    job = _editor_job_new(clip_id, "preview")
    t = threading.Thread(target=_run_preview, args=(job, clip_id, float(start), float(end), phrases, title, hook, phase4, subtitle_template), daemon=True)
    t.start()
    return job["id"]


def start_render(clip_id: str, *, start: float, end: float, phrases: list[dict[str, Any]], title: str, hook: str, phase4: dict[str, Any] | None = None, subtitle_template: str | None = None) -> str:
    p3 = settings.phase3()
    if not p3.get("enabled", True):
        raise RuntimeError("El editor está desactivado en Ajustes")
    job = _editor_job_new(clip_id, "render")
    t = threading.Thread(target=_run_render, args=(job, clip_id, float(start), float(end), phrases, title, hook, phase4, subtitle_template), daemon=True)
    t.start()
    return job["id"]


def _resolve_source_for_range(meta: dict[str, Any], start: float, end: float) -> tuple[Path | None, str | None]:
    """Elige la fuente del re-render: vídeo original > ventana fuente > MP4 terminado.

    El MP4 terminado tiene portada, subtítulos quemados y silencios recortados,
    así que solo se devuelve como último recurso y `_extract_range` lo rechaza
    con un error claro en lugar de renderizar encima.
    """
    win = _window_info(meta)
    clip_file = config.ROOT / str(meta.get("file", ""))
    clip_start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
    clip_end = float(meta.get("source_end", meta.get("end", clip_start + 60.0)) or (clip_start + 60.0))
    margin = 0.05
    # 1) Vídeo original local: sin portada, sin subtítulos quemados, sin re-encode previo.
    src = _source_ref(meta)
    if src:
        local = Path(src)
        if local.is_file() and local != clip_file:
            return local, "original"
    # 2) Ventana fuente ±30 s guardada al crear el clip (solo si es utilizable).
    if win.get("usable", win.get("available", False)):
        p = Path(win["path"])
        if p.exists() and start >= win["window_start"] - margin and end <= win["window_end"] + margin:
            return p, "window"
    # 3) Último recurso: el MP4 ya renderizado dentro de su rango original.
    if clip_file.exists() and start >= clip_start - margin and end <= clip_end + margin:
        return clip_file, "clip"
    return None, None


def _extract_range(job: dict[str, Any], meta: dict[str, Any], start: float, end: float, work: Path) -> Path:
    src, kind = _resolve_source_for_range(meta, start, end)
    if not src or not kind:
        raise RuntimeError("La fuente no está disponible para ampliar el clip. Solo puedes recortar dentro del rango actual.")
    clip_start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
    win = _window_info(meta)
    if win.get("available") and not win.get("usable", win.get("available", False)):
        # Ventana de un clip en vivo creada con contenido equivocado (descarga
        # desde el segundo 0 del directo): no se re-renderiza con ella.
        raise RuntimeError(
            "La ventana fuente de este clip en vivo se guardó con contenido equivocado "
            "y no se puede usar para re-renderizar. El clip no se ha modificado; "
            "solo puedes editar dentro del rango actual del clip."
        )
    if kind == "clip" or (kind == "window" and win.get("limited")):
        # El MP4 final (o una ventana "limited", que es copia del clip) ya lleva
        # portada, subtítulos quemados y silencios recortados: re-renderizar encima
        # duplicaría los subtítulos y desplazaría los tiempos. Se rechaza sin tocar
        # el clip; el aviso llega al usuario como error del trabajo.
        raise RuntimeError(
            "No hay una fuente limpia para re-renderizar: solo está el MP4 final, "
            "que ya lleva portada y subtítulos quemados; re-renderizar encima "
            "duplicaría los subtítulos. El clip no se ha modificado. Vuelve a "
            "importar el vídeo original o amplía la ventana fuente para editarlo."
        )
    if kind == "clip":
        # clip file contains clip_start..clip_end in source coords, but clip timeline starts at 0 plus intro in video; easier use source window/original; fallback extract by clip-relative
        ss = max(0.0, start - clip_start)
        ee = max(ss + 0.2, end - clip_start)
        return media.prepare_local_section(src, ss, ee, work)
    if kind == "window":
        ss = max(0.0, start - float(win["window_start"]))
        ee = max(ss + 0.2, end - float(win["window_start"]))
        return media.prepare_local_section(src, ss, ee, work)
    # original
    local = Path(_source_ref(meta))
    if local.is_file():
        return media.prepare_local_section(local, start, end, work)
    return media.download_section(_source_ref(meta), start, end, work)


def _render_with_ffmpeg(job: dict[str, Any], raw: Path, words: list[dict[str, Any]], title: str, hook: str, out_path: Path, workdir: Path, *, preview: bool, reframe_mode: str, source: str, phase4: dict[str, Any] | None = None, subtitle_template: dict[str, Any] | str | None = None) -> dict[str, Any]:
    """Render via media.render_clip pipeline for Phase 4 parity; preview omite pesado."""
    p4 = dict(phase4 or {})
    if preview:
        # preview rápido: mantiene estilo de subtítulos/plantilla, omite música, denoise e intro/outro
        p4["audio_music_enabled"] = False
        p4["audio_denoise_enabled"] = False
        p4["brand_intro_enabled"] = False
        p4["brand_outro_enabled"] = False
        p4["audio_silence_trim_enabled"] = bool(p4.get("audio_silence_trim_enabled", False))  # keep if user wants; cheap enough? safer keep off? plan said omit heavy; keep off
        p4["audio_silence_trim_enabled"] = False
    workdir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = workdir / ("preview_out.mp4" if preview else "render_out.mp4")
    # Use media.render_clip for consistency
    info = media.render_clip(raw, title, hook, tmp_out, workdir / "render_core", layout=reframe_mode, words=words, source=source, reframe_mode=reframe_mode, phase4=p4, subtitle_template=subtitle_template, preview_mode=preview)
    if get_job(job["id"]).get("status") == "cancelado":
        tmp_out.unlink(missing_ok=True)
        raise RuntimeError("Cancelado")
    if not tmp_out.exists():
        raise RuntimeError("No se pudo generar salida de render.")
    # for preview, media.render_clip already produced fast mp4 when preview_mode True? we set preview_mode=preview
    _atomic_replace(tmp_out, out_path)
    return info if isinstance(info, dict) else {"mode_used": reframe_mode}


def _atomic_replace(src: Path, dst: Path, retries: int = 8, delay: float = 0.4) -> None:
    """Reemplazo atómico con reintentos por archivo en uso en Windows."""
    last = None
    for i in range(retries):
        try:
            os.replace(str(src), str(dst))
            return
        except PermissionError as exc:
            last = exc
            time.sleep(delay * (i + 1))
    raise PermissionError(f"El archivo está en uso y no se pudo reemplazar: {dst}. Cierra el reproductor/visor e inténtalo de nuevo.") from last


def _backup_versions(meta: dict[str, Any], clip_file: Path, srt_file: Path) -> dict[str, Any]:
    clip_id = str(meta["id"])
    vdir = _editor_dir(clip_id) / "versions"
    vdir.mkdir(parents=True, exist_ok=True)
    ts = int(time.time())
    uniq = f"{ts}_{uuid.uuid4().hex[:6]}"
    v = {"ts": ts, "file": None, "srt": None}
    if clip_file.exists():
        vf = vdir / f"clip_{uniq}.mp4"
        shutil.copy2(clip_file, vf)
        v["file"] = str(vf.relative_to(config.ROOT)).replace("\\", "/")
    if srt_file.exists():
        vs = vdir / f"clip_{uniq}.srt"
        shutil.copy2(srt_file, vs)
        v["srt"] = str(vs.relative_to(config.ROOT)).replace("\\", "/")
    versions = list(meta.get("versions") or [])
    versions.insert(0, v)
    keep = max(1, int(settings.phase3().get("keep_versions", 2)) - 1)
    old = versions[keep:]
    versions = versions[:keep]
    for ov in old:
        for k in ("file", "srt"):
            pp = ov.get(k)
            if pp:
                try: (config.ROOT / pp).unlink(missing_ok=True)
                except Exception: pass
    return {"versions": versions}


def restore_previous_version(clip_id: str) -> dict[str, Any]:
    meta = _clip_meta(clip_id)
    if not meta:
        raise FileNotFoundError("Clip no encontrado")
    versions = list(meta.get("versions") or [])
    if not versions:
        raise RuntimeError("No hay versión anterior para restaurar")
    prev = versions.pop(0)
    clip_file = config.ROOT / str(meta.get("file", ""))
    srt_file = config.ROOT / str(meta.get("srt", ""))
    cur_backup = _backup_versions({**meta, "versions": versions}, clip_file, srt_file)
    prev_file = config.ROOT / str(prev.get("file", "")) if prev.get("file") else None
    prev_srt = config.ROOT / str(prev.get("srt", "")) if prev.get("srt") else None
    if not prev_file or not prev_file.exists():
        raise RuntimeError("El archivo de la versión anterior no existe")
    tmp = clip_file.with_suffix(".restore.tmp.mp4")
    shutil.copy2(prev_file, tmp)
    _atomic_replace(tmp, clip_file)
    if prev_srt and prev_srt.exists():
        srt_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_s = srt_file.with_suffix(".restore.tmp.srt")
        shutil.copy2(prev_srt, tmp_s)
        _atomic_replace(tmp_s, srt_file)
    thumb = clip_file.with_suffix(".jpg")
    media.run([config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(clip_file), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "3", str(thumb)], timeout=120)
    jobs.update_library_item(clip_id, {"versions": cur_backup["versions"], "updated_at": time.time()})
    return {"ok": True}


def _merge_transcribed_words(existing: list[dict[str, Any]], new_words: list[dict[str, Any]], *, range_start: float, range_end: float, overlap: float = 1.0) -> list[dict[str, Any]]:
    """Conserva TODAS las palabras existentes (frases del usuario o editadas nunca se borran)
    y mezcla el tramo nuevo solo en los huecos sin frases. Si la transcripción
    sale vacía o falla, no cambia nada de lo existente."""
    kept = list(existing)
    overlap_start = range_start - overlap
    overlap_end = range_end + overlap
    new_clean = []
    for w in new_words:
        ws = float(w["start"]); we = float(w["end"])
        txt = str(w.get("text", "")).strip().lower()
        if not txt:
            continue
        if we < range_start - 0.2 or ws > range_end + 0.2:
            continue
        # Si hay una frase existente en este tramo, no añadir palabras nuevas
        # que la solapen: el usuario ya tiene texto ahí.
        solapa_existente = any(
            float(e.get("start", 0)) < we and float(e.get("end", 0)) > ws
            for e in kept
        )
        if solapa_existente:
            continue
        dup = False
        for e in kept:
            es = float(e.get("start", 0))
            et = str(e.get("text", "")).strip().lower()
            if et == txt and abs(es - ws) < 0.8 and not (we < overlap_start or ws > overlap_end):
                dup = True
                break
        if not dup:
            new_clean.append({"text": str(w["text"]).strip(), "start": ws, "end": we})
    merged = kept + new_clean
    merged.sort(key=lambda x: (float(x["start"]), float(x["end"])))
    dedup = []
    for w in merged:
        if dedup:
            p2 = dedup[-1]
            if str(p2["text"]).strip().lower() == str(w["text"]).strip().lower() and abs(float(p2["start"]) - float(w["start"])) < 0.5:
                continue
        dedup.append(w)
    return dedup


def _retranscribe_new_segments(job: dict[str, Any], meta: dict[str, Any], old_start: float, old_end: float, new_start: float, new_end: float, phrases: list[dict[str, Any]], work: Path) -> list[dict[str, Any]]:
    p3 = settings.phase3()
    if not p3.get("auto_retranscribe_new_segments", True):
        return phrases
    ranges = []
    if new_start < old_start - 0.2:
        ranges.append((new_start, min(old_start + 1.0, new_end)))
    if new_end > old_end + 0.2:
        ranges.append((max(new_start, old_end - 1.0), new_end))
    if not ranges:
        return phrases
    src, kind = _resolve_source_for_range(meta, min(r[0] for r in ranges), max(r[1] for r in ranges))
    if not src:
        _update_job(job, log_msg="No se pudo re-transcribir tramo nuevo: fuente no disponible")
        return phrases
    win = _window_info(meta)
    existing_words = []
    for ph in phrases:
        for w in ph.get("words") or []:
            existing_words.append({"text": w["text"], "start": float(w["start"]), "end": float(w["end"])})
    for rs, re in ranges:
        try:
            _update_job(job, message=f"Re-transcribiendo tramo nuevo {rs:.1f}s-{re:.1f}s...")
            seg_dir = work / f"retrans-{int(rs*10)}-{int(re*10)}"
            if kind == "clip":
                clip_start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
                seg = media.prepare_local_section(src, max(0, rs - clip_start), max(0.2, re - clip_start), seg_dir)
                # El MP4 del clip empieza en clip_start (coordenadas de fuente).
                seg_offset = max(clip_start, rs)
            elif kind == "window":
                ws = float(win["window_start"])
                seg = media.prepare_local_section(src, max(0, rs - ws), max(0.2, re - ws), seg_dir)
                # Si el tramo nuevo empieza antes de la ventana, el segmento arranca en window_start.
                seg_offset = max(ws, rs)
            else:
                local = Path(_source_ref(meta))
                if local.is_file():
                    seg = media.prepare_local_section(local, rs, re, seg_dir)
                else:
                    seg = media.download_section(_source_ref(meta), rs, re, seg_dir)
                seg_offset = rs
            words, _ = captions.transcribe(str(seg))
            abs_words = [{"text": w["text"], "start": float(w["start"]) + seg_offset, "end": float(w["end"]) + seg_offset} for w in words]
            existing_words = _merge_transcribed_words(existing_words, abs_words, range_start=rs, range_end=re, overlap=1.0)
        except Exception as exc:
            _update_job(job, log_msg=f"Aviso: no se pudo re-transcribir tramo {rs:.1f}-{re:.1f}s: {str(exc)[:120]}")
    merged = captions.words_to_phrases(existing_words)
    return normalize_phrases(merged)


def _run_preview(job: dict[str, Any], clip_id: str, start: float, end: float, phrases: list[dict[str, Any]], title: str, hook: str, phase4: dict[str, Any] | None = None, subtitle_template: str | None = None) -> None:
    work = config.TMP / f"editor-preview-{job['id']}"
    try:
        meta = _clip_meta(clip_id)
        if not meta: raise RuntimeError("Clip no encontrado")
        _update_job(job, status="procesando", progress=10, message="Preparando vista previa...")
        cleanup_expired_source_windows()
        state = get_editor_state(clip_id)
        if start < state["min_start"] - 0.1 or end > state["max_end"] + 0.1:
            raise RuntimeError("El rango seleccionado está fuera del límite permitido. Si la fuente expiró, solo puedes recortar dentro del clip.")
        if end - start < 1.0:
            raise RuntimeError("El rango es demasiado corto")
        raw = _extract_range(job, meta, start, end, work / "src")
        _update_job(job, progress=35, message="Generando vista previa 540x960...")
        norm = normalize_phrases(phrases)
        save_subtitles(clip_id, norm)
        words = phrases_to_clip_words(norm, start, end)
        out = _editor_dir(clip_id) / "preview.mp4"
        tmp_out = out.with_suffix(".tmp.mp4")
        p4 = dict(settings.phase4() if hasattr(settings, "phase4") else {})
        if isinstance(phase4, dict):
            p4.update(phase4)
        rinfo = _render_with_ffmpeg(job, raw, words, title or meta.get("title",""), hook or meta.get("hook",""), tmp_out, work / "render", preview=True, reframe_mode=str(meta.get("reframe_mode","auto")), source=_source_ref(meta), phase4=p4, subtitle_template=subtitle_template)
        if get_job(job["id"]).get("status") == "cancelado":
            return
        _atomic_replace(tmp_out, out)
        _update_job(job, status="completado", progress=100, message="Vista previa lista", result={"preview_url": f"/data/editor/clips/{clip_id}/preview.mp4?v={int(time.time())}", "reframe": rinfo, "warnings": (rinfo.get("warnings", []) if isinstance(rinfo, dict) else [])})
    except Exception as exc:
        if get_job(job["id"]).get("status") != "cancelado":
            _update_job(job, status="error", message=str(exc)[:300], log_msg=f"Error preview: {exc}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _run_render(job: dict[str, Any], clip_id: str, start: float, end: float, phrases: list[dict[str, Any]], title: str, hook: str, phase4: dict[str, Any] | None = None, subtitle_template: str | None = None) -> None:
    work = config.TMP / f"editor-render-{job['id']}"
    try:
        meta = _clip_meta(clip_id)
        if not meta: raise RuntimeError("Clip no encontrado")
        _update_job(job, status="procesando", progress=5, message="Preparando re-render...")
        cleanup_expired_source_windows()
        state = get_editor_state(clip_id)
        if start < state["min_start"] - 0.1 or end > state["max_end"] + 0.1:
            raise RuntimeError("El rango seleccionado está fuera del límite permitido. Si la fuente expiró, solo puedes recortar dentro del clip.")
        old_start = float(meta.get("source_start", meta.get("start", 0.0)) or 0.0)
        old_end = float(meta.get("source_end", meta.get("end", old_start + 60.0)) or (old_start + 60.0))
        norm = normalize_phrases(phrases)
        norm = _retranscribe_new_segments(job, meta, old_start, old_end, start, end, norm, work)
        save_subtitles(clip_id, norm)
        _update_job(job, progress=25, message="Extrayendo rango de video...")
        raw = _extract_range(job, meta, start, end, work / "src")
        words = phrases_to_clip_words(norm, start, end)
        clip_file = config.ROOT / str(meta.get("file", ""))
        srt_file = config.ROOT / str(meta.get("srt", clip_file.with_suffix('.srt').relative_to(config.ROOT)))
        backup = _backup_versions(meta, clip_file, srt_file)
        tmp_out = clip_file.with_suffix(".render.tmp.mp4")
        _update_job(job, progress=45, message="Renderizando clip final...")
        p4 = dict(settings.phase4() if hasattr(settings, "phase4") else {})
        if isinstance(phase4, dict):
            p4.update(phase4)
        rinfo = _render_with_ffmpeg(job, raw, words, title or meta.get("title",""), hook or meta.get("hook",""), tmp_out, work / "render", preview=False, reframe_mode=str(meta.get("reframe_mode","auto")), source=_source_ref(meta), phase4=p4, subtitle_template=subtitle_template)
        if get_job(job["id"]).get("status") == "cancelado":
            tmp_out.unlink(missing_ok=True)
            return
        tmp_srt = srt_file.with_suffix(".render.tmp.srt")
        captions.write_srt(words, str(tmp_srt), offset=_INTRO)
        _atomic_replace(tmp_out, clip_file)
        _atomic_replace(tmp_srt, srt_file)
        thumb = clip_file.with_suffix(".jpg")
        media.run([config.ffmpeg(), "-y", "-loglevel", "error", "-i", str(clip_file), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "3", str(thumb)], timeout=120)
        jobs.update_library_item(clip_id, {
            "title": title or meta.get("title",""),
            "hook": hook or meta.get("hook",""),
            "source_start": round(start,3),
            "source_end": round(end,3),
            "start": round(start,3),
            "end": round(end,3),
            "duration": round(end-start+_INTRO, 2),
            "versions": backup["versions"],
            "updated_at": time.time(),
            "reframe_mode": rinfo.get("reframe_mode", rinfo.get("mode_used", meta.get("reframe_mode", "auto"))),
            "detector_used": rinfo.get("detector_used", meta.get("detector_used", "none")),
            "reframe_fallback": bool(rinfo.get("reframe_fallback", rinfo.get("fallback", meta.get("reframe_fallback", False)))),
            "reframe_reason": rinfo.get("reframe_reason", rinfo.get("reason", meta.get("reframe_reason", ""))),
            "phase4": rinfo.get("phase4", meta.get("phase4", {})),
            "phase4_warnings": rinfo.get("warnings", []),
            "silence_trim": {"removed_seconds": rinfo.get("silence_removed_seconds", 0.0), "plan": rinfo.get("trim_plan")} if rinfo.get("trim_plan") else meta.get("silence_trim", {}),
        })
        _update_job(job, status="completado", progress=100, message="Clip re-renderizado", result={"ok": True, "clip_id": clip_id, "version": int(time.time())})
    except Exception as exc:
        if get_job(job["id"]).get("status") != "cancelado":
            _update_job(job, status="error", message=str(exc)[:300], log_msg=f"Error render: {exc}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
