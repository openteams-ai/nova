"""Directors may put records aside (issue #126, phase 1): the director group is in the Delete lists of the overlay's schemes and
Discard draft is open to the organization's escalation group (core 1.70, dms 71), under the rules everyone else keeps: a draft that
was never released, and a reason. Built on the OpenTeams overlay; the people and documents are invented."""
import json

import pytest

from nova import schema
from nova.hub import Denied, Invalid
from test_openteams_sbir import firm, release, write_doc  # noqa: F401 - the fixture and helpers

REASON = {"discarded_because": "Written twice by mistake"}


def draft(firm, title="Handbook note (invented)"):
    return write_doc(firm, "priya", title, "A short note for the invented team.")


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
    sophie, jacob = firm.member("sophie"), firm.member("jacob")
    for kind in ("Document", "DocumentSpace", "Agency"):
        assert firm.may_delete(sophie, kind), kind
        assert not firm.may_delete(jacob, kind), kind
    assert firm.may_view(sophie, "Agency") if hasattr(firm, "may_view") else True


def test_no_type_of_the_overlay_has_a_state_to_put_a_folder_or_a_space_aside_in_yet(firm):
    """Left for issue #231: DocumentFolder and DocumentSpace have no ``gone`` state, so a director's Delete right on them
    cannot be used; a core delete is not built here."""
    for kind in ("DocumentFolder", "DocumentSpace", "Agency"):
        assert not (firm.record_type(kind).lifecycle or {}).get("gone"), kind


def test_a_move_only_by_names_the_escalation_group_only_when_it_says_so():
    base = {"id": "Memo", "label": "Memo", "scheme": "documents", "field": [{"name": "note"}, {"name": "status", "type": "choice", "choices": ["draft", "gone"]}],
            "lifecycle": {"field": "status", "states": ["draft", "gone"], "initial": "draft", "gone": ["gone"],
                          "transition": [{"from": ["draft"], "to": "gone", "label": "Put aside",
                                          "only_by": {"roles": ["x"], "escalation": True}}]}}
    rt = schema.parse(json.dumps(base))
    assert rt.lifecycle["transition"][0]["only_by"]["escalation"] is True
    bad = json.loads(json.dumps(base))
    bad["lifecycle"]["transition"][0]["only_by"]["escalation"] = "yes"
    with pytest.raises(schema.DefinitionError):
        schema.parse(json.dumps(bad))
