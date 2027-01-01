"""A screen on the canvas (``screen_kind.py``): what its script gives ``PH.canvas`` (``canvas_assets.py``)."""

SCREEN_JS = r"""
(function () {
"use strict";
// ------------------------------------------------------------------ a screen (web/screen_kind.py)
const { el } = window.PH || {};
const root = document.getElementById("screen-editor");
if (!el || !root || !window.PH.canvas) return;

window.PH.canvas(root, (c) => {
  const { boot, field, input, title } = c;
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
    panel.append(title("Title", "dz-w-title", w.title, (v) => { w.title = v; c.drawCanvas(); c.changed(); }));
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
  // a viewer of a file: which field's file it shows, of those the type holds files in
  const isViewer = (w) => w.widget !== undefined && w.of !== undefined;
  const files = () => Object.entries(F).filter(([, f]) => f.type === "attachment").map(([n, f]) => [n, f.label]);
  const viewerName = (w) => ((boot.viewers || []).find((v) => v.id === w.widget) || { label: "Document viewer" }).label;
  const shownOf = (w) => (F[w.shows] ? F[w.shows].label : "A field you can't see");
  function viewerPanel(panel, w) {
    if (w.locked) { panel.append(note(w.added ? w.locked + ": it is changed there." : w.locked)); return; }
    panel.append(title("Title", "dz-w-title", w.title, (v) => { w.title = v; c.drawCanvas(); c.changed(); }));
    const s = c.choose(files(), w.shows, (v) => { w.of = v; w.shows = v; c.drawCanvas(); c.drawPanel(); c.changed(true); });
    s.id = "dz-w-of";
    panel.append(field("Shows the file in", s, "Who may open, change or comment on the file is decided by the record, as everywhere."));
  }
  // a list, a board or a number: which records, those of them, and what of each
  const LISTS = { list: ["List", "Records as short lines", "☰"], board: ["Board", "A column per value, a card per record", "▥"],
    number: ["Number", "How many, or a total", "#"] };
  const ofType = (id) => boot.lists.find((t) => t.id === id);
  function fresh(kind, type) {
    const t = ofType(type), said = { type: type || "" };
    if (t && t.points) said.via = t.via[0][0];
    if (kind === "board" && t && t.groups.length) said.group_by = t.groups[0][0];
    return said;
  }
  const given = (key) => (boot.gives || []).find((a) => a.id === key);
  function listPanel(panel, w) {
    const said = w.said, t = ofType(said.type);
    const redraw = () => { c.drawCanvas(); c.drawPanel(); c.changed(true); };
    const put = (key, v) => { if (v) said[key] = v; else delete said[key]; };
    const pick = (id, label, options, chosen, on, blank, help) => {
      const s = c.choose(options, chosen, on, blank);
      s.id = id;
      panel.append(field(label, s, help));
    };
    panel.append(title("Title", "dz-w-title", w.title, (v) => { w.title = v; c.drawCanvas(); c.changed(); }));
    if (w.widget === "list") {   // a list is of records of a type, or one an action gives: what was set for the other is kept
      const gives = boot.gives || [], action = said.action !== undefined;
      pick("dz-w-lists", "What it lists", [["records", "Records of a type"], ...(gives.length || action ? [["action", "A list an action gives"]] : [])],
        action ? "action" : "records", (v) => {
          if (v === "action") { w.$was = w.said; w.said = { action: gives[0].id }; }
          else { w.said = w.$was || fresh(w.widget, (boot.lists.find((x) => x.points) || {}).id); delete w.$was; }
          redraw();
        });
      if (!gives.length && !action) panel.append(window.PH.noListAction());
      if (action) {
        pick("dz-w-action", "The action", [...gives.map((a) => [a.id, a.title, a.from]), ...(given(said.action) ? [] : [[said.action, said.action + " (not in force)"]])],
          said.action, (v) => { said.action = v; redraw(); });
        pick("dz-w-none-row", "With no row", window.PH.noRow(said.empty), said.empty || "", (v) => { put("empty", v); redraw(); });
        return;
      }
    }
    pick("dz-w-type", "Records of", boot.lists.map((x) => [x.id, x.label]), said.type, (v) => { w.said = fresh(w.widget, v); redraw(); }, "Choose a type");
    if (!t) return;
    pick("dz-w-via", "Of this record, by", t.via, said.via, (v) => { put("via", v); redraw(); },
      boot.subject ? "Those about this record" : "Choose a field");
    panel.append(field("Only those where", input(said.where || "", (v) => { put("where", v); c.changed(); }, { id: "dz-w-where", spellcheck: "false" }),
      "As a view says it, like record.status != 'done'. of is the record of the page: record.site == of.site."));
    if (w.widget === "number") {
      pick("dz-w-measure", "Count or total", t.totals, said.measure, (v) => { put("measure", v); redraw(); }, "How many there are");
      return;
    }
    if (w.widget === "board") pick("dz-w-group", "Columns of the board", t.groups, said.group_by, (v) => { put("group_by", v); redraw(); }, "Choose a field");
    const chosen = (said.columns || []).map((x) => (typeof x === "string" ? x : x.path));
    const rows = t.columns.map(([n, label]) => el("li", {}, el("label", {},
      el("input", { type: "checkbox", id: "dz-w-c-" + n, checked: chosen.includes(n) ? "checked" : null, onchange: () => {
        const now = said.columns || [];
        const left = chosen.includes(n) ? now.filter((x) => (typeof x === "string" ? x : x.path) !== n) : [...(now.length ? now : ["title"]), n];
        put("columns", left.length === 1 && left[0] === "title" ? null : left.length ? left : null);
        redraw();
      } }), " ", label)));
    panel.append(el("fieldset", { class: "dz-fields" }, el("legend", {}, "Shown beside the name"), el("ul", {}, rows)));
  }
  // a picture: which one; it draws what it draws in its own space, whatever record the page is of
  const pictureOf = (ref) => boot.pictures.find((p) => p.ref === ref);
  function picturePanel(panel, w) {
    const said = w.said;
    if (said.closed) { panel.append(note("A picture that is not open to you. It stays as it is.")); return; }
    const redraw = () => { c.drawCanvas(); c.drawPanel(); c.changed(true); };
    const now = pictureOf(said.picture), known = boot.pictures.map((p) => [p.ref, p.label]);
    if (said.picture && !now) known.unshift([said.picture, said.picture]);
    panel.append(title("Title", "dz-w-title", w.title, (v) => { w.title = v; c.drawCanvas(); c.changed(); }));
    if (!known.length) { panel.append(note("There is no picture that you may open yet.")); return; }
    const s = c.choose(known, said.picture, (v) => { const p = pictureOf(v); if (p) { said.picture = p.ref; said.version = p.version; redraw(); } });
    s.id = "dz-w-picture";
    panel.append(field("Picture", s, "Its own title is used unless you give one. Whoever may not open it sees nothing here."));
    if (said.version) panel.append(note(`The page shows version ${said.version}: a later change to the picture is not shown until the screen is changed.`));
    if (now && said.version && now.version !== said.version) panel.append(el("button", { type: "button", class: "secondary", id: "dz-newest",
      onclick: () => { said.version = now.version; redraw(); } }, `Show version ${now.version}, the newest`));
  }
  // when a widget is there: a condition as a view's is, asked of the record of the page
  function whenPanel(panel, w) {
    const s = input(w.when || "", (v) => { if (v) w.when = v; else delete w.when; c.changed(); }, { id: "dz-w-when", spellcheck: "false" });
    panel.append(field("Shown when", s, "Always, when left empty. As a view says it, like record.status != 'done'; not turns a part round."));
    const add = c.choose([["record.at_start", "it is where its workflow starts"],
      ...Object.entries(F).filter(([, f]) => f.offered).map(([n, f]) => ["record." + n, f.label + " is filled in"])], "", (v) => {
      if (!v) return;
      const now = (w.when || "").trim();
      w.when = !now ? v : (/\bor\b/.test(now) ? "(" + now + ")" : now) + " and " + v;
      c.drawPanel(); c.changed(true);
      document.getElementById("dz-w-when-add").focus();
    }, "Choose what must be so");
    add.id = "dz-w-when-add";
    panel.append(field("Add to it", add));
  }
  return {
    blocks: "block", drawn: "widgets", draft: boot.draft, extra: () => boot.extra, grid: null,
    tabs: "tabs", newTab: () => ({ label: "", fields: [] }),
    widths: [[3, "A quarter (3 columns)"], [4, "A third (4 columns)"], [6, "Half (6 columns)"], [8, "Two thirds (8 columns)"], [12, "Whole (12 columns)"]],
    placed: { columns: 12, maxHeight: 24 }, size: (id) => (id.startsWith("widget:") ? [12, 6] : [6, 2]),
    mayPlace: page,   // only a page places its fields
    tabName: (t, i) => t.label || (c.doc.tabs.length > 1 ? "Tab " + (i + 1) : "Details"),
    palette: () => [...(page() ? [...Object.entries(LISTS).map(([k, [label, about, glyph]]) => ({ id: "widget:" + k, label, about, glyph,
      group: "Lists and numbers" })), ...(files().length ? (boot.viewers || []).map((v) => ({ id: "widget:" + v.id, label: v.label,
        about: "A file of the record, to read or edit", glyph: "⎙", group: "Files" })) : []),
      { id: "widget:picture", label: "Picture", about: "A picture of data", glyph: "▨", group: "Pictures" },
      { id: "widget:details", label: "Details", about: "Many fields in little room", glyph: "▤", group: "Fields" }] : []),
      ...Object.entries(F).filter(([n, f]) => f.offered && !placed().has(n))
        .map(([n, f]) => ({ id: n, label: f.label, about: f.kind, glyph: f.glyph, group: page() ? "Fields" : undefined }))],
    make: (id) => {
      if (!id.startsWith("widget:")) return { field: id, is: id };
      const k = id.slice(7);
      if (k === "details") return { widget: k, title: "", fields: [], names: {} };
      if (k === "picture") {
        const p = boot.pictures[0];
        return { widget: k, title: "", said: p ? { picture: p.ref, version: p.version } : {} };
      }
      if ((boot.viewers || []).some((v) => v.id === k)) return { widget: k, title: "", of: files()[0][0], shows: files()[0][0] };
      const first = boot.lists.find((t) => t.points) || null;
      return { widget: k, title: "", said: fresh(k, first && first.id) };
    },
    of: (w) => (w.widget ? "widget" : of(w) ? of(w).type : "unknown"),
    label: (w) => (isViewer(w) ? viewerName(w) : w.widget === "picture" ? "Picture" : LISTS[w.widget] ? LISTS[w.widget][0] : w.widget ? "Details" : of(w) ? of(w).kind : "Field"),
    title: (w) => (isViewer(w) ? w.title || shownOf(w) : w.widget === "picture" ? w.title || (pictureOf(w.said.picture) || { label: "Picture" }).label : LISTS[w.widget] ? w.title || (given(w.said.action) || ofType(w.said.type) || { title: LISTS[w.widget][0] })[w.said.action ? "title" : "label"] || LISTS[w.widget][0]
      : w.widget ? w.title || `${w.fields.length} field${w.fields.length === 1 ? "" : "s"}`
      : of(w) ? of(w).label : String(w.field).startsWith("~") ? "A field you can't see" : w.field),
    panelWhole: (panel) => {
      const sc = c.doc.screen;
      panel.append(title("Title", "dz-title", sc.title, (v) => { sc.title = v; c.changed(); }));
      panel.append(field("Id", input(sc.id, (v) => { sc.id = v; c.changed(); }, { id: "dz-id", disabled: !boot.new, spellcheck: "false" }),
        "How it is named where it is picked: lower-case letters, digits and dashes."));
      panel.append(field("What it is for", input(sc.summary || "", (v) => { c.set(sc, "summary", v); }, { id: "dz-summary" })));
      panel.append(el("p", {}, "For: ", el("b", {}, boot.for)));
      const how = c.fields.choice("What the screen is", "shows", page(), [[false, "Filled in"], [true, "Shown"]], setShows);
      how.querySelectorAll("input").forEach((x, i) => { x.id = i ? "dz-shown" : "dz-filled"; });
      panel.append(how);
      panel.append(note(page() ? "A record's page: its fields may be placed freely." : "A form: it asks its fields from top to bottom."));
      if (ordered) panel.append(el("p", { class: "muted small", role: "status" }, ordered));
    },
    panelBlock: (panel, w) => {
      if (w.widget) {
        if (isViewer(w)) viewerPanel(panel, w); else if (w.widget === "picture") picturePanel(panel, w); else if (LISTS[w.widget]) listPanel(panel, w); else detailsPanel(panel, w);
        if (!w.locked) whenPanel(panel, w);
        return;
      }
      const f = of(w);
      if (w.locked) panel.append(note(w.added ? w.locked + ": it is changed there." : w.locked));
      if (String(w.field).startsWith("~")) return;
      if (!f) { panel.append(note("The record type has no field " + w.field + ".")); return; }
      panel.append(el("h2", { class: "sp-name" }, f.label), el("code", {}, w.field));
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
    opens: (w) => !!w.widget,
    opening: () => { ordered = ""; },
    words: { untitled: "Field", whole: "Screen settings", remove: "Take off the screen", start: "Add fields from the list.",
      unreachable: "Nova cannot be reached." },
  };
});
})();
"""
