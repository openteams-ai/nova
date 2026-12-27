"""What an agent asked of the outside in a step (web searches, pages, the tools of an outside MCP server), as the record's History
tells it: every call, under the step it was made at, and one that brought nothing back never as something read (``nova/retrievals.py``,
``JourneyPages._looked_html``). The organization is the invented chandlery of ``test_web_parts``; the web is a fake in memory."""

import html
import re

from nova.retrievals import Lines
from nova.web.server import App
from test_web_parts import folder, shop, web  # noqa: F401 - the fixtures
from test_web_two_agents import SCOUT, SCRIBE

HEMP, FOUND, GONE = "https://maker.example/hemp", "https://found.example/a", "https://found.example/gone"


def lines(s) -> dict:
    """The work lines of the enquiry's journey, as the first owner is told it, by title."""
    h = s.h
    ref = h.engine.run(s.run)["record"]
    return {l["title"]: l for st in h.record_journey(h.member("lena-ross"), ref)["stages"] for l in st["lines"] if l["kind"] == "work"}


def words(fold: str) -> list[str]:
    """Each call of the fold in words, without its time, and then the note under the list."""
    text = lambda x: " ".join(html.unescape(re.sub(r"<[^>]+>", "", x)).split())   # noqa: E731
    calls = [text(re.sub(r'<span class="jr-at.*', "", li)) for li in re.findall(r"<li>(.*?)</li>", fold)]
    return calls + [text(p) for p in re.findall(r'<p class="muted small">(.*?)</p>', fold)]


def test_each_call_to_the_outside_is_told_and_one_that_brought_nothing_back_says_so(shop):
    s = shop
    s.start(1)
    s.web.hits, s.web.tool = [FOUND, GONE], {"text": "Hemp weighs 1.4 kg.", "is_error": False}
    s.call("web_search", query="hemp <b>rope</b>")
    s.web.pages[FOUND] = {"text": "w" * 9000}
    s.call("web_fetch", url=FOUND)
    s.call("web_fetch", url=FOUND, start=7000)
    s.web.pages[GONE] = {"status": 404, "text": "Not found."}
    s.call("web_fetch", url=GONE)
    s.web.pages[HEMP] = type("InternetError", (Exception,), {})("no answer")
    s.call("web_fetch", url=HEMP)
    s.call("web_fetch", url="https://maker.example/nylon")        # another element's address: refused
    s.call("mcp_docs_lookup")
    s.web.tool = {"text": "No such rope.", "is_error": True}
    s.call("mcp_docs_lookup")
    calls = lines(s)["Look it up"]["retrievals"]
    assert [(c["tool"], c["status"], c["outside"]["read"]) for c in calls] == [
        ("web_search", "ok", True), ("web_fetch", "ok", True), ("web_fetch", "ok", True), ("web_fetch", "ok", False),
        ("web_fetch", "failed", False), ("web_fetch", "refused", False), ("outside_tool", "ok", True), ("outside_tool", "error", False)]
    fold = App(s.h, dev=True)._looked_html(calls)
    new_tab = " ↗ (opens in a new tab)"
    assert "Looked up (8)" in fold and words(fold) == [
        "Outside search Searched the web for “hemp <b>rope</b>”",
        f"Outside page Read {FOUND}{new_tab}",
        f"Outside page Read {FOUND}{new_tab}, from character 7,000 on",
        f"Outside page Opened {GONE}{new_tab}, which held nothing to read",
        f"Outside page Tried to read {HEMP}: nothing came back",
        "Outside page Tried to read https://maker.example/nylon: Nova refused the call",
        "Outside tool Asked Library docs (lookup)",
        "Outside tool Tried to ask Library docs (lookup): it answered with an error",
        "Nova keeps no copy of what came from outside, nor the words an outside tool was asked with; a page may have changed since."]
    assert re.findall(r'href="([^"]*)"', fold) == [FOUND, FOUND, GONE]    # an address that did not answer is words only
    assert "Hemp weighs" not in fold and "Not found." not in fold


def test_a_web_call_is_told_under_the_step_it_was_made_at_after_the_work_has_moved_on(shop):
    s = shop
    h, lena = s.h, s.h.member("lena-ross")
    s.start(1)
    s.call("web_search", query="the first question")
    h.engine.complete(h.member(SCOUT), s.item, {"summary": "Hemp."})
    assert h.engine.item(s.item)["step_id"] == "read-it"
    h.engine.complete(lena, s.item, {"ok": "yes"})
    h.engine.claim(h.member(SCRIBE), s.item)                       # one item walks the steps: the second agent has it now
    h.engine.internet(h.member(SCRIBE), s.item, "web_search", {"query": "the second question"})
    asked = {title: [c["outside"]["query"] for c in l["retrievals"]] for title, l in lines(s).items()}
    assert asked == {"Look it up": ["the first question"], "Read it": [], "Write it": ["the second question"]}
    assert lines(s)["Write it"]["retrievals"][0]["by"]["id"] == SCRIBE


def test_an_address_that_is_none_or_was_cut_is_words_and_the_history_still_opens(shop):
    s = shop
    long = "https://maker.example/" + "a" * 600
    s.web.hits = [long]
    s.call("web_search", query="long addresses")
    assert not s.call("web_fetch", url=long)["error"]
    assert s.call("web_fetch", url="http://[maker")["refused"]     # what a model asks for need not be an address
    _, cut, odd = lines(s)["Look it up"]["retrievals"]
    assert cut["status"] == "ok" and cut["outside"]["url"] == long[:500] and cut["outside"]["href"] is None
    assert odd["outside"]["url"] == "http://[maker" and odd["outside"]["href"] is None
    assert Lines.outward("http://[maker") is None and Lines.outward("https://a:b@maker.example/") is None


def test_a_very_long_list_is_cut_and_says_how_many_more_there_are(shop):
    app = App(shop.h, dev=True)
    one = {"at": "2026-05-04T14:00:00Z", "tool": "web_search", "status": "ok",
           "outside": {"kind": "search", "query": "rope", "url": None, "href": None, "read": True, "start": 0}}
    whole, cut = app._looked_html([one] * app.LOOKED_SHOWN), app._looked_html([one] * (app.LOOKED_SHOWN + 1200))
    assert whole.count("<li>") == app.LOOKED_SHOWN and "on the track" not in whole
    assert cut.count("<li>") == app.LOOKED_SHOWN and "Looked up (1,500)" in cut
    assert words(cut)[-1].startswith("The first 300 are listed; 1,200 more are on the track.")


def test_the_finished_step_says_it_was_written_after_reading_the_web_only_when_something_was_read(shop):
    s = shop
    h, lena = s.h, s.h.member("lena-ross")
    said = lambda title: re.findall(r'<span class="jr-outside[^>]*>(.*?)</span>', App(h, dev=True)._work_html(lines(s)[title]))   # noqa: E731
    s.start(1)
    s.call("web_fetch", url=HEMP)
    assert said("Look it up") == []                                # it has answered nothing yet
    h.engine.complete(h.member(SCOUT), s.item, {"summary": "Hemp."})
    assert said("Look it up") == ["Written by Scout Bot after reading the web."]
    h.engine.complete(lena, s.item, {"ok": "yes"})
    h.engine.claim(h.member(SCRIBE), s.item)
    assert h.engine.internet(h.member(SCRIBE), s.item, "web_fetch", {"url": GONE})["refused"]
    h.engine.complete(h.member(SCRIBE), s.item, {"summary": "Nothing more."})
    assert said("Write it") == ["Written by Scribe Bot, which could read the web and read nothing there."]
    assert said("Look it up") == ["Written by Scout Bot after reading the web."] and said("Read it") == []
