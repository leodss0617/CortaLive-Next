#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
BASE="$HOME/.cortalive-publisher-local"
DIR="$BASE/models"
MODEL="$DIR/ggml-base.bin"
BIN="$BASE/bin/whisper-cli"
HASH=465707469ff3a37a2b9b8d8f89f2f99de7299dac
mkdir -p "$DIR" "$BASE/bin"
# Do not compete with the original capture/render engine.
python - <<'PY'
import sqlite3
from pathlib import Path
p=Path.home()/'.cortalive-termux/next.sqlite3'
with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=5) as db:
    if db.execute("SELECT 1 FROM jobs WHERE state IN ('QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING') LIMIT 1").fetchone():
        raise SystemExit('BLOQUEADO: existem lives ou tarefas ativas. Aguarde repouso.')
PY
if [[ ! -x "$BIN" ]] && ! command -v whisper-cli >/dev/null; then
  echo 'Compilando Whisper.cpp oficial v1.7.6 no Termux (2 tarefas, baixa prioridade).'
  pkg install -y clang cmake ninja git
  WORK="$(mktemp -d "$BASE/.whisper-build.XXXXXX")"
  trap 'rm -rf -- "$WORK"' EXIT
  git clone --depth 1 --branch v1.7.6 https://github.com/ggml-org/whisper.cpp.git "$WORK/src"
  REV="$(git -C "$WORK/src" rev-parse HEAD)"
  [[ "$REV" == a8d002c* ]] || { echo 'Revisão inesperada'; exit 1; }
  nice -n 15 cmake -S "$WORK/src" -B "$WORK/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_OPENMP=OFF -DGGML_NATIVE=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_SERVER=OFF
  nice -n 15 cmake --build "$WORK/build" --target whisper-cli --parallel 2
  "$WORK/build/bin/whisper-cli" --help >/dev/null 2>&1
  install -m 700 "$WORK/build/bin/whisper-cli" "$BIN"
  rm -rf -- "$WORK"
  trap - EXIT
fi
if [[ ! -x "$BIN" ]]; then BIN="$(command -v whisper-cli)"; fi
"$BIN" --help >/dev/null 2>&1
echo 'WHISPER_CLI_OK'
if [[ -e "$MODEL" ]]; then
  printf '%s  %s\n' "$HASH" "$MODEL" | sha1sum -c -
else
  TMP="$(mktemp "$DIR/.model.XXXXXX")"
  trap 'rm -f "$TMP"' EXIT
  curl -fL --retry 2 --connect-timeout 20 --max-time 900 https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin -o "$TMP"
  printf '%s  %s\n' "$HASH" "$TMP" | sha1sum -c -
  mv -n "$TMP" "$MODEL"
fi
printf '%s  %s\n' "$HASH" "$MODEL" | sha1sum -c -
echo 'MODELO_LOCAL_OK'
