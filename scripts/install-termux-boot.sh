#!/data/data/com.termux/files/usr/bin/bash
# Run only after installing Termux:Boot from F-Droid and opening it once.
set -euo pipefail
BOOT="$HOME/.termux/boot"; ROOT="$HOME/CortaLive-Next"
mkdir -p "$BOOT"
cat > "$BOOT/90-cortalive" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock 2>/dev/null || true
bash "$HOME/CortaLive-Next/scripts/termux-server.sh" start
EOF
chmod 700 "$BOOT/90-cortalive"
echo 'Termux:Boot configurado. Android pode impor suspensão, otimização de bateria e encerramento de processos.'
