$ErrorActionPreference='Stop'
$py=Get-Command python.exe -ErrorAction Stop
Write-Host 'Instalando transcricao opcional (pode exigir download grande)...'
& $py.Source -m pip install --user --prefer-binary faster-whisper opencv-python-headless
if($LASTEXITCODE -ne 0){throw 'Falha na instalacao da transcricao'}
Write-Host 'Transcricao opcional instalada.' -ForegroundColor Green
