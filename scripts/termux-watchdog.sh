#!/data/data/com.termux/files/usr/bin/bash
# CortaLive local watchdog. Does not start billed Codespaces cloud resources.
set -u
ROOT="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
PIDFILE="$DATA/watchdog.pid"
LOG="$DATA/watchdog.log"
mkdir -p "$DATA"
healthy(){ curl --silent --fail --max-time 3 "$1" >/dev/null 2>&1; }
case "$1" in
  start)
    if test -f "$PIDFILE" && kill -0 "$(cat "$PIDFILE")" 2>/dev/null;then
      echo CORTALIVE_WATCHDOG_ALREADY_RUNNING
      exit 0
    fi
    nohup bash "$0" loop >> "$LOG" 2>&1 </dev/null &
    echo $! > "$PIDFILE"
    echo CORTALIVE_WATCHDOG_STARTED
    ;;
  loop)
    while :;do
      if ! healthy 'http://127.0.0.1:8766/health';then
        echo "$(date '+%F %T') Motor offline, reiniciando"
        bash "$ROOT/scripts/termux-server.sh" start || true
      fi
      if ! healthy 'http://127.0.0.1:8788/health';then
        bash "$ROOT/scripts/start-codespaces-control.sh" || true
      fi
      bash "$ROOT/scripts/export-watcher.sh" start >/dev/null 2>&1 || true
      sleep 40
    done
    ;;
  status)
    if test -f "$PIDFILE" && kill -0 "$(cat "$PIDFILE")" 2>/dev/null;then
      echo CORTALIVE_WATCHDOG_RUNNING
    else
      echo CORTALIVE_WATCHDOG_OFFLINE
    fi
    ;;
  stop)
    if test -f "$PIDFILE";then
      kill "$(cat "$PIDFILE")" 2>/dev/null || true
      rm -f "$PIDFILE"
    fi
    echo CORTALIVE_WATCHDOG_STOPPED
    ;;
  *) echo 'Use start|loop|status|stop';exit 2;;
esac
