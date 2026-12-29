"""The script and the styles of the moves a list offers at a record's state (``state_menu.py``), added to app.js and app.css."""

from __future__ import annotations

STATE_MENU_JS = r"""
// The state of a listed record (a[data-moves-of]) opens its moves beside it, drawn by the server as they are now. The arrows go
// through them, Escape and a click elsewhere close them, and the keyboard is back on the state. A move that asks for nothing is made
// at once and the lists are drawn again; one that asks for something opens its form in the dialog.
(function () {
  let now = null;   // the open one: { a, menu }
  const lists = () => [...document.querySelectorAll("[data-ip-area] .section")];
  const items = (menu) => [...menu.querySelectorAll("[role=menuitem]")];
  // the state's link once the lists are drawn again, in the list it was in; null when that list has the record no more
  const where = (a) => ({ ref: a.dataset.movesOf, list: lists().findIndex((s) => s.contains(a)) });
  const find = (at) => (lists()[at.list] || document).querySelector('a[data-moves-of="' + CSS.escape(at.ref) + '"]');
  function shut(back) {
    if (!now) return;
    const { a, menu } = now;
    now = null; menu.remove(); a.removeAttribute("aria-expanded");
    if (back && a.isConnected) a.focus();
  }
  function put(a, menu) {   // under the state, or over it where there is no room; never past the window's edge
    const r = a.getBoundingClientRect(), w = document.documentElement.clientWidth;
    menu.style.left = Math.max(8, Math.min(r.left, w - menu.offsetWidth - 8)) + "px";
    const under = window.innerHeight - r.bottom - 12, over = r.top - 12, up = under < menu.offsetHeight && over > under;
    menu.style.maxHeight = Math.max(120, up ? over : under) + "px";
    menu.style.top = (up ? r.top - menu.offsetHeight - 4 : r.bottom + 4) + "px";
  }
  async function open(a) {
    shut();
    if (a.getAttribute("aria-busy")) return;
    a.setAttribute("aria-busy", "true");
    let menu = null, res = null, text = "";
    try { res = await fetch(a.href, { credentials: "same-origin", headers: { "X-Modal": "1" } }); text = await res.text(); } catch (_) { res = null; }
    a.removeAttribute("aria-busy");
    if (!res) { NovaPfx.go(a.href); return; }
    if (!res.ok) { refused(text); return; }
    menu = new DOMParser().parseFromString(text, "text/html").querySelector(".sm-menu");
    if (!menu || !a.isConnected) return;
    menu = document.adoptNode(menu);
    menu.classList.add("sm-open");
    document.body.append(menu);
    now = { a, menu };
    a.setAttribute("aria-expanded", "true");
    items(menu).forEach((x) => { x.tabIndex = -1; });
    put(a, menu);
    (items(menu)[0] || menu).focus({ preventScroll: true });
  }
  function refused(text) {
    const dialog = window.PH.dialog(), got = dialog.extract(text);
    dialog.show(got.html || "<p>That did not work.</p>", "Not moved", true, true);
  }
  async function move(form) {
    const at = where(now.a), said = form.querySelector("button").textContent;
    const body = new URLSearchParams(new FormData(form));
    shut(true);
    let res = null, text = "";
    try {
      res = await fetch(form.action, { method: "POST", body, credentials: "same-origin", headers: { "X-Modal": "1" } });
      text = await res.text();
    } catch (_) { res = null; }
    if (!res) { location.reload(); return; }   // no answer: the page says what the record is now
    const go = res.headers.get("X-Redirect"), to = go && new URL(NovaPfx.url(go), location.href);
    if (to && /[/](?:move|answer|decide|delete)$/.test(to.pathname)) { window.PH.dialog().open(go, said); return; }   // it asks for something since
    if (!res.ok) refused(text);
    if (window.PH.lists.open()) return;   // a value is open in a list: its save draws them
    await window.PH.lists.redraw();
    if (!res.ok) return;
    const a = find(at), list = lists()[at.list];
    window.PH.lists.say(said + ": done.");
    if (a) { a.focus(); return; }
    if (!list || !list.querySelector("h2")) return;
    const p = document.createElement("p"), link = document.createElement("a");
    link.href = NovaPfx.url("/records/" + at.ref); link.textContent = "Open the record";
    p.className = "flash success"; p.setAttribute("role", "status");
    p.append("Moved. This list no longer shows it. ", link);
    list.querySelector("h2").after(p); link.focus();
  }
  document.addEventListener("click", (ev) => {
    const a = ev.target.closest && ev.target.closest("a[data-moves-of]");
    if (a && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey && ev.button === 0) {
      ev.preventDefault();
      if (now && now.a === a) shut(true); else open(a);
      return;
    }
    if (now && !now.menu.contains(ev.target)) shut();
    else if (now && ev.target.closest("a[data-modal]")) shut();   // its form is opening
  });
  document.addEventListener("submit", (ev) => {
    if (!now || !now.menu.contains(ev.target)) return;
    ev.preventDefault();
    move(ev.target);
  });
  document.addEventListener("keydown", (ev) => {
    if (!now) return;
    const all = items(now.menu), i = all.indexOf(document.activeElement);
    const to = { ArrowDown: (i + 1) % all.length, ArrowUp: (i - 1 + all.length) % all.length, Home: 0, End: all.length - 1 }[ev.key];
    if (ev.key === "Escape") { ev.preventDefault(); shut(true); }
    else if (ev.key === "Tab") shut(true);
    else if (to !== undefined && all.length) { ev.preventDefault(); all[to].focus(); }
  });
  window.addEventListener("resize", () => shut());
  document.addEventListener("scroll", (ev) => { if (now && !now.menu.contains(ev.target)) put(now.a, now.menu); }, true);
})();
"""

STATE_MENU_CSS = """
/* ---- the moves of a listed record, at its state */
.sm-link{color:inherit;text-decoration:none;border-radius:var(--radius);display:inline-flex;align-items:center;gap:4px;min-height:24px}
.sm-link::after{content:"";width:0;height:0;border:4px solid transparent;border-top-color:currentColor;border-bottom:0;opacity:.55}
.sm-link:hover{background:var(--input-hover);color:inherit}
.sm-link[aria-busy=true]{opacity:.6}
.sm-menu{list-style:none;margin:0;padding:4px 0}
.sm-menu [role=menuitem]{display:block;width:100%;box-sizing:border-box;text-align:left;padding:6px 12px;border:0;border-radius:0;background:none;color:var(--text);text-decoration:none;font-weight:400;cursor:pointer;min-height:32px;white-space:normal}
.sm-menu [role=menuitem]:hover,.sm-menu [role=menuitem]:focus{background:var(--input-hover)}
.sm-menu [aria-disabled=true]{color:var(--subtle);cursor:default}
.sm-menu small{display:block}
.sm-menu form{margin:0}
.sm-open{position:fixed;z-index:60;width:max-content;min-width:180px;max-width:min(340px,calc(100vw - 16px));overflow:auto;background:var(--raised);border:1px solid var(--border);border-radius:var(--radius);box-shadow:var(--shadow-overlay,var(--shadow-raised))}
p.sm-open{padding:8px 12px}
@media (max-width:640px){.sm-link{min-height:32px}.sm-menu [role=menuitem]{min-height:44px;padding:10px 12px}}
"""
