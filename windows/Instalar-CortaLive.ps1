param()
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $env:LOCALAPPDATA 'CortaLive-Worker'
$data = Join-Path $dest 'data'
$tokenFile = Join-Path $data 'token.txt'

Write-Host ''
Write-Host 'CORTALIVE NEXT | INSTALADOR WINDOWS 2.7.1' -ForegroundColor Cyan
Write-Host 'Este programa instala o motor de cortes, sem navegador ou icone na bandeja.'
Write-Host 'Depois da instalacao ele inicia discretamente a cada login no Windows.'
Write-Host 'O motor continua visivel no Gerenciador de Tarefas e pode ser interrompido.'
Write-Host 'A primeira instalacao precisa de internet e das autorizacoes do Windows.'
Write-Host ''
$consent = Read-Host 'Deseja configurar este computador como motor auxiliar CortaLive? [S/N]'
if ($consent -notin @('S','s','SIM','Sim','sim')) { Write-Host 'Instalacao cancelada.'; exit 1 }
if (-not (Test-Path (Join-Path $root 'core\engine.py'))) { throw 'Pacote incompleto. Use o instalador completo do CortaLive.' }
if (Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue) { throw 'Ja existe um motor na porta 8766. Para atualizar, pare-o pelo Gerenciar-CortaLive.cmd e execute o instalador novamente. Os clipes serao preservados.' }

# Store only locally. Never include the secret in the GitHub repository or command line.
New-Item -ItemType Directory -Path $data -Force | Out-Null
$generated = $false
$chosenKey = $null
$hasKey = Test-Path -LiteralPath $tokenFile
if ($hasKey) {
    Write-Host 'Este PC ja tem uma chave de pareamento; ela sera preservada.' -ForegroundColor Yellow
    Write-Host 'Para alterar a chave, pare o motor antes e remova o arquivo token.txt local conscientemente.'
} else {
    $useOwn = Read-Host 'Deseja informar uma chave de pareamento sua? [S/N] (N = gerar uma chave nova)'
    if ($useOwn -in @('S','s','SIM','Sim','sim')) {
        $secure = Read-Host 'Cole a sua chave CortaLive (nao aparece na tela)' -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { $chosenKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr); $secure.Dispose() }
        if ($chosenKey -notmatch '^[A-Za-z0-9_-]{24,128}$') {
            throw 'Chave invalida. Use 24 a 128 caracteres entre letras, numeros, _ e -.'
        }
    } else {
        $bytes = New-Object byte[] 32
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) }
        finally { $rng.Dispose() }
        $chosenKey = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
        $generated = $true
    }
}

# Copy only application source; never overwrite data/history belonging to this PC.
foreach ($folder in @('core','web','assets')) {
    $source = Join-Path $root $folder
    if (-not (Test-Path -LiteralPath $source)) { throw "Pasta ausente: $folder" }
    $target = Join-Path $dest $folder
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    Copy-Item -Path (Join-Path $source '*') -Destination $target -Recurse -Force
}
foreach ($script in @('Start-CortaLive.ps1','Parar-CortaLive.ps1','Desinstalar-CortaLive.ps1')) {
    Copy-Item (Join-Path $root ('windows\' + $script)) (Join-Path $dest $script) -Force
}
Copy-Item (Join-Path $root 'Gerenciar-CortaLive.cmd') (Join-Path $dest 'Gerenciar-CortaLive.cmd') -Force

if ($null -ne $chosenKey -and -not (Test-Path -LiteralPath $tokenFile)) {
    [IO.File]::WriteAllText($tokenFile,$chosenKey,([System.Text.UTF8Encoding]::new($false)))
    # NTFS profile directory already restricts access; explicit owner ACL on secret.
    try {
        $acl = [System.Security.AccessControl.FileSecurity]::new()
        $acl.SetOwner([Security.Principal.WindowsIdentity]::GetCurrent().User)
        $acl.SetAccessRuleProtection($true,$false)
        $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
        $rule = [System.Security.AccessControl.FileSystemAccessRule]::new($owner,[System.Security.AccessControl.FileSystemRights]::FullControl,[System.Security.AccessControl.AccessControlType]::Allow)
        $acl.AddAccessRule($rule)
        Set-Acl -Path $tokenFile -AclObject $acl
    } catch {
        Write-Warning 'Nao foi possivel restringir a permissao da chave; ela continua no perfil do usuario.'
    }
}

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path','User')
}
function Find-Python {
    foreach ($item in @(
      "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
      "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
      "C:\Program Files\Python312\python.exe"
    )) { if (Test-Path $item) { return $item } }
    $found = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($found -and $found.Source -notlike '*WindowsApps*') { return $found.Source }
    return $null
}
function Require-WinGet {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) { throw 'O Windows precisa do App Installer (winget). Instale pela Microsoft Store e tente novamente.' }
    return $winget.Source
}

$python = Find-Python
if (-not $python) {
    Write-Host 'Baixando Python 3.12 pelo gerenciador Windows (a velocidade depende da internet)...' -ForegroundColor Cyan
    & (Require-WinGet) install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar Python. Reinicie o PC e tente novamente.' }
    Refresh-Path; $python = Find-Python
}
if (-not $python) { throw 'Python nao encontrado. Reinicie o Windows e execute novamente.' }
$ff = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
if (-not $ff) {
    Write-Host 'Instalando FFmpeg...' -ForegroundColor Cyan
    & (Require-WinGet) install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar FFmpeg.' }
    Refresh-Path
}
if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
    $ffBinary = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue |
      Select-Object -First 1 -ExpandProperty FullName
    if (-not $ffBinary) { throw 'FFmpeg nao encontrado. Reinicie o Windows e execute novamente.' }
    $env:Path += ';' + (Split-Path $ffBinary)
}
Write-Host 'Instalando capturadores basicos (modo rapido); transcricao IA opcional...' -ForegroundColor Cyan
# Install lightweight core first. Heavy transcription models are optional.
& $python -m pip install --user --disable-pip-version-check --prefer-binary streamlink yt-dlp
if ($LASTEXITCODE -ne 0) { throw 'Falha nas bibliotecas. Confira a internet.' }
& $python -m py_compile (Join-Path $dest 'core\engine.py')
if ($LASTEXITCODE -ne 0) { throw 'Motor nao passou na validacao Python.' }

# No startup browser and no taskbar window. .vbs has an explicit user-created startup entry.
$startup = [Environment]::GetFolderPath('Startup')
$vbs = Join-Path $startup 'CortaLive-Worker.vbs'
$startScript = (Join-Path $dest 'Start-CortaLive.ps1').Replace('"','""')
$runHidden = 'powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File ""' + $startScript + '""'
@('Set sh=CreateObject("WScript.Shell")',('sh.Run "' + $runHidden + '",0,False')) |
    Set-Content -Path $vbs -Encoding Ascii

# Run background motor now. Reinstall does not overwrite an active worker.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dest 'Start-CortaLive.ps1')
Start-Sleep -Seconds 3
$healthy = Invoke-RestMethod 'http://127.0.0.1:8766/health' -TimeoutSec 6
if (-not $healthy.ok) { throw 'O motor nao respondeu; consulte os logs na pasta de dados.' }

$ips = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -match '^(192\.168\.|10\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)' } |
    Select-Object -ExpandProperty IPAddress -Unique)

Write-Host ''
Write-Host 'CORTALIVE INSTALADO COM SUCESSO' -ForegroundColor Green
Write-Host 'Motor iniciado em segundo plano, sem navegador ou icone na barra.'
Write-Host 'O motor sera iniciado automaticamente apos o login neste usuario Windows.'
Write-Host 'Endereco local: http://127.0.0.1:8766'
foreach ($ip in $ips) { Write-Host ('Endereco na mesma rede Wi-Fi: http://' + $ip + ':8766') -ForegroundColor Yellow }
if ($generated) {
    Write-Host 'Chave gerada para inserir no aplicativo (guarde em local seguro):' -ForegroundColor Yellow
    Write-Host $chosenKey -ForegroundColor Cyan
} elseif ($null -ne $chosenKey) {
    Write-Host 'A chave informada foi configurada no computador. Use-a no aplicativo.' -ForegroundColor Green
} else {
    Write-Host 'A chave anterior deste PC foi preservada. Consulte a copia segura que ja possui.'
}
Write-Host 'No APK: Motores > PC auxiliar > Configuracoes. Informe endereco e chave.'
Write-Host 'Para administrar ou desinstalar, use Gerenciar-CortaLive.cmd.'
Write-Host 'O programa permanece visivel no Gerenciador de Tarefas e pode ser parado.'
Write-Host 'Se o Firewall perguntar, permita acesso somente em rede PRIVADA.'
Write-Host 'Para usar fora do Wi-Fi, configure uma VPN privada, nao exponha a porta 8766 na internet.'
Read-Host 'Pressione Enter para fechar o instalador' | Out-Null
