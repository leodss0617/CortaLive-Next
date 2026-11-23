#!/data/data/com.termux/files/usr/bin/bash
# Instala uma única entrada Termux:Boot; o supervisor existente evita motores duplicados.
set -euo pipefail
HOME_DIR="${CORTALIVE_TERMUX_HOME:-/data/data/com.termux/files/home}"
ROOT_DIR="${CORTALIVE_PROJECT_ROOT:-$HOME_DIR/CortaLive-Next}"
BOOT_DIR="$HOME_DIR/.termux/boot"
DATA_DIR="$HOME_DIR/.cortalive-termux"
SOURCE="$ROOT_DIR/scripts/termux-boot-entry.sh"
TARGET="$BOOT_DIR/90-cortalive"
STAMP="$(/data/data/com.termux/files/usr/bin/date '+%Y%m%d-%H%M%S')"
BACKUP_DIR="$DATA_DIR/backups/termux-boot/$STAMP"

if [[ ! -x "$SOURCE" ]]; then
  echo "Entrada de boot ausente ou não executável: $SOURCE" >&2
  exit 1
fi
if [[ -d "$BOOT_DIR" ]] && /data/data/com.termux/files/usr/bin/find "$BOOT_DIR" -mindepth 1 -print -quit | /data/data/com.termux/files/usr/bin/grep -q .; then
  /data/data/com.termux/files/usr/bin/mkdir -p "$BACKUP_DIR"
  /data/data/com.termux/files/usr/bin/cp -a "$BOOT_DIR/." "$BACKUP_DIR/"
  echo "Configuração anterior do Termux:Boot salva em $BACKUP_DIR"
fi
/data/data/com.termux/files/usr/bin/mkdir -p "$BOOT_DIR" "$DATA_DIR"
TEMP_TARGET="$BOOT_DIR/.90-cortalive.tmp.$$"
/data/data/com.termux/files/usr/bin/cp "$SOURCE" "$TEMP_TARGET"
/data/data/com.termux/files/usr/bin/chmod 700 "$TEMP_TARGET"
/data/data/com.termux/files/usr/bin/mv -f "$TEMP_TARGET" "$TARGET"
echo "Entrada instalada: $TARGET"
echo "Log de boot: $DATA_DIR/boot.log"
echo 'A entrada usa termux-server.sh, que valida a porta 8766 e inicia o supervisor existente sem duplicar o motor.'
echo 'O supervisor adquire wake-lock somente ao iniciar um motor novo; isso aumenta o consumo de bateria.'
echo 'A instalação não reinicia o celular nem o motor em execução.'
