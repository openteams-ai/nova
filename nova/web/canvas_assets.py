"""The canvas's script (``canvas_pages.py``): the grid or the order of blocks, the palette, the side panel, the checks while
editing, the text side and saving. It knows no kind of document; a kind's own script calls ``PH.canvas`` with what it says."""

CANVAS_JS = r"""
(function () {
"use strict";
// ------------------------------------------------------------------ the canvas (web/canvas_pages.py)
// What is edited is a document with a list of blocks, set up with pickers. Every change is sent to the kind's draft
// address, which writes the text, checks it and draws each block with the editor's own data. The canvas knows no kind
// of document: what ``make`` returns says it. Keys of the document the canvas does not know are kept as written.
const { el, settingsPopup, settingsFields, settingsToast } = window.PH || {};
if (!el) return;

// PH.canvas(root, make): ``make(c)`` returns the kind, with ``c`` what the canvas lends it (``c.doc``, ``c.boot``,
// ``c.fields``, ``c.bound``, ``c.title``, ``c.field``, ``c.input``, ``c.choose``, ``c.chips``, ``c.set``, ``c.changed``, ``c.drawCanvas``, ``c.drawPanel``,
// ``c.draft``). The kind says:
//   blocks, drawn      the document's list of blocks, and the draft's list of them as drawn
//   draft, extra()     where a draft is checked, and what else is sent with it
//   grid               {columns, maxHeight}: blocks have positions (``block.grid``). null: they have an order
//   palette            [{id, label, about, glyph}]
//   make(id), size(id) a new block, set up; its size on a grid
//   of(w), label(w)    a block's kind (``data-kind``), and the words for it
//   duplicate(copy, w) optional: names a copy; without it a block has no "Duplicate"
//   panelWhole(panel), panelBlock(panel, w)   what the settings popup holds, for the whole document and for a block
//   opens(w)           optional: whether a block just added is set up straight away
//   opening()          optional: told that a popup is opening
//   title(w)           optional: what a block is called, when not ``w.title``
// ``palette`` may be a function, asked again after every change. With an order, the kind may also say:
//   tabs, tabName(t, i)   the document's list of tabs; a block's ``tab`` is its place in it. One tab's blocks are shown at a time
//   newTab()              a new tab
//   widths                [[columns of 12, words]]: a block has a ``width`` (none: all 12) and they stand side by side, in order
//   placed, mayPlace()    a grid as ``grid`` says one, for a tab marked ``$placed``; whether a tab may be switched to it
// A block or a tab with ``locked`` (words: where it comes from) is shown and not changed.
//   problem(text), count(w, drawn)            a problem as shown on its block; the block's badge
//   reread()           the document was read back from the text
//   words              {untitled, whole (the settings of the whole document), remove, start, unreachable}
// where a list may be one an action gives, and none in force does: said, with where to make one
window.PH.noListAction = () => window.PH.el("p", { class: "muted small", id: "dz-w-none" }, "No action that gives a list is in force. ",
  window.PH.el("a", { href: "/actions/new", target: "_blank" }, "Make one under Actions"), ".");

// what an action's list does with no row: says so (in the words the text gives it), or is not there
window.PH.noRow = (held) => [["", "Say that there is nothing"], ["hide", "Hide the card"],
  ...(held && held !== "hide" ? [[held, `Say “${held}”`]] : [])];

window.PH.canvas = function (root, make) {
  const boot = JSON.parse(document.getElementById("dz-boot").textContent);
  const ROW = 56, GAP = 12;
  let doc = boot.doc;
  let sel = null, mode = "canvas", last = null, timer = null, seq = 0, touched = false, kind = null, B = "", grid = null, COLS = 0;
  const keys = new WeakMap(), views = new Map();
  let nextKey = 1;
  // the settings of a part, and of the whole document, are in the popup (settingsPopup, settingsFields)
  const pop = settingsPopup(root, { id: "dz-panel", body: "dz-set" }), toast = settingsToast(root), F = settingsFields(() => {});
  let panel = pop.body, held = null;   // while the popup is open: what was there as it opened
  let past = [], step_ = 0, typing = null, dragged = false;
  // a value that lives elsewhere, as the fields take one: ``obj.v``
  const bound = (value, on) => ({ get v() { return value; }, set v(x) { value = x; on(x); } });
  let cur = 0;   // the tab shown, where the kind has tabs
  const keyOf = (w) => { if (!keys.has(w)) keys.set(w, nextKey++); return keys.get(w); };
  const $ = (id) => document.getElementById(id);
  const canvas = $("dz-canvas"), status = $("dz-status"), toml = $("dz-toml");
  const form = $("dz-propose"), main = $("dz-main"), code = $("dz-code"), empty = $("dz-empty");

  // a tab that is placed is a grid of its own; else the blocks have an order
  function layout() {
    if (!kind.placed) return;
    const t = tabs()[cur];
    grid = t && t.$placed ? kind.placed : null;
    COLS = grid ? grid.columns : 0;
    canvas.classList.toggle("ordered", !grid);
    if (!grid) canvas.style.height = "";
  }
  // those of a placed tab are kept in the order they are read: top to bottom, then left to right
  function inReadOrder() {
    const at = [], mine = [];
    doc[B].forEach((w, i) => { if (onTab(w)) { at.push(i); mine.push(w); } });
    mine.sort((a, b) => a.grid.y - b.grid.y || a.grid.x - b.grid.x);
    at.forEach((i, n) => { doc[B][i] = mine[n]; });
  }
  // ---- layout: no two blocks overlap; the moved one keeps its place, the others make room, all float up
  const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  function settle(moved) {
    if (!grid) return;
    const ws = doc[B].filter(onTab).sort((a, b) => (a === moved ? -1 : b === moved ? 1 : a.grid.y - b.grid.y || a.grid.x - b.grid.x));
    const done = [];
    for (const w of ws) {
      const g = w.grid;
      g.w = Math.max(1, Math.min(COLS, g.w | 0)); g.x = Math.max(0, Math.min(COLS - g.w, g.x | 0));
      g.h = Math.max(1, Math.min(grid.maxHeight, g.h | 0)); g.y = Math.max(0, g.y | 0);
      while (done.some((d) => overlap(d, g))) g.y++;
      done.push(g);
    }
    const up = doc[B].filter(onTab).sort((a, b) => a.grid.y - b.grid.y || a.grid.x - b.grid.x), above = [];
    for (const w of up) {
      const g = w.grid;
      while (g.y > 0 && !above.some((d) => overlap(d, { ...g, y: g.y - 1 }))) g.y--;
      above.push(g);
    }
  }
  // ---- tabs, and the order of blocks
  const tabs = () => (kind.tabs ? doc[kind.tabs] : null);
  const onTab = (w) => !kind.tabs || w.tab === cur;
  const tabName = (i) => kind.tabName(tabs()[i], i);
  // those a block stands among: all, or those of its tab
  const peers = (w) => doc[B].filter((x) => !kind.tabs || x.tab === w.tab);
  // puts a block before ``before``, or last on tab ``tab`` (before what is locked there)
  function insert(w, tab, before) {
    const list = doc[B].filter((x) => x !== w);
    if (kind.tabs) w.tab = tab;
    const at = before || list.find((x) => x.locked && (!kind.tabs || x.tab === tab));
    list.splice(at ? list.indexOf(at) : list.length, 0, w);
    doc[B] = list;
  }
  // without positions: the block moves ``by`` places in the order
  function shift(w, by) {
    const free = peers(w).filter((x) => !x.locked), i = free.indexOf(w), j = Math.max(0, Math.min(free.length - 1, i + by));
    if (i === j) return;
    const other = free[j];
    doc[B].splice(doc[B].indexOf(w), 1);
    doc[B].splice(doc[B].indexOf(other) + (by > 0 ? 1 : 0), 0, w);
  }
  function showTab(i) {
    cur = i;
    layout();
    if (sel && !onTab(sel)) sel = null;
    drawTabs(); drawCanvas(); drawPanel();
  }
  function toTab(w, i, before) {
    if (kind.placed) {   // it takes the sort of place the tab it goes to gives
      if (tabs()[i].$placed) {
        const under = Math.max(0, ...doc[B].filter((x) => x !== w && x.tab === i && x.grid).map((x) => x.grid.y + x.grid.h));
        w.grid = { x: 0, y: under, w: w.grid ? w.grid.w : w.width || 6, h: w.grid ? w.grid.h : 2 };
        delete w.width;
      } else if (w.grid) unplace(w);
    }
    insert(w, i, before);
    cur = i;
    drawTabs(); drawCanvas(); drawPanel(); changed(true);
    say(describe(w));
  }
  function unplace(w) {
    if (w.grid.w < 12) w.width = w.grid.w; else delete w.width;
    delete w.grid;
  }
  // where a block goes that is dropped at ``x``, ``y``: before the first one there, from the middle up, or, among those side
  // by side, from the middle to the left
  const beside = (v) => v.getBoundingClientRect().width < canvas.clientWidth * 0.75;
  const before_ = (x, y, w) => doc[B].find((o) => {
    const v = views.get(keyOf(o));
    if (o === w || o.locked || !onTab(o) || !v) return false;
    const r = v.getBoundingClientRect();
    if (!beside(v)) return y < r.top + r.height / 2;
    return y < r.top || (y <= r.bottom && x < r.left + r.width / 2);
  });
  // a tab goes from being in order to being placed, or back: the fields stay
  function switchLayout(free) {
    const t = tabs()[cur], mine = doc[B].filter((w) => w.tab === cur);
    if (!!t.$placed === free) return;
    if (free) {   // each starts where it stands now
      let x = 0, y = 0;
      for (const w of mine) {
        const wide = w.width || 12;
        if (x + wide > 12) { x = 0; y += 2; }
        w.grid = { x, y, w: wide, h: 2 };
        x += wide;
        delete w.width;
      }
      t.$placed = 1;
    } else {
      inReadOrder();
      for (const w of doc[B]) if (w.tab === cur) unplace(w);
      delete t.$placed;
    }
    drawTabs(); drawCanvas(); drawPanel(); changed(true);
    say(layoutWords(t));
    const b = $(free ? "dz-lay-free" : "dz-lay-order");
    if (b) b.focus();
  }
  const layoutWords = (t) => (t.$placed
    ? "Placed freely: move and size each field anywhere on this tab. It is read top to bottom, then left to right. Going back to order closes the gaps and keeps the widths."
    : "In order: the fields go left to right, then down. Placed freely, each starts where it stands now.");
  function layoutSwitch(t) {
    const button = (id, words, free) => el("button", { type: "button", id, "aria-pressed": String(!!t.$placed === free),
      onclick: () => switchLayout(free) }, words);
    return el("div", { class: "dz-layout" },
      el("div", { class: "dz-mode", role: "group", "aria-label": "Layout of this tab" },
        button("dz-lay-order", "In order", false), button("dz-lay-free", "Placed freely", true)),
      el("p", { class: "muted small" }, layoutWords(t)));
  }
  const tabBar = el("div", { class: "dz-tabs" });
  function drawTabs() {
    if (!kind.tabs) return;
    const list = tabs();
    cur = Math.max(0, Math.min(cur, list.length - 1));
    layout();
    const focusId = document.activeElement && tabBar.contains(document.activeElement) ? document.activeElement.id : null;
    tabBar.textContent = "";
    const row = el("div", { class: "dz-tablist", role: "group", "aria-label": "Tabs" });
    list.forEach((t, i) => row.append(el("button", { type: "button", class: "dz-tab", id: "dz-tab-" + i, "data-tab": String(i),
      "aria-pressed": String(i === cur), onclick: () => showTab(i),
      ondragover: (ev) => { if (!t.locked && ev.dataTransfer.types.includes("text/x-dz-kind")) ev.preventDefault(); },
      ondrop: (ev) => {
        const k = ev.dataTransfer.getData("text/x-dz-kind");
        if (k && !t.locked) { ev.preventDefault(); add(k, { tab: i }); }
      } }, tabName(i))));
    row.append(el("button", { type: "button", class: "subtle", id: "dz-tab-add", onclick: addTab }, "Add tab"));
    tabBar.append(row);
    const t = list[cur];
    if (!t) return;
    if (t.locked) { tabBar.append(el("p", { class: "muted small" }, t.locked)); return; }
    const free = list.filter((x) => !x.locked).length, held = doc[B].some((x) => x.tab === cur && x.locked);
    const move = (by) => {
      const other = cur + by;
      [list[cur], list[other]] = [list[other], list[cur]];
      for (const x of doc[B]) { if (x.tab === cur) x.tab = other; else if (x.tab === other) x.tab = cur; }
      cur = other;
      drawTabs(); drawCanvas(); changed(true);
      say(`Tab ${tabName(cur)}, ${cur + 1} of ${list.length}.`);
    };
    const nameBox = el("input", { id: "dz-tab-name", value: t.label || "", oninput: (ev) => {
      t.label = ev.target.value;
      const b = $("dz-tab-" + cur);
      if (b) b.textContent = tabName(cur);
      drawCanvas(); drawPanel(); changed();
    } });
    tabBar.append(el("div", { class: "dz-tabset" }, el("label", { for: "dz-tab-name" }, "Tab name"), nameBox,
      cur > 0 ? el("button", { type: "button", class: "subtle", id: "dz-tab-left", onclick: () => move(-1) }, "Move left") : null,
      cur < free - 1 ? el("button", { type: "button", class: "subtle", id: "dz-tab-right", onclick: () => move(1) }, "Move right") : null,
      held ? null : el("button", { type: "button", class: "danger-subtle", id: "dz-tab-remove", onclick: removeTab }, "Remove tab")));
    if (kind.mayPlace && (kind.mayPlace() || t.$placed)) tabBar.append(layoutSwitch(t));
    if (focusId && $(focusId)) $(focusId).focus();
  }
  // a new tab stands after those that can be changed, before those that are locked
  function newTab() {
    const list = tabs(), locked = list.findIndex((t) => t.locked), at = locked < 0 ? list.length : locked;
    for (const x of doc[B]) if (x.tab >= at) x.tab++;
    list.splice(at, 0, kind.newTab());
    return at;
  }
  function addTab() {
    showTab(newTab());
    changed();
    $("dz-tab-name").focus();
    say(`Added a tab, ${cur + 1} of ${tabs().length}.`);
  }
  function removeTab() {
    const n = doc[B].filter((x) => x.tab === cur).length, what = tabName(cur);
    if (n && !window.confirm(`Remove the tab “${what}” and take its ${n} field${n === 1 ? "" : "s"} off the screen?`)) return;
    doc[B] = doc[B].filter((x) => x.tab !== cur);
    for (const x of doc[B]) if (x.tab > cur) x.tab--;
    tabs().splice(cur, 1);
    sel = null;
    showTab(Math.max(0, cur - 1));
    changed();
    say(`Removed the tab ${what}.`);
  }
  const bottom = () => Math.max(0, ...doc[B].filter((w) => onTab(w) && w.grid).map((w) => w.grid.y + w.grid.h));
  function metrics() {
    const width = canvas.clientWidth;
    return { colW: (width + GAP) / COLS, rowH: ROW + GAP };
  }

  // ---- the palette
  let shownPalette = null;
  function palette() {
    const pal = $("dz-palette"), list = typeof kind.palette === "function" ? kind.palette() : kind.palette;
    const ids = JSON.stringify(list.map((p) => p.id));
    if (ids === shownPalette) return;
    shownPalette = ids;
    pal.textContent = "";
    let group;
    for (const p of list) {
      if (p.group && p.group !== group) pal.append(el("h3", { class: "dz-group" }, group = p.group));
      pal.append(el("button", { type: "button", class: "dz-kind", draggable: "true", "data-kind": p.id,
        "aria-label": `Add ${p.label.toLowerCase()}: ${p.about}`, title: p.about,
        onclick: () => add(p.id),
        ondragstart: (ev) => { ev.dataTransfer.setData("text/x-dz-kind", p.id); ev.dataTransfer.effectAllowed = "copy"; } },
        el("span", { class: "dz-glyph", "aria-hidden": "true" }, p.glyph),
        el("span", { class: "dz-kl" }, el("b", {}, p.label), el("small", {}, p.about))));
    }
  }
  canvas.addEventListener("dragover", (ev) => { if (ev.dataTransfer.types.includes("text/x-dz-kind")) { ev.preventDefault(); canvas.classList.add("drop"); } });
  canvas.addEventListener("dragleave", () => canvas.classList.remove("drop"));
  canvas.addEventListener("drop", (ev) => {
    const k = ev.dataTransfer.getData("text/x-dz-kind");
    canvas.classList.remove("drop");
    if (!k) return;
    ev.preventDefault();
    if (!grid) { add(k, { before: before_(ev.clientX, ev.clientY) }); return; }
    const r = canvas.getBoundingClientRect(), m = metrics();
    add(k, { x: Math.floor((ev.clientX - r.left) / m.colW), y: Math.floor((ev.clientY - r.top) / m.rowH) });
  });

  function add(id, at) {
    const before = JSON.stringify(doc), was = cur, w = kind.make(id);
    let tab = at && at.tab !== undefined ? at.tab : cur;
    if (kind.tabs) {
      if (!tabs()[tab] || tabs()[tab].locked) { tab = tabs().findIndex((t) => !t.locked); if (tab < 0) tab = newTab(); }
      w.tab = cur = tab;
      layout();
    }
    if (grid) {
      const [gw, gh] = kind.size(id);
      w.grid = at && at.x !== undefined ? { x: Math.min(Math.max(0, at.x), COLS - gw), y: Math.max(0, at.y), w: gw, h: gh }
        : { x: 0, y: bottom(), w: gw, h: gh };
      doc[B].push(w);
    } else insert(w, tab, at && at.before);
    drawTabs();
    settle(w);
    if (grid && kind.tabs) inReadOrder();
    // a part that is set up as it is added: it is one step with its Done, and Cancel takes it away again
    if (kind.opens && kind.opens(w)) {
      touched = true; schedule();
      openSettings(w, { held: { json: before, at: -1, cur: was, touched: true, added: true }, focus: true });
      return;
    }
    select(w);
    changed();
    const v = views.get(keyOf(w));
    if (v) v.focus();
  }
  const titleOf = (w) => (kind.title ? kind.title(w) : w.title);
  const name = (w) => titleOf(w) || kind.label(w);
  function remove(w) {
    if (w.locked) return;
    doc[B] = doc[B].filter((x) => x !== w);
    settle(null);
    if (grid && kind.tabs) inReadOrder();
    if (sel === w) select(null);
    changed();
    say(`Removed ${name(w)}.`);
  }
  function duplicate(w) {
    const c = JSON.parse(JSON.stringify(w));
    if (grid) c.grid.y = w.grid.y + w.grid.h;
    kind.duplicate(c, w);
    doc[B].push(c);
    settle(c); select(c); changed();
  }

  // ---- the canvas
  function describe(w) {
    const what = `${kind.label(w)}: ${titleOf(w) || "untitled"}.`, g = w.grid;
    if (!grid) {
      const list = peers(w), of = `${what} ${list.indexOf(w) + 1} of ${list.length}`;
      const wide = kind.widths && w.width ? ` ${w.width} of 12 columns.` : "";
      return (kind.tabs ? `${of} on ${tabName(w.tab)}.` : `${of}.`) + wide + (w.locked ? " Locked." : "");
    }
    return `${what} Column ${g.x + 1}, row ${g.y + 1}, ${g.w} wide, ${g.h} high.`;
  }
  function place(w) {
    const v = views.get(keyOf(w));
    if (!v || !onTab(w)) return;
    v.style.gridColumn = !grid && kind.widths ? `span ${w.width || 12}` : "";
    if (grid) {
      v.style.position = ""; v.style.marginBottom = "";
      const m = metrics(), g = w.grid;
      v.style.left = g.x * m.colW + "px"; v.style.top = g.y * m.rowH + "px";
      v.style.width = g.w * m.colW - GAP + "px"; v.style.height = g.h * m.rowH - GAP + "px";
    } else {   // in order: one under the other, or side by side where the kind has widths
      v.style.left = v.style.top = v.style.width = v.style.height = "";
      v.style.position = "relative"; v.style.marginBottom = kind.widths ? "" : GAP + "px";
    }
    v.setAttribute("aria-label", describe(w));
  }
  function drawCanvas() {
    layout();
    const seen = new Set();
    if (grid) {
      const m = metrics();
      canvas.style.setProperty("--colw", m.colW + "px");
      canvas.style.setProperty("--rowh", m.rowH + "px");
      canvas.style.height = Math.max(6, bottom() + 3) * m.rowH + "px";
    }
    const had = document.activeElement;
    doc[B].forEach((w, i) => {
      const k = keyOf(w);
      seen.add(k);
      let v = views.get(k);
      if (!v) { v = card(w); views.set(k, v); canvas.append(v); }
      v.classList.toggle("on", w === sel);
      v.querySelector(".dz-title").textContent = titleOf(w) || kind.words.untitled;
      v.querySelector(".dz-kindl").textContent = kind.label(w);
      v.hidden = !onTab(w);
      place(w);
      // the cards stand in the document's order where that is the order they are read in
      if ((!grid || kind.tabs) && canvas.children[i] !== v) canvas.insertBefore(v, canvas.children[i] || null);
    });
    for (const [k, v] of views) if (!seen.has(k)) { v.remove(); views.delete(k); }
    empty.hidden = doc[B].some(onTab);
    if (typeof kind.palette === "function") palette();
    if ((!grid || kind.tabs) && had && had !== document.activeElement && canvas.contains(had)) had.focus({ preventScroll: true });  // moving it took the focus
  }
  function card(w) {
    const body = el("div", { class: "dz-body", inert: "" }, el("p", { class: "muted" }, "…"));
    const total = el("span", { class: "dz-total badge" });
    const head = el("div", { class: "dz-head" },
      el("span", { class: "dz-grip", "aria-hidden": "true" }, "⠿"),
      el("span", { class: "dz-kindl" }), el("b", { class: "dz-title" }), total,
      el("button", { type: "button", class: "dz-x subtle", "aria-label": kind.words.remove, title: "Remove",
        onpointerdown: (ev) => ev.stopPropagation(), onclick: (ev) => { ev.stopPropagation(); remove(w); } }, "×"));
    const grip = el("span", { class: "dz-resize", "aria-hidden": "true", title: "Drag to resize" });
    const v = el("div", { class: w.locked ? "dz-w locked" : "dz-w", role: "listitem", tabindex: "0", "data-kind": kind.of(w) },
      head, body, grid || kind.placed ? grip : null);
    if (w.locked) { head.querySelector(".dz-x").remove(); total.textContent = w.locked; }
    v.addEventListener("click", () => { if (dragged) return; openSettings(w); });
    v.addEventListener("focus", () => { if (sel !== w) select(w, true); });
    v.addEventListener("keydown", (ev) => keys_(ev, w));
    if (!w.locked || !kind.tabs) {
      head.addEventListener("pointerdown", (ev) => (grid ? drag(ev, w, "move") : slide(ev, w)));
      grip.addEventListener("pointerdown", (ev) => { if (grid) drag(ev, w, "size"); });
    }
    return v;
  }
  function keys_(ev, w) {
    if (ev.target !== views.get(keyOf(w))) return;
    const g = w.grid, d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key];
    if (d) {
      ev.preventDefault();
      if (w.locked) return;
      if (!grid && kind.widths && ev.shiftKey) widen(w, d[0] + d[1]);
      else if (!grid) shift(w, d[0] + d[1]);
      else if (ev.shiftKey) { g.w += d[0]; g.h += d[1]; } else { g.x += d[0]; g.y += d[1]; }
      settle(w);
      if (grid && kind.tabs) inReadOrder();
      drawCanvas(); drawPanel(); changed(true);
      say(describe(w));
    } else if (ev.key === "Enter") { ev.preventDefault(); openSettings(w); } else if (ev.key === "Delete" || ev.key === "Backspace") { ev.preventDefault(); remove(w); }
    else if (ev.key === "Escape") { select(null); }
  }
  const setWidth = (w, n) => { if (n < 12) w.width = n; else delete w.width; };
  // to the next wider or narrower of the kind's widths
  function widen(w, by) {
    const all = kind.widths.map(([n]) => n), now = w.width || 12;
    const next = by > 0 ? all.find((n) => n > now) : all.filter((n) => n < now).pop();
    if (next) setWidth(w, next);
  }
  let dragging = null;
  function drag(ev, w, how) {
    if (ev.button !== 0) return;
    ev.preventDefault();
    select(w, true);
    const v = views.get(keyOf(w)), m = metrics(), start = { ...w.grid }, x0 = ev.clientX, y0 = ev.clientY;
    v.setPointerCapture(ev.pointerId);
    v.classList.add("lifted");
    const ghost = el("div", { class: "dz-ghost", "aria-hidden": "true" });
    canvas.append(ghost);
    dragging = w;
    const showGhost = () => {
      const g = w.grid;
      Object.assign(ghost.style, { left: g.x * m.colW + "px", top: g.y * m.rowH + "px",
        width: g.w * m.colW - GAP + "px", height: g.h * m.rowH - GAP + "px" });
    };
    const moveTo = (e2) => {
      const dx = (e2.clientX - x0) / m.colW, dy = (e2.clientY - y0) / m.rowH, g = w.grid, was = JSON.stringify(g);
      if (how === "move") { g.x = Math.round(start.x + dx); g.y = Math.round(start.y + dy); g.w = start.w; g.h = start.h; }
      else { g.w = Math.round(start.w + dx); g.h = Math.round(start.h + dy); g.x = start.x; g.y = start.y; if (g.x + g.w > COLS) g.w = COLS - g.x; }
      if (JSON.stringify(g) !== was) {
        settle(w);
        for (const o of doc[B]) if (o !== w) place(o);
        canvas.style.height = Math.max(6, bottom() + 3) * m.rowH + "px";
      }
      showGhost();
      // the lifted card follows the pointer; it lands on the ghost's cells
      if (how === "move") { v.style.left = start.x * m.colW + (e2.clientX - x0) + "px"; v.style.top = start.y * m.rowH + (e2.clientY - y0) + "px"; }
      else { v.style.width = Math.max(m.colW - GAP, start.w * m.colW - GAP + (e2.clientX - x0)) + "px";
        v.style.height = Math.max(ROW, start.h * m.rowH - GAP + (e2.clientY - y0)) + "px"; }
    };
    const end = (e2) => {
      v.removeEventListener("pointermove", moveTo); v.removeEventListener("pointerup", end); v.removeEventListener("pointercancel", end);
      v.classList.remove("lifted"); ghost.remove(); dragging = null;
      if (Math.hypot(e2.clientX - x0, e2.clientY - y0) >= 4) noPress();
      // a placed block dropped on another tab goes there
      const tab = kind.tabs && how === "move" && e2.type !== "pointercancel"
        && document.elementsFromPoint(e2.clientX, e2.clientY).find((n) => n.classList.contains("dz-tab"));
      if (tab && !tabs()[+tab.dataset.tab].locked && +tab.dataset.tab !== w.tab) { Object.assign(w.grid, start); toTab(w, +tab.dataset.tab); return; }
      if (kind.tabs) inReadOrder();
      drawCanvas(); drawPanel();
      if (JSON.stringify(start) !== JSON.stringify(w.grid)) { changed(true); say(describe(w)); }
    };
    showGhost();
    v.addEventListener("pointermove", moveTo);
    v.addEventListener("pointerup", end);
    v.addEventListener("pointercancel", end);
  }

  // without positions, a block is dragged between two others, or onto a tab
  function slide(ev, w) {
    if (ev.button !== 0 || ev.target.closest("button")) return;
    ev.preventDefault();
    select(w, true);
    const v = views.get(keyOf(w)), x0 = ev.clientX, y0 = ev.clientY;
    v.setPointerCapture(ev.pointerId);
    let to = null, mark = null, over = null;
    let at_ = null;
    const clear = () => {
      if (mark) mark.remove();
      if (over) over.classList.remove("drop");
      if (at_) at_.classList.remove("dz-before");
      mark = over = at_ = null;
    };
    const moveTo = (e2) => {
      if (!v.classList.contains("lifted") && Math.hypot(e2.clientX - x0, e2.clientY - y0) < 4) return;
      v.classList.add("lifted");
      clear(); to = null;
      const at = document.elementFromPoint(e2.clientX, e2.clientY), tab = at && at.closest(".dz-tab");
      if (tab) {
        const i = +tab.dataset.tab;
        if (!tabs()[i].locked && i !== w.tab) { to = { tab: i }; over = tab; over.classList.add("drop"); }
        return;
      }
      const c = canvas.getBoundingClientRect();
      if (e2.clientX < c.left || e2.clientX > c.right || e2.clientY < c.top || e2.clientY > c.bottom) return;
      const before = before_(e2.clientX, e2.clientY, w), next = before && views.get(keyOf(before));
      to = { tab: w.tab, before };
      if (next && beside(next)) { at_ = next; at_.classList.add("dz-before"); return; }   // (a line of its own would move them all)
      mark = el("div", { class: "dz-mark", "aria-hidden": "true" });
      canvas.insertBefore(mark, next || null);
    };
    const end = (e2) => {
      v.removeEventListener("pointermove", moveTo); v.removeEventListener("pointerup", end); v.removeEventListener("pointercancel", end);
      if (v.classList.contains("lifted")) noPress();
      v.classList.remove("lifted");
      clear();
      if (!to || e2.type === "pointercancel") return;
      const was = doc[B].slice(), from = w.tab;
      if (kind.tabs && to.tab !== from) { toTab(w, to.tab); return; }
      insert(w, to.tab, to.before);
      drawCanvas(); drawPanel();
      if (doc[B].some((x, i) => x !== was[i])) { changed(true); say(describe(w)); }
    };
    v.addEventListener("pointermove", moveTo);
    v.addEventListener("pointerup", end);
    v.addEventListener("pointercancel", end);
  }

  // ---- what is chosen, and its settings
  function select(w, quiet) {
    sel = w;
    if (w && !onTab(w)) { cur = w.tab; drawTabs(); }
    drawCanvas();
    if (!quiet && w) { const v = views.get(keyOf(w)); if (v && document.activeElement !== v) v.focus({ preventScroll: true }); }
  }
  function noPress() { dragged = true; setTimeout(() => { dragged = false; }, 0); }
  // Opens the settings of a block, or of the whole document (``w`` null). Done keeps them, as one step; Cancel and
  // Escape leave the document as it was.
  function openSettings(w, o) {
    o = o || {};
    toast.hide();
    select(w, true);
    held = o.held || { json: JSON.stringify(doc), at: w ? doc[B].indexOf(w) : -1, cur, touched: false };
    if (kind.opening) kind.opening();
    pop.open({ levels: [{ draw(body) {
      panel = body;
      if (sel) return drawBlockPanel(sel);
      kind.panelWhole(body);
      return { title: kind.words.whole, where: kind.words.whole };
    } }], ok: held.added ? "Add" : "Done", focus: o.focus, done: finish, cancel: leave });
  }
  // the document put back as ``json``, with the block and the tab that were chosen
  function restore(json, at, tab) {
    doc = JSON.parse(json);
    for (const [, v] of views) v.remove();
    views.clear();
    cur = tab;
    sel = at >= 0 ? doc[B][at] || null : null;
    drawTabs(); drawCanvas();
    if (last) show(last);
  }
  function backTo(at) {
    const v = at && views.get(keyOf(at));
    (v || settingsB).focus({ preventScroll: true });
  }
  function finish() {
    const h = held;
    held = null;
    if (h.touched) { record(); drawTabs(); drawCanvas(); }
    else if (JSON.stringify(doc) !== h.json) restore(h.json, h.at, h.cur);   // nothing was set: as it was, to the letter
    backTo(sel);
  }
  function leave() {
    const h = held, kept = h.touched ? { json: JSON.stringify(doc), at: sel ? doc[B].indexOf(sel) : -1, cur } : null;
    held = null;
    restore(h.json, h.at, h.cur);
    if (h.touched) schedule();
    backTo(sel);
    if (kept) toast.say("Your changes were left out.", "Bring them back", () => {
      const json = JSON.stringify(doc);
      restore(kept.json, kept.at, kept.cur);
      openSettings(sel, { held: { json, at: h.at, cur: h.cur, touched: true, added: h.added } });
      schedule();
    });
  }
  let uid = 0;
  const nid = () => "dz-f" + (++uid);
  // a control under its words, as the popup's fields are; several controls in a row are named by their first
  function field(label, control, help) {
    const said = help ? el("small", {}, help) : null;
    if (control.matches("input, select, textarea")) return el("label", {}, label, control, said);
    const id = control.id || (control.id = nid());
    return el("div", { class: "dz-field" }, el("label", { for: id }, label), control, said);
  }
  function input(value, on, attrs) {
    return el("input", { value: value == null ? "" : String(value), ...(attrs || {}),
      oninput: (ev) => on(ev.target.value) });
  }
  function choose(options, chosen, on, blank) {
    const s = el("select", { onchange: (ev) => on(ev.target.value) });
    if (blank !== undefined) s.append(el("option", { value: "" }, blank));
    for (const o of options) {
      const [v, l, from] = Array.isArray(o) ? o : [o, o];   // from: the module it came with, drawn by the shared picker
      const opt = el("option", { value: v, "data-from": from || null }, from ? `${l} (from ${from})` : l);
      if (String(v) === String(chosen ?? "")) opt.selected = true;
      s.append(opt);
    }
    return s;
  }
  // the name of the part, as a heading that is typed in
  function title(label, id, value, on) {
    const said = F.name(label, bound(value, on), "v");
    said.querySelector("input").id = id;
    return said;
  }
  const chips = (legend, options, chosen, on) => F.checks(legend, bound(chosen || [], on), "v", options);
  const set = (w, k, v, redraw) => {
    if (v === "" || v === null || v === undefined || (Array.isArray(v) && !v.length)) delete w[k]; else w[k] = v;
    changed();
    if (redraw) drawPanel();
    drawCanvas();
  };
  function drawPanel() { if (pop.isOpen() && !dragging) pop.draw(); }
  function drawBlockPanel(w) {
    kind.panelBlock(panel, w);
    if (kind.tabs && !w.locked) {
      const pick = choose(tabs().map((t, i) => [i, tabName(i)]).filter(([i]) => !tabs()[i].locked), w.tab, (i) => toTab(w, +i));
      pick.id = "dz-to-tab";
      panel.append(field("Tab", pick));
    }
    if (kind.widths && !grid && !w.locked) {
      const now = w.width || 12, said = kind.widths.some(([n]) => n === now) ? kind.widths : [...kind.widths, [now, `${now} columns`]];
      const pick = choose(said, now, (n) => { setWidth(w, +n); drawCanvas(); drawPanel(); changed(true); say(describe(w)); });
      pick.id = "dz-width";
      panel.append(field("Width", pick, "Shift with the arrow keys changes it too."));
    }
    if (grid && !(w.locked && kind.tabs)) placePanel(w);
    if (kind.duplicate) panel.append(F.section(null, null, F.adds([["Duplicate", null, () => { pop.shut(); finish(); duplicate(w); }]])));
    return { title: `${kind.label(w)}: ${name(w)}`, where: kind.label(w),
      remove: w.locked ? null : { label: kind.words.remove, run: () => { pop.shut(); held = null; remove(w); toast.say("Removed.", "Undo", () => step(-1)); settingsB.focus(); } } };
  }
  function placePanel(w) {
    const g = w.grid, num = (k, label, min, max, off) => field(label, input(g[k] + off, (v) => {
      const n = parseInt(v, 10);
      if (Number.isNaN(n)) return;
      g[k] = n - off; settle(w);
      if (kind.tabs) inReadOrder();
      drawCanvas(); changed(true);
    }, { type: "number", min: String(min), max: String(max), id: "dz-g-" + k }));
    panel.append(el("fieldset", { class: "dz-place" }, el("legend", {}, "Place on the grid"),
      el("div", { class: "dz-quad" }, num("x", "Column", 1, COLS, 1), num("y", "Row", 1, 200, 1),
        num("w", "Width", 1, COLS, 0), num("h", "Height", 1, grid.maxHeight, 0)),
      el("small", { class: "muted" }, "Or drag it by its top bar and its corner; on the grid, arrow keys move it and Shift with an arrow resizes it.")));
  }

  // ---- Undo and Redo: a step for each thing done, and one for each Done
  const settingsB = $("dz-settings"), undoB = $("dz-undo"), redoB = $("dz-redo");
  function tools() {
    const on = document.activeElement;
    undoB.disabled = step_ <= 0;
    redoB.disabled = step_ >= past.length - 1;
    if (on === undoB && undoB.disabled) redoB.focus(); else if (on === redoB && redoB.disabled) undoB.focus();
  }
  function record() {
    const on = document.activeElement, json = JSON.stringify(doc);
    if (!past.length || json === past[step_].json) return;
    const box = on && on.matches("textarea, input:not([type=checkbox]):not([type=radio])") ? on : null;  // typing in one box is one step
    const entry = { json, at: sel ? doc[B].indexOf(sel) : -1, cur };
    if (box && box === typing && step_ === past.length - 1) past[step_] = entry;
    else { past.length = step_ + 1; past.push(entry); step_++; }
    typing = box;
    tools();
  }
  function step(by) {
    const to = step_ + by;
    if (to < 0 || to >= past.length || mode !== "canvas") return;
    const { at, cur: tab } = past[by < 0 ? step_ : to];
    step_ = to; typing = null;
    toast.hide();
    restore(past[step_].json, at, tab);
    tools(); schedule();
    say(by < 0 ? "Undone." : "Redone.");
  }
  undoB.addEventListener("click", () => step(-1));
  redoB.addEventListener("click", () => step(1));
  settingsB.addEventListener("click", () => openSettings(null));
  document.addEventListener("keydown", (ev) => {
    if (!(ev.ctrlKey || ev.metaKey) || ev.key.toLowerCase() !== "z" || pop.isOpen()) return;
    if (ev.target.closest && ev.target.closest("input, textarea, select, [contenteditable]")) return;
    ev.preventDefault();
    step(ev.shiftKey ? 1 : -1);
  });

  // ---- drafts: the text, the checks and the preview, from the hub
  // ($was: what a part was set to before another source was picked for it, kept for switching back; never sent)
  function clean() { return JSON.parse(JSON.stringify(doc, (k, v) => (k === "$was" ? undefined : v))); }
  async function post(body) {
    const r = await fetch(kind.draft, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, ...kind.extra() }) });
    return r.json();
  }
  // (while a check is due or under way the canvas is marked as being drawn again: a lesson lights nothing on it until it is still)
  const redrawing = (due) => root.toggleAttribute("data-redrawing", due);
  async function draft() {
    const mine = ++seq;
    redrawing(true);
    status.textContent = "Checking…";
    try {
      const res = await post({ doc: clean() });
      if (mine !== seq) return res;
      last = res;
      show(res);
      return res;
    } catch (err) {
      status.textContent = kind.words.unreachable;
    } finally {
      if (mine === seq && !timer) redrawing(false);
    }
  }
  function show(res) {
    status.textContent = "";
    // a new one whose name nobody has typed yet is told how to name it, not what is wrong with no name
    const unnamed = !boot.locked_id && !(boot.problems || []).length && doc.title === "" && !doc.id;
    const all = res.problems || [], ps = all.filter((p) => !(unnamed && /^(id|title): /.test(p)));
    if (all.length && !touched) status.append(kind.words.start);
    else if (all.length && !ps.length) status.append(`Give it a title under ${kind.words.whole}.`);
    else if (!ps.length) status.append(el("span", { class: "loz done" }, "ready"), " Nova accepts this.");
    else status.append(el("span", { class: "loz bad" }, ps.length + " problem" + (ps.length === 1 ? "" : "s")),
      el("ul", { class: "ed-problems" }, ps.map((p) => el("li", {}, p))));
    (res[kind.drawn] || []).forEach((p, i) => {
      const w = doc[B][i];
      if (!w) return;
      const v = views.get(keyOf(w));
      if (!v) return;
      const body = v.querySelector(".dz-body"), total = v.querySelector(".dz-total");
      if (p.problems) {
        body.textContent = "";
        body.append(el("ul", { class: "dz-wp" }, p.problems.map((x) => el("li", {}, kind.problem(x)))));
        total.textContent = ""; v.classList.add("bad");
      } else {
        body.innerHTML = p.html;  // the server's HTML, escaped there
        total.textContent = kind.count(w, p);
        v.classList.toggle("bad", !!p.bad);
      }
    });
  }
  function changed(soft) {
    touched = true;
    if (held) held.touched = true;   // one step, once Done is pressed
    else { toast.hide(); record(); }
    schedule(soft);
  }
  function schedule(soft) {
    clearTimeout(timer);
    redrawing(true);
    timer = setTimeout(() => { timer = 0; draft(); }, soft ? 150 : 400);
  }
  function say(t) { const s = $("dz-say"); if (s) s.textContent = t; }
  root.append(el("div", { id: "dz-say", class: "visually-hidden", "aria-live": "polite" }));

  // ---- canvas or code
  const modeBtns = root.querySelectorAll(".dz-bar .dz-mode button");
  async function setMode(m) {
    if (m === mode) return;
    if (m === "code") {
      const res = await draft();
      if (!res) return;
      toml.value = res.source || "";
    } else {
      const res = await post({ source: toml.value });
      if (!res.doc) { show(res); return; }
      doc = res.doc; doc[B] = doc[B] || [];
      for (const [, v] of views) v.remove();
      views.clear(); sel = null; kind.reread();
      drawTabs();
      last = res;
    }
    mode = m;
    main.hidden = m === "code"; code.hidden = m !== "code";
    modeBtns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === m)));
    if (m === "canvas") { record(); drawCanvas(); show(last); }
    else toml.focus();
  }
  modeBtns.forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  toml.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => { const res = await post({ source: toml.value }); status.textContent = ""; show({ ...res, [kind.drawn]: [] }); }, 500);
  });

  if (form) form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const by = ev.submitter;   // (which button it was is sent by hand too: "for them and me")
    if (!(by && by.formNoValidate) && !form.reportValidity()) return;
    let source = toml.value;
    if (mode === "canvas") { const res = await draft(); if (!res) return; source = res.source; }
    form.elements.source.value = source;
    if (by && by.name) form.append(el("input", { type: "hidden", name: by.name, value: by.value }));
    HTMLFormElement.prototype.submit.call(form);
  });

  const c = { boot, root, fields: F, bound, title, get doc() { return doc; }, field, input, choose, chips, set, changed, drawCanvas, drawPanel, drawTabs, draft };
  kind = make(c);
  B = kind.blocks;
  grid = kind.grid;
  COLS = grid ? grid.columns : 0;
  doc[B] = doc[B] || [];
  touched = !!doc[B].length;
  if (!grid) canvas.classList.add("ordered");   // no cells to show: one block under another
  if (kind.widths) canvas.classList.add("cols");
  if (kind.tabs) { canvas.before(tabBar); drawTabs(); }
  palette();
  window.addEventListener("resize", () => { if (mode === "canvas") drawCanvas(); });
  drawCanvas();
  settingsB.textContent = kind.words.whole;
  past = [{ json: JSON.stringify(doc), at: -1, cur }];
  tools();
  const deep = /^#w(\d+)$/.exec(location.hash);  // #w2: open with the second widget's settings
  if (deep && doc[B][+deep[1] - 1]) openSettings(doc[B][+deep[1] - 1]);
  if (boot.problems && boot.problems.length) touched = true, show({ problems: boot.problems, [kind.drawn]: [] });
  draft();
};
})();
"""
