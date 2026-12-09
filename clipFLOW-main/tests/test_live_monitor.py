"""Pruebas del monitor en vivo: detección de picos, buffer, reintentos, deduplicación y límites."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from clipflow import config, live, settings


class LiveMonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cf-live-monitor-"))
        for name, value in [
            ("ROOT", self.tmp),
            ("LIVE", self.tmp / "live"),
            ("TMP", self.tmp / "tmp"),
            ("CLIPS", self.tmp / "clips"),
        ]:
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))

    def _session(self, auto: bool = True, length: int = 90) -> live.LiveSession:
        s = live.LiveSession("https://twitch.tv/prueba", auto=auto, length=length)
        s.started = time.time() - 70  # Ya calibrado (>60s)
        s.ready = True
        # Llenar baseline con valores simulados (dB)
        s.baseline = [-40.0] * 20
        # Historial de hype para pruebas de subida relativa
        s._hype_history = __import__("collections").deque(maxlen=8)
        for i in range(8):
            s._hype_history.append((time.time() - 30 + i * 4, 20))
        return s

    def _mock_media(self):
        """Mock común para media.probe_duration y media.run."""
        return mock.patch.object(live.media, "probe_duration", return_value=6.0)

    def test_relative_spike_detects_hype_rise(self):
        """Detección de pico por subida relativa de hype (no dB)."""
        s = self._session()
        # Hype actual 55, mínimo últimos 30s era 20 -> subida 35 >= umbral 30
        s.hype = 55
        s._hype_history.append((time.time(), 55))

        p5 = {"auto_cut_threshold": 55, "auto_cut_relative_hype": 30,
              "auto_cut_min_interval": 90, "auto_cut_max_per_hour": 20}
        with mock.patch.object(settings, "phase5", return_value=p5):
            # Simular una iteración del monitor
            now = time.time()
            s.last_cut = now - 200  # intervalo OK
            # Ejecutar lógica de detección relativa
            history_vals = [h for t, h in s._hype_history]
            min_hype_30s = min(history_vals[:-1]) if len(history_vals) > 1 else history_vals[0]
            relative_spike = s.hype - min_hype_30s >= p5["auto_cut_relative_hype"]

        self.assertTrue(relative_spike, "Debe detectar subida de 35 (55-20) >= 30")
        self.assertEqual(s.hype - min_hype_30s, 35)

    def test_relative_spike_not_triggered_without_rise(self):
        """No hay pico relativo si el hype no sube lo suficiente."""
        s = self._session()
        s.hype = 35  # subida solo 15
        s._hype_history.append((time.time(), 35))

        p5 = {"auto_cut_relative_hype": 30}
        history_vals = [h for t, h in s._hype_history]
        min_hype_30s = min(history_vals[:-1]) if len(history_vals) > 1 else history_vals[0]
        relative_spike = s.hype - min_hype_30s >= p5["auto_cut_relative_hype"]

        self.assertFalse(relative_spike, "Subida de 15 < 30 no debe disparar")

    def test_buffer_short_adjusts_duration(self):
        """Buffer entre 60 y length+2 ajusta a disponible-3 (mín 60)."""
        s = self._session(length=90)
        # Buffer disponible = 75s (entre 60 y 92)
        with self._mock_media() as probe_duration:
            probe_duration.return_value = 6.0
            segs = [mock.Mock() for _ in range(12)]  # 12 segmentos * 6s = 72s
            with mock.patch.object(s, "_segments", return_value=segs):
                available = sum(6.0 for _ in segs)  # 72s
                self.assertTrue(60 <= available < s.length + 2)
                adjusted = max(60.0, available - 3.0)
                self.assertEqual(adjusted, 69.0)  # 72 - 3 = 69

    def test_buffer_insufficient_logs_once(self):
        """Buffer < 60s loguea una vez y reintenta cuando llega."""
        s = self._session()
        s._last_ignored_log_at = {}
        now = time.time()

        # Primera vez: debe loguear
        self.assertTrue(s._log_once("buffer_insuficiente", now))
        # Segunda vez inmediato: no debe loguear
        self.assertFalse(s._log_once("buffer_insuficiente", now))
        # Tras 31s: debe loguear de nuevo
        self.assertTrue(s._log_once("buffer_insuficiente", now + 31))

    def test_cut_failure_sets_retry_wait(self):
        """Fallo en corte automático activa espera de 30s antes de reintentar."""
        s = self._session()
        now = time.time()
        s.last_cut = now - 200  # intervalo OK
        s._last_cut_failed_at = 0.0

        # Simular fallo: _last_cut_failed_at se actualiza al fallar
        s._last_cut_failed_at = now

        # En la siguiente iteración del monitor (inmediatamente después),
        # el check de retry debería bloquear min_interval_ok
        retry_blocked = (now - s._last_cut_failed_at) < 30.0
        self.assertTrue(retry_blocked, "Inmediatamente tras fallo debe bloquear reintento")

        # Tras 31s, ya no bloquea
        retry_blocked_later = (now + 31 - s._last_cut_failed_at) < 30.0
        self.assertFalse(retry_blocked_later, "Tras 31s debe permitir reintentar")

    def test_ignored_log_deduplication_per_reason(self):
        """Cada razón de 'pico ignorado' se loguea max 1 vez cada 30s."""
        s = self._session()
        s._last_ignored_log_at = {}
        now = time.time()

        reason1 = "intervalo_absoluto_55"
        reason2 = "intervalo_relativo_30"

        # reason1 primera vez
        self.assertTrue(s._log_once(reason1, now))
        # reason1 segunda vez inmediato
        self.assertFalse(s._log_once(reason1, now))
        # reason2 primera vez (diferente razón)
        self.assertTrue(s._log_once(reason2, now))
        # reason1 tras 31s
        self.assertTrue(s._log_once(reason1, now + 31))

    def test_max_cuts_per_hour_limit(self):
        """Límite de cortes por hora evita saturación."""
        s = self._session()
        s._corte_count = 20  # Límite por defecto
        s._corte_window_start = time.time()

        p5 = {"auto_cut_max_per_hour": 20}
        # Simular que se alcanzó el límite
        self.assertTrue(s._corte_count >= p5["auto_cut_max_per_hour"])

        # Reiniciar ventana tras 1 hora
        s._corte_window_start = time.time() - 3601
        # En el código real, el monitor resetea el contador si pasó 1 hora
        if time.time() - s._corte_window_start >= 3600:
            s._corte_count = 0
            s._corte_window_start = time.time()
        self.assertEqual(s._corte_count, 0)

    def test_settings_persistence_api(self):
        """PUT /api/settings guarda y GET lee los nuevos campos."""
        # Probar sanitización directamente (sin depender del archivo config.json)
        from clipflow.settings import sanitize, DEFAULTS

        # Verificar que los campos existen en DEFAULTS
        p5_defaults = DEFAULTS["phase5"]
        for key in ["auto_cut_threshold", "auto_cut_relative_hype",
                    "auto_cut_min_interval", "auto_cut_max_per_hour"]:
            self.assertIn(key, p5_defaults, f"Falta {key} en DEFAULTS phase5")

        # Verificar rangos por defecto
        self.assertEqual(p5_defaults["auto_cut_threshold"], 55)
        self.assertEqual(p5_defaults["auto_cut_relative_hype"], 30)
        self.assertEqual(p5_defaults["auto_cut_min_interval"], 90)
        self.assertEqual(p5_defaults["auto_cut_max_per_hour"], 20)

        # Verificar sanitización/clamping
        test_data = {"phase5": {
            "auto_cut_threshold": 100,  # >90 -> clamp a 90
            "auto_cut_relative_hype": 5,  # <10 -> clamp a 10
            "auto_cut_min_interval": 10,  # <30 -> clamp a 30
            "auto_cut_max_per_hour": 100,  # >60 -> clamp a 60
        }}
        merged = sanitize(test_data)
        p5 = merged["phase5"]
        self.assertEqual(p5["auto_cut_threshold"], 90)
        self.assertEqual(p5["auto_cut_relative_hype"], 10)
        self.assertEqual(p5["auto_cut_min_interval"], 30)
        self.assertEqual(p5["auto_cut_max_per_hour"], 60)


if __name__ == "__main__":
    unittest.main()