"""Corte en vivo: regresión del UnboundLocalError de `settings` en cut().

En versiones anteriores, un `from . import settings` dentro de cut() convertía
`settings` en variable local de toda la función, por lo que la línea anterior
`settings.phase2()` lanzaba UnboundLocalError y TODOS los cortes fallaban
silenciosamente para el usuario (el endpoint devolvía ok:false genérico).
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import config, live


class LiveCutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-live-"))
        for name, value in [
            ("ROOT", self.tmp),
            ("LIVE", self.tmp / "live"),
            ("TMP", self.tmp / "tmp"),
            ("CLIPS", self.tmp / "clips"),
        ]:
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _session(self) -> live.LiveSession:
        s = live.LiveSession("https://twitch.tv/prueba", auto=False, length=60)
        for i in range(12):
            (s.dir / f"seg_{i:06d}.ts").write_bytes(b"\x00")
        return s

    def test_cut_completes_without_unbound_settings(self):
        """cut() debe llegar hasta la biblioteca sin tocar Ollama ni ffmpeg reales."""
        s = self._session()
        library = []

        def fake_run(cmd, *args, **kwargs):
            Path(str(cmd[-1])).write_bytes(b"ok")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(live.media, "probe_duration", return_value=6.0), \
             mock.patch.object(live.media, "run", side_effect=fake_run), \
             mock.patch.object(live.media, "visual_activity", return_value=5.0), \
             mock.patch.object(live.media, "render_clip", return_value={
                 "reframe_mode": "center", "detector_used": "none",
                 "reframe_fallback": False, "reframe_reason": ""}), \
             mock.patch.object(live.captions, "transcribe", return_value=([], None)), \
             mock.patch.object(live.ai, "make_title", return_value={
                 "titulo": "Clip de prueba", "hook": "Hook de prueba",
                 "puntuacion": 80}), \
             mock.patch.object(live.jobs, "add_to_library", side_effect=library.append):
            result = s.cut(60, title="prueba")

        self.assertIsNotNone(result, f"cut() devolvió None: {s.error}")
        self.assertEqual(s.error, "")
        self.assertEqual(len(library), 1)
        self.assertTrue(any("Clip 1 listo" in e["msg"] for e in s.events))
        # El directorio temporal del corte se limpia al terminar (sin fugas de GB).
        tmp = config.TMP
        self.assertFalse(list(tmp.glob("live-*")) if tmp.exists() else [])

    def test_cut_reports_error_instead_of_generic_none(self):
        """Si el pipeline falla, s.error debe contener el motivo real."""
        s = self._session()
        with mock.patch.object(live.media, "probe_duration", return_value=6.0), \
             mock.patch.object(live.media, "run",
                               side_effect=RuntimeError("ffmpeg reventó")):
            result = s.cut(60)
        self.assertIsNone(result)
        self.assertIn("ffmpeg reventó", s.error)
        self.assertTrue(any("Error al recortar" in e["msg"] for e in s.events))

    def test_cut_appends_to_session_and_numbers_next_clip(self):
        """self.clips debe rellenarse: si no, clip_01 se sobrescribe siempre."""
        from clipflow import editor
        s = self._session()
        library = []

        def fake_run(cmd, *args, **kwargs):
            Path(str(cmd[-1])).write_bytes(b"ok")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(editor, "ensure_source_window", return_value=None), \
             mock.patch.object(live.media, "probe_duration", return_value=6.0), \
             mock.patch.object(live.media, "run", side_effect=fake_run), \
             mock.patch.object(live.media, "visual_activity", return_value=5.0), \
             mock.patch.object(live.media, "render_clip", return_value={
                 "reframe_mode": "center", "detector_used": "none",
                 "reframe_fallback": False, "reframe_reason": ""}), \
             mock.patch.object(live.captions, "transcribe", return_value=([], None)), \
             mock.patch.object(live.ai, "make_title", return_value={
                 "titulo": "Clip de prueba", "hook": "Hook de prueba",
                 "puntuacion": 80}), \
             mock.patch.object(live.jobs, "add_to_library", side_effect=library.append):
            first = s.cut(60, title="uno")
            second = s.cut(60, title="dos")

        self.assertTrue(str(first).endswith("clip_01.mp4"), first)
        self.assertTrue(str(second).endswith("clip_02.mp4"),
                        "El segundo corte debe numerarse, no sobrescribir el 01")
        self.assertEqual(len(s.clips), 2)
        self.assertEqual([c["title"] for c in s.clips], ["uno", "dos"])
        self.assertEqual(len(library), 2)
        # remove_clip/update_clip (antes código muerto) ahora encuentran los clips.
        live._SESSIONS[s.id] = s
        try:
            segundo_id = s.clips[1]["id"]
            self.assertEqual(live.remove_clip(s.clips[0]["id"]), 1)
            self.assertEqual(len(s.clips), 1)
            self.assertEqual(live.update_clip(segundo_id, title="nuevo"), 1)
            self.assertEqual(s.clips[0]["title"], "nuevo")
        finally:
            live._SESSIONS.pop(s.id, None)


if __name__ == "__main__":
    unittest.main()
