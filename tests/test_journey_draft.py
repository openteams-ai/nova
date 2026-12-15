"""The journey half of the History tab follows the draft rule too: a reader with no part in a revision is told what happened up
to the revision in force and nothing of the draft's moves, values or edited fields (a writer is told all of it)."""
from conftest import M
from test_dms_revision import _released_then_revised, dms  # noqa: F401 - dms is a fixture


def _told(h, who: str, d: str) -> str:
    return str(h._record_changes(M(h, who), h.record_type("Document"), d))


def test_a_reader_with_no_part_in_a_revision_is_told_none_of_its_moves_values_or_edits(dms):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    for who, shown in (("liam", False), ("sam", True)):
        told = _told(h, who, d)
        assert ("Gloves" in told) is shown, who
    liam = h._record_changes(M(h, "liam"), h.record_type("Document"), d)
    sam = h._record_changes(M(h, "sam"), h.record_type("Document"), d)
    assert 0 < len(liam) < len(sam)
    assert max(c["seq"] for c in liam) < max(c["seq"] for c in sam)
    assert [c["seq"] for c in liam] == [c["seq"] for c in sam][:len(liam)]   # the same story, cut where the draft begins
    assert not any(c.get("kind") == "move" and c.get("to") == "draft" for c in liam[1:])   # no Revise move
    assert "revision_reason" not in str(liam) and "Revision reason" not in str(liam)


def test_the_journey_a_reader_gets_follows_the_same_cut(dms):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    liam, sam = (str(h.record_journey(M(h, who), d)) for who in ("liam", "sam"))
    assert "Gloves" not in liam and "Gloves" in sam
