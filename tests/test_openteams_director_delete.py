"""Directors may delete records (issues #126 and #231): the director group is in the Delete lists of the overlay's schemes, and in
no Move list, and Discard draft is open to the organization's escalation group, under the rules everyone else keeps: a draft that
was never released, and a reason. A folder, a watched page and an agency go the same way, by the core's one Delete. Built on the
OpenTeams overlay; the people and documents are invented."""
import json
from pathlib import Path

import pytest

from conftest import private
from nova import schema
from nova.hub import Denied, Invalid, NotFound
from test_sbir import firm_of, release, write_doc

OVERLAY = Path(__file__).resolve().parent.parent / "overlays" / "openteams"


@pytest.fixture
def firm(monkeypatch):
    return firm_of(monkeypatch, OVERLAY)


REASON = {"discarded_because": "Written twice by mistake"}


def draft(firm, title="Handbook note (invented)"):
    return write_doc(firm, "priya", title, "A short note for the invented team.")


def director(firm):
    """A person who is a director and holds no other group (Sophie is an SBIR manager too, whose own lists are wider)."""
    if not firm.db.members.get("emma"):
        firm._create_member(firm.member("sophie"), {"id": "emma", "kind": "person", "name": "Emma Roy", "roles": ["director"]})
    return firm.member("emma")


def status(firm, ref):
    return firm.records.read(*ref.split("/", 1))["status"]


def test_a_director_discards_a_never_released_draft_with_a_reason_and_the_track_says_who_and_why(firm):
    ref = draft(firm)
    assert firm.organization["escalation_role"] == "director" and "director" in firm.member("sophie")["roles"]
    firm.move_record(firm.member("sophie"), ref, "discarded", REASON)
    row = firm.records.read(*ref.split("/", 1))
    assert row["status"] == "discarded" and row["discarded_because"] == REASON["discarded_because"]
    rows = json.dumps(firm.record_history(firm.member("sophie"), ref), default=str)
    assert "sophie" in rows and REASON["discarded_because"] in rows   # who put it aside, and why, are on its track


def test_a_director_is_refused_without_a_reason(firm):
    ref = draft(firm)
    with pytest.raises((Invalid, Denied)):
        firm.move_record(firm.member("sophie"), ref, "discarded", {})
    assert status(firm, ref) == "draft"


def test_a_director_cannot_discard_a_released_document_it_is_superseded_instead(firm):
    ref = write_doc(firm, "priya", "Policy (invented)", "A rule for the invented team.")
    release(firm, ref, "priya", "ethan")
    with pytest.raises((Invalid, Denied)):
        firm.move_record(firm.member("sophie"), ref, "discarded", REASON)
    assert status(firm, ref) == "released"
    moves = {t["label"] for t in firm.record_type("Document").lifecycle["transition"] if "released" in t["from"]}
    assert "Propose superseding it" in moves   # the way out of a released document


def test_a_revision_of_a_released_document_is_not_discarded_by_a_director_either(firm):
    ref = write_doc(firm, "priya", "Procedure (invented)", "Steps for the invented team.")
    release(firm, ref, "priya", "ethan")
    firm.move_record(firm.member("priya"), ref, "draft", {"revision_reason": "Update the invented steps"})   # Revise: a draft again, numbered since its first release
    assert status(firm, ref) == "draft" and firm.records.read(*ref.split("/", 1))["revision"] not in (None, "")
    with pytest.raises((Invalid, Denied)) as e:
        firm.move_record(firm.member("sophie"), ref, "discarded", REASON)
    assert "released once" in str(getattr(e.value, "problems", "")) + str(e.value)
    assert status(firm, ref) == "draft"


def test_someone_outside_the_lists_is_still_refused(firm):
    ref = draft(firm)
    for who in ("jacob", "chloe"):   # holds nothing; an author who is not the keeper (she has Delete and Move, not the move's only_by)
        with pytest.raises(Denied):
            firm.move_record(firm.member(who), ref, "discarded", REASON)
    assert status(firm, ref) == "draft"
    assert not firm.may_delete(firm.member("jacob"), "Document")


def test_the_delete_lists_hold_the_director_for_documents_spaces_and_the_agencies(firm):
    emma, jacob = director(firm), firm.member("jacob")
    for kind in ("Document", "Space", "Agency"):
        assert firm.may_delete(emma, kind), kind
        assert not firm.may_delete(jacob, kind), kind
    assert firm.may_read(emma, "Agency") and not firm.may_read(jacob, "Agency")


def test_a_director_is_on_no_move_list_of_these_schemes_and_takes_no_step_of_a_document(firm):
    """The owner's decision (2026-12-25): the Delete lists only."""
    emma = director(firm)
    for kind in ("Document", "DocumentFolder", "Space", "Agency", "SbirSolicitation"):
        assert firm.may_delete(emma, kind) and not firm.may_move(emma, kind) and not firm.may_write(emma, kind), kind
    ref = draft(firm)
    for to in ("review", "released"):
        with pytest.raises((Denied, Invalid)):
            firm.move_record(emma, ref, to, {"change_summary": "First issue"})
    assert status(firm, ref) == "draft"


def test_a_director_deletes_an_empty_folder_a_watched_page_and_a_draft_each_leaves_the_tree_and_lists_and_is_restored(firm):
    """#231, "Done when"."""
    sophie, writer = director(firm), firm.member("priya")
    doc = draft(firm)
    space = firm.direct_owner(firm.records.read(*doc.split("/", 1)))
    ref = lambda r: f"{r['resourceType']}/{r['id']}"
    here = {"reference": space}
    outer = ref(firm.create_record(writer, "DocumentFolder", {"title": "Old plans (invented)", "owned_by": here}))
    inner = ref(firm.create_record(writer, "DocumentFolder", {"title": "Older plans (invented)", "owned_by": {"reference": outer},
                                                              "parent": {"reference": outer}}))
    page = ref(firm.create_record(writer, "WatchedPage", {"title": "A notice (invented)", "address": "https://example.org/notice",
                                                          "watcher": "priya"}))
    with pytest.raises((Denied, Invalid)) as no:   # a folder that is not empty says what it holds
        firm.delete_record(sophie, outer, "Not used")
    assert "It still holds 1 document folder. Move or delete it first." in str(no.value) + str(getattr(no.value, "problems", ""))
    listed = lambda: {ref(r) for t in ("Document", "DocumentFolder", "WatchedPage") for r in firm.search_records(sophie, t)}
    tree = lambda: json.dumps(firm.outline(sophie, "Space"), default=str)
    every = [inner, outer, page, doc]
    assert set(every) <= listed()
    for r in every:
        firm.delete_record(sophie, r, "Not used")
        assert r not in listed() and r.split("/")[1] not in tree()
    assert firm.may_restore(sophie)
    for r in (outer, inner, page, doc):
        firm.restore_record(sophie, r)
        assert r in listed()
    assert status(firm, doc) == "draft"


def test_a_director_deletes_nothing_in_a_private_space_that_does_not_list_them(firm):
    """The Delete lists widen no reach: the SBIR spaces are private and list the SBIR groups alone, so what is in them is not there
    for a director who holds none of those (a question for the owner, #231)."""
    emma, writer = director(firm), firm.member("priya")
    space = private(firm, firm.create_record(writer, "Space", {**firm.space_defaults("Space"), "name": "Kept apart (invented)"}), [], ["sbir-lead"])
    folder = firm.create_record(writer, "DocumentFolder", {"title": "Plans (invented)", "owned_by": {"reference": f"Space/{space['id']}"}})
    for ref in (f"DocumentFolder/{folder['id']}", f"Space/{space['id']}"):
        assert firm.kept_from(emma, ref)
        with pytest.raises((Denied, NotFound)) as no:
            firm.delete_record(emma, ref, "Not used")
        assert "invented" not in str(no.value)       # nothing of it is said
        assert not firm.is_gone(firm.records.read(*ref.split("/", 1)))
    firm.delete_record(writer, f"DocumentFolder/{folder['id']}", "Not used")
    got = firm.deleted_records(emma)                 # nor is it in their Deleted list, which says nothing of it
    assert got == {"rows": [], "n": 0, "hidden": False}


def test_a_member_without_the_delete_list_is_refused_and_sees_no_delete(firm):
    jacob, writer, doc = firm.member("jacob"), firm.member("priya"), draft(firm)
    here = {"reference": firm.direct_owner(firm.records.read(*doc.split("/", 1)))}
    folder = firm.create_record(writer, "DocumentFolder", {"title": "Old plans (invented)", "owned_by": here})
    page = firm.create_record(writer, "WatchedPage", {"title": "A notice (invented)", "address": "https://example.org/notice", "watcher": "priya"})
    for ref in (doc, f"DocumentFolder/{folder['id']}", f"WatchedPage/{page['id']}"):
        assert firm.may_read(jacob, ref.split("/")[0]) and "is for the" in firm.delete_refusal(jacob, ref), ref
        with pytest.raises(Denied):
            firm.delete_record(jacob, ref, "Not used")
        assert not firm.is_gone(firm.records.read(*ref.split("/", 1))), ref
    assert not firm.may_restore(jacob)


def test_a_move_only_by_names_the_escalation_group_only_when_it_says_so():
    base = {"id": "Memo", "label": "Memo", "scheme": "documents", "field": [{"name": "note"}, {"name": "status", "type": "choice", "choices": ["draft", "gone"]}],
            "lifecycle": {"terminal": ["gone"], "field": "status", "states": ["draft", "gone"], "initial": "draft", "gone": ["gone"],
                          "transition": [{"from": ["draft"], "to": "gone", "label": "Put aside",
                                          "only_by": {"roles": ["x"], "escalation": True}}]}}
    rt = schema.parse(json.dumps(base))
    assert rt.lifecycle["transition"][0]["only_by"]["escalation"] is True
    bad = json.loads(json.dumps(base))
    bad["lifecycle"]["transition"][0]["only_by"]["escalation"] = "yes"
    with pytest.raises(schema.DefinitionError):
        schema.parse(json.dumps(bad))
