import subprocess
import sys
import shutil
from pathlib import Path

BASE = Path(__file__).parent

# Only add data dirs that exist
datas = []
static_dir = BASE / "clipflow" / "static"
if static_dir.exists():
    datas.extend(["--add-data", f"{static_dir};clipflow/static"])

data_dir = BASE / "clipflow" / "data"
if data_dir.exists():
    datas.extend(["--add-data", f"{data_dir};data"])

# Pre-bundle faster-whisper model
model_cache = Path.home() / ".cache" / "huggingface" / "hub" / "models--Systran--faster-whisper-base"
if model_cache.exists():
    datas.extend(["--add-data", f"{model_cache};models/models--Systran--faster-whisper-base"])
    print(f"[OK] Modelo Whisper encontrado: {model_cache}")
else:
    print("[WARN] Modelo Whisper no encontrado en cache local (se descargará en primera ejecución)")

# Exclude heavy unused dependencies to reduce size
excludes = [
    "torch", "torchvision", "torchaudio",
    "tensorflow", "tensorflow_estimator", "keras",
    "sklearn", "scipy", "pandas", "numpy.libs",
    "pyarrow", "av", "cv2", "mediapipe",
    "transformers", "accelerate", "safetensors",
    "optuna", "mlflow", "bentoml",
    "boto3", "botocore", "s3transfer",
    "grpc", "google", "oauthlib",
    "matplotlib", "seaborn", "plotly",
    "jupyter", "ipython", "notebook",
    "pytest", "ruff", "mypy", "bandit",
    "setuptools", "wheel", "pip", "pipenv",
]

cmd = [
    sys.executable, "-m", "PyInstaller",
    "--clean", "--noconfirm",
    "--name", "ClipFlow",
    "--onedir",           # Cambio: onedir en lugar de onefile
    "--windowed",
    "--icon", str(BASE / "clipflow" / "static" / "favicon.ico"),
    *datas,
    *[f"--exclude-module={m}" for m in excludes],
    "--hidden-import", "clipflow.ai",
    "--hidden-import", "clipflow.audio_fx",
    "--hidden-import", "clipflow.brand",
    "--hidden-import", "clipflow.captions",
    "--hidden-import", "clipflow.config",
    "--hidden-import", "clipflow.deps",
    "--hidden-import", "clipflow.editor",
    "--hidden-import", "clipflow.export",
    "--hidden-import", "clipflow.facecam",
    "--hidden-import", "clipflow.gpu",
    "--hidden-import", "clipflow.jobs",
    "--hidden-import", "clipflow.live",
    "--hidden-import", "clipflow.logging_setup",
    "--hidden-import", "clipflow.media",
    "--hidden-import", "clipflow.projects",
    "--hidden-import", "clipflow.publish",
    "--hidden-import", "clipflow.queue",
    "--hidden-import", "clipflow.reframe",
    "--hidden-import", "clipflow.render_check",
    "--hidden-import", "clipflow.settings",
    "--hidden-import", "clipflow.templates",
    "--hidden-import", "clipflow.translation",
    "--hidden-import", "clipflow.zoom",
    # Runtime hook para configurar cache dir
    "--runtime-hook", str(BASE / "runtime_hook.py"),
    str(BASE / "clipflow" / "app.py"),
]

print("Running:", " ".join(cmd))
result = subprocess.run(cmd, cwd=BASE)
sys.exit(result.returncode)