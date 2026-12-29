"""The script and the styles of the box that adds a record at the end of a list (``add_here.py``), added to app.js and app.css."""

from __future__ import annotations

ADD_HERE_JS = r"""
// A title typed at the end of a list (form.aip), and Enter: it is sent while the next is typed, one after the other, so the
// records come in the order they were typed. What is on its way is listed over the box. When all are answered the lists are
// drawn again by the server, the box, what is being typed in it and the keyboard where they were. A record that needs more
// than its title is asked for the rest in the dialog; one refused says why under the box, its title back in it.
(function () {
  const line = (box) => box.querySelector("input[type=text]");
  const like = (key) => [...document.querySelectorAll("form.aip")].filter((b) => b.dataset.aip === key);
  // one box of the page, found again once the lists are drawn again (two may be alike: the first stays the first)
  const place = (box) => ({ key: box.dataset.aip, n: like(box.dataset.aip).indexOf(box) });
  const find = (at) => like(at.key)[at.n] || null;
  // what is typed in the boxes, and which has the keyboard: read before the lists are drawn again, put back by the function given
  window.PH.keepTyped = () => {
    const held = [...document.querySelectorAll("form.aip")].map((box) => {
      const i = line(box), kind = box.elements._kind;
      return { at: place(box), text: i.value, kind: kind && kind.value, on: document.activeElement === i, from: i.selectionStart, to: i.selectionEnd,
        y: box.getBoundingClientRect().top };
    });
    return () => {
      held.forEach((h) => {
        const box = find(h.at), i = box && line(box);
        if (!i || (!h.text && !h.on && !h.kind)) return;
        i.value = h.text;
        if (h.kind) box.elements._kind.value = h.kind;
        if (h.on) {   // the box stays where it is in the window, whatever the lists above it have now
          i.focus({ preventScroll: true }); i.setSelectionRange(h.from, h.to);
          window.scrollBy({ top: box.getBoundingClientRect().top - h.y, behavior: "instant" });
        }
      });
    };
  };
  const waiting = [];   // titles typed and not answered yet: { at, body, action, typed }
  let going = false;
  function note(box) {   // the titles of this box on their way, over it: the box itself stays where it is, while it is typed in
    const y = document.activeElement === line(box) && box.getBoundingClientRect().top;
    noted(box);
    if (y !== false) window.scrollBy({ top: box.getBoundingClientRect().top - y, behavior: "instant" });
  }
  function noted(box) {
    const mine = waiting.filter((w) => find(w.at) === box);
    let list = box.previousElementSibling;
    if (!list || !list.matches("ul.aip-wait")) {
      if (!mine.length) return;
      list = document.createElement("ul"); list.className = "aip-wait"; box.before(list);
    }
    list.replaceChildren(...mine.map((w) => { const li = document.createElement("li"); li.textContent = w.typed; return li; }));
    if (!mine.length) list.remove();
  }
  function told(at, words, kind, links) {   // said under the box it was typed in
    const box = find(at);
    if (!box) return;
    const p = document.createElement("p");
    p.className = "aip-said " + kind; p.setAttribute("role", kind === "error" ? "alert" : "status");
    p.append(words);
    (links || []).forEach(([href, text]) => {
      const a = document.createElement("a");
      a.href = NovaPfx.url(href); a.textContent = text; p.append(" ", a);
    });
    let last = box;
    while (last.nextElementSibling && last.nextElementSibling.matches(".aip-said")) last = last.nextElementSibling;
    last.after(p);
  }
  function seen(row) {   // in the window now, and not under the bar at its top
    const r = row.getBoundingClientRect(), top = document.elementFromPoint(r.left + 2, r.top + r.height / 2);
    return !!top && (row.contains(top) || top.contains(row));
  }
  async function ask(action, body) {
    try {
      const res = await fetch(action, { method: "POST", body, credentials: "same-origin", headers: { "X-Modal": "1" } });
      return (res.headers.get("Content-Type") || "").includes("json") ? await res.json() : { ok: false, error: "Nova could not add it." };
    } catch (_) { return { ok: false, error: "Nova did not answer, so this may not be added. Reload the page to see." }; }
  }
  async function run() {
    if (going) return;
    going = true;
    const made = [], after = [];
    while (waiting.length) {
      const w = waiting[0], got = await ask(w.action, w.body);
      waiting.shift();
      if (got.ok) made.push({ ...w, ...got });
      else after.push({ ...w, ...got });
    }
    await shown(made);
    going = false;
    after.forEach((w, i) => {
      if (w.asks && i === after.findIndex((x) => x.asks)) { window.PH.dialog().show(w.asks, w.title, false, true); rest(w); return; }
      const box = find(w.at);
      if (box && !line(box).value) line(box).value = w.typed;   // back in the box, unless the next is being typed there
      told(w.at, w.typed + " was not added. " + (w.error || "It needs more than its title."), "error", w.form ? [[w.form, "Open the form"]] : []);
    });
    if (waiting.length) run();   // typed while the lists were drawn
  }
  async function shown(made) {   // the lists as they are now; a record its own list does not hold (a filter, a limit), or has out of sight, is named under the box
    if (made.length && window.PH.lists.open()) {   // a value is open in a list: its save draws them, so nothing typed there is lost
      made.forEach((m) => told(m.at, "Added:", "added", [[m.href, m.title]]));
    } else if (made.length) {
      await window.PH.lists.redraw();
      made.forEach((m) => {
        const box = find(m.at), list = box && box.closest(".col, .section");
        const href = new URL(NovaPfx.url(m.href), location.href).pathname;
        const row = list && [...list.querySelectorAll("a[href]")].find((a) => a.pathname === href);
        if (list && !row) told(m.at, "Added. This list does not show it.", "added", [[m.href, "Open " + m.title]]);
        else if (row && !seen(row)) told(m.at, "Added:", "added", [[m.href, m.title]]);
      });
    }
    document.querySelectorAll("form.aip").forEach(note);
    if (made.length) window.PH.lists.say(made.length === 1 ? "Added " + made[0].title + "." : "Added " + made.length + " records.");
  }
  function rest(w) {   // the rest of one: sent from the dialog, and the person is back in the box
    const dlg = document.querySelector("dialog.form-modal[open]"), form = dlg && dlg.querySelector("form[data-aip-rest]");
    if (!form) return;
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); ev.stopImmediatePropagation();   // (the dialog's own sending would load the page again)
      if (form.dataset.posted) return;
      form.dataset.posted = "1";
      const got = await ask(form.action, new URLSearchParams(new FormData(form)));
      if (got.asks) { window.PH.dialog().show(got.asks, got.title, true); rest(w); return; }
      dlg.close();
      if (got.ok) await shown([{ ...w, ...got }]); else told(w.at, w.typed + " was not added. " + got.error, "error");
      const box = find(w.at);
      if (box) line(box).focus();
    }, true);
  }
  document.addEventListener("submit", (ev) => {
    const box = ev.target;
    if (!(box instanceof HTMLFormElement) || !box.matches("form.aip")) return;
    ev.preventDefault(); window.PH.freeForm(box);   // it is sent from here: the next Enter counts at once, also while the page is busy
    const i = line(box), typed = i.value.trim();
    if (!typed) return;
    box.parentNode.querySelectorAll(":scope > .aip-said").forEach((p) => p.remove());
    waiting.push({ at: place(box), action: box.action, body: new URLSearchParams(new FormData(box)), typed });
    i.value = ""; i.focus();
    note(box); run();
  });
})();
"""

ADD_HERE_CSS = """
/* ---- a record added at the end of a list */
.aip{display:flex;align-items:center;gap:8px;margin:4px 0 0;max-width:640px}
.aip input[type=text]{flex:1;min-width:0;margin:0;background:transparent;border-color:transparent}
.aip input[type=text]:hover{background:var(--input-hover)}
.aip input[type=text]:focus{background:var(--input-bg);border-color:var(--focus)}
.aip select{width:auto;margin:0}
.aip input:placeholder-shown~button{visibility:hidden}
.aip-wait{list-style:none;margin:4px 0 0;padding:0}
.aip-wait li{padding:6px 8px;color:var(--subtle)}
.aip-said{margin:4px 8px 0;font-size:14px;overflow-wrap:anywhere}
.aip-said.error{color:var(--danger-fg)}
@media (max-width:640px){.aip{flex-wrap:wrap}.aip select{flex:0 0 100%}.aip input[type=text]{font-size:16px;min-height:44px}}
"""
