"""Transcripción local (faster-whisper) y generación de SRT / ASS con karaoke."""

from __future__ import annotations

from pathlib import Path
import os
import re

import subprocess
import threading
from typing import Any

import numpy as np

from . import config

_MODELS: dict[tuple[str, str], Any] = {}
_MODEL_LOCK = threading.RLock()

# Caché para el test de CUDA: None = no testado, True = funciona, False = falla
_CUDA_TESTED: dict[str, bool] = {}
_CUDA_TEST_LOCK = threading.RLock()


def _test_cuda_real(model_name: str) -> bool:
    """Prueba real de CUDA: carga el modelo y transcribe 1 segundo de silencio.
    Devuelve True si CUDA funciona, False si falla por cualquier motivo."""
    with _CUDA_TEST_LOCK:
        if model_name in _CUDA_TESTED:
            return _CUDA_TESTED[model_name]

    # Generar 1 segundo de silencio a 16kHz mono
    silence = np.zeros(16000, dtype=np.float32)

    try:
        from faster_whisper import WhisperModel
        # Intentar cargar modelo en CUDA y transcribir 1s de silencio
        model = WhisperModel(model_name, device="cuda", compute_type="float16")
        segments, _ = model.transcribe(
            silence,
            language="es",
            word_timestamps=True,
            vad_filter=False,
            beam_size=1,
            condition_on_previous_text=False,
        )
        # Consumir el generador para forzar la ejecución real
        list(segments)
        ok = True
    except Exception:
        # Cualquier fallo (cublas, DLL, memoria, etc.) -> CPU
        ok = False

    with _CUDA_TEST_LOCK:
        _CUDA_TESTED[model_name] = ok
    return ok


def cuda_test_failed(model_name: str) -> bool:
    """Devuelve True si el test de CUDA falló para este modelo."""
    with _CUDA_TEST_LOCK:
        return _CUDA_TESTED.get(model_name, False) is False


def get_model(model_name: str | None = None) -> Any:
    name = (model_name or config.WHISPER_MODEL or "base").strip()
    try:
        from . import gpu, settings
        cuda = bool(settings.phase5().get("prefer_gpu_whisper", True)) and gpu.cuda_available()
    except Exception:
        cuda = False

    # Si CUDA está disponible según ctranslate2, probar que realmente funciona
    if cuda:
        if not _test_cuda_real(name):
            cuda = False
            # La advertencia se logueará en jobs.py cuando falle la transcripción

    device = "cuda" if cuda else "cpu"

    # Si CUDA se detectó como disponible pero el test real falló, registrar el estado
    if not cuda and _test_cuda_real.__module__ == __name__:
        # No hacemos nada aquí, jobs.py consultará el estado
        pass
    key = (name, device)
    with _MODEL_LOCK:
        if key in _MODELS:
            return _MODELS[key]
        from faster_whisper import WhisperModel

        if cuda:
            model = WhisperModel(name, device="cuda", compute_type="float16")
        else:
            model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=6)
        _MODELS[key] = model
        return model


def transcribe(path: str, model_name: str | None = None) -> tuple[list[dict[str, Any]], str]:
    """Devuelve (palabras [{text,start,end}], idioma detectado)."""
    # Decodificamos con el ffmpeg del sistema y pasamos un array: evita
    # incompatibilidades entre faster-whisper y versiones nuevas de PyAV.
    decoded = subprocess.run(
        [config.ffmpeg(), "-v", "error", "-i", str(path),
         "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
        capture_output=True, timeout=3600,
    )
    audio = np.frombuffer(decoded.stdout, dtype=np.float32)
    if audio.size == 0:
        return [], config.LANGUAGE

    segments, info = get_model(model_name).transcribe(
        audio,
        language=config.LANGUAGE,
        word_timestamps=True,
        vad_filter=True,
        beam_size=1,  # velocidad: los clips son cortos, no necesitamos beam grande
        condition_on_previous_text=False,
    )
    words: list[dict[str, Any]] = []
    for seg in segments:
        for w in seg.words or []:
            text = (w.word or "").strip()
            if text:
                words.append({"text": text, "start": float(w.start), "end": float(w.end)})
    return words, getattr(info, "language", config.LANGUAGE)


def group_cues(words: list[dict[str, Any]], max_words: int = 6, max_chars: int = 34,
               max_gap: float = 0.55, max_dur: float = 3.2) -> list[list[dict[str, Any]]]:
    cues: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for w in words:
        if current:
            try:
                gap = float(w["start"]) - float(current[-1]["end"])
                dur = max(0.0, float(w["end"]) - float(current[0]["start"]))
            except (TypeError, ValueError, KeyError):
                gap, dur = 0.0, 0.0
            too_long = len(current) >= max_words
            too_many_chars = len(" ".join(x["text"] for x in current)) >= max_chars
            ends_sentence = current[-1]["text"].rstrip().endswith((".", "!", "?", "…")) and len(current) >= 3
            if gap > max_gap or dur > max_dur or too_long or too_many_chars or ends_sentence:
                cues.append(current)
                current = []
        current.append(w)
    if current:
        cues.append(current)
    return cues


def _ts(seconds: float, sep: str = ",") -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def words_to_phrases(words: list[dict[str, Any]], max_words: int = 8, max_gap: float = 0.8, max_dur: float = 3.2) -> list[dict[str, Any]]:
    phrases: list[dict[str, Any]] = []
    for cue in group_cues(words, max_words=max_words, max_gap=max_gap, max_dur=max_dur):
        if not cue:
            continue
        phrases.append({
            "start": float(cue[0]["start"]),
            "end": float(cue[-1]["end"]),
            "text": " ".join(str(w.get("text", "")).strip() for w in cue).strip(),
            "words": [dict(w) for w in cue],
        })
    return phrases


def phrases_to_words(phrases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ph in phrases:
        for w in ph.get("words") or []:
            if "text" in w and "start" in w and "end" in w:
                out.append({"text": str(w["text"]), "start": float(w["start"]), "end": float(w["end"])})
    out.sort(key=lambda x: x["start"])
    return out


def retime_phrase_words(text: str, words: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    tokens = [t for t in str(text or "").strip().split() if t]
    if not tokens:
        return []
    start = float(start); end = float(end)
    if end <= start:
        end = start + max(0.2, 0.25 * len(tokens))
    old = [max(0.05, float(w.get("end", 0)) - float(w.get("start", 0))) for w in words] if words else []
    if len(old) != len(tokens):
        weights = [max(1, len(t)) for t in tokens]
    else:
        weights = old
    total_w = sum(weights) or len(tokens)
    total_dur = max(0.2, end - start)
    cur = start
    out = []
    for i, tok in enumerate(tokens):
        dur = total_dur * (weights[i] / total_w)
        dur = max(0.06, dur)
        w_end = end if i == len(tokens) - 1 else min(end - 0.04, cur + dur)
        if w_end <= cur:
            w_end = min(end, cur + 0.06)
        out.append({"text": tok, "start": round(cur, 3), "end": round(w_end, 3)})
        cur = w_end
    if out:
        out[-1]["end"] = round(end, 3)
    return out


def split_phrase(phrase: dict[str, Any], word_index: int) -> list[dict[str, Any]]:
    words = [dict(w) for w in (phrase.get("words") or [])]
    if len(words) < 2:
        return [phrase]
    k = max(1, min(len(words) - 1, int(word_index)))
    left_w = words[:k]
    right_w = words[k:]
    def mk(ws):
        return {"start": float(ws[0]["start"]), "end": float(ws[-1]["end"]), "text": " ".join(w["text"] for w in ws).strip(), "words": ws}
    return [mk(left_w), mk(right_w)]


def join_phrases(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    wa = [dict(w) for w in (a.get("words") or [])]
    wb = [dict(w) for w in (b.get("words") or [])]
    words = sorted(wa + wb, key=lambda w: float(w.get("start", 0)))
    if not words:
        st = min(float(a.get("start", 0)), float(b.get("start", 0)))
        en = max(float(a.get("end", st)), float(b.get("end", st)))
        txt = (str(a.get("text", "")).strip() + " " + str(b.get("text", "")).strip()).strip()
        return {"start": st, "end": en, "text": txt, "words": retime_phrase_words(txt, [], st, en)}
    return {"start": float(words[0]["start"]), "end": float(words[-1]["end"]), "text": " ".join(w["text"] for w in words).strip(), "words": words}


def write_srt(words: list[dict[str, Any]], path: str, offset: float = 0.0) -> None:
    lines: list[str] = []
    for i, cue in enumerate(group_cues(words), start=1):
        text = " ".join(w["text"] for w in cue).strip()
        if not text:
            continue
        lines += [
            str(i),
            f"{_ts(cue[0]['start'] + offset)} --> {_ts(cue[-1]['end'] + offset)}",
            text,
            "",
        ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _ass_ts(seconds: float) -> str:
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6_000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def _safe(text: str) -> str:
    return (
        str(text)
        .replace("{", "")
        .replace("}", "")
        .replace("\\", "")
        .replace("\n", " ")
        .replace("\r", " ")
        .strip()
    )


def ffmpeg_filter_escape(path: str | Path) -> str:
    """Escapa rutas para filtros FFmpeg; usa el escape centralizado de audio_fx."""
    from . import audio_fx
    return audio_fx.ffmpeg_filter_escape(path)


def _ass_color(hex_color: str, alpha: str = "00") -> str:
    c = str(hex_color or "#FFFFFF").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        c = "FFFFFF"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()


def _ass_align(position: str) -> int:
    return {"bottom": 2, "center": 5, "top": 8}.get(str(position or "bottom").lower(), 2)


def _resolve_font(font_name: str) -> tuple[str, str | None, str | None]:
    """Devuelve (fontname, fontsdir, warning)."""
    wanted = str(font_name or "Arial").strip() or "Arial"
    # Check system/common names loosely by probing Windows Fonts and data/fonts
    fonts_dir = config.FONTS
    candidates = []
    if fonts_dir.exists():
        for p in fonts_dir.glob("*.*"):
            if p.suffix.lower() in {".ttf", ".otf", ".ttc"}:
                candidates.append(p)
    # Match by stem/name in data/fonts
    wl = wanted.lower()
    for p in candidates:
        if wl in p.stem.lower() or wl in p.name.lower():
            return wanted, str(fonts_dir), None
    # Windows fonts dir heuristic
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if win_fonts.exists():
        try:
            for p in win_fonts.iterdir():
                if p.suffix.lower() in {".ttf", ".otf", ".ttc"} and wl in p.stem.lower():
                    return wanted, None, None
        except Exception:
            pass
    # fallback to Arial
    if wl != "arial":
        return "Arial", None, f"Fuente '{wanted}' no encontrada; se usó Arial."
    return "Arial", None, None


def build_ass_header(template: dict[str, Any], *, play_x: int = 1080, play_y: int = 1920) -> str:
    font = str(template.get("font", "Arial"))
    font_size = int(template.get("font_size", 58))
    primary = _ass_color(str(template.get("primary_color", "#FFFFFF")), "00")
    secondary = _ass_color(str(template.get("secondary_color", template.get("primary_color", "#FFD54A"))), "00")
    outline = _ass_color(str(template.get("outline_color", "#000000")), "00")
    back = "&H90000000"
    bold = -1 if template.get("bold", True) else 0
    italic = -1 if template.get("italic", False) else 0
    border = int(template.get("outline", 4))
    shadow = int(template.get("shadow", 1))
    align = int(template.get("alignment", _ass_align(str(template.get("position", "bottom")))))
    margin_v = int(template.get("margin_v", 120))
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_x}
PlayResY: {play_y}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{font_size},{primary},{secondary},{outline},{back},{bold},{italic},0,0,100,100,0,0,1,{border},{shadow},{align},70,70,{margin_v},1
Style: Titulo,Arial Black,50,&H00FFFFFF,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,6,2,8,55,55,90,1
Style: Gancho,Arial Black,40,&H0000FFFF,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,5,2,8,55,55,155,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _split_keywords(text: str, keywords: set[str]) -> list[tuple[str, bool]]:
    if not keywords:
        return [(text, False)]
    # split by whitespace but keep punctuation attached to token for matching
    parts = re.split(r"(\s+)", text)
    out: list[tuple[str, bool]] = []
    for part in parts:
        if not part:
            continue
        if part.isspace():
            out.append((part, False))
            continue
        norm = re.sub(r"[^\wáéíóúñüÁÉÍÓÚÑÜ]", "", part, flags=re.UNICODE).lower()
        out.append((part, norm in keywords and len(norm) > 2))
    return out


def write_ass(words: list[dict[str, Any]], title: str, hook: str, duration: float,
              path: str, offset: float = 0.0, *,
              template: dict[str, Any] | None = None,
              keywords: list[str] | None = None,
              emojis: dict[str, str] | None = None,
              brand_color: str | None = None,
              keyword_color: str | None = None) -> dict[str, Any]:
    """ASS con plantilla, karaoke opcional y resaltado de keywords."""
    from . import templates as tpl_mod
    tpl = tpl_mod.normalize_template(template or tpl_mod.get_template("minimal"))
    font, fontsdir, font_warning = _resolve_font(str(tpl.get("font", "Arial")))
    tpl["font"] = font
    header = build_ass_header(tpl)
    events: list[str] = []
    start = float(offset)
    end = start + float(duration)
    title_text = _safe(title)
    if title_text:
        events.append(f"Dialogue: 0,{_ass_ts(start)},{_ass_ts(end)},Titulo,,0,0,0,,{title_text}")
    hook_text = _safe(hook)
    if hook_text and hook_text != title_text:
        hook_end = min(end, start + max(2.5, min(5.0, duration * 0.18)))
        events.append(f"Dialogue: 0,{_ass_ts(start)},{_ass_ts(hook_end)},Gancho,,0,0,0,,{hook_text}")

    kw_set = {str(k).strip().lower() for k in (keywords or []) if str(k).strip()}
    em_map = {str(k).strip().lower(): str(v) for k, v in (emojis or {}).items() if str(k).strip() and str(v).strip()}
    hl_color = _ass_color(keyword_color or brand_color or tpl.get("secondary_color", "#FFD54A"), "00")
    primary_color = _ass_color(str(tpl.get("primary_color", "#FFFFFF")), "00")
    use_karaoke = bool(tpl.get("karaoke"))
    uppercase = bool(tpl.get("uppercase"))
    anim = str(tpl.get("animation", "none"))

    for cue in group_cues(words):
        cue_start, cue_end = cue[0]["start"] + start, cue[-1]["end"] + start
        if cue_end <= cue_start:
            continue
        total_cs = max(1, int(round((cue_end - cue_start) * 100)))
        durations = []
        for w in cue:
            d = max(1, int(round((float(w["end"]) - float(w["start"])) * 100)))
            durations.append(d)
        factor = total_cs / max(1, sum(durations))
        parts = []
        pop_prefix = r"{\fscx60\fscy60\t(0,120,\fscx100\fscy100)}" if anim == "pop" else ""
        for w, d in zip(cue, durations):
            token = str(w.get("text", ""))
            token_disp = token.upper() if uppercase else token
            safe_token = _safe(token_disp)
            norm = re.sub(r"[^\wáéíóúñüÁÉÍÓÚÑÜ]", "", token, flags=re.UNICODE).lower()
            is_kw = norm in kw_set
            emoji = em_map.get(norm, "") if is_kw else ""
            if emoji:
                safe_token = f"{safe_token} {_safe(emoji)}"
            if use_karaoke:
                centi = max(1, int(round(d * factor)))
                if is_kw:
                    parts.append(r"{\1c%s\kf%d}%s{\r} " % (hl_color, centi, safe_token))
                else:
                    parts.append(r"{\kf%d}%s " % (centi, safe_token))
            else:
                if is_kw:
                    parts.append(r"{\1c%s}%s{\1c%s} " % (hl_color, safe_token, primary_color))
                else:
                    parts.append(f"{safe_token} ")
        text = (pop_prefix + "".join(parts).strip()).strip()
        events.append(f"Dialogue: 1,{_ass_ts(cue_start)},{_ass_ts(cue_end)},Cap,,0,0,0,,{text}")

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")
    return {"fontsdir": fontsdir, "font_warning": font_warning, "template_id": tpl.get("id")}


def write_cover_ass(title: str, hook: str, path: str, duration: float = 2.0,
                    *, template: dict[str, Any] | None = None) -> None:
    """ASS de portada; respeta tipografía principal de la plantilla cuando aplica."""
    from . import templates as tpl_mod
    tpl = tpl_mod.normalize_template(template or tpl_mod.get_template("minimal"))
    font, _, _ = _resolve_font(str(tpl.get("font", "Arial Black")))
    primary = _ass_color(str(tpl.get("primary_color", "#FFFFFF")), "00")
    outline = _ass_color(str(tpl.get("outline_color", "#000000")), "00")
    hook_color = _ass_color(str(tpl.get("secondary_color", "#FFD54A")), "00")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Portada,{font},{max(48,int(tpl.get('font_size',74)) )},{primary},&H000000FF,{outline},&H90000000,-1,0,0,0,100,100,0,0,1,9,4,5,60,60,0,1
Style: PortadaHook,{font},44,{hook_color},&H000000FF,{outline},&H90000000,-1,0,0,0,100,100,0,0,1,7,3,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    text = _safe(title) or "MOMENTO VIRAL"
    events = [f"Dialogue: 0,{_ass_ts(0.0)},{_ass_ts(duration)},Portada,,0,0,0,,{text}"]
    hook_text = _safe(hook)
    if hook_text and hook_text != text:
        events.append(f"Dialogue: 1,{_ass_ts(0.2)},{_ass_ts(duration)},PortadaHook,,0,0,0,,{hook_text}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")
