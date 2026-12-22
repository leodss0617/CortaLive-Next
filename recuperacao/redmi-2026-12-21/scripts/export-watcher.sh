#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
ROOT="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
PIDFILE="$DATA/export-watcher.pid"
LOG="$DATA/export-watcher.log"
mkdir -p "$DATA"
case "${1:-start}" in
  start)
    if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "EXPORT_WATCHER_ALREADY_RUNNING"
      exit 0
    fi
    nohup bash "$0" loop 8>&- >>"$LOG" 2>&1 </dev/null &
    echo $! > "$PIDFILE"
    echo "EXPORT_WATCHER_STARTED"
    ;;
  loop)
    while :; do
      python "$ROOT/scripts/export-clips.py" || true
      sleep 45
    done
    ;;
  stop)
    if [[ -f "$PIDFILE" ]]; then
      kill "$(cat "$PIDFILE")" 2>/dev/null || true
      rm -f "$PIDFILE"
    fi
    echo "EXPORT_WATCHER_STOPPED"
    ;;
  status)
    if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "EXPORT_WATCHER_RUNNING"
    else
      echo "EXPORT_WATCHER_OFFLINE"
    fi
    ;;
  *) echo "Use start|stop|status";exit 2;;
esac
