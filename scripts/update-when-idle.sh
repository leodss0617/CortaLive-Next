#!/data/data/com.termux/files/usr/bin/bash
set -u
ROOT="$HOME/CortaLive-Next"
DB="$HOME/.cortalive-termux/next.sqlite3"
LOG="$HOME/.cortalive-termux/update-2.4.log"
mkdir -p "$HOME/.cortalive-termux"
echo "$(date -Iseconds) Aguardando fim das lives ativas para habilitar controle de Codespaces" >> "$LOG"
while true;do
 if [ ! -f "$DB" ];then break;fi
 count=$(python -c 'import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);print(c.execute("select count(*) from jobs where state in (\x27QUEUED\x27,\x27CONNECTING\x27,\x27CAPTURING\x27,\x27ANALYZING\x27,\x27RENDERING\x27)").fetchone()[0])' "$DB" 2>/dev/null)
 if [ "$count" = "0" ];then
   sleep 6
   again=$(python -c 'import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);print(c.execute("select count(*) from jobs where state in (\x27QUEUED\x27,\x27CONNECTING\x27,\x27CAPTURING\x27,\x27ANALYZING\x27,\x27RENDERING\x27)").fetchone()[0])' "$DB" 2>/dev/null)
   if [ "$again" = "0" ];then break;fi
 fi
 sleep 20
done
echo "$(date -Iseconds) Nenhuma captura ativa: reiniciando servidor local" >> "$LOG"
bash "$ROOT/scripts/termux-server.sh" restart >> "$LOG" 2>&1
python - <<'PY' >> "$LOG" 2>&1
import pathlib,urllib.request,json
key=(pathlib.Path.home()/'.cortalive-termux/token.txt').read_text().strip()
r=urllib.request.Request('http://127.0.0.1:8766/api/codespaces/status',headers={'Authorization':'Bearer '+key})
with urllib.request.urlopen(r,timeout=8) as f: print('CODESPACES_CONTROLLER_ENABLED',f.status,json.load(f).get('state'))
PY
