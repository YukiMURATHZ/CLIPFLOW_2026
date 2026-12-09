"""Regresión: los endpoints de publicación usaban funciones que no existían.

app.py llamaba a `publish.publish_clip` y `publish.mark_published`, pero
publish.py solo expone `prepare` y `reveal` → AttributeError y el botón
"Publicar" de la interfaz devolvía 400. La interfaz espera `caption`/`studio`
del prepare y marca el clip con `jobs.set_published`.
"""
from __future__ import annotations

import unittest
from unittest import mock

from clipflow import app as app_module


class PublishApiTests(unittest.TestCase):
    def test_publish_returns_caption_and_studio(self):
        meta = {"id": "c1", "title": "Titulo épico", "file": "data/clips/c1.mp4",
                "score": 85, "live": False}
        with mock.patch.object(app_module.jobs, "find", return_value=dict(meta)):
            r = app_module.clip_publish("c1", platform="youtube")
        self.assertEqual(r["studio"], "https://www.youtube.com/upload")
        self.assertIn("Titulo épico", r["caption"])
        self.assertEqual(r["filename"], "c1.mp4")

    def test_publish_unknown_clip_is_404(self):
        with mock.patch.object(app_module.jobs, "find", return_value=None):
            r = app_module.clip_publish("no-existe")
        self.assertEqual(getattr(r, "status_code", None), 404)

    def test_published_marks_clip_in_library(self):
        with mock.patch.object(app_module.jobs, "set_published", return_value=True) as sp:
            r = app_module.clip_published("c1", platform="tiktok", value=True)
        sp.assert_called_once_with("c1", "tiktok", True)
        self.assertEqual(r, {"ok": True})


if __name__ == "__main__":
    unittest.main()
