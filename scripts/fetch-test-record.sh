#!/bin/sh
# Get the newest record of which test uses which code (tests/uses.py) that a run of every test on main made, for
# `pytest --near` and `--changed`. Usage: scripts/fetch-test-record.sh [user@host:port]...
# It needs `gh`, signed in. The record goes where this computer's tests read it, and from here to each other computer the
# tests run on, so that none of them needs a key: give each as "user@host [port]" lines in
# ${XDG_CONFIG_HOME:-~/.config}/nova/test-servers, or as arguments ("user@host:port").
set -eu
repo=${NOVA_REPO:-openteams-ai/nova}
here=${NOVA_TEST_USES:-${XDG_CACHE_HOME:-$HOME/.cache}/nova/test-uses}
servers=${XDG_CONFIG_HOME:-$HOME/.config}/nova/test-servers

# the newest run, of the night or started by hand, that kept one (a run that failed has a record too); of this repository only: the branch
# of a fork may be called main as well
run=$(gh api "repos/$repo/actions/artifacts?name=test-uses-0&per_page=30" \
      --jq '[.artifacts[] | select(.expired | not) | select(.workflow_run.head_branch == "main" and .workflow_run.head_repository_id == .workflow_run.repository_id)] | sort_by(.created_at) | last | .workflow_run.id // empty')
[ -n "$run" ] || { echo "no run on main has kept a record yet (the nightly makes one)" >&2; exit 1; }
into=$here/run-$run
if [ ! -d "$into" ]; then
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  gh run download "$run" --repo "$repo" --pattern 'test-uses-*' --dir "$tmp/got"
  mkdir "$tmp/all"
  find "$tmp/got" -type f -name '*-of-*.json.gz' -exec mv {} "$tmp/all/" \;
  mkdir -p "$here"
  rm -rf "$here"/run-*
  mv "$tmp/all" "$into"
fi
echo "the record of run $run: $(ls "$into" | wc -l) parts, in $into"

send() {   # destination, port
  there='.cache/nova/test-uses'
  ssh -n -o BatchMode=yes -p "$2" "$1" "mkdir -p $there && rm -rf $there/run-*"
  scp -q -r -p -o BatchMode=yes -P "$2" "$into" "$1:$there/" </dev/null
  echo "copied to $1 (port $2)"
}
if [ $# -gt 0 ]; then
  for s in "$@"; do case $s in *:*) send "${s%:*}" "${s##*:}";; *) send "$s" 22;; esac; done
elif [ -f "$servers" ]; then
  grep -v '^#' "$servers" | while read -r to port; do [ -z "$to" ] || send "$to" "${port:-22}"; done
fi
