#!/data/data/com.termux/files/usr/bin/bash
# Atualiza apenas arquivos do motor Termux revisados, após confirmação de repouso.
set -Eeuo pipefail
umask 077

HOME_DIR="$(cd -- "${HOME:?HOME não definido}" && pwd -P)"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
SYNC="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
LIVE="$HOME_DIR/CortaLive-Next"
DATA="$HOME_DIR/.cortalive-termux"
BACKUP_ROOT="$HOME_DIR/CortaLive-Backups"
STAGE="$(mktemp -d "$HOME_DIR/.cortalive-termux-update.XXXXXX")"
BACKUP=""
STOP_ATTEMPTED=0
INSTALLED=0

cleanup() {
  rc=$?
  trap - EXIT
  if (( rc != 0 && STOP_ATTEMPTED )); then
    if (( INSTALLED )) && [[ -n "$BACKUP" && -d "$BACKUP" ]]; then
      python "$SYNC/scripts/termux_runtime_sync.py" rollback "$LIVE" "$BACKUP" || true
    fi
    bash "$LIVE/scripts/termux-server.sh" start || true
  fi
  rm -rf -- "$STAGE"
  exit "$rc"
}
trap cleanup EXIT

die() { printf 'BLOQUEADO: %s\n' "$1" >&2; exit 2; }
is_git_root() {
  local actual
  [[ -e "$SYNC/.git" ]] || return 1
  actual="$(git -C "$SYNC" rev-parse --show-toplevel 2>/dev/null)" || return 1
  [[ "$(cd -- "$actual" && pwd -P)" == "$SYNC" ]]
}
is_installation() {
  local actual
  [[ -d "$LIVE" && ! -L "$LIVE" ]] || return 1
  actual="$(cd -- "$LIVE" && pwd -P)" || return 1
  [[ "$actual" == "$LIVE" && -d "$LIVE/core" && -d "$LIVE/scripts" ]]
}

is_git_root || die "clone de referência ausente ou com identidade inesperada."
is_installation || die "instalação Termux ausente ou fora do caminho canônico CortaLive-Next."

mapfile -t RUNTIME_FILES < <(python - "$SCRIPT_DIR/termux_runtime_sync.py" <<'PY'
import runpy,sys
print("\n".join(runpy.run_path(sys.argv[1])["RUNTIME_FILES"]))
PY
)
[[ ${#RUNTIME_FILES[@]} -gt 0 ]] || die "manifesto do runtime vazio."
if ! git -C "$SYNC" diff --quiet -- "${RUNTIME_FILES[@]}" || \
   ! git -C "$SYNC" diff --cached --quiet -- "${RUNTIME_FILES[@]}"; then
  die "há alterações locais em arquivos de runtime; publique ou salve-as antes de atualizar."
fi

echo "1/6 Sincronizando a referência oficial sem sobrescrever histórico ou mudanças locais."
git -C "$SYNC" fetch --quiet origin main
git -C "$SYNC" merge --ff-only origin/main
python "$SYNC/scripts/termux_runtime_sync.py" prepare "$SYNC" "$STAGE/candidate"

# Confirma o banco, a API autenticada e o processo sem imprimir nem registrar a credencial.
echo "2/6 Confirmando que captura e renderização estão ociosas."
python - "$DATA" "$SYNC" <<'PY'
import json,pathlib,sqlite3,subprocess,sys,urllib.request
from pathlib import Path
data,sync=Path(sys.argv[1]),Path(sys.argv[2])
db,token=data/'next.sqlite3',data/'token.txt'
if not db.is_file() or not token.is_file():
    sys.exit("BLOQUEADO: estado local indisponível; não foi confirmado repouso.")
states=("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING")
try:
    with sqlite3.connect("file:"+str(db)+"?mode=ro",uri=True,timeout=5) as con:
        active=con.execute("SELECT COUNT(*) FROM jobs WHERE state IN ("+",".join("?" for _ in states)+")",states).fetchone()[0]
        marks=con.execute("SELECT COUNT(*) FROM marks WHERE status IN ('pending','rendering')").fetchone()[0]
except Exception as exc:
    sys.exit("BLOQUEADO: não foi possível consultar o estado local ("+type(exc).__name__+").")
if active or marks:
    sys.exit("BLOQUEADO: há captura, renderização ou marcação pendente.")
try:
    with urllib.request.urlopen("http://127.0.0.1:8766/health",timeout=4) as response:
        online=response.status==200
except (OSError,TimeoutError):
    online=False
if online:
    sys.path.insert(0,str(sync/"scripts"))
    from termux_update_guard import api_status_is_idle
    request=urllib.request.Request("http://127.0.0.1:8766/api/status",headers={
        "Cookie":"cortalive_session="+token.read_text(encoding="utf-8").strip()})
    try:
        with urllib.request.urlopen(request,timeout=8) as response:
            if response.status!=200 or not api_status_is_idle(json.load(response)):
                raise RuntimeError("estado ativo ou schema não reconhecido")
    except Exception as exc:
        sys.exit("BLOQUEADO: API não confirmou repouso ("+type(exc).__name__+").")
try:
    result=subprocess.run(["ps","-A","-o","args="],capture_output=True,text=True,timeout=5,check=True)
except Exception as exc:
    sys.exit("BLOQUEADO: não foi possível verificar processos ("+type(exc).__name__+").")
for line in result.stdout.splitlines():
    words=line.strip().split()
    if not words:
        continue
    executable=words[0].rsplit("/",1)[-1]
    if executable.startswith("python") and "core.engine" in words:
        if not online:
            sys.exit("BLOQUEADO: motor ativo sem API local acessível.")
    if executable in ("ffmpeg","streamlink"):
        sys.exit("BLOQUEADO: existe FFmpeg ou Streamlink em execução.")
PY

echo "3/6 Criando backup completo dos arquivos de runtime que serão substituídos."
mkdir -p "$BACKUP_ROOT"
BACKUP="$(python "$SYNC/scripts/termux_runtime_sync.py" backup "$LIVE" "$BACKUP_ROOT")"
[[ -d "$BACKUP" ]] || die "não foi possível confirmar o backup."
echo "4/6 Solicitando parada segura ao supervisor."
STOP_ATTEMPTED=1
bash "$LIVE/scripts/termux-server.sh" stop
python "$SYNC/scripts/termux_runtime_sync.py" install "$STAGE/candidate" "$LIVE" "$BACKUP"
INSTALLED=1
python -m py_compile "$LIVE/core/engine.py" "$LIVE/core/layout_v3.py"
echo "5/6 Iniciando o motor e verificando a API local."
bash "$LIVE/scripts/termux-server.sh" start
curl -fsS --max-time 8 http://127.0.0.1:8766/health >/dev/null
STOP_ATTEMPTED=0
echo "6/6 Atualização concluída. Backup local preservado em: $BACKUP"
