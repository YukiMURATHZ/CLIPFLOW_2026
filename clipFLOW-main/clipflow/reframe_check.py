"""Diagnóstico de reencuadre Fase 2.

Uso:
  python -m clipflow.reframe_check ruta\video.mp4
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import media, reframe, settings


def main() -> int:
    ap = argparse.ArgumentParser(description="Diagnóstico de seguimiento de caras/reencuadre ClipFlow")
    ap.add_argument("video", help="Ruta al video a analizar")
    ap.add_argument("--seconds", type=float, default=20.0, help="Segundos a muestrear desde el inicio (default: 20)")
    args = ap.parse_args()

    video = Path(args.video)
    if not video.exists():
        print(json.dumps({"error": f"No existe el archivo: {video}"}, ensure_ascii=False))
        return 2

    p2 = settings.phase2()
    duration = min(max(1.0, float(args.seconds)), float(media.probe_duration(video) or args.seconds))
    samples, det = reframe.sample_faces(str(video), 0.0, duration)
    faces = sum(1 for s in samples if s.get("faces"))
    total = len(samples) or 1
    pct = round(100.0 * faces / total, 1)
    used = det
    fallback = faces == 0 or det in {"center", "none"}
    reason = "sin_caras_detectadas" if faces == 0 else ("detector_no_disponible" if det in {"center", "none"} else "ok")
    out = {
        "video": str(video),
        "seconds_sampled": round(duration, 2),
        "sample_fps": p2.get("sample_fps", 5),
        "detector_config": p2.get("detector", "auto"),
        "detector_used": used,
        "samples": total,
        "samples_with_face": faces,
        "percent_with_face": pct,
        "faces_per_sample_avg": round(sum(len(s.get("faces") or []) for s in samples) / total, 3),
        "fallback": fallback,
        "reason": reason,
        "dependencies": reframe.dependency_status(),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
