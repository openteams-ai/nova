"""An organization with the SBIR module, saved while a submission is under way and loaded into another database under another secret:
the same organization, whose submission goes on there to the agency. The organization is the one ``test_sbir`` builds."""
import secrets

import pytest

from conftest import TEST_URI, snapshot_onto
from nova import cli, list_actions
from nova.hub import Hub
from nova.store import client_for
from oldhub import pinned
from test_sbir import firm, package_docs, read  # noqa: F401  (firm is a fixture)
from test_sbir_month_screen import show as month
from test_sbir_submission import accepted_defined, approve, documents_of, fill_by_hand, fill_loop, release, stage, submitted, to_review

SAME = ("records", "record_versions", "runs", "items", "live_comments", "members", "tuples", "type_versions", "workflow_versions",
        "skill_versions", "shipped_records", "agent_profile_versions", "data_classes")


def _with_its_manager(h):
    """A submission the analyst agent has filled and Ethan has finished and sent to Daniel, who has to decide."""
    ref = accepted_defined(h)["DEMO-C01-01"]
    fill_loop(h, ref)
    fill_by_hand(h, ref, {"pi_name": "Laura Chen", "eligibility": "yes", "signer": "Laura Chen", "approval": "Laura Chen"})   # what only a person answers
    return to_review(h, ref)


@pytest.fixture
def loaded(firm, monkeypatch, tmp_path):
    """``(the organization, the one loaded from its export, the submission)``."""
    ref = snapshot_onto(firm, "sbir:seed-with-its-manager", _with_its_manager)
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.setenv("NOVA_DATABASE_NAME", firm.db.name)
    seed, other = tmp_path / "seed", f"nova_test_seed_{secrets.token_hex(4)}"
    Hub(tmp_path / "state-one")   # opened once more since its people came, as the loaded one is: the records made while nobody was here are with someone
    cli.main(["--state", str(tmp_path / "state-one"), "seed", "save", str(seed)])
    monkeypatch.setenv("NOVA_SECRET", "another-secret")
    try:
        cli.main(["--state", str(tmp_path / "state-two"), "seed", "load", str(seed), "--database", other, *pinned(seed)])
        monkeypatch.setenv("NOVA_DATABASE_NAME", other)
        yield firm, Hub(tmp_path / "state-two"), ref
    finally:
        client_for(TEST_URI).drop_database(other)


def test_an_export_gives_the_same_organization_back_and_its_submission_goes_on(loaded):
    """Undo: leave the comments (``live_comments``) out of what a seed saves (``_dump_to`` in nova/cli.py): the rest goes on as if nothing were lost."""
    h, two, ref = loaded
    assert two.db.name != h.db.name and two.verify()["ok"]
    assert two.pack_problem is None and two.module_problems == {}
    assert {m.id: two.module_status(m.id)["state"] for m in two.pack.modules} == {"spaces": "running", "dms": "running", "sbir": "running"}
    for c in SAME:
        here = {r["_id"]: r for r in h.db[c].find({})}
        assert here and {r["_id"]: r for r in two.db[c].find({})} == here, c
    docs = documents_of(h, ref)
    assert docs and documents_of(two, ref) == docs
    for d in docs:
        blob = read(h, d)["file"]["blob"]
        assert two.db.get_file(blob)[0] == h.db.get_file(blob)[0], d
    assert stage(two, ref) == "review"
    release(two, approve(two, ref))
    submitted(two, ref)
    assert stage(two, ref) == "with-agency" and stage(h, ref) == "review"


def test_its_two_pages_and_its_card_say_the_same_there(loaded):
    """Undo: leave the open work (``items``) out of what a seed saves, and the month page no longer says who has the submission."""
    h, two, ref = loaded
    for x in (h, two):   # two fields open again, so that the card has something to say: a file as its template gave it
        cert = package_docs(x, ref)["Certifications"].split("/", 1)
        was = x.db.record_versions.find({"type": cert[0], "id": cert[1]}, sort=[("version", 1)])[0]["data"]["file"]
        x.records.update(*cert, {**x.records.read(*cert), "file": was})
    for who in ("priya", "ethan", "daniel"):
        lists = lambda x: [list_actions.worked_out(x, x.member(who), a, "") for a in ("sbir.still-open", "sbir.open-documents")]   # noqa: E731
        for said in (lists, lambda x: month(x, who)):
            here = said(h)
            assert h.key_of(ref) in str(here) and said(two) == here, who
    for who in ("priya", "ethan", "daniel"):
        shown = [list_actions.worked_out(x, x.member(who), "sbir.still-open", ref) for x in (h, two)]
        assert shown[0]["rows"] and shown[0] == shown[1], who
