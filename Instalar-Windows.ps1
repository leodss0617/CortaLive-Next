# Instale e execute o CortaLive Next no Windows. Rode na pasta descompactada.
param([switch]$AtalhoInicializacao)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
function Cmd($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }
if (-not (Cmd 'python')) { throw 'Python nao encontrado no computador.' }
if (-not (Cmd 'ffmpeg') -or -not (Cmd 'ffprobe')) { throw 'FFmpeg/FFprobe nao encontrados no PATH.' }
Write-Host 'Verificando capturador de livestream...'
python -m pip install --disable-pip-version-check --user 'streamlink>=8.6,<9' 'yt-dlp>=2026.10'
if ($LASTEXITCODE -ne 0) { throw 'Falha na instalacao do capturador de live.' }
$env:CORTALIVE_DATA = Join-Path $PSScriptRoot 'data'
if (-not (Test-Path $env:CORTALIVE_DATA)) { New-Item -ItemType Directory -Path $env:CORTALIVE_DATA | Out-Null }
$keyfile=Join-Path $env:CORTALIVE_DATA 'token.txt'
if (-not (Test-Path $keyfile)) {
  # First run generates a fresh token, not a hard-coded password.
  python -c "from core.engine import KEY; print('Chave gerada com sucesso')"
}
if ($AtalhoInicializacao) {
  $startup=[Environment]::GetFolderPath('Startup')
  $vbs=Join-Path $startup 'CortaLiveNext.vbs'
  $pythonw=(Get-Command pythonw -ErrorAction SilentlyContinue).Source
  if (-not $pythonw) { throw 'pythonw.exe nao encontrado.' }
  $script="Set w = CreateObject(""WScript.Shell"")`r`nw.Run """ & """" & """" & $pythonw & '"" -m core.engine --host 0.0.0.0 --port 8766", 0, False' + "`r`n"
  [IO.File]::WriteAllText($vbs,$script)
  Write-Host 'Atalho de inicializacao criado no Windows.'
}
$addresses = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {$_.IPAddress -like '192.168.*' -or $_.IPAddress -like '10.*' -or $_.IPAddress -like '172.*'} | Select-Object -ExpandProperty IPAddress
Write-Host 'Enderecos de rede:' ($addresses -join ', ')
Write-Host 'Chave de pareamento (mantenha privada):'
Get-Content $keyfile
Write-Host 'Servidor pronto para iniciar; mantenha este processo em execucao.'
python -m core.engine --host 0.0.0.0 --port 8766
