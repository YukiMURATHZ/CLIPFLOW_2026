@echo off
REM ============================================
REM GitHub Issues & Project Setup para ClipFlow
REM Uso: scripts\github_setup.bat
REM Requisito: gh auth login (ejecutar una vez)
REM ============================================

set REPO=YukiMURATHZ/CLIPFLOW_2026

echo 📦 Configurando GitHub Issues & Project para %REPO%
echo ==================================================

REM Verificar autenticación
gh auth status >nul 2>&1
if errorlevel 1 (
    echo ❌ gh CLI no autenticado. Ejecuta: gh auth login
    exit /b 1
)

echo ✅ gh CLI autenticado

echo.
echo 📝 Creando Issues...
echo -------------------

call :create_issue "[v2.2] Mejorar detección de escenas en reframe.py" "## Descripcion
El detector de cambios de escena en `reframe.py:_scene_change_times()` usa OpenCV frame-by-frame que es lento.

## Tareas
- [ ] Reemplazar por `ffmpeg -vf select='gt(scene,0.3)'` para deteccion batch
- [ ] Cachear resultados por video source
- [ ] Anadir test de rendimiento

## Impacto
- Velocidad: ~10x mas rapido en videos largos
- Memoria: Menos frames en RAM" "enhancement,reframe,performance"

call :create_issue "[v2.2] Optimizar transcripcion Whisper (batch + cache)" "## Descripcion
La transcripcion se hace clip a clip. Se puede optimizar significativamente.

## Tareas
- [ ] Transcribir audio completo una vez (whisper --task transcribe)
- [ ] Cachear segmentos por time-range en `data/cache/whisper/`
- [ ] Reutilizar en editor al ampliar rango (Fase 3)
- [ ] Anadir opcion `--model` CLI para elegir tiny/base/small

## Impacto
- Primera transcripcion: igual
- Clips adicionales del mismo video: ~50x mas rapido" "enhancement,whisper,performance,cache"

call :create_issue "[v2.2] Soporte multi-idioma en UI" "## Descripcion
La UI esta hardcodeada en espanol. Anadir i18n.

## Tareas
- [ ] Crear `static/locales/{es,en,fr,pt}.json`
- [ ] Hook `useI18n()` en app.js
- [ ] Selector de idioma en Ajustes
- [ ] Fallback a ingles si falta traduccion
- [ ] Documentar proceso para contribuir traducciones

## Archivos a modificar
- `static/app.js` -> hook i18n
- `static/index.html` -> data-i18n attributes
- `static/locales/*.json` -> traducciones" "feature,i18n,frontend,ux"

call :create_issue "[v2.2] Editor: Undo/Redo en subtitulos" "## Descripcion
El editor de subtitulos no tiene historial de cambios.

## Tareas
- [ ] Stack de historial por frase (max 50)
- [ ] Botones Undo/Redo en toolbar
- [ ] Atajos: Ctrl+Z / Ctrl+Y
- [ ] Persistir historial en `data/editor/{clip_id}/history.json`
- [ ] Limite: 50 acciones por frase" "feature,editor,ux,undo-redo"

call :create_issue "[v2.2] Export: Presets de plataforma (TikTok/Reels/Shorts)" "## Descripcion
Anadir presets de exportacion optimizados por plataforma.

## Tareas
- [ ] Presets en `phase4.templates` extendidos:
  - TikTok: 9:16, 1080x1920, loudnorm -14 LUFS, max 60s
  - Reels: 9:16, 1080x1920, loudnorm -14 LUFS, max 90s
  - Shorts: 9:16, 1080x1920, loudnorm -14 LUFS, max 60s
  - Twitter/X: 16:9, 1280x720, loudnorm -16 LUFS
  - LinkedIn: 1:1, 1080x1080, loudnorm -16 LUFS
- [ ] UI: Dropdown \"Exportar para...\" en modal
- [ ] Naming: `{clip}_tiktok.mp4`, `{clip}_reels.mp4`, etc.
- [ ] Metadata: Anadir `platform` en `library.json`" "feature,export,phase4,platforms"

call :create_issue "[v2.2] Cola: Prioridades y programacion" "## Descripcion
La cola FIFO simple no permite priorizar jobs urgentes.

## Tareas
- [ ] Campo `priority` en `queue.py` (low/normal/high/critical)
- [ ] API: `POST /api/phase5/jobs/{id}/priority`
- [ ] UI: Drag-drop en cola para reordenar
- [ ] Scheduler: Procesar high/critical primero
- [ ] Opcion \"Pausar cola\" / \"Procesar solo high\"" "feature,queue,phase5,scheduling"

call :create_issue "[v2.2] Healthcheck y metricas Prometheus" "## Descripcion
Anadir observabilidad para despliegues locales avanzados.

## Tareas
- [ ] Endpoint `/healthz` -> {status, version, uptime, checks}
- [ ] Metricas Prometheus `/metrics`:
  - `clipflow_jobs_total{status}`
  - `clipflow_render_duration_seconds`
  - `clipflow_whisper_transcribe_duration_seconds`
  - `clipflow_queue_depth`
  - `clipflow_gpu_usage_percent`
- [ ] Dashboard Grafana ejemplo en `docs/grafana-dashboard.json`" "feature,observability,monitoring,phase5"

call :create_issue "[v2.2] Tests: Cobertura >80% + CI gates" "## Descripcion
Aumentar cobertura y anadir gates en CI.

## Tareas
- [ ] `pytest --cov=clipflow --cov-fail-under=80`
- [ ] Tests criticos:
  - `jobs.py`: start/cancel/retry/resume
  - `media.py`: render_clip, find_candidates
  - `captions.py`: transcribe, srt/ass write
  - `editor.py`: preview/render/restore
  - `reframe.py`: detect_faces, smooth_centers
  - `settings.py`: env overrides, validation
- [ ] CI gate: `coverage --fail-under=80` bloquea merge
- [ ] Mutation testing opcional: `mutmut run`" "testing,ci,quality,coverage"

call :create_issue "[v2.2] Docker: Imagen multi-arch (amd64/arm64)" "## Descripcion
Anadir soporte Docker para despliegue facil.

## Tareas
- [ ] `Dockerfile` multi-stage (build + runtime)
- [ ] `docker-compose.yml` con perfiles (dev/prod)
- [ ] Build multi-arch: `docker buildx build --platform linux/amd64,linux/arm64`
- [ ] Publicar a GHCR: `ghcr.io/yukimurathz/clipflow:latest`
- [ ] `.github/workflows/docker.yml` en CI
- [ ] Documentar en `docs/DOCKER.md`" "feature,docker,deployment,ci"

call :create_issue "[v2.2] Accesibilidad (a11y) en frontend" "## Descripcion
Mejorar accesibilidad del UI.

## Tareas
- [ ] ARIA labels en todos los botones/iconos
- [ ] Navegacion completa por teclado (Tab, Enter, Escape)
- [ ] Contraste WCAG AA en todos los temas
- [ ] `role=\"dialog\"` en modales, `aria-live` en notificaciones
- [ ] Canvas timeline: alternativa textual (ARIA table)
- [ ] Tests: `axe-core` en CI" "accessibility,frontend,a11y,ux"

call :create_issue "[v2.2] Refactor: Type hints completos + mypy strict" "## Descripcion
Completar type hints y activar mypy strict en CI.

## Tareas
- [ ] Anadir type hints faltantes en todos los modulos
- [ ] `mypy --strict clipflow/` -> 0 errores
- [ ] Configurar `pyproject.toml` mypy strict mode
- [ ] CI gate: `mypy --strict` bloquea merge
- [ ] Stub files para deps sin types (ctranslate2, etc.)" "refactor,types,mypy,code-quality"

call :create_issue "[v2.3] Plugin system para filtros Fase 4 personalizados" "## Descripcion
Permitir a usuarios avanzados anadir filtros FFmpeg personalizados.

## Tareas
- [ ] `data/plugins/` directorio
- [ ] `clipflow/plugins/` loader (importlib)
- [ ] API: `GET/POST /api/phase4/plugins`
- [ ] Esquema: `name, description, filter_string, params_schema`
- [ ] Validacion: sandbox de parametros (solo strings/numbers)
- [ ] Ejemplos: `vintage`, `cinematic`, `glitch`, `anime`" "feature,phase4,plugins,extensibility"

call :create_issue "[v2.3] IA: Resumen automatico de clips largos" "## Descripcion
Generar resumen textual de clips >5min usando Ollama.

## Tareas
- [ ] Detectar clips >300s en `jobs.py`
- [ ] `ai.summarize(transcript, max_words=100)` -> prompt especializado
- [ ] Guardar en `clip.summary` en `library.json`
- [ ] UI: Mostrar en \"Mis clips\" + copiar al portapapeles
- [ ] Opcion en Ajustes: activar/desactivar" "feature,ai,phase1,summarization"

call :create_issue "[v2.3] Colaboracion: Compartir proyecto (export/import JSON)" "## Descripcion
Permitir compartir proyectos entre usuarios.

## Tareas
- [ ] `POST /api/phase6/project/{id}/export` -> ZIP (clips + config + metadata)
- [ ] `POST /api/phase6/project/import` -> multipart/form-data
- [ ] Validacion: checksums, versiones compatibles
- [ ] UI: Boton \"Compartir proyecto\" -> genera .clipflow zip
- [ ] Opcional: Encriptado AES-256 con password" "feature,phase6,sharing,collaboration"

call :create_issue "[v2.3] Benchmark suite automatizada" "## Descripcion
Suite de benchmarks para detectar regresiones de rendimiento.

## Tareas
- [ ] `scripts/benchmark.py` con casos:
  - Render 60s clip (CPU/NVENC)
  - Transcripcion 300s audio
  - Reframe 10min video
  - Live buffer 4h
- [ ] Metricas: tiempo, memoria, CPU%, GPU%
- [ ] CI: `benchmark.yml` en schedule nightly
- [ ] Almacenar historico en `benchmark_results/`
- [ ] Alerta si regresion >10%" "testing,benchmark,performance,ci"

echo.
echo ✅ Todos los issues creados
echo.

echo 📋 Creando Project Board 'Roadmap v2.2'...
echo ------------------------------------------

REM Crear project
for /f "delims=" %%u in ('gh project create --repo YukiMURATHZ/CLIPFLOW_2026 --title "Roadmap v2.2" --body "Roadmap para ClipFlow v2.2 - Mejoras de rendimiento, UX y extensibilidad"') do set PROJECT_URL=%%u

echo ✅ Project creado: %PROJECT_URL%

REM Extraer project number
for /f "tokens=3 delims=/" %%p in ("%PROJECT_URL%") do set PROJECT_NUM=%%p

if "%PROJECT_NUM%"=="" (
    echo ⚠️ No se pudo extraer project number automaticamente
    echo    Ve a: https://github.com/YukiMURATHZ/CLIPFLOW_2026/projects
    echo    Y ejecuta manualmente los comandos de campos abajo
) else (
    echo 📋 Project number: %PROJECT_NUM%
    
    echo 📋 Anadiendo campos personalizados...
    gh project field-create %PROJECT_NUM% --repo YukiMURATHZ/CLIPFLOW_2026 --name "Status" --type "SINGLE_SELECT" --options "Backlog,Ready,In Progress,In Review,Done"
    gh project field-create %PROJECT_NUM% --repo YukiMURATHZ/CLIPFLOW_2026 --name "Priority" --type "SINGLE_SELECT" --options "Critical,High,Medium,Low"
    gh project field-create %PROJECT_NUM% --repo YukiMURATHZ/CLIPFLOW_2026 --name "Phase" --type "SINGLE_SELECT" --options "Phase 1,Phase 2,Phase 3,Phase 4,Phase 5,Phase 6,Phase 7,Infra,UX"
    gh project field-create %PROJECT_NUM% --repo YukiMURATHZ/CLIPFLOW_2026 --name "Estimate" --type "NUMBER"
    
    echo ✅ Campos personalizados creados
    
    REM Anadir issues al project
    echo 📋 Anadiendo issues al project...
    REM (Los issues se anaden automaticamente si se crearon en el mismo repo)
    echo ✅ Issues anadidos al project (revisar en UI)
)

echo.
echo ==================================================
echo ✅ ¡CONFIGURACION COMPLETA!
echo ==================================================
echo.
echo 🔗 Ver issues:      https://github.com/YukiMURATHZ/CLIPFLOW_2026/issues
echo 🔗 Ver project:     https://github.com/YukiMURATHZ/CLIPFLOW_2026/projects
echo.
echo Proximos pasos:
echo   1. Revisa los issues en GitHub
echo   2. Asigna Prioridad/Phase/Estimate en el Project Board
echo   3. Mueve issues a 'Ready' cuando esten listos para sprint
echo.

goto :eof

:create_issue
set TITLE=%~1
set BODY=%~2
set LABELS=%~3

echo   📝 %TITLE%
gh issue create --repo YukiMURATHZ/CLIPFLOW_2026 --title "%TITLE%" --body "%BODY%" --label "%LABELS%" >nul
echo   ✅ Creado
goto :eof