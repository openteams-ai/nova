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
  // a widget's fields, ticked from the type's and put in order; one the person may not read is said to be there and stays
  function detailsPanel(panel, w) {
    const own = (n) => (w.names || {})[n] || n;
    const redraw = () => { c.drawCanvas(); c.drawPanel(); c.changed(true); };
    panel.append(field("Title", input(w.title || "", (v) => { w.title = v; c.drawCanvas(); c.changed(); }, { id: "dz-w-title" })));
    const chosen = w.fields.map(own);
    const move = (i, by) => {
      const j = i + by;
      if (j < 0 || j >= w.fields.length) return;
      [w.fields[i], w.fields[j]] = [w.fields[j], w.fields[i]];
      redraw();
    };
    const tick = (id, words, checked, on) => el("label", {},
      el("input", { type: "checkbox", id, checked: checked ? "checked" : null, onchange: on }), " ", words);
    const arrow = (i, by, words, glyph) => el("button", { type: "button", class: "subtle", id: `dz-w-${by < 0 ? "up" : "down"}-${own(w.fields[i])}`,
      "aria-label": words, title: words, "aria-disabled": String(i + by < 0 || i + by >= w.fields.length), onclick: () => move(i, by) }, glyph);
    const rows = w.fields.map((n, i) => {
      if (n.startsWith("~")) return el("li", { class: "muted" }, "A field you can't see");
      const name = F[own(n)] ? F[own(n)].label : n;
      return el("li", {}, tick("dz-w-f-" + own(n), name, true, () => { w.fields.splice(i, 1); redraw(); }),
        arrow(i, -1, `Move ${name} up`, "↑"), arrow(i, 1, `Move ${name} down`, "↓"));
    });
    for (const [n, f] of Object.entries(F)) {
      if (!f.offered || chosen.includes(n)) continue;
      rows.push(el("li", {}, tick("dz-w-f-" + n, f.label, false, () => { w.fields.push(n); redraw(); })));
    }
    panel.append(el("fieldset", { class: "dz-fields" }, el("legend", {}, "Fields"), el("ul", {}, rows)));
  }
  return {
    blocks: "block", drawn: "widgets", draft: boot.draft, extra: () => boot.extra, grid: null,
    tabs: "tabs", newTab: () => ({ label: "", fields: [] }),
    widths: [[3, "A quarter (3 columns)"], [4, "A third (4 columns)"], [6, "Half (6 columns)"], [8, "Two thirds (8 columns)"], [12, "Whole (12 columns)"]],
    placed: { columns: 12, maxHeight: 24 }, size: (id) => (id.startsWith("widget:") ? [12, 6] : [6, 2]),
    mayPlace: page,   // only a page places its fields
    tabName: (t, i) => t.label || (c.doc.tabs.length > 1 ? "Tab " + (i + 1) : "Details"),
    palette: () => [...(page() ? [{ id: "widget:details", label: "Details", about: "Many fields in little room", glyph: "▤" }] : []),
      ...Object.entries(F).filter(([n, f]) => f.offered && !placed().has(n))
        .map(([n, f]) => ({ id: n, label: f.label, about: f.kind, glyph: f.glyph }))],
    make: (id) => (id === "widget:details" ? { widget: "details", title: "", fields: [], names: {} } : { field: id, is: id }),
    of: (w) => (w.widget ? "widget" : of(w) ? of(w).type : "unknown"),
    label: (w) => (w.widget ? "Details" : of(w) ? of(w).kind : "Field"),
    title: (w) => (w.widget ? w.title || `${w.fields.length} field${w.fields.length === 1 ? "" : "s"}`
      : of(w) ? of(w).label : String(w.field).startsWith("~") ? "A field you can't see" : w.field),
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
      if (w.widget) { detailsPanel(panel, w); return; }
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
