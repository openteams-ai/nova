"""The stylesheet and script of the second column in Setup, of its search and of the single settings (``settings_pages.py``). Appended to the page's own (``assets.py``)."""

SETTINGS_CSS = r"""
/* ---- the second column in Setup: <nav class="subnav set-nav">, a box that filters it, then a list (or one under each heading) */
.set-find{position:sticky;top:-16px;z-index:1;margin:-16px -8px 4px;padding:16px 16px 8px;background:var(--header)}
.set-find input{width:100%;margin:0;box-sizing:border-box}
.subnav.set-nav a{display:flex;align-items:baseline;gap:8px;white-space:normal}
/* a name takes two lines before it is cut */
.set-t{flex:1 1 auto;min-width:0;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;overflow-wrap:anywhere}
.set-nav a>.loz,.set-nav a>.small{flex:none}
.set-none{margin:8px 16px;font-size:12px;line-height:16px}
.set-none:empty{display:none}
/* the search on Setup's page: while it has words, its first results are in a panel under it */
.set-search{position:relative;max-width:480px;margin:0 0 16px}
.set-search input{width:100%;margin:0;box-sizing:border-box}
.set-found{position:absolute;z-index:20;left:0;right:0;top:100%;margin-top:4px;max-height:60vh;overflow:auto;padding:4px 16px 12px;
  background:var(--overlay);border-radius:var(--radius-md);box-shadow:var(--shadow-overlay)}
.set-found .sec{margin:12px 0 4px;padding:0}
.setup-holds tbody+tbody .rows-of th{padding-top:20px}
/* on a phone every column is there without scrolling sideways: a long name takes two lines */
@media (max-width:640px){main .setup-holds table:not(.kv):not(.stacked){white-space:normal}.setup-holds :is(th,td):not(:first-child){padding-inline:4px}}
.set-found ul{list-style:none;margin:0 -8px;padding:0}
.set-found a{display:block;padding:4px 8px;border-radius:var(--radius-md);color:var(--fg)}
.set-found a:hover{background:var(--neutral);text-decoration:none}
.set-found li .small{display:block;font-size:12px;line-height:16px}
.set-found a.all{margin:4px -8px 0;color:var(--selected-fg,var(--brand))}
.set-page-search input{flex:1 1 280px;max-width:480px;margin:0}
.set-results li{padding:8px 0;border-bottom:1px solid var(--border)}
/* the setting a result opened at, its label clear of the top bar */
[id^=setting-]{scroll-margin-top:120px}
.set-here{outline:2px solid var(--focus);outline-offset:2px;border-radius:var(--radius-sm)}
"""

SETTINGS_JS = r"""
// The columns of a page in Setup: each is where the person left it when another thing there is opened (kept for the tab); the second one's box
// filters it by name, by keyboard alone if wished. Then the search on Setup's page, and a setting that a result opens at.
(function () {
  const side = document.getElementById("side"), nav = document.querySelector("nav.set-nav");
  const base = "nova.at." + ((window.NovaPrefix && window.NovaPrefix.prefix) || "/") + ".settings.";
  const kept = (k) => { try { return sessionStorage.getItem(base + k) || ""; } catch (e) { return ""; } };
  const keep = (k, v) => { try { if (v) sessionStorage.setItem(base + k, v); else sessionStorage.removeItem(base + k); } catch (e) { /* not kept */ } };
  // the organization's own settings were on the page that lists them all now: an address from then goes on to them
  const moved = /^#(setting-|key$)/.test(location.hash) && !document.getElementById(location.hash.slice(1)) &&
    document.querySelector('.settings-all a[href$="/settings/organization"]');
  if (moved) { const to = moved.href + location.hash; history.replaceState(null, "", location.pathname); NovaPfx.go(to); return; }   // (Back leads to the settings, not on again)
  const cols = nav ? [[side, "side", "a.nav.on"], [nav, nav.dataset.list, "a[aria-current]"]].filter((c) => c[0]) : [];
  if (nav) {
    const find = nav.querySelector(".set-find"), box = find.querySelector("input"), none = nav.querySelector(".set-none");
    const links = [...nav.querySelectorAll("li a")], plain = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
    const names = links.map((a) => plain(a.querySelector(".set-t").textContent));
    const seen = () => links.filter((a) => !a.parentNode.hidden);
    const filter = () => {
      const words = plain(box.value).split(/\s+/).filter(Boolean);
      links.forEach((a, i) => { a.parentNode.hidden = !words.every((w) => names[i].includes(w)); });
      nav.querySelectorAll(".set-group").forEach((g) => { g.hidden = !g.querySelector("li:not([hidden])"); });
      none.textContent = seen().length ? "" : none.dataset.none;
    };
    let from = false;   // whether the next page is opened from this list: the box then keeps its words
    find.hidden = false;
    box.value = kept(nav.dataset.list + ".find");
    filter();
    box.addEventListener("input", () => { filter(); nav.scrollTop = 0; });
    nav.addEventListener("click", (ev) => { if (ev.target.closest("li a")) from = true; });
    nav.addEventListener("keydown", (ev) => {
      if (ev.altKey || ev.ctrlKey || ev.metaKey || ev.isComposing) return;
      const list = seen(), at = list.indexOf(ev.target), typing = ev.target === box;
      if (ev.key === "Escape" && box.value) { box.value = ""; filter(); box.focus(); }
      else if (ev.key === "Enter" && typing) { if (box.value.trim() && list[0]) list[0].click(); }
      else if (ev.key === "ArrowDown" && list[at + 1]) list[at + 1].focus();
      else if (ev.key === "ArrowUp" && at >= 0) (list[at - 1] || box).focus();
      else if (ev.key === "Home" && at >= 0) list[0].focus();
      else if (ev.key === "End" && at >= 0) list[list.length - 1].focus();
      else return;
      ev.preventDefault();
    });
    addEventListener("pagehide", () => keep(nav.dataset.list + ".find", from ? box.value.trim() : ""));
  }
  const search = document.querySelector("#main .set-search");
  if (search) searching(search);
  // a result opens at a setting: the keyboard is on it (in its form, or its row for whoever only reads it)
  function openAt() {
    const id = decodeURIComponent(location.hash.slice(1)), there = id.startsWith("setting-") && document.getElementById(id);
    if (!there) return;
    // (a list to choose from is out of sight where the script made a box of it: the box; a control that is off takes no keyboard: its row)
    const list = there.closest("[data-pick-list][hidden]"), at = list ? list.nextElementSibling : there.disabled && there.closest(".field") || there;
    for (let d = at.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    const takes = "input:not([type=hidden]):not(:disabled),select,textarea,button", field = at.matches(takes) ? at :
      at.matches("fieldset,.pick") && at.querySelector(list ? ".pick-in input" : takes) || at;   // (in a box, what is chosen comes first, each with a button that takes it off)
    if (field === at && !at.matches(takes)) at.tabIndex = -1;
    document.querySelectorAll(".set-here").forEach((x) => x.classList.remove("set-here"));
    at.classList.add("set-here");
    field.focus({ preventScroll: true });
    at.scrollIntoView({ block: "center" });
    // the browser goes to the address too, once the page is drawn, and where nothing at it takes the keyboard it takes it off the
    // field: the field has it back, until the person does something
    let gone = false;
    ["pointerdown", "keydown"].forEach((k) => addEventListener(k, () => { gone = true; }, { capture: true, once: true }));
    const left = () => setTimeout(() => {
      if (!gone && document.activeElement === document.body) { field.focus({ preventScroll: true }); return; }
      at.classList.remove("set-here");
      field.removeEventListener("blur", left);
    });
    field.addEventListener("blur", left);
  }
  addEventListener("hashchange", openAt);
  if (document.readyState === "complete") openAt();
  else document.addEventListener("DOMContentLoaded", openAt);   // after ``wire``: a search may take the place of the setting's own control
  cols.forEach(([col, name, lit]) => {
    col.scrollTop = Number(kept(name)) || 0;
    window.NovaInSight(col, col.querySelector(lit), col === nav ? 64 : 0);
    // (a column that is folded, or a menu that is shut, has no place to keep)
    addEventListener("pagehide", () => { if (col.scrollHeight > col.clientHeight && col.clientHeight) keep(name, String(Math.round(col.scrollTop))); });
  });
  function searching(form) {
    const box = form.querySelector("input"), menu = form.querySelector(".set-found"), links = () => [...menu.querySelectorAll("a")];
    let timer = 0, asked = 0;
    const show = (html) => { menu.innerHTML = html; menu.hidden = !html; };
    const close = () => { clearTimeout(timer); asked++; show(""); };
    async function look() {
      const q = box.value.trim(), n = ++asked;
      if (!q) { show(""); return; }
      let text = "";
      try {
        const r = await fetch("/settings/search?part=1&q=" + encodeURIComponent(q), { credentials: "same-origin" });
        if (r.ok) text = await r.text();
      } catch (_) { /* Enter still searches */ }
      if (n === asked) show(text);   // the server's own markup: what is in it escaped
    }
    box.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(look, 150); });
    form.addEventListener("keydown", (ev) => {
      if (ev.altKey || ev.ctrlKey || ev.metaKey || ev.isComposing) return;
      const all = links(), at = all.indexOf(ev.target);
      if (ev.key === "Escape" && (box.value || !menu.hidden)) { box.value = ""; close(); box.focus(); }
      else if (ev.key === "ArrowDown" && all[at + 1]) all[at + 1].focus();
      else if (ev.key === "ArrowUp" && at >= 0) (all[at - 1] || box).focus();
      else return;
      ev.preventDefault();
    });
    // it is over the page: it goes when they turn to something else, and comes back with the box
    addEventListener("pointerdown", (ev) => { if (!form.contains(ev.target)) close(); });
    form.addEventListener("focusout", (ev) => { if (ev.relatedTarget && !form.contains(ev.relatedTarget)) close(); });
    box.addEventListener("focus", () => { if (menu.hidden) look(); });
    menu.addEventListener("click", (ev) => {   // (one on this very page: nothing is loaded, so the list comes back here)
      const a = ev.target.closest("a");
      if (!a || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
      if (a.pathname + a.hash === location.pathname + location.hash) setTimeout(openAt);
      box.value = ""; close();
    });
  }
})();
"""
