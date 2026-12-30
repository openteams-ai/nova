"""A record type's screen on the canvas (``screen_kind.py``): what its script gives ``PH.canvas`` (``canvas_assets.py``)."""

SCREEN_JS = r"""
(function () {
"use strict";
// ------------------------------------------------------------------ a type's screen (web/screen_kind.py)
const { el } = window.PH || {};
const root = document.getElementById("screen-editor");
if (!el || !root || !window.PH.canvas) return;

window.PH.canvas(root, (c) => {
  const { boot, field, input, chips } = c;
  if (boot.whole) root.classList.add("dz-readonly");
  const F = boot.fields;
  const of = (w) => F[w.is || w.field];
  const placed = () => new Set(c.doc.block.map((b) => b.is || b.field));
  const note = (words) => el("p", { class: "muted small" }, words);
  return {
    blocks: "block", drawn: "widgets", draft: boot.draft, extra: () => boot.extra, grid: null,
    tabs: "tabs", newTab: () => ({ label: "", fields: [] }),
    widths: [[3, "A quarter (3 columns)"], [4, "A third (4 columns)"], [6, "Half (6 columns)"], [8, "Two thirds (8 columns)"], [12, "Whole (12 columns)"]],
    placed: { columns: 12, maxHeight: 24 }, size: () => [6, 2],
    // only a screen shown to view, and nothing else, places its fields
    mayPlace: () => {
      const sc = c.doc.screen;
      const on = sc.on === undefined ? (["create", "edit", "view"].includes(sc.id) ? [sc.id] : []) : [].concat(sc.on);
      return !boot.whole && on.length === 1 && on[0] === "view";
    },
    tabName: (t, i) => t.label || (c.doc.tabs.length > 1 ? "Tab " + (i + 1) : "Details"),
    palette: () => boot.whole ? [] : Object.entries(F).filter(([n, f]) => f.offered && !placed().has(n))
      .map(([n, f]) => ({ id: n, label: f.label, about: f.kind, glyph: f.glyph })),
    make: (id) => ({ field: id, is: id }),
    of: (w) => (of(w) ? of(w).type : "unknown"),
    label: (w) => (of(w) ? of(w).kind : "Field"),
    title: (w) => (of(w) ? of(w).label : w.field),
    panelWhole: (panel) => {
      const sc = c.doc.screen;
      panel.append(el("h2", {}, "Screen"));
      if (boot.whole) { panel.append(note(boot.whole + ".")); return; }
      panel.append(field("Id", input(sc.id, (v) => { sc.id = v; c.changed(); }, { id: "dz-id", disabled: !boot.new, spellcheck: "false" }),
        "create, edit, view, or a move's own, in lower case."));
      const on = sc.on === undefined ? (["create", "edit", "view"].includes(sc.id) ? [sc.id] : []) : [].concat(sc.on);
      panel.append(chips("Shown to", [["create", "create"], ["edit", "edit"], ["view", "view"]], on, (v) => { c.set(sc, "on", v); c.drawTabs(); }));
      panel.append(note("Choose a field to move it or take it off."));
    },
    panelBlock: (panel, w) => {
      const f = of(w);
      if (w.locked) panel.append(note(w.locked + ": it is changed there."));
      if (!f) { panel.append(note("The record type has no field " + w.field + ".")); return; }
      panel.append(el("p", {}, el("b", {}, f.label), " ", el("code", {}, w.field)));
      panel.append(el("ul", { class: "small" },
        el("li", {}, f.required ? "Required" : "Not required"),
        f.help ? el("li", {}, "Help: " + f.help) : null,
        f.choices.length ? el("li", {}, "Choices: " + f.choices.join(", ")) : null));
      if (f.from) panel.append(note(f.from));
      panel.append(el("p", {}, el("a", { href: f.link }, "Change it on the record type")));
    },
    problem: (x) => x,
    count: (w) => w.locked || "",
    reread: () => {},
    words: { untitled: "Field", whole: "The screen", remove: "Take off the screen", start: "Add fields from the list.",
      unreachable: "Nova cannot be reached." },
  };
});
})();
"""
