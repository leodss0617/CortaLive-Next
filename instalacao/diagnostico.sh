#!/usr/bin/env bash
set -u
echo '=== CortaLive · diagnóstico somente leitura ==='
python --version
for cmd in ffmpeg ffprobe git tesseract; do
  command -v "$cmd" >/dev/null && echo "$cmd: OK" || echo "$cmd: ausente"
done
curl -fsS --max-time 3 http://127.0.0.1:8766/health || echo 'Motor local sem resposta'
echo
for f in "$HOME/.cortalive-termux/token.txt" "$HOME/.cortalive-publisher-local/zernio.key" "$HOME/.cortalive-publisher-local/models/ggml-base.bin" "$HOME/.cortalive-publisher-local/models/tessdata/por.traineddata"; do
  [[ -s "$f" ]] && echo "$(basename "$f"): presente" || echo "$(basename "$f"): ausente"
done
find "$HOME/.termux/boot" -maxdepth 1 -type f -name '*cortalive*' -printf '%f\n' 2>/dev/null || true
echo 'Nenhuma chave exibida. Nenhum envio ou reinício.'
