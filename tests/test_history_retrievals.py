"""What an agent looked up in a step is told on the step's work line in the record's journey (``retrievals``,
``nova/retrievals.py``): each call, the documents as they were in the version read, access per viewer, and outside pages.
Every document is a small invented one made in the test; the model is the stand-in (no model runs)."""
from nova import clock  # noqa: F401
from conftest import quiet  # noqa: F401
import test_step_sources as ts
from test_step_sources import AGENT, analyst_item, ask, claimed, events, firm, library  # noqa: F401 - the fixture
from nova import retrievals, sources, web_access


def journey_lines(h, viewer, ref):
    stages = h.record_journey(h.member(viewer), ref)["stages"]
    return [l for st in stages for l in st["lines"] if l.get("kind") == "work"]


def looked(h, viewer, ref):
    got = [l for l in journey_lines(h, viewer, ref) if l.get("retrievals")]
    assert len(got) == 1, got
    return got[0]


def start(h):
    refs = library(h)
    run, item = analyst_item(h)
    claimed(h, item)
    ask(h, item, "sensor fusion toolkit lidar")
    doc = next(d for d in h.engine.context(h.member(AGENT), item)["sources"]["read"])
    h.engine.sources(h.member(AGENT), item, "sources_read", {"ref": doc["doc"], "part": 0})
    return refs, run, item, doc


def test_the_work_line_lists_the_search_and_the_read_with_key_title_version_and_place(firm):
    h = firm
    refs, run, item, doc = start(h)
    line = looked(h, "priya", run["record"])
    s, r = line["retrievals"]
    assert (s["tool"], r["tool"]) == ("sources_search", "sources_read")
    assert s["query"] == "sensor fusion toolkit lidar" and s["by"]["id"] == AGENT and s["for"]["id"] == "priya" and s["unseen"] == 0
    d = next(x for x in s["documents"] if x["ref"] == refs["past"])
    v = h.record_version(refs["past"])
    assert d["key"] == h.key_of(refs["past"]) and d["title"] == "Past proposal: sensor fusion" and d["version"] == v
    assert d["passages"] and d["passages"][0]["n"] is not None and d["placed"] is True and d["href"]
    assert (r["documents"][0]["key"], r["documents"][0]["version"], r["documents"][0]["placed"]) == (d["key"], v, True)
    assert r["documents"][0]["passages"] == [{"n": 0, "where": r["documents"][0]["where"]}]
    assert r["outside"] is None and s["outside"] is None


def test_after_a_re_release_the_line_still_names_the_earlier_version_and_links_to_that_revision(firm):
    h = firm
    refs, run, item, doc = start(h)
    ref, v = refs["past"], h.record_version(refs["past"])
    assert h.revisions(h.member("priya"), ref)[0]["state"] == "in_force"
    base = "/records/" + ref
    from nova import office_write
    h.update_record(h.member("priya"), ref, {"status": "draft", "revision_reason": "Revised"})
    word = h.add_file(h.member("priya"), "Document", office_write.docx("Past proposal: sensor fusion", [
        ("p", "The second release says something else entirely about starlings.")]), "second.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    h.update_record(h.member("priya"), ref, {"file": word})
    ts.release(h, ref, "priya", "ethan")
    assert h.record_version(ref) > v
    for e in events(h):   # the call is told by the version it kept, not by when it was made (a clock that ran on)
        h.db.events.update({"_id": e["_id"]}, {"$set": {"at": "2099-01-01T00:00:00Z"}})
    top = h.revisions(h.member("priya"), ref)
    assert [x["state"] for x in top][:2] == ["in_force", "superseded"] and top[1]["version"] <= v
    d = next(x for x in looked(h, "priya", run["record"])["retrievals"][0]["documents"] if x["ref"] == ref)
    assert d["version"] == v and d["title"] == "Past proposal: sensor fusion"
    assert d["href"] == f"{base}/revisions/{top[1]['version']}"


def test_a_viewer_without_access_is_told_a_count_and_no_title_link_or_query(firm, monkeypatch):
    h = firm
    refs, run, item, doc = start(h)
    whole = looked(h, "daniel", run["record"])["retrievals"]   # a manager who may read it all
    assert whole[0]["query"] and whole[0]["unseen"] == 0 and whole[0]["documents"] and whole[1]["documents"]
    # the hub's own reach check keeps the one document from them: the call is told as a count
    kept = h.kept_from
    monkeypatch.setattr(h, "kept_from", lambda m, ref, reaching=False, reach=None:
                        (m or {}).get("id") == "daniel" and ref == refs["past"] or kept(m, ref, reaching, reach))
    s, r = looked(h, "daniel", run["record"])["retrievals"]
    assert s["unseen"] == 1 and s["query"] is None and s["query_hidden"] is True
    assert all(d["ref"] != refs["past"] for d in s["documents"]) and r["unseen"] == 1 and r["documents"] == []
    blob = repr([s, r])
    for word in ("Past proposal", "sensor fusion", h.key_of(refs["past"]), refs["past"], "/records/Document"):
        assert word not in blob
    assert looked(h, "priya", run["record"])["retrievals"][0]["query"]   # someone else still reads it


def test_an_event_written_in_the_old_shape_resolves_its_version_and_file(firm):
    h = firm
    refs, run, item, doc = start(h)
    v = h.record_version(refs["past"])
    then = "2026-12-08T12:00:00Z"   # an hour or more before the next version: times are whole seconds, and all of this may take less than one
    h.db.record_versions.update({"type": "Document", "id": refs["past"].split("/")[1], "version": v}, {"$set": {"at": then}})
    for e in events(h):   # as written before the versions were kept, at the time the version was the latest
        d = {k: x for k, x in e["data"].items() if k not in ("hits", "read")}
        h.db.events.update({"_id": e["_id"]}, {"$set": {"data": d, "at": then}})
    h.update_record(h.member("priya"), refs["past"], {"status": "draft", "revision_reason": "Revised"})
    lines = looked(h, "priya", run["record"])["retrievals"]
    s, r = lines
    for call in (s, r):
        d = next(x for x in call["documents"] if x["ref"] == refs["past"])
        assert d["version"] == v and d["placed"] is False and d["where"] is None and d["passages"] == []
        assert d["file"] and d["key"] == h.key_of(refs["past"])


def test_a_web_agents_call_is_an_outside_page_with_its_query_or_address_and_the_date(firm):
    h = firm
    refs, run, item, doc = start(h)
    agent = h.member(AGENT)
    for kind, what in (("search", {"query": "quokka migration"}), ("fetch", {"url": "https://example.org/a?b=1"}),
                       ("fetch", {"url": "javascript:alert(1)"})):
        web_access.track(h, agent, h.member("priya"), f"item:{item}", kind, None, "ok", what=what, size=10)
    calls = looked(h, "priya", run["record"])["retrievals"]
    out = [c for c in calls if c["outside"]]
    assert [c["tool"] for c in out] == ["web_search", "web_fetch", "web_fetch"]
    a, b, c = (x["outside"] for x in out)
    assert a["query"] == "quokka migration" and a["href"] is None and a["version"] is None and a["at"]
    assert b["url"] == "https://example.org/a?b=1" and b["href"] == b["url"] and b["at"]
    assert c["href"] is None   # never a link to anything but http(s)
    assert all(x["documents"] == [] and x["unseen"] == 0 for x in out)


def test_a_run_withheld_from_the_viewer_tells_nothing_of_what_was_looked_up(firm, monkeypatch):
    h = firm
    refs, run, item, doc = start(h)
    kept = h.kept_from
    monkeypatch.setattr(h, "kept_from", lambda m, ref, reaching=False, reach=None:
                        (m or {}).get("id") == "daniel" and ref == run["record"] or kept(m, ref, reaching, reach))
    assert h.restrictions.any() or h.scoped_types()
    lines = [l for l in journey_lines(h, "daniel", run["record"]) if l["title"] == looked(h, "priya", run["record"])["title"]]
    assert lines and all(l["retrievals"] == [] and l["thoughts"] == [] for l in lines)
    assert "sensor fusion" not in repr(h.record_journey(h.member("daniel"), run["record"]))


def test_a_version_that_was_a_draft_is_told_only_to_whoever_is_shown_drafts(firm, monkeypatch):
    h = firm
    refs, run, item, doc = start(h)
    ref = refs["past"]
    h.update_record(h.member("priya"), ref, {"status": "draft", "revision_reason": "Revised"})
    draft = h.record_version(ref)
    (read,) = [e for e in events(h) if e["data"]["tool"] == "sources_read"]
    h.db.events.update({"_id": read["_id"]}, {"$set": {"data": {**read["data"], "read": {**read["data"]["read"], "version": draft}}}})
    assert looked(h, "priya", run["record"])["retrievals"][1]["documents"][0]["version"] == draft
    sees = h.sees_draft
    monkeypatch.setattr(h, "sees_draft", lambda m, r: False if (m or {}).get("id") == "daniel" else sees(m, r))
    got = looked(h, "daniel", run["record"])["retrievals"][1]
    assert got["documents"] == [] and got["unseen"] == 1


def test_a_version_later_made_obsolete_is_still_told_to_a_reader_of_released_versions(firm, monkeypatch):
    h = firm
    refs, run, item, doc = start(h)
    ref = refs["past"]
    ts.supersede(h, ref, "priya", "ethan")   # released, then made obsolete: not a draft
    last = h.record_version(ref)
    assert h.records.read(*ref.split("/", 1))["status"] == "superseded"
    (read,) = [e for e in events(h) if e["data"]["tool"] == "sources_read"]
    h.db.events.update({"_id": read["_id"]}, {"$set": {"data": {**read["data"], "read": {**read["data"]["read"], "version": last}}}})
    sees = h.sees_draft
    monkeypatch.setattr(h, "sees_draft", lambda m, r: False if (m or {}).get("id") == "daniel" else sees(m, r))
    got = looked(h, "daniel", run["record"])["retrievals"][1]
    assert got["unseen"] == 0 and got["documents"][0]["version"] == last


def test_a_title_is_never_made_from_a_field_the_viewer_may_not_read(firm, monkeypatch):
    from nova import visibility
    h = firm
    refs, run, item, doc = start(h)
    rt = h.record_type("Document")
    secret = rt.field("title")
    real = visibility.hidden_fields
    monkeypatch.setattr(visibility, "hidden_fields", lambda hub, m, t, **k:
                        [secret] if (m or {}).get("id") == "daniel" and t.id == "Document" else real(hub, m, t, **k))
    got = looked(h, "daniel", run["record"])["retrievals"]
    shown = [d for c in got for d in c["documents"] if d["ref"] == refs["past"]]
    assert shown and all("Past proposal" not in d["title"] for d in shown)
    assert all(d["title"] for d in shown)   # what the record is called to them, with no word of the hidden field
    assert any(d["title"] == "Past proposal: sensor fusion" for c in looked(h, "priya", run["record"])["retrievals"] for d in c["documents"])


# ------------------------------------------------------------------------------------------------ the History tab
import html as _html
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from nova.web.server import App, make_handler
from test_web import call, token


@pytest.fixture
def web(firm):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(firm, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def folded(web, h, who, ref) -> str:
    """The "Looked up" fold of the record's History tab, as a person's browser is sent it ('' when the line has none)."""
    page = call(web, "GET", f"/records/{ref}?tab=history&hv=stages", token(h, who))[1]
    got = re.search(r'<details class="jr-looked".*?</details>', page, re.S)
    return got.group(0) if got else ""


def test_the_history_tab_folds_what_was_looked_up_with_a_link_to_each_document(firm, web):
    h = firm
    refs, run, item, doc = start(h)
    fold = folded(web, h, "priya", run["record"])
    assert "Looked up (2)" in fold
    text = _html.unescape(re.sub(r"<[^>]+>", " ", fold))
    assert "Searched for “sensor fusion toolkit lidar”" in text and "Past proposal: sensor fusion" in text
    assert re.search(r"Read .*Past proposal: sensor fusion.*, passage 1\b", " ".join(text.split()))   # the first, counted from 1
    key = h.key_of(refs["past"])
    assert f'<a href="/records/{refs["past"]}' in fold and key in text


def test_the_links_name_the_version_read_and_what_is_written_is_escaped(firm, web):
    h = firm
    refs, run, item, doc = start(h)
    ref = refs["past"]
    h.update_record(h.member("priya"), ref, {"status": "draft", "revision_reason": "Revised"})
    ts.release(h, ref, "priya", "ethan")
    for e in events(h):
        h.db.events.update({"_id": e["_id"]}, {"$set": {"at": "2099-01-01T00:00:00Z"}})
    v = next(d for d in looked(h, "priya", run["record"])["retrievals"][0]["documents"] if d["ref"] == ref)["href"]
    assert "/revisions/" in v
    assert f'href="/records/{ref}/revisions/' in folded(web, h, "priya", run["record"])
    # a query is words, never markup
    ask(h, item, '<script>alert(1)</script> lidar')
    fold = folded(web, h, "priya", run["record"])
    assert "<script>" not in fold and "&lt;script&gt;" in fold


def test_a_reader_without_access_sees_that_there_are_some_and_no_title_link_or_query(firm, web, monkeypatch):
    h = firm
    refs, run, item, doc = start(h)
    kept = h.kept_from
    monkeypatch.setattr(h, "kept_from", lambda m, ref, reaching=False, reach=None:
                        (m or {}).get("id") == "daniel" and ref == refs["past"] or kept(m, ref, reaching, reach))
    fold = folded(web, h, "daniel", run["record"])
    assert "documents you may not read" in fold and "query not shown" in fold
    for word in ("Past proposal", "sensor fusion", refs["past"], h.key_of(refs["past"]), "<a "):
        assert word not in fold


def test_a_pdf_is_linked_at_its_page(firm, web):
    h = firm
    refs, run, item, doc = start(h)
    ref = refs["past"]
    h.update_record(h.member("priya"), ref, {"status": "draft", "revision_reason": "Revised"})
    blob = h.add_file(h.member("priya"), "Document", b"%PDF-1.4 invented", "scan.pdf", "application/pdf")
    h.update_record(h.member("priya"), ref, {"file": blob})
    v = h.record_version(ref)
    full = next(a["blob"] for a in __import__("nova.hub", fromlist=["_files_in"])._files_in(h.records.read(*ref.split("/", 1))))
    (read,) = [e for e in events(h) if e["data"]["tool"] == "sources_read"]
    hit = {**read["data"]["read"], "doc": f"{ref}#file:{full[:16]}", "version": v, "blob": full, "where": "p. 4, Scope > Purpose"}
    h.db.events.update({"_id": read["_id"]}, {"$set": {"data": {**read["data"], "read": hit}}})
    fold = folded(web, h, "priya", run["record"])
    assert f'href="/records/{ref}/files/{full}#page=4"' in fold
    assert "p. 4, Scope &gt; Purpose" in fold and "scan.pdf" in fold


def test_a_web_agents_search_and_fetch_are_outside_pages_in_the_same_list(firm, web):
    h = firm
    refs, run, item, doc = start(h)
    agent = h.member(AGENT)
    for kind, what in (("search", {"query": "quokka <b>migration</b>"}), ("fetch", {"url": "https://example.org/a?b=1&c=2"}),
                       ("fetch", {"url": "javascript:alert(1)"})):
        web_access.track(h, agent, h.member("priya"), f"item:{item}", kind, None, "ok", what=what, size=10)
    fold = folded(web, h, "priya", run["record"])
    assert "Looked up (5)" in fold and fold.count("Outside search") == 1 and fold.count("Outside page") == 2
    assert "quokka &lt;b&gt;migration&lt;/b&gt;" in fold and "<b>migration" not in fold
    assert ('<a href="https://example.org/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer nofollow">' in fold)
    assert "javascript:alert(1)" in fold and 'href="javascript' not in fold   # shown as words, never a link
    assert fold.count("Nova keeps no copy of what came from outside; a page may have changed since.") == 1


def test_a_viewer_who_may_not_see_the_step_sees_neither_query_nor_address(firm, web, monkeypatch):
    h = firm
    refs, run, item, doc = start(h)
    web_access.track(h, h.member(AGENT), h.member("priya"), f"item:{item}", "fetch", None, "ok",
                     what={"url": "https://example.org/secret-page"}, size=10)
    assert "example.org/secret-page" in folded(web, h, "priya", run["record"])
    kept = h.kept_from
    monkeypatch.setattr(h, "kept_from", lambda m, ref, reaching=False, reach=None:
                        (m or {}).get("id") == "daniel" and ref == run["record"] or kept(m, ref, reaching, reach))
    code, page = call(web, "GET", f"/records/{run['record']}?tab=history&hv=stages", token(h, "daniel"))
    assert code == 200 and 'id="journey"' in page   # the History is still theirs; the step's work is not
    assert "secret-page" not in page and "Outside page" not in page and "Looked up" not in page


def test_of_two_documents_retrieved_only_the_one_the_answer_cites_is_marked(firm, web):
    h = firm
    refs = library(h)
    run, item = analyst_item(h)
    claimed(h, item)
    ask(h, item, "sensor fusion toolkit lidar")
    ask(h, item, "proposal guidance technical objectives")
    for k in ("past", "guide"):
        h.engine.sources(h.member(AGENT), item, "sources_read", {"ref": h.key_of(refs[k]), "part": 0})
    h.engine.complete(h.member(AGENT), item, {
        "title": "Sensor fusion", "body": f"As in the past proposal [[{h.key_of(refs['past'])}]]."})
    calls = looked(h, "priya", run["record"])["retrievals"]
    docs = [d for c in calls for d in c["documents"]]
    assert {d["ref"] for d in docs} >= {refs["past"], refs["guide"]}
    assert all(d["cited"] == (d["ref"] == refs["past"]) for d in docs)
    fold = folded(web, h, "priya", run["record"])
    marked = re.findall(r'>(\S+) [^<]*</a>[^<]*<span class="loz success">cited</span>', fold)   # a small mark, after the place
    assert marked == [h.key_of(refs["past"])] * len([d for d in docs if d["cited"]]) and marked
    assert fold.count(">cited<") == len(marked)
    assert "Proposal guidance</a>" in fold and "Proposal guidance.docx" not in fold   # a file named as its document is not named twice


def test_an_answer_that_cites_nothing_marks_nothing(firm):
    h = firm
    refs = library(h)
    run, item = analyst_item(h)
    claimed(h, item)
    ask(h, item, "sensor fusion toolkit lidar")
    h.engine.complete(h.member(AGENT), item, {"title": "Sensor fusion", "body": "Nothing here is cited."})
    docs = [d for c in looked(h, "priya", run["record"])["retrievals"] for d in c["documents"]]
    assert docs and not any(d["cited"] for d in docs)


def test_an_answer_a_reader_is_not_told_of_yet_marks_nothing_for_them(firm):
    h = firm
    refs = library(h)
    run, item = analyst_item(h)
    claimed(h, item)
    ask(h, item, "sensor fusion toolkit lidar")
    h.engine.complete(h.member(AGENT), item, {"title": "Sensor fusion", "body": f"See [[{h.key_of(refs['past'])}]]."})
    (done,) = h.db.events.find({"run_id": run["id"], "action": "item.completed"})
    read = lambda before: retrievals.cited(h, retrievals.read(h, [run["id"]], before, lambda r, seq: r), before, lambda r, seq: r)  # noqa: E731
    assert read(None) == read(done["seq"] + 1) == {(run["id"], "review"): {h.key_of(refs["past"])}}
    assert read(done["seq"]) == {}   # the draft the answer is in is not theirs to read, nor what it cites


def test_a_read_of_several_passages_and_calls_that_brought_nothing_back_are_told_as_that(firm, web, monkeypatch):
    h = firm
    long = ts.write_doc(h, "priya", "Buoy log", "\n\n".join(f"Day {n}: the buoy was " + "steady in a light wind, " * 20 for n in range(12)))
    ts.release(h, long, "priya", "ethan")
    refs, run, item, doc = start(h)
    agent = h.member(AGENT)
    ask(h, item, "buoy steady light wind")
    log = next(d["doc"] for d in h.engine.context(agent, item)["sources"]["read"] if d["ref"] == long)
    h.engine.sources(agent, item, "sources_read", {"ref": log, "part": 1, "count": 2})
    h.engine.sources(agent, item, "sources_read", {"ref": "Document/none#body", "part": 0})
    ask(h, item, "marmalade zeppelin tumbleweed")
    monkeypatch.setattr(sources, "MAX_STEP_CALLS", 6)
    assert ask(h, item, "one call too many")["refused"]
    calls = looked(h, "priya", run["record"])["retrievals"]
    assert calls[3]["span"] == [1, 2] and "span" not in calls[1]
    text = " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", folded(web, h, "priya", run["record"]))).split())
    assert re.search(r"Read DOC-\d+ Buoy log ?( \(from [^)]*\))?, passages 2 to 3 ", text)   # counted from 1
    assert "Asked for a document that is not among those it may read here" in text
    assert "Searched for “marmalade zeppelin tumbleweed”: nothing came back" in text
    assert "Tried to search the documents: Nova refused the call" in text and "one call too many" not in text
