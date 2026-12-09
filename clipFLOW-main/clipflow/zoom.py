"""Efectos de zoom dinámico (Fase 4).

Se implementa reduciendo la ventana de crop del reencuadre dinámico (Fase 2)
y luego escalando una sola vez a 1080x1920. No usa zoompan.
"""
from __future__ import annotations

from typing import Any


def compute_zoom_windows(
    clip_duration: float,
    phrases: list[dict[str, Any]],
    *,
    enabled: bool,
    amount_pct: int = 7,
    min_gap_s: float = 4.0,
    max_per_clip: int = 6,
) -> list[dict[str, float]]:
    if not enabled or max_per_clip <= 0:
        return []
    dur = max(0.0, float(clip_duration or 0.0))
    amount = max(5, min(10, int(amount_pct))) / 100.0
    min_gap = max(1.0, float(min_gap_s))
    max_per_clip = max(0, min(20, int(max_per_clip)))
    if dur < 2.0:
        return []

    candidates: list[tuple[float, float]] = []
    for i, ph in enumerate(phrases or []):
        try:
            s = float(ph.get("start", 0.0))
            e = float(ph.get("end", s + 0.5))
        except Exception:
            continue
        text = str(ph.get("text", "") or "").strip()
        words = ph.get("words") if isinstance(ph.get("words"), list) else []
        score = 0.0
        if any(ch in text for ch in "!?¡¿"):
            score += 2.0
        if len(words) >= 7:
            score += 0.7
        if len(text) >= 42:
            score += 0.5
        # prefer phrase starts; avoid very early/late
        center = (s + e) / 2
        if 1.0 <= center <= max(1.0, dur - 1.0):
            score += 0.3
        if i == 0:
            score += 0.4
        if score >= 1.5:
            candidates.append((s, score))

    # fallback: distribute by interval
    if not candidates:
        candidates = [(min(dur - 1.0, 2.0 + i * min_gap), 1.0) for i in range(max_per_clip)]

    candidates.sort(key=lambda x: (-x[1], x[0]))
    chosen: list[float] = []
    for t, _ in candidates:
        t = max(0.5, min(dur - 0.7, float(t)))
        if any(abs(t - c) < min_gap for c in chosen):
            continue
        chosen.append(t)
        if len(chosen) >= max_per_clip:
            break
    chosen.sort()

    windows = []
    # Each zoom lasts <= 1/4s total (in+hold+out), max 1 per 4s by min_gap default
    in_d = 0.12
    hold_d = 0.06
    out_d = 0.07
    for t in chosen:
        ws = max(0.0, t - in_d)
        we = min(dur, t + hold_d + out_d)
        if we - ws < 0.15:
            continue
        windows.append({
            "start": round(ws, 3),
            "peak": round(min(dur, t), 3),
            "end": round(we, 3),
            "in_d": in_d,
            "hold_d": hold_d,
            "out_d": out_d,
            "amount": round(amount, 4),
        })
    return windows


def zoom_factor_at(t: float, windows: list[dict[str, float]]) -> float:
    """1.0 = no zoom, 1+amount = máximo zoom."""
    t = float(t)
    f = 1.0
    for w in windows or []:
        s = float(w.get("start", 0.0))
        peak = float(w.get("peak", s))
        e = float(w.get("end", peak))
        amt = float(w.get("amount", 0.07))
        in_d = max(0.01, float(w.get("in_d", 0.12)))
        hold_d = max(0.0, float(w.get("hold_d", 0.06)))
        out_d = max(0.01, float(w.get("out_d", 0.07)))
        if t < s or t > e:
            continue
        if t <= peak:
            # ease in
            p = max(0.0, min(1.0, (t - s) / in_d))
            p = p * p * (3 - 2 * p)
            f = max(f, 1.0 + amt * p)
        elif t <= peak + hold_d:
            f = max(f, 1.0 + amt)
        else:
            p = max(0.0, min(1.0, (t - (peak + hold_d)) / out_d))
            p = 1.0 - (p * p * (3 - 2 * p))
            f = max(f, 1.0 + amt * max(0.0, p))
    return f


def apply_zoom_to_crop_path(crop_path: list[dict[str, float]], *, frame_w: int, frame_h: int, windows: list[dict[str, float]]) -> list[dict[str, float]]:
    if not crop_path or not windows:
        return crop_path
    out = []
    fw, fh = float(frame_w), float(frame_h)
    for p in crop_path:
        t = float(p.get("t", 0.0))
        x = float(p.get("x", 0.0)); y = float(p.get("y", 0.0))
        w = float(p.get("w", fw)); h = float(p.get("h", fh))
        # clamp input to frame
        w = max(16.0, min(fw, w)); h = max(16.0, min(fh, h))
        x = max(0.0, min(fw - w, x)); y = max(0.0, min(fh - h, y))
        z = zoom_factor_at(t, windows)
        if z <= 1.001:
            out.append({"t": round(t, 3), "x": round(x, 2), "y": round(y, 2), "w": round(w, 2), "h": round(h, 2)})
            continue
        cx = x + w / 2.0
        cy = y + h / 2.0
        nw = max(16.0, min(fw, w / z))
        nh = max(16.0, min(fh, h / z))
        nx = cx - nw / 2.0
        ny = cy - nh / 2.0
        nx = max(0.0, min(fw - nw, nx))
        ny = max(0.0, min(fh - nh, ny))
        out.append({"t": round(t, 3), "x": round(nx, 2), "y": round(ny, 2), "w": round(nw, 2), "h": round(nh, 2), "z": round(z, 4)})
    return out
