"""The module's tests of a document left blank, run on an organization that fills by its own action
(``test_sbir_fill_own.py``; #770)."""
import test_sbir_left_blank as theirs_blank
from conftest import M
from nova import acting, agent_writes
from test_sbir_left_blank import *  # noqa: F403
from test_sbir_fill_own import firm, kept_here, theirs  # noqa: F401 - in place of the module's fixture

kept_here(globals())


def test_the_whole_walk_once_a_person_has_said_they_read_each_written_draft(sub, monkeypatch):
    """The module's walk to the agency, which differs in one thing: before the review, which locks the documents, a person says they have read what the agent wrote."""
    real = theirs_blank.to_review

    def read_first(h, ref, *args):
        unread = [d for d in package_docs(h, ref).values() if agent_writes.mark_of(read(h, d))]
        assert unread
        for doc in unread:
            priya = M(h, "priya")
            with acting.at_a_page(priya):
                h.mark_read(priya, doc)
        return real(h, ref, *args)
    monkeypatch.setattr(theirs_blank, "to_review", read_first)
    theirs_blank.test_the_analyst_leaves_a_document_blank_that_does_not_apply_and_everyone_after_it_is_told(sub, monkeypatch)
