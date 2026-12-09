# Arquitectura Técnica

## 🎯 Visión general

ClipFlow es una aplicación **local-first** de recorte de video estilo Opus Clip. Procesa todo en la máquina del usuario: sin servidores, sin cuentas, sin tokens.

### Principios
- **Local-first**: Todo procesamiento en CPU/GPU local
- **Privacidad**: Sin telemetría, sin cuentas, sin cloud
- **Modularidad**: Fases independientes, activables/desactivables
- **Robustez**: Fallbacks gráciles si faltan dependencias
- **Persistencia**: SQLite + JSON, sin migraciones complejas

---

## 🧱 Módulos principales

### `app.py` - FastAPI Server
- **Rutas**: `/api/*` (REST), `/` (SPA), `/live/*` (HLS)
- **Middleware**: Validación Host (anti-DNS rebinding)
- **Eventos**: Startup (deps check, queue resume), Shutdown (live stop)

### `jobs.py` - Pipeline principal
- `start()` → `job_id` → Thread `_run()`
- Estados: `en_cola` → `procesando` → `listo`/`error`/`cancelado`
- Persistencia dual: JSON (`data/jobs/`) + SQLite (`queue.py`)
- Cancelación cooperativa via `_CANCELLED` set

### `media.py` - Procesamiento video/audio
- **Descarga**: yt-dlp (audio only + secciones)
- **Análisis**: `loudness_curve()` (FFmpeg → numpy RMS), `visual_activity()` (scene change)
- **Candidatos**: `find_candidates()` (picos + keywords)
- **Render**: `render_clip()` → FFmpeg complex filtergraph (ASS + reframe + Fase 4)

### `captions.py` - Whisper + Subtítulos
- `transcribe()` → faster-whisper (CPU/CUDA auto)
- `group_cues()` → frases por pausas/puntuación
- `write_srt()` / `write_ass()` → karaoke word-by-word
- `retime_phrase_words()` → re-timing proporcional al editar texto

### `ai.py` - Ollama Local
- `make_title()` → título + hook + puntuación
- `score_candidates_semantic()` → bloques con overlap → índices frase
- `extract_keywords()` / `suggest_emojis()` → Fase 4
- `translate_texts()` → Fase 6 (batches de 20)

### `reframe.py` - Reencuadre inteligente
- Detectores: MediaPipe → YuNet → Haar → centrado
- `sample_faces()` @ 5fps → `select_speaker_face()` (área + centro + voz + boca)
- `smooth_centers()` (moving_average/Kalman/EMA + dead_zone)
- `compute_crop_path()` → FFmpeg `crop=` expression
- Modo Streamer: facecam preset + split vertical

### `editor.py` - Editor Fase 3
- `get_editor_state()` → timeline, waveform, frases, límites
- `update_subtitles()` → re-timing proporcional + split/join
- `start_preview()` / `start_render()` → jobs async
- `_retranscribe_new_segments()` → solo tramo nuevo + merge inteligente
- `_atomic_replace()` → `os.replace` + retry Windows

### `live.py` - Modo En vivo
- `LiveSession` → streamlink → FFmpeg HLS buffer (4 min rolling)
- `hype meter` → volumen RMS + chat Twitch (WebSocket)
- Auto-cut: umbral absoluto + subida relativa (30s) + rate limit
- `cut()` → concat últimos segmentos HLS → render clip

---

## 🗄 Persistencia

| Archivo | Formato | Contenido |
|---------|---------|-----------|
| `data/config.json` | JSON | Settings (phases 1-6) |
| `data/library.json` | JSON | Biblioteca clips + metadatos |
| `data/jobs.sqlite3` | SQLite | Cola persistente (queue.py) |
| `data/jobs/*.json` | JSON | Jobs individuales (backup) |
| `data/templates.json` | JSON | Plantillas subtítulos usuario |
| `data/logs/clipflow.log` | Texto | Logs rotativos 2MB×5 |

---

## 🔌 APIs Principales

| Endpoint | Método | Descripción |
|----------|--------|-------------|
| `/api/status` | GET | Estado sistema (FFmpeg, Ollama, GPU, phases) |
| `/api/settings` | GET/PUT | Config completa |
| `/api/make` | POST | Crear job clips |
| `/api/job/{id}` | GET | Estado job |
| `/api/clips` | GET | Biblioteca |
| `/api/clips/{id}/editor` | GET | Estado editor |
| `/api/clips/{id}/preview\|render` | POST | Editor jobs |
| `/api/live/start\|stop\|clip` | POST | Control live |
| `/api/phase4/templates` | CRUD | Plantillas subtítulos |
| `/api/phase4/brand/*` | CRUD | Kit marca |
| `/api/phase5/jobs` | GET | Cola SQLite |
| `/api/phase6/export\|translate` | POST | Export/Traducir |

---

## 🔄 Flujo de datos: Render clip

```
media.render_clip()
    1. Probe source (ffprobe)
    2. Phase 4: Denoise (arnndn/afftdn) → temp denoised.mp4
    3. Phase 4: Silence trim (silencedetect + select/aselect) → trim_plan
    4. Remap words/subtitles a timeline post-trim
    5. Keywords/emojis (Ollama/local) → ASS style
    6. Reframe (reframe.py) → crop expression
    7. Phase 4: Zoom dinámico → crop path modificado
    8. Build filter_complex:
       - Video: reframe → subtitles (ASS) → progress bar → logo → scale 1080x1920
       - Audio: denoise → trim → music ducking → loudnorm (2-pass)
    9. Cover (2s) + Body → concat (intro/outro opcional)
    10. Atomic replace → final.mp4 + .srt (offset cover)
    11. Thumbnail + return metadata
```

---

## 🛡 Seguridad

- **Host validation**: Solo `127.0.0.1`, `localhost`, `::1`
- **Path traversal**: `ensure_within_data()` en uploads
- **No auth**: Diseñado para uso local, sin exposición de red
- **Subprocess**: Timeouts en todos los FFmpeg/yt-dlp calls
- **Temp cleanup**: `sweep_post_job()` + startup sweep

---

## 📊 Métricas clave

| Métrica | Valor típico |
|---------|--------------|
| Latencia API | <50ms |
| Render 60s clip (CPU) | 30-60s |
| Render 60s clip (NVENC) | 8-15s |
| Memoria base | ~150MB |
| Memoria render | +500-1000MB |
| Tamaño installer | ~186MB |
| Tamaño portable | ~376MB |