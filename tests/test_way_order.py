"""When the record moves along a way out that has automations (``docs/workflows.md``, "Edge automations"): after they have
run, also where it is the only way out; a version in force from before keeps the order it came into force with
(``moves_after`` on its row). In the yard of ``test_work_in_places.py``: Finn looks at a chore."""
import copy
import json
import urllib.parse
from pathlib import Path

import pytest

from conftest import M, _workshop, quiet, snapshot_hub, workshop_overlay
from nova import acting, actions, agent_writes, engine, mcp, mcp_moves, remarks, workflows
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
    assert (now.step("look").held, before.step("look").held) == (True, False)   # the automation moves it, not the task's end
    assert (moved_first(now), moved_first(before)) == (set(), {"good"})
    assert order_changes(before, now) == ["The record now moves after the automations on the way “Good”."]
    assert order_changes(now, parsed(doc)) == []


@pytest.mark.parametrize("sign", [False, True])
def test_a_task_on_the_one_way_out_is_that_move_and_holds_it(sign):
    step = parsed(flow(sign=sign)).step("look")
    assert (step.state, step.held) == ("done", True)
    assert not parsed(flow(sign=sign), after=False).step("look").held


def test_a_way_whose_automations_may_send_the_record_elsewhere_is_not_offered_by_hand():
    doc = flow()
    doc["edge"][-1]["do"][0]["refuses"] = True
    assert parsed(doc).step("look").state is None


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
    return built(tmp_path_factory, monkeypatch, "way-order")


@pytest.fixture
def requiring(tmp_path_factory, monkeypatch):
    """The same yard, its chore's move to done requiring the ``verdict``."""
    return built(tmp_path_factory, monkeypatch, "way-order-requires", [{**CHORE["lifecycle"]["transition"][0], "requires": ["verdict"]}])


def built(tmp_path_factory, monkeypatch, key, first=()):
    kind = {**CHORE, "signature": [{"meaning": MEANS}], "field": [*CHORE["field"], {"name": "verdict", "label": "Verdict"}],
            "lifecycle": {**CHORE["lifecycle"], "transition": [*first, *CHORE["lifecycle"]["transition"][1:]]}}

    def edit(doc):
        doc["access"]["workflows"]["yard-chore"] = {"start": ["shipwright", "yard-lead"],
                                                    "exits": {e: ["everyone"] for e in ("look-at", "as-is", "good")}}
    return a_yard(tmp_path_factory.getbasetemp() / key, monkeypatch, key=key, edit=edit,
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
    """``File it`` fails while ``fails`` is true (``refuses``: it answers with a refusal instead); ``seen`` is the chore's
    stage each time it ran."""
    class Filing:
        fails, seen, refuses = True, [], None
    good = engine.CORE_ACTIONS["context.set"]

    def act(eng, run, step, params, actor):
        if step.id == "file":
            Filing.seen.append(stored(eng.hub, run["record"])["stage"])
            if Filing.refuses:
                raise actions.Refusal(Filing.refuses)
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


# ---- a move by hand along the one way out, unsigned: asked for as ever, made once the way's automations have run
def asking(doc=None) -> dict:
    """The way, which the task's page moves by hand too, asks the record's ``verdict``, which the task's own form has."""
    doc = doc or flow()
    doc["edge"][-1].update({"by_hand": True, "asks": ["verdict"]})
    doc["state"][1]["work"][0].update({"moves": ["done"], "fields": [{"name": "note", "type": "text"}, {"name": "verdict", "type": "text"}]})
    return doc


def moves(hub, ref, **more) -> None:
    hub.move_record(M(hub, "finn"), ref, "done", {"verdict": "sound"}, comment="all good", **more)


def last_write(hub, ref) -> dict:
    return hub.db.record_versions.find_one({"type": "Chore", "id": ref.split("/")[1]}, sort=[("version", -1)])


def test_a_move_by_hand_does_the_task_and_is_made_after_the_automation_as_whoever_asked(hub, filing):
    in_force(hub, asking())
    act, ref = filing(hub), looking(hub)
    moves(hub, ref)
    assert act.seen == ["looking"] and stored(hub, ref)["stage"] == "looking" and "verdict" not in stored(hub, ref)
    assert run_of(hub, ref)["steps"]["look"]["state"] == "done"
    act.fails = False
    hub.engine.retry(M(hub, "finn"), run_of(hub, ref)["id"], "file", "unlocked")
    assert (stored(hub, ref)["stage"], stored(hub, ref)["verdict"]) == ("done", "sound")
    made = last_write(hub, ref)
    assert (made["actor"], made["comment"]) == ("finn", "all good")
    assert hub.db.events.count({"action": "record.signed", "subject": ref}) == 0


def test_a_move_by_hand_is_not_made_of_a_record_somebody_else_changed_since(hub, filing):
    in_force(hub, asking())
    act, ref = filing(hub), looking(hub)
    moves(hub, ref)
    hub.update_record(M(hub, "bo"), ref, {**stored(hub, ref), "what": "Scrub"})
    act.fails = False
    hub.engine.retry(M(hub, "finn"), run_of(hub, ref)["id"], "file", "unlocked")
    assert stored(hub, ref)["stage"] == "looking"
    said = (f"{M(hub, 'bo')['name']} changed the record after {M(hub, 'finn')['name']} asked for this move: "
            f"read it again and move it")
    assert run_of(hub, ref)["steps"]["look"]["again"] == said and "sign" not in said and said in told(hub)
    assert hub.db.events.count({"action": "step.move_again", "subject": "step:look"}) == 1
    moves(hub, ref)
    assert (stored(hub, ref)["stage"], stored(hub, ref)["what"]) == ("done", "Scrub")


def test_what_the_way_s_own_automation_writes_does_not_stop_the_move(hub):
    doc = asking(writes("{{run.record}}", ("what", "Filled in")))
    del doc["edge"][-1]["sign"]
    assert changes_signed(parsed(doc)) == []
    in_force(hub, doc)
    ref = looking(hub)
    moves(hub, ref)
    assert (stored(hub, ref)["stage"], stored(hub, ref)["what"]) == ("done", "Filled in")


def test_a_move_by_hand_an_automation_refuses_leaves_the_task_open(hub, filing):
    in_force(hub, asking())
    act, ref = filing(hub), looking(hub)
    act.refuses = "there is no room in the cabinet"
    moves(hub, ref)
    assert stored(hub, ref)["stage"] == "looking"
    look = run_of(hub, ref)["steps"]["look"]
    assert look["state"] == "active" and "no room in the cabinet" in look["again"] and "held_move" not in look
    act.refuses, act.fails = None, False
    moves(hub, ref)
    assert stored(hub, ref)["stage"] == "done"


def test_a_page_s_version_is_asked_of_a_move_by_hand(hub, filing):
    in_force(hub, asking())
    ref = looking(hub)
    with pytest.raises(Invalid, match="Nothing was moved"):
        moves(hub, ref, expected_version="1")
    assert "held_move" not in run_of(hub, ref)["steps"]["look"]


def test_a_way_said_by_hand_is_offered_on_the_record_s_page_a_board_and_the_chat(hub, filing):
    in_force(hub, asking())
    ref = looking(hub)
    finn, rt = M(hub, "finn"), hub.record_type("Chore")
    assert "done" in [m["to"] for m in hub.transition_screen(finn, ref)["may"]]
    assert "done" in App(hub, dev=True)._record_moves(rt, stored(hub, ref), finn)
    way = mcp_moves._way(hub, finn, hub.type_for(rt, stored(hub, ref)), ref, stored(hub, ref), "done")
    assert way["t"]["to"] == "done"


def test_the_one_way_out_is_offered_on_a_board_and_the_chat_and_moves_once_the_automation_has_run(hub, filing):
    in_force(hub, flow())
    act, ref = filing(hub), looking(hub)
    finn, rt = M(hub, "finn"), hub.record_type("Chore")
    offer = App(hub, dev=True)._record_moves(rt, stored(hub, ref), finn)["done"]
    assert offer["how"] == "screen" and offer["href"].startswith("/items/")   # the task has a field to fill in first
    item = offer["href"].split("/")[2]
    assert mcp_moves._way(hub, finn, hub.type_for(rt, stored(hub, ref)), ref, stored(hub, ref), "done")["step"].id == "look"
    assert posted(App(hub, dev=True), f"/items/{item}/complete", note="fine", _back=f"/records/{ref}")[0] == 303
    assert act.seen == ["looking"] and stored(hub, ref)["stage"] == "looking"
    act.fails = False
    hub.engine.retry(finn, run_of(hub, ref)["id"], "file", "unlocked")
    assert stored(hub, ref)["stage"] == "done"


def test_a_task_done_by_its_own_form_writes_what_the_way_asks(hub, filing):
    in_force(hub, asking())
    act, ref = filing(hub), looking(hub)
    act.fails = False
    answer(hub, ref, "finn", note="fine", verdict="sound")
    assert (stored(hub, ref)["stage"], stored(hub, ref)["verdict"]) == ("done", "sound")


@pytest.mark.parametrize("filled", [True, False])
def test_a_field_the_move_requires_is_asked_of_the_task_s_form_unless_an_automation_writes_it(requiring, filled):
    doc = asking()
    if filled:
        doc["edge"][-1]["do"] = [{"id": "file", "title": "Fill it in", "action": "record.update",
                                  "params": {"ref": "{{run.record}}", "set": {"verdict": "filled"}}}]
    in_force(requiring, doc)
    ref = looking(requiring)
    if filled:
        answer(requiring, ref, "finn", note="fine")
        assert (stored(requiring, ref)["stage"], stored(requiring, ref)["verdict"]) == ("done", "filled")
    else:
        with pytest.raises(Invalid, match="(?i)verdict"):
            answer(requiring, ref, "finn", note="fine")


def posted(app, path, **values):
    return app.handle("POST", path, {"cookie": "nova_as=finn", "sec-fetch-site": "same-origin",
                                     "content-type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(values).encode())


def page_after(app, ref) -> str:
    return app.handle("GET", "/records/" + ref, {"cookie": "nova_as=finn", "sec-fetch-site": "same-origin"}, b"")[2].decode()


@pytest.mark.parametrize("waits", [False, True])
def test_whoever_moved_it_reads_where_the_record_is(hub, filing, monkeypatch, waits):
    in_force(hub, asking())
    act, ref = filing(hub), looking(hub)
    act.fails = False
    if waits:   # as a block or an own action does: a worker runs it, after the click
        def queued(run, wf, step, actor, cause):
            run["steps"][step.id] = {"state": "queued"}
            hub.engine._save(run)
        monkeypatch.setattr(hub.engine, "_in_background", lambda run, step: step.id == "file")
        monkeypatch.setattr(hub.engine, "_queue_job", queued)
    app = App(hub, dev=True)
    code = posted(app, f"/records/{ref}/move", to="done", verdict="sound", _comment="all good")[0]
    assert code == 303
    after = page_after(app, ref)
    if waits:
        assert stored(hub, ref)["stage"] == "looking" and act.seen == []
        assert "Look at it: done. “Sweep” moves to Done once “File it” has run." in after
    else:
        assert stored(hub, ref)["stage"] == "done" and "Look at it: done. “Sweep” is now Done." in after
    assert "Look at it: done." not in page_after(app, ref)   # said once


def test_an_agent_s_words_from_outside_move_nothing_by_a_kept_move(hub, filing, monkeypatch):
    in_force(hub, asking())
    act, ref = filing(hub), looking(hub)
    act.fails = False
    monkeypatch.setattr(hub.engine, "_outside_work_behind", lambda run, step: True)
    moves(hub, ref)
    assert stored(hub, ref)["stage"] == "looking" and hub.db.events.count({"action": "step.not_moved"}) == 1


@pytest.fixture
def typed(tmp_path_factory, monkeypatch):
    """The same yard, its chore's type writing the move from looking to done itself, as a person's own."""
    return built(tmp_path_factory, monkeypatch, "way-order-typed", [{"from": ["looking"], "to": "done", "label": "By hand"}])


def test_a_way_with_a_condition_that_only_a_task_s_moves_names_does_the_task_and_moves_after_the_automation(typed, filing):
    hub = typed
    doc = flow()
    doc["edge"][-1]["when"] = "record.what == 'Sweep'"
    doc["state"][1]["work"][0]["moves"] = ["done"]
    now = parsed(doc)
    assert (now.step("look").state, now.step("look").held, moved_first(now)) == ("done", True, set())
    in_force(hub, doc)
    act, ref = filing(hub), looking(hub)
    act.fails = False
    hub.move_record(M(hub, "finn"), ref, "done", comment="seen")
    assert act.seen == ["looking"] and stored(hub, ref)["stage"] == "done"
    assert run_of(hub, ref)["steps"]["look"]["state"] == "done" and run_of(hub, ref)["status"] == "completed"


def test_the_chat_s_answer_to_a_move_says_which_automation_it_moves_after(hub, filing, monkeypatch):
    in_force(hub, flow())
    act, ref = filing(hub), looking(hub)

    def queued(run, wf, step, actor, cause):   # as a block or an own action does: a worker runs it later
        run["steps"][step.id] = {"state": "queued"}
        hub.engine._save(run)
    monkeypatch.setattr(hub.engine, "_in_background", lambda run, step: step.id == "file")
    monkeypatch.setattr(hub.engine, "_queue_job", queued)
    said = mcp.call_tool(hub, "organization", M(hub, "finn"), "move_chore",
                         {"id": ref.split("/")[1], "version": str(stored(hub, ref)["meta"]["versionId"]), "to": "done"})
    out = said["content"][0]["text"]
    assert not said.get("isError") and act.seen == [] and stored(hub, ref)["stage"] == "looking"
    assert "“Sweep” moves to Done once “File it” has run" in out, out
    assert said["structuredContent"]["note"] == "“Sweep” moves to Done once “File it” has run"


@pytest.mark.parametrize("page", [True, False])
def test_a_signed_move_asked_for_at_a_page_reads_an_agent_s_words_when_it_is_made_later(hub, filing, page):
    """Made by what is on no page (a retry), it still counts as asked for at one; asked with a token, the agent's mark stays."""
    in_force(hub, flow(sign=True))
    act, ref = filing(hub), looking(hub)
    agent_writes.mark(hub, ref, by="an agent", step="Write it", run="none", fields=["what"], words=False)
    with acting.at_a_page(M(hub, "finn") if page else None):
        signs(hub, ref)
    assert stored(hub, ref)["stage"] == "looking" and agent_writes.mark_of(hub.records.read(*ref.split("/")))
    act.fails = False
    hub.engine.retry(M(hub, "finn"), run_of(hub, ref)["id"], "file", "unlocked")
    assert stored(hub, ref)["stage"] == "done" and (agent_writes.mark_of(hub.records.read(*ref.split("/"))) is None) is page
