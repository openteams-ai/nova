#!/bin/sh
# What the night's issue says of a run that did not pass. Usage: scripts/ci-issue.sh LOGDIR JOBS PER_JOB
# LOGDIR holds the jobs' shard-i.ran files (conftest.py). It says which parts did not finish, and how far they got, and names
# the tests that failed, those of unfinished parts too. The repository is public: names of tests and numbers, never log text.
logs=$1 jobs=$2 per=$3
total=$((jobs * per))
unfinished=$(
  job=0
  while [ "$job" -lt "$jobs" ]; do
    k=0
    while [ "$k" -lt "$per" ]; do
      i=$((job * per + k)); f=$logs/shard-$i.ran; k=$((k + 1))
      part="- shard $i of $total (job $job)"
      if [ ! -f "$f" ]; then echo "$part: left no log"; continue; fi
      grep -qE "^end [015]$" "$f" && continue
      of=$(sed -n 's/^of \([0-9]*\)$/\1/p' "$f")
      if [ -z "$of" ]; then echo "$part: stopped before its tests began"; continue; fi
      on=$(awk '$1 == "on" {on = $0} $0 == "ran" {on = ""} END {print on}' "$f" | sed -nE 's/^on ([^ []+).*/\1/p')
      echo "$part: stopped after $(grep -cx ran "$f") of $of tests${on:+, while on \`$on\`}"
    done
    job=$((job + 1))
  done
)
# a test's name without its parameters, which may hold what a test made
failed=$(cat "$logs"/shard-*.ran 2>/dev/null | sed -nE 's/^((FAILED|ERROR) [^ []+).*/\1/p' | sort -u)
if [ -n "$unfinished" ]; then
  echo "Not every part finished, so there may be more failures than those named here:"
  echo
  echo "$unfinished"
  echo
fi
if [ -n "$failed" ]; then
  echo '```'
  echo "$failed" | head -n 100
  echo '```'
  more=$(($(echo "$failed" | wc -l) - 100))
  [ "$more" -le 0 ] || echo "and $more more"
elif [ -z "$unfinished" ]; then
  echo "Every part finished and no test failed: something else did, see the run."
else
  echo "No test had failed in what did run."
fi
