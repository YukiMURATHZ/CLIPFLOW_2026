@echo off
cd /d "%~dp0"
title ClipFlow - servidor local
if not exist ".venv\Scripts\python.exe" (
  echo Falta el entorno virtual. Ejecuta install.bat primero.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
start "" /min powershell -NoProfile -Command "Start-Sleep -Seconds 4; Start-Process 'http://127.0.0.1:8770'"
echo.
echo  ClipFlow corriendo en http://127.0.0.1:8770
echo  Cierra esta ventana para detener la aplicacion.
echo.
python -m uvicorn clipflow.app:app --host 127.0.0.1 --port 8770
pause
