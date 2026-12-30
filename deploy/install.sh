#!/usr/bin/env bash
# One-time server setup, as root:  sudo bash install.sh ACCOUNT
# Later versions go out with push.sh, which needs no root.
set -euo pipefail
OWNER=${1:?the account that will deploy and load data}
here=$(cd "$(dirname "$0")" && pwd)
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
install -d -o "$OWNER" -g "$OWNER" /srv/river-api /srv/river-api/app /srv/river-api/data

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq caddy python3-fastapi python3-uvicorn python3-uvloop

install -m 644 "$here"/river-api.service "$here"/river-api-reload.path "$here"/river-api-reload.service /etc/systemd/system/
[ -f /etc/caddy/Caddyfile.before-river-api ] || cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-river-api
install -m 644 "$here/Caddyfile" /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null

if ufw status | grep -q "Status: active"; then ufw allow 80/tcp; ufw allow 443/tcp; fi
systemctl daemon-reload
systemctl enable -q river-api.service river-api-reload.path caddy
systemctl restart river-api-reload.path caddy
if [ -f /srv/river-api/app/VERSION ]; then systemctl restart river-api; fi
systemctl is-active caddy river-api-reload.path
echo "=== setup finished ==="
