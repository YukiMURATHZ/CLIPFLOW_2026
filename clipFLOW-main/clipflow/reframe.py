"""Reencuadre inteligente 9:16 para ClipFlow (Fase 2).

Detector orden: MediaPipe -> YuNet (cv2.FaceDetectorYN) -> Haar -> centrado.
Todo local, muestreo ~5fps, fallback seguro sin dependencias.
"""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any

import numpy as np

from . import config, facecam, settings

_MP_LOCK = threading.RLock()
_MP_DETECTOR = None
_YUNET_LOCK = threading.RLock()
_YUNET = None
_YUNET_FAILED = False
_HAAR = None

YUNET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
YUNET_FILE = "face_detection_yunet_2023mar.onnx"


def dependency_status() -> dict[str, Any]:
    status = {"mediapipe": False, "opencv": False, "yunet": False, "haar": False}
    try:
        __import__("mediapipe")  # solo comprobar que está instalado
        status["mediapipe"] = True
    except Exception:
        pass
    try:
        import cv2  # noqa: F401
        status["opencv"] = True
        haar = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        status["haar"] = haar.exists()
        model = config.DATA / "models" / YUNET_FILE
        status["yunet"] = model.exists()
    except Exception:
        pass
    return status


def _ensure_yunet_model() -> Path | None:
    global _YUNET_FAILED
    model_dir = config.DATA / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    model = model_dir / YUNET_FILE
    if model.exists() and model.stat().st_size > 100_000:
        return model
    if _YUNET_FAILED:
        return None
    try:
        import urllib.request
        print("[ClipFlow] Descargando modelo YuNet una sola vez a data/models/...")
        urllib.request.urlretrieve(YUNET_URL, model)
        if model.exists() and model.stat().st_size > 100_000:
            return model
    except Exception as exc:
        _YUNET_FAILED = True
        try:
            model.unlink(missing_ok=True)
        except Exception:
            pass
        print(f"[ClipFlow] No se pudo descargar YuNet ({exc}). Se usará Haar/centrado.")
    return None


def _get_mp_detector():
    global _MP_DETECTOR
    with _MP_LOCK:
        if _MP_DETECTOR is not None:
            return _MP_DETECTOR
        try:
            import mediapipe as mp
        except Exception:
            return None
        # mediapipe>=0.10 tasks/solutions compatibility
        try:
            if hasattr(mp, "solutions") and hasattr(mp.solutions, "face_detection"):
                _MP_DETECTOR = ("solutions", mp.solutions.face_detection.FaceDetection(
                    model_selection=1, min_detection_confidence=0.35
                ))
                return _MP_DETECTOR
        except Exception:
            pass
        return None


def _get_yunet(w: int, h: int):
    global _YUNET
    try:
        import cv2
    except Exception:
        return None
    model = _ensure_yunet_model()
    if not model:
        return None
    with _YUNET_LOCK:
        try:
            if _YUNET is None:
                _YUNET = cv2.FaceDetectorYN.create(str(model), "", (w, h), 0.35, 0.3, 5000)
            else:
                _YUNET.setInputSize((w, h))
            return _YUNET
        except Exception:
            _YUNET = None
            return None


def _get_haar():
    global _HAAR
    if _HAAR is not None:
        return _HAAR
    try:
        import cv2
        haar = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if haar.exists():
            _HAAR = cv2.CascadeClassifier(str(haar))
            return _HAAR
    except Exception:
        return None
    return None


def detect_faces(frame_bgr: np.ndarray, detector_pref: str = "auto") -> tuple[list[dict[str, Any]], str]:
    h, w = frame_bgr.shape[:2]
    order = ["mediapipe", "yunet", "haar"]
    if detector_pref in order:
        order = [detector_pref] + [x for x in order if x != detector_pref]

    for det in order:
        if det == "mediapipe":
            faces = _detect_mediapipe(frame_bgr)
            if faces:
                return faces, "mediapipe"
        elif det == "yunet":
            faces = _detect_yunet(frame_bgr)
            if faces is not None:
                return faces, "yunet"
        elif det == "haar":
            faces = _detect_haar(frame_bgr)
            if faces is not None:
                return faces, "haar"
    return [], "none"


def sample_faces(video: str | Path, start: float, duration: float) -> tuple[list[dict[str, Any]], str]:
    """Muestrea caras a `sample_fps` para el diagnóstico (Fase 2).

    Devuelve (samples, detector_usado). Si no hay OpenCV o no se puede leer el
    video, devuelve listas vacías y "none" sin lanzar excepciones.
    """
    p2 = settings.phase2()
    if not dependency_status().get("opencv"):
        return [], "none"
    try:
        fps = max(1, min(15, int(p2.get("sample_fps", 5))))
    except (TypeError, ValueError):
        fps = 5
    pref = str(p2.get("detector", "auto") or "auto")
    step = 1.0 / fps
    t = max(0.0, float(start or 0.0))
    limit = t + max(0.0, float(duration or 0.0))
    samples: list[dict[str, Any]] = []
    detector_used = "none"
    while t <= limit + 1e-6 and len(samples) < 500:
        frame = _read_frame_at(video, t)
        if frame is None:
            samples.append({"t": round(t, 3), "faces": [], "no_face": True})
        else:
            faces, det = detect_faces(frame, pref)
            if det != "none" and detector_used == "none":
                detector_used = det
            chosen = None
            if faces:
                if p2.get("speaker_priority", True):
                    chosen = select_speaker_face(faces, None, 0.0)
                else:
                    chosen = max(faces, key=lambda f: f["area"])
            samples.append({
                "t": round(t, 3),
                "faces": faces,
                "cx": float(chosen["cx"]) if chosen else None,
                "cy": float(chosen["cy"]) if chosen else None,
                "no_face": not bool(faces),
            })
        t += step
    return samples, detector_used


def _detect_mediapipe(frame_bgr: np.ndarray) -> list[dict[str, Any]]:
    det = _get_mp_detector()
    if det is None:
        return []
    kind, mp_det = det
    h, w = frame_bgr.shape[:2]
    try:
        import cv2
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    except Exception:
        rgb = frame_bgr[:, :, ::-1]
    faces: list[dict[str, Any]] = []
    try:
        if kind == "solutions":
            res = mp_det.process(rgb)
            for d in (res.detections or []):
                bb = d.location_data.relative_bounding_box
                x, y, bw, bh = float(bb.xmin) * w, float(bb.ymin) * h, float(bb.width) * w, float(bb.height) * h
                kp = {}
                try:
                    for i, p in enumerate(d.location_data.relative_keypoints):
                        kp[i] = (float(p.x) * w, float(p.y) * h)
                except Exception:
                    pass
                faces.append(_face_obj(x, y, bw, bh, w, h, score=float(d.score[0]) if d.score else 0.5, landmarks=kp))
    except Exception:
        return []
    return [f for f in faces if f["w"] > 20 and f["h"] > 20]


def _detect_yunet(frame_bgr: np.ndarray) -> list[dict[str, Any]] | None:
    try:
        __import__("cv2")  # solo comprobar que está disponible
    except Exception:
        return None
    h, w = frame_bgr.shape[:2]
    det = _get_yunet(w, h)
    if det is None:
        return None
    try:
        _, faces_raw = det.detect(frame_bgr)
    except Exception:
        return None
    faces: list[dict[str, Any]] = []
    if faces_raw is not None:
        for f in faces_raw:
            x, y, bw, bh = [float(v) for v in f[:4]]
            score = float(f[-1]) if len(f) >= 15 else 0.5
            lm = {}
            # YuNet landmarks: right eye, left eye, nose, right mouth, left mouth
            if len(f) >= 14:
                pts = [(float(f[i]), float(f[i + 1])) for i in range(4, 14, 2)]
                lm = {i: p for i, p in enumerate(pts)}
            faces.append(_face_obj(x, y, bw, bh, w, h, score=score, landmarks=lm))
    return [f for f in faces if f["w"] > 20 and f["h"] > 20]


def _detect_haar(frame_bgr: np.ndarray) -> list[dict[str, Any]] | None:
    try:
        import cv2
    except Exception:
        return None
    haar = _get_haar()
    if haar is None:
        return None
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    try:
        rects = haar.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(40, 40))
    except Exception:
        return None
    h, w = frame_bgr.shape[:2]
    faces = [_face_obj(float(x), float(y), float(bw), float(bh), w, h, score=0.5, landmarks={}) for (x, y, bw, bh) in rects]
    return faces


def _face_obj(x: float, y: float, bw: float, bh: float, fw: int, fh: int, score: float, landmarks: dict[int, tuple[float, float]]) -> dict[str, Any]:
    x = max(0.0, min(float(fw - 1), x))
    y = max(0.0, min(float(fh - 1), y))
    bw = max(1.0, min(float(fw) - x, bw))
    bh = max(1.0, min(float(fh) - y, bh))
    cx = x + bw / 2
    cy = y + bh / 2
    return {
        "x": x, "y": y, "w": bw, "h": bh, "cx": cx, "cy": cy,
        "area": bw * bh, "score": score, "landmarks": landmarks,
        "frame_w": fw, "frame_h": fh,
    }


def clamp_rect_to_frame(rect: dict[str, float], frame_w: int, frame_h: int) -> dict[str, float]:
    r = facecam.clamp_rect(rect)
    # keep within frame in relative coords (already 0-1)
    if r["x"] + r["w"] > 1.0:
        r["x"] = max(0.0, 1.0 - r["w"])
    if r["y"] + r["h"] > 1.0:
        r["y"] = max(0.0, 1.0 - r["h"])
    return r


def select_speaker_face(faces: list[dict[str, Any]], prev_face: dict[str, Any] | None, voice_activity: float = 0.0) -> dict[str, Any] | None:
    if not faces:
        return None
    fw = float(faces[0].get("frame_w", 1))
    fh = float(faces[0].get("frame_h", 1))
    best = None
    best_score = -1e9
    for f in faces:
        area_n = f["area"] / max(1.0, fw * fh)
        center_dist = math.hypot((f["cx"] / fw) - 0.5, (f["cy"] / fh) - 0.45)
        center_score = 1.0 - min(1.0, center_dist / 0.8)
        score = 0.55 * area_n * 8.0 + 0.35 * center_score + 0.10 * float(f.get("score", 0.5))
        # Voice activity gives slight boost to larger/central faces when speaking is likely
        score += 0.08 * min(1.0, voice_activity) * (0.6 * min(1.0, area_n * 6) + 0.4 * center_score)
        # mouth motion heuristic if landmarks exist (MediaPipe/YuNet)
        lm = f.get("landmarks") or {}
        if prev_face and lm and prev_face.get("landmarks"):
            try:
                # use mouth points if present: YuNet 3,4 or MediaPipe 3,0 as proxy
                mouth_now = _mouth_metric(lm)
                mouth_prev = _mouth_metric(prev_face.get("landmarks") or {})
                if mouth_now is not None and mouth_prev is not None:
                    motion = abs(mouth_now - mouth_prev) / max(1.0, f["h"])
                    score += min(0.25, motion * 8.0) * (0.5 + 0.5 * min(1.0, voice_activity))
            except Exception:
                pass
        if prev_face:
            prev_dist = math.hypot(f["cx"] - prev_face["cx"], f["cy"] - prev_face["cy"]) / max(1.0, fw)
            score += max(0.0, 0.12 * (1.0 - min(1.0, prev_dist / 0.25)))
        if score > best_score:
            best_score = score
            best = f
    return best


def _mouth_metric(lm: dict[int, tuple[float, float]]) -> float | None:
    # YuNet: 3 right mouth corner, 4 left mouth corner, 2 nose tip
    if 3 in lm and 4 in lm:
        (x1, y1), (x2, y2) = lm[3], lm[4]
        return math.hypot(x2 - x1, y2 - y1)
    # MediaPipe solutions: 3 mouth center, 2 right ear tragion? not stable; fallback to bbox-based None
    return None


def smooth_centers(points: list[dict[str, Any]], *, mode: str = "moving_average", window: int = 9, dead_zone_pct: float = 8.0,
                   frame_w: int = 1920, frame_h: int = 1080) -> list[dict[str, Any]]:
    if not points:
        return []
    mode = (mode or "moving_average").lower()
    window = max(1, int(window))
    dz = max(0.0, float(dead_zone_pct)) / 100.0
    dz_px = min(frame_w, frame_h) * dz * 0.25

    # split by scene cuts
    segments: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for p in points:
        if p.get("scene_cut") and cur:
            segments.append(cur)
            cur = []
        cur.append(dict(p))
    if cur:
        segments.append(cur)

    smoothed: list[dict[str, Any]] = []
    for seg in segments:
        xs = [float(p["cx"]) for p in seg]
        ys = [float(p["cy"]) for p in seg]
        if mode == "kalman":
            sx, sy = _kalman_1d(xs), _kalman_1d(ys)
        elif mode == "ema":
            alpha = 2 / (window + 1)
            sx, sy = _ema(xs, alpha), _ema(ys, alpha)
        else:
            sx, sy = _moving_average(xs, window), _moving_average(ys, window)
        last_x, last_y = sx[0], sy[0]
        for i, p in enumerate(seg):
            x, y = float(sx[i]), float(sy[i])
            if math.hypot(x - last_x, y - last_y) < dz_px:
                x, y = last_x, last_y
            else:
                last_x, last_y = x, y
            p2 = dict(p)
            p2["scx"], p2["scy"] = x, y
            smoothed.append(p2)
    return smoothed


def _moving_average(vals: list[float], window: int) -> list[float]:
    if window <= 1:
        return list(vals)
    out = []
    half = window // 2
    for i in range(len(vals)):
        lo = max(0, i - half)
        hi = min(len(vals), i + half + 1)
        out.append(sum(vals[lo:hi]) / (hi - lo))
    return out


def _ema(vals: list[float], alpha: float) -> list[float]:
    out = []
    prev = vals[0]
    for v in vals:
        prev = alpha * v + (1 - alpha) * prev
        out.append(prev)
    return out


def _kalman_1d(vals: list[float], q: float = 0.02, r: float = 0.6) -> list[float]:
    x = vals[0]
    p = 1.0
    out = []
    for z in vals:
        p += q
        k = p / (p + r)
        x = x + k * (z - x)
        p = (1 - k) * p
        out.append(x)
    return out


def compute_crop_path(points: list[dict[str, Any]], *, frame_w: int, frame_h: int, out_w: int = 1080, out_h: int = 1920) -> list[dict[str, float]]:
    if not points:
        return []
    # crop size: keep 9:16 within source
    scale = max(out_w / frame_w, out_h / frame_h)
    crop_w = min(frame_w, out_w / scale)
    crop_h = min(frame_h, out_h / scale)
    # but we render to 1080x1920 after crop; crop should be 9:16 in source pixels
    target_ratio = out_w / out_h
    if crop_w / crop_h > target_ratio:
        crop_w = crop_h * target_ratio
    else:
        crop_h = crop_w / target_ratio
    crop_w = min(frame_w, crop_w)
    crop_h = min(frame_h, crop_h)
    max_x = max(0.0, frame_w - crop_w)
    max_y = max(0.0, frame_h - crop_h)

    path = []
    for p in points:
        cx = float(p.get("scx", p.get("cx", frame_w / 2)))
        cy = float(p.get("scy", p.get("cy", frame_h / 2)))
        x = min(max_x, max(0.0, cx - crop_w / 2))
        y = min(max_y, max(0.0, cy - crop_h * 0.38))  # keep face upper-middle
        path.append({"t": round(float(p.get("t", 0.0)), 3), "x": round(x, 2), "y": round(y, 2), "w": round(crop_w, 2), "h": round(crop_h, 2)})
    return _thin_path(path, max_points=140)


def _thin_path(path: list[dict[str, float]], max_points: int = 140) -> list[dict[str, float]]:
    if len(path) <= max_points:
        return path
    # uniform thinning first
    step = math.ceil(len(path) / max_points)
    out = path[::step]
    if out[-1]["t"] != path[-1]["t"]:
        out.append(path[-1])
    while len(out) > max_points:
        out = out[::2]
        if out[-1]["t"] != path[-1]["t"]:
            out.append(path[-1])
    return out


def crop_expr(path: list[dict[str, float]], default_x: float, default_y: float) -> tuple[str, str]:
    if not path:
        return (f"{default_x:.2f}", f"{default_y:.2f}")
    if len(path) == 1:
        return (f"{path[0]['x']:.2f}", f"{path[0]['y']:.2f}")

    def interp(axis: str) -> str:
        expr = f"{path[-1][axis]:.2f}"
        for i in range(len(path) - 2, -1, -1):
            a, b = path[i], path[i + 1]
            t0, t1 = a["t"], b["t"]
            v0, v1 = a[axis], b[axis]
            if t1 <= t0:
                expr = f"if(lte(t,{t0:.3f}),{v0:.2f},{expr})"
                continue
            # linear interpolation between a and b
            slope = (v1 - v0) / (t1 - t0)
            interp_v = f"({v0:.2f}+{slope:.6f}*(t-{t0:.3f}))"
            expr = f"if(lte(t,{t0:.3f}),{v0:.2f},if(lte(t,{t1:.3f}),{interp_v},{expr}))"
        return expr

    x_expr = interp("x")
    y_expr = interp("y")
    # safety: keep expression bounded; caller will thin points if too large
    if len(x_expr) > 12000 or len(y_expr) > 12000:
        return (f"{path[len(path)//2]['x']:.2f}", f"{path[len(path)//2]['y']:.2f}")
    return x_expr, y_expr


def build_filter(mode: str, source: str, clip_start: float, clip_end: float, raw_path: str | Path,
                 facecam_rect: dict[str, Any] | None = None, zoom_windows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    p2 = settings.phase2()
    mode = (mode or p2.get("mode_default", "auto")).lower()
    if mode == "centro":
        mode = "center"
    if mode in {"arriba", "abajo"}:
        y = "0" if mode == "arriba" else "(ih-oh)/2"
        crop = f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:{y},setsar=1,fps=30"
        return {"filter": crop, "mode_used": mode, "detector_used": "none", "fallback": False, "reason": "layout_estatico"}

    if not p2.get("enabled", True) or mode == "center":
        crop = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
        return {"filter": crop, "mode_used": "center", "detector_used": "none", "fallback": mode != "center", "reason": "fase2_desactivada" if not p2.get("enabled", True) else "centrado"}

    # dependencies check
    status = dependency_status()
    if not status.get("opencv"):
        crop = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
        return {"filter": crop, "mode_used": "center", "detector_used": "none", "fallback": True, "reason": "falta_opencv"}

    try:
        import cv2
    except Exception:
        crop = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
        return {"filter": crop, "mode_used": "center", "detector_used": "none", "fallback": True, "reason": "falta_opencv"}

    # probe size
    cap = cv2.VideoCapture(str(raw_path))
    if not cap.isOpened():
        crop = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
        return {"filter": crop, "mode_used": "center", "detector_used": "none", "fallback": True, "reason": "no_video"}
    fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1920)
    fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1080)
    cap.release()

    if mode == "streamer":
        return _build_streamer_filter(source, raw_path, fw, fh, facecam_rect, p2)

    # face/auto
    sample_fps = max(1, min(15, int(p2.get("sample_fps", 5))))
    step = 1.0 / sample_fps
    t = 0.0
    duration = max(0.1, float(clip_end - clip_start))
    points: list[dict[str, Any]] = []
    detector_used = "none"
    prev_face = None

    # scene changes (reuse simple diff from media.visual_activity style via cv2)
    scene_times = _scene_change_times(raw_path, duration, threshold=28.0)
    scene_set = set(round(x, 2) for x in scene_times)

    voice_windows = _voice_windows(raw_path, duration)

    while t <= duration + 1e-6:
        frame = _read_frame_at(raw_path, t)
        if frame is not None:
            faces, det = detect_faces(frame, str(p2.get("detector", "auto")))
            if det != "none":
                detector_used = det if detector_used in {"none", det} else detector_used
            voice = _voice_at(voice_windows, t, step=0.5)
            face = select_speaker_face(faces, prev_face, voice) if (p2.get("speaker_priority", True)) else (max(faces, key=lambda f: f["area"]) if faces else None)
            if face:
                prev_face = face
                points.append({"t": round(t, 3), "cx": face["cx"], "cy": face["cy"], "scene_cut": round(t, 2) in scene_set})
            else:
                # keep last or center marker
                cx = prev_face["cx"] if prev_face else fw / 2
                cy = prev_face["cy"] if prev_face else fh / 2
                points.append({"t": round(t, 3), "cx": cx, "cy": cy, "scene_cut": round(t, 2) in scene_set, "no_face": True})
        t += step

    if not points:
        crop = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
        return {"filter": crop, "mode_used": "center", "detector_used": "none", "fallback": True, "reason": "sin_frames"}

    # If no faces were ever detected, fallback center
    if all(p.get("no_face") for p in points):
        crop = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
        return {"filter": crop, "mode_used": "center", "detector_used": detector_used if detector_used != "none" else "none", "fallback": True, "reason": "sin_cara"}

    smoothed = smooth_centers(points, mode=str(p2.get("smoothing", "moving_average")),
                              window=int(p2.get("smoothing_window", 9)),
                              dead_zone_pct=float(p2.get("dead_zone_pct", 8)),
                              frame_w=fw, frame_h=fh)
    crop_path = compute_crop_path(smoothed, frame_w=fw, frame_h=fh)
    if zoom_windows:
        try:
            from . import zoom as zoom_mod
            crop_path = zoom_mod.apply_zoom_to_crop_path(crop_path, frame_w=fw, frame_h=fh, windows=zoom_windows)
        except Exception:
            pass
    # ensure expression length reasonable
    for max_pts in (140, 100, 70, 50, 35, 20, 12):
        x_expr, y_expr = crop_expr(crop_path, (fw - min(fw, fh * 9 / 16)) / 2, (fh - min(fh, fw * 16 / 9)) / 2)
        if len(x_expr) < 12000 and len(y_expr) < 12000:
            break
        crop_path = _thin_path(crop_path, max_points=max_pts)
    crop_w = crop_path[0]["w"] if crop_path else min(fw, fh * 9 / 16)
    crop_h = crop_path[0]["h"] if crop_path else min(fh, fw * 16 / 9)
    # Las expresiones llevan comas (if(lte(t,1.000),...)): sin comillas FFmpeg
    # parte la cadena en esa coma y falla con "No such filter: '0.000)'".
    filt = (f"crop={crop_w:.0f}:{crop_h:.0f}:'{x_expr}':'{y_expr}',"
            "scale=1080:1920,setsar=1,fps=30")
    return {
        "filter": filt,
        "mode_used": "face" if mode == "face" else "auto",
        "detector_used": detector_used,
        "fallback": False,
        "reason": "ok",
        "crop_path": crop_path,
    }


def _build_streamer_filter(source: str, raw_path: str | Path, fw: int, fh: int, facecam_rect: dict[str, Any] | None, p2: dict[str, Any]) -> dict[str, Any]:
    preset = facecam.get_preset(source)
    rect = facecam_rect or (preset.get("rect") if preset else None)
    if not rect:
        crop = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-ow)/2:(ih-oh)/2,setsar=1,fps=30"
        return {"filter": crop, "mode_used": "center", "detector_used": "none", "fallback": True, "reason": "sin_facecam"}
    rect = facecam.clamp_rect(rect)
    pad = max(0.0, min(0.25, float(p2.get("facecam_padding_pct", 8)) / 100.0))
    # expand rect slightly
    x = max(0.0, rect["x"] - rect["w"] * pad / 2)
    y = max(0.0, rect["y"] - rect["h"] * pad / 2)
    w = min(1.0 - x, rect["w"] * (1 + pad))
    h = min(1.0 - y, rect["h"] * (1 + pad))
    px = int(round(x * fw)); py = int(round(y * fh)); pw = int(round(w * fw)); ph = int(round(h * fh))
    pw = max(16, min(fw - px, pw)); ph = max(16, min(fh - py, ph))
    # split top-bottom: facecam top 40%, game bottom 60%
    filt = (
        f"split=2[main][cam];"
        f"[cam]crop={pw}:{ph}:{px}:{py},scale=1080:768:force_original_aspect_ratio=increase,crop=1080:768,setsar=1[face];"
        f"[main]scale=1080:1152:force_original_aspect_ratio=increase,crop=1080:1152,setsar=1[game];"
        f"[face][game]vstack=inputs=2,fps=30"
    )
    return {"filter": filt, "mode_used": "streamer", "detector_used": "none", "fallback": False, "reason": "ok"}


def _read_frame_at(path: str | Path, t: float):
    try:
        import cv2
    except Exception:
        return None
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return None
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000.0)
    ok, frame = cap.read()
    cap.release()
    return frame if ok else None


def _scene_change_times(path: str | Path, duration: float, threshold: float = 28.0) -> list[float]:
    # Sample ~2fps for scene changes; cheap enough for short clips
    try:
        import cv2
    except Exception:
        return []
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    times = []
    prev = None
    step = 0.5
    t = step
    while t < duration:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
        ok, frame = cap.read()
        if not ok:
            break
        small = cv2.resize(frame, (160, 90))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        if prev is not None:
            diff = float(np.mean(cv2.absdiff(gray, prev)))
            if diff > threshold:
                times.append(t)
        prev = gray
        t += step
    cap.release()
    return times


def _voice_windows(path: str | Path, duration: float) -> list[float]:
    try:
        curve = __import__("clipflow.media", fromlist=["loudness_curve"]).loudness_curve(str(path))
    except Exception:
        return []
    if not curve:
        return []
    mx = max(curve) or 1.0
    # normalize to 0..1
    return [min(1.0, max(0.0, v / mx)) for v in curve]


def _voice_at(windows: list[float], t: float, step: float = 0.5) -> float:
    """Lee la curva de volumen (0.5 s por muestra por defecto) en el tiempo t."""
    if not windows:
        return 0.0
    step = max(0.01, float(step or 0.5))
    i = int(max(0, min(len(windows) - 1, round(float(t) / step))))
    # average over ~1s window
    lo = max(0, i - 1)
    hi = min(len(windows), i + 2)
    return sum(windows[lo:hi]) / (hi - lo)
