#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo 'Execute como root, por exemplo: sudo --preserve-env=CORTALIVE_DOMAIN bash scripts/install-ubuntu.sh' >&2
  exit 1
fi

DOMAIN="$(printenv CORTALIVE_DOMAIN || true)"
if [[ -z "$DOMAIN" || ! "$DOMAIN" =~ ^([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$ ]]; then
  echo 'Defina CORTALIVE_DOMAIN com um domínio DNS público que aponta para esta VPS.' >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
OS_ID="$(awk -F= '$1=="ID" {gsub(/"/,"",$2); print $2}' /etc/os-release)"
OS_VERSION="$(awk -F= '$1=="VERSION_ID" {gsub(/"/,"",$2); print $2}' /etc/os-release)"
if [[ "$OS_ID" != ubuntu || "$OS_VERSION" != 26.04 ]]; then
  echo 'Este instalador exige Ubuntu 26.04.' >&2
  exit 1
fi
if [[ "$(uname -m)" != x86_64 ]]; then
  echo 'Este instalador exige x86_64.' >&2
  exit 1
fi
if (( $(nproc) < 2 )); then
  echo 'A VPS precisa de pelo menos 2 vCPU.' >&2
  exit 1
fi
mem_kb="$(awk '/MemTotal:/ {print $2}' /proc/meminfo)"
if (( mem_kb < 1800000 )); then
  echo 'A VPS precisa de pelo menos 2 GB de RAM.' >&2
  exit 1
fi
if git -C "$ROOT" rev-parse --verify HEAD >/dev/null 2>&1 &&
   [[ -n "$(git -C "$ROOT" status --porcelain --untracked-files=all)" ]]; then
  echo 'O checkout tem alterações locais. Use uma revisão limpa e auditada; nada foi instalado.' >&2
  exit 1
fi

# Reuse the VPS swap configured by its operator; do not allocate duplicate disk space.
swap_kb="$(awk '/SwapTotal:/ {print $2}' /proc/meminfo)"
if (( swap_kb < 3900000 )); then
  echo 'A VPS precisa ter pelo menos 4 GB de swap já configurados; nada foi alterado.' >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends caddy ffmpeg git python3 python3-numpy python3-opencv opencv-data python3-pip python3-venv rsync util-linux

if [[ "$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')" != "3.14" ]]; then
  echo 'O Python padrão desta VPS precisa ser 3.14.' >&2
  exit 1
fi

if ! id cortalive >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/cortalive --create-home --shell /usr/sbin/nologin cortalive
fi
install -d -o root -g root -m 0755 /opt/cortalive/releases
install -d -o cortalive -g cortalive -m 0700 /var/lib/cortalive /var/lib/cortalive/publisher

if git -C "$ROOT" rev-parse --verify HEAD >/dev/null 2>&1; then
  release_revision="$(git -C "$ROOT" rev-parse HEAD)"
  release_id="${release_revision:0:12}"
else
  release_revision="$(date -u +%Y%m%d%H%M%S)"
  release_id="$release_revision"
fi
release="/opt/cortalive/releases/$release_id"
active_changed=0
if [[ ! -d "$release" ]]; then
  install -d -o root -g root -m 0755 "$release"
  rsync -a --delete \
    --exclude '.git/' --exclude 'data/' --exclude '.venv/' --exclude '__pycache__/' \
    --exclude '.env*' --exclude '*.key' --exclude '*.pem' --exclude '*.sqlite*' \
    --exclude '*.mp4' --exclude 'tests/' --exclude 'android/' --exclude '.local-backups/' \
    "$ROOT/core" "$ROOT/web" "$ROOT/assets" "$ROOT/publisher_local" "$ROOT/deploy" "$release/"
  chown -R root:root "$release"
  printf '%s\n' "$release_revision" > "$release/core/runtime_revision.txt"
  chmod 0644 "$release/core/runtime_revision.txt"
  python3 -m venv --system-site-packages "$release/.venv"
  "$release/.venv/bin/python" -m pip install --disable-pip-version-check -r "$release/publisher_local/requirements-vps.txt"
  active_changed=1
fi

if [[ "$(cat "$release/core/runtime_revision.txt" 2>/dev/null || true)" != "$release_revision" ]]; then
  echo 'A revisão pinada no release não corresponde ao código; nada foi ativado.' >&2
  exit 1
fi
chgrp -hR cortalive "$release/.venv"
find "$release/.venv" -type d -exec chmod 0750 {} +
find "$release/.venv" -type f -executable -exec chmod 0750 {} +
find "$release/.venv" -type f ! -executable -exec chmod 0640 {} +
if ! runuser -u cortalive -- "$release/.venv/bin/python" --version >/dev/null ||
   ! runuser -u cortalive -- env PYTHONPATH="$release" "$release/.venv/bin/python" -c 'import core.engine, publisher_local.hybrid_remote' >/dev/null; then
  echo 'O serviço cortalive não consegue executar ou importar o runtime do release; nada foi ativado.' >&2
  exit 1
fi

current_target="$(readlink -f /opt/cortalive/current 2>/dev/null || true)"
if [[ "$current_target" != "$release" ]]; then
  ln -sfn "$release" /opt/cortalive/current.next
  mv -Tf /opt/cortalive/current.next /opt/cortalive/current
  active_changed=1
fi

# Add a Caddy site fragment without replacing existing site configuration.
caddy_dir=/etc/caddy/CortaLive.d
install -d -o root -g root -m 0755 "$caddy_dir"
snippet="$caddy_dir/cortalive.caddy"
expected_snippet="$DOMAIN {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8766
}
"
proxy_changed=0
if [[ -f "$snippet" ]]; then
  if [[ "$(cat "$snippet")"$'\n' != "$expected_snippet" ]]; then
    echo "Configuração existente não gerenciada em $snippet; nada foi sobrescrito." >&2
    exit 1
  fi
else
  printf '%s' "$expected_snippet" > "$snippet"
  chmod 0644 "$snippet"
  proxy_changed=1
fi
caddyfile=/etc/caddy/Caddyfile
import_line='import /etc/caddy/CortaLive.d/*.caddy'
if [[ ! -f "$caddyfile" ]]; then
  printf '%s\n' "$import_line" > "$caddyfile"
  proxy_changed=1
elif ! grep -Fxq "$import_line" "$caddyfile"; then
  printf '\n%s\n' "$import_line" >> "$caddyfile"
  proxy_changed=1
fi

for unit in cortalive.service cortalive-context.service cortalive-publisher.service cortalive.slice; do
  source="$release/deploy/systemd/$unit"
  destination="/etc/systemd/system/$unit"
  if [[ ! -f "$source" ]]; then
    echo "Unidade de serviço ausente no candidato: $unit" >&2
    exit 1
  fi
  if ! cmp -s "$source" "$destination"; then
    install -o root -g root -m 0644 "$source" "$destination"
    active_changed=1
  fi
done

systemctl daemon-reload
systemctl enable caddy.service cortalive.service cortalive-context.service cortalive-publisher.service
if (( proxy_changed )); then
  if systemctl is-active --quiet caddy.service; then
    systemctl reload caddy.service
  else
    systemctl start caddy.service
  fi
elif ! systemctl is-active --quiet caddy.service; then
  systemctl start caddy.service
fi
if (( active_changed )); then
  systemctl restart cortalive.service
  systemctl restart cortalive-context.service
  systemctl restart cortalive-publisher.service
else
  for service in cortalive.service cortalive-context.service cortalive-publisher.service; do
    if ! systemctl is-active --quiet "$service"; then systemctl start "$service"; fi
  done
fi

printf '%s\n' 'CORTALIVE_UBUNTU_INSTALL_COMPLETE'
printf 'URL HTTPS: https://%s\n' "$DOMAIN"
printf '%s\n' 'O token foi gerado em /var/lib/cortalive/token.txt e não é exibido neste terminal.'
printf '%s\n' 'Consulte o token no próprio servidor com: sudo -u cortalive cat /var/lib/cortalive/token.txt'
printf '%s\n' 'Confirme a liberação de TCP 80/443 no firewall do provedor antes de parear o Android.'
