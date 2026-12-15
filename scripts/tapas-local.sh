#!/usr/bin/env bash
# Make and move Nova's apps on the local Tapas twin, with the same API calls as on powershift (Phase 4C, 4F), as
# `nova-service`. The image is built from the working tree and pushed only to the local registry (localhost:5001);
# the apps are named by its digest. Secrets and sharing are set through the API here only, because every value is local.
#
#   scripts/tapas-local.sh up [staging|nova|all] [--replace-secrets] [--owner <alice|Tapas name>] [--image <ref@digest>] [--no-build]
#   scripts/tapas-local.sh probe        a stand-in app (scripts/tapas-probe) that logs what it reaches on the laptop's data
#   scripts/tapas-local.sh prune        delete Nova images no app names: local registry, the cluster's node (also after up)
#   scripts/tapas-local.sh connect [nova|nova-staging] [--person alice] [--admin alice] [--reconnect]
#                                       Nova as a connector in Tapas (after tapas-twin.sh): registered, a person's account
#                                       connected, tool modes from Nova's readOnlyHint (docs/tapas.md)
#   scripts/tapas-local.sh status | logs <app> [--tail N] | card <app> | stop <app> | start <app> | restart <app> | delete <app>
#
#   nova-staging  an empty organization, mongod in its pod (emptied at each start)
#   nova          an empty organization too, on the laptop's Mongo and S3 (scripts/laptop-data.sh up first); made once and
#                 kept. NOVA_TAPAS_OWNER (the first owner) is set with --owner; both apps set NOVA_SHARED_ORIGIN_OK=1 (path mode).
#   Both: NOVA_AUTH=tapas, NOVA_PUBLIC_URL, NOVA_OVERLAY=openteams, port 8200, size medium.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/.." && pwd)
PY=${NOVA_PY:-$root/.venv/bin/python}
[ -x "$PY" ] || PY=$HOME/source/practice-hub/.venv/bin/python

cmd=${1:-}
case "$cmd" in
  up)
    build=1; args=()
    for a in "$@"; do [ "$a" = --no-build ] && build=0 || args+=("$a"); done
    if [ "$build" = 1 ] && ! printf '%s\n' "${args[@]}" | grep -qx -- --image; then
      [ -f "$root/Dockerfile" ] || { echo "no Dockerfile in $root yet (Phase 3D); use --image with a stand-in" >&2; exit 1; }
      old=$(docker images -q localhost:5001/nova:dev)
      docker build -q -t localhost:5001/nova:dev "$root" >/dev/null
      docker push -q localhost:5001/nova:dev >/dev/null
      # the previous build, now untagged, goes (the registry's and the node's old copies go after the apps move)
      new=$(docker images -q localhost:5001/nova:dev)
      [ -n "$old" ] && [ "$old" != "$new" ] && docker rmi "$old" >/dev/null 2>&1 || true
    fi
    exec "$PY" "$here/tapas_local.py" "${args[@]}" ;;
  probe)
    docker build -q -t localhost:5001/nova-probe:dev "$here/tapas-probe" >/dev/null
    docker push -q localhost:5001/nova-probe:dev >/dev/null
    exec "$PY" "$here/tapas_local.py" "$@" ;;
  connect | prune | status | logs | card | stop | start | restart | delete) exec "$PY" "$here/tapas_local.py" "$@" ;;
  *) sed -n '2,17p' "$0" >&2; exit 2 ;;
esac
