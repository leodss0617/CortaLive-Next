#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
BASE="$PWD"
DIR="${CORTALIVE_PUBLISHER_HOME:-$HOME/.cortalive-publisher-local}"
mkdir -p "$DIR"
case "$1" in
 ensure)
   [[ ! -e "$DIR/context.stop" ]] || exit 0
   exec 9>"$DIR/context-service.lock"
   flock -n 9 || exit 0
   if flock -n "$DIR/context-worker.lock" true; then
     setsid nice -n 15 python -m publisher_local.context_worker run 9>&- >>"$DIR/context-worker.log" 2>&1 </dev/null &
     echo $! >"$DIR/context-worker.pid"
     sleep 2
     echo CONTEXT_RECOVERY_STARTED
   fi
   ;;
 start)
   rm -f "$DIR/context.stop"
   nohup nice -n 15 python -m publisher_local.context_worker run >>"$DIR/context-worker.log" 2>&1 </dev/null &
   echo "Análise automática solicitada. Confira o status."
   ;;
 reload)
   touch "$DIR/context.stop"
   python - "$DIR" <<'PY'
import fcntl,sys,time
from pathlib import Path
p=Path(sys.argv[1])/'context-worker.lock'
with p.open('a') as lock:
    deadline=time.monotonic()+90
    while True:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic()>=deadline:
                raise SystemExit('Analisador ainda encerrando. Execute reload novamente.')
            time.sleep(1)
PY
   exec bash publisher_local/context_service.sh start
   ;;
 stop)
   touch "$DIR/context.stop"
   echo "Analisador pausado; captura e publicações não foram alteradas."
   ;;
 status|once)
   exec python -m publisher_local.context_worker "$@"
   ;;
 boot)
   [[ "$BASE" == "$HOME/CortaLive-Publisher-Local" ]] || { echo "Use o clone de teste."; exit 1; }
   mkdir -p "$HOME/.termux/boot"
   python - <<'PY'
import os
from pathlib import Path
p=Path.home()/'.termux/boot/97-cortalive-context.sh'
body=b"""#!/data/data/com.termux/files/usr/bin/bash
set -eu
DIR="${CORTALIVE_PUBLISHER_HOME:-$HOME/.cortalive-publisher-local}"
SCRIPT="$HOME/CortaLive-Publisher-Local/publisher_local/context_service.sh"
[[ -f "$SCRIPT" && ! -e "$DIR/context.stop" ]] || exit 0
bash "$SCRIPT" start
"""
try:
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
except FileExistsError:
    if p.is_symlink() or not p.is_file() or p.read_bytes()!=body:
        raise SystemExit("Entrada diferente já existe; não sobrescrita.")
    print("BOOT_CONTEXTO_CONFIGURADO")
else:
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
            os.fchmod(f.fileno(),0o700)
    except BaseException:
        p.unlink(missing_ok=True)
        raise
    print("BOOT_CONTEXTO_CONFIGURADO")
PY
   ;;
 *) echo "Use start, stop, reload, status, once ou boot"; exit 2;;
esac
