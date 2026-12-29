"""What a limit leaves as it was, and what leaves the limit as it was (#682): the approvals on a record hold, whoever gave them, and the limits
stay through a revision that is dropped, a move, a deletion and a restoring. In the yard of tests/test_limits.py (all invented)."""
import pytest

from conftest import M
from dmstree import release_document, revise_document
from nova.limits import CHANGE, SEE
from test_limits import leaf, yard  # noqa: F401 - yard is a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")   # who limits a record does it on a page of Nova's


def signed(h, r: str) -> list[tuple]:
    return [(s["by"], s["meaning"], s["valid"], s["current"]) for s in h.signatures(M(h, "sam"), r)]


def limits_of(h, r: str) -> dict:
    row = h.db.records.get(r)
    return {k: row.get(k) for k in ("limits", "limit")}


def test_an_approval_holds_when_who_gave_it_is_kept_out(yard):  # noqa: F811
    h, at = yard
    r = at["top"]
    release_document(h, r)
    was = signed(h, r)
    assert [(by, valid, now) for by, _, valid, now in was] == [("amara", True, True)]
    h.set_limit(M(h, "sam"), r, CHANGE, people=["sam"])
    h.set_limit(M(h, "sam"), r, SEE, people=["sam"])
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam"])
    h.place(M(h, "sam"), r, at["level 1"])   # and moved, under one more
    assert h.kept_from(M(h, "amara"), r) and signed(h, r) == was and h.verify()["ok"]


def test_a_revision_that_is_dropped_leaves_the_limits_and_the_approval(yard):  # noqa: F811
    h, at = yard
    r = at["top"]
    release_document(h, r)
    was = signed(h, r)
    h.set_limit(M(h, "sam"), r, SEE, people=["sam", "rana"])
    h.set_limit(M(h, "sam"), r, CHANGE, people=["sam"])
    on = limits_of(h, r)
    revise_document(h, r, title="Zephyr, another")
    assert limits_of(h, r) == on and not signed(h, r)[0][3]
    h.drop_revision(M(h, "sam"), r, "Opened by mistake")
    assert limits_of(h, r) == on and signed(h, r) == was and h.kept_from(M(h, "jo"), r)


def test_deleted_and_restored_it_has_both_its_limits(yard):  # noqa: F811
    h, at = yard
    for r in (leaf(h, "Zephyr, a leaf", at["level 1"]), at["top"]):   # one deleted by a mark, one by its state
        h.set_limit(M(h, "sam"), r, SEE, people=["sam", "rana"])
        h.set_limit(M(h, "sam"), r, CHANGE, people=["sam", "rana"])
        on = limits_of(h, r)
        h.delete_record(M(h, "rana"), r, "not wanted")
        assert limits_of(h, r) == on and h.kept_from(M(h, "jo"), r)
        h.restore_record(M(h, "rana"), r)
        assert limits_of(h, r) == on and h.kept_from(M(h, "jo"), r)
    assert h.limit_marks_problems() == []
