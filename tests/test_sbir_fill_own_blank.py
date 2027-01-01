"""The module's tests of a document left blank, run on an organization that fills by its own action
(``test_sbir_fill_own.py``; #770)."""
import pytest
import test_sbir_left_blank as theirs_blank
from conftest import M
from nova import acting, agent_writes
from test_sbir_left_blank import *  # noqa: F403
from test_sbir_fill_own import firm, kept_here, theirs  # noqa: F401 - in place of the module's fixture

kept_here(globals())


def read_by_priya(h, ref):
    unread = [d for d in package_docs(h, ref).values() if agent_writes.mark_of(read(h, d))]
    assert unread
    for doc in unread:
        priya = M(h, "priya")
        with acting.at_a_page(priya):
            h.mark_read(priya, doc)


@pytest.mark.parametrize("when", ["before the review", "while the review has them locked"])
def test_the_whole_walk_once_a_person_has_said_they_read_each_written_draft(sub, monkeypatch, when):
    """The module's walk to the agency, which differs in one thing: a person says they have read what the agent wrote, before the review or
    during it."""
    real = theirs_blank.to_review

    def reading(h, ref, *args):
        if when == "before the review":
            read_by_priya(h, ref)
        out = real(h, ref, *args)
        if when != "before the review":
            read_by_priya(h, ref)
        return out
    monkeypatch.setattr(theirs_blank, "to_review", reading)
    theirs_blank.test_the_analyst_leaves_a_document_blank_that_does_not_apply_and_everyone_after_it_is_told(sub, monkeypatch)
