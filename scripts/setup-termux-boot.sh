#!/data/data/com.termux/files/usr/bin/bash
# One-time Termux:Boot setup. Never deletes clips.
set -euo pipefail
ROOT="$HOME/CortaLive-Next"
BOOT="$HOME/.termux/boot/30-cortalive.sh"
mkdir -p "$HOME/.termux/boot" "$HOME/.cortalive-termux"
if [ -f "$BOOT" ] && [ ! -f "$BOOT.previous" ];then
  cp "$BOOT" "$BOOT.previous"
fi
cat > "$BOOT" <<'EOS'
#!/data/data/com.termux/files/usr/bin/bash
sleep 12
if command -v termux-wake-lock >/dev/null 2>&1;then termux-wake-lock >/dev/null 2>&1 || true;fi
bash "$HOME/CortaLive-Next/scripts/termux-watchdog.sh" start
EOS
chmod 700 "$BOOT" "$ROOT/scripts/termux-watchdog.sh" "$ROOT/scripts/export-watcher.sh"
bash "$ROOT/scripts/termux-watchdog.sh" start
echo 'CORTALIVE_AUTOBOOT_CONFIGURED'
echo 'Após configurar Termux:Boot, defina bateria sem restrições nas configurações do Android.'
