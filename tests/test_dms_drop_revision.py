"""A revision opened by mistake is dropped (#411; core 1.125, a lifecycle's ``drop_revision``; dms 95): the released revision is the document
again, file, dates and approval as they were, the draft stays on record, the next revision has the number this one had, and what the
draft had started ends. Discard draft is offered only on a document that was never released. Everything is invented."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

import test_doable_everyday as chat
from conftest import M, give_workflow_to, item_for, private, tree_org
from dmstree import decide, doc, folder, in_force, pdf, read, ref, space, status
from nova import acting, clock, schema
from nova.hub import Conflict, Denied, Invalid
from test_delete_pages import post
from test_module_workflows import open_run
from test_web import call, server, token  # noqa: F401 - server is a fixture

WHY = "Opened the wrong document"
MEANING = "I approve this document for use"
NOTES = ("meta", "revise_asked", "review_asked")   # what is not compared: the record's own meta, and the notes a drop clears


@pytest.fixture
def dms(hub):
    tree_org(hub)
    h = hub
    h.set_roles(M(h, "rana"), "liam", [*M(h, "liam")["roles"], "document-author"])   # writes documents, keeps none of these
    return h


def released(h, title="Sharps", kind="Document", **more) -> str:
    """A document sam keeps, approved by amara: in force as revision 1."""
    sam = M(h, "sam")
    d = ref(h.create_record(sam, kind, {"title": title, "owned_by": {"reference": ref(space(h, f"{title} policies"))}, "keeper": "sam",
                                        "file": h.add_file(sam, "Document", pdf("one"), "One.pdf", "application/pdf"), **more}))
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert (status(h, d), read(h, d)["revision"]) == ("released", 1)
    return d


def revised(h, d: str) -> dict:
    """The document opened for revision and written on: another title and file. Its draft."""
    sam = M(h, "sam")
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Gloves"})
    h.update_record(sam, d, {"title": "Sharps and gloves", "change_summary": "Gloves are required", "trainees": ["noor"],
                             "file": h.add_file(sam, "Document", pdf("two"), "Two.pdf", "application/pdf")})
    rec = read(h, d)
    assert (rec["status"], rec["revision"]) == ("draft", 2)
    return rec


def said(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k not in NOTES and v not in (None, "", [], {}, False)}


def runs(h, d: str, wid: str = "dms-document") -> list[dict]:
    return list(h.db.runs.find({"record": d, "workflow_id": wid}, sort="n"))


def menu(page: str) -> str:
    """The end of a record page's "…" menu: what sets the record aside or drops its revision."""
    return page.split("class=menu-end", 1)[1].split("</details>", 1)[0]


def offered(h, who: str, d: str) -> set[str]:
    return {m["to"] for m in h.transition_screen(M(h, who), d)["may"]}


# ------------------------------------------------------------------------------------------------------------- discarding
def test_discard_draft_is_not_offered_on_a_document_that_was_released_and_is_refused_if_posted(dms, server):
    h = dms
    d = released(h)
    revised(h, d)
    first = ref(doc(h, "sam", "Rota", space(h, "Rotas"), ("Rota.pdf", pdf("rota")), keeper="sam"))
    assert "discarded" in offered(h, "sam", first) and "discarded" not in offered(h, "sam", d)
    assert "released once" in next(m["why"] for m in h.transition_screen(M(h, "sam"), d)["may_not"] if m["to"] == "discarded")
    code, page = call(server, "GET", f"/records/{first}", token(h, "sam"))
    assert code == 200 and "Discard draft…</a>" in menu(page) and "Drop this revision" not in page
    code, page = call(server, "GET", f"/records/{d}", token(h, "sam"))
    assert "Discard draft…</a>" not in page
    assert f'<a class="btn danger-subtle" href="/records/{d}/drop-revision" data-modal>Drop this revision…</a>' in menu(page)
    # Delete says why before anyone types a reason
    code, page = call(server, "GET", f"/records/{d}/delete", token(h, "sam"))
    assert "released once" in page and "<textarea" not in page
    # posted all the same, and written as a plain change: refused, and still a draft
    code, page = post(server, f"/records/{d}/move", token(h, "sam"), {"to": "discarded", "discarded_because": "Oops", "_screen": "1"})
    assert code == 403 and "released once" in page
    with pytest.raises(Invalid, match="released once"):
        h.update_record(M(h, "sam"), d, {"status": "discarded", "discarded_because": "Oops"})
    assert status(h, d) == "draft"


# -------------------------------------------------------------------------------------------------------------- dropping
def test_dropping_a_revision_puts_the_one_in_force_back_with_its_file_and_its_approval(dms, frozen_clock, monkeypatch):
    h = dms
    d = released(h)
    was = read(h, d)
    draft = revised(h, d)
    last = h.record_version(d)
    monkeypatch.setattr(clock, "real", lambda: frozen_clock + timedelta(days=3))
    got = h.drop_revision(M(h, "sam"), d, WHY)
    now = read(h, d)
    assert said(now) == said(was) and got["status"] == "released"
    assert now["file"]["blob"] == was["file"]["blob"] != draft["file"]["blob"] and now["effective"] == was["effective"]
    # its approval covers what it says now, as it did
    signed = [s for s in h.signatures(M(h, "sam"), d) if s["meaning"] == MEANING]
    assert [(s["by"], s["valid"], s["current"]) for s in signed] == [("amara", True, True)]
    assert h.in_use_version(M(h, "sam"), d) is None   # nothing else is in use
    # nothing is deleted: the draft is a version, and who dropped it and why is on the version after it and on the track
    kept = h.db.record_versions.get(f"{d}@{last}")
    assert kept["data"]["title"] == "Sharps and gloves" and kept["data"]["file"]["blob"] == draft["file"]["blob"]
    after = h.db.record_versions.get(f"{d}@{last + 1}")
    assert (after["actor"], after["comment"]) == ("sam", f"Revision dropped: {WHY}") and h.record_version(d) == last + 1
    ev = h.db.events.find_one({"subject": d, "action": "record.transitioned", "data.dropped": {"$ne": None}})
    assert (ev["data"]["from"], ev["data"]["to"], ev["data"]["dropped"]["why"], ev["data"]["dropped"]["version"]) == (
        "draft", "released", WHY, last)
    # the page's history says it in its words, not in those of the package's release
    moves = [m for st in h.record_journey(M(h, "sam"), d)["stages"] for m in st["moves"]]
    back = [m for m in moves if m["how"] == "hand"][-1]
    assert (back["label"], back["to"], back["comment"]) == ("Drop this revision", "released", f"Revision dropped: {WHY}")
    assert "Release with its package" not in [m["label"] for m in moves]


def test_the_revision_after_a_dropped_one_takes_its_number_and_is_released(dms):
    h = dms
    d = released(h)
    revised(h, d)
    h.drop_revision(M(h, "sam"), d, WHY)
    rec = revised(h, d)   # opened again, on purpose: revision 2, given to someone, sent and approved as any is
    assert rec["revision"] == 2 and rec["revised_by"] == "sam"
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    rec = read(h, d)
    assert (rec["status"], rec["revision"], rec["title"]) == ("released", 2, "Sharps and gloves")
    assert [r["number"] for r in h.revisions(M(h, "sam"), d)] == [2, 1]   # the dropped one is no revision of its own


def test_the_draft_s_work_ends_and_the_document_is_walked_as_released_again(dms):
    h = dms
    d = released(h)
    revised(h, d)
    writing = open_run(h, "dms-document", d)
    item = item_for(h, writing, "revise")
    h.drop_revision(M(h, "sam"), d, WHY)
    assert h.db.runs.get(writing["id"])["status"] == "cancelled" and h.db.items.get(item)["status"] == "cancelled"
    here = open_run(h, "dms-document", d)
    assert here["id"] != writing["id"] and here["ctx"]["run"]["start_state"] == "released"
    assert not h.db.items.find_one({"run_id": here["id"], "status": "open"})   # in force: nobody has work on it
    assert not h.db.events.find_one({"action": {"$in": ["trigger.failed", "run.stuck", "step.failed"]}})


def test_only_its_owner_or_a_controller_drops_a_revision_and_says_why(dms):
    h = dms
    d = released(h)
    with pytest.raises(Invalid, match="no revision to drop"):   # in force: nothing is open
        h.drop_revision(M(h, "sam"), d, WHY)
    revised(h, d)
    with pytest.raises(Denied, match="only the owner or the Document controller group may drop"):
        h.drop_revision(M(h, "liam"), d, WHY)
    with acting.acting_for(h, M(h, "sam"), "desk-model") as model, pytest.raises(Denied, match="only a person"):
        h.drop_revision(model, d, WHY)
    with pytest.raises(Invalid, match="Say why"):
        h.drop_revision(M(h, "sam"), d, "  ")
    assert status(h, d) == "draft"
    first = ref(doc(h, "sam", "Rota", space(h, "Rotas"), ("Rota.pdf", pdf("rota")), keeper="sam"))
    with pytest.raises(Invalid, match="no revision to drop"):   # a first draft has none: it is discarded
        h.drop_revision(M(h, "sam"), first, WHY)
    h.update_record(M(h, "sam"), d, {"status": "review"})
    with pytest.raises(Invalid, match="no revision to drop"):   # in review: it is returned first
        h.drop_revision(M(h, "amara"), d, WHY)
    decide(h, d, "return", "amara", note="Not this one", workflow="dms-document")
    h.drop_revision(M(h, "amara"), d, WHY)
    assert (status(h, d), read(h, d)["revision"]) == ("released", 1)


def test_the_page_asks_why_and_drops_it_and_what_someone_wrote_meanwhile_is_not_dropped_unseen(dms, server):
    h = dms
    d = released(h)
    revised(h, d)
    sam, liam = token(h, "sam"), token(h, "liam")
    code, page = call(server, "GET", f"/records/{d}", liam)
    assert "/drop-revision" not in page
    code, page = call(server, "GET", f"/records/{d}/not-allowed", liam)
    assert re.search(r"Drop this revision</b>: only the owner or the [^<]* may drop a revision", page)
    code, page = call(server, "GET", f"/records/{d}/drop-revision", liam)
    assert "Only the owner" in page and "<textarea" not in page
    code, page = call(server, "GET", f"/records/{d}/drop-revision", sam)
    assert code == 200 and "released again as revision 1 says it" in page and 'name="reason"' in page
    seen = re.search(r'name="_version" value="(\d+)"', page).group(1)
    h.update_record(M(h, "amara"), d, {"change_summary": "And boots"})
    code, page = post(server, f"/records/{d}/drop-revision", sam, {"_version": seen, "reason": WHY})
    assert code == 409 and "Nothing was dropped" in page and WHY in page and status(h, d) == "draft"
    with pytest.raises(Conflict):
        h.drop_revision(M(h, "sam"), d, WHY, expected_version=seen)
    assert post(server, f"/records/{d}/drop-revision", liam, {"reason": WHY})[0] == 403
    assert post(server, f"/records/{d}/drop-revision", sam, {"reason": WHY}) == (303, f"/records/{d}")
    assert status(h, d) == "released"
    code, page = call(server, "GET", f"/records/{d}", sam)
    assert "/drop-revision" not in page and "Revision 2" not in page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


def test_a_document_moved_while_it_was_revised_stays_where_it_was_moved_to(dms):
    h = dms
    d = released(h)
    home = read(h, d)["owned_by"]
    revised(h, d)
    there = ref(folder(h, "sam", "Archive", schema.ref_of(home)))
    h.place(M(h, "sam"), d, there)
    h.drop_revision(M(h, "sam"), d, WHY)
    rec = read(h, d)
    assert schema.ref_of(rec["owned_by"]) == schema.ref_of(rec["parent"]) == there and rec["title"] == "Sharps"
    assert [s["current"] for s in h.signatures(M(h, "sam"), d) if s["meaning"] == MEANING] == [True]


def test_a_revision_its_review_asked_for_goes_back_to_what_was_approved_and_a_review_still_due_asks_again(dms, monkeypatch):
    """The workflow opens this one: it writes the next number and empties the dates before it moves the document, so the last version
    that says released is not the one that was approved."""
    h = dms
    d = released(h)
    was = read(h, d)
    due = datetime.fromisoformat(was["review_by"]) + timedelta(days=1, hours=8)   # (the organization's wall clock)
    monkeypatch.setattr(clock, "real", lambda: due.replace(tzinfo=h.engine.zone()).astimezone(timezone.utc))
    h.engine.tick(due)
    i = item_for(h, open_run(h, "dms-periodic-review", d), "review")
    h.engine.claim(M(h, "sam"), i)
    h.engine.decide(M(h, "sam"), i, "revise", "The bins changed colour")
    assert (status(h, d), read(h, d)["revision"]) == ("draft", 2)
    h.drop_revision(M(h, "sam"), d, WHY)
    assert (status(h, d), read(h, d)["revision"]) == ("released", 1) and said(read(h, d)) == said(was)
    assert [s["current"] for s in h.signatures(M(h, "sam"), d) if s["meaning"] == MEANING] == [True]
    assert status(h, d) == "released" and not runs(h, d, "dms-periodic-review")[-1]["status"] == "running"
    monkeypatch.setattr(clock, "real", lambda: (due + timedelta(days=1)).replace(tzinfo=h.engine.zone()).astimezone(timezone.utc))
    h.engine.tick(due + timedelta(days=1))
    assert status(h, d) == "released" and open_run(h, "dms-periodic-review", d)   # its owner is asked again


# ------------------------------------------------------------------------------------------- what the draft had started
def test_training_and_page_watches_the_draft_had_started_are_closed_and_those_of_the_revision_in_force_are_not(dms):
    h = dms
    d = released(h, trainees=["noor"])
    watch = lambda name: ref(h.create_record(M(h, "sam"), "WatchedPage", {   # noqa: E731
        "title": name, "address": "https://standards.example/page", "watcher": "sam", "about": {"reference": d}}))
    before = watch("Followed before")
    revised(h, d)
    since = watch("Followed by the draft")
    ask = lambda n: ref(h.create_record({"id": "hub", "kind": "automation", "name": "Nova"}, "TrainingRecord", {   # noqa: E731
        "document": d, "revision": n, "trainee": "liam", "status": "assigned", "due_on": "2099-01-01"}))
    asked = ask(2)   # as an approval that failed after it had asked leaves one
    h.drop_revision(M(h, "sam"), d, WHY)
    (closing,) = runs(h, d, "dms-revision-dropped")
    assert closing["status"] == "completed"
    assert closing["ctx"]["close"]["summary"] == "Withdrew 1 training record and paused 1 page watch."
    rec = read(h, asked)
    assert rec["status"] == "withdrawn" and WHY in rec["withdrawn_because"]
    (mine,) = [r for r in h.records.search("TrainingRecord", limit=None) if r["trainee"] == "noor"]
    assert (mine["revision"], mine["status"]) == (1, "assigned")   # still to be read: the revision in force
    assert read(h, since)["paused"] is True and not read(h, before).get("paused")
    assert h.record_history(M(h, "sam"), since)[0]["comment"] == f"Paused: the revision it was for was dropped: {WHY}"


RECIPE = {"id": "Recipe", "extends": "Document", "owner": ["Space", "DocumentFolder"], "key": "RCP", "label": "Recipe",
          "plural": "Recipes", "field": [{"name": "parent", "target": ["DocumentFolder"]}],
          "link": [{"rel": "goes-with", "label": "Goes with", "to": ["Document"], "many": True}]}


def _work(wid: str, title: str, **trigger) -> dict:
    return {"id": wid, "title": title, "record": "Document", **({"trigger": trigger} if trigger else {}),
            "start": {"to": "checking"},
            "state": [{"id": "checking", "label": "Being checked", "work": [
                {"id": "check", "title": title, "kind": "task",
                 "fields": [{"name": "seen", "type": "boolean"}]}]}, {"id": "checked", "label": "Checked", "terminal": True}],
            "edge": [{"id": "done", "label": "Checked", "from": "checking", "to": "checked"}]}


def test_links_made_by_hand_and_work_for_a_draft_alone_go_with_the_draft(dms):
    """On a kind of document an organization made: it is dropped as any document is."""
    h = dms
    in_force(h, RECIPE)
    for wf in (_work("check-draft", "Check the draft", where="record.status == 'draft'", where_says="Only a draft is checked"),
               _work("check-shelf", "Check the shelf copy")):
        h.approve_workflow(M(h, "amara"), wf["id"], h.propose_workflow(M(h, "rana"), json.dumps(wf), "checks")["version"])
        give_workflow_to(h, wf["id"], "document-author")
    sam, rana = M(h, "sam"), M(h, "rana")
    others = [ref(doc(h, "sam", t, space(h, t), (f"{t}.pdf", pdf(t)), keeper="sam")) for t in ("Labels", "Allergens", "Storage")]
    d = released(h, kind="Recipe")
    links = lambda: {x["to_ref"] for x in h.db.links.find({"from_ref": d, "rel": "goes-with"})}   # noqa: E731
    h.update_record(sam, d, {"status": "draft", "revision_reason": "More salt"})
    h.link(sam, d, "goes-with", others[0])
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["revision"] == 2 and links() == {others[0]}   # in force, with one link
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Less salt"})
    h.unlink(sam, d, "goes-with", others[0])
    h.link(sam, d, "goes-with", others[1])
    h.link(sam, d, "goes-with", others[2])
    h.unlink(sam, d, "goes-with", others[2])
    draft_work, shelf = (h.engine.start(rana, wid, record=d)["id"] for wid in ("check-draft", "check-shelf"))
    h.drop_revision(sam, d, WHY)
    assert links() == {others[0]} and read(h, d)["revision"] == 2
    assert [e["data"]["from"] for e in h.db.events.find({"subject": others[1], "action": "record.unlinked"})] == [d]   # its page says so too
    assert (h.db.runs.get(draft_work)["status"], h.db.runs.get(shelf)["status"]) == ("cancelled", "running")


# --------------------------------------------------------------------------------------------------- the lifecycle key
def _problems(drop) -> str:
    doc = {"id": "Sheet", "extends": "Record", "key": "SHT", "label": "Sheet", "scheme": "sheets", "field": [
        {"name": "status", "type": "choice", "choices": ["draft", "issued", "gone"]}, {"name": "owner", "type": "member"},
        {"name": "asked", "type": "boolean", "by": "workflow", "note": True}, {"name": "text", "type": "text"}],
        "lifecycle": {"field": "status", "initial": "draft", "in_use": "issued", "drop_revision": drop, "transition": [
            {"from": ["draft"], "to": "issued"}, {"from": ["issued"], "to": "draft"}, {"from": ["issued"], "to": "gone"}]}}
    try:
        return schema.parse(json.dumps(doc)).lifecycle["drop_revision"]
    except schema.DefinitionError as exc:
        return "; ".join(exc.problems)


def test_the_drop_revision_key_is_checked():
    assert _problems(None) is None
    assert _problems({"from": ["draft"]}) == {"from": ["draft"], "label": "Drop this revision", "clear": [], "only_by": None}
    good = {"from": ["draft"], "label": "Drop it", "only_by": {"fields": ["owner"]}, "clear": ["asked"]}
    assert _problems(good) == {**good, "only_by": {"fields": ["owner"], "roles": []}}
    for bad, want in (({}, "an object of when"), ({"from": ["draft"], "who": 1}, "an object of when"),
                      ({"from": ["gone"]}, "'gone' is not a state with a way back"), ({"from": ["issued"]}, "'issued' is not a state"),
                      ({"from": ["draft"], "only_by": {"fields": ["text"]}}, "drop_revision: only_by"),
                      ({"from": ["draft"], "clear": ["text"]}, "'text' is not a field of it that is a note")):
        assert want in _problems(bad), (bad, _problems(bad))


def test_a_revision_is_dropped_on_the_page(dms):
    hub = dms
    d = released(hub)
    assert "has no revision" in chat.refused(chat.do(hub, "sam", "record.drop_revision", d, "remove_it"), "denied")
    revised(hub, d)
    assert "record.drop_revision" in chat.offered(hub, "sam", d)
    out = chat.ok(chat.do(hub, "sam", "record.drop_revision", d, "remove_it"))
    assert out["done"] is False and out["link"] == f"/records/{d}/drop-revision" and read(hub, d)["status"] == "draft"
    with acting.acting_for(hub, M(hub, "sam"), "desk-model") as me, pytest.raises(Denied, match="only a person drops"):
        hub.drop_revision(me, d, "x")
    private(hub, d, ["sam"])
    assert chat.do(hub, "liam", "record.drop_revision", d, "remove_it")["isError"]


def test_a_draft_says_when_it_is_released_with_its_package(dms):
    h = dms
    d = released(h)
    revised(h, d)
    new = ref(h.create_record(M(h, "sam"), "Document", {"title": "New one", "owned_by": {"reference": ref(space(h, "Other"))}, "keeper": "sam"}))
    for draft in (d, new):   # one whose step would let it go on, and one with nothing attached
        said = [m["why"] for m in h.transition_screen(M(h, "sam"), draft)["may_not"] if m["label"] == "Release with its package"]
        assert said == ["Nova makes this move: when the package that holds it is released"]
