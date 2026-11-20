$ErrorActionPreference='Stop'
$root=Split-Path -Parent $MyInvocation.MyCommand.Path
$data=Join-Path $root 'data'
New-Item -ItemType Directory $data -Force|Out-Null
if(Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue){Write-Host 'Porta 8766 ja ocupada. Nao iniciarei um segundo motor.';exit 0}
$python=(Get-Command python.exe -ErrorAction SilentlyContinue).Source
if(-not $python){
 foreach($p in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe","$env:LOCALAPPDATA\Programs\Python\Python313\python.exe")){
  if(Test-Path $p){$python=$p;break}
 }
}
if(-not $python){throw 'Python nao encontrado'}
$win=Join-Path (Split-Path $python) 'pythonw.exe'
if(-not(Test-Path $win)){$win=$python}
$env:CORTALIVE_DATA=$data
$env:CORTALIVE_TRANSCRIBE='1'
$env:CORTALIVE_WHISPER_MODEL='base'
$env:CORTALIVE_RENDER_WIDTH='720'
$env:CORTALIVE_LOCAL_CONTROLLER='0'
$log=Join-Path $data 'starter.log'
try{
 $p=Start-Process -FilePath $win -ArgumentList @('-m','core.engine','--host','0.0.0.0','--port','8766') -WorkingDirectory $root -WindowStyle Hidden -PassThru
 Set-Content (Join-Path $data 'worker.pid') $p.Id
 Add-Content $log "$(Get-Date -Format s) Worker started PID $($p.Id)"
}catch{
 Add-Content $log "$(Get-Date -Format s) $($_.Exception.Message)"
 throw
}
