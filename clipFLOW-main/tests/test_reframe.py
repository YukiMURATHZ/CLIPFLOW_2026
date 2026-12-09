import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from clipflow import config, facecam, reframe, reframe_check


def _fake_face(x=800.0, y=400.0, w=200.0, h=200.0, *, ident="", landmarks=None):
    fw, fh = 1920.0, 1080.0
    return {
        "id": ident,
        "x": x, "y": y, "w": w, "h": h,
        "cx": x + w / 2, "cy": y + h / 2,
        "area": w * h, "score": 0.9,
        "frame_w": fw, "frame_h": fh,
        "landmarks": landmarks or {},
    }


def _p2(**overrides):
    base = {
        "enabled": True,
        "mode_default": "auto",
        "detector": "auto",
        "sample_fps": 5,
        "smoothing": "moving_average",
        "smoothing_window": 9,
        "dead_zone_pct": 8,
        "speaker_priority": True,
        "facecam_padding_pct": 8,
    }
    base.update(overrides)
    return base


class TestReframeHelpers(unittest.TestCase):
    def test_clamp_rect_bounds(self):
        r = facecam.clamp_rect({"x": -1, "y": 0.2, "w": 2, "h": 0.1})
        self.assertGreaterEqual(r["x"], 0.0)
        self.assertGreaterEqual(r["y"], 0.0)
        self.assertLessEqual(r["x"] + r["w"], 1.0)
        self.assertLessEqual(r["y"] + r["h"], 1.0)
        self.assertGreaterEqual(r["w"], 0.05)
        self.assertGreaterEqual(r["h"], 0.05)

    def test_smooth_centers_dead_zone(self):
        pts = [
            {"t": 0.0, "cx": 100.0, "cy": 100.0},
            {"t": 0.5, "cx": 101.0, "cy": 101.0},  # small move inside dead zone
            {"t": 1.0, "cx": 140.0, "cy": 140.0},
        ]
        out = reframe.smooth_centers(pts, mode="moving_average", window=1, dead_zone_pct=10, frame_w=1000, frame_h=1000)
        self.assertEqual(out[0]["scx"], 100.0)
        self.assertEqual(out[1]["scx"], 100.0)  # held by dead zone
        self.assertNotEqual(out[2]["scx"], 100.0)

    def test_smooth_centers_resets_on_scene_cut(self):
        pts = [
            {"t": 0.0, "cx": 100.0, "cy": 100.0},
            {"t": 0.5, "cx": 110.0, "cy": 100.0},
            {"t": 1.0, "cx": 500.0, "cy": 100.0, "scene_cut": True},
            {"t": 1.5, "cx": 510.0, "cy": 100.0},
        ]
        out = reframe.smooth_centers(pts, mode="moving_average", window=3, dead_zone_pct=0, frame_w=1920, frame_h=1080)
        self.assertGreater(out[2]["scx"], 400.0)

    def test_voice_at_uses_half_second_samples(self):
        windows = [0.0, 1.0, 0.0, 1.0, 0.0]
        self.assertAlmostEqual(reframe._voice_at(windows, 1.0), 2.0 / 3.0, places=3)
        self.assertAlmostEqual(reframe._voice_at(windows, 0.5), 1.0 / 3.0, places=3)
        self.assertEqual(reframe._voice_at([], 1.0), 0.0)

    def test_select_speaker_face_uses_mouth_motion(self):
        prev = _fake_face(landmarks={3: (0.0, 0.0), 4: (10.0, 0.0)})
        quiet = _fake_face(ident="quiet", landmarks={3: (0.0, 0.0), 4: (10.0, 0.0)})
        moving = _fake_face(ident="moving", landmarks={3: (0.0, 0.0), 4: (100.0, 0.0)})
        chosen = reframe.select_speaker_face([quiet, moving], prev, 1.0)
        self.assertEqual(chosen["id"], "moving")

    def test_compute_crop_path_stays_inside_frame_and_is_vertical(self):
        pts = [{"t": 0.0, "cx": 960.0, "cy": 540.0}]
        path = reframe.compute_crop_path(pts, frame_w=1920, frame_h=1080)
        self.assertEqual(len(path), 1)
        p = path[0]
        self.assertGreaterEqual(p["x"], 0.0)
        self.assertGreaterEqual(p["y"], 0.0)
        self.assertLessEqual(p["x"] + p["w"], 1920.001)
        self.assertLessEqual(p["y"] + p["h"], 1080.001)
        self.assertAlmostEqual(p["w"] / p["h"], 1080 / 1920, places=3)

    def test_build_filter_center_and_missing_opencv(self):
        with mock.patch.object(reframe.settings, "phase2", return_value=_p2()):
            centered = reframe.build_filter("center", "src", 0.0, 10.0, "video.mp4")
            self.assertEqual(centered["mode_used"], "center")
            self.assertIn("crop=1080:1920", centered["filter"])
            with mock.patch.object(reframe, "dependency_status", return_value={"opencv": False}):
                fallback = reframe.build_filter("auto", "src", 0.0, 10.0, "video.mp4")
            self.assertTrue(fallback["fallback"])
            self.assertEqual(fallback["reason"], "falta_opencv")
            self.assertEqual(fallback["mode_used"], "center")

    def test_build_filter_streamer_without_preset_falls_back(self):
        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "src.mp4"
            subprocess.run(
                [config.ffmpeg(), "-y", "-loglevel", "error",
                 "-f", "lavfi", "-i", "color=c=0x202030:s=320x180:d=1",
                 "-c:v", "libx264", "-preset", "ultrafast", str(video)],
                capture_output=True, timeout=60,
            )
            self.assertTrue(video.exists())
            with mock.patch.object(reframe.settings, "phase2", return_value=_p2()), \
                 mock.patch.object(reframe.facecam, "get_preset", return_value=None):
                out = reframe.build_filter("streamer", "src", 0.0, 0.5, video)
            self.assertTrue(out["fallback"])
            self.assertEqual(out["reason"], "sin_facecam")

    def test_build_filter_dynamic_quotes_expressions(self):
        # El reencuadre dinámico genera if(lte(t,1.000),...) con comas:
        # sin comillas alrededor de x/y, FFmpeg parte la cadena y falla.
        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "src.mp4"
            subprocess.run(
                [config.ffmpeg(), "-y", "-loglevel", "error",
                 "-f", "lavfi", "-i", "testsrc2=size=320x180:d=1",
                 "-c:v", "libx264", "-preset", "ultrafast", str(video)],
                capture_output=True, timeout=60,
            )
            self.assertTrue(video.exists())
            frame = np.zeros((180, 320, 3), dtype=np.uint8)
            calls = {"n": 0}

            def _faces(_frame, _det):
                cx = 60.0 + 4.0 * calls["n"]
                calls["n"] += 1
                face = _fake_face(x=cx, y=40.0, w=60.0, h=60.0)
                face["frame_w"], face["frame_h"] = 320.0, 180.0
                return [face], "haar"

            with mock.patch.object(reframe.settings, "phase2", return_value=_p2()), \
                 mock.patch.object(reframe, "dependency_status", return_value={"opencv": True}), \
                 mock.patch.object(reframe, "_scene_change_times", return_value=[]), \
                 mock.patch.object(reframe, "_voice_windows", return_value=[]), \
                 mock.patch.object(reframe, "_read_frame_at", return_value=frame), \
                 mock.patch.object(reframe, "detect_faces", side_effect=_faces):
                out = reframe.build_filter("auto", "src", 0.0, 4.0, video)
            self.assertFalse(out["fallback"], out)
            self.assertIn(":'", out["filter"])
            r = subprocess.run(
                [config.ffmpeg(), "-y", "-loglevel", "error",
                 "-f", "lavfi", "-t", "1", "-i", "testsrc2=size=320x180:rate=10",
                 "-vf", out["filter"], "-f", "null", "-"],
                capture_output=True, timeout=60,
            )
            self.assertEqual(r.returncode, 0, (r.stderr or b"")[-400:])

    def test_sample_faces_with_mocked_detector(self):
        face = _fake_face()
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        with mock.patch.object(reframe.settings, "phase2", return_value=_p2()), \
             mock.patch.object(reframe, "dependency_status", return_value={"opencv": True}), \
             mock.patch.object(reframe, "_read_frame_at", return_value=frame), \
             mock.patch.object(reframe, "detect_faces",
                               side_effect=[([face], "haar"), ([], "haar"), ([face], "haar")]):
            samples, detector = reframe.sample_faces("video.mp4", 0.0, 0.4)
        self.assertEqual(len(samples), 3)
        self.assertEqual(detector, "haar")
        self.assertEqual(sum(1 for s in samples if s["faces"]), 2)
        self.assertEqual(samples[1]["cx"], None)

    def test_sample_faces_without_opencv_is_safe(self):
        with mock.patch.object(reframe, "dependency_status", return_value={"opencv": False}):
            samples, detector = reframe.sample_faces("video.mp4", 0.0, 2.0)
        self.assertEqual(samples, [])
        self.assertEqual(detector, "none")

    def test_reframe_check_reports_fallback_without_faces(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "video.mp4"
            video.write_bytes(b"fake")
            with mock.patch.object(sys, "argv", ["reframe_check", str(video), "--seconds", "1"]), \
                 mock.patch.object(reframe_check.media, "probe_duration", return_value=2.0), \
                 mock.patch.object(reframe_check.reframe, "sample_faces",
                                   return_value=([{"faces": []}, {"faces": []}], "yunet")), \
                 contextlib.redirect_stdout(out):
                rc = reframe_check.main()
        data = json.loads(out.getvalue())
        self.assertEqual(rc, 0)
        self.assertTrue(data["fallback"])
        self.assertEqual(data["reason"], "sin_caras_detectadas")

    def test_facecam_preset_per_channel(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(facecam, "_path", return_value=Path(td) / "presets.json"):
                key = facecam.normalize_source("https://youtu.be/VIDEO123")
                self.assertEqual(key, "youtube:video123")
                self.assertEqual(facecam.normalize_source("https://twitch.tv/canal"), "twitch:canal")
                self.assertEqual(facecam.normalize_source("C:/videos/mi.mp4"), "local:mi")
                saved = facecam.save_preset("https://youtu.be/VIDEO123", {"x": 0.7, "y": 0.1, "w": 0.25, "h": 0.2})
                self.assertEqual(saved["channel"], key)
                loaded = facecam.get_preset("https://youtu.be/VIDEO123")
                self.assertAlmostEqual(loaded["rect"]["x"], 0.7, places=4)
                self.assertTrue(facecam.delete_preset("https://youtu.be/VIDEO123"))
                self.assertIsNone(facecam.get_preset("https://youtu.be/VIDEO123"))


if __name__ == "__main__":
    unittest.main()
