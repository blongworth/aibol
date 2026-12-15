#!/usr/bin/env bash
# Install or update aibol on a ship box (Ubuntu / Debian), alongside taffrail or alone.
# Idempotent: re-run to update (git pull, uv sync, restart).
#
#   sudo ./install.sh                      # clone/update from REPO_URL at REF
#   sudo REF=some-branch ./install.sh      # a specific branch or tag
#
# Layout:
#   /opt/aibol              code + .venv (owned by aibol, read-only to the service)
#   /var/lib/aibol          working directory: plan/, data/history, out/, elog.csv (aibol's home)
#   /etc/aibol.toml         settings (root:aibol 640; never overwritten)
#   /usr/local/bin/aibol    runs aibol as the aibol user in /var/lib/aibol with /etc/aibol.toml
set -euo pipefail

REPO_URL=${REPO_URL:-https://github.com/blongworth/aibol.git}
REF=${REF:-main}
APP_DIR=/opt/aibol
DATA_DIR=/var/lib/aibol
CONFIG=/etc/aibol.toml
SVC_USER=aibol

if [[ $EUID -ne 0 ]]; then
  echo "run as root (sudo $0)" >&2
  exit 1
fi

as_svc() { runuser -u "$SVC_USER" -- env HOME="$DATA_DIR" PATH="$DATA_DIR/.local/bin:$PATH" "$@"; }

echo "== packages"
apt-get update -qq
apt-get install -y -qq git curl ca-certificates python3 sudo >/dev/null
# aibol needs Python >= 3.14; use the system one (apt-patched, no download at sea).
if ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 14))'; then
  echo "aibol needs Python >= 3.14; /usr/bin/python3 is $(/usr/bin/python3 -V 2>&1)" >&2
  exit 1
fi
# Standard polars wheels need AVX2 on x86-64.
if [[ $(uname -m) == x86_64 ]] && ! grep -qw avx2 /proc/cpuinfo; then
  echo "warning: this CPU has no AVX2; the standard polars wheel may not run here" >&2
fi

echo "== user and directories"
if ! id "$SVC_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$SVC_USER"
fi
install -d -o "$SVC_USER" -g "$SVC_USER" "$DATA_DIR" "$DATA_DIR/plan" "$DATA_DIR/data" "$DATA_DIR/out"
install -d -o "$SVC_USER" -g "$SVC_USER" "$APP_DIR"

echo "== code ($REF)"
if [[ -d $APP_DIR/.git ]]; then
  as_svc git -C "$APP_DIR" fetch --quiet origin
else
  as_svc git clone --quiet "$REPO_URL" "$APP_DIR"
fi
as_svc git -C "$APP_DIR" checkout --quiet "$REF"
# Fast-forward branches; tags and commits are already where they should be.
if as_svc git -C "$APP_DIR" symbolic-ref -q HEAD >/dev/null; then
  as_svc git -C "$APP_DIR" merge --quiet --ff-only "origin/$REF"
fi

echo "== python env"
if [[ ! -x $DATA_DIR/.local/bin/uv ]]; then
  # uv into the service user's home only, not system-wide.
  as_svc sh -c 'curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh'
fi
as_svc sh -c "cd '$APP_DIR' && uv sync --frozen --no-dev --python /usr/bin/python3"

echo "== config"
if [[ ! -e $CONFIG ]]; then
  # The example's ship_url is a ship LAN address; on this box taffrail is local.
  sed 's|^ship_url = .*|ship_url = "http://127.0.0.1:8090"   # taffrail on this box; /api/positions is read|' \
    "$APP_DIR/aibol.example.toml" > "$CONFIG.tmp"
  install -m 640 -o root -g "$SVC_USER" "$CONFIG.tmp" "$CONFIG"
  rm -f "$CONFIG.tmp"
  echo "   created $CONFIG from aibol.example.toml: edit it, then: systemctl restart aibol"
fi
install -m 755 "$APP_DIR/deploy/aibol-cli.sh" /usr/local/bin/aibol

echo "== systemd unit"
install -m 644 "$APP_DIR/deploy/aibol.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --quiet aibol.service
systemctl restart aibol.service

echo "== done"
systemctl --no-pager --lines=5 status aibol.service || true
port=$(grep -E '^port *=' "$CONFIG" | grep -oE '[0-9]+' | head -1 || true)
echo "schedule: http://$(hostname).local:${port:-8080}  (wall screen: add #display)"
[[ -e $DATA_DIR/plan/events.csv ]] || echo "next: put the events list in $DATA_DIR/plan/events.csv"
[[ -d $DATA_DIR/data/history ]] || echo "next (needs internet): sudo aibol build-history"
