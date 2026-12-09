"""Regresiones de media.render_clip (Fase 1 de la reparación).

Fallo 2: el ASS del cuerpo se generaba con el desfase de la portada (2 s), así
        que los subtítulos y el título iban 2 s por detrás del audio, tanto en
        body.mp4 como en el vídeo final. El SRT final sí debe conservar el
        desfase de la portada (y el de la intro de marca si existe).

Fallo 3: con música + ducking, la etiqueta [abase] se consumía dos veces
        (sidechaincompress y amix) y FFmpeg rechazaba el filter_complex. Ahora
        se divide con asplit=2.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clipflow import audio_fx, captions, config, media, reframe, settings

_BASE_P4 = {
    "enabled": True,
    "audio_denoise_enabled": False,
    "audio_silence_trim_enabled": False,
    "audio_loudnorm_enabled": False,
    "audio_music_enabled": False,
    "brand_enabled": False,
    "subtitle_keywords": False,
    "subtitle_emojis": False,
    "zoom_enabled": False,
    "progress_bar_enabled": False,
}

_WORDS = [
    {"text": "hola", "start": 1.0, "end": 1.5},
    {"text": "mundo", "start": 2.0, "end": 2.5},
]


class RenderClipTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-render-"))
        self.addCleanup(self._cleanup)
        self.raw = self.tmp / "raw.mp4"
        self.raw.write_bytes(b"video")
        self.out = self.tmp / "out" / "clip.mp4"
        self.work = self.tmp / "work"
        self.body_fc = ""

    def _cleanup(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _fake_run(cmd, *args, **kwargs):
        target = Path(str(cmd[-1]))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x" * 2000)
        return mock.Mock(returncode=0, stdout="", stderr="")

    def _capture_fc(self, cmd, *args, **kwargs):
        if "-filter_complex" in cmd and str(cmd[-1]).endswith("body.mp4"):
            self.body_fc = cmd[cmd.index("-filter_complex") + 1]
        return self._fake_run(cmd, *args, **kwargs)

    def _render(self, p4: dict, *, filters: dict | None = None, music: Path | None = None):
        with mock.patch.object(media, "run", side_effect=self._capture_fc), \
             mock.patch.object(media, "probe_duration", return_value=14.0), \
             mock.patch.object(media, "_resolve_music_path", return_value=music), \
             mock.patch.object(audio_fx, "probe_media",
                               return_value={"duration": 12.0, "audio": True}), \
             mock.patch.object(audio_fx, "detect_ffmpeg_filters",
                               return_value=dict(filters or {})), \
             mock.patch.object(settings, "phase4", return_value={}), \
             mock.patch.object(config, "video_codec_args",
                               return_value=["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]), \
             mock.patch.object(reframe, "build_filter", return_value={
                 "filter": "scale=1080:1920:force_original_aspect_ratio=increase,"
                           "crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30",
                 "mode_used": "centro", "detector_used": "estatico",
                 "fallback": False, "reason": "layout_estatico"}), \
             mock.patch.object(captions, "write_ass", wraps=captions.write_ass) as m_ass, \
             mock.patch.object(captions, "write_srt", wraps=captions.write_srt) as m_srt:
            media.render_clip(
                self.raw, "Titulo", "Gancho", self.out, self.work,
                layout="centro", words=list(_WORDS), source="fuente",
                reframe_mode="centro", phase4=dict(p4),
            )
        return m_ass, m_srt

    def test_body_ass_has_no_cover_offset_and_final_srt_keeps_it(self):
        m_ass, m_srt = self._render(dict(_BASE_P4))
        self.assertEqual(len(m_ass.call_args_list), 1)
        self.assertEqual(m_ass.call_args_list[0].kwargs["offset"], 0.0,
                         "El ASS del cuerpo va en el timeline del cuerpo (t=0)")
        offsets = [c.kwargs["offset"] for c in m_srt.call_args_list]
        self.assertEqual(len(offsets), 2, "Debe escribir captions.srt y el SRT final")
        self.assertEqual(offsets[0], 0.0, "El SRT del cuerpo tampoco lleva desfase")
        self.assertEqual(offsets[1], 2.0,
                         "El SRT final conserva el desfase de la portada (2 s)")
        self.assertTrue(self.out.exists(), "El render debe terminar")

    def test_music_ducking_splits_voice_and_sidechain_key(self):
        p4 = dict(_BASE_P4, audio_music_enabled=True, audio_music_ducking=True)
        self._render(p4, filters={"sidechaincompress": True},
                     music=self.tmp / "musica.mp3")
        fc = self.body_fc
        self.assertTrue(fc, "Debe capturarse el filter_complex del cuerpo")
        self.assertIn("[abase]asplit=2[avoice][akey]", fc,
                      "[abase] debe dividirse: hace falta para amix y para sidechain")
        self.assertIn("[m0][akey]sidechaincompress", fc)
        self.assertIn("[avoice][mduck]amix", fc)
        self.assertEqual(fc.count("[abase]"), 2,
                         "[abase] debe producirse una vez y consumirse una vez")
        self.assertNotIn("[m0][abase]sidechaincompress", fc)
        self.assertNotIn("[abase][mduck]amix", fc)


if __name__ == "__main__":
    unittest.main()
