# CortaLive Next no Windows. Inicia automaticamente no logon do usuario.
$ErrorActionPreference='SilentlyContinue'
$root=Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw=(Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pythonw) { $pythonw='C:\Users\farma\AppData\Local\Programs\Python\Python312\pythonw.exe' }
if ((Test-Path $pythonw) -and -not (Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue)) {
    $env:CORTALIVE_TRANSCRIBE='1'
    $env:CORTALIVE_WHISPER_MODEL='tiny'
    Start-Process -FilePath $pythonw -ArgumentList @('-m','core.engine','--host','127.0.0.1','--port','8766') -WorkingDirectory $root -WindowStyle Hidden
}
$tunnel=Join-Path $root 'cloudflared.exe'
if (Test-Path $tunnel) {
    $present=Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'cloudflared.exe' -and $_.CommandLine -like '*8766*' }
    if (-not $present) {
        $log=Join-Path $root 'tunnel.log'
        Start-Process -FilePath $tunnel -ArgumentList @('tunnel','--no-autoupdate','--url','http://127.0.0.1:8766','--logfile',('"'+$log+'"')) -WorkingDirectory $root -WindowStyle Hidden
    }
}
