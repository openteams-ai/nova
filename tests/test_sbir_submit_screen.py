"""As the lead submits a submission to the agency, the parts its portal asks to be typed in are ticked in the same dialog (#600): the screen
``submit`` of a submission, on the way out Submitted to the agency. The confirmation, the answer's date and why it is withdrawn stay fields
of the work. The organization is the one ``test_sbir`` builds; everything is invented."""
import json

import pytest

from conftest import M, item_for
from nova.hub import Denied, HubError, Invalid
from test_sbir import MODULE, decide, firm, read, signed_meanings, web  # noqa: F401 - firm and web are fixtures
from test_sbir_submission import WF, approve, fielded, release, running, stage, submitted, to_review, withdraw  # noqa: F401
from test_web import call, token

PARTS = [{"name": "Technical Abstract", "guidance": "At most 250 words.", "done": False}, {"name": "Anticipated Benefits", "guidance": "", "done": False}]
TICKED = [{**PARTS[0], "done": True}, PARTS[1]]


def to_submit(h, refs, parts=PARTS) -> str:
    """A submission released, with its lead: the portal asks for ``parts`` to be typed in."""
    ref = refs["DEMO-C01-01"]
    rec = {**read(h, ref), **({"portal_checklist": parts} if parts else {})}
    h.records.update(*ref.split("/", 1), rec)
    return release(h, approve(h, to_review(h, ref)))


def asked(h, ref, who="priya", outcome="submitted"):
    """The record's fields the lead's dialog asks as the work ends this way, each with what it holds; None when it asks none."""
    run, _, step = h.engine.step_of(h.db.items.get(item_for(h, running(h, ref), "submit")))
    got = h.engine.screen_view(M(h, who), run, step, outcome)
    return got and [(f["name"], f["value"]) for tab in got["tabs"] for f in tab["fields"]]


def test_the_portals_parts_are_ticked_as_it_is_submitted(fielded, firm, web):  # noqa: F811
    h = firm
    ref = to_submit(h, fielded)
    signed = [(s["meaning"], s["current"]) for s in h.signatures(M(h, "priya"), ref)]
    assert asked(h, ref) == [("portal_checklist", PARTS)] and asked(h, ref, outcome="withdraw-submitted") is None
    item = item_for(h, running(h, ref), "submit")
    status, html = call(web, "GET", f"/items/{item}/answer?outcome=submitted", token(h, "priya"))[:2]
    assert status == 200 and "Typed into the portal" in html and "Technical Abstract" in html and "Agency&#x27;s confirmation" in html
    with pytest.raises(Invalid):   # the confirmation is still asked for, and nothing is ticked without it
        decide(h, "priya", ref, WF, "submit", "submitted", confirmation="", record={"portal_checklist": TICKED})
    assert read(h, ref)["portal_checklist"] == PARTS and stage(h, ref) == "released"
    decide(h, "priya", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-1", record={"portal_checklist": TICKED})
    now = read(h, ref)
    assert now["portal_checklist"] == TICKED and now["confirmation"] == "CONF-DEMO-1" and now["submitted_on"] == h.engine.now().date().isoformat()
    assert stage(h, ref) == "with-agency" and now["status"] == "released"
    assert [(s["meaning"], s["current"]) for s in h.signatures(M(h, "priya"), ref)] == signed and len(signed) == 2   # no signature is undone by it


def test_it_may_be_submitted_with_parts_not_ticked_and_one_with_no_parts_is_asked_what_it_was(fielded, firm):  # noqa: F811
    h = firm
    ref = to_submit(h, fielded, parts=None)
    assert asked(h, ref) is None
    submitted(h, ref)
    assert stage(h, ref) == "with-agency" and not read(h, ref).get("portal_checklist")


def test_withdrawing_it_there_asks_only_why(fielded, firm):  # noqa: F811
    h = firm
    ref = to_submit(h, fielded)
    withdraw(h, ref, why="The topic was closed early.")
    assert read(h, ref)["withdrawn_reason"] == "The topic was closed early." and read(h, ref)["portal_checklist"] == PARTS


def test_a_submission_under_way_is_asked_what_its_own_version_asks(fielded, firm):  # noqa: F811
    """One that began before keeps the version of the workflow it began on."""
    h = firm
    ref = to_submit(h, fielded)
    before = json.loads((MODULE / "workflows" / f"{WF}.json").read_text())
    next(e for e in before["edge"] if e["id"] == "submitted").pop("screen")
    version = h.propose_workflow(M(h, "sophie"), json.dumps(before))["version"]
    run = running(h, ref)
    assert run["version"] != version and asked(h, ref)
    h.db.runs.set(run["id"], {"version": version})
    assert asked(h, ref) is None
    submitted(h, ref)
    assert stage(h, ref) == "with-agency" and read(h, ref)["portal_checklist"] == PARTS


def test_a_lead_who_may_not_edit_a_submission_submits_it_without_the_checklist(fielded, firm):  # noqa: F811
    """A screen gives no access."""
    h = firm
    ref = to_submit(h, fielded)
    h.set_roles(M(h, "sophie"), "priya", ["sbir-lead"])
    lead = M(h, "priya")
    assert not h.may_write(lead, "SbirPackage")
    with pytest.raises(Denied):
        h.update_record(lead, ref, {"portal_checklist": TICKED})
    assert asked(h, ref) is None
    with pytest.raises(HubError):
        decide(h, "priya", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-1", record={"portal_checklist": TICKED})
    submitted(h, ref)
    assert stage(h, ref) == "with-agency" and read(h, ref)["portal_checklist"] == PARTS
