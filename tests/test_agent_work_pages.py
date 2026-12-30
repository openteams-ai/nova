"""Where the mark of an agent's work is shown (#86): a record's strip, what waits now on the records it holds, a package it
is in, the item's own page, the board, Your work and the comments; each such part of a page keeps itself current while the work goes on
(``nova/web/part_pages.py``)."""

import html
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import dms_org, item_for, M, make_doc, quiet, scheme_write, visit_run
from nova import clock
from nova.agents.runner import run_all_local
from nova.hub import member_ref
from nova.live import Live
from nova.web.server import App, make_handler
from test_journey import _pat, _visit
from test_office import _save, docs, mock_cool  # noqa: F401 - docs and mock_cool are fixtures
from test_package_folder import binder, leaf, make, ref, start, under, yard  # noqa: F401 - yard is a fixture
from test_record_head import ask, words
from test_web import token
from workshop_shapes import LAB

SPIN = 'class="jr-spin"'
QUEUED, AT_IT = "Queued for the Scheduling agent", "The Scheduling agent is working on it"
NO_WORKER = "No agent worker is running."


@pytest.fixture
def asked(hub):
    """A visit whose next work is the scheduling agent's: (hub, its record, the open item)."""
    run, at = _visit(hub, upto="requested")
    hub.note_worker("scheduling-agent")
    return hub, at, item_for(hub, run, "propose")


def get(hub, path, who="amara", key="", **headers):
    """(status, its ETag, what came back) of a part of a page asked for alone. ``key``: a token made before."""
    code, head, out = App(hub, dev=False).handle("GET", path, {"authorization": f"Bearer {key or token(hub, who)}", **headers}, b"")
    return code, head.get("ETag"), out.decode()


def page(hub, at, who="amara"):
    return ask(hub, "GET", App(hub, dev=False).record_href(at), who=who)[2]


def part(text, pid, tag="section"):
    """A part of a page by its id, to the end of its element."""
    got = text[re.search(rf'<{tag}[^>]* ?id="{pid}"', text).start():]
    depth = 0
    for m in re.finditer(rf"<(/?){tag}\b[^>]*>", got):
        depth += -1 if m[1] else 1
        if not depth:
            return got[:m.end()]
    raise AssertionError(f"{pid} is not closed")


def test_the_work_tab_marks_an_agent_s_work_and_its_rows_alone_follow_it(asked):
    hub, at, item = asked
    rows = part(ask(hub, "GET", f"{App(hub, dev=False).record_href(at)}?tab=work")[2], "work-rows", "div")
    assert QUEUED in words(re.search(r"<summary>.*?</summary>", rows, re.S)[0]) and rows.count(SPIN) == 1     # the row says it folded
    assert f'data-live="/records/{at}/work-rows" data-busy' in rows.split(">", 1)[0]
    assert get(hub, f"/records/{at}/work-rows")[2] == rows
    agent = M(hub, "scheduling-agent")
    hub.engine.claim(agent, item)
    assert AT_IT in words(get(hub, f"/records/{at}/work-rows", "jo")[2])
    hub.engine.release(agent, item, "no slot fits what was asked", escalate=True)
    alone = get(hub, f"/records/{at}/work-rows", "jo")[2]
    assert "Passed to people: no slot fits what was asked" in alone and "data-live" not in alone     # settled: it asks no more
    assert "Show what is yours to do" in alone and 'href="#work"' not in alone                        # the page it goes into has no such step


def test_the_list_of_all_work_marks_an_agent_s_work_and_follows_it_with_its_filters(asked, monkeypatch):
    hub, at, item = asked
    whole = ask(hub, "GET", "/runs?status=any", who="jo")[2]
    mine = part(whole, "runs", "div")
    assert QUEUED in words(mine) and 'data-live="/all-work/now?status=any" data-busy' in mine.split(">", 1)[0]
    assert get(hub, "/all-work/now?status=any", "jo")[2] == mine
    hub.engine.claim(M(hub, "scheduling-agent"), item)
    assert AT_IT in words(get(hub, "/all-work/now", "jo")[2])
    monkeypatch.setattr(App, "may_see_item", lambda *a, **kw: False)
    assert "aw-mark" not in get(hub, "/all-work/now", "jo")[2]                 # no mark of a step they may not see


# ------------------------------------------------------------------------------------------------ a record's strip
def test_the_strip_says_an_agent_s_work_is_queued_then_worked_on_then_done_and_only_then_stops_asking(asked):
    hub, at, item = asked
    strip = part(page(hub, at), "strip")
    said = words(strip)
    assert f"{QUEUED} : Propose a slot , due " in said and "Waiting for" not in said and strip.count(SPIN) == 1
    assert " data-busy" in strip.split(">", 1)[0] and f'data-live="/records/{at}/strip?at=' in strip
    hub.engine.claim(M(hub, "scheduling-agent"), item)
    assert f"{AT_IT} : Propose a slot" in words(part(page(hub, at), "strip"))
    hub.db.agent_workers.delete({})
    strip = part(page(hub, at), "strip")
    said = words(strip)
    assert re.search("Waiting for the .*Scheduling agent : Propose a slot , due", said) and said.count(NO_WORKER) == 1 and SPIN not in strip
    assert "data-live=" in strip.split(">", 1)[0] and "data-busy" not in strip.split(">", 1)[0]


def test_the_strip_says_who_did_the_last_work_when_nothing_is_waited_for(hub):
    run = visit_run(hub)
    at = hub.engine.run(run["id"])["record"]
    app = App(hub, dev=False)
    assert app._agent_did(M(hub, "amara"), at) == ""                       # it is still open
    item = item_for(hub, run, "draft")
    hub.db.items.set(item, {"status": "done", "claimed_by": "scribe-agent"})
    hub.db.runs.set(run["id"], {"status": "completed", "item": item})
    assert words(app._agent_did(M(hub, "amara"), at)).startswith("Done by the ")
    assert "Done by the " in words(part(page(hub, at), "strip"))
    hub.db.items.set(item, {"claimed_by": "amara"})                           # a person did it: the mark is an agent's
    assert app._agent_did(M(hub, "amara"), at) == ""


def test_the_strip_alone_is_the_page_s_own_and_gives_no_step_to_do_that_the_page_has_not_what_it_is_read_with(asked):
    hub, at, item = asked
    first = page(hub, at, "jo")
    url = html.unescape(re.search(r'id="strip"[^>]* data-live="([^"]*)"', first)[1])
    assert get(hub, url, "jo")[2] == part(first, "strip")
    agent = M(hub, "scheduling-agent")
    hub.engine.claim(agent, item)
    hub.engine.release(agent, item, "no slot fits what was asked", escalate=True)
    assert hub.engine.eligibility(M(hub, "jo"), hub.engine.item(item))[0]
    anew = part(page(hub, at, "jo"), "strip")
    assert f"/items/{item}/" in anew and "data-as-now" not in anew
    alone = get(hub, url, "jo")[2]
    assert "data-as-now" in alone and "Show what is yours to do" in alone and "/items/" not in alone
    assert "Passed to people: no slot fits what was asked" in alone and "aw-mark" not in anew    # why it is theirs now is on the page's own card


def test_a_part_asked_for_again_is_a_304_until_it_says_something_else_and_builds_nothing_while_nothing_is_written(asked, monkeypatch):
    hub, at, item = asked
    at_first = clock.instant()                                              # (a new minute is news: what is due is said by it)
    monkeypatch.setattr(clock, "instant", lambda: at_first)
    url, key = f"/records/{at}/strip?at=x", token(hub, "amara")
    code, tag, _ = get(hub, url, key=key)
    assert code == 200
    drawn = []
    real = App.workflow_strip
    monkeypatch.setattr(App, "workflow_strip", lambda self, *a, **kw: drawn.append(1) or real(self, *a, **kw))
    assert get(hub, url, key=key, **{"if-none-match": tag})[0] == 304 and not drawn
    hub.read_record(M(hub, "noor"), at)                                    # someone looked at it: nothing was written
    assert get(hub, url, key=key, **{"if-none-match": tag})[0] == 304 and not drawn
    hub.update_record(M(hub, "jo"), next(f"Customer/{c['id']}" for c in hub.records.search("Customer", limit=1)), {"gender": "unknown"})
    code, moved, _ = get(hub, url, key=key, **{"if-none-match": tag})                # written elsewhere: looked at, and nothing new for it
    assert code == 304 and moved != tag and drawn
    hub.engine.claim(M(hub, "scheduling-agent"), item)
    code, _, now = get(hub, url, key=key, **{"if-none-match": moved})
    assert code == 200 and AT_IT in words(now)


@pytest.mark.parametrize("what", ["strip", "waiting-now", "pieces", "work-rows", "started-from", "threads"])
def test_a_part_of_a_record_is_refused_to_whoever_may_not_read_it_whatever_they_say_they_have(hub, what):
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub), inputs=dict(LAB))
    kept = hub.engine.run(run["id"])["record"]                              # jo reads no service records
    code, tag, _ = get(hub, f"/records/{kept}/{what}")
    assert code == 200 and get(hub, f"/records/{kept}/{what}", "jo", **{"if-none-match": tag})[0] == 403
    assert get(hub, f"/records/{kept.split('/')[0]}/nothing-here/{what}")[0] == 404


def test_a_reader_who_may_not_see_the_step_is_told_nothing_of_the_agent(hub):
    run, at = _visit(hub, upto="in-progress")
    hub.engine.complete(M(hub, "amara"), item_for(hub, run, "end"), {"transcript": "x" * 50, "visit_type": "minor", "minutes": 10})
    hub.note_worker("scribe-agent")
    assert SPIN in part(page(hub, at), "strip")
    theirs = page(hub, at, "jo")
    assert SPIN not in theirs and "aw-mark" not in theirs


# ------------------------------------------------------------------------------------------------ the package a record is in
def test_a_record_of_a_package_says_an_agent_is_working_on_all_of_it(yard):  # noqa: F811
    h = yard
    b = binder(h)
    inside = ref(leaf(h, make(h, "Section", {"title": "Hulls", **under(b)})))
    item = item_for(h, start(h, "binder-flow", b), "check")
    app, una = App(h, dev=False), M(h, "una")
    def said(at=inside, me=una):
        rec = h.records.read(*at.split("/", 1))
        return app._package_work(me, at, rec, h.type_for(h.record_type(at.split("/", 1)[0]), rec))
    assert said() == ""                                                    # a person's work
    h.db.items.set(item, {"status": "claimed", "claimed_by": "yard-agent"})
    h.note_worker("yard-agent")
    name = h.key_of(ref(b))
    assert words(said()) == f"All of {name} : The Estimating agent is working on it : Check the binder ." and SPIN in said()
    assert "All of" in words(page(h, inside, "una")) and f'href="{app.record_href(ref(b))}"' in said()
    assert said(ref(b)) == ""                                              # the package's own page has its strip
    assert said(ref(leaf(h, make(h, "Shelf", {"name": "Else"})))) == ""    # in no package


# ------------------------------------------------------------------------------------------------ lists of work
def test_a_board_card_a_row_and_the_item_s_page_have_the_mark_and_a_done_card_has_none(asked):
    hub, _, item = asked
    board = ask(hub, "GET", "/board")[2]
    part_ = part(board, "board")
    assert ' data-live="/board/now"' in part_.split(">", 1)[0] and " data-busy" in part_.split(">", 1)[0]
    assert f'title="{QUEUED}"' in part_
    assert "data-live" not in board.replace(part_, "") and get(hub, "/board/now")[2] == part_
    narrowed = part(ask(hub, "GET", "/board?group=step&who=all")[2], "board")
    assert 'data-live="/board/now?' in narrowed and "group=step" in narrowed.split(">", 1)[0]
    assert QUEUED in words(get(hub, f"/items/{item}/now")[2])
    hub.engine.claim(M(hub, "scheduling-agent"), item)
    assert AT_IT in words(get(hub, f"/items/{item}/now")[2])
    hub.db.items.set(item, {"status": "done"})
    now = part(ask(hub, "GET", f"/items/{item}")[2], "item-now", "div")       # over: it has a page of its own
    assert now == get(hub, f"/items/{item}/now")[2] and "aw-mark" not in now and "data-live" not in now


def test_your_work_keeps_itself_current_only_while_an_agent_has_some_of_it(hub):
    mine = part(ask(hub, "GET", "/")[2], "your-work")
    assert mine == get(hub, "/your-work/now")[2]
    assert ("data-live" in mine.split(">", 1)[0]) == (SPIN in mine or "aw-no-worker" in mine)


def test_the_board_says_what_the_marks_of_an_agent_s_work_mean(hub):
    legend = html.unescape(words(part(ask(hub, "GET", "/board")[2].replace('class="board-legend"', 'id="legend"'), "legend", "details")))
    assert all(x in legend for x in ("In an agent's queue, or the agent is working on it", "no agent worker is running",
                                     "An agent passed it to people", "An agent could not do it"))


# ------------------------------------------------------------------------------------------------ the comments
@pytest.fixture
def doc(hub):
    dms_org(hub)
    rana = M(hub, "rana")
    at = "Document/" + make_doc(hub, rana, {"title": "Visitors", "number": "SOP-021", "status": "draft"})["id"]
    scheme_write(hub, [("scheme:documents", "viewer", member_ref("scribe-agent"))])
    hub._live = Live(hub)
    hub.note_worker("scribe-agent")
    return hub, at


def test_a_question_to_an_agent_says_in_its_thread_how_far_it_is_until_it_is_answered(doc):
    hub, at = doc
    rana, agent = M(hub, "rana"), M(hub, "scribe-agent")
    name = agent["name"]
    c = hub._live.comment(rana, at, "@scribe-agent who signs visitors in?")
    row = hub.db.mentions.find_one({"ref": at, "member": "scribe-agent"})
    said = lambda: get(hub, f"/records/{at}/threads", "rana")[2]   # noqa: E731
    first = said()
    assert first == part(page(hub, at, "rana"), "threads", "div")
    assert words(first).count(f"Queued for the {name}") == 1 and " data-busy" in first.split(">", 1)[0]
    tag = get(hub, f"/records/{at}/threads", "rana", key := token(hub, "rana"))[1]
    hub._live.mentions.context(agent, row["id"])                            # it is given what to answer
    code, _, now = get(hub, f"/records/{at}/threads", "rana", key, **{"if-none-match": tag})
    assert code == 200 and f"The {name} is working on it" in words(now)
    hub._live.mentions.reply(agent, row["id"], "The front desk does.")
    answered = said()
    assert "aw-mark" not in answered and "data-live" not in answered.split(">", 1)[0] and "The front desk does." in answered
    assert c["id"] in answered


def test_a_question_put_aside_is_said_until_a_person_says_something_after_it(doc):
    hub, at = doc
    rana, agent = M(hub, "rana"), M(hub, "scribe-agent")
    c = hub._live.comment(rana, at, "@scribe-agent who signs visitors in?")
    row = hub.db.mentions.find_one({"ref": at, "member": "scribe-agent"})
    hub.db.mentions.set(row["id"], {"declined": True, "declined_at": c["at"]})
    said = lambda: words(get(hub, f"/records/{at}/threads", "rana")[2])   # noqa: E731
    assert f"The {agent['name']} could not do it: it put the question aside" in said()
    hub.db.live_comments.update({"_id": c["id"]}, {"$push": {"replies": {
        "id": "r-1", "by": "rana", "at": "2999-01-01T00:00:00Z", "body": "I asked at the desk.", "agent": False}}})
    assert "put the question aside" not in said()


def test_a_question_asked_in_a_file_is_a_line_of_its_own_and_not_told_to_who_may_not_read_the_field(doc, monkeypatch):
    hub, at = doc
    rana = M(hub, "rana")
    hub._live.comment(rana, at, "@scribe-agent who signs visitors in?")
    row = hub.db.mentions.find_one({"ref": at, "member": "scribe-agent"})
    hub.db.mentions.set(row["id"], {"anchor": "file:file:7", "field": "file", "file": "Visitors.docx"})
    said = lambda: words(get(hub, f"/records/{at}/threads", "rana")[2])   # noqa: E731
    assert "Asked in Visitors.docx: Queued for the" in said()
    monkeypatch.setattr(type(hub._live.mentions), "field_hidden", lambda self, member, row: True)
    assert "Visitors.docx" not in said()


# ------------------------------------------------------------------------------------------------ in a browser
@pytest.fixture
def served():
    """A function that serves a hub, for a browser, and gives the address."""
    up = []

    def serve(hub):
        up.append(ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True))))
        threading.Thread(target=up[-1].serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{up[-1].server_port}"
    yield serve
    for httpd in up:
        httpd.shutdown()
        httpd.server_close()


UNTIL = ("new Promise((go)=>{const t0=Date.now(),look=()=>{if(%s||Date.now()-t0>30000)go(document.querySelector('%s').textContent"
         ".replace(/\\s+/g,' '));else setTimeout(look,100);};look();})")


@pytest.mark.integration   # a browser
def test_a_thread_being_answered_waits_with_its_news_while_a_reply_is_typed_in_it(doc, served):
    hub, at = doc
    rana, agent = M(hub, "rana"), M(hub, "scribe-agent")
    hub._live.comment(rana, at, "@scribe-agent who signs visitors in?")
    row = hub.db.mentions.find_one({"ref": at, "member": "scribe-agent"})
    box = "document.querySelector('#threads .c-reply textarea')"
    with chrome_tab(served(hub) + App(hub, dev=True).record_href(at), cookie=("nova_as", "rana"), window=(1280, 900)) as (_, _, run):
        run(f"document.querySelector('#threads .c-reply').open=true;{box}.value='And at night?';window.asked=0;"
            "const f=window.fetch;window.fetch=(u,o)=>{if(String(u).includes('/threads'))window.asked++;return f(u,o);};1")
        hub._live.mentions.reply(agent, row["id"], "The front desk does.")
        run(UNTIL % ("window.asked>2", "#threads"))                            # its news has come, and more than once
        assert run(f"{box}.value") == "And at night?" and "The front desk does." not in run("document.querySelector('#threads').textContent")
        said = run(f"{box}.value='';" + UNTIL % ("document.querySelector('#threads').textContent.includes('The front desk does.')", "#threads"))
        assert "The front desk does." in said and "Queued for the" not in said
        assert run("document.querySelector('#threads .c-reply').open") is True    # what was opened stays open


@pytest.mark.integration   # a browser
def test_a_question_asked_in_the_open_file_has_its_mark_once_the_file_is_saved_and_then_follows_the_agent(docs, mock_cool, served, monkeypatch):  # noqa: F811
    hub, at, blob = docs
    scheme_write(hub, [("scheme:documents", "viewer", member_ref("scribe-agent"))])
    hub._live = Live(hub)
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://hub.test")
    hub.note_worker("scribe-agent")
    with chrome_tab(served(hub) + App(hub, dev=True).record_href(at), cookie=("nova_as", "rana"), window=(1280, 900)) as (_, _, run):
        assert run("!!document.querySelector('[data-files-watch]')&&!document.querySelector('#threads .aw-mark')")
        hub._live.comment(M(hub, "rana"), at, "@scribe-agent who signs visitors in?")
        row = hub.db.mentions.find_one({"ref": at, "member": "scribe-agent"})
        hub.db.mentions.set(row["id"], {"anchor": "file:file:7", "field": "file", "file": "Visitors.odt"})
        assert _save(hub.editor, hub, at, blob, "typed")[0] == 200
        assert "Asked in Visitors.odt: Queued for the" in run(UNTIL % ("document.querySelector('#threads .aw-mark')", "#threads"))
        hub._live.mentions.reply(M(hub, "scribe-agent"), row["id"], "The front desk does.")
        assert "Queued for the" not in run(UNTIL % ("!document.querySelector('#threads .aw-mark')", "#threads"))


@pytest.mark.integration   # a browser
def test_the_strip_goes_from_queued_to_done_in_an_open_page_and_what_is_typed_in_the_page_stays(asked, served):
    hub, at, _ = asked
    with chrome_tab(served(hub) + App(hub, dev=True).record_href(at), cookie=("nova_as", "amara"), window=(1280, 900)) as (_, _, run):
        assert QUEUED in run("document.querySelector('#strip').textContent")
        run("document.querySelector('.c-new textarea').value = 'half a thought'")
        run_all_local(hub, log=quiet)
        said = run(UNTIL % ("!document.querySelector('#strip .jr-spin')", "#strip"))
        assert "Booked" in said and QUEUED not in said
        assert run("document.querySelector('.c-new textarea').value") == "half a thought"
        assert run("document.querySelectorAll('.moved-on').length") == 1        # the rest of the page is as it was opened, and says so
