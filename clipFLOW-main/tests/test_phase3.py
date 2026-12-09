"""Pruebas de Fase 3.

1. Lotes con `ThreadPoolExecutor` respetando `batch_concurrency`, sin romper
   cancelar ni reanudar.
2. Biblioteca con ciclo leer-modificar-escribir atómico (escrituras simultáneas
   sin pérdidas).
3. Limpieza de temporales solo de trabajos/subidas terminados.
4. Seguridad: `--` antes de la URL en yt-dlp, `/api/file` limitado a `data/`
   y validación del encabezado `Host`.
5. Número de versión único en todo el producto.

Todos los datos se crean en carpetas temporales: nunca se toca `data/` real.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from clipflow import __version__, config, deps, jobs, media


class _DatosTemporales(unittest.TestCase):
    """Parchea las rutas de datos a una carpeta temporal."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-fase3-"))
        for name, value in [
            ("ROOT", self.tmp),
            ("DATA", self.tmp / "data"),
            ("JOBS", self.tmp / "data" / "jobs"),
            ("CLIPS", self.tmp / "data" / "clips"),
            ("TMP", self.tmp / "data" / "tmp"),
            ("SOURCES", self.tmp / "data" / "sources"),
            ("EDITOR", self.tmp / "data" / "editor"),
        ]:
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    @staticmethod
    def _esperar(condicion, timeout: float = 30.0) -> bool:
        fin = time.time() + timeout
        while time.time() < fin:
            try:
                if condicion():
                    return True
            except Exception:
                pass
            time.sleep(0.05)
        return False

    @staticmethod
    def _phase5(**extra):
        base = {"queue_enabled": False, "batch_concurrency": 2}
        base.update(extra)
        return mock.patch.object(jobs.settings, "phase5", return_value=base)

    def _parches_pipeline(self, bloqueo: threading.Event | None = None):
        """Parches que hacen barato el pipeline real de `_run` (sin ffmpeg)."""
        candidato = {"start": 10.0, "end": 80.0, "heuristic": 80.0, "delta": 6.0,
                     "visual": 50.0, "text": "hola", "words": []}
        render_info = {"reframe_mode": "center", "detector_used": "none",
                       "reframe_fallback": False, "reframe_reason": "",
                       "phase4": {}, "warnings": [], "trim_plan": None,
                       "silence_removed_seconds": 0.0}

        def seccion(source, start, end, dest: Path) -> Path:
            dest.mkdir(parents=True, exist_ok=True)
            p = dest / "section.mp4"
            p.write_bytes(b"seccion")
            return p

        def curva(*_a, **_k):
            if bloqueo is not None:
                bloqueo.wait(20)
            return [-30.0] * 500

        return [
            mock.patch.object(jobs.settings, "phase1", return_value={"enabled": False}),
            mock.patch.object(jobs.settings, "phase3",
                              return_value={"max_expand_seconds": 30,
                                            "source_window_days": 7}),
            mock.patch.object(jobs.settings, "phase4", return_value={}),
            mock.patch.object(jobs.media, "loudness_curve", side_effect=curva),
            mock.patch.object(jobs.media, "probe_duration", return_value=300.0),
            mock.patch.object(jobs.media, "find_candidates",
                              return_value=[dict(candidato)]),
            mock.patch.object(jobs.media, "prepare_local_section", side_effect=seccion),
            mock.patch.object(jobs.media, "visual_activity", return_value=50.0),
            mock.patch.object(jobs.captions, "transcribe",
                              return_value=([{"text": "hola", "start": 0.0,
                                              "end": 0.5}], "")),
            mock.patch.object(jobs.ai, "make_title",
                              return_value={"titulo": "T", "hook": "H",
                                            "puntuacion": 80}),
            mock.patch.object(jobs.media, "render_clip", return_value=dict(render_info)),
        ]


class LoteConPoolTests(_DatosTemporales):
    """Punto 1: `batch_concurrency` con ThreadPoolExecutor."""

    def test_batch_respeta_la_concurrencia_configurada(self):
        estado = {"actual": 0, "max": 0}
        candado = threading.Lock()

        def run_falso(job, identifier, min_len, max_len, count, layout):
            with candado:
                estado["actual"] += 1
                estado["max"] = max(estado["max"], estado["actual"])
            time.sleep(0.25)
            with candado:
                estado["actual"] -= 1
            jobs._update(job, status="listo", log="terminado")

        with self._phase5(batch_concurrency=2), \
                mock.patch.object(jobs, "_run", side_effect=run_falso):
            ids = jobs.start_batch([f"video{i}" for i in range(6)])
            self.assertEqual(len(ids), 6)
            listos = self._esperar(
                lambda: all(jobs.get(i) and jobs.get(i)["status"] == "listo"
                            for i in ids) and not jobs._BATCH_POOLS)
        self.assertTrue(listos, f"Lote sin terminar: "
                        f"{[jobs.get(i) for i in ids]} pools={jobs._BATCH_POOLS}")
        self.assertLessEqual(estado["max"], 2,
                             "batch_concurrency=2 no debe permitir 3 hilos a la vez")
        self.assertGreaterEqual(estado["max"], 2,
                                "deben correr en paralelo: si no, no hay pool")

    def test_cancelar_mientras_espera_no_ejecuta_el_pipeline(self):
        """Con concurrencia 1, el 2º trabajo espera; cancelado, no hace nada."""
        liberar = threading.Event()

        parches = self._parches_pipeline(liberar)
        src = self.tmp / "video.mp4"
        src.write_bytes(b"video")

        with self._phase5(batch_concurrency=1), \
                mock.patch.object(jobs.queue, "mark"), \
                mock.patch.object(jobs.queue, "upsert"), \
                contextlib.ExitStack() as stack:
            for p in parches:
                stack.enter_context(p)
            ids = jobs.start_batch([str(src), "http://ejemplo.test/a", str(src)])
            j1, j2, j3 = ids
            self.assertTrue(self._esperar(
                lambda: jobs.get(j1)["status"] == "procesando"),
                f"El primer trabajo no arrancó: {jobs.get(j1)}")
            self.assertTrue(jobs.cancel(j2))
            liberar.set()
            listo = self._esperar(
                lambda: all(jobs.get(i)["status"] in ("listo", "error", "cancelado")
                            for i in ids) and not jobs._BATCH_POOLS, timeout=40)
        self.assertTrue(listo, f"Estados: {[jobs.get(i)['status'] for i in ids]}")
        self.assertEqual(jobs.get(j1)["status"], "listo", jobs.get(j1)["log"])
        self.assertEqual(jobs.get(j3)["status"], "listo", jobs.get(j3)["log"])
        self.assertEqual(jobs.get(j2)["status"], "cancelado")
        # La guarda al inicio de _run evitó cualquier paso del pipeline.
        self.assertEqual(jobs.get(j2)["log"], [],
                         f"El trabajo cancelado ejecutó el pipeline: {jobs.get(j2)['log']}")
        # Los temporales del trabajo terminado se borran.
        self.assertFalse((config.TMP / j1).exists(),
                         "el temporal del trabajo terminado debe limpiarse")

    def test_reanudar_pendientes_sigue_funcionando(self):
        pendiente = {"id": "r1", "attempts": 0,
                     "payload": {"source": "video", "min_len": 30, "max_len": 60,
                                 "count": 2, "layout": "centro"}}

        def run_falso(job, *args, **kwargs):
            jobs._update(job, status="listo")

        with mock.patch.object(jobs.settings, "phase5",
                               return_value={"queue_enabled": True,
                                             "queue_resume_on_start": True,
                                             "batch_concurrency": 2}), \
                mock.patch.object(jobs.queue, "mark_interrupted", return_value=0), \
                mock.patch.object(jobs.queue, "pending", return_value=[pendiente]), \
                mock.patch.object(jobs.queue, "get", return_value=pendiente), \
                mock.patch.object(jobs.queue, "upsert"), \
                mock.patch.object(jobs.queue, "mark"), \
                mock.patch.object(jobs, "_run", side_effect=run_falso):
            ids = jobs.resume_pending()
            self.assertEqual(ids, ["r1"])
            ok = self._esperar(lambda: jobs.get("r1")
                               and jobs.get("r1")["status"] == "listo")
        self.assertTrue(ok, "El trabajo reanudado no terminó")


class BibliotecaAtomicaTests(_DatosTemporales):
    """Punto 2: ciclo leer-modificar-escribir atómico."""

    def test_escrituras_simultaneas_no_pierden_nada(self):
        errores: list[Exception] = []

        def trabajador(i: int) -> None:
            try:
                for j in range(5):
                    jobs.add_to_library({"id": f"{i}-{j}", "title": f"clip{i}-{j}"})
                    if j % 2 == 0:
                        jobs.update_library_item(f"{i}-{j}",
                                                 {"title": f"editado{i}-{j}"})
            except Exception as exc:  # pragma: no cover
                errores.append(exc)

        hilos = [threading.Thread(target=trabajador, args=(i,)) for i in range(8)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(30)

        self.assertEqual(errores, [])
        lib = config.DATA / "library.json"
        self.assertTrue(lib.exists(), "la biblioteca debe haberse escrito")
        items = json.loads(lib.read_text(encoding="utf-8"))
        ids = [it.get("id") for it in items]
        self.assertEqual(len(ids), 40,
                         f"escrituras simultáneas perdidas: {len(ids)}/40")
        self.assertEqual(len(set(ids)), 40, "hay duplicados: la lectura se hizo "
                                            "entre medias de otra escritura")
        for i in range(8):
            for j in (0, 2, 4):
                it = next(x for x in items if x["id"] == f"{i}-{j}")
                self.assertEqual(it["title"], f"editado{i}-{j}",
                                 "la actualización se perdió")


class TemporalesTests(_DatosTemporales):
    """Punto 3: limpiar solo temporales terminados."""

    def test_sweep_temp_solo_borra_terminados(self):
        tmp = config.TMP
        tmp.mkdir(parents=True, exist_ok=True)
        viejo = time.time() - 3 * 24 * 3600

        subida = tmp / "subida.mp4"
        subida.write_bytes(b"video")
        os.utime(subida, (viejo, viejo))

        jobs._JOBS["act"] = {"id": "act", "status": "procesando",
                             "source": str(subida)}
        jobs._JOBS["encol"] = {"id": "encol", "status": "en_cola", "source": ""}
        jobs._JOBS["term"] = {"id": "term", "status": "listo", "source": ""}
        for jid in ("act", "encol", "term"):
            self.addCleanup(jobs._JOBS.pop, jid, None)

        (tmp / "act").mkdir()
        (tmp / "encol").mkdir()
        os.utime(tmp / "act", (viejo, viejo))  # viejo pero en uso: se conserva
        (tmp / "term").mkdir()                # terminado: se borra
        (tmp / "orfana").mkdir()              # sin trabajo y vieja: se borra
        os.utime(tmp / "orfana", (viejo, viejo))
        (tmp / "nueva").mkdir()               # sin trabajo pero reciente: se conserva
        (tmp / "viejo.bin").write_bytes(b"x")
        os.utime(tmp / "viejo.bin", (viejo, viejo))
        (tmp / "nuevo.bin").write_bytes(b"x")

        borrados = jobs.sweep_temp()

        self.assertFalse((tmp / "term").exists(), "trabajo terminado: debe borrarse")
        self.assertFalse((tmp / "orfana").exists(), "huérfana vieja: debe borrarse")
        self.assertFalse((tmp / "viejo.bin").exists(), "archivo viejo: debe borrarse")
        self.assertTrue((tmp / "act").exists(), "trabajo procesando: NO se toca")
        self.assertTrue((tmp / "encol").exists(), "trabajo en cola: NO se toca")
        self.assertTrue((tmp / "nueva").exists(), "reciente sin trabajo: se conserva")
        self.assertTrue((tmp / "nuevo.bin").exists(), "reciente: se conserva")
        self.assertTrue(subida.exists(), "subida en uso por un trabajo activo: NO se toca")
        self.assertEqual(borrados, 3, f"borrados={borrados}, esperados 3")


class SeguridadTests(_DatosTemporales):
    """Punto 4: yt-dlp, /api/file y validación de Host."""

    def test_ytdlp_separa_la_url_con_doble_guion(self):
        cmds: list[list[str]] = []

        def run_falso(cmd, **kwargs):
            cmds.append(list(cmd))
            return mock.Mock(returncode=1, stderr="fallo de prueba")

        dest = self.tmp / "descarga"
        with mock.patch.object(media, "run", side_effect=run_falso):
            with self.assertRaises(RuntimeError):
                media.download_audio("https://ejemplo.test/x", dest)
            with self.assertRaises(RuntimeError):
                media.download_section("https://ejemplo.test/x", 0.0, 10.0, dest)

        self.assertGreaterEqual(len(cmds), 3, "faltan comandos (principal+fallback)")
        for cmd in cmds:
            self.assertEqual(cmd[-1], "https://ejemplo.test/x")
            self.assertEqual(cmd[-2], "--",
                             f"falta '--' antes de la URL: {cmd}")

    def test_api_file_solo_sirve_contenido_de_data(self):
        (self.tmp / "secreto.txt").write_text("raiz", encoding="utf-8")
        config.DATA.mkdir(parents=True, exist_ok=True)
        (config.DATA / "clip.txt").write_text("clip", encoding="utf-8")

        c = TestClient(app_client(), base_url="http://127.0.0.1:8770")
        ok = c.get("/api/file/data/clip.txt")
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.content, b"clip")

        fuera = c.get("/api/file/secreto.txt")
        self.assertEqual(fuera.status_code, 404,
                         "/api/file no debe servir nada fuera de data/")

        inexistente = c.get("/api/file/data/no_existe.mp4")
        self.assertEqual(inexistente.status_code, 404)

    def test_host_ajeno_rechazado_y_local_aceptado(self):
        css = "/static/style.css"
        local = TestClient(app_client(), base_url="http://127.0.0.1:8770")
        self.assertEqual(local.get(css).status_code, 200)
        localhost = TestClient(app_client(), base_url="http://localhost:8770")
        self.assertEqual(localhost.get(css).status_code, 200)

        ajeno = TestClient(app_client(), base_url="http://evil.example.com")
        self.assertEqual(ajeno.get(css).status_code, 400,
                         "un Host ajeno (DNS rebinding) debe rechazarse")

        spoof = TestClient(app_client(), base_url="http://127.0.0.1:8770",
                           headers={"Host": "atacante.test"})
        self.assertEqual(spoof.get(css).status_code, 400,
                         "un Host falsificado en la cabecera debe rechazarse")

        subdominio = TestClient(app_client(), base_url="http://127.0.0.1.evil.com")
        self.assertEqual(subdominio.get(css).status_code, 400)


class EscrituraJobJsonTests(_DatosTemporales):
    """Regresión: el sondeo de /api/jobs bloquea el fichero y el rename falla."""

    def test_write_json_reintenta_si_windows_bloquea_el_renombrado(self):
        path = config.JOBS / "trabajo.json"
        jobs._write_json(path, {"estado": "viejo"})

        original = Path.replace
        bloqueos = {"n": 0}

        def replace_raro(self, target):
            if bloqueos["n"] < 2:
                bloqueos["n"] += 1
                raise PermissionError(5, "bloqueado por un lector")
            return original(self, target)

        with mock.patch.object(Path, "replace", replace_raro):
            jobs._write_json(path, {"estado": "nuevo"})

        self.assertEqual(bloqueos["n"], 2, "debió reintentar el renombrado")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         {"estado": "nuevo"})

    def test_write_json_falla_claro_tras_agotar_intentos(self):
        path = config.JOBS / "trabajo.json"
        jobs._write_json(path, {"estado": "viejo"})

        def siempre_bloqueado(self, target):
            raise PermissionError(5, "bloqueado")

        with mock.patch.object(Path, "replace", siempre_bloqueado), \
                mock.patch.object(jobs.time, "sleep"):
            with self.assertRaises(PermissionError):
                jobs._write_json(path, {"estado": "nuevo"})
        # el fichero original queda intacto (escritura atómica)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         {"estado": "viejo"})


class VersionUnicaTests(_DatosTemporales):
    """Punto 5: un solo número de versión en todo el producto."""

    def test_version_unica_en_api_deps_y_html(self):
        self.assertEqual(__version__, "2.1.0")
        c = TestClient(app_client(), base_url="http://127.0.0.1:8770")
        estado = c.get("/api/status")
        self.assertEqual(estado.status_code, 200, estado.text)
        self.assertEqual(estado.json()["version"], __version__,
                         "/api/status debe devolver clipflow.__version__")
        informe = deps.check()
        self.assertEqual(informe["version"], __version__,
                         "el informe de dependencias debe usar la versión única")
        html = (Path(config.STATIC) / "index.html").read_text(
            encoding="utf-8", errors="replace")
        self.assertIn(f"v{__version__}", html,
                      "el pie de index.html debe llevar la versión única")


def app_client():
    """Cliente de prueba del servidor (sin arrancar el lifespan)."""
    from clipflow import app as app_mod
    return app_mod.app


if __name__ == "__main__":
    unittest.main()
