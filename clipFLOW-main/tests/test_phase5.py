"""Pruebas unitarias de Fase 5 (GPU, cola SQLite, deps, logging)."""
from __future__ import annotations

import logging
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import config, deps, gpu, jobs, logging_setup, queue, settings


class Phase5Tests(unittest.TestCase):
    def test_gpu_detection_and_fallback(self):
        out = "\n".join([
            " V....D h264_nvenc           NVIDIA NVENC H.264",
            " V....D h264_qsv             H.264 QSV",
            " V....D h264_amf             AMD AMF H.264",
            " V....D libx264             libx264 H.264",
        ])
        # los encoders HW solo entran si su render de prueba pasa
        with mock.patch("clipflow.gpu.subprocess.run", return_value=mock.Mock(stdout=out, stderr="")), \
             mock.patch("clipflow.gpu._render_test", return_value=True):
            encoders = gpu.available_encoders(force=True)
            self.assertEqual(gpu.best_encoder(), "nvenc")
        self.assertTrue({"h264_nvenc", "h264_qsv", "h264_amf", "libx264"} <= encoders)
        with mock.patch("clipflow.gpu.subprocess.run", return_value=mock.Mock(stdout="", stderr="")):
            gpu.available_encoders(force=True)
            self.assertEqual(gpu.best_encoder(), "cpu")
        # sin CUDA (ni ctranslate2 ni torch) reporta CPU
        fake_torch = mock.Mock()
        fake_torch.cuda.is_available.return_value = False
        fake_ct2 = mock.Mock()
        fake_ct2.get_cuda_device_count.return_value = 0
        with mock.patch.dict("sys.modules", {"torch": fake_torch, "ctranslate2": fake_ct2}):
            self.assertFalse(gpu.cuda_available(force=True))
        gpu._CUDA = None
        gpu._ENCODERS = None

    def test_video_codec_args_respects_settings(self):
        with mock.patch.object(settings, "phase5", return_value={"gpu_enabled": False, "encoder": "auto"}), \
             mock.patch.object(config, "use_nvenc", return_value=True):
            self.assertIn("libx264", config.video_codec_args())
        with mock.patch.object(settings, "phase5", return_value={"gpu_enabled": True, "encoder": "nvenc"}), \
             mock.patch.object(config, "use_nvenc", return_value=True):
            self.assertIn("h264_nvenc", config.video_codec_args())
        with mock.patch.object(settings, "phase5", return_value={"gpu_enabled": True, "encoder": "qsv"}), \
             mock.patch.object(gpu, "encoder_available", return_value=True):
            self.assertIn("h264_qsv", config.video_codec_args())

    def test_phase5_defaults_and_env(self):
        with mock.patch.object(settings, "load", return_value={}), \
             mock.patch.dict("os.environ", {}, clear=True):
            p5 = settings.phase5()
            self.assertTrue(p5["enabled"])
            self.assertTrue(p5["gpu_enabled"])
            self.assertEqual(p5["encoder"], "auto")
            self.assertTrue(p5["queue_enabled"])
            self.assertTrue(p5["log_enabled"])
            self.assertEqual(p5["batch_concurrency"], 2)
        with mock.patch.object(settings, "load", return_value={}), \
             mock.patch.dict("os.environ", {"CLIPFLOW_PHASE5_ENCODER": "cpu"}, clear=True):
            self.assertEqual(settings.phase5()["encoder"], "cpu")
            self.assertTrue(settings.env_locked()["phase5.encoder"])

    def test_sqlite_queue_crud_and_resume(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "jobs.sqlite3"
            with mock.patch.object(config, "DB", db):
                queue.init()
                job = {"id": "j1", "source": "video.mp4", "status": "procesando",
                       "progress": 40, "attempts": 0, "created": 1.0, "updated": 2.0}
                queue.upsert(job)
                got = queue.get("j1")
                self.assertEqual(got["status"], "procesando")
                self.assertEqual(got["source"], "video.mp4")
                self.assertEqual(len(queue.list_jobs()), 1)
                queue.mark_interrupted()
                self.assertEqual(queue.get("j1")["status"], "interrumpido")
                self.assertEqual(len(queue.pending()), 1)
                queue.mark("j1", status="listo", progress=100)
                self.assertEqual(queue.stats().get("listo"), 1)
                self.assertEqual(len(queue.pending()), 0)
                # tabla real en disco
                conn = sqlite3.connect(str(db))
                try:
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
                finally:
                    conn.close()

    def test_jobs_retry_and_resume_use_saved_payload(self):
        item = {"id": "j1", "attempts": 1, "payload": {
            "source": "video.mp4", "min_len": 60, "max_len": 120, "count": 3, "layout": "face",
        }}
        with mock.patch.object(jobs.queue, "get", return_value=item), \
             mock.patch.object(jobs, "start", return_value="j1") as start:
            self.assertEqual(jobs.retry("j1"), "j1")
            kwargs = start.call_args.kwargs
            self.assertEqual(kwargs["job_id"], "j1")
            self.assertEqual(kwargs["attempts"], 2)
            self.assertEqual(start.call_args.args[0], "video.mp4")
        with mock.patch.object(settings, "phase5", return_value={"queue_enabled": True, "queue_resume_on_start": True}), \
             mock.patch.object(jobs.queue, "mark_interrupted", return_value=1), \
             mock.patch.object(jobs.queue, "pending", return_value=[item]), \
             mock.patch.object(jobs, "retry", return_value="j1"):
            self.assertEqual(jobs.resume_pending(), ["j1"])

    def test_deps_report_is_local_and_safe(self):
        with mock.patch.object(deps, "_probe", return_value=True), \
             mock.patch.object(deps.ai, "available", return_value=False), \
             mock.patch.object(deps.ai, "models", return_value=[]), \
             mock.patch.object(deps, "shutil", mock.Mock(which=lambda x: f"/usr/bin/{x}")):
            report = deps.check(force=True)
        names = {it["name"] for it in report["items"]}
        self.assertTrue({"FFmpeg", "ffprobe", "yt-dlp", "Ollama", "GPU"} <= names)
        self.assertTrue(report["ok"])  # Ollama es opcional
        ollama = next(it for it in report["items"] if it["name"] == "Ollama")
        self.assertIn("ollama pull", ollama["fix"])

    def test_logging_rotates_to_file(self):
        with tempfile.TemporaryDirectory() as td:
            logs = Path(td) / "logs"
            logs.mkdir()
            old_configured = logging_setup._CONFIGURED
            logging_setup._CONFIGURED = False
            root = logging.getLogger()
            before = list(root.handlers)
            try:
                with mock.patch.object(config, "LOGS", logs), \
                     mock.patch.object(settings, "phase5", return_value={"log_enabled": True, "log_level": "info"}):
                    logging_setup.setup()
                    logging_setup.info("mensaje de prueba Fase 5")
                    lines = logging_setup.tail(10)
                    self.assertTrue(any("mensaje de prueba Fase 5" in line for line in lines))
                    self.assertTrue((logs / "clipflow.log").exists())
                    self.assertEqual(logging_setup.status()["lines"], len(lines))
            finally:
                for h in list(root.handlers):
                    if h not in before:
                        root.removeHandler(h)
                        h.close()
                logging_setup._CONFIGURED = old_configured


if __name__ == "__main__":
    unittest.main()
