"""dms 28: a document being revised is the revision in force to everyone who reads it (core 1.x ``in_use``). Its page, its
status in the Documents board's counts, its file for readers and its dates are those of the released revision; the draft
is beside it, named "Revision 1 (draft, not in force)", with its own file for the people who write it. Revise clears the
draft's dates and its release sets them again. Everything is invented and built in code (tests/dmstree.py)."""
import json
import re

import pytest

from nova.hub import Denied
from nova.web.server import App

from conftest import M, item_for, snapshot_onto
from dmstree import MIME, NOVA, build_dms, decide, doc, office, pdf, read, ref, space
from test_office import _page, mock_cool  # noqa: F401 - mock_cool is a fixture
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def _counts(h, who: str) -> dict:
    from nova import views as viewmod
    board = next(w for w in viewmod.compute(h, M(h, who), h.view("dms-documents")) if w["kind"] == "board")
    return dict(board["counts"])


def _released_then_revised(h, title: str = "Sharps"):
    """Sharps, released with its first file, then revised: a draft with a file of its own. Returns (ref, the two blobs)."""
    sam, amara = M(h, "sam"), M(h, "amara")
    d = ref(doc(h, "sam", title, space(h, "Policies"), ("Sharps.pdf", pdf("sharps one")), keeper="sam"))
    first = read(h, d)["file"]["blob"]
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["status"] == "released" and read(h, d)["effective"] and read(h, d)["review_by"]
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Gloves"})   # Revise
    draft = h.add_file(sam, "Document", pdf("sharps two"), "Sharps v2.pdf", "application/pdf")
    h.update_record(sam, d, {"file": draft, "change_summary": "Gloves are now required"})
    return d, first, draft["blob"]


def test_revising_a_released_document_clears_the_draft_s_dates_and_its_release_sets_them_again(dms):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    rec = read(h, d)
    assert rec["status"] == "draft" and rec["revision"] == 2
    assert not rec.get("effective") and not rec.get("review_by")        # the draft has none
    used = h.in_use_version(M(h, "liam"), d)["data"]
    assert used["revision"] == 1 and used["effective"] and used["review_by"]   # the one in force keeps its own
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    rec = read(h, d)
    assert rec["status"] == "released" and rec["effective"] and rec["review_by"]   # set again by its release


def test_a_document_being_revised_is_counted_as_released_in_the_documents_view(dms):
    h = dms
    sam, amara = M(h, "sam"), M(h, "amara")
    before = _counts(h, "liam")
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", pdf("sharps")), keeper="sam"))
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    released = _counts(h, "liam")
    assert released.get("released", 0) == before.get("released", 0) + 1
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Gloves"})   # Revise
    assert read(h, d)["status"] == "draft"
    for who in ("liam", "sam", "amara"):
        assert _counts(h, who) == released          # still Released for everyone, and no draft is counted
    h.update_record(sam, d, {"status": "review"})   # the draft in review is not in force either
    assert _counts(h, "liam") == released


def test_the_released_card_of_a_document_being_revised_shows_the_revision_in_force_not_the_draft_s_number(dms):
    from nova import views as viewmod
    h = dms
    d, _first, _draft = _released_then_revised(h)
    assert read(h, d)["revision"] == 2                                    # the draft beside it is revision 2
    board = next(w for w in viewmod.compute(h, M(h, "sam"), h.view("dms-documents")) if w["kind"] == "board")
    card = next(r for r in board["groups"]["released"] if f"Document/{r['id']}" == d)
    assert board["value"](card, "revision") == 1                          # the card is in the Released column: its revision
    assert read(h, d)["revision"] == 2                                    # and the stored draft is untouched


def test_the_page_of_a_document_being_revised_shows_the_revision_in_force_with_the_draft_beside_it(dms, server):
    h = dms
    d, first, draft = _released_then_revised(h)
    code, page = call(server, "GET", f"/records/{d}", token(h, "liam"))
    assert code == 200
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert "Released" in strip.split('class="wfs-also', 1)[1] and "Revision 2 (draft, not in force)" in strip   # its face, and the draft named beside it
    assert "In force:" in strip and 'class="loz' not in page.split('<div class="pagehead">', 1)[1].split('id="content"', 1)[0].split('class="wf-strip"', 1)[0]
    assert "Revision 2 (draft, not in force)" in page
    assert "Draft" not in re.search(r'<table class=.kv.>.*?</table>', page, re.S).group(0)
    assert re.search(r"Released on</th><td[^>]*>\d{4}-\d\d-\d\d", page)           # the date of the revision in force
    assert "Review by" in page
    assert f"/files/{first}" in page and f"/files/{draft}" not in page              # a reader is shown the released file
    assert "Gloves are now required" in page                                          # what the draft changes
    code, page = call(server, "GET", f"/records/{d}", token(h, "sam"))
    assert f"/files/{first}" in page and f"/files/{draft}" in page                    # who writes it has the draft's file too
    assert "Revision 2 (draft, not in force)" in page


def test_a_reader_is_given_the_released_file_of_a_document_being_revised_and_not_the_draft_s(dms, server):
    h = dms
    d, first, draft = _released_then_revised(h)
    code, got = call(server, "GET", f"/records/{d}/files/{first}", token(h, "liam"))
    assert code == 200 and "sharps one" in got
    code, _ = call(server, "GET", f"/records/{d}/files/{draft}", token(h, "liam"))
    assert code == 404                                                                # no such file, for a reader
    code, got = call(server, "GET", f"/records/{d}/files/{draft}", token(h, "sam"))
    assert code == 200 and "sharps two" in got                                        # who writes it works on it
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    code, got = call(server, "GET", f"/records/{d}/files/{draft}", token(h, "liam"))
    assert code == 200 and "sharps two" in got                                        # released: now the one in force


# ----------------------------------------------------------------------------- the draft is not a reader's, in the office suite too
def test_a_reader_cannot_open_the_draft_of_a_document_being_revised_in_the_office_suite(dms):
    from nova.hub import Denied, NotFound
    from nova.integrations.wopi import Wopi
    h = dms
    d, first, draft = _released_then_revised(h)
    w = Wopi(h, None)
    liam, sam = M(h, "liam"), M(h, "sam")
    with pytest.raises(NotFound):                                    # the draft's file, by its blob, as a download refuses it
        w.open(liam, d, "file", draft)
    released = w.open(liam, d, "file", first)                        # the released file opens to read
    assert released["base"] == first
    mine = w.open(sam, d, "file", draft)                             # who writes it works on the draft's
    token, _ = w.issue(sam, mine["_id"], write=False, origin="")
    claims = w.verify(token, mine["_id"])
    assert w.check_file_info(sam, claims, mine)["Version"] == draft
    with pytest.raises(Denied, match="draft of a document being revised"):    # a session the author has open is not theirs
        w.check_file_info(liam, claims, mine)
    with pytest.raises(Denied, match="draft of a document being revised"):
        w.get_file(liam, mine)
    w.db.set(released["_id"], {"working": draft})                   # an autosave in the released file's session: a draft too
    with pytest.raises(Denied):
        w.get_file(liam, w.db.get(released["_id"]))
    assert w.get_file(sam, mine)[0] == 200
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")     # released: the draft is the one in force now
    assert w.open(liam, d, "file", draft)["base"] == draft


# ----------------------------------------------------------------------------- what the draft changes
def test_the_draft_card_lists_what_it_changes_for_who_writes_it_and_who_has_work_on_it_not_for_a_reader(dms, server):
    h = dms
    d, first, draft = _released_then_revised(h)
    sam = M(h, "sam")
    h.update_record(sam, d, {"title": "Sharps and gloves"})
    h.update_record(sam, d, {"status": "review"})                    # in review: the approval is amara's to do
    changed = r"Was</span>\s*Sharps\b.*?Now</span>\s*Sharps and gloves"
    for who in ("sam", "amara"):
        code, page = call(server, "GET", f"/records/{d}", token(h, who))
        card = re.search(r'<section class="card draft-beside".*?</section>', page, re.S).group(0)
        assert re.search(changed, card, re.S), who                   # the old value, then the new one
        assert "Gloves are now required" in card                     # and the summary, as before
    code, page = call(server, "GET", f"/records/{d}", token(h, "liam"))
    card = re.search(r'<section class="card draft-beside".*?</section>', page, re.S).group(0)
    assert "Sharps and gloves" not in card and "Was</span>" not in card   # a reader sees the revision in force only


# ----------------------------------------------------------------------------- one question for a whole list
def test_a_list_asks_for_the_revisions_in_force_with_one_query_not_one_for_each_row(dms, monkeypatch):
    from nova import store
    h = dms
    docs = [_released_then_revised(h, f"Policy {n}")[0] for n in range(3)]
    rows = [read(h, d) for d in docs]
    asked = []
    real = store.Collection.find
    monkeypatch.setattr(store.Collection, "find", lambda self, *a, **k: (asked.append(self.name), real(self, *a, **k))[1])
    held = h.in_force_states(rows)
    assert held == {d: "released" for d in docs}
    assert asked.count("record_versions") == 1


# ----------------------------------------------------------------------------- a list says where it is in force
def test_lists_tables_and_filters_say_a_document_being_revised_is_released(dms, server):
    from nova import views as viewmod
    from nova.web.server import App
    h = dms
    d, _first, _draft = _released_then_revised(h)
    assert read(h, d)["status"] == "draft"
    code, page = call(server, "GET", "/records/Document?as=list", token(h, "liam"))
    row = next(r for r in page.split('<div class="tablewrap">')[1].split("<tr>") if "Sharps" in r)
    assert "Released" in row and "Draft" not in row                    # the status column
    for want, shown in (("released", True), ("draft", False)):
        code, page = call(server, "GET", f"/records/Document?as=list&f.status={want}", token(h, "liam"))
        listed = "Sharps" in (page.split('<div class="tablewrap">') + [""])[1]
        assert code == 200 and listed is shown, want                   # the status filter
    me = M(h, "liam")
    for kind in ("table", "tree"):
        one, wrong = viewmod.widget({"kind": kind, "type": "Document", "columns": ["status"]}, 0)
        assert not wrong, wrong
        got = viewmod.compute(h, me, viewmod.View(id="t", title="T", widgets=[one]))[0]
        mine = next(r for r in got["rows"] if r["id"] == d.split("/", 1)[1])
        assert got["value"](mine, "status") == "Released"
        html = App(h, dev=False).view_widget({"me": me, "query": {}, "path": "/views/t"}, me, got)
        assert "Released" in html and "Draft" not in html


def test_the_status_of_a_document_being_written_for_the_first_time_is_its_own(dms, server):
    h = dms
    ref_ = ref(doc(h, "sam", "Visitors", space(h, "Policies"), ("Visitors.pdf", pdf("visitors")), keeper="sam"))
    code, page = call(server, "GET", "/records/Document?as=list", token(h, "liam"))
    row = next(r for r in page.split('<div class="tablewrap">')[1].split("<tr>") if "Visitors" in r)
    assert "Draft" in row and "Released" not in row
    code, page = call(server, "GET", "/records/Document?as=list&f.status=draft", token(h, "liam"))
    assert "Visitors" in page
    assert ref_.startswith("Document/")


# ----------------------------------------------------------------------------- who is shown the draft: one rule (Hub.sees_draft)
def _revising_with_the_same_file(h, title: str = "Sharps"):
    """Sharps, released, then revised with nothing changed yet: the draft holds the very file that is in force."""
    sam = M(h, "sam")
    d = ref(doc(h, "sam", title, space(h, "Policies"), ("Sharps.pdf", pdf("sharps one")), keeper="sam"))
    first = read(h, d)["file"]["blob"]
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Gloves"})   # Revise
    assert read(h, d)["file"]["blob"] == first
    return d, first


def test_a_reader_has_a_read_only_session_of_the_released_file_of_their_own_while_the_author_works_on_it(dms):
    from nova.integrations.wopi import Wopi
    h = dms
    d, first = _revising_with_the_same_file(h)
    w = Wopi(h, None)
    sam, liam = M(h, "sam"), M(h, "liam")
    author = w.open(sam, d, "file", first)                           # the author's session, on the blob both hold
    assert not author.get("in_force")
    typed = h.add_file(sam, "Document", pdf("sharps typed, not saved"), "Sharps.pdf", "application/pdf")["blob"]
    for working in (None, typed):                                    # before an autosave, then after one
        w.db.set(author["_id"], {"working": working, "editors": [sam["id"]] if working else [], "joined": [sam["id"]],
                                 "lock": {"id": "L1", "exp": "2999-01-01T00:00:00.000Z", "by": sam["id"]}})
        mine = w.open(liam, d, "file", first)
        assert mine["_id"] != author["_id"] and mine["in_force"] and mine["base"] == first and not mine["working"]
        claims = w.verify(w.issue(liam, mine["_id"], write=True, origin="")[0], mine["_id"])
        info = w.check_file_info(liam, claims, mine)
        assert info["Version"] == first and info["ReadOnly"] and not info["UserCanWrite"]   # read only, even with a write token
        assert w.get_file(liam, mine)[2] == h.read_file(liam, d, first)[0]                  # the released bytes, not the typing
        with pytest.raises(Denied):
            w.put_file(liam, claims, mine, {}, b"overwritten")
        kept = w.db.get(author["_id"])                               # the author's session is as it was
        assert kept["working"] == working and kept["lock"]["id"] == "L1" and kept["joined"] == [sam["id"]]
        assert w.open(liam, d, "file", first)["_id"] == mine["_id"]  # asked again: the same session
    w.commit(sam, w.db.get(author["_id"]))                           # the author saves: the draft is a new file
    assert w.db.get(author["_id"])["base"] == typed
    again = w.open(liam, d, "file", first)                           # a reader opening the released file now
    assert again["_id"] == mine["_id"] and again["in_force"]
    assert w.db.get(author["_id"])["base"] == typed and w.db.get(author["_id"])["lock"]["id"] == "L1"   # still not replaced
    assert w.open(sam, d, "file", typed)["_id"] == author["_id"]


def test_read_record_gives_a_reader_the_revision_in_force_and_who_writes_it_the_draft(dms):
    h = dms
    d, first, draft = _released_then_revised(h)
    liam, sam = M(h, "liam"), M(h, "sam")
    got = h.read_record(liam, d)
    assert got["file"]["blob"] == first and got["status"] == "released" and got["revision"] == 1
    assert "change_summary" not in got or got["change_summary"] != "Gloves are now required"
    assert draft not in json.dumps(got, default=str)                  # none of the draft's file, anywhere in it
    mine = h.read_record(sam, d)
    assert mine["file"]["blob"] == draft and mine["status"] == "draft" and mine["change_summary"] == "Gloves are now required"
    assert h.read_record(liam, d, stored=True)["file"]["blob"] == draft    # what the page that draws it beside the other reads
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert h.read_record(liam, d)["file"]["blob"] == draft            # released: the one in force now


def test_the_draft_s_file_is_not_attached_cited_or_given_to_an_agent_for_someone_who_is_not_shown_the_draft(dms):
    from types import SimpleNamespace
    from nova import sources
    from nova.hub import Denied
    h = dms
    d, first, draft = _released_then_revised(h)
    liam, sam = M(h, "liam"), M(h, "sam")
    assert h.may_read_file(liam, d, first) and not h.may_read_file(liam, d, draft)
    assert h.may_read_file(sam, d, draft)
    with pytest.raises(Denied, match="may not attach the file"):      # naming it in another record is no way to read it
        h._check_files_named(liam, {"resourceType": "Document", "file": {"blob": draft, "name": "x.pdf"}}, None)
    assert h._check_files_named(sam, {"resourceType": "Document", "file": {"blob": draft, "name": "x.pdf"}}, None) == [draft]
    cite = lambda who, blob: sources.readable(h, M(h, who), {"ref": d, "kind": "file", "blob": blob}, {})
    assert cite("liam", first) and not cite("liam", draft) and cite("sam", draft)
    step = SimpleNamespace(context=["record:documents", "file:file"])
    context = lambda who: h.engine._file_context(M(h, who), {"record": d}, step, "file")
    assert context("liam")["blob"] == first and context("sam")["blob"] == draft


def test_someone_with_work_on_the_draft_and_no_write_on_the_type_opens_the_draft_file(dms):
    from nova.integrations.wopi import Wopi
    h = dms
    d, first, draft = _released_then_revised(h)
    liam = M(h, "liam")
    assert not h.may_write(liam, "Document") and not h.sees_draft(liam, d)
    h.update_record(M(h, "sam"), d, {"status": "review"})              # in review: the approval is waiting
    assert not h.sees_draft(liam, d) and h.read_record(liam, d)["file"]["blob"] == first
    run = next(r for r in h.engine.runs(record=d, status="running", limit=10))
    item = item_for(h, run, "approve")
    h.db.items.set(item, {"assignee": liam["id"]})                    # the approval is named to him
    assert h.sees_draft(liam, d)
    assert h.read_record(liam, d)["file"]["blob"] == draft
    assert h.may_read_file(liam, d, draft) and h.read_file(liam, d, draft)[0]
    w = Wopi(h, None)
    sess = w.open(liam, d, "file", draft)
    claims = w.verify(w.issue(liam, sess["_id"], write=False, origin="")[0], sess["_id"])
    assert sess["base"] == draft and not sess.get("in_force")
    assert w.check_file_info(liam, claims, sess)["Version"] == draft and w.get_file(liam, sess)[0] == 200


def test_a_status_a_directive_withholds_stays_null_to_a_filter_and_a_revising_document_is_found_by_who_sees_the_draft(dms, monkeypatch):
    from nova import listing
    from nova import views_query as vq
    h = dms
    d, _first, _draft = _released_then_revised(h)
    other = ref(doc(h, "sam", "Visitors", space(h, "Policies"), ("Visitors.pdf", pdf("visitors")), keeper="sam"))
    titles = lambda who, q: sorted(r["title"] for r in _search(h, who, q))
    demo = "Handling a critical lab result"                          # the one released document the demo has
    assert titles("liam", {"f.status": "released"}) == [demo, "Sharps"]
    assert titles("liam", {"f.status": "draft"}) == ["Visitors"]
    real = vq.Pipeline.masked

    def masked(self, v, rt, path, subj, rid):   # what a subject's directive does to a value: null where it withholds
        v = real(self, v, rt, path, subj, rid)
        return {"$cond": [{"$eq": [rid, d]}, None, v]} if path == "status" else v
    monkeypatch.setattr(vq.Pipeline, "masked", masked)
    assert titles("liam", {"f.status": "released"}) == [demo]      # not released to a filter: it is withheld
    assert titles("liam", {"f.status": "none"}) == ["Sharps"]      # nothing there, as the reader is shown
    monkeypatch.setattr(vq.Pipeline, "masked", real)
    # who writes it finds the documents being revised; a reader finds none, and is told nothing
    assert titles("sam", {"f.status": "revising"}) == ["Sharps"]
    assert titles("sam", {"f.status": "!revising"}) == [demo, "Visitors"]
    assert titles("liam", {"f.status": "revising"}) == []
    lst = listing.parse(h, M(h, "sam"), h.record_type("Document"), {"f.status": "released,being revised"})
    assert lst.chips[0].words == "Released, being revised" and not lst.problems
    assert other.startswith("Document/")


def _search(h, who, query):
    from nova import listing
    lst = listing.parse(h, M(h, who), h.record_type("Document"), query)
    return h.search_records(M(h, who), "Document", limit=None, match=lst.match, order=lst.order)


def test_a_list_says_a_document_is_being_revised_to_who_is_shown_the_draft_and_the_filter_has_no_cap(dms, server):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    for who, says in (("sam", True), ("liam", False)):
        code, page = call(server, "GET", "/records/Document?as=list", token(h, who))
        row = next(r for r in page.split('<div class="tablewrap">')[1].split("<tr>") if "Sharps" in r)
        assert "Released" in row and "Draft" not in row and ("being revised" in row) is says, who
    assert h.in_force_refs("Document") == {d: "released"}             # every one, however many: no limit to give up at
    import inspect
    assert "limit" not in inspect.signature(h.in_force_refs).parameters


# ----------------------------------------------------------------------------- the revisions, in a column beside the page
def _released_twice(h):
    """Sharps released as revision 1 ("sharps one"), then revised and released as revision 2 ("sharps two")."""
    d, first, second = _released_then_revised(h)
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    return d, first, second


def _listed(h, d, who):
    return [(r["number"], r["state"]) for r in h.revisions(M(h, who), d)]


def _table(page: str) -> str:
    mark = '<table class="rows revisions">'
    return page.split(mark, 1)[1].split("</table>", 1)[0] if mark in page else ""


def test_revisions_list_a_draft_only_to_those_shown_it_and_earlier_ones_as_superseded(dms):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    assert _listed(h, d, "liam") == [(1, "in_force")]                       # a reader is told of no draft
    assert _listed(h, d, "sam") == [(2, "draft"), (1, "in_force")]
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert _listed(h, d, "liam") == [(2, "in_force"), (1, "superseded")]
    assert h.revisions(M(h, "liam"), d)[1]["data"]["revision"] == 1


def test_a_revision_proposed_for_withdrawal_and_kept_is_one_revision_under_one_name(dms):
    h = dms
    d, _first, _second = _released_twice(h)
    before = [r["version"] for r in h.revisions(M(h, "liam"), d)]
    h.update_record(M(h, "sam"), d, {"status": "retiring", "obsolete_reason": "Replaced"})   # leaves use, then comes back
    assert _listed(h, d, "liam") == [(2, "in_force"), (1, "superseded")]                      # no draft is being written
    assert _listed(h, d, "sam") == [(2, "in_force"), (1, "superseded")]
    decide(h, d, "keep", "amara", note="Still needed", workflow="dms-document", step="retire")
    assert h.records.read(*d.split("/"))["status"] == "released"
    assert _listed(h, d, "liam") == [(2, "in_force"), (1, "superseded")]
    assert [r["version"] for r in h.revisions(M(h, "liam"), d)] == before


def test_a_document_never_released_has_no_revisions(dms):
    h = dms
    d = ref(doc(h, "sam", "Unreleased", space(h, "Drafts"), ("A.pdf", pdf("a")), keeper="sam"))
    assert h.revisions(M(h, "sam"), d) == []


def test_the_page_lists_the_revisions_and_an_earlier_one_is_read_only(dms, server):
    h = dms
    d, first, second = _released_twice(h)
    older = h.revisions(M(h, "liam"), d)[1]["version"]
    code, page = call(server, "GET", f"/records/{d}", token(h, "liam"))
    assert code == 200 and "?tab=revisions#tabs" in page and "Revisions (2)" in page
    code, page = call(server, "GET", f"/records/{d}?tab=revisions", token(h, "liam"))
    table = _table(page)
    assert "Revision 2" in table and "Revision 1" in table and f"/records/{d}/revisions/{older}" in table
    assert "In force" in table and "Superseded" in table
    code, old = call(server, "GET", f"/records/{d}/revisions/{older}", token(h, "liam"))
    assert code == 200 and "it is no longer in force" in old and "it cannot be changed" in old
    assert f"/files/{first}" in old and f"/files/{second}" not in old         # its own file, not the current one
    assert "/edit" not in old.split('id="main"', 1)[1]                         # nothing on it edits
    assert "aria-current=page" in _table(old)
    code, got = call(server, "GET", f"/records/{d}/files/{first}", token(h, "liam"))
    assert code == 200 and "sharps one" in got


def test_a_reader_s_revisions_never_name_the_draft_and_no_address_opens_it(dms, server):
    h = dms
    d, _first, draft = _released_then_revised(h)
    code, page = call(server, "GET", f"/records/{d}?tab=revisions", token(h, "liam"))
    assert code == 200 and "Revision 1" in _table(page)
    assert "not in force" not in _table(page) and "Revision 2" not in _table(page)
    code, mine = call(server, "GET", f"/records/{d}?tab=revisions", token(h, "sam"))
    assert "Revision 2" in _table(mine) and "not in force" in _table(mine)
    newest = max(r["version"] for r in h.record_history(M(h, "sam"), d))
    code, _ = call(server, "GET", f"/records/{d}/revisions/{newest}", token(h, "liam"))
    assert code == 404


def test_the_office_viewer_opens_an_earlier_revision_read_only(dms):
    from nova.hub import NotFound
    from nova.integrations.wopi import Wopi
    h = dms
    d, first, second = _released_twice(h)
    w = Wopi(h, None)
    liam, sam = M(h, "liam"), M(h, "sam")
    older = h.revisions(liam, d)[1]["version"]
    for who in (liam, sam):                                                  # a writer too: it is never written
        sess = w.open(who, d, "file", first, past=older)
        token_, _ = w.issue(who, sess["_id"], write=True, origin="")          # even a token that says write
        claims = w.verify(token_, sess["_id"])
        info = w.check_file_info(who, claims, sess)
        assert info["UserCanWrite"] is False and info["WatermarkText"] == "SUPERSEDED" and info["Version"] == first
        assert w.get_file(who, sess)[2] == pdf("sharps one")
        with pytest.raises(Denied):
            w.put_file(who, claims, sess, {}, pdf("changed"))
    assert h.records.read(*d.split("/"))["file"]["blob"] == second            # the record is as it was
    with pytest.raises(NotFound):                                            # not by way of another file of the record
        w.open(liam, d, "file", second, past=older)
    with pytest.raises(NotFound):                                            # nor a version that is no released revision
        w.open(liam, d, "file", first, past=older + 1000)
    with pytest.raises(NotFound):                                            # nor without asking for the revision
        w.open(liam, d, "file", first)


def test_an_earlier_revision_opens_while_the_next_is_drafted_and_the_draft_never_as_one(dms):
    from nova.hub import NotFound
    from nova.integrations.wopi import Wopi
    h = dms
    d, first, draft = _released_then_revised(h)
    w = Wopi(h, None)
    liam = M(h, "liam")
    released = h.revisions(liam, d)[0]["version"]
    sess = w.open(liam, d, "file", first, past=released)
    assert w.get_file(liam, sess)[2] == pdf("sharps one") and "WatermarkText" not in w.check_file_info(liam, {"w": 0}, sess)
    with pytest.raises(NotFound):
        w.open(liam, d, "file", draft, past=released)


def test_an_earlier_revision_s_page_shows_its_office_file_in_the_read_only_viewer(dms, mock_cool, monkeypatch):
    """Over the web, with Collabora set up: the earlier revision's page frames its own file for the read-only session,
    and that address neither follows the record to its newer file nor offers editing, even to whoever may write."""
    h = dms
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    sam, amara = M(h, "sam"), M(h, "amara")
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.docx", office("docx", "one")), keeper="sam"))
    first = read(h, d)["file"]["blob"]
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Gloves"})
    new = h.add_file(sam, "Document", office("docx", "two"), "Sharps.docx", MIME["docx"])
    h.update_record(sam, d, {"file": new, "change_summary": "Gloves are now required"})
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    older = h.revisions(sam, d)[1]["version"]

    app = App(h, dev=True)
    code, _, page = _page(app, f"/records/{d}/revisions/{older}", "sam")
    page = page.decode()
    viewer = f"/records/{d}/office/file/{first}?view=1&amp;revision={older}"
    assert code == 200 and viewer in page and f"{viewer}&amp;embed=1" in page and "Edit together" not in page
    code, _, editor = _page(app, f"/records/{d}/office/file/{first}?revision={older}", "sam")   # no view=1 asked
    editor = editor.decode()
    assert code == 200 and "permission=readonly" in editor and "Revision 1: read only." in editor
    assert f"/records/{d}/revisions/{older}" in editor                                          # the way back
    assert _page(app, f"/records/{d}/office/file/{first}?revision=x", "sam")[0] == 404
    assert _page(app, f"/records/{d}/office/file/{new['blob']}?revision={older}", "sam")[0] == 404


def test_a_revision_released_again_under_its_number_with_another_file_keeps_the_first_readable(dms):
    """A corrective action sends a released revision back without numbering a new one; it is returned, corrected and
    approved again. What was in force before stays in the list, with its own file and address."""
    h = dms
    d, _first, second = _released_twice(h)
    before = h.revisions(M(h, "liam"), d)[0]
    h.update_record(NOVA, d, {"status": "review"})                                   # sent back, nothing written yet
    assert _listed(h, d, "sam") == [(2, "draft"), (2, "in_force"), (1, "superseded")]
    assert _listed(h, d, "liam") == [(2, "in_force"), (1, "superseded")]
    decide(h, d, "return", "amara", note="Fix it", workflow="dms-document")
    third = h.add_file(M(h, "sam"), "Document", pdf("sharps three"), "Sharps v3.pdf", "application/pdf")
    h.update_record(M(h, "sam"), d, {"file": third, "change_summary": "Corrected"})
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    revs = h.revisions(M(h, "liam"), d)
    assert [(r["number"], r["state"]) for r in revs] == [(2, "in_force"), (2, "superseded"), (1, "superseded")]
    assert revs[0]["data"]["file"]["blob"] == third["blob"]
    assert revs[1]["data"]["file"]["blob"] == second and revs[1]["version"] == before["version"]


def test_the_demo_procedure_comes_with_its_earlier_revisions_each_with_its_own_file(dms):
    h = dms
    sop = next(r for r in h.records.search("Document") if r.get("number") == "SOP-014")
    d = f"Document/{sop['id']}"
    assert sop["status"] == "released" and sop["revision"] == 3 and sop["effective"] == "2026-09-01"
    got = h.revisions(M(h, "liam"), d)
    assert [(r["number"], r["state"]) for r in got] == [(3, "in_force"), (2, "superseded"), (1, "superseded")]
    assert len({r["data"]["file"]["blob"] for r in got}) == 3
    from nova import filetext
    says = lambda r: filetext.text_of(h.db.get_file(r["data"]["file"]["blob"])[0], "r.docx", r["data"]["file"].get("contentType") or "")   # noqa: E731
    assert "covering physician" not in says(got[2]) and "patient's record" in says(got[0])
    ids = [r["id"] for r in h.db.runs.find({"record": d})]
    assert not list(h.db.items.find({"run_id": {"$in": [r["id"] for r in h.db.runs.find({"record": d})]},
                                     "status": {"$in": ["open", "claimed"]}}))        # nobody is left a task
    keeper = M(h, sop["keeper"])
    h.update_record(keeper, d, {"status": "draft", "revision_reason": "Add the night rota"})          # revised as any is
    assert [(r["number"], r["state"]) for r in h.revisions(keeper, d)][:2] == [(4, "draft"), (3, "in_force")]
