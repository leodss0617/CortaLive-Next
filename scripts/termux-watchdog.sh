#!/data/data/com.termux/files/usr/bin/bash
# Termux-local recovery loop. setsid separates it from the launching task/session.
set -u
ROOT="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
PIDFILE="$DATA/watchdog.pid"
LOCKFILE="$DATA/watchdog.lock"
LOG="$DATA/watchdog.log"
mkdir -p "$DATA"
healthy(){ curl --silent --fail --max-time 3 "$1" >/dev/null 2>&1; }
log(){ printf '%s %s\n' "$(date '+%F %T')" "$*" >>"$LOG"; }
rotate(){
 local file="$1" keep="${CORTALIVE_LOG_KEEP:-3}" max="${CORTALIVE_LOG_MAX_BYTES:-5242880}" size=0 i
 [[ "$keep" =~ ^[1-9][0-9]?$ ]] || keep=3
 [[ "$max" =~ ^[0-9]+$ ]] || max=5242880
 [[ -f "$file" ]] && size=$(wc -c <"$file" || echo 0)
 (( size > max )) || return 0
 for ((i=keep;i>=1;i--)); do
   if ((i==keep)); then rm -f "$file.$i"; else [[ -f "$file.$i" ]] && mv -f "$file.$i" "$file.$((i+1))"; fi
 done
 mv "$file" "$file.1"
}
watchdog_matches(){
 local pid="$1" cmdline
 [[ "$pid" =~ ^[0-9]+$ && -r "/proc/$pid/cmdline" ]] || return 1
 cmdline=$(tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null || true)
 [[ "$cmdline" == *termux-watchdog.sh*loop* ]]
}
case "${1:-status}" in
 start)
   exec 8>"$LOCKFILE"
   if ! flock -n 8; then echo CORTALIVE_WATCHDOG_ALREADY_RUNNING; exit 0; fi
   if [[ -f "$PIDFILE" ]]; then
     previous=$(cat "$PIDFILE" 2>/dev/null || true)
     if watchdog_matches "$previous"; then echo CORTALIVE_WATCHDOG_ALREADY_RUNNING; exit 0; fi
     rm -f "$PIDFILE"
     log 'PID obsoleto removido; iniciando watchdog independente'
   fi
   rotate "$LOG"
   setsid bash "$0" loop 8>&- </dev/null >>"$LOG" 2>&1 &
   printf '%s\n' "$!" >"$PIDFILE"
   echo CORTALIVE_WATCHDOG_STARTED
   ;;
 loop)
   exec 8>"$LOCKFILE"
   if ! flock -n 8; then exit 0; fi
   printf '%s\n' "$$" >"$PIDFILE"
   trap 'current=$(cat "$PIDFILE" 2>/dev/null || true); [[ "$current" == "$$" ]] && rm -f "$PIDFILE"' EXIT
   while :; do
     rotate "$LOG"
     if ! healthy 'http://127.0.0.1:8766/health'; then log 'motor offline; tentando recuperar'; bash "$ROOT/scripts/termux-server.sh" start || true; fi
     if ! healthy 'http://127.0.0.1:8788/health'; then bash "$ROOT/scripts/start-codespaces-control.sh" || true; fi
     bash "$ROOT/scripts/export-watcher.sh" start >/dev/null 2>&1 || true
     sleep 40
   done
   ;;
 status)
   if [[ -f "$PIDFILE" ]] && watchdog_matches "$(cat "$PIDFILE" 2>/dev/null || true)"; then echo CORTALIVE_WATCHDOG_RUNNING
   else echo CORTALIVE_WATCHDOG_OFFLINE; fi
   ;;
 stop)
   if [[ -f "$PIDFILE" ]]; then
     pid=$(cat "$PIDFILE" 2>/dev/null || true)
     if watchdog_matches "$pid"; then kill "$pid" 2>/dev/null || true; fi
     rm -f "$PIDFILE"
   fi
   echo CORTALIVE_WATCHDOG_STOPPED
   ;;
 *) echo 'Use start|loop|status|stop'; exit 2;;
esac
