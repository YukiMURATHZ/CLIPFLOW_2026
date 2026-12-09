import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import audio_fx, captions, media, settings, templates, zoom


class Phase4Tests(unittest.TestCase):
    def test_silence_trim_remap_and_duration(self):
        # 10s media with a 2s silence from 4-6 => remove 1.4s keeping 0.3s each side? build_trim_plan uses keep_s split
        plan = audio_fx.build_trim_plan(10.0, [{"start": 4.0, "end": 6.0}], min_silence=0.8, keep_s=0.3, min_output_s=2.0)
        self.assertGreater(plan["removed_seconds"], 0.1)
        self.assertAlmostEqual(plan["output_duration"], 10.0 - plan["removed_seconds"], places=2)
        # remap points before, inside removed, after
        self.assertAlmostEqual(audio_fx.remap_time(1.0, plan), 1.0, places=2)
        t_mid = audio_fx.remap_time(5.0, plan)
        self.assertTrue(0.0 <= t_mid <= plan["output_duration"])
        t_after = audio_fx.remap_time(8.0, plan)
        self.assertAlmostEqual(t_after, 8.0 - plan["removed_seconds"], places=2)
        # remap subtitle ranges keeps duration consistency
        ranges = [{"start": 0.0, "end": 3.9, "words": [{"text":"a","start":0.0,"end":1.0}]},
                  {"start": 6.2, "end": 9.0, "words": [{"text":"b","start":6.2,"end":7.0}]}]
        out = audio_fx.remap_ranges(ranges, plan, min_dur=0.05)
        self.assertTrue(all(r["end"] <= plan["output_duration"] + 0.01 for r in out))
        self.assertTrue(all(r["end"] - r["start"] >= 0.05 for r in out))

    def test_zoom_crop_clamped_inside_frame(self):
        crop_path = [{"t":0.0,"x":10,"y":20,"w":608,"h":1080}, {"t":1.0,"x":500,"y":20,"w":608,"h":1080}]
        windows = [{"start":0.0,"peak":0.2,"end":0.4,"in_d":0.12,"hold_d":0.06,"out_d":0.07,"amount":0.1}]
        out = zoom.apply_zoom_to_crop_path(crop_path, frame_w=1920, frame_h=1080, windows=windows)
        for p in out:
            self.assertGreaterEqual(p["x"], 0.0)
            self.assertGreaterEqual(p["y"], 0.0)
            self.assertLessEqual(p["x"] + p["w"], 1920.001)
            self.assertLessEqual(p["y"] + p["h"], 1080.001)
            self.assertGreaterEqual(p["w"], 16)
            self.assertGreaterEqual(p["h"], 16)

    def test_template_validation_and_predefined(self):
        t = templates.normalize_template({"id":"x","name":"Mi","font_size":999,"outline":-2,"position":"bad","animation":"bad","primary_color":"zzz"})
        self.assertEqual(t["font_size"], 120)
        self.assertEqual(t["outline"], 0)
        self.assertEqual(t["position"], "bottom")
        self.assertEqual(t["animation"], "none")
        self.assertTrue(t["primary_color"].startswith("#"))
        self.assertTrue(templates.get_template("minimal")["predefined"])

    def test_ffmpeg_filter_escape_windows(self):
        s = captions.ffmpeg_filter_escape(r"C:\Users\dm082\Videos\My Clip.ass")
        self.assertIn("C\\:/Users/dm082/Videos/My\\ Clip.ass", s.replace("\\\\", "\\"))
        self.assertNotIn("C:", s.replace("C\\:", ""))

    def test_detect_filters_missing(self):
        with mock.patch("clipflow.audio_fx.run") as m:
            m.return_value = mock.Mock(stdout="... loudnorm ...", stderr="")
            filters = audio_fx.detect_ffmpeg_filters(force=True)
            self.assertTrue(filters["loudnorm"])
            self.assertFalse(filters["arnndn"])

    def test_normalize_intro_outro_needs_video(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "bad.txt"
            src.write_text("nope", encoding="utf-8")
            ok, err = audio_fx.normalize_media_to_vertical(src, Path(td)/"out.mp4")
            self.assertFalse(ok)
            self.assertTrue(err)


    def test_escape_is_centralized(self):
        path = r"C:\Users\dm082\Videos\My Clip.ass"
        s = audio_fx.ffmpeg_filter_escape(path)
        self.assertTrue(s.startswith("C\\:/Users/dm082/Videos/My\\ Clip.ass"), s)
        self.assertFalse(s.startswith("C\\\\:"), s)
        self.assertEqual(captions.ffmpeg_filter_escape(path), s)

    def test_denoise_filter_modes_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            models = Path(td) / "models"
            models.mkdir()
            with mock.patch.object(audio_fx.config, "MODELS", models):
                warnings = []
                self.assertEqual(audio_fx.denoise_filter("off", {}, warnings), "")
                self.assertEqual(audio_fx.denoise_filter("afftdn", {"afftdn": True}, warnings), "afftdn=nf=-25")
                # sin modelo, arnndn se omite con aviso
                self.assertEqual(audio_fx.denoise_filter("arnndn", {"arnndn": True}, warnings), "")
                self.assertTrue(warnings)
                (models / "arnndn-model.onnx").write_bytes(b"x" * 100)
                f = audio_fx.denoise_filter("arnndn", {"arnndn": True}, [])
                self.assertIn("arnndn=m=", f)
                self.assertIn("arnndn-model.onnx", f)

    def test_loudnorm_filter_sanitizes_silent_measurements(self):
        bad = {"input_i": "-inf", "input_tp": "-inf", "input_lra": "0.0",
               "input_thresh": "-inf", "target_offset": "0.0"}
        f = audio_fx.loudnorm_filter(i=-14.0, tp=-1.5, lra=11.0, measured=bad)
        self.assertNotIn("measured_I", f)
        self.assertTrue(f.startswith("loudnorm=I=-14.0"))
        good = {"input_i": "-20.0", "input_tp": "-5.0", "input_lra": "5.0",
                "input_thresh": "-30.0", "target_offset": "0.0"}
        f2 = audio_fx.loudnorm_filter(i=-14.0, tp=-1.5, lra=11.0, measured=good)
        self.assertIn("measured_I=-20.0", f2)

    def test_phase4_defaults_are_conservative(self):
        with mock.patch.object(settings, "load", return_value={}), \
             mock.patch.dict("os.environ", {}, clear=True):
            p4 = settings.phase4()
        self.assertTrue(p4["enabled"])
        self.assertEqual(p4["subtitle_template"], "minimal")
        self.assertTrue(p4["audio_loudnorm_enabled"])
        for key in ("brand_enabled", "brand_logo_enabled", "brand_intro_enabled", "brand_outro_enabled",
                    "zoom_enabled", "subtitle_keywords", "subtitle_emojis", "audio_denoise_enabled",
                    "audio_silence_trim_enabled", "audio_music_enabled", "progress_bar_enabled"):
            self.assertFalse(p4[key], key)

    def test_template_crud_keeps_predefined(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(templates, "_templates_path", return_value=Path(td) / "templates.json"):
                saved = templates.save_template({"id": "", "name": "Mine", "font_size": 999, "position": "bad"})
                self.assertTrue(saved["id"].startswith("u-"))
                names = [t["id"] for t in templates.list_templates()]
                self.assertIn("minimal", names)
                self.assertIn(saved["id"], names)
                ok, err = templates.delete_template("minimal")
                self.assertFalse(ok)
                self.assertTrue(err)
                ok, _ = templates.delete_template(saved["id"])
                self.assertTrue(ok)

    def test_music_path_is_restricted_to_data(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "data"
            music = data / "music"
            music.mkdir(parents=True)
            (music / "track.mp3").write_bytes(b"x" * 100)
            with mock.patch.object(media.config, "DATA", data), \
                 mock.patch.object(media.config, "MUSIC", music):
                warnings = []
                p = media._resolve_music_path({"audio_music_enabled": True, "audio_music_track": "track.mp3"}, warnings)
                self.assertEqual(p.name, "track.mp3")
                self.assertIsNone(media._resolve_music_path(
                    {"audio_music_enabled": True, "audio_music_track": "../outside.mp3"}, warnings))
                self.assertTrue(warnings)
                self.assertIsNone(media._resolve_music_path(
                    {"audio_music_enabled": True, "audio_music_track": ""}, warnings))

    def test_progress_bar_uses_valid_ffmpeg_height_var(self):
        f = media._build_progress_filter(10.0, position="bottom", height=6, color="#FFD54A")
        self.assertIn("y=ih-6", f)
        self.assertNotIn("y=H-", f)
        self.assertIn("0xFFD54AFF", f)
        self.assertIn("iw*0.0500", f)
        self.assertIn("enable='gte(t,", f)
        self.assertEqual(f.count("drawbox="), 20)
        top = media._build_progress_filter(10.0, position="top", height=6, color="#abc")
        self.assertIn("y=0", top)

    def test_zoom_windows_are_short_and_capped(self):
        phrases = [{"text": "hola", "start": 1.0, "end": 2.0},
                   {"text": "wow!", "start": 9.0, "end": 10.0},
                   {"text": "remate!", "start": 18.0, "end": 19.0}]
        wins = zoom.compute_zoom_windows(30.0, phrases, enabled=True, amount_pct=10,
                                         min_gap_s=8.0, max_per_clip=2)
        self.assertTrue(0 < len(wins) <= 2)
        for w in wins:
            self.assertLessEqual(w["end"] - w["start"], 0.251)
            self.assertEqual(w["amount"], 0.1)

    def test_denoise_is_applied_before_silence_trim(self):
        order: list[str] = []
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = root / "work"
            work.mkdir()
            raw = root / "raw.mp4"
            raw.write_bytes(b"raw")

            def fake_run(cmd, **kw):
                out = Path(cmd[-1])
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(b"v" * 2000)
                if "-af" in cmd and "afftdn" in cmd[cmd.index("-af") + 1]:
                    order.append("denoise")
                elif "body.mp4" in str(out):
                    order.append("body")
                return mock.Mock(returncode=0, stderr="", stdout="")

            def fake_detect(path, **kw):
                order.append("detect")
                self.assertTrue(str(path).endswith("denoised_input.mp4"), path)
                return [{"start": 1.0, "end": 2.0}]

            def fake_trim(src, dst, plan, **kw):
                order.append("trim")
                self.assertTrue(str(src).endswith("denoised_input.mp4"), src)
                Path(dst).write_bytes(b"trimmed")
                return True, ""

            def fake_write_ass(*args, **kwargs):
                return {}

            p4 = {
                "enabled": True, "audio_denoise_enabled": True, "audio_denoise_mode": "afftdn",
                "audio_silence_trim_enabled": True, "audio_loudnorm_enabled": True,
                "audio_music_enabled": False, "brand_enabled": False, "zoom_enabled": False,
                "progress_bar_enabled": False, "subtitle_keywords": False, "subtitle_emojis": False,
            }
            all_filters = {k: True for k in ("loudnorm", "afftdn", "arnndn", "sidechaincompress", "silencedetect", "silenceremove")}
            measured = {"input_i": "-20", "input_tp": "-5", "input_lra": "5",
                        "input_thresh": "-30", "target_offset": "0"}
            with mock.patch.object(media.audio_fx if hasattr(media, "audio_fx") else audio_fx, "probe_media",
                                   return_value={"duration": 5.0, "audio": True, "video": True}), \
                 mock.patch.object(media, "probe_duration", return_value=5.0), \
                 mock.patch.object(media, "has_audio", return_value=True), \
                 mock.patch.object(audio_fx, "detect_ffmpeg_filters", return_value=all_filters), \
                 mock.patch.object(audio_fx, "denoise_filter", return_value="afftdn=nf=-25"), \
                 mock.patch.object(audio_fx, "detect_silences", side_effect=fake_detect), \
                 mock.patch.object(audio_fx, "build_trim_plan", return_value={
                     "duration": 5.0, "kept_segments": [{"start": 0.0, "end": 4.0}],
                     "silences": [{"start": 1.0, "end": 2.0}], "removed_seconds": 1.0,
                     "output_duration": 4.0}), \
                 mock.patch.object(audio_fx, "apply_trim_plan", side_effect=fake_trim), \
                 mock.patch.object(audio_fx, "measure_loudnorm", return_value=measured), \
                 mock.patch.object(media, "run", side_effect=fake_run), \
                 mock.patch.object(captions, "write_ass", side_effect=fake_write_ass), \
                 mock.patch("clipflow.reframe.build_filter", return_value={
                     "filter": "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30",
                     "mode_used": "center", "detector_used": "none", "fallback": False, "reason": "ok"}):
                media.render_clip(raw, "T", "H", root / "out.mp4", work,
                                  layout="center",
                                  words=[{"text": "hola", "start": 0.0, "end": 1.0}],
                                  phase4=p4)
        self.assertEqual(order[:3], ["denoise", "detect", "trim"], order)
        self.assertIn("body", order)


if __name__ == "__main__":
    unittest.main()
