#!/usr/bin/env bash
# Set up the hosted Poneglyph server on a fresh Ubuntu 24.04 VM (Oracle Cloud's
# Always Free AMD Micro or Ampere A1 both work).
#
#   sudo git clone https://github.com/Yaswanth-Boggarapu/oxr-mcp /opt/poneglyph
#   sudo bash /opt/poneglyph/deploy/setup.sh poneglyph-dev.duckdns.org
#
# Safe to run again: it only adds what is missing and keeps your settings file.
set -euo pipefail

HOST="${1:?Usage: sudo bash deploy/setup.sh your-name.duckdns.org}"
APP=/opt/poneglyph
DATA=/var/lib/poneglyph
UV=/opt/uv/bin/uv

if [[ $EUID -ne 0 ]]; then echo "Run this with sudo." >&2; exit 1; fi
if [[ ! -f $APP/pyproject.toml ]]; then echo "Clone the repo to $APP first (see the top of this file)." >&2; exit 1; fi

echo "==> Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q git python3 python3-venv caddy

echo "==> Swap (the AMD Micro VM has only 1 GB of memory)"
if [[ $(swapon --noheadings | wc -l) -eq 0 ]] && [[ $(awk '/MemTotal/ {print $2}' /proc/meminfo) -lt 2000000 ]]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "==> Firewall: allow HTTP and HTTPS"
# Oracle's Ubuntu images block everything but SSH in iptables, in addition to the
# VCN security list, so ports 80 and 443 must be opened here too.
for port in 80 443; do
  if ! iptables -C INPUT -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT 2>/dev/null; then
    iptables -I INPUT 1 -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT
  fi
done
if command -v netfilter-persistent >/dev/null; then netfilter-persistent save; fi

echo "==> Keep system logs for 7 days at most"
# The service log can include a URL that failed to download (see PRIVACY.md).
install -d /etc/systemd/journald.conf.d
printf '[Journal]\nMaxRetentionSec=7day\n' > /etc/systemd/journald.conf.d/poneglyph.conf
systemctl restart systemd-journald

echo "==> Service user and folders"
id poneglyph >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin poneglyph
install -d -o poneglyph -g poneglyph -m 750 "$DATA" "$DATA/cache"
install -d -m 755 /etc/poneglyph
[[ -f /etc/poneglyph/poneglyph.env ]] || install -m 644 "$APP/deploy/poneglyph.env" /etc/poneglyph/poneglyph.env

echo "==> Python environment (pinned by uv.lock)"
[[ -x $UV ]] || { python3 -m venv /opt/uv && /opt/uv/bin/pip install -q uv; }
UV_PROJECT_ENVIRONMENT="$APP/.venv" "$UV" sync --project "$APP" --frozen --no-dev \
  --python /usr/bin/python3 --no-python-downloads

echo "==> systemd service"
install -m 644 "$APP/deploy/poneglyph.service" /etc/systemd/system/poneglyph.service
systemctl daemon-reload
systemctl enable poneglyph >/dev/null
systemctl restart poneglyph

echo "==> Caddy (HTTPS for $HOST)"
sed "s/PONEGLYPH_HOST/$HOST/" "$APP/deploy/Caddyfile" > /etc/caddy/Caddyfile
systemctl enable caddy >/dev/null
systemctl reload caddy 2>/dev/null || systemctl restart caddy

echo "==> Checking"
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then break; fi
  sleep 1
done
if ! curl -fsS http://127.0.0.1:8000/health; then
  echo "Poneglyph did not answer within 30 seconds. Check: sudo journalctl -u poneglyph -n 50" >&2
  exit 1
fi
echo
echo
echo "Done. Caddy may take a minute to get the certificate. Then this should print status ok:"
echo "  curl https://$HOST/health"
