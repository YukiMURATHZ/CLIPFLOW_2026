@echo off
chcp 65001 >nul

echo Creando acceso directo en el Escritorio...

set "TARGET=%~dp0clipFLOW-main\Iniciar ClipFlow.bat"
set "SHORTCUT_NAME=ClipFlow.lnk"
set "DESCRIPTION=Inicia ClipFlow - Recortador local de videos con IA"
set "ICON=%~dp0clipFLOW-main\clipflow\static\favicon.ico"

powershell -Command ^
    "$WshShell = New-Object -ComObject WScript.Shell; ^
    $Shortcut = $WshShell.CreateShortcut('%USERPROFILE%\Desktop\%SHORTCUT_NAME%'); ^
    $Shortcut.TargetPath = '%TARGET%'; ^
    $Shortcut.WorkingDirectory = '%~dp0clipFLOW-main'; ^
    $Shortcut.IconLocation = '%ICON%,0'; ^
    $Shortcut.Description = '%DESCRIPTION%'; ^
    $Shortcut.Save()"

if %errorlevel% equ 0 (
    echo.
    echo [OK] Acceso directo creado en el Escritorio: %SHORTCUT_NAME%
    echo.
) else (
    echo.
    echo [ERROR] No se pudo crear el acceso directo
    echo.
)

pause