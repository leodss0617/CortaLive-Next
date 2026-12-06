#!/data/data/com.termux/files/usr/bin/bash
# Atualiza apenas arquivos do motor Termux revisados, após confirmação de repouso.
set -Eeuo pipefail
umask 077

HOME_DIR="$(cd -- "${HOME:?HOME não definido}" && pwd -P)"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
SYNC="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
LIVE="$HOME_DIR/CortaLive-Next"
PUBLISHER="$HOME_DIR/CortaLive-Publisher-Local"
PUBLISHER_DATA="${CORTALIVE_PUBLISHER_HOME:-$HOME_DIR/.cortalive-publisher-local}"
DATA="$HOME_DIR/.cortalive-termux"
BACKUP_ROOT="$HOME_DIR/CortaLive-Backups"
REVISION=""
LOCAL_CLEAN=0
while (($#)); do
  case "$1" in
    --revision) (($# >= 2)) || { echo 'Uso: update-termux-runtime.sh --revision BRANCH [--local-clean]' >&2; exit 2; }; REVISION="$2"; shift 2 ;;
    --local-clean) LOCAL_CLEAN=1; shift ;;
    *) echo 'Uso: update-termux-runtime.sh --revision BRANCH [--local-clean]' >&2; exit 2 ;;
  esac
done
[[ -n "$REVISION" ]] || { echo 'BLOQUEADO: informe --revision explicitamente.' >&2; exit 2; }
[[ "$REVISION" =~ ^[A-Za-z0-9._/-]{1,180}$ && "$REVISION" != *..* ]] || { echo 'BLOQUEADO: revisão inválida.' >&2; exit 2; }
STAGE="$(mktemp -d "$HOME_DIR/.cortalive-termux-update.XXXXXX")"
BACKUP=""
PUBLISHER_BACKUP=""
STOP_ATTEMPTED=0
INSTALLED=0
PUBLISHER_INSTALLED=0
PUBLISHER_ENABLED=0
ENGINE_WAS_ACTIVE=0
CONTEXT_WAS_ACTIVE=0
CONTEXT_WAS_PAUSED=0

cleanup() {
  rc=$?
  trap - EXIT
  if (( rc != 0 && STOP_ATTEMPTED )); then
    if (( INSTALLED )); then
      if ! bash "$LIVE/scripts/termux-server.sh" stop; then
        echo "ROLLBACK_BLOCKED: runtime candidato ainda ativo; arquivos preservados." >&2
        rm -rf -- "$STAGE"
        exit "$rc"
      fi
    fi
    if (( PUBLISHER_INSTALLED )) && [[ -n "$PUBLISHER_BACKUP" && -d "$PUBLISHER_BACKUP" ]]; then
      python "$RUNTIME_SYNC" rollback "$PUBLISHER" "$PUBLISHER_BACKUP" || true
    fi
    if (( INSTALLED )) && [[ -n "$BACKUP" && -d "$BACKUP" ]]; then
      python "$RUNTIME_SYNC" rollback "$LIVE" "$BACKUP" || true
    fi
    if (( ENGINE_WAS_ACTIVE )); then bash "$LIVE/scripts/termux-server.sh" start || true; fi
    if (( CONTEXT_WAS_ACTIVE && PUBLISHER_ENABLED && ! CONTEXT_WAS_PAUSED )); then
      bash "$PUBLISHER/publisher_local/context_service.sh" start || true
    fi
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
while IFS= read -r line; do
  [[ "$line" == *python* && "$line" == *core.engine* ]] && ENGINE_WAS_ACTIVE=1
done < <(ps -A -o args= 2>/dev/null || true)
if (( LOCAL_CLEAN )); then
  CANDIDATE_COMMIT="$(git -C "$SYNC" rev-parse --verify "$REVISION^{commit}" 2>/dev/null)" || die "revisão local desconhecida."
  [[ "$(git -C "$SYNC" rev-parse HEAD)" == "$CANDIDATE_COMMIT" ]] || die "--local-clean exige revisão igual ao HEAD atual."
  [[ -z "$(git -C "$SYNC" status --porcelain --untracked-files=all)" ]] || die "candidato local precisa estar completamente limpo."
else
  git -C "$SYNC" fetch --quiet origin "$REVISION" || die "não foi possível buscar a revisão selecionada."
  CANDIDATE_COMMIT="$(git -C "$SYNC" rev-parse --verify "refs/remotes/origin/$REVISION^{commit}" 2>/dev/null)" || die "revisão remota selecionada não existe."
fi
mkdir -p "$STAGE/source"
git -C "$SYNC" archive "$CANDIDATE_COMMIT" | tar -x -C "$STAGE/source"
CANDIDATE="$STAGE/source"
RUNTIME_SYNC="$CANDIDATE/scripts/termux_runtime_sync.py"
python "$RUNTIME_SYNC" prepare "$CANDIDATE" "$STAGE/candidate"
printf '%s\n' "$CANDIDATE_COMMIT" > "$STAGE/candidate/core/runtime_revision.txt"
if [[ -d "$PUBLISHER" && ! -L "$PUBLISHER" && -f "$PUBLISHER/publisher_local/context_service.sh" ]]; then
  [[ -d "$PUBLISHER/core" && -d "$PUBLISHER/publisher_local" ]] || die "clone separado do worker tem estrutura inesperada."
  PUBLISHER_ENABLED=1
  PUBLISHER_PAUSE_FLAG="$PUBLISHER_DATA/context.stop"
  [[ -e "$PUBLISHER_PAUSE_FLAG" ]] && CONTEXT_WAS_PAUSED=1
  while IFS= read -r line; do
    [[ "$line" == *publisher_local.context_worker*run* ]] && CONTEXT_WAS_ACTIVE=1
  done < <(ps -A -o args= 2>/dev/null || true)
  python "$RUNTIME_SYNC" prepare "$CANDIDATE" "$STAGE/publisher" publisher
fi
echo "1/6 Revisão selecionada e pinada: $CANDIDATE_COMMIT"

# Confirma o banco, a API autenticada e o processo sem imprimir nem registrar a credencial.
echo "2/6 Confirmando que captura e renderização estão ociosas."
python - "$DATA" "$SYNC" "$PUBLISHER_DATA" <<'PY'
import json,pathlib,sqlite3,subprocess,sys,urllib.request
from pathlib import Path
data,sync,publisher_data=Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3])
db,token=data/'next.sqlite3',data/'token.txt'
if not db.is_file() or not token.is_file():
    sys.exit("BLOQUEADO: estado local indisponível; não foi confirmado repouso.")
states=("QUEUED","CONNECTING","CAPTURING","RECONNECTING","ANALYZING","RENDERING","PAUSING")
try:
    with sqlite3.connect("file:"+str(db)+"?mode=ro",uri=True,timeout=5) as con:
        active=con.execute("SELECT COUNT(*) FROM jobs WHERE state IN ("+",".join("?" for _ in states)+")",states).fetchone()[0]
        marks=con.execute("SELECT COUNT(*) FROM marks WHERE status IN ('pending','rendering')").fetchone()[0]
except Exception as exc:
    sys.exit("BLOQUEADO: não foi possível consultar o estado local ("+type(exc).__name__+").")
if active or marks:
    sys.exit("BLOQUEADO: há captura, renderização ou marcação pendente.")
queue=publisher_data/'queue.sqlite3'
sys.path.insert(0,str(sync/'scripts'))
from termux_update_guard import hybrid_queue_is_quiescent
if not hybrid_queue_is_quiescent(queue):
    sys.exit("BLOQUEADO: uma transferência híbrida ainda está ativa; tente após a liberação do evento.")
if queue.is_file():
    try:
        with sqlite3.connect("file:"+str(queue)+"?mode=ro",uri=True,timeout=5) as con:
            tables={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ("context_work","gemini_work","audio_refinement","writer_drafts","context_visual"):
                if table not in tables: continue
                cols={r[1] for r in con.execute("PRAGMA table_info("+table+")")}
                if "state" in cols and con.execute("SELECT 1 FROM "+table+" WHERE upper(state) IN ('RUNNING','PROCESSING','UPLOADING','SUBMITTED') LIMIT 1").fetchone():
                    sys.exit("BLOQUEADO: worker contextual ou análise está processando mídia.")
    except sqlite3.Error as exc:
        sys.exit("BLOQUEADO: não foi possível confirmar repouso do worker ("+type(exc).__name__+").")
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
BACKUP="$(python "$RUNTIME_SYNC" backup "$LIVE" "$BACKUP_ROOT")"
[[ -d "$BACKUP" ]] || die "não foi possível confirmar o backup do motor."
if (( PUBLISHER_ENABLED )); then
  PUBLISHER_BACKUP="$(python "$RUNTIME_SYNC" backup "$PUBLISHER" "$BACKUP_ROOT" publisher)"
  [[ -d "$PUBLISHER_BACKUP" ]] || die "não foi possível confirmar o backup do worker separado."
fi
echo "4/6 Solicitando parada segura do motor e do worker contextual."
STOP_ATTEMPTED=1
bash "$LIVE/scripts/termux-server.sh" stop
python - "$RUNTIME_SYNC" <<'PYWAIT'
import subprocess,sys,urllib.request
sys.path.insert(0,sys.argv[1].rsplit('/',1)[0])
from termux_runtime_sync import wait_for_runtime_shutdown
def process_alive():
    try:lines=subprocess.run(["ps","-A","-o","args="],capture_output=True,text=True,timeout=3,check=True).stdout.splitlines()
    except Exception:return True
    return any(line.strip().startswith("python -m core.engine --host 127.0.0.1 --port 8766") for line in lines)
def health_alive():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8766/health",timeout=2):return True
    except OSError:return False
if not wait_for_runtime_shutdown(process_alive,health_alive,timeout=15):
    sys.exit("BLOQUEADO: processo antigo ou /health ainda responde; instalação não iniciada.")
PYWAIT
if (( PUBLISHER_ENABLED && CONTEXT_WAS_ACTIVE )); then
  bash "$PUBLISHER/publisher_local/context_service.sh" stop
  python "$CANDIDATE/scripts/wait_context_worker.py" "$PUBLISHER_DATA" >/dev/null
fi
python "$RUNTIME_SYNC" install "$STAGE/candidate" "$LIVE" "$BACKUP"
INSTALLED=1
if (( PUBLISHER_ENABLED )); then
  python "$RUNTIME_SYNC" install "$STAGE/publisher" "$PUBLISHER" "$PUBLISHER_BACKUP"
  PUBLISHER_INSTALLED=1
fi
python -m py_compile "$LIVE/core/engine.py" "$LIVE/core/layout_v3.py" "$LIVE/publisher_local/context_worker.py" "$LIVE/publisher_local/hybrid_sync_worker.py"
if (( PUBLISHER_ENABLED )); then python -m py_compile "$PUBLISHER/publisher_local/context_worker.py" "$PUBLISHER/publisher_local/hybrid_sync_worker.py"; fi
echo "5/6 Restaurando somente os serviços que já estavam ativos."
if (( ENGINE_WAS_ACTIVE )); then
  bash "$LIVE/scripts/termux-server.sh" start
  python - "$CANDIDATE/scripts/termux_runtime_sync.py" "$CANDIDATE_COMMIT" <<'PYHEALTH'
import json,sys,urllib.request
sys.path.insert(0,sys.argv[1].rsplit('/',1)[0])
from termux_runtime_sync import validate_runtime_health
with urllib.request.urlopen("http://127.0.0.1:8766/health",timeout=8) as response:
    payload=json.load(response)
if not validate_runtime_health(payload, expected_revision=sys.argv[2]):
    sys.exit("BLOQUEADO: runtime iniciado sem versão, revisão e suporte híbrido esperados.")
PYHEALTH
fi
if (( PUBLISHER_ENABLED && CONTEXT_WAS_ACTIVE && ! CONTEXT_WAS_PAUSED )); then
  bash "$PUBLISHER/publisher_local/context_service.sh" start
fi
STOP_ATTEMPTED=0
echo "6/6 Atualização concluída. Revisão=$CANDIDATE_COMMIT Backup_motor=$BACKUP${PUBLISHER_BACKUP:+ Backup_worker=$PUBLISHER_BACKUP}"
