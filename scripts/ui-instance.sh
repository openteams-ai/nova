#!/bin/sh
# A scratch Nova for checking a UI change in a browser: the openteams overlay from this checkout, empty but for one owner, on the test MongoDB
# (scripts/test-mongo.sh, 127.0.0.1:27118) in a database of its own, with the test Collabora (the container
# nova-test-collabora on 127.0.0.1:19981) when it runs.
#
#   scripts/ui-instance.sh init   <name> <port>   make the database nova_ui_<name> afresh (it is dropped first)
#   scripts/ui-instance.sh serve  <name> <port>   serve it on 127.0.0.1:<port> (run it in the background);
#                                                 sign in with /login?as=ui-tester (the one owner init made)
#   scripts/ui-instance.sh agents <name> <port>   one round of the agents' waiting work, answered by the stand-ins
#                                                 (no model, no cost; NOVA_UI_MODEL=real: their own models, a local
#                                                 Ollama say). The office host is wired, so agents can co-edit open files.
#
# The database is always nova_ui_<name>: never one that holds real data. State is kept in
# ${TMPDIR:-/tmp}/nova-ui/<name>. NOVA_PY is the Python with Nova's requirements (default: the main checkout's
# .venv). NOVA_UI_TEMPLATE is a script that loads a proposal template after init, run as
# `$NOVA_PY $NOVA_UI_TEMPLATE --starter ui-tester --release-by ui-reviewer` (optional; the instance works without one).
# Screenshots: scripts/ui_shot.py.
set -eu
[ $# -ge 3 ] || { sed -n '2,19p' "$0"; exit 2; }
cmd=$1 name=$2 port=$3
case "$name" in *[!a-z0-9_]*|"") echo "name: lower-case letters, digits and _ only" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")/.." && pwd)
common=$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)
PY=${NOVA_PY:-$(dirname "$common")/.venv/bin/python}
export NOVA_STATE="${TMPDIR:-/tmp}/nova-ui/$name/state" \
  NOVA_DATABASE='mongodb://127.0.0.1:27118/?directConnection=true' NOVA_DATABASE_NAME="nova_ui_$name" \
  PYTHONPATH="$here"
# Collabora runs in Docker and reaches this machine through the bridge's address
host=${NOVA_UI_WOPI_HOST:-172.17.0.1}
export NOVA_COLLABORA_URL=http://127.0.0.1:19981 NOVA_COLLABORA_CONVERT_URL=http://127.0.0.1:19981 \
  NOVA_WOPI_BASE="http://$host:$port"
mkdir -p "$NOVA_STATE"
cd "$here"
case "$cmd" in
  init)
    "$PY" -m nova.cli init --overlay openteams --owner "UI Tester" --force | head -1
    # two people, so a template can be released by someone other than its keeper: the owner works as lead and author, and a
    # second person controls documents (the owner stays a policy owner)
    "$PY" - <<'EOF2'
from nova.cli import build_hub
import argparse
from nova.hub import member_ref
h = build_hub(argparse.Namespace(state=None))
h._create_member({"id": "ui-setup", "kind": "installer"}, {"id": "ui-reviewer", "kind": "person", "name": "UI Reviewer", "roles": ["document-controller"]})
h.authz.write([(f"group:{g}", "member", member_ref("ui-tester")) for g in ("sbir-lead", "sbir-sme", "document-author")])
EOF2
    if [ -n "${NOVA_UI_TEMPLATE:-}" ]; then "$PY" "$NOVA_UI_TEMPLATE" --starter ui-tester --release-by ui-reviewer; fi ;;
  serve)
    exec "$PY" -m nova.cli serve --dev --host 127.0.0.1 --port "$port" --route-host "$host" --tick-interval 0 ;;
  agents)
    # The office host is wired as `nova agents run` has it (`hooks.open_editor`, from NOVA_COLLABORA_URL, exported above), so an agent
    # can join an open file in Collabora; the serve process answers its WOPI calls. NOVA_UI_MODEL=real runs the agents on
    # their configured models (a local Ollama, say) instead of the stand-ins.
    "$PY" - <<'EOF'
import argparse, os
from nova import hooks
from nova.cli import build_hub
from nova.agents.runner import run_all_local
from nova.models import ModelGateway
hub = build_hub(argparse.Namespace(state=None))
hooks.open_editor(hub)
gateway = hub.models if os.environ.get("NOVA_UI_MODEL") == "real" else ModelGateway(hub, scripted=True)
print("agent work done:", run_all_local(hub, gateway, log=print))
EOF
    ;;
  *) echo "init, serve or agents" >&2; exit 2 ;;
esac
