# Vendored scripts

Files here are served under `/static/vendor/` and loaded only by the pages that need them (`layout(scripts=...)`).
Nothing is fetched from outside Nova.

## codemirror.js

The action editor's code editor: CodeMirror 6 with Python highlighting, ordinary editing (indent, brackets, undo, search
keys) and autocomplete. It sets `window.NovaCodeMirror.create(parent, {doc, words, onChange, label})`, which returns
`{get, set, mark, focus, destroy}`; `mark([{line, message}])` shades the lines a check refused.

Built by `scripts/codemirror/build.sh` from `scripts/codemirror/entry.js` and the exact, locked versions in
`scripts/codemirror/package-lock.json` (`npm ci`, esbuild, minified, one IIFE). The build is reproducible: the same lockfile gives the
same bytes. Licenses (all MIT) are in `LICENSE`.

| Package | Version |
|---|---|
| @codemirror/autocomplete | 6.20.4 |
| @codemirror/commands | 6.11.2 |
| @codemirror/lang-python | 6.2.1 |
| @codemirror/language | 6.13.1 |
| @codemirror/state | 6.7.6 |
| @codemirror/view | 6.44.3 |
| esbuild (build only) | 0.28.2 |

Their own dependencies (@lezer/*, style-mod, w3c-keyname, crelt, @marijn/find-cluster-break) are pinned by the lockfile.

The file's SHA-256 (a test holds it to the file):

sha256: 348d08378515e09e442fb39852ac4a5f2ee3e27e69575aef20722fa31969153c
