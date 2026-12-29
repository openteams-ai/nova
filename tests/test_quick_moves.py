"""A move that asks for nothing is made on the press or the drop, with no dialog and no "Are you sure?", on a board and on
the record's page alike, whether a person's by hand or an edge of the record's workflow; one that asks for a field, a
comment, a signature or a person to pick, or says something first, opens the dialog that asks for it. The server decides
both when it is asked (a board drawn before something changed is sent to the dialog), and refuses a post that skips what
the move needs (#510, #562).

The made-up type is an errand: a workflow moves it from waiting to going to finished, and people move it by hand from
finished to a few other places, each move asking for something else, or for nothing."""

import json
import re
import threading
import urllib.parse
from html import unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chrome_helper import app_css, chrome_json
from conftest import M, item_for, set_access
from nova import views as viewmod
from nova.web import assets
from nova.web.server import App
from test_web import token

ERRAND = '''id = "Errand"
scheme = "workshop-visits"
title = "{title}"
{top}
[[field]]
name = "title"
required = true
[[field]]
name = "reason"
[[field]]
name = "place"
[[field]]
name = "status"
type = "choice"
choices = ["waiting", "going", "finished", "filed", "parked", "noted", "put-off", "sent", "aside"]
[[signature]]
meaning = "Checked"
[lifecycle]
field = "status"
initial = "waiting"
gone = ["aside"]
terminal = ["filed", "parked", "noted", "put-off", "sent", "aside"]
abandoned = { "waiting" = "waiting", "going" = "going" }
{moves}
[[lifecycle.transition]]
from = ["finished"]
to = "filed"
label = "File it"
[[lifecycle.transition]]
from = ["finished"]
to = "parked"
label = "Park it"
asks = ["reason"]
[[lifecycle.transition]]
from = ["finished"]
to = "noted"
label = "Note it"
comment = true
[[lifecycle.transition]]
from = ["finished"]
to = "put-off"
label = "Put it off"
confirm = "Its place in the queue is given to someone else."
[[lifecycle.transition]]
from = ["finished"]
to = "sent"
label = "Send it"
requires = ["place"]
[[lifecycle.transition]]
from = ["finished"]
to = "aside"
label = "Put it aside"
'''

FLOW = '''id = "errand-flow"
title = "Errand"
record = "Errand"
[start]
to = "waiting"
[[state]]
id = "waiting"
label = "Waiting"
[[state.work]]
id = "take"
title = "Take it up"
kind = "{kind}"
{more}{asks}
[[edge]]
id = "took"
label = "Start it"
from = "waiting"
to = "going"
{ways}
[[state]]
id = "going"
label = "Going"
[[state.work]]
id = "do"
title = "Do it"
kind = "task"
persons_only = true
{who}
[[edge]]
id = "did"
label = "Finish it"
from = "going"
to = "finished"
[[state]]
id = "finished"
label = "Finished"
terminal = true
'''
MINE = 'assign_to = "{{run.started_by}}"\n'   # the work that follows names its own person: nobody to pick
NOTE = '[[state.work.fields]]\nname = "note"\ntype = "text"\n'
SIGN = 'meaning = "Checked"\n'
SAYS = ('[[lifecycle.transition]]\nfrom = ["waiting"]\nto = "going"\nby = "workflow"\nlabel = "Start it"\n'
        'confirm = "The shop is told at once."\n')
SKIP = '[[edge]]\nid = "skipped"\nlabel = "Skip it"\nfrom = "waiting"\nto = "finished"\n'


def errands(hub, *, kind="task", asks="", who=MINE, moves="", two=False):
    """The type and its workflow in force, as asked: what the first step asks, who does the next, what the type says of the moves,
    and whether the first step may end two ways."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    doc = ERRAND.replace("{moves}", moves)
    walked = 'workflow = { id = "errand-flow", when = "record.status in [\'waiting\', \'going\']" }'
    flow = FLOW.replace("{kind}", kind).replace("{asks}", asks).replace("{who}", who) \
        .replace("{more}", "" if kind == "gate" else "persons_only = true\n").replace("{ways}", SKIP if two else "")
    hub.approve(amara, "type", "Errand", hub.propose("type", rana, doc.replace("{top}", "").replace(moves, ""), "errands")["version"])
    hub.approve_workflow(amara, "errand-flow", hub.propose_workflow(rana, flow, "errands")["version"])
    set_access(hub, "errand-flow", exits={x: ["workshop-technician"] for x in ("took", "did", *(["skipped"] if two else []))})
    hub.approve(amara, "type", "Errand", hub.propose("type", rana, doc.replace("{top}", walked), "walked")["version"])
    return f"Errand/{hub.create_record(amara, 'Errand', {'title': 'Fetch the paint'})['id']}"


def finished(hub, **values):
    """An errand its workflow is done with: only people move it from here."""
    ref = errands(hub)
    for step in ("take", "do"):
        run = next(r for r in hub.engine.runs(record=ref) if r["status"] == "running")
        hub.engine.complete(M(hub, "amara"), item_for(hub, run, step), {})
    if values:
        hub.update_record(M(hub, "amara"), ref, values)
    return ref


def status(hub, ref):
    return hub.records.read(*ref.split("/", 1))["status"]


def offers(hub, ref, who="amara"):
    """Where the errand's card may go, as the board of errands says it to ``who``."""
    one, wrong = viewmod.widget({"kind": "board", "type": "Errand", "group_by": "status"}, 0)
    assert not wrong, wrong
    me = M(hub, who)
    got = viewmod.compute(hub, me, viewmod.View(id="t", title="T", widgets=[one]))[0]
    page = App(hub, dev=False).view_widget({"me": me, "query": {}, "path": "/views/t"}, me, got)
    found = re.search(rf'data-card="{ref}" data-moves="([^"]*)"', page)
    return json.loads(unescape(found.group(1))) if found else {}


def ask(hub, method, path, form=None, who="amara", **headers):
    """(status, where it sends the browser, the page)."""
    head = {"authorization": f"Bearer {token(hub, who)}", "content-type": "application/x-www-form-urlencoded", **headers}
    code, got, page = App(hub, dev=False).handle(method, path, head, urllib.parse.urlencode(form or {}).encode())
    return code, got.get("Location") or got.get("X-Redirect") or "", page.decode()


def strip(hub, ref, who="amara"):
    page = ask(hub, "GET", f"/records/{ref}", who=who)[2]
    return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


# ---- an edge of the record's workflow
@pytest.mark.parametrize("two", [False, True], ids=["one way on", "two ways on"])
def test_an_edge_that_asks_for_nothing_is_made_on_the_drop_and_on_the_press(hub, two):
    ref = errands(hub, two=two)
    way = offers(hub, ref)["going"]
    assert way["how"] == "post" and way["label"] == "Start it"                       # no "…": nothing is asked
    code, where, _ = ask(hub, "POST", f"/records/{ref}/move", {"to": "going", "_ask": "1", "_back": "/views/t"})
    assert (code, where, status(hub, ref)) == (303, "/views/t", "going")             # made, and back to the board
    # and on the record's page the next one is a button that ends the step, not a link to a dialog
    row = strip(hub, ref)
    form = re.search(r'<form method="post" action="(/items/[^/]+/complete)" class="inline" data-quick>(.*?)</form>', row)
    assert form and ">Finish it</button>" in form.group(2) and "data-confirm" not in row
    sent = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', form.group(2)))
    code, where, _ = ask(hub, "POST", form.group(1), sent)
    assert (code, status(hub, ref)) == (303, "finished") and where.startswith(f"/records/{ref}")


@pytest.mark.parametrize("what", ["a field", "a signature", "a person to pick", "words said first", "a warning"])
def test_an_edge_that_asks_for_something_still_opens_its_dialog_and_moves_nothing_until_it_is_sent(hub, what, monkeypatch):
    signed = what == "a signature"   # a decision is between two ways at least
    from nova import engine as enginemod
    monkeypatch.setitem(enginemod.CORE_PROVIDERS, "errand-warning", lambda *a, **k: "The shop shuts at noon")
    ref = errands(hub, **{"a field": {"asks": NOTE}, "a signature": {"kind": "gate", "asks": SIGN}, "a person to pick": {"who": ""},
                          "words said first": {"moves": SAYS}, "a warning": {"asks": 'warn = "errand-warning"\n'}}[what], two=signed)
    way = offers(hub, ref)["going"]
    assert way["how"] == "screen" and way["label"] == "Start it…"
    code, where, _ = ask(hub, "POST", f"/records/{ref}/move", {"to": "going", "_ask": "1", "_back": "/views/t"})
    assert (code, where, status(hub, ref)) == (303, way["href"], "waiting")          # sent to the dialog, moved nowhere
    row = strip(hub, ref)                                                            # the same rule on the record's page
    assert "data-quick" not in row and re.search(rf'href="{way["href"].split("?")[0]}[^"]*" data-modal>Start it…<', row)
    dialog = ask(hub, "GET", way["href"])[2].split("data-modal-body", 1)[1]
    assert {"a field": 'name="note"', "a signature": 'name="passphrase"', "a person to pick": 'name="assign:',
            "words said first": "The shop is told at once.", "a warning": "The shop shuts at noon"}[what] in dialog


def test_of_two_ways_on_only_the_one_that_asks_opens_a_dialog_and_the_step_page_says_which(hub):
    ref = errands(hub, asks=NOTE + 'outcomes = ["took"]\n', two=True)
    way = offers(hub, ref)
    assert (way["going"]["how"], way["finished"]["how"]) == ("screen", "post")
    run = next(r for r in hub.engine.runs(record=ref) if r["status"] == "running")
    page = strip(hub, ref)
    assert "data-modal>Start it…<" in page and '<button class="secondary">Skip it</button>' in page
    me = M(hub, "amara")                                          # the step's own page, as work with no record page to go to has it
    page = App(hub, dev=False).page_item({"me": me, "query": {}, "path": "/", "headers": {}}, item_for(hub, run, "take"))
    assert "Each with “…” opens what to note for it" in str(page)


def test_the_server_refuses_an_answer_that_skips_what_the_edge_needs(hub):
    ref = errands(hub, asks=NOTE + "required = true\n", who="")
    run = next(r for r in hub.engine.runs(record=ref) if r["status"] == "running")
    post = lambda **f: ask(hub, "POST", f"/items/{item_for(hub, run, 'take')}/complete", {"_dialog": "1", **f})   # noqa: E731
    code, _, page = post(note="On my way")                                           # nobody picked for the work that follows
    assert (code, status(hub, ref)) == (422, "waiting") and "assign:" in page        # its dialog again, asking
    pick = re.search(r'name="(assign:[^"]+)"', page).group(1)
    code, _, page = post(**{pick: "amara"})                                          # the field left empty
    assert (code, status(hub, ref)) == (422, "waiting") and "Note" in page
    assert post(note="On my way", **{pick: "amara"})[0] == 303 and status(hub, ref) == "going"


# ---- a move made by hand
def test_a_move_by_hand_asks_only_for_what_it_needs_on_the_board_and_on_the_page(hub):
    ref = finished(hub)
    how = {to: m["how"] for to, m in offers(hub, ref).items()}
    assert how == {"filed": "post", "parked": "screen", "noted": "screen", "put-off": "screen", "sent": "screen", "aside": "screen"}
    row = strip(hub, ref)
    dialogs = set(re.findall(r'<a class="btn [^"]*" href="[^"]*/move\?to=([^"]+)" data-modal>', row))
    assert dialogs == {"parked", "noted", "sent"}
    menu = ask(hub, "GET", f"/records/{ref}")[2].split("class=menu-end", 1)[1].split("</details>", 1)[0]
    assert f'href="/records/{ref}/move?to=aside" data-modal' in menu                 # what sets it aside is in the page's "…" menu
    quick = {to: said for to, said in re.findall(r'data-quick><input type="hidden" name="to" value="([^"]+)">.*?<button class="[^"]+"([^>]*)>', row)}
    assert set(quick) == {"filed", "put-off"} and quick["filed"] == ""               # nothing to ask: no question
    assert "someone else" in quick["put-off"] and "data-confirm" in quick["put-off"]   # one that says something first keeps it
    assert "Move it to" not in row
    where = ask(hub, "POST", f"/records/{ref}/move", {"to": "put-off", "_ask": "1", "_back": "/views/t"})[1]
    assert where == f"/records/{ref}/move?to=put-off&_back=%2Fviews%2Ft" and status(hub, ref) == "finished"
    assert "Its place in the queue is given to someone else." in ask(hub, "GET", where)[2]
    assert ask(hub, "POST", f"/records/{ref}/move", {"to": "filed", "_ask": "1", "_back": "/views/t"})[1] == "/views/t"
    assert status(hub, ref) == "filed"


def test_a_field_a_move_only_requires_is_asked_for_only_while_it_is_empty(hub):
    ref = finished(hub)
    asked = lambda: next(m for m in hub.transition_screen(M(hub, "amara"), ref)["may"] if m["to"] == "sent")   # noqa: E731
    assert [a["name"] for a in asked()["asks"]] == ["place"] and offers(hub, ref)["sent"]["how"] == "screen"
    code, _, page = ask(hub, "POST", f"/records/{ref}/move", {"to": "sent"})         # skipped: refused, and its screen again
    assert (code, status(hub, ref)) == (422, "finished") and 'name="place"' in page
    hub.update_record(M(hub, "amara"), ref, {"place": "The boatyard", "reason": "held"})
    assert asked()["asks"] == [] and offers(hub, ref)["sent"]["how"] == "post"       # nothing is missing
    assert offers(hub, ref)["parked"]["how"] == "screen"                             # one the move says to ask is asked each time
    assert ask(hub, "POST", f"/records/{ref}/move", {"to": "sent", "_ask": "1"})[0] == 303 and status(hub, ref) == "sent"


def test_a_quick_move_refused_says_why_in_the_dialog_over_the_page(hub):
    ref = finished(hub)
    code, _, page = ask(hub, "POST", f"/records/{ref}/move", {"to": "filed", "_version": "1"}, **{"x-modal": "1"})   # an older version
    assert code == 409 and "data-modal-body" in page and "was not moved" in page and status(hub, ref) == "finished"


# ---- in the browser
def drawn(body, script):
    """A page of Nova's own style and script, with ``body`` on it, and ``script`` run once it is loaded."""
    return ("<!doctype html><meta charset=utf-8><title>T</title><style>" + app_css() + "</style><body><main>" + body
            + "<pre id=out></pre></main><script>" + assets.JS.replace("</script", "<\\/script") + "</script><script>"
            + "const until = (fn) => new Promise((go) => { const t = () => (fn() ? go() : setTimeout(t, 20)); t(); });\n"
            + "window.addEventListener('load', async () => {" + script + "});</script></body>")


BOX = "<!doctype html><body><main><h1>Start it</h1><div data-modal-body><p>Who does it?</p></div></main></body>"


class _Site(ThreadingHTTPServer):
    """A stand-in for Nova: ``pages`` by path (one may be made from what was asked so far), ``answers`` to a post by path, and what was asked of it, in order."""
    def __init__(self, pages, answers):
        self.pages, self.answers, self.asked = pages, answers, []
        super().__init__(("127.0.0.1", 0), _Answer)


class _Answer(BaseHTTPRequestHandler):
    def _say(self, code, page, **head):
        self.send_response(code)
        for k, v in {"Content-Type": "text/html; charset=utf-8", **head}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(page.encode())

    def do_GET(self):  # noqa: N802
        self.server.asked.append(("GET", self.path))
        page = self.server.pages.get(self.path.split("?")[0])
        page = page(self.server.asked) if callable(page) else page
        self._say(200 if page else 404, page or "")

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.asked.append(("POST", self.path))
        code, head, page = self.server.answers[self.path]
        self._say(code, page, **head)

    def log_message(self, *a):
        pass


def in_browser(pages, answers, at):
    site = _Site(pages, answers)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    try:
        return chrome_json(url=f"http://127.0.0.1:{site.server_port}{at}", window=(1024, 768), budget=20000), site.asked
    finally:
        site.shutdown()
        site.server_close()


@pytest.mark.integration   # a browser
def test_in_a_browser_a_quick_move_draws_the_same_page_again_as_it_was_left_and_a_refusal_opens_over_it():
    """The button posts from the page; the page is then drawn again at its own address (the tab it had open), not the one the
    answer names. The second time the server refuses: the page stays, with why in the dialog."""
    form = '<form method="post" action="%s" class="inline" data-quick><button class="primary">Finish it</button></form>'
    page = drawn(form % "/items/i1/complete" + form.replace("Finish", "File") % "/records/Errand/e1/move", """
        const [first, second] = document.querySelectorAll("form[data-quick] button");
        if (!sessionStorage.moved) { sessionStorage.moved = "1"; first.click(); return; }
        second.click();
        await until(() => document.querySelector("dialog.form-modal [role=alert]"));
        document.getElementById("out").textContent = JSON.stringify({ at: location.pathname + location.search,
          said: document.querySelector("dialog.form-modal [role=alert]").textContent, free: !second.disabled });""")
    no = '<body><main><h1>Not moved</h1><div data-modal-body><div role="alert">It changed.</div></div></main></body>'
    got, asked = in_browser({"/records/Errand/e1": page}, {
        "/items/i1/complete": (204, {"X-Redirect": "/records/Errand/e1#work"}, ""),
        "/records/Errand/e1/move": (409, {}, no)}, "/records/Errand/e1?tab=history")
    assert got == {"at": "/records/Errand/e1?tab=history", "said": "It changed.", "free": True}, got
    assert [a for a in asked if "favicon" not in a[1]] == [
        ("GET", "/records/Errand/e1?tab=history"), ("POST", "/items/i1/complete"),
        ("GET", "/records/Errand/e1?tab=history"), ("POST", "/records/Errand/e1/move")]


@pytest.mark.integration   # a browser
def test_in_a_browser_a_dialog_that_asks_for_nothing_opens_on_its_own_button_and_a_list_on_its_first_line():
    """Enter on "Start" starts. The way back beside it had the focus, so Enter went back to the list."""
    page = drawn('<a href="/start" data-modal>Start work</a>', """
        const at = () => document.activeElement && document.activeElement.textContent;
        document.querySelector("a[data-modal]").click();
        await until(() => at() === "Review the month" || at() === "File the month");
        const list = at();
        document.activeElement.click();
        await until(() => document.querySelector("dialog.form-modal form") && document.activeElement.closest("dialog.form-modal form"));
        document.getElementById("out").textContent = JSON.stringify([list, at()]);""")
    lines = '<a href="/start/review" data-modal>Review the month</a><a href="/start/file" data-modal>File the month</a>'
    form = ('<form method="post" action="/start"><input type="hidden" name="_workflow" value="review"><button class="primary">Start</button>'
            '<a class="btn secondary" href="/start" data-modal-close>Cancel</a><a class="btn subtle back" href="/start" data-modal>Back</a></form>')
    dialog = "<!doctype html><body><main><h1>Start work</h1><div data-modal-body>%s</div></main></body>"
    got, _ = in_browser({"/records/Errand/e1": page, "/start": dialog % lines, "/start/review": dialog % form}, {}, "/records/Errand/e1")
    assert got == ["Review the month", "Start"], got


@pytest.mark.integration   # a browser
def test_in_a_browser_a_card_whose_move_now_asks_for_something_goes_back_and_its_dialog_opens_over_the_board():
    moves = json.dumps({"going": {"how": "post", "label": "Start it"}}).replace('"', "&quot;")
    board = (f'<div class="board"><section class="col" data-col="waiting"><header><span class="n">1</span></header>'
             f'<div class="tile movable" data-card="Errand/e1" data-moves="{moves}" draggable="true"><a href="/records/Errand/e1">Fetch</a>'
             f'<form method="post" action="/records/Errand/e1/move" class="move-to"><select name="to"><option value="going" selected>Start it'
             f'</option></select><button>Move</button></form></div></section>'
             f'<section class="col" data-col="going"><header><span class="n">0</span></header></section></div>')
    page = drawn(board, """
        document.querySelector("form.move-to button").click();
        await until(() => document.querySelector("dialog.form-modal [data-modal-close], dialog.form-modal .fm-body p:not([role])"));
        document.getElementById("out").textContent = JSON.stringify({ at: location.pathname,
          col: document.querySelector("[data-card]").closest(".col").dataset.col,
          said: document.querySelector("dialog.form-modal .fm-body").textContent });""")
    got, asked = in_browser({"/views/t": page, "/items/i1/answer": BOX}, {
        "/records/Errand/e1/move": (303, {"Location": "/items/i1/answer?_back=/views/t"}, "")}, "/views/t")
    assert got == {"at": "/views/t", "col": "waiting", "said": "Who does it?"}, got
    assert ("POST", "/records/Errand/e1/move") in asked


@pytest.mark.integration   # a browser
def test_in_a_browser_a_wide_board_stays_where_it_was_scrolled_to_when_a_card_moves():
    def board(col):
        moves = json.dumps({"going": {"how": "post", "label": "Start it"}}).replace('"', "&quot;")
        card = (f'<div class="tile movable" data-card="Errand/e1" data-moves="{moves}" draggable="true"><a href="/records/Errand/e1">Fetch</a>'
                f'<form method="post" action="/records/Errand/e1/move" class="move-to"><select name="to"><option value="going" selected>Start it'
                f'</option></select><button>Move</button></form></div>')
        return ('<div class="board" style="overflow-x:auto;display:flex;width:600px">' + "".join(
            f'<section class="col" style="flex:0 0 700px" data-col="{c}"><header><span class="n">0</span></header>{card if c == col else ""}</section>'
            for c in ("waiting", "going", "finished")) + "</div>")
    page = drawn(board("waiting"), """
        const at = () => document.querySelector(".board");
        at().scrollLeft = 300;
        document.querySelector("form.move-to button").click();
        await until(() => document.querySelector('[data-col="going"] [data-card]:not(.pending)'));
        document.getElementById("out").textContent = JSON.stringify({ left: at().scrollLeft });""")
    after = drawn(board("going"), "")
    got, _ = in_browser({"/views/t": lambda asked: after if any(m == "POST" for m, _ in asked) else page}, {
        "/records/Errand/e1/move": (303, {"Location": "/views/t"}, "")}, "/views/t")
    assert got == {"left": 300}, got
