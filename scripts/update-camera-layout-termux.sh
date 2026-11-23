#!/data/data/com.termux/files/usr/bin/bash
# Atualiza apenas a identidade visual da câmera única, preservando alterações locais.
# NUNCA encerra captura ou renderização ativa. Em conflito, não instala nada.
set -Eeuo pipefail
SYNC="$HOME/.cortalive-repo-sync"
LIVE="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
STAGE="$(mktemp -d)"
BACKUP="$HOME/CortaLive-Backups/camera-layout-$(date +%Y%m%d-%H%M%S)"
STOP_STARTED=0
INSTALLED=0
cleanup() {
  rc=$?
  trap - EXIT
  if [ "$rc" -ne 0 ] && [ "$STOP_STARTED" = 1 ]; then
    echo "Atualização não concluída. Restaurando a versão anterior, se necessário."
    if [ "$INSTALLED" = 1 ]; then
      cp -p "$BACKUP/layout_v3.py" "$LIVE/core/layout_v3.py" || true
      cp -p "$BACKUP/engine.py" "$LIVE/core/engine.py" || true
    fi
    bash "$LIVE/scripts/termux-server.sh" start || true
  fi
  rm -rf "$STAGE"
  exit "$rc"
}
trap cleanup EXIT
[ -d "$SYNC/.git" ] && [ -f "$LIVE/core/layout_v3.py" ] && [ -f "$LIVE/core/engine.py" ] || {
  echo "BLOQUEADO: clone ou motor não encontrado. Não houve alteração."; exit 2;
}
echo "1/6 Atualizando repositório de referência."
git -C "$SYNC" pull --ff-only origin main
[ -f "$SYNC/scripts/merge-camera-brand.py" ] || { echo "Script de integração ausente."; exit 2; }

echo "2/6 Integrando somente os novos recursos visuais ao código personalizado."
python "$SYNC/scripts/merge-camera-brand.py" \
  "$LIVE/core/engine.py" "$LIVE/core/layout_v3.py" "$STAGE"
# As mudanças são preparadas fora do motor e só entram depois do backup.
python - "$STAGE" <<'PY'
from pathlib import Path
import ast,sys
d=Path(sys.argv[1])
for name in ("engine.py","layout_v3.py"):
    ast.parse((d/name).read_text(encoding="utf8"),filename=name)
assert "single_camera=" in (d/"engine.py").read_text(encoding="utf8")
assert "socialicons" in (d/"layout_v3.py").read_text(encoding="utf8")
print("Sintaxe e integração visual verificadas.")
PY

echo "3/6 Consultando monitoramento e fila, sem parar nenhuma live."
python - "$DATA" <<'PY'
import json,pathlib,sqlite3,subprocess,sys,urllib.request
root=pathlib.Path(sys.argv[1]); db=root/"next.sqlite3"; token=root/"token.txt"
if not db.is_file(): sys.exit("BLOQUEADO: banco do motor não encontrado, segurança não confirmada.")
states=("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING")
try:
    with sqlite3.connect("file:"+str(db)+"?mode=ro",uri=True,timeout=5) as con:
        active=con.execute("SELECT COUNT(*) FROM jobs WHERE state IN ("+",".join("?" for _ in states)+")",states).fetchone()[0]
        marks=con.execute("SELECT COUNT(*) FROM marks WHERE status IN ('pending','rendering')").fetchone()[0]
except Exception as e: sys.exit("BLOQUEADO: falha ao consultar banco ("+type(e).__name__+").")
if active or marks: sys.exit("BLOQUEADO: "+str(active)+" trabalho(s) e "+str(marks)+" marcação(ões) pendentes. Nenhum reinício.")
try:
    with urllib.request.urlopen("http://127.0.0.1:8766/health",timeout=4) as r: online=r.status==200
except (OSError,TimeoutError): online=False
if online:
    if not token.is_file(): sys.exit("BLOQUEADO: token de conferência indisponível.")
    req=urllib.request.Request("http://127.0.0.1:8766/api/status",headers={"Cookie":"cortalive_session="+token.read_text(encoding="utf8").strip()})
    try:
        with urllib.request.urlopen(req,timeout=8) as r:
            if r.status!=200: raise RuntimeError("API não respondeu 200")
            payload=json.load(r)
    except Exception as e: sys.exit("BLOQUEADO: não foi possível verificar API ("+type(e).__name__+").")
    render=payload.get("render") or {}
    if payload.get("active_captures") or render.get("current") or render.get("queued"):
        sys.exit("BLOQUEADO: existe captura ou renderização na API. Nenhum reinício.")
# Se a API estiver offline mas houver processo do motor vivo, não avançar.
p=subprocess.run(["ps","-A","-o","args="],capture_output=True,text=True)
if p.returncode: sys.exit("BLOQUEADO: não foi possível verificar processos.")
lines=p.stdout.splitlines()
if not online and any("core.engine" in s and "python" in s for s in lines):
    sys.exit("BLOQUEADO: motor ativo sem API acessível. Nenhum reinício.")
if any(("ffmpeg" in s or "streamlink" in s) and not ("ps -A" in s) for s in lines):
    sys.exit("BLOQUEADO: FFmpeg ou Streamlink ainda em execução.")
print("Conferência de segurança passou: sem gravação ou edição ativa.")
PY

echo "4/6 Criando backup obrigatório antes de alterar arquivos."
mkdir -p "$BACKUP"
cp -p "$LIVE/core/layout_v3.py" "$BACKUP/layout_v3.py"
cp -p "$LIVE/core/engine.py" "$BACKUP/engine.py"

echo "5/6 Reiniciando somente após parada segura pelo supervisor."
STOP_STARTED=1
bash "$LIVE/scripts/termux-server.sh" stop
# Marque antes da primeira cópia: se uma das cópias falhar, o backup será restaurado.
INSTALLED=1
cp -p "$STAGE/layout_v3.py" "$LIVE/core/layout_v3.py"
cp -p "$STAGE/engine.py" "$LIVE/core/engine.py"
(cd "$LIVE" && python -m compileall -q core/layout_v3.py core/engine.py)
# O teste de regressão da identidade usa as fontes do motor instalado.
(cd "$LIVE" && PYTHONPATH="$LIVE" python -m unittest discover -s "$SYNC/tests" -p "test_layout_v3.py" -q)

echo "6/6 Inicializando motor atualizado e verificando /health."
bash "$LIVE/scripts/termux-server.sh" start
curl -fsS --max-time 8 http://127.0.0.1:8766/health >/dev/null
STOP_STARTED=0
echo "ATUALIZADO: identidade do modo câmera única aplicada; motor online."
echo "BACKUP: $BACKUP"
