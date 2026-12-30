"""dms 31, document control keeps its separation of duties and asks why (core 1.32): the approval of a document is not
given by its keeper, whoever wrote it, opened its revision or sent it for review; superseding it is not decided by whoever
proposed it; a return needs its reason and tells its author; Revise is the keeper's or a controller's and asks why; a draft
is edited by its keeper, its authors and a controller; a superseded document reads as superseded (page, badge, downloads,
readers told, left out of what a template is made of). Everything is invented and built in code (tests/dmstree.py)."""
import io
import re

import pytest

from conftest import words_file, M, tree_org, notices_told
from dmstree import (NOVA, decide, doc, folder, from_folder, link, office, read, ref, release, space, status)
from nova.hub import Denied, Invalid
from test_module_workflows import open_run
from conftest import item_for


@pytest.fixture
def dms(hub):
    tree_org(hub)
    h = hub
    # a second controller and an author who is no controller: sam writes, rana and liam control, noor only writes
    h.set_roles(M(h, "rana"), "liam", [*M(h, "liam")["roles"], "document-author", "document-controller"])
    h.set_roles(M(h, "rana"), "noor", [*M(h, "noor")["roles"], "document-author"])
    return h


def real_pdf() -> bytes:
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(612, 792)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def approval(h, d: str) -> dict:
    """The open approval of a document, as an item."""
    return h.db.items.get(item_for(h, open_run(h, "dms-document", d), "approve"))


def let_go(h, d: str) -> None:
    """The writing of the document is put back in the queue, so that whoever may do it may send it for review."""
    h.engine.take_over(M(h, "rana"), item_for(h, open_run(h, "dms-document", d), "revise"), "Somebody else sends it", to="queue")


def why_not(h, who: str, item: dict) -> str:
    ok, why = h.engine.eligibility(M(h, who), item)
    assert not ok
    return why


def released(h, title: str, owner, **more) -> str:
    """A document sam keeps, sent for review and approved by amara: in force."""
    d = ref(doc(h, "sam", title, owner, ("Doc.pdf", real_pdf()), keeper="sam", **more))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert status(h, d) == "released"
    return d


def page_of(h, who: str, d: str) -> str:
    from nova.web.server import App
    return str(App(h, dev=False).page_record({"me": M(h, who), "query": {}, "path": f"/records/{d}"}, *d.split("/", 1)))


# ------------------------------------------------------------------------------------------------ the approval gate
def test_the_keeper_may_approve_a_revision_someone_else_wrote_and_one_who_wrote_or_sent_it_may_not(dms):
    """Owner, 2026-12-11: the keeper is no longer kept off by owning the document; only whoever wrote or sent this revision is."""
    h = dms
    sp = space(h, "Policies")
    d = ref(doc(h, "sam", "Sharps", sp, ("Sharps.pdf", real_pdf()), keeper="amara"))   # a controller keeps it, sam wrote it
    let_go(h, d)
    h.update_record(M(h, "sam"), d, {"status": "review"})   # sam sends it for review
    item = approval(h, d)
    assert h.engine.eligibility(M(h, "amara"), item)[0]   # its keeper wrote none of it and did not send it: she may approve
    assert h.engine.eligibility(M(h, "rana"), item)[0] and h.engine.eligibility(M(h, "liam"), item)[0]
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert status(h, d) == "released"
    kept = ref(doc(h, "sam", "Spills", sp, ("Spills.pdf", real_pdf()), keeper="liam"))   # liam keeps it and writes it
    h.update_record(M(h, "liam"), kept, {"title": "Spill kit"})
    let_go(h, kept)
    h.update_record(M(h, "sam"), kept, {"status": "review"})
    item = approval(h, kept)
    assert "whoever" in why_not(h, "liam", item)   # the keeper who wrote the revision is barred, as an author is
    assert h.engine.eligibility(M(h, "rana"), item)[0]
    with pytest.raises(Denied):
        h.engine.claim(M(h, "liam"), item["id"])
    mine = ref(doc(h, "sam", "Wipes", sp, ("Wipes.pdf", real_pdf()), keeper="amara"))   # the keeper sends it herself
    h.update_record(M(h, "amara"), mine, {"status": "review"})
    assert "send it for review" in why_not(h, "amara", approval(h, mine))


def test_a_long_lived_run_does_not_make_its_starter_an_author_of_a_revision_another_person_opened(dms):
    """B1 (walk 2026-12-11): liam made the document, so its run is his; rana opens and writes the next revision, and the
    revision's bump (a workflow's write) is hers, not liam's: liam, its keeper, may approve it."""
    h = dms
    d = ref(doc(h, "liam", "Hand wash", space(h, "Policies"), ("Wash.pdf", real_pdf()), keeper="liam"))
    h.update_record(M(h, "liam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert status(h, d) == "released"
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The soap changed"})
    h.update_record(M(h, "rana"), d, {"file": words_file(h, M(h, "rana"), "Use the new soap.")})
    h.move_record(M(h, "rana"), d, "review", {"change_summary": "New soap"})
    assert h.revision_authors(d) == {"rana"}   # not liam, who started the run that numbered the revision
    bump = next(v for v in h.db.record_versions.find({"type": "Document", "id": d.split("/", 1)[1]}, sort=[("version", 1)])
                if str(v["actor"]).startswith("workflow:") and v["data"].get("revision") == 2)
    assert h.writers_of(bump) == [bump["actor"], "rana"]   # the person whose move set the automation going
    assert h.writers_of({**bump, "via": None}) == [bump["actor"], "liam"]   # no person's action found: the run's starter, as before
    item = approval(h, d)
    assert h.engine.eligibility(M(h, "liam"), item)[0] and not h.engine.eligibility(M(h, "rana"), item)[0]
    decide(h, d, "approve", "liam", workflow="dms-document")
    assert status(h, d) == "released"


def test_whoever_sent_a_document_for_review_does_not_approve_it_and_the_refusal_says_so(dms):
    h = dms
    d = ref(doc(h, "sam", "Rota", space(h, "Policies"), ("Rota.pdf", real_pdf())))   # nobody keeps it
    let_go(h, d)
    h.update_record(M(h, "liam"), d, {"status": "review"})   # a controller sends it for review: no field changes
    item = approval(h, d)
    assert read(h, d).get("editors") is None and h.revision_authors(d) == {"sam"}   # a plain send is no edit
    assert "whoever did" in why_not(h, "liam", item) and "send it for review" in why_not(h, "liam", item)
    assert h.engine.eligibility(M(h, "rana"), item)[0]


def test_whoever_opened_a_revision_does_not_approve_it_and_a_controller_does(dms):
    h = dms
    d = released(h, "Spills", space(h, "Policies"))
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The spill kit changed"}, assign={"dms-document/revise": "sam"})   # a controller opens the revision
    assert read(h, d)["revised_by"] == "rana"
    h.update_record(M(h, "sam"), d, {"title": "Spill response"})   # its keeper writes it and sends it
    h.move_record(M(h, "sam"), d, "review", {"change_summary": "New kit"})
    item = approval(h, d)
    assert read(h, d)["revised_by"] == "rana" and why_not(h, "rana", item)   # whoever revised it (and so changed it)
    assert h.engine.eligibility(M(h, "amara"), item)[0]


def test_what_an_approval_covers_names_each_stop_since_a_revision_and_its_resend_included(dms):
    h = dms
    d = released(h, "Spills", space(h, "Policies"))
    amara = M(h, "amara")

    def covers() -> str:
        sig = next(s for s in h._signatures_of(d, read(h, d)) if s["meaning"].lower().startswith("i approve"))
        return h.signed_covers(amara, d, sig)
    assert covers() == "This revision"
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The spill kit changed"}, assign={"dms-document/revise": "sam"})
    h.move_record(M(h, "sam"), d, "review", {"change_summary": "New kit"})   # revised, then sent again: two moves
    assert "it moved to Draft, then In review" in covers(), covers()


def test_the_signatures_tab_counts_every_row_and_names_the_revision_each_approval_signed(dms):
    """NEW2: the first approval signs what becomes revision 1, which the move numbers, so the version it was given on held no
    revision and the tab fell back to the record's write count ("3"); and the tab counted only the signatures that still cover
    the record while it listed all of them."""
    from nova.web.server import App
    h = dms
    d = released(h, "Spills", space(h, "Policies"))
    first = next(s for s in h._signatures_of(d, read(h, d)) if s["meaning"].lower().startswith("i approve"))
    assert read(h, d)["revision"] == 1 and first["version"] > 1
    assert h.version_words(M(h, "amara"), d, first["version"]) == ("version", str(first["version"]))   # what the old column said
    assert h.version_words(M(h, "amara"), d, first["version"], signed=True) == ("revision", "1")
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The spill kit changed"}, assign={"dms-document/revise": "sam"})
    h.move_record(M(h, "sam"), d, "review", {"change_summary": "New kit"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["revision"] == 2

    def tab() -> str:
        return str(App(h, dev=False).page_record({"me": M(h, "amara"), "query": {"tab": "signatures"}, "path": f"/records/{d}"},
                                                  *d.split("/", 1)))
    page = tab()
    rows = re.findall(r"<tr><td>.*?</tr>", page, re.S)
    assert len(rows) == 2 and ">Signatures 2</a>" in page                                # the count is the rows
    assert [re.findall(r"<td>(\d+)</td><td>", r)[0] for r in rows] == ["2", "1"]       # newest first: revision 2, then revision 1


# ------------------------------------------------------------------------------------------------ a return needs its reason
def test_a_return_needs_its_reason_stays_unsigned_and_tells_its_author(dms):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    item = approval(h, d)
    amara = M(h, "amara")
    h.engine.claim(amara, item["id"])
    with pytest.raises(Invalid, match="needs a comment"):
        h.engine.decide(amara, item["id"], "return", "  ")
    h.engine.decide(amara, item["id"], "return", "Say which bin")
    assert status(h, d) == "draft" and read(h, d)["returned_because"] == "Say which bin"
    gate = [e for e in h.db.events.find({"action": "gate.decided", "subject": f"item:{item['id']}"})]
    assert gate and not gate[0].get("signature")   # a return is not signed
    told = [n for n in notices_told(h, {"kind": "notice", "assignee": "sam"}) if "returned" in n["title"]]
    assert told and "Say which bin" in told[0]["title"] and "Sharps" in told[0]["title"]   # sam is told, with the reason


def test_the_decision_dialog_shows_a_return_s_comment_as_required_and_not_an_approval_s(dms):
    from nova.web.server import App
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    item = approval(h, d)
    app = App(h, dev=False)
    req = lambda outcome: {"me": M(h, "amara"), "query": {"outcome": outcome}, "path": f"/items/{item['id']}/decide"}  # noqa: E731
    sent_back = str(app.page_decide(req("return"), item["id"]))
    assert re.search(r"<textarea name=\"comment\"[^>]*required", sent_back) and "Required: say why" in sent_back
    approve = str(app.page_decide(req("approve"), item["id"]))
    assert not re.search(r"<textarea name=\"comment\"[^>]*required", approve)


# ------------------------------------------------------------------------------------------------ Revise asks why
def test_revise_is_for_the_keeper_or_a_controller_asks_what_changes_and_why_and_the_reviewer_reads_it(dms):
    h = dms
    d = released(h, "Hygiene", space(h, "Policies"))
    with pytest.raises(Denied, match="only the owner or the Document controller group"):
        h.move_record(M(h, "noor"), d, "draft", {"revision_reason": "I would like it shorter"})   # an author, not its keeper
    with pytest.raises(Invalid, match="What changes, and why"):
        h.move_record(M(h, "sam"), d, "draft", {})   # its keeper, with no reason
    assert status(h, d) == "released"
    h.move_record(M(h, "sam"), d, "draft", {"revision_reason": "Hand gel replaces soap in the clinic"})
    rec = read(h, d)
    assert rec["status"] == "draft" and rec["revision_reason"] == "Hand gel replaces soap in the clinic"
    assert rec["change_summary"] == "Hand gel replaces soap in the clinic"   # Send for review starts from it
    h.move_record(M(h, "sam"), d, "review", {"change_summary": "Gel at every door; soap kept in the kitchen"})
    seen = page_of(h, "amara", d)   # its reviewer reads both
    assert "What changes, and why" in seen and "Hand gel replaces soap in the clinic" in seen
    assert "What changed since the last revision" in seen and "Gel at every door" in seen
    assert h.engine.eligibility(M(h, "amara"), approval(h, d))[0]


def test_a_revision_a_periodic_review_asked_for_is_opened_by_its_workflow_with_its_reason(dms):
    from datetime import datetime, timedelta
    h = dms
    d = released(h, "Sharps", space(h, "Policies"))
    run = open_run(h, "dms-document", d)
    rec = {k: v for k, v in read(h, d).items() if k != "meta"}
    today = h.engine.now().date()
    h.records.update("Document", d.split("/", 1)[1], {**rec, "review_by": (today - timedelta(days=2)).isoformat()})
    h.engine.tick(datetime.fromisoformat((today - timedelta(days=1)).isoformat()) + timedelta(days=2, hours=8))
    review = open_run(h, "dms-periodic-review", d)
    i = item_for(h, review, "review")
    h.engine.claim(M(h, "sam"), i)
    h.engine.decide(M(h, "sam"), i, "revise", "The bins changed colour")
    rec = read(h, d)
    assert rec["status"] == "draft" and rec["revision_reason"] == "Its periodic review asked for a revision"
    assert rec["change_summary"] == "Its periodic review asked for a revision"   # not the first issue's words
    assert not rec.get("revised_by")   # nobody by hand opened it
    assert h.db.items.get(item_for(h, open_run(h, "dms-document", d), "revise"))["assignee"] == "sam"   # no move: its keeper writes it
    assert open_run(h, "dms-document", d)["ctx"]["run"]["previous"] == run["id"]


# ------------------------------------------------------------------------------------------------ superseding
def test_whoever_proposed_superseding_a_document_does_not_decide_it_and_the_refusal_says_so(dms):
    h = dms
    sp = space(h, "Policies")
    d = released(h, "Old handbook", sp)
    new = released(h, "New handbook", sp)
    h.move_record(M(h, "amara"), d, "retiring", {"obsolete_reason": "The new handbook replaces it", "replaced_by": link(new)})
    assert read(h, d)["proposed_by"] == "amara"
    item = h.db.items.get(item_for(h, open_run(h, "dms-document", d), "retire"))
    assert "proposed" in why_not(h, "amara", item)
    assert h.engine.eligibility(M(h, "rana"), item)[0]
    decide(h, d, "supersede", "rana", workflow="dms-document", step="retire")
    assert status(h, d) == "superseded"


def test_a_superseded_document_says_when_and_by_what_its_badge_is_muted_and_it_has_no_review_date(dms):
    from nova.web.server import App
    h = dms
    sp = space(h, "Policies")
    d = released(h, "Old handbook", sp)
    new = released(h, "New handbook", sp)
    assert read(h, d)["review_by"]   # in force: a review is due
    h.move_record(M(h, "amara"), d, "retiring", {"obsolete_reason": "Replaced", "replaced_by": link(new)})
    decide(h, d, "supersede", "rana", workflow="dms-document", step="retire")
    rec = read(h, d)
    today = h.engine.now().date().isoformat()
    assert rec["superseded_on"] == today and not rec.get("review_by")
    page = page_of(h, "rana", d)
    assert f"Superseded on {today}" in page and "New handbook" in page and f'href="/records/{new}"' in page
    assert "OBSOLETE" in page   # the mark that shows when it is printed
    assert App(h, dev=False)._state_tone("superseded", h.type_for(h.record_type("Document"), rec)) == "default"   # muted
    assert App(h, dev=False)._state_tone("released", h.type_for(h.record_type("Document"), rec)) == "success"
    live = page_of(h, "rana", new)
    assert "obsolete-note" not in live and 'class="obsolete-mark"' not in live


def test_a_superseded_document_is_downloaded_marked_obsolete_a_pdf_stamped_and_any_other_file_by_its_name(dms):
    from pypdf import PdfReader
    from nova.web.server import App
    h = dms
    sp = space(h, "Policies")
    pdf_doc = released(h, "Old handbook", sp)
    word = ref(doc(h, "sam", "Old form", sp, ("Form.docx", b"PK-not-a-real-zip"), keeper="sam"))
    h.move_record(M(h, "amara"), pdf_doc, "retiring", {"obsolete_reason": "Replaced"})
    decide(h, pdf_doc, "supersede", "rana", workflow="dms-document", step="retire")
    app = App(h, dev=False)

    def got(d: str):
        a = read(h, d)["file"]
        headers, data = app.get_file({"me": M(h, "rana")}, *d.split("/", 1), a["blob"])
        return headers["Content-Disposition"], data
    named, data = got(pdf_doc)
    assert "OBSOLETE" in named and "OBSOLETE" in (PdfReader(io.BytesIO(data)).pages[0].extract_text() or "")
    # a file that cannot be stamped is named OBSOLETE; a document in use is as it was
    in_use_name, in_use = got(word)
    assert "OBSOLETE" not in in_use_name and in_use == b"PK-not-a-real-zip"
    fake = h.mark_obsolete(pdf_doc, b"%PDF-1.4 not really a file", {"name": "Old.pdf", "contentType": "application/pdf"})
    assert fake[1]["name"] == "OBSOLETE - Old.pdf" and fake[0] == b"%PDF-1.4 not really a file"   # one it cannot stamp: its name says it


def test_the_readers_of_a_document_are_told_when_it_is_superseded(dms):
    h = dms
    sp = space(h, "Policies")
    d = released(h, "Eye wash", sp, trainees=["noor"])   # noor must read it
    before = len(list(notices_told(h, {"kind": "notice", "assignee": "noor"})))
    h.move_record(M(h, "amara"), d, "retiring", {"obsolete_reason": "Not used any more"})
    decide(h, d, "supersede", "rana", workflow="dms-document", step="retire")
    told = [n for n in notices_told(h, {"kind": "notice", "assignee": "noor"}) if "superseded" in (n.get("title") or "")]
    assert len(told) == 1 and "Eye wash" in told[0]["title"] and "do not follow it" in told[0]["title"]
    assert len(list(h.db.items.find({"kind": "notice", "assignee": "noor"}))) > before


def test_making_a_template_from_a_folder_leaves_out_a_superseded_document(dms):
    h = dms
    sp = space(h, "Policies")
    f = folder(h, "sam", "Volume", sp)
    keep = ref(doc(h, "sam", "Cover", f, ("Cover.pdf", real_pdf()), keeper="sam"))
    old = ref(doc(h, "sam", "Old annex", f, ("Annex.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "sam"), old, {"status": "review"})
    decide(h, old, "approve", "amara", workflow="dms-document")
    h.move_record(M(h, "amara"), old, "retiring", {"obsolete_reason": "Replaced"})
    decide(h, old, "supersede", "rana", workflow="dms-document", step="retire")
    assert status(h, old) == "superseded" and status(h, keep) == "draft"
    _run, got = from_folder(h, ref(f))
    assert got["documents"] == 1


# ------------------------------------------------------------------------------------------------ people's rules
def test_an_approval_is_reassigned_only_by_a_controller_or_whoever_holds_it(dms):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    item = approval(h, d)
    h.engine.claim(M(h, "amara"), item["id"])
    held = h.db.items.get(item["id"])
    assert not h.engine.may_reassign(M(h, "sam"), held) and not h.engine.may_reassign(M(h, "noor"), held)
    with pytest.raises(Denied, match="only a document controller moves"):
        h.engine.take_over(M(h, "sam"), item["id"], "I want someone else", to="rana")   # the author cannot move it off
    h.engine.take_over(M(h, "rana"), item["id"], "Dr Amara is away", to="liam")   # a controller can
    assert h.db.items.get(item["id"])["assignee"] == "liam"
    h.engine.take_over(M(h, "liam"), item["id"], "I cannot today", to="amara")   # and whoever holds it
    assert h.db.items.get(item["id"])["assignee"] == "amara"


def test_a_draft_is_edited_by_its_keeper_its_authors_and_a_controller_and_others_comment(dms):
    from nova.live import live_of
    h = dms
    sp = space(h, "Policies")
    d = ref(doc(h, "sam", "Sharps", sp, ("Sharps.pdf", real_pdf()), keeper="sam"))
    with pytest.raises(Denied) as no:
        h.update_record(M(h, "noor"), d, {"title": "Mine now"})
    assert "Only its owner, whoever has written it, whoever it was given to or a document controller edits" in str(no.value) and "comment" in str(no.value)
    assert read(h, d)["title"] == "Sharps"
    h.update_record(M(h, "sam"), d, {"title": "Sharps handling"})   # its keeper
    h.update_record(M(h, "rana"), d, {"title": "Sharps handling, 2026"})   # a controller
    live_of(h).comment(M(h, "noor"), d, "Use the new yellow bin")   # others comment
    # whoever made it and wrote it is an author, though it is kept by another
    mine = ref(doc(h, "noor", "Noor's form", sp, ("Form.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "noor"), mine, {"title": "Noor's form v2"})
    # a document in review is not edited by anyone, as before
    h.update_record(M(h, "sam"), d, {"status": "review"})
    with pytest.raises(Invalid):
        h.update_record(M(h, "sam"), d, {"title": "Too late"})


def test_the_keeper_starts_as_whoever_makes_the_document_so_its_author_discards_it_or_is_told_why_not(dms):
    from nova.web.server import App
    h = dms
    sp = space(h, "Policies")
    seed = App(h, dev=False)._seed_defaults(M(h, "sam"), h.record_type("Document"), None, None, {})
    assert seed["keeper"] == "sam"   # the new document's form starts with its maker as its keeper
    mine = ref(doc(h, "sam", "Rota", sp, keeper=seed["keeper"]))
    h.move_record(M(h, "sam"), mine, "discarded", {"discarded_because": "Not needed"})
    assert status(h, mine) == "discarded"
    theirs = ref(doc(h, "sam", "Cover", sp, keeper="rana"))   # an author who does not keep it is told why not
    with pytest.raises(Denied, match="only the owner or the Document controller group or the Workshop manager group may move it to discarded"):
        h.move_record(M(h, "sam"), theirs, "discarded", {"discarded_because": "Mine"})


# ------------------------------------------------------------------------------------------------ fixes after the review
def test_a_write_that_moves_a_draft_is_held_to_who_may_edit_it_and_a_plain_move_goes_through(dms):
    h = dms
    sp = space(h, "Policies")
    d = ref(doc(h, "sam", "Sharps", sp, ("Sharps.pdf", real_pdf()), keeper="sam"))
    with pytest.raises(Denied, match="is assigned to Sam Comeau"):   # its writing is with sam: nor is the move alone anyone else's
        h.update_record(M(h, "noor"), d, {"status": "review"})
    let_go(h, d)
    with pytest.raises(Denied, match="Only its owner"):   # noor writes documents but neither keeps nor wrote this one
        h.update_record(M(h, "noor"), d, {"status": "review", "title": "Rewritten by noor"})
    assert read(h, d)["title"] == "Sharps" and status(h, d) == "draft"
    h.update_record(M(h, "noor"), d, {"status": "review"})   # the move alone is not an edit
    assert status(h, d) == "review" and read(h, d)["title"] == "Sharps"


def test_an_agent_writing_outside_a_run_is_held_to_edit_by_and_a_workflow_s_own_write_is_not(dms):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", real_pdf()), keeper="sam"))
    rt, before = h.record_type("Document"), read(h, d)
    agent = {"id": "scribe-agent", "kind": "agent", "name": "Scribe agent", "status": "active", "roles": []}
    after = {**before, "title": "Rewritten"}
    with pytest.raises(Denied, match="Only its owner"):
        h._check_edit_by(agent, rt, d, before, after, None)   # a plain write by an agent
    h._check_edit_by(agent, rt, d, before, after, "a-run")    # a step of a workflow's run
    h._check_edit_by(NOVA, rt, d, before, after, None)        # Nova's own automation


def test_a_locked_record_moved_by_a_plain_write_takes_what_the_moves_code_writes_not_what_was_sent(dms):
    h = dms
    d = released(h, "Sharps", space(h, "Policies"))
    h.update_record(M(h, "sam"), d, {"status": "draft", "revision_reason": "Fix the bin colour",
                                     "change_summary": "Anything I like"})   # Revise, sent as a plain write
    assert status(h, d) == "draft"
    assert read(h, d)["change_summary"] == "Fix the bin colour"   # what dms.revise-writes says, not what was sent


def test_a_pdf_longer_than_the_stamping_cap_is_returned_whole_with_its_name_marked_and_never_half_stamped(dms, monkeypatch):
    from pypdf import PdfReader, PdfWriter
    from nova import filetext
    h = dms
    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(612, 792)
    b = io.BytesIO()
    w.write(b)
    three = b.getvalue()
    d = released(h, "Long handbook", space(h, "Policies"))
    h.move_record(M(h, "amara"), d, "retiring", {"obsolete_reason": "Replaced"})
    decide(h, d, "supersede", "rana", workflow="dms-document", step="retire")
    monkeypatch.setattr(filetext, "MAX_STAMPED", 2)
    assert filetext.stamp_pdf(three, "OBSOLETE") is None
    data, meta = h.mark_obsolete(d, three, {"name": "Long.pdf", "contentType": "application/pdf"})
    assert data == three and meta["name"] == "OBSOLETE - Long.pdf" and len(PdfReader(io.BytesIO(data)).pages) == 3
    monkeypatch.setattr(filetext, "MAX_STAMPED", 3)
    stamped = filetext.stamp_pdf(three, "OBSOLETE")
    assert stamped and len(PdfReader(io.BytesIO(stamped)).pages) == 3


def test_collabora_is_told_to_watermark_a_superseded_document_and_only_that(dms):
    from dmslib import opened
    h = dms
    sp = space(h, "Policies")
    w = opened(h, None)
    word = ref(doc(h, "sam", "Old form", sp, ("Form.docx", office("docx")), keeper="sam"))
    sam = M(h, "sam")

    def info(r: str) -> dict:
        a = read(h, r)["file"]
        sess = w.open(sam, r, "file", a["blob"])
        token, _ = w.issue(sam, sess["_id"], write=False, origin="")
        return w.check_file_info(sam, w.verify(token, sess["_id"]), sess)
    assert "WatermarkText" not in info(word)   # in use: as it was
    h.update_record(sam, word, {"status": "review"})
    decide(h, word, "approve", "amara", workflow="dms-document")
    h.move_record(M(h, "amara"), word, "retiring", {"obsolete_reason": "Replaced"})
    decide(h, word, "supersede", "rana", workflow="dms-document", step="retire")
    assert info(word)["WatermarkText"] == "OBSOLETE"


def test_a_returned_document_names_who_returned_it_and_a_superseded_one_tells_its_keeper_too(dms):
    h = dms
    sp = space(h, "Policies")
    d = ref(doc(h, "sam", "Sharps", sp, ("Sharps.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    item = approval(h, d)
    h.engine.claim(M(h, "amara"), item["id"])
    h.engine.decide(M(h, "amara"), item["id"], "return", "Say which bin")
    told = [n["title"] for n in notices_told(h, {"kind": "notice", "assignee": "sam"}) if "returned" in n["title"]]
    assert told and told[0].startswith(M(h, "amara")["name"] + " returned") and "amara returned" not in told[0]
    old = released(h, "Eye wash", sp, trainees=["noor"])
    h.move_record(M(h, "amara"), old, "retiring", {"obsolete_reason": "Not used any more"})
    decide(h, old, "supersede", "rana", workflow="dms-document", step="retire")
    for who in ("noor", "sam"):   # a reader, and the keeper
        assert [n for n in notices_told(h, {"kind": "notice", "assignee": who})
                if "do not follow it" in (n.get("title") or "") and "Eye wash" in n["title"]], who


def test_a_person_who_makes_a_document_is_its_keeper_by_any_route_and_what_a_workflow_or_agent_gives_is_kept(dms):
    h = dms
    sp = space(h, "Policies")
    mine = read(h, doc(h, "noor", "Noor's note", sp))   # no keeper said: the API, a tool or the form
    assert mine["keeper"] == "noor"
    given = read(h, doc(h, "noor", "For sam", sp, keeper="sam"))
    assert given["keeper"] == "sam"
    from_run = h.create_record(NOVA, "Document", {"title": "Made by a workflow", "owned_by": link(sp)})
    assert not from_run.get("keeper")   # Nova's own writes keep what the workflow gives


def test_a_draft_is_read_only_in_the_office_suite_for_someone_who_may_not_edit_it_and_their_save_leaves_nothing(dms):
    from dmslib import opened
    h = dms
    w = opened(h, None)
    sp = space(h, "Policies")
    d = ref(doc(h, "sam", "Form", sp, ("Form.docx", office("docx")), keeper="sam"))
    a = read(h, d)["file"]
    noor, sam = M(h, "noor"), M(h, "sam")
    sess = w.open(noor, d, "file", a["blob"])
    token, _ = w.issue(noor, sess["_id"], write=True, origin="")
    claims = w.verify(token, sess["_id"])
    info = w.check_file_info(noor, claims, sess)
    assert info["UserCanWrite"] is False and info["ReadOnly"] is True
    with pytest.raises(Denied, match="Only its owner"):
        w.put_file(noor, claims, w.db.get(sess["_id"]), {}, office("docx", "noor's rewrite"))
    after = w.db.get(sess["_id"])
    assert not after.get("working") and not after.get("editors")
    got = w.open(sam, d, "file", a["blob"])
    assert w.get_file(sam, got)[2] == h.db.get_file(a["blob"])[0]   # the keeper opens the file as stored
    page = page_of(h, "noor", d)
    assert "Edit document" not in page and "Only its owner" in page


def test_an_approval_is_never_stuck_with_one_who_is_away_a_policy_owner_moves_it_when_no_controller_is_left(dms):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    item = approval(h, d)
    owner = next(m for m in h.members("person") if h.is_policy_owner(m) and m["id"] != "rana")
    h.engine.claim(M(h, "rana"), item["id"])   # a controller has it (and manages members: she changes the others' roles)
    def strip(who: str) -> None:
        m = M(h, who)
        h.set_roles(M(h, "rana"), who, [r for r in m["roles"] if r != "document-controller"])
    strip(owner["id"])   # the policy owner is no controller
    held = h.db.items.get(item["id"])
    others = [m["id"] for m in h.members("person") if "document-controller" in m["roles"] and m["id"] not in ("rana", owner["id"])]
    assert others == ["liam"]   # another controller could still move it
    assert not h.engine.may_reassign(M(h, owner["id"]), held)   # so the policy owner does not
    for who in others:
        strip(who)   # none left but the one who has it
    assert h.engine.may_reassign(M(h, owner["id"]), h.db.items.get(item["id"]))   # not stuck
    h.engine.take_over(M(h, owner["id"]), item["id"], "Rana is away", to="queue")
    assert h.db.items.get(item["id"])["status"] == "open"


def test_dms_notify_tells_only_people_who_may_read_the_document_and_falls_back_when_nobody_is_left(dms, monkeypatch):
    """The test data of dms has no scopes, so who is out of reach is stood in for: ``Engine.may_be_given``, the question every
    notice asks, says no for the people named."""
    h = dms
    sp = space(h, "Policies")
    out = {"noor"}
    monkeypatch.setattr(h.engine, "may_be_given", lambda m, about: m["id"] not in out)
    old = released(h, "Eye wash", sp, trainees=["noor"])   # noor must read it; sam keeps it
    h.move_record(M(h, "amara"), old, "retiring", {"obsolete_reason": "Not used any more"})
    decide(h, old, "supersede", "rana", workflow="dms-document", step="retire")
    told = lambda who, doc_title: [n for n in notices_told(h, {"kind": "notice", "assignee": who})  # noqa: E731
                                   if "do not follow it" in (n.get("title") or "") and doc_title in n["title"]]
    assert not told("noor", "Eye wash") and len(told("sam", "Eye wash")) == 1
    run = h.db.runs.find_one({"workflow_id": "dms-document", "record": old, "status": "completed"},
                             sort=[("created_at", -1)]) or {}
    said = (h.engine.run(run["id"])["ctx"].get("tell-readers") or {}) if run else {}
    assert "noor" not in str(said).lower() and "Noor" not in str(said.get("summary", ""))
    # nobody who may read it is left among those it names: the escalation role's holders or the policy owners who can
    second = released(h, "Gloves", sp, trainees=["noor"])
    out.update({"sam", "noor"})
    h.move_record(M(h, "amara"), second, "retiring", {"obsolete_reason": "Replaced"})
    decide(h, second, "supersede", "rana", workflow="dms-document", step="retire")
    assert not told("noor", "Gloves") and not told("sam", "Gloves")


def test_opening_a_draft_in_the_office_suite_without_saving_makes_nobody_an_author_and_saving_does(dms):
    from dmslib import opened
    h = dms
    w = opened(h, None)
    d = ref(doc(h, "sam", "Form", space(h, "Policies"), ("Form.docx", office("docx")), keeper="sam"))
    a = read(h, d)["file"]
    rana, sam, noor = M(h, "rana"), M(h, "sam"), M(h, "noor")
    sess = w.open(rana, d, "file", a["blob"])   # a document controller opens it to edit, looks, and saves nothing
    token, _ = w.issue(rana, sess["_id"], write=True, origin="")
    assert w.check_file_info(rana, w.verify(token, sess["_id"]), sess)["UserCanWrite"] is True
    only = w.open(noor, d, "file", a["blob"])   # someone who may not edit it is given the read-only view, and no write token
    assert w.check_file_info(noor, w.verify(*[w.issue(noor, only["_id"], write=True, origin="")[0], only["_id"]]),
                             only)["UserCanWrite"] is False
    mine = w.open(sam, d, "file", a["blob"])
    stoken, _ = w.issue(sam, mine["_id"], write=True, origin="")
    claims = w.verify(stoken, mine["_id"])
    w.check_file_info(sam, claims, mine)
    code, _, _ = w.put_file(sam, claims, w.db.get(mine["_id"]), {"x-cool-wopi-isexitsave": "true"},
                            office("docx", "sam's words"))
    assert code == 200 and read(h, d)["file"]["blob"] != a["blob"]
    assert "rana" not in (w.db.get(mine["_id"]).get("joined") or [])
    assert h.revision_authors(d) == {"sam"}
    h.update_record(sam, d, {"status": "review"})
    assert h.engine.eligibility(rana, approval(h, d))[0]   # looked, saved nothing: still allowed to approve
    assert not h.engine.eligibility(sam, approval(h, d))[0]   # saved: an author, who does not approve it


# ------------------------------------------------------------------------------------------------ the walk's other findings
def test_revising_or_returning_asks_who_writes_the_revision_among_the_document_authors_and_the_pick_gets_the_task(dms):
    """B1 part 3: work goes to a named person picked in the dialog of the move into draft, the role only limits who."""
    h = dms
    d = released(h, "Spills", space(h, "Policies"))
    need = next(n for n in h.move_assignments(d, "draft", M(h, "rana")) if n["key"] == "dms-document/revise")
    assert need["role"] == "document-author"
    assert need["default"] == "rana"   # the person taking the move, who holds the role, is offered first
    taken = next(n for n in h.move_assignments(d, "draft", M(h, "amara")) if n["key"] == "dms-document/revise")
    assert taken["default"] == ("amara" if "document-author" in M(h, "amara")["roles"] else "sam")   # else the document's keeper
    from nova.web.server import App
    dialog = App(h, dev=True)._assign_selects([need], {}, uid="t")
    assert '<option value="rana" selected>' in dialog and dialog.count(" selected>") == 1
    authors = {m["id"] for m in h.active_holders("document-author") if m["kind"] == "person"}
    assert {m["id"] for m in need["people"]} == authors and "noor" in authors
    with pytest.raises(Invalid, match="choose who does"):   # required in the page's dialog
        h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The kit changed"}, assign={}, assign_required=True)
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The kit changed"},
                  assign={"dms-document/revise": "noor"}, assign_required=True)
    assert h.db.items.get(item_for(h, open_run(h, "dms-document", d), "revise"))["assignee"] == "noor"
    h.move_record(M(h, "noor"), d, "review", {"change_summary": "New kit"})   # the one it was given to sends it
    item = approval(h, d)
    h.engine.claim(M(h, "amara"), item["id"])
    h.engine.decide(M(h, "amara"), item["id"], "return", "Name the kit", assign={"dms-document/revise": "sam"})
    assert h.db.items.get(item_for(h, open_run(h, "dms-document", d), "revise"))["assignee"] == "sam"   # a return asks too


def test_the_writer_picked_in_the_dialog_edits_the_revision_while_it_is_theirs_and_no_other_author_does(dms):
    """NEW1: a document author who only holds the revise work (not its keeper, a controller, or one who wrote it so far) is
    refused every edit, so picking anyone but the keeper led nowhere. ``edit_by.work`` names the revise step: whoever its open
    work was given to edits the draft, and only while it is theirs."""
    h = dms
    d = released(h, "Spills", space(h, "Policies"))
    h.set_roles(M(h, "rana"), "liam", [*(r for r in M(h, "liam")["roles"] if r != "document-controller"), "document-author"])   # another author, no controller, given nothing
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The kit changed"},
                  assign={"dms-document/revise": "noor"}, assign_required=True)
    rt = h.record_type("Document")
    assert h.edit_by_refusal(M(h, "noor"), rt, d, read(h, d)) is None                  # the one it was given to
    h.update_record(M(h, "noor"), d, {"title": "Spills (kit)"})
    assert read(h, d)["title"] == "Spills (kit)"
    why = h.edit_by_refusal(M(h, "liam"), rt, d, read(h, d))                          # nobody else widens
    assert why and "whoever it was given to" in why
    with pytest.raises(Denied, match="Only its owner"):
        h.update_record(M(h, "liam"), d, {"title": "Liam's words"})
    h.move_record(M(h, "noor"), d, "review", {"change_summary": "New kit"})           # sent: no longer theirs to edit
    assert status(h, d) == "review"


def test_revised_by_and_proposed_by_are_a_workflow_s_fields_the_edit_form_never_offers_in_a_kind_of_document(dms):
    """S1: a kind with moves of its own does not stamp them, so Document says by = workflow itself (an overlay's form offered them)."""
    from nova import schema
    rt = dms.record_type("Document")
    assert rt.field("revised_by")["by"] == "workflow" == rt.field("proposed_by")["by"]
    typed = {f["name"] for f in schema.form_fields(rt)}
    assert "revised_by" not in typed and "proposed_by" not in typed and "title" in typed


def test_a_package_s_return_needs_its_reason_as_a_document_s_does(dms):
    """S4: the package's return writes returned_because, so it says why."""
    wf = dms.workflow("dms-package")[0]
    assert wf.step("approve").say_why == ["return"] == dms.workflow("dms-document")[0].step("approve").say_why


def test_send_for_review_is_not_offered_to_a_document_with_no_file_and_the_page_says_why(dms):
    """S5 (docs/dms.md: the page lists it with the reason instead of offering it)."""
    h = dms
    sp = space(h, "Policies")
    bare = ref(doc(h, "sam", "Rota", sp))
    page = page_of(h, "sam", bare)
    assert "Send for review…" not in page.replace("<li><b>Send for review</b>", "")   # no button of it
    assert "it has no file yet" in page
    filed = ref(doc(h, "sam", "Rota 2", sp, ("Rota.pdf", real_pdf())))
    assert "Send for review…" in page_of(h, "sam", filed)


def test_a_document_just_made_gives_its_maker_the_task_with_no_dialog(dms):
    """default_to: no move picks anyone for a record that is made, so the task goes to its keeper, the maker."""
    h = dms
    d = ref(doc(h, "sam", "Rota", space(h, "Policies"), ("Rota.pdf", real_pdf())))
    assert read(h, d)["keeper"] == "sam"
    assert h.db.items.get(item_for(h, open_run(h, "dms-document", d), "revise"))["assignee"] == "sam"


def test_the_picker_of_replaced_by_does_not_offer_the_document_itself(dms):
    from nova.web.server import App
    h = dms
    sp = space(h, "Policies")
    old, new = ref(doc(h, "sam", "Old rota", sp)), ref(doc(h, "sam", "New rota", sp))
    html = App(h, dev=True)._input(h.record_type("Document").field("replaced_by"), read(h, old), M(h, "sam"))
    assert new.split("/", 1)[1] in html and old.split("/", 1)[1] not in html


def test_default_to_is_for_a_step_given_to_a_role_and_names_a_member_or_the_mover(dms):
    import json
    from nova import workflows
    wf, _ = dms.workflow("dms-document")
    assert wf.step("revise").default_to == ["mover", "{{record.revised_by}}", "{{record.keeper}}"]
    from pathlib import Path
    src = json.loads((Path(__file__).parent.parent / "modules/dms/workflows/dms-document.json").read_text())
    work = src["state"][0]["work"][0]
    for bad, says in (({**work, "assign_to": "{{record.keeper}}"}, "no assign_to"), ({**work, "default_to": "keeper"}, "placeholder")):
        with pytest.raises(Exception) as e:
            workflows.parse(json.dumps({**src, "state": [{**src["state"][0], "work": [bad]}, *src["state"][1:]]}))
        assert says in " ".join([str(e.value), *getattr(e.value, "problems", [])])


def test_a_return_does_not_make_the_run_s_starter_an_author_so_the_resent_revision_can_be_approved(dms):
    """liam made the document (his run); rana revises and sends it; liam returns it with a reason: the return's write of
    the reason is no one's words, so liam is no author of the revision and may approve it when rana sends it again."""
    h = dms
    d = ref(doc(h, "liam", "Hand wash", space(h, "Policies"), ("Wash.pdf", real_pdf()), keeper="liam"))
    h.update_record(M(h, "liam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The soap changed"})
    h.update_record(M(h, "rana"), d, {"file": words_file(h, M(h, "rana"), "Use the new soap.")})
    h.move_record(M(h, "rana"), d, "review", {"change_summary": "New soap"})
    item = approval(h, d)
    h.engine.claim(M(h, "liam"), item["id"])
    h.engine.decide(M(h, "liam"), item["id"], "return", "Name the soap", assign={"dms-document/revise": "rana"})
    assert read(h, d)["returned_because"] == "Name the soap"
    h.move_record(M(h, "rana"), d, "review", {"change_summary": "Soap named"})
    assert h.revision_authors(d) == {"rana"}
    item = approval(h, d)
    assert h.engine.eligibility(M(h, "liam"), item)[0] and not h.engine.eligibility(M(h, "rana"), item)[0]


def _return_default(h, d: str, who: str):
    """Who the dialog of ``who``'s return of document ``d`` offers first for the revise task."""
    run = open_run(h, "dms-document", d)
    need = h.engine.assignments_needed(run, h.workflow("dms-document")[0].step("approve"), "return", M(h, who))
    return next(n for n in need if n["key"] == "dms-document/revise")["default"]


def test_a_return_offers_whoever_opened_the_revision_and_a_first_draft_s_maker_not_the_controller_returning_it(dms):
    h = dms
    d = released(h, "Hand wash", space(h, "Policies"))
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The soap changed"})   # rana opens the revision
    h.move_record(M(h, "rana"), d, "review", {"change_summary": "New soap"})
    assert _return_default(h, d, "liam") == "rana"   # liam is an author too, but a decision judges: the reviser it goes back to
    first = ref(doc(h, "sam", "Rota", space(h, "Policies"), ("Rota.pdf", real_pdf())))
    h.update_record(M(h, "sam"), first, {"status": "review"})
    assert _return_default(h, first, "rana") == "sam"   # a first draft goes back to its maker (its keeper)


def test_a_revision_a_periodic_review_asks_for_after_an_earlier_revise_goes_to_the_keeper_not_the_earlier_reviser(dms):
    from datetime import datetime, timedelta
    h = dms
    d = released(h, "Sharps", space(h, "Policies"))   # keeper sam
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "Gloves"})
    h.move_record(M(h, "rana"), d, "review", {"change_summary": "Gloves"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["revised_by"] == "rana"
    rec = {k: v for k, v in read(h, d).items() if k != "meta"}
    today = h.engine.now().date()
    h.records.update("Document", d.split("/", 1)[1], {**rec, "review_by": (today - timedelta(days=2)).isoformat()})
    h.engine.tick(datetime.fromisoformat((today - timedelta(days=1)).isoformat()) + timedelta(days=2, hours=8))
    i = item_for(h, open_run(h, "dms-periodic-review", d), "review")
    h.engine.claim(M(h, "sam"), i)
    h.engine.decide(M(h, "sam"), i, "revise", "Again")
    assert read(h, d)["status"] == "draft" and not read(h, d).get("revised_by")   # nobody by hand opened this one
    assert h.db.items.get(item_for(h, open_run(h, "dms-document", d), "revise"))["assignee"] == "sam"


# ------------------------------------------------------------------------------------------------ refusals in plain words (walk 3)
def test_a_refusal_names_the_state_by_its_label_never_by_its_id(dms):
    """Walk 3 S1: ``a document that is review is not edited`` said the stored id. Every refusal that puts a state into words
    says its label, as the page does. Undo: put ``st`` back in ``Hub._not_edited_words`` (or ``old.state_label(st)`` in the
    kind-change refusal, ``rt.state_label(...)`` in the move refusals of ``update_record``)."""
    h = dms
    sp = space(h, "Policies")
    d = ref(doc(h, "sam", "Sharps", sp, ("Sharps.pdf", real_pdf()), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    rt = h.record_type("Document")
    assert rt.state_label("review") == "In review"   # the id and its label differ: the refusal must use the label
    with pytest.raises(Invalid) as edit:
        h.update_record(M(h, "sam"), d, {"title": "Too late"})
    assert "that is in review is not edited." in str(edit.value)
    assert "that is review" not in str(edit.value)
    assert "that is in review is not edited." in h.edit_lock_refusal(M(h, "sam"), rt, read(h, d))
    with pytest.raises(Invalid) as moved:   # a move the type does not have, by an edit
        h.update_record(M(h, "sam"), d, {"status": "discarded"})
    assert "'review'" not in str(moved.value) and "'discarded'" not in str(moved.value)
    assert "in review" in str(moved.value) or "is not edited" in str(moved.value)


def test_a_move_refused_for_its_check_reads_without_a_chain_of_colons(dms):
    """Walk 3: Send for review on a document with no file read ``Send for review: to move a document to in review: it has no
    file yet: write or attach ...``. The list of what may not be done, the dialog and the strip already name the move, so
    they say only what does not hold, in one sentence or two; a write that is refused says what it was doing, once.
    Undo: give move_options (or edge_move_refusals) ``bare=False`` again, or put the colon back in the check's message."""
    h = dms
    sp = space(h, "Policies")
    bare = ref(doc(h, "sam", "Rota", sp))
    sam = M(h, "sam")
    rt = h.record_type("Document")
    why = next(o["why"] for o in h.move_options(sam, rt, bare, read(h, bare)) if o["t"]["to"] == "review")
    assert why == "it has no file yet. Write or attach the document's file before sending it for review"
    assert why.count(":") == 0 and not why.startswith("to move")
    page = page_of(h, "sam", bare)
    # the strip says it once, and the list of what may not be done says it with the move named once too
    assert re.search(r"Send for review: it has no file yet\. Write or attach the document(&#x27;|&#39;|')s file before sending "
                     r"it for review\.", page)
    assert "to move a controlled document" not in page and "to move a document" not in page
    with pytest.raises(Invalid) as no:   # a write that is refused says what it was doing, once: one colon
        h.update_record(sam, bare, {"status": "review"})
    assert str(no.value) == ("to move a controlled document to in review: it has no file yet. Write or attach the document's file "
                             "before sending it for review")
