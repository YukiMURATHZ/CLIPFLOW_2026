"""Regresión: _run() usaba una variable `progress` inexistente.

Pyflakes marcaba `undefined name 'progress'` en las líneas del guardado de
ventana fuente. El NameError se lanzaba al evaluar los argumentos, el propio
except volvía a llamar a `progress(...)` y el error se propagaba: el job
terminaba en estado "error" DESPUÉS de renderizar, sin registrar el clip ni
guardar la ventana fuente del editor.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import config, jobs


class JobsRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-jobs-"))
        for name, value in [
            ("ROOT", self.tmp),
            ("DATA", self.tmp / "data"),
            ("JOBS", self.tmp / "data" / "jobs"),
            ("CLIPS", self.tmp / "data" / "clips"),
            ("TMP", self.tmp / "data" / "tmp"),
            ("SOURCES", self.tmp / "data" / "sources"),
        ]:
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    @staticmethod
    def _job() -> dict:
        return {
            "id": "j1", "source": "", "status": "en_cola", "progress": 0,
            "message": "En cola", "log": [], "clips": [], "created": 0.0,
            "layout": "centro", "attempts": 0,
        }

    def test_run_completes_and_saves_source_window(self):
        src = self.tmp / "video.mp4"
        src.write_bytes(b"video")

        def fake_section(source, start, end, dest: Path) -> Path:
            dest.mkdir(parents=True, exist_ok=True)
            p = dest / "section.mp4"
            p.write_bytes(b"seccion")
            return p

        candidate = {"start": 10.0, "end": 80.0, "heuristic": 80.0, "delta": 6.0,
                     "visual": 50.0, "text": "hola", "words": []}
        render_info = {"reframe_mode": "center", "detector_used": "none",
                       "reframe_fallback": False, "reframe_reason": "",
                       "phase4": {}, "warnings": [], "trim_plan": None,
                       "silence_removed_seconds": 0.0}
        job = self._job()
        with mock.patch.object(jobs.settings, "phase1", return_value={"enabled": False}), \
             mock.patch.object(jobs.settings, "phase3",
                               return_value={"max_expand_seconds": 30, "source_window_days": 7}), \
             mock.patch.object(jobs.settings, "phase4", return_value={}), \
             mock.patch.object(jobs.settings, "phase5", return_value={"queue_enabled": False}), \
             mock.patch.object(jobs.media, "loudness_curve", return_value=[-30.0] * 500), \
             mock.patch.object(jobs.media, "probe_duration", return_value=300.0), \
             mock.patch.object(jobs.media, "find_candidates", return_value=[dict(candidate)]), \
             mock.patch.object(jobs.media, "prepare_local_section", side_effect=fake_section), \
             mock.patch.object(jobs.media, "visual_activity", return_value=50.0), \
             mock.patch.object(jobs.captions, "transcribe",
                               return_value=([{"text": "hola", "start": 0.0, "end": 0.5}], "")), \
             mock.patch.object(jobs.ai, "make_title",
                               return_value={"titulo": "T", "hook": "H", "puntuacion": 80}), \
             mock.patch.object(jobs.media, "render_clip", return_value=dict(render_info)):
            jobs._run(job, str(src), 60, 120, 1, "centro")

        self.assertEqual(job["status"], "listo", f"El job falló: {job['log']}")
        self.assertEqual(job["progress"], 100)
        self.assertEqual(len(job["clips"]), 1, "El clip debe registrarse en el job")
        # La ventana fuente se guarda de verdad (antes: NameError y sin ventana).
        self.assertTrue(job["clips"][0].get("source_window", {}).get("path"))
        logs = " | ".join(str(e.get("msg", "")) for e in job["log"])
        self.assertIn("Guardando ventana fuente", logs,
                      "El callback progress() debe poder reportar avisos")


if __name__ == "__main__":
    unittest.main()
