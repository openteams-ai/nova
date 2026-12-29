"""A record type that shares its access lists with others is given a copy of them (issue 414, nova/access_edit.py
``propose_own_access``): proposed on its Access tab by one policy owner, approved by another, signed. The copy starts as the lists
stand, so nobody gains or loses anything; from then on a change to either changes only its own. What named the shared lists goes on
holding for the type: a step that reads its records, and a restriction that withholds them.

The boatyard: a holder, their vessel, its survey and a haul-out share the lists ``berths``; a yard job has ``yardwork`` alone. una
(its owner) and finn own policy; bo is a shipwright, who views what is under ``berths``; mel is of the dock office, who changes it."""

import json

import pytest

from conftest import M
from nova import remarks
from nova.access_edit import ACTIONS
from nova.hub import Denied, Invalid
from test_access_tabs import _app, _get, _post
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_pack_policy_edits import _scratch
from test_rules import _file_of_ellen, _lockbox

TYPES = ("Holder", "Vessel", "Survey", "Haulout", "Job")


def _propose(hub, who="una", did="Survey"):
    return hub.propose_own_access(M(hub, who), did, "surveys are for the lead")


def _approve(hub, row, who="finn", **kw):
    return hub.approve_policy(M(hub, who), "own_access", row["key"], row["version"], **kw)


def _own(hub, did="Survey", by="una", approved_by="finn"):
    _approve(hub, _propose(hub, by, did), approved_by)
    return hub.record_type(did).data_class


def _lists(hub, sid, by="una", approved_by="finn", **lists):
    row = hub.propose_access(M(hub, by), ("scheme", sid), lists)
    hub.approve_policy(M(hub, approved_by), "access", row["key"], row["version"])


def _who_may(hub, types=TYPES) -> dict:
    return {(m["id"], a, t): hub.allowed(m, a, ("type", t)) for m in hub.members() for a in ACTIONS for t in types}


def _in_force(hub, kind, doc):
    if kind == "workflow":
        v = hub.propose_workflow(M(hub, "una"), json.dumps(doc))["version"]
        hub.approve_workflow(M(hub, "finn"), doc["id"], v)
    else:
        hub.approve(M(hub, "finn"), kind, doc["id"], hub.propose(kind, M(hub, "una"), json.dumps(doc))["version"])


def _source(hub, kind, did) -> dict:
    return remarks.raw(hub._active_row(kind, did)["source"])


# ------------------------------------------------------------------------------------------ the copy
def test_the_copy_is_in_force_once_a_second_policy_owner_approves_and_changes_what_nobody_may_do(yard):  # noqa: F811
    hub, _ = yard
    before = _who_may(hub)
    row = _propose(hub)
    assert hub.record_type("Survey").data_class == "berths" and row["payload"] == {"from": "berths", "scheme": "survey", "name": "Surveys"}
    (waiting,) = hub.waiting_approvals(M(hub, "finn"))
    assert waiting["what"] == "Give Survey records their own access" and waiting["href"] == "/define/types/Survey/access"
    with pytest.raises(Denied):
        _approve(hub, row, "una")                                   # not by who proposed it
    assert hub.db.data_classes.get("survey") is None
    _approve(hub, row)
    assert hub.record_type("Survey").data_class == "survey" and hub.scheme_lists("survey") == hub.scheme_lists("berths")
    assert _who_may(hub) == before
    assert {t: hub.record_type(t).data_class for t in TYPES if t != "Survey"} == {
        "Holder": "berths", "Vessel": "berths", "Haulout": "berths", "Job": "yardwork"}
    signed = hub.db.events.find_one({"action": "policy.approved", "subject": "policy:own_access:Survey"})
    assert signed["actor"] == "finn" and signed["data"]["asked_by"] == "una" and signed["signature"]
    assert hub._active_row("type", "Survey")["approved_by"] == "finn" and hub.verify()["ok"]
    assert not hub.waiting_approvals(M(hub, "finn")) and not hub.waiting_approvals(M(hub, "una"))


def test_a_change_to_the_copy_leaves_the_other_types_and_a_change_to_theirs_leaves_the_copy(yard):  # noqa: F811
    hub, _ = yard
    sid = _own(hub)
    others, before = tuple(t for t in TYPES if t != "Survey"), _who_may(hub)
    assert before["bo", "view", "Survey"] and before["mel", "edit", "Survey"] and before["mel", "edit", "Vessel"]
    _lists(hub, sid, view=[], create=["yard-lead"], edit=["yard-lead"], delete=["yard-lead"], move=["yard-lead"])
    now = _who_may(hub)
    assert not now["bo", "view", "Survey"] and not now["mel", "view", "Survey"] and now["finn", "edit", "Survey"]
    assert {k: v for k, v in now.items() if k[2] in others} == {k: v for k, v in before.items() if k[2] in others}
    _lists(hub, "berths", view=["shipwright", "online-desk"], edit=["yard-lead"])
    after = _who_may(hub)
    assert not after["mel", "edit", "Vessel"] and {k: v for k, v in after.items() if k[2] == "Survey"} == {
        k: v for k, v in now.items() if k[2] == "Survey"}


@pytest.mark.parametrize("who", ["bo", "mel", "yard-agent"])
def test_whoever_does_not_own_policy_neither_asks_for_it_nor_approves_it(yard, who):  # noqa: F811
    hub, _ = yard
    for did in ("Survey", "Job", "Raft"):       # refused before anything is said of the type
        with pytest.raises(Denied):
            _propose(hub, who, did)
    row = _propose(hub)
    with pytest.raises(Denied):
        _approve(hub, row, who)
    if who != "yard-agent":
        app = _app(hub)
        assert _post(app, who, "/define/types/Vessel/access/own", [])[0] == 403
        assert _post(app, who, "/settings/policy/approve", [("kind", "own_access"), ("key", "Survey"), ("version", "1")])[0] == 403
    assert hub.record_type("Survey").data_class == "berths" and len(hub.policy_changes("own_access")) == 1


def test_what_changed_since_it_was_proposed_is_proposed_again_and_lists_that_are_its_own_are_not_copied(yard):  # noqa: F811
    hub, _ = yard
    with pytest.raises(Invalid, match="its lists are its own already"):
        _propose(hub, did="Job")
    with pytest.raises(Invalid, match="there is no record type Raft"):
        _propose(hub, did="Raft")
    row = _propose(hub)
    _in_force(hub, "type", {**_source(hub, "type", "Survey"), "scheme": "yardwork"})
    with pytest.raises(Invalid, match="propose this again"):
        _approve(hub, row)
    assert hub.record_type("Survey").data_class == "yardwork" and hub.db.data_classes.get("survey") is None
    assert not hub.authz.read(obj="scheme:survey")


def test_it_is_asked_for_and_approved_on_the_types_access_tab(yard):  # noqa: F811
    hub, _ = yard
    app, tab = _app(hub), "/define/types/Survey/access"
    page = _get(app, "una", tab)[2].decode()
    assert "Give this type its own access" in page and "Give this type its own access" not in _get(app, "una", "/define/types/Job/access")[2].decode()
    code, headers, _ = _post(app, "una", tab + "/own", [("note", "surveys are for the lead")])
    assert code == 303 and headers["Location"] == tab + "?done=proposed"
    page = _get(app, "finn", tab)[2].decode()
    assert "Approve and sign" in page and "shared with Berth holder, Haul-out, Vessel" in page and "surveys are for the lead" in page
    assert "Give this type its own access" not in page                                    # it waits already
    code, headers, _ = _post(app, "finn", "/settings/policy/approve", [("kind", "own_access"), ("key", "Survey"), ("version", "1")])
    assert code == 303 and headers["Location"] == tab + "?done=approved"
    page = _get(app, "una", tab)[2].decode()
    assert "The same lists decide" not in page and "Give this type its own access" not in page and 'name="view"' in page


# ------------------------------------------------------------------------------------------ what named the shared lists
def _jobs_share(hub):
    """Yard jobs under the lists of the rest, and their workflow's first step reading them by that name."""
    _in_force(hub, "type", {**_source(hub, "type", "Job"), "scheme": "berths"})
    doc = _source(hub, "workflow", "yard-job")
    doc["state"][0]["work"][0]["context"] = ["record:berths"]
    _in_force(hub, "workflow", doc)


def _a_job(hub, ids):
    job = hub.create_record(M(hub, "mel"), "Job", {"holder": {"reference": f"Holder/{ids['Holder']}"}, "what": "Refit the galley",
                                                  "asked": "2026-11-04", "stage": "estimating"})
    run = hub.db.runs.find_one({"record": f"Job/{job['id']}"})
    return f"Job/{job['id']}", hub.db.items.find_one({"run_id": run["id"], "step_id": "estimate"})


def test_work_that_reads_the_type_by_the_shared_name_goes_on_and_follows_its_own_lists(yard):  # noqa: F811
    hub, ids = yard
    _jobs_share(hub)
    under_way, item = _a_job(hub, ids)
    row = _propose(hub, did="Job")
    assert any("The work of Yard job goes on" in x for x in hub.policy_words(row)["lines"])
    _approve(hub, row)
    sid = hub.record_type("Job").data_class
    assert sid == "job"
    bo = M(hub, "bo")
    for ref, it in ((under_way, item), _a_job(hub, ids)):       # begun before it, and since
        given = {f"{r['resourceType']}/{r['id']}" for r in hub.engine.context(bo, it["id"])["context"]["record:berths"]}
        assert {ref, f"Holder/{ids['Holder']}"} <= given
    _lists(hub, sid, view=[])                                    # the shipwrights are taken off its own lists
    item = _a_job(hub, ids)[1]
    assert hub.allowed(bo, "view", ("type", "Holder")) and not hub.allowed(bo, "view", ("type", "Job"))
    ok, why = hub.engine.eligibility(bo, hub.engine.item(item["id"]))
    assert not ok and "it needs to read job records" in str(why)
    from nova.visibility import Viewer
    wf = hub.workflow("yard-job")[0]
    assert Viewer(hub, bo).step_visible(wf, "estimate") == (False, ["job"])


def test_a_kind_goes_along_and_one_whose_work_is_written_about_the_type_above_is_not_split_off(yard):  # noqa: F811
    hub, _ = yard
    _in_force(hub, "type", {"id": "TrialSurvey", "extends": "Survey", "label": "Trial survey", "plural": "Trial surveys"})
    row = _propose(hub)
    assert any("its kinds: Trial survey" in x for x in hub.policy_words(row)["lines"])
    _approve(hub, row)
    assert hub.record_type("TrialSurvey").data_class == "survey"
    _jobs_share(hub)
    _in_force(hub, "type", {"id": "Refit", "extends": "Job", "label": "Refit", "plural": "Refits"})
    with pytest.raises(Invalid, match="its work runs Yard job, which is written about Yard job"):
        _propose(hub, did="Refit")


def test_what_a_restriction_withholds_it_goes_on_withholding_from_the_copy(hub):
    ref, liam = _file_of_ellen(hub), M(hub, "liam")
    _lockbox(hub, ref, withhold_classes=["workshop-service"])
    hub.restrictions.reset()
    reading = hub.records.search("Reading", subject=ref, limit=1)[0]
    kept = lambda: (hub.restrictions.mask(liam, reading) or {}).get("whole")   # noqa: E731
    assert kept()
    sid = _own(hub, "Reading", "rana", "amara")
    assert sid == "reading" and hub.record_type("Reading").data_class == sid and kept()
    assert ref in hub.restrictions.masks_for(liam, hub.record_type("Reading"))["subjects"]


# ------------------------------------------------------------------------------------------ an upgrade
def test_an_upgrade_of_the_overlay_leaves_the_copy_and_the_type_that_names_it(tmp_path, monkeypatch):
    hub, edit = _scratch(tmp_path, monkeypatch)
    sid = _own(hub)
    _lists(hub, sid, view=["dock-office"])
    lists = hub.scheme_lists(sid)

    def wider(doc):
        doc["access"]["schemes"]["berths"]["view"] = ["shipwright", "online-desk"]
    edit(wider)
    assert "online-desk" in hub.scheme_lists("berths")["view"]
    assert hub.record_type("Survey").data_class == sid and hub.scheme_lists(sid) == lists
    assert hub.with_copies(["berths"]) == {"berths", sid}
