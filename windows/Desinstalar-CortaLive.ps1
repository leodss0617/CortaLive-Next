$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'CortaLive-Worker'
$startup=Join-Path ([Environment]::GetFolderPath('Startup')) 'CortaLive-Worker.vbs'
Write-Host 'DESATIVAR CORTALIVE WORKER' -ForegroundColor Yellow
Write-Host 'Isso desligara o motor e removera o inicio automatico neste usuario Windows.'
$ok=Read-Host 'Deseja desativar o CortaLive neste PC? [S/N]'
if($ok -notin @('s','S','sim','SIM','Sim')){Write-Host 'Cancelado.';exit 1}
$stop=Join-Path $root 'Parar-CortaLive.ps1'
if(Test-Path $stop){& $stop}
if(Test-Path $startup){Remove-Item $startup -Force}
Write-Host 'Motor desligado e inicio automatico removido.' -ForegroundColor Green
Write-Host 'Os clipes e a chave de pareamento foram preservados.' -ForegroundColor Yellow
Write-Host ('Pasta: '+$root)
Write-Host 'Para excluir os arquivos, salve antes os seus clipes e apague essa pasta manualmente.'
Read-Host 'Pressione Enter para sair' | Out-Null
