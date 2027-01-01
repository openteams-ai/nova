"""A submission that holds words an agent wrote and nobody has read, in a file of its own (#770: what ``dms.write-words`` marks when it
writes the deep research into the submission): the signed decisions on it say it has been read, so its release takes no step more."""
from conftest import M
from nova import acting, agent_writes
from test_sbir import AGENT, firm, read, run_of  # noqa: F401 - firm is a fixture
from test_sbir_submission import WF, approve, fielded, release, stage, to_review  # noqa: F401


def test_the_signed_decisions_take_the_mark_off_and_the_release_goes_through(fielded, firm):  # noqa: F811
    h = firm
    ref = fielded["DEMO-C01-01"]
    run = run_of(h, ref, WF)
    att = h.add_file(M(h, "priya"), "SbirPackage", b"what was found", "research.docx",
                     "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    h.update_record(h.engine.automation_actor(run), ref, {"dossier": att}, run_id=run["id"])
    agent_writes.mark(h, ref, by=M(h, AGENT)["name"], step="Save the deep research", run=run["id"], fields=["dossier"], words=True)
    to_review(h, ref)
    assert agent_writes.mark_of(read(h, ref))
    with acting.at_a_page(M(h, "daniel")):   # a signature is given on a page of Nova's
        approve(h, ref)
    with acting.at_a_page(M(h, "priya")):
        release(h, ref)
    assert stage(h, ref) != "approved" and read(h, ref)["status"] == "released", read(h, ref)["status"]
    assert agent_writes.mark_of(read(h, ref)) is None
    assert [e["data"]["how"] for e in h.db.events.find({"action": "record.read", "subject": ref})] == ["signed the decision"]
