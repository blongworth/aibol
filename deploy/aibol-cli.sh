#!/bin/sh
# Installed as /usr/local/bin/aibol by deploy/install.sh: runs an aibol command the way
# the service does (aibol user, the cruise in /etc/default/aibol), so files it writes
# (data/history, list backups) stay owned by the service.
#   sudo aibol check-plan                # the active cruise
#   sudo aibol -C ar110 check-plan       # another cruise folder in /var/lib/aibol/cruises
#   sudo aibol build-history             # the shared cache, /var/lib/aibol/data/history
[ "$(id -un)" = aibol ] || exec sudo -u aibol -- "$0" "$@"
cd /var/lib/aibol/cruises || exit 1
case "$1" in
  -C | --cruise-dir) exec /opt/aibol/.venv/bin/aibol "$@" ;;
esac
. /etc/default/aibol
if [ -z "$AIBOL_CRUISE" ]; then
  echo "no active cruise: set AIBOL_CRUISE in /etc/default/aibol, or give -C <cruise>" >&2
  exit 1
fi
exec /opt/aibol/.venv/bin/aibol -C "$AIBOL_CRUISE" "$@"
