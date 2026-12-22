#!/data/data/com.termux/files/usr/bin/bash
# Compatibility wrapper: install only the canonical Termux:Boot entry.
set -euo pipefail
HOME_DIR="/data/data/com.termux/files/home"
"$HOME_DIR/CortaLive-Next/scripts/install-termux-boot.sh"
"$HOME_DIR/CortaLive-Next/scripts/termux-server.sh" start
