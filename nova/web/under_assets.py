"""The script and the styles of what is under a record (``under_pages.py``), added to app.js and app.css."""

from __future__ import annotations

UNDER_JS = r"""
// What is under a record opens where it is listed (a[data-under]): the section is drawn by the server for the address that has it
// open, and put in the place of the one here. One at a time, each on what the last one left; the keyboard stays on the row.
(function () {
  let last = Promise.resolve();
  const fold = (ref) => document.querySelector('#under a[data-under="' + CSS.escape(ref) + '"]');
  async function turn(ref) {
    const a = fold(ref);
    if (!a) return;
    try {
      const res = await fetch(a.href, { credentials: "same-origin" });
      const fresh = res.ok ? new DOMParser().parseFromString(await res.text(), "text/html").getElementById("under") : null;
      if (!fresh) throw new Error("not drawn");
      const mine = document.adoptNode(fresh), typed = window.PH.keepTyped();   // what is being typed in its box stays there
      document.getElementById("under").replaceWith(mine);
      window.PH.wire(mine); typed();
      history.replaceState(history.state, "", a.href);
      const now = fold(ref);
      if (now) now.focus({ preventScroll: true });
    } catch (err) { NovaPfx.go(a.href); }
  }
  document.addEventListener("click", (ev) => {
    const a = ev.target.closest && ev.target.closest("a[data-under]");
    if (!a || ev.defaultPrevented || ev.button || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
    ev.preventDefault();
    last = last.then(() => turn(a.dataset.under));
  });
})();
"""

UNDER_CSS = """
/* ---- what is under a record */
.under-far{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;margin:0 0 12px;color:var(--subtle)}
.under-far b{font-weight:600;color:var(--fg)}.under-totals{gap:4px 24px}
.under-bar{display:flex;gap:2px;flex:0 1 240px;height:8px;border-radius:var(--radius-sm);overflow:hidden}
.under-bar i{flex:1 1 0;min-width:4px;background:var(--border)}
.under-bar .done{background:var(--success)}.under-bar .doing{background:var(--info-icon)}
/* as the other lists of a record's page (.held-rows): no box, thin lines, only the name in black; its columns are named, being its own */
#under .tablewrap{max-width:none;margin:0 0 0 -12px;padding-left:12px}
table.under{width:100%;margin:0}
table.under th{padding:4px 16px 4px 0;border:0;font-size:12px;line-height:16px;font-weight:400;color:var(--subtle)}
table.under td{padding:8px 16px 8px 0;vertical-align:middle;color:var(--subtle)}table.under :is(th,td):last-child{padding-right:0}
table.under tbody tr>td{border:0;border-top:1px solid var(--border)}table.under tbody tr:hover>td{background:none}
table.under td.t{width:100%;overflow-wrap:anywhere;padding-left:calc(var(--lvl,0)*24px);color:var(--fg)}table.under tr:hover td.t>a:not(.under-fold){text-decoration:underline}
table.under.folds td.t{padding-left:calc(24px + var(--lvl,0)*24px)}table.under.folds th:first-child{padding-left:24px}
table.under th:not(:first-child),table.under td:not(.t){white-space:nowrap}
.under-fold{display:inline-grid;place-items:center;width:24px;height:24px;margin:-4px 0 -4px -24px;vertical-align:middle;border-radius:var(--radius-sm)}
.under-fold::before{content:"";width:6px;height:6px;border:solid var(--subtle);border-width:0 2px 2px 0;transform:rotate(-45deg)}
.under-fold[aria-expanded=true]::before{transform:rotate(45deg)}
.under-fold:hover{background:var(--input-hover)}
table.under tr[data-place] td.t{position:relative;cursor:grab}
table.under tr[data-place]:hover td.t::before{content:"";position:absolute;left:-12px;top:50%;width:10px;height:16px;margin-top:-8px;pointer-events:none;background:radial-gradient(circle,var(--subtle) 1.2px,transparent 1.5px) 0 0/5px 5px}
table.under tr.dragging{opacity:.5}table.under tr.pending{opacity:.6;pointer-events:none}
[data-ranked] table.under tr:is(.place-before,.place-after){box-shadow:none}
table.under tr.place-before>td{box-shadow:inset 0 2px 0 0 var(--brand)}table.under tr.place-after>td{box-shadow:inset 0 -2px 0 0 var(--brand)}
@media (prefers-reduced-motion:no-preference){.under-fold::before{transition:transform .1s}}
@media (forced-colors:active){.under-bar{border:1px solid CanvasText}.under-bar .done{background:Highlight}.under-bar .doing{background:GrayText}}
@media (max-width:640px){table.under,table.under tbody{display:block}table.under thead{display:none}
table.under tr{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;padding:8px 0 8px calc(var(--lvl,0)*16px);border-top:1px solid var(--border)}
table.under tbody tr>td{display:block;border:0;padding:0}table.under td.t{flex:1 1 100%;white-space:normal}table.under.folds tr{padding-left:calc(24px + var(--lvl,0)*16px)}table.under.folds td.t{padding-left:0}
table.under td:empty{display:none}}
"""
