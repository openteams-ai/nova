"""A picture's page in headless Chrome, with a real organization behind it (#511): the drawing is drawn in its frame, a shape of it opens
its record, one that never finished is not started again unasked, and a drawing's code has the code editor. Goes through
tests/chrome_helper.py."""
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M
from nova.web.server import App
from sealed_world import inside
from test_pictures import CODE, Plans
from test_sealed_frame import press
from yard_world import at

pytestmark = pytest.mark.integration   # a browser

UNTIL = "const until = (f) => new Promise((go) => { const look = () => { const v = f(); v ? go(v) : setTimeout(look, 5); }; look(); });"


@contextmanager
def opened(hub, who: str, path: str):
    """The page at ``path`` of a real site, as ``who``: ``(chrome, tab, run)``."""
    app = App(hub, dev=True)

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            headers = {**{k.lower(): v for k, v in self.headers.items()}, "cookie": f"nova_as={M(hub, who)['id']}"}
            sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, out, body = app.handle(self.command, self.path, headers, sent)
            body = body if isinstance(body, bytes) else body.encode()
            self.send_response(status)
            for k, v in {**out, "Content-Length": str(len(body))}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET  # noqa: N815 - the handler's own name for it

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{server.server_port}{path}", window=(1200, 900)) as (chrome, tab, run):
            run(UNTIL + " 1")
            yield chrome, tab, run
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def plans(hub):
    return Plans(hub)


DRAWN = "until(() => document.querySelector('.picture iframe') && !document.querySelector('.picture [data-box] button'))"


def test_an_approved_drawing_is_drawn_and_a_shape_opens_its_record(plans):
    plan = plans.plan(drawing=at(plans.drawing()))
    with opened(plans.hub, "sam", f"/records/{plan}") as (chrome, tab, run):
        assert run(DRAWN + ".then(() => 1)") == 1
        assert sum(n["nodeName"] == "rect" for n in inside(chrome, tab)) == 5
        shown = "[...document.querySelectorAll('.picture [data-pane]')].filter((p) => !p.hidden).map((p) => p.dataset.pane)"
        assert run(shown) == ["picture"]
        run("document.querySelector('.pic-tabs [value=data]').click()")
        assert run(shown) == ["data"] and "Gutter" in run("document.querySelector('.pic-data').innerText")
        looks = run("Promise.all(document.getAnimations().map((a) => a.finished)).then(() => [...document.querySelectorAll('.pic-tabs button')]"
                    ".map((b) => getComputedStyle(b).backgroundColor))")
        assert looks[0] == looks[2] == "rgba(0, 0, 0, 0)" != looks[1]   # the one that is pressed is seen to be, and the border of the three is not covered
        run("document.querySelector('.pic-tabs [value=picture]').click()")
        to = run("document.querySelector('[data-row=\"1\"] a').href")
        run("window.went = null; document.addEventListener('click', (ev) => { const a = ev.target.closest('a'); if (a) { ev.preventDefault(); window.went = a.href; } }), 1")
        run("document.querySelector('.picture iframe').scrollIntoView()")
        x, y = run("(() => { const r = document.querySelector('.picture iframe').getBoundingClientRect(); return [r.x, r.y]; })()")
        press(chrome, tab, x + 45, y + 15)
        assert run("until(() => window.went)") == to and to.endswith(plans.hub.search_records(M(plans.hub, "sam"), "Job", text="Gutter")[0]["id"])


def test_a_drawing_that_never_finished_waits_to_be_asked_for(plans):
    """What ends the page (all its memory taken) leaves the mark that a drawing had begun."""
    plan = plans.plan(drawing=at(plans.drawing()))
    with opened(plans.hub, "sam", f"/records/{plan}") as (chrome, tab, run):
        run(DRAWN + ".then(() => 1)")
        assert run("Object.keys(sessionStorage).filter((k) => k.startsWith('nova-drawing:')).length") == 0   # finished: no mark
        run(f"sessionStorage.setItem('nova-drawing:{plan}', '1'); window.addEventListener('pagehide', () => sessionStorage.setItem('nova-drawing:{plan}', '1')), 1")
        chrome.call("Page.enable", {}, tab)
        chrome.call("Page.reload", {}, tab)
        chrome.event("Page.loadEventFired", lambda p: True)
        run(UNTIL + " 1")
        assert run("until(() => document.querySelector('.picture [data-box] button')).then((b) => [b.textContent, !document.querySelector('.picture iframe')])") == ["Draw it", True]
        run("document.querySelector('.picture [data-box] button').click()")
        assert run(DRAWN + ".then(() => 1)") == 1


def test_the_code_of_a_drawing_is_written_in_the_code_editor(plans):
    ref = plans.drawing(approve=False)
    with opened(plans.hub, "liam", f"/records/{ref}?edit=1") as (_, _, run):
        got = run("until(() => document.querySelector('.cm-editor')).then(() => { const box = document.querySelector('textarea[data-code]'); "
                  "const was = box.editor.get(); box.editor.set('const a = 1;'); return [was, box.value, box.hidden, "
                  "[...document.querySelectorAll('.cm-line span')].map((s) => s.textContent).includes('const')]; })")
        assert got == [CODE, "const a = 1;", True, True], json.dumps(got)


def test_code_that_fails_in_the_prompt_box_goes_back_to_the_agent_by_itself(hub, monkeypatch):
    from test_prompt_box import DRAWN as BOXES
    from test_prompt_box import Box
    box = Box(hub, monkeypatch)
    run = box.ask("Boxes")
    box.works({**BOXES, "code": "function draw({rows}) {\n  return rows.nothing.more;\n}"})
    with opened(hub, "liam", f"/records/{box.open}/draw?asked={run['id']}") as (chrome, tab, look):
        chrome.event("Page.loadEventFired", lambda p: True) if look("!document.querySelector('[data-asked]')") else None
        look(UNTIL + " 1")
        assert "putting the code right" in look("until(() => document.querySelector('[data-asked]')).then((p) => p.textContent)")
    [second] = [r for r in hub.db.runs.find({"workflow_id": "picture-request"}) if r["id"] != run["id"]]
    assert second["ctx"]["picture"]["failed"] == {"kind": "TypeError", "line": 2}


def test_what_came_of_the_words_is_saved_under_a_title_that_can_be_read_whole(hub, monkeypatch):
    from test_prompt_box import DRAWN as BOXES
    from test_prompt_box import Box
    box = Box(hub, monkeypatch)
    run = box.ask("Boxes")
    box.works({**BOXES, "title": "Each open job of the workshop, by who does it"})
    with opened(hub, "liam", f"/records/{box.open}/draw?asked={run['id']}") as (_, _, look):
        at = "document.querySelector('input[name=title]')"
        assert look(f"[{at}.value.length, {at}.scrollWidth <= {at}.clientWidth]") == [45, True]
        field, save = look(f"[{at}, document.querySelector('button[value=save]')].map((x) => x.getBoundingClientRect().toJSON())")
        assert save["top"] >= field["bottom"] and save["left"] == field["left"]


def test_what_a_new_version_changes_in_the_code_stays_on_its_card(plans):
    hub, liam, ref = plans.hub, M(plans.hub, "liam"), plans.drawing()
    hub.move_record(liam, ref, "draft")
    hub.update_record(liam, ref, {"code": CODE + "\n// " + "a line much longer than the page is wide " * 9})
    with opened(hub, "liam", f"/records/{ref}") as (_, _, run):
        card, *code = run("[...document.querySelectorAll('.draft-beside, .draft-beside pre')].map((x) => x.getBoundingClientRect().toJSON())")
        assert len(code) == 2 and all(c["right"] <= card["right"] and c["width"] > card["width"] / 2 for c in code)
