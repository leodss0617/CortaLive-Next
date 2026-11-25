#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
DIR="$HOME/.cortalive-publisher-local/models"
MODEL="$DIR/ggml-base.bin"
HASH=465707469ff3a37a2b9b8d8f89f2f99de7299dac
mkdir -p "$DIR"
if ! command -v whisper-cli >/dev/null; then
  pkg install whisper-cpp
fi
command -v whisper-cli >/dev/null || { echo 'whisper-cli indisponível neste Termux'; exit 1; }
if [[ -e "$MODEL" ]]; then
  printf '%s  %s\n' "$HASH" "$MODEL" | sha1sum -c -
else
  TMP="$(mktemp "$DIR/.model.XXXXXX")"
  trap 'rm -f "$TMP"' EXIT
  curl -fL --retry 2 --connect-timeout 20 --max-time 900 https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin -o "$TMP"
  printf '%s  %s\n' "$HASH" "$TMP" | sha1sum -c -
  mv -n "$TMP" "$MODEL"
fi
echo 'MODELO_LOCAL_OK'
