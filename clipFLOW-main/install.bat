@echo off
cd /d "%~dp0"
echo Instalando ClipFlow...
python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
echo.
echo Instalacion terminada. Ejecuta start.bat.
pause
