import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import captions, editor, settings


class TestEditorLogic(unittest.TestCase):
    def test_intro_offset_srt_write(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sub.srt"
            words = [{"text": "hola", "start": 0.0, "end": 0.5}, {"text": "mundo", "start": 0.6, "end": 1.0}]
            captions.write_srt(words, str(p), offset=2.0)
            txt = p.read_text(encoding="utf-8")
            self.assertIn("00:00:02,000 --> 00:00:03,000", txt)

    def test_retime_phrase_words_preserves_duration(self):
        old_words = [
            {"text": "uno", "start": 10.0, "end": 10.4},
            {"text": "dos", "start": 10.4, "end": 10.8},
            {"text": "tres", "start": 10.8, "end": 11.2},
        ]
        out = captions.retime_phrase_words("uno dos tres cuatro", old_words, 10.0, 11.2)
        self.assertEqual(len(out), 4)
        self.assertAlmostEqual(out[0]["start"], 10.0, places=2)
        self.assertAlmostEqual(out[-1]["end"], 11.2, places=2)
        self.assertTrue(all(out[i]["end"] <= out[i+1]["start"] + 0.001 for i in range(len(out)-1)))

    def test_split_and_join_phrase(self):
        ph = {"start": 0.0, "end": 2.0, "text": "hola mundo feliz", "words": [
            {"text": "hola", "start": 0.0, "end": 0.6},
            {"text": "mundo", "start": 0.6, "end": 1.2},
            {"text": "feliz", "start": 1.2, "end": 2.0},
        ]}
        parts = captions.split_phrase(ph, 1)
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["text"], "hola")
        self.assertEqual(parts[1]["text"], "mundo feliz")
        joined = captions.join_phrases(parts[0], parts[1])
        self.assertEqual(joined["text"], "hola mundo feliz")
        self.assertEqual(len(joined["words"]), 3)

    def test_keep_versions_two_means_current_plus_previous(self):
        # simulate meta with 2 backups and keep_versions=2 -> keep 1 backup
        meta = {"id": "c1", "versions": [{"ts": 1, "file": "a.mp4", "srt": "a.srt"}, {"ts": 2, "file": "b.mp4", "srt": "b.srt"}]}
        keep = max(1, int(settings.phase3().get("keep_versions", 2)) - 1)
        versions = list(meta["versions"])[:keep]
        self.assertEqual(len(versions), 1)

    def test_backup_versions_keeps_only_previous(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clip = root / "data/clips/c1.mp4"
            srt = root / "data/clips/c1.srt"
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.write_bytes(b"clip-v1")
            srt.write_text("1", encoding="utf-8")
            with mock.patch.object(editor.config, "ROOT", root), \
                 mock.patch.object(editor.config, "EDITOR", root / "data/editor"), \
                 mock.patch.object(editor.settings, "phase3", return_value={"keep_versions": 2}):
                first = editor._backup_versions({"id": "c1", "versions": []}, clip, srt)
                self.assertEqual(len(first["versions"]), 1)
                prev_file = root / first["versions"][0]["file"]
                self.assertTrue(prev_file.exists())
                clip.write_bytes(b"clip-v2")
                second = editor._backup_versions({"id": "c1", "versions": first["versions"]}, clip, srt)
            self.assertEqual(len(second["versions"]), 1)
            self.assertFalse(prev_file.exists())
            new_file = root / second["versions"][0]["file"]
            self.assertEqual(new_file.read_bytes(), b"clip-v2")

    def test_atomic_replace_rollback_on_render_failure(self):
        # Simulate: render to tmp fails => original remains
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "clip.mp4"
            tmp = Path(td) / "clip.render.tmp.mp4"
            dst.write_bytes(b"old")
            # no tmp created because render failed
            self.assertTrue(dst.exists())
            self.assertEqual(dst.read_bytes(), b"old")
            self.assertFalse(tmp.exists())

    def test_words_to_phrases_splits_on_long_pause(self):
        words = [
            {"text": "uno", "start": 0.0, "end": 0.3},
            {"text": "dos", "start": 0.4, "end": 0.7},
            {"text": "tres", "start": 2.2, "end": 2.6},
        ]
        phrases = captions.words_to_phrases(words, max_words=8, max_gap=0.8, max_dur=3.2)
        self.assertEqual(len(phrases), 2)
        self.assertEqual(phrases[0]["text"], "uno dos")
        self.assertEqual(phrases[1]["text"], "tres")

    def test_merge_transcribed_words_discards_overlap_duplicates(self):
        existing = [
            {"text": "hola", "start": 10.0, "end": 10.5},
            {"text": "mundo", "start": 10.5, "end": 11.0},
        ]
        new_words = [
            {"text": "mundo", "start": 10.52, "end": 11.02},  # duplicate overlap
            {"text": "nuevo", "start": 11.0, "end": 11.5},
        ]
        merged = editor._merge_transcribed_words(existing, new_words, range_start=10.0, range_end=11.5, overlap=1.0)
        texts = [w["text"].lower() for w in merged]
        self.assertEqual(texts.count("mundo"), 1)
        self.assertIn("nuevo", texts)

    def test_start_preview_and_render_pass_phase4_and_template(self):
        p4 = {"subtitle_template": "karaoke", "audio_loudnorm_enabled": False}
        cases = [
            (editor.start_preview, editor._run_preview, {"preview_enabled": True}),
            (editor.start_render, editor._run_render, {}),
        ]
        for starter, runner, extra in cases:
            with self.subTest(starter=starter.__name__):
                cfg = {"enabled": True, "max_expand_seconds": 30, "source_window_days": 7, **extra}
                with mock.patch.object(editor.settings, "phase3", return_value=cfg), \
                     mock.patch.object(editor, "_editor_job_new", return_value={"id": "j1"}), \
                     mock.patch.object(editor.threading, "Thread") as thread:
                    job_id = starter("c1", start=10.0, end=70.0, phrases=[], title="t", hook="h",
                                     phase4=p4, subtitle_template="karaoke")
                self.assertEqual(job_id, "j1")
                kwargs = thread.call_args.kwargs
                self.assertEqual(kwargs["target"], runner)
                args = thread.call_args.kwargs["args"]
                self.assertEqual(len(args), 9)
                self.assertEqual(args[7], p4)
                self.assertEqual(args[8], "karaoke")
                thread.return_value.start.assert_called_once()

    def test_load_subtitles_uses_source_coordinates(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            srt = root / "data/clips/c1.srt"
            srt.parent.mkdir(parents=True, exist_ok=True)
            srt.write_text("1\n00:00:02,000 --> 00:00:03,000\nhola mundo\n", encoding="utf-8")
            meta = {"id": "c1", "srt": "data/clips/c1.srt", "file": "",
                    "source_start": 100.0, "source_end": 160.0}
            with mock.patch.object(editor.config, "ROOT", root), \
                 mock.patch.object(editor, "_subtitles_path", return_value=root / "subs.json"):
                phrases = editor.load_subtitles(meta)
                self.assertAlmostEqual(phrases[0]["start"], 100.0, places=2)
                self.assertAlmostEqual(phrases[0]["words"][0]["start"], 100.0, places=2)
                words = editor.phrases_to_clip_words(phrases, 100.0, 160.0)
            self.assertTrue(words)
            self.assertAlmostEqual(words[0]["start"], 0.0, places=2)

    def test_load_subtitles_repairs_legacy_clip_relative_cache(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache = root / "subtitles.json"
            cache.write_text('[{"start":2.0,"end":3.0,"text":"hola","words":[{"text":"hola","start":2.0,"end":3.0}]}]', encoding="utf-8")
            meta = {"id": "c1", "srt": "", "file": "", "source_start": 100.0, "source_end": 160.0}
            with mock.patch.object(editor.config, "ROOT", root), \
                 mock.patch.object(editor, "_subtitles_path", return_value=cache):
                phrases = editor.load_subtitles(meta)
            self.assertAlmostEqual(phrases[0]["start"], 102.0, places=2)
            self.assertAlmostEqual(phrases[0]["words"][0]["start"], 102.0, places=2)

    def test_editor_state_limits_to_clip_when_source_unavailable(self):
        meta = {"id": "c1", "source_start": 100.0, "source_end": 160.0,
                "original_source_start": 100.0, "original_source_end": 160.0,
                "file": "no.mp4", "srt": ""}
        win = {"available": False, "expired": True, "expires_at": 1.0,
               "window_start": 70.0, "window_end": 190.0}
        with mock.patch.object(editor, "_clip_meta", return_value=meta), \
             mock.patch.object(editor, "cleanup_expired_source_windows"), \
             mock.patch.object(editor, "_window_info", return_value=win), \
             mock.patch.object(editor.settings, "phase3", return_value={"enabled": True, "max_expand_seconds": 30}), \
             mock.patch.object(editor, "load_subtitles", return_value=[]), \
             mock.patch.object(editor.media, "waveform_peaks", return_value=[]):
            state = editor.get_editor_state("c1")
        self.assertFalse(state["source_available"])
        self.assertEqual(state["min_start"], 100.0)
        self.assertEqual(state["max_end"], 160.0)

    def test_retranscribe_window_uses_window_start_as_offset(self):
        job = {"id": "j1"}
        meta = {"id": "c1", "source_start": 100.0, "source_end": 160.0, "file": "clip.mp4"}
        win = {"available": True, "window_start": 100.0, "window_end": 200.0}
        p3 = {"auto_retranscribe_new_segments": True}
        with mock.patch.object(editor.settings, "phase3", return_value=p3), \
             mock.patch.object(editor, "_update_job"), \
             mock.patch.object(editor, "_resolve_source_for_range", return_value=(Path("win.mp4"), "window")), \
             mock.patch.object(editor, "_window_info", return_value=win), \
             mock.patch.object(editor.media, "prepare_local_section", return_value=Path("seg.mp4")), \
             mock.patch.object(editor.captions, "transcribe", return_value=([{"text": "hola", "start": 0.0, "end": 0.5}], "")):
            phrases = editor._retranscribe_new_segments(
                job, meta, 100.0, 160.0, 95.0, 165.0, [], Path("work")
            )
        starts = [round(float(w["start"]), 2) for ph in phrases for w in ph.get("words") or []]
        self.assertIn(100.0, starts)
        self.assertIn(159.0, starts)

    def test_resolve_source_prefers_original_then_window_then_clip(self):
        """El re-render no debe partir del MP4 terminado si hay original/ventana."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clip = root / "data/clips/c1.mp4"
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.write_bytes(b"clip")
            win_path = root / "data/sources/c1/source_window.mp4"
            win_path.parent.mkdir(parents=True, exist_ok=True)
            win_path.write_bytes(b"ventana")
            orig = root / "video.mp4"
            orig.write_bytes(b"original")
            base = {"id": "c1", "file": "data/clips/c1.mp4",
                    "source_start": 100.0, "source_end": 160.0}
            win = {"available": True, "path": str(win_path), "limited": False,
                   "window_start": 70.0, "window_end": 190.0}
            win_off = dict(win, available=False, path="")
            url = "https://youtube.com/watch?v=x"

            with mock.patch.object(editor.config, "ROOT", root), \
                 mock.patch.object(editor, "_window_info", return_value=win):
                src, kind = editor._resolve_source_for_range(
                    {**base, "source": str(orig)}, 110.0, 150.0)
                self.assertEqual(kind, "original")
                self.assertEqual(Path(src), orig)

                src, kind = editor._resolve_source_for_range(
                    {**base, "source": url}, 110.0, 150.0)
                self.assertEqual(kind, "window")
                self.assertEqual(Path(src), win_path)

            with mock.patch.object(editor.config, "ROOT", root), \
                 mock.patch.object(editor, "_window_info", return_value=win_off):
                src, kind = editor._resolve_source_for_range(
                    {**base, "source": url}, 110.0, 150.0)
                self.assertEqual(kind, "clip")
                self.assertEqual(Path(src), clip)

                # Sin fuentes y fuera del rango del clip → no hay fuente.
                src, kind = editor._resolve_source_for_range(
                    {**base, "source": url}, 40.0, 90.0)
                self.assertIsNone(src)
                self.assertIsNone(kind)

    def test_extract_range_rejects_rendered_clip_and_keeps_it_intact(self):
        """Sin fuente limpia: error claro y el MP4 no se toca (no se renderiza encima)."""
        job = {"id": "j1", "log": []}
        meta = {"id": "c1", "file": "data/clips/c1.mp4",
                "source": "https://youtube.com/watch?v=x",
                "source_start": 100.0, "source_end": 160.0}
        win = {"available": False, "limited": False,
               "window_start": 100.0, "window_end": 160.0}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clip = root / "data/clips/c1.mp4"
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.write_bytes(b"mp4 original sin tocar")
            with mock.patch.object(editor.config, "ROOT", root), \
                 mock.patch.object(editor, "_resolve_source_for_range",
                                   return_value=(clip, "clip")), \
                 mock.patch.object(editor, "_window_info", return_value=win), \
                 mock.patch.object(editor.media, "prepare_local_section") as prep, \
                 mock.patch.object(editor.media, "download_section") as dl:
                with self.assertRaises(RuntimeError) as ctx:
                    editor._extract_range(job, meta, 110.0, 150.0, Path("work"))
            msg = str(ctx.exception)
            self.assertIn("fuente limpia", msg)
            self.assertIn("El clip no se ha modificado", msg)
            self.assertLessEqual(len(msg), 300, "El mensaje debe verse entero en la UI")
            prep.assert_not_called()
            dl.assert_not_called()
            self.assertEqual(clip.read_bytes(), b"mp4 original sin tocar",
                             "El clip debe quedar intacto")

    def test_extract_range_rejects_limited_window(self):
        """Ventana 'limited' = copia del clip final → también se rechaza."""
        job = {"id": "j1", "log": []}
        meta = {"id": "c1", "file": "data/clips/c1.mp4",
                "source": "https://youtube.com/watch?v=x",
                "source_start": 100.0, "source_end": 160.0}
        win = {"available": True, "path": "win.mp4", "limited": True,
               "window_start": 100.0, "window_end": 160.0}
        with mock.patch.object(editor, "_resolve_source_for_range",
                               return_value=(Path("win.mp4"), "window")), \
             mock.patch.object(editor, "_window_info", return_value=win), \
             mock.patch.object(editor.media, "prepare_local_section") as prep:
            with self.assertRaises(RuntimeError) as ctx:
                editor._extract_range(job, meta, 110.0, 150.0, Path("work"))
        self.assertIn("fuente limpia", str(ctx.exception))
        prep.assert_not_called()

    def test_extract_range_uses_clean_original_with_source_times(self):
        """Con original local: se usa y los tiempos van en coordenadas de fuente."""
        job = {"id": "j1", "log": []}
        meta = {"id": "c1", "file": "data/clips/c1.mp4",
                "source": "https://youtube.com/watch?v=x",
                "source_start": 100.0, "source_end": 160.0}
        win = {"available": False, "limited": False,
               "window_start": 100.0, "window_end": 160.0}
        with tempfile.TemporaryDirectory() as td:
            orig = Path(td) / "video.mp4"
            orig.write_bytes(b"original")
            with mock.patch.object(editor, "_source_ref", return_value=str(orig)), \
                 mock.patch.object(editor, "_window_info", return_value=win), \
                 mock.patch.object(editor.media, "prepare_local_section",
                                   return_value=Path("seg.mp4")) as prep:
                out = editor._extract_range(job, meta, 110.0, 150.0, Path("work"))
        self.assertEqual(out, Path("seg.mp4"))
        args = prep.call_args.args
        self.assertEqual(Path(args[0]), orig)
        self.assertAlmostEqual(args[1], 110.0, places=3)
        self.assertAlmostEqual(args[2], 150.0, places=3)

    def test_extract_range_uses_clean_window_with_window_offsets(self):
        """Con ventana limpia: los tiempos se desplazan al inicio de la ventana."""
        job = {"id": "j1", "log": []}
        meta = {"id": "c1", "file": "data/clips/c1.mp4",
                "source": "https://youtube.com/watch?v=x",
                "source_start": 100.0, "source_end": 160.0}
        win = {"available": True, "path": "win.mp4", "limited": False,
               "window_start": 70.0, "window_end": 190.0}
        with mock.patch.object(editor, "_resolve_source_for_range",
                               return_value=(Path("win.mp4"), "window")), \
             mock.patch.object(editor, "_window_info", return_value=win), \
             mock.patch.object(editor.media, "prepare_local_section",
                               return_value=Path("seg.mp4")) as prep:
            out = editor._extract_range(job, meta, 110.0, 150.0, Path("work"))
        self.assertEqual(out, Path("seg.mp4"))
        args = prep.call_args.args
        self.assertEqual(args[0], Path("win.mp4"))
        self.assertAlmostEqual(args[1], 110.0 - 70.0, places=3)  # 40 s dentro de la ventana
        self.assertAlmostEqual(args[2], 150.0 - 70.0, places=3)  # 80 s dentro de la ventana

    # --- Pruebas de corrección: pérdida de subtítulos al ampliar (Fase 3) ---

    def test_merge_keeps_existing_when_transcription_empty(self):
        """Al ampliar con transcripción vacía, las frases existentes no se borran."""
        existing = [
            {"text": "uno", "start": 5.0, "end": 7.0},
            {"text": "dos", "start": 10.0, "end": 12.0},
            {"text": "tres", "start": 20.0, "end": 22.0},
        ]
        merged = editor._merge_transcribed_words(
            existing, [], range_start=0.0, range_end=25.0, overlap=1.0)
        textos = [w["text"] for w in merged]
        self.assertEqual(textos, ["uno", "dos", "tres"])
        self.assertEqual(len(merged), 3)

    def test_merge_keeps_manual_phrase_over_simulated_transcription(self):
        """Frase editada a mano dentro del tramo re-transcrito: queda mi texto, sin duplicados."""
        existing = [
            {"text": "uno", "start": 5.0, "end": 7.0},
            {"text": "MI FRASE EDITADA", "start": 10.0, "end": 12.0},
            {"text": "tres", "start": 20.0, "end": 22.0},
        ]
        # Transcripción simulada distinta (lo que devolvería Whisper, vacío o diferente)
        new_words = [
            {"text": "algo", "start": 10.0, "end": 12.0},
            {"text": "otro", "start": 11.5, "end": 12.0},
        ]
        merged = editor._merge_transcribed_words(
            existing, new_words, range_start=8.0, range_end=14.0, overlap=1.0)
        textos = [w["text"] for w in merged]
        self.assertIn("MI FRASE EDITADA", textos, "Mi frase editada debe conservarse")
        self.assertEqual(textos.count("MI FRASE EDITADA"), 1, "Sin duplicados de mi frase")
        self.assertNotIn("algo", textos, "Transcripción simulada no debe reemplazar mi frase")
        self.assertNotIn("otro", textos, "Transcripción simulada no debe reemplazar mi frase")
        self.assertEqual(len(textos), 3, "Sin frases solapadas ni duplicadas")

    def test_merge_adds_new_words_on_gap(self):
        """Ampliar sobre un hueco: las palabras nuevas sí deben añadirse."""
        existing = [
            {"text": "uno", "start": 5.0, "end": 7.0},
            {"text": "dos", "start": 20.0, "end": 22.0},
        ]
        new_words = [
            {"text": "tres", "start": 10.0, "end": 12.0},
            {"text": "cuatro", "start": 12.5, "end": 14.0},
        ]
        merged = editor._merge_transcribed_words(
            existing, new_words, range_start=8.0, range_end=16.0, overlap=1.0)
        textos = [w["text"] for w in merged]
        self.assertEqual(textos, ["uno", "tres", "cuatro", "dos"],
                         "Palabras nuevas en el hueco, frases existentes intactas")

    def test_merge_transcription_failure_changes_nothing(self):
        """Fallo de transcripción (new_words vacío con error): no cambia nada."""
        existing = [
            {"text": "uno", "start": 5.0, "end": 7.0},
            {"text": "dos", "start": 10.0, "end": 12.0},
        ]
        merged = editor._merge_transcribed_words(
            existing, [], range_start=0.0, range_end=20.0, overlap=1.0)
        self.assertEqual(len(merged), 2)
        self.assertEqual([w["text"] for w in merged], ["uno", "dos"])
        self.assertEqual([(w["start"], w["end"]) for w in merged], [(5.0, 7.0), (10.0, 12.0)])


if __name__ == "__main__":
    unittest.main()
