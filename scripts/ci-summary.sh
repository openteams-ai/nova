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
  grep -E "^=*.*(passed|failed|error|skipped|no tests ran)" "$f" | tail -n 1 | grep . || echo "stopped before the end"
done
echo '```'
if grep -qhE "^(FAILED|ERROR) " "$logs"/shard-*.log 2>/dev/null; then
  echo
  echo "Failed tests:"
  echo
  echo '```'
  grep -hE "^(FAILED|ERROR) " "$logs"/shard-*.log | cut -c1-300
  echo '```'
fi
