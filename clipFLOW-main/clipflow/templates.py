"""Plantillas de subtítulos para ClipFlow Fase 4.

Incluye 3 plantillas predefinidas no borrables y CRUD para plantillas propias.
Las plantillas se guardan en data/templates.json (solo user templates).
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from . import config

_LOCK = threading.RLock()

PREDEFINED: dict[str, dict[str, Any]] = {
    "minimal": {
        "id": "minimal",
        "name": "Minimal",
        "predefined": True,
        "deletable": False,
        "font": "Arial",
        "font_size": 58,
        "primary_color": "#FFFFFF",
        "outline_color": "#000000",
        "outline": 4,
        "shadow": 1,
        "bold": True,
        "italic": False,
        "uppercase": False,
        "position": "bottom",
        "margin_v": 120,
        "alignment": 2,
        "animation": "none",
        "karaoke": False,
    },
    "impacto": {
        "id": "impacto",
        "name": "Impacto",
        "predefined": True,
        "deletable": False,
        "font": "Arial Black",
        "font_size": 74,
        "primary_color": "#FFFFFF",
        "outline_color": "#000000",
        "outline": 8,
        "shadow": 3,
        "bold": True,
        "italic": False,
        "uppercase": True,
        "position": "bottom",
        "margin_v": 330,
        "alignment": 2,
        "animation": "pop",
        "karaoke": False,
    },
    "karaoke": {
        "id": "karaoke",
        "name": "Karaoke",
        "predefined": True,
        "deletable": False,
        "font": "Arial Black",
        "font_size": 70,
        "primary_color": "#FFFFFF",
        "outline_color": "#000000",
        "secondary_color": "#FFD54A",
        "outline": 7,
        "shadow": 2,
        "bold": True,
        "italic": False,
        "uppercase": False,
        "position": "bottom",
        "margin_v": 330,
        "alignment": 2,
        "animation": "karaoke",
        "karaoke": True,
    },
}

_ALLOWED_POS = {"bottom", "center", "top"}
_ALLOWED_ANIM = {"none", "pop", "karaoke"}
_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _templates_path() -> Path:
    return config.DATA / "templates.json"


def _read_user_templates() -> list[dict[str, Any]]:
    p = _templates_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def _write_user_templates(items: list[dict[str, Any]]) -> None:
    p = _templates_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _norm_color(val: Any, default: str) -> str:
    s = str(val or default).strip()
    if not s.startswith("#"):
        s = "#" + s
    if len(s) == 4:
        s = "#" + "".join(ch * 2 for ch in s[1:])
    if _COLOR_RE.match(s):
        return s.upper()
    return default


def normalize_template(t: dict[str, Any], *, predefined: bool = False) -> dict[str, Any]:
    base = PREDEFINED.get(str(t.get("id", "")), PREDEFINED["minimal"])
    out: dict[str, Any] = {}
    tid = str(t.get("id") or base.get("id") or uuid.uuid4().hex[:10]).strip()
    if predefined and tid in PREDEFINED:
        out = dict(PREDEFINED[tid])
        return out
    out["id"] = tid
    out["name"] = str(t.get("name") or "Plantilla").strip()[:60] or "Plantilla"
    out["predefined"] = bool(predefined or t.get("predefined", False))
    out["deletable"] = not out["predefined"]
    out["font"] = str(t.get("font") or base.get("font") or "Arial").strip()[:80] or "Arial"
    try:
        out["font_size"] = max(24, min(120, int(float(t.get("font_size", base.get("font_size", 58))))))
    except Exception:
        out["font_size"] = int(base.get("font_size", 58))
    out["primary_color"] = _norm_color(t.get("primary_color"), str(base.get("primary_color", "#FFFFFF")))
    out["outline_color"] = _norm_color(t.get("outline_color"), str(base.get("outline_color", "#000000")))
    sec = t.get("secondary_color", base.get("secondary_color"))
    out["secondary_color"] = _norm_color(sec, "#FFD54A") if sec else _norm_color(base.get("secondary_color", "#FFD54A"), "#FFD54A")
    try:
        out["outline"] = max(0, min(16, int(float(t.get("outline", base.get("outline", 4))))))
    except Exception:
        out["outline"] = int(base.get("outline", 4))
    try:
        out["shadow"] = max(0, min(10, int(float(t.get("shadow", base.get("shadow", 1))))))
    except Exception:
        out["shadow"] = int(base.get("shadow", 1))
    out["bold"] = bool(t.get("bold", base.get("bold", True)))
    out["italic"] = bool(t.get("italic", base.get("italic", False)))
    out["uppercase"] = bool(t.get("uppercase", base.get("uppercase", False)))
    pos = str(t.get("position", base.get("position", "bottom")) or "bottom").strip().lower()
    out["position"] = pos if pos in _ALLOWED_POS else "bottom"
    try:
        out["margin_v"] = max(30, min(900, int(float(t.get("margin_v", base.get("margin_v", 120))))))
    except Exception:
        out["margin_v"] = int(base.get("margin_v", 120))
    # Alignment: ASS 2=bottom-center,5=middle-center,8=top-center
    align_map = {"bottom": 2, "center": 5, "top": 8}
    out["alignment"] = align_map.get(out["position"], 2)
    anim = str(t.get("animation", base.get("animation", "none")) or "none").strip().lower()
    out["animation"] = anim if anim in _ALLOWED_ANIM else "none"
    out["karaoke"] = bool(t.get("karaoke", base.get("karaoke", False)))
    if out["animation"] == "karaoke":
        out["karaoke"] = True
    return out


def list_templates() -> list[dict[str, Any]]:
    with _LOCK:
        users = _read_user_templates()
    out = [dict(v) for v in PREDEFINED.values()]
    for t in users:
        try:
            nt = normalize_template(t, predefined=False)
            if nt["id"] in PREDEFINED:
                nt["id"] = "u-" + uuid.uuid4().hex[:8]
            out.append(nt)
        except Exception:
            continue
    return out


def get_template(template_id: str) -> dict[str, Any]:
    tid = str(template_id or "minimal").strip().lower()
    if tid in PREDEFINED:
        return dict(PREDEFINED[tid])
    with _LOCK:
        users = _read_user_templates()
    for t in users:
        if str(t.get("id")) == template_id:
            return normalize_template(t)
    return dict(PREDEFINED["minimal"])


def save_template(data: dict[str, Any]) -> dict[str, Any]:
    tid = str(data.get("id") or "").strip()
    if tid in PREDEFINED:
        # predefined are not editable as same id; create copy if user tries
        data = dict(data)
        data["id"] = ""
        tid = ""
    if not tid:
        data = dict(data)
        data["id"] = "u-" + uuid.uuid4().hex[:10]
    tpl = normalize_template(data, predefined=False)
    with _LOCK:
        users = _read_user_templates()
        replaced = False
        for i, u in enumerate(users):
            if str(u.get("id")) == tpl["id"]:
                users[i] = tpl
                replaced = True
                break
        if not replaced:
            users.append(tpl)
        _write_user_templates(users[:200])
    return tpl


def delete_template(template_id: str) -> tuple[bool, str]:
    tid = str(template_id or "").strip()
    if not tid:
        return False, "Falta id de plantilla."
    if tid in PREDEFINED:
        return False, "Las plantillas predefinidas no se pueden borrar."
    with _LOCK:
        users = _read_user_templates()
        new_users = [u for u in users if str(u.get("id")) != tid]
        if len(new_users) == len(users):
            return False, "Plantilla no encontrada."
        _write_user_templates(new_users)
    return True, ""


def resolve_template(template_id: str | None, settings_phase4: dict[str, Any] | None = None) -> dict[str, Any]:
    p4 = settings_phase4 or {}
    tid = str(template_id or p4.get("subtitle_template") or "minimal").strip().lower()
    tpl = get_template(tid)
    if not tpl:
        tpl = dict(PREDEFINED["minimal"])
    return tpl
