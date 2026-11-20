#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export CORTALIVE_DATA="${CORTALIVE_DATA:-$HOME/.cortalive-codespace}"
export CORTALIVE_TRANSCRIBE="${CORTALIVE_TRANSCRIBE:-1}"
export CORTALIVE_WHISPER_MODEL="${CORTALIVE_WHISPER_MODEL:-base}"
mkdir -p "$CORTALIVE_DATA"
if curl -fsS -m 2 http://127.0.0.1:8766/health | grep -q '"ok": true'; then
 echo "CORTALIVE_CODESPACE_ALREADY_RUNNING";exit 0
fi
nohup python -m core.engine --host 0.0.0.0 --port 8766 > "$CORTALIVE_DATA/server.log" 2>&1 </dev/null &
echo $! > "$CORTALIVE_DATA/server.pid"
sleep 3
curl -fsS -m 5 http://127.0.0.1:8766/health
echo
echo 'CORTALIVE_CODESPACE_READY - verifique a porta 8766. Configure visibilidade PUBLIC somente se precisar acessar pelo APK, usando a chave de pareamento.'
