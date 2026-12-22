#!/data/data/com.termux/files/usr/bin/bash
# Termux:Boot entry. Delegates process ownership and duplicate prevention to the CortaLive supervisor.
set -u
HOME_DIR="/data/data/com.termux/files/home"
ROOT_DIR="$HOME_DIR/CortaLive-Next"
DATA_DIR="$HOME_DIR/.cortalive-termux"
LOG_FILE="$DATA_DIR/boot.log"
BASH_BIN="/data/data/com.termux/files/usr/bin/bash"
CURL_BIN="/data/data/com.termux/files/usr/bin/curl"
PYTHON_BIN="/data/data/com.termux/files/usr/bin/python"
mkdir -p "$DATA_DIR"
exec >>"$LOG_FILE" 2>&1
printf '\n[%s] Termux:Boot acionado; iniciando supervisor existente.\n' "$(/data/data/com.termux/files/usr/bin/date '+%F %T')"
if [[ "${CORTALIVE_BOOT_SKIP_DELAY:-0}" != 1 ]]; then /data/data/com.termux/files/usr/bin/sleep 12; fi
"$BASH_BIN" "$ROOT_DIR/scripts/termux-server.sh" start
healthy=0
for attempt in {1..12}; do
  if "$CURL_BIN" -fsS --max-time 3 http://127.0.0.1:8766/health >/dev/null; then healthy=1; break; fi
  /data/data/com.termux/files/usr/bin/sleep 2
done
if [[ "$healthy" != 1 ]]; then
  printf '[%s] ERRO: /health não respondeu após acionar o supervisor.\n' "$(/data/data/com.termux/files/usr/bin/date '+%F %T')"
  exit 1
fi
printf '[%s] /health OK.\n' "$(/data/data/com.termux/files/usr/bin/date '+%F %T')"
"$PYTHON_BIN" - <<'PY'
import json
import urllib.error
import urllib.request
from pathlib import Path

key_path = Path('/data/data/com.termux/files/home/.cortalive-termux/token.txt')
try:
    key = key_path.read_text(encoding='utf-8').strip()
    if not key:
        raise RuntimeError('chave ausente')
    request = urllib.request.Request(
        'http://127.0.0.1:8766/api/status',
        headers={'Cookie': 'cortalive_session=' + key},
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        if response.status != 200:
            raise RuntimeError('API retornou HTTP ' + str(response.status))
        payload = json.load(response)
    print('API autenticada OK; canais={}; capturas={}; clipes={}'.format(
        len(payload.get('channels', [])),
        payload.get('active_captures', 0),
        payload.get('total_clips', 0),
    ))
except urllib.error.HTTPError as error:
    print('ERRO: API autenticada retornou HTTP {}'.format(error.code))
    raise SystemExit(1)
except Exception as error:
    print('ERRO: verificação da API autenticada falhou ({})'.format(type(error).__name__))
    raise SystemExit(1)
PY
api_result=$?
if [[ "$api_result" != 0 ]]; then exit "$api_result"; fi
printf '[%s] Inicialização e verificações concluídas.\n' "$(/data/data/com.termux/files/usr/bin/date '+%F %T')"
