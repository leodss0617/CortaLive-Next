@echo off
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\Instalar-CortaLive.ps1"
if errorlevel 1 (
 echo.
 echo O instalador encontrou um problema. Leia o erro acima.
 pause
)
