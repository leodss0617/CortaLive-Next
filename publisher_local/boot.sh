#!/data/data/com.termux/files/usr/bin/bash
# Install a separate Termux:Boot entry without overwriting the existing CortaLive entry.
set -euo pipefail
umask 077
BASE="$(cd "$(dirname "$0")/.." && pwd)"
[[ "$BASE" == "$HOME/CortaLive-Publisher-Local" ]] || { echo "Execute no clone de teste original."; exit 1; }
DIR="$HOME/.cortalive-publisher-local"
BOOT="$HOME/.termux/boot"
TARGET="$BOOT/98-cortalive-publisher-local.sh"
mkdir -p "$BOOT" "$DIR"
case "$1" in
 install)
   [[ -f "$DIR/zernio.key" ]] || { echo "Chave Zernio ausente."; exit 1; }
   if [[ -e "$TARGET" ]]; then echo "Entrada já existe. Não sobrescrita."; exit 0; fi
   tmp="$(mktemp "$BOOT/.publisher.XXXXXX")"
   trap 'rm -f "$tmp"' EXIT
   cat > "$tmp" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
BASE="$HOME/CortaLive-Publisher-Local"
DIR="$HOME/.cortalive-publisher-local"
[[ -f "$DIR/zernio.key" && -f "$BASE/publisher_local/service.sh" ]] || exit 0
[[ -e "$DIR/pause" ]] && exit 0
bash "$BASE/publisher_local/service.sh" start
EOF
   chmod 700 "$tmp"
   ln "$tmp" "$TARGET"
   echo "BOOT_PUBLISHER_INSTALADO — abra Termux:Boot uma vez e confira permissões de bateria."
   ;;
 status)
   if [[ -f "$TARGET" ]]; then echo "BOOT_PUBLISHER_CONFIGURADO"; else echo "BOOT_PUBLISHER_NAO_CONFIGURADO"; fi
   ;;
 *) echo "Use install ou status"; exit 2;;
esac
