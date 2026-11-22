#!/data/data/com.termux/files/usr/bin/bash
# Local supervisor; Android may still suspend or kill background processes.
set -u
ROOT="$HOME/CortaLive-Next"; DATA="$HOME/.cortalive-termux"; PIDFILE="$DATA/watchdog.pid"; LOG="$DATA/watchdog.log"
mkdir -p "$DATA"
healthy(){ curl --silent --fail --max-time 3 "$1" >/dev/null 2>&1; }
log(){ printf '%s %s\n' "$(date '+%F %T')" "$*" >>"$LOG"; }
rotate(){ local file="$1" keep="${CORTALIVE_LOG_KEEP:-3}" max="${CORTALIVE_LOG_MAX_BYTES:-5242880}" size=0 i; [[ "$keep" =~ ^[1-9][0-9]?$ ]] || keep=3; [[ "$max" =~ ^[0-9]+$ ]] || max=5242880; [[ -f "$file" ]] && size=$(wc -c <"$file" || echo 0); (( size > max )) || return 0; for ((i=keep;i>=1;i--)); do if ((i==keep));then rm -f "$file.$i";else [[ -f "$file.$i" ]] && mv -f "$file.$i" "$file.$((i+1))";fi;done;mv "$file" "$file.1"; }
case "${1:-status}" in
 start)
   if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null;then echo CORTALIVE_WATCHDOG_ALREADY_RUNNING;exit 0;fi
   rm -f "$PIDFILE";rotate "$LOG";nohup bash "$0" loop >/dev/null 2>&1 </dev/null & echo $! >"$PIDFILE";echo CORTALIVE_WATCHDOG_STARTED;;
 loop)
   while :;do
     rotate "$LOG"
     if ! healthy 'http://127.0.0.1:8766/health';then log 'motor offline; tentando recuperar';bash "$ROOT/scripts/termux-server.sh" start || true;fi
     if ! healthy 'http://127.0.0.1:8788/health';then bash "$ROOT/scripts/start-codespaces-control.sh" || true;fi
     bash "$ROOT/scripts/export-watcher.sh" start >/dev/null 2>&1 || true
     sleep 40
   done;;
 status)if [[ -f "$PIDFILE" ]]&&kill -0 "$(cat "$PIDFILE")" 2>/dev/null;then echo CORTALIVE_WATCHDOG_RUNNING;else echo CORTALIVE_WATCHDOG_OFFLINE;fi;;
 stop)if [[ -f "$PIDFILE" ]];then pid=$(cat "$PIDFILE");if [[ "$pid" =~ ^[0-9]+$ ]]&&kill -0 "$pid" 2>/dev/null;then cmd=$(ps -p "$pid" -o args= 2>/dev/null||true);case "$cmd" in *termux-watchdog.sh*loop*)kill "$pid" 2>/dev/null||true;;esac;fi;rm -f "$PIDFILE";fi;echo CORTALIVE_WATCHDOG_STOPPED;;
 *)echo 'Use start|loop|status|stop';exit 2;;esac
