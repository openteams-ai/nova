#!/bin/sh
# Run this job's share of the suite on GitHub Actions. Usage: scripts/ci-shards.sh JOB JOBS PER_JOB LOGDIR [pytest arguments]
# As with pytest itself, the suite is the unit tests, on the stand-in for MongoDB in memory; with --integration it is every
# test, on the MongoDB in NOVA_TEST_DATABASE. It is cut into JOBS * PER_JOB shards; this job runs shards JOB*PER_JOB ..
# JOB*PER_JOB+PER_JOB-1, at once (conftest.py reads NOVA_SHARD=i/n and NOVA_SNAPSHOTS). Each shard's output goes to
# LOGDIR/shard-i.log and, when it ends, to the job log. As it goes a shard also writes the names of the tests it is on and
# of those that failed to LOGDIR/shard-i.ran (conftest.py), which says how far it got when the job is cut off. The job fails
# when any shard does.
# With NOVA_CI_COVERAGE set (a manual run asking for coverage), each shard runs under coverage and writes its data to
# LOGDIR/coverage/cov.<host>.<pid>.<random> (a name without a leading dot, so the artifact upload keeps it).
# With NOVA_TEST_ALL=1 set (every CI run, unless a manual run asks for fast=true; always when measuring coverage) there is
# no -x and every shard runs to the end. Without it (a manual run with fast=true) the job stops at the first failure: each
# shard runs pytest with -x, and when one shard fails the others (and their child processes) are stopped and the job fails
# at once.
# This is not scripts/test-parallel.sh: that one shares a laptop between runs, which a runner never needs.
set -u
# only NOVA_TEST_ALL=1 (or true) runs every test to the end
all=""; case "${NOVA_TEST_ALL:-}" in 1|true) all=1 ;; esac
job=$1; jobs=$2; per=$3; logs=$4; shift 4
total=$((jobs * per))
mkdir -p "$logs" "$logs/snapshots"
logs=$(cd "$logs" && pwd)
# the hubs the tests start from are built once and shared by this job's shards
snaps=$(cd "$logs/snapshots" && pwd)
pytest="python -m pytest"
if [ -n "${NOVA_CI_COVERAGE:-}" ]; then
  rc=$(cd "$(dirname "$0")/.." && pwd)/.github/coveragerc
  mkdir -p "$logs/coverage"
  COVERAGE_FILE=$(cd "$logs/coverage" && pwd)/cov
  export COVERAGE_FILE
  pytest="python -m coverage run -p --rcfile=$rc -m pytest"
fi
xflag=-x; [ -n "$all" ] || [ -n "${NOVA_CI_COVERAGE:-}" ] && xflag=""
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
  for f in "$logs"/*.pid; do
    [ -f "$f" ] || continue
    s=${f##*/}; s=${s%.pid}
    [ -f "$logs/$s.rc" ] && continue
    kill -0 "$(cat "$f")" 2>/dev/null || continue
    live="$live $s"
  done
  [ -z "$live" ] && return 0
  for s in $live; do
    for c in $(pgrep -P "$(cat "$logs/$s.pid")" 2>/dev/null); do desc="$desc $(tree "$c")"; kill -TERM "$c" 2>/dev/null; done
  done
  n=0
  while [ "$n" -lt 15 ]; do
    more=0; for s in $live; do [ -f "$logs/$s.rc" ] || more=1; done
    [ "$more" -eq 0 ] && break
    sleep 1; n=$((n + 1))
  done
  for s in $live; do
    [ -f "$logs/$s.rc" ] || kill -KILL $(tree "$(cat "$logs/$s.pid")") 2>/dev/null
  done
  for p in $desc; do kill -0 "$p" 2>/dev/null && kill -KILL "$p" 2>/dev/null; done
  return 0
}

for k in $(seq 0 $((per - 1))); do
  i=$((job * per + k))
  # a subshell per shard, which records the shard's exit code in a file (see scripts/test-parallel.sh)
  (
    NOVA_SHARD=$i/$total NOVA_SNAPSHOTS=$snaps NOVA_TEST_PROGRESS=$logs/shard-$i.ran \
      $pytest -q -rfE -p no:cacheprovider $xflag "$@" tests >"$logs/shard-$i.log" 2>&1
    echo $? >"$logs/shard-$i.rc.tmp"; mv "$logs/shard-$i.rc.tmp" "$logs/shard-$i.rc"
  ) &
  echo $! >"$logs/shard-$i.pid"
done
status=0
while :; do
  left=0; failed=0
  for k in $(seq 0 $((per - 1))); do
    rcf=$logs/shard-$((job * per + k)).rc
    # a shard whose subshell is gone without an .rc file (killed from outside) has failed
    if [ ! -f "$rcf" ] && ! kill -0 "$(cat "${rcf%.rc}.pid")" 2>/dev/null && [ ! -f "$rcf" ]; then
      echo "shard ended without an exit code" >>"${rcf%.rc}.log"; echo 1 >"$rcf"
    fi
    if [ -f "$rcf" ]; then
      rc=$(cat "$rcf")
      # 0 is a pass; 5 is a shard that was given no tests
      [ "$rc" -eq 0 ] || [ "$rc" -eq 5 ] || failed=1
    else
      left=1
    fi
  done
  [ "$failed" -eq 1 ] && status=1
  [ "$left" -eq 0 ] && break
  if [ "$failed" -eq 1 ] && [ -n "$xflag" ]; then
    echo "a shard failed: stopping the others" >&2
    stop_shards
    break
  fi
  sleep 1
done
for k in $(seq 0 $((per - 1))); do
  i=$((job * per + k))
  rc=$(cat "$logs/shard-$i.rc" 2>/dev/null || echo stopped)
  echo "::group::shard $i of $total (exit $rc)"
  cat "$logs/shard-$i.log"
  echo "::endgroup::"
done
exit $status
