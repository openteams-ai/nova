"""Choosing skills and what is read from a long list: a search and a dropdown in place of boxes to tick (``pickBox`` and
``pickLists`` in nova/web/assets.py), on an agent's page (its skills, what it may look in to answer a mention) and in the workflow
editor (a piece of work's agent skill, its context and its sources), and the search that finds a record for them (``GET
/api/sources/suggest``).

The boxes stay in the page and are what its form posts, so what is chosen with the control posts what ticking them posts, and
without the script the page is the form it was. The browser tests are driven by the browser's own keys and mouse.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import contextlib
import html
import json
import re
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova import sources
from nova.web import source_words
from nova.web.server import App, make_handler
from test_agent_frames import everyone, registry, yard  # noqa: F401 - registry and yard are fixtures
from station import AGENT, COMPANY, HANDBOOK, SECRET, firm, space  # noqa: F401 - firm is the fixture
from test_office_mentions import _page
from test_workflow_editor_in_browser import CTRL, FOCUS, Driven, done, editing, model, pick

TEAM = f"/team/{AGENT}"
SKILLS, READS = '[data-pick-list="Skills it has"] + .pick', '[data-pick-list="What it may look in"] + .pick'
SKILL, CONTEXT = "#wf-panel [data-k=skill]", "#wf-panel [data-k~=context]"


# ------------------------------------------------------------------------------------------------------------ helpers
def go(hub, method, path, form=None, who="sophie"):
    body = urllib.parse.urlencode(form, doseq=True).encode() if form is not None else b""
    code, _, out = _page(App(hub, dev=True), path, who, method, body)
    return code, out.decode()


def suggest(hub, q, who="priya"):
    return json.loads(go(hub, "GET", "/api/sources/suggest?q=" + urllib.parse.quote(q), who=who)[1])["records"]


@contextlib.contextmanager
def opened(hub, path, who="sophie", window=(1280, 900), shows=".pick"):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=window, timeout=90) as (chrome, tab, _):
            page = Driven(chrome, tab)
            page.call("Runtime.enable")
            page.until(f"document.querySelector({json.dumps(shows)})")
            yield page
            thrown = [e for e in chrome.events if e.get("method") == "Runtime.exceptionThrown"]
            assert not thrown, f"the page threw: {thrown[0]['params']['exceptionDetails']}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def rows(page, box):
    """The titles in the box's open list, the one the keys are on first said by ``on``."""
    return page.run(f"[...document.querySelectorAll({json.dumps(box + ' [role=option]:not([aria-disabled])')})].map((r) => r.querySelector('b').textContent)")


def on(page, box):
    """The row the keys are on, as a screen reader is told of it: by the box's ``aria-activedescendant``."""
    return page.run(f"(() => {{ const i = document.querySelector({json.dumps(box + ' input[role=combobox]')});"
                    " const r = document.getElementById(i.getAttribute('aria-activedescendant')); return r && r.querySelector('b').textContent; })()")


def chips(page, box):
    return page.run(f"[...document.querySelectorAll({json.dumps(box + ' .chip > span')})].map((c) => c.firstChild.textContent)")


def is_open(page, box):
    return page.run(f"(() => {{ const i = document.querySelector({json.dumps(box + ' input[role=combobox]')});"
                    " const open = !document.getElementById(i.getAttribute('aria-controls')).hidden;"
                    " if (String(open) !== i.getAttribute('aria-expanded')) throw new Error('aria-expanded is not what is shown'); return open; })()")


def search(page, box, words):
    page.click(f"{box} input[role=combobox]")
    page.type(words)


def shows(page, box, title):
    """Waits until the list offers ``title`` (what the server found comes a moment after the box's own)."""
    page.until(f"[...document.querySelectorAll({json.dumps(box + ' [role=option] b')})].some((b) => b.textContent === {json.dumps(title)})")


def to_row(page, box, title):
    for _ in range(60):
        if on(page, box) == title:
            return
        page.key("ArrowDown")
    pytest.fail(f"the arrow keys never reached {title!r}: {rows(page, box)}")


POSTS = "[...new FormData(document.querySelector('form[action$=\"/profile\"]')).entries()]"


# ------------------------------------------------------------------------------------------------------------ the pages
def test_the_agent_s_page_gives_its_skills_and_what_it_reads_to_the_search_and_keeps_the_boxes_it_posts(firm):  # noqa: F811
    page = go(firm, "GET", TEAM)[1]
    skills = page.split('data-pick-list="Skills it has"', 1)[1].split("</fieldset>", 1)[0]
    titles = firm.skill_choices()
    assert len(titles) >= 2
    for sid, title in titles.items():   # each is one row of the control, found by its title and its id, over the box that posts it
        row = re.search(rf'<label [^>]*data-pick-row="{re.escape(html.escape(title))}" data-pick-about="{sid}"(?: data-from="[^"]*")?>\s*<input [^>]*>', skills)
        assert row and f'type="checkbox" class="opt-input" name="skills" value="{sid}"' in row[0]
        assert (" checked" in row[0]) == (sid in firm.member(AGENT)["profile"]["skills"])
    reads = page.split('data-pick-list="What it may look in"', 1)[1].split("</fieldset>", 1)[0]
    assert 'data-pick-url="/api/sources/suggest" data-pick-add="answer_source"' in reads
    assert 'data-pick-row="Controlled documents"' in reads and 'data-words="Controlled documents in use"' in reads
    # with no script nothing is put out of sight: the boxes are the form
    assert not re.search(r'data-pick-list="[^>]*\shidden', page)


def test_the_editor_is_given_the_types_a_step_may_search_and_the_words_of_the_sources_it_names(firm):  # noqa: F811
    code, page = go(firm, "GET", "/workflows/station-brief/edit")
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S).group(1))
    assert code == 200
    documents = next(t for t in boot["catalog"]["sources"] if t["title"] == "Controlled documents")
    assert documents["reach"] == [{"value": "type:Document", "words": "Controlled documents"},
                                  {"value": "type:Document@in_use", "words": "Controlled documents in use"}]
    assert boot["source_words"] == {"type:Document@in_use": "Controlled documents in use"}


def test_a_source_that_names_a_record_out_of_the_reader_s_reach_is_not_named(firm):  # noqa: F811
    secret = space(firm, SECRET)
    doc = {"state": [{"work": [{"id": "x", "sources": [f"tree:{secret}", {"kind": "tree", "ref": space(firm)}, "nonsense"]}]}]}
    assert source_words.said_in(firm, firm.member("priya"), doc) == {
        f"tree:{secret}": f"Everything in {SECRET}", f"tree:{space(firm)}": f"Everything in {COMPANY}"}
    assert source_words.said_in(firm, firm.member("jacob"), doc)[f"tree:{secret}"] == "Space (not shown)"


# ------------------------------------------------------------------------------------------------------------ the search
def test_a_record_is_found_by_its_title_or_key_with_how_much_of_it_may_be_taken_in_words(firm):  # noqa: F811
    ref = space(firm)
    (got,) = [r for r in suggest(firm, "company doc") if r["title"] == COMPANY]
    assert got["about"] == f"Space · {firm.key_of(ref)}"
    assert got["reach"] == [{"value": f"tree:{ref}", "words": f"Everything in {COMPANY}"},
                            {"value": f"record:{ref}", "words": f"The record {COMPANY}"}]
    assert suggest(firm, firm.key_of(ref))[0] == got     # by its key
    book = next(r for r in suggest(firm, "handbook") if r["title"].endswith(HANDBOOK))
    ways = {w["value"].split(":")[0] + ("@" if "@" in w["value"] else ""): w["words"] for w in book["reach"]}
    assert set(ways) == {"record", "files", "record@", "files@"}     # a document holds no others, and may be in use
    assert ways["files"].startswith("The files of ") and ways["record@"].endswith("(in use only)")
    for w in [*got["reach"], *book["reach"]]:   # each is a source as a definition keeps it
        assert sources.source_id(sources.parse_source(w["value"])) == w["value"]
    assert suggest(firm, "h") == []


def test_the_search_offers_only_what_the_person_may_read_and_a_person_is_no_source(firm):  # noqa: F811
    spaces = lambda who: [r["title"] for r in suggest(firm, SECRET, who) if r["about"].startswith("Space")]
    assert spaces("priya") == [SECRET] and spaces("jacob") == []
    key = firm.key_of(space(firm, SECRET))      # nor by its key, which names it exactly
    assert suggest(firm, key)[0]["title"] == SECRET and SECRET not in json.dumps(suggest(firm, key, "jacob"))
    assert space(firm, SECRET) not in json.dumps(suggest(firm, key, "jacob"))
    assert "Priya Singh" not in [r["title"] for r in suggest(firm, "Priya")]


def test_a_record_chosen_is_kept_in_the_agent_s_profile_and_the_form_takes_it_away_again(firm):  # noqa: F811
    ref, sophie = space(firm), firm.member("sophie")
    form = {"model": firm.member(AGENT)["profile"]["model"], "max_risk": "low", "skills": ["station-brief", "station-fill"]}

    def approve():
        firm.approve_agent_profile(firm.member("daniel"), AGENT, firm.agent_profile_proposal(AGENT)["version"])
    go(firm, "POST", TEAM + "/profile", {**form, "answer_type": ["Document"], "answer_source": [f"tree:{ref}"]})
    assert firm.agent_profile_proposal(AGENT)["profile"]["answer_sources"] == ["type:Document", f"tree:{ref}"]
    approve()
    page = go(firm, "GET", TEAM)[1].split("<main", 1)[1]
    assert f'data-pick-row="Everything in {COMPANY}"' in page and ref not in page   # in words: never the record's reference
    token = re.search(r'name="answer_keep" value="(\w+)" checked', page)[1]
    listed = {**form, "answer_type": ["Document"], "answer_listed": [token]}
    go(firm, "POST", TEAM + "/profile", {**listed, "answer_keep": [token], "note": "as it was"})
    assert source_words.from_form(firm, sophie, {**listed, "answer_keep": token}, ["type:Document", f"tree:{ref}"]) == ["type:Document", f"tree:{ref}"]
    go(firm, "POST", TEAM + "/profile", listed)        # its box unticked: it reads less, so at once
    assert firm.member(AGENT)["profile"]["answer_sources"] == ["type:Document"]


# ------------------------------------------------------------------------------------------------------------ in a browser
@pytest.mark.integration   # a browser
def test_on_the_agent_s_page_typing_filters_choosing_adds_a_chip_and_the_form_posts_what_ticking_posts(firm):  # noqa: F811
    titles = firm.skill_choices()
    brief, fill = titles["station-brief"], titles["station-fill"]
    with opened(firm, TEAM) as page:
        ticked = page.run(POSTS)                                     # the form as the boxes were ticked by the server
        assert not page.run("[...document.querySelectorAll('input[name=skills]')].some((i) => i.checkVisibility())")
        assert sorted(chips(page, SKILLS)) == sorted([brief, fill])
        page.click(f"{SKILLS} input[role=combobox]")
        assert is_open(page, SKILLS)
        assert rows(page, SKILLS) == sorted((t for k, t in titles.items() if k not in ("station-brief", "station-fill")), key=str.casefold)
        page.key("Escape")
        assert not is_open(page, SKILLS)
        # a chip taken off with its button is offered again; found by its id, it is put back by Enter, which never sends the form
        page.click(f'{SKILLS} button[aria-label="Take off {brief}"]')
        assert chips(page, SKILLS) == [fill] and page.run(f"{FOCUS}.matches({json.dumps(SKILLS + ' input')})")
        assert page.run(POSTS) == [x for x in ticked if x != ["skills", "station-brief"]]
        page.type("station-b")
        assert rows(page, SKILLS) == [brief] and on(page, SKILLS) == brief
        page.key("Enter")
        assert sorted(chips(page, SKILLS)) == sorted([brief, fill]) and not is_open(page, SKILLS)
        assert page.run(f"{FOCUS}.value") == "" and page.run("location.pathname") == TEAM
        assert page.run(POSTS) == ticked
        # Backspace in the empty box takes the last one off
        last = chips(page, SKILLS)[-1]
        page.key("Backspace")
        assert last not in chips(page, SKILLS) and len(chips(page, SKILLS)) == 1
        page.type("no such skill")
        assert rows(page, SKILLS) == [] and "Nothing found." in page.run(f"document.querySelector({json.dumps(SKILLS + ' [role=listbox]')}).textContent")


@pytest.mark.integration   # a browser
def test_a_type_in_use_and_a_whole_space_are_chosen_for_an_agent_s_answers_and_proposed(firm):  # noqa: F811
    ref = space(firm)
    with opened(firm, TEAM) as page:
        page.run("document.querySelector('input[name=answer_type][value=Document]').checked = true;"
                 "document.querySelector('input[name=answer_in_use][value=Document]').checked = true; 1")
        by_ticking = page.run(POSTS)
        page.run("document.querySelectorAll('input[name=answer_type], input[name=answer_in_use]').forEach((i) => { i.checked = false; }); 1")
        search(page, READS, "controlled")
        to_row(page, READS, "Controlled documents")
        page.key("Enter")                                            # it asks which: all of them, or those in use
        assert rows(page, READS) == ["Controlled documents", "Controlled documents in use"]
        page.key("ArrowDown")
        page.key("Enter")
        assert chips(page, READS) == ["Controlled documents in use"] and page.run(POSTS) == by_ticking
        search(page, READS, "company doc")                           # a record, found by the server
        shows(page, READS, COMPANY)
        to_row(page, READS, COMPANY)
        page.key("Enter")
        assert rows(page, READS) == [f"Everything in {COMPANY}", f"The record {COMPANY}"]
        page.key("Enter")
        assert chips(page, READS) == ["Controlled documents in use", f"Everything in {COMPANY}"]
        assert ["answer_source", f"tree:{ref}"] in page.run(POSTS)
        page.chrome.events.clear()
        page.run("document.querySelector('form[action$=\"/profile\"]').requestSubmit(); 1")
        page.chrome.event("Page.loadEventFired")
        assert f"Everything in {COMPANY}".lower() in page.run("document.querySelector('#proposed-profile').textContent").lower()
    assert firm.agent_profile_proposal(AGENT)["profile"]["answer_sources"] == ["type:Document@in_use", f"tree:{ref}"]


@pytest.mark.integration   # a browser
def test_a_frame_is_searched_for_and_given_at_the_version_chosen(yard, registry):  # noqa: F811
    hub = yard[0]
    everyone(hub, "house-words@1")
    registry.publish("house-words", "2", "## Terminology\n\n- **berth**: a place at the quay\n")
    go(hub, "POST", "/settings/frames/look", {}, who="una")
    box = '[data-pick-list="Frames given"] + .pick'
    posts = "new FormData(document.querySelector('[data-pick-list]').closest('form')).getAll('frame').filter(Boolean)"
    with opened(hub, "/settings/frames", who="una") as page:
        assert chips(page, box) == ["house-words, version 1 (given now)"] and page.run(posts) == ["house-words@1"]
        page.click(f'{box} button[aria-label^="Take off house-words"]')
        assert chips(page, box) == [] and page.run(posts) == []
        page.type("house")
        page.key("Enter")
        assert rows(page, box) == ["house-words, version 1 (given now)", "house-words, version 2 (the registry's version now)"]
        page.key("ArrowDown")
        page.key("Enter")
        assert page.run(posts) == ["house-words@2"]
        search(page, box, "audience")                    # with one version there is nothing to ask
        page.key("Enter")
        assert sorted(page.run(posts)) == ["audience@1", "house-words@2"] and "audience, version 1" in chips(page, box)


def work(page, wid):
    return next(w for s in model(page)["state"] for w in s.get("work", []) if w["id"] == wid)


@pytest.mark.integration   # a browser
def test_in_the_workflow_editor_a_skill_and_what_the_work_reads_are_searched_for_and_kept_as_the_definition_keeps_them(firm):  # noqa: F811
    ref, fill = space(firm), firm.skill_choices()["station-fill"]
    with editing(firm, "/workflows/station-brief/edit", "sophie") as page:
        before = work(page, "review")
        page.click(pick("work:drafting:review"))
        page.until(f"document.querySelector({json.dumps(SKILL)})")
        assert page.run("document.querySelectorAll('#wf-panel [data-k=skill] select, #wf-panel [data-k~=context] input[type=checkbox]').length") == 0
        assert chips(page, SKILL) == [firm.skill_choices()["station-brief"]] and chips(page, CONTEXT) == ["Controlled documents in use"]
        # one skill: choosing another puts it in the place of the first
        search(page, SKILL, "fill")
        assert on(page, SKILL) == fill
        page.key("Enter")
        assert chips(page, SKILL) == [fill] and work(page, "review")["skill"] == "station-fill"
        # what is given with the work goes in its context, in the order the boxes kept
        search(page, CONTEXT, "answers of read the draft")          # a step that comes after this one is not offered
        assert not rows(page, CONTEXT) or not any(r.startswith("answers of Read") for r in rows(page, CONTEXT))
        page.key("Escape")
        page.key("a", CTRL)
        page.type("fields as its file")
        page.key("Enter")
        search(page, CONTEXT, "starter gave")
        page.key("Enter")
        assert work(page, "review")["context"] == ["input", "provider:dms-document-fields"]
        # a whole space goes in its sources, beside the one it had
        search(page, CONTEXT, "company doc")
        shows(page, CONTEXT, COMPANY)
        to_row(page, CONTEXT, COMPANY)
        page.key("Enter")
        assert on(page, CONTEXT) == f"Everything in {COMPANY}"
        page.key("Enter")
        assert chips(page, CONTEXT)[-1] == f"Everything in {COMPANY}"
        assert work(page, "review")["sources"] == ["type:Document@in_use", f"tree:{ref}"]
        done(page)
        page.until("document.querySelector('#wf-status .loz.success')")        # Nova accepts it
        # one undo takes back what one popup set, and redo brings it again
        picked = work(page, "review")
        page.click("[data-undo]")
        assert work(page, "review") == before
        page.click("[data-redo]")
        assert work(page, "review") == picked
        page.click(pick("work:drafting:review"))
        page.until(f"document.querySelector({json.dumps(SKILL)})")
        page.click(f'{CONTEXT} button[aria-label="Take off Everything in {COMPANY}"]')
        # with none left to search there is nobody to search for; choosing one again searches for the same person
        page.click(f'{CONTEXT} button[aria-label="Take off Controlled documents in use"]')
        assert not {"sources", "sources_for"} & set(work(page, "review"))
        search(page, CONTEXT, "controlled documents")
        to_row(page, CONTEXT, "Controlled documents")
        page.key("Enter")
        to_row(page, CONTEXT, "Controlled documents in use")
        page.key("Enter")
        now = work(page, "review")
        assert (now["sources"], now["sources_for"]) == (before["sources"], before["sources_for"])
        # and all of it taken off again is the work as it was, but for its skill
        for chip in ("what the starter gave", "The draft's fields as its file holds them"):
            page.click(f'{CONTEXT} button[aria-label="Take off {chip}"]')
        assert {k: v for k, v in work(page, "review").items() if k != "context"} == {**before, "skill": "station-fill"}


@pytest.mark.integration   # a browser
def test_a_decision_is_offered_no_records_and_a_problem_in_what_it_searches_leads_to_the_box(firm):  # noqa: F811
    with editing(firm, "/workflows/station-brief/edit", "sophie") as page:
        page.click(pick("work:drafting:review"))
        search(page, CONTEXT, "station rec")
        shows(page, CONTEXT, SECRET)
        page.key("Escape")
        page.click("#wf-panel [data-key='kind:gate'] + span")
        about = "[...document.querySelectorAll('#wf-status .ed-go')].find((b) => b.textContent.includes('sources is for a plain skill task'))"
        page.until(about)
        page.run(about + ".click()")
        assert page.run(f"{FOCUS}.matches({json.dumps(CONTEXT + ' input')})")
        page.key("ArrowDown")
        offered = rows(page, CONTEXT)
        assert "what the starter gave" in offered and "Controlled documents" not in offered
        page.key("Escape")
        page.key("Backspace")                                        # what it no longer may have is still shown, and taken off
        assert chips(page, CONTEXT) == [] and "sources" not in work(page, "review")
        page.until(f"!({about})")


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("path, shows, who", [(lambda h: "/records/Space", "main .otree .ot-pick", "priya"),   # an outline's rows to select
                                              (lambda h: "/workflows/dms-document", ".ng [data-pick]", "sophie")])   # a diagram's parts
def test_what_else_a_page_lets_a_person_pick_is_not_made_a_search(firm, path, shows, who):
    """A tree's rows and a diagram's parts have a ``data-pick`` of their own: only a ``data-pick-list`` is made a search."""
    with opened(firm, path(firm), who, shows=shows) as page:
        assert page.run(f"document.querySelectorAll({json.dumps(shows)}).length") > 0
        assert page.run("[...document.querySelectorAll('.pick')].filter((x) => !(x.previousElementSibling || x).matches('[data-pick-list]')).length") == 0
