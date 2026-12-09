#!/usr/bin/env python3
"""
Script para crear Issues y Project Board en GitHub.
Requiere: gh CLI autenticado (gh auth login)
Uso: python scripts/create_github_issues.py
"""

import subprocess
import json
import sys

REPO = "YukiMURATHZ/CLIPFLOW_2026"

ISSUES = [
    {
        "title": "[v2.2] Mejorar detección de escenas en reframe.py",
        "body": """## Descripción
El detector de cambios de escena en `reframe.py:_scene_change_times()` usa OpenCV frame-by-frame que es lento.

## Tareas
- [ ] Reemplazar por `ffmpeg -vf select='gt(scene,0.3)'` para detección batch
- [ ] Cachear resultados por video source
- [ ] Añadir test de rendimiento

## Impacto
- Velocidad: ~10x más rápido en videos largos
- Memoria: Menos frames en RAM""",
        "labels": ["enhancement", "reframe", "performance"]
    },
    {
        "title": "[v2.2] Optimizar transcripción Whisper (batch + cache)",
        "body": """## Descripción
La transcripción se hace clip a clip. Se puede optimizar significativamente.

## Tareas
- [ ] Transcribir audio completo una vez (whisper --task transcribe)
- [ ] Cachear segmentos por time-range en `data/cache/whisper/`
- [ ] Reutilizar en editor al ampliar rango (Fase 3)
- [ ] Añadir opción `--model` CLI para elegir tiny/base/small

## Impacto
- Primera transcripción: igual
- Clips adicionales del mismo video: ~50x más rápido""",
        "labels": ["enhancement", "whisper", "performance", "cache"]
    },
    {
        "title": "[v2.2] Soporte multi-idioma en UI",
        "body": """## Descripción
La UI está hardcodeada en español. Añadir i18n.

## Tareas
- [ ] Crear `static/locales/{es,en,fr,pt}.json`
- [ ] Hook `useI18n()` en app.js
- [ ] Selector de idioma en Ajustes
- [ ] Fallback a inglés si falta traducción
- [ ] Documentar proceso para contribuir traducciones

## Archivos a modificar
- `static/app.js` → hook i18n
- `static/index.html` → data-i18n attributes
- `static/locales/*.json` → traducciones""",
        "labels": ["feature", "i18n", "frontend", "ux"]
    },
    {
        "title": "[v2.2] Editor: Undo/Redo en subtítulos",
        "body": """## Descripción
El editor de subtítulos no tiene historial de cambios.

## Tareas
- [ ] Stack de historial por frase (max 50)
- [ ] Botones Undo/Redo en toolbar
- [ ] Atajos: Ctrl+Z / Ctrl+Y
- [ ] Persistir historial en `data/editor/{clip_id}/history.json`
- [ ] Límite: 50 acciones por frase""",
        "labels": ["feature", "editor", "ux", "undo-redo"]
    },
    {
        "title": "[v2.2] Export: Presets de plataforma (TikTok/Reels/Shorts)",
        "body": """## Descripción
Añadir presets de exportación optimizados por plataforma.

## Tareas
- [ ] Presets en `phase4.templates` extendidos:
  - TikTok: 9:16, 1080x1920, loudnorm -14 LUFS, max 60s
  - Reels: 9:16, 1080x1920, loudnorm -14 LUFS, max 90s
  - Shorts: 9:16, 1080x1920, loudnorm -14 LUFS, max 60s
  - Twitter/X: 16:9, 1280x720, loudnorm -16 LUFS
  - LinkedIn: 1:1, 1080x1080, loudnorm -16 LUFS
- [ ] UI: Dropdown "Exportar para..." en modal
- [ ] Naming: `{clip}_tiktok.mp4`, `{clip}_reels.mp4`, etc.
- [ ] Metadata: Añadir `platform` en `library.json`""",
        "labels": ["feature", "export", "phase4", "platforms"]
    },
    {
        "title": "[v2.2] Cola: Prioridades y programación",
        "body": """## Descripción
La cola FIFO simple no permite priorizar jobs urgentes.

## Tareas
- [ ] Campo `priority` en `queue.py` (low/normal/high/critical)
- [ ] API: `POST /api/phase5/jobs/{id}/priority`
- [ ] UI: Drag-drop en cola para reordenar
- [ ] Scheduler: Procesar high/critical primero
- [ ] Opción "Pausar cola" / "Procesar solo high""",
        "labels": ["feature", "queue", "phase5", "scheduling"]
    },
    {
        "title": "[v2.2] Healthcheck y métricas Prometheus",
        "body": """## Descripción
Añadir observabilidad para despliegues locales avanzados.

## Tareas
- [ ] Endpoint `/healthz` → {status, version, uptime, checks}
- [ ] Métricas Prometheus `/metrics`:
  - `clipflow_jobs_total{status}`
  - `clipflow_render_duration_seconds`
  - `clipflow_whisper_transcribe_duration_seconds`
  - `clipflow_queue_depth`
  - `clipflow_gpu_usage_percent`
- [ ] Dashboard Grafana ejemplo en `docs/grafana-dashboard.json`""",
        "labels": ["feature", "observability", "monitoring", "phase5"]
    },
    {
        "title": "[v2.2] Tests: Cobertura >80% + CI gates",
        "body": """## Descripción
Aumentar cobertura y añadir gates en CI.

## Tareas
- [ ] `pytest --cov=clipflow --cov-fail-under=80`
- [ ] Tests críticos:
  - `jobs.py`: start/cancel/retry/resume
  - `media.py`: render_clip, find_candidates
  - `captions.py`: transcribe, srt/ass write
  - `editor.py`: preview/render/restore
  - `reframe.py`: detect_faces, smooth_centers
  - `settings.py`: env overrides, validation
- [ ] CI gate: `coverage --fail-under=80` bloquea merge
- [ ] Mutation testing opcional: `mutmut run`""",
        "labels": ["testing", "ci", "quality", "coverage"]
    },
    {
        "title": "[v2.2] Docker: Imagen multi-arch (amd64/arm64)",
        "body": """## Descripción
Añadir soporte Docker para despliegue fácil.

## Tareas
- [ ] `Dockerfile` multi-stage (build + runtime)
- [ ] `docker-compose.yml` con perfiles (dev/prod)
- [ ] Build multi-arch: `docker buildx build --platform linux/amd64,linux/arm64`
- [ ] Publicar a GHCR: `ghcr.io/yukimurathz/clipflow:latest`
- [ ] `.github/workflows/docker.yml` en CI
- [ ] Documentar en `docs/DOCKER.md`""",
        "labels": ["feature", "docker", "deployment", "ci"]
    },
    {
        "title": "[v2.2] Accesibilidad (a11y) en frontend",
        "body": """## Descripción
Mejorar accesibilidad del UI.

## Tareas
- [ ] ARIA labels en todos los botones/iconos
- [ ] Navegación completa por teclado (Tab, Enter, Escape)
- [ ] Contraste WCAG AA en todos los temas
- [ ] `role="dialog"` en modales, `aria-live` en notificaciones
- [ ] Canvas timeline: alternativa textual (ARIA table)
- [ ] Tests: `axe-core` en CI""",
        "labels": ["accessibility", "frontend", "a11y", "ux"]
    },
    {
        "title": "[v2.2] Refactor: Type hints completos + mypy strict",
        "body": """## Descripción
Completar type hints y activar mypy strict en CI.

## Tareas
- [ ] Añadir type hints faltantes en todos los módulos
- [ ] `mypy --strict clipflow/` → 0 errores
- [ ] Configurar `pyproject.toml` mypy strict mode
- [ ] CI gate: `mypy --strict` bloquea merge
- [ ] Stub files para deps sin types (ctranslate2, etc.)""",
        "labels": ["refactor", "types", "mypy", "code-quality"]
    },
    {
        "title": "[v2.3] Plugin system para filtros Fase 4 personalizados",
        "body": """## Descripción
Permitir a usuarios avanzados añadir filtros FFmpeg personalizados.

## Tareas
- [ ] `data/plugins/` directorio
- [ ] `clipflow/plugins/` loader (importlib)
- [ ] API: `GET/POST /api/phase4/plugins`
- [ ] Esquema: `name, description, filter_string, params_schema`
- [ ] Validación: sandbox de parámetros (solo strings/numbers)
- [ ] Ejemplos: `vintage`, `cinematic`, `glitch`, `anime`""",
        "labels": ["feature", "phase4", "plugins", "extensibility"]
    },
    {
        "title": "[v2.3] IA: Resumen automático de clips largos",
        "body": """## Descripción
Generar resumen textual de clips >5min usando Ollama.

## Tareas
- [ ] Detectar clips >300s en `jobs.py`
- [ ] `ai.summarize(transcript, max_words=100)` → prompt especializado
- [ ] Guardar en `clip.summary` en `library.json`
- [ ] UI: Mostrar en "Mis clips" + copiar al portapapeles
- [ ] Opción en Ajustes: activar/desactivar""",
        "labels": ["feature", "ai", "phase1", "summarization"]
    },
    {
        "title": "[v2.3] Colaboración: Compartir proyecto (export/import JSON)",
        "body": """## Descripción
Permitir compartir proyectos entre usuarios.

## Tareas
- [ ] `POST /api/phase6/project/{id}/export` → ZIP (clips + config + metadata)
- [ ] `POST /api/phase6/project/import` → multipart/form-data
- [ ] Validación: checksums, versiones compatibles
- [ ] UI: Botón "Compartir proyecto" → genera .clipflow zip
- [ ] Opcional: Encriptado AES-256 con password""",
        "labels": ["feature", "phase6", "sharing", "collaboration"]
    },
    {
        "title": "[v2.3] Benchmark suite automatizada",
        "body": """## Descripción
Suite de benchmarks para detectar regresiones de rendimiento.

## Tareas
- [ ] `scripts/benchmark.py` con casos:
  - Render 60s clip (CPU/NVENC)
  - Transcripción 300s audio
  - Reframe 10min video
  - Live buffer 4h
- [ ] Métricas: tiempo, memoria, CPU%, GPU%
- [ ] CI: `benchmark.yml` en schedule nightly
- [ ] Almacenar histórico en `benchmark_results/`
- [ ] Alerta si regresión >10%""",
        "labels": ["testing", "benchmark", "performance", "ci"]
    },
]

def run_gh_command(args):
    """Ejecuta comando gh y retorna (success, output)"""
    cmd = ["gh"] + args
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0, result.stdout, result.stderr

def create_issues():
    print(f"Creando {len(ISSUES)} issues en {REPO}...")
    
    created = 0
    failed = 0
    
    for i, issue in enumerate(ISSUES, 1):
        print(f"[{i}/{len(ISSUES)}] {issue['title'][:60]}...")
        
        args = [
            "issue", "create",
            "--repo", REPO,
            "--title", issue["title"],
            "--body", issue["body"],
            "--label", ",".join(issue["labels"])
        ]
        
        success, stdout, stderr = run_gh_command(args)
        
        if success:
            print(f"  ✅ Creado: {stdout.strip()}")
            created += 1
        else:
            print(f"  ❌ Error: {stderr.strip()}")
            failed += 1
    
    print(f"\n✅ Creados: {created} | ❌ Fallidos: {failed}")

def create_project():
    """Crea Project Board v2.2"""
    print("\n📋 Creando Project Board 'Roadmap v2.2'...")
    
    # Crear project
    success, stdout, stderr = run_gh_command([
        "project", "create",
        "--repo", REPO,
        "--title", "Roadmap v2.2",
        "--body", "Roadmap para ClipFlow v2.2 - Mejoras de rendimiento, UX y extensibilidad"
    ])
    
    if not success:
        print(f"❌ Error creando project: {stderr}")
        return
    
    project_url = stdout.strip()
    print(f"✅ Project creado: {project_url}")
    
    # Extraer project number
    import re
    match = re.search(r'/projects/(\d+)', project_url)
    if not match:
        print("⚠️ No se pudo extraer project number")
        return
    
    project_num = match.group(1)
    
    # Añadir campos personalizados
    fields = [
        ("Status", "SINGLE_SELECT", "Backlog,Ready,In Progress,In Review,Done"),
        ("Priority", "SINGLE_SELECT", "Critical,High,Medium,Low"),
        ("Phase", "SINGLE_SELECT", "Phase 1,Phase 2,Phase 3,Phase 4,Phase 5,Phase 6,Phase 7,Infra,UX"),
        ("Estimate", "NUMBER", ""),
    ]
    
    for name, field_type, options in fields:
        args = ["project", "field-create", project_num, "--name", name, "--type", field_type]
        if options:
            args.extend(["--options", options])
        success, _, stderr = run_gh_command(args)
        if success:
            print(f"  ✅ Campo '{name}' creado")
        else:
            print(f"  ⚠️ Campo '{name}': {stderr}")

def main():
    # Verificar gh CLI
    success, _, _ = run_gh_command(["auth", "status"])
    if not success:
        print("❌ gh CLI no autenticado. Ejecuta: gh auth login")
        sys.exit(1)
    
    print(f"📦 Repo: {REPO}")
    print("=" * 50)
    
    # Crear issues
    create_issues()
    
    # Crear project board
    create_project()
    
    print("\n✅ ¡Todo listo!")
    print(f"🔗 Ver issues: https://github.com/{REPO}/issues")
    print(f"🔗 Ver project: https://github.com/{REPO}/projects")

if __name__ == "__main__":
    main()