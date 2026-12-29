"""The view screen's tabs are tabs of the record's page (issue #592, phase 3): each with an address, and none with nothing on it
that its reader may read. Walked on the boatyard of ``gates_yard``, whose day rates only the yard lead reads."""
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M
from gates_yard import FIELDS, a_yard, job_type
from nova import screens
from nova.schema import Screen
from nova.web.server import App, make_handler
from test_gates_asked import a_job
from test_screens_on_moves import the_yard
from test_type_form_in_browser import Page
from test_web import follow, server, token  # noqa: F401 - server is a fixture

VIEW = {"id": "yard-job-page", "title": "A job's page", "tab": [
    {"label": "Job", "fields": ["what", "keeper"]}, {"label": "Money", "fields": ["rate"]},
    {"label": "When & how long", "fields": ["due", "hours"]}, {"label": "Report", "fields": ["report", "paint"]}]}
JOB = job_type(field=[*FIELDS, {"name": "rate", "label": "Day rate", "type": "number", "scheme": "books"},
                      {"name": "report", "label": "Report", "type": "markdown"}], screens={"view": "yard-job-page"})


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "screens-on-the-page", monkeypatch, key="screens-on-the-page", job=JOB, edit=the_yard,
                  files={"screens/yard-job-page.json": VIEW})


def page(hub, server, ref, who="bo", q=""):  # noqa: F811
    code, got = follow(server, f"/records/{ref}{q}", token(hub, who))   # (a job is read inside its berth holder)
    assert code == 200, got
    return got[got.index("<main"):]


def tabs(got) -> list[tuple[str, str, bool]]:
    nav = got[got.index('<nav class="tabs" id="tabs"'):]
    return [(t, label, bool(on)) for t, on, label in re.findall(r'<a href="\?tab=([\w-]+)#tabs"( aria-current=page)?>(.*?)</a>', nav[:nav.index("</nav>")])]


def panel(got) -> str:
    return got[got.index('<div class="rec-tab"'):]


# ---------------------------------------------------------------------------------------- which there are (from plain data)
def screen(*tabs_):
    return Screen(id="page", title="", source="", tabs=[{"label": label, "fields": names} for label, names in tabs_])


def test_a_tab_is_called_by_its_label_and_one_with_nothing_to_read_is_not_there():
    sc = screen(("Job", ["what"]), ("Money", ["rate"]), ("When & how long", ["due"]), ("When, how long?", ["hours", "rate"]))
    assert [(t["id"], t["fields"]) for t in screens.page_tabs(sc)] == [
        ("screen-job", ["what"]), ("screen-money", ["rate"]), ("screen-when-how-long", ["due"]), ("screen-when-how-long-2", ["hours", "rate"])]
    # who may not read the rate: its tab is gone, the other keeps its address and what is left on it
    assert [(t["id"], t["fields"]) for t in screens.page_tabs(sc, {"rate"})] == [
        ("screen-job", ["what"]), ("screen-when-how-long", ["due"]), ("screen-when-how-long-2", ["hours"])]


def test_a_view_screen_of_one_tab_is_the_details():
    assert screens.page_tabs(screen(("Job", ["what", "due"]))) == [] and screens.page_tabs(None) == []


# ---------------------------------------------------------------------------------------- on the page
def test_the_address_keeps_the_tab(hub, server):  # noqa: F811
    ref = a_job(hub, due="2027-03-01", hours=3, keeper="bo", report="The hull is **sound**.", paint="red")
    first = page(hub, server, ref)
    assert [t[:2] for t in tabs(first)][:3] == [("details", "Job"), ("screen-when-how-long", "When &amp; how long"), ("screen-report", "Report")]
    assert {"history", "work"} <= {t[0] for t in tabs(first)} and tabs(first)[0][2]
    assert "Antifoul the hull" in panel(first) and "2027" not in panel(first)
    assert "The hull is" not in first   # a long text on a tab of its own is read there, and not above the tabs too
    when = page(hub, server, ref, q="?tab=screen-when-how-long")
    assert [t[0] for t in tabs(when) if t[2]] == ["screen-when-how-long"]
    assert "2027" in panel(when) and "Hours" in panel(when) and "Keeper" not in panel(when)
    report = panel(page(hub, server, ref, q="?tab=screen-report"))
    assert "<strong>sound</strong>" in report and "red" in report
    assert tabs(page(hub, server, ref, q="?tab=screen-gone"))[0][2]   # one that is no more opens the first


def test_a_tab_with_nothing_you_may_read_is_not_shown(hub, server):  # noqa: F811
    ref = a_job(hub)
    hub.update_record(M(hub, "una"), ref, {"rate": 90})
    assert "Money" in [t[1] for t in tabs(page(hub, server, ref, "una"))]
    assert "90" in panel(page(hub, server, ref, "una", "?tab=screen-money"))
    kept = page(hub, server, ref, "bo", "?tab=screen-money")
    assert "Money" not in kept and "Day rate" not in kept and tabs(kept)[0][2]


def test_a_tab_with_nothing_filled_in_says_so(hub, server):  # noqa: F811
    assert "Nothing is filled in here yet" in panel(page(hub, server, a_job(hub), q="?tab=screen-when-how-long"))


def test_by_keyboard_and_with_no_sideways_scroll_on_a_phone(hub):
    ref = a_job(hub, due="2027-03-01")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))   # (dev: the cookie says who)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with chrome_tab(f"{base}/records/{ref}", cookie=("nova_as", "una"), window=(390, 800)) as (chrome, tab, _):
            at = Page(chrome, tab, base)
            at.until("document.querySelector('#tabs a')")
            assert at.run("document.documentElement.scrollWidth <= window.innerWidth")
            at.run("document.querySelector('#tabs a').focus()")
            at.key("Tab")
            at.key("Tab")
            assert at.run("document.activeElement.textContent") == "When & how long"
            at.chrome.events.clear()
            at.key("Enter")
            at.chrome.event("Page.loadEventFired")
            assert at.run("location.search") == "?tab=screen-when-how-long"
            assert "2027" in at.run("document.querySelector('.rec-tab').innerText")
            assert at.run("document.documentElement.scrollWidth <= window.innerWidth")
    finally:
        httpd.shutdown()
        httpd.server_close()
