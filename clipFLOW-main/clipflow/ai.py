"""IA local a traves de Ollama. Sin claves, sin tokens, sin salida de datos."""

from __future__ import annotations

import json
import re
import time
from typing import Any

import requests

from . import config
from . import captions

SESSION = requests.Session()


def available() -> bool:
    try:
        r = SESSION.get(f"{config.OLLAMA_URL}/api/tags", timeout=3)
        return r.ok
    except Exception:
        return False


def models() -> list[str]:
    try:
        r = SESSION.get(f"{config.OLLAMA_URL}/api/tags", timeout=5)
        if not r.ok:
            return []
        return [m.get("name", "") for m in r.json().get("models", [])]
    except Exception:
        return []


def generate(prompt: str, system: str = "", timeout: int = 180, *, num_predict: int = 400, fmt: str | None = None) -> str:
    payload: dict[str, Any] = {
        "model": config.OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.3, "num_predict": max(64, int(num_predict))},
    }
    if system:
        payload["system"] = system
    if fmt:
        payload["format"] = fmt
    r = SESSION.post(f"{config.OLLAMA_URL}/api/generate", json=payload, timeout=timeout)
    r.raise_for_status()
    return r.json().get("response", "").strip()


def _parse_json(text: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I).strip()
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise ValueError("sin JSON")
    return json.loads(m.group(0))


def make_title(transcript: str, hint: str = "") -> dict[str, Any]:
    """Devuelve {'titulo', 'hook', 'puntuacion'} para un clip."""
    fallback = {
        "titulo": (transcript.strip().split(".")[0][:58] or "Momento destacado"),
        "hook": "",
        "puntuacion": 60,
    }
    if not available():
        return fallback
    system = (
        "Eres un editor de shorts para TikTok, Reels y YouTube Shorts. "
        "Respondes SOLO JSON válido, sin texto extra, en español neutro."
    )
    prompt = f"""Analiza este fragmento hablado y crea el empaquetado de un short vertical.

CONTEXTO: {hint[:300] or 'video general'}
TRANSCRIPCIÓN:
{transcript[:1400]}

Reglas:
- "titulo": máximo 52 caracteres, impacto, sin clickbait engañoso, español neutro, sin emojis.
- "hook": una frase de gancho de máximo 70 caracteres que se pueda poner arriba del video.
- "puntuacion": entero 0-99 que estime qué tan entretenido/autocontenido es el fragmento.

Devuelve exactamente: {{"titulo":"...","hook":"...","puntuacion":0}}"""
    try:
        data = _parse_json(generate(prompt, system))
        return {
            "titulo": str(data.get("titulo") or fallback["titulo"])[:60],
            "hook": str(data.get("hook") or "")[:75],
            "puntuacion": max(0, min(99, int(data.get("puntuacion", 60)))),
        }
    except Exception:
        return fallback


SEMANTIC_REASONS = {
    "gancho", "remate", "historia completa", "opinion fuerte", "momento gracioso",
}

# Razones extendidas para análisis en vivo (incluye momentos de alto engagement)
LIVE_SEMANTIC_REASONS = {
    "gancho", "remate", "historia completa", "opinion fuerte", "momento gracioso",
    "pelea", "discusion", "argumento", "conflicto", "gritos",
    "celos", "escena de celos", "reaccion de celos",
    "romantico", "momento romantico", "confesion", "beso", "declaracion",
    "sorpresa", "reaccion inesperada", "plot twist", "giro inesperado",
    "tension", "momento tenso", "suspenso", "cliffhanger",
    "chat explosivo", "chat activo", "muchos mensajes", "spam chat",
    "hype chat", "reaccion chat", "emotes spam",
    "momentazo", "clipworthy", "viral moment", "engagement alto",
}


def _normalize_reason(reason: Any) -> str:
    raw = str(reason or "").strip().lower()
    mapping = {
        "gancho": "gancho",
        "hook": "gancho",
        "remate": "remate",
        "punchline": "remate",
        "historia completa": "historia completa",
        "historia": "historia completa",
        "story": "historia completa",
        "opinion fuerte": "opinion fuerte",
        "opinión fuerte": "opinion fuerte",
        "opinion": "opinion fuerte",
        "momento gracioso": "momento gracioso",
        "gracioso": "momento gracioso",
        "humor": "momento gracioso",
    }
    for k, v in mapping.items():
        if k in raw:
            return v
    return "historia completa"


def _marked_text(chunk_words: list[dict[str, Any]], mark_every: float = 15.0) -> str:
    """Transcripción con marcas absolutas [1234s] para que la IA sitúe los momentos."""
    parts: list[str] = []
    next_mark = -1.0
    for w in chunk_words:
        st = float(w.get("start", 0.0))
        if st >= next_mark:
            parts.append(f"[{int(st)}s]")
            next_mark = st + mark_every
        tok = str(w.get("text", "")).strip()
        if tok:
            parts.append(tok)
    return " ".join(parts).strip()


def _chunk_words(words: list[dict[str, Any]], chunk_s: int, overlap_s: int) -> list[dict[str, Any]]:
    if not words:
        return []
    chunks: list[dict[str, Any]] = []
    t0 = float(words[0]["start"])
    t1 = float(words[-1]["end"])
    step = max(30, chunk_s - overlap_s)
    cur = t0
    idx = 0
    while cur < t1 and idx < 80:
        end = min(t1, cur + chunk_s)
        chunk_words = [w for w in words if float(w["end"]) >= cur and float(w["start"]) <= end]
        if chunk_words:
            text = " ".join(str(w.get("text", "")).strip() for w in chunk_words).strip()
            if text:
                chunks.append({
                    "start": float(chunk_words[0]["start"]),
                    "end": float(chunk_words[-1]["end"]),
                    "text": _marked_text(chunk_words)[:5000],
                })
        if end >= t1:
            break
        cur += step
        idx += 1
    return chunks


def score_candidates_semantic(
    words: list[dict[str, Any]],
    *,
    min_len: int,
    max_len: int,
    count: int,
    chunk_seconds: int = 180,
    overlap_seconds: int = 25,
    max_retries: int = 1,
) -> list[dict[str, Any]]:
    """Pide a Ollama candidatos semánticos por ÍNDICE DE FRASE (no segundos).

    Envía las frases numeradas y el modelo devuelve los índices de frase
    inicial y final, puntuación y motivo. El código calcula los tiempos
    reales a partir de los tiempos de las frases, ajustando la duración
    entre min_len y max_len sin cortar frases.

    Devuelve [] si Ollama no está disponible o no devuelve candidatos válidos.
    """
    if not words or not available():
        return []

    # Agrupar palabras en frases usando pausas naturales
    cues = captions.group_cues(words, max_words=12, max_chars=80, max_gap=0.8, max_dur=8.0)
    if not cues:
        return []

    # Construir lista de frases numeradas con sus tiempos reales
    phrases: list[dict[str, Any]] = []
    for i, cue in enumerate(cues, 1):
        text = " ".join(str(w.get("text", "")).strip() for w in cue).strip()
        if text:
            phrases.append({
                "index": i,
                "start": float(cue[0]["start"]),
                "end": float(cue[-1]["end"]),
                "text": text,
            })

    if not phrases:
        return []

    # Si hay muchas frases, dividir en chunks para no saturar el prompt
    wanted = max(3, min(8, count + 2))
    all_candidates: list[dict[str, Any]] = []

    system = (
        "Eres un editor experto en shorts virales. "
        "Respondes SOLO JSON válido en una única línea, sin markdown, sin explicaciones."
    )

    # Procesar en chunks de frases si es necesario
    chunk_size = max(1, len(phrases) // max(1, (len(phrases) + 40 - 1) // 40)) or len(phrases)
    for ci in range(0, len(phrases), chunk_size):
        chunk_phrases = phrases[ci:ci + chunk_size]
        if not chunk_phrases:
            continue

        # Texto con frases numeradas (índice 1-based dentro del chunk completo)
        numbered = "\n".join(
            f"{p['index']}. {p['text']}" for p in chunk_phrases
        )

        prompt = f"""Analiza estas frases numeradas con sus tiempos de inicio y fin.
Selecciona los mejores momentos para clips verticales.

FRASES:
{numbered}

Devuelve SOLO JSON con esta forma exacta, en una sola línea:
{{"candidatos":[{{"inicio":2,"fin":5,"puntuacion":88,"motivo":"gancho"}}]}}

Reglas:
- "inicio" y "fin": ÍNDICES de frase (1-based, del 1 al {len(phrases)}), NO segundos.
- 1 <= inicio <= fin <= {len(phrases)}.
- El clip debe medir entre {min_len} y {max_len} segundos calculando
  fin - inicio sobre los tiempos reales de las frases.
- "puntuacion": entero 0-100.
- "motivo": uno de ["gancho","remate","historia completa","opinion fuerte","momento gracioso"].
- Máximo {wanted} candidatos, ordenados por puntuación descendente.
- No repitas rangos de frase entre candidatos diferentes.
- No inventes frases que no estén en la lista.
"""
        parsed = None
        last_error = "sin respuesta"
        for attempt in range(max_retries + 1):
            try:
                raw = generate(
                    prompt if attempt == 0 else prompt + f"\n\nRespuesta anterior inválida ({last_error}). Responde SOLO el JSON.",
                    system,
                    timeout=180,
                    num_predict=1024,
                    fmt="json",
                )
                data = _parse_json(raw)
                cands = data.get("candidatos")
                if not isinstance(cands, list):
                    raise ValueError("falta candidatos[]")
                parsed = cands
                break
            except Exception as exc:
                last_error = str(exc)[:120]

        if not parsed:
            continue

        for c in parsed:
            if not isinstance(c, dict):
                continue
            try:
                fi = int(c.get("inicio"))
                ff = int(c.get("fin"))
                score = int(float(c.get("puntuacion", 0)))
            except Exception:
                continue
            if fi < 1 or ff > len(phrases) or fi > ff:
                continue
            start_t = phrases[fi - 1]["start"]
            end_t = phrases[ff - 1]["end"]
            dur = end_t - start_t
            if dur > max_len * 1.3:
                continue
            # Si la duración es menor que el umbral de rechazo (min_len * 0.7),
            # intentar ampliar con frases adyacentes hasta alcanzar min_len
            if dur < min_len * 0.7:
                # Ampliar hacia atrás (frase anterior)
                while dur < min_len and fi > 1:
                    fi -= 1
                    start_t = phrases[fi - 1]["start"]
                    dur = end_t - start_t
                    if dur > max_len:
                        fi += 1  # Revertir si se pasa de max_len
                        start_t = phrases[fi - 1]["start"]
                        dur = end_t - start_t
                        break
                # Si aún no llega, ampliar hacia adelante (frase siguiente)
                while dur < min_len and ff < len(phrases):
                    ff += 1
                    end_t = phrases[ff - 1]["end"]
                    dur = end_t - start_t
                    if dur > max_len:
                        ff -= 1  # Revertir si se pasa de max_len
                        end_t = phrases[ff - 1]["end"]
                        dur = end_t - start_t
                        break
            if dur < min_len * 0.7 or dur > max_len * 1.3:
                continue
            start_t = round(start_t, 2)
            end_t = round(end_t, 2)
            reason = _normalize_reason(c.get("motivo"))
            all_candidates.append({
                "start": start_t,
                "end": end_t,
                "semantic_score": max(0, min(100, score)),
                "reason": reason,
                "source": "semantic",
                "_phrase_start": fi,
                "_phrase_end": ff,
            })

    all_candidates.sort(key=lambda x: x["semantic_score"], reverse=True)
    deduped: list[dict[str, Any]] = []
    for c in all_candidates:
        overlap = False
        for k in deduped:
            inter = min(k["end"], c["end"]) - max(k["start"], c["start"])
            if inter > 0.45 * min(k["end"] - k["start"], c["end"] - c["start"]):
                overlap = True
                break
        if not overlap:
            deduped.append(c)
        if len(deduped) >= max(8, count * 2):
            break
    return deduped


# ---------------- Live Semantic Analysis (para auto-cut en vivo) ----------------

LIVE_ANALYSIS_PROMPT = """Eres un detector de momentos virales para streams en vivo.
Analiza los mensajes recientes del chat y/o transcripción reciente.
Identifica momentos que generen CLIPS VIRABLES: peleas, celos, momentos románticos, sorpresas, chat explosivo, momentos tensos, momentos graciosos, revelaciones, confessiones, etc.

Devuelve SOLO JSON válido en una línea:
{"momentos":[{"inicio_relativo":30,"fin_relativo":90,"puntuacion":85,"motivo":"pelea","descripcion":"Discusión acalorada entre streamers"},{"inicio_relativo":120,"fin_relativo":180,"puntuacion":70,"motivo":"celos","descripcion":"Reacción de celos al ver a otro streamer"}]}

Reglas:
- "inicio_relativo" y "fin_relativo": SEGUNDOS RELATIVOS AL INICIO DEL VENTANA ANALIZADA (0 = ahora - ventana_segundos)
- Ventana analizada: últimos {ventana_segundos} segundos
- "puntuacion": 0-100 (probabilidad de ser clip viral)
- "motivo": uno de {motivos_permitidos}
- "descripcion": breve descripción del momento (máx 100 chars)
- Solo momentos con puntuacion >= 60
- Máximo 5 momentos
- Si no hay momentos claros, devuelve {"momentos":[]}"""


def analyze_live_semantic(
    recent_chat_messages: list[dict[str, Any]],
    recent_transcription: list[dict[str, Any]],
    ventana_segundos: int = 300,  # 5 minutos de contexto
    min_score: int = 60,
) -> list[dict[str, Any]]:
    """
    Analiza chat reciente y transcripción para detectar momentos virales en vivo.
    
    Args:
        recent_chat_messages: Lista de {"timestamp": float, "username": str, "message": str, "weight": float}
        recent_transcription: Lista de {"start": float, "end": float, "text": str} (últimos 300s)
        ventana_segundos: Ventana de análisis en segundos (default 300 = 5 min)
        min_score: Puntuación mínima para considerar momento viral (default 60)
    
    Returns:
        Lista de momentos detectados con inicio_relativo, fin_relativo, puntuacion, motivo, descripcion
    """
    if not available():
        return []
    
    if not recent_chat_messages and not recent_transcription:
        return []
    
    # Preparar contexto para el prompt
    ahora = time.time()
    inicio_ventana = ahora - ventana_segundos
    
    # Filtrar chat reciente
    chat_reciente = [
        msg for msg in recent_chat_messages
        if msg.get("timestamp", 0) >= inicio_ventana
    ][-100:]  # últimos 100 mensajes
    
    # Filtrar transcripción reciente
    trans_reciente = [
        seg for seg in recent_transcription
        if seg.get("end", 0) >= inicio_ventana
    ][-50:]  # últimos 50 segmentos
    
    # Construir texto de chat
    chat_text = ""
    if chat_reciente:
        chat_lines = []
        for msg in chat_reciente:
            ts = msg.get("timestamp", 0)
            rel_ts = max(0, int(ahora - ts))
            user = msg.get("username", "anon")
            text = msg.get("message", "")[:200]
            weight = msg.get("weight", 1.0)
            chat_lines.append(f"[{rel_ts}s] {user} (w:{weight:.1f}): {text}")
        chat_text = "\n".join(chat_lines[-50:])  # últimos 50
    
    # Construir texto de transcripción
    trans_text = ""
    if trans_reciente:
        trans_lines = []
        for seg in trans_reciente:
            st = seg.get("start", 0)
            rel_st = max(0, int(ahora - st))
            text = seg.get("text", "")[:200]
            trans_lines.append(f"[{rel_st}s] {text}")
        trans_text = "\n".join(trans_lines[-30:])  # últimos 30
    
    if not chat_text and not trans_text:
        return []
    
    motivos_str = ", ".join(sorted(LIVE_SEMANTIC_REASONS))
    
    prompt = f"""Analiza esta actividad de stream en vivo de los últimos {ventana_segundos} segundos.

CHAT RECIENTE (timestamp relativo = segundos atrás):
{chat_text if chat_text else "(sin chat reciente)"}

TRANSCRIPCIÓN RECIENTE (timestamp relativo = segundos atrás):
{trans_text if trans_text else "(sin transcripción reciente)"}

{LIVE_ANALYSIS_PROMPT.format(
    ventana_segundos=ventana_segundos,
    motivos_permitidos=motivos_str
)}"""
    
    try:
        system = "Eres un detector de momentos virales para streams. Respondes SOLO JSON válido."
        raw = generate(prompt, system, timeout=45, num_predict=800, fmt="json")
        data = _parse_json(raw)
        
        momentos = data.get("momentos") if isinstance(data, dict) else None
        if not isinstance(momentos, list):
            return []
        
        # Validar y filtrar
        resultados = []
        for m in momentos:
            if not isinstance(m, dict):
                continue
            try:
                inicio = float(m.get("inicio_relativo", 0))
                fin = float(m.get("fin_relativo", 0))
                score = int(float(m.get("puntuacion", 0)))
                motivo = str(m.get("motivo", "")).strip().lower()
                desc = str(m.get("descripcion", "")).strip()[:100]
                
                if fin <= inicio:
                    continue
                if score < min_score:
                    continue
                if motivo not in LIVE_SEMANTIC_REASONS:
                    # Mapear a razón válida más cercana
                    motivo = _normalize_live_reason(motivo)
                
                # Convertir a timestamps absolutos
                inicio_abs = ahora - (ventana_segundos - inicio)
                fin_abs = ahora - (ventana_segundos - fin)
                
                resultados.append({
                    "inicio_absoluto": inicio_abs,
                    "fin_absoluto": fin_abs,
                    "inicio_relativo": inicio,
                    "fin_relativo": fin,
                    "puntuacion": score,
                    "motivo": motivo,
                    "descripcion": desc,
                })
            except (ValueError, TypeError, KeyError):
                continue
        
        # Ordenar por puntuación descendente
        resultados.sort(key=lambda x: x["puntuacion"], reverse=True)
        return resultados[:5]
        
    except Exception as e:
        return []


def _normalize_live_reason(reason: str) -> str:
    """Normaliza razón de live a una válida."""
    raw = str(reason or "").strip().lower()
    mapping = {
        "pelea": "pelea", "discusion": "pelea", "argumento": "pelea", "conflicto": "pelea", "gritos": "pelea",
        "celos": "celos", "escena de celos": "celos", "reaccion de celos": "celos",
        "romantico": "romantico", "momento romantico": "romantico", "confesion": "romantico", "beso": "romantico", "declaracion": "romantico",
        "sorpresa": "sorpresa", "reaccion inesperada": "sorpresa", "plot twist": "sorpresa", "giro inesperado": "sorpresa",
        "tension": "tension", "momento tenso": "tension", "suspenso": "tension", "cliffhanger": "tension",
        "chat explosivo": "chat explosivo", "chat activo": "chat explosivo", "muchos mensajes": "chat explosivo", "spam chat": "chat explosivo",
        "hype chat": "chat explosivo", "reaccion chat": "chat explosivo", "emotes spam": "chat explosivo",
        "momentazo": "momentazo", "clipworthy": "momentazo", "viral moment": "momentazo", "engagement alto": "momentazo",
        "momento gracioso": "momento gracioso", "gracioso": "momento gracioso", "humor": "momento gracioso",
        "gancho": "gancho", "remate": "remate", "historia completa": "historia completa", "opinion fuerte": "opinion fuerte",
    }
    for k, v in mapping.items():
        if k in raw:
            return v
    return "momentazo"


# ---------------- Fase 4: keywords/emojis local-safe ----------------

_SAFE_EMOJI_MAP = {
    "gol": "⚽", "futbol": "⚽", "fútbol": "⚽", "risa": "😂", "gracioso": "😂", "lol": "🤣",
    "wow": "😮", "increible": "😱", "increíble": "😱", "brutal": "💪", "epico": "🤯", "épico": "🤯",
    "gana": "🏆", "ganar": "🏆", "victoria": "🏆", "campeon": "🏆", "campeón": "🏆",
    "dinero": "💰", "miedo": "😰", "susto": "👻", "triste": "😢", "llorar": "😭",
    "amor": "😍", "corazon": "💖", "corazón": "💖", "enojo": "😠", "furia": "🤬",
    "rapido": "⚡", "rápido": "⚡", "juego": "🎮", "gaming": "🎮", "musica": "🎵", "música": "🎵",
    "nuevo": "✨", "record": "🎖", "récord": "🎖", "policia": "🚔", "policía": "🚔",
}

_STOPWORDS = set("""
a al algo ante asi así aun aunque con contra como cual cuando de del desde donde el ella ellos en entre era eres es esa ese eso esta este esto fue fui ha hacia hay la las le les lo los mas más me mi mis muy nada ni no nos o para pero por que qué se ser si sí sin sobre su sus te ti tu tus un una uno unos unas y ya yo
""".split())


def _normalize_word(w: str) -> str:
    w = str(w or "").strip().lower()
    w = re.sub(r"[^\wáéíóúñü]", "", w, flags=re.UNICODE)
    return w


def extract_keywords(text: str, *, max_keywords: int = 8) -> list[str]:
    """Extrae keywords localmente; usa Ollama si disponible, con fallback seguro."""
    text = str(text or "").strip()
    if not text:
        return []
    max_keywords = max(1, min(20, int(max_keywords)))
    # Try Ollama for better semantic keywords
    if available():
        system = "Respondes SOLO JSON válido. Extrae palabras clave relevantes de un clip corto."
        prompt = f"""Texto: {text[:1200]}
Devuelve JSON exacto: {{"keywords":["..."]}}
Reglas: 1-3 palabras por frase relevante, máximo {max_keywords} keywords totales, solo palabras presentes o muy relacionadas, sin hashtags, sin emojis."""
        try:
            data = _parse_json(generate(prompt, system, timeout=60))
            kws = data.get("keywords") if isinstance(data, dict) else None
            out = []
            for k in kws or []:
                n = _normalize_word(k)
                if n and n not in _STOPWORDS and len(n) > 2:
                    out.append(n)
            # dedupe preserve order
            seen = set(); res = []
            for k in out:
                if k not in seen:
                    seen.add(k); res.append(k)
                if len(res) >= max_keywords:
                    break
            if res:
                return res
        except Exception:
            pass
    # Fallback: frequency from text
    words = [_normalize_word(w) for w in re.findall(r"[\wáéíóúñüÁÉÍÓÚÑÜ]+", text, flags=re.UNICODE)]
    freq: dict[str, int] = {}
    for w in words:
        if not w or w in _STOPWORDS or len(w) < 4:
            continue
        freq[w] = freq.get(w, 0) + 1
    ranked = sorted(freq.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    return [k for k, _ in ranked[:max_keywords]]


def suggest_emojis(keywords: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k in keywords or []:
        n = _normalize_word(k)
        if not n:
            continue
        if n in _SAFE_EMOJI_MAP:
            out[n] = _SAFE_EMOJI_MAP[n]
            continue
        # simple contains mapping
        for key, emo in _SAFE_EMOJI_MAP.items():
            if key in n or n in key:
                out[n] = emo
                break
    # only safe values
    return {k: v for k, v in out.items() if isinstance(v, str) and len(v) <= 4}


# ---------------- Fase 6: traducción local con Ollama ----------------

_LANG_NAMES = {
    "es": "español", "en": "inglés", "fr": "francés",
    "de": "alemán", "it": "italiano", "pt": "portugués",
}

# Frases por petición de traducción (lotes; sin límite total de frases)
_TRANSLATE_BATCH = 20


def translate_texts(texts: list[str], *, source_lang: str = "es", target_lang: str = "en") -> tuple[list[str], str]:
    """Traduce frases con Ollama local por lotes. Devuelve (textos, aviso).

    Sin límite de frases: se envían lotes de `_TRANSLATE_BATCH` con `num_predict`
    suficiente para el lote completo. Si Ollama no está disponible o un lote
    responde mal, ese lote conserva los textos originales y el aviso se acumula;
    nunca lanza excepciones hacia la interfaz.
    """
    clean = [str(t or "").strip() for t in texts or []]
    if not clean:
        return [], ""
    src = _LANG_NAMES.get(str(source_lang or "es").strip().lower()[:2], "español")
    tgt = _LANG_NAMES.get(str(target_lang or "en").strip().lower()[:2], "inglés")
    if src == tgt:
        return clean, ""
    if not available():
        return clean, "Ollama no está disponible; la traducción se omitió."
    system = "Eres un traductor local. Respondes SOLO JSON válido, sin markdown ni explicaciones."

    out: list[str] = []
    avisos: list[str] = []
    for i in range(0, len(clean), _TRANSLATE_BATCH):
        batch = clean[i:i + _TRANSLATE_BATCH]
        n = i // _TRANSLATE_BATCH + 1
        prompt = f"""Traduce estas frases de {src} a {tgt}, manteniendo el tono y la longitud aproximada.
Devuelve JSON exacto con la forma {{"frases":["...","..."]}} y el mismo número de elementos ({len(batch)}).

FRASES:
{json.dumps(batch, ensure_ascii=False)}
"""
        items: Any = None
        for attempt in (1, 2):  # un reintento: Ollama a veces responde sin JSON
            try:
                # num_predict holgado: ~48 tokens por frase + reserva de formato JSON.
                data = _parse_json(generate(prompt, system, timeout=300,
                                            num_predict=128 + 48 * len(batch)))
                cand = data.get("frases") if isinstance(data, dict) else None
                if isinstance(cand, list) and len(cand) == len(batch):
                    items = cand
                    break
            except Exception:
                continue
        if items is None:
            avisos.append(f"Lote {n}: no se pudo traducir; se conservó el original.")
            out.extend(batch)
            continue
        out.extend([str(x).strip() if str(x).strip() else batch[j]
                    for j, x in enumerate(items)])
    if len(out) != len(clean):
        # red de seguridad: nunca devolver menos textos que los recibidos
        out = (out + clean)[:len(clean)]
    return out, " ".join(avisos)
