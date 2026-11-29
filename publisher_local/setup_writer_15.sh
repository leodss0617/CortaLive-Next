#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
BASE="$HOME/.cortalive-publisher-local"
DIR="$BASE/models"
MODEL="$DIR/qwen2.5-1.5b-instruct-q4_k_m.gguf"
HASH=6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e
[[ -x "$BASE/bin/llama-cli" ]] || { echo "Llama.cpp ausente. Execute setup_writer.sh."; exit 1; }
mkdir -p "$DIR"
if [[ ! -f "$MODEL" ]]; then
  python - "$DIR" <<'PY'
import shutil,sys
if shutil.disk_usage(sys.argv[1]).free < 1_400_000_000:
    raise SystemExit("Espaço livre insuficiente: reserve pelo menos 1,4 GB.")
PY
  TMP="$(mktemp "$DIR/.qwen15.XXXXXX")"
  trap 'rm -f "$TMP"' EXIT
  curl -fL --retry 2 --connect-timeout 20 --max-time 1800 https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf -o "$TMP"
  printf '%s  %s\n' "$HASH" "$TMP" | sha256sum -c -
  mv -n "$TMP" "$MODEL"
fi
printf '%s  %s\n' "$HASH" "$MODEL" | sha256sum -c -
echo QWEN_15_MODELO_OK
echo "Qwen 0.5B preservado. Nenhum motor reiniciado."
