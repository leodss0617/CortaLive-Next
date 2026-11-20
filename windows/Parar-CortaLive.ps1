$root=Join-Path $env:LOCALAPPDATA 'CortaLive-Worker'
$f=Join-Path $root 'data/worker.pid'
if(Test-Path $f){
 $idText=(Get-Content $f -Raw).Trim()
 if($idText -match '^\d+$'){
  $pidToStop=[int]$idText
  $p=Get-CimInstance Win32_Process -Filter "ProcessId=$pidToStop" -ErrorAction SilentlyContinue
  if($p -and $p.CommandLine -match 'core\.engine'){Stop-Process -Id $pidToStop -ErrorAction SilentlyContinue}
 }
 Remove-Item $f -Force -ErrorAction SilentlyContinue
}
Write-Host 'Motor CortaLive desligado, se estava ativo.'
