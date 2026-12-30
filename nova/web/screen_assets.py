"""A screen on the canvas (``screen_kind.py``): what its script gives ``PH.canvas`` (``canvas_assets.py``)."""

SCREEN_JS = r"""
(function () {
"use strict";
// ------------------------------------------------------------------ a screen (web/screen_kind.py)
const { el } = window.PH || {};
const root = document.getElementById("screen-editor");
if (!el || !root || !window.PH.canvas) return;

window.PH.canvas(root, (c) => {
  const { boot, field, input } = c;
  const F = boot.fields;
  const of = (w) => F[w.is || w.field];
  const placed = () => new Set(c.doc.block.map((b) => b.is || b.field));
  const note = (words) => el("p", { class: "muted small" }, words);
  // a page is shown and may place its fields; a form is filled in, from top to bottom
  const page = () => (c.doc.screen.shows === undefined ? boot.page : c.doc.screen.shows === true);
  let ordered = "";
  function setShows(shown) {
    const sc = c.doc.screen;
    if (page() === shown && sc.shows === shown) return;
    sc.shows = shown;
    ordered = "";
    if (!shown && c.doc.tabs.some((t) => t.$placed)) {   // what was placed goes in order, row by row
      c.doc.tabs.forEach((t, i) => {
        if (!t.$placed) return;
        const at = [], mine = [];
        c.doc.block.forEach((w, n) => { if (w.tab === i) { at.push(n); mine.push(w); } });
        mine.sort((a, b) => a.grid.y - b.grid.y || a.grid.x - b.grid.x);
        at.forEach((n, k) => { c.doc.block[n] = mine[k]; });
        for (const w of mine) {
          if (w.grid.w < 12) w.width = w.grid.w; else delete w.width;
          delete w.grid;
        }
        delete t.$placed;
      });
      ordered = "A form is filled in from top to bottom, so the placed fields are now in order, row by row, with their widths.";
    }
    c.drawTabs(); c.drawCanvas(); c.drawPanel(); c.changed(true);
    const b = document.getElementById(shown ? "dz-shown" : "dz-filled");
    if (b) b.focus();
  }
  return {
    blocks: "block", drawn: "widgets", draft: boot.draft, extra: () => boot.extra, grid: null,
    tabs: "tabs", newTab: () => ({ label: "", fields: [] }),
    widths: [[3, "A quarter (3 columns)"], [4, "A third (4 columns)"], [6, "Half (6 columns)"], [8, "Two thirds (8 columns)"], [12, "Whole (12 columns)"]],
    placed: { columns: 12, maxHeight: 24 }, size: () => [6, 2],
    mayPlace: page,   // only a page places its fields
    tabName: (t, i) => t.label || (c.doc.tabs.length > 1 ? "Tab " + (i + 1) : "Details"),
    palette: () => Object.entries(F).filter(([n, f]) => f.offered && !placed().has(n))
      .map(([n, f]) => ({ id: n, label: f.label, about: f.kind, glyph: f.glyph })),
    make: (id) => ({ field: id, is: id }),
    of: (w) => (of(w) ? of(w).type : "unknown"),
    label: (w) => (of(w) ? of(w).kind : "Field"),
    title: (w) => (of(w) ? of(w).label : String(w.field).startsWith("~") ? "A field you can't see" : w.field),
    panelWhole: (panel) => {
      const sc = c.doc.screen;
      panel.append(el("h2", {}, "Screen"));
      panel.append(field("Title", input(sc.title, (v) => { sc.title = v; c.changed(); }, { id: "dz-title" })));
      panel.append(field("Id", input(sc.id, (v) => { sc.id = v; c.changed(); }, { id: "dz-id", disabled: !boot.new, spellcheck: "false" }),
        "How it is named where it is picked: lower-case letters, digits and dashes."));
      panel.append(field("What it is for", input(sc.summary || "", (v) => { c.set(sc, "summary", v); }, { id: "dz-summary" })));
      panel.append(el("p", {}, "For: ", el("b", {}, boot.for)));
      const button = (id, words, shown) => el("button", { type: "button", id, "aria-pressed": String(page() === shown),
        onclick: () => setShows(shown) }, words);
      panel.append(el("div", { class: "dz-mode", role: "group", "aria-label": "What the screen is" },
        button("dz-filled", "Filled in", false), button("dz-shown", "Shown", true)));
      panel.append(note(page() ? "A record's page: its fields may be placed freely." : "A form: it asks its fields from top to bottom."));
      if (ordered) panel.append(el("p", { class: "muted small", role: "status" }, ordered));
      panel.append(note("Choose a field to move it or take it off."));
    },
    panelBlock: (panel, w) => {
      const f = of(w);
      if (w.locked) panel.append(note(w.added ? w.locked + ": it is changed there." : w.locked));
      if (String(w.field).startsWith("~")) return;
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
