"""An input of a workflow's start form may hold the value of a field kept in an access scheme of its own: its default reads the
field, or the workflow writes it there. Someone who may not read the field sees nothing of it in the run, in a step that was
given it, or in what is said of either. On a visit, as in ``test_own_action_withheld``: its reason is kept from the front desk
(jo) and the workshop manager (rana, a policy owner), and the technician (amara) reads it."""
import json

import pytest
from conftest import M, notices_told, set_access
from test_own_action_withheld import ASKS, SECRET, TELLS, a_visit, flow, get, look_action, notices, page_of, post, \
    ran_of, unreadable_workflow
from test_own_actions import approved, in_force

from nova import engine as engmod
from nova import workflows
from nova.hub import Denied
from nova.visibility import Viewer, given_classes, input_classes, param_reads
from nova.web.server import App

NEEDS = "content needs access to: workshop-service"
SERVICE = {"workshop-service"}
WHY = {"name": "why", "type": "text", "default": "{{record.reasonCode}}"}   # filled from the visit's reason
PLAIN = {"name": "plain", "type": "text"}


def form(params=None, action="context.set", inputs=(WHY, PLAIN), **more):
    """``test_own_action_withheld.flow`` with a start form."""
    return json.dumps({**json.loads(flow(params or {"x": "1"}, action)), "input": list(inputs), **more})


def put_in_force(hub, source, takers=("workshop-front-desk",)):
    in_force(hub, source)
    set_access(hub, "own-weigh", start=["workshop-front-desk", "workshop-technician"], exits={"ok": list(takers)})


def with_fault(hub, status="finished"):
    """A visit whose faults, kept as its reason is, hold the value."""
    rtype, rid = a_visit(hub, status).split("/")
    hub.records.update(rtype, rid, {**hub.records.read(rtype, rid), "fault": [{"condition": [{"concept": {"text": f"{SECRET} fault"}}]}]})
    return f"{rtype}/{rid}"


def begun(hub, who="amara", inputs=None, record=None):
    return hub.engine.start(M(hub, who), "own-weigh", record=record or a_visit(hub), inputs=inputs or {"plain": "Openly said"})


def go(hub, source, **how):
    """The work on a visit started, and jo's step of it done: the automation after it runs. Returns the run."""
    put_in_force(hub, source)
    run = begun(hub, **how)
    look = hub.db.items.find_one({"run_id": run["id"], "step_id": "look"})
    hub.engine.complete(M(hub, "jo"), look["_id"], {"found": "nothing"})
    return hub.engine.run(run["id"])


def told(hub, who, run, action, subject=None):
    """The data of the run's one event ``action``, as ``who`` is told of it."""
    (ev,) = [e for e in Viewer(hub, M(hub, who)).events(hub.db.events.find({"run_id": run["id"]}))
             if e["action"] == action and (subject is None or e["subject"] == subject)]
    return ev["data"]


def quotes(monkeypatch, action="record.comment"):
    """The core's own action ``action`` fails, quoting what it was given."""
    def fails(engine, run, step, params, actor):
        raise ValueError(f"cannot take {params.get('body') or params.get('text')}")
    monkeypatch.setitem(engmod.CORE_ACTIONS, action, fails)


# ------------------------------------------------------------------------------------ which inputs hold a kept value
def do(action, **params):
    return {"edge": [{**json.loads(flow())["edge"][0], "do": [{"id": "weigh", "title": "Weigh", "action": action, "params": params}]}]}


def held(hub, inputs=({"name": "why", "type": "text"}, PLAIN), **more):
    return input_classes(hub, workflows.parse(form(inputs=inputs, **more)))


def test_which_inputs_hold_the_value_of_a_field_kept_in_a_scheme_of_its_own(hub):
    why = "why: {{input.why}}"
    for ties in (
            {"new_record": {"reason_text": why}},
            do("record.update", set={"reason_text": why}),
            do("record.update", ref="{{ run.record }}", append={"reasonCode": [{"text": why}]}),
            do("record.update", ref="Visit/{{look.found}}", set={"priority": {"text": why}}),       # over ``priority.text``
            do("record.update", ref="{{look.found}}", set={"fault_text": why}),                     # a record of any type
            do("record.update", set={"taken_off_the_type": why}),                                   # any of its schemes
            do("record.create", type="Visit", data={"reason_text": why}),
            do("record.child", type="Visit", data={"reason_text": why}),
            do("booking.book", slot="x", reason=why),                                               # by the core's name
            do("booking.book", slot="x", defaults={"reasonCode": [{"text": why}]}),
            {"on_cancel": [{"id": "off", "action": "record.update", "params": {"set": {"reason_text": why}}}]}):
        assert held(hub, **ties) == {"why": SERVICE}, ties
    assert held(hub, inputs=(WHY, PLAIN)) == {"why": SERVICE}
    everything = do("record.update", set={"reason_text": "{{input}}"})
    assert held(hub, **everything) == {"why": SERVICE, "plain": SERVICE}
    kept = do("record.update", set={"reason_text": "{{keep.it}}"})
    kept["edge"][0]["do"].insert(0, {"id": "keep", "title": "Keep", "action": "context.set",
                                     "params": {"it": why, "other": "{{input.plain}}"}})
    assert held(hub, **kept) == {"why": SERVICE}                                                    # by way of another step
    filled = {"name": "fault", "type": "text"}                                                 # by the record's change
    for event in ("record.updated:Visit", "record.created:Booking"):                                # its own type, or one over it
        assert held(hub, inputs=(filled, PLAIN), trigger={"event": event}) == {"fault": SERVICE}
    assert held(hub, inputs=(filled, PLAIN), trigger={"event": "visit.asked"}) == {}


def test_an_input_with_no_tie_to_such_a_field_holds_nothing(hub):
    why = "{{input.why}}"
    for ties in ({}, {"new_record": {"requested_by": why}}, do("record.update", set={"setting": why}),
                 do("record.update", set={"urgency": why}), do("record.comment", by="jo", body=why),
                 do("booking.book", slot=why, priority=why)):                                       # the open field of the two
        assert held(hub, **ties) == {}, ties
    for default in ("{{record.id}}", "{{record.class.code}}", "{{run.started_by}}", "routine"):
        assert held(hub, inputs=({**WHY, "default": default},)) == {}, default


def test_what_a_step_is_given_an_input_by(hub):
    text = {"name": "got", "type": "text"}

    def given(kind="task", **step):
        doc = json.loads(form())
        doc["state"][0]["work"] = [{"id": "read", "title": "Read it", "kind": kind, **({"fields": [text]} if kind == "task" else {}), **step}]
        wf = workflows.parse(json.dumps(doc))
        return given_classes(wf, wf.step("read"), input_classes(hub, wf))
    for step in ({"context": ["input.why"]}, {"context": ["input"]}, {"fields": [{**text, "default": "{{input.why}}"}]},
                 {"kind": "wait", "at": "{{input.why}}"}):
        assert given(**step) == SERVICE, step
    for step in ({"context": ["input.plain"]}, {"fields": [text]}, {"assign_to": "{{input.why}}"}):
        assert given(**step) == set(), step
    for params, more in (({"x": "{{input.why}}"}, {}), ({"x": "{{each}}"}, {"for_each": "{{input.why}}"})):
        doc = json.loads(form(params))
        doc["edge"][0]["do"][0].update(more)
        wf = workflows.parse(json.dumps(doc))
        assert given_classes(wf, wf.step("weigh"), input_classes(hub, wf)) == SERVICE, more


# --------------------------------------------------------------------------------------------------------- the input
@pytest.mark.parametrize("who", ["jo", "rana"])   # rana is a policy owner: no exception
def test_the_runs_input_says_nothing_of_the_value_to_who_may_not_read_the_field(hub, who):
    put_in_force(hub, form())
    run = begun(hub)
    assert SECRET in run["ctx"]["input"]["why"]
    seq = hub.db.events.find_one({"run_id": run["id"], "action": "run.started"})["seq"]
    for path in (f"/api/runs/{run['id']}", "/api/events", f"/api/events/{seq}/chain",
                 *(["/track", f"/track/{seq}"] if who == "rana" else [])):
        page = get(hub, who, path)
        assert SECRET not in page and "Openly said" in page, path
    ev = told(hub, who, run, "run.started")
    assert ev["input"] == {"plain": "Openly said"} and ev["hidden"] == NEEDS and ev["title"] == "Weigh it"
    ev = told(hub, "amara", run, "run.started")
    assert SECRET in ev["input"]["why"] and ev["input"]["plain"] == "Openly said" and "hidden" not in ev


def test_who_typed_it_still_sees_it(hub):
    put_in_force(hub, form())
    run = begun(hub, "jo", {"why": f"{SECRET} typed", "plain": "Openly said"})
    ev = told(hub, "jo", run, "run.started")
    assert ev["input"]["why"] == f"{SECRET} typed" and "hidden" not in ev
    assert told(hub, "rana", run, "run.started")["input"] == {"plain": "Openly said"}
    for more in ({"parent": "run-1"}, {"previous": "run-1"}):    # started for them by another run, or after a pass of it
        ctx = hub.db.runs.get(run["id"])["ctx"]
        hub.db.runs.set(run["id"], {"ctx": {**ctx, "run": {**ctx["run"], **more}}})
        assert "why" not in told(hub, "jo", run, "run.started")["input"], more
        hub.db.runs.set(run["id"], {"ctx": ctx})


def test_who_changed_the_record_did_not_type_what_the_change_started_the_work_with(hub):
    """jo moves the visit; the work its change starts is jo's to have started, and its input is the visit's faults."""
    put_in_force(hub, form(inputs=[{"name": "fault", "type": "text"}], trigger={"event": "record.updated:Visit"}))
    ref = with_fault(hub, "arrived")
    code, _, said = post(hub, "jo", f"/records/{ref}/move", {"to": "triaged"})
    assert code == 303, said[:300]
    run = hub.db.runs.find_one({"workflow_id": "own-weigh"})
    assert run["started_by"] == "jo" and SECRET in json.dumps(run["ctx"]["input"])
    run = hub.engine.run(run["_id"])
    assert told(hub, "jo", run, "run.started")["input"] == {} and told(hub, "jo", run, "run.started")["hidden"] == NEEDS
    assert SECRET in json.dumps(told(hub, "amara", run, "run.started")["input"])


def test_an_input_the_record_filled_is_not_typed_and_one_the_record_was_made_from_is(hub):
    put_in_force(hub, form(inputs=[{"name": "why", "type": "text"}], new_record={"status": "requested", "reason_text": "{{input.why}}"}))
    ref = a_visit(hub)
    run = hub.engine.start(M(hub, "jo"), "own-weigh", record=ref)          # on a visit there is: its reason fills the form
    assert SECRET in json.dumps(run["ctx"]["input"]) and told(hub, "jo", run, "run.started")["input"] == {}
    customer = hub.records.read(*ref.split("/"))["subject"]["reference"]
    made = hub.engine.start(M(hub, "jo"), "own-weigh", record=customer, inputs={"why": f"{SECRET} typed"})   # it makes the visit
    assert made["record"].startswith("Visit/") and hub.records.read(*made["record"].split("/"))["reasonCode"][0]["text"] == f"{SECRET} typed"
    assert told(hub, "jo", made, "run.started")["input"] == {"why": f"{SECRET} typed"}
    assert told(hub, "rana", made, "run.started")["input"] == {}


# ----------------------------------------------------------------------------------------------- what was given it
def test_a_core_action_given_the_input_says_nothing_of_the_value(hub, monkeypatch):
    quotes(monkeypatch, "notice.send")     # one that is still given the value: a comment of it is refused before it is tried
    run = go(hub, form({"to": "jo", "text": "{{input.why}}"}, action="notice.send"))
    assert SECRET in run["steps"]["weigh"]["error"]
    for who in ("jo", "rana"):
        for path in (f"/api/runs/{run['id']}", f"/api/runs?record={run['record']}", "/api/events"):
            page = get(hub, who, path)
            assert SECRET not in page and ASKS in page, path
        ev = told(hub, who, run, "step.failed")
        assert ev["error"] == ASKS and ev["hidden"] == NEEDS and ev["action"] == "notice.send"
        line, step = ran_of(hub, who, run["record"])
        assert line["state"] == step["status"] == "failed" and line["error"] == step["error"] == ASKS
        page = page_of(hub, who, f"/records/{run['record']}")
        assert "Stuck: “Weigh” did not go through" in page and ASKS in page and SECRET not in page
    assert SECRET in told(hub, "amara", run, "step.failed")["error"] and SECRET in ran_of(hub, "amara", run["record"])[0]["error"]
    words = notices(hub, run)
    assert set(words) == {"workshop-manager", "jo"} and all("the reason is on the record's page" in t for t in words.values())


def test_what_a_core_action_gave_is_withheld_with_what_it_was_given(hub):
    run = go(hub, form({"summary": "{{input.why}}"}, action="context.set"))
    assert SECRET in run["ctx"]["weigh"]["summary"]
    ev = told(hub, "jo", run, "action.ran", "step:weigh")
    assert "params" not in ev and "output" not in ev and ev["hidden"] == NEEDS and ev["action"] == "context.set"
    line, step = ran_of(hub, "jo", run["record"])
    assert line["state"] == step["status"] == "done" and line["said"] is None and step["said"] is None
    line, step = ran_of(hub, "amara", run["record"])
    assert SECRET in line["said"] and SECRET in step["said"] and SECRET in told(hub, "amara", run, "action.ran", "step:weigh")["output"]["summary"]
    hub.add_member(M(hub, "rana"), {"id": "kim", "kind": "person", "name": "Kim Lee", "roles": []})
    page = get(hub, "kim", f"/runs/{run['id']}")               # who may not read visits is shown the run's own page
    assert "Weigh" in page and SECRET not in page


def test_an_own_action_given_the_input_says_nothing_of_the_value(hub):
    approved(hub, look_action(TELLS, reads=[]))
    run = go(hub, form({"note": "{{input.why}}"}, action="own.weigh"))
    ev = told(hub, "jo", run, "action.ran", "step:weigh")
    assert "log" not in ev and "params" not in ev and ev["hidden"] == NEEDS and SECRET not in json.dumps(ev)
    assert SECRET in told(hub, "amara", run, "action.ran", "step:weigh")["log"]


def test_an_own_action_given_the_input_by_another_step_says_nothing_of_it(hub):
    approved(hub, look_action(reads=[]))
    doc = json.loads(form({"note": "{{keep.it}}"}, action="own.weigh"))
    doc["edge"][0]["do"].insert(0, {"id": "keep", "title": "Keep", "action": "context.set", "params": {"it": "{{input.why}}"}})
    run = go(hub, json.dumps(doc))
    assert SECRET in run["steps"]["weigh"]["error"]
    assert told(hub, "jo", run, "step.failed")["error"] == ASKS and SECRET in told(hub, "amara", run, "step.failed")["error"]
    # and what a person's step that is given it answered
    doc["state"][0]["work"][0]["context"] = ["input.why"]
    doc["edge"][0]["do"][1]["params"] = {"note": "{{look.found}}"}
    wf = workflows.parse(json.dumps(doc))
    reads, _ = param_reads(wf, wf.step("weigh"), hub.record_type("Visit"), input_classes(hub, wf))
    assert reads == [("note", "look.found", SERVICE)]


def test_what_was_given_another_input_is_shown_as_it_was(hub, monkeypatch):
    quotes(monkeypatch)
    run = go(hub, form({"by": "jo", "body": "{{input.plain}}"}, action="record.comment"))
    ev = told(hub, "jo", run, "step.failed")
    assert ev["error"] == "cannot take Openly said" and "hidden" not in ev
    assert ran_of(hub, "jo", run["record"])[0]["error"] == "cannot take Openly said"
    assert all("Weigh failed: cannot take Openly said." in t for t in notices(hub, run).values())


def test_a_workflow_version_that_cannot_be_read_withholds_the_input_and_what_was_given_it(hub, monkeypatch):
    quotes(monkeypatch)
    run = go(hub, form({"by": "jo", "body": "{{input.why}}"}, action="record.comment"))
    unreadable_workflow(hub)
    for who in ("jo", "amara"):
        got = json.loads(get(hub, who, f"/api/runs/{run['id']}"))
        assert SECRET not in json.dumps(got) and got["steps"]["weigh"]["error"].startswith("the reason isn't shown"), who
        ev = told(hub, who, run, "run.started")
        assert ev["input"] == {} and ev["hidden"] == "content of a workflow whose version can't be read"


# ------------------------------------------------------------------------------------------------------ people's work
def reading(**more):
    """A second step beside jo's, for the same group, that is given the visit's reason."""
    doc = json.loads(form({"x": "1"}, action="context.set"))
    doc["state"][0]["work"].append({"id": "read", "title": "Read it", "kind": "task", "context": ["input.why"],
                                    "fields": [{"name": "got", "type": "text"}], **more})
    return json.dumps(doc)


def test_work_given_the_input_is_for_who_may_read_the_field(hub):
    put_in_force(hub, reading(), takers=("workshop-front-desk", "workshop-technician"))
    run = begun(hub)
    item = hub.db.items.find_one({"run_id": run["id"], "step_id": "read", "kind": "task"})["_id"]
    ok, why = hub.engine.eligibility(M(hub, "jo"), hub.engine.item(item))
    assert not ok and why == "it needs to read workshop-service records"
    with pytest.raises(Denied, match="it needs to read workshop-service records"):
        hub.engine.context(M(hub, "jo"), item)
    assert not Viewer(hub, M(hub, "jo")).step_visible(hub.workflow("own-weigh")[0], "read")[0]
    assert "read" not in json.loads(get(hub, "jo", f"/api/runs/{run['id']}"))["steps"]
    assert SECRET in hub.engine.context(M(hub, "amara"), item)["context"]["input.why"]


def test_work_that_takes_the_whole_answer_of_work_given_the_input_is_kept_so_too(hub):
    doc = json.loads(form(state=[
        {"id": "looking", "label": "Looking", "work": [{"id": "look", "title": "Look", "kind": "task", "context": ["input.why"],
                                                        "fields": [{"name": "found", "type": "text"}]}]},
        {"id": "reading", "label": "Reading", "work": [{"id": "read", "title": "Read it", "kind": "task", "context": ["look"],
                                                        "fields": [{"name": "got", "type": "text"}]}]},
        {"id": "done", "label": "Done", "terminal": True}], edge=[{"id": "ok", "from": "looking", "to": "reading", "label": "Go on"},
                                                {"id": "out", "from": "reading", "to": "done", "label": "Done"}]))
    in_force(hub, json.dumps(doc))
    both = ["workshop-front-desk", "workshop-technician"]
    set_access(hub, "own-weigh", start=both, exits={"ok": both, "out": both})
    run = begun(hub)
    item = hub.db.items.find_one({"run_id": run["id"], "step_id": "look", "kind": "task"})["_id"]
    hub.engine.complete(M(hub, "amara"), item, {"found": f"{SECRET} seen"})
    item = hub.db.items.find_one({"run_id": run["id"], "step_id": "read", "kind": "task"})["_id"]
    ok, why = hub.engine.eligibility(M(hub, "jo"), hub.engine.item(item))
    assert not ok and why == "it reads 'a step you may not see', which holds workshop-service data"
    assert SECRET in json.dumps(hub.engine.context(M(hub, "amara"), item)["context"])
    # a notice about it, to someone who may read neither
    iid = hub.engine._notice(hub.engine.run(run["id"]), hub.workflow("own-weigh")[0].step("read"), "It is late", assignee="rana")
    ctx = hub.engine.context(M(hub, "rana"), iid)
    assert ctx["context"] == {} and SECRET not in json.dumps(ctx, default=str)
    assert SECRET not in get(hub, "jo", f"/api/runs/{run['id']}") + get(hub, "jo", "/api/events")


@pytest.mark.parametrize("name, jo_sees", [("why", False), ("plain", True)])
def test_the_answer_of_work_given_the_input_goes_on_with_the_item_only_to_who_may_read_the_field(hub, name, jo_sees):
    """One item walks the workflow, with the last answer on it: jo takes it after amara, whose answer began as the input."""
    text = {"name": "found", "type": "text"}
    in_force(hub, form(state=[
        {"id": "looking", "label": "Looking", "work": [
            {"id": "look", "title": "Look", "kind": "task", "fields": [{**text, "default": "{{input.%s}}" % name}]}]},
        {"id": "reading", "label": "Reading", "work": [{"id": "read", "title": "Read it", "kind": "task", "fields": [text]}]},
        {"id": "done", "label": "Done", "terminal": True}], edge=[{"id": "ok", "from": "looking", "to": "reading", "label": "Go on"},
                                                {"id": "out", "from": "reading", "to": "done", "label": "Done"}]))
    both = ["workshop-front-desk", "workshop-technician"]
    set_access(hub, "own-weigh", start=both, exits={"ok": both, "out": both})
    run = begun(hub)
    item, said = hub.db.items.find_one({"run_id": run["id"], "kind": "task"})["_id"], run["ctx"]["input"][name]
    hub.engine.complete(M(hub, "amara"), item, {"found": said})
    for who, sees in (("jo", jo_sees), ("amara", True)):
        (it,) = [i for i in json.loads(get(hub, who, "/api/inbox"))["items"] if i["id"] == item]
        assert it["step_id"] == "read" and (it["output"] or {}).get("found") == (said if sees else None), who
        ctx = json.loads(get(hub, who, f"/api/items/{item}/context"))
        assert (ctx["item"]["output"] or {}).get("found") == (said if sees else None), who
    hub.db.workflow_versions.update({"workflow_id": "own-weigh"}, {"$set": {"source": "{}"}})     # its version can't be read
    hub._sealed_ok.clear()
    assert hub.engine.item_given(M(hub, "amara"), hub.engine.item(item))["output"] is None


def test_a_wait_given_the_input_says_nothing_of_the_value_when_it_fails(hub):
    doc = json.loads(form(state=[{"id": "looking", "label": "Looking", "work": [
        {"id": "hold", "title": "Hold", "kind": "wait", "at": "{{input.why}}"}]}, {"id": "done", "label": "Done", "terminal": True}]))
    doc["edge"][0]["do"] = []
    in_force(hub, json.dumps(doc))
    set_access(hub, "own-weigh", start=["workshop-technician"])
    run = hub.engine.run(begun(hub)["id"])
    assert run["steps"]["hold"]["state"] == "failed" and SECRET in run["steps"]["hold"]["error"]
    assert SECRET not in get(hub, "jo", f"/api/runs/{run['id']}") + get(hub, "jo", "/api/events") and SECRET not in json.dumps(notices(hub, run))
    told = [hub.record_activity(M(hub, "jo"), run["record"]), hub.record_journey(M(hub, "jo"), run["record"])]
    assert SECRET not in json.dumps(told, default=str) + page_of(hub, "jo", f"/records/{run['record']}")


def test_a_notice_about_work_given_the_input_is_its_own_words_to_who_may_not_read_the_field(hub):
    """Nobody of the group it goes to may read the reason, so each policy owner is told: rana, and amara, who may."""
    put_in_force(hub, reading())
    run = begun(hub)
    sent = {i["assignee"]: i["_id"] for i in notices_told(hub, {"run_id": run["id"], "step_id": "read", "kind": "notice"})}
    assert set(sent) == {"rana", "amara"}
    ctx = hub.engine.context(M(hub, "rana"), sent["rana"])
    assert ctx["context"] == {} and ctx["fields"] == [] and ctx["step"]["title"] == ctx["item"]["title"] and SECRET not in json.dumps(ctx, default=str)
    assert SECRET in hub.engine.context(M(hub, "amara"), sent["amara"])["context"]["input.why"]
    assert "the front desk" in hub.engine.context(M(hub, "rana"), sent["rana"])["item"]["title"].lower()


def test_an_agent_that_may_not_read_the_field_is_not_given_work_that_is_given_the_input(hub):
    wf = workflows.parse(reading())
    put_in_force(hub, reading())
    run = begun(hub)
    agents = [m for m in hub.members("agent") if m["status"] == "active" and m["profile"].get("skills")]
    a = next(m for m in agents if not hub.allowed(m, "view", ("scheme", "workshop-service")))
    hub.takes_work = lambda *_a, **_k: True                     # whichever group: only what it may read is asked here
    fits = {s: hub.engine._agent_fits(a, wf.step(s), a["profile"]["skills"][0], run=run) for s in ("look", "read")}
    assert fits == {"look": True, "read": False}


def test_a_notice_a_workflow_sends_quotes_the_input_only_to_who_may_read_the_field(hub):
    run = go(hub, form({"to": ["jo", "amara"], "text": "Look at: {{input.why}}", "link": "{{run.record}}"}, action="notice.send"))
    words = {i["assignee"]: (i["title"], i["output"]) for i in notices_told(hub, {"run_id": run["id"], "kind": "notice"}, who="each")}
    assert words["jo"] == ("Weigh: content needs access to: workshop-service", None)
    assert SECRET in words["amara"][0] and words["amara"][1]["visit"] == run["record"]


def test_a_notice_for_a_group_does_not_quote_the_input(hub, monkeypatch):
    monkeypatch.setattr(hub.engine, "may_be_given", lambda *_a: False)          # nobody named may see the record
    monkeypatch.setattr(hub, "is_policy_owner", lambda *_a: False)
    run = go(hub, form({"to": "jo", "text": "Look at: {{input.why}}"}, action="notice.send"))
    words = [i["title"] for i in notices_told(hub, {"run_id": run["id"], "kind": "notice"}, who="rana")]
    assert words and all(t == "Weigh: content needs access to: workshop-service" for t in words)


def test_a_message_that_quotes_the_input_is_kept_as_the_field_is(hub, monkeypatch):
    """(What someone may have typed is free text, which this organization keeps so in any case: neither input here is.)"""
    fault = {"type": "reference", "target": ["Fault"]}
    inputs = [{**fault, "name": "about", "default": "{{record.because_of}}"}, {**fault, "name": "other"}]

    def classes(name, *before, says="{{input.%s}}"):
        doc = json.loads(form({"body": says.replace("%s", name)}, action="message.send", inputs=inputs))
        doc["edge"][0]["do"][:0] = json.loads(json.dumps(before).replace("%s", name))
        wf = workflows.parse(json.dumps(doc))
        monkeypatch.setattr(hub, "workflow", lambda *_a: (wf, {}))
        return engmod.message_classes(hub, {"workflow_id": wf.id, "version": 1}, wf.step("weigh"))
    assert SERVICE <= classes("about") and not SERVICE & classes("other")
    before = {"id": "note", "title": "Note", "action": "record.update", "params": {"set": {"setting": "{{input.%s}}"}}}
    assert SERVICE <= classes("about", before, says="{{note.reference}}")        # and what a step given it gave
    assert not SERVICE & classes("other", before, says="{{note.reference}}")


# ----------------------------------------------------------------------------------------------- a record it names
def test_a_record_the_input_names_lists_the_work_only_to_who_may_read_the_field(hub):
    put_in_force(hub, form({"x": "1"}, action="context.set", inputs=[
        {"name": "about", "type": "reference", "target": ["Fault"], "default": "{{record.because_of}}"}]))
    fault = hub.records.search("Fault")[0]
    ref, named = a_visit(hub), f"Fault/{fault['id']}"
    rec = hub.records.read(*ref.split("/"))
    hub.records.update("Visit", rec["id"], {**rec, "subject": fault["subject"], "reasonReference": [{"reference": named}]})
    run = begun(hub, record=ref, inputs={"about": named})
    ids = {who: [r["id"] for r in hub.engine.runs(mentions=named, member=M(hub, who))] for who in ("jo", "amara")}
    assert run["id"] in ids["amara"] and run["id"] not in ids["jo"]
    assert run["id"] in [r["id"] for r in hub.engine.runs(mentions=ref, member=M(hub, "jo"))]     # its own record's is as it was
    app = App(hub, dev=False)
    assert app._urgent_value(M(hub, "amara"), run, own=False) and not app._urgent_value(M(hub, "jo"), run, own=False)


# --------------------------------------------------------------------------------------------- an event from outside
def test_what_an_event_carried_into_the_input_is_shown_to_who_may_read_the_field(hub):
    put_in_force(hub, form(inputs=[{"name": "why", "type": "text"}, {"name": "days", "type": "number"}], trigger={"event": "visit.asked"},
                           new_record={"status": "requested", "reason_text": "{{input.why}}"}))
    ref = a_visit(hub)
    customer = hub.records.read(*ref.split("/"))["subject"]["reference"]
    for days, action in ((2, "event.received"), ("soon", "event.unhandled")):
        try:
            hub.engine.emit(M(hub, "amara"), "visit.asked", record=customer, data={"why": f"{SECRET} asked", "days": days})
        except Exception:  # noqa: BLE001 - a sender is told what was wrong; the track says so too
            assert action == "event.unhandled"
        ev = hub.db.events.find({"action": action})[-1]
        (jo,), (amara,) = (Viewer(hub, M(hub, who)).events([ev]) for who in ("jo", "amara"))
        assert jo["data"]["hidden"] == NEEDS and SECRET not in json.dumps(jo) and "refused" not in jo["data"], action
        assert jo["data"]["type"] == "visit.asked" and "hidden" not in amara["data"], action
    assert SECRET not in get(hub, "jo", "/api/events") and SECRET in get(hub, "amara", "/api/events")
    hub.engine.emit(M(hub, "jo"), "visit.asked", record=customer, data={"why": f"{SECRET} of jo's", "days": 3})
    ev = hub.db.events.find({"action": "event.received"})[-1]              # whoever sent it knows what they sent
    assert [SECRET in json.dumps(Viewer(hub, M(hub, who)).event(ev)["data"]) for who in ("jo", "rana")] == [True, False]


def test_a_start_that_failed_on_the_records_own_value_does_not_quote_it(hub):
    put_in_force(hub, form(inputs=[{"name": "fault", "type": "number"}], trigger={"event": "record.updated:Visit"}))
    ref = with_fault(hub, "arrived")
    post(hub, "jo", f"/records/{ref}/move", {"to": "triaged"})
    ev = hub.db.events.find_one({"action": "trigger.failed", "subject": ref})
    assert ev["data"]["workflow"] == "own-weigh" and SECRET not in json.dumps(ev["data"])
