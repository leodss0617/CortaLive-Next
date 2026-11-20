from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from base64 import b64encode,b64decode
import hashlib,textwrap
root=Path(__file__).resolve().parents[1]
d=root/"windows/Instalar-CortaLive.ps1"
s=d.read_text(encoding="utf-8")
if "$root=$PSScriptRoot" in s:
    d.write_text(s.replace("$root=$PSScriptRoot","$root=Split-Path -Parent $PSScriptRoot",1),encoding="utf-8")
else:
    assert "Split-Path -Parent $PSScriptRoot" in s
output=Path.home()/"storage/downloads"
bundle=output/"CortaLive-Motor-PC-Facil-v2.7.0.zip"
files=[root/p for p in ("Instalar-CortaLive.cmd","Gerenciar-CortaLive.cmd","LEIA-ME-PC.txt","MOTORES-V2.4.md")]
for folder in ("core","web","assets","windows"):
    files.extend(p for p in (root/folder).rglob("*") if p.is_file()
                 and p.suffix not in (".pyc",".pyo")
                 and ".before-" not in p.name and ".v22" not in p.name and "__pycache__" not in str(p))
with ZipFile(bundle,"w",ZIP_DEFLATED,compresslevel=9) as z:
    for f in files:z.write(f,"CortaLive-Motor-PC/"+str(f.relative_to(root)))
with ZipFile(bundle) as z:
    names=z.namelist()
    assert all(f"CortaLive-Motor-PC/{n}" in names for n in ("Instalar-CortaLive.cmd","Gerenciar-CortaLive.cmd","core/engine.py","windows/Instalar-CortaLive.ps1","windows/Desinstalar-CortaLive.ps1"))
    assert not any("token.txt" in n or ".env" in n or "/data/" in n for n in names)
    windows_script=z.read("CortaLive-Motor-PC/windows/Instalar-CortaLive.ps1").decode()
    assert "Split-Path -Parent $PSScriptRoot" in windows_script
raw=bundle.read_bytes()
b64=b64encode(raw).decode("ascii")
marker="::CORTALIVE_EMBEDDED_ZIP_START"
header='''@echo off
setlocal
set "CORTALIVE_SELF_FILE=%~f0"
echo Abrindo instalador completo do CortaLive...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop';$self=[IO.File]::ReadAllText($env:CORTALIVE_SELF_FILE);$mark='::CORTALIVE_EMBEDDED_ZIP_START';$idx=$self.LastIndexOf($mark);if($idx -lt 0){throw 'Pacote ausente'};$base=$self.Substring($idx+$mark.Length).Trim();$bytes=[Convert]::FromBase64String($base);$tmp=Join-Path $env:TEMP ('CortaLiveSetup-'+[guid]::NewGuid().ToString('N'));New-Item -ItemType Directory $tmp -Force|Out-Null;$zip=Join-Path $tmp 'motor.zip';[IO.File]::WriteAllBytes($zip,$bytes);Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force;& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $tmp 'CortaLive-Motor-PC\\windows\\Instalar-CortaLive.ps1');$rc=$LASTEXITCODE;exit $rc"
set "rc=%ERRORLEVEL%"
if not "%rc%"=="0" pause
exit /b %rc%
'''
single=output/"CortaLive-PC-Instalador-Unico-v2.7.0.cmd"
single.write_bytes((header+marker+"\r\n"+"\r\n".join(textwrap.wrap(b64,112))+"\r\n").encode("utf-8"))
assert b64decode(single.read_text().split(marker)[-1].strip())==raw
print("INSTALLER_ZIP",bundle.name,len(raw),hashlib.sha256(raw).hexdigest())
print("INSTALLER_SINGLE_FILE",single.name,single.stat().st_size)
print("NO_GITHUB_PASSWORDS",not any(("gho_" in single.read_text(),"github_pat_" in single.read_text())))
