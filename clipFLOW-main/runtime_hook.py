"""Runtime hook para configurar cache directories persistentes en PyInstaller --onedir."""
import os
import sys
from pathlib import Path

# En --onedir, sys._MEIPAP no existe; usamos el directorio del ejecutable
if getattr(sys, 'frozen', False):
    # Ejecutable PyInstaller --onedir: sys.executable = dist/ClipFlow/ClipFlow.exe
    BASE_DIR = Path(sys.executable).parent
    INTERNAL_DIR = BASE_DIR / "_internal"
else:
    # Desarrollo normal
    BASE_DIR = Path(__file__).parent.parent
    INTERNAL_DIR = BASE_DIR

# Configurar cache de faster-whisper / huggingface
# El modelo se incluye con --add-data "source;models/faster-whisper-base" -> _internal/models/faster-whisper-base
MODEL_DIR = INTERNAL_DIR / "models" / "faster-whisper-base"
if MODEL_DIR.exists():
    os.environ["HF_HOME"] = str(INTERNAL_DIR / "models")
    os.environ["TRANSFORMERS_CACHE"] = str(INTERNAL_DIR / "models")
    os.environ["HF_HUB_CACHE"] = str(INTERNAL_DIR / "models")
    print(f"[ClipFlow] Modelo Whisper configurado en: {MODEL_DIR}")
else:
    # Fallback a directorio persistente en data/
    DATA_DIR = BASE_DIR / "data" / "models"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(DATA_DIR)
    os.environ["TRANSFORMERS_CACHE"] = str(DATA_DIR)
    os.environ["HF_HUB_CACHE"] = str(DATA_DIR)
    print(f"[ClipFlow] Cache Whisper en: {DATA_DIR}")

# Configurar cache de faster-whisper específico
ctranslate2_cache = BASE_DIR / "data" / "ctranslate2"
ctranslate2_cache.mkdir(parents=True, exist_ok=True)
os.environ["CTRANSLATE2_CACHE_DIR"] = str(ctranslate2_cache)