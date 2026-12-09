#!/bin/bash
# ============================================
# GitHub Issues & Project Setup para ClipFlow
# Uso: bash scripts/github_setup.sh
# Requisito: gh auth login (ejecutar una vez)
# ============================================

set -e

REPO="YukiMURATHZ/CLIPFLOW_2026"

echo "📦 Configurando GitHub Issues & Project para $REPO"
echo "=================================================="

# Verificar autenticación
if ! gh auth status >/dev/null 2>&1; then
    echo "❌ gh CLI no autenticado. Ejecuta: gh auth login"
    exit 1
fi

echo "✅ gh CLI autenticado"

# ============================================
# CREAR ISSUES
# ============================================

echo ""
echo "📝 Creando Issues..."
echo "-------------------"

create_issue() {
    local title="$1"
    local body="$2"
    local labels="$3"
    
    echo "  📝 $title"
    gh issue create \
        --repo "$REPO" \
        --title "$title" \
        --body "$body" \
        --label "$labels" \
        >/dev/null
    echo "  ✅ Creado"
}

# Issue 1: Refactor reframe.py scene detection
create_issue \
"[v2.2] Mejorar detección de escenas en reframe.py" \
"## Descripción
El detector de cambios de escena en \`reframe.py:_scene_change_times()\` usa OpenCV frame-by-frame que es lento.

## Tareas
- [ ] Reemplazar por \`ffmpeg -vf select='gt(scene,0.3)'\` para detección batch
- [ ] Cachear resultados por video source
- [ ] Añadir test de rendimiento

## Impacto
- Velocidad: ~10x más rápido en videos largos
- Memoria: Menos frames en RAM" \
"enhancement,reframe,performance"

# Issue 2: Whisper batch + cache
create_issue \
"[v2.2] Optimizar transcripción Whisper (batch + cache)" \
"## Descripción
La transcripción se hace clip a clip. Se puede optimizar significativamente.

## Tareas
- [ ] Transcribir audio completo una vez (whisper --task transcribe)
- [ ] Cachear segmentos por time-range en \`data/cache/whisper/\`
- [ ] Reutilizar en editor al ampliar rango (Fase 3)
- [ ] Añadir opción \`--model\` CLI para elegir tiny/base/small

## Impacto
- Primera transcripción: igual
- Clips adicionales del mismo video: ~50x más rápido" \
"enhancement,whisper,performance,cache"

# Issue 3: i18n
create_issue \
"[v2.2] Soporte multi-idioma en UI" \
"## Descripción
La UI está hardcodeada en español. Añadir i18n.

## Tareas
- [ ] Crear \`static/locales/{es,en,fr,pt}.json\`
- [ ] Hook \`useI18n()\` en app.js
- [ ] Selector de idioma en Ajustes
- [ ] Fallback a inglés si falta traducción
- [ ] Documentar proceso para contribuir traducciones

## Archivos a modificar
- \`static/app.js\` → hook i18n
- \`static/index.html\` → data-i18n attributes
- \`static/locales/*.json\` → traducciones" \
"feature,i18n,frontend,ux"

# Issue 4: Editor Undo/Redo
create_issue \
"[v2.2] Editor: Undo/Redo en subtítulos" \
"## Descripción
El editor de subtítulos no tiene historial de cambios.

## Tareas
- [ ] Stack de historial por frase (max 50)
- [ ] Botones Undo/Redo en toolbar
- [ ] Atajos: Ctrl+Z / Ctrl+Y
- [ ] Persistir historial en \`data/editor/{clip_id}/history.json\`
- [ ] Límite: 50 acciones por frase" \
"feature,editor,ux,undo-redo"

# Issue 5: Export presets
create_issue \
"[v2.2] Export: Presets de plataforma (TikTok/Reels/Shorts)" \
"## Descripción
Añadir presets de exportación optimizados por plataforma.

## Tareas
- [ ] Presets en \`phase4.templates\` extendidos:
  - TikTok: 9:16, 1080x1920, loudnorm -14 LUFS, max 60s
  - Reels: 9:16, 1080x1920, loudnorm -14 LUFS, max 90s
  - Shorts: 9:16, 1080x1920, loudnorm -14 LUFS, max 60s
  - Twitter/X: 16:9, 1280x720, loudnorm -16 LUFS
  - LinkedIn: 1:1, 1080x1080, loudnorm -16 LUFS
- [ ] UI: Dropdown \"Exportar para...\" en modal
- [ ] Naming: \`{clip}_tiktok.mp4\`, \`{clip}_reels.mp4\`, etc.
- [ ] Metadata: Añadir \`platform\` en \`library.json\`" \
"feature,export,phase4,platforms"

# Issue 6: Queue priorities
create_issue \
"[v2.2] Cola: Prioridades y programación" \
"## Descripción
La cola FIFO simple no permite priorizar jobs urgentes.

## Tareas
- [ ] Campo \`priority\` en \`queue.py\` (low/normal/high/critical)
- [ ] API: \`POST /api/phase5/jobs/{id}/priority\`
- [ ] UI: Drag-drop en cola para reordenar
- [ ] Scheduler: Procesar high/critical primero
- [ ] Opción \"Pausar cola\" / \"Procesar solo high\"" \
"feature,queue,phase5,scheduling"

# Issue 7: Healthcheck
create_issue \
"[v2.2] Healthcheck y métricas Prometheus" \
"## Descripción
Añadir observabilidad para despliegues locales avanzados.

## Tareas
- [ ] Endpoint \`/healthz\` → {status, version, uptime, checks}
- [ ] Métricas Prometheus \`/metrics\`:
  - \`clipflow_jobs_total{status}\`
  - \`clipflow_render_duration_seconds\`
  - \`clipflow_whisper_transcribe_duration_seconds\`
  - \`clipflow_queue_depth\`
  - \`clipflow_gpu_usage_percent\`
- [ ] Dashboard Grafana ejemplo en \`docs/grafana-dashboard.json\`" \
"feature,observability,monitoring,phase5"

# Issue 8: Tests coverage
create_issue \
"[v2.2] Tests: Cobertura >80% + CI gates" \
"## Descripción
Aumentar cobertura y añadir gates en CI.

## Tareas
- [ ] \`pytest --cov=clipflow --cov-fail-under=80\`
- [ ] Tests críticos:
  - \`jobs.py\`: start/cancel/retry/resume
  - \`media.py\`: render_clip, find_candidates
  - \`captions.py\`: transcribe, srt/ass write
  - \`editor.py\`: preview/render/restore
  - \`reframe.py\`: detect_faces, smooth_centers
  - \`settings.py\`: env overrides, validation
- [ ] CI gate: \`coverage --fail-under=80\` bloquea merge
- [ ] Mutation testing opcional: \`mutmut run\`" \
"testing,ci,quality,coverage"

# Issue 9: Docker
create_issue \
"[v2.2] Docker: Imagen multi-arch (amd64/arm64)" \
"## Descripción
Añadir soporte Docker para despliegue fácil.

## Tareas
- [ ] \`Dockerfile\` multi-stage (build + runtime)
- [ ] \`docker-compose.yml\` con perfiles (dev/prod)
- [ ] Build multi-arch: \`docker buildx build --platform linux/amd64,linux/arm64\`
- [ ] Publicar a GHCR: \`ghcr.io/yukimurathz/clipflow:latest\`
- [ ] \`.github/workflows/docker.yml\` en CI
- [ ] Documentar en \`docs/DOCKER.md\`" \
"feature,docker,deployment,ci"

# Issue 10: Accesibilidad
create_issue \
"[v2.2] Accesibilidad (a11y) en frontend" \
"## Descripción
Mejorar accesibilidad del UI.

## Tareas
- [ ] ARIA labels en todos los botones/iconos
- [ ] Navegación completa por teclado (Tab, Enter, Escape)
- [ ] Contraste WCAG AA en todos los temas
- [ ] \`role=\"dialog\"\` en modales, \`aria-live\` en notificaciones
- [ ] Canvas timeline: alternativa textual (ARIA table)
- [ ] Tests: \`axe-core\` en CI" \
"accessibility,frontend,a11y,ux"

# Issue 11: Type hints
create_issue \
"[v2.2] Refactor: Type hints completos + mypy strict" \
"## Descripción
Completar type hints y activar mypy strict en CI.

## Tareas
- [ ] Añadir type hints faltantes en todos los módulos
- [ ] \`mypy --strict clipflow/\` → 0 errores
- [ ] Configurar \`pyproject.toml\` mypy strict mode
- [ ] CI gate: \`mypy --strict\` bloquea merge
- [ ] Stub files para deps sin types (ctranslate2, etc.)" \
"refactor,types,mypy,code-quality"

# Issue 12: Plugin system (v2.3)
create_issue \
"[v2.3] Plugin system para filtros Fase 4 personalizados" \
"## Descripción
Permitir a usuarios avanzados añadir filtros FFmpeg personalizados.

## Tareas
- [ ] \`data/plugins/\` directorio
- [ ] \`clipflow/plugins/\` loader (importlib)
- [ ] API: \`GET/POST /api/phase4/plugins\`
- [ ] Esquema: \`name, description, filter_string, params_schema\`
- [ ] Validación: sandbox de parámetros (solo strings/numbers)
- [ ] Ejemplos: \`vintage\`, \`cinematic\`, \`glitch\`, \`anime\`" \
"feature,phase4,plugins,extensibility"

# Issue 13: AI Summary (v2.3)
create_issue \
"[v2.3] IA: Resumen automático de clips largos" \
"## Descripción
Generar resumen textual de clips >5min usando Ollama.

## Tareas
- [ ] Detectar clips >300s en \`jobs.py\`
- [ ] \`ai.summarize(transcript, max_words=100)\` → prompt especializado
- [ ] Guardar en \`clip.summary\` en \`library.json\`
- [ ] UI: Mostrar en \"Mis clips\" + copiar al portapapeles
- [ ] Opción en Ajustes: activar/desactivar" \
"feature,ai,phase1,summarization"

# Issue 13: Project sharing (v2.3)
create_issue \
"[v2.3] Colaboración: Compartir proyecto (export/import JSON)" \
"## Descripción
Permitir compartir proyectos entre usuarios.

## Tareas
- [ ] \`POST /api/phase6/project/{id}/export\` → ZIP (clips + config + metadata)
- [ ] \`POST /api/phase6/project/import\` → multipart/form-data
- [ ] Validación: checksums, versiones compatibles
- [ ] UI: Botón \"Compartir proyecto\" → genera .clipflow zip
- [ ] Opcional: Encriptado AES-256 con password" \
"feature,phase6,sharing,collaboration"

# Issue 14: Benchmark suite
create_issue \
"[v2.3] Benchmark suite automatizada" \
"## Descripción
Suite de benchmarks para detectar regresiones de rendimiento.

## Tareas
- [ ] \`scripts/benchmark.py\` con casos:
  - Render 60s clip (CPU/NVENC)
  - Transcripción 300s audio
  - Reframe 10min video
  - Live buffer 4h
- [ ] Métricas: tiempo, memoria, CPU%, GPU%
- [ ] CI: \`benchmark.yml\` en schedule nightly
- [ ] Almacenar histórico en \`benchmark_results/\`
- [ ] Alerta si regresión >10%" \
"testing,benchmark,performance,ci"

echo ""
echo "✅ Todos los issues creados"

# ============================================
# CREAR PROJECT BOARD
# ============================================

echo ""
echo "📋 Creando Project Board 'Roadmap v2.2'..."
echo "------------------------------------------"

# Crear project
PROJECT_URL=$(gh project create --repo "$REPO" --title "Roadmap v2.2" --body "Roadmap para ClipFlow v2.2 - Mejoras de rendimiento, UX y extensibilidad")
echo "✅ Project creado: $PROJECT_URL"

# Extraer project number
PROJECT_NUM=$(echo "$PROJECT_URL" | grep -oE '/projects/[0-9]+' | cut -d'/' -f3)

if [ -z "$PROJECT_NUM" ]; then
    echo "⚠️ No se pudo extraer project number automáticamente"
    echo "   Ve a: https://github.com/$REPO/projects"
    echo "   Y ejecuta manualmente los comandos de campos abajo"
else
    echo "📋 Project number: $PROJECT_NUM"
    
    # Añadir campos personalizados
    echo "📋 Añadiendo campos personalizados..."
    
    gh project field-create "$PROJECT_NUM" --repo "$REPO" --name "Status" --type "SINGLE_SELECT" --options "Backlog,Ready,In Progress,In Review,Done"
    gh project field-create "$PROJECT_NUM" --repo "$REPO" --name "Priority" --type "SINGLE_SELECT" --options "Critical,High,Medium,Low"
    gh project field-create "$PROJECT_NUM" --repo "$REPO" --name "Phase" --type "SINGLE_SELECT" --options "Phase 1,Phase 2,Phase 3,Phase 4,Phase 5,Phase 6,Phase 7,Infra,UX"
    gh project field-create "$PROJECT_NUM" --repo "$REPO" --name "Estimate" --type "NUMBER"
    
    echo "✅ Campos personalizados creados"
    
    # Añadir issues al project
    echo "📋 Añadiendo issues al project..."
    gh project item-add "$PROJECT_NUM" --repo "$REPO" --owner "YukiMURATHZ" --url "https://github.com/$REPO/issues" --format json | jq -r '.items[].content.url' | while read url; do
        gh project item-add "$PROJECT_NUM" --repo "$REPO" --url "$url" >/dev/null 2>&1 || true
    done
    echo "✅ Issues añadidos al project"
fi

echo ""
echo "=================================================="
echo "✅ ¡CONFIGURACIÓN COMPLETA!"
echo "=================================================="
echo ""
echo "🔗 Ver issues:      https://github.com/$REPO/issues"
echo "🔗 Ver project:     https://github.com/$REPO/projects"
echo ""
echo "Próximos pasos:"
echo "  1. Revisa los issues en GitHub"
echo "  2. Asigna Prioridad/Phase/Estimate en el Project Board"
echo "  3. Mueve issues a 'Ready' cuando estén listos para sprint"
echo ""