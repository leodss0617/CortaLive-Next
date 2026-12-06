#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
BASE="$HOME/.cortalive-publisher-local"
BIN="$BASE/bin/llama-cli"
MODEL="$BASE/models/qwen2.5-0.5b-instruct-q4_k_m.gguf"
HASH=74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db
mkdir -p "$BASE/bin" "$BASE/models"
python - <<'PY'
from publisher_local.queue_local import Queue
from publisher_local.context_audio import idle
q=Queue()
try:
    if not idle(q):raise SystemExit('BLOQUEADO: há lives ou tarefas ativas.')
finally:q.db.close()
PY
if [[ ! -x "$BIN" ]]; then
  pkg install -y clang cmake ninja git curl
  WORK="$(mktemp -d "$BASE/.llama-build.XXXXXX")"
  trap 'rm -rf -- "$WORK"' EXIT
  git clone --depth 1 --branch b5046 https://github.com/ggml-org/llama.cpp.git "$WORK/src"
  nice -n 15 cmake -S "$WORK/src" -B "$WORK/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_OPENMP=OFF -DGGML_NATIVE=OFF -DGGML_LLAMAFILE=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=OFF
  nice -n 15 cmake --build "$WORK/build" --target llama-cli --parallel 2
  "$WORK/build/bin/llama-cli" --version
  install -m 700 "$WORK/build/bin/llama-cli" "$BIN"
  rm -rf -- "$WORK"
  trap - EXIT
fi
"$BIN" --version
echo LLAMA_CLI_OK
if [[ ! -f "$MODEL" ]]; then
  TMP="$(mktemp "$BASE/models/.qwen.XXXXXX")"
  trap 'rm -f "$TMP"' EXIT
  curl -fL --retry 2 --connect-timeout 20 --max-time 1800 https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf -o "$TMP"
  printf '%s  %s\n' "$HASH" "$TMP" | sha256sum -c -
  mv -n "$TMP" "$MODEL"
fi
printf '%s  %s\n' "$HASH" "$MODEL" | sha256sum -c -
echo QWEN_MODELO_OK
