#!/data/data/com.termux/files/usr/bin/bash
set -e
ROOT="$HOME/CortaLive-Next"
DATA="$HOME/.cortalive-termux"
mkdir -p "$DATA"
if curl -fsS --max-time 2 http://127.0.0.1:8788/health | grep -q '"ok": true';then echo CODESPACES_CONTROL_ONLINE;exit 0;fi
cd "$ROOT"
export CORTALIVE_DATA="$DATA" CORTALIVE_LOCAL_CONTROLLER=1
nohup python -m core.codespaces_proxy --port 8788 >> "$DATA/codespaces-control.log" 2>&1 </dev/null &
echo $! > "$DATA/codespaces-control.pid"
sleep 2
curl -fsS --max-time 3 http://127.0.0.1:8788/health
echo
