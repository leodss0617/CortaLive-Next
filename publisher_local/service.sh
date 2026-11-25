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
 stop)
   touch "$DIR/stop.request" "$DIR/pause"
   echo "Solicitado encerramento seguro; envios já iniciados podem concluir."
   ;;
 *) exec python -m publisher_local.background "$@" ;;
esac
