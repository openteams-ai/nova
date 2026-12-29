#!/usr/bin/env bash
# Rebuilds nova/web/vendor/drawing.js from the exact versions in package-lock.json (npm ci: nothing is resolved anew),
# then writes its sha256 into nova/web/vendor/README.md's table. Uses the node on the PATH, else a node:22-slim container.
#   scripts/drawing/build.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="$here/../../nova/web/vendor"
mkdir -p "$out"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp "$here/package.json" "$here/package-lock.json" "$here/entry.js" "$here/standin.js" "$work/"
steps='npm ci --ignore-scripts --no-audit --no-fund && npx esbuild entry.js --bundle --minify --format=iife --target=es2020 --legal-comments=none --inject:./standin.js --outfile=drawing.js'
if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 && node -v >/dev/null 2>&1; then
  (cd "$work" && sh -c "$steps")
else
  docker run --rm -v "$work:/w" -w /w node:22-slim sh -c "$steps && chmod -R a+rwX /w"
fi
cp "$work/drawing.js" "$out/drawing.js"
sum="$(sha256sum "$out/drawing.js" | cut -d' ' -f1)"
sed -i "s/^sha256 (drawing.js): .*/sha256 (drawing.js): $sum/" "$out/README.md"
echo "$out/drawing.js  sha256 $sum"
