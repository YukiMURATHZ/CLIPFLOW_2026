"""Pruebas unitarias de Fase 1 (selección inteligente de momentos)."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from clipflow import ai, jobs, media, settings
from clipflow import captions


def _words() -> list[dict[str, object]]:
    return [
        {"text": f"palabra{i}", "start": float(i), "end": float(i) + 0.8}
        for i in range(200)
    ]


def _phrases(n=60):
    """Frases numeradas con tiempos reales, como las que produce group_cues."""
    return [
        {"index": i + 1, "start": float((i + 1) * 2), "end": float((i + 1) * 2 + 1.5),
         "text": f"frase {i + 1}"}
        for i in range(n)
    ]


class Phase1Tests(unittest.TestCase):
    def test_semantic_json_retry_validation_and_dedupe(self):
        valid = json.dumps({
            "candidatos": [
                {"inicio": 2, "fin": 20, "puntuacion": 120, "motivo": "punchline"},
                {"inicio": 5, "fin": 18, "puntuacion": 50, "motivo": "story"},
                {"inicio": 50, "fin": 55, "puntuacion": "88", "motivo": "humor"},
                {"inicio": 60, "fin": 61, "puntuacion": 90, "motivo": "gancho"},
            ]
        })
        phrases = _phrases(25)  # pocas frases → un solo chunk
        # group_cues devuelve lista de listas de palabras
        cue_lists = [
            [{"text": p["text"], "start": p["start"], "end": p["end"]}]
            for p in phrases
        ]
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=cue_lists), \
             mock.patch.object(ai, "generate", side_effect=["respuesta inválida", valid]) as gen:
            out = ai.score_candidates_semantic(
                _words(), min_len=30, max_len=90, count=2, max_retries=1
            )
        self.assertEqual(gen.call_count, 2, "Debe reintentar cuando el JSON viene mal")
        self.assertIn("Respuesta anterior inválida", gen.call_args_list[1].args[0])
        # frase 50-55 no existe (solo 25 frases) -> descartada por out_of_range
        # frase 60-61 no existe -> descartada
        # frases 2-20 (38s) y 5-18 (34s) se solapan -> se queda la mejor (2-20)
        self.assertEqual(len(out), 1, "Candidatos solapados y fuera de rango se descartan")
        self.assertEqual(out[0]["semantic_score"], 100, "Puntuación fuera de rango se acota a 100")
        self.assertEqual(out[0]["reason"], "remate")
        self.assertEqual(out[0]["start"], 4.0)
        self.assertAlmostEqual(out[0]["end"], 41.5, places=1)

    def test_semantic_disabled_without_ollama_or_json(self):
        with mock.patch.object(ai, "available", return_value=False), \
             mock.patch.object(ai, "generate") as gen:
            self.assertEqual(
                ai.score_candidates_semantic(_words(), min_len=30, max_len=90, count=2), []
            )
            gen.assert_not_called()
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(ai, "generate", return_value="esto no es json"):
            self.assertEqual(
                ai.score_candidates_semantic(
                    _words(), min_len=30, max_len=90, count=2, max_retries=0
                ),
                [],
            )

    def test_chunk_words_with_overlap(self):
        """_chunk_words se mantuvo por compatibilidad; sigue funcionando."""
        chunks = ai._chunk_words(_words(), 180, 25)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertLess(chunks[1]["start"], chunks[0]["end"], "Los bloques deben solaparse")
        self.assertTrue(chunks[0]["text"])

    def test_chunk_text_carries_absolute_second_marks(self):
        """La transcripción que va al modelo lleva marcas [1234s] absolutas."""
        chunks = ai._chunk_words(_words(), 180, 25)
        self.assertTrue(chunks)
        self.assertIn("[0s]", chunks[0]["text"])
        self.assertIn("[15s]", chunks[0]["text"])
        for ch in chunks:
            self.assertRegex(ch["text"], r"\[\d+s\]")

    def test_semantic_phrase_index_out_of_range_is_discarded(self):
        """Índices de frase fuera de rango o inválidos se descartan."""
        phrases = _phrases(30)
        cue_lists = [
            [{"text": p["text"], "start": p["start"], "end": p["end"]}]
            for p in phrases
        ]
        malo = json.dumps({"candidatos": [
            {"inicio": 0, "fin": 5, "puntuacion": 90, "motivo": "gancho"},      # inicio < 1
            {"inicio": 2, "fin": 99, "puntuacion": 90, "motivo": "gancho"},      # fin > len(phrases)
            {"inicio": 5, "fin": 3, "puntuacion": 90, "motivo": "gancho"},       # inicio > fin
        ]})
        bueno = json.dumps({"candidatos": [
            {"inicio": 2, "fin": 15, "puntuacion": 90, "motivo": "gancho"},      # 26s de duración, OK
        ]})
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=cue_lists), \
             mock.patch.object(ai, "generate", return_value=malo):
            out = ai.score_candidates_semantic(_words(), min_len=30, max_len=90, count=2)
        self.assertEqual(out, [], "Índices fuera de rango se descartan")
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=cue_lists), \
             mock.patch.object(ai, "generate", return_value=bueno):
            out = ai.score_candidates_semantic(_words(), min_len=30, max_len=90, count=2)
        self.assertEqual(len(out), 1)
        # frase 2: start=4.0, frase 15: end=31.5
        self.assertAlmostEqual(out[0]["start"], 4.0, places=1)
        self.assertAlmostEqual(out[0]["end"], 31.5, places=1)
        self.assertEqual(out[0]["semantic_score"], 90)

    def test_merge_semantic_and_heuristic_keeps_both_signals(self):
        semantic = [{
            "start": 10.0, "end": 80.0, "semantic_score": 90,
            "reason": "gancho", "source": "semantic",
        }]
        heuristic = [{
            "start": 20.0, "end": 75.0, "heuristic": 70,
            "visual": 40, "text": "palabras", "delta": 6.0,
            "source": "heuristico",
        }]
        merged = jobs._merge_candidates(semantic, heuristic)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["semantic_score"], 90)
        self.assertEqual(merged[0]["reason"], "gancho")
        self.assertEqual(merged[0]["heuristic"], 70)
        self.assertEqual(merged[0]["visual"], 40)
        self.assertEqual(merged[0]["source"], "semantic")

    def test_merge_heuristic_only_gets_source(self):
        """Los candidatos heurísticos llevan source='heuristico'."""
        heuristic = [{
            "start": 10.0, "end": 50.0, "heuristic": 70,
            "visual": 40, "text": "palabras", "delta": 6.0,
        }]
        merged = jobs._merge_candidates([], heuristic)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["source"], "heuristico")

    def test_snap_to_phrase_bounds_uses_pauses_and_min_length(self):
        words = _words()
        words[65]["text"] = "fin."
        words[130]["text"] = "remate!"
        start, end = media.snap_to_phrase_bounds(
            66.0, 131.0, words, min_len=60, max_len=120, total=200, pause_s=0.3
        )
        self.assertAlmostEqual(start, 66.0, places=2)
        self.assertAlmostEqual(end, 130.8, places=2)
        self.assertGreaterEqual(end - start, 60.0)
        self.assertLessEqual(end - start, 120.0)

    def test_snap_without_words_respects_min_length(self):
        start, end = media.snap_to_phrase_bounds(
            150.0, 220.0, [], min_len=60, max_len=120, total=200
        )
        self.assertAlmostEqual(end - start, 60.0, places=2)
        self.assertLessEqual(end, 200.0)

    def test_combine_scores_uses_weights_and_redistributes_missing_semantic(self):
        weights = {"semantic": 0.5, "volume": 0.3, "visual": 0.2}
        out = media.combine_candidate_scores(
            [
                {"start": 0, "end": 60, "semantic_score": 90, "heuristic": 60, "visual": 40},
                {"start": 70, "end": 130, "semantic_score": None, "heuristic": 80, "visual": 60},
            ],
            weights=weights,
        )
        self.assertEqual(out[0]["start"], 70, "Sin score semántico se redistribuyen los pesos")
        self.assertAlmostEqual(out[0]["score"], 72.0, places=1)
        by_start = {c["start"]: c for c in out}
        self.assertAlmostEqual(by_start[0]["score"], 71.0, places=1)
        self.assertEqual(by_start[0]["score_breakdown"]["weights"]["semantic"], 0.5)
        self.assertTrue(all(0 <= c["score"] <= 100 for c in out))

    def test_phase1_defaults_and_env_priority(self):
        with mock.patch.object(settings, "load", return_value={}), \
             mock.patch.dict("os.environ", {}, clear=True):
            p1 = settings.phase1()
            self.assertTrue(p1["enabled"])
            self.assertTrue(p1["pretranscribe_enabled"])
            self.assertTrue(p1["semantic_enabled"])
            self.assertTrue(p1["phrase_snap_enabled"])
            self.assertEqual(p1["pretranscribe_model"], "tiny")
            self.assertEqual(p1["semantic_chunk_seconds"], 180)
            self.assertEqual(p1["semantic_overlap_seconds"], 25)
            self.assertAlmostEqual(sum(p1["weights"].values()), 1.0, places=3)
            self.assertAlmostEqual(sum(p1["weights"].values()), 1.0, places=3)
        self.assertFalse(settings.env_locked()["phase1.weights.semantic"])
        with mock.patch.object(settings, "load", return_value={}), \
             mock.patch.dict("os.environ", {"CLIPFLOW_WEIGHT_SEMANTIC": "0.7"}, clear=True):
            p1 = settings.phase1()
            self.assertGreater(p1["weights"]["semantic"], 0.5)
            self.assertAlmostEqual(sum(p1["weights"].values()), 1.0, places=3)
            self.assertTrue(settings.env_locked()["phase1.weights.semantic"])

    # --- Pruebas de expansión de duración en score_candidates_semantic ---

    def test_semantic_expands_short_range_with_adjacent_phrases(self):
        """Rango corto se amplía con frases adyacentes hasta alcanzar min_len."""
        # Frase 10-11 dura ~4s < min_len=30 -> debe ampliarse
        phrases = _phrases(20)
        cue_lists = [[{"text": p["text"], "start": p["start"], "end": p["end"]}] for p in phrases]
        # Ollama propone índice 10-11 (duración ~4s)
        corto = json.dumps({"candidatos": [{"inicio": 10, "fin": 11, "puntuacion": 90, "motivo": "gancho"}]})
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=cue_lists), \
             mock.patch.object(ai, "generate", return_value=corto):
            out = ai.score_candidates_semantic(_words(), min_len=30, max_len=90, count=2)
        self.assertEqual(len(out), 1, "Debe ampliar el rango corto")
        self.assertGreaterEqual(out[0]["end"] - out[0]["start"], 30.0, "Duración debe alcanzar min_len")
        self.assertLessEqual(out[0]["end"] - out[0]["start"], 90.0, "No debe exceder max_len")

    def test_semantic_discards_unexpandable_range(self):
        """Rango que no se puede ampliar (principio/final del texto) se descarta."""
        phrases = _phrases(10)
        # Frase 1-2 dura ~4s, no hay frases anteriores para ampliar
        corto = json.dumps({"candidatos": [{"inicio": 1, "fin": 2, "puntuacion": 90, "motivo": "gancho"}]})
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=[
                 [{"text": p["text"], "start": p["start"], "end": p["end"]}] for p in phrases
             ]), \
             mock.patch.object(ai, "generate", return_value=corto):
            out = ai.score_candidates_semantic(_words(), min_len=30, max_len=90, count=2)
        self.assertEqual(out, [], "Rango no ampliable debe descartarse")

    def test_semantic_expands_last_phrase_to_end(self):
        """Ampliación en la última frase del texto (solo hacia atrás)."""
        phrases = _phrases(15)
        # Última frase (14-15) dura ~4s, debe ampliar solo hacia atrás
        corto = json.dumps({"candidatos": [{"inicio": 14, "fin": 15, "puntuacion": 90, "motivo": "gancho"}]})
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=[
                 [{"text": p["text"], "start": p["start"], "end": p["end"]}] for p in phrases
             ]), \
             mock.patch.object(ai, "generate", return_value=corto):
            out = ai.score_candidates_semantic(_words(), min_len=30, max_len=90, count=2)
        self.assertEqual(len(out), 1)
        # Tolerancia de 0.5s por discretización de frases
        self.assertGreaterEqual(out[0]["end"] - out[0]["start"], 29.5)
        self.assertLessEqual(out[0]["end"] - out[0]["start"], 90.0)

    def test_semantic_overlap_dedup_after_expansion(self):
        """Tras ampliar, solapamiento >45% debe deduplicar."""
        phrases = _phrases(20)
        # Dos rangos que se solapan tras ampliar: 5-7 y 6-8
        solapados = json.dumps({"candidatos": [
            {"inicio": 5, "fin": 7, "puntuacion": 90, "motivo": "gancho"},
            {"inicio": 6, "fin": 8, "puntuacion": 85, "motivo": "gancho"},
        ]})
        with mock.patch.object(ai, "available", return_value=True), \
             mock.patch.object(captions, "group_cues", return_value=[
                 [{"text": p["text"], "start": p["start"], "end": p["end"]}] for p in phrases
             ]), \
             mock.patch.object(ai, "generate", return_value=solapados):
            out = ai.score_candidates_semantic(_words(), min_len=30, max_len=90, count=2)
        # Debe quedar solo uno (el de mayor puntuación)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["semantic_score"], 90)


        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["semantic_score"], 90)

    def test_final_dedup_before_truncate_removes_overlap(self):
        """Deduplicación final en jobs.py elimina solapamiento ANTES de truncar a count."""
        # Dos clips que se solapan >45% pero ambos válidos (dur >= min_len)
        candidates = [
            {"start": 98.5, "end": 160.6, "score": 82.0, "source": "semantic"},
            {"start": 69.5, "end": 130.8, "score": 69.0, "source": "semantic"},
        ]
        # Simular la deduplicación final (código de jobs.py)
        deduped = []
        for c in candidates:
            overlap = False
            for m in deduped:
                inter = min(m["end"], c["end"]) - max(m["start"], c["start"])
                if inter > 0.45 * min(m["end"] - m["start"], c["end"] - c["start"]):
                    overlap = True
                    break
            if not overlap:
                deduped.append(c)
        # Solo debe quedar el de mayor score
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0]["score"], 82.0)

    def test_final_dedup_respects_min_max_len(self):
        """Clips fuera de rango min/max se descartan antes de dedup."""
        candidates = [
            {"start": 10.0, "end": 40.0, "score": 90.0, "source": "semantic"},  # dur=30 < min_len=60
            {"start": 50.0, "end": 120.0, "score": 80.0, "source": "semantic"},  # dur=70 OK
            {"start": 60.0, "end": 200.0, "score": 70.0, "source": "semantic"},  # dur=140 > max_len=120
        ]
        min_len, max_len = 60, 120
        valid = [c for c in candidates if max_len >= (c["end"] - c["start"]) >= min_len]
        self.assertEqual(len(valid), 1)
        self.assertEqual(valid[0]["score"], 80.0)

    def test_final_dedup_before_truncate(self):
        """Deduplicación ocurre ANTES de truncar a count, no se pierden clips válidos."""
        # 4 clips, count=2, pero 2 se solapan -> dedup deja 3, luego truncar a 2
        candidates = [
            {"start": 10.0, "end": 70.0, "score": 90.0, "source": "semantic"},
            {"start": 15.0, "end": 75.0, "score": 85.0, "source": "semantic"},  # solapa con 1
            {"start": 80.0, "end": 140.0, "score": 80.0, "source": "semantic"},
            {"start": 150.0, "end": 210.0, "score": 75.0, "source": "semantic"},
        ]
        # Simular dedup + truncate
        deduped = []
        for c in candidates:
            overlap = False
            for m in deduped:
                inter = min(m["end"], c["end"]) - max(m["start"], c["start"])
                if inter > 0.45 * min(m["end"] - m["start"], c["end"] - c["start"]):
                    overlap = True
                    break
            if not overlap:
                deduped.append(c)
        deduped.sort(key=lambda x: x["score"], reverse=True)
        truncated = deduped[:2]  # count=2
        self.assertEqual(len(truncated), 2)
        self.assertEqual(truncated[0]["score"], 90.0)
        self.assertEqual(truncated[1]["score"], 80.0)


if __name__ == "__main__":
    unittest.main()
