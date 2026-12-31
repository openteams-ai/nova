"""What an event was about, for whoever may not open it: an event on a work item names the item only for those the item is open to
(``Viewer.event`` asks ``Engine.open_to``); for anyone else, whoever audits the track too, it is "a piece of work you may not see", with no
link, on the track, a member's page, an event's causes, the access report and the API; and where a limit keeps the record that the work is about
from them, a policy owner too, all that is said is "a limited record" (tests/test_track_limited.py). In a yard whose documents everybody reads
(tests/test_limits.py)."""
import json
import re
from collections import Counter

import pytest

from conftest import M, private, run_on
from dmstree import doc, open_run, ref
from nova import acting
from nova.limits import SEE
from nova.live import live_of
from nova.visibility import Viewer
from nova.web.server import App
from test_limits import yard  # noqa: F401 - yard is a fixture
from test_web import call, server, token  # noqa: F401 - server is a fixture

HIDDEN, LIMITED = "a piece of work you may not see", "a limited record"
TITLE = "Zephyr at the top"


def _limited(h, at):
    with acting.at_a_page(M(h, "sam")):
        h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"], why="Not agreed yet")


def _private(h, at):
    private(h, at["space"], ["sam"])


def _row(page: str, seq: int) -> str:
    return page.split(f'<a href="/track/{seq}">', 1)[1].split("</tr>", 1)[0]


@pytest.mark.parametrize("close", [_limited, _private])
def test_an_event_on_work_says_what_it_was_on_to_whoever_may_open_the_work_and_to_nobody_else(yard, server, close):  # noqa: F811
    h, at = yard
    item = run_on(h, at["top"], "dms-document")["item"]
    h.engine.claim(M(h, "sam"), item)
    h.engine.release(M(h, "sam"), item)
    seq = {e["action"]: e["seq"] for e in h.track.list(actor="sam", limit=20) if e["subject"] == f"item:{item}"}
    took, gave = seq["item.claimed"], seq["item.released"]
    rana, sam = token(h, "rana"), token(h, "sam")   # Rana audits the track; Sam wrote the document
    places = ("/track?actor=sam", "/team/sam", f"/track/{took}")
    named = f'<a href="/items/{item}">'
    for path in places:
        assert named in _row(call(server, "GET", path, rana)[1], took), path
    events = lambda who: {e["seq"]: e for e in json.loads(call(server, "GET", "/api/events?actor=sam", who)[1])["events"]}  # noqa: E731
    assert events(rana)[took]["subject"] == f"item:{item}"
    close(h, at)
    for path in places:
        page = call(server, "GET", path, rana)[1]
        row = _row(page, took)   # (a member's page has a form to give their work to somebody too: its events are the last table)
        assert LIMITED in row and TITLE not in page and item not in page[page.rindex("<table"):], path
        assert "<a" not in row.split(LIMITED)[0].rsplit("<td", 1)[1], path
    assert events(rana)[took]["subject"] == LIMITED and item not in json.dumps(events(rana)[gave])
    assert named in _row(call(server, "GET", "/team/sam", sam)[1], took) and events(sam)[took]["subject"] == f"item:{item}"


def test_an_event_on_a_notice_says_which_to_whom_the_notice_is_for(yard, server):  # noqa: F811
    h, at = yard
    live_of(h).comment(M(h, "sam"), at["top"], "@liam is this the right one?")
    notice = next(i for i in h.engine.inbox(M(h, "liam")) if i["kind"] == "notice" and TITLE in i["title"])
    h.engine.acknowledge(M(h, "liam"), notice["id"])
    seq = next(e["seq"] for e in h.track.list(actor="liam", limit=20) if e["action"] == "notice.acknowledged")
    assert TITLE in _row(call(server, "GET", "/team/liam", token(h, "liam"))[1], seq)
    row = _row(call(server, "GET", "/team/liam", token(h, "rana"))[1], seq)
    on = next(c for c in row.split("<td") if HIDDEN in c)   # (what it was because of, a comment on a document she may open, is told)
    assert TITLE not in on and "<a" not in on and notice["id"] not in row


@pytest.mark.parametrize("close", [_limited, _private])
def test_how_a_record_was_reached_names_the_work_only_to_whoever_may_open_it(yard, close):  # noqa: F811
    h, at = yard
    run = run_on(h, at["top"], "dms-document")
    app, rana, sam = App(h), M(h, "rana"), M(h, "sam")
    hows = (f"work item {run['item']}", f"run {run['id']}")
    words = lambda how, who: re.sub(r"<[^>]+>", "", app._how(how, who))  # noqa: E731
    for how in hows:
        assert "href=" in app._how(how, rana) and "may not see" not in words(how, rana), how
    close(h, at)
    for how in hows:
        assert App(h)._how(how, M(h, "rana")) == f"In {HIDDEN}", how
        assert "href=" in App(h)._how(how, sam) and "may not see" not in words(how, sam), how


def _queries(h, monkeypatch, ask) -> Counter:
    """What ``ask`` asks of the database, by collection and kind of question."""
    from nova import restrictions
    monkeypatch.setattr(restrictions, "_TTL", float("inf"))   # (read again every couple of seconds of real time: not between two counts)
    ask()
    asked, kind = Counter(), type(h.db.items.c)
    with monkeypatch.context() as m:
        for name in ("find", "aggregate", "count_documents"):
            real = getattr(kind, name)
            m.setattr(kind, name, lambda self, *a, _real=real, _name=name, **k: (asked.update([(self.name, _name)]), _real(self, *a, **k))[1])
        ask()
    return asked


def _worked_on(h, at, n: int, start: int = 0) -> None:
    """Sam takes and gives back the work on ``n`` new documents."""
    sam = M(h, "sam")
    for k in range(start, start + n):
        item = open_run(h, "dms-document", ref(doc(h, "sam", f"Zephyr, page {k}", at["level 7"])))["item"]
        h.engine.claim(sam, item)
        h.engine.release(sam, item)


@pytest.mark.parametrize("path", ["/api/events?actor=sam", "/track?actor=sam"])
@pytest.mark.parametrize("close", [None, _private])
def test_a_long_track_asks_the_database_no_more_than_a_short_one(yard, server, monkeypatch, path, close):  # noqa: F811
    h, at = yard
    if close:
        close(h, at)
    rana = token(h, "rana")
    _worked_on(h, at, 2)
    few = _queries(h, monkeypatch, lambda: call(server, "GET", path, rana))
    _worked_on(h, at, 10, 2)
    many = _queries(h, monkeypatch, lambda: call(server, "GET", path, rana))
    assert many.total() <= few.total() + 2, {k: (few[k], n) for k, n in many.items() if n > few[k]}


def test_what_the_events_answered_is_read_for_all_of_them_at_once(yard, monkeypatch):  # noqa: F811
    """Also where that was about other work than the page's own events are."""
    h, at = yard
    _worked_on(h, at, 12)
    took = [e["seq"] for e in h.track.list(actor="sam", limit=200) if e["action"] == "item.claimed"]
    made = next(e for e in h.track.list(actor="sam", limit=200) if e["action"] == "record.created")
    page, rana = [{**made, "cause": seq} for seq in took], M(h, "rana")
    said = App(h)._events(page, rana)
    assert len(took) == 12 and said.count("<a href=\"/items/") == 12

    def ask(evs):
        with h.definitions_read_once(), h.db.reads_once():   # as a page's request reads
            App(h)._events(evs, rana)
    few, many = _queries(h, monkeypatch, lambda: ask(page[:2])), _queries(h, monkeypatch, lambda: ask(page))
    assert many.total() <= few.total() + 2, {k: (few[k], n) for k, n in many.items() if n > few[k]}


def test_a_reader_s_events_are_read_ahead_as_they_are_looked_through(yard, monkeypatch):  # noqa: F811
    """One who does not audit the track is told only of some, so each is asked of first (``Viewer.latest``)."""
    h, at = yard
    _worked_on(h, at, 12)

    def ask(limit):
        with h.definitions_read_once(), h.db.reads_once():   # as a page's request reads
            Viewer(h, M(h, "jo")).latest(limit, actor="sam")
    few, many = _queries(h, monkeypatch, lambda: ask(2)), _queries(h, monkeypatch, lambda: ask(24))
    assert many.total() <= few.total() + 2, {k: (few[k], n) for k, n in many.items() if n > few[k]}
