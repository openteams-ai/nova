"""The script and the styles of who may see and change a record (``limit_pages.py``), added to app.js and app.css."""

from __future__ import annotations

LIMIT_JS = r"""
// The panel of a record's limits (form[data-told-by]) says what a choice changes as it is made: the server tells it, in the parts of the
// form marked data-told-part, and with it the mark that lets Save save what was told. Until its answer is there, or without it, the mark is
// that of an older choice, and Save tells it first.
(function () {
  const asked = new WeakMap();   // form -> the number of its last question
  const timers = new WeakMap();
  async function tell(form) {
    const n = (asked.get(form) || 0) + 1;
    asked.set(form, n);
    let text = "";
    try {
      const res = await fetch(form.dataset.toldBy, { method: "POST", body: new URLSearchParams(new FormData(form)), credentials: "same-origin", headers: { "X-Modal": "1" } });
      if (!res.ok) return;   // (Save says why)
      text = await res.text();
    } catch (_) { return; }
    if (asked.get(form) !== n || !form.isConnected) return;   // an older answer than what is chosen now
    new DOMParser().parseFromString(text, "text/html").querySelectorAll("[data-told-part]").forEach((part) => {
      const at = form.querySelector('[data-told-part="' + CSS.escape(part.dataset.toldPart) + '"]');
      if (at && at.innerHTML !== part.innerHTML) at.replaceChildren(...part.childNodes);
    });
  }
  document.addEventListener("change", (ev) => {
    const form = ev.target.closest && ev.target.closest("form[data-told-by]");
    if (!form || ev.target.name === "why") return;
    clearTimeout(timers.get(form));
    timers.set(form, setTimeout(() => tell(form), 150));
  });
})();
"""

LIMIT_CSS = """
svg.lock{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.row-lock{position:relative;display:inline-block;margin-left:4px;color:var(--subtle);vertical-align:-3px}.row-lock svg.lock{display:block}
.ot-row .row-lock{flex:none}.search-suggest a:hover .row-lock{color:inherit}
.rec-title{display:flex;flex:1;flex-wrap:wrap;align-items:center;gap:0 12px;min-width:min(420px,100%)}
.record .rec-title h1{flex:0 1 auto;min-width:0}
.rec-limit{display:inline-flex;align-items:center;gap:4px;min-height:24px;color:var(--subtle);font-size:14px;line-height:20px;text-decoration:none}
.rec-limit:hover{color:var(--fg);text-decoration:underline}
.limits{position:relative;max-width:680px}.limits h3{margin:0 0 4px;font-size:14px;line-height:20px}.limits .limit-of{margin:0 0 16px;font-weight:600}
.limits .limit-above{margin:0 0 16px;padding:0 0 0 12px;border-left:3px solid var(--border-bold)}.limits .limit-above ul{margin:0}.limits .limit-above p{margin:4px 0 0}
.limits form.limit-form{margin:0 0 16px;padding:0;border:0;background:none;box-shadow:none}
.limits fieldset.limit-kind{margin:0 0 20px}.limits fieldset.limit-kind legend{color:var(--fg);font-size:16px;line-height:24px}
.limits fieldset.limit-kind>small{display:block;color:var(--subtle)}.limits .limit-by{margin:4px 0 0;font-size:12px;line-height:16px}
.limits .limit-who{margin:4px 0 8px 24px}.limits .limit-who .pick{margin:0}.limits .pick-from{max-height:260px;overflow:auto}
.limits fieldset.limit-kind:has(>label>input[value=everyone]:checked) .limit-who{display:none}
.limits .limit-no{margin:4px 0 8px;padding:4px 8px;list-style:none;border-radius:var(--radius);background:var(--danger-bg);color:var(--danger-fg);font-size:13px}
.limits label.radio>input{flex:none}.limits table.kv p{margin:0}.limits .limit-follows:not(:has(h3)){display:none}
.limits .limit-follows{padding:12px;border-radius:var(--radius);background:var(--sunken)}.limits .limit-follows ul{margin:0}.limits .limit-follows ul+h3{margin-top:12px}
.limits .limit-follows li{overflow-wrap:anywhere}.limits .limit-follows .limit-warn{margin:0 0 8px;padding:8px 12px;list-style:none;border-radius:var(--radius);background:var(--warning-bg);color:var(--warning-fg)}.limits .limit-more{display:inline}.limits .limit-more[open]>summary{display:none}
.limits .limit-more>summary{display:inline;cursor:pointer;text-decoration:underline}
.limits .limit-now{margin:0 0 16px}
.limits-stuck{max-width:680px}.limits-stuck .limit-stuck{margin:16px 0 0}.limits-stuck .limit-stuck>:is(h2,p){margin:0}.limits-stuck form{margin:12px 0 0}.limits-stuck form>.filters{margin-bottom:0}.limits-stuck .limit-by{font-size:12px;line-height:16px}
@media (max-width:640px){
.limits-stuck :is(select,input:not([type=hidden]),button){min-height:44px}
.record .rec-title h1{flex:1 1 100%}:is(.record,.subject-banner) .rec-limit{min-height:44px;padding-right:12px}.limits .limit-who{margin-left:0}.limits label.radio{min-height:44px;margin-block:0}
.limits :is(input:not([type=radio],[type=checkbox],[type=hidden]),.pick-chips button){min-height:44px}.limits .pick-chips :is(.chip,button){height:44px}.limits .pick-chips button{min-width:44px}.limits .pick-in::after{top:12px}.limits .filters>*{flex:1;min-height:44px}
}
"""
