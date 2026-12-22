#!/data/data/com.termux/files/usr/bin/bash
# Read-only checks; no TikTok, login, cookies or real upload.
set -euo pipefail
umask 077
DIR="$(mktemp -d)"
trap 'rm -rf -- "$DIR"' EXIT
echo '== CortaLive Publisher: teste de compatibilidade local =='
command -v python >/dev/null || { echo 'Python ausente'; exit 1; }
python --version
if command -v chromium-browser >/dev/null; then BROWSER="$(command -v chromium-browser)"
elif command -v chromium >/dev/null; then BROWSER="$(command -v chromium)"
else
  echo 'Chromium ainda não instalado. Para testar, instale apenas os pacotes necessários:'
  echo 'pkg install x11-repo'
  echo 'pkg install chromium'
  exit 2
fi
"$BROWSER" --version
printf '<html><head><title>CortaLiveLocalOK</title></head><body><input type="file" accept="video/mp4"><p>LOCAL_PROBE_OK</p></body></html>' > "$DIR/test.html"
# No remote debugging endpoint, no disabling sandbox/security flags.
if timeout 45 "$BROWSER" --headless --user-data-dir="$DIR/profile" --disable-gpu --dump-dom "file://$DIR/test.html" >"$DIR/result" 2>"$DIR/error" && grep -q LOCAL_PROBE_OK "$DIR/result"; then
  echo 'CHROMIUM_HEADLESS_OK — página local carregada, sem abrir tela.'
else
  echo 'CHROMIUM_HEADLESS_FAILED — não foi possível validar neste aparelho.'
  tail -n 10 "$DIR/error"
  exit 3
fi
echo 'Nenhum vídeo foi enviado. O motor original não foi alterado.'
