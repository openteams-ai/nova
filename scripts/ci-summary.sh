#!/bin/sh
# Say in the job summary which tests failed and how each shard ended. Usage: scripts/ci-summary.sh LOGDIR >> "$GITHUB_STEP_SUMMARY"
logs=$1
echo "### Test results"
echo
echo '```'
for f in "$logs"/shard-*.log; do
  [ -f "$f" ] || continue
  printf '%s: ' "$(basename "$f" .log)"
  # a shard stopped by a failure elsewhere has no summary line: the line still ends, and the block closes
  grep -E "^=*.*(passed|failed|error|skipped|no tests ran)" "$f" | tail -n 1 | grep . || {
    ran=$(grep -cx ran "${f%.log}.ran" 2>/dev/null)
    of=$(sed -n 's/^of //p' "${f%.log}.ran" 2>/dev/null)
    echo "stopped before the end${of:+, after $ran of $of tests}"
  }
done
echo '```'
# a shard that was cut off has no lines of its own for what failed: the names are in its .ran file
for f in "$logs"/shard-*.ran; do
  [ -f "$f" ] && ! grep -qE "^end [015]$" "$f" && grep -E "^(FAILED|ERROR) " "$f"
done >"$logs/cut-off"
if grep -qhE "^(FAILED|ERROR) " "$logs"/shard-*.log "$logs/cut-off" 2>/dev/null; then
  echo
  echo "Failed tests:"
  echo
  echo '```'
  grep -hE "^(FAILED|ERROR) " "$logs"/shard-*.log "$logs/cut-off" | cut -c1-300
  echo '```'
fi
