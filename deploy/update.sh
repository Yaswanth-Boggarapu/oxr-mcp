#!/usr/bin/env bash
# Update the hosted Poneglyph server to the latest commit on main.
#   sudo bash /opt/poneglyph/deploy/update.sh
set -euo pipefail
APP=/opt/poneglyph
if [[ $EUID -ne 0 ]]; then echo "Run this with sudo." >&2; exit 1; fi
git -C "$APP" pull --ff-only
UV_PROJECT_ENVIRONMENT="$APP/.venv" /opt/uv/bin/uv sync --project "$APP" --frozen --no-dev \
  --python /usr/bin/python3 --no-python-downloads
install -m 644 "$APP/deploy/poneglyph.service" /etc/systemd/system/poneglyph.service
systemctl daemon-reload
systemctl restart poneglyph

# Startup takes a few seconds (about 6 on the AMD Micro VM), so wait for it.
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/health 2>/dev/null; then echo; exit 0; fi
  sleep 1
done
echo "Poneglyph did not answer within 30 seconds. Check: sudo journalctl -u poneglyph -n 50" >&2
exit 1
