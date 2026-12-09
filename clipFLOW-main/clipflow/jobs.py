"""Cola de trabajos de recorte y biblioteca local de clips."""

from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import ai, captions, config, media, queue, settings

_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}
_CANCELLED: set[str] = set()
# Pools de lote vivos: {pool -> trabajos pendientes}. Se crea uno por lote y se
# apaga solo cuando termina su último trabajo (nunca con trabajos en curso).
_BATCH_POOLS: dict[ThreadPoolExecutor, int] = {}

try:
    queue.init()
except Exception:
    pass


def _write_json(path: Path, data: Any) -> None:
    """Escritura atómica (tmp + rename) con reintento.

    En Windows el renombrado falla con `Access is denied` si otro hilo o una
    petición de la API (p. ej. el sondeo de `/api/jobs`) tiene el destino
    abierto justo en ese instante. Sin reintento, el trabajo moría con un
    error de E/S aleatorio a mitad del pipeline.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    ultimo: PermissionError | None = None
    for intento in range(10):
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            tmp.replace(path)
            return
        except PermissionError as exc:
            ultimo = exc
            time.sleep(0.05 * (intento + 1))
    raise ultimo  # type: ignore[misc]


def _read_json(path: Path, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _library_path() -> Path:
    return config.DATA / "library.json"


def _library_lock_path() -> Path:
    return config.DATA / "library.lock"


def library() -> list[dict[str, Any]]:
    with _LOCK:
        return _read_json(_library_path(), [])


def library_locked() -> list[dict[str, Any]]:
    # cross-thread lock + atomic write by callers; read is best-effort consistent
    lock = _library_lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        try:
            with open(lock, "a+", encoding="utf-8") as lf:
                try:
                    import msvcrt
                    lf.seek(0)
                    msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
                except Exception:
                    pass
                try:
                    return _read_json(_library_path(), [])
                finally:
                    try:
                        import msvcrt
                        lf.seek(0)
                        msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
                    except Exception:
                        pass
        except Exception:
            return _read_json(_library_path(), [])


def save_library(items: list[dict[str, Any]]) -> None:
    lock = _library_lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        with open(lock, "a+", encoding="utf-8") as lf:
            try:
                import msvcrt
                lf.seek(0)
                msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
            except Exception:
                pass
            try:
                _write_json(_library_path(), items[:500])
            finally:
                try:
                    import msvcrt
                    lf.seek(0)
                    msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass


@contextmanager
def _library_update() -> Iterator[list[dict[str, Any]]]:
    """Ciclo leer-modificar-escribir atómico sobre la biblioteca.

    Mantiene el bloqueo de hilo y el de fichero durante TODA la operación:
    antes, `library_locked()` y `save_library()` lo soltaban entre medias y dos
    escrituras simultáneas podían perderse (la última escribía encima de una
    lectura vieja). Si el cuerpo lanza excepción, no se escribe nada.
    """
    lock = _library_lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        with open(lock, "a+", encoding="utf-8") as lf:
            try:
                import msvcrt
                lf.seek(0)
                msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
            except Exception:
                pass
            try:
                items = _read_json(_library_path(), [])
                yield items
                _write_json(_library_path(), items[:500])
            finally:
                try:
                    import msvcrt
                    lf.seek(0)
                    msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass


def add_to_library(meta: dict[str, Any]) -> None:
    with _library_update() as items:
        items.insert(0, meta)


def update_library_item(clip_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    found = None
    with _library_update() as items:
        for it in items:
            if str(it.get("id")) == str(clip_id):
                it.update(patch)
                found = it
                break
    return found


def get(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        if job_id in _JOBS:
            return _JOBS[job_id]
    data = _read_json(config.JOBS / f"{job_id}.json", None)
    return data


def find(clip_id: str) -> dict[str, Any] | None:
    with _LOCK:
        return next((c for c in library() if c.get("id") == clip_id), None)


def set_published(clip_id: str, platform: str, value: bool = True) -> bool:
    marcado = False
    with _library_update() as items:
        for c in items:
            if c.get("id") == clip_id:
                c.setdefault("published", {})
                c["published"][platform] = bool(value)
                marcado = True
                break
    return marcado


def update_clip(clip_id: str, title: str | None = None, hook: str | None = None) -> dict[str, Any] | None:
    """Actualiza metadatos editables del clip (título/gancho) en biblioteca y trabajos."""
    meta = None
    with _library_update() as items:
        for c in items:
            if c.get("id") == clip_id:
                if title is not None:
                    c["title"] = title.strip()[:120] or c.get("title") or "Clip"
                if hook is not None:
                    c["hook"] = hook.strip()[:200]
                meta = c
                break
    if not meta:
        return None

    with _LOCK:
        for j in _JOBS.values():
            changed = False
            for c in j.get("clips", []):
                if c.get("id") == clip_id:
                    c["title"] = meta.get("title", c.get("title"))
                    c["hook"] = meta.get("hook", c.get("hook"))
                    changed = True
            if changed:
                _write_json(config.JOBS / f"{j['id']}.json", j)
        for p in config.JOBS.glob("*.json"):
            d = _read_json(p, None)
            if not d:
                continue
            changed = False
            for c in d.get("clips", []):
                if c.get("id") == clip_id:
                    c["title"] = meta.get("title", c.get("title"))
                    c["hook"] = meta.get("hook", c.get("hook"))
                    changed = True
            if changed:
                _write_json(p, d)
        return meta


def delete_clip(clip_id: str) -> bool:
    """Borra un clip de la biblioteca, de sus trabajos y del disco local."""
    meta = None
    with _library_update() as items:
        meta = next((c for c in items if c.get("id") == clip_id), None)
        if meta is not None:
            items[:] = [c for c in items if c.get("id") != clip_id]
    if meta is None:
        return False

    with _LOCK:
        for j in _JOBS.values():
            if any(c.get("id") == clip_id for c in j.get("clips", [])):
                j["clips"] = [c for c in j.get("clips", []) if c.get("id") != clip_id]
                _write_json(config.JOBS / f"{j['id']}.json", j)
        for p in config.JOBS.glob("*.json"):
            d = _read_json(p, None)
            if not d:
                continue
            if any(c.get("id") == clip_id for c in d.get("clips", [])):
                d["clips"] = [c for c in d.get("clips", []) if c.get("id") != clip_id]
                _write_json(p, d)

    for key in ("file", "thumb", "srt"):
        rel = str(meta.get(key) or "").strip()
        if not rel:
            continue
        fp = (config.ROOT / rel).resolve()
        try:
            if config.ROOT.resolve() in fp.parents and fp.exists():
                fp.unlink()
        except Exception:
            pass
    try:
        shutil.rmtree(config.SOURCES / clip_id, ignore_errors=True)
        shutil.rmtree(config.EDITOR / "clips" / clip_id, ignore_errors=True)
    except Exception:
        pass
    return True

def all_jobs() -> list[dict[str, Any]]:
    with _LOCK:
        jobs = list(_JOBS.values())
    for p in sorted(config.JOBS.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        d = _read_json(p, None)
        if d and all(j.get("id") != d.get("id") for j in jobs):
            jobs.append(d)
    return jobs[:50]


_ESTADOS_ACTIVOS = ("en_cola", "procesando")
_ESTADOS_TERMINALES = ("listo", "error", "cancelado")


def _active_jobs() -> list[dict[str, Any]]:
    """Trabajos en cola o procesando: sus temporales están en uso."""
    with _LOCK:
        activos = [dict(j) for j in _JOBS.values()
                   if str(j.get("status")) in _ESTADOS_ACTIVOS]
    vistos = {str(j.get("id")) for j in activos}
    for p in config.JOBS.glob("*.json"):
        d = _read_json(p, None)
        if (d and str(d.get("id")) not in vistos
                and str(d.get("status")) in _ESTADOS_ACTIVOS):
            activos.append(d)
            vistos.add(str(d.get("id")))
    return activos


def _job_state(job_id: str) -> str | None:
    """Estado conocido de un trabajo, o None si no existe (carpeta huérfana)."""
    with _LOCK:
        j = _JOBS.get(job_id)
        if j:
            return str(j.get("status") or "")
    d = _read_json(config.JOBS / f"{job_id}.json", None)
    return str(d.get("status") or "") if d else None


def sweep_temp(max_age_seconds: float = 24 * 3600) -> int:
    """Limpia temporales de trabajos/subidas YA terminados; nunca los de uso.

    - `TMP/<id>`: si el trabajo terminó (listo/error/cancelado) se borra ya;
      si es huérfano (sin fichero de trabajo) solo si lleva `max_age_seconds`
      sin tocarse. Los trabajos en cola/procesando no se tocan nunca.
    - Archivos sueltos (subidas) y otras carpetas: solo si llevan
      `max_age_seconds` sin tocarse y ningún trabajo activo los referencia.
    Devuelve el número de entradas borradas.
    """
    if not config.TMP.exists():
        return 0
    borrados = 0
    with _LOCK:
        activos = _active_jobs()
        ids_activos = {str(j.get("id")) for j in activos}
        fuentes_activas: set[str] = set()
        for j in activos:
            src = str(j.get("source") or "")
            if src:
                try:
                    fuentes_activas.add(str(Path(src).resolve()))
                except Exception:
                    fuentes_activas.add(src)
        ahora = time.time()
        for entry in list(config.TMP.iterdir()):
            try:
                if entry.is_dir():
                    if entry.name in ids_activos:
                        continue  # trabajo en uso: no se toca
                    estado = _job_state(entry.name)
                    if estado in _ESTADOS_TERMINALES:
                        shutil.rmtree(entry, ignore_errors=True)
                        borrados += 1
                    elif estado is None and ahora - entry.stat().st_mtime >= max_age_seconds:
                        # huérfana (p. ej. de una sesión interrumpida): por edad
                        shutil.rmtree(entry, ignore_errors=True)
                        borrados += 1
                    # carpetas vivas (frames, srcwin-*, ...): no se tocan
                else:
                    try:
                        if str(entry.resolve()) in fuentes_activas:
                            continue  # subida en uso por un trabajo activo
                    except Exception:
                        pass
                    if ahora - entry.stat().st_mtime >= max_age_seconds:
                        entry.unlink(missing_ok=True)
                        borrados += 1
            except Exception:
                continue
    return borrados


def cancel(job_id: str) -> bool:
    """Marca un trabajo como cancelado. El hilo lo comprueba en puntos seguros."""
    job = get(job_id)
    if not job:
        return False
    with _LOCK:
        _CANCELLED.add(str(job_id))
        job["status"] = "cancelado"
        job["message"] = "Cancelado por el usuario"
        _write_json(config.JOBS / f"{job['id']}.json", job)
        queue.mark(str(job_id), status="cancelado", error="Cancelado por el usuario")
    return True


def retry(job_id: str) -> str | None:
    """Relanza un trabajo guardado en SQLite con un nuevo intento."""
    item = queue.get(job_id)
    if not item:
        return None
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else item
    identifier = str(payload.get("source") or payload.get("identifier") or "").strip()
    if not identifier:
        return None
    return start(
        identifier,
        min_len=int(payload.get("min_len") or 60),
        max_len=int(payload.get("max_len") or 120),
        count=int(payload.get("count") or 6),
        layout=str(payload.get("layout") or "centro"),
        job_id=str(job_id),
        attempts=int(item.get("attempts") or 0) + 1,
    )


def resume_pending() -> list[str]:
    """Reanuda trabajos en cola/interrumpidos al iniciar la aplicación."""
    p5 = settings.phase5()
    if not p5.get("queue_enabled", True) or not p5.get("queue_resume_on_start", True):
        return []
    queue.mark_interrupted()
    resumed: list[str] = []
    for item in queue.pending():
        try:
            jid = retry(str(item["id"]))
            if jid:
                resumed.append(jid)
        except Exception:
            continue
    return resumed


def start_batch(sources: list[str], *, min_len: int = 60, max_len: int = 120,
                count: int = 6, layout: str = "centro") -> list[str]:
    """Encola varios videos en lote con un pool de `batch_concurrency` hilos.

    Los trabajos pasan a un `ThreadPoolExecutor` de como mucho `batch_concurrency`
    hilos: el resto queda en estado "en_cola" hasta que se libere un hueco. No
    cambia cancelar ni reanudar (siguen siendo banderas sobre el propio trabajo).
    """
    p5 = settings.phase5()
    limit = max(1, min(4, int(p5.get("batch_concurrency", 2))))
    clean = [str(s).strip() for s in sources if str(s).strip()][:20]
    if not clean:
        return []
    pool = ThreadPoolExecutor(max_workers=limit, thread_name_prefix="lote")
    with _LOCK:
        _BATCH_POOLS[pool] = len(clean)
    ids: list[str] = []
    try:
        for s in clean:
            ids.append(start(s, min_len, max_len, count, layout, executor=pool))
    except Exception:
        # Si algo falla al encolar, no dejamos el pool colgado.
        with _LOCK:
            _BATCH_POOLS.pop(pool, None)
        pool.shutdown(wait=False)
        raise
    return ids


def _pool_submit(pool: ThreadPoolExecutor, job: dict[str, Any], identifier: str,
                 min_len: int, max_len: int, count: int, layout: str) -> None:
    """Envía `_run` al pool del lote y apaga el pool al terminar el último."""

    def _done(_f: object) -> None:
        apagar = False
        with _LOCK:
            left = _BATCH_POOLS.get(pool, 0) - 1
            if left > 0:
                _BATCH_POOLS[pool] = left
            else:
                _BATCH_POOLS.pop(pool, None)
                apagar = True
        if apagar:
            pool.shutdown(wait=False)

    fut = pool.submit(_run, job, identifier, min_len, max_len, count, layout)
    fut.add_done_callback(_done)


def _update(job: dict[str, Any], progress: int | None = None,
            status: str | None = None, log: str | None = None,
            message: str | None = None) -> None:
    with _LOCK:
        if progress is not None:
            job["progress"] = progress
        if status:
            job["status"] = status
        if message:
            job["message"] = message
        if log:
            job["log"].append({"t": time.strftime("%H:%M:%S"), "msg": log})
            job["message"] = log
        _write_json(config.JOBS / f"{job['id']}.json", job)
        if settings.phase5().get("queue_enabled", True):
            queue.upsert(job)


def start(identifier: str, min_len: int = 60, max_len: int = 120,
          count: int = 6, layout: str = "centro", *,
          job_id: str | None = None, attempts: int = 0,
          executor: ThreadPoolExecutor | None = None) -> str:
    config.ensure_dirs()
    job_id = str(job_id or uuid.uuid4().hex[:10])
    job: dict[str, Any] = {
        "id": job_id,
        "source": identifier,
        "status": "en_cola",
        "progress": 0,
        "message": "En cola",
        "log": [],
        "clips": [],
        "created": time.time(),
        "layout": layout,
        "attempts": int(attempts or 0),
    }
    with _LOCK:
        _CANCELLED.discard(job_id)
        _JOBS[job_id] = job
        _write_json(config.JOBS / f"{job_id}.json", job)
        if settings.phase5().get("queue_enabled", True):
            queue.upsert(job)
    args = (job, identifier, min_len, max_len, count, layout)
    if executor is not None:
        # Lote: dentro del pool con `batch_concurrency` hilos.
        _pool_submit(executor, *args)
    else:
        t = threading.Thread(target=_run, args=args, daemon=True)
        t.start()
    return job_id



def _merge_candidates(semantic: list[dict[str, Any]], heuristic: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for c in semantic + heuristic:
        c2 = dict(c)
        c2.setdefault("heuristic", 45.0)
        c2.setdefault("source", "semantic" if c.get("source") == "semantic" else "heuristico")
        overlap = False
        for m in merged:
            inter = min(m["end"], c2["end"]) - max(m["start"], c2["start"])
            if inter > 0.45 * min(m["end"] - m["start"], c2["end"] - c2["start"]):
                overlap = True
                if c2.get("semantic_score") is not None and m.get("semantic_score") is None:
                    m.update({k: v for k, v in c2.items() if k not in {"text", "words"}})
                m["heuristic"] = max(float(m.get("heuristic", 0)), float(c2.get("heuristic", 0)))
                m["visual"] = max(float(m.get("visual", 0)), float(c2.get("visual", 0)))
                if float(c2.get("semantic_score", -1)) > float(m.get("semantic_score", -1)):
                    m["semantic_score"] = c2.get("semantic_score")
                    m["reason"] = c2.get("reason", m.get("reason"))
                    m["source"] = c2.get("source", m.get("source"))
                break
        if not overlap:
            merged.append(c2)
    return merged


def _run(job: dict[str, Any], identifier: str, min_len: int, max_len: int,
         count: int, layout: str) -> None:
    if str(job.get("id")) in _CANCELLED:
        # Cancelado mientras esperaba su turno en el pool del lote: no se
        # descarga ni se toca nada. `cancel()` ya puso el estado en la cola.
        _update(job, status="cancelado", message="Cancelado por el usuario")
        return
    work = config.TMP / job["id"]
    work.mkdir(parents=True, exist_ok=True)

    def progress(msg: str) -> None:
        # Avisos de progreso del pipeline (p. ej. guardado de ventana fuente).
        _update(job, log=str(msg))

    try:
        p1 = settings.phase1()
        p1_enabled = bool(p1.get("enabled", True))
        pre_enabled = p1_enabled and bool(p1.get("pretranscribe_enabled", True))
        sem_enabled = p1_enabled and bool(p1.get("semantic_enabled", True))
        snap_enabled = p1_enabled and bool(p1.get("phrase_snap_enabled", True))

        _update(job, status="procesando", log="Descargando audio (solo audio, sin video)")
        local = Path(identifier) if Path(identifier).is_file() else None
        audio = str(local) if local else str(media.download_audio(identifier, work))
        job["language"] = config.LANGUAGE
        job["settings_phase1"] = {
            "enabled": p1_enabled,
            "pretranscribe_enabled": pre_enabled,
            "semantic_enabled": sem_enabled,
            "phrase_snap_enabled": snap_enabled,
            "pretranscribe_model": p1.get("pretranscribe_model", "tiny"),
            "weights": p1.get("weights", {}),
        }

        pre_words: list[dict[str, Any]] = []
        if pre_enabled:
            model_name = str(p1.get("pretranscribe_model", "tiny") or "tiny")
            _update(job, progress=12, log=f"Pre-transcripción ligera completa ({model_name})")
            try:
                pre_words, _ = captions.transcribe(audio, model_name=model_name)
                _update(job, log=f"Pre-transcripción lista: {len(pre_words)} palabras")
            except Exception as exc:
                pre_words = []
                _update(job, log=f"Aviso: pre-transcripción no disponible ({str(exc)[:120]}). Sigo con análisis de audio.")
            # Verificar si CUDA se desactivó por fallo real
            if captions.cuda_test_failed(model_name):
                _update(job, log=f"Aviso: CUDA no funcional para '{model_name}' (cublas64_12.dll, memoria, etc.), usando CPU.")
        else:
            _update(job, log="Pre-transcripción ligera desactivada en Ajustes")

        _update(job, progress=18, log="Buscando momentos por volumen y silencios")
        curve = media.loudness_curve(audio)
        total = media.probe_duration(audio)
        if total < min_len:
            raise RuntimeError(
                f"El video dura {int(total)} s y necesitas clips de más de {min_len} s. "
                "Usa un video más largo."
            )

        heuristic = media.find_candidates(curve, pre_words, min_len, max_len, count)
        semantic: list[dict[str, Any]] = []
        if sem_enabled:
            if not pre_words:
                _update(job, log="Aviso: sin transcripción ligera, omito puntuación semántica.")
            elif not ai.available():
                _update(job, log="Aviso: Ollama no detectado, omito puntuación semántica.")
            else:
                _update(job, progress=24, log="Puntuación semántica con IA local (Ollama)")
                try:
                    semantic = ai.score_candidates_semantic(
                        pre_words,
                        min_len=min_len,
                        max_len=max_len,
                        count=count,
                        chunk_seconds=int(p1.get("semantic_chunk_seconds", 180)),
                        overlap_seconds=int(p1.get("semantic_overlap_seconds", 25)),
                        max_retries=int(p1.get("semantic_max_retries", 1)),
                    )
                    if semantic:
                        _update(job, log=f"IA semántica: {len(semantic)} candidatos")
                    else:
                        _update(job, log="Aviso: la IA no devolvió candidatos válidos; uso señales actuales.")
                except Exception as exc:
                    _update(job, log=f"Aviso: falló puntuación semántica ({str(exc)[:120]}).")
        else:
            _update(job, log="Puntuación semántica desactivada en Ajustes")

        candidates = _merge_candidates(semantic, heuristic)
        if not candidates:
            _update(job, log="Sin picos claros: dividiendo el video en partes (respaldo)")
            step = min(max_len, max(min_len, total / max(1, count)))
            candidates = [{
                "start": i * step,
                "end": min(total, (i + 1) * step),
                "heuristic": 50,
                "delta": 0,
                "text": "",
                "source": "respaldo",
            } for i in range(min(count, max(1, int(total // min_len))))]

        if snap_enabled and pre_words:
            snapped = []
            for c in candidates:
                s, e = media.snap_to_phrase_bounds(
                    float(c["start"]), float(c["end"]), pre_words,
                    min_len=min_len, max_len=max_len, total=total,
                    pause_s=float(p1.get("phrase_pause_seconds", 0.3)),
                )
                c2 = dict(c)
                c2["start"], c2["end"] = s, e
                snapped.append(c2)
            candidates = snapped
            _update(job, log="Cortes ajustados a pausas/frases naturales")
        elif p1_enabled:
            _update(job, log="Ajuste por frases desactivado o sin transcripción")

        _update(job, progress=30, log=f"{len(candidates)} momentos encontrados")

        is_url = media.is_url(identifier)
        prepared: list[dict[str, Any]] = []
        for i, c in enumerate(candidates[: max(count * 2, count)], start=1):
            try:
                raw = (media.download_section(identifier, c["start"], c["end"], work / f"sec{i}")
                       if is_url else
                       media.prepare_local_section(identifier, c["start"], c["end"], work / f"sec{i}"))
                c["_raw"] = raw
                dur_raw = media.probe_duration(raw) or 20.0
                _update(job, log=f"Momento {i}: transcribiendo {int(dur_raw)} s")
                words, _ = captions.transcribe(str(raw))
                c["words"] = words
                c["text"] = " ".join(w["text"] for w in words)[:1200]
                paso = max(2.0, min(15.0, dur_raw / 10.0))
                c["visual"] = round(media.visual_activity(raw, paso), 1)
                prepared.append(c)
            except Exception as exc:
                _update(job, log=f"Momento {i} descartado: {str(exc)[:120]}")
        candidates = prepared
        if not candidates:
            raise RuntimeError("No se pudo preparar ningún momento del video")
        _update(job, progress=56, log=f"{len(candidates)} momentos · voz e imagen analizadas")

        for c in candidates:
            info = ai.make_title(c["text"], hint=identifier.split("/")[-1][:80])
            c["title"] = info["titulo"]
            c["hook"] = info["hook"]
            c["ai_title_score"] = info["puntuacion"]
            if p1_enabled and c.get("semantic_score") is None:
                c["semantic_score"] = float(info["puntuacion"])
        if p1_enabled:
            weights = p1.get("weights", {})
            candidates = media.combine_candidate_scores(candidates, weights=weights)
        else:
            # Comportamiento clásico cuando Fase 1 está desactivada
            for c in candidates:
                c["score"] = round(0.55 * float(c.get("heuristic", 0)) + 0.45 * float(c.get("visual", 0)), 1)
            candidates.sort(key=lambda x: x.get("score", 0), reverse=True)

        # Deduplicación final: eliminar clips que se solapen más del 45%
        # (mantiene el de mayor score)
        deduped = []
        for c in candidates:
            overlap = False
            for m in deduped:
                inter = min(m["end"], c["end"]) - max(m["start"], c["start"])
                if inter > 0.45 * min(m["end"] - m["start"], c["end"] - c["start"]):
                    overlap = True
                    break
            if not overlap:
                deduped.append(c)
        candidates = deduped

        candidates = candidates[:count]
        _update(job, progress=62, log="Títulos y puntuación listos")

        total_out = len(candidates)
        for i, c in enumerate(candidates, start=1):
            if str(job.get("id")) in _CANCELLED:
                raise RuntimeError("Cancelado por el usuario")
            _update(job, progress=62 + int(36 * (i - 1) / max(1, total_out)),
                    log=f"Renderizando clip {i}/{total_out}: {c['title']} (origen: {c.get('source', 'desconocido')})")
            clip_dir = config.CLIPS / job["id"]
            clip_dir.mkdir(parents=True, exist_ok=True)
            raw = c["_raw"]
            out = clip_dir / f"clip_{i:02d}.mp4"
            p4 = settings.phase4() if hasattr(settings, "phase4") else {}
            render_info = media.render_clip(
                raw, c["title"], c["hook"], out, work / f"render{i}",
                layout, words=c.get("words"), source=identifier, reframe_mode=layout,
                phase4=p4,
            )
            if not isinstance(render_info, dict):
                render_info = {"reframe_mode": layout, "detector_used": "none", "reframe_fallback": False, "reframe_reason": ""}

            meta = {
                "id": f"{job['id']}-{i}",
                "job": job["id"],
                "title": c["title"],
                "hook": c["hook"],
                "score": c["score"],
                "visual": c.get("visual", 0),
                "semantic_score": c.get("semantic_score"),
                "score_breakdown": c.get("score_breakdown"),
                "reason": c.get("reason"),
                "clip_source": c.get("source", "desconocido"),
                "start": c["start"],
                "end": c["end"],
                "source_start": c["start"],
                "source_end": c["end"],
                "original_source_start": c["start"],
                "original_source_end": c["end"],
                "duration": round(c["end"] - c["start"] + 2, 1),
                "intro": 2,
                "source": identifier,
                "source_url": identifier,
                "file": str(out.relative_to(config.ROOT)).replace("\\", "/"),
                "thumb": str(out.with_suffix(".jpg").relative_to(config.ROOT)).replace("\\", "/"),
                "srt": str(out.with_suffix(".srt").relative_to(config.ROOT)).replace("\\", "/"),
                "created": time.time(),
                "live": False,
                "reframe_mode": render_info.get("reframe_mode", layout),
                "detector_used": render_info.get("detector_used", "none"),
                "reframe_fallback": bool(render_info.get("reframe_fallback", False)),
                "reframe_reason": render_info.get("reframe_reason", ""),
                "versions": [],
                "phase4": render_info.get("phase4", {}),
                "phase4_warnings": render_info.get("warnings", []),
                "silence_trim": {"removed_seconds": render_info.get("silence_removed_seconds", 0.0), "plan": render_info.get("trim_plan")} if render_info.get("trim_plan") else {},
            }
            # Fase 3: guardar ventana fuente ampliada ±30s al crear el clip
            try:
                from . import editor as editor_mod
                win = editor_mod.ensure_source_window(meta, progress=progress)
                if win:
                    meta["source_window"] = {
                        "path": str(Path(win.get("path", "")).relative_to(config.ROOT)).replace("\\", "/") if win.get("path") else "",
                        "window_start": win.get("window_start"),
                        "window_end": win.get("window_end"),
                        "expires_at": win.get("expires_at"),
                    }
            except Exception as _exc:
                progress(f"Aviso: no se pudo preparar ventana fuente para edición: {str(_exc)[:120]}")
            job["clips"].append(meta)
            add_to_library(meta)
            _update(job, log=f"Clip {i} listo: {c['title']}")

        _update(job, progress=100, status="listo", log=f"{len(job['clips'])} clips terminados")
    except Exception as exc:
        if str(job.get("id")) in _CANCELLED:
            _update(job, status="cancelado", message="Cancelado por el usuario")
        else:
            _update(job, status="error", log=f"Error: {exc}")
    finally:
        with _LOCK:
            _write_json(config.JOBS / f"{job['id']}.json", job)
        # Trabajo terminado (listo, error o cancelado): sus temporales ya no se
        # usan en ningún punto del pipeline. Se borran aquí, y de paso se
        # barren huérfanos antiguos (nunca de otros trabajos en curso).
        shutil.rmtree(work, ignore_errors=True)
        try:
            sweep_temp()
        except Exception:
            pass
