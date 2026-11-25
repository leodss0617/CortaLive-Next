#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
pkg install -y tesseract
DIR="$HOME/.cortalive-publisher-local/models/tessdata"
mkdir -p "$DIR"
tmp="$(mktemp -d "$DIR/.por.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
curl --fail --location --retry 3 --proto '=https' \
  https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/por.traineddata \
  -o "$tmp/por.traineddata"
tesseract --tessdata-dir "$tmp" --list-langs | grep -qx por
mv "$tmp/por.traineddata" "$DIR/por.traineddata"
echo "MODELO_VISUAL_OK — nenhum clipe enviado."
