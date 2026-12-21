"""Who takes a state's work when the work names no role (the removal of the step ``role``): the groups that take the exits
out of its state. An exit lists its own groups in the overlay's ``access.workflows.<id>.exits``; an exit with no list is
taken by the Move list of the record type's scheme. The pick list, the inbox, the refusal ("it needs the ...") and what an
agent may take all read the same groups.

The boatyard (tests/packs/neutral): a yard job is estimated (exit ``estimated``), agreed by the dock office (exits
``go-ahead`` and ``drop``) and then worked by a shipwright (exit ``finished``). Its jobs are in the ``yardwork`` scheme.
"""
import json

import pytest
import shutil


from conftest import M, quiet
from nova import pack as packmod
from nova.hub import Denied, Hub
from test_core_is_neutral import NEUTRAL


def a_yard(tmp_path, monkeypatch, edit, files=None):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "no-modules")
    path = tmp_path / "yard"
    shutil.copytree(NEUTRAL, path)
    doc = json.loads((path / "pack.json").read_text())
    edit(doc)
    (path / "pack.json").write_text(json.dumps(doc, indent=1))
    if files:
        files(path)
    hub = Hub(None, pack=str(path))
    hub.install(str(path))
    return hub, path


def at_the_gate(hub):
    """A job made by the dock office, its estimate done: the open item at the dock office's decision, and its step."""
    from nova.agents.runner import run_all_local
    mel, bo = M(hub, "mel"), M(hub, "bo")
    holder = hub.create_record(mel, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    job = hub.create_record(mel, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull",
                                        "asked": "2026-11-02", "stage": "estimating"})
    run_all_local(hub, log=quiet)
    run = hub.db.runs.find_one({"record": f"Job/{job['id']}"})
    open_item = lambda: hub.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})  # noqa: E731
    return run, open_item


def no_exit_lists(doc):
    """The yard job's exits list nobody; the yardwork scheme's Move list is the dock office alone."""
    doc["access"]["workflows"]["yard-job"].pop("exits", None)
    doc["access"]["schemes"]["yardwork"]["move"] = ["dock-office"]


def test_an_exit_with_no_list_is_taken_by_the_move_list_of_the_records_scheme(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, no_exit_lists)
    mel, bo, una = M(hub, "mel"), M(hub, "bo"), M(hub, "una")
    step = hub.workflow("yard-job")[0].step("estimate")
    assert step.exits == ["estimated"] and hub.exit_groups("yard-job", "estimated") == []
    assert hub.move_groups("Job") == ["dock-office"] and hub.exit_takers("yard-job", "estimated") == ["dock-office"]
    assert hub.work_takers(step) == ["dock-office"] and step.takers == ["dock-office"] and step.role == "dock-office"
    assert hub.allowed(mel, "take", ("exit", "yard-job", "estimated"))
    assert not hub.allowed(bo, "take", ("exit", "yard-job", "estimated")) and not hub.allowed(una, "take", ("exit", "yard-job", "estimated"))
    assert [m["id"] for m in hub.step_holders(step)] == ["mel"]
    assert hub.takes_work(mel, step) and not hub.takes_work(bo, step)


def test_the_pick_list_the_inbox_and_the_refusal_follow_the_move_list(tmp_path, monkeypatch):
    def with_a_person_estimating(doc):
        no_exit_lists(doc)
        doc["access"]["workflows"]["yard-job"]["exits"] = {"go-ahead": ["dock-office"], "drop": ["dock-office"]}
    hub, _ = a_yard(tmp_path, monkeypatch, with_a_person_estimating)
    run, open_item = at_the_gate(hub)
    item = open_item()
    assert item["step_id"] == "estimate"
    mel, bo, una = M(hub, "mel"), M(hub, "bo"), M(hub, "una")
    wf = hub.workflow("yard-job")[0]
    step = wf.step("estimate")
    offered = hub.engine.assignable("yard-job", "Yard job", step)
    assert {p["id"] for p in offered["people"]} == {"mel"}
    assert item["id"] in {i["id"] for i in hub.engine.inbox(mel)} and item["id"] not in {i["id"] for i in hub.engine.inbox(bo)}
    assert hub.engine.eligibility(bo, item)[1] == "it needs the Dock office group"
    assert hub.engine.eligibility(mel, item)[0]
    assert not hub.engine.agents_that_could(step)   # the estimating agent is a shipwright, and no list gives it the work


def test_an_exit_that_lists_groups_is_taken_by_them_and_one_that_lists_none_by_the_move_list_together(tmp_path, monkeypatch):
    def mixed(doc):
        doc["access"]["schemes"]["yardwork"]["move"] = ["yard-lead"]
        doc["access"]["workflows"]["yard-job"]["exits"] = {"go-ahead": ["dock-office"]}   # "drop" lists none
    hub, _ = a_yard(tmp_path, monkeypatch, mixed)
    step = hub.workflow("yard-job")[0].step("agree")
    assert step.exits == ["go-ahead", "drop"]
    assert hub.exit_takers("yard-job", "go-ahead") == ["dock-office"] and hub.exit_takers("yard-job", "drop") == ["yard-lead"]
    assert hub.work_takers(step) == ["dock-office", "yard-lead"]
    mel, una = M(hub, "mel"), M(hub, "una")
    assert hub.allowed(mel, "take", ("exit", "yard-job", "go-ahead")) and not hub.allowed(una, "take", ("exit", "yard-job", "go-ahead"))
    assert hub.allowed(una, "take", ("exit", "yard-job", "drop")) and not hub.allowed(mel, "take", ("exit", "yard-job", "drop"))
    assert {m["id"] for m in hub.step_holders(step)} == {"mel", "una", "finn"}


def test_a_step_given_to_a_named_person_is_taken_by_the_groups_that_take_its_exits_as_any_step_is(tmp_path, monkeypatch):
    from nova.workflows import Step
    hub, _ = a_yard(tmp_path, monkeypatch, no_exit_lists)
    own = Step(id="read", title="Read it", kind="task", assign_to="{{record.holder}}", exits=["estimated"], workflow="yard-job")
    own._resolve = hub.work_takers
    assert hub.exit_takers("yard-job", "estimated") == ["dock-office"]   # the exit is the dock office's to take
    assert own.takers == ["dock-office"] and own.role == "dock-office"   # naming a person does not take the work from the Move list
    assert [m["id"] for m in hub.step_holders(own)] == ["mel"]
    listed = Step(id="read", title="Read it", kind="task", assign_to="{{record.holder}}", exits=["go-ahead"], workflow="yard-job")
    listed._resolve = hub.work_takers
    hub.authz.write([("exit:yard-job/go-ahead", "taker", "group:shipwright#member")])
    hub._defs.pop(("exit takers",), None)
    assert listed.takers == ["shipwright"]   # an exit that lists a group makes the work that group's
    # waits and automations have no takers: nobody takes them by hand
    wait = Step(id="w", title="Wait", kind="wait", exits=["estimated"], workflow="yard-job")
    wait._resolve = hub.work_takers
    assert wait.takers == []


def test_takers_keep_the_order_the_organization_wrote_them_and_the_first_is_the_role_of_the_work(tmp_path, monkeypatch):
    def written(doc):
        doc["access"]["schemes"]["yardwork"]["move"] = ["online-desk", "dock-office"]
        doc["access"]["workflows"]["yard-job"]["exits"] = {"go-ahead": ["yard-lead", "shipwright"], "drop": ["dock-office", "shipwright"]}
    hub, _ = a_yard(tmp_path, monkeypatch, written)
    step = hub.workflow("yard-job")[0].step("agree")
    assert hub.exit_groups("yard-job", "go-ahead") == ["yard-lead", "shipwright"]   # not sorted
    assert hub.work_takers(step) == ["yard-lead", "shipwright", "dock-office"] and step.role == "yard-lead"
    assert hub.move_groups("Job") == ["online-desk", "dock-office"]


# ----------------------------------------------------------------- work given to a named person is limited to those who take it
def the_gate_goes_to(who):
    """The yard job's decision (the dock office agrees the estimate) is given to ``who`` by name (``assign_to``)."""
    def edit(path):
        wf = path / "workflows" / "yard-job.json"
        doc = json.loads(wf.read_text())
        gate = next(w for st in doc["state"] for w in st.get("work", []) if w["id"] == "agree")
        gate["assign_to"] = who
        wf.write_text(json.dumps(doc, indent=1))
    return edit


def given_the_gate(hub):
    """The job made and its estimate done, so the run is at the decision: that item and its step."""
    run, open_item = at_the_gate(hub)
    item = open_item()
    assert item["step_id"] == "estimate", item["step_id"]
    hub.engine.complete(M(hub, "bo"), item["id"], {"hours": 3, "summary": "Two days on the hard"})   # a shipwright estimates
    item = open_item()
    assert item["step_id"] == "agree", item["step_id"]
    return item, hub.workflow("yard-job")[0].step("agree")


def agree_exits_unlisted(move):
    def edit(doc):
        doc["access"]["workflows"]["yard-job"]["exits"].pop("go-ahead")
        doc["access"]["workflows"]["yard-job"]["exits"].pop("drop")
        doc["access"]["schemes"]["yardwork"]["move"] = move
    return edit


def test_work_given_to_a_named_person_whose_exits_list_nothing_is_limited_to_the_move_list(tmp_path, monkeypatch):
    """The decision's exits list no group and the type's Move list is the dock office: una (yard lead, not in the dock office)
    is named for it and is not given it, and does not take it; the dock office has it (``Hub.work_takers``, ``Engine._route``)."""
    hub, _ = a_yard(tmp_path, monkeypatch, agree_exits_unlisted(["dock-office"]), the_gate_goes_to("una"))
    item, step = given_the_gate(hub)
    una, mel = M(hub, "una"), M(hub, "mel")
    assert step.assign_to == "una" and step.exits == ["go-ahead", "drop"]
    assert hub.work_takers(step) == ["dock-office"] and hub.pack.step_takers(step) == ["dock-office"] and step.role == "dock-office"
    assert item["assignee"] is None and item["role"] == "dock-office"   # not given to the person named: they are not in the dock office
    ok, why = hub.engine.eligibility(una, item)
    assert not ok and why == "it needs the Dock office group"
    assert hub.engine.eligibility(mel, item)[0]
    assert item["id"] not in {i["id"] for i in hub.engine.inbox(una)} and item["id"] in {i["id"] for i in hub.engine.inbox(mel)}
    with pytest.raises(Denied):
        hub.engine.decide(una, item["id"], "go-ahead", "no list gives me it")


def test_work_given_to_a_named_person_is_given_to_nobody_when_no_list_and_no_move_list_takes_it(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, agree_exits_unlisted([]), the_gate_goes_to("una"))
    item, step = given_the_gate(hub)
    una = M(hub, "una")
    assert hub.work_takers(step) == [] and hub.pack.step_takers(step) == [] and step.role is None
    assert item["assignee"] is None and item["role"] is None
    assert not hub.engine.eligibility(una, item)[0] and not hub.engine.eligibility(M(hub, "mel"), item)[0]
    assert hub.db.events.find_one({"action": "item.unstaffed", "subject": f"item:{item['id']}"})   # and it is raised, not left unseen
    with pytest.raises(Denied):
        hub.engine.decide(una, item["id"], "go-ahead", "named, but no group may take it")


def test_a_person_named_for_work_takes_only_the_exits_whose_groups_they_are_in(tmp_path, monkeypatch):
    """The decision's two exits list different groups: mel is in the dock office, which takes go-ahead, and is named for the
    decision (he is picked from the union of the lists). He is offered, and takes, go-ahead; drop is the yard lead's, so it is
    not offered to him in the dialog and is refused if he sends it anyway (``Engine._require_exit``)."""
    def two_groups(doc):
        doc["access"]["workflows"]["yard-job"]["exits"].update({"go-ahead": ["dock-office"], "drop": ["yard-lead"]})
    hub, _ = a_yard(tmp_path, monkeypatch, two_groups, the_gate_goes_to("mel"))
    item, step = given_the_gate(hub)
    mel = M(hub, "mel")
    assert item["assignee"] == "mel"
    assert hub.engine.eligibility(mel, item)[0]
    shown = hub.engine.context(mel, item["id"])
    assert shown["step"]["outcomes"] == ["go-ahead"]
    assert next(f for f in shown["fields"] if f["name"] == "outcome")["choices"] == ["go-ahead"]
    with pytest.raises(Denied, match="may not take 'Drop the job': it is for the Yard lead group"):
        hub.engine.decide(mel, item["id"], "drop", "not mine to take")
    assert hub.db.items.get(item["id"])["step_id"] == "agree"   # refused: still at the decision
    hub.engine.decide(mel, item["id"], "go-ahead", "agreed")
    assert hub.db.items.get(item["id"])["step_id"] == "work"


def test_the_record_page_offers_a_named_person_only_the_moves_of_the_exits_they_take(tmp_path, monkeypatch):
    from nova.web.server import App
    def two_groups(doc):
        doc["access"]["workflows"]["yard-job"]["exits"].update({"go-ahead": ["dock-office"], "drop": ["yard-lead"]})
    hub, _ = a_yard(tmp_path, monkeypatch, two_groups, the_gate_goes_to("mel"))
    item, step = given_the_gate(hub)
    raw = hub.records.read("Job", hub.db.runs.get(item["run_id"])["record"].split("/")[1])
    rt = hub.record_type("Job")
    app = App(hub, dev=False)
    moves = app._edge_moves(rt, raw, M(hub, "mel"))
    assert set(moves) == {"working"}   # go-ahead leads to Being worked on; drop (to Dropped) is not his


def test_an_exit_taken_by_everyone_alone_is_offered_to_any_member_who_may_act_on_the_record(tmp_path, monkeypatch):
    """``everyone`` as an exit's only taker once left the step with no group: the inbox listed it to nobody."""
    def by_everyone(doc):
        doc["access"]["workflows"]["yard-job"]["exits"] = {"estimated": ["everyone"]}
    hub, _ = a_yard(tmp_path, monkeypatch, by_everyone)
    run, open_item = at_the_gate(hub)
    item = open_item()
    assert item["step_id"] == "estimate"
    wf = hub.workflow("yard-job")[0]
    step = wf.step("estimate")
    assert hub.work_takers(step) == ["everyone"] and step.role is None
    for m in [m for m in hub.members("person") if m.get("status") == "active"]:
        assert hub.takes_work(m, step), m["id"]
        assert item["id"] in {i["id"] for i in hub.engine.inbox(m)}, m["id"]
        assert hub.engine.eligibility(m, item)[0], (m["id"], hub.engine.eligibility(m, item))
    assert [i["id"] for i in hub.db.items.find({"run_id": run["id"]})] == [item["id"]]   # no "nobody may take it" alert raised
    assert not hub.engine.agents_that_could(step)   # everyone is every person, never an agent
    hub.engine.complete(M(hub, "bo"), item["id"], {"hours": 3, "summary": "Two days on the hard"})   # a shipwright takes it
    assert open_item()["step_id"] != "estimate"


def test_a_move_to_a_step_everyone_alone_takes_offers_every_person_and_requires_a_pick(tmp_path, monkeypatch):
    """The decision after the estimate is taken by everyone alone: finishing the estimate asks who does it, and the pick is required."""
    from nova.hub import Invalid

    def by_everyone(doc):
        doc["access"]["workflows"]["yard-job"]["exits"] = {"go-ahead": ["everyone"], "drop": ["everyone"]}
    hub, _ = a_yard(tmp_path, monkeypatch, by_everyone)
    run, open_item = at_the_gate(hub)
    item = open_item()
    bo = M(hub, "bo")
    wf = hub.workflow("yard-job")[0]
    agree = wf.step("agree")
    assert agree.role is None and hub.everyone_alone_takes(agree)
    people = {m["id"] for m in hub.members("person") if m.get("status") == "active"}
    needed = hub.engine.assignments_needed(hub.engine.run(run["id"]), wf.step("estimate"), "estimated", bo)
    assert [n["key"] for n in needed] == ["yard-job/agree"]
    assert {p["id"] for p in needed[0]["people"]} == people and all(p["kind"] == "person" for p in needed[0]["people"])
    with pytest.raises(Invalid):   # no pick, where one is required
        hub.engine.complete(bo, item["id"], {"hours": 3, "summary": "Two days on the hard"}, assign={}, assign_required=True)
    hub.engine.complete(bo, item["id"], {"hours": 3, "summary": "Two days on the hard"},
                        assign={"yard-job/agree": "una"}, assign_required=True)
    assert open_item()["step_id"] == "agree" and open_item()["assignee"] == "una"
