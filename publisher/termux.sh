#!/data/data/com.termux/files/usr/bin/bash
# Separate runtime. Does not modify existing motor or boot files.
set -euo pipefail
umask 077
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIR="$HOME/.cortalive-publisher"
mkdir -p "$DIR"
chmod 700 "$DIR"
PY="$DIR/venv/bin/python"
case "${1:-status}" in
 install)
   command -v python >/dev/null || { echo "Python indisponível"; exit 1; }
   python -m venv "$DIR/venv"
   "$PY" -m pip install -r "$HERE/requirements.txt"
   "$PY" -m py_compile "$HERE/worker.py"
   echo "Publisher instalado. Nenhuma configuração ou publicação foi ativada."
   ;;
 start)
   [[ -x "$PY" ]] || { echo "Execute install primeiro"; exit 1; }
   if [[ -s "$DIR/service.pid" ]] && kill -0 "$(cat "$DIR/service.pid")" 2>/dev/null; then echo "Publisher já iniciado"; exit 0; fi
   rm -f "$DIR/stop.request"
   nohup nice -n 10 "$PY" "$HERE/worker.py" run >>"$DIR/service.log" 2>&1 </dev/null &
   echo $! > "$DIR/service.pid"
   echo "Publisher iniciado. As publicações dependem de configuração e ativação."
   ;;
 stop)
   [[ -x "$PY" ]] || exit 0
   "$PY" "$HERE/worker.py" disable
   touch "$DIR/stop.request"
   # Worker exits safely at the next checkpoint; do not kill a request in flight.
   if [[ -s "$DIR/service.pid" ]]; then
      echo "Novos envios desativados. Envios já iniciados ou agendados podem continuar; confira o Buffer."
   fi
   ;;
 status)
   [[ -x "$PY" ]] || { echo "Publisher ainda não instalado"; exit 0; }
   "$PY" "$HERE/worker.py" status
   ;;
 *)
   [[ -x "$PY" ]] || { echo "Execute install primeiro"; exit 1; }
   exec "$PY" "$HERE/worker.py" "$@"
   ;;
esac
