#!/bin/sh
# Start the MongoDB the tests use: a one-node replica set (transactions need one) on 127.0.0.1:27118.
# Then: NOVA_TEST_DATABASE is optional; the tests default to this address.
set -eu
NAME=${NOVA_TEST_MONGO:-nova-test-mongo}
PORT=${NOVA_TEST_MONGO_PORT:-27118}   # "auto": a free port docker picks (printed last)
# Data lives on disk (an anonymous volume, removed with the container), not on a tmpfs: tmpfs pages can only be
# swapped, while disk pages are page cache the kernel drops at once when memory is short.
# NOVA_TEST_MONGO_IMAGE: where the image comes from (CI pulls a mirror of Docker Hub's, which needs no sign-in)
IMAGE=${NOVA_TEST_MONGO_IMAGE:-mongo:7.0}
CACHE=${NOVA_TEST_MONGO_CACHE_GB:-0.25}   # a test server holds little: keep its cache small, so many can run at once
if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  docker rm -f -v "$NAME" >/dev/null 2>&1 || true
  # every test makes its own database (dozens of collections and index files): raise the open-file limit,
  # and keep the data in memory, since it is thrown away
  bind="127.0.0.1:$PORT:27017"; [ "$PORT" = auto ] && bind="127.0.0.1::27017"
  # NOVA_TEST_MONGO_TMPFS=1: the data in memory instead. Commits then wait on no disk (under WSL the disk is what keeps
  # the shards idle), at the cost of memory the kernel cannot drop. Applies when the container is (re)created.
  mem=""; [ -n "${NOVA_TEST_MONGO_TMPFS:-}" ] && mem="--tmpfs /data/db"
  # The container's memory is capped (NOVA_TEST_MONGO_MEMORY, default 3g; "0" for no cap), so a server that grew (the
  # oplog and cache of hundreds of leftover databases once held 5 GB) cannot push the machine into swap. With the
  # data on a tmpfs the cap would count the data too, so then no cap unless NOVA_TEST_MONGO_MEMORY is set.
  limit=${NOVA_TEST_MONGO_MEMORY:-}
  [ -z "$limit" ] && [ -z "${NOVA_TEST_MONGO_TMPFS:-}" ] && limit=3g
  [ -n "$limit" ] && [ "$limit" != 0 ] && mem="$mem --memory $limit --memory-swap $limit"
  # localLogicalSessionTimeoutMinutes: the server drops a session idle this long on the wall clock, while pymongo
  # judges a pooled session's age with a monotonic clock that stands still while the machine is suspended. After a
  # long suspend the server had reaped sessions the client still reused (error 11601 "operation was interrupted").
  # A day outlasts any suspend.
  # --oplogSize 1024 (MB): the default is 5% of the disk, and the oplog of a server that creates and drops thousands of
  # test databases filled to about 12 GB. It sets the size when the replica set is first initiated (a new container).
  # shellcheck disable=SC2086
  docker run -d --name "$NAME" -p "$bind" --ulimit nofile=1048576:1048576 --rm $mem \
    "$IMAGE" --replSet rs0 --bind_ip_all --wiredTigerCacheSizeGB "$CACHE" --oplogSize "${NOVA_TEST_MONGO_OPLOG_MB:-1024}" \
    --setParameter localLogicalSessionTimeoutMinutes=1440 >/dev/null
fi
PORT=$(docker port "$NAME" 27017/tcp | head -n 1 | sed 's/.*://')
PY=$(dirname "$0")/../.venv/bin/python
if [ -x "$PY" ]; then
  # from the host, every 0.1 s (a mongosh in the container costs a second each time): up, initiated, and primary
  "$PY" - "$PORT" <<'PYEOF' || { echo "MongoDB did not start" >&2; exit 1; }
import sys, time
import pymongo
c = pymongo.MongoClient(f"mongodb://127.0.0.1:{sys.argv[1]}/?directConnection=true", serverSelectionTimeoutMS=500)
end = time.time() + 60
while time.time() < end:
    try:
        hello = c.admin.command("hello")
        if hello.get("isWritablePrimary"):
            sys.exit(0)
        if not hello.get("setName"):
            c.admin.command("replSetInitiate", {"_id": "rs0", "members": [{"_id": 0, "host": "localhost:27017"}]})
    except pymongo.errors.PyMongoError:
        pass
    time.sleep(0.1)
sys.exit(1)
PYEOF
else
  i=0
  until docker exec "$NAME" mongosh --quiet --eval 'db.adminCommand("ping").ok' >/dev/null 2>&1; do
    i=$((i + 1)); [ "$i" -gt 60 ] && { echo "MongoDB did not start" >&2; exit 1; }; sleep 1
  done
  docker exec "$NAME" mongosh --quiet --eval \
    "try { rs.status().ok } catch (e) { rs.initiate({_id: 'rs0', members: [{_id: 0, host: 'localhost:27017'}]}).ok }" >/dev/null
fi
echo "MongoDB replica set rs0 on 127.0.0.1:$PORT"
