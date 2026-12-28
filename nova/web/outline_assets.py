"""The stylesheet and script of the outline (``outline.py``): the folded tree of spaces. Appended to the page's own
(``assets.py``). It uses the page's variables, so the light and dark themes and an organization's colours carry over."""

OUTLINE_CSS = r"""
/* ---- the folded tree: <div class="otree"> a bar, then nested <ul class="ot-list"> of <li class="ot-node">. The outline of spaces
   (outline.py) and the navigator column beside a record (records_pages.py navigator) are this one tree; the column only
   narrows it (.ot-nav) */
.otree{max-width:880px;border:1px solid var(--border);border-radius:var(--radius);background:var(--surface)}
.ot-bar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px;padding:6px 8px 6px 16px;
border-bottom:1px solid var(--border);background:var(--sunken);border-radius:var(--radius) var(--radius) 0 0}
.ot-sum{font-size:12px;line-height:16px;font-weight:600;color:var(--subtlest)}
.ot-ctl{display:flex;gap:2px}.ot-ctl .btn{height:28px;padding:0 8px;font-size:13px}
.otree ul.ot-list{list-style:none;margin:0;padding:0}
.otree .ot-top{padding:8px}
/* one indent per level (12px and the line), here and in the column: the line runs under the parent's chevron */
.otree .ot-node>details>ul.ot-list{position:relative;margin:0 0 0 8px;padding:0 0 0 4px;border-left:1px solid var(--line)}
.otree .ot-top>.ot-node+.ot-node{margin-top:2px}
.ot-node{position:relative}
.ot-row{display:flex;align-items:center;gap:4px;min-height:30px;box-sizing:border-box;padding:2px 4px 2px 0;
border-radius:var(--radius-md);color:var(--fg);cursor:default;list-style:none;position:relative}
summary.ot-row{cursor:pointer}summary.ot-row::-webkit-details-marker{display:none}
.ot-row:hover{background:var(--neutral)}
.ot-row:focus-within{box-shadow:inset 0 0 0 2px var(--focus);background:var(--neutral)}
.ot-row.on{background:var(--selected-bg);box-shadow:inset 2px 0 0 var(--selected-fg)}
.ot-row.on:focus-within{box-shadow:inset 0 0 0 2px var(--focus)}
.ot-row.on .ot-title{color:var(--selected-fg);font-weight:600}
.ot-chev{flex:none;width:16px;height:20px;position:relative;color:var(--subtlest)}
.ot-chev::before{content:"";position:absolute;left:4px;top:6px;width:6px;height:6px;box-sizing:border-box;
border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:rotate(-45deg);
transition:transform .15s ease}
.ot-leaf .ot-chev::before{display:none}
details[open]>summary .ot-chev::before{transform:rotate(45deg);top:5px}
summary.ot-row:hover .ot-chev{color:var(--fg)}
.ot-name{display:flex;align-items:center;gap:5px;flex:0 1 auto;min-width:0;padding:3px 4px;border-radius:var(--radius-sm);
color:var(--fg);text-decoration:none;outline:none}
.ot-name:hover{text-decoration:none}.ot-name:hover .ot-title{text-decoration:underline;text-underline-offset:2px}
/* the key, smaller and muted (the same in both places; the column drops it when it is narrow, below); the title may take
   two lines before it is cut, its whole text in the tooltip */
.ot-name .key{flex:none;font-size:11px;line-height:16px;font-weight:500;color:var(--subtle)}
.ot-title{min-width:0;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;text-overflow:ellipsis;overflow-wrap:normal;word-break:normal;line-height:18px}
.ot-ico{flex:none;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.ot-space .ot-ico{color:var(--brand)}.ot-folder .ot-ico{color:var(--warning-icon)}
.ot-page .ot-ico{color:var(--subtlest)}.ot-document .ot-ico{color:var(--discovery)}
.ot-node.ot-space>details>summary .ot-title{font-weight:600}
.ot-space>details>summary.ot-row{min-height:36px}
/* a state is a small coloured dot (its name is its tooltip and its accessible name); a package's "Locked" shows once, on it */
.ot-dot{flex:none;width:9px;height:9px;border-radius:50%;margin:0 4px;background:var(--loz-default-fg,var(--subtle))}
.ot-dot.inprogress,.ot-dot.prog{background:var(--loz-inprogress-fg)}.ot-dot.success,.ot-dot.done{background:var(--loz-success-fg)}
.ot-dot.removed,.ot-dot.bad{background:var(--loz-removed-fg)}.ot-dot.moved,.ot-dot.wait{background:var(--loz-moved-fg)}
.ot-dot.new{background:var(--loz-new-fg)}
.ot-row .ot-lock{flex:none;margin-left:4px}
.ot-n{flex:none;margin-left:auto;min-width:20px;padding:0 6px;box-sizing:border-box;border-radius:10px;background:var(--neutral);
color:var(--subtle);font-size:11px;line-height:18px;font-weight:600;text-align:center}
/* the buttons a row shows on hover lie over its end: every row keeps that much clear of its title all the time (by which
   buttons it has: --ot-plus for the "+", --ot-move for that and those that move the row), so a title reads the same with
   the pointer on it as without, and no row changes height under it. The room is an empty box at the end of the row, the
   count beside it (it steps aside on hover); where a row is very narrow it takes no more than two fifths, so some of the
   title is always left */
.ot-node{--ot-plus:0px;--ot-move:0px}
.ot-node:has(>.ot-add){--ot-plus:32px}
.ot-node:has(>.ot-tools>*){--ot-move:62px}
.ot-node:has(>.ot-tools>.ot-pick){--ot-move:84px}
.ot-node:has(>.ot-tools>.ot-pick~.ot-away){--ot-move:114px}
.ot-row::after{content:"";order:1;flex:none;margin-left:-4px;--room:min(max(var(--ot-plus),var(--ot-move)),40%);width:var(--room)}
.ot-row:has(>.ot-n)::after{width:max(0px,var(--room) - 24px)}
.ot-row>.ot-n{order:2}
.ot-row .ot-dot+.ot-n,.ot-row .ot-name+.ot-n{margin-left:auto}
.ot-row:has(.ot-dot,.ot-lock) .ot-n{margin-left:8px}.ot-row .ot-name+.ot-dot{margin-right:auto}
.ot-empty{padding:6px 8px 6px 4px;color:var(--subtlest);font-size:13px;line-height:20px;font-style:italic}
/* the "+" of a row: one menu of what may be made in it, over the end of the row where its count is (the count steps aside) */
.otree .ot-add{position:absolute;top:0;right:4px;height:30px;display:flex;align-items:center;opacity:0}
.ot-space>.ot-add{height:36px}
.ot-plus{display:flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:var(--radius-sm);cursor:pointer;
color:var(--subtle);background:var(--surface);box-shadow:inset 0 0 0 1px var(--border);list-style:none;outline:none}
.ot-plus::-webkit-details-marker{display:none}
.ot-plus svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round}
.ot-plus:hover{background:var(--neutral);color:var(--fg)}
.ot-plus:focus-visible{box-shadow:inset 0 0 0 2px var(--focus);color:var(--fg)}
.ot-node:has(>details>summary.ot-row:hover)>.ot-add,.ot-node:has(>details>summary.ot-row:focus-within)>.ot-add,
.ot-leaf:hover>.ot-add,.ot-leaf:focus-within>.ot-add,.ot-add:hover,.ot-add:focus-within,.ot-add[open]{opacity:1}
.ot-add[open]{z-index:5}
.ot-node:has(>.ot-add):has(>details>summary.ot-row:hover,>details>summary.ot-row:focus-within,>.ot-add:hover,>.ot-add:focus-within,>.ot-add[open])>details>summary .ot-n{visibility:hidden}
.otree .ot-menu{right:0;left:auto;width:max-content;min-width:0;max-width:260px;padding:4px;top:calc(100% - 2px)}
.otree .ot-menu li{list-style:none}
.otree .ot-menu a{display:block;padding:4px 8px;border-radius:var(--radius-sm);white-space:nowrap;color:var(--fg)}
.otree .ot-menu a:hover{background:var(--neutral);text-decoration:none}
@media (hover:none){.otree .ot-add{opacity:1}}
@media (max-width:640px){
  .ot-bar{padding-left:12px}.otree .ot-top{padding:4px}
  .ot-name{padding:3px 2px}
}
/* ---- the column beside a record: the same tree, narrower (nova/web/records_pages.py navigator) */
.subnav:has(.otree){padding-top:0}
.otree.ot-nav{max-width:none;border:0;border-radius:0;background:transparent}
.ot-nav .ot-bar{position:sticky;top:0;z-index:4;padding:12px 0 6px 8px;border-bottom:0;border-radius:0;background:var(--header);justify-content:flex-start}
.ot-nav .ot-bar .ot-ctl .btn{padding:0 6px}
.ot-nav .ot-bar details.nav-new{margin-left:auto;flex:none}
.ot-nav .ot-bar details.nav-new>summary.btn{height:28px;padding:0 8px;font-size:13px;white-space:nowrap}
.subnav .nav-menu{right:0;left:auto;width:220px;min-width:0;padding:4px}
.subnav .nav-menu li{list-style:none}
.subnav .nav-menu a{white-space:nowrap}
.subnav .nav-menu .nav-head{padding:4px 8px 2px;font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.ot-nav .ot-top{padding:0}
.ot-nav .ot-top>.ot-node+.ot-node{margin-top:0}
.subnav .ot-nav a.ot-name{color:var(--fg);padding:3px 4px}
/* a column too narrow for a title and its key gives the room to the title (the tooltip keeps the key) */
.otree.ot-nav{container-type:inline-size}
@container (max-width:280px){.ot-nav .ot-name .key{display:none}}
/* narrower still, the title comes before the buttons that move a row: with the pointer only the "+" shows (the row is still
   dragged, and moved from its own page); the keyboard, and a selection under way, still show them */
@container (max-width:240px){
  .ot-nav .ot-row::after{--room:var(--ot-plus)}
  .ot-nav:not(.ot-selecting) .ot-tools:not(:focus-within){opacity:0!important;pointer-events:none}
}
/* ---- a row dragged to another place (OUTLINE_JS): the grip shows on a row that may be moved; a place that takes it lights up,
   one that refuses it is dimmed (its reason is its tooltip and is said in the notice); the notice says what moved, with Undo */
.ot-grip{flex:none;width:8px;height:14px;margin-left:-8px;opacity:0;cursor:grab;pointer-events:none;
background:radial-gradient(circle,var(--subtlest) 1.2px,transparent 1.5px) 0 0/4px 5px}
.ot-row:hover>.ot-grip,.ot-row:focus-within>.ot-grip{opacity:.8}
@media (hover:none){.ot-grip{opacity:.5}}
a.ot-name[data-move]{cursor:grab}
.ot-row.ot-drag-from{opacity:.5}
.ot-row.ot-over{background:var(--selected-bg);box-shadow:inset 0 0 0 2px var(--selected-fg)}
.ot-row.ot-nodrop{opacity:.45;cursor:not-allowed}
.ot-row.ot-nodrop.ot-over{background:var(--neutral);box-shadow:inset 0 0 0 2px var(--removed-fg,var(--border))}
.ot-note{position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:60;max-width:min(640px,calc(100vw - 24px));
display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;padding:8px 14px;border-radius:var(--radius-md);
background:var(--surface);color:var(--fg);box-shadow:0 0 0 1px var(--border),0 6px 20px rgba(0,0,0,.18);font-size:14px;line-height:20px}
.ot-note.error{box-shadow:0 0 0 2px var(--loz-removed-fg,#c9372c),0 6px 20px rgba(0,0,0,.18)}
.ot-note a,.ot-note button{color:var(--link,var(--brand));background:none;border:0;padding:0;font:inherit;cursor:pointer;text-decoration:underline}
dialog.ot-confirm{border:0;border-radius:var(--radius-md);padding:16px 18px;max-width:420px;background:var(--surface);color:var(--fg);box-shadow:0 0 0 1px var(--border),0 10px 30px rgba(0,0,0,.25)}
dialog.ot-confirm::backdrop{background:rgba(0,0,0,.35)}
dialog.ot-confirm p{margin:0 0 12px}.ot-confirm .ot-actions{display:flex;gap:8px;justify-content:flex-end}
/* "Move to…" and the box that selects a row to move with others (beside the row, as the "+" is); the bar says what is selected */
.otree .ot-tools{position:absolute;top:0;right:34px;height:30px;display:flex;align-items:center;gap:6px;opacity:0}
.ot-node:has(>details>summary.ot-row:hover)>.ot-tools,.ot-node:has(>details>summary.ot-row:focus-within)>.ot-tools,
.ot-leaf:hover>.ot-tools,.ot-leaf:focus-within>.ot-tools,.ot-tools:hover,.ot-tools:focus-within,.otree.ot-selecting .ot-tools{opacity:1}
.ot-node:has(>.ot-tools):has(>details>summary.ot-row:hover,>details>summary.ot-row:focus-within,>.ot-tools:hover,>.ot-tools:focus-within)>details>summary .ot-n{visibility:hidden}
.ot-pick{width:16px;height:16px;margin:0;cursor:pointer}
.ot-moveto,.ot-away{display:flex;align-items:center;justify-content:center;width:24px;height:24px;padding:0;border:0;border-radius:var(--radius-sm);cursor:pointer;
color:var(--subtle);background:var(--surface);box-shadow:inset 0 0 0 1px var(--border)}
.ot-moveto svg,.ot-away svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.ot-moveto:hover,.ot-away:hover{background:var(--neutral);color:var(--fg)}.ot-moveto:focus-visible,.ot-away:focus-visible,.ot-pick:focus-visible{outline:2px solid var(--focus);outline-offset:1px}
.ot-row.ot-picked{background:var(--selected-bg)}
.ot-selbar{display:none;align-items:center;gap:4px 12px;padding:6px 12px;border-bottom:1px solid var(--border);background:var(--selected-bg);font-size:13px}
.otree.ot-selecting>.ot-selbar{display:flex}
.ot-selbar button{color:var(--link,var(--brand));background:none;border:0;padding:0;font:inherit;cursor:pointer;text-decoration:underline}
dialog.ot-picker{border:0;border-radius:var(--radius-md);padding:16px 18px;width:min(460px,calc(100vw - 32px));background:var(--surface);color:var(--fg);box-shadow:0 0 0 1px var(--border),0 10px 30px rgba(0,0,0,.25)}
dialog.ot-picker::backdrop{background:rgba(0,0,0,.35)}
.ot-picker h2{margin:0 0 8px;font-size:16px;line-height:22px}.ot-picker input[type=search]{width:100%;box-sizing:border-box;margin:0 0 8px}
.ot-picker select{width:100%;box-sizing:border-box}.ot-picker .ot-actions{display:flex;gap:8px;justify-content:flex-end;margin-top:12px}
.ot-note span.ot-line{display:block}
@media (hover:none){.otree .ot-tools{opacity:1}}
.ot-still .ot-chev::before{transition:none}
@media (prefers-reduced-motion:reduce){.ot-chev::before{transition:none}}
"""

OUTLINE_JS = r"""
// The folded tree (outline.py; the outline of spaces and the column beside a record): what is open is kept in the browser for each tree, Expand all and Collapse all, and
// the arrow keys (Up and Down move, Right opens or goes in, Left closes or goes out, Home and End). The server draws it
// folded with <details> inside nested lists (native semantics, no tree roles: the focus moves between the links, which a tree role would not hold), so it also works without this; here the links alone take the Tab key (one stop, then the arrows).
(function () {
  function init(tree) {
    const key = "nova.tree:" + (NovaPfx.prefix || "") + ":" + (tree.dataset.tree || "");
    const nodes = () => Array.from(tree.querySelectorAll("details[data-id]"));
    let mute = false, saving = 0;
    const read = () => { try { return JSON.parse(localStorage.getItem(key) || "null"); } catch (_) { return null; } };
    const save = () => {
      clearTimeout(saving);
      saving = setTimeout(() => {
        try { localStorage.setItem(key, JSON.stringify(nodes().filter((d) => d.open).map((d) => d.dataset.id))); } catch (_) { /* private window */ }
      }, 50);
    };
    const was = read();
    if (was) { const set = new Set(was); nodes().forEach((d) => { if (!d.hasAttribute("open")) d.open = set.has(d.dataset.id); }); }
    tree.addEventListener("toggle", () => { if (!mute) save(); }, true);
    tree.querySelectorAll("[data-ot]").forEach((b) => b.addEventListener("click", () => {
      const all = b.dataset.ot === "expand";
      nodes().forEach((d) => { d.open = all; });
      save();
      fit();
    }));
    const links = () => Array.from(tree.querySelectorAll("a.ot-name"));
    const shown = (a) => {
      for (let d = a.closest("ul").closest("details[data-id]"); d; d = d.parentElement.closest("details[data-id]")) if (!d.open) return false;
      return true;
    };
    const detail = (a) => { const li = a.closest("li"); return li && li.firstElementChild && li.firstElementChild.tagName === "DETAILS" ? li.firstElementChild : null; };
    const parentLink = (a) => { const d = a.closest("ul").closest("details[data-id]"); return d ? d.querySelector("a.ot-name") : null; };
    let stop = tree.querySelector("a.ot-name[aria-current]") || tree.querySelector("a.ot-name");
    const plus = (a) => { const li = a && a.closest("li"); return li ? li.querySelector(":scope > .ot-add > summary") : null; };
    const tools = (a) => { const li = a && a.closest("li"); return li ? Array.from(li.querySelectorAll(":scope > .ot-tools > :not(form), :scope > .ot-tools > form > button")) : []; };
    const mark = (a) => {   // the tab stop: the row's link, and after it that row's box, "Move to…" and what puts it aside, then its "+"
      const p = plus(stop); if (p) p.tabIndex = -1;
      tools(stop).forEach((t) => { t.tabIndex = -1; });
      if (stop) stop.tabIndex = -1; stop = a;
      if (a) a.tabIndex = 0;
      const q = plus(a); if (q) q.tabIndex = 0;
      tools(a).forEach((t) => { t.tabIndex = 0; });
    };
    function fit() {   // the tab stop is on a link that can be seen
      links().forEach((a) => { a.tabIndex = -1; });
      tree.querySelectorAll("summary, .ot-tools > :not(form), .ot-tools > form > button").forEach((s) => { s.tabIndex = -1; });
      if (stop && !shown(stop)) { let up = parentLink(stop); while (up && !shown(up)) up = parentLink(up); stop = up || links()[0]; }
      if (stop) { stop.tabIndex = 0; const q = plus(stop); if (q) q.tabIndex = 0; tools(stop).forEach((t) => { t.tabIndex = 0; }); }
    }
    fit();
    const here = tree.querySelector("a.ot-name[aria-current]"), box = here && tree.closest(".subnav");
    if (box) {   // a column beside a record: the current record is in view, in the column only (never the page)
      const r = here.getBoundingClientRect(), b = box.getBoundingClientRect();
      if (r.top < b.top + 56 || r.bottom > b.bottom - 16) box.scrollTop += r.top - b.top - box.clientHeight / 3;
    }
    requestAnimationFrame(() => requestAnimationFrame(() => tree.classList.remove("ot-still")));   // what was restored does not animate
    tree.addEventListener("toggle", fit, true);   // open or shut is the <details>' own state: no tree roles to keep in step
    tree.addEventListener("focusin", (ev) => { if (ev.target.matches && ev.target.matches("a.ot-name")) mark(ev.target); });
    const mover = dragging(tree);
    tree.addEventListener("keydown", (ev) => {
      const a = ev.target;
      if (!a.matches || !a.matches("a.ot-name") || ev.altKey || ev.ctrlKey || ev.metaKey) return;
      if ((ev.key === "m" || ev.key === "M") && a.dataset.move) { ev.preventDefault(); mover.ask(a.dataset.move); return; }   // "Move to…", by keyboard
      const vis = links().filter(shown), i = vis.indexOf(a), d = detail(a);
      let to = null;
      if (ev.key === "ArrowDown") to = vis[i + 1];
      else if (ev.key === "ArrowUp") to = vis[i - 1];
      else if (ev.key === "Home") to = vis[0];
      else if (ev.key === "End") to = vis[vis.length - 1];
      else if (ev.key === "ArrowRight" && d) { if (!d.open) d.open = true; else to = d.querySelector("ul a.ot-name"); }
      else if (ev.key === "ArrowLeft") { if (d && d.open) d.open = false; else to = parentLink(a); }
      else return;
      ev.preventDefault();
      if (to) to.focus();
    });
  }
  function menus() {   // the "+" of a row and the "+ New" of the column beside a record close on a choice, an outside click or Escape
    const open = () => Array.from(document.querySelectorAll("details.nav-new[open], details.ot-add[open]"));
    document.addEventListener("click", (ev) => { open().forEach((d) => { if (!d.contains(ev.target) || ev.target.closest("a")) d.open = false; }); });
    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape") return;
      open().forEach((d) => { d.open = false; const s = d.querySelector("summary"); if (s) s.focus(); });
    });
  }
  // ---- a row dragged to another place: a record is moved by dropping its row on one that may hold it, a space, a folder or a record it
  // may sit under (Hub.place: no new version).
  // The server draws which rows may be moved (data-move, data-type) and which rows are places (data-place), with the types each
  // takes (data-takes), those it refuses now and why (data-refuses, from Places.problem), and once on the tree the words for a
  // place that never holds a type (data-not-a-place); the page adds what the tree itself says (a place is never the row
  // dragged or inside it). The drop is asked of the server, which checks again and answers in JSON: the path it is in now, or
  // why not. Another space asks first. After a move the tree is drawn again, and a notice says what moved, with Undo (a second move).
  let note = null, noteTimer = 0;
  function say(text, error, undo, hint) {
    if (note) note.remove();
    clearTimeout(noteTimer);
    note = document.createElement("div");
    note.className = "ot-note" + (error ? " error" : "");
    note.setAttribute("role", error ? "alert" : "status");
    if (hint) note.dataset.hint = "1";   // said while dragging: gone when the drag ends
    (Array.isArray(text) ? text : [text]).forEach((line) => {   // one line each (what moved, then what was refused)
      const span = document.createElement("span"); span.className = "ot-line"; span.textContent = line; note.appendChild(span);
    });
    if (undo) {
      const b = document.createElement("button"); b.type = "button"; b.className = "ot-undo"; b.textContent = "Undo";
      b.addEventListener("click", undo); note.appendChild(b);
    }
    if (!hint) {
      const x = document.createElement("button"); x.type = "button"; x.className = "ot-dismiss"; x.textContent = "Dismiss";
      x.addEventListener("click", () => { note.remove(); note = null; }); note.appendChild(x);
    }
    document.body.appendChild(note);
    noteTimer = setTimeout(() => { if (note && !note.querySelector(".ot-undo")) { note.remove(); note = null; } }, error ? 12000 : 20000);
  }
  function confirmMove(text) {   // a dialog of the page's own: Move or Cancel
    return new Promise((resolve) => {
      const d = document.createElement("dialog"); d.className = "ot-confirm";
      const p = document.createElement("p"); p.textContent = text; d.appendChild(p);
      const row = document.createElement("div"); row.className = "ot-actions";
      const no = document.createElement("button"); no.type = "button"; no.className = "btn secondary ot-cancel"; no.textContent = "Cancel";
      const ok = document.createElement("button"); ok.type = "button"; ok.className = "btn ot-ok"; ok.textContent = "Move";
      let done = false;
      const end = (v) => { if (done) return; done = true; try { d.close(); } catch (_) { /* gone */ } d.remove(); resolve(v); };
      no.addEventListener("click", () => end(false)); ok.addEventListener("click", () => end(true));
      d.addEventListener("cancel", () => end(false));
      row.appendChild(no); row.appendChild(ok); d.appendChild(row);
      document.body.appendChild(d);
      if (d.showModal) d.showModal(); else d.setAttribute("open", "");
      ok.focus();
    });
  }
  async function send(ref, to) {
    let res = null, body = null;
    try {
      res = await fetch("/records/" + ref + "/place", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: new URLSearchParams({ to }).toString() });
      body = await res.json();
    } catch (_) { /* no answer, or not JSON */ }
    if (res && res.ok && body && body.ok) return body;
    return { ok: false, error: (body && body.error) || "It was not moved: Nova did not answer. Reload the page and try again." };
  }
  async function redraw(tree) {   // the tree drawn again by the server (the counts and the order are its)
    const trees = Array.from(document.querySelectorAll(".otree")), at = trees.indexOf(tree);
    try {
      const res = await fetch(location.href, { credentials: "same-origin" });
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      const fresh = doc.querySelectorAll(".otree")[at];
      if (res.ok && fresh && at >= 0) { tree.replaceWith(fresh); init(fresh); return fresh; }
    } catch (_) { /* the page is as it was */ }
    location.reload();
    return null;
  }
  function dragging(tree) {
    let from = null, hover = 0, told = "", last = null;
    const picked = new Set();   // the rows selected to move together (their references)
    const rows = () => Array.from(tree.querySelectorAll("[data-place]"));
    const movers = () => Array.from(tree.querySelectorAll("a.ot-name[data-move]"));
    const linkOf = (ref) => movers().find((a) => a.dataset.move === ref) || null;
    const spaceOf = (el) => el.closest(".ot-top > li");   // the space a row is in: the top of its branch
    const title = (el) => { const t = el.querySelector(".ot-title"); return t ? t.textContent.trim() : ""; };
    const placeOf = (src) => {   // the place a row is in now: the row of the place above it
      const up = src.closest("li.ot-node").parentElement.closest("li.ot-node");
      const r = up && up.querySelector(".ot-row");   // its own row, the first in it: a row below it may be a place too
      return (r && r.dataset.place) || "";
    };
    const pathOf = (r) => {   // a place as its path reads: Space › Folder › Folder
      const out = [];
      for (let li = r.closest("li.ot-node"); li; li = li.parentElement.closest("li.ot-node")) out.unshift(title(li.querySelector(".ot-row")));
      return out.join(" › ");
    };
    const never = tree.dataset.notAPlace ? JSON.parse(tree.dataset.notAPlace) : {};
    const takes = (src, place) => (place.dataset.takes || "").split(" ").includes(src.dataset.type);   // whether its type may ever hold it
    const called = (place) => { const k = place.querySelector(".key"); return k ? k.textContent.trim() : title(place); };   // by its key, as the server names it
    function why(src, place) {   // why this place will not take the row ``src``, or ""
      const li = src.closest("li.ot-node");
      if (li && li.contains(place)) return "It cannot be put in itself or inside itself.";
      if (!takes(src, place)) return (never[src.dataset.type] || "{place} does not take it.").replace("{place}", () => called(place));
      const refuses = place.dataset.refuses ? JSON.parse(place.dataset.refuses) : {};
      return refuses[src.dataset.type] || "";
    }
    function mark() {
      tree.classList.toggle("ot-selecting", picked.size > 0);
      movers().forEach((a) => {
        const on = picked.has(a.dataset.move), row = a.closest(".ot-row");
        if (row) row.classList.toggle("ot-picked", on);
        const box = a.closest("li").querySelector(":scope > .ot-tools > .ot-pick");
        if (box) box.checked = on;
      });
      const n = picked.size, bar = tree.querySelector(".ot-selbar .ot-count");
      if (bar) bar.textContent = n + (n === 1 ? " selected" : " selected");
    }
    function toggle(ref, on) { if (on === undefined ? !picked.has(ref) : on) picked.add(ref); else picked.delete(ref); mark(); }
    // a bar that says what is selected, with "Move to…" for all of it
    let selbar = tree.querySelector(".ot-selbar");
    if (!selbar && movers().length) {
      selbar = document.createElement("div"); selbar.className = "ot-selbar";
      selbar.innerHTML = '<span class="ot-count" role="status"></span><button type="button" class="ot-selmove">Move to…</button><button type="button" class="ot-selclear">Clear</button>';
      tree.insertBefore(selbar, tree.firstChild);
      selbar.querySelector(".ot-selmove").addEventListener("click", () => ask(Array.from(picked)));
      selbar.querySelector(".ot-selclear").addEventListener("click", () => { picked.clear(); mark(); });
    }
    tree.addEventListener("change", (ev) => { const b = ev.target.closest && ev.target.closest(".ot-pick"); if (b) { last = b.dataset.pick; toggle(b.dataset.pick, b.checked); } });
    tree.addEventListener("click", (ev) => {
      const m = ev.target.closest && ev.target.closest(".ot-moveto");
      if (m) { ev.preventDefault(); ask(picked.has(m.dataset.moveto) ? Array.from(picked) : [m.dataset.moveto]); return; }
      const a = ev.target.closest && ev.target.closest("a.ot-name[data-move]");
      if (!a || !(ev.shiftKey || ev.ctrlKey || ev.metaKey)) return;
      ev.preventDefault();   // a click with Shift (a stretch) or Ctrl selects the row instead of opening it
      const ref = a.dataset.move;
      if (ev.shiftKey && last && last !== ref) {
        const all = movers().filter((x) => x.offsetParent !== null), i = all.findIndex((x) => x.dataset.move === last), j = all.findIndex((x) => x === a);
        if (i >= 0 && j >= 0) all.slice(Math.min(i, j), Math.max(i, j) + 1).forEach((x) => picked.add(x.dataset.move));
        mark();
      } else toggle(ref);
      last = ref;
    });
    function clear() {
      rows().forEach((r) => {
        r.classList.remove("ot-over", "ot-nodrop");
        const a = r.querySelector("a.ot-name");
        if (r.dataset.was !== undefined) { r.title = r.dataset.was; delete r.dataset.was; if (!r.title) r.removeAttribute("title"); }
        if (a && a.dataset.was !== undefined) { a.title = a.dataset.was; delete a.dataset.was; if (!a.title) a.removeAttribute("title"); }
      });
      clearTimeout(hover);
    }
    function reveal(t, to) {   // the place a row went to, open, with what it is in: a row that held nothing is drawn folded
      const r = t && Array.from(t.querySelectorAll("[data-place]")).find((x) => x.dataset.place === to);
      for (let d = r && r.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    }
    async function move(refs, to) {   // each row moved and checked on its own (by the page, then by the server); what was refused is said
      const place = rows().find((r) => r.dataset.place === to);
      if (!place) return;
      const todo = [], refused = [];
      for (const ref of refs) {
        const src = linkOf(ref);
        if (!src) continue;
        if (placeOf(src) === to) continue;   // already there
        const no = why(src, place);
        if (no) refused.push("“" + title(src) + "” was not moved: " + no); else todo.push(src);
      }
      const names = todo.map(title);
      const there = pathOf(place);
      if (todo.some((src) => spaceOf(src) !== spaceOf(place))) {
        const sp = title(spaceOf(place).querySelector(".ot-row"));
        const what = todo.length === 1 ? "“" + names[0] + "”" : todo.length + " items";
        if (!(await confirmMove("Move " + what + " to the space “" + sp + "”? Who may read it there may be different."))) return;
      }
      const done = [];
      for (const src of todo) {
        const got = await send(src.dataset.move, to);
        if (got.ok) done.push({ ref: src.dataset.move, name: title(src), got }); else refused.push("“" + title(src) + "” was not moved: " + got.error);
      }
      picked.clear();
      if (!done.length) { if (refused.length) say(refused, true); return; }
      const fresh = await redraw(tree);
      reveal(fresh, to);
      const lines = [done.length === 1 ? "Moved “" + (done[0].got.title || done[0].name) + "” to " + done[0].got.path + "."
                                       : "Moved " + done.length + " items to " + done[0].got.path + ".", ...refused];
      say(lines, refused.length > 0, async () => {
        const back = [], stuck = [];
        for (const d of done) { const r = await send(d.ref, d.got.from); if (r.ok) back.push(r); else stuck.push("“" + d.name + "” was not moved back: " + r.error); }
        const again = await redraw(fresh || tree);
        done.forEach((d) => reveal(again, d.got.from));
        say([back.length === 1 ? "Moved “" + (back[0].title || done[0].name) + "” back to " + back[0].path + "."
                               : "Moved " + back.length + " items back.", ...stuck], stuck.length > 0);
      });
    }
    function ask(refs) {   // "Move to…": the place picked from a list, by keyboard or touch; the rows moved are those named
      refs = (Array.isArray(refs) ? refs : [refs]).filter((r) => linkOf(r));
      if (!refs.length) return Promise.resolve();
      const src = linkOf(refs[0]);
      const d = document.createElement("dialog"); d.className = "ot-picker";
      const names = refs.length === 1 ? "“" + title(src) + "”" : refs.length + " items";
      d.setAttribute("aria-label", "Move " + names + " to…");
      d.innerHTML = '<h2></h2><input type="search" class="ot-find" aria-label="Find a place" placeholder="Find a place"><select class="ot-where" size="8" aria-label="Place"></select>' +
        '<div class="ot-actions"><button type="button" class="btn secondary ot-cancel">Cancel</button><button type="button" class="btn ot-ok">Move</button></div>';
      d.querySelector("h2").textContent = "Move " + names + " to…";
      const sel = d.querySelector("select"), find = d.querySelector("input");
      const draw = () => {
        const q = find.value.trim().toLowerCase();
        sel.textContent = "";
        rows().forEach((r) => {
          if (!takes(src, r)) return;   // it can never go there: not in the list (one that refuses it for now is, with its reason)
          const o = document.createElement("option"), path = pathOf(r), no = why(src, r);
          if (q && !path.toLowerCase().includes(q)) return;
          o.value = r.dataset.place;
          o.textContent = path + (placeOf(src) === r.dataset.place ? " (where it is)" : no ? " — " + no : "");
          if (no || placeOf(src) === r.dataset.place) { o.disabled = true; if (no) o.title = no; }
          sel.appendChild(o);
        });
        const first = Array.from(sel.options).find((o) => !o.disabled);
        if (first) sel.value = first.value;
      };
      draw();
      find.addEventListener("input", draw);
      return new Promise((resolve) => {
        let done = false;
        const end = (to) => { if (done) return; done = true; try { d.close(); } catch (_) { /* gone */ } d.remove(); resolve(to); };
        d.querySelector(".ot-cancel").addEventListener("click", () => end(null));
        d.querySelector(".ot-ok").addEventListener("click", () => end(sel.value || null));
        sel.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && sel.value) { ev.preventDefault(); end(sel.value); } });
        find.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); const first = Array.from(sel.options).find((o) => !o.disabled); if (first) end(first.value); } if (ev.key === "ArrowDown") { ev.preventDefault(); sel.focus(); } });
        d.addEventListener("cancel", () => end(null));
        document.body.appendChild(d);
        if (d.showModal) d.showModal(); else d.setAttribute("open", "");
        find.focus();
      }).then((to) => { if (to) return move(refs, to); });
    }
    tree.addEventListener("dragstart", (ev) => {
      const a = ev.target.closest && ev.target.closest("a.ot-name[data-move]");
      if (!a) { if (ev.target.closest && ev.target.closest("a.ot-name")) ev.preventDefault(); return; }
      from = a;
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", a.dataset.move);
      const row = a.closest(".ot-row"); if (row) row.classList.add("ot-drag-from");
      rows().forEach((r) => {   // a place that will not take it says so, and why
        const reason = why(a, r);
        if (!reason) return;
        r.classList.add("ot-nodrop");
        const n = r.querySelector("a.ot-name");
        r.dataset.was = r.title || ""; r.title = reason;
        if (n) { n.dataset.was = n.title || ""; n.title = reason; }
      });
    });
    tree.addEventListener("dragover", (ev) => {
      if (!from) return;
      const r = ev.target.closest && ev.target.closest("[data-place]");
      rows().forEach((x) => { if (x !== r) x.classList.remove("ot-over"); });
      if (!r) return;
      r.classList.add("ot-over");
      const reason = why(from, r);
      if (reason) { ev.dataTransfer.dropEffect = "none"; if (told !== reason) { told = reason; say(reason, true, null, true); } return; }
      told = "";
      if (note && note.dataset.hint) { note.remove(); note = null; }
      ev.preventDefault();
      ev.dataTransfer.dropEffect = "move";
      const d = r.closest("details");
      if (d && !d.open && !hover) hover = setTimeout(() => { d.open = true; hover = 0; }, 700);   // a closed folder opens under the pointer
    });
    tree.addEventListener("dragleave", (ev) => { const r = ev.target.closest && ev.target.closest("[data-place]"); if (r && !r.contains(ev.relatedTarget)) r.classList.remove("ot-over"); });
    tree.addEventListener("dragend", () => {
      const row = from && from.closest(".ot-row"); if (row) row.classList.remove("ot-drag-from");
      if (note && note.dataset.hint) { note.remove(); note = null; }
      told = ""; clear(); from = null;
    });
    tree.addEventListener("drop", (ev) => {
      const r = ev.target.closest && ev.target.closest("[data-place]");
      if (!from || !r) return;
      ev.preventDefault();
      const src = from, no = why(src, r);
      if (note && note.dataset.hint) { note.remove(); note = null; }
      told = ""; clear(); from = null;
      if (no) { say(no, true); return; }   // a place that refuses it takes no drop, whatever the browser sent
      // a row selected with others takes them all with it; one that is not is moved alone
      move(picked.has(src.dataset.move) ? Array.from(picked) : [src.dataset.move], r.dataset.place);
    });
    return { ask };
  }
  function start() { document.querySelectorAll(".otree").forEach(init); menus(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
"""
