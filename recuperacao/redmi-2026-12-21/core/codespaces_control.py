"""On-demand GitHub Codespaces lifecycle. Runs ONLY inside local Termux server.
No GitHub token is placed in the APK or exposed over the web.
"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import threading
import time
import re

REPO = "leodss0617/CortaLive-Next"
_LOCK = threading.Lock()
_STATE={"state":"idle","message":"Pronto para ativar quando você quiser","codespace":"","url":"","updated":0}
_ALLOWED=re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9-]{3,128}$")

def enabled():
    return os.environ.get("CORTALIVE_LOCAL_CONTROLLER")=="1"

def state():
    with _LOCK: return dict(_STATE)

def _set(**updates):
    with _LOCK:
        _STATE.update(updates)
        _STATE["updated"]=time.time()

def _gh(*args,timeout=90):
    gh=shutil.which("gh")
    if not gh:raise RuntimeError("GitHub CLI não instalado no Termux.")
    try:
        p=subprocess.run([gh,*args],capture_output=True,text=True,timeout=timeout,
                         env={**os.environ,"GH_PROMPT_DISABLED":"1","GIT_TERMINAL_PROMPT":"0"})
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Tempo limite da operação GitHub.") from exc
    if p.returncode:
        err=(p.stderr or p.stdout or "Operação GitHub recusada").strip()
        raise RuntimeError(err[:280])
    return p.stdout.strip()

def _existing():
    raw=_gh("codespace","list","--json","name,state,repository","--limit","25")
    entries=json.loads(raw or "[]")
    for item in entries:
        if item.get("repository")==REPO and _ALLOWED.fullmatch(item.get("name","")):
            return item
    return None

def list_existing():
    if not enabled():raise RuntimeError("Controle disponível somente no Termux.")
    item=_existing()
    return {"exists":bool(item),"codespace":item.get("name","") if item else "",
            "state":item.get("state","absent") if item else "absent",
            "controller":state()}

def _run_action(create=False):
    try:
        _set(state="checking",message="Consultando Codespaces",url="")
        found=_existing()
        if not found:
            if not create:
                _set(state="needs_creation",message="Nenhum Codespace do CortaLive existe. Toque em Criar Codespace para autorizar.")
                return
            _set(state="creating",message="Criando Codespace (pode consumir horas gratuitas ou gerar cobrança)")
            name=_gh("codespace","create","-R",REPO,"-b","main",
                     "--display-name","CortaLive-Motor","--idle-timeout","30m",
                     "--default-permissions","--machine","basicLinux32gb",timeout=480).splitlines()[-1].strip()
            if not _ALLOWED.fullmatch(name):
                found=_existing()
                name=(found or {}).get("name","")
            if not _ALLOWED.fullmatch(name):
                raise RuntimeError("Codespace criado, mas o nome não foi confirmado. Confira sua lista no GitHub.")
        else:
            name=found["name"]
            _set(state="starting",message="Ligando Codespace pelo GitHub",codespace=name)
            if found.get("state") not in ("Available","available"):
                # Current GitHub CLI has no gh codespace start command; use official REST API.
                _gh("api","-X","POST",f"/user/codespaces/{name}/start",timeout=60)
        _set(state="starting",message="Aguardando servidor do Codespace e porta 8766",codespace=name)
        # Codespaces can stay Starting for minutes and post-create install may be longer.
        for i in range(36):
            time.sleep(5)
            item=_existing()
            if item and item["name"]==name and item.get("state","").lower() in ("available","running"):
                break
        else:
            _set(state="starting",message="GitHub está iniciando. Consulte o status novamente.",codespace=name)
            return
        _set(state="exposing",message="Publicando somente a porta 8766 (protegida pela chave CortaLive)",codespace=name)
        try:
            # This operation is only executed after user explicitly confirms activation.
            _gh("codespace","ports","visibility","8766:public","-c",name,timeout=30)
        except RuntimeError:
            # During startup the port can take some time to forward.
            pass
        url=f"https://{name}-8766.app.github.dev"
        _set(state="ready",message="Codespace ligado. Se o painel não abrir, verifique a porta 8766 no GitHub.",url=url,codespace=name)
    except Exception as e:
        _set(state="error",message=str(e)[:250])

def activate(create=False):
    if not enabled():raise RuntimeError("Ativação permitida somente no motor local do Termux.")
    with _LOCK:
        if _STATE["state"] in ("checking","creating","starting","exposing"):
            return dict(_STATE)
        _STATE.update(state="queued",message="Solicitação recebida",updated=time.time())
    threading.Thread(target=_run_action,args=(bool(create),),name="cortalive-codespace",daemon=True).start()
    return state()

def stop():
    if not enabled():raise RuntimeError("Controle permitido somente no Termux.")
    found=_existing()
    if not found:return {"state":"absent"}
    name=found["name"]
    _gh("codespace","stop","-c",name,timeout=40)
    _set(state="stopped",message="Codespace desligado a seu pedido",codespace=name,url="")
    return state()
