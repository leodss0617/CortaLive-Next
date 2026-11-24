#!/data/data/com.termux/files/usr/bin/bash
# Compatibilidade de nome: encaminha ao atualizador oficial do runtime Termux.
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec bash "$SCRIPT_DIR/update-termux-runtime.sh" "$@"
