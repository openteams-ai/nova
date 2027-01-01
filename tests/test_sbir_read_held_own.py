"""An accepted topic's documents, filled by an organization's own action (``unread``) and read by nobody: its SME says so once, on the
submission's page (#770), and it goes to the manager, who approves it and the release goes through."""
from conftest import M
from nova import acting, agent_writes
from test_sbir import read
from test_sbir_fill_own import firm, theirs  # noqa: F401 - the organization that fills by its own action
from test_sbir_submission import approve, documents_of, made, release, stage, to_review
from test_unread_held import listed, part, press


def unread_of(h, ref) -> list[str]:
    return [d for d in documents_of(h, ref) if agent_writes.mark_of(read(h, d))]


def test_one_press_on_the_submission_covers_every_document_the_analyst_filled_and_it_goes_to_the_manager(firm):  # noqa: F811
    h = firm
    ref = made(h, fielded=True)["DEMO-C01-01"]
    sme = read(h, ref)["sme"]
    assert len(unread_of(h, ref)) >= 2                       # (what the fill wrote; the test's template is a small one)
    for n in range(8):                                       # the rest of a real package, each written into as the fill writes
        new = h.create_record(M(h, sme), "Document", {"title": f"Volume {n + 3}", "owned_by": {"reference": ref}})
        agent_writes.mark(h, f"Document/{new['id']}", by="Writer", step="Write it", run="none", fields=["title"], words=False)
    filled = unread_of(h, ref)
    assert len(filled) >= 10
    said = part(h, ref, sme)
    assert f"I have read what agents wrote in these {len(filled)} controlled documents" in said, said
    assert sorted(x.split("|")[0] for x in listed(said)) == sorted(filled)
    assert press(h, ref, listed(said), sme)[0] == 303
    assert unread_of(h, ref) == [] and part(h, ref, sme) == ""
    to_review(h, ref)
    assert stage(h, ref) == "review"
    with acting.at_a_page(M(h, "daniel")):   # a signature is given on a page of Nova's
        approve(h, ref)
    with acting.at_a_page(M(h, "priya")):
        release(h, ref)
    assert read(h, ref)["status"] == "released"
