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

sha256 (codemirror.js): 348d08378515e09e442fb39852ac4a5f2ee3e27e69575aef20722fa31969153c

## nodegraph.js

The node graph of a workflow's page and its editor: boxes with ports and curved wires, left to right, that a person
pans, zooms, drags and picks from, and draws wires in when the caller asks. It is generic (it knows nothing of workflows): it sets
`window.NovaNodeGraph.create(el, {nodes, edges, label, skip, selected, onPick, onConnect, onDelete, storageKey})`, which returns
`{update(props), focus(pick), destroy()}` (`focus` puts the keyboard on what `pick` names and, however the last
thing was done, brings it into view).

- `nodes`: plain objects `{id, kind, w, h, title, note, tone, pill, mark, lines, rows, pick, label, tip, on, after,
  way}`. The first is the start. `w` and `h` are the box's size in pixels, said by the caller. `after` (a node id) says
  the box is read after that one, and `way` (a wire id) which of its named wires it is on. A node with `pill` is a small rounded card; one with `rows` (an
  array, maybe empty) is a card whose title bar is the button, with a row for each of `rows` and `lines` under them; any
  other is a card that is one button: `mark` and `title` in its bar, `lines` under it. `title` is a line or a list of
  lines; `tone` (`default`, `inprogress`, `moved`, `success`, `removed`) colours the bar; `mark` is `{t, k}`: a letter
  and its kind; `ai` puts the AI mark in the bar of a card. A node with `href` is a link; a card or pill with neither
  `href` nor `pick` is not pressed, only read (a named group that Tab stops at). `current` rings the box, and the first
  view shows it (the first one, when several are); `dim` draws it quiet, its edge dashed. Neither says anything by
  itself: the caller says it in `label`, and in `lines` where it should be seen in words. A row is `{h, mark, lines: [{t, s}], ai, title, pick, on}` (`s`: a quiet line; `title`: its tooltip; a
  click picks it, and it is not a stop for Tab unless the graph is edited).
- `tag` (`{t, k}`, on a node, a row or an edge with a name) is a word shown on the thing, which is ringed: classes
  `ng-tag-<k>` on the word and `ng-flag-<k>` on the thing and, for a box or one of its rows, on the box in the
  overview. It adds nothing to an accessible name the caller gave. The graph has `--ng-zoom`, the view's zoom, for the
  page's stylesheet.
- `edges`: `{id, from, to, back, cond, auto, fail, alt, muted, text, count, pick, label, tip, on}`. `from` and `to` are
  node ids (`to` null: a wire that goes nowhere yet). `back` marks a way back, routed under the graph (when no edge says
  it, the ways to a box already on the path are). `text` is the name drawn on the wire, only on the leg that carries it,
  with `count` beside an "A" mark and "auto" before it. `tip` is what the wire says when pointed at. `num` (a short
  string) is a number before the name, and draws the wire heavy; `trail` draws it so with no number; `dim` draws it
  quiet. A name with no `pick` is not pressed; its `label`, when given, is its accessible name.
- `label` names the graph; `selected` is the `pick` that is open (`aria-pressed`); `on` on a node, row or edge draws it
  in the accent. `onPick(pick, {keyboard})` is called for a click, Enter or Space. A node's and an edge's `label` is its
  accessible name: the caller keeps them apart.
- Editing is asked for by `onConnect`; without it the graph is only read. `onConnect(from, to)` is called with two node
  ids when a wire is dragged from the out port of a node with `connect: true` onto such a node (itself too); a drop
  anywhere else does nothing. `onDelete(pick)` is called for Delete or Backspace on a focused card or name. A click on
  the empty canvas calls `onPick(null, {})`. A row is then a stop for Tab, and `label` on it is its accessible name. New
  data keeps the view: the marked card (else the one nearest the middle) stays where it was on the screen, dragged boxes
  move with it, and the view pans only as far as it takes to see what is selected.
- A box with a `current` node is opened where that box is seen, at a column of the layout.
- Tab goes, in the order of the document: a link to skip the graph (`skip`, its words; "Skip the graph" when not given;
  seen when it has the focus; it moves the focus to just after the graph), then the start; then each other node left to
  right, each followed by the names of the wires that leave it (left to right, top to bottom) and by the nodes `after`
  it (those of one `way` together, the ways in the order of their names). A node no wire touches is drawn under the
  flow and read last.
- At first the whole graph is seen when that needs a zoom of at least 0.75; else it opens at its start at zoom 1 (0.8 in
  a box narrower than 700 px), no card cut at the left, in a box at most 560 px high (440 px when narrow). An edited
  graph's box is always that high, and its columns are closer when few ways go back (from 40 px, for 80).
- `storageKey`: where the positions of boxes a person dragged are kept (the browser's `localStorage`, used only while
  the node ids are the same). "Tidy up" clears them. Nothing is sent anywhere.

The layout is dagre's: the same data gives the same drawing. The looks (classes `ng-*`) are the page's stylesheet's, so
the graph takes its theme; React Flow's own stylesheet is inside the bundle, added to the page once. React Flow's small
attribution link is kept.

Built by `scripts/nodegraph/build.sh` from `scripts/nodegraph/entry.jsx` and the locked versions in
`scripts/nodegraph/package-lock.json`, as the bundle above is (React's production build). Licenses (MIT, ISC and
BSD-3-Clause) are in `LICENSE`.

| Package | Version |
|---|---|
| @dagrejs/dagre | 3.1.5 |
| @xyflow/react | 13.1.0 |
| react | 19.3.1 |
| react-dom | 19.3.1 |
| esbuild (build only) | 0.28.2 |

Their own dependencies (@dagrejs/graphlib, @xyflow/system, zustand, classcat, react-compiler-runtime, scheduler, the
d3-* modules and their types) are pinned by the lockfile.

The file's SHA-256 (a test holds it to the file):

sha256 (nodegraph.js): 8a251206896304de5c3ac9d7df20ab3958e089897181945b7a4be09cd1c42e7b
