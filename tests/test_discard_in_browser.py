"""The move dialog's "Discard what you typed?" question, in headless Chrome with the real script: a refusal the person
typed nothing into closes silently; a refusal that holds their typing, and typing with no refusal, ask first.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest
import json

from chrome_helper import chrome_json
from conftest import UNTIL_JS
from nova.web import assets

pytestmark = pytest.mark.integration   # a browser

FORM = ('<main><h1>Move</h1><div data-modal-body><form method="post" action="/move">{alert}'
        '<textarea name="note">{note}</textarea></form></div></main>')

SCRIPT = UNTIL_JS + """
const out = {asked: []};
window.confirm = (m) => { out.asked.push(m); return false; };   // answering no keeps the dialog, so it shows
const FORM = %s;
let typed = "";
window.fetch = (url, opts) => {
  if (opts && opts.method === "POST") {
    const note = new URLSearchParams(opts.body).get("note") || "";
    const html = FORM.replace("{alert}", '<p role="alert">Refused.</p>').replace("{note}", note);
    return Promise.resolve({ ok: false, status: 409, redirected: false, text: () => Promise.resolve(html) });
  }
  return Promise.resolve({ ok: true, status: 200, redirected: false, url: String(url), text: () => Promise.resolve(FORM.replace("{alert}", "").replace("{note}", "")) });
};
const dlg = () => document.querySelector("dialog.form-modal");
const open_ = () => until(() => dlg() && dlg().querySelector("textarea"), "the form");
const open = async () => { document.getElementById("go").click(); await open_(); };
const refuse = async () => { dlg().querySelector("form").requestSubmit(); await until(() => dlg() && dlg().querySelector("[role=alert]"), "the refusal"); };
const type = (t) => { const a = dlg().querySelector("textarea"); a.value = t; a.dispatchEvent(new Event("input", { bubbles: true })); };
const x = () => { const n = out.asked.length; dlg().querySelector(".fm-close").click(); return out.asked.length - n; };
// Close the dialog the way Esc does, and wait for nothing: Chrome fires its "close" event at the next animation frame,
// which headless Chrome under virtual time may never draw, so a wait for it hangs or not by chance. Nova does not wait
// for it either: the next click puts a closed dialog away itself (formModal's putAwayIfClosed).
const shut = () => { const d = dlg(); if (d) d.close(); };
const say = () => { document.getElementById("out").textContent = JSON.stringify(out); };
(async () => {
  try {
    await open(); await refuse(); out.refusedUntyped = x();
    shut();
    await open(); type("a long note"); await refuse(); out.refusedTyped = x();
    shut();
    await open(); type("hello"); out.typedOnly = x();
    // Esc, then the link in the same task: the close event has not fired yet, and the stubbed fetch answers in
    // microtasks, so before the fix the form landed in the closed dialog and the late event removed it, every time
    dlg().close(); document.getElementById("go").click();
    await open_();
    await new Promise((r) => setTimeout(r, 0));   // a turn in which the late close event may or may not come: either way
    const d = dlg();
    out.reopened = !!(d && d.open && d.querySelector("textarea")) && document.querySelectorAll("dialog.form-modal").length === 1;
  } catch (e) { out.error = e.message; }
  say();
})();
""" % json.dumps(FORM)


def test_discard_question_only_when_something_was_typed():
    doc = ("<!doctype html><meta charset=utf-8><body><a id=go href='/move' data-modal>Move</a><pre id=out></pre><script>"
           + assets.JS.replace("</script", "<\\/script") + "</script><script>window.addEventListener('load', () => {"
           + SCRIPT + "});</script></body>")
    got = chrome_json(doc=doc, budget=300000, timeout=60)
    assert got["refusedUntyped"] == 0
    assert got["refusedTyped"] == 1
    assert got["typedOnly"] == 1
    assert got["reopened"] is True
