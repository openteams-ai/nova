#!/usr/bin/env bash
# The image's command (docs/plans/nova-in-tapas.md, Phase 3D). It starts, on 127.0.0.1 only:
#   1. mongod, as a one-member replica set with auth on, while NOVA_DATABASE is unset (Phase 4A);
#   2. SearXNG on 127.0.0.1:8888, for Nova's web search;
#   2b. Collabora (coolwsd) on 127.0.0.1:9982, when the image has it (it is built with NOVA_COLLABORA=1) and
#       NOVA_COLLABORA_IN_POD is not 0: Nova passes the browser through at /cool/ (connectors/collabora/lib/coolpass.py). If it cannot
#       start or does not answer, the log says why and Nova starts without it: its office buttons stay off;
# then loads the seed NOVA_SEED names into an empty database, or sets the organization up (`nova init --if-new`),
# and starts Nova last, on 0.0.0.0:8200: Tapas counts the app ready
# once that port takes connections. Once Nova answers, `nova selfcheck` writes its one line to the log. A stop (SIGTERM)
# stops Nova, then Collabora, then SearXNG, then mongod.
#
# It runs as any uid, with a read-only root: it writes only to /tmp and /scratch, never under $HOME (Tapas mounts a shared
# app's home, and ~/.cache, read-only): HOME and every cache and config folder of the programs here are set under /tmp
# below. No password or key is ever printed; passwords are made here and handed to Nova in its environment only.
#
# Settings (environment):
#   NOVA_DATABASE        a MongoDB URL; when set, no mongod is started (a database outside the pod)
#   NOVA_ANCHORS         the track's anchors; made here when mongod runs here and it is unset
#   NOVA_OVERLAY         the overlay `nova init --if-new` sets up (a name under overlays/, or a path): the
#                        overlay's definitions in force, no people and no records. Nova keeps its files in the database and
#                        runs that copy, so it is read only when the database is empty (and for a seed that carries none)
#   NOVA_TAPAS_OWNER     the first owner's Tapas name: their first visit makes them the organization's owner, with the overlay's
#                        agents sponsored by them; everyone else is a member from their first visit
#   NOVA_SEED            a seed to load into an empty database instead of init (scripts/tapas_seed.py): a path under the
#                        app's home folder, or s3://<bucket>/<key> (with the NOVA_BACKUP_S3_* settings)
#   NOVA_SEED_SHA256     the seed's sha256 (`nova seed save` prints it): any other seed is refused. A seed whose own overlay
#                        holds code (scripts/) is loaded only with it
#   NOVA_SEED_OWNER      with NOVA_SEED and NOVA_TAPAS_OWNER: the member of the seed (id or name) that Tapas name is linked
#                        to as it is loaded; every other member's Tapas name is cleared and every token and sign-in the seed
#                        carried is ended. Unset, they stay as they are
#   NOVA_SEED_NEW_OWNER  1, with NOVA_SEED and NOVA_TAPAS_OWNER, in the place of NOVA_SEED_OWNER: that Tapas name is a new
#                        member who runs the organization, and the seed's people are switched off. It may stay set: a seed
#                        that has the owner already (an export of this app) is loaded as it is
#   NOVA_PORT            Nova's port (8200)
#   NOVA_COLLABORA_IN_POD  0 turns Collabora off in an image that has it (default 1); it also needs NOVA_PUBLIC_URL
set -u

PORT="${NOVA_PORT:-8200}"
SEARX_PORT=8888
MONGO_PORT="${NOVA_MONGO_PORT:-27017}"
say() { printf 'nova start: %s\n' "$*"; }

umask 077
if [ -d /scratch ] && [ -w /scratch ]; then SCRATCH=/scratch; else SCRATCH=/tmp; fi
# (NOVA_SCRATCH, NOVA_RUN_DIR and NOVA_SEARXNG_PYTHON are for tests that run this script outside the image)
SCRATCH="${NOVA_SCRATCH:-$SCRATCH}"
RUN="${NOVA_RUN_DIR:-/tmp/nova-run}"
SCRIPTS="$(dirname "$0")"
TAPAS_HOME="${HOME:-}"   # the app's home folder as given, where NOVA_SEED is looked for; HOME is moved below
# /tmp and /scratch are emptyDirs: they outlive a restart of this container within the pod. A start with its own mongod
# is a clean one: the data folder holds users whose passwords are gone and no organization is kept in it, and the run
# folder holds the old 0400 keyfile. (With a database outside the pod only a keyfile, if one is left, is removed.)
rm -f "$RUN/mongo.key"
if [ -z "${NOVA_DATABASE:-}" ]; then rm -rf "$SCRATCH/mongo" "$RUN"; fi
mkdir -p "$RUN" "${NOVA_STATE:-/tmp/nova-state}"
# /etc/passwd is a link to /tmp/nova-passwd when the image has Collabora: the image's users and this uid, named "cool"
# (coolwsd's forkit checks the name). Written at each start, as the uid is the pod's.
if [ -L /etc/passwd ] && [ -r /etc/passwd.image ]; then
    { grep -v '^cool:' /etc/passwd.image; printf 'cool:x:%s:%s::/tmp:/usr/sbin/nologin\n' "$(id -u)" "$(id -g)"; } \
        > /tmp/nova-passwd.new && chmod 644 /tmp/nova-passwd.new && mv -f /tmp/nova-passwd.new /tmp/nova-passwd
fi
export NOVA_STATE="${NOVA_STATE:-/tmp/nova-state}"

# Nothing under $HOME: whatever it is set to here (a read-only mount), the programs started below find their home, cache,
# config and data folders under /tmp. SearXNG, Python, pixi and rclone read these (XDG_*, PIXI_HOME, RCLONE_*, PIP_*).
export HOME="$RUN/home" XDG_CACHE_HOME="$RUN/cache" XDG_CONFIG_HOME="$RUN/config" XDG_DATA_HOME="$RUN/data" \
    XDG_STATE_HOME="$RUN/xdg-state" XDG_RUNTIME_DIR="$RUN/runtime" PIXI_HOME="$RUN/pixi" PIXI_CACHE_DIR="$RUN/cache/pixi" \
    RATTLER_CACHE_DIR="$RUN/cache/rattler" PIP_CACHE_DIR="$RUN/cache/pip" PYTHONUSERBASE="$RUN/pyuser" \
    RCLONE_CONFIG="$RUN/config/rclone.conf" RCLONE_CACHE_DIR="$RUN/cache/rclone" MPLCONFIGDIR="$RUN/cache/mpl"
mkdir -p "$HOME" "$XDG_CACHE_HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME" "$XDG_RUNTIME_DIR" "$PIXI_HOME"
chmod 700 "$XDG_RUNTIME_DIR"

# What mongod and SearXNG are given: these and nothing else (never NOVA_SECRET, ANTHROPIC_API_KEY or a database address).
CLEAN_ENV=(PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" XDG_CACHE_HOME="$XDG_CACHE_HOME" XDG_CONFIG_HOME="$XDG_CONFIG_HOME"
    XDG_DATA_HOME="$XDG_DATA_HOME" XDG_STATE_HOME="$XDG_STATE_HOME" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR"
    PYTHONUSERBASE="$PYTHONUSERBASE" MPLCONFIGDIR="$MPLCONFIGDIR" PIP_CACHE_DIR="$PIP_CACHE_DIR"
    PYTHONDONTWRITEBYTECODE="${PYTHONDONTWRITEBYTECODE:-1}" PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}")
for _v in LANG LC_ALL TZ; do [ -n "${!_v:-}" ] && CLEAN_ENV+=("$_v=${!_v}"); done
# SearXNG also reaches the web: a proxy and certificate settings, if the pod has them
NET_ENV=()
for _v in HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY http_proxy https_proxy no_proxy all_proxy SSL_CERT_FILE SSL_CERT_DIR REQUESTS_CA_BUNDLE; do
    [ -n "${!_v:-}" ] && NET_ENV+=("$_v=${!_v}")
done
unset _v

MONGO_PID="" SEARX_PID="" COOL_PID="" NOVA_PID="" CHECK_PID=""

stop_one() {  # stop_one <pid> <name>: ask, wait up to 30 s, then insist
    local pid="$1" name="$2" n=0
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 0
    kill -TERM "$pid" 2>/dev/null
    while kill -0 "$pid" 2>/dev/null && [ "$n" -lt 300 ]; do sleep 0.1; n=$((n + 1)); done
    if kill -0 "$pid" 2>/dev/null; then kill -KILL "$pid" 2>/dev/null; say "$name did not stop in 30 s: killed"; fi
    wait "$pid" 2>/dev/null
    say "$name stopped"
}

shutdown() {  # Nova first, then Collabora, then SearXNG, then mongod
    trap '' TERM INT
    say "stopping"
    stop_one "$CHECK_PID" selfcheck   # before Nova, and before mongod
    stop_one "$NOVA_PID" nova
    stop_one "$COOL_PID" coolwsd
    stop_one "$SEARX_PID" searxng
    stop_one "$MONGO_PID" mongod
}
on_signal() { shutdown; exit 0; }
trap on_signal TERM INT

fail() { say "$*"; shutdown; exit 1; }

# ------------------------------------------------------------------------------------------- 1. mongod
if [ -z "${NOVA_DATABASE:-}" ]; then
    DATA="$SCRATCH/mongo"
    mkdir -p "$DATA"
    KEYFILE="$RUN/mongo.key"
    ( umask 377; python -c "import base64, os; print(base64.b64encode(os.urandom(512)).decode())" > "$KEYFILE" ) || fail "no keyfile"
    chmod 0400 "$KEYFILE"
    say "starting mongod on 127.0.0.1:$MONGO_PORT (data in $DATA)"
    env -i "${CLEAN_ENV[@]}" mongod --replSet rs0 --bind_ip 127.0.0.1 --port "$MONGO_PORT" --dbpath "$DATA" --keyFile "$KEYFILE" \
        --auth --nounixsocket --wiredTigerCacheSizeGB 0.25 --oplogSize 128 --quiet &
    MONGO_PID=$!
    # the helper initiates the set and makes the users; its output is captured here and never shown
    EXPORTS="$(NOVA_MONGO_PORT="$MONGO_PORT" python /app/scripts/tapas_mongo_setup.py)" \
        || fail "the replica set could not be set up"
    eval "$EXPORTS"
    unset EXPORTS
    export NOVA_DATABASE
    [ -n "${NOVA_ANCHORS:-}" ] && export NOVA_ANCHORS
    say "mongod is a replica set with its users"
else
    say "NOVA_DATABASE is set: no mongod here"
fi
# The backup user's address is not for the server (nothing in it uses it yet): it is kept in a 0600 file in the run folder,
# $RUN/backup-database, for a backup job to read, and is not in the environment of Nova, SearXNG or anything else here.
if [ -n "${NOVA_BACKUP_DATABASE:-}" ]; then
    ( umask 077; printf '%s\n' "$NOVA_BACKUP_DATABASE" > "$RUN/backup-database" ) || fail "no backup address file"
    unset NOVA_BACKUP_DATABASE
fi

# ----------------------------------------------------------------------------------------- 2. SearXNG
SX="$RUN/searxng"
mkdir -p "$SX"
cat > "$SX/settings.yml" <<YML
use_default_settings: true
general:
  debug: false
  instance_name: "Nova search"
  contact_url: "https://github.com/openteams-ai/nova"
search:
  formats: [html, json]
server:
  bind_address: "127.0.0.1"
  port: $SEARX_PORT
  limiter: false
  image_proxy: false
engines:
  # a server's address gets a CAPTCHA from the first at every search, and time-outs from the second
  - {name: duckduckgo, disabled: true}
  - {name: wikidata, disabled: true}
  # a second engine for the web, for when Google refuses
  - {name: yahoo, disabled: false}
  # papers, in every search: their low weight puts them after the web's pages, and first when no web engine answers
  - {name: arxiv, categories: [general, science], weight: 0.3}
  - {name: openalex, disabled: false, categories: [general, science], weight: 0.3}
  # papers too, but slow: only when a search asks for papers ("!science" before its words)
  - {name: crossref, disabled: false, timeout: 5.0}
YML
say "starting SearXNG on 127.0.0.1:$SEARX_PORT"
SEARXNG_SECRET="$(python -c "import secrets; print(secrets.token_hex(32))")"
env -i "${CLEAN_ENV[@]}" "${NET_ENV[@]}" SEARXNG_SECRET="$SEARXNG_SECRET" SEARXNG_SETTINGS_PATH="$SX/settings.yml" \
    PYTHONPATH=/opt/searxng/src "${NOVA_SEARXNG_PYTHON:-/opt/searxng/.pixi/envs/searxng/bin/python}" -m searx.webapp &
SEARX_PID=$!
unset SEARXNG_SECRET
export NOVA_SEARCH_URL="${NOVA_SEARCH_URL:-http://127.0.0.1:$SEARX_PORT}"

# ------------------------------------------------------------------------------------------- 2b. Collabora
# coolwsd on 127.0.0.1 only, with no capabilities: its documents are kept apart by Landlock and seccomp (security.
# capabilities=false). Its service root is the app's prefix and /cool, so every address it gives the browser is one Nova
# passes through (connectors/collabora/lib/coolpass.py). It takes WOPI from Nova at 127.0.0.1:$PORT only. It is started here and waited for
# just before Nova starts (cool_wait), so Nova's first look at its discovery finds it. Nothing here may stop the pod: a
# Collabora that cannot start is logged (cool_off) and Nova goes on without it. The self-check says so too (NOVA_COLLABORA_OFF).
COOL_PORT=9982 COOL_ROOT=""

cool_off() {  # cool_off <why>: Nova starts without Collabora's viewer
    say "Collabora is off: $*"
    export NOVA_COLLABORA_OFF="$*"
    if [ -n "$COOL_PID" ]; then stop_one "$COOL_PID" coolwsd; COOL_PID=""; fi
    unset NOVA_COLLABORA_LOCAL NOVA_COLLABORA_URL NOVA_COLLABORA_DISCOVERY_URL NOVA_COLLABORA_CONVERT_URL NOVA_WOPI_BASE
}

start_collabora() {
    command -v coolwsd >/dev/null 2>&1 || return 0   # an image built with NOVA_COLLABORA=0
    if [ "${NOVA_COLLABORA_IN_POD:-1}" != "1" ]; then
        say "Collabora is switched off (NOVA_COLLABORA_IN_POD=${NOVA_COLLABORA_IN_POD:-})"
        return 0
    fi
    [ -n "${NOVA_PUBLIC_URL:-}" ] || { cool_off "NOVA_PUBLIC_URL is not set (its path is coolwsd's service root)"; return 0; }
    local CW=/tmp/nova-cool TERMINATION=false PREFIX
    PREFIX="$(python -c "import sys, urllib.parse; print(urllib.parse.urlsplit(sys.argv[1]).path.rstrip('/'))" "$NOVA_PUBLIC_URL")" \
        || { cool_off "NOVA_PUBLIC_URL could not be read"; return 0; }
    COOL_ROOT="$PREFIX/cool"
    rm -rf "$CW"; mkdir -p "$CW/child-roots" "$CW/cache" || { cool_off "no folder under /tmp for it"; return 0; }
    ( umask 077; openssl genrsa -traditional -out "$CW/proof_key" 2048 2>/dev/null ) \
        || { cool_off "no proof key could be made"; return 0; }
    python /app/scripts/tapas_cool_setup.py /etc/coolwsd/coolwsd.xml "$CW/coolwsd.xml" "http://127.0.0.1:$PORT" \
        || { cool_off "its configuration could not be written"; return 0; }
    case "$NOVA_PUBLIC_URL" in https:*) TERMINATION=true ;; esac
    say "starting coolwsd on 127.0.0.1:$COOL_PORT (service root $COOL_ROOT)"
    env -i "${CLEAN_ENV[@]}" coolwsd --config-file="$CW/coolwsd.xml" --port="$COOL_PORT" \
        --o:sys_template_path=/opt/cool/systemplate --o:child_root_path="$CW/child-roots" \
        --o:file_server_root_path=/usr/share/coolwsd --o:cache_files.path="$CW/cache" \
        --o:ssl.enable=false --o:ssl.termination="$TERMINATION" --o:net.proto=IPv4 --o:net.listen=loopback \
        --o:net.service_root="$COOL_ROOT" --o:security.capabilities=false --o:mount_namespaces=false \
        --o:mount_jail_tree=false --o:home_mode.enable=true \
        --o:admin_console.enable=false --o:fetch_update_check=0 \
        --o:num_prespawn_children=1 --o:logging.level=warning --o:logging.level_startup=warning --o:logging.color=false &
    COOL_PID=$!
}

cool_wait() {  # until coolwsd's discovery answers (at most about 90 s), then Nova is told where Collabora is
    [ -n "$COOL_PID" ] || return 0
    local n=0
    until python - "$COOL_PORT" "$COOL_ROOT/hosting/discovery" <<'PY' 2>/dev/null
import http.client, sys
c = http.client.HTTPConnection("127.0.0.1", int(sys.argv[1]), timeout=2)
c.request("GET", sys.argv[2])
sys.exit(0 if c.getresponse().status == 200 else 1)
PY
    do
        kill -0 "$COOL_PID" 2>/dev/null || { cool_off "coolwsd ended before it answered (see its lines above)"; return 0; }
        n=$((n + 1))
        [ "$n" -lt 90 ] || { cool_off "coolwsd did not answer in 90 s"; return 0; }
        sleep 1
    done
    say "coolwsd answers"
    export NOVA_COLLABORA_LOCAL="127.0.0.1:$COOL_PORT" NOVA_COLLABORA_URL="${NOVA_PUBLIC_URL%/}/cool" \
        NOVA_COLLABORA_DISCOVERY_URL="http://127.0.0.1:$COOL_PORT$COOL_ROOT" \
        NOVA_COLLABORA_CONVERT_URL="http://127.0.0.1:$COOL_PORT$COOL_ROOT" NOVA_WOPI_BASE="http://127.0.0.1:$PORT"
}

start_collabora

# ----------------------------------------------------------------------------------------------- 3. seed
# An empty database is seeded in place of `nova init`; one that holds anything is left alone and started as always. Any
# other outcome stops the start: Nova never serves half a seed.
SEEDED=""
if [ -n "${NOVA_SEED:-}" ]; then
    python "$SCRIPTS/tapas_seed.py" "$SCRATCH/seed" "$TAPAS_HOME"
    case $? in
        0) SEEDED=1 ;;
        10) ;;
        *) fail "the seed was not loaded: Nova does not start" ;;
    esac
fi

# ------------------------------------------------------------------------------------------ 4. nova init
if [ -n "$SEEDED" ]; then
    :   # the seed is the organization
elif [ -n "${NOVA_OVERLAY:-}" ]; then
    # an empty database gets the overlay's definitions and nothing else: no people (they come from Tapas: NOVA_TAPAS_OWNER is
    # the first owner) and no records
    say "nova init --if-new --overlay $NOVA_OVERLAY"
    nova init --if-new --overlay "$NOVA_OVERLAY" > "$RUN/init.out" 2>&1
    INIT_CODE=$?
    cat "$RUN/init.out"
    [ "$INIT_CODE" -eq 0 ] || fail "nova init failed"
else
    say "NOVA_OVERLAY is not set: no organization is set up here"
fi

# ----------------------------------------------------------------------------- 5. Nova, last, and 6. selfcheck
cool_wait
say "starting nova on 0.0.0.0:$PORT"
nova serve --host 0.0.0.0 --port "$PORT" --agents &
NOVA_PID=$!

(   # once Nova answers, the self-check; the app is already counted ready by its port taking connections
    for _ in $(seq 1 300); do
        if python - "$PORT" <<'PY' 2>/dev/null
import socket, sys
socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=1).close()
PY
        then exec nova selfcheck --port "$PORT"; fi   # exec: CHECK_PID is the self-check itself
        sleep 0.5
    done
    exit 1
) &
CHECK_PID=$!

# ------------------------------------------------------------------------------------------- 7. until a stop
# if Nova, SearXNG or mongod ends by itself, the rest are stopped in order and the start fails. coolwsd ending is not
# that: Nova goes on without it (its viewer then fails, and the self-check says so at its next run).
PIDS=("$NOVA_PID" "$SEARX_PID")
[ -n "$MONGO_PID" ] && PIDS+=("$MONGO_PID")
[ -n "$COOL_PID" ] && PIDS+=("$COOL_PID")
while :; do
    ENDED=""
    wait -n -p ENDED "${PIDS[@]}"
    CODE=$?
    if [ -n "$COOL_PID" ] && [ "$ENDED" = "$COOL_PID" ]; then
        say "coolwsd ended (exit $CODE): Nova goes on without Collabora's viewer"
        COOL_PID=""
        KEEP=()
        for p in "${PIDS[@]}"; do [ "$p" = "$ENDED" ] || KEEP+=("$p"); done
        PIDS=("${KEEP[@]}")
        continue
    fi
    break
done
say "a process ended (exit $CODE): stopping the rest"
shutdown
exit "$((CODE == 0 ? 1 : CODE))"
