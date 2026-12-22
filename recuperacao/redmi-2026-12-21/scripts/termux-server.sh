#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
BASE="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
PIDFILE="$DATA/server.pid"
LOG="$DATA/server.log"
mkdir -p "$DATA"
rotate_log(){ local file="$1" keep="${CORTALIVE_LOG_KEEP:-3}" max="${CORTALIVE_LOG_MAX_BYTES:-5242880}" size=0 i; [[ "$keep" =~ ^[1-9][0-9]?$ ]] || keep=3; [[ "$max" =~ ^[0-9]+$ ]] || max=5242880; [[ -f "$file" ]] && size=$(wc -c <"$file" || echo 0); (( size > max )) || return 0; for ((i=keep;i>=1;i--)); do if ((i==keep)); then rm -f "$file.$i"; else [[ -f "$file.$i" ]] && mv -f "$file.$i" "$file.$((i+1))"; fi; done; mv "$file" "$file.1"; }
healthy(){ curl -fsS --max-time 2 http://127.0.0.1:8766/health >/dev/null 2>&1; }
record_pid(){ local found; found=$(pgrep -f '^python -m core.engine --host 127.0.0.1 --port 8766$' | head -n 1 || true); [[ -n "$found" ]] && echo "$found" >"$PIDFILE"; }
start(){
 bash "$BASE/scripts/start-codespaces-control.sh" >/dev/null 2>&1 || true
 if healthy; then record_pid; echo TERMUX_ONLINE; bash "$BASE/scripts/termux-watchdog.sh" start >/dev/null 2>&1 || true; return; fi
 if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
   for _ in 1 2 3 4 5; do sleep 1; if healthy; then record_pid; echo TERMUX_ONLINE; bash "$BASE/scripts/termux-watchdog.sh" start >/dev/null 2>&1 || true; return; fi; done
   echo 'TERMUX_START_PENDING: processo existente ainda não responde'; return 1
 fi
 rm -f "$PIDFILE"; rotate_log "$LOG"; termux-wake-lock 2>/dev/null || true; cd "$BASE"
 export CORTALIVE_RENDER_FAST=1 CORTALIVE_DATA="$DATA" CORTALIVE_TRANSCRIBE=0 CORTALIVE_RENDER_WIDTH=540 CORTALIVE_LOCAL_CONTROLLER=1
 export CORTALIVE_VPS_FIRST=1
 setsid python -m core.engine --host 127.0.0.1 --port 8766 >>"$LOG" 2>&1 </dev/null &
 echo $! > "$PIDFILE"
 for _ in 1 2 3 4 5 6 7 8; do sleep 1; if healthy; then record_pid; bash "$BASE/scripts/termux-watchdog.sh" start >/dev/null 2>&1 || true; echo TERMUX_STARTED; return 0; fi; done
 echo 'TERMUX_START_FAILED: consulte server.log'; return 1
}
stop(){
 local active=0 pid="" cmd="" same=0
 if [[ -f "$DATA/next.sqlite3" ]]; then active=$(python -c "import sqlite3,sys; c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True); s=tuple(sys.argv[2:]); q=','.join('?' for _ in s); print(c.execute('SELECT COUNT(*) FROM jobs WHERE state IN ('+q+')',s).fetchone()[0])" "$DATA/next.sqlite3" QUEUED CONNECTING CAPTURING RECONNECTING ANALYZING RENDERING 2>/dev/null || echo -1); fi
 if [[ "$active" != 0 ]]; then echo 'STOP_BLOCKED: existem capturas ou jobs ativos; finalize-os primeiro'; return 1; fi
 bash "$BASE/scripts/termux-watchdog.sh" stop >/dev/null 2>&1 || true
 if [[ -f "$PIDFILE" ]]; then pid=$(cat "$PIDFILE"); fi
 if [[ ! "$pid" =~ ^[0-9]+$ ]]; then pid=$(pgrep -f '^python -m core.engine --host 127.0.0.1 --port 8766$' | head -n 1 || true); fi
 if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
   cmd=$(ps -p "$pid" -o args= 2>/dev/null || true)
   case "$cmd" in *'python -m core.engine --host 127.0.0.1 --port 8766'*) kill "$pid" 2>/dev/null || true;; esac
 fi
 # Do not replace files until both the old process identity and its listener are gone.
 for _ in {1..15}; do
   same=0
   if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
     cmd=$(ps -p "$pid" -o args= 2>/dev/null || true)
     case "$cmd" in *'python -m core.engine --host 127.0.0.1 --port 8766'*) same=1;; esac
   fi
   (( same )) && { sleep 1; continue; }
   ! healthy && break
   sleep 1
 done
 if (( same )) || healthy; then echo 'STOP_FAILED: processo antigo ou listener ainda ativo; arquivos preservados'; return 1; fi
 rm -f "$PIDFILE"
 termux-wake-unlock 2>/dev/null || true; echo TERMUX_STOPPED
}
case "${1:-start}" in start)start;; stop)stop;; restart)stop;start;; status)if healthy;then echo TERMUX_ONLINE;else echo TERMUX_OFFLINE;fi; bash "$BASE/scripts/termux-watchdog.sh" status;; *)echo 'Use start|stop|restart|status';exit 2;;esac
