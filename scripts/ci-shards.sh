#!/bin/sh
# Run this job's share of the suite on GitHub Actions. Usage: scripts/ci-shards.sh JOB JOBS PER_JOB LOGDIR
# The suite is cut into JOBS * PER_JOB shards; this job runs shards JOB*PER_JOB .. JOB*PER_JOB+PER_JOB-1, at once, against
# the MongoDB in NOVA_TEST_DATABASE (conftest.py reads NOVA_SHARD=i/n and NOVA_SNAPSHOTS). Each shard's output goes to
# LOGDIR/shard-i.log and, when it ends, to the job log. The job fails when any shard does.
# With NOVA_CI_COVERAGE set (a manual run asking for coverage), each shard runs under coverage and writes its data to
# LOGDIR/coverage/cov.<host>.<pid>.<random> (a name without a leading dot, so the artifact upload keeps it).
# The job stops at the first failure: each shard runs pytest with -x, and when one shard fails the others (and their
# child processes) are stopped and the job fails at once. With NOVA_TEST_ALL set (a manual run with all=true, and always
# when measuring coverage) there is no -x and every shard runs to the end.
# This is not scripts/test-parallel.sh: that one shares a laptop between runs, which a runner never needs.
set -u
job=$1; jobs=$2; per=$3; logs=$4
total=$((jobs * per))
mkdir -p "$logs" "$logs/snapshots"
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
xflag=-x; [ -n "${NOVA_TEST_ALL:-}" ] || [ -n "${NOVA_CI_COVERAGE:-}" ] && xflag=""
tree() { for c in $(pgrep -P "$1" 2>/dev/null); do tree "$c"; done; echo "$1"; }
pids=""
for k in $(seq 0 $((per - 1))); do
  i=$((job * per + k))
  # a subshell per shard, which records the shard's exit code in a file (see scripts/test-parallel.sh)
  (
    NOVA_SHARD=$i/$total NOVA_SNAPSHOTS=$snaps \
      $pytest -q -rfE -p no:cacheprovider $xflag tests >"$logs/shard-$i.log" 2>&1
    echo $? >"$logs/shard-$i.rc.tmp"; mv "$logs/shard-$i.rc.tmp" "$logs/shard-$i.rc"
  ) &
  pids="$pids $!"
done
status=0
while :; do
  left=0; failed=0
  for k in $(seq 0 $((per - 1))); do
    rcf=$logs/shard-$((job * per + k)).rc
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
    all=""; for p in $pids; do all="$all $(tree "$p")"; done
    kill -TERM $all 2>/dev/null; sleep 1; kill -KILL $all 2>/dev/null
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
