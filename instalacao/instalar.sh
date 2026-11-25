#!/usr/bin/env bash
# Instalação NOVA, nunca um atualizador.
set -Eeuo pipefail
umask 077
REV=ed498a23367edff41ee881419a62a3177a0e460d
GUIDE="$(cd "$(dirname "$0")/.." && pwd)"
LIVE="$HOME/CortaLive-Next"
PUB="$HOME/CortaLive-Publisher-Local"
DATA="$HOME/.cortalive-termux"
PD="$HOME/.cortalive-publisher-local"
die(){ echo "BLOQUEADO: $*" >&2; exit 1; }
fresh(){
  for p in "$LIVE" "$PUB" "$DATA" "$PD" "$HOME/.termux/boot/90-cortalive" "$HOME/.termux/boot/97-cortalive-context.sh" "$HOME/.termux/boot/98-cortalive-publisher-local.sh" "$HOME/.termux/boot/99-cortalive-start.sh"; do
    [[ ! -e "$p" && ! -L "$p" ]] || die "Instalação existente: $p. Não sobrescrevemos."
  done
}
if [[ "${1:-}" == "--check" ]]; then
  fresh
  printf 'Revisão fixa: %s\n' "$REV"
  exit 0
fi
[[ "${1:-}" == "" ]] || die "Use sem argumentos ou --check."
[[ "${PREFIX:-}" == "/data/data/com.termux/files/usr" && "$HOME" == "/data/data/com.termux/files/home" ]] || die "Execute no Termux oficial."
fresh
read -r -p 'Seu usuário TikTok (sem @; ou sem_publicacao): ' ACCOUNT
ACCOUNT="${ACCOUNT#@}"
[[ "$ACCOUNT" =~ ^[a-zA-Z0-9_.]{2,24}$ ]] || die "Nome inválido."
ACCOUNT="${ACCOUNT,,}"
echo '1/6 · Dependências'
pkg update
pkg install -y python python-pip ffmpeg git curl procps coreutils python-yt-dlp python-lxml python-cryptography
if ! python -m streamlink --version >/dev/null 2>&1; then
  if ! python -m pip install streamlink; then
    echo 'AVISO: Streamlink não instalado. Motor usará yt-dlp quando compatível.'
  fi
fi
python -m yt_dlp --version
ffmpeg -version | sed -n '1p'
echo '2/6 · Código estável e testes'
git -C "$GUIDE" fetch origin publisher-local-free
git -C "$GUIDE" cat-file -e "$REV^{commit}"
STAGE="$(mktemp -d "$HOME/.cortalive-install.XXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT
mkdir "$STAGE/runtime" "$STAGE/publisher"
git -C "$GUIDE" archive "$REV" core web assets scripts publisher_local | tar -x -C "$STAGE/runtime"
cp -a "$STAGE/runtime/publisher_local" "$STAGE/publisher/"
(
  cd "$STAGE/publisher"
  python -m unittest publisher_local.test_queue publisher_local.test_background publisher_local.test_ui_api publisher_local.test_metadata publisher_local.test_local_writer publisher_local.test_safe_caption publisher_local.test_context_worker publisher_local.test_visual_context -q
)
python "$GUIDE/instalacao/personalizar.py" "$STAGE/runtime" "$STAGE/publisher" "$ACCOUNT"
printf '%s\n' "$REV" > "$STAGE/publisher/.kit-revisao"
printf '%s\n' "$ACCOUNT" > "$STAGE/publisher/.kit-conta"
fresh
mv -T -n "$STAGE/runtime" "$LIVE"
[[ ! -d "$STAGE/runtime" ]] || die "Destino surgiu durante a instalação."
mv -T -n "$STAGE/publisher" "$PUB"
[[ ! -d "$STAGE/publisher" ]] || die "Destino surgiu durante a instalação."
mkdir -m 700 "$PD"
touch "$PD/pause"
echo '3/6 · Motor local'
bash "$LIVE/scripts/termux-server.sh" start
curl -fsS --max-time 8 http://127.0.0.1:8766/health
echo
echo '4/6 · Modelos de áudio e imagem (não inicie lives nesta etapa)'
cd "$PUB"
bash publisher_local/setup_context.sh
bash publisher_local/setup_visual.sh
python -m publisher_local.queue_local scan
echo '5/6 · Inicialização automática'
bash "$LIVE/scripts/install-termux-boot.sh"
bash publisher_local/context_service.sh boot
bash publisher_local/context_service.sh start
echo '6/6 · Verificação'
bash "$LIVE/scripts/termux-server.sh" status
for _ in {1..10}; do
  STATUS="$(bash publisher_local/context_service.sh status)"
  if grep -q 'ANALISE_AUTOMATICA: ATIVA' <<<"$STATUS"; then break; fi
  sleep 1
done
printf '%s\n' "$STATUS"
grep -q 'ANALISE_AUTOMATICA: ATIVA' <<<"$STATUS" || die "Analisador não confirmou início. Consulte o diagnóstico."
echo 'KIT_INSTALADO — abra o APK, pareie em 127.0.0.1:8766 e siga docs/02-instalacao-android.md.'
echo 'Publicações permanecem pausadas. Configure sua conta conforme docs/03-publicacoes.md.'
