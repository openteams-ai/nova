"""What an agent wrote and nobody has read, in a document a package holds locked (#770): reading it is what a review is for, so whoever may
edit the document says they have read it while it is locked, and that changes nothing in it."""
import pytest

from conftest import M, item_for, off_the_list
from dmstree import decide, read, ref, take_off_gate
from nova import acting, agent_writes
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_dms_packages import a_package, dms, status  # noqa: F401 - dms is a fixture
from test_module_workflows import open_run

AGENT_WROTE = {"by": "Writer", "step": "Write it", "run": "none", "fields": [], "words": True}


def written(h, doc: str) -> None:
    agent_writes.mark(h, doc, **AGENT_WROTE)


def unread(h, doc: str) -> bool:
    return bool(agent_writes.mark_of(read(h, doc)))


def in_review(h) -> dict:
    """A package released together, sent for review with both its documents written and unread: they are locked."""
    take_off_gate(h, "dms-package")
    p = a_package(h)
    written(h, p["one"])
    written(h, p["two"])
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    return p


def button(h, who: str, doc: str) -> bool:
    return "I have read it" in App(h).unread_note(M(h, who), read(h, doc), doc)


def test_who_may_edit_it_says_they_have_read_it_while_its_package_is_in_review_and_nothing_in_it_changes(dms):
    h = dms
    p = in_review(h)
    doc = p["one"]
    with pytest.raises(Invalid, match="not changed while"):
        h.update_record(M(h, "sam"), doc, {"title": "Another"})
    before = {k: v for k, v in read(h, doc)["meta"].items() if k != "unread"}
    said, signed = {k: v for k, v in read(h, doc).items() if k != "meta"}, h._manifest(read(h, p["package"]))
    versions, events = len(h.record_history(M(h, "sam"), doc)), h.db.events.count({"subject": doc})
    assert signed and button(h, "sam", doc)
    sam = M(h, "sam")
    with acting.at_a_page(sam):
        h.mark_read(sam, doc, 1)
    assert not unread(h, doc) and unread(h, p["two"])
    assert read(h, doc)["meta"] == before and {k: v for k, v in read(h, doc).items() if k != "meta"} == said   # no version, no new time
    assert h._manifest(read(h, p["package"])) == signed                                            # what a signature on it covers
    assert len(h.record_history(M(h, "sam"), doc)) == versions
    assert [e["action"] for e in h.db.events.find({"subject": doc})][events:] == ["record.read"]
    with pytest.raises(Invalid, match="not changed while"):                                        # still locked
        h.update_record(M(h, "sam"), doc, {"title": "Another"})


def test_the_lock_is_all_that_is_set_aside(dms, monkeypatch):
    h = dms
    p = in_review(h)
    doc, rt = p["one"], h.record_type("Document")
    with acting.acting_for(h, M(h, "sam"), "assistant") as mine, pytest.raises(Denied, match="only a person"):
        h.mark_read(mine, doc)
    gone = {**read(h, doc), "meta": {**read(h, doc)["meta"], "deleted": {"by": "sam"}}}            # deleted
    assert "deleted" in h.edit_refusal(M(h, "sam"), rt, doc, gone, closed=True, package_locked=True)
    off_the_list(h, monkeypatch, ("Document",), "sam", act="edit")                                 # not theirs to edit
    assert not button(h, "sam", doc)
    with pytest.raises(Denied, match="may not write"):
        h.mark_read(M(h, "sam"), doc)
    assert unread(h, doc)


def test_in_a_withdrawn_package_it_stays_unread(dms):
    h = dms
    p = in_review(h)
    h.update_record(M(h, "amara"), p["package"], {"status": "withdrawn", "withdrawn_because": "Not needed"})
    assert status(h, p["package"]) == "withdrawn" and not button(h, "sam", p["one"])
    with pytest.raises(Denied, match="frozen|withdrawn"):
        h.mark_read(M(h, "sam"), p["one"])
    assert unread(h, p["one"])


def approve(h, p) -> dict:
    run = open_run(h, "dms-package", p["package"])
    item = item_for(h, run, "approve")
    h.engine.claim(M(h, "amara"), item)
    h.engine.decide(M(h, "amara"), item, "approve")
    return h.engine.run(run["id"])


def test_a_release_names_what_is_unread_and_goes_through_once_it_is_read(dms):
    h = dms
    p = in_review(h)
    run = approve(h, p)
    step = run["steps"]["release"]
    assert step["state"] == "failed", step
    keys = [h.key_of(p["one"]), h.key_of(p["two"])]
    assert "Nothing was released" in step["error"] and all(k in step["error"] for k in keys), step
    assert status(h, p["one"]) == status(h, p["two"]) == "draft"
    for doc in (p["one"], p["two"]):
        h.mark_read(M(h, "sam"), doc)
    h.engine.retry(M(h, "amara"), run["id"], "release")
    assert status(h, p["package"]) == status(h, p["one"]) == status(h, p["two"]) == "released"


def test_a_release_only_counts_an_unread_document_fewer_may_open_than_the_package(dms, monkeypatch):
    h = dms
    p = in_review(h)
    monkeypatch.setattr(h, "kept_closer", lambda refs, than: {p["two"]} & set(refs))
    said = approve(h, p)["steps"]["release"]["error"]
    assert f"{h.key_of(p['one'])} and 1 other document " in said and h.key_of(p["two"]) not in said, said


def warned(h, p, who: str = "amara") -> list:
    run = open_run(h, "dms-package", p["package"])
    return h.engine.warnings(M(h, who), run, h.workflow_of(run)[0].step("approve"))


def test_the_approval_says_before_it_is_signed_which_documents_nobody_has_read(dms, monkeypatch):
    h = dms
    p = in_review(h)
    one, two = h.key_of(p["one"]), h.key_of(p["two"])
    said = [x for x in warned(h, p) if "nobody has read" in x]
    assert len(said) == 1 and "2 documents hold" in said[0] and one in said[0] and two in said[0] and "Releasing is refused" in said[0], said
    may = h.may_know_of
    monkeypatch.setattr(h, "may_know_of", lambda member, r, reach=None: r != p["two"] and may(member, r, reach))
    said = warned(h, p)[0]
    assert "2 documents hold" in said and f"{one} and 1 other document." in said and two not in said, said
    h.mark_read(M(h, "sam"), p["one"])
    said = warned(h, p)[0]
    assert "1 document holds" in said and ": 1 document." in said and one not in said and two not in said, said
    h.mark_read(M(h, "sam"), p["two"])
    assert not [x for x in warned(h, p) if "nobody has read" in x]
    assert approve(h, p)["steps"]["release"]["state"] == "done"
