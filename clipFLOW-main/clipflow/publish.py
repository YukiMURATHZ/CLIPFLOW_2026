"""Entrega local de clips: prepara texto y abre el estudio, sin tokens ni nube."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import config

STUDIOS = {
    "youtube": "https://www.youtube.com/upload",
    "tiktok": "https://www.tiktok.com/tiktokstudio/upload",
}


def _origen(meta: dict[str, Any]) -> str:
    source = str(meta.get("source") or "").replace("\\", "/")
    if "://" in source:
        u = urlparse(source)
        host = (u.hostname or "").lower()
        partes = [p for p in u.path.split("/") if p]
        if "youtube" in host or "youtu.be" in host:
            return "YouTube"
        if "twitch" in host:
            return partes[0] if partes else "Twitch"
        if "kick" in host:
            return partes[0] if partes else "Kick"
        return host.split(".")[-2] if "." in host else host
    return Path(source).stem


def _tags(meta: dict[str, Any]) -> list[str]:
    nombre = re.sub(r"\W+", "", _origen(meta))[:24]
    base = [nombre] if len(nombre) >= 3 else []
    base += ["Shorts", "clips", "viral", "en vivo" if meta.get("live") else "gaming"]
    if meta.get("score", 0) >= 80:
        base.append("viral moment")
    out: list[str] = []
    for tag in base:
        limpio = re.sub(r"\W+", "", tag)
        if limpio and limpio.lower() not in {x.lower() for x in out}:
            out.append(limpio)
    return out[:12]


def prepare(meta: dict[str, Any], platform: str = "youtube") -> dict[str, Any]:
    """Devuelve el texto listo para pegar y la página de subida del estudio."""
    red = platform if platform in STUDIOS else "youtube"
    limite = 100 if red == "youtube" else 2200
    titulo = str(meta.get("title") or "Momento destacado")[:limite]
    texto = titulo
    for tag in _tags(meta):
        hashtag = f"#{tag}"
        if len(texto) + len(hashtag) + 1 <= limite:
            texto = f"{texto} {hashtag}"
        elif red != "youtube":
            texto += f" {hashtag}"
    return {
        "platform": red,
        "studio": STUDIOS[red],
        "caption": texto.strip(),
        "filename": Path(str(meta.get("file") or "")).name,
        "folder_opened": False,
    }


def reveal(file_path: str | Path) -> bool:
    """Muestra el MP4 seleccionado en el Explorador de Windows."""
    target = (config.ROOT / str(file_path)).resolve()
    if config.ROOT not in target.parents or not target.is_file():
        return False
    try:
        subprocess.Popen(["explorer", f"/select,{target}"], shell=False)
        return True
    except Exception:
        return False
