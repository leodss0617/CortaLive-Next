#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
for dir in android redmi-2026-12-21 vps-2026-12-21; do
  echo "Conferindo $dir"
  (cd -- "$dir"; sha256sum -c --quiet SHA256SUMS)
done
(cd vps-2026-12-21; sha256sum -c --quiet SHA256SUMS-extra)
(cd android/rebuild; sha256sum -c --quiet SHA256SUMS)
if command -v apksigner >/dev/null 2>&1; then
  apksigner verify android/CortaLive-2.8.15-Galeria.apk
  echo "Assinatura do APK válida"
else
  echo "apksigner ausente: APK verificado apenas pelo SHA-256"
fi
echo "Integridade do pacote de recuperação verificada"
