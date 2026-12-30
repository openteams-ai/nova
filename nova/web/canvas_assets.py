"""The canvas's script (``canvas_pages.py``): the grid or the order of blocks, the palette, the side panel, the checks while
editing, the text side and saving. It knows no kind of document; a kind's own script calls ``PH.canvas`` with what it says."""

CANVAS_JS = r"""
(function () {
"use strict";
// ------------------------------------------------------------------ the canvas (web/canvas_pages.py)
// What is edited is a document with a list of blocks, set up with pickers. Every change is sent to the kind's draft
// address, which writes the text, checks it and draws each block with the editor's own data. The canvas knows no kind
// of document: what ``make`` returns says it. Keys of the document the canvas does not know are kept as written.
const { el } = window.PH || {};
if (!el) return;

// PH.canvas(root, make): ``make(c)`` returns the kind, with ``c`` what the canvas lends it (``c.doc``, ``c.boot``,
// ``c.field``, ``c.input``, ``c.choose``, ``c.chips``, ``c.set``, ``c.changed``, ``c.drawCanvas``, ``c.drawPanel``,
// ``c.draft``). The kind says:
//   blocks, drawn      the document's list of blocks, and the draft's list of them as drawn
//   draft, extra()     where a draft is checked, and what else is sent with it
//   grid               {columns, maxHeight}: blocks have positions (``block.grid``). null: they have an order
//   palette            [{id, label, about, glyph}]
//   make(id), size(id) a new block, set up; its size on a grid
//   of(w), label(w)    a block's kind (``data-kind``), and the words for it
//   duplicate(copy, w) optional: names a copy; without it a block has no "Duplicate"
//   panelWhole(panel), panelBlock(panel, w)   the side panel, with nothing chosen and with a block
//   problem(text), count(w, drawn)            a problem as shown on its block; the block's badge
//   reread()           the document was read back from the text
//   words              {untitled, whole, remove, start, unreachable}
window.PH.canvas = function (root, make) {
  const boot = JSON.parse(document.getElementById("dz-boot").textContent);
  const ROW = 56, GAP = 12;
  let doc = boot.doc;
  let sel = null, mode = "canvas", last = null, timer = null, seq = 0, touched = false, kind = null, B = "", grid = null, COLS = 0;
  const keys = new WeakMap(), views = new Map();
  let nextKey = 1;
  const keyOf = (w) => { if (!keys.has(w)) keys.set(w, nextKey++); return keys.get(w); };
  const $ = (id) => document.getElementById(id);
  const canvas = $("dz-canvas"), panel = $("dz-panel"), status = $("dz-status"), toml = $("dz-toml");
  const form = $("dz-propose"), main = $("dz-main"), code = $("dz-code"), empty = $("dz-empty");

  // ---- layout: no two blocks overlap; the moved one keeps its place, the others make room, all float up
  const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  function settle(moved) {
    if (!grid) return;
    const ws = doc[B].slice().sort((a, b) => (a === moved ? -1 : b === moved ? 1 : a.grid.y - b.grid.y || a.grid.x - b.grid.x));
    const done = [];
    for (const w of ws) {
      const g = w.grid;
      g.w = Math.max(1, Math.min(COLS, g.w | 0)); g.x = Math.max(0, Math.min(COLS - g.w, g.x | 0));
      g.h = Math.max(1, Math.min(grid.maxHeight, g.h | 0)); g.y = Math.max(0, g.y | 0);
      while (done.some((d) => overlap(d, g))) g.y++;
      done.push(g);
    }
    const up = doc[B].slice().sort((a, b) => a.grid.y - b.grid.y || a.grid.x - b.grid.x), above = [];
    for (const w of up) {
      const g = w.grid;
      while (g.y > 0 && !above.some((d) => overlap(d, { ...g, y: g.y - 1 }))) g.y--;
      above.push(g);
    }
  }
  // without positions: the block moves ``by`` places in the order
  function shift(w, by) {
    const list = doc[B], i = list.indexOf(w), j = Math.max(0, Math.min(list.length - 1, i + by));
    list.splice(j, 0, list.splice(i, 1)[0]);
  }
  const bottom = () => Math.max(0, ...doc[B].map((w) => w.grid.y + w.grid.h));
  function metrics() {
    const width = canvas.clientWidth;
    return { colW: (width + GAP) / COLS, rowH: ROW + GAP };
  }

  // ---- the palette
  function palette() {
    const pal = $("dz-palette");
    for (const p of kind.palette) {
      pal.append(el("button", { type: "button", class: "dz-kind", draggable: "true", "data-kind": p.id,
        "aria-label": `Add ${p.label.toLowerCase()}: ${p.about}`,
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
    const r = canvas.getBoundingClientRect(), m = metrics();
    add(k, { x: Math.floor((ev.clientX - r.left) / m.colW), y: Math.floor((ev.clientY - r.top) / m.rowH) });
  });

  function add(id, at) {
    const w = kind.make(id);
    if (grid) {
      const [gw, gh] = kind.size(id);
      w.grid = at ? { x: Math.min(Math.max(0, at.x), COLS - gw), y: Math.max(0, at.y), w: gw, h: gh }
        : { x: 0, y: bottom(), w: gw, h: gh };
    }
    doc[B].push(w);
    settle(w);
    select(w);
    changed();
    const v = views.get(keyOf(w));
    if (v) v.focus();
  }
  const name = (w) => w.title || kind.label(w);
  function remove(w) {
    doc[B] = doc[B].filter((x) => x !== w);
    settle(null);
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
    const what = `${kind.label(w)}: ${w.title || "untitled"}.`, g = w.grid;
    if (!grid) return `${what} ${doc[B].indexOf(w) + 1} of ${doc[B].length}.`;
    return `${what} Column ${g.x + 1}, row ${g.y + 1}, ${g.w} wide, ${g.h} high.`;
  }
  function place(w) {
    const v = views.get(keyOf(w));
    if (!v) return;
    if (grid) {
      const m = metrics(), g = w.grid;
      v.style.left = g.x * m.colW + "px"; v.style.top = g.y * m.rowH + "px";
      v.style.width = g.w * m.colW - GAP + "px"; v.style.height = g.h * m.rowH - GAP + "px";
    } else { v.style.position = "relative"; v.style.marginBottom = GAP + "px"; }  // one under the other, in order
    v.setAttribute("aria-label", describe(w));
  }
  function drawCanvas() {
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
      v.querySelector(".dz-title").textContent = w.title || kind.words.untitled;
      v.querySelector(".dz-kindl").textContent = kind.label(w);
      place(w);
      // without positions the cards stand in the document's order
      if (!grid && canvas.children[i] !== v) canvas.insertBefore(v, canvas.children[i] || null);
    });
    for (const [k, v] of views) if (!seen.has(k)) { v.remove(); views.delete(k); }
    empty.hidden = doc[B].length > 0;
    if (!grid && had && had !== document.activeElement && canvas.contains(had)) had.focus({ preventScroll: true });  // moving it took the focus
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
    const v = el("div", { class: "dz-w", role: "listitem", tabindex: "0", "data-kind": kind.of(w) }, head, body, grid ? grip : null);
    v.addEventListener("click", () => select(w));
    v.addEventListener("focus", () => { if (sel !== w) select(w, true); });
    v.addEventListener("keydown", (ev) => keys_(ev, w));
    if (grid) {
      head.addEventListener("pointerdown", (ev) => drag(ev, w, "move"));
      grip.addEventListener("pointerdown", (ev) => drag(ev, w, "size"));
    }
    return v;
  }
  function keys_(ev, w) {
    if (ev.target !== views.get(keyOf(w))) return;
    const g = w.grid, d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key];
    if (d) {
      ev.preventDefault();
      if (!grid) shift(w, d[0] + d[1]);
      else if (ev.shiftKey) { g.w += d[0]; g.h += d[1]; } else { g.x += d[0]; g.y += d[1]; }
      settle(w); drawCanvas(); drawPanel(); changed(true);
      say(describe(w));
    } else if (ev.key === "Delete" || ev.key === "Backspace") { ev.preventDefault(); remove(w); }
    else if (ev.key === "Escape") { select(null); }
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
    const end = () => {
      v.removeEventListener("pointermove", moveTo); v.removeEventListener("pointerup", end); v.removeEventListener("pointercancel", end);
      v.classList.remove("lifted"); ghost.remove(); dragging = null;
      drawCanvas(); drawPanel();
      if (JSON.stringify(start) !== JSON.stringify(w.grid)) { changed(true); say(describe(w)); }
    };
    showGhost();
    v.addEventListener("pointermove", moveTo);
    v.addEventListener("pointerup", end);
    v.addEventListener("pointercancel", end);
  }

  // ---- the side panel
  function select(w, quiet) {
    sel = w;
    drawCanvas();
    drawPanel();
    if (!quiet && w) { const v = views.get(keyOf(w)); if (v && document.activeElement !== v) v.focus({ preventScroll: true }); }
  }
  let uid = 0;
  const nid = () => "dz-f" + (++uid);
  function field(label, control, help) {
    const id = control.id || (control.id = nid());
    return el("div", { class: "dz-field" }, el("label", { for: id }, label), control,
      help ? el("small", { class: "help muted" }, help) : null);
  }
  function input(value, on, attrs) {
    return el("input", { value: value == null ? "" : String(value), ...(attrs || {}),
      oninput: (ev) => on(ev.target.value) });
  }
  function choose(options, chosen, on, blank) {
    const s = el("select", { onchange: (ev) => on(ev.target.value) });
    if (blank !== undefined) s.append(el("option", { value: "" }, blank));
    for (const o of options) {
      const [v, l] = Array.isArray(o) ? o : [o, o];
      const opt = el("option", { value: v }, l);
      if (String(v) === String(chosen ?? "")) opt.selected = true;
      s.append(opt);
    }
    return s;
  }
  function chips(legend, options, chosen, on) {
    const set = new Set(chosen || []);
    return el("fieldset", { class: "choices dz-chips" }, el("legend", {}, legend),
      options.map(([v, l]) => el("label", { class: "radio" },
        el("input", { type: "checkbox", value: v, checked: set.has(v), onchange: (ev) => {
          if (ev.target.checked) set.add(v); else set.delete(v);
          on(options.map((o) => o[0]).filter((x) => set.has(x)));
        } }), l)));
  }
  const set = (w, k, v, redraw) => {
    if (v === "" || v === null || v === undefined || (Array.isArray(v) && !v.length)) delete w[k]; else w[k] = v;
    changed();
    if (redraw) drawPanel();
    drawCanvas();
  };
  function drawPanel() {
    if (dragging) return;
    const focusId = document.activeElement && panel.contains(document.activeElement) ? document.activeElement.id : null;
    panel.textContent = "";
    if (!sel) kind.panelWhole(panel); else drawBlockPanel(sel);
    if (focusId && $(focusId)) $(focusId).focus();
  }
  function drawBlockPanel(w) {
    panel.append(el("div", { class: "dz-ph" }, el("h2", {}, kind.label(w)),
      el("button", { type: "button", class: "subtle", onclick: () => select(null) }, kind.words.whole),
      kind.duplicate ? el("button", { type: "button", class: "subtle", onclick: () => duplicate(w) }, "Duplicate") : null,
      el("button", { type: "button", class: "danger-subtle", onclick: () => remove(w) }, "Remove")));
    kind.panelBlock(panel, w);
    if (grid) placePanel(w);
  }
  function placePanel(w) {
    const g = w.grid, num = (k, label, min, max, off) => field(label, input(g[k] + off, (v) => {
      const n = parseInt(v, 10);
      if (Number.isNaN(n)) return;
      g[k] = n - off; settle(w); drawCanvas(); changed(true);
    }, { type: "number", min: String(min), max: String(max), id: "dz-g-" + k }));
    panel.append(el("fieldset", { class: "dz-place" }, el("legend", {}, "Place on the grid"),
      el("div", { class: "dz-quad" }, num("x", "Column", 1, COLS, 1), num("y", "Row", 1, 200, 1),
        num("w", "Width", 1, COLS, 0), num("h", "Height", 1, grid.maxHeight, 0)),
      el("small", { class: "muted" }, "Or drag it by its top bar and its corner; on the grid, arrow keys move it and Shift with an arrow resizes it.")));
  }

  // ---- drafts: the text, the checks and the preview, from the hub
  function clean() { return JSON.parse(JSON.stringify(doc)); }
  async function post(body) {
    const r = await fetch(kind.draft, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, ...kind.extra() }) });
    return r.json();
  }
  async function draft() {
    const mine = ++seq;
    status.textContent = "Checking…";
    try {
      const res = await post({ doc: clean() });
      if (mine !== seq) return res;
      last = res;
      show(res);
      return res;
    } catch (err) {
      status.textContent = kind.words.unreachable;
    }
  }
  function show(res) {
    status.textContent = "";
    const ps = res.problems || [];
    if (ps.length && !touched) status.append(kind.words.start);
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
        v.classList.remove("bad");
      }
    });
  }
  function changed(soft) {
    touched = true;
    clearTimeout(timer);
    timer = setTimeout(draft, soft ? 150 : 400);
  }
  function say(t) { const s = $("dz-say"); if (s) s.textContent = t; }
  root.append(el("div", { id: "dz-say", class: "visually-hidden", "aria-live": "polite" }));

  // ---- canvas or code
  const modeBtns = root.querySelectorAll(".dz-mode button");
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
      last = res;
    }
    mode = m;
    main.hidden = m === "code"; code.hidden = m !== "code";
    modeBtns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === m)));
    if (m === "canvas") { drawCanvas(); drawPanel(); show(last); }
    else toml.focus();
  }
  modeBtns.forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  toml.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => { const res = await post({ source: toml.value }); status.textContent = ""; show({ ...res, [kind.drawn]: [] }); }, 500);
  });

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const by = ev.submitter;   // (which button it was is sent by hand too: "for them and me")
    if (!form.reportValidity()) return;
    let source = toml.value;
    if (mode === "canvas") { const res = await draft(); if (!res) return; source = res.source; }
    form.elements.source.value = source;
    if (by && by.name) form.append(el("input", { type: "hidden", name: by.name, value: by.value }));
    HTMLFormElement.prototype.submit.call(form);
  });

  const c = { boot, root, get doc() { return doc; }, field, input, choose, chips, set, changed, drawCanvas, drawPanel, draft };
  kind = make(c);
  B = kind.blocks;
  grid = kind.grid;
  COLS = grid ? grid.columns : 0;
  doc[B] = doc[B] || [];
  touched = !!doc[B].length;
  palette();
  window.addEventListener("resize", () => { if (mode === "canvas") drawCanvas(); });
  drawCanvas();
  drawPanel();
  const deep = /^#w(\d+)$/.exec(location.hash);  // #w2: open with the second widget chosen
  if (deep && doc[B][+deep[1] - 1]) select(doc[B][+deep[1] - 1], true);
  if (boot.problems && boot.problems.length) touched = true, show({ problems: boot.problems, [kind.drawn]: [] });
  draft();
};
})();
"""
