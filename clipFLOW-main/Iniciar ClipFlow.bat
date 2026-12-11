@echo off
chcp 65001 >nul
title ClipFlow - Iniciando...
color 0A
echo.
echo  ==========================================
echo   ClipFlow v2.1.0 - Iniciando servidor...
echo  ==========================================
echo.
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python no encontrado en PATH
    echo Instala Python 3.10+ desde https://python.org
    pause
    exit /b 1
)
echo [INFO] Iniciando servidor ClipFlow en http://127.0.0.1:8770 ...
python -m uvicorn clipflow.app:app --host 127.0.0.1 --port 8770
