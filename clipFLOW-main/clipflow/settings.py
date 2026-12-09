"""Configuración persistente de ClipFlow.

Prioridad: variables de entorno > data/config.json > valores por defecto.
Las variables de entorno existentes siguen funcionando.
"""

from __future__ import annotations

import json
import os
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any

from . import config

_LOCK = threading.RLock()
_CACHE: dict[str, Any] | None = None

DEFAULTS: dict[str, Any] = {
    "phase1": {
        "enabled": True,
        "pretranscribe_enabled": True,
        "pretranscribe_model": "tiny",
        "semantic_enabled": True,
        "semantic_chunk_seconds": 180,
        "semantic_overlap_seconds": 25,
        "semantic_max_retries": 1,
        "weights": {
            "semantic": 0.45,
            "volume": 0.30,
            "visual": 0.25,
        },
        "phrase_snap_enabled": True,
        "phrase_pause_seconds": 0.3,
    },
    "phase2": {
        "enabled": True,
        "mode_default": "auto",
        "sample_fps": 5,
        "detector": "auto",
        "smoothing": "moving_average",
        "smoothing_window": 9,
        "dead_zone_pct": 8,
        "speaker_priority": True,
        "streamer_split": "top-bottom",
        "facecam_padding_pct": 8,
    },
    "phase3": {
        "enabled": True,
        "source_window_days": 7,
        "max_expand_seconds": 30,
        "keep_versions": 2,
        "preview_enabled": True,
        "preview_width": 540,
        "preview_height": 960,
        "preview_crf": 30,
        "auto_retranscribe_new_segments": True,
    },
    "phase4": {
        "enabled": True,
        "subtitle_template": "minimal",
        "subtitle_keywords": False,
        "subtitle_emojis": False,

        "brand_enabled": False,
        "brand_logo_enabled": False,
        "brand_logo_position": "bottom-right",
        "brand_logo_size_pct": 12,
        "brand_logo_opacity": 0.85,
        "brand_color": "#7C5CFF",
        "brand_use_color_for_keywords": False,
        "brand_intro_enabled": False,
        "brand_outro_enabled": False,

        "zoom_enabled": False,
        "zoom_amount_pct": 7,
        "zoom_min_gap_s": 4,
        "zoom_max_per_clip": 6,

        "audio_loudnorm_enabled": True,
        "audio_loudnorm_i": -14,
        "audio_loudnorm_tp": -1.5,
        "audio_loudnorm_lra": 11,
        "audio_denoise_enabled": False,
        "audio_denoise_mode": "auto",
        "audio_silence_trim_enabled": False,
        "audio_silence_min_s": 0.8,
        "audio_silence_keep_s": 0.3,
        "audio_music_enabled": False,
        "audio_music_track": "",
        "audio_music_volume_db": -18,
        "audio_music_ducking": True,

        "progress_bar_enabled": False,
        "progress_bar_position": "bottom",
        "progress_bar_height_px": 8,
        "progress_bar_color": "#7C5CFF",
    },
    "phase5": {
        "enabled": True,
        "gpu_enabled": True,
        "encoder": "auto",
        "prefer_gpu_whisper": True,
        "queue_enabled": True,
        "queue_resume_on_start": True,
        "batch_concurrency": 2,
        "deps_check_on_start": True,
        "log_enabled": True,
        "log_level": "info",
        "log_retention_days": 7,
        "auto_cut_threshold": 55,
        "auto_cut_relative_hype": 30,
        "auto_cut_min_interval": 90,
        "auto_cut_max_per_hour": 20,
    },
    "phase6": {
        "enabled": True,
        "projects_enabled": True,
        "export_enabled": False,
        "export_square": True,
        "export_wide": True,
        "translate_enabled": False,
        "translate_source_lang": "es",
        "translate_target_lang": "en",
    },
}


def _config_path() -> Path:
    return config.DATA / "config.json"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_file() -> dict[str, Any]:
    path = _config_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except Exception:
        return {}
    return {}


def _write_file(data: dict[str, Any]) -> None:
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def load() -> dict[str, Any]:
    global _CACHE
    with _LOCK:
        if _CACHE is None:
            _CACHE = _deep_merge(DEFAULTS, _read_file())
        return deepcopy(_CACHE)


def save(data: dict[str, Any]) -> dict[str, Any]:
    global _CACHE
    merged = _deep_merge(DEFAULTS, data or {})
    merged = _apply_env_overrides(merged)
    merged = sanitize(merged)
    with _LOCK:
        _CACHE = merged
        _write_file(_strip_env_locked(merged))
    return deepcopy(merged)


def update(patch: dict[str, Any]) -> dict[str, Any]:
    current = load()
    merged = _deep_merge(current, patch or {})
    return save(merged)


def reset_cache() -> None:
    global _CACHE
    with _LOCK:
        _CACHE = None


def _env_bool(name: str) -> bool | None:
    val = os.environ.get(name)
    if val is None:
        return None
    return val.strip().lower() in {"1", "true", "yes", "on", "si", "sí"}


def _env_float(name: str) -> float | None:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return None
    try:
        return float(val)
    except Exception:
        return None


def _env_int(name: str) -> int | None:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return None
    try:
        return int(float(val))
    except Exception:
        return None


def _env_str(name: str) -> str | None:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return None
    return val.strip()


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(data)
    p1 = out.setdefault("phase1", {})

    enabled = _env_bool("CLIPFLOW_PHASE1_ENABLED")
    if enabled is not None:
        p1["enabled"] = enabled
    pre = _env_bool("CLIPFLOW_PRETRANSCRIBE_ENABLED")
    if pre is not None:
        p1["pretranscribe_enabled"] = pre
    sem = _env_bool("CLIPFLOW_SEMANTIC_ENABLED")
    if sem is not None:
        p1["semantic_enabled"] = sem
    snap = _env_bool("CLIPFLOW_PHRASE_SNAP_ENABLED")
    if snap is not None:
        p1["phrase_snap_enabled"] = snap

    model = _env_str("CLIPFLOW_PRETRANSCRIBE_MODEL")
    if model:
        p1["pretranscribe_model"] = model

    for key, env in [
        ("semantic", "CLIPFLOW_WEIGHT_SEMANTIC"),
        ("volume", "CLIPFLOW_WEIGHT_VOLUME"),
        ("visual", "CLIPFLOW_WEIGHT_VISUAL"),
    ]:
        v = _env_float(env)
        if v is not None:
            p1.setdefault("weights", {})[key] = v

    p2 = out.setdefault("phase2", {})
    b = _env_bool("CLIPFLOW_PHASE2_ENABLED")
    if b is not None:
        p2["enabled"] = b
    s = _env_str("CLIPFLOW_PHASE2_MODE")
    if s:
        p2["mode_default"] = s
    s = _env_str("CLIPFLOW_PHASE2_DETECTOR")
    if s:
        p2["detector"] = s
    s = _env_str("CLIPFLOW_PHASE2_SMOOTHING")
    if s:
        p2["smoothing"] = s
    v = _env_float("CLIPFLOW_PHASE2_SAMPLE_FPS")
    if v is not None:
        p2["sample_fps"] = v
    v = _env_float("CLIPFLOW_PHASE2_DEAD_ZONE_PCT")
    if v is not None:
        p2["dead_zone_pct"] = v
    b = _env_bool("CLIPFLOW_PHASE2_SPEAKER_PRIORITY")
    if b is not None:
        p2["speaker_priority"] = b

    p3 = out.setdefault("phase3", {})
    b = _env_bool("CLIPFLOW_PHASE3_ENABLED")
    if b is not None:
        p3["enabled"] = b
    v = _env_float("CLIPFLOW_PHASE3_SOURCE_WINDOW_DAYS")
    if v is not None:
        p3["source_window_days"] = v
    v = _env_float("CLIPFLOW_PHASE3_MAX_EXPAND_SECONDS")
    if v is not None:
        p3["max_expand_seconds"] = v

    p4 = out.setdefault("phase4", {})
    for key, env, caster in [
        ("enabled", "CLIPFLOW_PHASE4_ENABLED", _env_bool),
        ("subtitle_template", "CLIPFLOW_PHASE4_SUBTITLE_TEMPLATE", _env_str),
        ("subtitle_keywords", "CLIPFLOW_PHASE4_SUBTITLE_KEYWORDS", _env_bool),
        ("subtitle_emojis", "CLIPFLOW_PHASE4_SUBTITLE_EMOJIS", _env_bool),
        ("brand_enabled", "CLIPFLOW_PHASE4_BRAND_ENABLED", _env_bool),
        ("brand_logo_enabled", "CLIPFLOW_PHASE4_BRAND_LOGO_ENABLED", _env_bool),
        ("brand_logo_position", "CLIPFLOW_PHASE4_BRAND_LOGO_POSITION", _env_str),
        ("brand_logo_size_pct", "CLIPFLOW_PHASE4_BRAND_LOGO_SIZE_PCT", _env_int),
        ("brand_logo_opacity", "CLIPFLOW_PHASE4_BRAND_LOGO_OPACITY", _env_float),
        ("brand_color", "CLIPFLOW_PHASE4_BRAND_COLOR", _env_str),
        ("brand_use_color_for_keywords", "CLIPFLOW_PHASE4_BRAND_USE_COLOR_FOR_KEYWORDS", _env_bool),
        ("brand_intro_enabled", "CLIPFLOW_PHASE4_BRAND_INTRO_ENABLED", _env_bool),
        ("brand_outro_enabled", "CLIPFLOW_PHASE4_BRAND_OUTRO_ENABLED", _env_bool),
        ("zoom_enabled", "CLIPFLOW_PHASE4_ZOOM_ENABLED", _env_bool),
        ("zoom_amount_pct", "CLIPFLOW_PHASE4_ZOOM_AMOUNT_PCT", _env_int),
        ("zoom_min_gap_s", "CLIPFLOW_PHASE4_ZOOM_MIN_GAP_S", _env_float),
        ("zoom_max_per_clip", "CLIPFLOW_PHASE4_ZOOM_MAX_PER_CLIP", _env_int),
        ("audio_loudnorm_enabled", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_ENABLED", _env_bool),
        ("audio_loudnorm_i", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_I", _env_float),
        ("audio_loudnorm_tp", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_TP", _env_float),
        ("audio_loudnorm_lra", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_LRA", _env_float),
        ("audio_denoise_enabled", "CLIPFLOW_PHASE4_AUDIO_DENOISE_ENABLED", _env_bool),
        ("audio_denoise_mode", "CLIPFLOW_PHASE4_AUDIO_DENOISE_MODE", _env_str),
        ("audio_silence_trim_enabled", "CLIPFLOW_PHASE4_AUDIO_SILENCE_TRIM_ENABLED", _env_bool),
        ("audio_silence_min_s", "CLIPFLOW_PHASE4_AUDIO_SILENCE_MIN_S", _env_float),
        ("audio_silence_keep_s", "CLIPFLOW_PHASE4_AUDIO_SILENCE_KEEP_S", _env_float),
        ("audio_music_enabled", "CLIPFLOW_PHASE4_AUDIO_MUSIC_ENABLED", _env_bool),
        ("audio_music_track", "CLIPFLOW_PHASE4_AUDIO_MUSIC_TRACK", _env_str),
        ("audio_music_volume_db", "CLIPFLOW_PHASE4_AUDIO_MUSIC_VOLUME_DB", _env_float),
        ("audio_music_ducking", "CLIPFLOW_PHASE4_AUDIO_MUSIC_DUCKING", _env_bool),
        ("progress_bar_enabled", "CLIPFLOW_PHASE4_PROGRESS_BAR_ENABLED", _env_bool),
        ("progress_bar_position", "CLIPFLOW_PHASE4_PROGRESS_BAR_POSITION", _env_str),
        ("progress_bar_height_px", "CLIPFLOW_PHASE4_PROGRESS_BAR_HEIGHT_PX", _env_int),
        ("progress_bar_color", "CLIPFLOW_PHASE4_PROGRESS_BAR_COLOR", _env_str),
    ]:
        val = caster(env)
        if val is not None:
            p4[key] = val

    p5 = out.setdefault("phase5", {})
    for key, env, caster in [
        ("enabled", "CLIPFLOW_PHASE5_ENABLED", _env_bool),
        ("gpu_enabled", "CLIPFLOW_PHASE5_GPU_ENABLED", _env_bool),
        ("encoder", "CLIPFLOW_PHASE5_ENCODER", _env_str),
        ("prefer_gpu_whisper", "CLIPFLOW_PHASE5_PREFER_GPU_WHISPER", _env_bool),
        ("queue_enabled", "CLIPFLOW_PHASE5_QUEUE_ENABLED", _env_bool),
        ("queue_resume_on_start", "CLIPFLOW_PHASE5_QUEUE_RESUME_ON_START", _env_bool),
        ("batch_concurrency", "CLIPFLOW_PHASE5_BATCH_CONCURRENCY", _env_int),
        ("deps_check_on_start", "CLIPFLOW_PHASE5_DEPS_CHECK_ON_START", _env_bool),
        ("log_enabled", "CLIPFLOW_PHASE5_LOG_ENABLED", _env_bool),
        ("log_level", "CLIPFLOW_PHASE5_LOG_LEVEL", _env_str),
        ("auto_cut_threshold", "CLIPFLOW_PHASE5_AUTO_CUT_THRESHOLD", _env_int),
        ("auto_cut_relative_hype", "CLIPFLOW_PHASE5_AUTO_CUT_RELATIVE_HYPE", _env_int),
        ("auto_cut_min_interval", "CLIPFLOW_PHASE5_AUTO_CUT_MIN_INTERVAL", _env_int),
        ("auto_cut_max_per_hour", "CLIPFLOW_PHASE5_AUTO_CUT_MAX_PER_HOUR", _env_int),
    ]:
        val = caster(env)
        if val is not None:
            p5[key] = val

    p6 = out.setdefault("phase6", {})
    for key, env, caster in [
        ("enabled", "CLIPFLOW_PHASE6_ENABLED", _env_bool),
        ("projects_enabled", "CLIPFLOW_PHASE6_PROJECTS_ENABLED", _env_bool),
        ("export_enabled", "CLIPFLOW_PHASE6_EXPORT_ENABLED", _env_bool),
        ("export_square", "CLIPFLOW_PHASE6_EXPORT_SQUARE", _env_bool),
        ("export_wide", "CLIPFLOW_PHASE6_EXPORT_WIDE", _env_bool),
        ("translate_enabled", "CLIPFLOW_PHASE6_TRANSLATE_ENABLED", _env_bool),
        ("translate_source_lang", "CLIPFLOW_PHASE6_TRANSLATE_SOURCE_LANG", _env_str),
        ("translate_target_lang", "CLIPFLOW_PHASE6_TRANSLATE_TARGET_LANG", _env_str),
    ]:
        val = caster(env)
        if val is not None:
            p6[key] = val
    return out


def _strip_env_locked(data: dict[str, Any]) -> dict[str, Any]:
    """Guarda config.json con valores efectivos; la prioridad de env se reaplica al cargar."""
    return data


def env_locked() -> dict[str, bool]:
    locked = {
        "phase1.enabled": os.environ.get("CLIPFLOW_PHASE1_ENABLED") is not None,
        "phase1.pretranscribe_enabled": os.environ.get("CLIPFLOW_PRETRANSCRIBE_ENABLED") is not None,
        "phase1.semantic_enabled": os.environ.get("CLIPFLOW_SEMANTIC_ENABLED") is not None,
        "phase1.phrase_snap_enabled": os.environ.get("CLIPFLOW_PHRASE_SNAP_ENABLED") is not None,
        "phase1.pretranscribe_model": os.environ.get("CLIPFLOW_PRETRANSCRIBE_MODEL") is not None,
        "phase1.weights.semantic": os.environ.get("CLIPFLOW_WEIGHT_SEMANTIC") is not None,
        "phase1.weights.volume": os.environ.get("CLIPFLOW_WEIGHT_VOLUME") is not None,
        "phase1.weights.visual": os.environ.get("CLIPFLOW_WEIGHT_VISUAL") is not None,
        "phase2.enabled": os.environ.get("CLIPFLOW_PHASE2_ENABLED") is not None,
        "phase2.mode_default": os.environ.get("CLIPFLOW_PHASE2_MODE") is not None,
        "phase2.detector": os.environ.get("CLIPFLOW_PHASE2_DETECTOR") is not None,
        "phase2.smoothing": os.environ.get("CLIPFLOW_PHASE2_SMOOTHING") is not None,
        "phase2.sample_fps": os.environ.get("CLIPFLOW_PHASE2_SAMPLE_FPS") is not None,
        "phase2.dead_zone_pct": os.environ.get("CLIPFLOW_PHASE2_DEAD_ZONE_PCT") is not None,
        "phase2.speaker_priority": os.environ.get("CLIPFLOW_PHASE2_SPEAKER_PRIORITY") is not None,
    }
    for key, env in [
        ("phase4.enabled", "CLIPFLOW_PHASE4_ENABLED"),
        ("phase4.subtitle_template", "CLIPFLOW_PHASE4_SUBTITLE_TEMPLATE"),
        ("phase4.subtitle_keywords", "CLIPFLOW_PHASE4_SUBTITLE_KEYWORDS"),
        ("phase4.subtitle_emojis", "CLIPFLOW_PHASE4_SUBTITLE_EMOJIS"),
        ("phase4.brand_enabled", "CLIPFLOW_PHASE4_BRAND_ENABLED"),
        ("phase4.brand_logo_enabled", "CLIPFLOW_PHASE4_BRAND_LOGO_ENABLED"),
        ("phase4.brand_logo_position", "CLIPFLOW_PHASE4_BRAND_LOGO_POSITION"),
        ("phase4.brand_logo_size_pct", "CLIPFLOW_PHASE4_BRAND_LOGO_SIZE_PCT"),
        ("phase4.brand_logo_opacity", "CLIPFLOW_PHASE4_BRAND_LOGO_OPACITY"),
        ("phase4.brand_color", "CLIPFLOW_PHASE4_BRAND_COLOR"),
        ("phase4.brand_use_color_for_keywords", "CLIPFLOW_PHASE4_BRAND_USE_COLOR_FOR_KEYWORDS"),
        ("phase4.brand_intro_enabled", "CLIPFLOW_PHASE4_BRAND_INTRO_ENABLED"),
        ("phase4.brand_outro_enabled", "CLIPFLOW_PHASE4_BRAND_OUTRO_ENABLED"),
        ("phase4.zoom_enabled", "CLIPFLOW_PHASE4_ZOOM_ENABLED"),
        ("phase4.zoom_amount_pct", "CLIPFLOW_PHASE4_ZOOM_AMOUNT_PCT"),
        ("phase4.zoom_min_gap_s", "CLIPFLOW_PHASE4_ZOOM_MIN_GAP_S"),
        ("phase4.zoom_max_per_clip", "CLIPFLOW_PHASE4_ZOOM_MAX_PER_CLIP"),
        ("phase4.audio_loudnorm_enabled", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_ENABLED"),
        ("phase4.audio_loudnorm_i", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_I"),
        ("phase4.audio_loudnorm_tp", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_TP"),
        ("phase4.audio_loudnorm_lra", "CLIPFLOW_PHASE4_AUDIO_LOUDNORM_LRA"),
        ("phase4.audio_denoise_enabled", "CLIPFLOW_PHASE4_AUDIO_DENOISE_ENABLED"),
        ("phase4.audio_denoise_mode", "CLIPFLOW_PHASE4_AUDIO_DENOISE_MODE"),
        ("phase4.audio_silence_trim_enabled", "CLIPFLOW_PHASE4_AUDIO_SILENCE_TRIM_ENABLED"),
        ("phase4.audio_silence_min_s", "CLIPFLOW_PHASE4_AUDIO_SILENCE_MIN_S"),
        ("phase4.audio_silence_keep_s", "CLIPFLOW_PHASE4_AUDIO_SILENCE_KEEP_S"),
        ("phase4.audio_music_enabled", "CLIPFLOW_PHASE4_AUDIO_MUSIC_ENABLED"),
        ("phase4.audio_music_track", "CLIPFLOW_PHASE4_AUDIO_MUSIC_TRACK"),
        ("phase4.audio_music_volume_db", "CLIPFLOW_PHASE4_AUDIO_MUSIC_VOLUME_DB"),
        ("phase4.audio_music_ducking", "CLIPFLOW_PHASE4_AUDIO_MUSIC_DUCKING"),
        ("phase4.progress_bar_enabled", "CLIPFLOW_PHASE4_PROGRESS_BAR_ENABLED"),
        ("phase4.progress_bar_position", "CLIPFLOW_PHASE4_PROGRESS_BAR_POSITION"),
        ("phase4.progress_bar_height_px", "CLIPFLOW_PHASE4_PROGRESS_BAR_HEIGHT_PX"),
        ("phase4.progress_bar_color", "CLIPFLOW_PHASE4_PROGRESS_BAR_COLOR"),
    ]:
        locked[key] = os.environ.get(env) is not None
    for key, env in [
        ("phase5.enabled", "CLIPFLOW_PHASE5_ENABLED"),
        ("phase5.gpu_enabled", "CLIPFLOW_PHASE5_GPU_ENABLED"),
        ("phase5.encoder", "CLIPFLOW_PHASE5_ENCODER"),
        ("phase5.prefer_gpu_whisper", "CLIPFLOW_PHASE5_PREFER_GPU_WHISPER"),
        ("phase5.queue_enabled", "CLIPFLOW_PHASE5_QUEUE_ENABLED"),
        ("phase5.queue_resume_on_start", "CLIPFLOW_PHASE5_QUEUE_RESUME_ON_START"),
        ("phase5.batch_concurrency", "CLIPFLOW_PHASE5_BATCH_CONCURRENCY"),
        ("phase5.deps_check_on_start", "CLIPFLOW_PHASE5_DEPS_CHECK_ON_START"),
        ("phase5.log_enabled", "CLIPFLOW_PHASE5_LOG_ENABLED"),
        ("phase5.log_level", "CLIPFLOW_PHASE5_LOG_LEVEL"),
        ("phase5.auto_cut_threshold", "CLIPFLOW_PHASE5_AUTO_CUT_THRESHOLD"),
        ("phase5.auto_cut_relative_hype", "CLIPFLOW_PHASE5_AUTO_CUT_RELATIVE_HYPE"),
        ("phase5.auto_cut_min_interval", "CLIPFLOW_PHASE5_AUTO_CUT_MIN_INTERVAL"),
        ("phase5.auto_cut_max_per_hour", "CLIPFLOW_PHASE5_AUTO_CUT_MAX_PER_HOUR"),
        ("phase6.enabled", "CLIPFLOW_PHASE6_ENABLED"),
        ("phase6.projects_enabled", "CLIPFLOW_PHASE6_PROJECTS_ENABLED"),
        ("phase6.export_enabled", "CLIPFLOW_PHASE6_EXPORT_ENABLED"),
        ("phase6.export_square", "CLIPFLOW_PHASE6_EXPORT_SQUARE"),
        ("phase6.export_wide", "CLIPFLOW_PHASE6_EXPORT_WIDE"),
        ("phase6.translate_enabled", "CLIPFLOW_PHASE6_TRANSLATE_ENABLED"),
        ("phase6.translate_source_lang", "CLIPFLOW_PHASE6_TRANSLATE_SOURCE_LANG"),
        ("phase6.translate_target_lang", "CLIPFLOW_PHASE6_TRANSLATE_TARGET_LANG"),
    ]:
        locked[key] = os.environ.get(env) is not None
    return locked


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        v = float(val)
    except Exception:
        v = default
    return max(lo, min(hi, round(v, 4)))


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        v = int(float(val))
    except Exception:
        v = default
    return max(lo, min(hi, v))


def _color(val: Any, default: str) -> str:
    s = str(val or default).strip()
    if not s.startswith("#"):
        s = "#" + s
    if len(s) == 4:
        s = "#" + "".join(ch * 2 for ch in s[1:])
    if len(s) != 7:
        return default
    try:
        int(s[1:], 16)
        return s.upper()
    except Exception:
        return default


def sanitize(data: dict[str, Any]) -> dict[str, Any]:
    out = _deep_merge(DEFAULTS, data or {})
    p1 = out.setdefault("phase1", {})

    p1["enabled"] = bool(p1.get("enabled", True))
    p1["pretranscribe_enabled"] = bool(p1.get("pretranscribe_enabled", True))
    p1["semantic_enabled"] = bool(p1.get("semantic_enabled", True))
    p1["phrase_snap_enabled"] = bool(p1.get("phrase_snap_enabled", True))

    model = str(p1.get("pretranscribe_model") or "tiny").strip().lower()
    if model not in {"tiny", "base", "small", "medium"}:
        model = "tiny"
    p1["pretranscribe_model"] = model

    p1["semantic_chunk_seconds"] = _clamp_int(p1.get("semantic_chunk_seconds", 180), 180, 60, 600)
    p1["semantic_overlap_seconds"] = _clamp_int(p1.get("semantic_overlap_seconds", 25), 25, 5, 60)
    if p1["semantic_overlap_seconds"] >= p1["semantic_chunk_seconds"]:
        p1["semantic_overlap_seconds"] = max(5, p1["semantic_chunk_seconds"] // 4)
    p1["semantic_max_retries"] = _clamp_int(p1.get("semantic_max_retries", 1), 1, 0, 3)

    weights = p1.setdefault("weights", {})
    for k in ("semantic", "volume", "visual"):
        weights[k] = _clamp_float(weights.get(k, DEFAULTS["phase1"]["weights"][k]), DEFAULTS["phase1"]["weights"][k], 0.0, 1.0)
    total = sum(weights[k] for k in ("semantic", "volume", "visual"))
    if total <= 0:
        weights.update(deepcopy(DEFAULTS["phase1"]["weights"]))
    else:
        for k in ("semantic", "volume", "visual"):
            weights[k] = round(weights[k] / total, 4)
        drift = round(1.0 - sum(weights.values()), 4)
        weights["semantic"] = round(weights["semantic"] + drift, 4)

    p1["phrase_pause_seconds"] = _clamp_float(p1.get("phrase_pause_seconds", 0.3), 0.3, 0.15, 1.5)

    p2 = out.setdefault("phase2", {})
    p2["enabled"] = bool(p2.get("enabled", True))
    mode = str(p2.get("mode_default", "auto") or "auto").strip().lower()
    if mode not in {"auto", "face", "streamer", "center", "centro", "arriba", "abajo"}:
        mode = "auto"
    p2["mode_default"] = "center" if mode == "centro" else mode
    p2["sample_fps"] = _clamp_int(p2.get("sample_fps", 5), 5, 1, 15)
    det = str(p2.get("detector", "auto") or "auto").strip().lower()
    if det not in {"auto", "mediapipe", "yunet", "haar"}:
        det = "auto"
    p2["detector"] = det
    smooth = str(p2.get("smoothing", "moving_average") or "moving_average").strip().lower()
    if smooth not in {"moving_average", "kalman", "ema"}:
        smooth = "moving_average"
    p2["smoothing"] = smooth
    p2["smoothing_window"] = _clamp_int(p2.get("smoothing_window", 9), 9, 1, 45)
    p2["dead_zone_pct"] = _clamp_float(p2.get("dead_zone_pct", 8), 8.0, 0.0, 30.0)
    p2["speaker_priority"] = bool(p2.get("speaker_priority", True))
    split = str(p2.get("streamer_split", "top-bottom") or "top-bottom").strip().lower()
    if split not in {"top-bottom"}:
        split = "top-bottom"
    p2["streamer_split"] = split
    p2["facecam_padding_pct"] = _clamp_float(p2.get("facecam_padding_pct", 8), 8.0, 0.0, 25.0)

    p3 = out.setdefault("phase3", {})
    p3["enabled"] = bool(p3.get("enabled", True))
    p3["source_window_days"] = _clamp_int(p3.get("source_window_days", 7), 7, 1, 90)
    p3["max_expand_seconds"] = _clamp_int(p3.get("max_expand_seconds", 30), 30, 5, 120)
    p3["keep_versions"] = _clamp_int(p3.get("keep_versions", 2), 2, 2, 5)
    p3["preview_enabled"] = bool(p3.get("preview_enabled", True))
    p3["preview_width"] = _clamp_int(p3.get("preview_width", 540), 540, 270, 1080)
    p3["preview_height"] = _clamp_int(p3.get("preview_height", 960), 960, 480, 1920)
    p3["preview_crf"] = _clamp_int(p3.get("preview_crf", 30), 30, 18, 40)
    p3["auto_retranscribe_new_segments"] = bool(p3.get("auto_retranscribe_new_segments", True))

    p4 = out.setdefault("phase4", {})
    p4["enabled"] = bool(p4.get("enabled", True))
    p4["subtitle_template"] = str(p4.get("subtitle_template") or "minimal").strip().lower() or "minimal"
    p4["subtitle_keywords"] = bool(p4.get("subtitle_keywords", False))
    p4["subtitle_emojis"] = bool(p4.get("subtitle_emojis", False))

    p4["brand_enabled"] = bool(p4.get("brand_enabled", False))
    p4["brand_logo_enabled"] = bool(p4.get("brand_logo_enabled", False))
    pos = str(p4.get("brand_logo_position") or "bottom-right").strip().lower()
    if pos not in {"top-left", "top-right", "bottom-left", "bottom-right"}:
        pos = "bottom-right"
    p4["brand_logo_position"] = pos
    p4["brand_logo_size_pct"] = _clamp_int(p4.get("brand_logo_size_pct", 12), 12, 4, 30)
    p4["brand_logo_opacity"] = _clamp_float(p4.get("brand_logo_opacity", 0.85), 0.85, 0.05, 1.0)
    p4["brand_color"] = _color(p4.get("brand_color"), "#7C5CFF")
    p4["brand_use_color_for_keywords"] = bool(p4.get("brand_use_color_for_keywords", False))
    p4["brand_intro_enabled"] = bool(p4.get("brand_intro_enabled", False))
    p4["brand_outro_enabled"] = bool(p4.get("brand_outro_enabled", False))

    p4["zoom_enabled"] = bool(p4.get("zoom_enabled", False))
    p4["zoom_amount_pct"] = _clamp_int(p4.get("zoom_amount_pct", 7), 7, 5, 10)
    p4["zoom_min_gap_s"] = _clamp_float(p4.get("zoom_min_gap_s", 4), 4.0, 2.0, 12.0)
    p4["zoom_max_per_clip"] = _clamp_int(p4.get("zoom_max_per_clip", 6), 6, 0, 20)

    p4["audio_loudnorm_enabled"] = bool(p4.get("audio_loudnorm_enabled", True))
    p4["audio_loudnorm_i"] = _clamp_float(p4.get("audio_loudnorm_i", -14), -14.0, -24.0, -8.0)
    p4["audio_loudnorm_tp"] = _clamp_float(p4.get("audio_loudnorm_tp", -1.5), -1.5, -3.0, 0.0)
    p4["audio_loudnorm_lra"] = _clamp_float(p4.get("audio_loudnorm_lra", 11), 11.0, 1.0, 20.0)
    p4["audio_denoise_enabled"] = bool(p4.get("audio_denoise_enabled", False))
    dn_mode = str(p4.get("audio_denoise_mode") or "auto").strip().lower()
    if dn_mode not in {"auto", "arnndn", "afftdn", "off"}:
        dn_mode = "auto"
    p4["audio_denoise_mode"] = dn_mode
    p4["audio_silence_trim_enabled"] = bool(p4.get("audio_silence_trim_enabled", False))
    p4["audio_silence_min_s"] = _clamp_float(p4.get("audio_silence_min_s", 0.8), 0.8, 0.3, 3.0)
    p4["audio_silence_keep_s"] = _clamp_float(p4.get("audio_silence_keep_s", 0.3), 0.3, 0.05, 1.5)
    if p4["audio_silence_keep_s"] >= p4["audio_silence_min_s"]:
        p4["audio_silence_keep_s"] = max(0.05, round(p4["audio_silence_min_s"] - 0.1, 3))
    p4["audio_music_enabled"] = bool(p4.get("audio_music_enabled", False))
    p4["audio_music_track"] = str(p4.get("audio_music_track") or "").strip().replace("\\", "/")
    p4["audio_music_volume_db"] = _clamp_float(p4.get("audio_music_volume_db", -18), -18.0, -40.0, 0.0)
    p4["audio_music_ducking"] = bool(p4.get("audio_music_ducking", True))

    p4["progress_bar_enabled"] = bool(p4.get("progress_bar_enabled", False))
    bar_pos = str(p4.get("progress_bar_position") or "bottom").strip().lower()
    if bar_pos not in {"bottom", "top"}:
        bar_pos = "bottom"
    p4["progress_bar_position"] = bar_pos
    p4["progress_bar_height_px"] = _clamp_int(p4.get("progress_bar_height_px", 8), 8, 2, 30)
    p4["progress_bar_color"] = _color(p4.get("progress_bar_color"), "#7C5CFF")

    p5 = out.setdefault("phase5", {})
    p5["enabled"] = bool(p5.get("enabled", True))
    p5["gpu_enabled"] = bool(p5.get("gpu_enabled", True))
    enc = str(p5.get("encoder") or "auto").strip().lower()
    if enc not in {"auto", "nvenc", "qsv", "amf", "cpu"}:
        enc = "auto"
    p5["encoder"] = enc
    p5["prefer_gpu_whisper"] = bool(p5.get("prefer_gpu_whisper", True))
    p5["queue_enabled"] = bool(p5.get("queue_enabled", True))
    p5["queue_resume_on_start"] = bool(p5.get("queue_resume_on_start", True))
    p5["batch_concurrency"] = _clamp_int(p5.get("batch_concurrency", 2), 2, 1, 4)
    p5["deps_check_on_start"] = bool(p5.get("deps_check_on_start", True))
    p5["log_enabled"] = bool(p5.get("log_enabled", True))
    level = str(p5.get("log_level") or "info").strip().lower()
    if level not in {"debug", "info", "warning", "error"}:
        level = "info"
    p5["log_level"] = level
    p5["log_retention_days"] = _clamp_int(p5.get("log_retention_days", 7), 7, 1, 60)
    # Auto-cut settings
    p5["auto_cut_threshold"] = _clamp_int(p5.get("auto_cut_threshold", 55), 55, 30, 90)
    p5["auto_cut_relative_hype"] = _clamp_int(p5.get("auto_cut_relative_hype", 30), 30, 10, 60)
    p5["auto_cut_min_interval"] = _clamp_int(p5.get("auto_cut_min_interval", 90), 90, 30, 300)
    p5["auto_cut_max_per_hour"] = _clamp_int(p5.get("auto_cut_max_per_hour", 20), 20, 5, 60)

    p6 = out.setdefault("phase6", {})
    p6["enabled"] = bool(p6.get("enabled", True))
    p6["projects_enabled"] = bool(p6.get("projects_enabled", True))
    p6["export_enabled"] = bool(p6.get("export_enabled", False))
    p6["export_square"] = bool(p6.get("export_square", True))
    p6["export_wide"] = bool(p6.get("export_wide", True))
    p6["translate_enabled"] = bool(p6.get("translate_enabled", False))
    langs = {"es", "en", "fr", "de", "it", "pt"}
    src = str(p6.get("translate_source_lang") or "es").strip().lower()[:2]
    tgt = str(p6.get("translate_target_lang") or "en").strip().lower()[:2]
    p6["translate_source_lang"] = src if src in langs else "es"
    p6["translate_target_lang"] = tgt if tgt in langs and tgt != src else ("en" if src != "en" else "es")

    return out


def get() -> dict[str, Any]:
    data = sanitize(load())
    data = _apply_env_overrides(data)
    return sanitize(data)


def phase1() -> dict[str, Any]:
    return get().get("phase1", deepcopy(DEFAULTS["phase1"]))


def phase1_enabled() -> bool:
    return bool(phase1().get("enabled", True))


def phase2() -> dict[str, Any]:
    return get().get("phase2", deepcopy(DEFAULTS["phase2"]))


def phase2_enabled() -> bool:
    return bool(phase2().get("enabled", True))


def phase3() -> dict[str, Any]:
    return get().get("phase3", deepcopy(DEFAULTS["phase3"]))


def phase3_enabled() -> bool:
    return bool(phase3().get("enabled", True))


def phase4() -> dict[str, Any]:
    return get().get("phase4", deepcopy(DEFAULTS["phase4"]))


def phase4_enabled() -> bool:
    return bool(phase4().get("enabled", True))


def phase5() -> dict[str, Any]:
    return get().get("phase5", deepcopy(DEFAULTS["phase5"]))


def phase5_enabled() -> bool:
    return bool(phase5().get("enabled", True))


def phase6() -> dict[str, Any]:
    return get().get("phase6", deepcopy(DEFAULTS["phase6"]))


def phase6_enabled() -> bool:
    return bool(phase6().get("enabled", True))
