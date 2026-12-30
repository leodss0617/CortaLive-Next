#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
DIR="$HOME/.cortalive-publisher-local"
mkdir -p "$DIR"
case "$1" in
 start)
   # Lock inside the worker prevents simultaneous execution.
   rm -f "$DIR/stop.request"
   nohup nice -n 10 python -m publisher_local.background run >>"$DIR/worker.log" 2>&1 </dev/null &
   echo "Worker iniciado; confira status. Apenas clipes aprovados individualmente serão enviados."
   ;;
 reload)
   touch "$DIR/stop.request"
   if python - "$DIR" <<'PY'
import fcntl,sys,time
from pathlib import Path
p=Path(sys.argv[1])/'worker.lock'
with p.open('a') as lock:
    deadline=time.monotonic()+60
    while True:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic()>=deadline:
                raise SystemExit("Worker ainda ocupado. Execute reload novamente após concluir o envio.")
            time.sleep(1)
PY
   then
     exec bash publisher_local/service.sh start
   else
     exit 1
   fi
   ;;
 stop)
   touch "$DIR/stop.request" "$DIR/pause"
   echo "Solicitado encerramento seguro; envios já iniciados podem concluir."
   ;;
 *) exec python -m publisher_local.background "$@" ;;
esac
