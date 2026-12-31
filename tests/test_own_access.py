"""A record type that was given a copy of the access lists it shared, in a Nova to core contract 1.350 (issue 414). No copy is made
now (#782): a proposal that waited is closed at the upgrade. A copy that was made is read as it was: a change to it or to the shared
lists changes only its own, and what named the shared lists goes on holding for the type, a step that reads its records and a
restriction that withholds them.

The boatyard: a holder, their vessel, its survey and a haul-out share the lists ``berths``; a yard job has ``yardwork`` alone. una
(its owner) and finn own policy; bo is a shipwright, who views what is under ``berths``; mel is of the dock office, who changes it."""

import json
import shutil

import pytest

from conftest import copied_lists_from_before, dms_org, kept_by_schemes, M, own_access_asked_before
from nova import pack as packmod
from nova import remarks
from nova.access_edit import ACTIONS
from nova.hub import Invalid
from nova.policy import OWN_ACCESS_GONE
from test_core_is_neutral import yard as built_yard  # noqa: F401
from test_pack_policy_edits import _scratch
from test_rules import _file_of_ellen, _lockbox
from test_type_hand_over import made, mods, organization, to_two, upgrade  # noqa: F401  (a module that hands its dens over to another)

TYPES = ("Holder", "Vessel", "Survey", "Haulout", "Job")


@pytest.fixture
def yard(built_yard, monkeypatch):  # noqa: F811
    """The boatyard where a type still goes by its scheme: what is tried here is how a scheme's lists are changed."""
    kept_by_schemes(built_yard[0], monkeypatch)
    return built_yard


def _own(hub, did="Survey", by="una", approved_by="finn"):
    return copied_lists_from_before(hub, did, by, approved_by)


def _lists(hub, sid, by="una", approved_by="finn", **lists):
    row = hub.propose_access(M(hub, by), ("scheme", sid), lists)
    hub.approve_policy(M(hub, approved_by), "access", row["key"], row["version"])


def _who_may(hub, types=TYPES) -> dict:
    return {(m["id"], a, t): hub.allowed(m, a, ("type", t)) for m in hub.members() for a in ACTIONS for t in types}


def _in_force(hub, kind, doc, by="una", approved_by="finn"):
    if kind == "workflow":
        v = hub.propose_workflow(M(hub, by), json.dumps(doc))["version"]
        hub.approve_workflow(M(hub, approved_by), doc["id"], v)
    else:
        hub.approve(M(hub, approved_by), kind, doc["id"], hub.propose(kind, M(hub, by), json.dumps(doc))["version"])


def _source(hub, kind, did) -> dict:
    return remarks.raw(hub._active_row(kind, did)["source"])


# ------------------------------------------------------------------------------------------ the copy
def test_a_copy_that_was_made_says_the_same_as_the_shared_lists_and_is_the_type_s_alone(yard):  # noqa: F811
    hub, _ = yard
    before = _who_may(hub)
    assert _own(hub) == "survey" and hub.scheme_lists("survey") == hub.scheme_lists("berths") and _who_may(hub) == before
    assert {t: hub.record_type(t).data_class for t in TYPES} == {
        "Holder": "berths", "Vessel": "berths", "Survey": "survey", "Haulout": "berths", "Job": "yardwork"}


def test_a_proposal_that_waits_is_closed_at_the_upgrade_and_its_author_is_told(yard):  # noqa: F811
    hub, _ = yard
    before, row = _who_may(hub), own_access_asked_before(hub, "Survey", "una")
    assert hub.policy_words(row) == {"title": "Give Survey records their own access", "lines": [OWN_ACCESS_GONE]}
    with pytest.raises(Invalid, match="said in permission specifications now"):   # not approved, whenever it is tried
        hub.approve_policy(M(hub, "finn"), "own_access", "Survey", 1)
    hub.keep_groups()
    closed = hub.db.policy_changes.get(row["_id"])
    assert closed["status"] == "withdrawn" and not hub.policy_waiting("own_access") and not hub.waiting_approvals(M(hub, "finn"))
    said = hub.db.events.find_one({"action": "policy.withdrawn", "subject": "policy:own_access:Survey"})
    assert said["data"]["reason"] == OWN_ACCESS_GONE
    told = [x for x in hub.db.items.find({"assignee": "una", "kind": "notice"}) if "was closed" in str(x)]
    assert len(told) == 1 and "permission specifications" in str(told[0])
    with pytest.raises(Invalid, match="only a proposed change"):
        hub.withdraw_policy(M(hub, "una"), "own_access", "Survey", 1)
    assert hub.record_type("Survey").data_class == "berths" and hub.db.data_classes.get("survey") is None and _who_may(hub) == before
    seen = hub.db.events.count()
    hub.keep_groups()
    assert hub.db.events.count() == seen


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
    sid = _own(hub, "Job")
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


def test_a_kind_goes_along_with_the_copy(yard):  # noqa: F811
    hub, _ = yard
    _in_force(hub, "type", {"id": "TrialSurvey", "extends": "Survey", "label": "Trial survey", "plural": "Trial surveys"})
    _own(hub)
    assert hub.record_type("TrialSurvey").data_class == "survey"


def test_what_a_restriction_withholds_it_goes_on_withholding_from_the_copy(hub, monkeypatch):
    kept_by_schemes(hub, monkeypatch)
    ref, liam = _file_of_ellen(hub), M(hub, "liam")
    _lockbox(hub, ref, withhold_classes=["workshop-service"])
    hub.restrictions.reset()
    reading = hub.records.search("Reading", subject=ref, limit=1)[0]
    kept = lambda: (hub.restrictions.mask(liam, reading) or {}).get("whole")   # noqa: E731
    assert kept()
    sid = _own(hub, "Reading", "rana", "amara")
    assert sid == "reading" and hub.record_type("Reading").data_class == sid and kept()
    assert ref in hub.restrictions.masks_for(liam, hub.record_type("Reading"))["subjects"]


def _errand(hub, **asked):
    """A type of its own under the shared lists, with a field ``asked``; and the workflow about it with one step of a block."""
    _in_force(hub, "type", {"id": "Errand", "label": "Errand", "plural": "Errands", "scheme": "berths", "title": "what", "field": [
        {"name": "what", "type": "string", "required": True}, {"name": "asked", "type": "string", **asked}]})


def _block(hub, **doc):
    out = hub.propose_block(M(hub, "una"), json.dumps({"id": "say-it", "title": "Say it", "output": [{"name": "said", "type": "string"}], **doc}), "x")
    hub.approve_block(M(hub, "finn"), out["block_id"], out["version"])


def test_an_agents_block_that_takes_the_record_goes_on_where_the_step_names_the_shared_lists(yard):  # noqa: F811
    hub, _ = yard
    _errand(hub)
    _block(hub, runtime="prompt", prompt="Say it again: {{record.what}}", record=[{"name": "what", "type": "string"}])
    flow = {"id": "say-errand", "title": "Say errand", "record": "Errand", "trigger": {}, "start": {"to": "asking"}, "state": [
        {"id": "asking", "label": "Asking", "work": [{"id": "say", "title": "Say it", "kind": "task", "block": "say-it", "context": ["record:berths"]}]},
        {"id": "done", "label": "Done", "terminal": True}], "edge": [{"id": "ok", "from": "asking", "to": "done", "label": "Go on"}]}
    _in_force(hub, "workflow", flow)
    assert _own(hub, "Errand") == "errand"
    _in_force(hub, "workflow", {**flow, "title": "Say the errand"})      # and its text is still good as it stands


# ------------------------------------------------------------------------------------------ an upgrade
def test_a_modules_type_is_given_its_own_and_the_modules_next_version_waits_to_be_approved(hub, tmp_path, monkeypatch):
    dms_org(hub)
    kept_by_schemes(hub, monkeypatch)
    rana, amara = M(hub, "rana"), M(hub, "amara")
    before = _who_may(hub, ("Document", "DocumentFolder"))
    sid = _own(hub, "Document", "rana", "amara")
    assert sid == "document" and hub.record_type("DocumentFolder").data_class == "documents"
    assert _who_may(hub, ("Document", "DocumentFolder")) == before
    _lists(hub, sid, "rana", "amara", view=["document-controller"])
    lists, now = hub.scheme_lists(sid), _who_may(hub, ("Document",))
    root = tmp_path / "modules"          # the module's next version says something else of the type
    shutil.copytree(packmod.MODULES_DIR / "dms", root / "dms")
    for at, change in ((root / "dms/types/Document.json", lambda d: d.update(plural="Kept documents")),
                       (root / "dms/module.json", lambda d: d["module"].update(version=str(int(d["module"]["version"]) + 1)))):
        doc = remarks.raw(at.read_text())
        change(doc)
        at.write_text(json.dumps(doc))
    monkeypatch.setattr(packmod, "MODULES_DIR", root)
    hub.approve_module_code(amara, "dms")
    got = hub.upgrade_module(rana, "dms")
    assert "type Document" in got["plan"]["kept"]
    assert hub.record_type("Document").data_class == sid and hub.scheme_lists(sid) == lists and _who_may(hub, ("Document",)) == now
    (waits,) = [p for p in got["proposed"] if p["id"] == "Document"]     # its text names the shared lists: whoever approves it is told
    assert any("Its records move from the document to the documents scheme" in x for x in hub.impact("type", "Document", waits["version"]))


def _named(tid, scheme, *fields, **more):
    return {"id": tid, "label": tid, "plural": f"{tid}s", "scheme": scheme, "title": "{name}",
            "field": [{"name": "name", "type": "string", "required": True}, *fields], **more}


def test_a_copy_goes_on_following_the_shared_lists_once_a_module_hands_them_over(tmp_path, mods, monkeypatch):  # noqa: F811
    """The lists ``dens`` are another module's from an upgrade on, as ``rooms``. A locker, a type of the organization's, shared them and
    has a copy: what named ``dens``, before or since, still holds for it."""
    hub, both = organization(tmp_path), ("lee", "kai")
    kept_by_schemes(hub, monkeypatch)
    of = {"name": "client", "type": "reference", "target": ["Client"], "rel": "subject"}
    for doc in (_named("Client", "papers", extends="Subject"), _named("Locker", "dens", of),
                {**_named("Dens", "papers"), "key": "DEEP", "label": "Deep place", "plural": "Deep places"},
                _named("Wish", "tags", of, {"name": "withheld", "type": "string", "list": True}, extends="Restriction",
                       base={"subject": "client", "classes": "withheld"})):
        _in_force(hub, "type", doc, *both)
    _in_force(hub, "workflow", {"id": "look-in", "title": "Look in it", "record": "Locker", "trigger": {}, "start": {"to": "looking"}, "state": [
        {"id": "looking", "label": "Looking", "work": [{"id": "look", "title": "Look", "kind": "task", "persons_only": True,
                                                                 "context": ["record:dens"]}]},
        {"id": "looked", "label": "Looked", "terminal": True}], "edge": [{"id": "ok", "from": "looking", "to": "looked"}]}, *both)
    lee, mia = M(hub, "lee"), M(hub, "mia")
    client = made(hub.create_record(lee, "Client", {"name": "Harbour Rowing"}))
    locker = hub.create_record(lee, "Locker", {"name": "By the door", "client": {"reference": client}})
    wish = made(hub.create_record(lee, "Wish", {"name": "Not the lockers", "client": {"reference": client}, "withheld": ["dens"]}))
    assert _own(hub, "Locker", *both) == "locker"
    may = _who_may(hub, ("Locker",))

    def holds(shared):
        step = hub.workflow("look-in")[0].step("look")
        assert step.context == [f"record:{shared}"] and step.gives(shared) == step.schemes == {shared, "locker"}
        hub.restrictions.reset()
        assert hub.read_record(lee, wish)["withheld"] == ["dens"]                 # as it was written
        assert hub.restrictions.masks_for(mia, hub.record_type("Locker"))["subjects"] == {client}
        assert hub.restrictions.mask(mia, hub.records.read("Locker", locker["id"]))["whole"]
        assert hub.record_type("Locker").data_class == "locker" and _who_may(hub, ("Locker",)) == may
    holds("dens")
    to_two(mods)
    upgrade(hub)
    assert hub.renamed_scheme("dens") == "rooms" and hub.record_type("Room").data_class == "rooms"
    holds("rooms")


def test_an_upgrade_of_the_overlay_leaves_the_copy_and_the_type_that_names_it(tmp_path, monkeypatch):
    hub, edit = _scratch(tmp_path, monkeypatch)
    kept_by_schemes(hub, monkeypatch)
    sid = _own(hub)
    _lists(hub, sid, view=["dock-office"])
    lists = hub.scheme_lists(sid)

    def wider(doc):
        doc["access"]["schemes"]["berths"]["view"] = ["shipwright", "online-desk"]
    edit(wider)
    assert "online-desk" in hub.scheme_lists("berths")["view"]
    assert hub.record_type("Survey").data_class == sid and hub.scheme_lists(sid) == lists
    assert hub.with_copies(["berths"]) == {"berths", sid}
