"""The script of a view that follows the records (``view_live.py``)."""

VIEW_LIVE_CSS = """
/* a view that follows the records: its boxes are no box of their own, and a number that changed is marked for a moment */
.vw{display:contents}.stat.just-changed{width:fit-content}
@media (prefers-reduced-motion:no-preference){.just-changed{animation:just-changed 1s ease-out}}
@keyframes just-changed{0%,40%{background:var(--mark,rgba(250,200,60,.45));border-radius:var(--radius-sm)}100%{background:transparent}}
"""

VIEW_LIVE_JS = r"""
// A view open on the screen ([data-view-live]) asks every 5 s, while the tab is shown, whether anything may have changed
// (304: nothing). Only then is the page fetched and the widgets that differ are put anew, with what was scrolled, opened and
// focused as it was; while the reader is busy with something in the page, it waits. Nothing is said to a screen reader.
function followViews() {
  const boxes = () => [...document.querySelectorAll("[data-view-live]")];
  if (!boxes().length) return;
  const EVERY = 5000, MOST = 60000, REDRAWS = 30000;
  const numbers = ".stat, h2 .badge, h3 .badge, .bar-n, .col header .n";
  const scrollers = ".board, .tablewrap, [data-scroll-key], ul.tree";
  let timer = 0, asking = false, pressed = false, wait = EVERY, gap = EVERY, hold = 0;
  document.addEventListener("pointerdown", () => { pressed = true; }, true);
  ["pointerup", "pointercancel", "dragend"].forEach((t) => document.addEventListener(t, () => { pressed = false; }, true));
  const busy = () => {
    const at = document.activeElement, sel = window.getSelection();
    return pressed || !!document.querySelector("dialog[open], details.menu-pop[open], .dragging, .pending, .aip-wait li, .touch-dragging")
      || !!(window.PH.lists && window.PH.lists.open())
      || boxes().some((b) => window.PH.typed(b) || (b.contains(at) && at.matches("input, textarea, select, [contenteditable]"))
        || (sel && !sel.isCollapsed && b.contains(sel.anchorNode)));
  };
  const same = (root, x) => x.getAttribute("href") && [...root.querySelectorAll("a[href]")].find((a) => a.getAttribute("href") === x.getAttribute("href"));
  function put(old, fresh) {
    const texts = [...old.querySelectorAll(numbers)].map((n) => n.textContent);
    const places = [...old.querySelectorAll(scrollers)].map((n) => [n.scrollLeft, n.scrollTop]);
    const said = (d) => ((d.querySelector("summary") || d).textContent || "").replace(/\d+/g, "#");
    const open = new Map([...old.querySelectorAll("details")].map((d) => [said(d), d.open]));
    const held = old.contains(document.activeElement) ? document.activeElement : null;
    const node = document.adoptNode(fresh);
    node.querySelectorAll("details").forEach((d) => { if (open.has(said(d))) d.open = open.get(said(d)); });
    old.replaceWith(node);
    window.PH.wire(node);
    if (window.PH.said) window.PH.said(node);
    node.querySelectorAll(scrollers).forEach((n, i) => { if (places[i]) [n.scrollLeft, n.scrollTop] = places[i]; });
    const again = held && same(node, held);
    if (again) again.focus({ preventScroll: true });
    node.querySelectorAll(numbers).forEach((n, i) => {
      if (n.textContent === texts[i]) return;
      n.classList.add("just-changed");
      setTimeout(() => n.classList.remove("just-changed"), 1000);
    });
  }
  // the widgets of one view that differ from what was last drawn; null: the page has to be loaded again
  function draw(mine, theirs) {
    const a = [...mine.querySelectorAll("[data-w]")], b = [...theirs.querySelectorAll("[data-w]")];
    mine.dataset.viewTag = theirs.dataset.viewTag;
    if (a.length !== b.length || a.some((x, i) => x.getAttribute("style") !== b[i].getAttribute("style"))) {
      mine.replaceChildren(...[...theirs.childNodes].map((n) => document.adoptNode(n)));
      window.PH.wire(mine);
      return theirs.querySelector("[data-picture]") || mine.querySelector("[data-picture]") ? null : 1;
    }
    let n = 0;
    for (let i = 0; i < a.length; i++) {
      if (a[i].dataset.w === b[i].dataset.w) continue;
      if (b[i].querySelector("[data-picture]")) return null;  // a picture is drawn as its page loads
      put(a[i], b[i]);
      n++;
    }
    return n;
  }
  async function look() {
    const get = (url, headers) => fetch(url, { credentials: "same-origin", cache: "no-store", headers });
    let changed = false, gone = false;
    for (const b of boxes()) {
      const res = await get(b.dataset.viewLive, { "If-None-Match": b.dataset.viewTag });
      if (res.status >= 500) throw new Error("away");
      if (res.redirected || (!res.ok && res.status !== 304)) gone = true;  // signed out, or no longer theirs to see
      else if (res.ok) changed = true;
    }
    if (!(changed || gone) || Date.now() < hold || busy()) return;
    if (gone) { location.reload(); return; }  // the ordinary answer for that
    const page = await get(location.href, {});
    if (page.status >= 500) throw new Error("away");
    if (!page.ok || page.redirected) { location.reload(); return; }
    const fresh = [...new DOMParser().parseFromString(await page.text(), "text/html").querySelectorAll("[data-view-live]")];
    if (busy()) return;  // asked again with the mark of what is shown
    const mine = boxes();
    if (mine.length !== fresh.length) { location.reload(); return; }
    const x = window.scrollX, y = window.scrollY;
    const drawn = mine.map((m, i) => draw(m, fresh[i]));
    if (drawn.includes(null)) { location.reload(); return; }
    window.scrollTo({ left: x, top: y, behavior: "instant" });
    // writes that change nothing here (a busy organization): the page is fetched less often
    gap = drawn.some((n) => n) ? EVERY : Math.min(gap * 2, REDRAWS);
    hold = Date.now() + gap - EVERY;
  }
  async function poll() {
    clearTimeout(timer);
    if (document.hidden || asking) return;
    asking = true;
    const t0 = Date.now();
    try {
      await look();
      wait = Math.min(MOST, Math.max(EVERY, 10 * (Date.now() - t0)));
    } catch (e) { wait = Math.min(MOST, wait * 2); }  // slow or away: less often, and nothing said
    asking = false;
    timer = setTimeout(poll, wait);
  }
  document.addEventListener("visibilitychange", () => { if (document.hidden) clearTimeout(timer); else poll(); });
  timer = setTimeout(poll, EVERY);
}
document.addEventListener("DOMContentLoaded", followViews);
"""
