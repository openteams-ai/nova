#!/usr/bin/env bash
# Run Nova's own CLI on the laptop against the laptop's Mongo (127.0.0.1:27200), with the same secret the twin's `nova`
# app uses, so what it writes verifies in the app. Everything after the script's name is `nova`'s arguments:
#
#   scripts/laptop-nova.sh init --overlay openteams --if-new
#   scripts/laptop-nova.sh backup ~/.local/share/nova/laptop/backups/2026-12-09
#   scripts/laptop-nova.sh --root restore ~/.local/share/nova/laptop/backups/2026-12-09 --force   (as the root user)
#   scripts/laptop-nova.sh --backup-user backup <dest>       (as the backup user, the same one the pod's schedule uses)
#   scripts/laptop-nova.sh --run scripts/laptop-dms-load.py <folder> --keeper A --approver B   (a script, in this environment)
#
# Stop the twin's `nova` app first for init --force and restore, and restart it after. Nothing secret is printed.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/.." && pwd)
PY=${NOVA_PY:-$root/.venv/bin/python}
[ -x "$PY" ] || PY=$HOME/source/practice-hub/.venv/bin/python
CONF=${NOVA_LAPTOP_CONF:-$HOME/.config/nova/laptop}
TWIN=${NOVA_TWIN_PASSWORDS:-$HOME/.config/nova/twin}
[ -f "$CONF/cli.env" ] || { echo "no $CONF/cli.env: run scripts/laptop-data.sh up" >&2; exit 1; }

# cli.env is KEY=VALUE lines (URLs hold & and ?), not shell syntax: read it, never source it
while IFS='=' read -r k v; do
  case "$k" in '' | '#'*) ;; *) export "$k=$v" ;; esac
done <"$CONF/cli.env"
as=app
case "${1:-}" in
  --root) as=root; shift ;;
  --backup-user) as=backup; shift ;;
esac
case "$as" in
  root) NOVA_DATABASE=$NOVA_LAPTOP_MONGO_ROOT ;;
  backup) NOVA_DATABASE=$NOVA_BACKUP_DATABASE ;;
esac
export NOVA_DATABASE
script=
if [ "${1:-}" = --run ]; then script=${2:?--run takes a script}; shift 2; fi
unset NOVA_LAPTOP_MONGO_ROOT
# the app's own secret (the one tapas-local.sh gives the twin's `nova` app), made once
if [ ! -s "$TWIN/nova.secret" ]; then
  mkdir -p "$TWIN"; chmod 700 "$TWIN"
  (umask 077; openssl rand -hex 32 >"$TWIN/nova.secret")
fi
NOVA_SECRET=$(cat "$TWIN/nova.secret"); export NOVA_SECRET
export NOVA_STATE=${NOVA_STATE:-$HOME/.local/share/nova/laptop/state}
mkdir -p "$NOVA_STATE"
cd "$root"
if [ -n "$script" ]; then exec "$PY" "$script" "$@"; fi
exec "$PY" -m nova.cli "$@"
