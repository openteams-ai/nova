#!/bin/sh
# Run the suite in N shards at once. Usage: scripts/test-parallel.sh [N|auto] [pytest arguments, e.g. tests/test_web.py]
# As with pytest itself, these are the unit tests, on the stand-in for MongoDB in memory (tests/standin): no server is
# started and none is needed. With --integration among the arguments they are both kinds, on a real MongoDB in docker.
# auto (the default): one shard per core, fewer if memory allows less, at most 24. Memory: MemAvailable minus a reserve
# (NOVA_TEST_RESERVE_MB, default 4096), divided by what a shard takes (about 400 MB, 700 MB with --integration) and by the
# runs holding a slot (as the cores are), so two runs at once do not both count the same free memory. Another run's shards
# already hold part of MemAvailable's loss, so the share is a ceiling, not a promise.
# With --integration the shards (and every other such run on the machine) share one MongoDB, nova-test-mongo-shared; every
# test process has databases of its own inside it. At the start of a run, when no other run holds a slot, it drops
# databases no current code makes (ph_*, nova_<12 hex>: leftovers of older code), and, always, those of dead pids
# (pht<pid>_*); nova_test_seed_* and a live pid's are never dropped.
# The hubs the tests start from (an organization installed, its test data loaded...) are built once and kept as files, shared
# by the shards and, by default, by later runs: ${XDG_CACHE_HOME:-$HOME/.cache}/nova/test-hubs, files older than two
# days removed at the start of each run. A file's name carries a fingerprint (a hash of nova/, modules/, overlays/,
# connectors/, base/, tests/packs/, the tests' helper files, pyproject.toml and the lock files, the Python version, the
# test file that defines the hub, and today's date in UTC, in the machine's zone and in each zone a pack names), so a
# hub built from other code or on another day is not used: it is built again beside the old one. Runs at the same time
# may share the directory (each file is behind a lock).
# NOVA_SNAPSHOTS_FRESH=1: build every hub anew in a directory of this run's own, deleted when it ends (as CI does).
# A full run (no pytest arguments, or only --integration and --critical, the run before a merge) goes to the end: no -x, every shard finishes, every FAILED/ERROR
# line is listed, and the exit code is 1 if any shard failed.
# A targeted run (pytest arguments, e.g. a test file or -k) stops at the first failure: each shard runs pytest with -x, and as
# soon as any shard fails (an exit code other than 0 or 5) the other shards of this run, and their child processes, are
# stopped (pytest gets TERM and tears its fixtures down, up to 15 s, then what is left is killed), the failing shard's
# FAILED/ERROR lines and failure text are printed, and the exit code is 1. The shared MongoDB is left running.
# NOVA_TEST_ALL=1 (or true): a targeted run also goes to the end, without -x.
# NOVA_TEST_FAST=1 (or true): a full run stops at the first failure, as a targeted run does.
set -u
# both kinds of test, and a full run: nothing is given but a shard count, --integration and --critical
both=""; full=1
for a in "$@"; do case $a in --integration) both=1 ;; --critical) ;; auto|[0-9]|[0-9][0-9]) ;; *) full="" ;; esac; done
# run to the end: a full run unless NOVA_TEST_FAST=1 (or true); a targeted run only with NOVA_TEST_ALL=1 (or true). 0,
# empty or anything else changes nothing.
all=""; [ -n "$full" ] && all=1
case "${NOVA_TEST_FAST:-}" in 1|true) [ -n "$full" ] && all="" ;; esac
case "${NOVA_TEST_ALL:-}" in 1|true) all=1 ;; esac
# Several runs at a time share the machine (at most half the cores' worth of slots): more queue here instead of
# starving each other, and each run takes at most its share of cores and of free memory. A run holds its slot's lock on fd 9, which pytest and docker inherit until the run ends.
# A run's share of the cores is the cores over the runs holding a slot right now (itself included), so a run alone gets
# the whole machine and one beside another gets half. Runs that start later get a smaller share; runs already going keep theirs.
# NOVA_TEST_SLOTS set: a fixed share instead, the cores over that number.
lock="${XDG_RUNTIME_DIR:-/tmp}/nova-tests.lock"
slots=${NOVA_TEST_SLOTS:-$(( $(nproc) / 2 ))}; [ "$slots" -lt 1 ] && slots=1
if [ -z "${NOVA_TEST_LOCKED:-}" ]; then
  said=""
  while :; do
    # any free slot of the machine's (half the cores): NOVA_TEST_SLOTS sets a run's share of the cores, not which
    # slots it may take, so a whole-machine run never waits on a small one holding the first
    for k in $(seq 1 "$(( $(nproc) / 2 > 1 ? $(nproc) / 2 : 1 ))"); do
      f=$lock; [ "$k" -gt 1 ] && f=$lock.$k
      exec 9>"$f"
      if flock -n 9; then NOVA_TEST_LOCKED=1 exec "$0" "$@"; fi
      exec 9>&-
    done
    [ -z "$said" ] && echo "waiting for a free test slot on this machine" >&2 && said=1
    sleep 3
  done
fi
# the first argument is the number of shards only when it is one (or auto): a test file there is pytest's, not
# taken as a count that runs nothing and exits 0
N=auto
case "${1:-}" in auto|[0-9]|[0-9][0-9]) N=$1; shift ;; esac
# memory a run leaves to the rest of the machine, and what one shard takes
reserve=${NOVA_TEST_RESERVE_MB:-4096}; shardmb=400; [ -n "$both" ] && shardmb=700
# The runs holding a slot now (this run included): a held slot is one whose lock cannot be taken through fd 8 (this
# run's own, held on fd 9, counts as held); a lock taken is released at once.
held=0
for k in $(seq 1 "$(( $(nproc) / 2 > 1 ? $(nproc) / 2 : 1 ))"); do
  f=$lock; [ "$k" -gt 1 ] && f=$lock.$k
  exec 8>"$f"
  flock -n 8 || held=$((held + 1))
  exec 8>&-
done
[ "$held" -lt 1 ] && held=1
# This run's share of the cores: the cores over the runs holding a slot (or over NOVA_TEST_SLOTS when set), and of
# memory: what is available beyond the reserve, over the same runs and what a shard takes.
if [ -n "${NOVA_TEST_SLOTS:-}" ]; then share=$(( $(nproc) / slots )); else share=$(( $(nproc) / held )); fi
mem=$(awk -v r="$reserve" -v h="$held" -v m="$shardmb" '/MemAvailable/ {v = int(($2 / 1024 - r) / h / m); print (v < 1 ? 1 : v)}' /proc/meminfo)
[ "$mem" -lt "$share" ] && share=$mem
if [ "$N" = auto ]; then N=$share; [ "$N" -gt 24 ] && N=24; fi
[ "$N" -gt "$share" ] && N=$share; [ "$N" -lt 1 ] && N=1
echo "$N shards ($held runs, ${share} by memory/cores)" >&2; out=$(mktemp -d); tag=$$; start=$(date +%s)
# the hubs the tests start from: kept between runs (see the top), or for this run alone with NOVA_SNAPSHOTS_FRESH=1
if [ -n "${NOVA_SNAPSHOTS_FRESH:-}" ]; then
  snaps=$out/snapshots
else
  snaps=${XDG_CACHE_HOME:-$HOME/.cache}/nova/test-hubs
fi
mkdir -p "$snaps"
[ -z "${NOVA_SNAPSHOTS_FRESH:-}" ] && find "$snaps" -type f -mtime +2 -delete 2>/dev/null
# every process below a pid, then the pid itself (this run's own shards only)
tree() { for c in $(pgrep -P "$1" 2>/dev/null); do tree "$c"; done; echo "$1"; }
# Stop the shards of this run that have not ended (no .rc file yet: a shard's subshell writes it before it exits, so a
# shard with one may be gone and its pid taken by another process, which is left alone). Each such shard's pytest (a
# direct child of the shard's subshell) gets TERM, which conftest.py turns into KeyboardInterrupt, so its fixtures tear
# down (docker containers, databases); up to 15 s are given for that, then what is left of the shard's tree, and of the
# processes pytest had started, is killed.
stopped=""
stop_shards() {
  [ -n "$stopped" ] && return 0
  stopped=1; live=""; desc=""
  for f in "$out"/*.pid; do
    [ -f "$f" ] || continue
    s=${f##*/}; s=${s%.pid}
    [ -f "$out/$s.rc" ] && continue
    kill -0 "$(cat "$f")" 2>/dev/null || continue
    live="$live $s"
  done
  [ -z "$live" ] && return 0
  for s in $live; do
    for c in $(pgrep -P "$(cat "$out/$s.pid")" 2>/dev/null); do desc="$desc $(tree "$c")"; kill -TERM "$c" 2>/dev/null; done
  done
  n=0
  while [ "$n" -lt 15 ]; do
    more=0; for s in $live; do [ -f "$out/$s.rc" ] || more=1; done
    [ "$more" -eq 0 ] && break
    sleep 1; n=$((n + 1))
  done
  for s in $live; do
    [ -f "$out/$s.rc" ] || kill -KILL $(tree "$(cat "$out/$s.pid")") 2>/dev/null
  done
  for p in $desc; do kill -0 "$p" 2>/dev/null && kill -KILL "$p" 2>/dev/null; done
  return 0
}
cleanup() { stop_shards; [ -n "${NOVA_SNAPSHOTS_FRESH:-}" ] && rm -rf "$out/snapshots"; return 0; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
uri=""
if [ -n "$both" ]; then
  # One MongoDB serves every run on the machine (tests no longer create collections per test, so shards do not wait on
  # each other's catalog locks): it stays up between runs, and each test process drops its own databases when it ends.
  # Databases of a process that died (pht<pid>_...) are dropped here.
  name=nova-test-mongo-shared
  if ! flock "$lock.mongo" env NOVA_TEST_MONGO=$name NOVA_TEST_MONGO_PORT=auto NOVA_TEST_MONGO_CACHE_GB="${NOVA_TEST_MONGO_CACHE_GB:-0.5}" \
      scripts/test-mongo.sh >"$out/mongo.log" 2>&1; then
    cat "$out/mongo.log" >&2; echo "The tests' MongoDB did not start" >&2; exit 1
  fi
  port=$(sed -n 's/^MongoDB replica set rs0 on 127.0.0.1:\([0-9]*\)$/\1/p' "$out/mongo.log")
  [ -n "$port" ] || { cat "$out/mongo.log" >&2; echo "The tests' MongoDB gave no port" >&2; exit 1; }
  addr=127.0.0.1:$port
  # the container's own address, where the host can reach it (Linux): a test makes thousands of round trips, and
  # through docker's published port each one also crosses docker-proxy, about twice as slow
  ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$name" 2>/dev/null)
  if [ -n "$ip" ] && .venv/bin/python -c "import socket, sys; socket.create_connection((sys.argv[1], 27017), 1)" "$ip" \
      2>/dev/null; then addr=$ip:27017; fi
  uri="mongodb://$addr/?replicaSet=rs0&directConnection=true"
  # old-style names are dropped only when this is the only run (a subprocess of a running test may own one)
  alone=""; [ "$held" -le 1 ] && alone=1
  .venv/bin/python - "$uri" "$alone" <<'PYEOF'
import os, re, sys
import pymongo
c = pymongo.MongoClient(sys.argv[1], serverSelectionTimeoutMS=5000)
for name in c.list_database_names():
    m = re.match(r"pht(\d+)_", name)
    if m:
        if not os.path.exists(f"/proc/{m.group(1)}"):
            c.drop_database(name)
    elif sys.argv[2] and (name.startswith("ph_") or re.fullmatch(r"nova_[0-9a-f]{12}", name)):
        c.drop_database(name)
PYEOF
fi
xflag=-x; [ -n "$all" ] && xflag=""
for i in $(seq 0 $((N - 1))); do
  # a subshell per shard, which records the shard's exit code in a file: polling the files needs no wait and sees
  # a finished shard at once (a pid that has ended but is not yet waited for still answers kill -0)
  (
    [ -n "$uri" ] && export NOVA_TEST_DATABASE="$uri"
    NOVA_SHARD=$i/$N NOVA_SNAPSHOTS="$snaps" \
      .venv/bin/python -m pytest -q -p no:cacheprovider $xflag "$@" >"$out/$i.log" 2>&1
    echo $? >"$out/$i.rc.tmp"; mv "$out/$i.rc.tmp" "$out/$i.rc"
  ) &
  echo $! >"$out/$i.pid"
done
status=0  # the run fails when any shard does (a failed test, or a shard that could not run); 5 is a shard given no tests
failed=""
while :; do
  left=0
  for i in $(seq 0 $((N - 1))); do
    # a shard whose subshell is gone without an .rc file (killed from outside) has failed; the second test is for an .rc
    # written just after the first
    if [ ! -f "$out/$i.rc" ] && ! kill -0 "$(cat "$out/$i.pid")" 2>/dev/null && [ ! -f "$out/$i.rc" ]; then
      echo "shard $i ended without an exit code" >>"$out/$i.log"; echo 1 >"$out/$i.rc"
    fi
    if [ -f "$out/$i.rc" ]; then
      rc=$(cat "$out/$i.rc")
      if [ "$rc" -ne 0 ] && [ "$rc" -ne 5 ] && ! echo " $failed " | grep -q " $i "; then
        failed="$failed $i"; status=1
      fi
    else
      left=1
    fi
  done
  [ "$left" -eq 0 ] && break
  if [ -n "$failed" ] && [ -z "$all" ]; then
    echo "shard$failed failed: stopping the other shards" >&2
    stop_shards
    break
  fi
  sleep 1
done
if [ -n "$failed" ] && [ -z "$all" ]; then
  for i in $failed; do
    echo "--- shard $i ---"; grep -v -E "^[.sFExX]+ *(\[ *[0-9]+%\])?$" "$out/$i.log"
  done
else
  grep -h -E "^(FAILED|ERROR)" "$out"/*.log
fi
[ -n "$failed" ] && [ -z "$all" ] || grep -h -E "passed|failed|error" "$out"/[0-9]*.log | grep -E "^[0-9=]" | tail -n "$N"
echo "$(( $(date +%s) - start ))s in all, logs in $out" >&2
exit $status
