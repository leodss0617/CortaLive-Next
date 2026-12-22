#!/data/data/com.termux/files/usr/bin/bash
# Local supervisor; Android may still suspend or kill background processes.
set -u
ROOT="$HOME/CortaLive-Next"; DATA="$HOME/.cortalive-termux"; PIDFILE="$DATA/watchdog.pid"; LOG="$DATA/watchdog.log"; LOCKFILE="$DATA/watchdog.lock"
mkdir -p "$DATA"
healthy(){ curl --silent --fail --max-time 3 "$1" >/dev/null 2>&1; }
log(){ printf '%s %s\n' "$(date '+%F %T')" "$*" >>"$LOG"; }
rotate(){ local file="$1" keep="${CORTALIVE_LOG_KEEP:-3}" max="${CORTALIVE_LOG_MAX_BYTES:-5242880}" size=0 i; [[ "$keep" =~ ^[1-9][0-9]?$ ]] || keep=3; [[ "$max" =~ ^[0-9]+$ ]] || max=5242880; [[ -f "$file" ]] && size=$(wc -c <"$file" || echo 0); (( size > max )) || return 0; for ((i=keep;i>=1;i--)); do if ((i==keep));then rm -f "$file.$i";else [[ -f "$file.$i" ]] && mv -f "$file.$i" "$file.$((i+1))";fi;done;mv "$file" "$file.1"; }
watchdog_matches(){ local pid="$1"; [[ "$pid" =~ ^[0-9]+$ && -r /proc/$pid/cmdline ]] && [[ $(tr '\0' ' ' </proc/$pid/cmdline) == *termux-watchdog.sh*loop* ]]; }
case "${1:-status}" in
 start)
   if [[ -f "$PIDFILE" ]] && watchdog_matches "$(cat "$PIDFILE")";then echo CORTALIVE_WATCHDOG_ALREADY_RUNNING;exit 0;fi
   rm -f "$PIDFILE";rotate "$LOG";setsid bash "$0" loop >/dev/null 2>&1 </dev/null & echo $! >"$PIDFILE";echo CORTALIVE_WATCHDOG_STARTED;;
 loop)
   exec 8>"$LOCKFILE"
   flock -n 8 || exit 0
   echo $$ >"$PIDFILE"
   while :;do
     rotate "$LOG"
     if ! healthy 'http://127.0.0.1:8766/health';then log 'motor offline; tentando recuperar';bash "$ROOT/scripts/termux-server.sh" start 8>&- || true;fi
     if ! healthy 'http://127.0.0.1:8788/health';then bash "$ROOT/scripts/start-codespaces-control.sh" 8>&- || true;fi
     bash "$ROOT/scripts/export-watcher.sh" start 8>&- >/dev/null 2>&1 || true
     bash "$HOME/CortaLive-Publisher-Local/publisher_local/context_service.sh" ensure 8>&- >>"$LOG" 2>&1 || true
     sleep 20 8>&-
   done;;
 status)if [[ -f "$PIDFILE" ]]&&watchdog_matches "$(cat "$PIDFILE")";then echo CORTALIVE_WATCHDOG_RUNNING;else echo CORTALIVE_WATCHDOG_OFFLINE;fi;;
 stop)if [[ -f "$PIDFILE" ]];then pid=$(cat "$PIDFILE");if [[ "$pid" =~ ^[0-9]+$ ]]&&kill -0 "$pid" 2>/dev/null;then cmd=$(ps -p "$pid" -o args= 2>/dev/null||true);case "$cmd" in *termux-watchdog.sh*loop*)kill "$pid" 2>/dev/null||true;;esac;fi;rm -f "$PIDFILE";fi;echo CORTALIVE_WATCHDOG_STOPPED;;
 *)echo 'Use start|loop|status|stop';exit 2;;esac
