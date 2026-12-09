"""Fase 2: una prueba por cada fallo corregido.

1. Ventana fuente en vivo creada desde el buffer (no descargando del stream).
2. Ventanas vivas antiguas (contenido equivocado) identificadas y bloqueadas.
3. stderr de FFmpeg va a un pipe con hilo drenador hacia un log acotado
   (nunca PIPE sin lector, que bloqueaba, ni un fichero sin recortar).
4. Al borrar un clip se eliminan solo sus carpetas (import shutil en jobs).
5. El logo mide un porcentaje de 1080 px, no de su propio ancho.
6. Detección de pausas comparando con la palabra anterior y la siguiente.
7. Tildes y emojis restaurados (sin '?' corruptos).
8. Traducción por lotes sin límite de 60 frases y con num_predict amplio.
9. GPU: encoder verificado con render de prueba + CUDA vía ctranslate2.
10. IA semántica: prompt con autoverificación y num_predict amplio, sin
    relajar la validación.
"""
from __future__ import annotations

import inspect
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import ai, audio_fx, captions, config, editor, gpu, jobs, live, media, reframe, settings


class LiveWindowFromBufferTests(unittest.TestCase):
    """Fallos 1 y 2: ventana fuente en vivo desde el buffer."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-p2-win-"))
        for name, value in [
            ("ROOT", self.tmp),
            ("DATA", self.tmp / "data"),
            ("TMP", self.tmp / "data" / "tmp"),
            ("SOURCES", self.tmp / "data" / "sources"),
            ("EDITOR", self.tmp / "data" / "editor"),
            ("LIVE", self.tmp / "data" / "live"),
        ]:
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    @staticmethod
    def _fake_section(src, start, end, dest):
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        out = dest / "section.mp4"
        out.write_bytes(f"{start:.1f}-{end:.1f}".encode())
        return out

    def test_window_from_buffer_uses_clip_times_and_margin(self):
        """El clip ocupa los últimos 60 s de 200 s de buffer: ventana -30..60."""
        buf = self.tmp / "merge.mp4"
        buf.write_bytes(b"buffer")
        meta = {"id": "live-1-1", "live": True, "source_start": 0.0, "source_end": 60.0}
        with mock.patch.object(editor.settings, "phase3",
                               return_value={"max_expand_seconds": 30, "source_window_days": 7}), \
             mock.patch.object(editor.media, "prepare_local_section",
                               side_effect=self._fake_section) as prep:
            m = editor.ensure_source_window_from_buffer(meta, buf, buffer_duration=200.0)
        self.assertIsNotNone(m)
        self.assertTrue(m["from_buffer"], "la ventana debe marcarse como creada desde el buffer")
        self.assertAlmostEqual(m["window_start"], -30.0, places=2,
                               msg="margen de 30 s antes del clip (coordenadas del clip)")
        self.assertAlmostEqual(m["window_end"], 60.0, places=2,
                               msg="la ventana termina en el fin del clip")
        # recorte real desde el buffer: 110..200 s del archivo (clip en 140..200)
        args = prep.call_args.args
        self.assertEqual(Path(args[0]), buf)
        self.assertAlmostEqual(args[1], 110.0, places=2)
        self.assertAlmostEqual(args[2], 200.0, places=2)
        self.assertTrue(Path(m["path"]).exists())

    def test_window_margin_is_limited_by_available_buffer(self):
        """Sin contenido previo suficiente, la ventana empieza en el buffer."""
        buf = self.tmp / "merge.mp4"
        buf.write_bytes(b"buffer")
        meta = {"id": "live-1-2", "live": True, "source_start": 0.0, "source_end": 60.0}
        with mock.patch.object(editor.settings, "phase3",
                               return_value={"max_expand_seconds": 30, "source_window_days": 7}), \
             mock.patch.object(editor.media, "prepare_local_section",
                               side_effect=self._fake_section):
            m = editor.ensure_source_window_from_buffer(meta, buf, buffer_duration=80.0)
        self.assertIsNotNone(m)
        self.assertAlmostEqual(m["window_start"], -20.0, places=2,
                               msg="solo hay 20 s de buffer antes del clip")
        self.assertAlmostEqual(m["window_end"], 60.0, places=2)

    def test_cut_creates_window_from_buffer_not_from_stream(self):
        """live.cut ya no llama a ensure_source_window (que descargaba del stream)."""
        src = inspect.getsource(live.LiveSession.cut)
        self.assertIn("ensure_source_window_from_buffer", src)
        self.assertNotIn("editor_mod.ensure_source_window(meta)", src)

    def test_old_live_window_is_not_usable(self):
        """Ventanas vivas antiguas (sin from_buffer) quedan identificadas."""
        clip_id = "live-antiguo-1"
        d = config.SOURCES / clip_id
        d.mkdir(parents=True, exist_ok=True)
        (d / "source_window.mp4").write_bytes(b"contenido-equivocado")
        (d / "meta.json").write_text(json.dumps({
            "clip_id": clip_id, "path": str(d / "source_window.mp4"),
            "window_start": 0.0, "window_end": 60.0,
        }), encoding="utf-8")
        live_meta = {"id": clip_id, "live": True, "source_start": 0.0, "source_end": 60.0}
        info = editor._window_info(live_meta)
        self.assertTrue(info["available"])
        self.assertFalse(info["usable"],
                         "ventana viva sin from_buffer = contenido equivocado")
        # Lo mismo con la marca from_buffer (ventana nueva) → utilizable
        (d / "meta.json").write_text(json.dumps({
            "clip_id": clip_id, "path": str(d / "source_window.mp4"),
            "window_start": -30.0, "window_end": 60.0, "from_buffer": True,
        }), encoding="utf-8")
        self.assertTrue(editor._window_info(live_meta)["usable"])
        # Un clip normal (no vivo) sin la marca sigue siendo utilizable
        normal = {"id": clip_id, "live": False, "source_start": 0.0, "source_end": 60.0}
        self.assertTrue(editor._window_info(normal)["usable"])

    def test_rerender_is_blocked_with_old_live_window(self):
        """No se permite re-renderizar con una ventana viva equivocada."""
        job = {"id": "j1", "log": []}
        meta = {"id": "live-1-1", "live": True, "file": "data/clips/x.mp4",
                "source_start": 0.0, "source_end": 60.0}
        win = {"available": True, "usable": False, "from_buffer": False,
               "path": "win.mp4", "limited": False,
               "window_start": 0.0, "window_end": 60.0}
        with mock.patch.object(editor, "_resolve_source_for_range",
                               return_value=(Path("win.mp4"), "window")), \
             mock.patch.object(editor, "_window_info", return_value=win), \
             mock.patch.object(editor.media, "prepare_local_section") as prep:
            with self.assertRaises(RuntimeError) as ctx:
                editor._extract_range(job, meta, 5.0, 55.0, Path("work"))
        self.assertIn("contenido equivocado", str(ctx.exception))
        self.assertIn("no se ha modificado", str(ctx.exception))
        prep.assert_not_called()

    def test_old_live_window_is_ignored_by_resolve(self):
        """_resolve_source_for_range no elige una ventana viva no utilizable."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clip = root / "data/clips/x.mp4"
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.write_bytes(b"clip")
            base = {"id": "live-1-1", "live": True, "file": "data/clips/x.mp4",
                    "source": "https://twitch.tv/canal",
                    "source_start": 0.0, "source_end": 60.0}
            win = {"available": True, "usable": False, "path": str(root / "win.mp4"),
                   "limited": False, "window_start": -30.0, "window_end": 60.0}
            (root / "win.mp4").write_bytes(b"ventana-mala")
            with mock.patch.object(editor.config, "ROOT", root), \
                 mock.patch.object(editor, "_window_info", return_value=win):
                src, kind = editor._resolve_source_for_range(base, 5.0, 55.0)
            self.assertEqual(kind, "clip",
                             "la ventana viva mala no debe elegirse; cae al MP4")

    def test_editor_state_reports_bad_live_window(self):
        meta = {"id": "live-1-1", "live": True, "file": "no.mp4",
                "source_start": 0.0, "source_end": 60.0,
                "original_source_start": 0.0, "original_source_end": 60.0, "srt": ""}
        win = {"available": True, "usable": False, "expired": False, "expires_at": 0.0,
               "window_start": -30.0, "window_end": 60.0, "limited": False}
        with mock.patch.object(editor, "_clip_meta", return_value=meta), \
             mock.patch.object(editor, "cleanup_expired_source_windows"), \
             mock.patch.object(editor, "_window_info", return_value=win), \
             mock.patch.object(editor.settings, "phase3",
                               return_value={"enabled": True, "max_expand_seconds": 30}), \
             mock.patch.object(editor, "load_subtitles", return_value=[]), \
             mock.patch.object(editor.media, "waveform_peaks", return_value=[]):
            state = editor.get_editor_state("live-1-1")
        self.assertFalse(state["source_available"])
        self.assertIn("contenido equivocado", state["source_limited_reason"])
        self.assertEqual(state["min_start"], 0.0, "sin ventana utilizable no se amplía")
        self.assertEqual(state["max_end"], 60.0)


class LiveStderrLogTests(unittest.TestCase):
    """Fallo 3: stderr del FFmpeg del buffer a un log acotado."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-p2-log-"))
        for name, value in [("ROOT", self.tmp), ("DATA", self.tmp / "data"),
                            ("LIVE", self.tmp / "data" / "live"),
                            ("TMP", self.tmp / "data" / "tmp")]:
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_stderr_goes_to_bounded_log_not_pipe(self):
        s = live.LiveSession("https://twitch.tv/canal")
        fh = s._open_ffmpeg_log()
        self.assertTrue(hasattr(fh, "fileno"),
                        "devuelve el extremo de escritura de un pipe")
        log = s.dir / "ffmpeg.log"
        try:
            fh.write(b"[ffmpeg] algo fallo\n")
        finally:
            fh.close()
        s._log_thread.join(timeout=5)
        self.assertFalse(s._log_thread.is_alive(),
                         "el hilo drenador termina al cerrar el pipe")
        self.assertIn(b"algo fallo", log.read_bytes(),
                      "el stderr debe quedar en el log")
        # Tamaño acotado: con un log sobre el tope, al reabrir se trunca y el
        # siguiente trozo se escribe siempre por debajo de TRIM + CHUNK.
        log.write_bytes(b"x" * (live.LiveSession._LOG_MAX_BYTES + 10))
        fh2 = s._open_ffmpeg_log()
        self.assertEqual(log.stat().st_size, 0,
                         "un log sobre el tope se trunca al reabrir")
        try:
            fh2.write(b"nuevo trozo")
        finally:
            fh2.close()
        s._log_thread.join(timeout=5)
        data = log.read_bytes()
        self.assertIn(b"nuevo trozo", data,
                      "la salida nueva debe quedar en el log")
        self.assertNotIn(b"xxxxxxxx", data,
                         "los datos viejos deben haberse descartado")
        self.assertLessEqual(
            len(data),
            live.LiveSession._LOG_TRIM_BYTES + live.LiveSession._LOG_CHUNK,
            "el log nunca debe pasar del tope")
        # el arranque nunca usa stderr=PIPE (sin lector -> bloquea a FFmpeg)
        src = inspect.getsource(live.LiveSession.start)
        self.assertNotIn("stderr=subprocess.PIPE", src)
        self.assertIn("stderr=self._open_ffmpeg_log()", src)


class DeleteClipTests(unittest.TestCase):
    """Fallo 4: import shutil en jobs.delete_clip (borra solo sus carpetas)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-p2-del-"))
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

    def test_delete_clip_removes_only_its_own_folders(self):
        (config.SOURCES / "clip-a").mkdir(parents=True, exist_ok=True)
        (config.SOURCES / "clip-b").mkdir(parents=True, exist_ok=True)
        (config.EDITOR / "clips" / "clip-a").mkdir(parents=True, exist_ok=True)
        (config.EDITOR / "clips" / "clip-b").mkdir(parents=True, exist_ok=True)
        (config.DATA / "library.json").write_text(json.dumps([
            {"id": "clip-a", "file": "data/clips/a.mp4", "thumb": "data/clips/a.jpg",
             "srt": "data/clips/a.srt"},
            {"id": "clip-b", "file": "data/clips/b.mp4", "thumb": "data/clips/b.jpg",
             "srt": "data/clips/b.srt"},
        ]), encoding="utf-8")
        for name in ("a", "b"):
            (config.CLIPS).mkdir(parents=True, exist_ok=True)
            (config.CLIPS / f"{name}.mp4").write_bytes(b"v")
            (config.CLIPS / f"{name}.jpg").write_bytes(b"j")
            (config.CLIPS / f"{name}.srt").write_text("1", encoding="utf-8")

        ok = jobs.delete_clip("clip-a")

        self.assertTrue(ok)
        # solo las carpetas del clip borrado
        self.assertFalse((config.SOURCES / "clip-a").exists(), "SOURCES/clip-a debe borrarse")
        self.assertTrue((config.SOURCES / "clip-b").exists(), "SOURCES/clip-b NO debe borrarse")
        self.assertFalse((config.EDITOR / "clips" / "clip-a").exists())
        self.assertTrue((config.EDITOR / "clips" / "clip-b").exists(),
                        "EDITOR/clips/clip-b NO debe borrarse")
        # archivos del clip borrado fuera, los del otro intactos
        self.assertFalse((config.CLIPS / "a.mp4").exists())
        self.assertTrue((config.CLIPS / "b.mp4").exists())
        # biblioteca
        ids = [c["id"] for c in json.loads((config.DATA / "library.json").read_text(encoding="utf-8"))]
        self.assertEqual(ids, ["clip-b"])


class LogoSizeTests(unittest.TestCase):
    """Fallo 5: el logo mide un porcentaje de 1080 px (cuerpo e intro)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-p2-logo-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.raw = self.tmp / "raw.mp4"
        self.raw.write_bytes(b"video")
        self.out = self.tmp / "out" / "clip.mp4"
        self.work = self.tmp / "work"
        self.fcs: list[str] = []

    def _capture(self, cmd, *args, **kwargs):
        target = Path(str(cmd[-1]))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x" * 2000)
        if "-filter_complex" in cmd:
            self.fcs.append(str(cmd[cmd.index("-filter_complex") + 1]))
        return mock.Mock(returncode=0, stdout="", stderr="")

    def test_logo_scale_is_percent_of_1080_not_of_itself(self):
        p4 = {
            "enabled": True,
            "brand_enabled": True,
            "brand_logo_enabled": True,
            "brand_logo_size_pct": 12,
            "brand_logo_opacity": 0.85,
            "brand_logo_position": "bottom-right",
            "audio_denoise_enabled": False,
            "audio_silence_trim_enabled": False,
            "audio_loudnorm_enabled": False,
            "audio_music_enabled": False,
            "subtitle_keywords": False,
            "subtitle_emojis": False,
            "zoom_enabled": False,
            "progress_bar_enabled": False,
        }
        logo = self.tmp / "logo.png"
        logo.write_bytes(b"png")

        def fake_brand(kind, enabled, warnings):
            return logo if (kind == "logo" and enabled) else None

        with mock.patch.object(media, "run", side_effect=self._capture), \
             mock.patch.object(media, "probe_duration", return_value=14.0), \
             mock.patch.object(media, "_resolve_music_path", return_value=None), \
             mock.patch.object(media, "_brand_asset", side_effect=fake_brand), \
             mock.patch.object(audio_fx, "probe_media",
                               return_value={"duration": 12.0, "audio": True}), \
             mock.patch.object(audio_fx, "detect_ffmpeg_filters", return_value={}), \
             mock.patch.object(settings, "phase4", return_value={}), \
             mock.patch.object(config, "video_codec_args",
                               return_value=["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]), \
             mock.patch.object(reframe, "build_filter", return_value={
                 "filter": "scale=1080:1920:force_original_aspect_ratio=increase,"
                           "crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30",
                 "mode_used": "centro", "detector_used": "estatico",
                 "fallback": False, "reason": "layout_estatico"}):
            media.render_clip(
                self.raw, "Titulo", "Gancho", self.out, self.work,
                layout="centro", words=[{"text": "hola", "start": 1.0, "end": 2.0}],
                source="fuente", reframe_mode="centro", phase4=p4,
            )
        self.assertTrue(self.fcs, "deben capturarse filter_complex (cuerpo e intro)")
        expected = "scale=1080*0.1200:-1"
        with_logo = [fc for fc in self.fcs if expected in fc]
        self.assertTrue(with_logo, f"el logo debe escalarse con 1080*0.12 (129.6 px): {self.fcs}")
        self.assertFalse(any("scale=iw*" in fc for fc in self.fcs),
                         "el logo NO debe medir un % de su propio ancho")


class PauseDetectionTests(unittest.TestCase):
    """Fallo 6: find_candidates compara la pausa con la palabra anterior/siguiente."""

    def test_start_snaps_to_pause_before_word_and_end_to_pause_after(self):
        # curva con un pico fuerte en t=50 s (delta=30 sobre base -40)
        curve = [-40.0] * 200
        curve[100] = -10.0
        # palabras: ...4.5-5.5, PAUSA, 9.0-10.0 ... luego encaje cada 2 s
        words = [
            {"text": "hola", "start": 0.0, "end": 1.0},
            {"text": "mundo", "start": 1.5, "end": 2.5},
            {"text": "casa", "start": 3.0, "end": 4.0},
            {"text": "gente", "start": 4.5, "end": 5.5},
            {"text": "ahora", "start": 9.0, "end": 10.0},   # 3.5 s de silencio antes
            {"text": "tiempo", "start": 11.0, "end": 12.0},
        ]
        t = 13.0
        while t <= 71.0:
            words.append({"text": "nunca", "start": t, "end": t + 1.0})
            t += 2.0
        cands = media.find_candidates(curve, words, 20.0, 60.0, 1)
        self.assertEqual(len(cands), 1, str(cands))
        c = cands[0]
        # pico en 50 s con span 60 -> inicio 6.8 / fin 66.8 sin pausas;
        # la pausa de 3.5 s mueve el inicio a la palabra "ahora" (9.0)
        self.assertAlmostEqual(c["start"], 9.0, places=2,
                               msg="el inicio debe saltar a la pausa de la palabra anterior")
        # el fin se ajusta a una pausa real de la palabra siguiente (regla de
        # selección existente: la más alejana dentro de la ventana 62.8-68.8);
        # antes de corregir ni siquiera se detectaba la pausa y quedaba en 66.8
        self.assertAlmostEqual(c["end"], 64.0, places=2,
                               msg="el fin debe ajustarse a la pausa de la palabra siguiente")
        self.assertNotAlmostEqual(c["end"], 66.8, places=2,
                                  msg="sin la corrección el fin quedaría sin ajustar")


class RestoredTextTests(unittest.TestCase):
    """Fallo 7: tildes y emojis restaurados (sin '?' convertidos)."""

    _FILES = ("ai.py", "captions.py", "media.py", "editor.py", "render_check.py")
    _BAD = re.compile(r"[a-záéíóúñ]\?[a-záéíóúñ]")  # letra?letra = texto corrupto

    def test_no_corrupted_question_marks_in_fixed_files(self):
        base = Path(__file__).resolve().parent.parent / "clipflow"
        for name in self._FILES:
            src = (base / name).read_text(encoding="utf-8")
            m = self._BAD.search(src)
            self.assertIsNone(m, f"{name} aún tiene texto corrupto: {m.group(0) if m else ''}")

    def test_emoji_map_has_real_emojis_and_accented_keys(self):
        self.assertFalse([k for k in ai._SAFE_EMOJI_MAP if "?" in k],
                         "las claves deben estar con tilde")
        for k, v in ai._SAFE_EMOJI_MAP.items():
            self.assertNotIn("?", v, f"emoji corrupto en {k!r}")
            self.assertTrue(any(ord(ch) > 0x2000 for ch in v),
                            f"el valor de {k!r} debe ser un emoji real")
        self.assertIn("música", ai._SAFE_EMOJI_MAP)
        self.assertIn("corazón", ai._SAFE_EMOJI_MAP)

    def test_stopwords_have_accents_and_no_question_marks(self):
        self.assertFalse([w for w in ai._STOPWORDS if "?" in w])
        self.assertTrue({"más", "qué", "sí", "así"} <= ai._STOPWORDS)

    def test_word_normalization_keeps_tildes(self):
        self.assertEqual(ai._normalize_word("¡Música!"), "música")
        self.assertEqual(ai._normalize_word("Épico"), "épico")

    def test_keyword_extraction_returns_accented_words(self):
        with mock.patch.object(ai, "available", return_value=False):
            kws = ai.extract_keywords("La música de la fiesta es increíble y la música sigue")
        self.assertIn("música", kws, "las palabras con tilde deben conservarse")

    def test_captions_highlight_matches_accented_keywords(self):
        parts = captions._split_keywords("¡Música!", {"música"})
        self.assertTrue(parts[0][1], "la keyword con tilde debe resaltarse")


class TranslateBatchTests(unittest.TestCase):
    """Fallo 8: traducción por lotes, sin límite de 60 frases."""

    @staticmethod
    def _fake_generate_factory(calls, *, drop_first_batch=False):
        def fake(prompt, system="", timeout=180, *, num_predict=400):
            m = re.search(r"FRASES:\n(.*)$", str(prompt), flags=re.S)
            items = json.loads(m.group(1))
            calls.append({"n": len(items), "num_predict": num_predict})
            # el lote 1 falla SIEMPRE (también en su reintento)
            if drop_first_batch and len(calls) <= 2 and len(items) == 20:
                return json.dumps({"frases": ["x"] * (len(items) - 1)}, ensure_ascii=False)
            return json.dumps({"frases": [f"[EN] {t}" for t in items]}, ensure_ascii=False)
        return fake

    def test_translates_more_than_60_phrases_in_batches(self):
        texts = [f"Esta es la frase número {i} para probar la traducción." for i in range(120)]
        calls: list[dict] = []
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(ai, "generate", side_effect=self._fake_generate_factory(calls)):
            out, aviso = ai.translate_texts(texts, source_lang="es", target_lang="en")
        self.assertEqual(len(out), 120, "sin límite de 60 frases: vuelven las 120")
        self.assertEqual(out[0], f"[EN] {texts[0]}")
        self.assertEqual(out[119], f"[EN] {texts[119]}")
        self.assertEqual(len(calls), 6, "120 frases = 6 lotes de 20")
        self.assertTrue(all(c["n"] <= 20 for c in calls), str(calls))
        self.assertTrue(all(c["num_predict"] >= 1000 for c in calls),
                        f"num_predict insuficiente por lote: {calls}")
        self.assertEqual(aviso, "")

    def test_failed_batch_keeps_originals_and_reports_warning(self):
        texts = [f"Frase {i}" for i in range(25)]
        calls: list[dict] = []
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(ai, "generate",
                               side_effect=self._fake_generate_factory(calls, drop_first_batch=True)):
            out, aviso = ai.translate_texts(texts, source_lang="es", target_lang="en")
        self.assertEqual(len(out), 25)
        self.assertEqual(out[:20], texts[:20], "lote fallido = textos originales")
        self.assertEqual(out[20], "[EN] Frase 20")
        self.assertIn("Lote 1", aviso)

    def test_no_ollama_keeps_originals(self):
        texts = ["hola mundo"] * 3
        with mock.patch.object(ai, "available", return_value=False):
            out, aviso = ai.translate_texts(texts, source_lang="es", target_lang="en")
        self.assertEqual(out, texts)
        self.assertIn("Ollama no está disponible", aviso)


class GpuProbeTests(unittest.TestCase):
    """Fallo 9: cada encoder se verifica con un render de prueba; CUDA con ctranslate2."""

    _LISTING = "\n".join([
        " V....D h264_nvenc           NVIDIA NVENC H.264",
        " V....D h264_qsv             H.264 QSV",
        " V....D h264_amf             AMD AMF H.264",
        " V....D libx264             libx264 H.264",
    ])

    def tearDown(self):
        gpu._ENCODERS = None
        gpu._CUDA = None

    def test_encoder_listed_but_render_test_failed_is_excluded(self):
        with mock.patch("clipflow.gpu.subprocess.run",
                        return_value=mock.Mock(stdout=self._LISTING, stderr="")), \
             mock.patch("clipflow.gpu._render_test", return_value=False):
            enc = gpu.available_encoders(force=True)
        self.assertEqual(enc, {"libx264"}, "sin render de prueba no se usa ningún encoder HW")
        self.assertEqual(gpu.best_encoder(), "cpu")

    def test_encoder_included_only_if_render_test_passes(self):
        with mock.patch("clipflow.gpu.subprocess.run",
                        return_value=mock.Mock(stdout=self._LISTING, stderr="")), \
             mock.patch("clipflow.gpu._render_test",
                        side_effect=lambda c: c == "h264_nvenc"):
            enc = gpu.available_encoders(force=True)
            self.assertEqual(enc, {"h264_nvenc", "libx264"})
            self.assertEqual(gpu.best_encoder(), "nvenc")
            self.assertTrue(gpu.encoder_available("nvenc"))
            self.assertFalse(gpu.encoder_available("qsv"))

    def test_render_test_uses_real_ffmpeg_probe(self):
        """_render_test devuelve False ante un comando inexistente y True con ffmpeg real."""
        self.assertFalse(gpu._render_test("h264_inexistente_xyz"))
        # render de prueba real (GPU o CPU): solo exige que salga un archivo
        self.assertIn("libx264", gpu.available_encoders(force=True))

    def test_cuda_detected_via_ctranslate2(self):
        fake_ct2 = mock.Mock()
        fake_ct2.get_cuda_device_count.return_value = 1
        fake_torch = mock.Mock()
        fake_torch.cuda.is_available.return_value = False
        with mock.patch.dict("sys.modules", {"ctranslate2": fake_ct2, "torch": fake_torch}):
            self.assertTrue(gpu.cuda_available(force=True),
                            "ctranslate2 ve 1 dispositivo → CUDA disponible")
        gpu._CUDA = None
        fake_ct2.get_cuda_device_count.return_value = 0
        with mock.patch.dict("sys.modules", {"ctranslate2": fake_ct2, "torch": fake_torch}):
            self.assertFalse(gpu.cuda_available(force=True),
                             "sin dispositivos en ctranslate2 ni torch → CPU")


class SemanticPromptTests(unittest.TestCase):
    """Fallo 10: prompt con autoverificación y num_predict amplio (validación intacta)."""

    @staticmethod
    def _phrases(n=60):
        return [
            {"index": i + 1, "start": float((i + 1) * 2), "end": float((i + 1) * 2 + 1.5),
             "text": f"frase {i + 1}"}
            for i in range(n)
        ]

    @staticmethod
    def _words(n=120):
        return [{"text": f"palabra{i}", "start": float(i), "end": float(i) + 0.8}
                for i in range(n)]

    @staticmethod
    def _capture_generate(captured):
        def fake(prompt, system="", timeout=180, *, num_predict=400, fmt=None):
            captured["prompt"] = str(prompt)
            captured["num_predict"] = num_predict
            captured["fmt"] = fmt
            return json.dumps({"candidatos": [
                {"inicio": 2, "fin": 10, "puntuacion": 90, "motivo": "gancho"},
                {"inicio": 1, "fin": 5, "puntuacion": 80, "motivo": "gancho"},
                {"inicio": 25, "fin": 30, "puntuacion": 99, "motivo": "gancho"},
            ]})
        return fake

    def test_prompt_asks_phrase_indices_and_generate_gets_enough_tokens(self):
        captured: dict = {}
        phrases = self._phrases()
        cue_lists = [
            [{"text": p["text"], "start": p["start"], "end": p["end"]}]
            for p in phrases
        ]
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=cue_lists), \
             mock.patch.object(ai, "generate", side_effect=self._capture_generate(captured)):
            out = ai.score_candidates_semantic(
                self._words(), min_len=15, max_len=45,
                count=3, chunk_seconds=180, overlap_seconds=0
            )
        self.assertGreaterEqual(captured["num_predict"], 1024,
                                "JSON truncado = respuesta ilegible")
        self.assertEqual(captured["fmt"], "json", "Debe usar salida JSON estructurada de Ollama")
        self.assertIn("ÍNDICES de frase", captured["prompt"])
        self.assertIn("NO segundos", captured["prompt"])
        self.assertIn("fin - inicio sobre los tiempos reales", captured["prompt"])
        self.assertIn("sola línea", captured["prompt"])
        # frase 1-5 dura 9s (0.0-7.5) < min_len*0.7=10.5 -> descartada
        # frase 2-10 dura 22.5s OK, frase 25-30 dura 13.5s OK
        # frases 2-10 y 25-30 no se solapan -> ambas se mantienen
        # ordenadas por puntuación: 25-30 (99) primero, 2-10 (90) segundo
        self.assertEqual(len(out), 2, str(out))
        self.assertEqual(out[0]["semantic_score"], 99)
        self.assertEqual(out[1]["semantic_score"], 90)
        self.assertAlmostEqual(out[0]["start"], 50.0, places=1)   # frase 25: start=50.0
        self.assertAlmostEqual(out[0]["end"], 61.5, places=1)     # frase 30: end=61.5
        self.assertAlmostEqual(out[1]["start"], 4.0, places=1)    # frase 2: start=4.0
        self.assertAlmostEqual(out[1]["end"], 21.5, places=1)     # frase 10: end=21.5

    def test_out_of_range_phrase_indices_discarded(self):
        captured: dict = {}

        def fake(prompt, system="", timeout=180, *, num_predict=400, fmt=None):
            captured["prompt"] = str(prompt)
            return json.dumps({"candidatos": [
                {"inicio": 100, "fin": 110, "puntuacion": 99, "motivo": "gancho"},
                {"inicio": 5, "fin": 3, "puntuacion": 80, "motivo": "gancho"},
            ]})

        phrases = self._phrases()
        cue_lists = [
            [{"text": p["text"], "start": p["start"], "end": p["end"]}]
            for p in phrases
        ]
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=cue_lists), \
             mock.patch.object(ai, "generate", side_effect=fake):
            out = ai.score_candidates_semantic(
                self._words(), min_len=15, max_len=45,
                count=3, chunk_seconds=180, overlap_seconds=0
            )
        self.assertEqual(out, [], "Índices de frase fuera de rango se descartan")

    def test_prompt_does_not_ask_for_seconds(self):
        """El prompt nunca pide segundos al modelo, solo índices de frase."""
        phrases = self._phrases()
        cue_lists = [
            [{"text": p["text"], "start": p["start"], "end": p["end"]}]
            for p in phrases
        ]
        captured: dict = {}
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=cue_lists), \
             mock.patch.object(ai, "generate", side_effect=self._capture_generate(captured)):
            ai.score_candidates_semantic(
                self._words(), min_len=15, max_len=45,
                count=3, chunk_seconds=180, overlap_seconds=0
            )
        prompt = captured["prompt"]
        self.assertNotIn("segundos exactos", prompt)
        self.assertNotIn("marcas [1234s]", prompt)
        self.assertIn("ÍNDICES de frase", prompt)


if __name__ == "__main__":
    unittest.main()
