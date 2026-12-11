"""Modo en vivo: graba un stream en buffer rodante y recorta momentos."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

from . import ai, captions, config, jobs, media, settings

_SESSIONS: dict[str, "LiveSession"] = {}
_LOCK = threading.RLock()

_RISA = re.compile(
    r"(ja){2,}|(je){2,}|(js){2,}|\bx+d+\b|kekw|lul|lmao|omegalul|😂|🤣|"
    r"\bclip\b|pendej|la cag|nmms|wtf", re.I
)
_VOTO = re.compile(r"^\W*(s+i+|n+o+|\d{1,3})\W*$", re.I)


def _peso(texto: str) -> float:
    if _RISA.search(texto or ""):
        return 2.0
    if _VOTO.match(texto or ""):
        return 0.25
    return 1.0


def sessions() -> list[dict[str, Any]]:
    with _LOCK:
        return [s.status() for s in _SESSIONS.values()]


def get(session_id: str) -> "LiveSession | None":
    with _LOCK:
        return _SESSIONS.get(session_id)


def remove_clip(clip_id: str) -> int:
    """Quita un clip eliminado de la lista de cualquier sesión en vivo."""
    count = 0
    with _LOCK:
        for s in _SESSIONS.values():
            before = len(s.clips)
            s.clips[:] = [c for c in s.clips if c.get("id") != clip_id]
            count += before - len(s.clips)
    return count


def update_clip(clip_id: str, *, title: str | None = None, hook: str | None = None) -> int:
    """Actualiza metadatos de clip en sesiones en vivo en memoria."""
    count = 0
    with _LOCK:
        for s in _SESSIONS.values():
            for c in s.clips:
                if c.get("id") == clip_id:
                    if title is not None:
                        c["title"] = title
                    if hook is not None:
                        c["hook"] = hook
                    count += 1
    return count


class LiveSession:
    def __init__(self, url: str, auto: bool = True, length: int = 90):
        config.ensure_dirs()
        self.id = uuid.uuid4().hex[:10]
        self.url = url
        self.auto = auto
        self.length = max(60, int(length or 90))
        self.dir = config.LIVE / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.proc: subprocess.Popen[bytes] | None = None
        self.fd: Any = None
        self.running = False
        self.cutting = False
        self.hype = 0
        self.level = "silencioso"
        self.events: list[dict[str, Any]] = []
        self.clips: list[dict[str, Any]] = []
        self.baseline: list[float] = []
        self.chat_events: deque[tuple[float, float]] = deque()
        # Chat messages detallados para análisis semántico IA
        self.chat_messages: deque[dict[str, Any]] = deque(maxlen=500)
        # Transcripción reciente para análisis semántico
        self.recent_transcription: deque[dict[str, Any]] = deque(maxlen=100)
        self.started = time.time()
        self.last_cut = 0.0
        self.ready = False
        self.error = ""
        self.threads: list[threading.Thread] = []
        self._log_fh: Any = None
        self._log_thread: threading.Thread | None = None

        # Historial de hype con timestamps para detección de subida relativa (últimos 30s)
        self._hype_history: deque[tuple[float, int]] = deque(maxlen=8)  # ~30s a 4s/sample

        # Control de reintentos y deduplicación de logs
        self._last_cut_failed_at: float = 0.0
        self._cut_retry_wait: float = 30.0  # segundos de espera tras fallo
        self._last_ignored_log_at: dict[str, float] = {}  # reason -> timestamp

        # Límite de cortes por hora
        self._corte_count: int = 0
        self._corte_window_start: float = time.time()

        # === NUEVAS: Garantía de clip cada 10 min y análisis semántico ===
        # Tiempo del último corte (para garantía de 10 min)
        self._last_ai_cut: float = time.time()
        # Tiempo del último análisis semántico
        self._last_semantic_analysis: float = 0.0
        # Intervalo de análisis semántico (cada 30 segundos)
        self._semantic_analysis_interval: float = 30.0
        # Intervalo mínimo garantizado de clip (10 minutos = 600 segundos)
        self._min_clip_interval: float = 600.0
        # Momentos detectados por IA pendientes de corte
        self._pending_ai_moments: list[dict[str, Any]] = []
        # Notificación de "no hubo momento" enviada
        self._no_moment_notified: bool = False

    _LOG_MAX_BYTES = 512 * 1024
    # El lector trunca el log antes de escribir cada trozo: el tamaño máximo
    # en disco queda en _LOG_TRIM_BYTES + _LOG_CHUNK (por debajo del tope).
    _LOG_TRIM_BYTES = 448 * 1024
    _LOG_CHUNK = 32 * 1024

    def _open_ffmpeg_log(self) -> Any:
        """Extremo de escritura de un pipe para el stderr de FFmpeg (Fase 2).

        `stderr=PIPE` sin lector se llenaba y bloqueaba a FFmpeg. Un archivo
        directo no se bloquea, pero FFmpeg conserva su propio offset y cada
        recorte lo volvía a estirar. Aquí siempre hay un hilo que drena el
        pipe y lleva la salida a `ffmpeg.log` truncándolo al pasar de
        `_LOG_MAX_BYTES`: el proceso nunca se bloquea y el log nunca crece.
        """
        try:
            old = getattr(self, "_log_fh", None)
            if old:
                try:
                    old.close()
                except Exception:
                    pass
                self._log_fh = None
            path = self.dir / "ffmpeg.log"
            if path.exists() and path.stat().st_size > self._LOG_MAX_BYTES:
                try:
                    with open(path, "r+b") as f:
                        f.truncate(0)
                except Exception:
                    pass
            r, w = os.pipe()
            self._log_fh = os.fdopen(w, "wb", buffering=0)
            reader = os.fdopen(r, "rb", buffering=0)
            self._log_thread = threading.Thread(
                target=self._drain_ffmpeg_log, args=(path, reader), daemon=True)
            self._log_thread.start()
            return self._log_fh
        except Exception:
            return subprocess.DEVNULL

    def _drain_ffmpeg_log(self, path: Path, reader: Any) -> None:
        """Drena el pipe de FFmpeg hacia ffmpeg.log sin bloquearle nunca.

        Es el único escritor del fichero, así que puede truncarlo para
        acotarlo; si el disco falla sigue drenando (descartando) para que
        FFmpeg nunca se quede sin consumidor.
        """
        try:
            while True:
                chunk = reader.read(self._LOG_CHUNK)
                if not chunk:
                    break
                try:
                    try:
                        out = open(path, "r+b")
                    except FileNotFoundError:
                        out = open(path, "w+b")
                    with out:
                        out.seek(0, 2)
                        if out.tell() > self._LOG_TRIM_BYTES:
                            out.seek(0)
                            out.truncate(0)
                        out.write(chunk)
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            try:
                reader.close()
            except Exception:
                pass

    def start(self) -> str:
        try:
            from streamlink import Streamlink

            sl = Streamlink()
            streams = sl.streams(self.url)
            if not streams:
                raise RuntimeError("El link no está en vivo o Streamlink no encontró el stream")
            stream = streams.get("best") or streams[next(iter(streams))]
            self.fd = stream.open()
        except Exception as exc:
            self.error = str(exc) or f"No se pudo abrir el stream ({type(exc).__name__})"
            raise RuntimeError(self.error) from exc

        playlist = self.dir / "index.m3u8"
        segments = self.dir / "seg_%06d.ts"
        # Re-codificamos el buffer para que el reproductor HLS del navegador
        # siempre reciba H.264/AAC, aunque el directo use otro códec.
        cmd = [
            config.ffmpeg(), "-y", "-loglevel", "error",
            "-fflags", "+genpts", "-i", "pipe:0",
            *config.video_codec_args(), "-c:a", "aac", "-b:a", "128k",
            "-f", "hls", "-hls_time", "6",
            "-hls_list_size", "40",
            "-hls_flags", "delete_segments+append_list+independent_segments",
            "-hls_segment_filename", str(segments), str(playlist),
        ]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL,
                                     stderr=self._open_ffmpeg_log())
        self.running = True
        self._thread(self._pump)
        self._thread(self._monitor)
        if "twitch.tv" in self.url:
            self._thread(self._chat)
        with _LOCK:
            _SESSIONS[self.id] = self
        self._event("Grabación iniciada")
        return self.id

    def _thread(self, target: Any) -> None:
        t = threading.Thread(target=target, daemon=True)
        self.threads.append(t)
        t.start()

    def _pump(self) -> None:
        try:
            while self.running and self.fd and self.proc and self.proc.stdin:
                chunk = self.fd.read(16384)
                if not chunk:
                    break
                self.proc.stdin.write(chunk)
        except Exception as exc:
            if self.running:
                self.error = str(exc)
                self._event(f"Error de entrada: {str(exc)[:120]}")
        finally:
            try:
                if self.proc and self.proc.stdin:
                    self.proc.stdin.close()
            except Exception:
                pass

    def _segments(self) -> list[Path]:
        return sorted(self.dir.glob("seg_*.ts"), key=lambda p: p.name)

    def _validate_stream_health(self) -> bool:
        """Valida que el stream tenga segmentos recientes y saludables."""
        try:
            segs = self._segments()
            if len(segs) < 3:
                return False
            
            # Verificar que los segmentos recientes tienen tamaño razonable
            recent = segs[-5:]  # Últimos 5 segmentos
            for seg in recent:
                size = seg.stat().st_size
                if size < 50000:  # < 50KB = segmento corrupto/vacío
                    return False
            
            # Verificar que el último segmento es reciente (< 30s)
            last_seg = segs[-1]
            mtime = last_seg.stat().st_mtime
            if time.time() - mtime > 30:
                return False
            
            return True
        except Exception:
            return False

    def _filter_healthy_segments(self, segs: list[Path]) -> list[Path]:
        """Filtra segmentos corruptos o muy pequeños."""
        healthy = []
        for seg in segs:
            try:
                size = seg.stat().st_size
                if size >= 50000:  # >= 50KB
                    # Verificar duración razonable
                    dur = media.probe_duration(seg) or 0
                    if 2.0 <= dur <= 15.0:  # Entre 2 y 15 segundos
                        healthy.append(seg)
            except Exception:
                continue
        return healthy

    def _measure(self) -> float:
        segs = self._segments()
        if not segs:
            return -60.0
        r = subprocess.run(
            [config.ffmpeg(), "-hide_banner", "-i", str(segs[-1]),
             "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )
        m = re.search(r"mean_volume:\s*([-\d.]+) dB", r.stderr)
        return float(m.group(1)) if m else -60.0

    def _chat_hype(self) -> float:
        """Bins de 10 s con 30 s de gracia (el chat reacciona tarde).
        Requiere 5 min de calentamiento; risas y «clip» pesan el doble."""
        now = time.time()
        while self.chat_events and now - self.chat_events[0][0] > 300:
            self.chat_events.popleft()
        if len(self.chat_events) < 30 or now - self.started < 300:
            return 0.0
        recent = sum(w for t, w in self.chat_events if 30 <= now - t <= 40)
        older = sum(w for t, w in self.chat_events if 40 < now - t <= 300)
        base = max(1.0, older / 26.0)
        return float(np.clip((recent / base - 1.6) / 3.0 * 100, 0, 100))

    def _run_semantic_analysis(self, now: float) -> list[dict[str, Any]]:
        """
        Ejecuta análisis semántico IA en chat y transcripción recientes.
        Detecta momentos virales: peleas, celos, momentos románticos, chat explosivo, etc.
        """
        # Solo ejecutar si ha pasado el intervalo y Ollama está disponible
        if now - self._last_semantic_analysis < self._semantic_analysis_interval:
            return []
        if not ai.available():
            return []
        
        try:
            # Obtener transcripción reciente del buffer (últimos 300s)
            # Nota: La transcripción se hace en `cut()`, así que usamos la guardada
            recent_trans = list(self.recent_transcription)
            
            momentos = ai.analyze_live_semantic(
                recent_chat_messages=list(self.chat_messages),
                recent_transcription=recent_trans,
                ventana_segundos=300,  # últimos 5 minutos
                min_score=60,
            )
            
            self._last_semantic_analysis = now
            
            # Filtrar momentos que ya pasaron o son muy cortos
            ahora = time.time()
            validos = []
            for m in momentos:
                fin_abs = m.get("fin_absoluto", 0)
                inicio_abs = m.get("inicio_absoluto", 0)
                if fin_abs > time.time() - 10 and fin_abs > inicio_abs + 10:  # al menos 10s y no muy viejo
                    validos.append(m)
            
            if validos:
                self._pending_ai_moments.extend(validos)
                # Mantener solo los últimos 10 momentos
                self._pending_ai_moments = sorted(
                    self._pending_ai_moments[-10:], 
                    key=lambda x: x["puntuacion"], 
                    reverse=True
                )
                self._event(f"IA detectó {len(validos)} momento(s) viral(es): " + 
                           ", ".join(f"{m['motivo']}({m['puntuacion']})" for m in validos[:3]))
            
            return validos
        except Exception as e:
            self._event(f"Error en análisis semántico IA: {e}")
            return []

    def _log_once(self, reason: str, now: float, interval: float = 30.0) -> bool:
        """Registra un mensaje solo si han pasado `interval` segundos desde el último."""
        last = self._last_ignored_log_at.get(reason, 0.0)
        if now - last >= interval:
            self._last_ignored_log_at[reason] = now
            return True
        return False

    def _monitor(self) -> None:
        while self.running:
            time.sleep(4)
            try:
                now = time.time()
                level = self._measure()
                if level > -55:
                    self.baseline.append(level)
                    del self.baseline[:-30]

                elapsed = now - self.started
                # Calibración: con menos de 6 muestras no hay base suficiente
                # y cualquier ruido parecía un «pico viral» (salta a 100 al instante).
                self.ready = elapsed >= 60 and len(self.baseline) >= 6

                # Obtener configuración de corte automático
                p5 = settings.phase5()
                auto_cut_threshold = p5.get("auto_cut_threshold", 55)
                auto_cut_relative_hype = p5.get("auto_cut_relative_hype", 30)
                auto_cut_min_interval = p5.get("auto_cut_min_interval", 90)
                auto_cut_max_per_hour = p5.get("auto_cut_max_per_hour", 20)

                if self.ready:
                    base = float(np.median(self.baseline[-15:]))
                    audio_hype = float(np.clip((level - base - 2.0) / 6.0 * 100, 0, 100))
                    hype = max(audio_hype, self._chat_hype())
                else:
                    hype = 0.0

                self.hype = int(hype)
                if not self.ready:
                    self.level = "calibrando"
                else:
                    self.level = ("pico viral" if hype >= 75 else
                                  "caliente" if hype >= 50 else
                                   "subiendo" if hype >= 25 else "tranquilo")

                # Actualizar historial de hype (timestamp, hype) para detección relativa
                if self.ready:
                    self._hype_history.append((now, self.hype))
                    # Limpiar entradas antiguas (>30s)
                    cutoff = now - 30.0
                    while self._hype_history and self._hype_history[0][0] < cutoff:
                        self._hype_history.popleft()

                # Detección de pico por subida relativa (últimos 30s reales)
                relative_spike = False
                if len(self._hype_history) >= 2:
                    # Mínimo de los últimos 30s (excluyendo el actual)
                    history_vals = [h for t, h in self._hype_history]
                    min_hype_30s = min(history_vals[:-1]) if len(history_vals) > 1 else history_vals[0]
                    if self.hype - min_hype_30s >= auto_cut_relative_hype:
                        relative_spike = True
                        self._event(
                            f"pico detectado por subida relativa (hype {self.hype}, "
                            f"subida {self.hype - min_hype_30s}, umbral relativo {auto_cut_relative_hype})"
                        )

                # Ventana de 1 hora para límite de cortes
                if now - self._corte_window_start >= 3600:
                    self._corte_count = 0
                    self._corte_window_start = now

                auto_cut = False
                cut_reason = ""
                cut_source = "audio_hype"
                if self.auto and self.ready:
                    min_interval_ok = (now - self.last_cut) >= auto_cut_min_interval

                    # Evitar reintento inmediato tras fallo
                    if now - self._last_cut_failed_at < self._cut_retry_wait:
                        min_interval_ok = False

                    # --- DEBUG: Log estado de auto-cut cada iteración ---
                    self._event(f"[DEBUG] monitor: ready={self.ready}, auto={self.auto}, hype={hype}, level={self.level}, "
                                f"elapsed={int(elapsed)}, last_cut={int(now-self.last_cut)}s, "
                                f"since_last_cut={int(now-self._last_ai_cut)}s, "
                                f"min_interval_ok={min_interval_ok}, "
                                f"pending_ai={len(self._pending_ai_moments)}, "
                                f"relative_spike={relative_spike}, "
                                f"hype>threshold={hype >= auto_cut_threshold}, "
                                f"force_10min={now - self._last_ai_cut >= self._min_clip_interval}")

                    # --- PRIORIDAD 1: Momentos detectados por IA semántica ---
                    ai_cut = False
                    if self._pending_ai_moments and min_interval_ok:
                        # Tomar el momento con mayor puntuación
                        best_moment = max(self._pending_ai_moments, key=lambda x: x["puntuacion"])
                        if best_moment["puntuacion"] >= 70:  # Umbral alto para IA
                            auto_cut = True
                            cut_source = "ai_semantic"
                            cut_reason = f"IA detectó: {best_moment['motivo']} ({best_moment['descripcion'][:50]}) - score {best_moment['puntuacion']}"
                            # Quitar este momento de pendientes
                            self._pending_ai_moments = [m for m in self._pending_ai_moments if m != best_moment]

                    # --- PRIORIDAD 2: Forzar clip por intervalo de 10 min ---
                    force_clip_due_to_interval = False
                    time_since_last_cut = now - self._last_ai_cut
                    force_clip = False
                    if time_since_last_cut >= self._min_clip_interval:
                        force_clip = True
                        if not self._no_moment_notified:
                            self._event(
                                f"⏰ Garantía 10 min: No hubo momento viral en {int(time_since_last_cut/60)} min. "
                                f"Forzando clip de los últimos {self.length}s."
                            )
                            self._no_moment_notified = True
                    
                    if force_clip and min_interval_ok:
                        auto_cut = True
                        cut_source = "forced_interval"
                        cut_reason = f"Garantía 10 min: forzando clip (último corte hace {int((now - self._last_ai_cut)/60)} min)"

                    # --- PRIORIDAD 3: Umbral absoluto de hype (audio) ---
                    elif hype >= auto_cut_threshold and min_interval_ok:
                        cut_source = "audio_hype"
                        cut_reason = f"pico detectado (hype {hype}, umbral {auto_cut_threshold})"
                        auto_cut = True
                    # Detección de pico por subida relativa (últimos 30s)
                    elif relative_spike and min_interval_ok:
                        cut_source = "relative_spike"
                        cut_reason = (
                            f"pico por subida relativa (hype {hype}, "
                            f"subida {self.hype - min_hype_30s}, umbral relativo {auto_cut_relative_hype})"
                        )
                        auto_cut = True

                    # --- DEBUG: Log decisión final ---
                    if auto_cut:
                        self._event(f"[DEBUG] AUTO-CUT DECIDIDO: source={cut_source}, reason={cut_reason[:80]}, "
                                    f"min_interval_ok={min_interval_ok}, duration={self.length}s")

                    if auto_cut:
                        # Verificar límite de clips por hora
                        if self._corte_count >= auto_cut_max_per_hour:
                            if self._log_once("max_per_hour", now):
                                self._event(
                                    f"límite de {auto_cut_max_per_hour} cortes/hora alcanzado, pico ignorado"
                                )
                        else:
                            # Verificar buffer disponible
                            segs = self._segments()
                            available_duration = sum(
                                media.probe_duration(p) or 6.0 for p in segs
                            )
                            requested_duration = min(float(self.length), available_duration)

                            if available_duration >= 60.0:
                                # Buffer corto: si está entre 60 y length+2, pedir disponible - 3 (mín 60)
                                if available_duration < self.length + 2:
                                    adjusted = max(60.0, available_duration - 3.0)
                                    if adjusted != requested_duration:
                                        self._event(
                                            f"buffer corto ({available_duration:.1f}s): "
                                            f"ajustando corte a {adjusted:.0f}s"
                                        )
                                    requested_duration = adjusted

                                if self.cut(int(requested_duration), auto=True):
                                    self.last_cut = now
                                    self._last_ai_cut = now  # Actualizar para garantía 10 min
                                    self._corte_count += 1
                                    self._event(f"corte automático [{cut_source}]: {cut_reason}")
                                else:
                                    self._last_cut_failed_at = now
                                    if self._log_once(f"cut_failed_{cut_reason}", now):
                                        self._event(
                                            f"pico ignorado: {cut_reason} (corte falló)"
                                        )
                            else:
                                if self._log_once("buffer_insuficiente", now):
                                    self._event(
                                        f"pico ignorado: {cut_reason} "
                                        f"(buffer insuficiente: {available_duration:.1f}s < 60 s, reintentará)"
                                    )
                    elif hype >= auto_cut_threshold and not min_interval_ok:
                        if self._log_once(f"intervalo_absoluto_{auto_cut_threshold}", now):
                            self._event(
                                f"pico ignorado: hype {hype} >= {auto_cut_threshold} "
                                f"pero intervalo mínimo no cumplido "
                                f"({now - self.last_cut:.0f}s < {auto_cut_min_interval}s)"
                            )
                    elif relative_spike and not min_interval_ok:
                        if self._log_once(f"intervalo_relativo_{auto_cut_relative_hype}", now):
                            self._event(
                                f"pico por subida relativa ignorado: "
                                f"intervalo mínimo no cumplido "
                                f"({now - self.last_cut:.0f}s < {auto_cut_min_interval}s)"
                            )
            except Exception as exc:
                self.error = str(exc)

    def _chat(self) -> None:
        channel = ""
        m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", self.url)
        if m:
            channel = m.group(1).lower()
        if not channel:
            return
        try:
            from websockets.sync.client import connect

            with connect("wss://irc-ws.chat.twitch.tv:443", open_timeout=15) as ws:
                ws.send("PASS anonymous\r\nNICK justinfan00001\r\n"
                        f"JOIN #{channel}\r\n")
                while self.running:
                    try:
                        msg = ws.recv(timeout=5)
                    except Exception:
                        continue
                    if msg and "PRIVMSG" in msg:
                        # Extraer username y mensaje
                        # Formato: :username!username@username.tmi.twitch.tv PRIVMSG #channel :message
                        parts = msg.split("PRIVMSG", 1)
                        if len(parts) < 2:
                            continue
                        user_part = parts[0].split("!", 1)[0].lstrip(":")
                        texto = parts[1].split(":", 1)[-1].strip()
                        now = time.time()
                        peso = _peso(texto)
                        # Guardar para hype tradicional
                        self.chat_events.append((now, peso))
                        # Guardar mensaje detallado para análisis semántico IA
                        self.chat_messages.append({
                            "timestamp": now,
                            "username": user_part,
                            "message": texto,
                            "weight": peso,
                        })
        except Exception:
            pass  # el chat es opcional; la detección por audio sigue funcionando

    def _event(self, text: str, **extra: Any) -> None:
        e = {"t": time.strftime("%H:%M:%S"), "msg": text, **extra}
        self.events.insert(0, e)
        del self.events[80:]

    def cut(self, seconds: int | None = None, auto: bool = False, title: str | None = None) -> str | None:
        """Corta un clip del buffer en vivo con timeouts agresivos y validación robusta."""
        if self.cutting or not self._segments():
            return None
        
        # Validación previa de salud del stream
        if not self._validate_stream_health():
            self._event("❌ Stream no saludable: segmentos corruptos o insuficientes")
            return None
        
        self.cutting = True
        seconds = max(60, int(seconds or self.length))  # los clips siempre pasan de 60 s
        work = config.TMP / f"live-{self.id}-{uuid.uuid4().hex[:6]}"
        work.mkdir(parents=True, exist_ok=True)
        
        # Circuit breaker: máximo 3 intentos fallidos consecutivos
        if not hasattr(self, '_consecutive_failures'):
            self._consecutive_failures = 0
        if self._consecutive_failures >= 3:
            self._event("❌ Circuit breaker: 3 fallos consecutivos, pausando auto-cut 5 min")
            time.sleep(300)
            self._consecutive_failures = 0
        
        try:
            segs = self._segments()
            if not segs:
                raise RuntimeError("No hay segmentos disponibles")
            
            # Validar salud de segmentos antes de procesar
            healthy_segs = self._filter_healthy_segments(segs)
            if not healthy_segs:
                raise RuntimeError("No hay segmentos saludables para cortar")
            
            chosen: list[Path] = []
            total = 0.0
            for p in reversed(healthy_segs):
                chosen.append(p)
                dur = media.probe_duration(p) or 6.0
                total += dur
                if total >= seconds + 3:
                    break
            if total < seconds + 2:
                raise RuntimeError(f"Buffer insuficiente ({int(total)}s < {seconds}s)")
            chosen.reverse()
            
            listfile = work / "list.txt"
            listfile.write_text("".join(f"file '{p.as_posix()}'\n" for p in chosen),
                                encoding="utf-8")
            merged = work / "merge.mp4"
            
            # Unir segmentos con timeout agresivo y validación
            try:
                r = media.run([
                    config.ffmpeg(), "-y", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(listfile),
                    "-c", "copy", "-avoid_negative_ts", "make_zero",
                    "-fflags", "+genpts",
                    str(merged)
                ], timeout=120)  # Timeout agresivo: 2 min
            except subprocess.TimeoutExpired:
                raise RuntimeError("Timeout uniendo segmentos (120s)")
            
            if not merged.exists() or merged.stat().st_size < 10000:
                raise RuntimeError(f"Merge fallido o archivo muy pequeño: {merged.stat().st_size if merged.exists() else 0} bytes")

            exact = work / "exact.mp4"
            
            # Recortar con timeout agresivo y re-encoding rápido
            try:
                media.run([
                    config.ffmpeg(), "-y", "-loglevel", "error",
                    "-sseof", f"-{seconds}", "-i", str(merged),
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",  # Más rápido
                    "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                    "-avoid_negative_ts", "make_zero",
                    "-fflags", "+genpts",
                    "-movflags", "+faststart",
                    str(exact)
                ], timeout=180)  # Timeout agresivo: 3 min
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"Timeout recortando video ({seconds}s, timeout 180s)")
            
            if not exact.exists() or exact.stat().st_size < 50000:
                raise RuntimeError(f"Recorte fallido o archivo muy pequeño: {exact.stat().st_size if exact.exists() else 0} bytes")

            clip_dir = config.CLIPS / f"live-{self.id}"
            clip_dir.mkdir(parents=True, exist_ok=True)
            n = len(self.clips) + 1
            
            # Transcripción con timeout
            try:
                words, _ = captions.transcribe(str(exact))
            except Exception as e:
                self._event(f"⚠️ Transcripción falló, continuando sin ella: {e}")
                words = []
            
            # Guardar transcripción para análisis semántico IA en vivo
            ahora = time.time()
            if words:
                self.recent_transcription.append({
                    "timestamp": ahora,
                    "words": words,
                })
                # Mantener solo últimos 100 segmentos
                while len(self.recent_transcription) > 100:
                    self.recent_transcription.popleft()
            
            info = ai.make_title(
                " ".join(w["text"] for w in words)[:1400] if words else "Clip en vivo",
                hint=self.url.split("/")[-1][:100],
            )
            custom = (title or "").strip()
            if custom:
                info["titulo"] = custom[:120]
            out = clip_dir / f"clip_{n:02d}.mp4"
            p2 = settings.phase2()
            mode = p2.get("mode_default", "auto") if p2.get("enabled", True) else "center"
            try:
                p4 = settings.phase4()
            except Exception:
                p4 = {}
            
            # Render con validación
            try:
                render_info = media.render_clip(
                    exact, info["titulo"], info["hook"], out,
                    work / "render", words=words, source=self.url, reframe_mode=mode,
                    phase4=p4,
                )
            except Exception as e:
                self._event(f"⚠️ Render falló, usando fallback simple: {e}")
                # Fallback: copiar exact como clip final
                import shutil
                shutil.copy2(exact, out)
                render_info = {"reframe_mode": "center", "detector_used": "none", "reframe_fallback": True, "reframe_reason": f"render_failed: {e}"}
            
            if not isinstance(render_info, dict):
                render_info = {"reframe_mode": mode, "detector_used": "none", "reframe_fallback": False, "reframe_reason": ""}
            
            # Verificar salida final
            if not out.exists() or out.stat().st_size < 50000:
                raise RuntimeError(f"Clip final inválido: {out.stat().st_size if out.exists() else 0} bytes")
            
            meta = {
                "id": f"live-{self.id}-{len(self.clips) + 1}",
                "job": f"live-{self.id}",
                "title": info["titulo"],
                "hook": info["hook"],
                "score": info["puntuacion"],
                "start": 0, "end": seconds, "duration": seconds + 2, "intro": 2,
                "source_start": 0.0, "source_end": float(seconds),
                "original_source_start": 0.0, "original_source_end": float(seconds),
                "source": self.url,
                "source_url": self.url,
                "file": str(out.relative_to(config.ROOT)).replace("\\", "/"),
                "thumb": str(out.with_suffix(".jpg").relative_to(config.ROOT)).replace("\\", "/"),
                "srt": str(out.with_suffix(".srt").relative_to(config.ROOT)).replace("\\", "/"),
                "created": time.time(),
                "live": True,
                "auto": auto,
                "reframe_mode": render_info.get("reframe_mode", mode),
                "detector_used": render_info.get("detector_used", "none"),
                "reframe_fallback": bool(render_info.get("reframe_fallback", False)),
                "reframe_reason": render_info.get("reframe_reason", ""),
                "versions": [],
                "phase4": render_info.get("phase4", {}),
                "phase4_warnings": render_info.get("warnings", []),
                "silence_trim": {"removed_seconds": render_info.get("silence_removed_seconds", 0.0), "plan": render_info.get("trim_plan")} if render_info.get("trim_plan") else {},
            }
            # Fase 3: en vivo, ventana fuente obligatoria (buffer se borra).
            # Se crea desde el buffer grabado con los tiempos del clip y margen;
            # NUNCA descargando del stream (eso arrancaba en el segundo 0).
            try:
                from . import editor as editor_mod
                win = editor_mod.ensure_source_window_from_buffer(
                    meta, merged, buffer_duration=total,
                )
                if win:
                    meta["source_window"] = {
                        "path": str(Path(win.get("path", "")).relative_to(config.ROOT)).replace("\\", "/") if win.get("path") else "",
                        "window_start": win.get("window_start"),
                        "window_end": win.get("window_end"),
                        "expires_at": win.get("expires_at"),
                        "from_buffer": True,
                    }
            except Exception:
                pass
            jobs.add_to_library(meta)
            self.clips.append(meta)
            # Actualizar timestamp del último corte (para garantía de 10 min)
            self._last_ai_cut = time.time()
            self._no_moment_notified = False  # Resetear notificación al hacer un corte
            self._event(f"Clip {n} listo · {info['titulo']}", clip=meta["file"], score=meta["score"])
            return meta["file"]
        except Exception as exc:
            self.error = str(exc)
            self._event(f"Error al recortar: {str(exc)[:160]}")
            return None
        finally:
            self.cutting = False
            shutil.rmtree(work, ignore_errors=True)

    def status(self) -> dict[str, Any]:
        segs = self._segments()
        buffered = int(sum(media.probe_duration(p) or 6.0 for p in segs))
        return {
            "id": self.id,
            "url": self.url,
            "running": self.running,
            "auto": self.auto,
            "length": self.length,
            "hype": self.hype,
            "level": self.level,
            "ready": self.ready,
            "elapsed": int(time.time() - self.started),
            "buffered": buffered,
            "events": self.events[:30],
            "clips": self.clips[:30],
            "error": self.error,
            "playlist": f"/live/{self.id}/index.m3u8",
            "last_ai_cut": self._last_ai_cut if self._last_ai_cut > 0 else None,
            "last_cut": self.last_cut if self.last_cut > 0 else None,
            "cutting": self.cutting,
            "pending_ai_moments": len(self._pending_ai_moments),
            "min_clip_interval": self._min_clip_interval,
            "no_moment_notified": self._no_moment_notified,
        }

    def stop(self) -> None:
        self.running = False
        try:
            if self.fd:
                self.fd.close()
        except Exception:
            pass
        try:
            if self.proc:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=10)
                except Exception:
                    self.proc.kill()
        except Exception:
            pass
        try:
            if self._log_fh:
                self._log_fh.close()
        except Exception:
            pass
        self._event("Grabación detenida")


def stop_all() -> None:
    with _LOCK:
        for s in list(_SESSIONS.values()):
            if s.running:
                s.stop()