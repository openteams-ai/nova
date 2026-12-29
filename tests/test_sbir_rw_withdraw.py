"""A withdrawn SBIR submission (re-walk fixes): everyone who should hear of it is told, the reason is shown once, the package and its open
work are closed, and a submission's own SME never controls its documents.

The helpers and the two submissions (Ethan's and Chloe's, filled by the stand-in analyst, waiting in drafting) are the submission tests'."""
import pytest

from conftest import snapshot_onto
from test_sbir import AGENT, firm, read, refused  # noqa: F401  (the fixture and helpers shared with the other SBIR tests)
from test_sbir_submission import (  # noqa: F401
    CONTROL, accepted, analyst_leaving, approve, fill_loop, pf, release, to_review, MANAGE, STAGES, WF, WHY, NOON, _build, decide, documents_of, member_ref, open_work_about, run_of, stage, told_about, to_stage, withdraw,
)


@pytest.fixture
def fielded(firm):
    """Two submissions of a released template with fields, filled by the analyst agent, each waiting in drafting for its SME."""
    refs = snapshot_onto(firm, "sbir:rw-withdraw-fielded", _build(True))
    firm.engine._now = NOON
    return refs


# ============================================================================================= who is told of a withdrawal
@pytest.mark.parametrize("where", STAGES)
def test_a_withdrawal_tells_the_lead_and_every_active_manager_once_and_no_agent_at_every_stage(fielded, firm, where):
    firm.authz.write([("group:sbir-manager", "member", member_ref(AGENT)), ("group:sbir-manager", "member", member_ref("jacob"))])
    firm.db.members.set("jacob", {"status": "inactive"})          # an inactive manager is not told
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    assert not told_about(firm, ref, "withdrawn")
    withdraw(firm, ref, WHY)
    told = told_about(firm, ref, "withdrawn")
    assert sorted(told) == ["daniel", "priya", "sophie"]
    assert all(len(words) == 1 and WHY in words[0] for words in told.values())
    assert not firm.db.items.find_one({"kind": "notice", "assignee": AGENT})


# ================================================================================================ the reason is shown once
def _page(firm, ref, who="priya"):
    from nova.web.server import App
    return str(App(firm, dev=False).page_record({"me": firm.member(who), "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1)))


@pytest.mark.parametrize("where", ["drafting", "review", "controller", "released"])
def test_a_withdrawn_submission_shows_its_reason_once_on_its_page(fielded, firm, where):
    """The edges write the reason in two fields (the submission's own and the package's); Details showed both, "Why withdraw it" and
    "Why it was withdrawn". The page says it once as it is opened, on no tab that has to be found first, whether it was withdrawn before
    release (the package is withdrawn) or after; "All values", folded under the details, holds every value of the tab, so it too, once
    (#610). Undo: ``withdrawn_reason`` on the tab Agency."""
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    withdraw(firm, ref, WHY)
    page = _page(firm, ref)
    before, fold = page.split("<summary>All values</summary>")
    folded, _, after = fold.partition("</details>")
    assert (before + after).count("Why it was withdrawn") == 1 and "Why withdraw it" not in page
    assert folded.count("Why it was withdrawn") == 1 and before.count(WHY) >= 1
    assert read(firm, ref)["withdrawn_reason"] == WHY      # the one the page shows is kept for every way of withdrawing


def test_the_package_s_own_why_withdraw_it_is_kept_off_the_submission_and_still_written(fielded, firm):
    field = firm.record_type("SbirPackage").field("withdrawn_because")
    assert field["show"] is False and field["label"] == "Why withdraw it"      # narrowed, not renamed or dropped: the package's action writes it


# ================================================================== a withdrawal closes the package and the work open on it
def _fill_run_on(firm, ref, who):
    """A person's open "Fill in its fields" on the submission's document that still has a field marked for a person: work on a document
    that nothing else would close."""
    doc = next(d for d in documents_of(firm, ref) if pf(firm).has_unfilled(firm, read(firm, d)))
    return firm.engine.start(firm.member(who), "dms-document-fill", record=doc), doc


def test_withdrawing_while_drafting_closes_the_open_work_on_a_document_and_leaves_the_other_submission_alone(firm, monkeypatch):
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")   # set up: starting the fill asks, it never calls
    analyst_leaving(firm, monkeypatch, "pi_name")                               # a field is left marked, so a document has something to fill
    subs = accepted(firm, ("DEMO-C01-01", "DEMO-N02-01"), fielded=True)
    for sub in subs.values():
        fill_loop(firm, sub)
    ref, other = subs["DEMO-C01-01"], subs["DEMO-N02-01"]
    run, doc = _fill_run_on(firm, ref, "ethan")
    kept_run, kept_doc = _fill_run_on(firm, other, "chloe")
    assert firm.engine.run(run["id"])["status"] == "running"
    withdraw(firm, ref, WHY)
    assert read(firm, ref)["status"] == "withdrawn" and read(firm, ref)["withdrawn_because"] == WHY
    assert firm.engine.run(run["id"])["status"] != "running" and open_work_about(firm, [ref, *documents_of(firm, ref)]) == []
    assert read(firm, doc)["status"] == "draft"                      # the documents are kept as they were: drafts of a withdrawn package
    assert firm.engine.run(kept_run["id"])["status"] == "running"   # another submission's work goes on


@pytest.mark.parametrize("where", ["drafting", "review", "controller"])
def test_the_withdrawal_before_release_is_the_package_s_own_and_its_history_says_so(fielded, firm, where):
    """The edge's package step ran as the package's withdrawal: the status and the reason are its own, and the workflow's move to
    Withdrawn agrees with it (one status, no second write)."""
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    withdraw(firm, ref, WHY)
    run = run_of(firm, ref, WF)
    step = {"drafting": "withdraw-closed", "review": "withdraw-review-closed", "controller": "withdraw-control-closed"}[where]
    said = [e["data"]["output"]["summary"] for e in firm.db.events.find({"run_id": run["id"], "action": "action.ran"}) if e["data"].get("step") == step]
    assert said and said[0].startswith("Withdrew the document package ") and WHY in said[0]
    assert read(firm, ref)["status"] == "withdrawn" and stage(firm, ref) == "withdrawn" and run["status"] == "completed"


@pytest.mark.parametrize("where", ["released", "with-agency"])
def test_withdrawing_after_release_does_not_call_the_package_s_withdrawal(fielded, firm, where):
    """A released package is the agency's record: its withdrawal is not asked for, and it stays released."""
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    withdraw(firm, ref, WHY)
    steps = {s for s, v in run_of(firm, ref, WF)["steps"].items() if v["state"] in ("done", "failed")}
    assert not {s for s in steps if s.endswith("-closed")} and read(firm, ref)["status"] == "released"


# ============================================================================== who may control the documents of a submission
def _offered_as_controller(firm, ref, manager):
    """The people the manager is offered to give the document control to, as the dialog of Approve lists them."""
    wf = firm.workflow(WF)[0]
    (ask,) = [n for n in firm.engine.assignments_needed(run_of(firm, ref, WF, status="running"), wf.step("manage"), "approve", firm.member(manager))
              if n["key"] == CONTROL]
    return sorted(p["id"] for p in ask["people"])


def test_the_submission_s_own_sme_is_not_offered_the_document_control_of_it_and_is_refused_it(fielded, firm):
    """Ethan is the SME of his submission and a document controller. The agent wrote every field, so he wrote no document by hand and
    ``record.editors`` alone did not keep him off: the control step also names the submission's SME."""
    ref = to_review(firm, fielded["DEMO-C01-01"])
    assert "ethan" in [m["id"] for m in firm.active_holders("document-controller", persons_only=True)]
    assert _offered_as_controller(firm, ref, "daniel") == ["priya"]
    assert refused(lambda: approve(firm, ref, controller="ethan"), Exception)             # nor can he be picked by hand
    assert stage(firm, ref) == "review"
    approve(firm, ref, controller="priya")
    assert "whoever is its sme" in firm.engine.not_by_bar(run_of(firm, ref, WF, status="running"), firm.workflow(WF)[0].step("control"), firm.member("ethan"))
    assert refused(lambda: decide(firm, "ethan", ref, WF, "control", "approve-release", comment="Mine."), Exception)
    assert refused(lambda: decide(firm, "ethan", ref, WF, "control", "withdraw-control", comment="Mine."), Exception)
    assert stage(firm, ref) == "controller"
    release(firm, ref, "priya")
    assert read(firm, ref)["status"] == "released"
    # another SME's submission may still be controlled by him: it is only his own that he does not control
    other = to_review(firm, fielded["DEMO-N02-01"])
    assert _offered_as_controller(firm, other, "daniel") == ["ethan", "priya"]


def test_the_manager_who_approved_it_for_the_agency_is_not_offered_its_document_control_and_is_refused_it(fielded, firm):
    firm.authz.write([("group:document-controller", "member", member_ref("sophie"))])   # a manager who is also a document controller
    ref = to_review(firm, fielded["DEMO-C01-01"], manager="sophie")
    assert _offered_as_controller(firm, ref, "sophie") == ["priya"]                      # not herself
    assert _offered_as_controller(firm, ref, "daniel") == ["priya", "sophie"]           # another manager's approval may be controlled by her
    assert refused(lambda: approve(firm, ref, "sophie", controller="sophie"), Exception)
    approve(firm, ref, "sophie", controller="priya")
    assert refused(lambda: decide(firm, "sophie", ref, WF, "control", "approve-release", comment="Mine."), Exception)
    assert stage(firm, ref) == "controller"
