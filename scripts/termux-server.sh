#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
BASE="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
PIDFILE="$DATA/server.pid"
LOG="$DATA/server.log"
mkdir -p "$DATA"
start(){
 bash "$BASE/scripts/start-codespaces-control.sh" >/dev/null 2>&1 || true
 if curl -fsS --max-time 2 http://127.0.0.1:8766/health | grep -q '"ok": true'; then echo "TERMUX_ONLINE"; return; fi
 termux-wake-lock 2>/dev/null || true
 cd "$BASE"
 export CORTALIVE_RENDER_FAST=1
export CORTALIVE_DATA="$DATA" CORTALIVE_TRANSCRIBE=0 CORTALIVE_RENDER_WIDTH=540 CORTALIVE_LOCAL_CONTROLLER=1
 nohup python -m core.engine --host 127.0.0.1 --port 8766 >>"$LOG" 2>&1 </dev/null &
 echo $! > "$PIDFILE"
 sleep 2
 curl -fsS --max-time 3 http://127.0.0.1:8766/health && echo " TERMUX_STARTED"
}
stop(){
 if [ -f "$PIDFILE" ]; then kill "$(cat "$PIDFILE")" 2>/dev/null || true; rm -f "$PIDFILE"; fi
 termux-wake-unlock 2>/dev/null || true
 echo "TERMUX_STOPPED"
}
case "${1:-start}" in
 start)start;;
 stop)stop;;
 restart)stop;start;;
 status)curl -fsS --max-time 2 http://127.0.0.1:8766/health || echo "TERMUX_OFFLINE";;
 *)echo "Use start|stop|restart|status";exit 2;;
esac