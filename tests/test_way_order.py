"""When the record moves along a way out that has automations (``docs/workflows.md``, "Edge automations"): after they have
run, also where it is the only way out; a version in force from before keeps the order it came into force with
(``moves_after`` on its row). In the yard of ``test_work_in_places.py``: Finn looks at a chore."""
import copy
import json
from pathlib import Path

import pytest

from conftest import M, _workshop, quiet, snapshot_hub, workshop_overlay
from nova import engine, remarks, workflows
from nova.agents.runner import run_all_local
from nova.hub import Invalid
from nova.states import changes_signed, moved_first, order_changes
from nova.web.server import App
from test_work_in_places import CHORE, DOCK, FLOW, RACK, a_yard, chore, make, stored

MEANS = "I looked at it"


def flow(sign=False, label="Good") -> dict:
    """The chore's workflow with one way out of ``looking``, which has an automation."""
    doc = copy.deepcopy(FLOW)
    doc["edge"] = [e for e in doc["edge"] if e["id"] in ("look-at", "as-is")]
    doc["edge"].append({"id": "good", "label": label, "from": "looking", "to": "done", **({"sign": MEANS} if sign else {}),
                        "do": [{"id": "file", "title": "File it", "action": "context.set", "params": {"filed": True}}]})
    return doc


def parsed(doc, after=True):
    return workflows.parse(json.dumps(doc), after=after)


# ---- the rule, with no database
@pytest.mark.parametrize("skill", [None, "workshop-intake-review"])
def test_the_task_s_end_moves_nothing_on_a_way_with_automations(skill):
    doc = flow()
    if skill:
        doc["state"][1]["work"][0]["skill"] = skill
    now, before = parsed(doc), parsed(doc, after=False)
    assert now.step("look").state is None and before.step("look").state == "done"
    assert (moved_first(now), moved_first(before)) == (set(), {"good"})
    assert order_changes(before, now) == ["The record now moves after the automations on the way “Good”."]
    assert order_changes(now, parsed(doc)) == []


def test_a_signed_task_keeps_its_move_and_holds_it():
    step = parsed(flow(sign=True)).step("look")
    assert (step.state, step.held) == ("done", True)
    assert not parsed(flow(sign=True), after=False).step("look").held


def test_a_way_with_no_automation_is_as_it_was():
    doc = flow()
    del doc["edge"][-1]["do"]
    assert parsed(doc).step("look").state == parsed(doc, after=False).step("look").state == "done"


def test_a_version_never_in_force_is_read_in_the_new_order():
    rows = [{"status": "proposed"}, {"status": "draft"}, {"status": "active"}, {"status": "retired"},
            {"status": "active", "moves_after": True}]
    assert [workflows.moves_after(r) for r in rows] == [True, True, False, False, True]


def test_no_text_may_say_the_order():
    with pytest.raises(workflows.DefinitionError) as bad:
        parsed({**flow(), "moves_after": True})
    assert "moves_after" in " ".join(bad.value.problems)


def test_the_shipped_workflows_that_read_differently_in_the_two_orders():
    """These move their record after the automation in a version that comes into force from now; another one found is
    named here on purpose."""
    root, found = Path(__file__).parent.parent, {}
    for path in [*root.glob("modules/**/workflows/*.json"), *root.glob("overlays/**/workflows/*.json"),
                 *root.glob("nova/**/workflows/*.json")]:
        doc = remarks.loads(path.read_text())
        if "state" not in doc:
            continue
        try:
            now, before = workflows.parse(path.read_text()), workflows.parse(path.read_text(), after=False)
        except workflows.DefinitionError:
            continue
        if ways := moved_first(before):
            assert not moved_first(now), path
            found[doc["id"]] = sorted(ways)
    assert found == {"dms-document-fill": ["fill"], "dms-template-fill": ["fill"]}


# ---- in an organization
@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    kind = {**CHORE, "signature": [{"meaning": MEANS}],
            "lifecycle": {**CHORE["lifecycle"], "transition": CHORE["lifecycle"]["transition"][1:]}}

    def edit(doc):
        doc["access"]["workflows"]["yard-chore"] = {"start": ["shipwright", "yard-lead"],
                                                    "exits": {e: ["everyone"] for e in ("look-at", "as-is", "good")}}
    return a_yard(tmp_path_factory.getbasetemp() / "way-order", monkeypatch, key="way-order", edit=edit,
                  files={"types/Dock.json": DOCK, "types/Rack.json": RACK, "types/Chore.json": kind, "workflows/yard-chore.json": FLOW})


def in_force(hub, doc) -> int:
    version = hub.propose_workflow(M(hub, "una"), json.dumps(doc), "the way out")["version"]
    hub.approve_workflow(M(hub, "finn"), doc["id"], version)
    return version


def from_before(hub, version) -> None:
    """The version as one approved before there was any order to keep: its row says nothing of it."""
    hub.db.workflow_versions.update({"workflow_id": "yard-chore", "version": version}, {"$unset": {"moves_after": ""}}, many=True)
    hub._defs_reset()


def looking(hub) -> str:
    """A chore that waits for Finn's look."""
    ref = chore(hub, make(hub, "Dock", name="Website"))
    answer(hub, ref, "bo", who="bo", outcome="look-at")
    assert stored(hub, ref)["stage"] == "looking"
    return ref


def run_of(hub, ref) -> dict:
    return next(r for r in hub.db.runs.find({"record": ref}) if "look" in r["steps"])


def answer(hub, ref, by, **values) -> None:
    (run,) = hub.db.runs.find({"record": ref, "status": "running"})
    (item,) = hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}, "kind": "task"})
    hub.engine.complete(M(hub, by), item["id"], values)


@pytest.fixture
def filing(monkeypatch):
    """``File it`` fails while ``fails`` is true; ``seen`` is the chore's stage each time it ran."""
    class Filing:
        fails, seen = True, []
    good = engine.CORE_ACTIONS["context.set"]

    def act(eng, run, step, params, actor):
        if step.id == "file":
            Filing.seen.append(stored(eng.hub, run["record"])["stage"])
            if Filing.fails:
                raise ValueError("the cabinet is locked")
        return good(eng, run, step, params, actor)
    Filing.seen = []

    def patch(hub):
        monkeypatch.setitem(engine.CORE_ACTIONS, "context.set", act)
        if "context.set" in hub.pack.actions:
            monkeypatch.setitem(hub.pack.actions, "context.set", act)
        return Filing
    return patch


def told(hub) -> str:
    return " ".join(str(n) for n in hub.db.items.find({"kind": "notice"}))


def test_a_version_coming_into_force_says_so_on_its_row_and_its_approval(hub, filing):
    version = in_force(hub, flow())
    assert hub.db.workflow_versions.get(f"yard-chore@{version}")["moves_after"] is True
    said = hub.db.events.find_one({"action": "workflow.approved", "subject": "workflow:yard-chore", "data.version": version})
    assert said["data"]["moves_after"] is True


def test_the_record_moves_once_the_automation_has_run_also_when_it_is_tried_again(hub, filing):
    in_force(hub, flow())
    act, ref = filing(hub), looking(hub)
    answer(hub, ref, "finn", note="fine")
    assert act.seen == ["looking"] and stored(hub, ref)["stage"] == "looking"
    assert "The record did not move." in told(hub)
    page = App(hub)._activity_html(M(hub, "finn"), ref, "/records/" + ref)
    assert "The record did not move: it is still looking" in page
    act.fails = False
    hub.engine.retry(M(hub, "finn"), run_of(hub, ref)["id"], "file", "unlocked")
    assert act.seen == ["looking", "looking"] and stored(hub, ref)["stage"] == "done"


def test_a_version_in_force_from_before_keeps_its_order_and_so_does_its_run(hub, filing):
    old = in_force(hub, flow())
    from_before(hub, old)
    act, ref = filing(hub), looking(hub)
    new = hub.propose_workflow(M(hub, "una"), json.dumps(flow(label="Very good")), "the next one")["version"]
    wf = hub.workflow("yard-chore", new)[0]
    assert order_changes(hub.workflow("yard-chore")[0], wf) == ["The record now moves after the automations on the way “Very good”."]
    hub.approve_workflow(M(hub, "finn"), "yard-chore", new)
    answer(hub, ref, "finn", note="fine")   # begun on the version from before
    assert act.seen == ["done"] and stored(hub, ref)["stage"] == "done"
    assert "The record is in “Done”." in told(hub) and "The record did not move." not in told(hub)
    page = App(hub)._activity_html(M(hub, "finn"), ref, "/records/" + ref)
    assert "The record is done." in page and "did not move" not in page
    later = looking(hub)
    answer(hub, later, "finn", note="fine")
    assert act.seen[-1] == "looking" and stored(hub, later)["stage"] == "looking"


def test_an_agent_s_task_moves_nothing_before_the_automation(monkeypatch):
    """The workshop's intake: an agent reviews, and its one way out asks the customer for what is missing."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    h = snapshot_hub("workshop", workshop_overlay(), _workshop)
    seen, good = [], engine.CORE_ACTIONS["message.send"]

    def act(eng, run, step, params, actor):
        if step.id != "ask-for-missing":
            return good(eng, run, step, params, actor)
        seen.append((run["record"], stored(eng.hub, run["record"])["status"]))
        raise ValueError("the portal is shut")
    monkeypatch.setitem(engine.CORE_ACTIONS, "message.send", act)
    if "message.send" in h.pack.actions:
        monkeypatch.setitem(h.pack.actions, "message.send", act)
    run_all_local(h, log=quiet)
    assert seen and all(status == stored(h, ref)["status"] for ref, status in seen)
    assert not {stored(h, ref)["status"] for ref, _ in seen} & {"checked"}


def signs(hub, ref, **values) -> None:
    hub.move_record(M(hub, "finn"), ref, "done", signature=MEANS, **values)


def test_a_signed_move_is_made_after_the_automation_by_whoever_signed(hub, filing):
    in_force(hub, flow(sign=True))
    act, ref = filing(hub), looking(hub)
    with pytest.raises(Invalid, match="signed"):
        answer(hub, ref, "finn", note="fine")   # Done is no signature
    signs(hub, ref)
    assert act.seen == ["looking"] and stored(hub, ref)["stage"] == "looking"
    assert hub.db.events.count({"action": "step.failed", "subject": "step:look"}) == 0   # the task's end tried no move
    act.fails = False
    hub.engine.retry(M(hub, "finn"), run_of(hub, ref)["id"], "file", "unlocked")
    assert stored(hub, ref)["stage"] == "done"
    moved = hub.db.record_versions.find_one({"type": "Chore", "id": ref.split("/")[1]}, sort=[("version", -1)])
    assert moved["actor"] == "finn"
    assert hub.db.events.count({"action": "record.signed", "subject": ref, "actor": "finn"}) == 1


def test_a_signed_move_is_not_made_of_a_record_somebody_else_changed_since(hub, filing):
    in_force(hub, flow(sign=True))
    act, ref = filing(hub), looking(hub)
    signs(hub, ref)
    hub.update_record(M(hub, "bo"), ref, {**stored(hub, ref), "what": "Scrub"})
    act.fails = False
    hub.engine.retry(M(hub, "finn"), run_of(hub, ref)["id"], "file", "unlocked")
    assert stored(hub, ref)["stage"] == "looking"
    assert run_of(hub, ref)["steps"]["look"]["again"] == (
        f"{M(hub, 'bo')['name']} changed the record after {M(hub, 'finn')['name']} signed it: read it again and sign")
    signs(hub, ref)
    assert stored(hub, ref)["stage"] == "done" and act.seen == ["looking", "looking"]


def writes(ref, value) -> dict:
    """The signed way, its automation writing ``what`` on the record ``ref``."""
    doc = flow(sign=True)
    doc["edge"][-1]["do"] = [{"id": "file", "title": "Fill it in", "action": "record.update",
                              "params": {"ref": ref, "set": {value[0]: value[1]}}}]
    return doc


def test_a_fill_between_the_signature_and_the_move_asks_for_a_new_signature(hub):
    in_force(hub, writes("{{run.record}}", ("what", "Filled in")))
    ref = looking(hub)
    signs(hub, ref)
    said = f"“Fill it in” changed the record after {M(hub, 'finn')['name']} signed it: read it again and sign"
    assert (stored(hub, ref)["stage"], stored(hub, ref)["what"]) == ("looking", "Filled in")
    assert run_of(hub, ref)["steps"]["look"]["again"] == said
    (item,) = hub.db.items.find({"run_id": run_of(hub, ref)["id"], "status": "open", "kind": "task"})
    assert f"{said}." in hub.engine.warnings(M(hub, "finn"), run_of(hub, ref), hub.workflow("yard-chore")[0].step("look"))
    assert said in told(hub)
    signs(hub, ref)   # what it says now; the fill is done and is not made again
    assert stored(hub, ref)["stage"] == "done"


def test_an_automation_that_writes_another_record_lets_the_signed_move_through(hub):
    in_force(hub, writes("{{record.owned_by.reference}}", ("name", "Web")))
    ref = looking(hub)
    signs(hub, ref)
    assert stored(hub, ref)["stage"] == "done"


def test_the_check_warns_of_an_automation_that_writes_what_is_signed():
    said = changes_signed(parsed(writes("{{run.record}}", ("what", "x"))))
    assert said == ["“Fill it in” changes what is signed on the way “Good”: put it before the signature."]
    assert changes_signed(parsed(writes("{{record.owned_by.reference}}", ("name", "x")))) == []
    assert changes_signed(parsed(flow(sign=True))) == []

def test_the_details_of_an_automation_say_when_it_runs(hub):
    def said():
        return json.dumps(App(hub).flow_details(hub.workflow("yard-chore")[0])["edges"]["good"], ensure_ascii=False)
    version = in_force(hub, flow())
    assert "Before the record moves" in said() and "Then the record moves to Done" in said()
    from_before(hub, version)
    assert "After the record has moved" in said() and "Then the record moves" not in said()


def test_the_approver_reads_that_the_record_now_waits(hub):
    from_before(hub, in_force(hub, flow()))
    hub.propose_workflow(M(hub, "una"), json.dumps(flow(label="Very good")), "the next one")
    versions = hub.versions("yard-chore")
    (proposed,) = [v for v in versions if v["status"] == "proposed"]
    words, _ = App(hub)._what_changes(proposed, versions, "")
    assert "The record now moves after the automations on the way “Very good”." in words


def test_what_is_kept_by_a_text_is_kept_by_its_order_too():
    now, before = parsed(flow()), parsed(flow(), after=False)
    assert now.moves_order() != before.moves_order()
    assert parsed(flow(sign=True)).moves_order() != parsed(flow(sign=True), after=False).moves_order()


@pytest.mark.parametrize("sent_back", [None, {"error": Invalid("say more")}])
def test_the_strip_of_a_record_with_waiting_work_opens_also_after_a_form_was_sent_back(hub, sent_back):
    in_force(hub, flow())
    ref = looking(hub)
    req = {"me": M(hub, "finn"), "query": {}, "path": "/" + ref, **({"_work": sent_back} if sent_back else {})}
    page = App(hub, dev=True).page_record(req, *ref.split("/"))
    assert "Look at it" in str(page)
