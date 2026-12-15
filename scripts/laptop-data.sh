#!/usr/bin/env bash
# The laptop's data services for Nova on the local Tapas twin: MongoDB (replica set, auth on) and an S3-compatible
# server for the backups bucket. They stand in for what the AWS build-out will provide, so moving there is a change of
# URLs and keys (docs/tapas-laptop.md). The data is test data only.
#
#   scripts/laptop-data.sh up       start both (made on first use), make the users, write the env files, and join
#                                   the twin's k3s container to their network when it runs
#   scripts/laptop-data.sh down     stop both; the data stays
#   scripts/laptop-data.sh status   what runs, and whether each answers with its key
#   scripts/laptop-data.sh attach   join the twin's k3s container to the data network (tapas-twin.sh does this too)
#   scripts/laptop-data.sh reset-db --yes   drop the app's database and its anchors (test data), users stay
#   scripts/laptop-data.sh db [<name>]   name the database the laptop's Nova uses (`nova` until named; anchors
#                                   in <name>_anchors), then rewrite the env files; an empty one gets an empty organization
#                                   (the overlay's definitions, no people) at the app's next start. Nothing is dropped: the users keep their rights on the earlier ones
#   scripts/laptop-data.sh addrs    the two private addresses pods reach (one per line)
#
# Containers: nova-laptop-mongo (127.0.0.1:27200) and nova-laptop-s3 (127.0.0.1:27201), on the Docker network
# nova-laptop with fixed addresses, so the addresses survive any restart. Nothing secret is printed.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY=${NOVA_PY:-$here/../.venv/bin/python}
[ -x "$PY" ] || PY=$HOME/source/practice-hub/.venv/bin/python

DATA=${NOVA_LAPTOP_DATA:-$HOME/.local/share/nova/laptop}
CONF=${NOVA_LAPTOP_CONF:-$HOME/.config/nova/laptop}
NET=${NOVA_LAPTOP_NET:-nova-laptop}
SUBNET=${NOVA_LAPTOP_SUBNET:-172.29.77.0/24}
prefix=${SUBNET%.*}
MONGO_IP=${NOVA_LAPTOP_MONGO_IP:-$prefix.10}
S3_IP=${NOVA_LAPTOP_S3_IP:-$prefix.11}
K3S_IP=${NOVA_LAPTOP_K3S_IP:-$prefix.2}
MONGO_PORT=${NOVA_LAPTOP_MONGO_PORT:-27200}
S3_PORT=${NOVA_LAPTOP_S3_PORT:-27201}
MONGO_IMAGE=mongo:7.0
S3_IMAGE=rclone/rclone:1.69.1
BUCKET=nova-backups
REGION=us-east-2
TWIN_PROJECT=${JAVO_KIND_NAME:-javo-tapas-twin}

rand() { openssl rand -hex 24; }
# secret_file <name>: a 0600 file with a generated value, made once.
secret_file() {
  local f=$CONF/$1
  if [ ! -s "$f" ]; then (umask 077; rand >"$f"); fi
  chmod 600 "$f"
}
running() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; }

prepare() {
  mkdir -p "$DATA/mongo" "$DATA/s3/$BUCKET"
  (umask 077; mkdir -p "$CONF")
  chmod 700 "$CONF"
  for n in mongo-root mongo-nova mongo-anchors mongo-backup s3-key-id s3-secret; do secret_file "$n.secret"; done
  if [ ! -s "$CONF/mongo.keyfile" ]; then (umask 077; openssl rand -base64 756 | tr -d '\n' >"$CONF/mongo.keyfile"); fi
  chmod 400 "$CONF/mongo.keyfile"
  docker network inspect "$NET" >/dev/null 2>&1 ||
    docker network create --driver bridge --subnet "$SUBNET" --gateway "$prefix.1" "$NET" >/dev/null
}

start_mongo() {
  if ! docker inspect nova-laptop-mongo >/dev/null 2>&1; then
    # Runs as the laptop user, so the keyfile (400, owned by that user) is readable and the data stays the user's own.
    docker run -d --name nova-laptop-mongo --restart unless-stopped \
      --network "$NET" --ip "$MONGO_IP" -p "127.0.0.1:$MONGO_PORT:27017" \
      --user "$(id -u):$(id -g)" --ulimit nofile=64000:64000 \
      -v "$DATA/mongo:/data/db" -v "$CONF/mongo.keyfile:/etc/mongo/keyfile:ro" \
      "$MONGO_IMAGE" --replSet rs0 --keyFile /etc/mongo/keyfile --auth --bind_ip_all \
      --wiredTigerCacheSizeGB 1 >/dev/null
  else
    running nova-laptop-mongo || docker start nova-laptop-mongo >/dev/null
  fi
  local i
  for i in $(seq 1 60); do
    docker exec nova-laptop-mongo mongosh --quiet --eval 'db.adminCommand("ping").ok' >/dev/null 2>&1 && break
    [ "$i" -lt 60 ] || { echo "mongo did not start; see: docker logs nova-laptop-mongo" >&2; exit 1; }
    sleep 1
  done
  # The replica set, once. The member's host is its fixed address on the data network.
  docker exec nova-laptop-mongo mongosh --quiet --eval "
    if (!db.hello().setName) { rs.initiate({_id: 'rs0', members: [{_id: 0, host: '$MONGO_IP:27017'}]}); }" >/dev/null
  for i in $(seq 1 60); do
    [ "$(docker exec nova-laptop-mongo mongosh --quiet --eval 'db.hello().isWritablePrimary')" = true ] && break
    [ "$i" -lt 60 ] || { echo "mongo has no primary" >&2; exit 1; }
    sleep 1
  done
  # The root user, once, through the localhost exception (only inside the container; the password is passed by
  # environment, never on a command line).
  if ! "$PY" "$here/laptop-mongo-users.py" check "$CONF" "127.0.0.1:$MONGO_PORT" 2>/dev/null; then
    ROOT_PW=$(cat "$CONF/mongo-root.secret") docker exec -e ROOT_PW nova-laptop-mongo mongosh --quiet --eval "
      db.getSiblingDB('admin').createUser({user: 'root', pwd: process.env.ROOT_PW, roles: ['root']})" >/dev/null
  fi
  "$PY" "$here/laptop-mongo-users.py" users "$CONF" "127.0.0.1:$MONGO_PORT"
}

start_s3() {
  if ! docker inspect nova-laptop-s3 >/dev/null 2>&1; then
    # rclone's own server, the tool Nova's backups use. The key pair goes in by environment file.
    local envf; envf=$(umask 077; mktemp)
    printf 'RCLONE_AUTH_KEY=%s,%s\n' "$(cat "$CONF/s3-key-id.secret")" "$(cat "$CONF/s3-secret.secret")" >"$envf"
    docker run -d --name nova-laptop-s3 --restart unless-stopped \
      --network "$NET" --ip "$S3_IP" -p "127.0.0.1:$S3_PORT:9000" \
      --user "$(id -u):$(id -g)" --env-file "$envf" -v "$DATA/s3:/data" \
      "$S3_IMAGE" serve s3 /data --addr :9000 --no-cleanup >/dev/null
    rm -f "$envf"
  else
    running nova-laptop-s3 || docker start nova-laptop-s3 >/dev/null
  fi
}

# s3_code <host:port> [path]: the HTTP status of a signed request with the key.
s3_code() {
  printf 'user = "%s:%s"\n' "$(cat "$CONF/s3-key-id.secret")" "$(cat "$CONF/s3-secret.secret")" |
    curl -s -o /dev/null -w '%{http_code}' -K - --aws-sigv4 "aws:amz:$REGION:s3" "http://$1/${2:-$BUCKET/}" || true
}

write_env() {
  local db adb
  read -r db adb < <("$PY" "$here/laptop-mongo-users.py" names "$CONF" -)
  mkenv() { # file mongo-host s3-endpoint
    (umask 077; {
      echo "# Written by scripts/laptop-data.sh: secrets, mode 0600. Never commit or print."
      printf 'NOVA_DATABASE=mongodb://nova:%s@%s/%s?authSource=admin&replicaSet=rs0&directConnection=true\n' "$(cat "$CONF/mongo-nova.secret")" "$2" "$db"
      printf 'NOVA_ANCHORS=mongodb://nova_anchors:%s@%s/%s?authSource=admin&replicaSet=rs0&directConnection=true\n' "$(cat "$CONF/mongo-anchors.secret")" "$2" "$adb"
      printf 'NOVA_BACKUP_DATABASE=mongodb://nova_backup:%s@%s/%s?authSource=admin&replicaSet=rs0&directConnection=true\n' "$(cat "$CONF/mongo-backup.secret")" "$2" "$db"
      echo "NOVA_BACKUP_S3_ENDPOINT=$3"
      echo "NOVA_BACKUP_S3_BUCKET=$BUCKET"
      echo "NOVA_BACKUP_S3_REGION=$REGION"
      echo "NOVA_BACKUP_S3_PATH_STYLE=1"
      echo "NOVA_BACKUP_S3_KEY_ID=$(cat "$CONF/s3-key-id.secret")"
      echo "NOVA_BACKUP_S3_SECRET=$(cat "$CONF/s3-secret.secret")"
      [ "$4" != cli ] || printf 'NOVA_LAPTOP_MONGO_ROOT=mongodb://root:%s@%s/?authSource=admin&replicaSet=rs0&directConnection=true\n' "$(cat "$CONF/mongo-root.secret")" "$2"
    } >"$1.new")
    chmod 600 "$1.new"; mv "$1.new" "$1"
  }
  mkenv "$CONF/pod.env" "$MONGO_IP:27017" "http://$S3_IP:9000" pod
  mkenv "$CONF/cli.env" "127.0.0.1:$MONGO_PORT" "http://127.0.0.1:$S3_PORT" cli
}

twin_k3s() {
  docker ps -q --filter "label=com.docker.compose.project=$TWIN_PROJECT" --filter label=com.docker.compose.service=k3s | head -n 1
}

attach() {
  local c; c=$(twin_k3s)
  if [ -z "$c" ]; then echo "the twin's k3s container is not running ($TWIN_PROJECT); nothing to attach" >&2; return 0; fi
  if [ -z "$(docker inspect -f "{{with index .NetworkSettings.Networks \"$NET\"}}{{.IPAddress}}{{end}}" "$c")" ]; then
    docker network connect --ip "$K3S_IP" "$NET" "$c"
  fi
  echo "twin k3s joined to $NET at $K3S_IP"
}

status() {
  local s
  for n in nova-laptop-mongo nova-laptop-s3; do
    if running "$n"; then s=running; else s=stopped; fi
    echo "$n: $s"
  done
  if running nova-laptop-mongo; then
    if "$PY" "$here/laptop-mongo-users.py" verify "$CONF" "127.0.0.1:$MONGO_PORT"; then :; else echo "mongo: users do not check out"; fi
  fi
  if running nova-laptop-s3; then
    echo "s3: signed request to the bucket: $(s3_code "127.0.0.1:$S3_PORT")"
    echo "s3: unsigned request: $(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$S3_PORT/$BUCKET/" || true)"
  fi
  echo "addresses for pods: mongo $MONGO_IP:27017, s3 $S3_IP:9000 (network $NET, subnet $SUBNET)"
  local c; c=$(twin_k3s)
  if [ -n "$c" ] && [ -n "$(docker inspect -f "{{with index .NetworkSettings.Networks \"$NET\"}}{{.IPAddress}}{{end}}" "$c")" ]; then
    echo "twin k3s: joined to $NET"
  else
    echo "twin k3s: not joined (run attach)"
  fi
  echo "env files: $CONF/pod.env, $CONF/cli.env"
}

case "${1:-}" in
  up)
    prepare; start_mongo; start_s3
    for i in $(seq 1 30); do [ "$(s3_code "127.0.0.1:$S3_PORT")" = 200 ] && break; sleep 1; done
    write_env; attach; status ;;
  down)
    docker stop nova-laptop-s3 nova-laptop-mongo >/dev/null 2>&1 || true
    echo "stopped; data kept in $DATA" ;;
  status) status ;;
  attach) attach ;;
  db)
    if [ -z "${2:-}" ]; then "$PY" "$here/laptop-mongo-users.py" names "$CONF" -; exit 0; fi
    [[ "$2" =~ ^[a-z][a-z0-9_]{0,40}$ ]] && [[ "$2" != *_anchors ]] || { echo "a database name is lower-case letters, digits and _ (not ending in _anchors)" >&2; exit 2; }
    running nova-laptop-mongo || { echo "mongo is not running (run: $0 up)" >&2; exit 1; }
    (umask 077; echo "$2" >"$CONF/database.new"; mv "$CONF/database.new" "$CONF/database"; echo "$2" >>"$CONF/databases")
    "$PY" "$here/laptop-mongo-users.py" users "$CONF" "127.0.0.1:$MONGO_PORT"
    write_env
    if "$PY" "$here/laptop-mongo-users.py" exists "$CONF" "127.0.0.1:$MONGO_PORT" "$2"; then
      echo "database: $2 (it holds data already, and is used as it is)"
    else
      echo "database: $2 (empty: the app's next start sets the organization up there)"
    fi
    echo "now move the app to it: scripts/tapas-local.sh up nova --replace-secrets" ;;
  reset-db)
    [ "${2:-}" = --yes ] || { echo "this drops the laptop's database ($("$PY" "$here/laptop-mongo-users.py" names "$CONF" -)) and its data; run: $0 reset-db --yes" >&2; exit 2; }
    running nova-laptop-mongo || { echo "mongo is not running" >&2; exit 1; }
    "$PY" "$here/laptop-mongo-users.py" reset "$CONF" "127.0.0.1:$MONGO_PORT"
    echo "now restart the app: scripts/tapas-local.sh restart nova (its start sets the organization up again, empty)" ;;
  addrs) echo "$MONGO_IP"; echo "$S3_IP" ;;
  *) echo "usage: $0 up|down|status|attach|db [<name>]|reset-db|addrs" >&2; exit 2 ;;
esac
