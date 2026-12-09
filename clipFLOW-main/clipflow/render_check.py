"""Render check para ClipFlow Fase 4."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import audio_fx, config, media, templates


def _make_dummy_video(path: Path, duration: float = 3.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [config.ffmpeg(), "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", f"color=c=0x202030:s=1280x720:d={duration}",
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
           "-t", str(duration),
           "-vf", "drawtext=text='ClipFlow test':fontcolor=white:fontsize=48:x=(w-text_w)/2:y=(h-text_h)/2,format=yuv420p",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-c:a", "aac", "-shortest", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not path.exists():
        # fallback without drawtext
        cmd = [config.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x202030:s=1280x720:d={duration}", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-c:a", "aac", "-shortest", str(path)]
        subprocess.run(cmd, capture_output=True, text=True)
    return path


def run_check() -> dict[str, Any]:
    config.ensure_dirs()
    filters = audio_fx.detect_ffmpeg_filters(force=True)
    report: dict[str, Any] = {
        "ok": False,
        "ffmpeg": shutil.which(config.ffmpeg()) is not None or config.ffmpeg() != "ffmpeg",
        "ffprobe": shutil.which(config.ffprobe()) is not None or config.ffprobe() != "ffprobe",
        "filters": filters,
        "warnings": [],
        "steps": [],
        "final_duration": None,
        "trim_plan": None,
    }
    work = config.TMP / f"render-check-{int(time.time())}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        src = work / "src.mp4"
        _make_dummy_video(src, duration=4.0)
        report["steps"].append({"step": "dummy_video", "ok": src.exists()})
        tpl = templates.get_template("minimal")
        words = [{"text": "Hola", "start": 0.2, "end": 0.7}, {"text": "mundo", "start": 0.8, "end": 1.3}, {"text": "ClipFlow", "start": 1.5, "end": 2.2}]
        out = work / "out.mp4"
        info = media.render_clip(src, "Test", "Gancho", out, work / "render", layout="center", words=words, source="render_check", reframe_mode="center", subtitle_template=tpl, phase4={"enabled": True, "audio_loudnorm_enabled": False, "audio_denoise_enabled": False, "audio_silence_trim_enabled": False, "audio_music_enabled": False, "zoom_enabled": False, "brand_enabled": False, "progress_bar_enabled": False})
        report["steps"].append({"step": "render", "ok": out.exists(), "info": {k: info.get(k) for k in ["final_duration", "silence_removed_seconds", "warnings"]}})
        if out.exists():
            report["final_duration"] = float(info.get("final_duration") or media.probe_duration(out) or 0.0)
        report["trim_plan"] = info.get("trim_plan")
        report["warnings"] = info.get("warnings", [])
        report["ok"] = bool(out.exists() and out.stat().st_size > 1000)
        return report
    finally:
        # keep work dir? remove for cleanliness
        try:
            shutil.rmtree(work, ignore_errors=True)
        except Exception:
            pass


def main() -> int:
    r = run_check()
    print("=== ClipFlow render_check Fase 4 ===")
    print("Filtros FFmpeg disponibles:")
    for k, v in (r.get("filters") or {}).items():
        print(f"  - {k}: {'sí' if v else 'no'}")
    warnings = r.get("warnings") or []
    if warnings:
        print("Advertencias:")
        for w in warnings:
            print(f"  - {w}")
    else:
        print("Advertencias: ninguna")
    print(f"Duración final: {r.get('final_duration')}")
    tp = r.get("trim_plan")
    if tp:
        print("Tabla de remapeo de silencios:")
        for seg in tp.get("segments", []):
            print(f"  - src {seg.get('src_start')}..{seg.get('src_end')} -> out {seg.get('out_start')}..{seg.get('out_end')}")
    else:
        print("Tabla de remapeo de silencios: no aplicada")
    print("Reporte JSON:")
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
