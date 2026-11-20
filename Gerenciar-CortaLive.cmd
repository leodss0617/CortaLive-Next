@echo off
setlocal
:menu
cls
echo ==========================================
echo    CORTALIVE - GERENCIAR MOTOR WINDOWS
echo ==========================================
echo 1. Ver se o motor esta funcionando
echo 2. Iniciar motor em segundo plano
echo 3. Parar motor
echo 4. Desativar inicio automatico
echo 0. Sair
set /p "choice=Escolha: "
if "%choice%"=="1" goto status
if "%choice%"=="2" goto start
if "%choice%"=="3" goto stop
if "%choice%"=="4" goto uninstall
if "%choice%"=="0" exit /b 0
goto menu
:status
powershell.exe -NoProfile -Command "try { $s=Invoke-RestMethod 'http://127.0.0.1:8766/health' -TimeoutSec 3; if($s.ok){Write-Host 'ATIVO' -ForegroundColor Green}else{Write-Host 'NAO RESPONDE'}} catch {Write-Host 'INATIVO' -ForegroundColor Yellow}"
pause
goto menu
:start
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-CortaLive.ps1"
pause
goto menu
:stop
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Parar-CortaLive.ps1"
pause
goto menu
:uninstall
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Desinstalar-CortaLive.ps1"
pause
goto menu
