# Guía de Desarrollo

## 🏗 Arquitectura

```
clipFLOW-main/
├── clipflow/              # Paquete principal
│   ├── app.py             # FastAPI app + routes
│   ├── config.py          # Paths, constants
│   ├── settings.py        # Configuración persistente (JSON + env vars)
│   ├── jobs.py            # Pipeline de clips + biblioteca
│   ├── media.py           # Descarga, análisis audio, render FFmpeg
│   ├── captions.py        # Whisper + SRT/ASS karaoke
│   ├── ai.py              # Ollama (títulos, hooks, semántica, keywords)
│   ├── reframe.py         # Detección caras + crop dinámico
│   ├── editor.py          # Editor Fase 3 (timeline, subtítulos, re-render)
│   ├── live.py            # Modo En vivo (buffer HLS, hype meter)
│   ├── queue.py           # Cola SQLite persistente
│   ├── templates.py       # Plantillas subtítulos
│   ├── audio_fx.py        # Denoise, silence trim, loudnorm, ducking
│   ├── brand.py           # Kit de marca (logo, intro, outro)
│   ├── projects.py        # Agrupación clips por origen
│   ├── export.py          # Export 1:1, 16:9
│   ├── translation.py     # Traducción SRT con Ollama
│   ├── gpu.py             # Detección GPU/NVENC/QSV/AMF
│   ├── logging_setup.py   # Logs rotativos
│   └── static/            # Frontend (HTML, JS, CSS)
├── tests/                 # pytest
├── docs/                  # Documentación
├── pyproject.toml         # Build config
├── installer.iss          # Inno Setup script
├── build_exe.py           # PyInstaller build
├── build_installer.py     # Inno Setup build
└── runtime_hook.py        # Cache paths para PyInstaller
```

---

## 🔄 Flujo principal: Crear clips

```
POST /api/make
    → jobs.start() → job_id
    → Thread _run(job):
        1. Descargar audio (yt-dlp) → media.download_audio()
        2. Curva volumen → media.loudness_curve()
        3. Candidatos heurísticos → media.find_candidates()
        4. Si Fase 1: Pre-transcripción Whisper tiny
        5. Si Fase 1: Puntuación semántica Ollama → ai.score_candidates_semantic()
        6. Merge candidatos + pesos → media.combine_candidate_scores()
        7. Snap a frases → media.snap_to_phrase_bounds()
        8. Descargar secciones video → media.download_section()
        9. Transcribir cada sección → captions.transcribe()
       10. Título/hook Ollama → ai.make_title()
       11. Render cada clip → media.render_clip() (FFmpeg + ASS + reframe)
       12. Guardar en biblioteca + SQLite queue
```

---

## 🧪 Tests

```bash
# Ejecutar todos
pytest

# Con coverage
pytest --cov=clipflow --cov-report=term-missing

# Solo tests de editor
pytest tests/test_editor.py -v

# Verbose
pytest -v --tb=short
```

---

## 📦 Build

```bash
# Portable EXE (onedir)
python build_exe.py

# Instalador Windows
python build_installer.py

# Verificar
./dist/ClipFlow/ClipFlow.exe --version
```

---

## 🔧 Añadir una Fase nueva

1. **Settings** (`settings.py`):
   ```python
   DEFAULTS = {
       "phase7": {"enabled": True, "opcion": "valor"}
   }
   ```

2. **API** (`app.py`):
   ```python
   class Phase7SettingsRequest(BaseModel): ...
   @app.get("/api/phase7/...") ...
   ```

3. **Frontend** (`static/app.js`):
   ```js
   function fillPhase7Settings(s) { ... }
   function phase7Payload() { ... }
   ```

4. **Módulo** (`clipflow/phase7.py`):
   ```python
   def procesar(...): ...
   ```

5. **Integración** en `jobs.py` o `media.py` según corresponda.

---

## 📝 Convenciones

| Tipo | Convención |
|------|------------|
| Archivos/módulos | `snake_case.py` |
| Clases | `PascalCase` |
| Funciones/variables | `snake_case` |
| Constantes | `UPPER_SNAKE_CASE` |
| Type hints | Obligatorios en funciones públicas |
| Docstrings | Google style |
| Imports | `from . import modulo` (relativos) |

---

## 🐛 Debug

```bash
# Logs
tail -f data/logs/clipflow.log

# API debug
curl http://127.0.0.1:8770/api/status | jq

# Job detail
curl http://127.0.0.1:8770/api/job/<job_id> | jq

# Whisper debug
python -c "from clipflow.captions import transcribe; print(transcribe('clip.mp4'))"
```

---

## 📦 Release

```bash
# 1. Actualizar versión
# pyproject.toml: version = "2.2.0"
# clipflow/__init__.py: __version__ = "2.2.0"

# 2. Commit + tag
git commit -am "Release v2.2.0"
git tag v2.2.0
git push origin master --tags

# GitHub Actions hace el resto automáticamente
```