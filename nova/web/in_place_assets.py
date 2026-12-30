"""The script and the styles of a value changed where a list shows it (``in_place.py``), added to app.js and app.css."""

from __future__ import annotations

IN_PLACE_JS = r"""
// A value of a list changed where it is (a[data-ip], inside [data-ip-area]): the link's form, drawn by the server, is put in
// its cell. Enter saves (Ctrl or Cmd with Enter in a text box of several lines), Escape or Cancel puts it back. One is open at a time:
// opening another saves the one that was changed first. After a save the lists are drawn again by the server, so an order, a
// count or a filter follows the new value, and the keyboard is back on the value.
(function () {
  let now = null;       // the open one: { a, box, row, base, refused, stale, busy }
  let drawing = null;   // the lists being drawn again: a value opened meanwhile waits for them
  const say = (words) => {
    let n = document.getElementById("ip-say");
    if (!n) { n = document.createElement("div"); n.id = "ip-say"; n.className = "visually-hidden"; n.setAttribute("role", "status"); document.body.appendChild(n); }
    n.textContent = words;
  };
  // the same value once the lists are drawn again, in the list it was in (a record may be in several); null when it left it
  const lists = () => [...document.querySelectorAll("[data-ip-area] .section")];
  const listed = (a) => { if (a.isConnected) a.ipList = lists().findIndex((s) => s.contains(a)); return lists()[a.ipList] || null; };
  const same = (a) => {
    const list = listed(a);
    return list && list.querySelector('a[data-ip="' + CSS.escape(a.dataset.ip) + '"][data-ip-field="' + CSS.escape(a.dataset.ipField) + '"]');
  };
  const typed = (f) => new URLSearchParams(new FormData(f)).toString();
  const control = (box) => box.querySelector("[aria-invalid=true]") || box.querySelector("input:not([type=hidden]), select, textarea");
  function toControl(box) {
    const c = control(box);
    if (!c) return;
    c.focus();
    if (c.select && c.type !== "checkbox") c.select();
    box.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  function shut() {   // the value as it was drawn, and its row to be dragged again
    const was = now;
    now = null;
    was.box.remove(); was.a.hidden = false;
    if (was.row) was.row.setAttribute("draggable", "true");
    return was;
  }
  function redraw() {
    drawing = drawAgain().catch(() => location.reload()).finally(() => { drawing = null; });
    return drawing;
  }
  async function drawAgain() {
    const res = await fetch(location.href, { credentials: "same-origin" });
    const fresh = res.ok ? new DOMParser().parseFromString(await res.text(), "text/html").querySelectorAll("[data-ip-area]") : [];
    const mine = document.querySelectorAll("[data-ip-area]");
    if (fresh.length !== mine.length || [...fresh].some((f) => f.querySelector("[data-picture]"))) { location.reload(); return; }
    const typed = window.PH.keepTyped(), at = [...document.querySelectorAll("[data-ip-area] :is(.board, .tablewrap)")].map((b) => b.scrollLeft);
    mine.forEach((m, i) => { const f = document.adoptNode(fresh[i]); m.replaceWith(f); window.PH.wire(f); });
    document.querySelectorAll("[data-ip-area] :is(.board, .tablewrap)").forEach((b, i) => { b.scrollLeft = at[i] || 0; });
    typed();
  }
  // for what else changes a list where it is (add_here_assets.py): draw them again, unless a value is open in one
  window.PH.lists = { redraw, open: () => !!(now && now.box.isConnected), say };
  async function cancel() {
    const was = shut();
    if (was.stale) await redraw();   // someone else changed the record: what the list shows is not what it is now
    const a = same(was.a);
    if (a) a.focus();
  }
  function gone(a) {   // saved, and the list no longer has the record (its filter): said where the person is looking
    const list = listed(a), p = document.createElement("p"), link = document.createElement("a");
    if (!list) return;
    link.href = NovaPfx.url("/records/" + a.dataset.ip); link.textContent = "Open the record";
    p.className = "flash success"; p.setAttribute("role", "status");
    p.append("Saved. This list no longer shows it. ", link);
    list.querySelector("h2").after(p); link.focus();
  }
  async function save() {   // true when it was saved and the list drawn again
    const mine = now, form = mine.box.querySelector("form");
    if (mine.busy || !form.reportValidity()) return false;
    mine.busy = true;
    const body = new URLSearchParams(new FormData(form));
    form.dataset.posted = "1"; form.setAttribute("aria-busy", "true");
    let res = null, text = "";
    try {
      res = await fetch(form.action, { method: "POST", body, credentials: "same-origin", headers: { "X-Modal": "1" } });
      text = await res.text();
    } catch (_) { res = null; }
    mine.busy = false;
    if (res && res.ok) {
      shut(); await redraw(); say("Saved.");
      const a = same(mine.a);
      if (a) a.focus(); else gone(mine.a);
      return true;
    }
    const again = res && new DOMParser().parseFromString(text, "text/html").querySelector("form.ip-form");
    if (again) {   // refused: the server's form again, with why and what was typed
      mine.box.replaceChildren(document.adoptNode(again));
      window.PH.wire(mine.box);
      mine.refused = true; mine.stale = mine.stale || res.status === 409;
      toControl(mine.box);
    } else if (res) {   // it may not be changed any more
      shut(); refused(text); await redraw();
    } else {
      window.PH.freeForm(form);
      let p = form.querySelector(".flash");
      if (!p) { p = document.createElement("div"); p.className = "flash error"; p.setAttribute("role", "alert"); form.prepend(p); }
      p.textContent = "Nova did not answer, so this may not be saved. Try again.";
      mine.refused = true; mine.stale = true;
      toControl(mine.box);
    }
    return false;
  }
  function refused(text) {
    const dialog = window.PH.dialog(), got = dialog.extract(text);
    dialog.show(got.html || "<p>That did not work.</p>", "Not changed", true, true);
  }
  async function open(a) {
    listed(a);
    if (drawing) { await drawing; a = same(a); if (!a) return; }
    if (now && !now.box.isConnected) now = null;   // the list was drawn again under it (a row dragged to a place)
    if (now) {
      if (now.busy) return;
      if (now.refused) { toControl(now.box); return; }   // refused once: only its own Save or Cancel decides
      if (typed(now.box.querySelector("form")) === now.base) shut();
      else if (!await save()) return;
      a = same(a);
      if (!a) return;
    }
    if (a.getAttribute("aria-busy")) return;
    a.setAttribute("aria-busy", "true");
    let res = null, text = "";
    try { res = await fetch(a.href, { credentials: "same-origin", headers: { "X-Modal": "1" } }); text = await res.text(); } catch (_) { res = null; }
    a.removeAttribute("aria-busy");
    if (!res) { NovaPfx.go(a.href); return; }
    const form = new DOMParser().parseFromString(text, "text/html").querySelector("form.ip-form");
    if (!res.ok || !form) { refused(text); await redraw(); return; }
    if (now) return;   // another was opened meanwhile
    if (!a.isConnected && !(a = same(a))) return;
    const box = document.createElement("div"), row = a.closest("[draggable=true]");
    box.className = "ip-open";
    box.append(document.adoptNode(form));
    a.hidden = true; a.after(box);
    if (row) row.setAttribute("draggable", "false");   // text in it is selected, not the row dragged
    now = { a, box, row, base: typed(form), refused: false, stale: false, busy: false };
    window.PH.wire(box);
    toControl(box);
  }
  document.addEventListener("click", (ev) => {
    if (ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || !ev.target.closest) return;
    const a = ev.target.closest("a[data-ip]");
    if (a) { ev.preventDefault(); open(a); return; }
    if (now && !now.busy && ev.target.closest("[data-ip-cancel]") && now.box.contains(ev.target)) { ev.preventDefault(); cancel(); }
  });
  document.addEventListener("submit", (ev) => {
    if (now && now.box.contains(ev.target)) { ev.preventDefault(); save(); }
  });
  document.addEventListener("keydown", (ev) => {
    if (!now || !now.box.contains(ev.target) || ev.isComposing) return;
    if (ev.key === "Escape") { ev.preventDefault(); if (!now.busy) cancel(); return; }
    if (ev.key !== "Enter" || ev.target.closest("a, button") || (ev.target.tagName === "TEXTAREA" && !ev.ctrlKey && !ev.metaKey)) return;
    ev.preventDefault(); save();
  });
})();
"""

IN_PLACE_CSS = """
/* ---- a value changed where a list shows it */
a.ip{color:inherit;text-decoration:underline dotted var(--subtle);text-underline-offset:3px;border-radius:var(--radius-xs)}
a.ip:hover{background:var(--input-hover);text-decoration-style:solid}
a.ip[hidden]{display:none}
a.ip[aria-busy=true]{opacity:.6}
.ip-none{color:var(--subtle)}
.ip-pen{display:inline-flex;vertical-align:middle;padding:4px}
.ip-pen svg{width:16px;height:16px;fill:none;stroke:var(--subtle);stroke-width:1.8}
.ip-form{margin:0;max-width:480px}
.ip-form label,.ip-form .field{margin-top:0}
.ip-form .flash{margin:0 0 8px;font-size:14px;white-space:normal}
.ip-do{display:flex;gap:8px;margin-top:8px}
.ip-open{display:block;box-sizing:border-box;width:320px;max-width:min(100%,calc(100vw - 48px));min-width:200px;padding:8px 0;white-space:normal;color:var(--fg)}
@media (max-width:640px){a.ip{display:inline-flex;align-items:center;min-height:32px;min-width:32px}
.ip-open{clear:both;width:100%;min-width:0}
.ip-form :is(input:not([type=checkbox]),select,textarea){font-size:16px}}
"""
