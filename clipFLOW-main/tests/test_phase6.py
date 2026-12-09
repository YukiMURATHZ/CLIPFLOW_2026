"""Pruebas unitarias de Fase 6 (proyectos, exportación, traducción)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import ai, config, export, jobs, projects, settings, translation


SRT = """1
00:00:02,000 --> 00:00:03,000
Hola mundo

2
00:00:03,500 --> 00:00:05,000
Nos vemos luego

"""


class Phase6Tests(unittest.TestCase):
    def test_phase6_defaults_and_env(self):
        with mock.patch.object(settings, "load", return_value={}), \
             mock.patch.dict("os.environ", {}, clear=True):
            p6 = settings.phase6()
            self.assertTrue(p6["enabled"])
            self.assertTrue(p6["projects_enabled"])
            self.assertFalse(p6["export_enabled"])
            self.assertFalse(p6["translate_enabled"])
            self.assertEqual(p6["translate_source_lang"], "es")
            self.assertEqual(p6["translate_target_lang"], "en")
        with mock.patch.object(settings, "load", return_value={}), \
             mock.patch.dict("os.environ", {"CLIPFLOW_PHASE6_EXPORT_ENABLED": "true"}, clear=True):
            self.assertTrue(settings.phase6()["export_enabled"])
            self.assertTrue(settings.env_locked()["phase6.export_enabled"])

    def test_projects_group_by_source_and_detect_reusable_window(self):
        clips = [
            {"id": "c1", "job": "j1", "source": "video.mp4", "title": "Uno",
             "created": 100, "source_window": {}},
            {"id": "c2", "job": "j1", "source": "video.mp4", "title": "Dos", "created": 110},
            {"id": "c3", "job": "j2", "source": "otro.mp4", "title": "Tres", "created": 120},
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "sources" / "c1").mkdir(parents=True)
            (root / "sources" / "c1" / "source_window.mp4").write_bytes(b"x")
            with mock.patch.object(jobs, "library", return_value=clips), \
                 mock.patch.object(projects.config, "SOURCES", root / "sources"), \
                 mock.patch.object(projects.config, "ROOT", root):
                result = projects.list_projects()
                self.assertEqual(len(result), 2)
                j1 = next(p for p in result if p["source"] == "video.mp4")
                self.assertEqual(j1["count"], 2)
                self.assertTrue(j1["reuse_analysis"])
                self.assertIsNotNone(projects.get_project(j1["id"]))

    def test_export_9_16_copies_and_16_9_uses_pad(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "data/clips/c1.mp4"
            src.parent.mkdir(parents=True)
            src.write_bytes(b"video" * 500)
            meta = {"id": "c1", "file": "data/clips/c1.mp4", "exports": {}}
            p6 = {"enabled": True, "export_enabled": True, "export_square": True, "export_wide": True}

            def fake_run(cmd, **kw):
                Path(cmd[-1]).write_bytes(b"out" * 500)
                return mock.Mock(returncode=0, stderr="")

            with mock.patch.object(config, "ROOT", root), \
                 mock.patch.object(config, "CLIPS", root / "data/clips"), \
                 mock.patch.object(settings, "phase6", return_value=p6), \
                 mock.patch.object(jobs, "find", return_value=meta), \
                 mock.patch.object(jobs, "update_library_item") as upd, \
                 mock.patch.object(export.media, "run", side_effect=fake_run):
                r1 = export.export_clip("c1", "9:16")
                self.assertTrue(r1["ok"])
                self.assertTrue((root / r1["path"]).exists())
                r2 = export.export_clip("c1", "16:9")
                self.assertTrue(r2["ok"])
                self.assertEqual(upd.call_count, 2)
                self.assertEqual(upd.call_args_list[0].args[1]["exports"]["9:16"], r1["path"])
                self.assertEqual(upd.call_args.args[1]["exports"]["16:9"], r2["path"])
                cmd = [c.args[0] for c in export.media.run.call_args_list][-1]
                joined = " ".join(str(x) for x in cmd)
                self.assertIn("scale=1920:1080", joined)
                self.assertIn("pad=1920:1080", joined)

    def test_export_respects_toggles(self):
        with mock.patch.object(settings, "phase6", return_value={
            "enabled": True, "export_enabled": False,
        }):
            r = export.export_clip("c1", "1:1")
        self.assertFalse(r["ok"])
        self.assertIn("desactivada", r["error"])

    def test_parse_and_translate_srt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "data/clips/c1.srt"
            src.parent.mkdir(parents=True)
            src.write_text(SRT, encoding="utf-8")
            meta = {"id": "c1", "srt": "data/clips/c1.srt", "translations": {}}
            p6 = {
                "enabled": True, "translate_enabled": True,
                "translate_source_lang": "es", "translate_target_lang": "en",
            }
            blocks = translation.parse_srt(src)
            self.assertEqual(len(blocks), 2)
            with mock.patch.object(config, "ROOT", root), \
                 mock.patch.object(config, "CLIPS", root / "data/clips"), \
                 mock.patch.object(settings, "phase6", return_value=p6), \
                 mock.patch.object(jobs, "find", return_value=meta), \
                 mock.patch.object(jobs, "update_library_item") as upd, \
                 mock.patch.object(ai, "translate_texts", return_value=(["Hello world", "See you later"], "")):
                r = translation.translate_srt("c1")
            self.assertTrue(r["ok"])
            out = root / r["path"]
            text = out.read_text(encoding="utf-8")
            self.assertIn("Hello world", text)
            self.assertIn("00:00:02,000 --> 00:00:03,000", text)
            self.assertEqual(upd.call_args.args[1]["translations"]["en"], r["path"])


if __name__ == "__main__":
    unittest.main()
