$ErrorActionPreference='Stop'
$root=Split-Path -Parent $MyInvocation.MyCommand.Path
$data=Join-Path $root 'data'
New-Item -ItemType Directory $data -Force | Out-Null

if (Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue) {
    Write-Output 'Motor CortaLive ja esta na porta 8766; mantendo processo existente.'
    exit 0
}

$python=$null
foreach ($item in @(
    "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
    "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
    "C:\Program Files\Python312\python.exe"
)) {
    if (Test-Path $item) { $python=$item; break }
}
if (-not $python) {
    $cmd=Get-Command python.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*WindowsApps*') { $python=$cmd.Source }
}
if (-not $python) { throw 'Python nao encontrado. Reinstale o CortaLive Worker.' }
$pythonw=Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { $pythonw=$python }

$env:CORTALIVE_DATA=$data
$env:CORTALIVE_TRANSCRIBE='1'
$env:CORTALIVE_WHISPER_MODEL='base'
$env:CORTALIVE_RENDER_WIDTH='720'
$env:CORTALIVE_LOCAL_CONTROLLER='0'
try {
    $proc=Start-Process -FilePath $pythonw -ArgumentList @('-m','core.engine','--host','0.0.0.0','--port','8766') -WorkingDirectory $root -WindowStyle Hidden -PassThru
    [IO.File]::WriteAllText((Join-Path $data 'worker.pid'),[string]$proc.Id)
    Add-Content (Join-Path $data 'starter.log') "$(Get-Date -Format s) CortaLive iniciado no Windows. PID $($proc.Id)"
} catch {
    Add-Content (Join-Path $data 'starter.log') "$(Get-Date -Format s) Falha: $($_.Exception.Message)"
    throw
}
