"""The box an advanced search is typed in, in headless Chrome with the real script, by the keyboard only: what may come next
is put under it as it is typed, the arrows and Enter (or Tab) take one, Escape closes the list and keeps the text, Enter with
none picked searches, Shift and Enter starts a line, and a query that could not be read has the cursor where it went wrong. The
form beside it puts what it says in the box. The server is a stand-in for the two addresses the script asks.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import pytest
from chrome_helper import NO_FRAMES_JS, after_load, app_css, chrome_json
from nova.web import assets

pytestmark = pytest.mark.integration   # a browser

PAGE = """<!doctype html><meta charset=utf-8><style>%s</style><body><main>
<form class="q-form" action="/search/advanced" method="get"><label for="q-text">Query</label>
<div class="q-box"><textarea id="q-text" name="q" rows="2" data-q-suggest%s</textarea></div><button class="primary">Search</button></form>
<details class="q-build"><summary>Build it with a form</summary></details></main><pre id="out"></pre>
<script>%s
const FORM = (q) => `<form data-q-build data-q="${q}"><select name="f0"><option>status</option><option>due</option></select></form>`;
window.asked = [];
window.fetch = async (url) => {
  const u = new URL(url, "http://x"); window.asked.push(u.pathname + "?" + decodeURIComponent(u.search.slice(1)));
  if (u.pathname.endsWith("/build")) return { ok: true, text: async () => FORM(u.searchParams.get("f0") ? "due is empty" : u.searchParams.get("q")) };
  const q = u.searchParams.get("q"), pos = +u.searchParams.get("pos");
  const opt = (i, put, from) => `<div role="option" id="q-s${i}" aria-selected="false" data-from="${from}" data-to="${pos}" data-put="${put}"><b>${put}</b></div>`;
  const text = q === "ty" ? opt(0, "type ", 0) + opt(1, "text ", 0) : q === "type " ? opt(0, "= ", pos) : "";
  return { ok: true, text: async () => text };
};</script>
<script>%s</script><script>%s</script></body>"""

STEPS = """(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const box = document.getElementById("q-text"), menu = document.getElementById("q-suggest"), got = {};
  let sent = 0;
  box.form.addEventListener("submit", (ev) => { ev.preventDefault(); sent++; });
  const key = (k, more) => { const ev = new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true, ...more }); box.dispatchEvent(ev); return ev.defaultPrevented; };
  const type = async (t) => { box.value = t; box.setSelectionRange(t.length, t.length); box.dispatchEvent(new Event("input", { bubbles: true })); await wait(400); };
  got.start = [document.activeElement === box, box.selectionStart, menu.hidden];
  box.focus();
  await type("ty");
  got.open = [!menu.hidden, menu.children.length, box.hasAttribute("aria-activedescendant"), document.querySelector(".q-box [role=status]").textContent];
  key("ArrowDown"); key("ArrowDown"); got.second = box.getAttribute("aria-activedescendant");
  key("ArrowDown"); got.round = [box.getAttribute("aria-activedescendant"), menu.children[0].getAttribute("aria-selected"), menu.children[1].getAttribute("aria-selected")];
  got.took = key("Enter"); await wait(50);
  got.after = [box.value, box.selectionStart, sent, !menu.hidden, document.activeElement === box];
  key("ArrowDown"); got.tab = [key("Tab"), box.value]; await wait(50);
  await type("ty"); got.escape = [key("Escape"), menu.hidden, box.value];
  got.tabbed = key("Tab");
  await type("ty"); got.newline = [key("Enter", { shiftKey: true }), sent];
  got.enter = [key("Enter"), sent, menu.hidden];
  await type("nothing"); got.none = menu.hidden;
  box.value = "ty"; box.setSelectionRange(2, 2); key(" ", { ctrlKey: true, code: "Space" }); await wait(50); got.space = !menu.hidden;
  box.blur(); got.left = menu.hidden;
  const panel = document.querySelector(".q-build"); box.value = "status is empty"; panel.open = true;
  for (let i = 0; i < 100 && !panel.querySelector("select"); i++) await wait(20);
  got.form = window.asked[window.asked.length - 1];
  const pick = panel.querySelector("select"); pick.focus(); pick.value = "due"; pick.dispatchEvent(new Event("change", { bubbles: true }));
  await wait(100);
  got.wrote = [box.value, document.activeElement.name, panel.querySelectorAll("form").length];
  document.getElementById("out").textContent = JSON.stringify(got);
})().catch((e) => { document.getElementById("out").textContent = JSON.stringify({ error: String(e) }); });"""


def _page(box: str) -> str:
    return PAGE % (app_css(), box, NO_FRAMES_JS, assets.JS.replace("</script", "<\\/script"), after_load(STEPS))


def test_the_box_is_written_in_by_the_keyboard_alone():
    got = chrome_json(doc=_page(">"), window=(1024, 768))
    assert got["start"] == [False, 0, True]
    assert got["open"] == [True, 2, False, "2 suggestions"]        # none is picked until an arrow is pressed
    assert got["second"] == "q-s1" and got["round"] == ["q-s0", "true", "false"]
    assert got["took"] is True and got["after"] == ["type ", 5, 0, True, True]   # taken, not sent, and what comes next is offered
    assert got["tab"] == [True, "type = "]
    assert got["escape"] == [True, True, "ty"] and got["tabbed"] is False        # Tab leaves the box when nothing is picked
    assert got["newline"] == [False, 0] and got["enter"] == [True, 1, True]
    assert got["none"] is True and got["space"] is True and got["left"] is True
    assert got["form"] == "/search/advanced/build?draw=1&q=status+is+empty".replace("+", " ")
    assert got["wrote"] == ["due is empty", "f0", 1]


def test_a_query_that_could_not_be_read_has_the_cursor_where_it_went_wrong():
    got = chrome_json(doc=_page(' data-at="5" aria-invalid="true">type 😀= x'.replace("😀", "")), window=(1024, 768))
    assert got["start"] == [True, 5, True]
    got = chrome_json(doc=_page(' data-at="3">"😀" = x'), window=(1024, 768))
    assert got["start"] == [True, 4, True]                         # counted in characters, as the server counts them
