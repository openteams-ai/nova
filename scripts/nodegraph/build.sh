#!/usr/bin/env bash
# Rebuilds nova/web/vendor/nodegraph.js from the exact versions in package-lock.json (npm ci: nothing is resolved anew),
# then writes its sha256 into nova/web/vendor/README.md. Uses the node on the PATH, else a node:22-slim container.
#   scripts/nodegraph/build.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="$here/../../nova/web/vendor"
mkdir -p "$out"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp "$here/package.json" "$here/package-lock.json" "$here/entry.jsx" "$work/"
steps="npm ci --ignore-scripts --no-audit --no-fund && npx esbuild entry.jsx --bundle --minify --format=iife --target=es2020 --jsx=automatic --loader:.css=text --define:process.env.NODE_ENV='\"production\"' --legal-comments=none --outfile=nodegraph.js"
if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 && node -v >/dev/null 2>&1; then
  (cd "$work" && sh -c "$steps")
else
  docker run --rm -v "$work:/w" -w /w node:22-slim sh -c "$steps && chmod -R a+rwX /w"
fi
cp "$work/nodegraph.js" "$out/nodegraph.js"
sum="$(sha256sum "$out/nodegraph.js" | cut -d' ' -f1)"
sed -i "s/^sha256 (nodegraph.js): .*/sha256 (nodegraph.js): $sum/" "$out/README.md"
echo "$out/nodegraph.js  sha256 $sum"
