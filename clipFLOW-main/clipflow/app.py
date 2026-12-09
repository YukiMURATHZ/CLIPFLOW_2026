"""Servidor local ClipFlow (FastAPI). Escucha solo en 127.0.0.1."""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import (ai, audio_fx, brand, config, deps, editor, export, facecam, gpu, jobs, live,
               logging_setup, projects, publish, queue, reframe, render_check, settings, templates,
               translation)
from . import __version__

config.ensure_dirs()

app = FastAPI(title="ClipFlow", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=config.STATIC), name="static")
app.mount("/live", StaticFiles(directory=config.LIVE, check_dir=False), name="live")

# Solo se responde a peticiones dirigidas a esta máquina en local: evita que
# una página web ajena reescriba el Host (DNS rebinding) y llegue hasta la API.
_HOSTS_PERMITIDOS = {"127.0.0.1", "localhost", "::1"}


@app.middleware("http")
async def _validar_host(request, call_next):  # type: ignore[no-untyped-def]
    host = (request.headers.get("host") or "").strip().lower()
    if host.startswith("["):  # IPv6 con puerto: [::1]:8770
        nombre = host[1:].split("]")[0]
    else:
        nombre = host.split(":", 1)[0]
    if nombre not in _HOSTS_PERMITIDOS:
        return JSONResponse({"error": "Host no permitido"}, status_code=400)
    return await call_next(request)


class MakeRequest(BaseModel):
    url: str
    min_len: int = 60
    max_len: int = 120
    count: int = 6
    layout: str = "centro"


class LiveRequest(BaseModel):
    url: str
    auto: bool = True
    length: int = 90


class ClipEditRequest(BaseModel):
    title: str | None = None
    hook: str | None = None


class Phase1WeightsRequest(BaseModel):
    semantic: float | None = None
    volume: float | None = None
    visual: float | None = None


class Phase1SettingsRequest(BaseModel):
    enabled: bool | None = None
    pretranscribe_enabled: bool | None = None
    pretranscribe_model: str | None = None
    semantic_enabled: bool | None = None
    semantic_chunk_seconds: int | None = None
    semantic_overlap_seconds: int | None = None
    semantic_max_retries: int | None = None
    weights: Phase1WeightsRequest | None = None
    phrase_snap_enabled: bool | None = None
    phrase_pause_seconds: float | None = None


class Phase2SettingsRequest(BaseModel):
    enabled: bool | None = None
    mode_default: str | None = None
    sample_fps: int | None = None
    detector: str | None = None
    smoothing: str | None = None
    smoothing_window: int | None = None
    dead_zone_pct: float | None = None
    speaker_priority: bool | None = None
    streamer_split: str | None = None
    facecam_padding_pct: float | None = None


class Phase3SettingsRequest(BaseModel):
    enabled: bool | None = None
    source_window_days: int | None = None
    max_expand_seconds: int | None = None
    keep_versions: int | None = None
    preview_enabled: bool | None = None
    preview_width: int | None = None
    preview_height: int | None = None
    preview_crf: int | None = None
    auto_retranscribe_new_segments: bool | None = None


class Phase4SettingsRequest(BaseModel):
    enabled: bool | None = None
    subtitle_template: str | None = None
    subtitle_keywords: bool | None = None
    subtitle_emojis: bool | None = None
    brand_enabled: bool | None = None
    brand_logo_enabled: bool | None = None
    brand_logo_position: str | None = None
    brand_logo_size_pct: int | None = None
    brand_logo_opacity: float | None = None
    brand_color: str | None = None
    brand_use_color_for_keywords: bool | None = None
    brand_intro_enabled: bool | None = None
    brand_outro_enabled: bool | None = None
    zoom_enabled: bool | None = None
    zoom_amount_pct: int | None = None
    zoom_min_gap_s: float | None = None
    zoom_max_per_clip: int | None = None
    audio_loudnorm_enabled: bool | None = None
    audio_loudnorm_i: float | None = None
    audio_loudnorm_tp: float | None = None
    audio_loudnorm_lra: float | None = None
    audio_denoise_enabled: bool | None = None
    audio_denoise_mode: str | None = None
    audio_silence_trim_enabled: bool | None = None
    audio_silence_min_s: float | None = None
    audio_silence_keep_s: float | None = None
    audio_music_enabled: bool | None = None
    audio_music_track: str | None = None
    audio_music_volume_db: float | None = None
    audio_music_ducking: bool | None = None
    progress_bar_enabled: bool | None = None
    progress_bar_position: str | None = None
    progress_bar_height_px: int | None = None
    progress_bar_color: str | None = None


class Phase5SettingsRequest(BaseModel):
    enabled: bool | None = None
    gpu_enabled: bool | None = None
    encoder: str | None = None
    prefer_gpu_whisper: bool | None = None
    queue_enabled: bool | None = None
    queue_resume_on_start: bool | None = None
    batch_concurrency: int | None = None
    deps_check_on_start: bool | None = None
    log_enabled: bool | None = None
    log_level: str | None = None
    auto_cut_threshold: int | None = None
    auto_cut_relative_hype: int | None = None
    auto_cut_min_interval: int | None = None
    auto_cut_max_per_hour: int | None = None


class Phase6SettingsRequest(BaseModel):
    enabled: bool | None = None
    projects_enabled: bool | None = None
    export_enabled: bool | None = None
    export_square: bool | None = None
    export_wide: bool | None = None
    translate_enabled: bool | None = None
    translate_source_lang: str | None = None
    translate_target_lang: str | None = None


class SettingsPatchRequest(BaseModel):
    phase1: Phase1SettingsRequest | None = None
    phase2: Phase2SettingsRequest | None = None
    phase3: Phase3SettingsRequest | None = None
    phase4: Phase4SettingsRequest | None = None
    phase5: Phase5SettingsRequest | None = None
    phase6: Phase6SettingsRequest | None = None


class FacecamPresetRequest(BaseModel):
    source: str
    rect: dict[str, float]


@app.get("/")
def index() -> FileResponse:
    return FileResponse(config.STATIC / "index.html")


@app.get("/api/status")
def status() -> dict[str, Any]:
    p1 = settings.phase1()
    p2 = settings.phase2()
    p3 = settings.phase3()
    p4 = settings.phase4()
    p5 = settings.phase5()
    p6 = settings.phase6()
    return {
        "version": __version__,
        "ollama": ai.available(),
        "ollama_models": ai.models(),
        "ollama_model": config.OLLAMA_MODEL,
        "whisper_model": config.WHISPER_MODEL,
        "language": config.LANGUAGE,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "nvenc": config.use_nvenc(),
        "root": str(config.ROOT),
        "phase1": p1,
        "phase2": p2,
        "phase3": p3,
        "phase4": p4,
        "phase5": p5,
        "phase6": p6,
        "gpu": gpu.describe(),
        "reframe_deps": reframe.dependency_status(),
        "settings_locked": settings.env_locked(),
        "ffmpeg_filters": audio_fx.detect_ffmpeg_filters(),
        "phase4_templates": templates.list_templates(),
        "phase4_brand": brand.status(),
        "phase5_deps": deps.check(),
        "phase5_queue": queue.stats(),
        "phase5_log": logging_setup.status(),
    }


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    p6 = settings.phase6()
    return {
        "settings": settings.get(),
        "locked": settings.env_locked(),
        "phase4_templates": templates.list_templates(),
        "phase4_brand": brand.status(),
        "ffmpeg_filters": audio_fx.detect_ffmpeg_filters(),
        "phase5_deps": deps.check(),
        "phase5_gpu": gpu.describe(),
        "phase6_projects": projects.list_projects() if p6.get("projects_enabled", True) else [],
    }


@app.put("/api/settings")
def put_settings(req: SettingsPatchRequest) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if req.phase1 is not None:
        patch["phase1"] = {k: v for k, v in req.phase1.model_dump().items() if v is not None}
    if req.phase2 is not None:
        patch["phase2"] = {k: v for k, v in req.phase2.model_dump().items() if v is not None}
    if req.phase3 is not None:
        patch["phase3"] = {k: v for k, v in req.phase3.model_dump().items() if v is not None}
    if req.phase4 is not None:
        patch["phase4"] = {k: v for k, v in req.phase4.model_dump().items() if v is not None}
    if req.phase5 is not None:
        patch["phase5"] = {k: v for k, v in req.phase5.model_dump().items() if v is not None}
    if req.phase6 is not None:
        patch["phase6"] = {k: v for k, v in req.phase6.model_dump().items() if v is not None}
    merged = settings.update(patch)
    return {
        "ok": True,
        "settings": merged,
        "locked": settings.env_locked(),
        "phase4_templates": templates.list_templates(),
        "phase4_brand": brand.status(),
        "ffmpeg_filters": audio_fx.detect_ffmpeg_filters(),
        "phase5_deps": deps.check(),
        "phase5_gpu": gpu.describe(),
        "phase6_projects": projects.list_projects() if settings.phase6().get("projects_enabled", True) else [],
    }


@app.post("/api/make")
def make(req: MakeRequest) -> dict[str, str]:
    source = req.url.strip()
    if not source:
        return JSONResponse({"error": "Falta link o archivo"}, status_code=400)  # type: ignore[return-value]
    lo = max(60, min(300, int(req.min_len)))
    hi = max(lo, min(300, int(req.max_len)))
    count = max(1, min(12, int(req.count)))
    layout = (req.layout or "auto").strip().lower()
    if layout == "centro":
        layout = "center"
    allowed = {"auto", "face", "streamer", "center", "arriba", "abajo"}
    if layout not in allowed:
        layout = "auto"
    job_id = jobs.start(source, lo, hi, count, layout)
    return {"job_id": job_id}


@app.get("/api/frame")
def get_frame(source: str, t: float = 2.0):
    src = (source or "").strip()
    if not src:
        return JSONResponse({"error": "Falta source"}, status_code=400)
    t = max(0.0, min(36000.0, float(t or 0.0)))
    out = config.TMP / "frames"
    out.mkdir(parents=True, exist_ok=True)
    dest = out / (uuid.uuid4().hex[:12] + ".jpg")
    local = Path(src)
    input_path = str(local) if local.is_file() else None
    if input_path is None and not src.startswith(("http://", "https://")):
        return JSONResponse({"error": "Fuente inválida. Usa una URL o un archivo subido."}, status_code=400)
    if input_path is None:
        from . import media

        try:
            sec = config.TMP / "frame-src" / uuid.uuid4().hex[:8]
            frag = media.download_section(src, max(0.0, t - 0.5), t + 1.5, sec)
            input_path = str(frag)
        except Exception as exc:
            return JSONResponse({"error": f"No se pudo obtener frame del link: {str(exc)[:180]}"}, status_code=400)
    from . import media

    r = media.run(
        [
            config.ffmpeg(),
            "-y",
            "-loglevel",
            "error",
            "-ss",
            f"{t:.3f}",
            "-i",
            input_path,
            "-frames:v",
            "1",
            "-vf",
            "scale=960:-2",
            "-q:v",
            "3",
            str(dest),
        ],
        timeout=120,
    )
    if not dest.exists():
        return JSONResponse({"error": f"No se pudo extraer frame: {r.stderr[-200:]}"}, status_code=500)
    return FileResponse(dest, media_type="image/jpeg")


@app.get("/api/facecam/preset")
def get_facecam_preset(source: str) -> dict[str, Any]:
    preset = facecam.get_preset(source)
    return {"preset": preset, "channel": facecam.normalize_source(source)}


@app.put("/api/facecam/preset")
def put_facecam_preset(req: FacecamPresetRequest) -> dict[str, Any]:
    try:
        preset = facecam.save_preset(req.source, req.rect)
        return {"ok": True, "preset": preset}
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]


@app.delete("/api/facecam/preset")
def delete_facecam_preset(source: str) -> dict[str, Any]:
    ok = facecam.delete_preset(source)
    return {"ok": ok}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)) -> dict[str, Any]:
    config.ensure_dirs()
    name = audio_fx.safe_filename(file.filename or "video.mp4", default="video.mp4")
    suffix = Path(name).suffix.lower() or ".mp4"
    if suffix not in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}:
        return JSONResponse(status_code=400, content={"detail": "Formato de video no permitido."})
    dest = config.TMP / f"{uuid.uuid4().hex}{suffix}"
    size = 0
    with open(dest, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > 1024 * 1024 * 1024:
                f.close()
                dest.unlink(missing_ok=True)
                return JSONResponse(status_code=400, content={"detail": "El video supera el máximo de 1 GB."})
            f.write(chunk)
    return {"path": str(dest).replace("\\", "/"), "name": file.filename or dest.name}


@app.get("/api/job/{job_id}")
def job_status(job_id: str) -> dict[str, Any]:
    j = jobs.get(job_id)
    return j or {"error": "Trabajo no encontrado"}


@app.get("/api/jobs")
def job_list() -> list[dict[str, Any]]:
    return jobs.all_jobs()


@app.get("/api/clips")
def clip_list() -> list[dict[str, Any]]:
    return jobs.library()


class SubtitleSaveRequest(BaseModel):
    phrases: list[dict[str, Any]]


class EditorRenderRequest(BaseModel):
    start: float
    end: float
    title: str = ""
    hook: str = ""
    phrases: list[dict[str, Any]] = []
    phase4: dict[str, Any] | None = None
    subtitle_template: str | None = None


@app.get("/api/clips/{clip_id}/editor")
def clip_editor(clip_id: str) -> dict[str, Any]:
    try:
        return editor.get_editor_state(clip_id)
    except FileNotFoundError:
        return JSONResponse({"error": "Clip no encontrado"}, status_code=404)  # type: ignore[return-value]
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]


@app.put("/api/clips/{clip_id}/subtitles")
def clip_save_subtitles(clip_id: str, req: SubtitleSaveRequest) -> dict[str, Any]:
    try:
        return editor.update_subtitles(clip_id, req.phrases)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]


@app.post("/api/clips/{clip_id}/preview")
def clip_preview(clip_id: str, req: EditorRenderRequest) -> dict[str, Any]:
    try:
        job_id = editor.start_preview(
            clip_id,
            start=req.start,
            end=req.end,
            phrases=req.phrases,
            title=req.title,
            hook=req.hook,
            phase4=req.phase4,
            subtitle_template=req.subtitle_template,
        )
        return {"ok": True, "job_id": job_id}
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]


@app.post("/api/clips/{clip_id}/render")
def clip_render(clip_id: str, req: EditorRenderRequest) -> dict[str, Any]:
    try:
        job_id = editor.start_render(
            clip_id,
            start=req.start,
            end=req.end,
            phrases=req.phrases,
            title=req.title,
            hook=req.hook,
            phase4=req.phase4,
            subtitle_template=req.subtitle_template,
        )
        return {"ok": True, "job_id": job_id}
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]


@app.get("/api/editor/jobs/{job_id}")
def editor_job(job_id: str) -> dict[str, Any]:
    j = editor.get_job(job_id)
    if not j:
        return JSONResponse({"error": "Job no encontrado"}, status_code=404)  # type: ignore[return-value]
    return j


@app.post("/api/editor/jobs/{job_id}/cancel")
def editor_job_cancel(job_id: str) -> dict[str, Any]:
    ok = editor.cancel_job(job_id)
    return {"ok": ok}


@app.post("/api/clips/{clip_id}/restore")
def clip_restore(clip_id: str) -> dict[str, Any]:
    try:
        return editor.restore_previous_version(clip_id)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]


@app.post("/api/clips/{clip_id}/publish")
def clip_publish(clip_id: str, platform: str = "youtube") -> dict[str, Any]:
    try:
        meta = jobs.find(clip_id)
        if not meta:
            return JSONResponse({"error": "Clip no encontrado"}, status_code=404)  # type: ignore[return-value]
        return publish.prepare(meta, platform=platform)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]


@app.post("/api/clips/{clip_id}/published")
def clip_published(clip_id: str, platform: str = "youtube", value: bool = True) -> dict[str, bool]:
    return {"ok": jobs.set_published(clip_id, platform, value)}


@app.patch("/api/clips/{clip_id}")
def clip_edit(clip_id: str, req: ClipEditRequest) -> dict[str, Any]:
    meta = jobs.update_clip(clip_id, req.title, req.hook)
    if not meta:
        return JSONResponse({"error": "Clip no encontrado"}, status_code=404)  # type: ignore[return-value]
    return meta


@app.delete("/api/clips/{clip_id}")
def clip_delete(clip_id: str) -> dict[str, bool]:
    ok = jobs.delete_clip(clip_id)
    if not ok:
        return JSONResponse({"error": "Clip no encontrado"}, status_code=404)  # type: ignore[return-value]
    return {"ok": True}


@app.post("/api/open/{file_path:path}")
def open_in_folder(file_path: str) -> dict[str, bool]:
    return {"ok": publish.reveal(file_path)}


@app.get("/api/live/sessions")
def live_sessions() -> list[dict[str, Any]]:
    return live.sessions()


@app.post("/api/live/start")
def live_start(req: LiveRequest) -> dict[str, str]:
    if not req.url.strip():
        return JSONResponse({"error": "Falta URL"}, status_code=400)  # type: ignore[return-value]
    session = live.LiveSession(req.url.strip(), req.auto, req.length)
    try:
        sid = session.start()
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)  # type: ignore[return-value]
    return {"session_id": sid}


@app.post("/api/live/{session_id}/stop")
def live_stop(session_id: str) -> dict[str, bool]:
    s = live.get(session_id)
    if s:
        s.stop()
    return {"ok": True}


@app.post("/api/live/{session_id}/clip")
def live_clip(session_id: str, seconds: int = 90, title: str = "") -> dict[str, Any]:
    s = live.get(session_id)
    if not s:
        return JSONResponse({"error": "Sesión no encontrada"}, status_code=404)  # type: ignore[return-value]
    if s.cutting:
        return {"ok": False, "error": "Ya hay un corte en curso; espera unos segundos"}
    f = s.cut(seconds, title=title)
    if f:
        return {"ok": True, "file": f}
    return {"ok": False, "error": s.error or "No se pudo cortar: revisa los eventos de la sesión"}


@app.get("/api/live/{session_id}")
def live_status(session_id: str) -> dict[str, Any]:
    s = live.get(session_id)
    return s.status() if s else {"error": "Sesión no encontrada"}


# ---------------------- Fase 4 ----------------------


class TemplateSaveRequest(BaseModel):
    template: dict[str, Any]


@app.get("/api/phase4/templates")
def phase4_templates() -> dict[str, Any]:
    return {"templates": templates.list_templates()}


@app.post("/api/phase4/templates")
def phase4_save_template(req: TemplateSaveRequest) -> dict[str, Any]:
    tpl = templates.save_template(req.template or {})
    return {"ok": True, "template": tpl, "templates": templates.list_templates()}


@app.delete("/api/phase4/templates/{template_id}")
def phase4_delete_template(template_id: str) -> dict[str, Any]:
    ok, err = templates.delete_template(template_id)
    if not ok:
        return JSONResponse(status_code=400, content={"detail": err})
    return {"ok": True, "templates": templates.list_templates()}


@app.get("/api/phase4/brand")
def phase4_brand() -> dict[str, Any]:
    return {"ok": True, "brand": brand.status()}


@app.post("/api/phase4/brand/logo")
async def phase4_brand_logo(file: UploadFile = File(...)) -> dict[str, Any]:
    config.ensure_dirs()
    name = audio_fx.safe_filename(file.filename or "logo.png", default="logo.png")
    ext = Path(name).suffix.lower()
    if ext not in {".png"}:
        return JSONResponse(status_code=400, content={"detail": "El logo debe ser PNG."})
    tmp = config.TMP / f"brand-logo-{uuid.uuid4().hex[:8]}.png"
    size = 0
    with open(tmp, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > 5 * 1024 * 1024:
                f.close()
                tmp.unlink(missing_ok=True)
                return JSONResponse(status_code=400, content={"detail": "El logo supera 5 MB."})
            f.write(chunk)
    try:
        st = brand.save_logo_upload(tmp, name)
        return {"ok": True, "brand": st}
    except Exception as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    finally:
        tmp.unlink(missing_ok=True)


@app.post("/api/phase4/brand/{kind}")
async def phase4_brand_video(kind: str, file: UploadFile = File(...)) -> dict[str, Any]:
    if kind not in {"intro", "outro"}:
        return JSONResponse(status_code=400, content={"detail": "Tipo inválido."})
    config.ensure_dirs()
    name = audio_fx.safe_filename(file.filename or f"{kind}.mp4", default=f"{kind}.mp4")
    ext = Path(name).suffix.lower()
    if ext not in {".mp4", ".mov", ".webm", ".mkv"}:
        return JSONResponse(status_code=400, content={"detail": "Formato no permitido. Usa MP4/MOV/WEBM/MKV."})
    tmp = config.TMP / f"brand-{kind}-{uuid.uuid4().hex[:8]}{ext}"
    size = 0
    with open(tmp, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > 100 * 1024 * 1024:
                f.close()
                tmp.unlink(missing_ok=True)
                return JSONResponse(status_code=400, content={"detail": "El video supera 100 MB."})
            f.write(chunk)
    try:
        st = brand.save_video_upload(tmp, name, kind)
        return {"ok": True, "brand": st}
    except Exception as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    finally:
        tmp.unlink(missing_ok=True)


@app.delete("/api/phase4/brand/{kind}")
def phase4_brand_delete(kind: str) -> dict[str, Any]:
    try:
        st = brand.delete_asset(kind)
        return {"ok": True, "brand": st}
    except Exception as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/api/phase4/music")
def phase4_music() -> dict[str, Any]:
    config.ensure_dirs()
    tracks = []
    for p in sorted(config.MUSIC.glob("*")):
        if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}:
            tracks.append({"name": p.name, "path": f"data/music/{p.name}", "size": p.stat().st_size})
    return {"ok": True, "tracks": tracks}


@app.post("/api/phase4/music/upload")
async def phase4_music_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    config.ensure_dirs()
    name = audio_fx.safe_filename(file.filename or "music.mp3", default="music.mp3")
    ext = Path(name).suffix.lower()
    if ext not in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}:
        return JSONResponse(status_code=400, content={"detail": "Formato de audio no permitido."})
    dest = config.MUSIC / name
    tmp = config.MUSIC / f".{name}.{uuid.uuid4().hex[:6]}.tmp"
    size = 0
    with open(tmp, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > 50 * 1024 * 1024:
                f.close()
                tmp.unlink(missing_ok=True)
                return JSONResponse(status_code=400, content={"detail": "El audio supera 50 MB."})
            f.write(chunk)
    os.replace(str(tmp), str(dest))
    return {"ok": True, "tracks": phase4_music()["tracks"]}


@app.post("/api/phase4/render-check")
def phase4_render_check() -> dict[str, Any]:
    try:
        report = render_check.run_check()
        return {"ok": True, "report": report}
    except Exception as exc:
        return JSONResponse(status_code=500, content={"detail": str(exc)})


# ---------------------- Fase 5 ----------------------

class BatchRequest(BaseModel):
    sources: list[str] = []
    min_len: int = 60
    max_len: int = 120
    count: int = 6
    layout: str = "centro"


@app.on_event("startup")
def startup() -> None:
    try:
        logging_setup.setup()
    except Exception:
        pass
    try:
        if settings.phase5().get("deps_check_on_start", True):
            deps.check(force=True)
    except Exception:
        pass
    try:
        jobs.resume_pending()
    except Exception:
        pass
    try:
        # Temporales de trabajos terminados o huérfanos (nunca los de uso).
        jobs.sweep_temp()
    except Exception:
        pass


@app.exception_handler(Exception)
async def friendly_error(request, exc: Exception):  # type: ignore[no-untyped-def]
    logging_setup.error(f"Error en {request.url.path}", exc=exc)
    return JSONResponse(
        status_code=500,
        content={"error": "Se produjo un error local. Revisa Ajustes > Fase 5 para ver el registro."},
    )


@app.get("/api/phase5/status")
def phase5_status() -> dict[str, Any]:
    return {
        "ok": True,
        "gpu": gpu.describe(),
        "queue": queue.stats(),
        "log": logging_setup.status(),
        "settings": settings.phase5(),
    }


@app.get("/api/phase5/deps")
def phase5_deps() -> dict[str, Any]:
    return deps.check(force=True)


@app.post("/api/phase5/ytdlp/update")
def phase5_update_ytdlp() -> dict[str, Any]:
    return deps.update_ytdlp()


@app.get("/api/phase5/jobs")
def phase5_jobs(limit: int = 100, status: str | None = None) -> dict[str, Any]:
    return {"ok": True, "jobs": queue.list_jobs(limit=limit, status=status), "stats": queue.stats()}


@app.post("/api/phase5/jobs/{job_id}/retry")
def phase5_job_retry(job_id: str) -> dict[str, Any]:
    jid = jobs.retry(job_id)
    if not jid:
        return JSONResponse(status_code=404, content={"detail": "Trabajo no encontrado o sin fuente"})
    return {"ok": True, "job_id": jid}


@app.post("/api/phase5/jobs/{job_id}/cancel")
def phase5_job_cancel(job_id: str) -> dict[str, Any]:
    return {"ok": jobs.cancel(job_id)}


@app.post("/api/phase5/batch")
def phase5_batch(req: BatchRequest) -> dict[str, Any]:
    ids = jobs.start_batch(req.sources, min_len=req.min_len, max_len=req.max_len,
                           count=req.count, layout=req.layout)
    return {"ok": True, "job_ids": ids}


@app.get("/api/phase5/log")
def phase5_log(lines: int = 100) -> dict[str, Any]:
    return {"ok": True, "lines": logging_setup.tail(lines)}


# ---------------------- Fase 6 ----------------------

class ExportRequest(BaseModel):
    aspect: str = "9:16"


class TranslateRequest(BaseModel):
    target_lang: str | None = None


@app.get("/api/phase6/projects")
def phase6_projects() -> dict[str, Any]:
    if not settings.phase6().get("projects_enabled", True):
        return {"ok": True, "projects": []}
    return {"ok": True, "projects": projects.list_projects()}


@app.get("/api/phase6/projects/{project_id}")
def phase6_project(project_id: str) -> dict[str, Any]:
    p = projects.get_project(project_id)
    if not p:
        return JSONResponse(status_code=404, content={"detail": "Proyecto no encontrado"})
    return {"ok": True, "project": p}


@app.post("/api/phase6/export/{clip_id}")
def phase6_export(clip_id: str, req: ExportRequest) -> dict[str, Any]:
    return export.export_clip(clip_id, req.aspect)


@app.get("/api/phase6/exports/{clip_id}")
def phase6_exports(clip_id: str) -> dict[str, Any]:
    return {"ok": True, "exports": export.list_exports(clip_id)}


@app.post("/api/phase6/translate/{clip_id}")
def phase6_translate(clip_id: str, req: TranslateRequest) -> dict[str, Any]:
    return translation.translate_srt(clip_id, req.target_lang)


@app.get("/api/file/{file_path:path}")
def serve_file(file_path: str) -> FileResponse:
    # Solo se sirve contenido de data/ (clips, subtítulos, ventanas, exportes):
    # antes valía cualquier fichero bajo la raíz del proyecto.
    target = (config.ROOT / file_path).resolve()
    if config.DATA.resolve() not in target.parents or not target.is_file():
        return JSONResponse({"error": "Archivo no encontrado"}, status_code=404)  # type: ignore[return-value]
    return FileResponse(target, filename=target.name, media_type="application/octet-stream")


@app.on_event("shutdown")
def shutdown() -> None:
    live.stop_all()


def main() -> None:
    """Entry point for `clipflow` console script (PyInstaller, pipx, etc.)."""
    import uvicorn
    uvicorn.run("clipflow.app:app", host="127.0.0.1", port=8770, reload=False)
