#!/bin/sh
# Installed as /usr/local/bin/aibol by deploy/install.sh: runs an aibol command the way
# the service does (aibol user, /var/lib/aibol, /etc/aibol.toml), so files it writes
# (data/history, plan backups) stay owned by the service. Example: sudo aibol build-history
[ "$(id -un)" = aibol ] || exec sudo -u aibol -- "$0" "$@"
cd /var/lib/aibol || exit 1
exec /opt/aibol/.venv/bin/aibol --config /etc/aibol.toml "$@"
