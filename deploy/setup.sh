#!/usr/bin/env bash
# Set up the site on a fresh Ubuntu server. Safe to run again (e.g. after git pull).
#
#   bash /opt/random-website/deploy/setup.sh               # reachable on http://<server ip>
#   bash /opt/random-website/deploy/setup.sh example.com   # with a domain, HTTPS automatic
set -euo pipefail

APP=/opt/random-website
DATA=/var/lib/random-website
CONF=/etc/random-website
APP_USER=randomweb

[[ $EUID -eq 0 ]] || { echo "Run this as root." >&2; exit 1; }
[[ "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" == "$APP" ]] || {
  echo "Clone the repo to $APP first." >&2; exit 1; }

mkdir -p "$CONF"
# Remember the domain, so running this again without one keeps HTTPS working.
if [[ -n "${1:-}" ]]; then
  [[ "$1" =~ ^[a-zA-Z0-9.-]+$ ]] || { echo "Give just the domain, e.g. example.com" >&2; exit 1; }
  echo "$1" > "$CONF/site"
fi
SITE=:80
if [[ -f "$CONF/site" ]]; then SITE="$(cat "$CONF/site")"; fi

echo "== Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3-venv caddy ufw unattended-upgrades

echo "== App"
id "$APP_USER" &>/dev/null || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$APP_USER"
install -d -o "$APP_USER" -g "$APP_USER" -m 750 "$DATA"
[[ -x "$APP/.venv/bin/pip" ]] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
if [[ ! -f "$DATA/domains.sqlite" ]]; then  # something to show until the real list is built
  (cd "$APP" && runuser -u "$APP_USER" -- env RW_DATA_DIR="$DATA" .venv/bin/python scripts/demo_db.py)
fi

echo "== CZDS login"
if [[ ! -f "$CONF/czds.env" ]]; then
  read -rp "CZDS email: " czds_user
  read -rsp "CZDS password (not shown): " czds_pass; echo
  escape() { printf '%s' "$1" | sed 's/[\\"`$]/\\&/g'; }
  (umask 077; printf 'CZDS_USERNAME="%s"\nCZDS_PASSWORD="%s"\n' \
    "$(escape "$czds_user")" "$(escape "$czds_pass")" > "$CONF/czds.env")
else
  echo "Already saved in $CONF/czds.env (delete that file to enter it again)."
fi

echo "== Firewall"
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443
ufw --force enable

echo "== Services"
install -m 644 "$APP"/deploy/*.service "$APP"/deploy/*.timer /etc/systemd/system/
cat > /etc/caddy/Caddyfile <<CADDY
$SITE {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
CADDY
systemctl daemon-reload
systemctl enable random-website caddy
systemctl restart random-website caddy
systemctl enable --now random-website-update.timer

echo
echo "Done. The site is running with ${SITE/#:80/no domain yet: open http://<server ip>}"
