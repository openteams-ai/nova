"""The stylesheet and script of the settings' columns (``settings_pages.py``). Appended to the page's own (``assets.py``)."""

SETTINGS_CSS = r"""
/* ---- the settings' second column: <nav class="subnav set-nav">, a box that filters it, then a list (or one under each heading) */
.set-find{position:sticky;top:-16px;z-index:1;margin:-16px -8px 4px;padding:16px 16px 8px;background:var(--header)}
.set-find input{width:100%;margin:0;box-sizing:border-box}
.subnav.set-nav a{display:flex;align-items:baseline;gap:8px;white-space:normal}
/* a name takes two lines before it is cut */
.set-t{flex:1 1 auto;min-width:0;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;overflow-wrap:anywhere}
.set-nav a>.loz,.set-nav a>.small{flex:none}
.set-none{margin:8px 16px;font-size:12px;line-height:16px}
.set-none:empty{display:none}
"""

SETTINGS_JS = r"""
// The settings' two columns: each is where the person left it when another setting, or another thing a setting holds, is opened
// (kept for the tab); the second one's box filters it by name, by keyboard alone if wished.
(function () {
  const root = document.documentElement;
  if (root.dataset.cols !== "settings") return;
  const side = document.getElementById("side"), nav = document.querySelector("nav.set-nav");
  const base = "nova.at." + ((window.NovaPrefix && window.NovaPrefix.prefix) || "/") + ".settings.";
  const kept = (k) => { try { return sessionStorage.getItem(base + k) || ""; } catch (e) { return ""; } };
  const keep = (k, v) => { try { if (v) sessionStorage.setItem(base + k, v); else sessionStorage.removeItem(base + k); } catch (e) { /* not kept */ } };
  const cols = [[side, "side", "a.nav.on"], [nav, nav && nav.dataset.list, "a[aria-current]"]].filter((c) => c[0]);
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
  cols.forEach(([col, name, lit]) => {
    col.scrollTop = Number(kept(name)) || 0;
    window.NovaInSight(col, col.querySelector(lit), col === nav ? 64 : 0);
    // (a column that is folded, or a menu that is shut, has no place to keep)
    addEventListener("pagehide", () => { if (col.scrollHeight > col.clientHeight && col.clientHeight) keep(name, String(Math.round(col.scrollTop))); });
  });
})();
"""
