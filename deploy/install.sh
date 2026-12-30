#!/usr/bin/env bash
# Install or update aibol on a ship box (Ubuntu / Debian), alongside taffrail or alone.
# Idempotent: re-run to update (git pull, uv sync, restart).
#
#   sudo ./install.sh                      # clone/update from REPO_URL at REF
#   sudo REF=some-branch ./install.sh      # a specific branch or tag
#
# Layout:
#   /opt/aibol              code + .venv (root-owned: root runs this script from here,
#                           so the service user must not be able to change it)
#   /opt/uv                 uv (root-owned, shared with taffrail)
#   /var/lib/aibol          data root (aibol's home): data/history (shared cache) and
#                           cruises/<cruise>/ (aibol.toml, events.csv, out/, ...), one per cruise
#   /etc/default/aibol      AIBOL_CRUISE=<cruise>: the cruise the service runs, and any ELOG password
#                           (root:aibol 640; never overwritten)
#   /usr/local/bin/aibol    runs aibol as the aibol user for the active cruise (or -C <cruise>)
set -euo pipefail

REPO_URL=${REPO_URL:-https://github.com/blongworth/aibol.git}
REF=${REF:-main}
APP_DIR=/opt/aibol
UV_DIR=/opt/uv
DATA_DIR=/var/lib/aibol
ACTIVE=/etc/default/aibol
SVC_USER=aibol
umask 022  # the service user reads the root-owned code

if [[ $EUID -ne 0 ]]; then
  echo "run as root (sudo $0)" >&2
  exit 1
fi

as_svc() { runuser -u "$SVC_USER" -- env HOME="$DATA_DIR" "$@"; }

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
install -d -o "$SVC_USER" -g "$SVC_USER" "$DATA_DIR"
# As the service user: root would follow a symlink planted in its directory.
as_svc mkdir -p "$DATA_DIR/data" "$DATA_DIR/cruises"

echo "== code ($REF)"
old=
if [[ -e $APP_DIR && $(stat -c %U "$APP_DIR") != root ]]; then
  # Installed when the service user owned the code: it could have changed anything
  # there (git hooks included), so don't reuse it. Put back if the update fails.
  old=$APP_DIR.old-$(date +%Y%m%d%H%M%S)
  mv "$APP_DIR" "$old"
  trap 'rm -rf "$APP_DIR"; mv "$old" "$APP_DIR"; echo "failed: put the previous $APP_DIR back" >&2' ERR
fi
if [[ -d $APP_DIR/.git ]]; then
  git -C "$APP_DIR" fetch --quiet origin
else
  git clone --quiet "$REPO_URL" "$APP_DIR"
fi
git -C "$APP_DIR" checkout --quiet "$REF"
# Fast-forward branches; tags and commits are already where they should be.
if git -C "$APP_DIR" symbolic-ref -q HEAD >/dev/null; then
  git -C "$APP_DIR" merge --quiet --ff-only "origin/$REF"
fi

echo "== python env"
if [[ ! -x $UV_DIR/uv ]]; then
  # Its own directory, not on PATH, and not the service user's home: root runs it.
  curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$UV_DIR" sh
fi
# Dependencies from wheels only, so no third-party build script runs as root; then aibol itself.
sync=("$UV_DIR/uv" sync --project "$APP_DIR" --frozen --no-dev --python /usr/bin/python3)
"${sync[@]}" --no-build --no-install-project
"${sync[@]}"
trap - ERR
if [[ -n $old ]]; then
  echo "   the previous install is in $old; delete it once this one works"
fi

echo "== active cruise"
if [[ ! -e $ACTIVE ]]; then
  printf '%s\n' "# The cruise aibol runs: a folder in $DATA_DIR/cruises. Change it, then:" \
    "#   systemctl restart aibol" "AIBOL_CRUISE=" >"$ACTIVE"
  echo "   created $ACTIVE"
fi
# It can hold the ELOG password: not for every user on the box.
chown root:"$SVC_USER" "$ACTIVE"
chmod 640 "$ACTIVE"
if [[ -e /etc/aibol.toml ]]; then
  echo "   note: /etc/aibol.toml is no longer read; each cruise folder has its own aibol.toml" \
    "(README \"Cruise folders\")"
fi
install -m 755 "$APP_DIR/deploy/aibol-cli.sh" /usr/local/bin/aibol

echo "== systemd unit"
install -m 644 "$APP_DIR/deploy/aibol.service" /etc/systemd/system/
systemctl daemon-reload
cruise=$(sed -n 's/^AIBOL_CRUISE=//p' "$ACTIVE")
if [[ -z $cruise || ! -e $DATA_DIR/cruises/$cruise/aibol.toml ]]; then
  # No usable active cruise yet: starting (now or at boot) would fail and restart in a loop.
  systemctl disable --now --quiet aibol.service 2>/dev/null || true
  echo "   not enabled or started: no active cruise with an aibol.toml"
else
  systemctl enable --quiet aibol.service
  systemctl restart aibol.service
fi

echo "== done"
if [[ -z $cruise || ! -e $DATA_DIR/cruises/$cruise/aibol.toml ]]; then
  echo "next: copy a cruise folder to $DATA_DIR/cruises/<cruise>/ (with its aibol.toml)," \
    "set AIBOL_CRUISE in $ACTIVE, then: systemctl enable --now aibol"
else
  systemctl --no-pager --lines=5 status aibol.service || true
  port=$(grep -E '^port *=' "$DATA_DIR/cruises/$cruise/aibol.toml" | grep -oE '[0-9]+' | head -1 || true)
  echo "cruise $cruise; schedule: http://$(hostname).local:${port:-8080}  (wall screen: add #display)"
fi
[[ -d $DATA_DIR/data/history ]] || echo "next (needs internet): sudo aibol build-history"
