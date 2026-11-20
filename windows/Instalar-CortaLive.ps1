param()
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$root=Split-Path -Parent $PSScriptRoot
$dest=Join-Path $env:LOCALAPPDATA 'CortaLive-Worker'
Write-Host 'CortaLive — instalar motor de cortes neste PC Windows' -ForegroundColor Cyan
Write-Host 'Vai instalar Python, FFmpeg e bibliotecas, se necessario. A internet e necessaria.'
Write-Host 'Nao instala senhas de GitHub nem permite acesso remoto sem o seu pareamento.'
$ok=Read-Host 'Autorizar instalacao neste PC? [S/N]'
if($ok -notin @('S','s','SIM','sim')){Write-Host 'Cancelado.';exit 1}
if(-not(Test-Path (Join-Path $root 'core/engine.py'))){throw 'Extraia o ZIP inteiro antes de executar.'}
New-Item -ItemType Directory $dest -Force|Out-Null
foreach($folder in @('core','web','assets')){
 $src=Join-Path $root $folder
 if(-not(Test-Path $src)){throw "Pasta faltando: $folder"}
 $target=Join-Path $dest $folder
 New-Item -ItemType Directory $target -Force|Out-Null
 Copy-Item (Join-Path $src '*') $target -Recurse -Force
}
Copy-Item (Join-Path $root 'windows/Start-CortaLive.ps1') (Join-Path $dest 'Start-CortaLive.ps1') -Force
Copy-Item (Join-Path $root 'windows/Parar-CortaLive.ps1') (Join-Path $dest 'Parar-CortaLive.ps1') -Force
function Refresh-Path { $env:Path=[Environment]::GetEnvironmentVariable('Path','Machine')+';'+[Environment]::GetEnvironmentVariable('Path','User') }
function Find-Python {
 foreach($candidate in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe","$env:LOCALAPPDATA\Programs\Python\Python313\python.exe","C:\Program Files\Python312\python.exe")){
  if(Test-Path $candidate){return $candidate}
 }
 $cmd=Get-Command python.exe -ErrorAction SilentlyContinue
 if($cmd -and $cmd.Source -notlike '*WindowsApps*'){return $cmd.Source}
 return $null
}
function Winget {
 $w=Get-Command winget.exe -ErrorAction SilentlyContinue
 if(-not $w){throw 'Instale Windows App Installer (winget) pela Microsoft Store e execute novamente.'}
 return $w.Source
}
$python=Find-Python
if(-not $python) {
 Write-Host 'Instalando Python 3.12...' -ForegroundColor Cyan
 & (Winget) install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
 if($LASTEXITCODE -ne 0){throw 'Falha no Python. Reinicie o PC e execute novamente.'}
 Refresh-Path
 $python=Find-Python
}
if(-not $python){throw 'Python nao foi encontrado. Reinicie o PC e tente novamente.'}
$ff=Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
if(-not $ff) {
 Write-Host 'Instalando FFmpeg...' -ForegroundColor Cyan
 & (Winget) install -e --id Gyan.FFmpeg --silent --accept-package-agreements --accept-source-agreements
 if($LASTEXITCODE -ne 0){throw 'Falha no FFmpeg. Instale pelo winget e tente novamente.'}
 Refresh-Path
}
$ff=Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
if(-not $ff){
 $path=Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
 if(-not $path){throw 'FFmpeg indisponivel. Reinicie Windows e execute novamente.'}
 $env:Path+=';'+(Split-Path $path)
}
Write-Host 'Preparando ferramentas de captura e IA...' -ForegroundColor Cyan
& $python -m pip install --user --disable-pip-version-check streamlink yt-dlp faster-whisper opencv-python-headless
if($LASTEXITCODE -ne 0){throw 'Instalacao das bibliotecas falhou. Confira sua conexao.'}
& $python -m py_compile (Join-Path $dest 'core/engine.py')
if($LASTEXITCODE -ne 0){throw 'Codigo do motor nao passou no teste.'}
$startup=[Environment]::GetFolderPath('Startup')
$vbs=Join-Path $startup 'CortaLive-Worker.vbs'
$starter=(Join-Path $dest 'Start-CortaLive.ps1').Replace('"','""')
$command='powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File ""'+$starter+'""'
@('Set sh=CreateObject("WScript.Shell")',('sh.Run "'+$command+'",0,False'))|Set-Content -Path $vbs -Encoding Ascii
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dest 'Start-CortaLive.ps1')
Start-Sleep 3
$health=Invoke-RestMethod 'http://127.0.0.1:8766/health' -TimeoutSec 6
if(-not $health.ok){throw 'Motor instalado mas nao iniciou. Veja pasta de logs.'}
$token=Join-Path $dest 'data/token.txt'
$ips=@(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {$_.IPAddress -match '^(192\.168\.|10\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)'} | Select-Object -ExpandProperty IPAddress -Unique)
Write-Host ''
Write-Host 'PC PRONTO! Motor CortaLive rodando.' -ForegroundColor Green
Write-Host 'Painel deste PC: http://127.0.0.1:8766'
foreach($ip in $ips){Write-Host ('No Wi-Fi: http://'+$ip+':8766') -ForegroundColor Yellow}
Write-Host 'Chave de pareamento:'
if(Test-Path $token){Get-Content $token}
Write-Host 'No aplicativo: ⚡ Motores > Usar um computador > ⚙ Configurar enderecos.'
Write-Host 'Permita apenas REDE PRIVADA, caso o Windows Firewall solicite.'
Write-Host 'Para fora da mesma rede, utilize uma VPN privada (por exemplo, Tailscale).'
Write-Host 'No proximo login do Windows, o motor iniciara em segundo plano.'
Read-Host 'Pressione Enter para terminar' | Out-Null
